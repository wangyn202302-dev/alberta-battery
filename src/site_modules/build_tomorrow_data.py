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
SITE = "https://wangyn202302-dev.github.io/alberta-battery/"
CHEAP_H, PEAK_H, TRACK_DAYS = 4, 3, 14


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
    c0, cm = best_block(h, CHEAP_H, True)
    p0, pm = best_block(h, PEAK_H, False)
    nxt.update(mean=round(float(h.mean()), 2), max=round(float(h.max()), 2), min=round(float(h.min()), 2),
               cheap=dict(start=c0, len=CHEAP_H, mean=round(cm, 2)), peak=dict(start=p0, len=PEAK_H, mean=round(pm, 2)))

    # ---- track record: forecast vs actual on the last TRACK_DAYS days that have both
    days = [d for d in fc.index if d in act and d < nxt["date"]][-TRACK_DAYS:]
    track, errs, naive, chit, phit = [], [], [], [], []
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
        track.append(dict(date=d, src=str(fc.loc[d, "src"]), fc=f.round(2).tolist(), actual=a.tolist(), mae=round(mae, 2),
                          p_spike=float(ph.loc[d, "p_weather"]) if d in ph.index else None))
    stats = dict(n=len(days), mae=round(float(np.mean(errs)), 2) if errs else None,
                 naive_mae=round(float(np.mean(naive)), 2) if naive else None,
                 cheap_overlap=round(float(np.mean(chit)), 3) if chit else None,
                 peak_hit=round(float(np.mean(phit)), 3) if phit else None,
                 n_frozen=sum(1 for t in track if t["src"] == "frozen"))
    return dict(built=datetime.now().strftime("%Y-%m-%d %H:%M"), next=nxt, track=track, stats=stats,
                block=dict(cheap=CHEAP_H, peak=PEAK_H))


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
            "<title>Alberta power price — tomorrow</title>"
            f"<link>{SITE}tomorrow.html</link>"
            "<description>A daily forecast of tomorrow's hourly Alberta (AESO) pool price: cheapest and priciest hours, spike chance.</description>"
            "<language>en-ca</language>" + "".join(items) + "</channel></rss>\n")


def write(out, paper_dir):
    data = build(paper_dir)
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
