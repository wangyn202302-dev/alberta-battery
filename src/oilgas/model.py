"""Alberta oil & gas: forecasts, frozen records, scoring, and the site JSON.

Two layers
  daily    WTI and Henry Hub (EIA). Direction is not forecastable (tested: AR(1) on returns
           loses to the random walk), so we forecast the RANGE: a log-normal band whose width
           comes from an EWMA (RiskMetrics) volatility,  sigma_t^2 = lam*sigma_{t-1}^2 + (1-lam)*r_{t-1}^2.
           Each night the band for the next trading day is frozen and later scored.
  monthly  Alberta's own prices (Gov. of Alberta, ~2-month lag), nowcast from the daily layer:
             WCS_t   = WTI_t - D_hat_t,  D = WTI - WCS mean-reverts:  D_{t+1}-mu = phi (D_t - mu) + e
             AECO_t  = HH_t (C$/GJ) * exp(b_hat_t),  b = ln(AB gas / HH in C$/GJ), same AR(1)
           Bands come from the empirical quantiles of past nowcast errors (no look-ahead).

    .venv/bin/python src/oilgas/model.py          # update frozen records, write data/oilgas/site.json
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIR = os.path.join(ROOT, "data", "oilgas")
TZ = ZoneInfo("America/Edmonton")
LAM = 0.94                 # EWMA decay (RiskMetrics daily)
Z80 = norm.ppf(0.9)        # 80% central band
REPLAY_H = 3               # replayed track: band made 3 trading days ahead (typical EIA lag)
AR_WIN = 120               # months used to estimate mu, phi
GJ_PER_MMBTU = 1.055056
SERIES = {"wti": "WTI crude, Cushing (US$/bbl)", "hh": "Henry Hub gas (US$/MMBtu)"}


def r2(x, k=2):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), k)


# ------------------------------------------------------------------ data
def load():
    d = pd.read_csv(os.path.join(DIR, "daily.csv"), index_col="date", parse_dates=True)
    m = pd.read_csv(os.path.join(DIR, "monthly.csv"), index_col="month")
    key = d.index.strftime("%Y-%m")
    m = m.reindex(sorted(set(m.index) | set(key)))
    m["wti_d"] = d.wti.groupby(key).mean()
    m["hh_cadgj"] = (d.hh * d.usdcad / GJ_PER_MMBTU).groupby(key).mean()
    m["n_days"] = d.wti.groupby(key).count()
    m = m[m.index >= "2005-01"]
    m["diff"] = m.wti_m - m.wcs
    m["basis"] = np.log(m.ab_gas / m.hh_cadgj)
    return d, m


# ------------------------------------------------------------------ daily layer
def ewma_sigma(p):
    """sigma used for the day AFTER each index date (uses returns up to that date)."""
    r = np.log(p).diff()
    return np.sqrt(r.pow(2).ewm(alpha=1 - LAM, adjust=False).mean())


def band(last, sig, h):
    s = sig * np.sqrt(h)
    return dict(p10=last * np.exp(-Z80 * s), p50=last, p90=last * np.exp(Z80 * s), sigma_h=s)


def next_bday(day):
    x = pd.Timestamp(day) + pd.Timedelta(days=1)
    while x.weekday() >= 5:
        x += pd.Timedelta(days=1)
    return x


def daily_layer(d, today):
    fpath = os.path.join(DIR, "frozen_daily.csv")
    fr = pd.read_csv(fpath, parse_dates=["target", "last_obs"]) if os.path.exists(fpath) else pd.DataFrame(
        columns=["series", "target", "frozen_at", "last_obs", "h", "last", "p10", "p50", "p90", "actual", "hit"])
    out = {}
    # A run after midnight (before 06:00) freezes the trading day that is just starting; a run later
    # in the day (the nightly runs from 23:25) freezes the next one, so no frozen range ever overlaps a session already under way.
    now = datetime.now(TZ)
    target = today if (today.weekday() < 5 and now.hour < 6) else next_bday(today)
    for c in SERIES:
        p = d[c].dropna()
        p = p[p > 0]
        sig = ewma_sigma(p)
        last_day = p.index[-1]
        # ---- freeze tomorrow's band once
        if not ((fr.series == c) & (pd.to_datetime(fr.target) == target)).any():
            h = int(np.busday_count(last_day.date(), target.date()))
            h = max(h, 1)
            b = band(p.iloc[-1], sig.iloc[-1], h)
            fr.loc[len(fr)] = dict(series=c, target=target, frozen_at=datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
                                   last_obs=last_day, h=h, last=p.iloc[-1], p10=b["p10"], p50=b["p50"], p90=b["p90"],
                                   actual=np.nan, hit=np.nan)
        # ---- settle anything now published; a target with no trading (holiday) is dropped
        sel = (fr.series == c) & fr.actual.isna()
        for i in fr.index[sel]:
            t = pd.Timestamp(fr.at[i, "target"])
            if t in p.index:
                a = p.loc[t]
                fr.at[i, "actual"] = a
                fr.at[i, "hit"] = float(fr.at[i, "p10"] <= a <= fr.at[i, "p90"])
            elif p.index[-1] > t:
                fr.at[i, "hit"] = -1.0           # no price published for that day (holiday)
        # ---- replayed track: last 30 published days, band made REPLAY_H trading days earlier
        track = []
        for j in range(len(p) - 30, len(p)):
            k = j - REPLAY_H
            b = band(p.iloc[k], sig.iloc[k], REPLAY_H)
            a = p.iloc[j]
            track.append(dict(date=str(p.index[j].date()), p10=r2(b["p10"]), p90=r2(b["p90"]), mid=r2(b["p50"]),
                              actual=r2(a), hit=bool(b["p10"] <= a <= b["p90"])))
        # ---- long backtest of the band (since 2012): coverage and width
        lp = np.log(p)
        fwd = lp.shift(-REPLAY_H) - lp
        s = sig * np.sqrt(REPLAY_H)
        ok = fwd.notna() & s.notna() & (p.index >= "2012-01-01")
        z = fwd[ok] / s[ok]
        cover = float((z.abs() < Z80).mean())
        sf = np.log(p).diff().expanding(250).std() * np.sqrt(REPLAY_H)
        okf = ok & sf.notna()
        cover_f = float(((fwd[okf] / sf[okf]).abs() < Z80).mean())
        width = float((2 * Z80 * s[ok]).mean())
        width_f = float((2 * Z80 * sf[okf]).mean())
        yr = p.index[ok].year
        by_year = [dict(y=int(y), cover=r2(float((z[yr == y].abs() < Z80).mean()) * 100, 1),
                        cover_fixed=r2(float(((fwd[okf] / sf[okf])[p.index[okf].year == y].abs() < Z80).mean()) * 100, 1),
                        n=int((yr == y).sum())) for y in sorted(set(yr))]
        lab = p[p.index >= p.index[-1] - pd.Timedelta(days=365 * 5)]
        live = fr[(fr.series == c)].sort_values("target")
        settled = live[live.hit.isin([0.0, 1.0])]
        latest = live.iloc[-1]
        hist = p[p.index >= p.index[-1] - pd.Timedelta(days=730)]
        out[c] = dict(
            name=SERIES[c], last_date=str(last_day.date()), last=r2(p.iloc[-1]),
            sigma_daily=r2(sig.iloc[-1], 4), ann_vol=r2(sig.iloc[-1] * np.sqrt(252) * 100, 1),
            next=dict(target=str(pd.Timestamp(latest.target).date()), h=int(latest.h), frozen_at=latest.frozen_at,
                      last=r2(latest["last"]), p10=r2(latest.p10), p50=r2(latest.p50), p90=r2(latest.p90)),
            track=track,
            live=dict(n=int(len(settled)), hits=int(settled.hit.sum()),
                      rows=[dict(target=str(pd.Timestamp(x.target).date()), p10=r2(x.p10), p90=r2(x.p90),
                                 actual=r2(x.actual), hit=(None if pd.isna(x.hit) else int(x.hit)))
                            for x in live.itertuples()]),
            backtest=dict(since="2012", h=REPLAY_H, n=int(ok.sum()), cover=r2(cover * 100, 1), cover_fixed=r2(cover_f * 100, 1),
                          width=r2(width * 100, 1), width_fixed=r2(width_f * 100, 1),
                          ret_autocorr=r2(np.log(p).diff()[p.index >= "2010"].autocorr(), 3), by_year=by_year),
            lab=dict(dates=[str(x.date()) for x in lab.index], values=[r2(v, 3) for v in lab.values]),
            history=dict(dates=[str(x.date()) for x in hist.index], values=[r2(v) for v in hist.values],
                         sigma=[r2(v * np.sqrt(252) * 100, 1) for v in sig.reindex(hist.index).values]),
        )
    fr.to_csv(fpath, index=False, float_format="%.4f", date_format="%Y-%m-%d")
    return out


# ------------------------------------------------------------------ monthly layer
def ar1(x):
    x = x.dropna().iloc[-AR_WIN:]
    mu = float(x.mean())
    phi = float(np.clip(np.polyfit(x.values[:-1] - mu, x.values[1:] - mu, 1)[0], 0, 0.999))
    return mu, phi, float(x.iloc[-1])


def nowcast_errors(m, col_y, L):
    """Backtest the nowcast with lag L months: errors (WCS in $, gas in log) since 2012."""
    idx = list(m.index)
    errs = []
    for i in range(len(idx)):
        t, k = idx[i], i - L
        if t < "2012-01" or k < 0 or pd.isna(m[col_y].iloc[i]):
            continue
        hist = m.iloc[:k + 1]
        if col_y == "wcs":
            mu, phi, last = ar1(hist["diff"])
            pred = m.wti_d.iloc[i] - (mu + phi ** L * (last - mu))
            errs.append(m.wcs.iloc[i] - pred)
        else:
            mu, phi, last = ar1(hist["basis"])
            pred = np.log(m.hh_cadgj.iloc[i]) + mu + phi ** L * (last - mu)
            errs.append(np.log(m.ab_gas.iloc[i]) - pred)
    return np.array(errs)


def avg_gas_errors(m, L, start="2008-06"):
    """Shadow gas nowcast (experiment from 2026-12): the average, in logs, of the HH-based nowcast
    and the last official number. Errors (log) by month, each made with data up to month - L."""
    idx, lg, lh = list(m.index), np.log(m.ab_gas), np.log(m.hh_cadgj)
    out = {}
    for i in range(len(idx)):
        t, k = idx[i], i - L
        if t < start or k < 0 or pd.isna(lg.iloc[i]) or pd.isna(lh.iloc[i]):
            continue
        mu, phi, last = ar1(m.iloc[:k + 1]["basis"])
        out[t] = lg.iloc[i] - (lh.iloc[i] + mu + phi ** L * (last - mu) + lg.iloc[k]) / 2
    return pd.Series(out)


def past_cover(e, L, start=36):
    """How often the 80% band (10-90% quantiles of the errors known at the time) caught the
    outcome, replayed the way the live band is made: month j uses errors of months <= j - L."""
    hits = [np.quantile(e[:j - L + 1], .1) <= e[j] <= np.quantile(e[:j - L + 1], .9) for j in range(start, len(e))]
    return float(np.mean(hits)) if hits else None


SHADOW_GAS_WIN, SHADOW_GAS_Q = 36, 0.05     # shadow gas band: 5-95% of the last 36 months' errors
SHADOW_WCS_WIN = 60                         # shadow WCS band: 10-90% of the last 60 months' errors


def naive_errors(m, col_y, L):
    idx = list(m.index)
    e = []
    for i in range(len(idx)):
        if idx[i] < "2012-01" or i - L < 0 or pd.isna(m[col_y].iloc[i]):
            continue
        a, b = m[col_y].iloc[i], m[col_y].iloc[i - L]
        e.append(a - b if col_y == "wcs" else np.log(a / b))
    return np.array(e)


SHADOW_COLS = ["s_gas", "s_gas_lo", "s_gas_hi", "s_wcs_lo", "s_wcs_hi", "s_gas_hit", "s_wcs_hit"]


def monthly_layer(m, today, d=None):
    pub = m.dropna(subset=["wcs", "ab_gas"])
    last_pub = pub.index[-1]
    cur = today.strftime("%Y-%m")
    months = [x for x in m.index if last_pub < x <= cur]
    mu_d, phi_d, last_d = ar1(pub["diff"])
    mu_b, phi_b, last_b = ar1(pub["basis"])
    E = {}
    rows = []
    for L, mo in enumerate(months, start=1):
        if L not in E:
            E[L] = dict(wcs=nowcast_errors(m, "wcs", L), gas=nowcast_errors(m, "ab_gas", L))
        dh = mu_d + phi_d ** L * (last_d - mu_d)
        bh = mu_b + phi_b ** L * (last_b - mu_b)
        wti, hh = m.wti_d.get(mo), m.hh_cadgj.get(mo)
        ew, eg = E[L]["wcs"], E[L]["gas"]
        wcs = wti - dh
        gas = hh * np.exp(bh)
        # ---- shadow (experiment, frozen alongside, not shown as the estimate): see avg_gas_errors
        ea = avg_gas_errors(m, L).values
        gas_s = float(np.exp((np.log(gas) + np.log(pub.ab_gas.iloc[-1])) / 2)) if gas and gas > 0 else np.nan
        qa = np.quantile(ea[-SHADOW_GAS_WIN:], [SHADOW_GAS_Q, 1 - SHADOW_GAS_Q])
        qw = np.quantile(ew[-SHADOW_WCS_WIN:], [0.1, 0.9])
        rows.append(dict(month=mo, lag=L, partial=bool(mo == cur), n_days=int(m.n_days.get(mo, 0) or 0),
                         wti=r2(wti), diff_hat=r2(dh), wcs=r2(wcs),
                         wcs_lo=r2(wcs + np.quantile(ew, .1)), wcs_hi=r2(wcs + np.quantile(ew, .9)),
                         hh_cadgj=r2(hh, 3), basis_hat=r2(np.exp(bh), 3), gas=r2(gas, 3),
                         gas_lo=r2(gas * np.exp(np.quantile(eg, .1)), 3), gas_hi=r2(gas * np.exp(np.quantile(eg, .9)), 3),
                         shadow=dict(gas=r2(gas_s, 3), gas_lo=r2(gas_s * np.exp(qa[0]), 3), gas_hi=r2(gas_s * np.exp(qa[1]), 3),
                                     wcs_lo=r2(wcs + qw[0]), wcs_hi=r2(wcs + qw[1]))))
    # ---- frozen monthly record: once a month is over (all its trading days known) and still
    # unpublished, its nowcast is frozen; it is scored when the province publishes the month.
    fpath = os.path.join(DIR, "frozen_monthly.csv")
    fm = pd.read_csv(fpath, dtype={"month": str}) if os.path.exists(fpath) else pd.DataFrame(
        columns=["month", "frozen_at", "lag", "wcs", "wcs_lo", "wcs_hi", "gas", "gas_lo", "gas_hi", "wcs_actual", "gas_actual", "wcs_hit", "gas_hit"])
    for c in SHADOW_COLS:
        if c not in fm.columns:
            fm[c] = np.nan
    # a month is frozen only once EIA has published a day after it (all its trading days are in)
    last_daily = d.index[d.wti.notna() & d.hh.notna()].max().strftime("%Y-%m") if d is not None else cur
    for r in rows:
        if r["month"] < cur and r["month"] < last_daily and not (fm.month == r["month"]).any():
            sh = r["shadow"]
            fm.loc[len(fm)] = dict(month=r["month"], frozen_at=datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), lag=r["lag"],
                                   wcs=r["wcs"], wcs_lo=r["wcs_lo"], wcs_hi=r["wcs_hi"], gas=r["gas"], gas_lo=r["gas_lo"], gas_hi=r["gas_hi"],
                                   wcs_actual=np.nan, gas_actual=np.nan, wcs_hit=np.nan, gas_hit=np.nan,
                                   s_gas=sh["gas"], s_gas_lo=sh["gas_lo"], s_gas_hi=sh["gas_hi"], s_wcs_lo=sh["wcs_lo"], s_wcs_hi=sh["wcs_hi"],
                                   s_gas_hit=np.nan, s_wcs_hit=np.nan)
    # shadow values for a month frozen before the experiment began: filled once, still before publication
    for r in rows:
        sel = (fm.month == r["month"]) & fm.wcs_actual.isna() & fm.s_gas.isna()
        for i in fm.index[sel]:
            sh = r["shadow"]
            fm.loc[i, ["s_gas", "s_gas_lo", "s_gas_hi", "s_wcs_lo", "s_wcs_hi"]] = [sh["gas"], sh["gas_lo"], sh["gas_hi"], sh["wcs_lo"], sh["wcs_hi"]]
    for i in fm.index[fm.wcs_actual.isna()]:
        mo = fm.at[i, "month"]
        if mo in pub.index:
            a, g = pub.at[mo, "wcs"], pub.at[mo, "ab_gas"]
            fm.loc[i, ["wcs_actual", "gas_actual"]] = [a, g]
            fm.at[i, "wcs_hit"] = float(fm.at[i, "wcs_lo"] <= a <= fm.at[i, "wcs_hi"])
            fm.at[i, "gas_hit"] = float(fm.at[i, "gas_lo"] <= g <= fm.at[i, "gas_hi"])
            if pd.notna(fm.at[i, "s_gas_lo"]):
                fm.at[i, "s_gas_hit"] = float(fm.at[i, "s_gas_lo"] <= g <= fm.at[i, "s_gas_hi"])
                fm.at[i, "s_wcs_hit"] = float(fm.at[i, "s_wcs_lo"] <= a <= fm.at[i, "s_wcs_hi"])
    fm.to_csv(fpath, index=False, float_format="%.4f")
    frozen = [{k: (None if pd.isna(v) else (v if isinstance(v, str) else r2(float(v), 3))) for k, v in x.items()} for x in fm.to_dict("records")]
    L2 = 2
    ew2, eg2 = nowcast_errors(m, "wcs", L2), nowcast_errors(m, "ab_gas", L2)
    nw2, ng2 = naive_errors(m, "wcs", L2), naive_errors(m, "ab_gas", L2)
    yrs = [t[:4] for t in m.index if t >= "2012-01" and t <= last_pub][L2:]
    def per_year(e, n, scale=1):
        out_ = []
        ys = np.array([t[:4] for t in m.index if "2012-01" <= t <= last_pub])
        ys = ys[-len(e):] if len(ys) >= len(e) else ys
        for y in sorted(set(ys)):
            k = ys == y
            out_.append(dict(y=int(y), ours=r2(np.mean(np.abs(e[-len(ys):][k])) * scale, 2), naive=r2(np.mean(np.abs(n[-len(ys):][k])) * scale, 2), n=int(k.sum())))
        return out_
    dg = np.log(pub.ab_gas).diff().dropna()
    seas = dg[dg.index >= "2005"].groupby(dg.index[dg.index >= "2005"].str[5:7]).mean()
    hist = m[m.index >= "2005-01"]
    return dict(
        last_published=last_pub, nowcast=rows,
        diff_model=dict(mu=r2(mu_d), phi=r2(phi_d, 3), last=r2(last_d), half_life=r2(np.log(.5) / np.log(phi_d), 1) if phi_d > 0 else None,
                        sd_resid=r2(float(np.std(np.diff(pub["diff"].dropna().iloc[-AR_WIN:].values))), 2)),
        basis_model=dict(mu=r2(np.exp(mu_b), 3), phi=r2(phi_b, 3), last=r2(np.exp(last_b), 3),
                         half_life=r2(np.log(.5) / np.log(phi_b), 1) if phi_b > 0 else None),
        backtest=dict(since="2012", lag=L2, n=int(len(ew2)),
                      wcs_mae=r2(np.mean(np.abs(ew2))), wcs_naive_mae=r2(np.mean(np.abs(nw2))),
                      wcs_cover=r2(past_cover(ew2, L2) * 100, 0), gas_cover=r2(past_cover(eg2, L2) * 100, 0),
                      gas_mae1_pct=r2(np.mean(np.abs(nowcast_errors(m, "ab_gas", 1))) * 100, 1),
                      gas_naive_mae1_pct=r2(np.mean(np.abs(naive_errors(m, "ab_gas", 1))) * 100, 1),
                      gas_mae_pct=r2(np.mean(np.abs(eg2)) * 100, 1),
                      gas_naive_mae_pct=r2(np.mean(np.abs(ng2)) * 100, 1),
                      wcs_by_year=per_year(ew2, nw2), gas_by_year=per_year(eg2, ng2, 100)),
        frozen=frozen,
        seasonality=[dict(m=k, pct=r2((np.exp(v) - 1) * 100, 1)) for k, v in seas.items()],
        history=dict(months=list(hist.index), wti=[r2(x) for x in hist.wti_m.where(hist.wti_m.notna(), hist.wti_d)],
                     wcs=[r2(x) for x in hist.wcs], diff=[r2(x) for x in hist["diff"]],
                     ab_gas=[r2(x, 3) for x in hist.ab_gas], hh_cadgj=[r2(x, 3) for x in hist.hh_cadgj],
                     basis=[r2(np.exp(x), 3) for x in hist.basis]),
    )


def main():
    today = pd.Timestamp(datetime.now(TZ).date())
    d, m = load()
    out = dict(built=datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), today=str(today.date()),
               daily=daily_layer(d, today), monthly=monthly_layer(m, today, d),
               sources=dict(daily="U.S. EIA open data (WTI RWTC, Henry Hub RNGWHHD); Bank of Canada FXUSDCAD",
                            monthly="Government of Alberta Economic Dashboard (WCS, WTI, Alberta natural gas price)"))
    with open(os.path.join(DIR, "site.json"), "w") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    w, h, mo = out["daily"]["wti"], out["daily"]["hh"], out["monthly"]
    print(f"oilgas model: WTI {w['last']} ({w['last_date']}) next {w['next']['target']} [{w['next']['p10']}, {w['next']['p90']}], "
          f"HH {h['last']} next [{h['next']['p10']}, {h['next']['p90']}]; live settled WTI {w['live']['n']} HH {h['live']['n']}; "
          f"nowcast {[(r['month'], r['wcs'], r['gas']) for r in mo['nowcast']]}")


if __name__ == "__main__":
    sys.exit(main())
