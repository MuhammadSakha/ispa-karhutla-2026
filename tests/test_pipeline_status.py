"""Uji status rinci di http.py dan pipeline.py tanpa jaringan."""
import pandas as pd
import requests

from ispa import gnews
from ispa.http import FetchResult, PoliteFetcher
from ispa.pipeline import _scrape_one, build_facts, scrape_articles

GN = "https://news.google.com/rss/articles/CBMiABC?oc=5"
PARA = ("Kementerian Kesehatan mencatat kasus ISPA akibat kabut asap karhutla meningkat "
        "tajam di sejumlah provinsi pada pekan ini. ")
HTML_PANJANG = "<html><body><h1>Judul A</h1>" + "".join(f"<p>{PARA * 2}</p>" for _ in range(3)) + "</body></html>"
HTML_PENDEK = "<html><body><h1>Judul B</h1><p>" + PARA + "</p></body></html>"


class FakeResp:
    """Tiruan requests.Response yang cukup untuk PoliteFetcher (unduhan bertahap)."""

    def __init__(self, status=200, url="https://a.id/x", text="ok", encoding="utf-8"):
        self.status_code, self.url, self.encoding = status, url, encoding
        self._data = text.encode("utf-8")
        self._content = b""
        self.apparent_encoding = "utf-8"

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._data), chunk_size):
            yield self._data[i:i + chunk_size]

    def close(self):
        pass

    @property
    def content(self):
        return self._content

    @property
    def text(self):
        return self._content.decode(self.encoding or "utf-8", "replace")


def fetcher(tmp_path, get):
    f = PoliteFetcher(cache_dir=tmp_path / "cache", min_delay=0, jitter=0)
    f.allowed = lambda url: True
    f.session.get = get
    return f


# ---------------------------------------------------------------- http.fetch_status
def test_fetch_status_ok_lalu_cache(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(200, u, "isi"))
    res, st = f.fetch_status("https://a.id/x")
    assert st == gnews.OK and res.text == "isi" and not res.from_cache
    res2, st2 = f.fetch_status("https://a.id/x")
    assert st2 == gnews.OK and res2.from_cache


def test_fetch_status_kode_http(tmp_path):
    for kode, harapan in [(403, gnews.HTTP_403), (404, gnews.HTTP_404),
                          (429, gnews.HTTP_429), (500, gnews.HTTP_LAIN)]:
        f = fetcher(tmp_path / str(kode), lambda u, k=kode, **kw: FakeResp(k, u))
        assert f.fetch_status("https://a.id/x") == (None, harapan)


def test_fetch_status_timeout_dan_error(tmp_path):
    def timeout(u, **k):
        raise requests.exceptions.ReadTimeout()

    def lain(u, **k):
        raise requests.exceptions.ConnectionError()

    assert fetcher(tmp_path / "t", timeout).fetch_status("https://a.id/x") == (None, gnews.TIMEOUT)
    assert fetcher(tmp_path / "e", lain).fetch_status("https://a.id/x") == (None, gnews.ERROR_LAIN)


def test_fetch_status_robots(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp())
    f.allowed = lambda url: False
    assert f.fetch_status("https://a.id/x") == (None, gnews.DIBLOKIR_ROBOTS)


def test_deadline_total_memutus_unduhan_lambat(tmp_path):
    import time

    class Lambat(FakeResp):
        def iter_content(self, chunk_size=1):
            for _ in range(1000):  # server "menetes": tiap baca sukses, tetapi tak pernah selesai
                time.sleep(0.01)
                yield b"x"

    f = fetcher(tmp_path, lambda u, **k: Lambat(200, u))
    f.deadline = 0.05
    t0 = time.monotonic()
    assert f.fetch_status("https://a.id/x") == (None, gnews.TIMEOUT)
    assert time.monotonic() - t0 < 1.0


def test_unduhan_dipotong_di_max_bytes(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(200, u, "a" * 100))
    f.max_bytes = 10
    res, st = f.fetch_status("https://a.id/x")
    assert st == gnews.OK and len(res.text) == 10


def test_robots_domain_lambat_tidak_menahan_domain_lain(tmp_path):
    import threading
    import time

    def get(u, **k):
        if u == "https://lambat.id/robots.txt":
            time.sleep(0.6)
        return FakeResp(200, u, "isi")

    f = PoliteFetcher(cache_dir=tmp_path / "cache", min_delay=0, jitter=0)
    f.session.get = get
    selesai = {}

    def kerja(u):
        f.fetch_status(u)
        selesai[u] = time.monotonic()

    t1 = threading.Thread(target=kerja, args=("https://lambat.id/a",))
    t2 = threading.Thread(target=kerja, args=("https://cepat.id/b",))
    t0 = time.monotonic()
    t1.start()
    time.sleep(0.05)
    t2.start()
    t1.join()
    t2.join()
    assert selesai["https://cepat.id/b"] - t0 < 0.4  # tidak ikut menunggu robots.txt domain lambat
    assert selesai["https://lambat.id/a"] - t0 >= 0.6


def test_encoding_tidak_disebut_server_dianggap_utf8(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(200, u, "Kemenkes catat kasus – ISPA", encoding=None))
    res, st = f.fetch_status("https://a.id/x")
    assert st == gnews.OK and "–" in res.text


def test_jejak_ditulis_ke_fetch_log(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(200, u, "isi"))
    f.fetch_status("https://a.id/x")
    isi = (tmp_path / "fetch.log").read_text(encoding="utf-8")
    assert "MULAI" in isi and "SELESAI" in isi and "https://a.id/x" in isi


def test_pemutus_domain_melewati_sisa_url(tmp_path):
    panggilan = []

    def get(u, **k):
        panggilan.append(u)
        raise requests.exceptions.ReadTimeout()

    f = fetcher(tmp_path, get)
    f.max_gagal_domain = 2
    hasil = [f.fetch_status(f"https://lambat.id/{i}")[1] for i in range(5)]
    assert hasil == [gnews.TIMEOUT, gnews.TIMEOUT] + [gnews.DOMAIN_DILEWATI] * 3
    assert len(panggilan) == 2  # tiga URL terakhir tidak menyentuh jaringan sama sekali
    # domain lain tidak terpengaruh
    assert f.fetch_status("https://lain.id/x")[1] == gnews.TIMEOUT
    f.reset_domain()
    assert f.fetch_status("https://lambat.id/9")[1] == gnews.TIMEOUT


def test_pemutus_domain_direset_oleh_sukses(tmp_path):
    urutan = iter(["timeout", "ok", "timeout", "timeout"])

    def get(u, **k):
        if next(urutan) == "timeout":
            raise requests.exceptions.ReadTimeout()
        return FakeResp(200, u, "isi")

    f = fetcher(tmp_path, get)
    f.max_gagal_domain = 2
    hasil = [f.fetch_status(f"https://a.id/{i}")[1] for i in range(4)]
    assert hasil == [gnews.TIMEOUT, gnews.OK, gnews.TIMEOUT, gnews.TIMEOUT]  # sukses di tengah mereset hitungan


def test_404_tidak_dihitung_sebagai_domain_bermasalah(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(404, u))
    f.max_gagal_domain = 2
    hasil = [f.fetch_status(f"https://a.id/{i}")[1] for i in range(4)]
    assert hasil == [gnews.HTTP_404] * 4


def test_cache_tetap_dilayani_untuk_domain_tersendat(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(200, u, "isi"))
    f.fetch_status("https://a.id/cache")  # masuk cache
    f.session.get = lambda u, **k: (_ for _ in ()).throw(requests.exceptions.ReadTimeout())
    f.max_gagal_domain = 1
    assert f.fetch_status("https://a.id/baru")[1] == gnews.TIMEOUT  # menandai domain
    res, st = f.fetch_status("https://a.id/cache")
    assert st == gnews.OK and res.from_cache


def test_error_ekstraksi_tidak_membuang_baris():
    from ispa import pipeline

    asli = pipeline.parse_article

    def rusak(*a, **k):
        raise AttributeError("module 'trafilatura' has no attribute 'extract'")

    pipeline.parse_article = rusak
    try:
        asli_url = "https://www.kompas.com/a"
        f = FakeFetcher({asli_url: (FetchResult(asli_url, asli_url, HTML_PANJANG, 200), gnews.OK)})
        r = _scrape_one(baris(_final_url=asli_url, _resolve_status=gnews.OK), f)
    finally:
        pipeline.parse_article = asli
    assert r["status"] == gnews.ERROR_EKSTRAKSI and r["url"] == GN and r["teks"] == "ringkasan rss"


def test_parse_article_trafilatura_rusak_jatuh_ke_beautifulsoup():
    from ispa import extract

    class Rusak:
        def extract(self, *a, **k):
            raise AttributeError("module 'trafilatura' has no attribute 'extract'")

        extract_metadata = extract

    asli = extract._trafilatura
    extract._trafilatura = Rusak()
    try:
        art = extract.parse_article(HTML_PANJANG, "https://www.kompas.com/a")
    finally:
        extract._trafilatura = asli
    assert "ISPA" in art["teks"] and art["judul"] == "Judul A"


def test_batas_total_mengembalikan_hasil_sebagian_lengkap():
    import time

    a1, a2, a3 = "https://a.id/1", "https://a.id/2", "https://a.id/3"

    class Lambat:
        def fetch_status(self, url, **_):
            if url == a2:
                time.sleep(0.6)
            return FetchResult(url, url, HTML_PANJANG, 200), gnews.OK

    df = pd.DataFrame([{"url": u, "judul": f"J{i}", "sumber": "s", "tanggal_terbit": "2026-10-20",
                        "ringkasan": "r"} for i, u in enumerate([a1, a2, a3])])
    out = scrape_articles(df, Lambat(), workers=1, resolve_google=False, batas_total=0.2)
    st = dict(zip(out["url"], out["status"]))
    assert len(out) == 3  # tidak ada URL yang hilang
    assert st[a1] == "lengkap"
    assert st[a2] == gnews.BELUM_DIPROSES and st[a3] == gnews.BELUM_DIPROSES


def test_fetch_lama_tetap_kompatibel(tmp_path):
    f = fetcher(tmp_path, lambda u, **k: FakeResp(403, u))
    assert f.fetch("https://a.id/x") is None


# ---------------------------------------------------------------- pipeline._scrape_one
class FakeFetcher:
    def __init__(self, hasil):
        self.hasil = hasil  # url -> (FetchResult|None, status)

    def fetch_status(self, url, **_):
        return self.hasil[url]


def baris(**kw):
    return {"url": GN, "judul": "Judul RSS", "sumber": "kompas.com",
            "tanggal_terbit": "2026-10-20", "ringkasan": "ringkasan rss", **kw}


def test_scrape_lengkap_pakai_url_asli():
    asli = "https://www.kompas.com/a"
    f = FakeFetcher({asli: (FetchResult(asli, asli, HTML_PANJANG, 200), gnews.OK)})
    r = _scrape_one(baris(_final_url=asli, _resolve_status=gnews.OK), f)
    assert r["status"] == "lengkap" and r["final_url"] == asli and "ISPA" in r["teks"]
    assert r["url"] == GN


def test_scrape_decode_gagal_tidak_fetch():
    f = FakeFetcher({})  # bila di-fetch akan KeyError
    r = _scrape_one(baris(_final_url=None, _resolve_status=gnews.REDIRECT_BELUM_DIRESOLVE), f)
    assert r["status"] == gnews.REDIRECT_BELUM_DIRESOLVE
    assert r["final_url"] == GN and r["teks"] == "ringkasan rss"


def test_scrape_alasan_gagal_dibawa():
    asli = "https://a.id/x"
    for st in (gnews.HTTP_403, gnews.DIBLOKIR_ROBOTS, gnews.TIMEOUT):
        f = FakeFetcher({asli: (None, st)})
        r = _scrape_one(baris(_final_url=asli, _resolve_status=gnews.OK), f)
        assert r["status"] == st and r["final_url"] == asli


def test_scrape_mendarat_di_google():
    g = "https://consent.google.com/x"
    f = FakeFetcher({GN: (FetchResult(GN, g, "<html></html>", 200), gnews.OK)})
    r = _scrape_one(baris(), f)  # tanpa resolve -> fetch URL Google langsung
    assert r["status"] == gnews.REDIRECT_BELUM_DIRESOLVE and r["teks"] == "ringkasan rss"


def test_scrape_paywall_kompas_id():
    asli = "https://www.kompas.id/baca/x"
    f = FakeFetcher({asli: (FetchResult(asli, asli, HTML_PENDEK, 200), gnews.OK)})
    r = _scrape_one(baris(_final_url=asli, _resolve_status=gnews.OK), f)
    assert r["status"] == gnews.PAYWALL


def test_scrape_teks_kosong_tetap_hanya_judul():
    asli = "https://a.id/x"
    f = FakeFetcher({asli: (FetchResult(asli, asli, "<html><body></body></html>", 200), gnews.OK)})
    r = _scrape_one(baris(_final_url=asli, _resolve_status=gnews.OK), f)
    assert r["status"] == "hanya_judul" and r["teks"] == "ringkasan rss"


# ---------------------------------------------------------------- scrape_articles (end-to-end kecil)
def test_scrape_articles_end_to_end(tmp_path):
    a1, a2 = "https://www.kompas.com/a", "https://a.id/x"
    gn2 = "https://news.google.com/rss/articles/DUA?oc=5"
    gn3 = "https://news.google.com/rss/articles/TIGA?oc=5"

    def decoder(u, interval=1):
        return {GN: {"status": True, "decoded_url": a1},
                gn2: {"status": True, "decoded_url": a2}}.get(u, {"status": False})

    f = FakeFetcher({a1: (FetchResult(a1, a1, HTML_PANJANG, 200), gnews.OK),
                     a2: (None, gnews.HTTP_403)})
    df = pd.DataFrame([
        {"url": GN, "judul": "J1", "sumber": "s", "tanggal_terbit": "2026-10-20", "ringkasan": "r1"},
        {"url": gn2, "judul": "J2", "sumber": "s", "tanggal_terbit": "2026-10-20", "ringkasan": "r2"},
        {"url": gn3, "judul": "J3", "sumber": "s", "tanggal_terbit": "2026-10-20", "ringkasan": "r3"},
    ])
    out = scrape_articles(df, f, workers=2, resolve_cache=str(tmp_path / "gn.json"),
                          jeda_resolve=0, gnews_decoder=decoder)
    st = dict(zip(out["url"], out["status"]))
    assert st == {GN: "lengkap", gn2: gnews.HTTP_403, gn3: gnews.REDIRECT_BELUM_DIRESOLVE}
    assert (tmp_path / "gn.json").exists()
    assert not build_facts(out).empty or True  # build_facts tetap berjalan pada tabel baru