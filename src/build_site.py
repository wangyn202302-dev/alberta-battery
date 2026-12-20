"""Build the static project website: docs/index.html + docs/data/{days,summary}.json.

    .venv/bin/python src/build_site.py                 # full build (re-runnable nightly)
    .venv/bin/python src/build_site.py --paper-dir data/paper_dryrun   # test the live-ledger section
    .venv/bin/python src/build_site.py --template src/site_template_v2.html --out site_v2   # v2 design preview
    .venv/bin/python src/build_site.py --template src/site_template_v3.html --out site_v3   # v3 preview (drawer + math)

Per-day schedules are recomputed with the project's own modules:
  * perfect foresight  = battery_lp.solve_day on the day's actual prices (SOC 10 -> 10 MWh)
  * champion D_weather = rolling_mpc.run_day with the hourly intraday correction on the
    blend+weather point forecast (identical to stoch_v7.run_D / paper_trade.settle_day);
    forecasts from data/paper/fc_history.csv (archive through 2026-12-08, then "retro"/"frozen"
    rows written by paper_trade with the same no-look-ahead pipeline); beta for day D is fitted on
    log errors of all days 2025-03-01 .. D-1 (as run_v6._beta).
  * fixed clock (monthly chart only) = baselines.plan_from_hours on the last 30 days' hourly means.
The build checks the recomputed daily profits against results/v7/daily_profit.csv.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

import config as cfg                                  # noqa: E402
import forecast as fc                                 # noqa: E402
import rolling_mpc as rm                              # noqa: E402
import baselines as bl                                # noqa: E402
from battery_lp import solve_day                      # noqa: E402

SITE = ".site"   # local clone of chinookforecast.github.io (docs/ only redirects)
CHAMP_START = pd.Timestamp("2025-03-01")
HOLD = "2026-01-01"
FC_HIST = "data/paper/fc_history.csv"
N_WORKERS = 8


# ================================================================ per-day schedules
def load_inputs():
    P = fc.load_prices()["price"]                       # clipped 0..1000, complete grid (ffill)
    raw = pd.read_csv(cfg.PRICE_FILE, parse_dates=["time"])
    n_raw = raw.groupby(raw.time.dt.normalize()).time.nunique()
    day = P.index.normalize()
    M = P.to_frame("p").assign(d=day, h=P.index.hour).pivot(index="d", columns="h", values="p")
    good = n_raw[n_raw >= 23].index                      # skip a trailing partial day
    M = M.loc[M.index.isin(good)]
    M = M.loc[:M.index.max()]
    H = pd.read_csv(FC_HIST, parse_dates=["date"]).set_index("date")
    F = H[[f"w{h}" for h in range(24)]].astype(float)
    src = H["src"]
    return M, F, src


def champion_inputs(M, F):
    """days (contiguous from CHAMP_START with both price and forecast), A, F, E, beta, e_prev."""
    days = [d for d in pd.date_range(CHAMP_START, M.index.max()) if d in M.index and d in F.index]
    A = M.loc[days].to_numpy()
    Fm = F.loc[days].to_numpy()
    E = rm.log_err(A, Fm)
    jobs = []
    for i, d in enumerate(days):
        beta = rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)
        e_prev = float(E[i - 1, 23]) if i > 0 else 0.0
        jobs.append((d, A[i], Fm[i], E[i], beta, e_prev))
    return jobs


def champ_worker(job):
    d, a, f, E_today, beta, e_prev = job

    def e_last(h):
        return e_prev if h == 0 else E_today[h - 1]
    lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
    return d, lg["d"] - lg["c"], np.r_[cfg.SOC_START, lg["soc"]], float(lg["cash"].sum())


def perfect_worker(args):
    d, a = args
    r = solve_day(a, cfg.SOC_START, cfg.SOC_START, cfg)
    return d, r["discharge"] - r["charge"], np.r_[cfg.SOC_START, r["soc"]], float(r["profit"])


def fixed_clock(M, d):
    past = M[(M.index < d) & (M.index >= d - pd.Timedelta(days=bl.LOOKBACK_DAYS))]
    order = np.argsort(past.mean().to_numpy())
    clock = bl.plan_from_hours(order[:bl.N_HOURS], order[-bl.N_HOURS:])
    prof, _, _, _ = bl.simulate(M.loc[d].to_numpy(), clock)
    return prof


def r(x, k=1):
    return [None if not np.isfinite(v) else round(float(v), k) for v in x]


def build_days():
    M, F, src = load_inputs()
    jobs = champion_inputs(M, F)
    with Pool(N_WORKERS) as pool:
        champ = {d: (net, soc, pr) for d, net, soc, pr in pool.map(champ_worker, jobs, chunksize=8)}
        perf = {d: (net, soc, pr) for d, net, soc, pr in
                pool.map(perfect_worker, [(d, M.loc[d].to_numpy()) for d in M.index], chunksize=16)}
    days = {}
    clock = {}
    for d in M.index:
        ds = f"{d:%Y-%m-%d}"
        pn, ps, pp = perf[d]
        rec = {"p": r(M.loc[d].to_numpy(), 1),
               "pf": {"net": r(pn, 2), "soc": r(ps, 2), "profit": round(pp)}}
        if d in F.index:
            rec["f"] = r(F.loc[d].to_numpy(), 1)
            rec["fsrc"] = str(src.loc[d])
        if d in champ:
            cn, cs, cp = champ[d]
            rec["ch"] = {"net": r(cn, 2), "soc": r(cs, 2), "profit": round(cp)}
            clock[ds] = fixed_clock(M, d)
        days[ds] = rec
    return days, clock, champ, perf


def validate(champ, perf):
    v7 = pd.read_csv("results/v7/daily_profit.csv")
    v7 = v7[v7.strategy.isin(["D_weather", "perfect"])].pivot(index="date", columns="strategy", values="profit")
    dD, dP = [], []
    for ds, row in v7.iterrows():
        d = pd.Timestamp(ds)
        if d in champ:
            dD.append(abs(champ[d][2] - row["D_weather"]))
        if d in perf:
            dP.append(abs(perf[d][2] - row["perfect"]))
    return dict(n_days=len(dD), max_abs_diff_D_weather=round(max(dD), 4) if dD else None,
                max_abs_diff_perfect=round(max(dP), 4) if dP else None)


# ================================================================ summary numbers from results/
def _row(df, name):
    hit = df[df.iloc[:, 0] == name]
    if hit.empty:
        raise KeyError(f"strategy row not found: {name}")
    return hit.iloc[0]


def journey():
    ro = pd.read_csv("results/rolling/comparison.csv")
    st = pd.read_csv("results/stochastic/comparison.csv")
    v2 = pd.read_csv("results/v2/comparison.csv")
    v3 = pd.read_csv("results/v3/comparison.csv")
    v5 = pd.read_csv("results/v5/comparison.csv")
    v6 = pd.read_csv("results/v6/comparison.csv")
    v7 = pd.read_csv("results/v7/comparison.csv")
    c25r, c26r = "capture_2025 (3/1起)", "capture_2026 (至12/8)"
    c25s, c26s = "捕获率_2025(3/1起)", "捕获率_2026 YTD(至12/8)"
    out = []

    def add(key, phase, df, name, c25, c26, kind, tags=()):
        x = _row(df, name)
        out.append(dict(key=key, phase=phase, c2025=round(float(x[c25]) * 100, 1),
                        c2026=round(float(x[c26]) * 100, 1), kind=kind, tags=list(tags)))
    # phases 1-3: evaluated on both years, no design/hold-out protocol yet
    add("fixed_clock", 1, ro, "固定时钟", c25r, c26r, "pre")
    add("day_ahead", 2, ro, "day_ahead", c25r, c26r, "pre")
    add("two_stage", 2, st, "两阶段日前", c25s, c26s, "pre")
    add("stoch_v1", 2, st, "随机MPC", c25s, c26s, "pre")
    add("mpc_corr", 2, ro, "mpc_corr", c25r, c26r, "pre")
    add("stoch_v2", 3, v2, "随机MPC-v2", c25s, c26s, "pre")
    # phase 4+: chosen on 2025, 2026 = hold-out
    a, b = "capture_2025_in_sample", "capture_2026_holdout"
    add("p4_overfit", 4, v3, "b1 S(H=10,g=0.25) (2025选)", a, b, "holdout", ["overfit"])
    add("p4_switch", 4, v3, "a 切换 2025选=从不切换(=D)", a, b, "holdout")
    a, b = "capture_2025_design", "capture_2026_holdout"
    add("d_weather", 5, v5, "MPC+修正, blend+weather w=0.5", a, b, "holdout", ["champion"])
    add("era5_oracle", 5, v5, "ORACLE: MPC+修正, ERA5 actual weather (look-ahead)", a, b, "oracle")
    add("s_weather", 6, v6, "S_weather(0,1): 随机MPC, 新情景", a, b, "holdout")
    add("p6_overfit", 6, v6, "b1 S(H=10,g=0.5) (2025选)", a, b, "holdout", ["overfit"])
    add("f18", 7, v7, "F18 v2 g=0.5 (2025选定的修正)", a, b, "seen")
    add("switch", 7, v7, "切换 p_weather≥0.2 用 F18 v2 g=0.5 (2025选)", a, b, "seen", ["candidate"])
    add("oracle_switch", 7, v7, "神谕 max(D, F18 v2 g=0.5) (不可实现)", a, b, "oracle")
    # differences vs the benchmark of the time (2026 hold-out) with 90% bootstrap CI
    diffs = {}
    for key, df, name, base_note in [
            ("p4_overfit", v3, "b1 S(H=10,g=0.25) (2025选)", "D"),
            ("d_weather", v5, "MPC+修正, blend+weather w=0.5", "D"),
            ("s_weather", v6, "S_weather(0,1): 随机MPC, 新情景", "D_weather"),
            ("p6_overfit", v6, "b1 S(H=10,g=0.5) (2025选)", "D_weather"),
            ("f18", v7, "F18 v2 g=0.5 (2025选定的修正)", "D_weather"),
            ("switch", v7, "切换 p_weather≥0.2 用 F18 v2 g=0.5 (2025选)", "D_weather")]:
        x = _row(df, name)
        c25 = [c for c in df.columns if c.startswith("diff_vs_D") and "2025" in c]
        diffs[key] = dict(base=base_note, d2026=round(float(x["diff_vs_D_2026" if "diff_vs_D_2026" in df.columns
                                                              else "diff_vs_Dw_2026"]) * 100, 1),
                          lo=round(float(x["boot90_lo_2026"]) * 100, 1), hi=round(float(x["boot90_hi_2026"]) * 100, 1),
                          d2025=round(float(x[c25[0]]) * 100, 1) if c25 else None)
    totals = _row(ro, "perfect")
    return out, diffs, dict(perfect_2025=int(totals["profit_2025 (3/1起)"]),
                            perfect_2026=int(totals["profit_2026 (至12/8)"]))


def what_matters():
    fi = pd.read_csv("results/v5/feature_importance.csv", index_col=0)["mean_gain_share"]
    weather_share = round(float(fi[fi.index.str.startswith("w_")].sum()) * 100, 1)
    top = [dict(name=k, share=round(float(v) * 100, 1), weather=k.startswith("w_")) for k, v in fi.head(15).items()]
    v5 = pd.read_csv("results/v5/comparison.csv")
    v7 = pd.read_csv("results/v7/comparison.csv")
    sc = []
    x = _row(v5, "D: MPC+修正, blend (current champion)")
    sc.append(dict(key="mpc_corr", spike=round(x.capture_2026_spikedays * 100, 1), calm=round(x.capture_2026_calmdays * 100, 1)))
    for key, name in [("d_weather", "D_weather (基准)"), ("s_weather", "S_v2 原条件化 (v6)"),
                      ("f18", "F18 v2 g=0.5 (2025选定的修正)"),
                      ("switch", "切换 p_weather≥0.2 用 F18 v2 g=0.5 (2025选)")]:
        x = _row(v7, name)
        sc.append(dict(key=key, spike=round(x.capture_2026_spike * 100, 1), calm=round(x.capture_2026_calm * 100, 1)))
    dg = pd.read_csv("results/v7/diagnosis_calm2025.csv", nrows=6)
    steps = ["base", "lp_equiv", "calm_spread", "spike_tail", "per_scen_shift", "reweight"]
    diag = [dict(key=k, calm=round(float(v) * 100, 1)) for k, v in zip(steps, dg.capture_2025_calm)]
    # spike-day share of the perfect-foresight upper bound (648 days, results/v2)
    v2 = pd.read_csv("results/v2/comparison.csv")
    p = _row(v2, "完美预知")
    spike_share = round(float(p["尖峰日"]) / float(p["合计"]) * 100, 1)
    return dict(features=top, weather_share=weather_share, spike_calm=sc, diagnosis=diag, spike_share=spike_share)


def paper(pdir):
    led_p, sm_p = os.path.join(pdir, "ledger.csv"), os.path.join(pdir, "running_summary.csv")
    start = None
    if os.path.exists(os.path.join(pdir, "start.json")):
        start = json.load(open(os.path.join(pdir, "start.json"))).get("first_plan_day")
    out = dict(start=start, dir=pdir, ledger=[], summary=[])
    if os.path.exists(led_p):
        led = pd.read_csv(led_p, dtype={"date": str})
        cols = ["date", "status", "decision", "p_weather", "max_price", "spike_day"] + \
            [f"profit_{s}" for s in ("D_weather", "switch", "F18", "fixed_clock", "perfect")]
        led = led[[c for c in cols if c in led.columns]]
        out["ledger"] = json.loads(led.to_json(orient="records", double_precision=2))
    if os.path.exists(sm_p):
        out["summary"] = json.loads(pd.read_csv(sm_p).to_json(orient="records", double_precision=4))
    return out


def monthly(days, clock):
    rows = {}
    for ds, rec in days.items():
        if "ch" not in rec:
            continue
        m = ds[:7]
        g = rows.setdefault(m, dict(month=m, perfect=0.0, champion=0.0, fixed_clock=0.0, n=0))
        g["perfect"] += rec["pf"]["profit"]
        g["champion"] += rec["ch"]["profit"]
        g["fixed_clock"] += clock[ds]
        g["n"] += 1
    return [dict(month=g["month"], perfect=round(g["perfect"]), champion=round(g["champion"]),
                 fixed_clock=round(g["fixed_clock"]), n=g["n"]) for g in rows.values()]


# ================================================================ v2 interactive modules
MODULES = ("sizer", "live", "story")
EXTRA_MODULES = ("mathnotes", "markets", "tomorrow", "oilgas")      # v3: "the math behind it" panels
MOD_DIR = os.path.join(ROOT, "src", "site_modules")


def add_modules(out, paper_dir, html=""):
    """v2+ templates: copy the sizer / live / story modules and their data next to index.html.
    Optional extra modules (EXTRA_MODULES) are copied only when the template references them."""
    import shutil
    sys.path.insert(0, MOD_DIR)
    import build_live_data as bld                       # noqa: E402
    os.makedirs(os.path.join(out, "site_modules"), exist_ok=True)
    for m in MODULES:
        for ext in ("js", "css"):
            shutil.copyfile(os.path.join(MOD_DIR, f"{m}.{ext}"), os.path.join(out, "site_modules", f"{m}.{ext}"))
    for m in EXTRA_MODULES:
        for ext in ("js", "css"):
            src = os.path.join(MOD_DIR, f"{m}.{ext}")
            if f"site_modules/{m}.{ext}" in html and os.path.exists(src):
                shutil.copyfile(src, os.path.join(out, "site_modules", f"{m}.{ext}"))
    # Math Lab lives in its own folder (src/site_modules/mathlab/)
    if "site_modules/mathlab.js" in html:
        ml = os.path.join(MOD_DIR, "mathlab")
        for ext in ("js", "css"):
            shutil.copyfile(os.path.join(ml, f"mathlab.{ext}"), os.path.join(out, "site_modules", f"mathlab.{ext}"))
        shutil.copyfile(os.path.join(ml, "data", "mathlab.json"), os.path.join(out, "data", "mathlab.json"))
    if "site_modules/tomorrow.js" in html:
        import build_tomorrow_data as btd                # noqa: E402
        tm = btd.write(out, paper_dir if os.path.isabs(paper_dir) else os.path.join(ROOT, paper_dir))
        print(f"tomorrow.json: next {tm['next']['date']} ({tm['next']['source']}), track {tm['stats']['n']} days, MAE {tm['stats']['mae']}")
    if "site_modules/oilgas.js" in html:
        src = os.path.join(ROOT, "data", "oilgas", "site.json")
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(out, "data", "oilgas.json"))
    if "site_modules/markets.js" in html:
        shutil.copyfile(os.path.join(MOD_DIR, "data", "markets.json"), os.path.join(out, "data", "markets.json"))
    for f in ("sizer.json", "story.json"):
        shutil.copyfile(os.path.join(MOD_DIR, "data", f), os.path.join(out, "data", f))
    pdir = paper_dir if os.path.isabs(paper_dir) else os.path.join(ROOT, paper_dir)
    live = bld.build(pdir)
    with open(os.path.join(out, "data", "live.json"), "w") as fh:
        json.dump(live, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"modules: {', '.join(MODULES)} -> {out}/site_modules; live.json from {live['source']}: "
          f"{live['n_settled']} settled, latest plan {live['latest_plan']['date'] if live['latest_plan'] else None}")


# ================================================================ main
# ================================================================ v3 multi-page split
# One template -> index.html (landing: hero, stats, cards) + one page per topic.
# Every page carries the same JS; sections that do not belong to a page are hidden by CSS.
PAGES = [  # (file stem, sections shown) — power 4 pages, then oil & gas 4 pages
    ("tomorrow", ["tomorrow"]),
    ("story", ["problem", "story", "data"]),
    ("journey", ["journey", "matters", "live", "methods"]),
    ("tools", ["sizer", "lab", "markets"]),
    ("oil", ["oil"]),
    ("gas", ["gas"]),
    ("record", ["record"]),
    ("oglab", ["oglab"]),
]
# old page -> where its content lives now (each gets a small redirect page)
REDIRECTS = {
    "data": "story.html#data",
    "sizer": "tools.html#sizer",
    "matters": "journey.html#matters",
    "live": "journey.html#live",
    "methods": "journey.html#methods",
    "markets": "tools.html#markets",
    "lab": "tools.html#lab",
    "oilgas": "oil.html",
}
SITE_URL = os.environ.get("SITE_URL", "https://chinookforecast.github.io/")
META = {  # page -> (title, description) — written for search engines, in English
    "index": ("Chinook Forecast — Alberta power price forecast & grid battery study",
              "Tomorrow's hourly Alberta (AESO) pool price forecast, updated nightly, plus an interactive study of how much a grid battery can earn: LP, MPC, stochastic programming, weather."),
    "tomorrow": ("Alberta electricity price tomorrow — hourly AESO pool price forecast | Chinook Forecast",
                 "Forecast of tomorrow's hourly Alberta pool price with an 80% range for every hour: cheapest and most expensive hours, chance of a price spike, and a public track record of forecast vs actual. Updated every night."),
    "story": ("How a grid battery makes money in Alberta — the daily LP, one day hour by hour, any day's data",
              "Buy low, sell high: a 10 MW / 20 MWh battery in Alberta's power market, explained with a linear program and a real day, plus every day since 2025: prices, forecasts and the battery's schedules."),
    "journey": ("Battery models and how they were tested — eight phases, what drives price spikes, a live forward test",
                "How close LP, rolling MPC, forecasting, stochastic programming and weather get to the perfect-foresight bound; what predicts Alberta's spikes; a nightly frozen paper-trading test; no look-ahead and a hold-out year."),
    "tools": ("Grid battery tools for Alberta — size calculator, math lab, other North American markets",
              "Drag a battery's power and duration to see what it would have earned in Alberta, work through seven interactive derivations, and compare the same battery on 11 North American power markets."),
    "oil": ("Alberta crude oil price — WTI next-day range and WCS heavy oil estimate | Chinook Forecast",
            "A daily 80% range for WTI crude, frozen in advance and scored, plus a nowcast of Alberta's WCS heavy oil price before the official monthly number is published."),
    "gas": ("Alberta natural gas price — Henry Hub next-day range and Alberta gas estimate | Chinook Forecast",
            "A daily 80% range for Henry Hub natural gas, frozen in advance and scored, plus a nowcast of Alberta's provincial gas price before the official monthly number is published."),
    "record": ("Oil and gas forecast track record — frozen ranges, scored, and year-by-year back-tests | Chinook Forecast",
               "Every WTI and Henry Hub range and every monthly WCS and Alberta gas estimate, frozen before the price is known and scored afterwards, with back-tests by year and the method."),
    "oglab": ("Oil and gas math lab — EWMA volatility, mean reversion, square-root-of-time ranges | Chinook Forecast",
              "Three interactive experiments with real WTI and WCS data: how long volatility should remember, how a price discount reverts to its mean, and why ranges widen with the square root of time."),
}
META_ZH = {  # the same pages in Chinese (zh/*.html)
    "index": ("Chinook Forecast：阿尔伯塔明日电价预测和电网电池研究",
              "每天晚上更新的阿尔伯塔（AESO）明日逐小时电价预测，以及一项可交互的研究：一块电网电池能赚多少钱，用到线性规划、滚动优化、随机规划和天气预报。"),
    "tomorrow": ("阿尔伯塔明天的电价：AESO 逐小时池价预测 | Chinook Forecast",
                 "明天每个小时的阿尔伯塔电力池价预测和 80% 区间：最便宜和最贵的时段、出现尖峰的概率，以及公开的预测对照记录。每天晚上更新。"),
    "story": ("电网电池在阿尔伯塔怎么赚钱：线性规划、逐小时的一天、任选一天的数据",
              "低买高卖：一块 10 MW / 20 MWh 电池在阿尔伯塔电力市场里怎么运作，用线性规划和真实的一天讲清楚，还能查看 2025 年以来每一天的电价、预测和调度。"),
    "journey": ("电池模型和检验：八个阶段、电价尖峰的成因、每日实盘测试",
                "线性规划、滚动优化、预测、随机规划和天气各自离“完美预知”的上限有多近；什么能预测阿尔伯塔的电价尖峰；每晚冻结的实盘测试；不看未来和留出年。"),
    "tools": ("阿尔伯塔电网电池工具：容量计算器、数学实验室、北美其他电网对比",
              "拖动电池的功率和时长，看它在阿尔伯塔能赚多少；七个可交互的推导；同一块电池放到北美 11 个电力市场的对比。"),
    "oil": ("阿尔伯塔原油价格：WTI 下一个交易日区间和 WCS 重油估算 | Chinook Forecast",
            "WTI 原油每天的 80% 区间，提前冻结、事后打分；以及在省政府公布官方数据之前，对阿尔伯塔 WCS 重油价格的估算。"),
    "gas": ("阿尔伯塔天然气价格：Henry Hub 下一个交易日区间和本省气价估算 | Chinook Forecast",
            "Henry Hub 天然气每天的 80% 区间，提前冻结、事后打分；以及在官方月度数据公布之前，对阿尔伯塔本省气价的估算。"),
    "record": ("油气预测实盘记录：冻结的区间、打分和逐年回测 | Chinook Forecast",
               "每一个 WTI 和 Henry Hub 区间、每一个 WCS 和阿尔伯塔气价的月度估算，都在价格公布前冻结、事后打分，附逐年回测和方法说明。"),
    "oglab": ("油气数学实验室：EWMA 波动率、均值回归、按 √h 变宽的区间 | Chinook Forecast",
              "用真实的 WTI 和 WCS 数据做三个可交互实验：波动率该记多久、价差怎么回到长期水平、区间为什么按时间的平方根变宽。"),
}
SEC2PAGE = {sec: stem for stem, secs in PAGES for sec in secs}


def i18n_table(html):
    """{lang: {key: text}} from the template's `const T = {zh: {...}, en: {...}}`: plain double-quoted
    strings only (template strings and ones with {placeholders} are left for the page's JS)."""
    import re
    i = html.index("const T = {")
    blk = html[i:html.index("\n};", i)]
    a, b = blk.index("\nzh: {"), blk.index("\nen: {")
    pair = re.compile(r'(?<![\w$])([A-Za-z_]\w*)\s*:\s*"((?:[^"\\]|\\.)*)"')
    out = {}
    for lang, part in (("zh", blk[a:b]), ("en", blk[b:])):
        d = {}
        for m in pair.finditer(part):
            try:
                v = json.loads('"' + m.group(2) + '"')
            except ValueError:
                continue
            if not re.search(r"\{\w+\}", v):
                d[m.group(1)] = v
        out[lang] = d
    return out


def prefill(h, table):
    """Write each data-i18n element's text into the HTML (markup only, never inside scripts), so the
    page reads in its own language before any script runs, for readers and for search engines."""
    import re
    start, end = h.index("<body"), h.index('<script src=', h.index("<main>"))
    body = re.sub(r'(<(\w+)\b[^>]*\sdata-i18n="(\w+)"[^>]*>)(</\2>)',
                  lambda m: m.group(1) + table.get(m.group(3), "") + m.group(4), h[start:end])
    return h[:start] + body + h[end:]


def _href(sec):
    """A page's first section links to the page itself; later sections link to their anchor."""
    stem = SEC2PAGE[sec]
    return f"{stem}.html" if dict(PAGES)[stem][0] == sec else f"{stem}.html#{sec}"


def write_redirect(out, old, target):
    """Old URL -> new page (meta refresh + JS; a target without its own #anchor keeps the visitor's)."""
    url = SITE_URL + target
    html = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<title>Moved — Chinook Forecast</title><meta name="robots" content="noindex">'
            f'<link rel="canonical" href="{url}"><meta http-equiv="refresh" content="0; url={target}">'
            f'<script>location.replace("{target}"{"" if "#" in target else " + location.hash"});</script>'
            f'</head><body><p>This page has moved: <a href="{target}">{url}</a></p>'
            f'<p>本页已搬到：<a href="{target}">{url}</a></p></body></html>\n')
    with open(os.path.join(out, f"{old}.html"), "w", encoding="utf-8") as fh:
        fh.write(html)


def make_pages(out, html):
    import re
    # section anchors -> page links (drawer, hero buttons, JS strings)
    for sec in SEC2PAGE:
        html = html.replace(f'href="#{sec}"', f'href="{_href(sec)}"')
    html = html.replace('ctaHref: "#data"', f'ctaHref: "{_href("data")}"').replace('href="#top"', 'href="index.html"')
    # drawer links -> home cards
    nav = re.search(r'<nav class="dr-nav"[^>]*>(.*?)</nav>', html, re.S).group(1)
    links = re.findall(r'(<a href="([^"]+)"[^>]*>.*?</a>)', nav, re.S)
    # home cards, one grid per commodity group (the drawer's group headings)
    groups = []
    for m in re.finditer(r'<div class="dr-grp" data-i18n="([^"]+)"></div>|(<a href="([^"]+)"[^>]*>.*?</a>)', nav, re.S):
        if m.group(1):
            groups.append((m.group(1), []))
            continue
        a, href = m.group(2), m.group(3)
        if href == "tomorrow.html":       # tomorrow has the teaser above the cards
            continue
        groups[-1][1].append(a.replace('<a href=', '<a class="hp-card" href=', 1).replace(' style="--i:', ' data-i="'))
    grids = "".join(f'<h3 class="hp-grp" data-i18n="{g}"></h3><div class="hp-grid hp-n{len(cs)}">' + "".join(cs) + "</div>"
                    for g, cs in groups if cs)
    home = ('<section id="home"><div class="wrap"><div class="reveal"><h2 data-i18n="hp_t"></h2>'
            '<p class="prose" data-i18n="hp_s"></p></div><div id="tmTeaser"></div><div class=\"hp-why reveal\"><h3 data-i18n=\"why_t\"></h3><div class=\"hp-why-grid\"><div><b data-i18n=\"why1_t\"></b><p data-i18n=\"why1_p\"></p></div><div><b data-i18n=\"why2_t\"></b><p data-i18n=\"why2_p\"></p></div><div><b data-i18n=\"why3_t\"></b><p data-i18n=\"why3_p\"></p></div><div><b data-i18n=\"why4_t\"></b><p data-i18n=\"why4_p\"></p></div></div></div>' + grids + "</div></section>\n")
    html = html.replace("<main>", "<main>\n" + home, 1)
    secs = [sec for _, ss in PAGES for sec in ss]
    order = [stem for stem, _ in PAGES]
    titles = {}
    for a, href in links:
        m = re.search(r'data-i18n="([^"]+)"></b>', a)
        stem = href.split("#")[0].replace(".html", "")
        titles.setdefault(stem, m.group(1) if m else stem)

    def cut(h, start, end):
        """Remove the block that opens with `start` and runs to the first `end` after it."""
        i = h.find(start)
        assert i >= 0, start
        j = h.index(end, i) + len(end)
        return h[:i] + h[j:]

    TX = i18n_table(html)
    stems = ["index"] + order + list(REDIRECTS)
    page_link = re.compile(r'(href=\\?"|href: "|ctaHref: ")((?:%s)\.html)' % "|".join(stems))

    def page(stem, shown, lang="en"):
        # Each page carries only its own sections (not hidden copies of the whole site),
        # so search engines see distinct pages; the JS skips renderers whose section is absent.
        css = ""
        h0 = html
        for s in secs:
            if s not in shown:
                h0 = cut(h0, f'<section id="{s}"', "</section>")
        if stem != "index":
            h0 = cut(h0, '<section id="home">', "</section>")
            h0 = cut(h0, '<div class="hero" id="top">', '<div class="scroll-cue" aria-hidden="true"></div>\n</div>')
            h0 = cut(h0, '<div class="stats-band" id="statsBand">', "</p>\n  </div>\n</div>")
            css += "main { padding-top: 8px; }"
            i = order.index(stem)
            prev_s, next_s = (order[i - 1] if i > 0 else "index"), (order[i + 1] if i + 1 < len(order) else None)
            pn = '<nav class="pg-nav"><div class="wrap">'
            pn += (f'<a class="pg-prev" href="{prev_s}.html"><small data-i18n="prev"></small><b data-i18n="{titles.get(prev_s, "home")}"></b></a>')
            pn += (f'<a class="pg-next" href="{next_s}.html"><small data-i18n="next"></small><b data-i18n="{titles[next_s]}"></b></a>' if next_s else
                   '<a class="pg-next" href="index.html"><small data-i18n="next"></small><b data-i18n="home"></b></a>')
            pn += "</div></nav>"
            crumb = (f'<div class="crumb"><div class="wrap"><a href="index.html" data-i18n="home"></a>'
                     f'<span>›</span><span data-i18n="{titles[stem]}"></span></div></div>')
            h = h0.replace("<main>", crumb + "\n<main>", 1).replace("</main>", "</main>\n" + pn, 1)
        else:
            h = h0
        rel = "" if stem == "index" else f"{stem}.html"
        alt = (rel or "index.html") if lang == "zh" else "zh/" + (rel or "index.html")   # the other language
        url_en, url_zh = SITE_URL + rel, SITE_URL + "zh/" + rel
        url = url_zh if lang == "zh" else url_en
        ttl, desc = (META_ZH if lang == "zh" else META).get(stem, META["index"])
        head = (f'<link rel="canonical" href="{url}"><meta property="og:url" content="{url}">'
                f'<link rel="alternate" hreflang="en" href="{url_en}"><link rel="alternate" hreflang="zh-CN" href="{url_zh}">'
                f'<link rel="alternate" hreflang="x-default" href="{url_en}">'
                f'<meta property="og:image" content="{SITE_URL}tomorrow.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
                f'<meta name="twitter:card" content="summary_large_image"><link rel="alternate" type="application/rss+xml" title="Alberta power price — tomorrow" href="{SITE_URL}feed.xml">')
        h = re.sub(r"<title>.*?</title>", f"<title>{ttl}</title>", h, count=1)
        h = re.sub(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{desc}">', h, count=1)
        h = re.sub(r'<meta property="og:title" content="[^"]*">', f'<meta property="og:title" content="{ttl}">', h, count=1)
        h = re.sub(r'<meta property="og:description" content="[^"]*">', f'<meta property="og:description" content="{desc}">', h, count=1)
        h = h.replace("<!--PAGESTYLE-->", head + (f"<style>{css}</style>" if css else "")).replace("<body>", f'<body data-page="{stem}" data-lang="{lang}" data-alt="{alt}">', 1)
        for a, href in links:   # mark the current page in the drawer
            if href.split("#")[0] == f"{stem}.html":
                h = h.replace(a, a.replace("<a ", '<a class="active" aria-current="page" ', 1), 1)
                break
        h = prefill(h, TX[lang])
        if lang == "zh":   # zh/*.html: shared files resolve from the site root, page links stay in zh/
            h = h.replace('<html lang="en">', '<html lang="zh-CN">', 1).replace("<head>", '<head>\n<base href="../">', 1)
            h = page_link.sub(lambda m: m.group(1) + "zh/" + m.group(2), h)
        with open(os.path.join(out, "zh" if lang == "zh" else "", f"{stem}.html"), "w", encoding="utf-8") as fh:
            fh.write(h)

    os.makedirs(os.path.join(out, "zh"), exist_ok=True)
    for lang in ("en", "zh"):
        page("index", [], lang)
        for stem, shown in PAGES:
            page(stem, shown, lang)
    for old, target in REDIRECTS.items():
        assert old not in dict(PAGES), old
        write_redirect(out, old, target)
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    urls = [SITE_URL] + [f"{SITE_URL}{p}.html" for p in order] + [f"{SITE_URL}zh/"] + [f"{SITE_URL}zh/{p}.html" for p in order]
    with open(os.path.join(out, "sitemap.xml"), "w") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                 + "".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq></url>\n" for u in urls) + "</urlset>\n")
    with open(os.path.join(out, "robots.txt"), "w") as fh:
        fh.write(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n")
    print(f"pages (en + zh/): index + {', '.join(order)}; redirects: {', '.join(f'{o}->{t}' for o, t in REDIRECTS.items())}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper-dir", default="data/paper")
    ap.add_argument("--out", default=SITE)
    ap.add_argument("--template", default=os.path.join("src", "site_template.html"),
                    help="HTML template (relative to the project root); default src/site_template.html")
    args = ap.parse_args()
    t0 = time.time()
    days, clock, champ, perf = build_days()
    t_days = time.time() - t0
    check = validate(champ, perf)
    jr, diffs, totals = journey()
    dlist = sorted(days)
    ch_days = [d for d in dlist if "ch" in days[d]]
    pf_tot = sum(days[d]["pf"]["profit"] for d in ch_days)
    ch_tot = sum(days[d]["ch"]["profit"] for d in ch_days)
    summary = dict(
        built=pd.Timestamp.now(tz="America/Edmonton").strftime("%Y-%m-%d %H:%M") + " MT",
        first_day=dlist[0], last_day=dlist[-1], first_champ_day=ch_days[0],
        battery=dict(power=cfg.POWER_MW, energy=cfg.ENERGY_MWH, eta_c=cfg.ETA_CHARGE, eta_d=cfg.ETA_DISCHARGE,
                     soc0=cfg.SOC_START, wear=cfg.DEGRADATION_PER_MWH),
        journey=jr, diffs=diffs, totals=totals, matters=what_matters(),
        monthly=monthly(days, clock), paper=paper(args.paper_dir), check=check,
        site_capture=dict(n=len(ch_days), champion=round(ch_tot / pf_tot * 100, 1),
                          champion_profit=round(ch_tot), perfect_profit=round(pf_tot)),
        retro_days=[d for d in dlist if days[d].get("fsrc") in ("retro", "frozen")],
    )
    os.makedirs(os.path.join(args.out, "data"), exist_ok=True)
    with open(os.path.join(args.out, "data", "days.json"), "w") as fh:
        json.dump(days, fh, separators=(",", ":"), allow_nan=False)
    with open(os.path.join(args.out, "data", "summary.json"), "w") as fh:
        json.dump(summary, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with open(os.path.join(ROOT, args.template), encoding="utf-8") as fh:
        html = fh.read()
    html = html.replace("{{BUILT}}", summary["built"])
    if "<!--MULTIPAGE-->" in html:
        make_pages(args.out, html)
    else:
        with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
    if os.path.basename(args.template).startswith("site_template_v"):     # v2, v3, ... share the modules
        add_modules(args.out, args.paper_dir, html)
    print(f"days: {len(days)} ({dlist[0]} .. {dlist[-1]}), champion days {len(ch_days)}; "
          f"schedules {t_days:.0f}s; total {time.time() - t0:.0f}s")
    print("check vs results/v7:", check)
    for f in ("index.html", "data/days.json", "data/summary.json"):
        print(f"  {f}: {os.path.getsize(os.path.join(args.out, f)) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
