from __future__ import annotations
import argparse
import logging
from pathlib import Path
import pandas as pd
from ispa import PoliteFetcher, build_facts, google_news_rss, load_url_list, scrape_articles

"""CLI: python main.py {discover|scrape|facts|all} [opsi]

Contoh:
  python main.py discover --query "ISPA karhutla" --days 60 --max 80
  python main.py scrape --workers 4
  python main.py facts
  python main.py all --query "ISPA kabut asap Kalimantan"
"""

RAW = Path("data/raw")
OUT = Path("data/processed")


def cmd_discover(a, fetcher: PoliteFetcher) -> pd.DataFrame:
    df = google_news_rss(fetcher, a.query, a.days, a.max)
    manual = Path("data/urls_manual.txt")
    if manual.exists():
        df = pd.concat([df, load_url_list(manual)], ignore_index=True).drop_duplicates("url")
    RAW.mkdir(parents=True, exist_ok=True)
    df.to_csv(RAW / "urls.csv", index=False)
    print(f"{len(df)} URL ditemukan -> {RAW / 'urls.csv'}")
    return df


def cmd_scrape(a, fetcher: PoliteFetcher) -> pd.DataFrame:
    urls = pd.read_csv(RAW / "urls.csv")
    arts = scrape_articles(urls, fetcher, workers=a.workers)
    OUT.mkdir(parents=True, exist_ok=True)
    arts.to_csv(OUT / "artikel.csv", index=False)
    print(arts["status"].value_counts().to_string())
    return arts


def cmd_facts(a, fetcher: PoliteFetcher) -> pd.DataFrame:
    arts = pd.read_csv(OUT / "artikel.csv").fillna("")
    facts = build_facts(arts)
    facts.to_csv(OUT / "fakta_ispa.csv", index=False)
    print(f"{len(facts)} fakta dari {len(arts)} artikel -> {OUT / 'fakta_ispa.csv'}")
    return facts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("perintah", choices=["discover", "scrape", "facts", "all"])
    ap.add_argument("--query", default="ISPA karhutla")
    ap.add_argument("--days", type=int, default=90, help="rentang hari berita (RSS)")
    ap.add_argument("--max", type=int, default=100, help="maksimum artikel dari RSS")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--delay", type=float, default=1.5, help="jeda minimum antar request per domain (detik)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s")
    fetcher = PoliteFetcher(min_delay=a.delay)
    steps = {"discover": [cmd_discover], "scrape": [cmd_scrape], "facts": [cmd_facts],
             "all": [cmd_discover, cmd_scrape, cmd_facts]}[a.perintah]
    for step in steps:
        step(a, fetcher)


if __name__ == "__main__":
    main()
