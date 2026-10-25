# Scraping & Analysis of ISPA Cases Linked to the 2026 Forest and Land Fires

Pipeline: **RSS/manual URLs → polite scraping → number extraction (regex + region gazetteer) → analysis & charts → Excel.**

This project collects figures on ISPA (acute respiratory infection) cases linked to the 2026 forest and
land fires (*karhutla*) from news media, extracts them automatically, cleans them, and presents them as
summaries, charts, and an Excel file.

> **Important:** the figures come from news reports quoting the Ministry of Health (Kemenkes) and
> provincial/local health offices (Dinkes), not from raw official data. Results are **indicative only**
> and must be verified against the original sources before being used in any report.

## Setup (VS Code)

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Open this folder in VS Code → open `analisis_ispa_karhutla.ipynb` → select the `.venv` kernel.

## Usage

- **Notebook:** run the cells in order. Set `JALANKAN_SCRAPING = True` to access the internet.
  When `False`, the notebook uses the seed data only.
- **Terminal:** `python main.py all --query "ISPA karhutla" --days 60`
  (or stage by stage: `discover`, `scrape`, `facts`).
- **Tests:** `pytest -q`

## Workflow

1. **Discovery.** A list of news articles from Google News RSS (keyword `ISPA karhutla`) plus manual URLs.
2. **Scraping.** Articles are downloaded while respecting `robots.txt`, with per-domain delays,
   retry + backoff, and a disk cache, so re-running does not burden the servers.
3. **Fact extraction.** Every number in a sentence that mentions ISPA is recorded together with its
   region, period, type (daily/weekly/monthly/cumulative), and a confidence score.
4. **Merging & cleaning.** Scraped results are merged with the seed data, then cleaned.
5. **Analysis & visualization.** Per-province summary, weekly trend, province comparison, and an
   interactive chart (optional, requires plotly).
6. **Correlation with hotspots** (optional) when `data/external/hotspot.csv` is available.
7. **Export** to Excel.

## Structure

| Path | Contents |
|---|---|
| `ispa/http.py` | Fetcher: robots.txt, retry+backoff, per-domain delay, disk cache |
| `ispa/discover.py` | Google News RSS + manual URL list |
| `ispa/gnews.py` | Handling of Google News links (redirects) |
| `ispa/extract.py` | Article parsing, Indonesian-format numbers (`11.276`, `174 ribu`, `78,1 persen`), period, type |
| `ispa/regions.py` | Province/city gazetteer (add your own entries in `KOTA`) |
| `ispa/pipeline.py` | Parallel scraping & facts table |
| `ispa/analyze.py` | Cleaning, summaries, charts, correlation, Excel export |
| `tests/` | Tests for extraction, Google News handling, and pipeline status |
| `data/seed_fakta_ispa.csv` | Initial figures recorded manually from news (with source URLs) |
| `data/urls_manual.txt` | Paste official article/press release URLs here |
| `data/external/hotspot_contoh.csv` | Sample format for per-province hotspot data |
| `analisis_ispa_karhutla.ipynb` | Main notebook |
| `main.py` | Command-line interface (`discover`, `scrape`, `facts`, `all`) |

## Output

| File | Contents |
|---|---|
| `data/processed/fakta_ispa.csv` | Automatically extracted facts |
| `data/processed/artikel.csv` | Scraped articles (not included in the repository, see the copyright section) |
| `data/processed/ispa_karhutla.xlsx` | Clean facts, province summary, and weekly series |
| `data/processed/grafik_ispa.png` | Summary chart |

## Important notes

- Automatically extracted results are **candidates**: check the `skor`, `wilayah_dari`, and `kalimat`
  columns, then verify against the source.
- Google News RSS links are often redirects; if they cannot be resolved, only the title + summary are
  used (status `hanya_judul`). For the full text, add the publisher's URL directly to
  `data/urls_manual.txt`.
- Respect robots.txt and each site's terms. The fetcher already checks robots.txt and applies delays;
  do not disable these for news sites.

## Data quality

Extraction from news text is error-prone. The notebook includes an additional cleaning cell that handles:

- **Inconsistent type labels**, e.g. the same number labeled both cumulative and monthly.
- **Non-ISPA numbers** (e.g. pneumonia cases in the same sentence) being read as ISPA.
- **Population subsets** (toddlers, specific age groups) being read as general figures.
- **Wrong regional scope**: a mayor's or regent's statement read as a province-level figure, and
  national figures attributed to a single province.
- **Missing or wrong periods**, so not every fact can be placed in a time series.
- **Figures that are not comparable across sources**: some are cumulative, weekly, or monthly, with
  different data dates and definitions.

Suspicious rows are flagged with a reason (`perlu_cek`, "needs checking") and must be verified manually
against the source article.

## Limitations

- The number of provinces and sources is limited, so the correlation with hotspots is only indicative.
- ISPA has many causes other than fire smoke, including seasonal effects.
- Some articles are read only by title or are truncated, so their figures may be missed.

## Copyright

This repository stores only figures and short sentences for verification. The full text of scraped
articles (`data/processed/artikel.csv`) is not included. Cite the original sources (the `url` column)
and comply with each site's terms.
