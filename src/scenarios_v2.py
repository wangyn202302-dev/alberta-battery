"""Scenario generator v2: calibrated calm/spike mixture with a spike-day probability model.

Run from project root:   .venv/bin/python src/scenarios_v2.py
  -> results/v2/spike_prob.csv, spike_model_eval.csv, spike_reliability.png,
     scenarios_v2.npz, scenarios_v2_calmonly.npz (ablation), scenario_quality_v2.csv, scenario_compare.png

Everything made for target day D uses information up to the end of day D-1 only.

1) Spike-day model.  y_D = 1 if max price of day D > 500.
   Logistic regression (standardised features, L2, C=0.05; C picked on 2025 only), refit at the start of
   every month on all earlier days (expanding window, first train day 2025-01-15).
   Features (all from <= D-1): yesterday's max/mean (log), mean daily max of last 7
   days, number of spike days in the last 7 / 30 days, hours > 300 last 7 days,
   std of log price last 7 days, zero-price share last 14 days, yesterday's peak
   and 7-day mean demand, demand trend, month (sin/cos), weekend flag, the max of
   the day-D point forecast, and AESO features (how much AESO's own short-term
   forecast under-predicted price/load yesterday; see aeso_forecasts.py).
   Until 8 spike days exist in the training set the model falls back to climatology.
   Climatology = share of spike days among all earlier days (expanding).
   Hour profile: P(hour h > 500 | spike day) from earlier spike days, smoothed
   (+-1 h kernel).  Per-hour spike prob = p_day * that profile.

2) Scenarios (n per day): k_spike = stochastic rounding of p_day * n spike
   scenarios, the rest calm.
   calm : log1p(s) = log1p(f) + kappa * r, where f = point forecast (blend) and r is
          the whole-day log residual of a randomly drawn earlier CALM day (max <= 500)
          from the last 120 days (recency half-life 45 d, same weekday type x1.5).
          Hours where the drawn day was at 0 and today's forecast is not much higher
          than that day's forecast are set to 0 (keeps zero runs).  Capped at 500.
          kappa (dispersion) is re-chosen each month so that the 10-90 % band of
          the previous 60 days covers ~80 % (grid 0.5 .. 1.6).
   spike: a calm scenario, then the spike window of a randomly drawn earlier spike
          day (hours priced >= max(150, 2 x that day's median)), shifted by
          -1/0/+1 h (p = .25/.5/.25), max'ed in.  So spike timing, duration and
          height follow the empirical conditional distribution of earlier spikes.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forecast as fc                                     # noqa: E402
from aeso_forecasts import ex_ante_daily_features          # noqa: E402

OUT = "results/v2"
SCEN_FILE = os.path.join(OUT, "scenarios_v2.npz")
PROB_FILE = os.path.join(OUT, "spike_prob.csv")
START, END = "2025-03-01", "2026-12-08"
SPIKE = 500.0
FIRST_TRAIN = pd.Timestamp("2025-01-15")
MIN_POS = 8
LR_C = 0.05          # chosen on 2025 test months only (C in 0.3/0.05/0.01); 2026 is held out
CALM_WINDOW, CALM_HALFLIFE = 120, 45
SPIKE_HALFLIFE = 180
KAPPA_GRID = np.round(np.arange(0.5, 1.61, 0.1), 2)
CAL_DAYS = 60

_c: dict = {}


# ======================================================== spike-day model
def daily_features(use_aeso: bool = True) -> pd.DataFrame:
    key = ("feat", use_aeso)
    if key in _c:
        return _c[key]
    P, Dm = fc._matrices()
    mx, mn = P.max(1), P.mean(1)
    spk = (mx > SPIKE).astype(float).where(mx.notna())
    lp = np.log1p(P)
    f = pd.DataFrame(index=P.index)
    f["lmax1"] = np.log1p(mx.shift(1))
    f["lmean1"] = np.log1p(mn.shift(1))
    f["lmax7"] = np.log1p(mx.shift(1).rolling(7, min_periods=3).mean())
    f["spk7"] = spk.shift(1).rolling(7, min_periods=3).sum()
    f["spk30"] = spk.shift(1).rolling(30, min_periods=5).mean()
    f["h300_7"] = (P > 300).sum(1).where(mx.notna()).shift(1).rolling(7, min_periods=3).sum()
    f["lstd7"] = lp.stack().groupby(level=0).std().reindex(P.index).shift(1).rolling(7, min_periods=3).mean()
    f["zero14"] = (P <= 0.01).mean(1).where(mx.notna()).shift(1).rolling(14, min_periods=3).mean()
    f["dmax1"] = Dm.max(1).shift(1) / 1000
    f["dmean7"] = Dm.mean(1).shift(1).rolling(7, min_periods=3).mean() / 1000
    f["dtrend"] = f["dmax1"] - Dm.max(1).shift(1).rolling(7, min_periods=3).mean() / 1000
    f["m_s"] = np.sin(2 * np.pi * P.index.month / 12)
    f["m_c"] = np.cos(2 * np.pi * P.index.month / 12)
    f["wkend"] = (P.index.dayofweek >= 5).astype(float)
    _best_fc(fc.FIRST_RESID_DAY)
    fmax = pd.Series({d: _best_fc(d).max() for d in P.index if d >= fc.FIRST_RESID_DAY and d in _c["fc"]})
    f["lfcmax"] = np.log1p(fmax.reindex(P.index))
    if use_aeso:
        a = ex_ante_daily_features().reindex(P.index)
        f["aeso_perr_mean"] = a["aeso_perr_mean"]
        f["aeso_under100"] = a["aeso_under100_hours"]
        f["aeso_under100_7"] = a["aeso_under100_7"]
        f["aeso_lerr_mean"] = a["aeso_lerr_mean"] / 100
    f["y"] = (mx > SPIKE).astype(float).where(mx.notna())
    _c[key] = f
    return f


def _best_fc(d) -> np.ndarray:
    """Blend point forecast for day d (memoised, out-of-sample)."""
    store = _c.setdefault("fc", {})
    if d not in store:
        _warm_forecasts()
    return store[d]


def _warm_forecasts():
    P, _ = fc._matrices()
    days = list(P.index[(P.index >= fc.FIRST_RESID_DAY) & P.max(1).notna()])
    arr = fc._cached_best_forecasts(days)
    _c.setdefault("fc", {}).update({d: v for d, v in zip(days, arr)})


def spike_model_probs(use_aeso: bool = True, start=START, end=END) -> pd.DataFrame:
    """Out-of-sample p_day for every day in [start, end] (+ climatology)."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    F = daily_features(use_aeso)
    X_cols = [c for c in F.columns if c != "y"]
    days = pd.date_range(start, end)
    out = []
    for ms, g in pd.Series(days, index=days).groupby(days.to_period("M")):
        m0 = g.index[0].to_period("M").start_time
        tr = F[(F.index >= FIRST_TRAIN) & (F.index < m0)].dropna()
        hist = F["y"][F.index < m0].dropna()
        clim = (hist.sum() + 1) / (len(hist) + 10)
        te = F.loc[g.index, X_cols].ffill().fillna(0)
        if tr["y"].sum() >= MIN_POS:
            mdl = make_pipeline(StandardScaler(), LogisticRegression(C=LR_C, max_iter=2000))
            mdl.fit(tr[X_cols], tr["y"])
            p = mdl.predict_proba(te)[:, 1]
        else:
            p = np.full(len(g), clim)
        for d, pi in zip(g.index, p):
            # climatology for day d itself uses all days < d
            hd = F["y"][F.index < d].dropna()
            out.append((d, pi, (hd.sum() + 1) / (len(hd) + 10), F.loc[d, "y"]))
    return pd.DataFrame(out, columns=["day", "p", "clim", "y"]).set_index("day")


def hour_profile(d: pd.Timestamp) -> np.ndarray:
    """P(hour h > 500 | spike day), from spike days before d, smoothed
    (+-1 h kernel, shrunk 10% toward the all-hour average)."""
    P, _ = fc._matrices()
    past = P[(P.index < d)]
    sp = past[past.max(1) > SPIKE]
    if len(sp) == 0:
        return np.full(24, 2.5 / 24)
    fr = (sp.to_numpy() > SPIKE).mean(0)
    k = np.convolve(np.r_[fr[-1], fr, fr[0]], [0.25, 0.5, 0.25], "valid")
    return 0.9 * k + 0.1 * k.mean()


def eval_spike(pr: pd.DataFrame) -> dict:
    from sklearn.metrics import roc_auc_score, brier_score_loss
    y = pr["y"].to_numpy()
    out = {}
    for col in ("p", "clim"):
        out[f"auc_{col}"] = roc_auc_score(y, pr[col]) if col == "p" else roc_auc_score(y, pr[col] + 1e-9 * np.arange(len(y)))
        out[f"brier_{col}"] = brier_score_loss(y, pr[col])
    out["brier_skill"] = 1 - out["brier_p"] / out["brier_clim"]
    q = pr["p"].quantile(0.8)
    top = pr["p"] >= q
    out["base_rate"] = y.mean()
    out["rate_top20pct"] = y[top].mean()
    out["lift_top20pct"] = y[top].mean() / y.mean()
    out["share_spikes_in_top20pct"] = y[top].sum() / y.sum()
    out["mean_p_spikedays"] = pr.loc[pr.y == 1, "p"].mean()
    out["mean_p_calmdays"] = pr.loc[pr.y == 0, "p"].mean()
    return out


def reliability(pr: pd.DataFrame, bins=(0, .05, .1, .2, .3, .5, 1.0)) -> pd.DataFrame:
    b = pd.cut(pr["p"], bins, include_lowest=True)
    return pr.groupby(b, observed=True).agg(n=("y", "size"), mean_p=("p", "mean"), freq=("y", "mean"))


# ======================================================== scenarios
def _pools(d: pd.Timestamp):
    P, _ = fc._matrices()
    key = ("pool", d)
    if key in _c:
        return _c[key]
    lo = d - pd.Timedelta(days=CALM_WINDOW)
    past = P.index[(P.index < d) & (P.index >= lo) & (P.index >= fc.FIRST_RESID_DAY)]
    A = P.loc[past].to_numpy()
    F = np.array([_best_fc(x) for x in past])
    calm = A.max(1) <= SPIKE
    cdays, CA, CF = past[calm], A[calm], F[calm]
    R = np.log1p(CA) - np.log1p(CF)
    age = (d - cdays).days.to_numpy()
    w = 0.5 ** (age / CALM_HALFLIFE) * np.where((cdays.dayofweek >= 5) == (d.dayofweek >= 5), 1.5, 1.0)
    # spike library: all earlier spike days
    allp = P[P.index < d]
    sd = allp[allp.max(1) > SPIKE]
    shapes = []
    for _, row in sd.iterrows():
        v = row.to_numpy()
        thr = max(150.0, 2 * np.median(v))
        shapes.append(np.where(v >= thr, v, 0.0))
    shapes = np.array(shapes) if shapes else np.zeros((0, 24))
    sw = 0.5 ** ((d - sd.index).days.to_numpy() / SPIKE_HALFLIFE) if len(sd) else np.zeros(0)
    res = (R, CA, CF, w / w.sum(), shapes, sw / sw.sum() if len(sw) else sw)
    _c[key] = res
    return res


def _gen(d, n, seed, p, kappa):
    rng = np.random.default_rng(seed + int(d.strftime("%Y%m%d")))
    f = _best_fc(d)
    R, CA, CF, w, shapes, sw = _pools(d)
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


def _probs():
    if "probs" not in _c:
        if os.path.exists(PROB_FILE):
            _c["probs"] = pd.read_csv(PROB_FILE, parse_dates=["day"]).set_index("day")
        else:
            _c["probs"] = spike_model_probs()
    return _c["probs"]


def _kappa(d: pd.Timestamp) -> float:
    """Dispersion chosen on the CAL_DAYS days before the month of d."""
    m0 = d.to_period("M").start_time
    if ("kappa", m0) in _c:
        return _c[("kappa", m0)]
    P, _ = fc._matrices()
    pr = _probs()
    cal = [x for x in pd.date_range(m0 - pd.Timedelta(days=CAL_DAYS), m0 - pd.Timedelta(days=1))
           if x >= pd.Timestamp("2025-02-15")]
    best, bk = 9, 1.0
    for kap in KAPPA_GRID:
        cov = []
        for x in cal:
            S = _gen(x, 50, 0, _p_for(x), kap)
            a = P.loc[x].to_numpy()
            cov.append(((a >= np.quantile(S, .1, 0)) & (a <= np.quantile(S, .9, 0))).mean())
        err = abs(np.mean(cov) - 0.8)
        if err < best:
            best, bk = err, kap
    _c[("kappa", m0)] = bk
    return bk


def _p_for(d):
    pr = _probs()
    if d in pr.index:
        return float(pr.loc[d, "p"])
    F = daily_features()                       # calibration days before START
    hd = F["y"][F.index < d].dropna()
    return float((hd.sum() + 1) / (len(hd) + 10))


def scenarios(day, n: int = 50, seed: int = 0) -> np.ndarray:
    """n price paths for `day`, shape (n, 24), CAD/MWh in [0, 1000]; uses data <= day-1."""
    d = pd.Timestamp(day).normalize()
    return _gen(d, n, seed, _p_for(d), _kappa(d))


def load_scenarios(path: str = SCEN_FILE) -> dict:
    z = np.load(path)
    return {k: z[k] for k in z.files}


def load_spike_probs() -> pd.DataFrame:
    return pd.read_csv(PROB_FILE, parse_dates=["day"]).set_index("day")


# ======================================================== diagnostics
def quality(SC: dict, days) -> dict:
    P, _ = fc._matrices()
    A = P.loc[pd.DatetimeIndex(days)].to_numpy()
    S = np.stack([SC[d] for d in days]).astype(float)
    F = np.array([_best_fc(pd.Timestamp(d)) for d in days])
    M = S.mean(1)
    q10, q90 = np.quantile(S, .1, 1), np.quantile(S, .9, 1)
    spk = A.max(1) > SPIKE
    ss = S.max(2) > SPIKE
    return dict(
        bias_mean_vs_actual=float((M - A).mean()),
        bias_mean_vs_point=float((M - F).mean()),
        bias_point_vs_actual=float((F - A).mean()),
        mae_scen_mean=float(np.abs(M - A).mean()),
        mae_scen_median=float(np.abs(np.median(S, 1) - A).mean()),
        mae_point=float(np.abs(F - A).mean()),
        cover_10_90=float(((A >= q10) & (A <= q90)).mean()),
        cover_10_90_calmdays=float(((A >= q10) & (A <= q90))[~spk].mean()),
        cover_10_90_spikedays=float(((A >= q10) & (A <= q90))[spk].mean()),
        share_scen_spiking_spikedays=float(ss[spk].mean()),
        share_scen_spiking_calmdays=float(ss[~spk].mean()),
        discrimination_ratio=float(ss[spk].mean() / max(ss[~spk].mean(), 1e-9)),
        days_any_spike_scen_spikedays=float(ss[spk].any(1).mean()),
        days_any_spike_scen_calmdays=float(ss[~spk].any(1).mean()),
        zero_rate_actual=float((A <= .01).mean()), zero_rate_scen=float((S <= .01).mean()),
        lag1_corr_actual=float(np.corrcoef(A[:, :-1].ravel(), A[:, 1:].ravel())[0, 1]),
        lag1_corr_scen=float(np.corrcoef(S[:, :, :-1].ravel(), S[:, :, 1:].ravel())[0, 1]),
    )


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def plot_reliability(pr, pr_noaeso, path):
    plt = _plt()
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(11, 4.6))
    for df, lab, col in ((pr, "逻辑回归（含 AESO 特征）", "#257de0"),
                         (pr_noaeso, "逻辑回归（只用电价/负荷）", "#f47230")):
        r = reliability(df)
        ax.plot(r.mean_p, r.freq, "o-", color=col, label=lab)
        for _, row in r.iterrows():
            ax.annotate(int(row.n), (row.mean_p, row.freq), fontsize=7, color=col,
                        xytext=(3, 3), textcoords="offset points")
    r = reliability(pr.assign(p=pr.clim), bins=(0, .08, .1, .12, .15, .2, 1))
    ax.plot(r.mean_p, r.freq, "s--", color="#999", label="气候平均（过去尖峰日比例）")
    ax.plot([0, .7], [0, .7], color="#ccc", lw=1)
    ax.set_xlabel("预测的尖峰日概率"); ax.set_ylabel("实际尖峰日比例")
    ax.set_title("可靠性图（数字 = 该档天数）"); ax.legend(fontsize=8, frameon=False)
    ax2.hist([pr.loc[pr.y == 0, "p"], pr.loc[pr.y == 1, "p"]], bins=20, density=True,
             color=["#9aa7b8", "#d6452f"], label=["平静日", "尖峰日（最高价 > 500）"])
    ax2.set_xlabel("预测概率"); ax2.set_ylabel("密度"); ax2.legend(fontsize=8, frameon=False)
    ax2.set_title("尖峰日 vs 平静日的预测概率分布")
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


def plot_compare(SC1, SC2, days_pick, titles, path):
    plt = _plt()
    P, _ = fc._matrices()
    pr = _probs()
    fig, axes = plt.subplots(2, len(days_pick), figsize=(4.2 * len(days_pick), 7.5), sharey="col")
    hrs = np.arange(24)
    for j, (d, t) in enumerate(zip(days_pick, titles)):
        a = P.loc[pd.Timestamp(d)].to_numpy()
        f = _best_fc(pd.Timestamp(d))
        for i, (SC, lab) in enumerate(((SC1, "v1"), (SC2, "v2"))):
            ax = axes[i, j]
            S = SC[d].astype(float)
            for row in S:
                spk = row.max() > SPIKE
                ax.plot(hrs, row, color="#d6452f" if spk else "#9aa7b8", lw=.6, alpha=.45 if spk else .3)
            ax.fill_between(hrs, np.quantile(S, .1, 0), np.quantile(S, .9, 0), color="#5b8def", alpha=.25)
            ax.plot(hrs, f, color="#1f4fb4", lw=1.8, label="点预测")
            ax.plot(hrs, S.mean(0), color="#f2a600", lw=1.8, ls="--", label="情景均值")
            ax.plot(hrs, a, color="k", lw=1.8, marker="o", ms=2.5, label="实际")
            share = (S.max(1) > SPIKE).mean()
            extra = f"，模型 p={pr.loc[pd.Timestamp(d), 'p']:.2f}" if lab == "v2" else ""
            ax.set_title(f"{lab} {t} {d}\n尖峰情景 {share:.0%}{extra}", fontsize=9)
            ax.set_xticks(range(0, 24, 4))
            if j == 0:
                ax.set_ylabel("加元/MWh")
    axes[0, 0].legend(fontsize=7, frameon=False, loc="upper left")
    fig.suptitle("v1（点预测 + 随机过去一天误差） vs v2（校准的平静/尖峰混合）；红线 = 超过 500 的情景，蓝带 = 10–90%", fontsize=10)
    fig.tight_layout(); fig.savefig(path, dpi=125); plt.close(fig)


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    _warm_forecasts()
    print(f"forecasts warmed {time.time() - t0:.0f}s", flush=True)
    pr = spike_model_probs(True)
    pr0 = spike_model_probs(False)
    pr.reset_index().to_csv(PROB_FILE, index=False)
    _c["probs"] = pr
    ev = pd.DataFrame({"with_aeso": eval_spike(pr), "price_demand_only": eval_spike(pr0)})
    # per-hour spike probability (peak-hour proxy) vs hours > 500
    from sklearn.metrics import roc_auc_score, brier_score_loss
    P, _ = fc._matrices()
    ph, yh = [], []
    for d in pr.index:
        ph.append(pr.loc[d, "p"] * hour_profile(d))
        yh.append(P.loc[d].to_numpy() > SPIKE)
    ph, yh = np.concatenate(ph), np.concatenate(yh)
    ev.loc["hourly_auc", "with_aeso"] = roc_auc_score(yh, ph)
    ev.loc["hourly_brier", "with_aeso"] = brier_score_loss(yh, np.clip(ph, 0, 1))
    ev.loc["hourly_base_rate", "with_aeso"] = yh.mean()
    ev.loc["hourly_mean_p", "with_aeso"] = ph.mean()
    clim_h = np.concatenate([pr.loc[d, "clim"] * hour_profile(d) for d in pr.index])
    ev.loc["hourly_brier_clim", "with_aeso"] = brier_score_loss(yh, clim_h)
    for per, msk in (("2025", pr.index < "2026-01-01"), ("2026_heldout", pr.index >= "2026-01-01")):
        for nm, dfp in (("with_aeso", pr), ("price_demand_only", pr0)):
            e = eval_spike(dfp[msk])
            ev.loc[f"auc_{per}", nm] = e["auc_p"]
            ev.loc[f"brier_skill_{per}", nm] = e["brier_skill"]
    ev.round(4).to_csv(os.path.join(OUT, "spike_model_eval.csv"))
    reliability(pr).round(4).to_csv(os.path.join(OUT, "spike_reliability.csv"))
    print(ev.round(3).to_string())
    print(reliability(pr).round(3).to_string())
    plot_reliability(pr, pr0, os.path.join(OUT, "spike_reliability.png"))
    print(f"spike model done {time.time() - t0:.0f}s", flush=True)

    days = pd.date_range(START, END)
    SC2 = {}
    for d in days:
        SC2[d.strftime("%Y-%m-%d")] = scenarios(d).astype(np.float32)
    np.savez_compressed(SCEN_FILE, **SC2)
    # ablation: same generator with spike probability forced to 0 (calm part only)
    calm = {d.strftime("%Y-%m-%d"): _gen(d, 50, 0, 0.0, _kappa(d)).astype(np.float32) for d in days}
    np.savez_compressed(os.path.join(OUT, "scenarios_v2_calmonly.npz"), **calm)
    kap = {str(k[1].date()): v for k, v in _c.items() if isinstance(k, tuple) and k[0] == "kappa"}
    print("kappa by month:", kap)
    print(f"scenarios done {time.time() - t0:.0f}s", flush=True)
    keys = list(SC2)
    SC1 = fc.load_scenarios()
    q = pd.DataFrame({"v1": quality(SC1, keys), "v2": quality(SC2, keys)})
    q.round(4).to_csv(os.path.join(OUT, "scenario_quality_v2.csv"))
    print(q.round(3).to_string())
    # example days: calm, the spike day with highest p, a missed spike, biggest spike
    mx = P.loc[days].max(1)
    sp = pr[pr.y == 1]
    picks = [mx[mx.between(40, 80)].index[len(mx[mx.between(40, 80)]) // 2],
             sp["p"].idxmax(), sp["p"].idxmin(), mx.idxmax()]
    titles = ["平静日", "预测到的尖峰日", "没预测到的尖峰日", "最大尖峰日"]
    plot_compare(SC1, SC2, [x.strftime("%Y-%m-%d") for x in picks], titles,
                 os.path.join(OUT, "scenario_compare.png"))
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
