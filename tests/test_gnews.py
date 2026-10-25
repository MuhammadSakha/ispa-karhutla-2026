from ispa import gnews

GN = "https://news.google.com/rss/articles/CBMiABC?oc=5"


def test_url_non_google_dilewati():
    assert gnews.resolve_url("https://www.antaranews.com/berita/1") == (
        "https://www.antaranews.com/berita/1",
        gnews.OK,
    )


def test_decode_berhasil():
    fake = lambda u, interval=1: {"status": True, "decoded_url": "https://kompas.com/a"}
    assert gnews.resolve_url(GN, decoder=fake) == ("https://kompas.com/a", gnews.OK)


def test_decode_status_false():
    fake = lambda u, interval=1: {"status": False, "message": "x"}
    assert gnews.resolve_url(GN, decoder=fake) == (None, gnews.REDIRECT_BELUM_DIRESOLVE)


def test_decode_exception():
    def fake(u, interval=1):
        raise RuntimeError("boom")

    assert gnews.resolve_url(GN, decoder=fake) == (None, gnews.REDIRECT_BELUM_DIRESOLVE)


def test_resolve_banyak_memberi_jeda_hanya_untuk_google():
    jeda = []
    fake = lambda u, interval=1: {"status": True, "decoded_url": "https://x.id/a"}
    g2, g3 = GN.replace("CBMiABC", "DUA"), GN.replace("CBMiABC", "TIGA")
    urls = [GN, "https://a.com/1", g2, g3]
    hasil = gnews.resolve_banyak(urls, decoder=fake, jeda=2.0, sleep=jeda.append)
    assert [s for _, s in hasil] == [gnews.OK] * 4
    assert jeda == [2.0, 2.0]  # decode pertama tanpa jeda, URL non-google tanpa jeda


def test_url_duplikat_hanya_di_decode_sekali():
    panggilan = []

    def fake(u, interval=1):
        panggilan.append(u)
        return {"status": True, "decoded_url": "https://x.id/a"}

    gnews.resolve_banyak([GN, GN, GN], decoder=fake, jeda=0, sleep=lambda s: None)
    assert panggilan == [GN]


def test_klasifikasi():
    k = gnews.klasifikasi_fetch
    assert k(http_status=403) == gnews.HTTP_403
    assert k(http_status=404) == gnews.HTTP_404
    assert k(http_status=429) == gnews.HTTP_429
    assert k(http_status=500) == gnews.HTTP_LAIN
    assert k(galat=TimeoutError()) == gnews.TIMEOUT
    assert k(galat=ValueError()) == gnews.ERROR_LAIN
    assert k(http_status=200, teks="", url="https://a.com/x") == gnews.TEKS_KOSONG
    assert k(http_status=200, teks="", url="https://www.kompas.id/x") == gnews.PAYWALL
    assert k(http_status=200, teks="pendek", url="https://www.kompas.id/x") == gnews.PAYWALL
    assert k(http_status=200, teks="a" * 400, url="https://www.kompas.id/x") == gnews.OK
    assert k(http_status=200, teks="pendek", url="https://a.com/x") == gnews.OK


def test_is_google_host():
    assert gnews.is_google_host("https://news.google.com/x")
    assert gnews.is_google_host("https://consent.google.com/x")
    assert not gnews.is_google_host("https://www.kompas.com/x")
    assert not gnews.is_google_host("https://notgoogle.com/x")


def test_cache_dipakai_dan_hanya_sukses_disimpan(tmp_path):
    cache = tmp_path / "c" / "gn.json"
    panggilan = []

    def fake(u, interval=1):
        panggilan.append(u)
        return {"status": True, "decoded_url": "https://a.id/1"} if u == GN else {"status": False}

    gagal = "https://news.google.com/rss/articles/GAGAL?oc=5"
    h1 = gnews.resolve_banyak([GN, gagal], decoder=fake, jeda=0, sleep=lambda s: None, cache_path=cache)
    assert h1 == [("https://a.id/1", gnews.OK), (None, gnews.REDIRECT_BELUM_DIRESOLVE)]
    assert cache.exists()

    panggilan.clear()
    h2 = gnews.resolve_banyak([GN, gagal], decoder=fake, jeda=0, sleep=lambda s: None, cache_path=cache)
    assert h2[0] == ("https://a.id/1", gnews.OK)
    assert panggilan == [gagal]  # yang sukses tidak di-decode ulang, yang gagal dicoba lagi


def test_tanpa_decoder_tidak_tidur():
    tidur = []
    # decoder=None dan paket tidak terpasang di lingkungan uji -> status decoder_belum_terpasang
    import builtins

    asli = builtins.__import__

    def tolak(nama, *a, **k):
        if nama == "googlenewsdecoder":
            raise ModuleNotFoundError("No module named 'googlenewsdecoder'", name="googlenewsdecoder")
        return asli(nama, *a, **k)

    builtins.__import__ = tolak
    try:
        h = gnews.resolve_banyak([GN, GN], jeda=5, sleep=tidur.append)
    finally:
        builtins.__import__ = asli
    assert [s for _, s in h] == [gnews.DECODER_BELUM_TERPASANG] * 2
    assert tidur == []


def _import_gagal(exc):
    import builtins

    asli = builtins.__import__

    def tolak(nama, *a, **k):
        if nama == "googlenewsdecoder":
            raise exc
        return asli(nama, *a, **k)

    builtins.__import__ = tolak
    try:
        return gnews.resolve_url(GN)
    finally:
        builtins.__import__ = asli


def test_import_error_lain_bukan_belum_terpasang():
    # kasus nyata: paket ada, tetapi backend selectolax usang -> ImportError biasa
    h = _import_gagal(ImportError("Modest backend is deprecated since selectolax 1.0"))
    assert h == (None, gnews.DECODER_GAGAL_DIMUAT)


def test_dependensi_hilang_bukan_belum_terpasang():
    # paket ada, tetapi salah satu dependensinya tidak ada
    h = _import_gagal(ModuleNotFoundError("No module named 'selectolax'", name="selectolax"))
    assert h == (None, gnews.DECODER_GAGAL_DIMUAT)