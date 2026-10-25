"""Decode URL Google News dan beri status kegagalan yang rinci.

URL RSS Google News (news.google.com/rss/articles/CBM...) hanyalah pengalihan
terenkode. Fetch langsung hanya mendarat di halaman perantara Google, bukan di
situs berita aslinya. Modul ini mengubahnya menjadi URL asli lebih dulu.

Pemakaian:
    from ispa.gnews import resolve_url, resolve_banyak, klasifikasi_fetch
    final_url, status = resolve_url(url)
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

try:
    from tqdm.auto import tqdm
except ImportError:  # tqdm opsional
    def tqdm(it, **_):
        return it

log = logging.getLogger(__name__)

# --- Status ---------------------------------------------------------------
OK = "ok"
DECODER_BELUM_TERPASANG = "decoder_belum_terpasang"
DECODER_GAGAL_DIMUAT = "decoder_gagal_dimuat"  # terpasang, tetapi import gagal (lihat log)
REDIRECT_BELUM_DIRESOLVE = "redirect_belum_diresolve"
DIBLOKIR_ROBOTS = "diblokir_robots"
HTTP_403 = "http_403"
HTTP_404 = "http_404"
HTTP_429 = "http_429"
HTTP_LAIN = "http_lain"
PAYWALL = "paywall"
TIMEOUT = "timeout"
TEKS_KOSONG = "teks_kosong"
ERROR_LAIN = "error_lain"
DOMAIN_DILEWATI = "domain_dilewati"    # domain sudah gagal beruntun, sisanya tidak dicoba
ERROR_EKSTRAKSI = "error_ekstraksi"    # halaman terunduh, tetapi pemrosesan artikel error
BELUM_DIPROSES = "belum_diproses"      # proses dihentikan (Interrupt / batas_total) sebelum sampai ke artikel ini

# Situs yang umumnya menampilkan potongan artikel saja untuk pembaca tanpa langganan.
PAYWALL_HOST = ("kompas.id",)


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_google_news(url: str) -> bool:
    """True untuk link artikel Google News yang perlu di-decode."""
    p = urlparse(url)
    return (p.hostname or "").lower() == "news.google.com" and "/articles/" in p.path


def is_google_host(url: str) -> bool:
    """True bila URL berada di domain google.com (mis. halaman perantara/consent)."""
    h = _host(url)
    return h == "google.com" or h.endswith(".google.com")


_sudah_dilapor: set[str] = set()


def _lapor_gagal_muat(e: BaseException) -> None:
    """Catat alasan import gagal sekali saja (bukan sekali per URL)."""
    pesan = f"{type(e).__name__}: {e}"
    if pesan not in _sudah_dilapor:
        _sudah_dilapor.add(pesan)
        log.warning("googlenewsdecoder gagal dimuat -> %s", pesan)


def resolve_url(
    url: str,
    *,
    decoder: Optional[Callable] = None,
    interval: float = 1.0,
) -> tuple[Optional[str], str]:
    """Kembalikan (url_asli, status).

    - Bukan URL Google News: dikembalikan apa adanya dengan status OK.
    - Gagal decode: (None, REDIRECT_BELUM_DIRESOLVE).
    - Paket googlenewsdecoder belum terpasang: (None, DECODER_BELUM_TERPASANG).

    `decoder` bisa diisi fungsi lain (dipakai untuk pengujian tanpa jaringan).
    `interval` adalah jeda antar permintaan agar tidak terkena rate limit.
    """
    if not is_google_news(url):
        return url, OK

    if decoder is None:
        try:
            from googlenewsdecoder import gnewsdecoder as decoder  # type: ignore
        except ModuleNotFoundError as e:
            if e.name and e.name.split(".")[0] == "googlenewsdecoder":
                return None, DECODER_BELUM_TERPASANG
            _lapor_gagal_muat(e)  # paket ada, tapi salah satu dependensinya tidak ada
            return None, DECODER_GAGAL_DIMUAT
        except ImportError as e:  # mis. backend selectolax usang, atau nama fungsi berubah
            _lapor_gagal_muat(e)
            return None, DECODER_GAGAL_DIMUAT

    try:
        hasil = decoder(url, interval=interval)
    except Exception:
        return None, REDIRECT_BELUM_DIRESOLVE

    # Hasil yang diharapkan: {"status": True, "decoded_url": "https://..."}
    if isinstance(hasil, dict) and hasil.get("status") and hasil.get("decoded_url"):
        return hasil["decoded_url"], OK
    return None, REDIRECT_BELUM_DIRESOLVE


def _baca_cache(path: Optional[Path]) -> dict[str, str]:
    if not path or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def resolve_banyak(
    urls: list[str],
    *,
    decoder: Optional[Callable] = None,
    jeda: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    cache_path: Optional[str | Path] = None,
    progress: bool = True,
) -> list[tuple[Optional[str], str]]:
    """Resolve daftar URL berurutan, dengan jeda antar permintaan decode.

    Hanya hasil yang berhasil disimpan ke `cache_path` (JSON), jadi run berikutnya
    tidak mengulang decode, dan yang gagal akan dicoba lagi.
    """
    path = Path(cache_path) if cache_path else None
    cache = _baca_cache(path)
    hasil: list[tuple[Optional[str], str]] = []
    sudah_decode = False
    cache_berubah = False

    try:
        for u in tqdm(urls, desc="Decode Google News", disable=not progress):
            if not is_google_news(u):
                hasil.append((u, OK))
                continue
            if u in cache:
                hasil.append((cache[u], OK))
                continue
            if sudah_decode:
                sleep(jeda)
            final, status = resolve_url(u, decoder=decoder, interval=jeda)
            if status not in (DECODER_BELUM_TERPASANG, DECODER_GAGAL_DIMUAT):
                sudah_decode = True
            if status == OK and final:
                cache[u] = final
                cache_berubah = True
            hasil.append((final, status))
    finally:
        if path and cache_berubah:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
    return hasil


def klasifikasi_fetch(
    *,
    http_status: Optional[int] = None,
    teks: Optional[str] = None,
    galat: Optional[BaseException] = None,
    url: str = "",
    min_panjang: int = 300,
) -> str:
    """Ubah hasil fetch + ekstraksi menjadi satu status yang spesifik."""
    if galat is not None:
        nama = type(galat).__name__.lower()
        return TIMEOUT if "timeout" in nama or "timedout" in nama else ERROR_LAIN

    if http_status is not None and http_status != 200:
        return {403: HTTP_403, 404: HTTP_404, 429: HTTP_429}.get(http_status, HTTP_LAIN)

    isi = (teks or "").strip()
    if not isi:
        return PAYWALL if _host(url).endswith(PAYWALL_HOST) else TEKS_KOSONG
    if len(isi) < min_panjang and _host(url).endswith(PAYWALL_HOST):
        return PAYWALL
    return OK