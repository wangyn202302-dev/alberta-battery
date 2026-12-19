"""Linear program for a price-taking battery with known prices.

Decision variables for each hour t = 1..T (1-hour steps):
    c_t  charge power      (MW, 0..POWER_MW), energy taken from the grid
    d_t  discharge power   (MW, 0..POWER_MW), energy delivered to the grid
    s_t  state of charge   (MWh, SOC_MIN..SOC_MAX) at the END of hour t

Dynamics:   s_t = s_{t-1} + ETA_CHARGE * c_t - d_t / ETA_DISCHARGE,  s_0 = soc0
Terminal:   s_T = soc_end  (only if soc_end is not None)
Objective:  maximise  sum_t p_t * (d_t - c_t)  -  DEGRADATION_PER_MWH * sum_t d_t

The function works for any horizon length T (one day, a rolling window,
a whole year), so it can be reused by later models.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog

_PARAM_NAMES = ("POWER_MW", "ETA_CHARGE", "ETA_DISCHARGE", "SOC_MIN", "SOC_MAX",
                "DEGRADATION_PER_MWH")


def _get_params(params) -> dict:
    """Accept a module (e.g. src.config), an object with attributes, or a dict."""
    if isinstance(params, dict):
        return {k: float(params[k]) for k in _PARAM_NAMES}
    return {k: float(getattr(params, k)) for k in _PARAM_NAMES}


def solve_day(prices: np.ndarray, soc0: float, soc_end: float | None, params) -> dict:
    """Solve the perfect-foresight battery LP over the given price vector.

    Parameters
    ----------
    prices  : 1-D array of hourly prices ($/MWh), length T >= 1 (any horizon).
    soc0    : state of charge (MWh) before the first hour.
    soc_end : required state of charge after the last hour, or None for free.
    params  : battery parameters (config module, object or dict) with
              POWER_MW, ETA_CHARGE, ETA_DISCHARGE, SOC_MIN, SOC_MAX,
              DEGRADATION_PER_MWH.

    Returns
    -------
    dict with keys
        status   : "optimal" or the solver's message
        success  : bool
        profit   : optimal objective value ($), NaN if not solved
        charge, discharge, soc : arrays of length T (MW, MW, MWh end-of-hour)
        revenue  : sum p*(d-c) ($);  degradation : wear cost ($)
    """
    p = np.asarray(prices, dtype=float).ravel()
    T = p.size
    if T == 0:
        raise ValueError("prices must contain at least one hour")
    if np.isnan(p).any():
        raise ValueError("prices contain NaN")
    q = _get_params(params)
    eta_c, eta_d = q["ETA_CHARGE"], q["ETA_DISCHARGE"]

    # Variable vector x = [c_1..c_T, d_1..d_T, s_1..s_T]
    # linprog minimises, so use the negative of the profit.
    cost = np.concatenate([p, -(p - q["DEGRADATION_PER_MWH"]), np.zeros(T)])

    # Dynamics as equalities:  s_t - s_{t-1} - eta_c c_t + d_t/eta_d = 0  (t>=2)
    #                          s_1 - eta_c c_1 + d_1/eta_d = soc0          (t=1)
    I = sp.identity(T, format="csr")
    shift = sp.eye(T, k=-1, format="csr")            # picks s_{t-1}
    A_dyn = sp.hstack([-eta_c * I, (1.0 / eta_d) * I, I - shift], format="csr")
    b_dyn = np.zeros(T)
    b_dyn[0] = soc0

    A_eq, b_eq = A_dyn, b_dyn
    if soc_end is not None:
        row = sp.csr_matrix(([1.0], ([0], [3 * T - 1])), shape=(1, 3 * T))
        A_eq = sp.vstack([A_dyn, row], format="csr")
        b_eq = np.append(b_dyn, soc_end)

    bounds = ([(0.0, q["POWER_MW"])] * (2 * T)
              + [(q["SOC_MIN"], q["SOC_MAX"])] * T)

    res = linprog(cost, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")

    out = {"status": "optimal" if res.status == 0 else res.message,
           "success": res.status == 0}
    if res.status != 0:
        nan = np.full(T, np.nan)
        out.update(profit=np.nan, revenue=np.nan, degradation=np.nan,
                   charge=nan, discharge=nan.copy(), soc=nan.copy())
        return out

    x = res.x
    c, d, s = x[:T], x[T:2 * T], x[2 * T:]
    c = np.clip(c, 0, None)
    d = np.clip(d, 0, None)
    revenue = float(p @ (d - c))
    degradation = float(q["DEGRADATION_PER_MWH"] * d.sum())
    out.update(profit=-float(res.fun), revenue=revenue, degradation=degradation,
               charge=c, discharge=d, soc=s)
    return out
