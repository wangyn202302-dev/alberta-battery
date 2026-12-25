"""Phase 8: daily paper-trading pipeline (forward test, no look-ahead by construction).

Run from anywhere (the script chdirs to the project root):
    .venv/bin/python src/paper_trade.py daily              # update -> settle -> plan  (the evening job)
    .venv/bin/python src/paper_trade.py update             # append AESO prices / AESO forecasts / weather
    .venv/bin/python src/paper_trade.py plan               # freeze the plan for the target day
    .venv/bin/python src/paper_trade.py settle             # replay frozen days whose prices are complete
    .venv/bin/python src/paper_trade.py plan   --asof 2026-07-26     # historical dry run (target = asof + 1)
    .venv/bin/python src/paper_trade.py settle --asof 2026-08-05     # settles dry-run plans
    .venv/bin/python src/paper_trade.py validate 2026-07-27 2026-08-05  # dry run + compare to results/v7

TIMING / LOOK-AHEAD RULES
  * Target day D (Mountain = America/Edmonton, permanent UTC-6 since Nov 2026):
      local hour >= 3 -> D = tomorrow;  local hour < 3 -> D = today (a run that slipped past midnight).
    A plan is only frozen while now < D 00:00 + GRACE_MIN; otherwise the day is recorded as missing.
  * Every input for D is computed from prices / AESO-forecast rows with time < D 00:00 only (rows of
    D are dropped even if they exist). If the last hours of D-1 are not published yet (evening run),
    they are imputed by persistence (forward fill, exactly what forecast.load_prices does with gaps)
    and the plan metadata lists them (`imputed_prev_day_hours`). Refused if D-1 has < MIN_PREV_HOURS.
  * Weather: Open-Meteo Previous Runs API (same endpoint and composite rule as training:
    previous_day1 for hours 0-17, previous_day2 for 18-23, fallback to day2). Live, every value
    returned was necessarily issued before the run. See metadata `weather_note` for the mismatch.
  * Frozen plans (data/paper/plans/D.npz + D.json) are never overwritten. Settlement replays hour by
    hour on actual prices: the intraday correction at hour h uses realised prices of hours < h
    (and yesterday 23:00 at h = 0), exactly as in the backtests.
  * Model state: LightGBM monthly models (old blend for the spike feature, blend+weather), the monthly
    spike logistic model and the monthly scenario dispersion kappa are cached in data/paper/cache/
    and only ever trained on days before the first day of their month. A model is written to the
    cache only if its training window had no imputed hours.

FILES (live: data/paper/, dry run: data/paper_dryrun/)
  plans/D.npz, plans/D.json   frozen day-ahead inputs + plans
  ledger.csv                  one row per settled (or missing) day
  running_summary.csv         cumulative capture per strategy + switch-vs-D bootstrap CI (n >= 10)
  plan_attempts.csv           every plan attempt (frozen / exists / refused + reason)
  fc_history.csv, p_history.csv  out-of-sample point forecasts / spike probabilities per day
                              (archive results/v5, v6 + frozen + retro); used for beta, pools, kappa
  partial_prices.csv, partial_aeso.csv   today's incomplete hours (live only, overwritten each update)
  weather_live.csv            Previous Runs API rows fetched live (long format, UTC)
  run_log.txt                 copy of stdout
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pickle
import sys
import time
import traceback
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

import config as cfg                                  # noqa: E402
import forecast as fc                                 # noqa: E402
import weather as wx                                  # noqa: E402
import aeso_forecasts as af                           # noqa: E402
import fetch_prices as fp                             # noqa: E402
import rolling_mpc as rm                              # noqa: E402
import run_v5 as r5                                   # noqa: E402
import scenarios_v2 as v2                             # noqa: E402
import scenarios_v3 as s3                             # noqa: E402
import stoch_v7 as s7                                 # noqa: E402
import shadow                                         # noqa: E402
import baselines as bl                                # noqa: E402
from battery_lp import solve_day                      # noqa: E402

TZ = ZoneInfo("America/Edmonton")
LIVE_DIR = "data/paper"
DRY_DIR = "data/paper_dryrun"
CACHE = "data/paper/cache"
ARCH_FC_OLD = "results/forecast/point.csv"
ARCH_FC_W = "results/v6/point_forecast_weather_ext.csv"
ARCH_P = "results/v5/spike_prob.csv"
WX_LIVE = os.path.join(LIVE_DIR, "weather_live.csv")

W_BLEND = 0.5                      # blend+weather weight (run_v5 champion)
SPIKE_C = 0.05                     # spike logistic C (run_v5, chosen on 2025)
SCEN = dict(pool="analog", cov=0.7, p_mult=1.0, n=50, seed=0)   # run_v6 chosen scenarios
F18 = dict(cond="v2", g=0.5)       # run_v7 chosen stochastic variant
SWITCH_T = 0.2                     # run_v7: F18 if p_weather >= 0.2 else D_weather
BETA_START = pd.Timestamp("2025-03-01")
GRACE_MIN = 45
MIN_PREV_HOURS = 18
N_BOOT = 2000
STRATS = ["D_weather", "F18", "switch", "fixed_clock", "perfect"]

_LOG_FH = None


# ================================================================ logging / small helpers
def log(msg: str) -> None:
    s = f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S} MT] {msg}"
    print(s, flush=True)
    if _LOG_FH is not None:
        _LOG_FH.write(s + "\n")
        _LOG_FH.flush()


def retry(fn, tries=5, wait=20, what=""):     # AESO sometimes drops connections for a minute or two
    for k in range(tries):
        try:
            return fn()
        except Exception as e:                       # noqa: BLE001
            if k == tries - 1:
                raise
            log(f"  retry {what} ({k + 1}/{tries}) after error: {e}")
            time.sleep(wait * (k + 1))


def atomic_write_csv(df: pd.DataFrame, path: str) -> None:
    tmp = path + ".tmp"
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def ts(d) -> pd.Timestamp:
    return pd.Timestamp(d).normalize()


def dstr(d) -> str:
    return pd.Timestamp(d).strftime("%Y-%m-%d")


# ================================================================ 1. update
def _complete_days(df: pd.DataFrame, val_col: str) -> set:
    """Days with the HE24 value present and >= 23 distinct hours (23 = spring-forward day)."""
    g = df.dropna(subset=[val_col])
    g = g.assign(day=g.time.dt.normalize(), hr=g.time.dt.hour)
    out = set()
    for d, x in g.groupby("day"):
        if 23 in set(x.hr) and x.hr.nunique() >= 23:
            out.add(d)
    return out


def update_prices(today: date) -> None:
    path = cfg.PRICE_FILE
    old = pd.read_csv(path, parse_dates=["time"])
    last_day = old.time.max().normalize()
    start = (last_day - pd.Timedelta(days=1)).date()        # small overlap, de-duplicated below
    parts, cur = [], start
    while cur <= today:
        stop = min(cur + timedelta(days=30), today)
        parts.append(retry(lambda a=cur, b=stop: fp.parse(fp.fetch_chunk(a, b)), what="AESO prices"))
        cur = stop + timedelta(days=1)
    new = pd.concat(parts).dropna(subset=["price"])
    # same convention as fetch_prices.main: time = day + (HE - 1) h, first row kept on a duplicate time
    new = new.drop_duplicates("time").sort_values("time")
    comp = _complete_days(new, "price")
    add = new[new.time.dt.normalize().isin(comp) & (new.time.dt.normalize() > last_day)]
    if len(add):
        out = (pd.concat([old, add]).drop_duplicates("time", keep="first")
               .sort_values("time").reset_index(drop=True))
        atomic_write_csv(out.assign(time=out.time.dt.strftime("%Y-%m-%d %H:%M:%S")), path)
        log(f"prices: appended {len(add)} h, {dstr(add.time.min())} .. {add.time.max()}")
    else:
        log("prices: nothing new to append")
    last_full = max([last_day] + list(comp))
    part = new[new.time.dt.normalize() > last_full]
    atomic_write_csv(part.assign(time=part.time.dt.strftime("%Y-%m-%d %H:%M:%S")),
                     os.path.join(LIVE_DIR, "partial_prices.csv"))
    log(f"prices: last complete day {dstr(last_full)}; partial hours after it: {len(part)}")


def update_aeso_fc(today: date) -> None:
    path = af.OUT_FILE
    old = pd.read_csv(path, parse_dates=["time"])
    last_day = old.time.max().normalize()
    start = (last_day - pd.Timedelta(days=1)).date()
    parts, cur = [], start
    while cur <= today:
        stop = min(cur + timedelta(days=30), today)
        parts.append(retry(lambda a=cur, b=stop: af.fetch_chunk(a, b), what="AESO forecasts"))
        cur = stop + timedelta(days=1)
    new = pd.concat(parts).dropna(subset=["aeso_fc_price", "actual_price"])
    new = new.drop_duplicates("time").sort_values("time")
    comp = _complete_days(new, "actual_price")
    add = new[new.time.dt.normalize().isin(comp) & (new.time.dt.normalize() > last_day)]
    if len(add):
        out = (pd.concat([old, add]).drop_duplicates("time", keep="first")
               .sort_values("time").reset_index(drop=True))
        atomic_write_csv(out.assign(time=out.time.dt.strftime("%Y-%m-%d %H:%M:%S")), path)
        log(f"AESO forecasts: appended {len(add)} h up to {add.time.max()}")
    else:
        log("AESO forecasts: nothing new to append")
    last_full = max([last_day] + list(comp))
    part = new[new.time.dt.normalize() > last_full]
    atomic_write_csv(part.assign(time=part.time.dt.strftime("%Y-%m-%d %H:%M:%S")),
                     os.path.join(LIVE_DIR, "partial_aeso.csv"))


def fetch_weather(start_utc: date, end_utc: date) -> pd.DataFrame:
    lat = ",".join(str(v[0]) for v in wx.LOCS.values())
    lon = ",".join(str(v[1]) for v in wx.LOCS.values())
    pv = [f"{v}_previous_day{n}" for v in wx.BASE_VARS for n in (1, 2)]
    js = retry(lambda: wx._get(wx.PREV_URL, dict(latitude=lat, longitude=lon, hourly=",".join(pv),
                                                 start_date=str(start_utc), end_date=str(end_utc),
                                                 timezone="GMT"), tries=2), what="Open-Meteo")
    return wx._to_long(js, pv)


def update_weather(today: date) -> pd.Timestamp:
    """Append Previous Runs rows (UTC) from the end of the archive / last live fetch up to today + 2 d.
    Rows at or before the archive's last time are never replaced (training consistency)."""
    arch_end = pd.Timestamp("2026-12-09 23:00")            # data/weather/forecast_raw.csv end (UTC)
    if os.path.exists(WX_LIVE):
        live = pd.read_csv(WX_LIVE, parse_dates=["time_utc"])
        start = min(live.time_utc.max().normalize() - pd.Timedelta(days=3), pd.Timestamp(today))
    else:
        live, start = None, arch_end.normalize() - pd.Timedelta(days=1)
    new = fetch_weather(start.date(), today + timedelta(days=2))
    new = new[new.time_utc > arch_end]
    fetched = pd.Timestamp.now(tz="UTC").tz_localize(None).floor("s")
    new["fetched_utc"] = fetched
    allw = new if live is None else pd.concat([live, new])
    allw = allw.dropna(subset=["value"]).drop_duplicates(["time_utc", "loc", "var"], keep="last")
    atomic_write_csv(allw.sort_values(["time_utc", "loc", "var"]), WX_LIVE)
    log(f"weather: {len(new)} rows fetched ({dstr(start)} .. {today + timedelta(days=2)} UTC), "
        f"store up to {allw.time_utc.max()}")
    return fetched


def cmd_update(args) -> None:
    os.makedirs(LIVE_DIR, exist_ok=True)
    today = datetime.now(TZ).date()
    errs = []
    for name, fn in [("prices", update_prices), ("aeso_fc", update_aeso_fc), ("weather", update_weather)]:
        try:
            fn(today)
        except Exception as e:                       # noqa: BLE001
            errs.append(name)
            log(f"update {name} FAILED: {e}\n{traceback.format_exc()}")
    if errs:
        raise RuntimeError(f"update failed for {errs}")


# ================================================================ 2. context (data as of a cutoff)
def _reset_caches():
    for c in (fc._cache, v2._c, s3._c, wx._c, r5._c):
        c.clear()


def load_raw_prices(live: bool) -> pd.DataFrame:
    raw = pd.read_csv(cfg.PRICE_FILE, parse_dates=["time"])
    pp = os.path.join(LIVE_DIR, "partial_prices.csv")
    if live and os.path.exists(pp):
        part = pd.read_csv(pp, parse_dates=["time"])
        if len(part):
            raw = pd.concat([raw, part[part.time > raw.time.max()]])
    return raw


def build_context(D: pd.Timestamp, live: bool) -> dict:
    """Install data with time < D into the project modules' caches. Returns info dict."""
    _reset_caches()
    raw = load_raw_prices(live)
    raw = raw[raw.time < D]
    last_t = raw.time.max()
    prev = raw[raw.time.dt.normalize() == D - pd.Timedelta(days=1)]
    have = set(prev.dropna(subset=["price"]).time.dt.hour)
    imputed = [h for h in range(24) if h not in have]
    g = raw.groupby("time")[["price", "demand_mw"]].mean()
    grid = pd.date_range(g.index.min().normalize(), D - pd.Timedelta(hours=1), freq="h")
    hourly = g.reindex(grid).ffill().bfill()            # = forecast.load_prices on the truncated data
    hourly.index.name = "time"
    hourly["price"] = hourly["price"].clip(0, fc.PRICE_CAP)
    fc._cache["hourly"] = hourly
    # days (< D) with any hour that is not a real observation
    obs = set(g.dropna(subset=["price"]).index)
    miss_h = [t for t in grid if t not in obs]
    imputed_days = sorted({t.normalize() for t in miss_h})

    # AESO forecast report (only D-1 and earlier is ever used by ex_ante_daily_features)
    a = pd.read_csv(af.OUT_FILE, parse_dates=["time"])
    pa = os.path.join(LIVE_DIR, "partial_aeso.csv")
    if live and os.path.exists(pa):
        part = pd.read_csv(pa, parse_dates=["time"])
        if len(part):
            a = pd.concat([a, part[part.time > a.time.max()]])
    a = a[a.time < D].groupby("time").mean()
    # one empty row at D 00:00 so that ex_ante_daily_features() has an index entry for D itself
    # (its values for D are shift(1) of D-1, as in the backtest where later rows existed)
    a = a.reindex(a.index.append(pd.DatetimeIndex([D])))
    af.load = lambda a=a: a.copy()

    # weather: archive + live rows, composite as weather.hourly_forecast, grid ends at D 23:00
    long = pd.read_csv(wx.FC_FILE, parse_dates=["time_utc"])
    long = long[~long["var"].isin(wx.BASE_VARS)]
    if live and os.path.exists(WX_LIVE):
        lv = pd.read_csv(WX_LIVE, parse_dates=["time_utc"])
        long = pd.concat([long, lv[lv.time_utc > long.time_utc.max()][long.columns]])
    end_utc = (D + pd.Timedelta(days=1)).tz_localize(TZ).tz_convert("UTC").tz_localize(None)
    long = long[long.time_utc < end_utc]
    wx.END = dstr(D)
    w = wx._local_grid(long)
    hr = w.index.hour
    for loc in wx.LOCS:
        for v in wx.BASE_VARS:
            d1, d2 = w[f"{loc}|{v}_previous_day1"], w[f"{loc}|{v}_previous_day2"]
            w[f"{loc}|{v}_fc"] = np.where(hr <= wx.DAY1_LAST_HOUR, d1, d2)
            w[f"{loc}|{v}_fc"] = w[f"{loc}|{v}_fc"].fillna(d2)
    wx._c["hf"] = w
    return dict(last_price_time=str(last_t), imputed_prev_day_hours=imputed,
                n_prev_day_hours=len(have), imputed_days=[dstr(x) for x in imputed_days])


# ================================================================ 3. model cache
def _month(d) -> pd.Timestamp:
    return ts(d).to_period("M").start_time


def _cache_ok(ctx, m0) -> bool:
    """Training window (< m0) had no imputed hours (beyond the archive's own DST gaps)."""
    return all(ts(x) < pd.Timestamp("2026-12-01") or ts(x) >= m0 for x in ctx["imputed_days"])


def _cached(name, m0, ctx, build):
    path = os.path.join(CACHE, f"{name}_{m0:%Y-%m}.pkl")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return pickle.load(fh)
    t0 = time.time()
    obj = build()
    if _cache_ok(ctx, m0):
        os.makedirs(CACHE, exist_ok=True)
        with open(path + ".tmp", "wb") as fh:
            pickle.dump(obj, fh)
        os.replace(path + ".tmp", path)
    log(f"  trained {name} {m0:%Y-%m} in {time.time() - t0:.1f}s")
    return obj


def install_lgbm(months, ctx):
    feats_w = fc.FEATS + r5.WFEATS
    for m0 in months:
        if ("lgbm", m0) not in fc._cache:
            fc._cache[("lgbm", m0)] = _cached("lgbm_old", m0, ctx, lambda: fc._train_model("lgbm", m0))
        key = ("m", tuple(feats_w), m0, "fc")
        if key not in r5._c:
            r5._c[key] = _cached("lgbm_weather", m0, ctx, lambda: r5.train_lgbm(feats_w, m0, "fc"))


# ================================================================ 4. history (out-of-sample per day)
def _hist_paths(pdir):
    return os.path.join(pdir, "fc_history.csv"), os.path.join(pdir, "p_history.csv")


def load_history(pdir):
    fpath, ppath = _hist_paths(pdir)
    if not os.path.exists(fpath):
        os.makedirs(pdir, exist_ok=True)
        w = pd.read_csv(ARCH_FC_W).pivot(index="date", columns="hour", values="forecast")
        o = pd.read_csv(ARCH_FC_OLD)
        o = o[o.method == "blend"].pivot(index="date", columns="hour", values="forecast")
        H = pd.DataFrame(index=w.index)
        for h in range(24):
            H[f"w{h}"] = w[h]
        for h in range(24):
            H[f"o{h}"] = o[h].reindex(H.index)
        H["src"] = "archive"
        H.index.name = "date"
        H.reset_index().to_csv(fpath, index=False)
        p = pd.read_csv(ARCH_P)[["day", "p_weather"]].rename(columns={"day": "date"})
        p["src"] = "archive"
        p.to_csv(ppath, index=False)
    H = pd.read_csv(fpath, parse_dates=["date"]).set_index("date")
    P = pd.read_csv(ppath, parse_dates=["date"]).set_index("date")
    return H, P


def save_history(pdir, H, P):
    fpath, ppath = _hist_paths(pdir)
    atomic_write_csv(H.sort_index().reset_index(), fpath)
    atomic_write_csv(P.sort_index().reset_index(), ppath)


def forecasts_for(days, ctx):
    """Out-of-sample (old blend, lgbm+weather, profile30, blend+weather) for a list of days."""
    days = pd.DatetimeIndex(days)
    install_lgbm(sorted({_month(d) for d in days}), ctx)
    Lo = fc._predict_model("lgbm", days).loc[days].to_numpy()
    Lw, _ = r5.predict_lgbm(fc.FEATS + r5.WFEATS, days)
    Lw = Lw.loc[days].to_numpy()
    prof = np.array([fc._simple("profile30", d) for d in days])
    old = fc.BLEND_W * Lo + (1 - fc.BLEND_W) * prof
    bw = W_BLEND * Lw + (1 - W_BLEND) * prof
    return old, Lw, prof, bw


def _feb_2025_old(ctx):
    """Old blend for 2025-02 (needed for the spike feature lfcmax; not in results/forecast/point.csv)."""
    days = pd.date_range("2025-02-01", "2025-02-28")
    install_lgbm([pd.Timestamp("2025-02-01")], ctx)
    Lo = fc._predict_model("lgbm", days).loc[days].to_numpy()
    prof = np.array([fc._simple("profile30", d) for d in days])
    return {d: fc.BLEND_W * Lo[i] + (1 - fc.BLEND_W) * prof[i] for i, d in enumerate(days)}


def spike_p(days, ctx, old_fc: dict):
    """= run_v5.spike_probs(weather daily feats, C=0.05) evaluated for `days` only."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    v2._c["fc"] = dict(old_fc)
    F = v2.daily_features(True).copy()
    dw = wx.daily_weather_features()
    F = F.join(dw[wx.DAILY_FEATS].reindex(F.index))
    X_cols = [c for c in F.columns if c != "y"]
    out = {}
    for m0, g in pd.Series(days, index=days).groupby(lambda d: _month(d)):
        tr = F[(F.index >= v2.FIRST_TRAIN) & (F.index < m0)].dropna()
        hist = F["y"][F.index < m0].dropna()

        def build():
            if tr["y"].sum() < v2.MIN_POS:
                return ("clim", (hist.sum() + 1) / (len(hist) + 10))
            mdl = make_pipeline(StandardScaler(), LogisticRegression(C=SPIKE_C, max_iter=2000))
            mdl.fit(tr[X_cols], tr["y"])
            return ("lr", mdl)
        kind, mdl = _cached("spike_lr", m0, ctx, build)
        te = F.loc[m0:max(g.index), X_cols].ffill().fillna(0)
        for d in g.index:
            out[d] = float(mdl) if kind == "clim" else float(mdl.predict_proba(te.loc[[d]])[:, 1][0])
    return out


def ensure_history(pdir, ctx, D, live):
    """History rows for every day < D (as far as the data allows), frozen > archive > retro."""
    H, P = load_history(pdir)
    last_full = ts(ctx["last_price_time"]).normalize()
    if len(ctx["imputed_prev_day_hours"]):
        last_full -= pd.Timedelta(days=1)                       # D-1 not complete yet
    want = [d for d in pd.date_range(H.index.max() + pd.Timedelta(days=1), D - pd.Timedelta(days=1))
            if d <= last_full + pd.Timedelta(days=1)]           # day d needs data up to d-1
    want = [d for d in want if d not in H.index]
    if want:
        frozen = {d: load_plan(pdir, d) for d in want if os.path.exists(plan_path(pdir, d, "npz"))}
        retro = [d for d in want if d not in frozen]
        if retro:
            old_fc = history_old_fc(H, ctx)
            old, _, _, bw = forecasts_for(retro, ctx)
            for i, d in enumerate(retro):
                old_fc[d] = old[i]
            pr = spike_p(pd.DatetimeIndex(retro), ctx, old_fc)
        for d in want:
            if d in frozen:
                z = frozen[d]
                row, pv, src = (np.r_[z["forecast_w"], z["forecast_old"]], float(z["p_weather"]), "frozen")
            else:
                i = retro.index(d)
                row, pv, src = np.r_[bw[i], old[i]], pr[d], "retro"
            H.loc[d] = list(row) + [src]
            P.loc[d] = [pv, src]
        save_history(pdir, H, P)
        log(f"history: added {len(want)} day(s) {dstr(want[0])} .. {dstr(want[-1])} "
            f"({sum(1 for d in want if d in frozen)} frozen, {len(want) - len(frozen)} retro)")
    return H[H.index < D], P[P.index < D]


def history_old_fc(H, ctx):
    old = {d: H.loc[d, [f"o{h}" for h in range(24)]].to_numpy(dtype=float) for d in H.index
           if not np.isnan(H.loc[d, "o0"])}
    feb = os.path.join(CACHE, "old_blend_2025-02.pkl")
    if os.path.exists(feb):
        with open(feb, "rb") as fh:
            fb = pickle.load(fh)
    else:
        fb = _feb_2025_old(ctx)
        os.makedirs(CACHE, exist_ok=True)
        with open(feb, "wb") as fh:
            pickle.dump(fb, fh)
    old.update(fb)
    return old


# ================================================================ 5. plan
def plan_path(pdir, d, ext):
    return os.path.join(pdir, "plans", f"{dstr(d)}.{ext}")


def load_plan(pdir, d):
    z = np.load(plan_path(pdir, d, "npz"), allow_pickle=False)
    return {k: z[k] for k in z.files}


def target_day(now: datetime) -> pd.Timestamp:
    d = now.date() + timedelta(days=1) if now.hour >= 3 else now.date()
    return pd.Timestamp(d)


def record_attempt(pdir, row):
    path = os.path.join(pdir, "plan_attempts.csv")
    df = pd.DataFrame([row])
    df.to_csv(path, mode="a", header=not os.path.exists(path), index=False)


def make_plan(D: pd.Timestamp, pdir: str, live: bool, run_ts: str, wx_fetched: str | None = None):
    t0 = time.time()
    os.makedirs(os.path.join(pdir, "plans"), exist_ok=True)
    if os.path.exists(plan_path(pdir, D, "npz")):
        log(f"plan {dstr(D)}: already frozen, not touched")
        record_attempt(pdir, dict(run_ts=run_ts, target=dstr(D), status="exists", reason=""))
        return "exists"
    ctx = build_context(D, live)
    if ctx["n_prev_day_hours"] < MIN_PREV_HOURS:
        reason = f"only {ctx['n_prev_day_hours']} h of D-1 prices (last {ctx['last_price_time']})"
        log(f"plan {dstr(D)}: REFUSED, {reason}")
        record_attempt(pdir, dict(run_ts=run_ts, target=dstr(D), status="refused", reason=reason))
        return "refused"
    H, Ph = ensure_history(pdir, ctx, D, live)

    # ---- point forecasts for D (and the old blend for the spike feature)
    old, Lw, prof, bw = forecasts_for([D], ctx)
    f, f_old = bw[0], old[0]
    # ---- spike probability
    old_fc = history_old_fc(H, ctx)
    old_fc[D] = f_old
    p = spike_p(pd.DatetimeIndex([D]), ctx, old_fc)[D]
    # ---- scenarios (weather-centred analog pool, kappa per month)
    FC = {d: H.loc[d, [f"w{h}" for h in range(24)]].to_numpy(dtype=float) for d in H.index}
    FC[D] = f
    s3._c["fc"] = FC
    s3._c["p"] = pd.concat([Ph["p_weather"], pd.Series({D: p})]).sort_index()
    m0 = _month(D)
    kap = _cached("kappa", m0, ctx, lambda: s3.kappa(D, SCEN["pool"], SCEN["cov"], SCEN["p_mult"]))
    scen = s3.gen(D, SCEN["n"], SCEN["seed"], SCEN["p_mult"] * p, kap, SCEN["pool"]).astype(np.float32)
    # ---- beta (intraday correction) from complete days < D, and yesterday's 23:00 forecast
    Pm, _ = fc._matrices()
    last_full = ts(ctx["last_price_time"]).normalize() - pd.Timedelta(
        days=1 if ctx["imputed_prev_day_hours"] else 0)
    bdays = pd.date_range(BETA_START, last_full)
    A = Pm.loc[bdays].to_numpy()
    Fh = np.array([FC[d] for d in bdays])
    beta = rm.fit_beta(rm.log_err(A, Fh).ravel()) if len(bdays) >= rm.MIN_HIST_DAYS else np.zeros(25)
    f_prev23 = float(FC[D - pd.Timedelta(days=1)][23])
    # ---- plans at hour 0 (shown for information; settlement re-plans every hour)
    c_d, d_d = rm.lp_plan(f, cfg.SOC_START)                 # D_weather, no e_prev yet
    sc_sh = s7.r3.shrink(scen.astype(float), f, F18["g"])
    import stochastic as st
    r = st.solve_scenario_lp(sc_sh, np.full(len(sc_sh), 1 / len(sc_sh)), cfg.SOC_START, cfg.SOC_START, 1)
    decision = "F18" if p >= SWITCH_T else "D_weather"
    # ---- fixed clock baseline (hour-of-day means of the last 30 days, 2 h / 2 h)
    past = Pm[(Pm.index < D) & (Pm.index >= D - pd.Timedelta(days=bl.LOOKBACK_DAYS))]
    order = np.argsort(past.mean().to_numpy())
    clock = bl.plan_from_hours(order[:bl.N_HOURS], order[-bl.N_HOURS:])
    # ---- weather inputs actually used
    hd = wx.hourly_derived_fc()
    hidx = pd.date_range(D, D + pd.Timedelta(hours=23), freq="h")
    wraw = wx._c["hf"].loc[hidx]
    d1c = [c for c in wraw.columns if c.endswith("_previous_day1")]
    n_d1_missing = int(wraw[d1c].isna().any(axis=1).loc[hidx[hidx.hour <= wx.DAY1_LAST_HOUR]].sum())
    dw = wx.daily_weather_features().loc[D]

    z = dict(forecast_w=f, forecast_old=f_old, lgbm_w=Lw[0], profile30=prof[0], p_weather=np.float64(p),
             scenarios=scen, kappa=np.float64(kap), beta=beta, f_prev23=np.float64(f_prev23),
             switch_F18=np.int8(decision == "F18"),
             d_plan_charge=c_d, d_plan_discharge=d_d,
             f18_h0=np.array([r["charge"][0, 0], r["discharge"][0, 0]]),
             f18_exp_net=(r["discharge"] - r["charge"]).mean(0), f18_plan_value=np.float64(r["expected"]),
             fixed_clock_power=clock,
             wx_temp=hd["temp"].reindex(hidx).to_numpy(), wx_wind_cf=hd["wind_cf"].reindex(hidx).to_numpy(),
             wx_solar=hd["solar"].reindex(hidx).to_numpy())
    meta = dict(
        target=dstr(D), mode="live" if live else "dryrun", run_ts_mountain=run_ts,
        data_cutoff=f"prices/AESO rows with time < {dstr(D)} 00:00 Mountain",
        last_price_time=ctx["last_price_time"], imputed_prev_day_hours=ctx["imputed_prev_day_hours"],
        beta_errors_through=dstr(last_full), beta_days=len(bdays),
        model_month=f"{m0:%Y-%m} (LightGBM old+weather, spike LR, kappa trained on days < {dstr(m0)})",
        p_weather=round(p, 4), switch_threshold=SWITCH_T, decision=decision, kappa=kap,
        weather_source="Open-Meteo previous-runs API (live store data/paper/weather_live.csv)" if live
        else "data/weather/forecast_raw.csv (archive, same API)",
        weather_fetched_utc=wx_fetched,
        weather_hours_day1_missing_fallback_day2=n_d1_missing,
        weather_note=("Training used archived previous_day1 (run >= 24 h before each hour) for hours 0-17 and "
                      "previous_day2 for 18-23. Live, Open-Meteo fills previous_dayN of hours whose "
                      "required run does not exist yet with the newest older run, so hours late in D can "
                      "be slightly staler than in training; every value was issued before this run "
                      "(no look-ahead). Later re-fetches overwrite the live store for history only; the "
                      "values used here are frozen in the npz (wx_*)."),
        weather_daily={k: (None if pd.isna(v) else round(float(v), 4)) for k, v in dw.items()},
        forecast_w=[round(float(x), 2) for x in f], forecast_daily_mean=round(float(f.mean()), 2),
        forecast_max=round(float(f.max()), 2),
        scen_mean=round(float(scen.mean()), 2), scen_n_spike=int((scen.max(1) > 500).sum()),
        d_plan_net_mw=[round(float(x), 2) for x in d_d - c_d],
        d_plan_value_on_forecast=round(float(f @ (d_d - c_d) - cfg.DEGRADATION_PER_MWH * d_d.sum()), 1),
        f18_h0_net_mw=round(float(r["discharge"][0, 0] - r["charge"][0, 0]), 3),
        f18_plan_expected_value=round(float(r["expected"]), 1),
        fixed_clock_net_mw=[round(float(x), 2) for x in clock],
        runtime_s=round(time.time() - t0, 1),
    )
    np.savez_compressed(plan_path(pdir, D, "npz") + ".tmp.npz", **z)
    os.replace(plan_path(pdir, D, "npz") + ".tmp.npz", plan_path(pdir, D, "npz"))
    with open(plan_path(pdir, D, "json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    # the frozen forecast becomes D's history row once D is in the past (ensure_history prefers it)
    if not os.path.exists(os.path.join(pdir, "start.json")):
        with open(os.path.join(pdir, "start.json"), "w") as fh:
            json.dump({"first_plan_day": dstr(D), "created": run_ts}, fh)
    record_attempt(pdir, dict(run_ts=run_ts, target=dstr(D), status="frozen", reason=""))
    log(f"plan {dstr(D)}: FROZEN  p_weather={p:.3f} -> {decision}; forecast mean {f.mean():.1f} "
        f"max {f.max():.1f}; imputed D-1 hours {ctx['imputed_prev_day_hours']}; {time.time() - t0:.0f}s")
    return "frozen"


def cmd_plan(args, wx_fetched=None):
    if args.asof:
        D = ts(args.asof) + pd.Timedelta(days=1)
        run_ts = f"{args.asof} 23:59 (simulated)"
        return make_plan(D, DRY_DIR, False, run_ts)
    now = datetime.now(TZ).replace(tzinfo=None)
    D = target_day(now)
    run_ts = f"{now:%Y-%m-%d %H:%M:%S}"
    if now > D + pd.Timedelta(minutes=GRACE_MIN):
        reason = f"run at {run_ts} is more than {GRACE_MIN} min after the start of {dstr(D)}"
        log(f"plan {dstr(D)}: REFUSED ({reason}); day will be recorded as missing")
        os.makedirs(LIVE_DIR, exist_ok=True)
        record_attempt(LIVE_DIR, dict(run_ts=run_ts, target=dstr(D), status="refused", reason=reason))
        return "refused"
    return make_plan(D, LIVE_DIR, True, run_ts, wx_fetched)


# ================================================================ 6. settle
def actual_day(d: pd.Timestamp):
    raw = pd.read_csv(cfg.PRICE_FILE, parse_dates=["time"])
    raw = raw[(raw.time >= d - pd.Timedelta(days=1)) & (raw.time < d + pd.Timedelta(days=1))]
    s = raw.groupby("time").price.mean()
    grid = pd.date_range(d - pd.Timedelta(days=1), d + pd.Timedelta(hours=23), freq="h")
    today = s.reindex(grid[24:])
    if today.isna().sum() > 1 or pd.isna(today.iloc[-1]):      # need HE24; allow the spring-forward gap
        return None, None
    a = today.ffill().clip(0, fc.PRICE_CAP).to_numpy()
    y23 = s.reindex(grid[:24]).ffill().clip(0, fc.PRICE_CAP).iloc[-1]
    return a, float(y23)


def settle_day(z, a, y23):
    f = z["forecast_w"].astype(float)
    beta = z["beta"].astype(float)
    e_prev = float(np.log1p(max(y23, 0)) - np.log1p(max(float(z["f_prev23"]), 0)))
    E = rm.log_err(a[None, :], f[None, :])[0]
    lg = s7.run_D(a, f, E, beta, e_prev)
    out = {"D_weather": (lg["cash"].sum(), lg["d"].sum())}
    r = s7.run_day(z["scenarios"].astype(float), a, f, E, beta, e_prev, dict(F18))
    out["F18"] = (r["profit"], r["discharged"])
    out["switch"] = out["F18"] if int(z["switch_F18"]) else out["D_weather"]
    prof, socs, ch, dis = bl.simulate(a, z["fixed_clock_power"])
    out["fixed_clock"] = (prof, dis.sum())
    pf = solve_day(a, cfg.SOC_START, cfg.SOC_START, rm.PARAMS)
    out["perfect"] = (pf["profit"], pf["discharge"].sum())
    return out, e_prev


def running_summary(pdir, led):
    ok = led[led.status == "settled"].copy()
    rows = []
    n = len(ok)
    perf = ok["profit_perfect"].to_numpy(float) if n else np.zeros(0)
    for s in STRATS:
        x = ok[f"profit_{s}"].to_numpy(float) if n else np.zeros(0)
        rows.append(dict(strategy=s, n_days=n, total_profit=round(x.sum(), 2),
                         capture=round(x.sum() / perf.sum(), 4) if n and perf.sum() > 0 else np.nan,
                         mean_daily_profit=round(x.mean(), 2) if n else np.nan,
                         loss_days=int((x < 0).sum())))
    sm = pd.DataFrame(rows)
    diff = lo = hi = share = np.nan
    if n:
        sw, D = ok["profit_switch"].to_numpy(float), ok["profit_D_weather"].to_numpy(float)
        diff = (sw - D).sum() / perf.sum() if perf.sum() > 0 else np.nan
        if n >= 10:
            rng = np.random.default_rng(0)
            idx = rng.integers(0, n, size=(N_BOOT, n))
            st_ = (sw - D)[idx].sum(1) / perf[idx].sum(1)
            lo, hi = np.quantile(st_, [0.05, 0.95])
            share = float((st_ > 0).mean())
    sm["switch_minus_D_capture"] = round(diff, 4) if np.isfinite(diff) else np.nan
    sm["boot90_lo"] = round(lo, 4) if np.isfinite(lo) else np.nan
    sm["boot90_hi"] = round(hi, 4) if np.isfinite(hi) else np.nan
    sm["boot_share_gt0"] = share
    sm["n_missing_days"] = int((led.status == "missing").sum())
    sm["n_switch_F18_days"] = int((ok.decision == "F18").sum()) if n else 0
    sm["first_day"] = ok.date.min() if n else ""
    sm["last_day"] = ok.date.max() if n else ""
    atomic_write_csv(sm, os.path.join(pdir, "running_summary.csv"))
    return sm


def settle(pdir: str, upto: pd.Timestamp | None = None, live: bool = True):
    lpath = os.path.join(pdir, "ledger.csv")
    led = pd.read_csv(lpath, dtype={"date": str}) if os.path.exists(lpath) else pd.DataFrame(columns=["date"])
    done = set(led.date)
    plans = sorted(f[:-4] for f in os.listdir(os.path.join(pdir, "plans")) if f.endswith(".npz")) \
        if os.path.isdir(os.path.join(pdir, "plans")) else []
    new = []
    for ds in plans:
        d = ts(ds)
        if ds in done or (upto is not None and d > upto):
            continue
        a, y23 = actual_day(d)
        if a is None:
            continue
        z = load_plan(pdir, d)
        meta = json.load(open(plan_path(pdir, d, "json")))
        out, e_prev = settle_day(z, a, y23)
        row = dict(date=ds, status="settled", decision=meta["decision"], p_weather=round(float(z["p_weather"]), 4),
                   e_prev=round(e_prev, 4), max_price=round(float(a.max()), 2), spike_day=bool(a.max() > 500),
                   plan_run_ts=meta["run_ts_mountain"], imputed_prev_day_hours=len(meta["imputed_prev_day_hours"]))
        for s in STRATS:
            row[f"profit_{s}"] = round(float(out[s][0]), 4)
            row[f"mwh_{s}"] = round(float(out[s][1]), 3)
        for s in STRATS[:-1]:
            row[f"capture_{s}"] = round(out[s][0] / out["perfect"][0], 4) if out["perfect"][0] > 1e-9 else np.nan
        row["settled_ts"] = f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S}"
        new.append(row)
        log(f"settle {ds}: " + ", ".join(f"{s} {out[s][0]:,.0f}" for s in STRATS) + f"  (decision {meta['decision']})")
    # missing days (live only): from the first frozen day to the last day with complete prices
    if live and os.path.exists(os.path.join(pdir, "start.json")):
        first = ts(json.load(open(os.path.join(pdir, "start.json")))["first_plan_day"])
        raw = pd.read_csv(cfg.PRICE_FILE, parse_dates=["time"])
        last_full = raw.time.max().normalize()
        have = set(plans)
        for d in pd.date_range(first, last_full):
            ds = dstr(d)
            if ds not in have and ds not in done:
                new.append(dict(date=ds, status="missing", decision="", p_weather=np.nan,
                                settled_ts=f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S}"))
                log(f"settle {ds}: MISSING (no plan was frozen before the day started)")
    if new:
        led = pd.concat([led, pd.DataFrame(new)], ignore_index=True) if len(led) else pd.DataFrame(new)
        led = led.sort_values("date").reset_index(drop=True)
        atomic_write_csv(led, lpath)
    else:
        log("settle: nothing new")
    try:
        settle_shadow(pdir, led)
    except Exception as e:                           # noqa: BLE001  (never let the experiment break the record)
        log(f"SHADOW SETTLE FAILED: {e}\n{traceback.format_exc()}")
    if len(led):
        sm = running_summary(pdir, led)
        if (led.status == "settled").any():
            log("running summary:\n" + sm[["strategy", "n_days", "total_profit", "capture"]].to_string(index=False)
                + f"\n  switch - D = {sm.switch_minus_D_capture.iloc[0]}"
                  f" [90% CI {sm.boot90_lo.iloc[0]}, {sm.boot90_hi.iloc[0]}]")
    return led


def settle_shadow(pdir, led):
    """Experimental strategies (src/shadow.py), settled from the same frozen plan files as the live
    ledger but written to their own files; they never touch ledger.csv or running_summary.csv."""
    spath = os.path.join(pdir, "shadow_ledger.csv")
    sl = pd.read_csv(spath, dtype={"date": str}) if os.path.exists(spath) else pd.DataFrame(columns=["date"])
    done = set(sl.date)
    rows = []
    for _, r in led[led.status == "settled"].iterrows():
        d = ts(r["date"])
        if r["date"] in done or not os.path.exists(plan_path(pdir, d, "npz")):
            continue
        a, y23 = actual_day(d)
        if a is None:
            continue
        z = load_plan(pdir, d)
        f = z["forecast_w"].astype(float)
        e_prev = float(np.log1p(max(y23, 0)) - np.log1p(max(float(z["f_prev23"]), 0)))
        E = rm.log_err(a[None, :], f[None, :])[0]
        out = shadow.run_all(a, f, E, z["beta"].astype(float), e_prev, float(z["p_weather"]))
        row = dict(date=r["date"], oos=r["date"] >= shadow.FIRST_OOS, p_weather=r["p_weather"],
                   profit_D_weather=r["profit_D_weather"], profit_perfect=r["profit_perfect"])
        for k, (pr, mwh) in out.items():
            row[f"profit_{k}"] = round(pr, 4)
            row[f"mwh_{k}"] = round(mwh, 3)
        rows.append(row)
        log(f"shadow {r['date']}: " + ", ".join(f"{k} {v[0]:,.0f}" for k, v in out.items())
            + f"  (D_weather {r['profit_D_weather']:,.0f})")
    if rows:
        sl = pd.concat([sl, pd.DataFrame(rows)], ignore_index=True) if len(sl) else pd.DataFrame(rows)
        sl = sl.sort_values("date").reset_index(drop=True)
        atomic_write_csv(sl, spath)
    if not len(sl):
        return
    o = sl[sl.oos.astype(str) == "True"]
    perf = o.profit_perfect.astype(float).sum() if len(o) else 0.0
    summ = []
    for k in ["D_weather"] + shadow.NAMES:
        x = o[f"profit_{k}"].astype(float) if len(o) else pd.Series(dtype=float)
        summ.append(dict(strategy=k, n_oos_days=len(o), total_profit=round(x.sum(), 2),
                         capture=round(x.sum() / perf, 4) if perf > 0 else np.nan,
                         minus_D_capture=round((x.sum() - o.profit_D_weather.astype(float).sum()) / perf, 4)
                         if perf > 0 else np.nan,
                         first_oos_day=shadow.FIRST_OOS))
    atomic_write_csv(pd.DataFrame(summ), os.path.join(pdir, "shadow_summary.csv"))


def cmd_settle(args):
    if args.asof:
        return settle(DRY_DIR, upto=ts(args.asof), live=False)
    return settle(LIVE_DIR)


# ================================================================ 7. daily + validate
def cmd_daily(args):
    t0 = time.time()
    fails = []
    wx_fetched = None
    try:
        cmd_update(args)
        wx_fetched = str(pd.read_csv(WX_LIVE).fetched_utc.max()) if os.path.exists(WX_LIVE) else None
    except Exception as e:                           # noqa: BLE001
        fails.append("update")
        log(f"UPDATE FAILED (continuing with existing data): {e}")
    try:
        settle(LIVE_DIR)
    except Exception as e:                           # noqa: BLE001
        fails.append("settle")
        log(f"SETTLE FAILED: {e}\n{traceback.format_exc()}")
    try:
        st_ = cmd_plan(args, wx_fetched)
        if st_ == "refused":
            fails.append("plan_refused")
    except Exception as e:                           # noqa: BLE001
        fails.append("plan")
        log(f"PLAN FAILED: {e}\n{traceback.format_exc()}")
    log(f"daily done in {time.time() - t0:.0f}s; failures: {fails or 'none'}")
    if fails:
        sys.exit(2 if fails == ["plan_refused"] else 1)     # 2 = only the plan was refused (nightly.sh checks the plan itself)


def cmd_validate(args):
    """Dry run on [first, last] (asof = day before each) and compare with results/v7 / v6 / v5."""
    days = pd.date_range(args.first, args.last)
    times = []
    for d in days:
        t0 = time.time()
        make_plan(d, DRY_DIR, False, f"{dstr(d - pd.Timedelta(days=1))} 23:59 (simulated)")
        times.append(time.time() - t0)
    led = settle(DRY_DIR, upto=days[-1], live=False)
    led = led[led.date.isin([dstr(d) for d in days])].set_index("date")
    v7 = pd.read_csv("results/v7/daily_profit.csv")
    v7 = v7.pivot(index="date", columns="strategy", values="profit")
    p5 = pd.read_csv(ARCH_P, dtype={"day": str}).set_index("day")["p_weather"]
    fw = pd.read_csv(ARCH_FC_W).pivot(index="date", columns="hour", values="forecast")
    sc6 = np.load("results/v6/scenarios_v3_chosen.npz")
    bas = pd.read_csv("results/baselines/daily_profit.csv")
    bas = bas[bas.rule == "固定时钟"].set_index("date").profit
    rows = []
    for d in days:
        ds = dstr(d)
        z = load_plan(DRY_DIR, d)
        rows.append(dict(
            date=ds, p_new=float(z["p_weather"]), p_v5=p5.get(ds, np.nan),
            fc_maxabs=float(np.abs(z["forecast_w"] - fw.loc[ds].to_numpy()).max()),
            scen_maxabs=float(np.abs(z["scenarios"].astype(float) - sc6[ds].astype(float)).max()),
            D_new=led.loc[ds, "profit_D_weather"], D_v7=v7.loc[ds, "D_weather"],
            F18_new=led.loc[ds, "profit_F18"], F18_v7=v7.loc[ds, "F18 v2 g=0.5"],
            perf_new=led.loc[ds, "profit_perfect"], perf_v7=v7.loc[ds, "perfect"],
            clock_new=led.loc[ds, "profit_fixed_clock"], clock_base=bas.get(ds, np.nan),
            decision=led.loc[ds, "decision"], runtime_s=round(times[len(rows)], 1)))
    tab = pd.DataFrame(rows)
    for k in ("D", "F18", "perf", "clock"):
        ref = "base" if k == "clock" else "v7"
        tab[f"{k}_diff"] = tab[f"{k}_new"] - tab[f"{k}_{ref}"]
    pd.set_option("display.width", 250)
    print(tab.round(4).to_string(index=False))
    tab.round(5).to_csv(os.path.join(DRY_DIR, "validation_vs_v7.csv"), index=False)
    print("max |diff|:", {k: round(float(tab[f"{k}_diff"].abs().max()), 4) for k in ("D", "F18", "perf", "clock")},
          "| max |p diff|", round(float((tab.p_new - tab.p_v5).abs().max()), 6),
          "| max |forecast diff|", round(float(tab.fc_maxabs.max()), 4),
          "| max |scenario diff|", round(float(tab.scen_maxabs.max()), 4))


# ================================================================ main
def main():
    global _LOG_FH, MIN_PREV_HOURS
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["update", "plan", "settle", "daily", "validate"])
    ap.add_argument("first", nargs="?")
    ap.add_argument("last", nargs="?")
    ap.add_argument("--asof", default=None, help="dry run: simulate the evening of this date")
    ap.add_argument("--min-prev-hours", type=int, default=MIN_PREV_HOURS,
                    help="refuse the plan if fewer hours of D-1 prices are published (default 18)")
    args = ap.parse_args()
    MIN_PREV_HOURS = args.min_prev_hours
    if args.asof and args.cmd in ("update", "daily"):
        ap.error("--asof only works with plan / settle (a dry run never downloads)")
    pdir = DRY_DIR if (args.asof or args.cmd == "validate") else LIVE_DIR
    os.makedirs(pdir, exist_ok=True)
    _LOG_FH = open(os.path.join(pdir, "run_log.txt"), "a")
    lock = open(os.path.join(pdir, ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another paper_trade run holds the lock; exiting")
        sys.exit(1)
    log(f"=== paper_trade {args.cmd} {args.asof or ''} {args.first or ''} {args.last or ''}")
    {"update": cmd_update, "plan": cmd_plan, "settle": cmd_settle, "daily": cmd_daily,
     "validate": cmd_validate}[args.cmd](args)


if __name__ == "__main__":
    main()
