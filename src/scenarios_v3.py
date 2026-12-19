"""Scenario generator v3: the v2 calm/spike mixture re-centred on the WEATHER point forecast.

Used by src/run_v6.py (not a stand-alone script).

Differences to scenarios_v2 (everything else - spike library, -1/0/+1 h spike shift, zero runs,
calm cap 500, monthly kappa calibration on the 60 days before the month - is the same code path):
  centre f        = blend+weather point forecast, w = 0.5 (= results/v5 champion), extended back to
                    2025-02-01 so the first residual pools / calibration windows exist.
  residuals       = log1p(actual) - log1p(f_weather) of earlier days (< D), i.e. the weather
                    forecast's OWN out-of-sample errors.
  spike share     = p_weather (results/v5/spike_prob.csv) x P_MULT  (climatology before 2025-03-01).
  pool            = "recency": calm days of the last 120 days, half-life 45 d, weekday type x1.5 (v2)
                    "analog" : k nearest earlier calm days (<= 365 days back) in standardised
                               day-D weather-forecast space (w_tmean, w_wind_cf, w_wind_cf_eve),
                               tricube weights on the k-th neighbour distance, weekday type x1.5,
                               mild recency (half-life 180 d).
  kappa target    = coverage target of the 10-90 % band used in the monthly kappa calibration.
Tunable (on 2025 only, in run_v6): POOL, COV_TARGET, P_MULT.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forecast as fc                                     # noqa: E402
import scenarios_v2 as v2                                 # noqa: E402

OUT = "results/v6"
PT_FILE = os.path.join(OUT, "point_forecast_weather_ext.csv")
W_BLEND = 0.5
SPIKE = v2.SPIKE
ANALOG_FEATS = ["w_tmean", "w_wind_cf", "w_wind_cf_eve"]
ANALOG_K = 30
ANALOG_WINDOW = 365
ANALOG_HALFLIFE = 180

_c: dict = {}


# ------------------------------------------------------------ inputs
def weather_forecasts() -> dict:
    """{Timestamp: (24,) blend+weather forecast} for 2025-02-01 .. v2.END (out-of-sample)."""
    if "fc" in _c:
        return _c["fc"]
    if os.path.exists(PT_FILE):
        t = pd.read_csv(PT_FILE, parse_dates=["date"])
    else:
        import run_v5 as r5
        days = pd.date_range(fc.FIRST_RESID_DAY, v2.END)
        L, _ = r5.predict_lgbm(fc.FEATS + r5.WFEATS, days)
        L = L.loc[days].to_numpy()
        prof = np.array([fc._simple("profile30", d) for d in days])
        F = W_BLEND * L + (1 - W_BLEND) * prof
        os.makedirs(OUT, exist_ok=True)
        t = pd.DataFrame({"date": np.repeat(days, 24), "hour": np.tile(np.arange(24), len(days)),
                          "forecast": F.ravel()})
        t.to_csv(PT_FILE, index=False)
    piv = t.pivot(index="date", columns="hour", values="forecast")
    _c["fc"] = {d: piv.loc[d].to_numpy(dtype=float) for d in piv.index}
    return _c["fc"]


def p_weather() -> pd.Series:
    if "p" not in _c:
        s = pd.read_csv("results/v5/spike_prob.csv", parse_dates=["day"]).set_index("day")["p_weather"]
        _c["p"] = s
    return _c["p"]


def p_for(d) -> float:
    s = p_weather()
    if d in s.index:
        return float(s.loc[d])
    P, _ = fc._matrices()
    mx = P.max(1)
    y = (mx[(mx.index < d) & mx.notna()] > SPIKE)
    return float((y.sum() + 1) / (len(y) + 10))


def _dw():
    if "dw" not in _c:
        import weather as wx
        _c["dw"] = wx.daily_weather_features()[ANALOG_FEATS]
    return _c["dw"]


# ------------------------------------------------------------ pools
def _spike_lib(d):
    key = ("spk", d)
    if key not in _c:
        P, _ = fc._matrices()
        allp = P[P.index < d]
        sd = allp[allp.max(1) > SPIKE]
        shapes = []
        for _, row in sd.iterrows():
            v = row.to_numpy()
            thr = max(150.0, 2 * np.median(v))
            shapes.append(np.where(v >= thr, v, 0.0))
        shapes = np.array(shapes) if shapes else np.zeros((0, 24))
        sw = 0.5 ** ((d - sd.index).days.to_numpy() / v2.SPIKE_HALFLIFE) if len(sd) else np.zeros(0)
        _c[key] = (shapes, sw / sw.sum() if len(sw) else sw)
    return _c[key]


def pools(d: pd.Timestamp, pool: str):
    key = ("pool", d, pool)
    if key in _c:
        return _c[key]
    P, _ = fc._matrices()
    FC = weather_forecasts()
    win = v2.CALM_WINDOW if pool == "recency" else ANALOG_WINDOW
    lo = d - pd.Timedelta(days=win)
    past = P.index[(P.index < d) & (P.index >= lo) & (P.index >= fc.FIRST_RESID_DAY)]
    A = P.loc[past].to_numpy()
    F = np.array([FC[x] for x in past])
    calm = A.max(1) <= SPIKE
    cdays, CA, CF = past[calm], A[calm], F[calm]
    R = np.log1p(CA) - np.log1p(CF)
    wk = np.where((cdays.dayofweek >= 5) == (d.dayofweek >= 5), 1.5, 1.0)
    age = (d - cdays).days.to_numpy()
    if pool == "recency":
        w = 0.5 ** (age / v2.CALM_HALFLIFE) * wk
    else:
        dw = _dw()
        X = dw.reindex(cdays).to_numpy(dtype=float)
        x0 = dw.reindex([d]).to_numpy(dtype=float)[0]
        sd = np.nanstd(X, 0) + 1e-9
        dist = np.sqrt(np.nansum(((X - x0) / sd) ** 2, 1))
        k = min(ANALOG_K, len(dist))
        dk = np.sort(dist)[k - 1] * 1.0001 + 1e-9
        tri = np.clip(1 - (dist / dk) ** 3, 0, None) ** 3
        tri[np.argsort(dist)[k:]] = 0
        w = (tri + 1e-12) * wk * 0.5 ** (age / ANALOG_HALFLIFE)
    shapes, sw = _spike_lib(d)
    res = (R, CA, CF, w / w.sum(), shapes, sw)
    _c[key] = res
    return res


def gen(d, n, seed, p, kappa, pool):
    """= scenarios_v2._gen with weather centre / pools."""
    rng = np.random.default_rng(seed + int(d.strftime("%Y%m%d")))
    f = weather_forecasts()[d]
    R, CA, CF, w, shapes, sw = pools(d, pool)
    p = float(np.clip(p, 0, 1))
    k = int(np.floor(p * n))
    k += int(rng.random() < p * n - k)
    if len(shapes) == 0:
        k = 0
    idx = rng.choice(len(R), size=n, p=w)
    S = np.expm1(np.log1p(f)[None, :] + kappa * R[idx])
    zero = (CA[idx] <= 0.01) & (f[None, :] <= 1.5 * CF[idx] + 5)
    S = np.where(zero, 0.0, S)
    S = np.clip(S, 0, SPIKE)
    if k:
        j = rng.choice(len(shapes), size=k, p=sw)
        off = rng.choice([-1, 0, 1], size=k, p=[.25, .5, .25])
        for i in range(k):
            sh = np.roll(shapes[j[i]], off[i])
            if off[i] == 1:
                sh[0] = 0
            elif off[i] == -1:
                sh[-1] = 0
            S[n - k + i] = np.maximum(S[n - k + i], sh)
    return np.clip(S, 0, fc.PRICE_CAP)


def kappa(d: pd.Timestamp, pool: str, cov_target: float, p_mult: float) -> float:
    m0 = d.to_period("M").start_time
    key = ("kappa", m0, pool, cov_target, p_mult)
    if key in _c:
        return _c[key]
    P, _ = fc._matrices()
    cal = [x for x in pd.date_range(m0 - pd.Timedelta(days=v2.CAL_DAYS), m0 - pd.Timedelta(days=1))
           if x >= pd.Timestamp("2025-02-15")]
    best, bk = 9, 1.0
    for kap in v2.KAPPA_GRID:
        cov = []
        for x in cal:
            S = gen(x, 50, 0, p_mult * p_for(x), kap, pool)
            a = P.loc[x].to_numpy()
            cov.append(((a >= np.quantile(S, .1, 0)) & (a <= np.quantile(S, .9, 0))).mean())
        err = abs(np.mean(cov) - cov_target)
        if err < best:
            best, bk = err, kap
    _c[key] = bk
    return bk


def scenarios(day, pool="recency", cov_target=0.8, p_mult=1.0, n=50, seed=0) -> np.ndarray:
    d = pd.Timestamp(day).normalize()
    return gen(d, n, seed, p_mult * p_for(d), kappa(d, pool, cov_target, p_mult), pool)


# ------------------------------------------------------------ quality (per day)
QS = np.arange(0.1, 0.91, 0.1)


def day_quality(S: np.ndarray, a: np.ndarray) -> dict:
    """Coverage of the 10-90 band, CRPS (energy form, price space and log1p space), mean pinball
    loss over q = 0.1..0.9 (price space), averaged over the 24 hours."""
    S = np.asarray(S, float)
    q = np.quantile(S, QS, 0)                                    # (9, 24)
    cov = ((a >= q[0]) & (a <= q[-1])).mean()
    out = dict(cover80=cov)
    for lab, X, y in (("crps", S, a), ("crps_log", np.log1p(S), np.log1p(a))):
        t1 = np.abs(X - y[None, :]).mean(0)
        Xs = np.sort(X, 0)
        n = X.shape[0]
        i = np.arange(1, n + 1)[:, None]
        t2 = (2 * ((2 * i - n - 1) * Xs).sum(0) / n ** 2) / 2    # 0.5 E|X - X'|
        out[lab] = float((t1 - t2).mean())
    u = a[None, :] - q
    out["pinball"] = float(np.maximum(QS[:, None] * u, (QS[:, None] - 1) * u).mean())
    out["width80"] = float((q[-1] - q[0]).mean())
    return out
