"""AESO's own forecasts from the public ETS "Actual / Forecast" report.

Usage (from project root):
    .venv/bin/python src/aeso_forecasts.py 2025-01-01 2026-12-08
Writes data/aeso_forecast/actual_forecast.csv with columns
    time (hour start, Mountain), aeso_fc_price, actual_price, aeso_fc_ail, actual_ail

What was tried (Dec 2026, plain HTTP, beginDate/endDate MMDDYYYY, endDate exclusive):
    ActualForecastWMRQHReportServlet   -> works for any historical range (used here)
    ActualForecastServlet, DailyAverageCapacityReportServlet,
    SystemMarginalPriceReportServlet, ImportExportReportServlet,
    IntertieCapabilityServlet, MonthlyOutagesForecastReportServlet,
    ForecastPoolPriceReportServlet     -> HTTP 403
    SupplySurplusReportServlet, SevenDaysHourlyAvailableCapabilityReportServlet
                                       -> only a title line (no history)
    CSDReportServlet                   -> current snapshot only (no history)

TIMING (important): the historical report keeps only ONE forecast per hour, the
last one AESO published before that hour. AESO updates these forecasts during
the day, so for hour h of day D the stored value may have been made shortly
before h - it is NOT the forecast available at the end of day D-1. We
therefore never use day-D values of this file when deciding for day D. Only
values for hours of day D-1 and earlier (fully published by midnight) are used,
e.g. "how badly did AESO under-forecast yesterday's price / load" as a
tightness signal. `ex_ante_daily_features()` implements exactly that shift.
"""
from __future__ import annotations

import io
import os
import sys
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd
import requests

URL = "http://ets.aeso.ca/ets_web/ip/Market/Reports/ActualForecastWMRQHReportServlet"
OUT_DIR = "data/aeso_forecast"
OUT_FILE = os.path.join(OUT_DIR, "actual_forecast.csv")


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def fetch_chunk(start: date, end: date) -> pd.DataFrame:
    params = {"beginDate": start.strftime("%m%d%Y"),
              "endDate": (end + timedelta(days=1)).strftime("%m%d%Y"),   # exclusive
              "contentType": "csv"}
    r = requests.get(URL, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
    r.raise_for_status()
    rows = [l for l in r.text.splitlines() if l.startswith('"') and l[1:3].isdigit() and l.count(",") >= 5]
    df = pd.read_csv(io.StringIO("\n".join(rows)), header=None,
                     names=["dt", "fc_price", "price", "fc_ail", "ail", "diff"], dtype=str)
    raw = df["dt"].str.replace("*", "", regex=False).str.strip()
    day = pd.to_datetime(raw.str[:10], format="%m/%d/%Y")
    he = raw.str[11:13].astype(int)
    return pd.DataFrame({"time": day + pd.to_timedelta(he - 1, unit="h"),
                         "aeso_fc_price": _num(df["fc_price"]), "actual_price": _num(df["price"]),
                         "aeso_fc_ail": _num(df["fc_ail"]), "actual_ail": _num(df["ail"])})


def download(start_s: str, end_s: str) -> pd.DataFrame:
    os.makedirs(OUT_DIR, exist_ok=True)
    start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
    parts, cur = [], start
    while cur <= end:
        stop = min(cur + timedelta(days=30), end)
        print(f"fetching {cur} -> {stop}", flush=True)
        parts.append(fetch_chunk(cur, stop))
        cur = stop + timedelta(days=1)
        time.sleep(0.5)
    df = (pd.concat(parts).dropna(subset=["aeso_fc_price"])
          .drop_duplicates("time").sort_values("time").reset_index(drop=True))
    df.to_csv(OUT_FILE, index=False)
    print(f"saved {len(df)} hours, {df.time.min()} .. {df.time.max()}, "
          f"{df.time.dt.normalize().nunique()} days")
    return df


def load() -> pd.DataFrame:
    df = pd.read_csv(OUT_FILE, parse_dates=["time"])
    return df.groupby("time").mean()


def accuracy_report(df: pd.DataFrame) -> pd.Series:
    """How good are the stored AESO forecasts? (shows they are short-term, not day-ahead)."""
    e_p = df.aeso_fc_price - df.actual_price
    e_l = df.aeso_fc_ail - df.actual_ail
    return pd.Series({"price_MAE": e_p.abs().mean(), "price_bias": e_p.mean(),
                      "ail_MAE_MW": e_l.abs().mean(),
                      "ail_MAPE": (e_l.abs() / df.actual_ail).mean(),
                      "hours": len(df)})


def ex_ante_daily_features() -> pd.DataFrame:
    """Daily features for target day D built ONLY from hours of day D-1 and
    earlier (index = target day D)."""
    df = load()
    d = df.index.normalize()
    g = df.assign(day=d,
                  perr=df.actual_price - df.aeso_fc_price,
                  lerr=df.actual_ail - df.aeso_fc_ail,
                  under=(df.actual_price > df.aeso_fc_price + 100).astype(float)).groupby("day")
    daily = pd.DataFrame({
        "aeso_perr_mean": g["perr"].mean(),          # + = AESO under-forecast price yesterday
        "aeso_perr_max": g["perr"].max(),
        "aeso_under100_hours": g["under"].sum(),     # hours price beat AESO fc by > 100
        "aeso_lerr_mean": g["lerr"].mean(),          # + = load higher than AESO expected
        "aeso_fc_price_max": g["aeso_fc_price"].max(),
    })
    daily = daily.asfreq("D")
    out = daily.shift(1)                             # day D sees D-1 only
    out["aeso_perr_mean7"] = daily["aeso_perr_mean"].rolling(7, min_periods=3).mean().shift(1)
    out["aeso_under100_7"] = daily["aeso_under100_hours"].rolling(7, min_periods=3).sum().shift(1)
    out.index.name = "day"
    return out


if __name__ == "__main__":
    a = sys.argv[1:3] or ["2025-01-01", "2026-12-08"]
    df = download(*a)
    rep = accuracy_report(df.set_index("time"))
    print(rep.round(3).to_string())
    rep.to_csv(os.path.join(OUT_DIR, "accuracy.csv"), header=["value"])
