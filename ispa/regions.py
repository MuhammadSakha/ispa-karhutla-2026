"""Gazetteer sederhana: provinsi Indonesia + alias + beberapa kota/kabupaten terkait karhutla."""
from __future__ import annotations

import re

PROVINSI = [
    "Aceh", "Sumatera Utara", "Sumatera Barat", "Riau", "Kepulauan Riau", "Jambi",
    "Sumatera Selatan", "Kepulauan Bangka Belitung", "Bengkulu", "Lampung", "DKI Jakarta",
    "Jawa Barat", "Banten", "Jawa Tengah", "DI Yogyakarta", "Jawa Timur", "Bali",
    "Nusa Tenggara Barat", "Nusa Tenggara Timur", "Kalimantan Barat", "Kalimantan Tengah",
    "Kalimantan Selatan", "Kalimantan Timur", "Kalimantan Utara", "Sulawesi Utara",
    "Gorontalo", "Sulawesi Tengah", "Sulawesi Barat", "Sulawesi Selatan", "Sulawesi Tenggara",
    "Maluku", "Maluku Utara", "Papua", "Papua Barat", "Papua Barat Daya", "Papua Selatan",
    "Papua Tengah", "Papua Pegunungan",
]

ALIAS_PROVINSI = {
    "Kalsel": "Kalimantan Selatan", "Kalteng": "Kalimantan Tengah", "Kaltim": "Kalimantan Timur",
    "Kalbar": "Kalimantan Barat", "Kaltara": "Kalimantan Utara", "Sumsel": "Sumatera Selatan",
    "Sumut": "Sumatera Utara", "Sumbar": "Sumatera Barat", "Kepri": "Kepulauan Riau",
    "Babel": "Kepulauan Bangka Belitung", "NTB": "Nusa Tenggara Barat",
    "NTT": "Nusa Tenggara Timur", "Sulsel": "Sulawesi Selatan", "Sulut": "Sulawesi Utara",
    "Sulteng": "Sulawesi Tengah", "Sultra": "Sulawesi Tenggara", "Sulbar": "Sulawesi Barat",
    "Jabar": "Jawa Barat", "Jateng": "Jawa Tengah", "Jatim": "Jawa Timur",
}

# kota/kabupaten -> provinsi (tambahkan sendiri sesuai kebutuhan)
KOTA = {
    "Palangka Raya": "Kalimantan Tengah", "Banjarmasin": "Kalimantan Selatan",
    "Banjarbaru": "Kalimantan Selatan", "Pontianak": "Kalimantan Barat",
    "Kubu Raya": "Kalimantan Barat", "Palembang": "Sumatera Selatan",
    "Ogan Komering Ilir": "Sumatera Selatan", "Natuna": "Kepulauan Riau",
    "Batam": "Kepulauan Riau", "Pekanbaru": "Riau", "Samarinda": "Kalimantan Timur",
    "Balikpapan": "Kalimantan Timur", "Muaro Jambi": "Jambi", "Aceh Barat": "Aceh",
    "Kotawaringin Timur": "Kalimantan Tengah",
}

# alias (huruf kecil) -> (wilayah, provinsi)
_LOOKUP: dict[str, tuple[str, str]] = {}
for _p in PROVINSI:
    _LOOKUP[_p.lower()] = (_p, _p)
for _a, _p in ALIAS_PROVINSI.items():
    _LOOKUP[_a.lower()] = (_p, _p)
for _k, _p in KOTA.items():
    _LOOKUP[_k.lower()] = (_k, _p)

# urut dari yang terpanjang supaya "Aceh Barat" menang atas "Aceh"
_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(_LOOKUP, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def find_region(text: str) -> tuple[str | None, str | None]:
    """Kembalikan (wilayah, provinsi) pertama yang ditemukan di teks, atau (None, None)."""
    m = _PATTERN.search(text or "")
    if not m:
        return None, None
    return _LOOKUP[m.group(1).lower()]
