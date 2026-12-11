"""Analisis & visualisasi tabel fakta ISPA."""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import MaxNLocator

WEEK_NUM = r"(?:minggu|pekan)\s+(?:epidemiologi\s+)?(?:ke-?\s*)?(\d+)"


def load_facts(*paths: str | Path) -> pd.DataFrame:
    """Gabungkan satu atau lebih CSV fakta (mis. seed manual + hasil scraping)."""
    frames = [pd.read_csv(p, parse_dates=["tanggal_terbit"]) for p in paths if Path(p).exists()]
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    return df.drop_duplicates(["url", "nilai", "satuan", "periode", "wilayah"]).reset_index(drop=True)


def clean_facts(df: pd.DataFrame, min_skor: int = 3, max_kasus: float = 5e7) -> pd.DataFrame:
    """Buang baris yang kemungkinan noise: skor rendah, nilai tak masuk akal, bukan angka kasus."""
    out = df.copy()
    out = out[out["skor"] >= min_skor]
    kasus = out["satuan"].isin(["kasus", "penderita", "pasien", "balita", "warga", "orang"])
    out = out[(kasus & (out["nilai"] >= 1) & (out["nilai"] <= max_kasus)) | (out["satuan"] == "persen")]
    return out.reset_index(drop=True)


def provinsi_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Per provinsi: jumlah sumber, nilai kumulatif terbesar & terbaru (hanya satuan 'kasus')."""
    k = df[(df["satuan"] == "kasus") & (df["jenis"] == "kumulatif") & df["provinsi"].notna()]
    g = k.sort_values("tanggal_terbit").groupby("provinsi")
    return pd.DataFrame({
        "n_sumber": g["url"].nunique(),
        "kumulatif_terbesar": g["nilai"].max(),
        "kumulatif_terbaru": g["nilai"].last(),
        "tanggal_terbaru": g["tanggal_terbit"].max(),
    }).sort_values("kumulatif_terbesar", ascending=False)


def weekly_series(df: pd.DataFrame, provinsi: str | None = None) -> pd.DataFrame:
    """Deret mingguan (kolom `minggu`, `nilai`) dari baris berjenis 'mingguan'."""
    w = df[(df["jenis"] == "mingguan") & (df["satuan"] == "kasus")].copy()
    w["minggu"] = pd.to_numeric(w["periode"].str.extract(WEEK_NUM, expand=False), errors="coerce")
    w = w.dropna(subset=["minggu"])
    if provinsi:
        w = w[w["provinsi"] == provinsi]
    return (w.sort_values("minggu")
             .drop_duplicates(["provinsi", "minggu"], keep="last")[["provinsi", "minggu", "nilai", "url"]]
             .reset_index(drop=True))


def media_timeline(articles: pd.DataFrame, freq: str = "W") -> pd.Series:
    """Jumlah artikel per minggu: proxy perhatian media terhadap isu ISPA-karhutla."""
    s = pd.to_datetime(articles["tanggal_terbit"], errors="coerce").dropna()
    return s.dt.to_period(freq).value_counts().sort_index()


def correlate(a: pd.DataFrame, b: pd.DataFrame, on: list[str], col_a: str, col_b: str,
              method: str = "spearman") -> float:
    """Korelasi dua tabel (mis. kasus ISPA vs titik panas) setelah digabung pada kolom `on`."""
    m = a.merge(b, on=on, how="inner")
    return float(m[col_a].corr(m[col_b], method=method)) if len(m) >= 3 else float("nan")


# ------------------------------------------------------------------ grafik (matplotlib)
def plot_weekly(df: pd.DataFrame, provinsi: str, ax=None):
    s = weekly_series(df, provinsi)
    ax = ax or plt.subplots(figsize=(8, 4))[1]
    ax.plot(s["minggu"], s["nilai"], marker="o")
    for x, y in zip(s["minggu"], s["nilai"]):
        ax.annotate(f"{int(y):,}".replace(",", "."), (x, y), textcoords="offset points",
                    xytext=(0, 7), ha="center", fontsize=8)
    ax.set(title=f"Kasus ISPA mingguan - {provinsi}", xlabel="Minggu epidemiologi",
           ylabel="Kasus")
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(alpha=.3)
    return ax


def plot_provinsi(df: pd.DataFrame, top: int = 10, ax=None):
    s = provinsi_summary(df)
    s = s[~s.index.str.startswith("Nasional")]["kumulatif_terbesar"].head(top).sort_values()
    ax = ax or plt.subplots(figsize=(8, 4))[1]
    s.plot.barh(ax=ax)
    ax.set(title="ISPA kumulatif terbesar per provinsi\n(periode tiap sumber berbeda!)",
           xlabel="Kasus", ylabel="")
    ax.grid(axis="x", alpha=.3)
    return ax


def plot_nasional(df: pd.DataFrame, ax=None):
    """Kumulatif Kemenkes (tujuh provinsi terdampak) menurut tanggal terbit laporan."""
    n = df[df["provinsi"].fillna("").str.startswith("Nasional") & (df["satuan"] == "kasus")
           & (df["jenis"] == "kumulatif")].sort_values("tanggal_terbit")
    ax = ax or plt.subplots(figsize=(8, 4))[1]
    ax.plot(n["tanggal_terbit"], n["nilai"], marker="o")
    ax.set(title="Laporan kumulatif Kemenkes\n(7 provinsi terdampak)", ylabel="Kasus", xlabel="")
    ax.grid(alpha=.3)
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    return ax


def interactive_weekly(df: pd.DataFrame):
    """Versi interaktif (butuh plotly). Mengembalikan None bila plotly tidak terpasang."""
    try:
        import plotly.express as px
    except ImportError:
        return None
    w = weekly_series(df)
    return px.line(w, x="minggu", y="nilai", color="provinsi", markers=True,
                   title="Kasus ISPA mingguan per provinsi")


def export_excel(tables: dict[str, pd.DataFrame], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, t in tables.items():
            t.to_excel(xw, sheet_name=name[:31], index=not isinstance(t.index, pd.RangeIndex))
    return path
