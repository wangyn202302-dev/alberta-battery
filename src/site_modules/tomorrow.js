/* "Tomorrow's Alberta power price" — public daily forecast page + home teaser.
   Tomorrow.init(el, {lang, dataUrl})   full page
   Tomorrow.teaser(el, {lang, dataUrl, href})   one-line strip for the home page
   Tomorrow.setLang(l) · Tomorrow.refreshTheme()                                  */
(function () {
  "use strict";
  let root, tz, D, lang = "en", charts = {}, sel = 0;
  const TX = {
    en: {
      kicker: "Alberta pool price · forecast", for: "Forecast for", made: "Frozen", model: "Latest model run (the nightly plan will replace it)",
      cheap: "Cheapest {k} hours", peak: "Priciest {k} hours", mean: "Daily average", spike: "Chance of a price spike",
      spike_lo: "low", spike_mid: "elevated", spike_hi: "high",
      advice_t: "In plain words",
      a_cheap: "Use power between <b>{a}</b> if you can: that block is forecast at about <b>C${v}</b>/MWh.",
      a_peak: "The expensive stretch is <b>{a}</b> (about <b>C${v}</b>/MWh).",
      a_spike: "Spike chance is <b>{p}</b>: {s}.",
      s_lo: "a calm day is most likely", s_mid: "watch the evening — a tight hour is possible", s_hi: "a scarcity spike is quite possible; prices can jump to hundreds of dollars",
      a_wx: "Weather in the forecast: {tmin}–{tmax} °C, wind farms at about {w}% of capacity.",
      hour: "hour (Mountain time)", cad: "C$/MWh", fc: "forecast", act: "actual",
      track_t: "Was it right? The last {n} days", track_s: "Same model, each day's forecast made only with data available the night before.",
      st_mae: "Average error", st_naive: "vs. “tomorrow = today”", st_cheap: "Cheap-block overlap", st_peak: "Peak hour within ±1 h",
      per_mwh: "C$/MWh per hour", better: "{x}% smaller error", of_hours: "of the {k} cheapest hours found",
      pick: "Pick a day:", back: "replayed", frozen: "frozen live",
      who_t: "Who is this for?",
      who: "This is the <b>wholesale pool price</b>, not your electricity bill. Most Alberta homes on a floating rate pay a monthly average, so moving a dishwasher by a few hours will not change the bill much. It matters for people on <b>hourly pool-price contracts</b>, owners of <b>batteries, solar or EV fleets</b>, large loads, traders, and anyone curious about how tight the grid is tomorrow.",
      rss: "Subscribe (RSS)", rss_s: "Paste this into any feed reader to get tomorrow's forecast every night.",
      math_t: "∑ The math, proved",
      teaser: "Tomorrow in Alberta", t_cheap: "cheapest", t_peak: "priciest", t_spike: "spike chance", t_open: "Open the forecast →",
      updated: "Updated every night around 23:30 Mountain time.",
      rel_today: "Today", rel_tom: "Tomorrow", rel_past: "Latest available",
      teaser_today: "Today in Alberta", teaser_past: "Latest Alberta forecast",
      next_due: "This is today's forecast. Tomorrow's comes out tonight around 23:30 Mountain time.",
      alert_today: "today", alert_tom: "tomorrow",
      band: "80% range", a_band: "Each hour has an 80% chance of landing in the shaded range. The widest is <b>{h}</b>: anywhere from about C${lo} to C${hi}/MWh.",
      band_track: "The 80% range held the price in <b>{c}%</b> of hours over these {n} days, and <b>{b}%</b> of {k} days replayed since {s} (target 80%).",
      day_in: "{k} of 24 hours inside the range",
    },
    zh: {
      kicker: "阿尔伯塔电力池价 · 预测", for: "预测日期", made: "冻结于", model: "最新一次模型结果（今晚的正式计划出来后会替换）",
      cheap: "最便宜的 {k} 小时", peak: "最贵的 {k} 小时", mean: "全天平均", spike: "出现尖峰的概率",
      spike_lo: "低", spike_mid: "偏高", spike_hi: "高",
      advice_t: "说人话",
      a_cheap: "能挪的用电尽量放在 <b>{a}</b>：这几个小时预计只有每 MWh 约 <b>{v} 加元</b>。",
      a_peak: "最贵的一段是 <b>{a}</b>（每 MWh 约 <b>{v} 加元</b>）。",
      a_spike: "尖峰概率 <b>{p}</b>：{s}。",
      s_lo: "大概率是平静的一天", s_mid: "留意傍晚，可能有一两个小时偏紧", s_hi: "很可能出现供应紧张，电价可能冲到每 MWh 几百加元",
      a_wx: "天气预报：{tmin} 到 {tmax} °C，风电出力约为装机的 {w}%。",
      hour: "小时（山地时间）", cad: "加元/MWh", fc: "预测", act: "实际",
      track_t: "准不准？最近 {n} 天", track_s: "同一个模型，每天的预测都只用前一天晚上能拿到的数据。",
      st_mae: "平均误差", st_naive: "对比“明天 = 今天”", st_cheap: "便宜时段命中", st_peak: "最贵小时 ±1 小时内",
      per_mwh: "加元/MWh（每小时）", better: "误差小 {x}%", of_hours: "最便宜的 {k} 个小时里猜中的比例",
      pick: "选一天：", back: "回放", frozen: "实盘冻结",
      who_t: "这对谁有用？",
      who: "这是<b>批发池价</b>，不是你家的电费。阿尔伯塔大多数签浮动电价的家庭是按月平均结算的，把洗碗机挪几个小时，账单变化不大。真正用得上的是：签了<b>按小时池价结算合同</b>的用户、有<b>电池、太阳能或电动车队</b>的人、用电大户、交易员，以及想知道明天电网紧不紧的人。",
      rss: "订阅（RSS）", rss_s: "把这个地址放进任何 RSS 阅读器，每天晚上自动收到明天的预测。",
      math_t: "∑ 数学证明",
      teaser: "明天的阿尔伯塔电价", t_cheap: "最便宜", t_peak: "最贵", t_spike: "尖峰概率", t_open: "查看预测 →",
      updated: "每天山地时间 23:30 左右更新。",
      rel_today: "今天", rel_tom: "明天", rel_past: "最近一次",
      teaser_today: "今天的阿尔伯塔电价", teaser_past: "最近一次阿尔伯塔电价预测",
      next_due: "这是今天的预测。明天的预测今晚山地时间 23:30 左右出来。",
      alert_today: "今天", alert_tom: "明天",
      band: "80% 区间", a_band: "每个小时的实际电价有 80% 的把握落在阴影里。最宽的是 <b>{h}</b>：每 MWh 大约 {lo} 到 {hi} 加元都有可能。",
      band_track: "这 {n} 天里，80% 区间命中了 <b>{c}%</b> 的小时；{s} 以来回放 {k} 天，命中 <b>{b}%</b>（目标 80%）。",
      day_in: "24 个小时里有 {k} 个落在区间内",
    },
  };
  const t = (k, v) => { let s = TX[lang][k]; if (v) Object.entries(v).forEach(([a, b]) => (s = s.split("{" + a + "}").join(b))); return s; };
  const css = (v, fb) => getComputedStyle(document.documentElement).getPropertyValue(v).trim() || fb;
  const hh = (h) => String(h % 24).padStart(2, "0") + ":00";
  const pct = (p) => (p == null ? "–" : p < 0.01 ? "<1%" : Math.round(100 * p) + "%");
  const blk = (b) => `${hh(b.start)}–${hh(b.start + b.len)}`;
  const fmt = (x, d = 0) => Number(x).toLocaleString(lang === "zh" ? "zh-CN" : "en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
  const tex = (s) => (window.katex ? katex.renderToString(s, { displayMode: true, throwOnError: false }) : s);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  function dateLabel(d) {
    const x = new Date(d + "T12:00:00");
    return x.toLocaleDateString(lang === "zh" ? "zh-CN" : "en-CA", { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  }
  // The forecast for day D is frozen just after midnight Alberta time, so during D it is
  // "today's" forecast; label it relative to the Alberta calendar date, not always "tomorrow".
  function abToday() {
    const p = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Edmonton", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
    const g = (k) => p.find((x) => x.type === k).value;
    return `${g("year")}-${g("month")}-${g("day")}`;
  }
  function rel(d) {
    const days = Math.round((Date.parse(d + "T00:00:00Z") - Date.parse(abToday() + "T00:00:00Z")) / 864e5);
    return days === 0 ? "today" : days === 1 ? "tom" : days < 0 ? "past" : "future";
  }
  function spikeWord(p) { return p == null ? ["–", ""] : p < 0.1 ? [t("spike_lo"), "lo"] : p < 0.3 ? [t("spike_mid"), "mid"] : [t("spike_hi"), "hi"]; }
  function base() {
    const tx = css("--text-2", "#9aa4b2"), gr = css("--border", "rgba(127,127,127,.2)");
    return { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { labels: { color: tx, boxWidth: 12 } }, tooltip: { mode: "index", intersect: false } },
      scales: { x: { ticks: { color: tx }, grid: { display: false }, title: { display: true, text: t("hour"), color: tx } }, y: { ticks: { color: tx }, grid: { color: gr }, title: { display: true, text: t("cad"), color: tx } } } };
  }

  function render() {
    Object.values(charts).forEach((c) => c.destroy()); charts = {}; root.innerHTML = "";
    const n = D.next, H = n.hours;
    // ---- headline card
    const r = rel(n.date), when = r === "today" ? t("alert_today") : r === "tom" ? t("alert_tom") : dateLabel(n.date);
    if (D.alert) root.appendChild(el("div", "tm-alert", lang === "zh" ? `⚠️ <b>尖峰预警</b>：${when}出现电价尖峰的概率是 <b>${pct(n.p_spike)}</b>，最可能在 ${blk(n.peak)}。`
      : `⚠️ <b>Spike watch</b>: ${when} has a <b>${pct(n.p_spike)}</b> chance of a price spike, most likely ${blk(n.peak)}.`));
    const top = el("div", "tm-card tm-top");
    const sw = spikeWord(n.p_spike);
    top.innerHTML = `<div class="tm-kick">${t("kicker")}</div>
      <h3 class="tm-date">${t("for")} · ${r === "future" ? "" : `<span class="tm-rel tm-rel-${r}">${t("rel_" + r)}</span> `}${dateLabel(n.date)}</h3>
      <p class="tm-run">${n.source === "plan" ? t("made") + " " + (n.run || "") : t("model")} · ${r === "today" ? t("next_due") : t("updated")}</p>
      <div class="tm-tiles">
        <div class="tm-tile good"><span>${t("cheap", { k: n.cheap.len })}</span><b>${blk(n.cheap)}</b><small>≈ C$${fmt(n.cheap.mean)}/MWh</small></div>
        <div class="tm-tile bad"><span>${t("peak", { k: n.peak.len })}</span><b>${blk(n.peak)}</b><small>≈ C$${fmt(n.peak.mean)}/MWh</small></div>
        <div class="tm-tile"><span>${t("mean")}</span><b>C$${fmt(n.mean)}</b><small>min ${fmt(n.min)} · max ${fmt(n.max)}</small></div>
        <div class="tm-tile sp-${sw[1]}"><span>${t("spike")}</span><b>${pct(n.p_spike)}</b><small>${sw[0]}</small></div>
      </div>`;
    const cw = el("div", "tm-cv"); cw.style.height = "300px"; const cv = el("canvas"); cw.appendChild(cv); top.appendChild(cw);
    const inC = (h) => h >= n.cheap.start && h < n.cheap.start + n.cheap.len, inP = (h) => h >= n.peak.start && h < n.peak.start + n.peak.len;
    const good = css("--good", "#22a06b"), bad = css("--bad", "#e5484d"), mid = css("--text-2", "#8a94a6");
    const bandDs = (lo, hi, col, type) => (lo && hi ? [
      { type, label: t("band"), data: lo, borderColor: "transparent", backgroundColor: "transparent", pointRadius: 0, order: 5, tension: 0.25 },
      { type, label: t("band"), data: hi, borderColor: "transparent", backgroundColor: col, fill: "-1", pointRadius: 0, order: 5, tension: 0.25 }] : []);
    charts.top = new Chart(cv, { type: "bar", data: { labels: H.map((_, h) => hh(h)), datasets: [{ label: t("fc"), data: H, borderRadius: 4, order: 1,
      backgroundColor: H.map((_, h) => (inC(h) ? good : inP(h) ? bad : mid + "88")) }, ...bandDs(n.lo, n.hi, "rgba(245,181,40,.18)", "line")] },
      options: Object.assign(base(), { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (i) => "C$ " + fmt(i.raw, 1) + " /MWh" } } } }) });
    // advice
    const adv = el("div", "tm-adv");
    let a = `<h4>${t("advice_t")}</h4><ul><li>${t("a_cheap", { a: blk(n.cheap), v: fmt(n.cheap.mean) })}</li><li>${t("a_peak", { a: blk(n.peak), v: fmt(n.peak.mean) })}</li>`;
    if (n.p_spike != null) a += `<li>${t("a_spike", { p: pct(n.p_spike), s: t("s_" + sw[1]) })}</li>`;
    if (n.lo && n.hi) { let wi = 0; H.forEach((_, h) => { if (n.hi[h] - n.lo[h] > n.hi[wi] - n.lo[wi]) wi = h; });
      a += `<li>${t("a_band", { h: hh(wi), lo: fmt(n.lo[wi]), hi: fmt(n.hi[wi]) })}</li>`; }
    if (n.tmin != null) a += `<li>${t("a_wx", { tmin: fmt(n.tmin), tmax: fmt(n.tmax), w: fmt(100 * (n.wind || 0)) })}</li>`;
    adv.innerHTML = a + "</ul>"; top.appendChild(adv);
    root.appendChild(top);

    // ---- track record
    const S = D.stats, tr = D.track;
    if (tr.length) {
      const c = el("div", "tm-card");
      const better = S.naive_mae ? Math.round(100 * (1 - S.mae / S.naive_mae)) : null;
      c.innerHTML = `<h3 class="tm-h">${t("track_t", { n: S.n })}</h3><p class="tm-sub">${t("track_s")}</p>
        <div class="tm-tiles">
          <div class="tm-tile"><span>${t("st_mae")}</span><b>C$${fmt(S.mae, 1)}</b><small>${t("per_mwh")}</small></div>
          <div class="tm-tile good"><span>${t("st_naive")}</span><b>${better != null ? t("better", { x: better }) : "–"}</b><small>C$${fmt(S.naive_mae, 1)} → C$${fmt(S.mae, 1)}</small></div>
          <div class="tm-tile"><span>${t("st_cheap")}</span><b>${fmt(100 * S.cheap_overlap)}%</b><small>${t("of_hours", { k: D.block.cheap })}</small></div>
          <div class="tm-tile"><span>${t("st_peak")}</span><b>${fmt(100 * S.peak_hit)}%</b><small>${S.n} ${lang === "zh" ? "天" : "days"}</small></div>
        </div>` + (S.band_cover != null && D.band ? `<p class="tm-sub">${t("band_track", { c: fmt(100 * S.band_cover), n: S.n, b: fmt(100 * D.band.cover, 1), k: D.band.n_days, s: D.band.since })}</p>` : "");
      const pk = el("div", "tm-pick"); pk.appendChild(el("span", null, t("pick")));
      if (sel >= tr.length) sel = 0;
      [...tr].reverse().forEach((d, i) => {
        const b = el("button", i === sel ? "on" : "", d.date.slice(5)); b.type = "button";
        b.title = (d.src === "frozen" ? t("frozen") : t("back")) + " · MAE " + d.mae;
        b.addEventListener("click", () => { sel = i; render(); });
        pk.appendChild(b);
      });
      c.appendChild(pk);
      const d = [...tr].reverse()[sel];
      const w = el("div", "tm-cv"); w.style.height = "260px"; const cv2 = el("canvas"); w.appendChild(cv2); c.appendChild(w);
      charts.tr = new Chart(cv2, { type: "line", data: { labels: d.fc.map((_, h) => hh(h)), datasets: [
        { label: t("fc"), data: d.fc, borderColor: css("--accent", "#f5b528"), backgroundColor: css("--accent", "#f5b528"), borderWidth: 2.5, pointRadius: 0, tension: 0.25 },
        { label: t("act"), data: d.actual, borderColor: css("--text", "#ddd"), backgroundColor: css("--text", "#ddd"), borderWidth: 2, pointRadius: 2, borderDash: [5, 3], tension: 0.15 },
        ...bandDs(d.lo, d.hi, "rgba(245,181,40,.16)", "line"),
      ] }, options: Object.assign(base(), { plugins: { legend: { labels: { color: css("--text-2", "#9aa4b2"), boxWidth: 12, filter: (it, cd) => it.datasetIndex !== 2 } }, tooltip: { mode: "index", intersect: false } } }) });
      c.appendChild(el("p", "tm-foot", `${d.date} · MAE C$${fmt(d.mae, 1)}${d.inside != null ? " · " + t("day_in", { k: d.inside }) : ""} · ${d.src === "frozen" ? t("frozen") : t("back")}`));
      root.appendChild(c);
    }

    // ---- who / rss / math
    const g = el("div", "tm-grid"); root.appendChild(g);
    const who = el("div", "tm-card"); who.innerHTML = `<h3 class="tm-h">${t("who_t")}</h3><p class="tm-p">${t("who")}</p>`; g.appendChild(who);
    const rs = el("div", "tm-card"); const url = new URL("feed.xml", document.baseURI).href;
    rs.innerHTML = `<h3 class="tm-h">${t("rss")}</h3><p class="tm-p">${t("rss_s")}</p><div class="tm-url"><code>${url}</code><button type="button">${lang === "zh" ? "复制" : "Copy"}</button></div>`;
    rs.querySelector("button").addEventListener("click", (e) => { navigator.clipboard && navigator.clipboard.writeText(url); e.target.textContent = "✓"; });
    g.appendChild(rs);
    const m = el("div", "tm-card tm-math"); m.appendChild(el("h3", "tm-h", t("math_t")));
    const B = lang === "zh" ? [
      ["每小时电价的点预测", "两个模型取加权平均：一个只看历史电价和 AESO 公布的负荷/供应预测，一个再加上天气预报（温度、风速换算成风电出力）。", "\\hat p_h=(1-w)\\,\\hat p^{\\,\\text{base}}_h+w\\,\\hat p^{\\,\\text{weather}}_h,\\qquad w=0.5", "两个模型都是 LightGBM（梯度提升树），每个月用之前所有数据重新训练一次。"],
      ["尖峰概率", "逻辑回归：输入是天气和供需特征 x，输出“明天至少有一个小时电价很高”的概率。", "\\Pr(\\text{spike}\\mid x)=\\sigma(\\beta^{\\top}x)=\\frac{1}{1+e^{-\\beta^{\\top}x}}", "这个概率也决定电池明天用哪套策略：超过 0.2 就换成更激进的随机规划。"],
      ["最便宜的连续时段", "在 24 个小时里找连续 k 小时、平均预测价最低的一段：", "s^{*}=\\arg\\min_{s}\\ \\frac{1}{k}\\sum_{h=s}^{s+k-1}\\hat p_h,\\qquad k=" + D.block.cheap, "最贵时段同理，取 argmax，k = " + D.block.peak + "。"],
      ["80% 区间怎么来的", "先算过去每天每小时的对数误差，再取它的 10% 和 90% 分位数，加回到明天的预测上。只用这一天之前 " + (D.band ? D.band.window : 180) + " 天的误差，同一小时和相邻两个小时放在一起算：", "e_{d,h}=\\ln(1+p_{d,h})-\\ln(1+\\hat p_{d,h}),\\qquad \\bigl[(1+\\hat p_h)\\,e^{\\hat q_{0.1}(h)}-1,\\ (1+\\hat p_h)\\,e^{\\hat q_{0.9}(h)}-1\\bigr]", "用对数是因为电价越高误差越大，区间往上长、往下短。打分用分位数损失（pinball loss），区间越窄越准分越低：<i>L</i><sub>τ</sub>(<i>y</i>, <i>q</i>) = max{τ(<i>y</i> − <i>q</i>), (τ − 1)(<i>y</i> − <i>q</i>)}。" + (D.band ? "回放 " + D.band.n_days + " 天：命中 " + fmt(100 * D.band.cover, 1) + "%，平均损失 " + fmt(D.band.pinball, 2) + "；不分小时的同宽度区间是 " + fmt(D.band.pinball_flat, 2) + "。" : "")],
      ["准不准怎么算", "平均绝对误差，以及拿“明天和今天一样”当对照：", "\\text{MAE}=\\frac{1}{24N}\\sum_{d=1}^{N}\\sum_{h=0}^{23}\\bigl|\\hat p_{d,h}-p_{d,h}\\bigr|,\\qquad \\text{naive: }\\hat p_{d,h}=p_{d-1,h}", "要是连这个笨办法都比不过，模型就没用。最近 " + S.n + " 天：模型 " + fmt(S.mae, 1) + "，笨办法 " + fmt(S.naive_mae, 1) + "。"],
    ] : [
      ["Point forecast of each hour", "A weighted blend of two models: one sees past prices and AESO's published load/supply forecasts, the other also sees the weather forecast (temperature, and wind speed turned into wind-farm output).", "\\hat p_h=(1-w)\\,\\hat p^{\\,\\text{base}}_h+w\\,\\hat p^{\\,\\text{weather}}_h,\\qquad w=0.5", "Both are LightGBM gradient-boosted trees, retrained every month on all earlier data."],
      ["Spike chance", "A logistic regression on weather and supply features x gives the probability that tomorrow has at least one very expensive hour:", "\\Pr(\\text{spike}\\mid x)=\\sigma(\\beta^{\\top}x)=\\frac{1}{1+e^{-\\beta^{\\top}x}}", "The same number picks tomorrow's battery strategy: above 0.2 it switches to the more aggressive stochastic plan."],
      ["The cheapest block", "Among all contiguous k-hour windows, take the one with the lowest mean forecast:", "s^{*}=\\arg\\min_{s}\\ \\frac{1}{k}\\sum_{h=s}^{s+k-1}\\hat p_h,\\qquad k=" + D.block.cheap, "The priciest block is the argmax with k = " + D.block.peak + "."],
      ["Where the 80% range comes from", "Take each past day's log error for each hour, find its 10% and 90% quantiles, and add them back onto tomorrow's forecast. Only the " + (D.band ? D.band.window : 180) + " days before the day are used, and each hour is pooled with its two neighbours:", "e_{d,h}=\\ln(1+p_{d,h})-\\ln(1+\\hat p_{d,h}),\\qquad \\bigl[(1+\\hat p_h)\\,e^{\\hat q_{0.1}(h)}-1,\\ (1+\\hat p_h)\\,e^{\\hat q_{0.9}(h)}-1\\bigr]", "Logs because errors grow with the price, so the range is longer on the upside. It is scored with the quantile (pinball) loss, which rewards ranges that are both narrow and honest: <i>L</i><sub>τ</sub>(<i>y</i>, <i>q</i>) = max{τ(<i>y</i> − <i>q</i>), (τ − 1)(<i>y</i> − <i>q</i>)}." + (D.band ? " Replayed over " + D.band.n_days + " days: held " + fmt(100 * D.band.cover, 1) + "% of hours, mean loss " + fmt(D.band.pinball, 2) + " vs " + fmt(D.band.pinball_flat, 2) + " for one width for every hour." : "")],
      ["Scoring it", "Mean absolute error, against the naive guess “tomorrow looks like today”:", "\\text{MAE}=\\frac{1}{24N}\\sum_{d=1}^{N}\\sum_{h=0}^{23}\\bigl|\\hat p_{d,h}-p_{d,h}\\bigr|,\\qquad \\text{naive: }\\hat p_{d,h}=p_{d-1,h}", "If the model could not beat that, it would be useless. Last " + S.n + " days: model " + fmt(S.mae, 1) + ", naive " + fmt(S.naive_mae, 1) + "."],
    ];
    B.forEach(([h, p1, f, p2]) => { const s = el("div", "tm-step"); s.innerHTML = `<h4>${h}</h4><p>${p1}</p><div class="tm-eq">${tex(f)}</div><p>${p2}</p>`; m.appendChild(s); });
    root.appendChild(m);
  }

  function renderTeaser() {
    if (!tz || !D) return;
    const n = D.next;
    tz.el.innerHTML = `<a class="tm-teaser${D.alert ? " alert" : ""}" href="${tz.href}"><span class="tm-t-k">⚡ ${t({ today: "teaser_today", past: "teaser_past" }[rel(n.date)] || "teaser")} · ${n.date.slice(5)}</span>
      <span><small>${t("t_cheap")}</small><b class="g">${blk(n.cheap)}</b></span>
      <span><small>${t("t_peak")}</small><b class="r">${blk(n.peak)}</b></span>
      <span><small>${t("t_spike")}</small><b>${pct(n.p_spike)}</b></span>
      <span class="tm-t-go">${t("t_open")}</span></a>`;
  }
  function load(url) { return D ? Promise.resolve(D) : fetch(url || "data/tomorrow.json").then((r) => r.json()).then((d) => (D = d)); }

  window.Tomorrow = {
    init(target, o) { root = target; lang = (o && o.lang) || "en"; root.classList.add("tm-root");
      load(o && o.dataUrl).then(render).catch((e) => { root.textContent = "forecast data failed to load"; console.error(e); }); },
    teaser(target, o) { tz = { el: target, href: (o && o.href) || "tomorrow.html" }; lang = (o && o.lang) || lang;
      load(o && o.dataUrl).then(renderTeaser).catch((e) => console.error(e)); },
    setLang(l) { lang = l; if (D) { if (root) render(); renderTeaser(); } },
    refreshTheme() { if (D && root) render(); },
  };
})();
