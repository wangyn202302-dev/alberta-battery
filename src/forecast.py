"""Day-ahead price forecasts and scenarios for the Alberta battery (no look-ahead).

Rule: everything produced for target day D uses only prices and demand up to
the end of day D-1. Day-D demand is never used.

Public interface (for the MPC / stochastic-program workers):
    load_prices()                       -> hourly DataFrame (price, demand_mw), index = time
    point_forecast(day, method="best")  -> np.ndarray (24,)
    scenarios(day, n=50, seed=0)        -> np.ndarray (n, 24), clipped to [0, 1000]
    precompute(start, end)              -> writes results/forecast/point.csv + scenarios.npz
    load_scenarios()                    -> dict 'YYYY-MM-DD' -> (50, 24) array (from the cache)

Run from project root:  .venv/bin/python src/forecast.py
"""
import os
import sys
import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import PRICE_FILE  # noqa: E402

warnings.filterwarnings("ignore")

OUT_DIR = "results/forecast"
PRICE_CAP = 1000.0
METHODS = ["naive_yesterday", "naive_lastweek", "profile30", "ridge", "lgbm", "blend"]
BLEND_W = 0.7                 # blend = 0.7 * lgbm + 0.3 * profile30
BEST_METHOD = "blend"         # chosen in evaluate(); see results/forecast/summary.md
EVAL_START, EVAL_END = date(2025, 3, 1), date(2026, 12, 8)
FIRST_TRAIN_DAY = pd.Timestamp("2025-01-15")   # days before this lack lag history
FIRST_RESID_DAY = pd.Timestamp("2025-02-01")   # first day with an out-of-sample model forecast
RESID_WINDOW = 120            # days of past residual shapes used for scenarios
RESID_HALFLIFE = 45           # recency weighting of residual days

_cache = {}


# ----------------------------------------------------------------- data
def load_prices() -> pd.DataFrame:
    """Hourly price + demand on a complete hourly grid (DST duplicates averaged,
    rare gaps forward-filled). Index: time (hour start, Mountain, naive)."""
    if "hourly" in _cache:
        return _cache["hourly"]
    raw = pd.read_csv(PRICE_FILE, parse_dates=["time"])
    raw = raw.groupby("time")[["price", "demand_mw"]].mean()
    grid = pd.date_range(raw.index.min().normalize(),
                         raw.index.max().normalize() + pd.Timedelta(hours=23), freq="h")
    df = raw.reindex(grid).ffill().bfill()
    df.index.name = "time"
    df["price"] = df["price"].clip(0, PRICE_CAP)
    _cache["hourly"] = df
    return df


def _matrices():
    """Day x 24 matrices of price and demand, plus one extra (empty) future day
    so that tomorrow's forecast can be made."""
    if "mats" in _cache:
        return _cache["mats"]
    df = load_prices()
    d = df.index.normalize()
    P = df["price"].to_frame().assign(d=d, h=df.index.hour).pivot(index="d", columns="h", values="price")
    Dm = df["demand_mw"].to_frame().assign(d=d, h=df.index.hour).pivot(index="d", columns="h", values="demand_mw")
    nxt = P.index[-1] + pd.Timedelta(days=1)
    P.loc[nxt] = np.nan
    Dm.loc[nxt] = np.nan
    _cache["mats"] = (P, Dm)
    return P, Dm


# ------------------------------------------------------------- features
def _features():
    """Long table (day, hour) of features. Row for day D uses rows <= D-1 only
    (every quantity is built from .shift(k>=1) of the daily matrices)."""
    if "feat" in _cache:
        return _cache["feat"]
    P, Dm = _matrices()
    days = P.index
    lag = lambda M, k: M.shift(k)  # noqa: E731  row D <- row D-k
    p1, p2, p7 = lag(P, 1), lag(P, 2), lag(P, 7)
    prof7 = P.shift(1).rolling(7, min_periods=3).mean()
    prof30 = P.shift(1).rolling(30, min_periods=5).mean()
    med30 = P.shift(1).rolling(30, min_periods=5).median()
    zero14 = (P.shift(1) <= 0.01).astype(float).where(P.shift(1).notna()).rolling(14, min_periods=3).mean()
    spike30 = (P.shift(1) >= 300).astype(float).where(P.shift(1).notna()).rolling(30, min_periods=5).mean()
    d1 = lag(Dm, 1)
    d7 = Dm.shift(1).rolling(7, min_periods=3).mean()

    daily_mean1 = P.shift(1).mean(axis=1)
    daily_max1 = P.shift(1).max(axis=1)
    daily_min1 = P.shift(1).min(axis=1)
    mean7 = P.shift(1).mean(axis=1).rolling(7, min_periods=3).mean()
    max7 = P.shift(1).max(axis=1).rolling(7, min_periods=3).mean()
    last_price = P.shift(1)[23]
    dmean1 = Dm.shift(1).mean(axis=1)
    dmax1 = Dm.shift(1).max(axis=1)
    dmean7 = Dm.shift(1).mean(axis=1).rolling(7, min_periods=3).mean()

    rows = []
    for h in range(24):
        f = pd.DataFrame(index=days)
        f["hour"] = h
        f["dow"] = days.dayofweek
        f["month"] = days.month
        f["doy_s"] = np.sin(2 * np.pi * days.dayofyear / 365.25)
        f["doy_c"] = np.cos(2 * np.pi * days.dayofyear / 365.25)
        f["p_lag1"] = p1[h]
        f["p_lag2"] = p2[h]
        f["p_lag7"] = p7[h]
        f["prof7"] = prof7[h]
        f["prof30"] = prof30[h]
        f["med30"] = med30[h]
        f["zero14"] = zero14[h]
        f["spike30"] = spike30[h]
        f["mean1"] = daily_mean1
        f["max1"] = daily_max1
        f["min1"] = daily_min1
        f["mean7"] = mean7
        f["max7"] = max7
        f["last_price"] = last_price
        f["dem_lag1"] = d1[h]
        f["dem7_h"] = d7[h]
        f["dem_mean1"] = dmean1
        f["dem_max1"] = dmax1
        f["dem_mean7"] = dmean7
        f["y"] = P[h]
        rows.append(f)
    F = pd.concat(rows).rename_axis("day").reset_index().sort_values(["day", "hour"]).reset_index(drop=True)
    _cache["feat"] = F
    return F


FEATS = ["hour", "dow", "month", "doy_s", "doy_c", "p_lag1", "p_lag2", "p_lag7", "prof7",
         "prof30", "med30", "zero14", "spike30", "mean1", "max1", "min1", "mean7", "max7",
         "last_price", "dem_lag1", "dem7_h", "dem_mean1", "dem_max1", "dem_mean7"]


def _train_model(kind: str, month_start: pd.Timestamp):
    """Fit on all target days strictly before month_start (expanding window,
    refit once per month). Target: log1p(price), which keeps spikes from
    dominating and helps the within-day ranking."""
    key = (kind, month_start)
    if key in _cache:
        return _cache[key]
    F = _features()
    tr = F[(F["day"] >= FIRST_TRAIN_DAY) & (F["day"] < month_start)].dropna(subset=FEATS + ["y"])
    X, y = tr[FEATS].to_numpy(), np.log1p(tr["y"].to_numpy())
    if kind == "lgbm":
        import lightgbm as lgb
        w = 0.5 ** ((month_start - tr["day"]).dt.days.to_numpy() / 365.0)   # mild recency weight
        m = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.03, num_leaves=15,
                              min_child_samples=40, subsample=0.8, subsample_freq=1,
                              colsample_bytree=0.8, reg_lambda=1.0, verbose=-1, random_state=0)
        m.fit(X, y, sample_weight=w)
    elif kind == "ridge":
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import OneHotEncoder, StandardScaler
        from sklearn.compose import ColumnTransformer
        cat = [FEATS.index("hour"), FEATS.index("dow")]
        num = [i for i in range(len(FEATS)) if i not in cat]
        Xl = X.copy()
        price_cols = [FEATS.index(c) for c in ["p_lag1", "p_lag2", "p_lag7", "prof7", "prof30", "med30",
                                                "mean1", "max1", "min1", "mean7", "max7", "last_price"]]
        Xl[:, price_cols] = np.log1p(Xl[:, price_cols])
        ct = ColumnTransformer([("c", OneHotEncoder(handle_unknown="ignore"), cat),
                                ("n", StandardScaler(), num)])
        m = make_pipeline(ct, Ridge(alpha=3.0))
        m.fit(Xl, y)
        m._price_cols = price_cols
    else:
        raise ValueError(kind)
    _cache[key] = m
    return m


def _predict_model(kind: str, days) -> pd.DataFrame:
    """Out-of-sample model forecasts for a list of days -> DataFrame day x 24."""
    F = _features()
    days = pd.DatetimeIndex(pd.to_datetime(list(days))).normalize()
    sub = F[F["day"].isin(days)]
    out = {}
    for ms, g in sub.groupby(sub["day"].dt.to_period("M").dt.start_time):
        m = _train_model(kind, ms)
        X = g[FEATS].to_numpy(dtype=float).copy()
        if kind == "ridge":
            X[:, m._price_cols] = np.log1p(X[:, m._price_cols])
            X = np.nan_to_num(X, nan=0.0)
        pred = np.clip(np.expm1(m.predict(X)), 0, PRICE_CAP)
        for (d, h), v in zip(zip(g["day"], g["hour"]), pred):
            out.setdefault(d, np.zeros(24))[h] = v
    return pd.DataFrame(out).T.sort_index()


def _simple(method: str, d: pd.Timestamp) -> np.ndarray:
    P, _ = _matrices()
    i = P.index.get_loc(d)
    if method == "naive_yesterday":
        v = P.iloc[i - 1].to_numpy()
    elif method == "naive_lastweek":
        v = P.iloc[i - 7].to_numpy()
    elif method == "profile30":
        v = P.iloc[max(0, i - 30):i].mean().to_numpy()
    else:
        raise ValueError(method)
    return np.clip(v, 0, PRICE_CAP)


# --------------------------------------------------------------- public
def point_forecast(day, method: str = "best") -> np.ndarray:
    """24 hourly price forecasts (CAD/MWh) for `day`, using data up to day-1 only."""
    if method == "best":
        method = BEST_METHOD
    d = pd.Timestamp(day).normalize()
    if method == "blend":
        return BLEND_W * point_forecast(d, "lgbm") + (1 - BLEND_W) * _simple("profile30", d)
    if method in ("lgbm", "ridge"):
        key = ("pt", method, d)
        if key not in _cache:
            _cache[key] = _predict_model(method, [d]).loc[d].to_numpy()
        return _cache[key].copy()
    return _simple(method, d)


def _residual_pool(d: pd.Timestamp):
    """Whole-day residual vectors (actual - best forecast) of past days in
    [d-RESID_WINDOW, d-1], each made out-of-sample at its own time."""
    P, _ = _matrices()
    past = P.index[(P.index < d) & (P.index >= d - pd.Timedelta(days=RESID_WINDOW))
                   & (P.index >= FIRST_RESID_DAY)]
    fc = _cached_best_forecasts(past)
    act = P.loc[past].to_numpy()
    return past, act - fc, fc


def _cached_best_forecasts(days) -> np.ndarray:
    """Best-method forecasts for many days, memoised per day."""
    store = _cache.setdefault("best_fc", {})
    missing = [x for x in days if x not in store]
    if missing:
        if BEST_METHOD in ("lgbm", "ridge", "blend"):
            df = _predict_model("lgbm" if BEST_METHOD == "blend" else BEST_METHOD, missing)
            for x in missing:
                v = df.loc[x].to_numpy()
                if BEST_METHOD == "blend":
                    v = BLEND_W * v + (1 - BLEND_W) * _simple("profile30", x)
                store[x] = v
        else:
            for x in missing:
                store[x] = _simple(BEST_METHOD, x)
    return np.array([store[x] for x in days])


def scenarios(day, n: int = 50, seed: int = 0) -> np.ndarray:
    """n plausible full price paths for `day` (shape (n, 24), CAD/MWh, in [0, 1000]).

    Method: residual-day bootstrap. Take the best point forecast for `day`, then
    add the whole 24-hour error vector of a randomly drawn past day (recent days
    more likely; same-weekday-type days preferred). Errors are rescaled by the
    ratio of today's forecast level to that day's forecast level (bounded), so
    a calm day does not get a huge negative residual. Because whole days are
    copied, evening spike clusters, runs of zeros and hour-to-hour correlation
    are kept. Only days <= day-1 are used.
    """
    d = pd.Timestamp(day).normalize()
    rng = np.random.default_rng(seed + int(d.strftime("%Y%m%d")))
    f = point_forecast(d, "best")
    past, R, fc_past = _residual_pool(d)
    age = (d - past).days.to_numpy()
    w = 0.5 ** (age / RESID_HALFLIFE)
    same_type = (past.dayofweek >= 5) == (d.dayofweek >= 5)
    w = w * np.where(same_type, 1.5, 1.0)
    w /= w.sum()
    idx = rng.choice(len(past), size=n, replace=True, p=w)
    lvl_today = f.mean() + 10.0
    scale = np.clip(lvl_today / (fc_past[idx].mean(axis=1) + 10.0), 0.5, 2.0)
    S = f[None, :] + R[idx] * scale[:, None]
    # lift the floor: a residual that would push below 0 means "price hit the floor"
    return np.clip(S, 0.0, PRICE_CAP)


def load_scenarios(path: str = os.path.join(OUT_DIR, "scenarios.npz")) -> dict:
    """Cached scenarios: dict 'YYYY-MM-DD' -> (50, 24) array."""
    z = np.load(path)
    return {k: z[k] for k in z.files}


# ------------------------------------------------------------ precompute
def _daterange(start, end):
    return pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="D")


def precompute(start=EVAL_START, end=EVAL_END, n: int = 50):
    """Write results/forecast/point.csv (date, hour, method, forecast, actual)
    for every method and results/forecast/scenarios.npz (date -> (n, 24))."""
    os.makedirs(OUT_DIR, exist_ok=True)
    P, _ = _matrices()
    days = _daterange(start, end)
    recs = []
    preds = {}
    for m in ("lgbm", "ridge"):
        preds[m] = _predict_model(m, days)
    for d in days:
        act = P.loc[d].to_numpy()
        for m in METHODS:
            if m == "blend":
                fc = BLEND_W * preds["lgbm"].loc[d].to_numpy() + (1 - BLEND_W) * _simple("profile30", d)
            else:
                fc = preds[m].loc[d].to_numpy() if m in preds else _simple(m, d)
            for h in range(24):
                recs.append((d.date().isoformat(), h, m, round(float(fc[h]), 3), float(act[h])))
    point = pd.DataFrame(recs, columns=["date", "hour", "method", "forecast", "actual"])
    point.to_csv(os.path.join(OUT_DIR, "point.csv"), index=False)
    # warm the residual cache in one shot (all days needed by any scenario)
    _cached_best_forecasts(list(P.index[(P.index >= FIRST_RESID_DAY)
                                        & (P.index <= days[-1])]))
    sc = {d.date().isoformat(): scenarios(d, n=n).astype(np.float32) for d in days}
    np.savez_compressed(os.path.join(OUT_DIR, "scenarios.npz"), **sc)
    return point, sc


# ------------------------------------------------------------- evaluation
def _day_metrics(fc: np.ndarray, act: np.ndarray):
    from scipy.stats import spearmanr
    rho = spearmanr(fc, act).statistic if np.ptp(act) > 0 and np.ptp(fc) > 0 else np.nan
    srt = np.sort(act)
    lo2, hi2 = np.argsort(fc, kind="stable")[:2], np.argsort(-fc, kind="stable")[:2]
    # a pick counts as a hit if its actual price is within the true cheapest-2 /
    # priciest-2 level (handles ties such as several hours at 0)
    lo_hit = np.mean(act[lo2] <= srt[1] + 1e-9)
    hi_hit = np.mean(act[hi2] >= srt[-2] - 1e-9)
    spread = act[hi2].mean() - act[lo2].mean()           # captured by forecast picks
    best_spread = srt[-2:].mean() - srt[:2].mean()      # perfect picks
    return rho, lo_hit, hi_hit, spread, best_spread


def evaluate(point: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for m, g in point.groupby("method"):
        e = g["forecast"] - g["actual"]
        dm = [_day_metrics(x["forecast"].to_numpy(), x["actual"].to_numpy()) for _, x in g.groupby("date")]
        dm = np.array(dm, dtype=float)
        rows.append(dict(method=m, MAE=e.abs().mean(), RMSE=np.sqrt((e ** 2).mean()),
                         spearman=np.nanmean(dm[:, 0]), bottom2_hit=dm[:, 1].mean(),
                         top2_hit=dm[:, 2].mean(), spread_captured=dm[:, 3].mean(),
                         spread_share=dm[:, 3].sum() / dm[:, 4].sum()))
    return pd.DataFrame(rows).set_index("method").loc[METHODS]


def scenario_quality(point: pd.DataFrame, sc: dict) -> dict:
    act = point[point["method"] == METHODS[0]].pivot(index="date", columns="hour", values="actual")
    S = np.stack([sc[d] for d in act.index])               # (days, n, 24)
    A = act.to_numpy()
    q10, q90 = np.quantile(S, 0.1, axis=1), np.quantile(S, 0.9, axis=1)
    q05, q95 = np.quantile(S, 0.05, axis=1), np.quantile(S, 0.95, axis=1)
    spike_day = A.max(axis=1) > 500
    sc_spike = (S.max(axis=2) > 500)                       # (days, n)
    zero_act = (A <= 0.01).mean()
    zero_sc = (S <= 0.01).mean()
    return dict(
        cover_10_90=float(((A >= q10) & (A <= q90)).mean()),
        cover_5_95=float(((A >= q05) & (A <= q95)).mean()),
        spike_days=int(spike_day.sum()),
        spike_days_with_any_scen_spike=float(sc_spike[spike_day].any(axis=1).mean()),
        calm_days_with_any_scen_spike=float(sc_spike[~spike_day].any(axis=1).mean()),
        mean_share_scen_spiking_spikedays=float(sc_spike[spike_day].mean()),
        mean_share_scen_spiking_calmdays=float(sc_spike[~spike_day].mean()),
        actual_spike_day_rate=float(spike_day.mean()),
        scen_spike_day_rate=float(sc_spike.mean()),
        zero_rate_actual=float(zero_act), zero_rate_scen=float(zero_sc),
        lag1_corr_actual=float(np.corrcoef(A[:, :-1].ravel(), A[:, 1:].ravel())[0, 1]),
        lag1_corr_scen=float(np.corrcoef(S[:, :, :-1].ravel(), S[:, :, 1:].ravel())[0, 1]),
    )


def plot_examples(point: pd.DataFrame, sc: dict, path: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    act = point[point["method"] == BEST_METHOD].pivot(index="date", columns="hour", values="actual")
    fc = point[point["method"] == BEST_METHOD].pivot(index="date", columns="hour", values="forecast")
    mx = act.max(axis=1)
    picks = [mx[mx.between(40, 80)].index[len(mx[mx.between(40, 80)]) // 2],   # calm day
             mx.idxmax(),                                                    # biggest spike
             mx[mx.between(300, 600)].index[-1],                             # moderate spike
             act.index[(act <= 0.01).sum(axis=1).argmax()]]                  # many zeros
    titles = ["平静日", "最大尖峰日", "中等尖峰日", "很多 0 价小时"]
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    hrs = np.arange(24)
    for ax, d, t in zip(axes.ravel(), picks, titles):
        S = sc[d]
        for row in S:
            ax.plot(hrs, row, color="#9aa7b8", lw=0.6, alpha=0.35)
        ax.fill_between(hrs, np.quantile(S, 0.1, axis=0), np.quantile(S, 0.9, axis=0),
                        color="#5b8def", alpha=0.25, label="情景 10–90%")
        ax.plot(hrs, fc.loc[d], color="#1f4fb4", lw=2, label="点预测 (blend)")
        ax.plot(hrs, act.loc[d], color="#d6452f", lw=2, marker="o", ms=3, label="实际")
        ax.set_title(f"{t}  {d}")
        ax.set_xlabel("小时")
        ax.set_ylabel("加元/MWh")
        ax.set_xticks(range(0, 24, 3))
    axes[0, 0].legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    import time
    t0 = time.time()
    point, sc = precompute()
    print(f"precompute done in {time.time() - t0:.0f}s, {len(sc)} days")
    met = evaluate(point)
    met.round(3).to_csv(os.path.join(OUT_DIR, "metrics.csv"))
    print(met.round(3).to_string())
    q = scenario_quality(point, sc)
    pd.Series(q).to_csv(os.path.join(OUT_DIR, "scenario_quality.csv"), header=["value"])
    for k, v in q.items():
        print(f"{k:40s} {v:.3f}")
    plot_examples(point, sc, os.path.join(OUT_DIR, "scenario_examples.png"))
    print(f"total {time.time() - t0:.0f}s")
