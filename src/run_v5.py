"""v5: does day-ahead WEATHER FORECAST information improve price forecasts and battery profit?

Run from project root:   .venv/bin/python src/run_v5.py      (needs data/weather/, see weather.py)

Protocol (same as run_v3)
  design   : 2025-03-01 .. 2025-12-31  -> every choice (blend weight, logistic C, switch threshold)
  hold-out : 2026-01-01 .. 2026-12-08  -> frozen choices, reported once
  Weather information for day D = Open-Meteo archived forecasts issued before midnight D-1
  (previous_day1 for hours 0-17, previous_day2 for hours 18-23; see weather.py).

Steps
  1. Forecast: LightGBM exactly as forecast.py (log1p target, same hyper-parameters, expanding
     window, monthly refit, mild recency weight) with FEATS + weather features. Blend with
     profile30: f = w * lgbm_w + (1 - w) * profile30, w chosen on 2025 by MPC capture.
     Reference = current blend (results/forecast/point.csv). Also an ORACLE variant that uses
     ERA5 *actual* weather for day D (look-ahead!) = upper bound on what perfect weather would add.
  2. Spike-day model: scenarios_v2 logistic features (+AESO) + daily weather features, same monthly
     refit, C chosen on 2025 Brier.
  3. Money: deterministic MPC + intraday correction (rolling_mpc mpc_corr logic, same physics,
     hourly execution on actual prices), driven by each forecast. beta of the intraday correction is
     re-fitted on the errors of the forecast actually used (days before today only).
  4. Optional: run_v3 switching rule (S(0,1) if p >= t else D) with the weather spike probability.
Bootstrap as run_v3: 2026 days resampled (2000x), statistic = sum(profit_X - profit_D)/sum(perfect).
"""
from __future__ import annotations

import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C                                    # noqa: E402
import forecast as fc                                 # noqa: E402
import rolling_mpc as rm                              # noqa: E402
import weather as wx                                  # noqa: E402
from battery_lp import solve_day                      # noqa: E402

OUT = "results/v5"
HOLD = "2026-01-01"
DES_START = "2025-03-01"
BLEND_GRID = [0.5, 0.7, 0.85, 1.0]
C_GRID = [0.3, 0.05, 0.01]
THRESH = [0.05, 0.075, 0.10, 0.125, 0.15, 0.20, 0.25, 0.30]
N_BOOT = 2000
N_WORKERS = 6
SEED = 0
WFEATS = wx.DAILY_FEATS + wx.HOURLY_FEATS

_c: dict = {}


# ================================================================ 1. forecasts
def feature_table(source: str = "fc") -> pd.DataFrame:
    """forecast._features() + weather features for (day, hour). source='fc' (no look-ahead) or
    'era5' (oracle: actual weather of day D)."""
    key = ("F", source)
    if key in _c:
        return _c[key]
    F = fc._features()
    if source == "fc":
        hw = wx.hourly_weather_features()
    elif source == "day2":
        hw = alt_hourly_features(wx._derived(wx.hourly_forecast(), "_previous_day2"))
    else:
        hw = alt_hourly_features(wx._derived(wx.hourly_era5(), ""))
    F = F.merge(hw[["day", "hour"] + WFEATS], on=["day", "hour"], how="left")
    _c[key] = F
    return F


def alt_hourly_features(der: pd.DataFrame) -> pd.DataFrame:
    """Same features from another hourly derived table: ERA5 actuals (LOOK-AHEAD, upper bound
    only) or previous_day2 for all hours (strictest issue time, robustness)."""
    era = der
    saved = {k: wx._c.pop(k, None) for k in ("hd", "dw", "hw")}
    wx._c["hd"] = era
    try:
        t = wx.hourly_weather_features().copy()
    finally:
        for k in ("hd", "dw", "hw"):
            wx._c.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                wx._c[k] = v
    return t


def train_lgbm(feats, month_start, source):
    key = ("m", tuple(feats), month_start, source)
    if key in _c:
        return _c[key]
    import lightgbm as lgb
    F = feature_table(source)
    tr = F[(F["day"] >= fc.FIRST_TRAIN_DAY) & (F["day"] < month_start)].dropna(subset=fc.FEATS + ["y"])
    X, y = tr[feats].to_numpy(dtype=float), np.log1p(tr["y"].to_numpy())
    w = 0.5 ** ((month_start - tr["day"]).dt.days.to_numpy() / 365.0)
    m = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.03, num_leaves=15,
                          min_child_samples=40, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.8, reg_lambda=1.0, verbose=-1, random_state=0)
    m.fit(X, y, sample_weight=w)
    _c[key] = m
    return m


def predict_lgbm(feats, days, source="fc"):
    F = feature_table(source)
    sub = F[F["day"].isin(days)]
    out, imp = {}, []
    for ms, g in sub.groupby(sub["day"].dt.to_period("M").dt.start_time):
        m = train_lgbm(feats, ms, source)
        imp.append(pd.Series(m.booster_.feature_importance("gain"), index=feats, name=ms))
        pred = np.clip(np.expm1(m.predict(g[feats].to_numpy(dtype=float))), 0, fc.PRICE_CAP)
        for d, h, v in zip(g["day"], g["hour"], pred):
            out.setdefault(d, np.zeros(24))[h] = v
    return pd.DataFrame(out).T.sort_index(), pd.concat(imp, axis=1)


def day_metrics_table(fcs: dict, A: np.ndarray, days: list) -> pd.DataFrame:
    dates = np.array(days)
    spike = A.max(1) > 500
    rows = []
    for name, Fm in fcs.items():
        for lab, msk in [("2025_design", dates < HOLD), ("2026_holdout", dates >= HOLD),
                         ("2025_spikedays", (dates < HOLD) & spike), ("2026_spikedays", (dates >= HOLD) & spike)]:
            f, a = Fm[msk], A[msk]
            dm = np.array([fc._day_metrics(f[i], a[i]) for i in range(len(f))], dtype=float)
            e = (f - a).ravel()
            rows.append(dict(forecast=name, period=lab, days=int(msk.sum()), MAE=np.abs(e).mean(),
                             RMSE=np.sqrt((e ** 2).mean()),
                             MAE_log=np.abs(np.log1p(f) - np.log1p(a)).mean(),
                             spearman=np.nanmean(dm[:, 0]), bottom2_hit=dm[:, 1].mean(),
                             top2_hit=dm[:, 2].mean(), spread_share=dm[:, 3].sum() / dm[:, 4].sum()))
    return pd.DataFrame(rows)


# ================================================================ 2. spike model
def spike_probs(extra: pd.DataFrame | None, C_reg: float):
    """= scenarios_v2.spike_model_probs(use_aeso=True) with extra daily columns."""
    import scenarios_v2 as v2
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    F = v2.daily_features(True).copy()
    if extra is not None:
        F = F.join(extra.reindex(F.index))
    X_cols = [c for c in F.columns if c != "y"]
    days = pd.date_range(v2.START, v2.END)
    out = []
    for _, g in pd.Series(days, index=days).groupby(days.to_period("M")):
        m0 = g.index[0].to_period("M").start_time
        tr = F[(F.index >= v2.FIRST_TRAIN) & (F.index < m0)].dropna()
        hist = F["y"][F.index < m0].dropna()
        clim = (hist.sum() + 1) / (len(hist) + 10)
        te = F.loc[g.index, X_cols].ffill().fillna(0)
        if tr["y"].sum() >= v2.MIN_POS:
            mdl = make_pipeline(StandardScaler(), LogisticRegression(C=C_reg, max_iter=2000))
            mdl.fit(tr[X_cols], tr["y"])
            p = mdl.predict_proba(te)[:, 1]
        else:
            p = np.full(len(g), clim)
        for d, pi in zip(g.index, p):
            hd = F["y"][F.index < d].dropna()
            out.append((d, pi, (hd.sum() + 1) / (len(hd) + 10), F.loc[d, "y"]))
    return pd.DataFrame(out, columns=["day", "p", "clim", "y"]).set_index("day")


def spike_eval(pr):
    from sklearn.metrics import brier_score_loss, roc_auc_score
    rows = {}
    for lab, m in [("2025_design", pr.index < HOLD), ("2026_holdout", pr.index >= HOLD)]:
        s = pr[m]
        b, bc = brier_score_loss(s.y, s.p), brier_score_loss(s.y, s.clim)
        rows[lab] = dict(AUC=roc_auc_score(s.y, s.p), Brier=b, Brier_clim=bc, Brier_skill=1 - b / bc,
                         n=len(s), spike_days=int(s.y.sum()),
                         mean_p_spike=s.p[s.y == 1].mean(), mean_p_calm=s.p[s.y == 0].mean())
    return rows


# ================================================================ 3. MPC + correction
_G: dict = {}


def _init(A, F, E):
    _G.update(A=A, F=F, E=E)


def _mpc_days(idx):
    A, F, E = _G["A"], _G["F"], _G["E"]
    out = []
    for i in idx:
        a, f = A[i], F[i]
        beta = rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)
        e_prev = E[i - 1, 23] if i > 0 else 0.0

        def e_last(h):
            return e_prev if h == 0 else E[i, h - 1]
        lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
        out.append((i, lg["cash"].sum(), lg["d"].sum()))
    return out


def run_mpc_corr(A, F):
    E = rm.log_err(A, F)
    chunks = [list(range(k, len(A), N_WORKERS * 4)) for k in range(N_WORKERS * 4)]
    with Pool(N_WORKERS, initializer=_init, initargs=(A, F, E)) as pool:
        parts = pool.map(_mpc_days, chunks)
    r = sorted(x for p in parts for x in p)
    return np.array([x[1] for x in r]), np.array([x[2] for x in r])


def cap(x, perf, m):
    return x[m].sum() / perf[m].sum()


def boot_diff(x, base, perf, mask, rng):
    xd, pf = (x - base)[mask], perf[mask]
    n = len(xd)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    st_ = xd[idx].sum(1) / pf[idx].sum(1)
    return np.quantile(st_, [0.05, 0.95]), float((st_ > 0).mean())


# ================================================================ plots
def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def plot_importance(imp: pd.DataFrame, path):
    plt = _plt()
    s = (imp / imp.sum()).mean(axis=1).sort_values()
    fig, ax = plt.subplots(figsize=(8, 8))
    cols = ["#f47230" if k.startswith("w_") else "#257de0" for k in s.index]
    ax.barh(range(len(s)), s.values, color=cols)
    ax.set_yticks(range(len(s)))
    ax.set_yticklabels(s.index, fontsize=8)
    ax.set_xlabel("平均 gain 占比（所有月度模型）")
    ax.set_title("LightGBM+天气 特征重要性（橙 = 天气预报特征）")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def plot_coldsnap(days, A, F_ref, F_w, dw, path):
    plt = _plt()
    dd = pd.DatetimeIndex(days)
    t = dw["w_tmin"].reindex(dd)
    c = int(np.nanargmin(t.to_numpy()))
    lo, hi = max(0, c - 3), min(len(days), c + 4)
    sl = slice(lo, hi)
    x = np.arange((hi - lo) * 24)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(13, 7), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    ax1.plot(x, A[sl].ravel(), "k-", lw=1.8, label="实际电价")
    ax1.plot(x, F_ref[sl].ravel(), "-", color="#7f7f7f", lw=1.3, label="现有 blend 预测")
    ax1.plot(x, F_w[sl].ravel(), "-", color="#f47230", lw=1.5, label="blend+天气 预测")
    ax1.set_ylabel("加元/MWh")
    ax1.set_title(f"寒潮周 {days[lo]} .. {days[hi - 1]}（日前预测，均为 D-1 信息）")
    ax1.legend(frameon=False, fontsize=9)
    hd = wx.hourly_derived_fc()
    idx = pd.date_range(days[lo], pd.Timestamp(days[hi - 1]) + pd.Timedelta(hours=23), freq="h")
    ax2.plot(x, hd["temp"].reindex(idx).to_numpy(), color="#257de0", label="预报气温 卡城/埃德蒙顿 (°C)")
    ax2b = ax2.twinx()
    ax2b.plot(x, hd["wind_cf"].reindex(idx).to_numpy(), color="#00b894", label="预报风电出力代理 (0-1)")
    ax2.set_ylabel("°C")
    ax2b.set_ylabel("风电代理")
    ax2.set_xticks(range(0, len(x), 24))
    ax2.set_xticklabels(days[lo:hi], rotation=30, fontsize=8)
    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, frameon=False, fontsize=8, loc="lower left")
    for a in (ax1, ax2):
        a.spines[["top"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


# ================================================================ main
def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    wx.fetch()
    days, A, F_ref = rm.load_data()          # 648 days, current blend + actual prices
    assert len(days) == 648
    dd = pd.DatetimeIndex(days)
    dates = np.array(days)
    des, hold = dates < HOLD, dates >= HOLD
    P, _ = fc._matrices()
    assert np.allclose(P.loc[dd].to_numpy(), A, atol=1e-3)
    prof30 = np.array([fc._simple("profile30", d) for d in dd])

    # ---- forecasts
    print("training LightGBM variants ...", flush=True)
    L_base, _ = predict_lgbm(fc.FEATS, dd)
    L_w, imp = predict_lgbm(fc.FEATS + WFEATS, dd)
    L_or, _ = predict_lgbm(fc.FEATS + WFEATS, dd, source="era5")
    L_d2, _ = predict_lgbm(fc.FEATS + WFEATS, dd, source="day2")
    L_base, L_w, L_or, L_d2 = (x.loc[dd].to_numpy() for x in (L_base, L_w, L_or, L_d2))
    rep = 0.7 * L_base + 0.3 * prof30
    print("reproduction of current blend: max|diff|", np.abs(rep - F_ref).max().round(4))
    fcs = {"blend (current, w=0.7)": F_ref, "lgbm (current)": L_base, "lgbm+weather": L_w}
    for w in BLEND_GRID:
        fcs[f"blend+weather w={w:g}"] = w * L_w + (1 - w) * prof30
    fcs["ORACLE blend+ERA5 actual weather w=0.7 (look-ahead)"] = 0.7 * L_or + 0.3 * prof30
    for w in (0.5, 0.7):
        fcs[f"ROBUST blend+weather day2-only w={w:g}"] = w * L_d2 + (1 - w) * prof30
    met = day_metrics_table(fcs, A, days)
    met.round(4).to_csv(os.path.join(OUT, "forecast_metrics.csv"), index=False)
    pd.set_option("display.width", 250)
    print(met[met.period.isin(["2025_design", "2026_holdout"])].round(3).to_string())
    imp_n = (imp / imp.sum()).mean(axis=1).sort_values(ascending=False)
    imp_n.round(4).rename("mean_gain_share").to_csv(os.path.join(OUT, "feature_importance.csv"))
    print("weather share of total gain:", round(imp_n[imp_n.index.str.startswith("w_")].sum(), 3))
    plot_importance(imp, os.path.join(OUT, "feature_importance.png"))

    # ---- spike model
    print("spike models ...", flush=True)
    import scenarios_v2 as v2
    old = v2.load_spike_probs() if hasattr(v2, "load_spike_probs") else None
    pr_base = spike_probs(None, v2.LR_C)
    if old is not None:
        print("spike base reproduces results/v2: max|dp|",
              round(float((pr_base.p - old.reindex(pr_base.index).p).abs().max()), 6))
    dw = wx.daily_weather_features()
    sp_rows, prs = [], {}
    for Cg in C_GRID:
        prw = spike_probs(dw[wx.DAILY_FEATS], Cg)
        prs[Cg] = prw
        for per, r in spike_eval(prw).items():
            sp_rows.append(dict(model=f"+weather C={Cg:g}", period=per, **r))
    for per, r in spike_eval(pr_base).items():
        sp_rows.insert(0, dict(model=f"base (v2, C={v2.LR_C:g})", period=per, **r))
    sp = pd.DataFrame(sp_rows)
    c_best = min(C_GRID, key=lambda Cg: sp[(sp.model == f"+weather C={Cg:g}") & (sp.period == "2025_design")].Brier.iloc[0])
    sp["chosen_on_2025"] = sp.model.isin([f"+weather C={c_best:g}"])
    sp.round(4).to_csv(os.path.join(OUT, "spike_model_eval.csv"), index=False)
    print(sp.round(4).to_string())
    pr_w = prs[c_best]
    pd.DataFrame({"p_base": pr_base.p, "p_weather": pr_w.p, "y": pr_w.y}).to_csv(os.path.join(OUT, "spike_prob.csv"))

    # ---- money: MPC + intraday correction
    print("MPC runs ...", flush=True)
    perf = np.array([solve_day(a, C.SOC_START, C.SOC_START, rm.PARAMS)["profit"] for a in A])
    roll = pd.read_csv("results/rolling/daily_profit.csv")
    D_file = roll[roll.strategy == "mpc_corr"].set_index("date").profit.loc[days].to_numpy()
    pf_file = roll[roll.strategy == "perfect"].set_index("date").profit.loc[days].to_numpy()
    print("perfect vs results/rolling max|diff|", np.abs(perf - pf_file).max().round(4))
    D, D_mwh = run_mpc_corr(A, F_ref)
    print("D reproduces results/rolling mpc_corr: max|diff|", np.abs(D - D_file).max().round(4))
    runs = {"D: MPC+修正, blend (current champion)": (D, D_mwh)}
    tune = []
    for w in BLEND_GRID:
        x, mwh = run_mpc_corr(A, fcs[f"blend+weather w={w:g}"])
        runs[f"MPC+修正, blend+weather w={w:g}"] = (x, mwh)
        tune.append((w, cap(x, perf, des)))
    w_best = max(tune, key=lambda t: t[1])[0]
    x, mwh = run_mpc_corr(A, fcs["ORACLE blend+ERA5 actual weather w=0.7 (look-ahead)"])
    runs["ORACLE: MPC+修正, ERA5 actual weather (look-ahead)"] = (x, mwh)
    x, mwh = run_mpc_corr(A, fcs[f"ROBUST blend+weather day2-only w={w_best:g}"])
    runs[f"ROBUST: MPC+修正, weather previous_day2 only w={w_best:g}"] = (x, mwh)
    print("blend weight chosen on 2025:", w_best, [(w, round(c, 4)) for w, c in tune])
    chosen = f"MPC+修正, blend+weather w={w_best:g}"

    # ---- optional: run_v3 switching rule with weather spike prob
    v3 = pd.read_csv("results/v3/daily_profit.csv").pivot(index="date", columns="strategy", values="profit")
    S0 = v3.loc[days, "S(H=0,g=1)"].to_numpy()
    assert np.abs(v3.loc[days, "D"].to_numpy() - D).max() < 0.05
    Dw = runs[chosen][0]
    sw_rows = []
    p_b, p_w = pr_base.p.loc[dd].to_numpy(), pr_w.p.loc[dd].to_numpy()
    for plab, p in [("p_base", p_b), ("p_weather", p_w)]:
        for dlab, Dx in [("D", D), ("D_weather", Dw)]:
            for t in THRESH + [np.inf]:
                y = np.where(p >= t, S0, Dx)
                sw_rows.append(dict(prob=plab, det=dlab, t=t, capture_2025=cap(y, perf, des),
                                    capture_2026=cap(y, perf, hold)))
    sw = pd.DataFrame(sw_rows)
    sw.round(4).to_csv(os.path.join(OUT, "switch_tuning.csv"), index=False)
    for plab, dlab in [("p_weather", "D_weather"), ("p_weather", "D"), ("p_base", "D_weather")]:
        g = sw[(sw.prob == plab) & (sw.det == dlab)]
        tb = g.loc[g.capture_2025.idxmax(), "t"]
        p = p_w if plab == "p_weather" else p_b
        Dx = Dw if dlab == "D_weather" else D
        y = np.where(p >= tb, S0, Dx)
        lab = "从不切换" if not np.isfinite(tb) else f"t={tb:g}"
        runs[f"切换 S if {plab}>=t else {dlab} ({lab}, 2025选)"] = (y, np.full(len(y), np.nan))

    # ---- comparison table
    rng = np.random.default_rng(SEED)
    spike = A.max(1) > 500
    rows = []
    for name, (x, mwh) in list(runs.items()) + [("完美预知", (perf, np.full(len(perf), np.nan)))]:
        r = {"strategy": name, "chosen_on_2025": name == chosen}
        for lab, m in [("2025_design", des), ("2026_holdout", hold), ("all", np.ones_like(des))]:
            r[f"profit_{lab}"] = round(x[m].sum())
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        for lab, m in [("2026_spikedays", hold & spike), ("2026_calmdays", hold & ~spike)]:
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        r["diff_vs_D_2025"] = round(cap(x, perf, des) - cap(D, perf, des), 4)
        r["diff_vs_D_2026"] = round(cap(x, perf, hold) - cap(D, perf, hold), 4)
        (lo, hi), pgt = boot_diff(x, D, perf, hold, rng)
        r["boot90_lo_2026"], r["boot90_hi_2026"], r["boot_share_gt0_2026"] = round(lo, 4), round(hi, 4), round(pgt, 3)
        r["loss_days_2026"] = int((x[hold] < 0).sum())
        r["mwh_per_day_2026"] = round(float(np.nanmean(mwh[hold])), 1) if np.isfinite(mwh).any() else np.nan
        rows.append(r)
    comp = pd.DataFrame(rows)
    comp.to_csv(os.path.join(OUT, "comparison.csv"), index=False)
    print(comp[["strategy", "chosen_on_2025", "capture_2025_design", "capture_2026_holdout", "capture_all",
                "capture_2026_spikedays", "capture_2026_calmdays", "diff_vs_D_2026", "boot90_lo_2026",
                "boot90_hi_2026", "boot_share_gt0_2026"]].to_string())
    daily = pd.DataFrame({"date": days, "perfect": perf, "p_spike_base": p_b, "p_spike_weather": p_w})
    for name, (x, _) in runs.items():
        daily[name] = np.round(x, 3)
    daily.to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)
    pt = pd.DataFrame({"date": np.repeat(days, 24), "hour": np.tile(np.arange(24), len(days)),
                       "actual": A.ravel(), "blend_current": F_ref.ravel().round(3),
                       "blend_weather": fcs[f"blend+weather w={w_best:g}"].ravel().round(3)})
    pt.to_csv(os.path.join(OUT, "point_forecasts.csv"), index=False)

    # ---- weather forecast error vs ERA5 + plots
    wx.forecast_error_table().round(3).to_csv(os.path.join(OUT, "weather_forecast_error.csv"), index=False)
    plot_coldsnap(days, A, F_ref, fcs[f"blend+weather w={w_best:g}"], dw, os.path.join(OUT, "coldsnap_week.png"))
    print(f"total runtime {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
