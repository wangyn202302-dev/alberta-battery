"""Weather forecasts (no look-ahead) and weather features for the Alberta battery project.

Run from project root:   .venv/bin/python src/weather.py          (fetch + cache, prints checks)

SOURCE
  Open-Meteo Previous Runs API  https://previous-runs-api.open-meteo.com/v1/forecast
    variable_previous_dayN = the archived forecast for hour t taken from model runs that were
    initialised N days (24*N h, or slightly more) before t. Model = Open-Meteo "best_match"
    (GEM/HRDPS/GFS seamless for Alberta); the run steps visible in the data are 6-hourly.
  Open-Meteo Archive API (ERA5)  https://archive-api.open-meteo.com/v1/archive
    reanalysis "actuals", used ONLY to measure forecast error, never as a feature.
  Requests are made in UTC (timezone=GMT) and converted here with the tz database to
  America/Edmonton clock time (same clock convention as data/pool_price.csv, which skips the
  spring-forward hour; tzdata 2026f has Alberta on permanent UTC-6 from Nov 2026, matching the
  missing 2026 fall-back duplicate in the price file).

ISSUE-TIME RULE (no look-ahead)
  The day-ahead decision for day D is taken at the end of day D-1 (local midnight).
  previous_day1 for hour h of D comes from a run initialised <= (D, h) - 24 h = (D-1, h), and runs
  are published ~3-6 h after initialisation. So previous_day1 is safely available at midnight only
  for h <= DAY1_LAST_HOUR (=17, run init <= D-1 17:00, >= 7 h before the decision).
  For h >= 18 we use previous_day2 (init <= D-2 h, i.e. >= 30 h before the decision).
  => composite "issued before midnight of D-1" forecast `*_fc`.
  The plain stitched short-lead series (no suffix) is NOT used for features.

FILES
  data/weather/forecast_raw.csv   long table: time_utc, loc, var, value   (Previous Runs API)
  data/weather/era5_raw.csv       long table: time_utc, loc, var, value   (ERA5)
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DIR = "data/weather"
FC_FILE = os.path.join(DIR, "forecast_raw.csv")
ERA_FILE = os.path.join(DIR, "era5_raw.csv")
START, END = "2025-01-01", "2026-12-08"
TZ = "America/Edmonton"
DAY1_LAST_HOUR = 17

LOCS = {  # name: (lat, lon, role)
    "calgary": (51.05, -114.07, "load"),
    "edmonton": (53.55, -113.49, "load"),
    "pincher_creek": (49.49, -113.95, "wind"),
    "fort_macleod": (49.72, -113.40, "wind"),
    "medicine_hat": (50.04, -110.68, "wind"),
    "brooks": (50.56, -111.90, "solar"),
    "vulcan": (50.40, -113.26, "solar"),
}
BASE_VARS = ["temperature_2m", "wind_speed_100m", "shortwave_radiation"]
PREV_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
ERA_URL = "https://archive-api.open-meteo.com/v1/archive"
UA = {"User-Agent": "research-script/1.0"}

_c: dict = {}


# ================================================================ fetch
def _get(url, params, tries=4):
    for k in range(tries):
        r = requests.get(url, params=params, headers=UA, timeout=300)
        if r.status_code == 200:
            return r.json()
        print("  HTTP", r.status_code, r.text[:200], flush=True)
        time.sleep(20 * (k + 1))
    r.raise_for_status()


def _to_long(js, var_names):
    js = js if isinstance(js, list) else [js]
    names = list(LOCS)
    out = []
    for name, j in zip(names, js):
        h = j["hourly"]
        t = pd.to_datetime(h["time"])
        for v in var_names:
            out.append(pd.DataFrame({"time_utc": t, "loc": name, "var": v, "value": h[v]}))
    return pd.concat(out, ignore_index=True)


def _chunks():
    return [("2024-12-31", "2025-12-31"), ("2026-01-01", "2026-12-09")]


def fetch(force: bool = False, era5: bool = True):
    """Download (once) and cache. 2 + 2 multi-location requests in total.
    era5=False fetches only the Previous Runs archive, which is all paper_trade.py needs."""
    os.makedirs(DIR, exist_ok=True)
    lat = ",".join(str(v[0]) for v in LOCS.values())
    lon = ",".join(str(v[1]) for v in LOCS.values())
    if force or not os.path.exists(FC_FILE):
        pv = [f"{v}_previous_day{n}" for v in BASE_VARS for n in (1, 2)] + BASE_VARS
        parts = []
        for a, b in _chunks():
            print(f"previous-runs {a}..{b}", flush=True)
            js = _get(PREV_URL, dict(latitude=lat, longitude=lon, hourly=",".join(pv),
                                     start_date=a, end_date=b, timezone="GMT"))
            parts.append(_to_long(js, pv))
            time.sleep(5)
        pd.concat(parts).to_csv(FC_FILE, index=False)
    if era5 and (force or not os.path.exists(ERA_FILE)):
        parts = []
        for a, b in _chunks():
            print(f"era5 {a}..{b}", flush=True)
            js = _get(ERA_URL, dict(latitude=lat, longitude=lon, hourly=",".join(BASE_VARS),
                                    start_date=a, end_date=b, timezone="GMT"))
            parts.append(_to_long(js, BASE_VARS))
            time.sleep(5)
        pd.concat(parts).to_csv(ERA_FILE, index=False)


# ================================================================ hourly tables
def _local_grid(long: pd.DataFrame) -> pd.DataFrame:
    """long (UTC) -> wide hourly table on the local clock grid of the price file.
    Columns: '{loc}|{var}'. Spring-forward gap does not occur in UTC; fall-back duplicates
    (2025-11-02 01:00) are averaged; missing local hours forward-filled."""
    w = long.pivot_table(index="time_utc", columns=["loc", "var"], values="value")
    w.columns = [f"{a}|{b}" for a, b in w.columns]
    loc_t = pd.DatetimeIndex(w.index).tz_localize("UTC").tz_convert(TZ).tz_localize(None)
    w.index = loc_t
    w = w.groupby(level=0).mean()
    grid = pd.date_range(pd.Timestamp(START), pd.Timestamp(END) + pd.Timedelta(hours=23), freq="h")
    return w.reindex(grid).ffill(limit=3)


def hourly_forecast() -> pd.DataFrame:
    """Composite issued-before-midnight(D-1) forecast per loc/var: columns '{loc}|{var}_fc'.
    Also keeps the raw day1/day2/day0 columns for diagnostics."""
    if "hf" in _c:
        return _c["hf"]
    w = _local_grid(pd.read_csv(FC_FILE, parse_dates=["time_utc"]))
    hr = w.index.hour
    for loc in LOCS:
        for v in BASE_VARS:
            d1, d2 = w[f"{loc}|{v}_previous_day1"], w[f"{loc}|{v}_previous_day2"]
            w[f"{loc}|{v}_fc"] = np.where(hr <= DAY1_LAST_HOUR, d1, d2)
            # if a value is missing in the chosen lead, fall back to the OLDER (safe) one only
            w[f"{loc}|{v}_fc"] = w[f"{loc}|{v}_fc"].fillna(d2)
    _c["hf"] = w
    return w


def hourly_era5() -> pd.DataFrame:
    if "era" not in _c:
        _c["era"] = _local_grid(pd.read_csv(ERA_FILE, parse_dates=["time_utc"]))
    return _c["era"]


# ================================================================ features
def wind_cf(v_kmh):
    """Rough wind-power proxy: generic turbine curve from 100 m speed.
    cut-in 3 m/s, rated 12 m/s (cubic in between), cut-out 25 m/s."""
    v = np.asarray(v_kmh, dtype=float) / 3.6
    cf = np.clip((v ** 3 - 27.0) / (12.0 ** 3 - 27.0), 0, 1)
    return np.where(v > 25, 0.0, cf)


def _derived(w: pd.DataFrame, suf: str) -> pd.DataFrame:
    """Hourly derived series from a wide table; suf = '_fc' (forecast) or '' (ERA5)."""
    load = [k for k, v in LOCS.items() if v[2] == "load"]
    wind = [k for k, v in LOCS.items() if v[2] == "wind"]
    sol = [k for k, v in LOCS.items() if v[2] == "solar"]
    o = pd.DataFrame(index=w.index)
    o["temp"] = w[[f"{l}|temperature_2m{suf}" for l in load]].mean(axis=1)
    o["temp_cgy"] = w[f"calgary|temperature_2m{suf}"]
    o["temp_edm"] = w[f"edmonton|temperature_2m{suf}"]
    o["wind_ms"] = w[[f"{l}|wind_speed_100m{suf}" for l in wind]].mean(axis=1) / 3.6
    o["wind_cf"] = np.mean([wind_cf(w[f"{l}|wind_speed_100m{suf}"]) for l in wind], axis=0)
    o["solar"] = w[[f"{l}|shortwave_radiation{suf}" for l in sol]].mean(axis=1)
    return o


def hourly_derived_fc() -> pd.DataFrame:
    if "hd" not in _c:
        _c["hd"] = _derived(hourly_forecast(), "_fc")
    return _c["hd"]


def daily_weather_features() -> pd.DataFrame:
    """Day-level features for target day D, built only from the composite forecast for day D
    (issued before midnight D-1). Also 'dtemp' = forecast mean temp of D minus the same
    composite for D-1 (both known at the end of D-1)."""
    if "dw" in _c:
        return _c["dw"]
    h = hourly_derived_fc()
    d = h.index.normalize()
    g = h.groupby(d)
    f = pd.DataFrame(index=g.size().index)
    f["w_tmean"] = g["temp"].mean()
    f["w_tmin"] = g["temp"].min()
    f["w_tmax"] = g["temp"].max()
    f["w_hdh"] = (18 - h["temp"]).clip(lower=0).groupby(d).sum() / 24
    f["w_cdh"] = (h["temp"] - 20).clip(lower=0).groupby(d).sum() / 24
    f["w_wind_cf"] = g["wind_cf"].mean()
    ev = h[(h.index.hour >= 16) & (h.index.hour <= 21)]
    f["w_wind_cf_eve"] = ev["wind_cf"].groupby(ev.index.normalize()).mean()
    f["w_wind_cf_min"] = g["wind_cf"].min()
    f["w_solar"] = g["solar"].mean()
    f["w_dtemp"] = f["w_tmean"] - f["w_tmean"].shift(1)
    f["w_dwind"] = f["w_wind_cf"] - f["w_wind_cf"].shift(1)
    # crude "tightness" index: heating/cooling load up, wind down
    f["w_tight"] = (f["w_hdh"] + 2 * f["w_cdh"]) / 10 - f["w_wind_cf_eve"]
    return _c.setdefault("dw", f)


def hourly_weather_features() -> pd.DataFrame:
    """(day, hour) table of hour-level forecast features for day D, merged with the daily ones."""
    if "hw" in _c:
        return _c["hw"]
    h = hourly_derived_fc()
    t = pd.DataFrame({"day": h.index.normalize(), "hour": h.index.hour,
                      "w_temp_h": h["temp"].to_numpy(), "w_wind_cf_h": h["wind_cf"].to_numpy(),
                      "w_solar_h": h["solar"].to_numpy()})
    t["w_hdh_h"] = (18 - t["w_temp_h"]).clip(lower=0)
    t["w_cdh_h"] = (t["w_temp_h"] - 20).clip(lower=0)
    dw = daily_weather_features()
    t = t.merge(dw, left_on="day", right_index=True, how="left")
    return _c.setdefault("hw", t)


DAILY_FEATS = ["w_tmean", "w_tmin", "w_tmax", "w_hdh", "w_cdh", "w_wind_cf", "w_wind_cf_eve",
               "w_wind_cf_min", "w_solar", "w_dtemp", "w_dwind", "w_tight"]
HOURLY_FEATS = ["w_temp_h", "w_wind_cf_h", "w_solar_h", "w_hdh_h", "w_cdh_h"]


# ================================================================ forecast error vs ERA5
def forecast_error_table() -> pd.DataFrame:
    """MAE / bias / corr of the composite forecast (and raw day1, day2) vs ERA5, per derived var,
    split by year. ERA5 is itself a model analysis, so this is 'error vs reanalysis'."""
    w = hourly_forecast()
    era = _derived(hourly_era5(), "")
    rows = []
    for lab, suf in [("composite_fc", "_fc"), ("previous_day1", "_previous_day1"),
                     ("previous_day2", "_previous_day2"), ("day0_stitched", "")]:
        der = _derived(w, suf)
        for col in ["temp", "wind_ms", "wind_cf", "solar"]:
            for yr in ("2025", "2026"):
                m = (der.index.year == int(yr)) & der[col].notna() & era[col].notna()
                a, b = der.loc[m, col], era.loc[m, col]
                rows.append(dict(series=lab, var=col, year=yr, n=int(m.sum()), MAE=(a - b).abs().mean(),
                                 bias=(a - b).mean(), corr=np.corrcoef(a, b)[0, 1]))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    fetch()
    w = hourly_forecast()
    print(w.shape, "NaN share per composite col:")
    print(w[[c for c in w.columns if c.endswith("_fc")]].isna().mean().round(4).to_string())
    print(daily_weather_features().describe().round(2).to_string())
    print(forecast_error_table().round(3).to_string())
