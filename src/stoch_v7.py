"""v7 building blocks: a configurable stochastic MPC for the calm-day diagnosis and fixes.

Used by src/run_v7.py (not a stand-alone script). Nothing in the existing modules is changed;
the original conditioning is called as run_v2.condition_v2, the LP as stochastic.solve_scenario_lp.

One day = 24 hourly decisions. At hour h the scenario LP over h..23 (first hour shared, recourse
afterwards, terminal SOC = SOC_START) is solved on conditioned scenarios and only hour h is executed
on the actual price (stochastic.execute_hour, checked by stochastic._finish).

Variant options (dict v):
  cond     "v2"       run_v2.condition_v2 (per-scenario shift by beta_j * own miss + tempered reweight)
           "none"     raw scenarios, uniform weights after h = 0 (h = 0 still gets the common e_prev
                      shift, as in v2), i.e. no intraday information at all
           "reweight" v2 weights only, no shift
           "shift"    v2 per-scenario shift only, uniform weights
           "centre"   D's correction: every scenario gets the SAME log shift beta_j * e_D, e_D = last
                      finished hour's miss of the point forecast (identical to rolling_mpc.corrected)
           "centre_rw" centre shift + v2 likelihood weights
  cap      cap on |log shift| per scenario (only for "v2"/"shift"); None = no cap
  tau, floor  reweighting temperature and weight floor (default run_v2.TAU / WEIGHT_FLOOR)
  g        spread shrink around the point forecast (run_v3.shrink), 1 = none
  H        planning hurdle $/MWh on discharge (run_v3.planning_wear)
  na       number of leading hours under non-anticipativity (1 = original; 24 = one shared schedule
           over the remaining hours = deterministic LP on the weighted scenario mean)
  reserve  (R, h0, h1): SOC >= R MWh at the end of hours h0..h1-1 in the plan (soft: dropped if the
           LP is infeasible).  None = off
  overlay  margin M ($): take D's first-hour action unless the scenario LP says S's own first-hour
           action is worth > M $ more in expectation (D's action evaluated with the first hour fixed).
"""
from __future__ import annotations

import os
import sys

import numpy as np
import scipy.sparse as sp
import highspy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                            # noqa: E402
import stochastic as st                                         # noqa: E402
import rolling_mpc as rm                                        # noqa: E402
import run_v2 as r2                                             # noqa: E402
import run_v3 as r3                                             # noqa: E402

DEFAULT = dict(cond="v2", cap=None, tau=r2.TAU, floor=r2.WEIGHT_FLOOR, g=1.0, H=0.0,
               reserve=None, overlay=None, na=1)


# ------------------------------------------------------------ LP with optional fixes
def solve_lp(prices, probs, soc0, H=0.0, fix_first=None, soc_lb=None, na=1):
    """Same model as stochastic.solve_scenario_lp (n_shared = 1, terminal SOC_START, wear + H on
    discharge), plus optional fixed first-hour (charge, discharge) and per-hour SOC lower bound
    (length T). Returns (charge0, discharge0, expected objective incl. H) or None if infeasible."""
    P = np.atleast_2d(np.asarray(prices, float))
    S, T = P.shape
    p = np.asarray(probs, float); p = p / p.sum()
    N = S * T
    A, n_eq = st._structure(S, T, min(na, T), False)
    wear = st.WEAR + H
    pw = (p[:, None] * P).ravel()
    cost = np.concatenate([pw, -(pw - np.repeat(p, T) * wear), np.zeros(N)])
    lo = np.concatenate([np.zeros(2 * N), np.full(N, cfg.SOC_MIN)])
    hi = np.concatenate([np.full(2 * N, st.PC), np.full(N, cfg.SOC_MAX)])
    if soc_lb is not None:
        lb = np.tile(np.minimum(np.maximum(soc_lb, cfg.SOC_MIN), cfg.SOC_MAX), S)
        lo[2 * N:] = np.maximum(lo[2 * N:], lb)
    last = 2 * N + np.arange(S) * T + T - 1
    lo[last] = hi[last] = cfg.SOC_START
    if fix_first is not None:
        c0, d0 = fix_first
        lo[0] = hi[0] = c0
        lo[N] = hi[N] = d0
    rhs = np.zeros(n_eq); rhs[np.arange(S) * T] = soc0
    Ac = A.tocsc()
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = Ac.shape[1], Ac.shape[0]
    lp.col_cost_, lp.col_lower_, lp.col_upper_ = cost, lo, hi
    lp.row_lower_, lp.row_upper_ = rhs, rhs
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = Ac.indptr, Ac.indices, Ac.data
    h = highspy.Highs(); h.setOptionValue("output_flag", False)
    h.passModel(lp); h.run()
    if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        return None
    x = np.asarray(h.getSolution().col_value)
    return max(x[0], 0.0), max(x[N], 0.0), -h.getInfo().objective_function_value


# ------------------------------------------------------------ conditioning
def _weights(paths, actual, h, prior, tau, floor):
    err = np.log1p(paths[:, :h]) - np.log1p(actual[:h])[None, :]
    decay = 0.5 ** ((h - 1 - np.arange(h)) / st.LIK_HALFLIFE)
    ll = -0.5 * (err ** 2 * decay).sum(1) / st.LIK_SIGMA ** 2
    w = prior * np.exp(tau * (ll - ll.max()))
    w /= w.sum()
    return (1 - floor) * w + floor * prior


def condition(scen, actual, h, prior, beta, e_prev, e_D, v):
    """Returns (weights, adjusted scenarios over all 24 h). e_D = point-forecast miss of the last
    finished hour (= e_prev at h = 0)."""
    c = v["cond"]
    if c == "v2" and v["cap"] is None and v["tau"] == r2.TAU and v["floor"] == r2.WEIGHT_FLOOR:
        return r2.condition_v2(scen, actual, h, prior, beta, e_prev)
    if h == 0:                                   # identical for every option (common e_prev shift)
        adj = np.clip(np.expm1(np.log1p(scen) + beta[1:25][None, :] * e_prev), 0, 1000)
        return prior.copy(), adj
    j = np.arange(1, 25 - h)
    adj = scen.copy()
    if c in ("v2", "shift"):
        e_s = np.log1p(actual[h - 1]) - np.log1p(scen[:, h - 1])
        sh = beta[j][None, :] * e_s[:, None]
        if v["cap"] is not None:
            sh = np.clip(sh, -v["cap"], v["cap"])
        adj[:, h:] = np.clip(np.expm1(np.log1p(scen[:, h:]) + sh), 0, 1000)
    elif c in ("centre", "centre_rw"):
        adj[:, h:] = np.clip(np.expm1(np.log1p(scen[:, h:]) + beta[j][None, :] * e_D), 0, 1000)
    if c in ("v2", "reweight"):
        w = _weights(scen, actual, h, prior, v["tau"], v["floor"])
    elif c == "centre_rw":
        # likelihood of the observed hours under the centre-shifted paths, shift known at each hour
        w = _weights(scen, actual, h, prior, v["tau"], v["floor"])
    else:
        w = prior.copy()
    return w, adj


# ------------------------------------------------------------ one day
def run_day(scen, actual, f, E_today, beta, e_prev, v, record=False):
    v = {**DEFAULT, **v}
    sc = r3.shrink(scen, f, v["g"])
    S = sc.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    rec, n_dev = [], 0
    for h in range(24):
        e_D = e_prev if h == 0 else E_today[h - 1]
        w, adj = condition(sc, actual, h, prior, beta, e_prev, e_D, v)
        rest = adj[:, h:]
        lb = None
        if v["reserve"] is not None:
            R, h0, h1 = v["reserve"]
            lb = np.zeros(24 - h)
            for t in range(max(h, h0), h1):
                lb[t - h] = R
            if lb.max() <= 0:
                lb = None
        out = solve_lp(rest, w, soc, v["H"], soc_lb=lb, na=v["na"]) if lb is not None else None
        if out is None:
            out = solve_lp(rest, w, soc, v["H"], na=v["na"])
        c, d, val_s = out
        if h == 0:
            plan0 = val_s
        if v["overlay"] is not None:
            pc, pd_ = rm.lp_plan(rm.corrected(f[h:], e_D, beta), soc)
            net = pd_[0] - pc[0]
            fixD = (max(-net, 0.0), max(net, 0.0))
            o2 = solve_lp(rest, w, soc, v["H"], fix_first=fixD, na=v["na"])
            if o2 is None or val_s - o2[2] > v["overlay"]:
                n_dev += abs((d - c) - net) > 1e-6
            else:
                c, d = fixD
        soc, ch, ds, cs = st.execute_hour(soc, c, d, actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
        if record:
            rec.append(dict(hour=h, price=actual[h], fc_point=f[h], e_D=e_D,
                            scen_mean_h=float(w @ adj[:, h]), scen_mean_next=float(w @ adj[:, min(h + 1, 23)]),
                            scen_p90_h=float(np.quantile(adj[:, h], 0.9)), charge=ch, discharge=ds,
                            soc_end=soc, cash=cs, ess=float(1 / (w ** 2).sum())))
    r = st._finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)
    r["n_dev"] = n_dev
    r["plan0"] = plan0
    if record:
        r["rec"] = rec
    return r


def run_D(actual, f, E_today, beta, e_prev, record=False):
    """= run_v6 D_weather (rolling_mpc.run_day + corrected)."""
    def e_last(h):
        return e_prev if h == 0 else E_today[h - 1]
    lg = rm.run_day(actual, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
    fc0 = rm.corrected(f, e_prev, beta)
    c0, d0 = rm.lp_plan(fc0, cfg.SOC_START)
    lg["plan0"] = float(fc0 @ (d0 - c0) - cfg.DEGRADATION_PER_MWH * d0.sum())
    return lg
