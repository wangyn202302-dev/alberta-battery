"""Data for the public "Tomorrow's Alberta power price" page + an RSS feed.

Reads the nightly paper-trading outputs (data/paper/plans/*.json, fc_history.csv, p_history.csv)
and actual pool prices (data/pool_price.csv). build_site.py calls build(paper_dir) and writes
data/tomorrow.json and feed.xml next to the pages.

    .venv/bin/python src/site_modules/build_tomorrow_data.py      # prints a summary
"""
import glob
import json
import os
from datetime import datetime, timedelta
from email.utils import format_datetime
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PRICE_FILE = os.path.join(ROOT, "data", "pool_price.csv")
SITE = os.environ.get("SITE_URL", "https://chinookforecast.github.io/")
CHEAP_H, PEAK_H, TRACK_DAYS = 4, 3, 14
# 80% range: empirical 10%/90% quantiles of past log forecast errors, per hour (pooled with the
# neighbouring hours), over the BAND_WIN days before the day in question. No look-ahead: the band
# for day D uses only days < D, and the point forecast for D was itself made the night before.
BAND_Q, BAND_WIN, BAND_MIN, PRICE_CAP = (0.1, 0.9), 180, 60, 999.99


def best_block(x, k, cheapest=True):
    """Start hour of the contiguous k-hour block with the lowest (or highest) mean."""
    s = [np.mean(x[i:i + k]) for i in range(0, 25 - k)]
    i = int(np.argmin(s) if cheapest else np.argmax(s))
    return i, float(s[i])


def actual_days():
    p = pd.read_csv(PRICE_FILE, parse_dates=["time"])
    p["d"] = p["time"].dt.strftime("%Y-%m-%d")
    g = p.groupby("d")["price"]
    full = g.count()
    return {d: g.get_group(d).to_numpy().round(2) for d in full[full == 24].index}


def lerr(a, f):
    return np.log1p(np.clip(a, 0, None)) - np.log1p(np.clip(f, 0, None))


def band_from(f, E, pooled=False):
    """lo, hi for forecast f (24,) from a matrix of past log errors E (days x 24)."""
    lo, hi = np.empty(24), np.empty(24)
    for h in range(24):
        e = E.ravel() if pooled else E[:, max(0, h - 1):h + 2].ravel()
        q1, q9 = np.quantile(e, BAND_Q)
        base = np.log1p(max(float(f[h]), 0.0))
        lo[h], hi[h] = np.expm1(base + q1), np.expm1(base + q9)
    return np.clip(lo, 0, PRICE_CAP), np.clip(hi, 0, PRICE_CAP)


def pinball(a, lo, hi):
    """Mean pinball (quantile) loss of the 10% and 90% quantiles, C$/MWh."""
    q1, q9 = BAND_Q
    l1 = np.maximum(q1 * (a - lo), (q1 - 1) * (a - lo))
    l9 = np.maximum(q9 * (a - hi), (q9 - 1) * (a - hi))
    return float((l1 + l9).mean() / 2)


def bands(fc, act, wcols):
    """Band for every forecast day that has enough history; plus a back-test summary."""
    days = [d for d in fc.index if d in act]
    E = {d: lerr(act[d], fc.loc[d, wcols].astype(float).to_numpy()) for d in days}
    out, bt = {}, dict(hit=0, n=0, width=0.0, pin=[], pin_flat=[], days=[])
    for d in fc.index:
        lo_d = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=BAND_WIN)).strftime("%Y-%m-%d")
        past = [E[x] for x in days if lo_d <= x < d]
        if len(past) < BAND_MIN:
            continue
        M = np.vstack(past)
        f = fc.loc[d, wcols].astype(float).to_numpy()
        lo, hi = band_from(f, M)
        out[d] = (lo, hi)
        if d in act:
            a = act[d]
            flo, fhi = band_from(f, M, pooled=True)
            bt["hit"] += int(((a >= lo) & (a <= hi)).sum()); bt["n"] += 24
            bt["width"] += float((hi - lo).sum())
            bt["pin"].append(pinball(a, lo, hi)); bt["pin_flat"].append(pinball(a, flo, fhi)); bt["days"].append(d)
    summary = None
    if bt["n"]:
        summary = dict(level=80, window=BAND_WIN, since=bt["days"][0], n_days=len(bt["days"]),
                       cover=round(bt["hit"] / bt["n"], 3), width=round(bt["width"] / bt["n"], 1),
                       pinball=round(float(np.mean(bt["pin"])), 2), pinball_flat=round(float(np.mean(bt["pin_flat"])), 2))
    return out, summary


def build(paper_dir):
    act = actual_days()
    fc = pd.read_csv(os.path.join(paper_dir, "fc_history.csv"))
    fc = fc.drop_duplicates("date", keep="last").set_index("date")
    wcols = [f"w{h}" for h in range(24)]
    ph = pd.read_csv(os.path.join(paper_dir, "p_history.csv")).drop_duplicates("date", keep="last").set_index("date")

    # ---- next day: newest frozen plan, else newest model forecast
    plans = sorted(glob.glob(os.path.join(paper_dir, "plans", "*.json")))
    nxt = None
    if plans:
        pl = json.load(open(plans[-1]))
        wd = pl.get("weather_daily") or {}
        nxt = dict(date=pl["target"], source="plan", run=pl.get("run_ts_mountain"),
                   hours=[round(float(v), 2) for v in pl["forecast_w"]], p_spike=float(pl.get("p_weather", 0)),
                   tmin=wd.get("w_tmin"), tmax=wd.get("w_tmax"), wind=wd.get("w_wind_cf"), wind_eve=wd.get("w_wind_cf_eve"))
    if nxt is None or (len(fc) and fc.index[-1] > nxt["date"] and fc.index[-1] not in act):
        d = fc.index[-1]
        nxt = dict(date=d, source="model", run=None, hours=fc.loc[d, wcols].astype(float).round(2).tolist(),
                   p_spike=float(ph.loc[d, "p_weather"]) if d in ph.index else None, tmin=None, tmax=None, wind=None, wind_eve=None)
    h = np.array(nxt["hours"])
    B, band_bt = bands(fc, act, wcols)
    past = [d for d in fc.index if d in act and d < nxt["date"]][-BAND_WIN:]
    if len(past) >= BAND_MIN:
        M = np.vstack([lerr(act[d], fc.loc[d, wcols].astype(float).to_numpy()) for d in past])
        lo, hi = band_from(h, M)
        nxt.update(lo=lo.round(2).tolist(), hi=hi.round(2).tolist())
    c0, cm = best_block(h, CHEAP_H, True)
    p0, pm = best_block(h, PEAK_H, False)
    nxt.update(mean=round(float(h.mean()), 2), max=round(float(h.max()), 2), min=round(float(h.min()), 2),
               cheap=dict(start=c0, len=CHEAP_H, mean=round(cm, 2)), peak=dict(start=p0, len=PEAK_H, mean=round(pm, 2)))

    # ---- track record: forecast vs actual on the last TRACK_DAYS days that have both
    days = [d for d in fc.index if d in act and d < nxt["date"]][-TRACK_DAYS:]
    track, errs, naive, chit, phit, bhit, bn = [], [], [], [], [], 0, 0
    for d in days:
        f, a = fc.loc[d, wcols].astype(float).to_numpy(), act[d]
        prev = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        mae = float(np.abs(f - a).mean())
        errs.append(mae)
        if prev in act:
            naive.append(float(np.abs(act[prev] - a).mean()))
        fc0, _ = best_block(f, CHEAP_H, True)
        ac0, _ = best_block(a, CHEAP_H, True)
        chit.append(len(set(range(fc0, fc0 + CHEAP_H)) & set(range(ac0, ac0 + CHEAP_H))) / CHEAP_H)
        phit.append(abs(int(np.argmax(f)) - int(np.argmax(a))) <= 1)
        rec = dict(date=d, src=str(fc.loc[d, "src"]), fc=f.round(2).tolist(), actual=a.tolist(), mae=round(mae, 2),
                   p_spike=float(ph.loc[d, "p_weather"]) if d in ph.index else None)
        if d in B:
            lo, hi = B[d]
            inside = int(((a >= lo) & (a <= hi)).sum())
            bhit += inside; bn += 24
            rec.update(lo=lo.round(2).tolist(), hi=hi.round(2).tolist(), inside=inside)
        track.append(rec)
    stats = dict(n=len(days), mae=round(float(np.mean(errs)), 2) if errs else None,
                 naive_mae=round(float(np.mean(naive)), 2) if naive else None,
                 cheap_overlap=round(float(np.mean(chit)), 3) if chit else None,
                 peak_hit=round(float(np.mean(phit)), 3) if phit else None,
                 n_frozen=sum(1 for t in track if t["src"] == "frozen"),
                 band_cover=round(bhit / bn, 3) if bn else None)
    return dict(built=datetime.now().strftime("%Y-%m-%d %H:%M"), next=nxt, track=track, stats=stats,
                block=dict(cheap=CHEAP_H, peak=PEAK_H), band=band_bt)


def feed_xml(data, old_items=()):
    n = data["next"]
    c, p = n["cheap"], n["peak"]
    title = f"Alberta power {n['date']}: cheapest {c['start']:02d}:00–{c['start'] + c['len']:02d}:00, priciest {p['start']:02d}:00–{p['start'] + p['len']:02d}:00"
    ps = f"{round(100 * n['p_spike'])}%" if n.get("p_spike") is not None else "n/a"
    desc = (f"Forecast pool price for {n['date']} (Mountain time). Cheapest {c['len']} h block: {c['start']:02d}:00–{c['start'] + c['len']:02d}:00 "
            f"at about C${c['mean']:.0f}/MWh. Priciest {p['len']} h: {p['start']:02d}:00–{p['start'] + p['len']:02d}:00 at about C${p['mean']:.0f}/MWh. "
            f"Daily mean C${n['mean']:.0f}/MWh; chance of a price spike {ps}. Wholesale pool price, not a retail bill.")
    now = format_datetime(datetime.now().astimezone())
    item = (f"<item><title>{escape(title)}</title><link>{SITE}tomorrow.html</link><guid isPermaLink=\"false\">ab-{n['date']}</guid>"
            f"<pubDate>{now}</pubDate><description>{escape(desc)}</description></item>")
    items = [item] + [i for i in old_items if f"ab-{n['date']}<" not in i][:29]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            "<title>Chinook Forecast — Alberta power price tomorrow</title>"
            f"<link>{SITE}tomorrow.html</link>"
            "<description>A daily forecast of tomorrow's hourly Alberta (AESO) pool price: cheapest and priciest hours, spike chance.</description>"
            "<language>en-ca</language>" + "".join(items) + "</channel></rss>\n")


def share_image(data, path):
    """1200x630 card of tomorrow's forecast: used as og:image and for daily posts."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    n = data["next"]
    h = np.array(n["hours"])
    c, p = n["cheap"], n["peak"]
    fig = plt.figure(figsize=(12, 6.3), dpi=100, facecolor="#0a1324")
    ax = fig.add_axes([0.07, 0.13, 0.9, 0.52], facecolor="#0a1324")
    col = ["#3ccf8e" if c["start"] <= i < c["start"] + c["len"] else "#ff6b6b" if p["start"] <= i < p["start"] + p["len"] else "#5a6b8c" for i in range(24)]
    ax.bar(range(24), h, color=col, width=0.78)
    ax.set_xticks(range(0, 24, 2), [f"{i:02d}" for i in range(0, 24, 2)], color="#aab4c8", fontsize=13)
    ax.tick_params(axis="y", colors="#aab4c8", labelsize=12)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.grid(axis="y", color="#22314f", lw=0.8)
    ax.set_axisbelow(True)
    ax.set_ylabel("C$/MWh", color="#aab4c8", fontsize=12)
    d = datetime.strptime(n["date"], "%Y-%m-%d").strftime("%a %b %-d, %Y")
    fig.text(0.07, 0.9, "Chinook Forecast · Alberta power price", color="#f5b528", fontsize=17, weight="bold")
    fig.text(0.07, 0.81, d, color="white", fontsize=30, weight="bold")
    ps = "n/a" if n.get("p_spike") is None else ("<1%" if n["p_spike"] < 0.01 else f"{round(100 * n['p_spike'])}%")
    info = [("cheapest", f"{c['start']:02d}–{c['start'] + c['len']:02d}h", "#3ccf8e"), ("priciest", f"{p['start']:02d}–{p['start'] + p['len']:02d}h", "#ff6b6b"),
            ("daily avg", f"C${n['mean']:.0f}", "white"), ("spike chance", ps, "white")]
    for i, (k, v, cl) in enumerate(info):
        x = 0.07 + i * 0.225
        fig.text(x, 0.735, k, color="#8a96ad", fontsize=12)
        fig.text(x, 0.685, v, color=cl, fontsize=21, weight="bold")
    fig.text(0.07, 0.035, "Hourly AESO pool price · Mountain time · wholesale, not a retail bill", color="#6f7c95", fontsize=11)
    fig.text(0.97, 0.035, SITE.replace("https://", "").rstrip("/"), color="#f5b528", fontsize=12, ha="right")
    fig.savefig(path, facecolor=fig.get_facecolor())
    plt.close(fig)


SPIKE_ALERT, SPIKE_PRICE = 0.3, 200.0


def post_drafts(data):
    """Plain-text drafts for social posts (never posted automatically). Saved under data/social/."""
    n, c, p = data["next"], data["next"]["cheap"], data["next"]["peak"]
    url = SITE + "tomorrow.html"
    ps = "n/a" if n.get("p_spike") is None else ("<1%" if n["p_spike"] < 0.01 else f"{round(100 * n['p_spike'])}%")
    out = [f"Alberta power price forecast for {n['date']}: cheapest {c['start']:02d}:00–{c['start'] + c['len']:02d}:00 "
           f"(~C${c['mean']:.0f}/MWh), priciest {p['start']:02d}:00–{p['start'] + p['len']:02d}:00 (~C${p['mean']:.0f}/MWh), "
           f"spike chance {ps}. Student project, forecast vs actual tracked publicly: {url}"]
    if n.get("p_spike") is not None and n["p_spike"] >= SPIKE_ALERT:
        out.insert(0, f"Heads-up Alberta: my model gives tomorrow ({n['date']}) a {ps} chance of a pool-price spike, most likely around "
                      f"{p['start']:02d}:00–{p['start'] + p['len']:02d}:00. I'll post how it turned out. {url}")
    if data["track"]:
        y = data["track"][-1]
        if (y.get("p_spike") or 0) >= SPIKE_ALERT and max(y["actual"]) >= SPIKE_PRICE:
            out.insert(0, f"Called it: last night the model gave {y['date']} a {round(100 * y['p_spike'])}% spike chance; the pool price hit "
                          f"C${max(y['actual']):.0f}/MWh at {int(np.argmax(y['actual'])):02d}:00. Tomorrow's forecast: {url}")
    return out


def write(out, paper_dir):
    data = build(paper_dir)
    n = data["next"]
    data["alert"] = bool(n.get("p_spike") is not None and n["p_spike"] >= SPIKE_ALERT)
    try:
        sd = os.path.join(ROOT, "data", "social")
        os.makedirs(sd, exist_ok=True)
        with open(os.path.join(sd, f"{n['date']}.txt"), "w") as fh:
            fh.write("\n\n---\n\n".join(post_drafts(data)) + "\n")
    except Exception as e:
        print("post drafts failed:", e)
    try:
        share_image(data, os.path.join(out, "tomorrow.png"))
    except Exception as e:  # never break the nightly build over a picture
        print("share image failed:", e)
    with open(os.path.join(out, "data", "tomorrow.json"), "w") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    fp = os.path.join(out, "feed.xml")
    old = []
    if os.path.exists(fp):
        import re
        old = re.findall(r"<item>.*?</item>", open(fp, encoding="utf-8").read(), re.S)
    with open(fp, "w", encoding="utf-8") as fh:
        fh.write(feed_xml(data, old))
    return data


if __name__ == "__main__":
    d = build(os.path.join(ROOT, "data", "paper"))
    n = d["next"]
    print(n["date"], n["source"], "mean", n["mean"], "cheap", n["cheap"], "peak", n["peak"], "p", n["p_spike"])
    print("track", d["stats"])
    print("band", d["band"], "next lo/hi", (n.get("lo") or [])[:3], (n.get("hi") or [])[:3])
