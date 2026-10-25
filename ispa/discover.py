"""Menemukan artikel: Google News RSS (judul, tanggal, sumber) atau daftar URL manual."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus

import pandas as pd

from .http import PoliteFetcher

RSS_TEMPLATE = "https://news.google.com/rss/search?q={q}&hl=id&gl=ID&ceid=ID:id"


def _strip_html(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def google_news_rss(
    fetcher: PoliteFetcher,
    query: str = "ISPA karhutla",
    days: int | None = 90,
    max_items: int = 100,
) -> pd.DataFrame:
    """Cari berita lewat RSS Google News.

    Catatan: RSS adalah feed yang memang disediakan untuk dibaca program, jadi
    robots.txt tidak diperiksa untuk feed-nya. Artikel penerbit tetap diperiksa
    robots.txt saat di-scrape. Tautan RSS sering berupa redirect Google; jika tidak
    bisa di-resolve, pipeline otomatis memakai judul + ringkasan RSS saja.
    """
    q = f"{query} when:{days}d" if days else query
    res = fetcher.fetch(RSS_TEMPLATE.format(q=quote_plus(q)), use_cache=False, respect_robots=False)
    if res is None:
        return pd.DataFrame(columns=["url", "judul", "sumber", "tanggal_terbit", "ringkasan"])

    root = ET.fromstring(res.text.encode("utf-8"))
    rows = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        judul, _, sumber_title = title.rpartition(" - ")
        src_el = item.find("source")
        sumber = (src_el.text if src_el is not None and src_el.text else sumber_title).strip()
        try:
            tgl = parsedate_to_datetime(item.findtext("pubDate")).date().isoformat()
        except (TypeError, ValueError):
            tgl = None
        rows.append({
            "url": (item.findtext("link") or "").strip(),
            "judul": judul or title,
            "sumber": sumber,
            "tanggal_terbit": tgl,
            "ringkasan": _strip_html(item.findtext("description") or ""),
        })
        if len(rows) >= max_items:
            break
    return pd.DataFrame(rows).drop_duplicates("url").reset_index(drop=True)


def load_url_list(path: str | Path) -> pd.DataFrame:
    """Baca daftar URL manual: .txt (satu URL per baris) atau .csv (kolom `url`)."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        df = pd.read_csv(path)
        if "url" not in df.columns:
            raise ValueError("CSV harus punya kolom 'url'")
        return df
    urls = [u.strip() for u in path.read_text(encoding="utf-8").splitlines()
            if u.strip() and not u.startswith("#")]
    return pd.DataFrame({"url": urls})
