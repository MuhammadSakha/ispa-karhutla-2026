import pandas as pd

from ispa.extract import extract_facts, parse_article, parse_id_date, to_number
from ispa.regions import find_region
from ispa import analyze


def test_to_number():
    assert to_number("11.276") == 11276
    assert to_number("78,1") == 78.1
    assert to_number("174", "ribu") == 174000
    assert to_number("1,2", "juta") == 1_200_000
    assert to_number("251") == 251


def test_find_region():
    assert find_region("Kasus di Natuna naik") == ("Natuna", "Kepulauan Riau")
    assert find_region("Dinkes Sumsel mencatat") == ("Sumatera Selatan", "Sumatera Selatan")
    assert find_region("Puskesmas di Aceh Barat") == ("Aceh Barat", "Aceh")  # terpanjang menang
    assert find_region("tidak ada wilayah") == (None, None)


def test_parse_id_date():
    assert parse_id_date("Kamis, 03 Sep 2026 13:30 WIB") == "2026-09-03"
    assert parse_id_date("Selasa, 20 Oktober 2026 - 12:19") == "2026-10-20"
    assert parse_id_date("27 August 2026, 07:25") == "2026-08-27"
    assert parse_id_date("2026-08-04T10:00:00+07:00") == "2026-08-04"


def _by_value(facts, v):
    return [f for f in facts if f["nilai"] == v]


def test_kalsel_mingguan():
    teks = ("Kasus ISPA menunjukkan tren meningkat dari pekan ke pekan, yakni 5.319 kasus pada "
            "minggu ke-28, 6.460 kasus pada minggu ke-29, dan 7.617 kasus pada minggu ke-30. "
            "Angka kasus ISPA di provinsi tersebut naik menjadi 36.196 kasus pada pekan 28 hingga 32 tahun 2026.")
    f = extract_facts(teks, "Kasus ISPA di Kalimantan Selatan Terus Meningkat")
    a = _by_value(f, 5319)[0]
    assert a["jenis"] == "mingguan" and a["periode"].lower() == "minggu ke-28"
    assert a["provinsi"] == "Kalimantan Selatan"
    assert _by_value(f, 6460)[0]["periode"].lower() == "minggu ke-29"
    assert _by_value(f, 36196)[0]["jenis"] == "kumulatif"


def test_rentang_minggu_dengan_strip():
    f = extract_facts("Total kasus ISPA mencapai 9.000 kasus pada minggu ke-28-32.", "ISPA Riau")
    assert f[0]["jenis"] == "kumulatif"


def test_dari_menjadi_dan_persen():
    teks = ("Kasus ISPA di Kalimantan Tengah meningkat dari 402 kasus menjadi 716 kasus dalam satu "
            "pekan, kenaikan sebesar 78,1 persen.")
    f = extract_facts(teks, "")
    assert _by_value(f, 402)[0]["peran"] == "awal"
    assert _by_value(f, 716)[0]["peran"] == "akhir"
    assert _by_value(f, 78.1)[0]["satuan"] == "persen"


def test_judul_tanpa_satuan_dan_skala():
    f = extract_facts("", "Kasus ISPA di Palangka Raya Naik Jadi 11.276, Kabut Asap Karhutla")
    assert _by_value(f, 11276)[0]["wilayah"] == "Palangka Raya"
    g = extract_facts("", "Imbas Karhutla! 174 Ribu Warga Terjangkit ISPA, 40 Ribu Balita!")
    assert {x["nilai"] for x in g} == {174000, 40000}


def test_terpapar_bukan_kasus():
    f = extract_facts("", "Lebih dari 3 Juta Warga Terpapar Asap Karhutla, Kasus ISPA Melonjak")
    assert all(x["nilai"] != 3_000_000 for x in f)


def test_kalimat_tanpa_ispa_diabaikan():
    assert extract_facts("Terdapat 500 kasus demam berdarah di Riau.", "Demam berdarah") == []


def test_wilayah_konteks_dan_noise():
    teks = ("Dinkes Kalimantan Selatan mencatat kasus ISPA terus naik. "
            "Total ISPA mencapai 8.458 kasus pada minggu ke-32. Ada 11 puskesmas siaga untuk ISPA.")
    f = extract_facts(teks, "")
    x = _by_value(f, 8458)[0]
    assert x["provinsi"] == "Kalimantan Selatan" and x["wilayah_dari"] == "konteks"
    assert _by_value(f, 11) == []  # 11 puskesmas bukan kasus


def test_parse_article_fallback_bs4():
    html = """<html><head><title>X</title><meta property="og:title" content="Judul ISPA Riau">
    <meta property="article:published_time" content="2026-09-01T10:00:00+07:00"></head>
    <body><nav>menu</nav><p>Kasus ISPA di Riau mencapai 1.377 kasus selama 1 hingga 19 Agustus 2026 menurut Kemenkes.</p>
    <p>pendek</p></body></html>"""
    a = parse_article(html, "https://www.contoh.id/a")
    assert a["judul"] == "Judul ISPA Riau" and a["tanggal_terbit"] == "2026-09-01"
    assert a["sumber"] == "contoh.id" and "1.377" in a["teks"] and "pendek" not in a["teks"]


def test_analyze_seed():
    df = analyze.load_facts("data/seed_fakta_ispa.csv")
    w = analyze.weekly_series(df, "Kalimantan Selatan")
    assert list(w["minggu"]) == [28, 29, 30, 31, 32]
    assert w["nilai"].iloc[-1] == 8458
    s = analyze.provinsi_summary(df)
    assert s.index[0].startswith("Nasional")
    assert not analyze.clean_facts(df).empty
    a = pd.DataFrame({"p": list("abcde"), "kasus": [1, 2, 3, 4, 5]})
    b = pd.DataFrame({"p": list("abcde"), "hotspot": [10, 20, 30, 40, 50]})
    assert abs(analyze.correlate(a, b, ["p"], "kasus", "hotspot") - 1.0) < 1e-9
    
    
def test_minggu_epidemiologi():
    f = extract_facts("Kasus ISPA di Kalimantan Selatan meningkat dari 3.509 kasus pada minggu epidemiologi ke-39 menjadi 3.875 kasus pada minggu ke-40.", "")
    assert _by_value(f, 3509)[0]["periode"].lower() == "minggu epidemiologi ke-39"
    assert _by_value(f, 3875)[0]["periode"].lower() == "minggu ke-40"
    assert _by_value(f, 3509)[0]["jenis"] == "mingguan"
    
def test_selama_bulan_bukan_kumulatif():
    f = extract_facts("Dinkes Sumatera Utara mencatat sebanyak 89.638 kasus ISPA selama September 2026.", "")
    assert _by_value(f, 89638)[0]["jenis"] == "bulanan"


def test_rentang_bulan_dengan_strip_kumulatif():
    f = extract_facts("Secara kumulatif ada 333.470 kasus ISPA pada 18 Agustus - 21 Oktober dari 7 provinsi.", "")
    assert _by_value(f, 333470)[0]["jenis"] == "kumulatif"
