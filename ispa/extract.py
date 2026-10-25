"""Ekstraksi: isi artikel (judul/tanggal/teks) dan fakta angka kasus ISPA dari teks Indonesia."""
from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .regions import find_region

log = logging.getLogger(__name__)

# trafilatura opsional. Diimpor SEKALI di thread utama saat modul dimuat: impor pertamanya lambat
# dan, bila dipicu bersamaan dari beberapa thread pekerja, modul bisa terlihat setengah termuat
# (error "module 'trafilatura' has no attribute 'extract'").
try:
    import trafilatura as _trafilatura
except Exception:  # ImportError, atau error lain saat memuat
    _trafilatura = None

_trafilatura_dilaporkan = False


def _lapor_trafilatura(e: BaseException) -> None:
    """Catat sekali saja bahwa trafilatura bermasalah dan ekstraksi jatuh ke BeautifulSoup."""
    global _trafilatura_dilaporkan
    if not _trafilatura_dilaporkan:
        _trafilatura_dilaporkan = True
        log.warning("trafilatura bermasalah (%s: %s); memakai BeautifulSoup sebagai gantinya",
                    type(e).__name__, e)

FACT_COLUMNS = [
    "tanggal_terbit", "sumber", "url", "judul", "provinsi", "wilayah", "wilayah_dari",
    "nilai", "satuan", "periode", "jenis", "peran", "tren_naik", "kalimat", "skor",
]

# ----------------------------------------------------------------------------- tanggal
_MONTH = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7,
          "agu": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12}
_DATE_RE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(20\d{2})")
_ISO_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")


def parse_id_date(text: str | None) -> str | None:
    """Cari tanggal pertama (ISO atau '03 Sep 2026' / '20 Oktober 2026') -> 'YYYY-MM-DD'."""
    if not text:
        return None
    if m := _ISO_RE.search(text):
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    for d, mon, y in _DATE_RE.findall(text):
        k = _MONTH.get(mon[:3].lower())
        if k:
            try:
                return date(int(y), k, int(d)).isoformat()
            except ValueError:
                continue
    return None


# ----------------------------------------------------------------------------- angka
NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
UNITS = "kasus|orang|warga|pasien|balita|penderita|jiwa"

_A = re.compile(
    rf"(?<![\d.,])(?P<num>{NUM})(?:\s*(?P<scale>ribu|juta))?\s+(?P<unit>{UNITS})\b", re.I)
_B = re.compile(
    rf"\b(?:naik|turun|menjadi|jadi|mencapai|capai|sebanyak|sebesar)\s+(?P<num>{NUM})"
    rf"(?:\s*(?P<scale>ribu|juta))?\b(?!\s*(?:persen|%|hari|minggu|pekan|bulan|puskesmas|"
    rf"kecamatan|kabupaten|kota|provinsi|tenaga|titik))", re.I)
_P = re.compile(rf"(?<![\d.,])(?P<num>{NUM})\s*(?:persen|%)", re.I)
_FROMTO = re.compile(
    rf"dari\s+(?P<a>{NUM})(?:\s*(?:ribu|juta))?(?:\s+\w+)?\s+(?:menjadi|jadi|ke|hingga|sampai)"
    rf"\s+(?P<b>{NUM})", re.I)

_ISPA = re.compile(r"\bISPA\b|infeksi saluran pernapasan|infeksi saluran pernafasan", re.I)
_TERPAPAR = re.compile(r"^\s*(?:warga|orang|jiwa)?\s*(?:terpapar|terdampak|mengungsi)", re.I)
_TREN = re.compile(r"naik|meningkat|melonjak|lonjakan|bertambah|peningkatan", re.I)

_M = "januari|februari|maret|april|mei|juni|juli|agustus|september|oktober|november|desember"
_WEEK = re.compile(
    r"(?:minggu|pekan)\s+(?:ke-?\s*)?\d+(?:\s*(?:hingga|sampai|-|–|s\.?d\.?)\s*(?:ke-?\s*)?\d+)?", re.I)
_DATERANGE = re.compile(
    rf"(?:\d{{1,2}}\s+)?(?:{_M})(?:\s+\d{{4}})?(?:\s*(?:hingga|sampai|-|–|dan|s\.?d\.?)\s*"
    rf"(?:\d{{1,2}}\s+)?(?:{_M})(?:\s+\d{{4}})?)?", re.I)
_RANGE_WORD = re.compile(r"hingga|sampai|\bs\.?d\.?\b|(?<=\d)\s*[-–]\s*(?:ke-?\s*)?\d", re.I)
_CUMUL = re.compile(r"kumulatif|total|akumulasi|sejak|hingga|sepanjang|selama", re.I)


def to_number(num: str, scale: str | None = None) -> int | float:
    """'11.276' -> 11276 | '78,1' -> 78.1 | '174' + 'ribu' -> 174000 | '1,2' + 'juta' -> 1200000."""
    s = num.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    val = float(s) * {"ribu": 1e3, "juta": 1e6}.get((scale or "").lower(), 1)
    return int(round(val)) if abs(val - round(val)) < 1e-9 else round(val, 4)


def _period_near(sent: str, end: int) -> str | None:
    """Periode terdekat setelah angka (jendela 70 karakter), lalu seluruh kalimat."""
    for hay in (sent[end:end + 70], sent):
        if m := _WEEK.search(hay):
            return m.group(0).strip()
        if m := _DATERANGE.search(hay):
            return m.group(0).strip()
    return None


def _jenis(sent: str, start: int, end: int, periode: str | None) -> str:
    ctx = sent[max(0, start - 60): end + 60].lower()
    if re.search(r"per hari|harian|sehari", ctx):
        return "harian"
    if periode and _WEEK.fullmatch(periode):
        return "kumulatif" if _RANGE_WORD.search(periode) else "mingguan"
    if _CUMUL.search(sent):
        return "kumulatif"
    if periode:
        return "bulanan"
    return "tidak_jelas"


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for block in re.split(r"\n+", text or ""):
        out += re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'(])", block.strip())
    return [s.strip() for s in out if s.strip()]


def extract_facts(text: str, title: str = "", meta: dict | None = None) -> list[dict]:
    """Ambil fakta angka dari kalimat yang menyebut ISPA. Judul ikut diperiksa."""
    meta = meta or {}
    _, title_prov = find_region(title)
    title_wil, _ = find_region(title)
    facts: dict[tuple, dict] = {}
    last_wil = last_prov = None

    for sent in [title] + split_sentences(text):
        if not sent or not _ISPA.search(sent):
            continue
        wil, prov = find_region(sent)
        wil_dari = "kalimat"
        if not wil and title_wil:
            wil, prov, wil_dari = title_wil, title_prov, "judul"
        if not wil and last_wil:
            wil, prov, wil_dari = last_wil, last_prov, "konteks"
        if wil and wil_dari == "kalimat":
            last_wil, last_prov = wil, prov

        ft = _FROMTO.search(sent)
        roles = {ft.start("a"): "awal", ft.start("b"): "akhir"} if ft else {}
        spans: list[tuple[int, int]] = []
        found: list[tuple[int, int, str, str | None, str]] = []  # start, end, num, scale, unit

        for m in _A.finditer(sent):
            if m.group("unit").lower() in ("warga", "orang", "jiwa") and \
                    _TERPAPAR.match(sent[m.end():m.end() + 30]):
                continue  # "3 juta warga terpapar asap" bukan jumlah kasus
            found.append((m.start("num"), m.end(), m.group("num"), m.group("scale"), m.group("unit").lower()))
            spans.append(m.span("num"))
        for m in _B.finditer(sent):
            if any(a < m.end("num") and m.start("num") < b for a, b in spans):
                continue
            found.append((m.start("num"), m.end(), m.group("num"), m.group("scale"), "kasus"))
        for m in _P.finditer(sent):
            found.append((m.start("num"), m.end(), m.group("num"), None, "persen"))

        for start, end, num, scale, unit in found:
            try:
                nilai = to_number(num, scale)
            except ValueError:
                continue
            periode = _period_near(sent, end)
            skor = 1 + (unit in ("kasus", "penderita", "pasien")) + bool(wil) + bool(periode)
            fact = {
                "tanggal_terbit": meta.get("tanggal_terbit"), "sumber": meta.get("sumber"),
                "url": meta.get("url"), "judul": title, "provinsi": prov, "wilayah": wil,
                "wilayah_dari": wil_dari if wil else None, "nilai": nilai, "satuan": unit,
                "periode": periode, "jenis": "persen" if unit == "persen" else _jenis(sent, start, end, periode),
                "peran": roles.get(start, "nilai"), "tren_naik": bool(_TREN.search(sent)),
                "kalimat": sent[:400], "skor": int(skor),
            }
            key = (nilai, unit, wil, periode)
            if key not in facts or fact["skor"] > facts[key]["skor"]:
                facts[key] = fact
    return list(facts.values())


# ----------------------------------------------------------------------------- artikel
def _soup(html_text: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html_text, "lxml")
    except Exception:  # lxml tidak terpasang
        return BeautifulSoup(html_text, "html.parser")


def parse_article(html_text: str, url: str = "") -> dict:
    """Ambil judul, tanggal terbit, dan isi teks. Memakai trafilatura bila terpasang."""
    title = text = published = None
    if _trafilatura is not None:  # hasil ekstraksi isi artikel lebih bersih
        try:
            text = _trafilatura.extract(html_text, include_comments=False, favor_precision=True)
            md = _trafilatura.extract_metadata(html_text)
            if md:
                title, published = md.title, md.date
        except Exception as e:  # trafilatura bermasalah -> lanjut dengan BeautifulSoup di bawah
            _lapor_trafilatura(e)

    soup = _soup(html_text)
    if not title:
        og = soup.find("meta", property="og:title")
        title = (og.get("content") if og else None) or (
            soup.h1.get_text(" ", strip=True) if soup.h1 else None) or (
            soup.title.get_text(strip=True) if soup.title else "")
    if not published:
        for attrs in ({"property": "article:published_time"}, {"itemprop": "datePublished"},
                      {"name": "pubdate"}, {"name": "date"}):
            if tag := soup.find("meta", attrs=attrs):
                published = parse_id_date(tag.get("content"))
                if published:
                    break
        if not published and (t := soup.find("time")):
            published = parse_id_date(t.get("datetime") or t.get_text(" ", strip=True))
        if not published:
            published = parse_id_date(soup.get_text(" ", strip=True)[:4000])
    if not text:
        for bad in soup(["script", "style", "nav", "aside", "footer", "header", "form"]):
            bad.decompose()
        paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        text = "\n".join(p for p in paras if len(p) >= 40)

    return {
        "judul": (title or "").strip(),
        "teks": text or "",
        "tanggal_terbit": (published or "")[:10] or None,
        "sumber": urlparse(url).netloc.removeprefix("www.") if url else None,
    }