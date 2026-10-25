"""Fetcher HTTP yang sopan: robots.txt, retry + backoff, jeda per domain, cache di disk.

Perbaikan dibanding versi sebelumnya:
- Batas waktu TOTAL per unduhan (`deadline`), bukan hanya batas per-baca. Server yang
  mengirim data sangat pelan tidak bisa lagi menahan satu pekerja tanpa batas.
- Ukuran unduhan dibatasi (`max_bytes`).
- robots.txt diambil dengan kunci per domain, bukan satu kunci global, sehingga satu
  domain yang lambat tidak menahan semua pekerja.
- Deteksi encoding hanya memeriksa potongan awal (menghindari deteksi lambat di halaman besar).
- Jejak aktivitas ditulis ke `fetch.log` (di folder induk cache) agar bisa dipantau
  dengan `tail -f` dan URL yang tersangkut mudah ditemukan.
"""
from __future__ import annotations

import codecs
import hashlib
import json
import logging
import random
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import gnews

log = logging.getLogger(__name__)

DEFAULT_UA = "Mozilla/5.0 (compatible; RisetISPAKarhutla/1.0; penelitian akademik)"

# Kegagalan jaringan yang dianggap "satu artikel gagal", bukan alasan menghentikan semuanya.
_GALAT_JARINGAN = (requests.RequestException, TimeoutError)


@dataclass
class FetchResult:
    url: str          # URL yang diminta
    final_url: str    # URL akhir setelah redirect
    text: str
    status: int
    from_cache: bool = False


class PoliteFetcher:
    """Aman dipakai dari banyak thread: jeda dihitung per domain."""

    def __init__(
        self,
        cache_dir: str | Path = "data/cache",
        user_agent: str = DEFAULT_UA,
        min_delay: float = 1.5,
        jitter: float = 1.0,
        timeout: float = 10,
        respect_robots: bool = True,
        retries: int = 1,
        connect_timeout: float = 5,
        deadline: float = 30,
        max_bytes: int = 3_000_000,
        write_log: bool = True,
        max_gagal_domain: int = 3,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent
        self.min_delay = min_delay
        self.jitter = jitter
        self.timeout = timeout                  # batas tunggu per-baca (detik)
        self.connect_timeout = connect_timeout  # batas tunggu koneksi (detik)
        self.deadline = deadline                # batas TOTAL satu unduhan (detik)
        self.max_bytes = max_bytes              # unduhan dipotong di ukuran ini
        self.respect_robots = respect_robots
        self._log_path = (self.cache_dir.parent / "fetch.log") if write_log else None
        self._log_lock = threading.Lock()
        # Pemutus per domain: setelah `max_gagal_domain` kegagalan beruntun (timeout, koneksi putus,
        # 403/429/5xx), sisa URL domain itu dilewati cepat. 0 = dimatikan.
        self.max_gagal_domain = max_gagal_domain
        self._gagal_beruntun: dict[str, int] = {}
        self._gagal_lock = threading.Lock()

        self.session = requests.Session()
        retry = Retry(
            total=retries, backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",), respect_retry_after_header=True,
            raise_on_status=False,  # setelah retry habis, kembalikan respons terakhir (kode HTTP-nya tetap terbaca)
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        self.session.headers.update(
            {"User-Agent": user_agent, "Accept-Language": "id-ID,id;q=0.9,en;q=0.5"}
        )

        self._robots: dict[str, robotparser.RobotFileParser] = {}
        self._robots_lock = threading.Lock()  # hanya menjaga dict; tidak dipegang saat akses jaringan
        self._robots_domain_lock: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._domain_lock: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._last_hit: dict[str, float] = {}

    # ---------- util ----------
    def _catat(self, pesan: str) -> None:
        """Tambahkan satu baris ke fetch.log (aman dari banyak thread, tidak pernah melempar error)."""
        if not self._log_path:
            return
        try:
            with self._log_lock, open(self._log_path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {pesan}\n")
        except OSError:
            pass

    def _lock_domain(self, domain: str) -> threading.Lock:
        with self._robots_lock:
            return self._domain_lock[domain]

    def _domain_tersendat(self, domain: str) -> bool:
        """True bila domain sudah gagal beruntun >= max_gagal_domain kali."""
        return bool(self.max_gagal_domain) and self._gagal_beruntun.get(domain, 0) >= self.max_gagal_domain

    def _hitung(self, domain: str, ok: bool) -> None:
        """Catat hasil satu percobaan: sukses mereset hitungan, kegagalan menambahnya."""
        with self._gagal_lock:
            n = 0 if ok else self._gagal_beruntun.get(domain, 0) + 1
            self._gagal_beruntun[domain] = n
        if not ok and self.max_gagal_domain and n == self.max_gagal_domain:
            self._catat(f"DOMAIN-DITANDAI {domain}: {n} kegagalan beruntun, sisa URL domain ini dilewati")

    def reset_domain(self) -> None:
        """Hapus semua tanda domain tersendat (mis. setelah koneksi internet pulih)."""
        with self._gagal_lock:
            self._gagal_beruntun.clear()

    def _get(self, url: str, deadline: float | None = None):
        """GET dengan batas waktu total dan batas ukuran. Mengembalikan objek Response utuh."""
        batas = self.deadline if deadline is None else deadline
        r = self.session.get(
            url, timeout=(self.connect_timeout, self.timeout), allow_redirects=True, stream=True
        )
        t0 = time.monotonic()
        buf = bytearray()
        try:
            for chunk in r.iter_content(chunk_size=16384):
                buf += chunk
                if len(buf) >= self.max_bytes:
                    del buf[self.max_bytes:]
                    break
                if time.monotonic() - t0 > batas:
                    raise TimeoutError(f"melewati batas {batas:.0f} dtk")
        finally:
            r.close()
        r._content = bytes(buf)
        r._content_consumed = True
        return r

    @staticmethod
    def _pilih_encoding(r) -> None:
        """Bila server tidak menyebut encoding, periksa potongan awal saja (bukan seluruh halaman)."""
        if r.encoding and r.encoding.lower() != "iso-8859-1":
            return
        dec = codecs.getincrementaldecoder("utf-8")()
        try:
            dec.decode(r.content[:200_000], final=False)  # final=False: toleran bila terpotong di tengah karakter
            r.encoding = "utf-8"
        except UnicodeDecodeError:
            r.encoding = "windows-1252"

    # ---------- cache ----------
    def _cache_path(self, url: str) -> Path:
        h = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return self.cache_dir / h[:2] / f"{h}.json"

    def _read_cache(self, url: str) -> FetchResult | None:
        p = self._cache_path(url)
        if not p.exists():
            return None
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return FetchResult(url, d["final_url"], d["text"], d["status"], True)
        except (json.JSONDecodeError, KeyError, OSError):
            return None

    def _write_cache(self, res: FetchResult) -> None:
        p = self._cache_path(res.url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps({"final_url": res.final_url, "text": res.text, "status": res.status}),
            encoding="utf-8",
        )

    # ---------- robots.txt ----------
    def allowed(self, url: str) -> bool:
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        with self._robots_lock:  # hanya akses dict, tanpa jaringan
            rp = self._robots.get(base)
            dlock = self._robots_domain_lock[base]
        if rp is None:
            with dlock:  # satu pengambilan per domain; domain lain tidak menunggu
                rp = self._robots.get(base)
                if rp is None:
                    rp = robotparser.RobotFileParser()
                    t0 = time.monotonic()
                    self._catat(f"ROBOTS-MULAI {base}")
                    try:
                        r = self._get(base + "/robots.txt", deadline=min(self.deadline, 8))
                        self._pilih_encoding(r)
                        rp.parse(r.text.splitlines() if r.status_code < 400 else [])
                    except _GALAT_JARINGAN:
                        rp.parse([])  # robots tidak terjangkau -> anggap tidak ada aturan
                        self._hitung(parts.netloc, False)
                    self._catat(f"ROBOTS {base} {time.monotonic() - t0:.1f}s")
                    with self._robots_lock:
                        self._robots[base] = rp
        return rp.can_fetch(self.user_agent, url)

    # ---------- fetch ----------
    def fetch_status(
        self, url: str, use_cache: bool = True, respect_robots: bool | None = None
    ) -> tuple[FetchResult | None, str]:
        """Ambil URL. Kembalikan (hasil, status).

        Bila berhasil: (FetchResult, "ok"). Bila gagal: (None, alasan), dengan alasan
        salah satu dari "diblokir_robots", "http_403", "http_404", "http_429",
        "http_lain", "timeout", "error_lain" (konstanta ada di ispa.gnews).
        """
        if use_cache and (hit := self._read_cache(url)):
            return hit, gnews.OK

        domain = urlparse(url).netloc
        if self._domain_tersendat(domain):
            self._catat(f"DOMAIN-DILEWATI {url}")
            return None, gnews.DOMAIN_DILEWATI

        check = self.respect_robots if respect_robots is None else respect_robots
        if check and not self.allowed(url):
            log.warning("Diblokir robots.txt, dilewati: %s", url)
            self._catat(f"ROBOTS-BLOKIR {url}")
            return None, gnews.DIBLOKIR_ROBOTS

        with self._lock_domain(domain):
            if self._domain_tersendat(domain):  # domain ditandai saat URL ini menunggu giliran
                self._catat(f"DOMAIN-DILEWATI {url}")
                return None, gnews.DOMAIN_DILEWATI
            wait =self.min_delay + random.random() * self.jitter - (
                time.monotonic() - self._last_hit.get(domain, 0.0)
            )
            if wait > 0:
                time.sleep(wait)
            t0 = time.monotonic()
            self._catat(f"MULAI   {url}")
            try:
                r = self._get(url)
            except _GALAT_JARINGAN as e:
                log.warning("Gagal %s: %s", url, e)
                status = gnews.klasifikasi_fetch(galat=e, url=url)
                self._hitung(domain, False)
                self._catat(f"GAGAL   {status} {time.monotonic() - t0:.1f}s {url}")
                return None, status
            finally:
                self._last_hit[domain] = time.monotonic()

        if r.status_code >= 400:
            log.warning("HTTP %s untuk %s", r.status_code, url)
            if r.status_code in (403, 429) or r.status_code >= 500:  # 404 itu masalah URL, bukan domain
                self._hitung(domain, False)
            status = gnews.klasifikasi_fetch(http_status=r.status_code, url=url)
            self._catat(f"GAGAL   {status} {time.monotonic() - t0:.1f}s {url}")
            return None, status
        self._hitung(domain, True)
        self._pilih_encoding(r)
        res = FetchResult(url, r.url, r.text, r.status_code)
        if use_cache:
            self._write_cache(res)
        self._catat(f"SELESAI {len(r.content) // 1024}KB {time.monotonic() - t0:.1f}s {url}")
        return res, gnews.OK

    def fetch(self, url: str, use_cache: bool = True, respect_robots: bool | None = None) -> FetchResult | None:
        """Seperti fetch_status, tetapi hanya mengembalikan hasil (None jika gagal)."""
        return self.fetch_status(url, use_cache, respect_robots)[0]