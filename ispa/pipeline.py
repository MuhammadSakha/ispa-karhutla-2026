"""Pipeline: daftar URL -> artikel (paralel, sopan) -> tabel fakta."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Callable

import pandas as pd

from . import gnews
from .extract import FACT_COLUMNS, extract_facts, parse_article
from .http import PoliteFetcher

try:
    from tqdm.auto import tqdm
except ImportError:  # tqdm opsional
    def tqdm(it, **_):
        return it

log = logging.getLogger(__name__)

ARTICLE_COLUMNS = ["url", "final_url", "judul", "sumber", "tanggal_terbit", "teks", "status"]

# Status "lengkap" dan "hanya_judul" dipertahankan agar kode lama tetap jalan.
# Status kegagalan spesifik; lihat konstanta di ispa/gnews.py.


def _base_row(row: dict) -> dict:
    """Baris artikel awal: judul + ringkasan RSS, status 'hanya_judul'."""
    url = row["url"]
    return {
        "url": url, "final_url": url, "judul": row.get("judul") or "",
        "sumber": row.get("sumber"), "tanggal_terbit": row.get("tanggal_terbit"),
        "teks": row.get("ringkasan") or "", "status": "hanya_judul",
    }


def _proses(row: dict, base: dict, fetcher: PoliteFetcher) -> dict:
    url = row["url"]

    # 1) URL Google News yang gagal di-decode: jangan di-fetch (hanya akan mendarat di halaman Google).
    target = row.get("_final_url", url)
    if target is None:
        base["status"] = row.get("_resolve_status") or gnews.REDIRECT_BELUM_DIRESOLVE
        return base

    # 2) Fetch URL asli; alasan kegagalan dibawa apa adanya.
    res, status = fetcher.fetch_status(target)
    if res is None:
        base["final_url"] = target
        base["status"] = status
        return base
    base["final_url"] = res.final_url
    if gnews.is_google_host(res.final_url):
        base["status"] = gnews.REDIRECT_BELUM_DIRESOLVE  # tetap mendarat di Google -> pakai judul + ringkasan RSS
        return base

    # 3) Ekstraksi isi artikel.
    art = parse_article(res.text, res.final_url)
    st = gnews.klasifikasi_fetch(teks=art["teks"], url=res.final_url)
    base.update({
        "judul": art["judul"] or base["judul"],
        "sumber": art["sumber"] or base["sumber"],
        "tanggal_terbit": art["tanggal_terbit"] or base["tanggal_terbit"],
        "teks": art["teks"] or base["teks"],
        "status": {gnews.OK: "lengkap", gnews.TEKS_KOSONG: "hanya_judul"}.get(st, st),
    })
    return base


def _scrape_one(row: dict, fetcher: PoliteFetcher) -> dict:
    """Proses satu artikel. Error apa pun menghasilkan baris berstatus 'error_ekstraksi',
    bukan hilangnya baris dari tabel."""
    base = _base_row(row)
    try:
        return _proses(row, base, fetcher)
    except Exception as e:
        log.warning("Artikel gagal diproses (%s): %s: %s", row.get("url"), type(e).__name__, e)
        base["status"] = gnews.ERROR_EKSTRAKSI
        return base


def scrape_articles(
    urls: pd.DataFrame,
    fetcher: PoliteFetcher,
    workers: int = 4,
    resolve_google: bool = True,
    resolve_cache: str | None = "data/cache/gnews_resolve.json",
    jeda_resolve: float = 1.0,
    gnews_decoder: Callable | None = None,
    batas_total: float | None = None,
) -> pd.DataFrame:
    """Scrape banyak artikel secara paralel. Jeda tetap dijaga per domain oleh fetcher.

    Link Google News di-decode lebih dulu secara berurutan (bukan paralel) agar tidak
    terkena rate limit; hasil decode yang berhasil disimpan di `resolve_cache`.

    Hasil selalu memuat SEMUA URL masukan. Bila proses dihentikan (tombol Interrupt) atau
    melewati `batas_total` detik, artikel yang belum selesai diberi status 'belum_diproses'
    dan hasil sebagian tetap dikembalikan. Halaman yang sudah terunduh tersimpan di cache,
    jadi menjalankan ulang tidak mengulang pekerjaan itu.
    """
    rows = urls.to_dict("records")

    if resolve_google:
        n_google = sum(gnews.is_google_news(r["url"]) for r in rows)
        if n_google:
            log.info("Men-decode %d URL Google News (jeda %.1f dtk)...", n_google, jeda_resolve)
        resolved = gnews.resolve_banyak(
            [r["url"] for r in rows], decoder=gnews_decoder,
            jeda=jeda_resolve, cache_path=resolve_cache,
        )
        for r, (final, st) in zip(rows, resolved):
            r["_final_url"], r["_resolve_status"] = final, st
        statuses = {st for _, st in resolved}
        if gnews.DECODER_BELUM_TERPASANG in statuses:
            log.warning("googlenewsdecoder belum terpasang: pip install googlenewsdecoder")
        if gnews.DECODER_GAGAL_DIMUAT in statuses:
            log.warning("googlenewsdecoder terpasang tetapi gagal dimuat; lihat pesan error di atas")

    out: list[dict] = []
    ex = ThreadPoolExecutor(max_workers=workers)
    futs = {ex.submit(_scrape_one, r, fetcher): r for r in rows}
    terkumpul: set = set()
    try:
        for f in tqdm(as_completed(futs, timeout=batas_total), total=len(futs), desc="Scraping"):
            terkumpul.add(f)
            out.append(f.result())  # _scrape_one sudah menangkap error per artikel
    except (KeyboardInterrupt, FuturesTimeout) as e:
        alasan = "dihentikan (Interrupt)" if isinstance(e, KeyboardInterrupt) else f"melewati batas_total={batas_total}s"
        log.warning("Scraping %s; hasil sebagian dikembalikan.", alasan)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)  # jangan menunggu pekerja yang masih berjalan

    # Artikel yang belum terkumpul: ambil bila sempat selesai, selain itu tandai 'belum_diproses'.
    for f, r in futs.items():
        if f in terkumpul:
            continue
        if f.done() and not f.cancelled() and f.exception() is None:
            out.append(f.result())
        else:
            b = _base_row(r)
            b["status"] = gnews.BELUM_DIPROSES
            out.append(b)
    return pd.DataFrame(out, columns=ARTICLE_COLUMNS)


def build_facts(articles: pd.DataFrame) -> pd.DataFrame:
    """Ekstrak fakta angka ISPA dari semua artikel menjadi satu tabel panjang."""
    facts: list[dict] = []
    for a in articles.to_dict("records"):
        facts += extract_facts(
            a.get("teks") or "", a.get("judul") or "",
            {"tanggal_terbit": a.get("tanggal_terbit"), "sumber": a.get("sumber"),
             "url": a.get("final_url") or a.get("url")},
        )
    df = pd.DataFrame(facts, columns=FACT_COLUMNS)
    if df.empty:
        return df
    df["tanggal_terbit"] = pd.to_datetime(df["tanggal_terbit"], errors="coerce")
    return df.sort_values(["tanggal_terbit", "skor"], ascending=[True, False]).reset_index(drop=True)