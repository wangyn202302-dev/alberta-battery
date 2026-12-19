"""Download hourly Alberta pool prices from AESO's public ETS report.

Usage: python src/fetch_prices.py 2025-01-01 2026-12-09
Writes data/pool_price.csv with columns: time, price, demand_mw
(time = start of the hour, Mountain time; AESO's "HE 01" = hour ending 1am = 00:00-01:00).
"""
import io
import sys
import time
from datetime import date, timedelta

import pandas as pd
import requests

URL = "http://ets.aeso.ca/ets_web/ip/Market/Reports/HistoricalPoolPriceReportServlet"


def fetch_chunk(start: date, end: date) -> pd.DataFrame:
    params = {
        "beginDate": start.strftime("%m%d%Y"),
        # AESO's endDate is exclusive, so ask for one extra day to include `end` itself.
        "endDate": (end + timedelta(days=1)).strftime("%m%d%Y"),
        "contentType": "csv",
    }
    r = requests.get(URL, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    lines = r.text.splitlines()
    header = next(i for i, l in enumerate(lines) if l.startswith("Date (HE)"))
    df = pd.read_csv(io.StringIO("\n".join(lines[header:])))
    return df


def parse(df: pd.DataFrame) -> pd.DataFrame:
    raw = df["Date (HE)"].astype(str).str.replace("*", "", regex=False).str.strip()
    day = pd.to_datetime(raw.str[:10], format="%m/%d/%Y")
    he = raw.str[11:13].astype(int)  # hour ending 1..24
    out = pd.DataFrame({
        "time": day + pd.to_timedelta(he - 1, unit="h"),
        "price": pd.to_numeric(df["Price ($)"], errors="coerce"),
        "demand_mw": pd.to_numeric(df["AIL Demand (MW)"], errors="coerce"),
    })
    return out


def main(start_s: str, end_s: str) -> None:
    start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
    parts, cur = [], start
    while cur <= end:
        stop = min(cur + timedelta(days=30), end)
        print(f"fetching {cur} -> {stop}", flush=True)
        parts.append(parse(fetch_chunk(cur, stop)))
        cur = stop + timedelta(days=1)
        time.sleep(0.5)
    df = (pd.concat(parts).dropna(subset=["price"])
          .drop_duplicates("time").sort_values("time").reset_index(drop=True))
    df.to_csv("data/pool_price.csv", index=False)
    print(f"saved {len(df)} hours, {df.time.min()} .. {df.time.max()}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
