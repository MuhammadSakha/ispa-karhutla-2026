# Scraping & Analisis ISPA Akibat Karhutla 2026

Pipeline: **RSS/URL manual → scraping sopan → ekstraksi angka (regex + gazetteer wilayah) → analisis & grafik → Excel.**

Proyek ini mengumpulkan angka kasus ISPA terkait kebakaran hutan dan lahan (karhutla) 2026 dari berita
media, mengekstraknya secara otomatis, membersihkannya, lalu menyajikannya dalam ringkasan, grafik, dan
file Excel.

> **Penting:** angka berasal dari berita yang mengutip Kemenkes/Dinkes, bukan dari data resmi mentah.
> Hasilnya **indikatif** dan harus diverifikasi ke sumber aslinya sebelum dipakai di laporan.

## Setup (VS Code)

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Buka folder ini di VS Code → buka `analisis_ispa_karhutla.ipynb` → pilih kernel `.venv`.

## Cara pakai

- **Notebook:** jalankan sel berurutan. Ubah `JALANKAN_SCRAPING = True` untuk mengakses internet.
  Bila `False`, notebook hanya memakai data seed.
- **Terminal:** `python main.py all --query "ISPA karhutla" --days 60`
  (atau per tahap: `discover`, `scrape`, `facts`).
- **Tes:** `pytest -q`

## Alur kerja

1. **Discovery.** Daftar berita dari Google News RSS (kata kunci `ISPA karhutla`) ditambah URL manual.
2. **Scraping.** Unduh artikel dengan mematuhi `robots.txt`, jeda per domain, retry + backoff, dan cache
   disk, sehingga menjalankan ulang tidak membebani server.
3. **Ekstraksi fakta.** Setiap angka pada kalimat yang menyebut ISPA dicatat beserta wilayah, periode,
   jenis (harian/mingguan/bulanan/kumulatif), dan skor keyakinan.
4. **Penggabungan & pembersihan.** Hasil scraping digabung dengan data seed, lalu dibersihkan.
5. **Analisis & visualisasi.** Ringkasan per provinsi, tren mingguan, perbandingan provinsi, dan
   grafik interaktif (opsional, butuh plotly).
6. **Korelasi dengan titik panas** (opsional) bila `data/external/hotspot.csv` tersedia.
7. **Ekspor** ke Excel.

## Struktur

| Path | Isi |
|---|---|
| `ispa/http.py` | Fetcher: robots.txt, retry+backoff, jeda per domain, cache disk |
| `ispa/discover.py` | Google News RSS + daftar URL manual |
| `ispa/gnews.py` | Penanganan tautan Google News (redirect) |
| `ispa/extract.py` | Parsing artikel, angka Indonesia (`11.276`, `174 ribu`, `78,1 persen`), periode, jenis |
| `ispa/regions.py` | Gazetteer provinsi/kota (tambah sendiri di `KOTA`) |
| `ispa/pipeline.py` | Scraping paralel & tabel fakta |
| `ispa/analyze.py` | Pembersihan, ringkasan, grafik, korelasi, ekspor Excel |
| `tests/` | Tes untuk ekstraksi, Google News, dan status pipeline |
| `data/seed_fakta_ispa.csv` | Angka awal yang dicatat manual dari berita (ada URL sumber) |
| `data/urls_manual.txt` | Tempel URL artikel/siaran pers resmi di sini |
| `data/external/hotspot_contoh.csv` | Contoh format data titik panas per provinsi |
| `analisis_ispa_karhutla.ipynb` | Notebook utama |
| `main.py` | Antarmuka baris perintah (`discover`, `scrape`, `facts`, `all`) |

## Keluaran

| File | Isi |
|---|---|
| `data/processed/fakta_ispa.csv` | Fakta hasil ekstraksi otomatis |
| `data/processed/artikel.csv` | Hasil scraping artikel (tidak disertakan di repositori, lihat bagian hak cipta) |
| `data/processed/ispa_karhutla.xlsx` | Fakta bersih, ringkasan provinsi, dan deret mingguan |
| `data/processed/grafik_ispa.png` | Grafik ringkasan |

## Catatan penting

- Hasil ekstraksi otomatis adalah **kandidat**: cek kolom `skor`, `wilayah_dari`, dan `kalimat`, lalu
  verifikasi ke sumber.
- RSS Google News sering berupa redirect; bila tidak ter-resolve, hanya judul + ringkasan yang dipakai
  (status `hanya_judul`). Untuk teks lengkap, masukkan URL penerbit langsung ke `data/urls_manual.txt`.
- Patuhi robots.txt dan ketentuan situs. Fetcher sudah memeriksa robots.txt dan memberi jeda; jangan
  dimatikan untuk situs berita.

## Kualitas data

Ekstraksi dari teks berita rawan salah. Notebook memuat sel pembersihan tambahan untuk menangani:

- **Label jenis tidak konsisten**, misalnya angka yang sama berlabel kumulatif dan bulanan.
- **Angka non-ISPA** (mis. kasus pneumonia dalam kalimat yang sama) terbaca sebagai ISPA.
- **Subset populasi** (balita, kelompok usia) terbaca sebagai angka umum.
- **Cakupan wilayah keliru**: pernyataan wali kota/bupati terbaca sebagai angka provinsi, dan angka
  nasional bisa terbaca sebagai milik satu provinsi.
- **Periode kosong atau salah**, sehingga tidak semua fakta bisa masuk deret waktu.
- **Angka tidak sebanding antarsumber**: ada yang kumulatif, mingguan, atau bulanan, dengan tanggal data
  dan definisi berbeda.

Baris yang dicurigai ditandai beserta alasannya (`perlu_cek`) dan perlu dicocokkan manual dengan artikel
sumber.

## Keterbatasan

- Jumlah provinsi dan sumber terbatas, jadi korelasi dengan titik panas hanya bersifat indikatif.
- ISPA punya banyak penyebab selain asap karhutla, termasuk faktor musiman.
- Sebagian artikel hanya terbaca judulnya atau terpotong, sehingga angkanya bisa terlewat.

## Hak cipta

Repositori ini hanya menyimpan angka dan kalimat pendek untuk verifikasi. Teks lengkap artikel hasil
scraping (`data/processed/artikel.csv`) tidak disertakan. Kutip sumber asli (kolom `url`) dan patuhi
ketentuan masing-masing situs.