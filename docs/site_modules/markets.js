/* Markets module: the same battery across North America, plus fuel vs power.
   Markets.init(el, {lang, dataUrl}) · Markets.setLang(l) · Markets.refreshTheme()
   Needs Chart.js 4 and (optionally) KaTeX. Styles via the site's CSS variables. */
(function () {
  "use strict";
  let root, D, lang = "en", sel = ["alberta", "caiso"], charts = {}, zoom = false;

  const TX = {
    en: {
      rank_t: "Battery value by market", rank_s: "Perfect-foresight profit of the same 10 MW / 20 MWh battery, CAD per MW of power per year (2025 – Dec 2026).",
      ca: "Canada", us: "United States", proxy: "proxy", partial: "partial data",
      tbl_t: "The numbers", tbl_s: "Click rows to compare up to three markets in the charts below.",
      c_mkt: "Market", c_mean: "Mean", c_std: "Std dev", c_neg: "Neg. hours", c_p99: "99th pct", c_spread: "Daily spread", c_val: "C$/MW/yr", c_top: "Top-10% days",
      dur_t: "Price-duration curve", dur_s: "Sort every hour of the year from most to least expensive. The battery earns on the steep left tip and the gap between the two ends.",
      dur_x: "% of hours with a price at least this high", zoom: "Zoom into the top 10%", unzoom: "Show all hours",
      shape_t: "Average day", shape_s: "Mean price by local hour. Solar markets sag at midday; Alberta peaks in the evening.",
      shape_x: "local hour", cad: "C$/MWh",
      mon_t: "Battery value by month", mon_s: "Where the money comes from: a few scarce months carry most of the year.",
      fuel_t: "Oil, gas and Alberta power", fuel_s: "Monthly averages. Alberta's power price barely follows fuel: it follows how tight supply is.",
      sc_t: "Alberta daily power price vs Henry Hub gas", sc_s: "Each dot is a day. The regression line is almost flat.",
      hh: "Henry Hub US$/MMBtu", abp: "Alberta pool, daily mean C$/MWh",
      math_t: "∑ The math behind it", notes_t: "What these numbers are — and are not",
      notes: [
        "<b>BC and Québec have no hourly wholesale market.</b> BC Hydro and Hydro-Québec are vertically integrated utilities with regulated rates. We show the closest traded prices: BC Hydro's node in the Western EIM (an imbalance price, checked against the Mid-C daily index, r ≈ 0.52) and the Hydro-Québec interface buses in New York and New England.",
        "<b>Ontario is partial.</b> The HOEP ended on 2025-04-30 with the market renewal; IESO's public site only keeps about 90 days of the new zonal price. The Ontario row covers only the days we could get; the NYISO border bus is a fuller proxy.",
        "<b>PJM is missing</b> (its data API needs a free key). SPP was not attempted.",
        "<b>Hourly averages understate CAISO and BC.</b> Their 5-minute prices swing far more than the hourly mean, and real batteries there also earn from ancillary services. All values are perfect-foresight upper bounds for energy arbitrage only, for a price-taker.",
      ],
      oil: "WTI US$/bbl", brent: "Brent US$/bbl", wcs: "WCS US$/bbl", hhm: "Henry Hub US$/MMBtu", abgas: "Alberta gas ref C$/GJ", abpool: "Alberta pool C$/MWh (right axis)",
      fx: "US prices converted with the Bank of Canada daily USD/CAD rate.",
    },
    zh: {
      rank_t: "同一块电池在各个市场值多少", rank_s: "同一块 10 MW / 20 MWh 电池在完美预知下的利润，按每 MW 功率每年多少加元算（2025 年到 2026 年 12 月）。",
      ca: "加拿大", us: "美国", proxy: "参考价", partial: "数据不全",
      tbl_t: "具体数字", tbl_s: "点表格里的行，最多选三个市场放进下面的图里对比。",
      c_mkt: "市场", c_mean: "均价", c_std: "标准差", c_neg: "负价小时", c_p99: "99 分位", c_spread: "日内价差", c_val: "加元/MW/年", c_top: "最好 10% 的天",
      dur_t: "价格持续曲线", dur_s: "把一年里每个小时的电价从高到低排好。电池赚的就是左边那一小截陡峭的尖，以及两头之间的落差。",
      dur_x: "电价不低于这个值的小时占比 %", zoom: "放大最贵的 10%", unzoom: "显示全部小时",
      shape_t: "平均的一天", shape_s: "按当地小时算的平均电价。太阳能多的市场中午塌下去，阿尔伯塔在傍晚冲高。",
      shape_x: "当地小时", cad: "加元/MWh",
      mon_t: "每个月的电池价值", mon_s: "钱从哪来：一年里少数几个供应紧张的月份贡献了大部分利润。",
      fuel_t: "石油、天然气和阿尔伯塔电价", fuel_s: "月平均。阿尔伯塔电价几乎不跟着燃料走，它跟的是供需有多紧。",
      sc_t: "阿尔伯塔每日电价 vs Henry Hub 天然气", sc_s: "每个点是一天。回归线几乎是平的。",
      hh: "Henry Hub 美元/MMBtu", abp: "阿尔伯塔电价日均 加元/MWh",
      math_t: "∑ 背后的数学", notes_t: "这些数字是什么，不是什么",
      notes: [
        "<b>BC 和魁北克没有每小时的电力批发市场。</b>BC Hydro 和 Hydro-Québec 是发输配一体的省公司，电价受监管。这里放的是最接近的交易价格：BC Hydro 在西部 EIM 的节点价（是不平衡电量的边际价，和 Mid-C 日度指数的相关系数约 0.52），以及魁北克在纽约和新英格兰的接口节点价。",
        "<b>安大略的数据不全。</b>HOEP 在 2025-04-30 市场改革后停发，IESO 公开网站上新的区域电价只保留约 90 天。安大略那一行只用了能拿到的天，纽约边境节点是更完整的参考。",
        "<b>PJM 没有</b>（它的数据接口要申请免费 key）。SPP 没做。",
        "<b>小时平均会低估加州和 BC。</b>它们的 5 分钟电价波动比小时平均大得多，而且那里的电池还能赚辅助服务的钱。所有数值都是只做能量套利、价格接受者、完美预知下的上限。",
      ],
      oil: "WTI 美元/桶", brent: "Brent 美元/桶", wcs: "WCS 美元/桶", hhm: "Henry Hub 美元/MMBtu", abgas: "阿省天然气参考价 加元/GJ", abpool: "阿尔伯塔电价 加元/MWh（右轴）",
      fx: "美国价格按加拿大央行每日美元兑加元汇率换算。",
    },
  };
  const t = (k) => TX[lang][k];
  const css = (v, fb) => (getComputedStyle(document.documentElement).getPropertyValue(v).trim() || fb);
  const fmt = (x, d = 0) => Number(x).toLocaleString(lang === "zh" ? "zh-CN" : "en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
  const R = (id) => D.regions.find((r) => r.id === id);
  const name = (r) => (lang === "zh" ? r.zh : r.en);
  const PAL = ["#f5b528", "#22c3cf", "#e0607e", "#8b7cf6"];
  const tex = (s, disp = true) => (window.katex ? katex.renderToString(s, { displayMode: disp, throwOnError: false }) : s);

  function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function card(title, sub) {
    const c = el("div", "mk-card");
    c.appendChild(el("h3", "mk-h", title));
    if (sub) c.appendChild(el("p", "mk-sub", sub));
    root.appendChild(c);
    return c;
  }
  function canvas(parent, h) { const w = el("div", "mk-cv"); w.style.height = h + "px"; const c = el("canvas"); w.appendChild(c); parent.appendChild(w); return c; }
  function baseOpts() {
    const tx = css("--text-2", "#9aa4b2"), gr = css("--border", "rgba(255,255,255,.1)");
    return {
      responsive: true, maintainAspectRatio: false, animation: false,
      plugins: { legend: { labels: { color: tx, boxWidth: 12 } }, tooltip: { mode: "index", intersect: false } },
      scales: { x: { ticks: { color: tx }, grid: { color: gr } }, y: { ticks: { color: tx }, grid: { color: gr } } },
    };
  }
  function kill() { Object.values(charts).forEach((c) => c.destroy()); charts = {}; }

  function render() {
    kill(); root.innerHTML = "";
    const regs = [...D.regions].sort((a, b) => b.value - a.value);

    // 1. ranking
    let c = card(t("rank_t"), t("rank_s"));
    const ca = css("--accent", "#f5b528"), us = css("--text-2", "#8a94a6");
    const rk = canvas(c, 40 + regs.length * 30);
    charts.rank = new Chart(rk, {
      type: "bar",
      data: { labels: regs.map((r) => name(r) + (r.kind === "proxy" ? " *" : r.kind === "partial" ? " †" : "")),
        datasets: [{ data: regs.map((r) => r.value), backgroundColor: regs.map((r) => (r.country === "CA" ? ca : us)), borderRadius: 4 }] },
      options: Object.assign(baseOpts(), { indexAxis: "y", plugins: { legend: { display: false }, tooltip: { callbacks: { label: (i) => "C$ " + fmt(i.raw) + " / MW / yr" } } } }),
    });
    c.appendChild(el("p", "mk-foot", `<span class="mk-sw" style="background:${ca}"></span>${t("ca")} &nbsp; <span class="mk-sw" style="background:${us}"></span>${t("us")} &nbsp; * ${t("proxy")} &nbsp; † ${t("partial")} · ${t("fx")}`));

    // 2. table
    c = card(t("tbl_t"), t("tbl_s"));
    const wrap = el("div", "mk-tw"); const tb = el("table", "mk-tbl");
    tb.innerHTML = `<thead><tr><th>${t("c_mkt")}</th><th>${t("c_mean")}</th><th>${t("c_std")}</th><th>${t("c_neg")}</th><th>${t("c_p99")}</th><th>${t("c_spread")}</th><th>${t("c_val")}</th><th>${t("c_top")}</th></tr></thead>`;
    const body = el("tbody");
    regs.forEach((r) => {
      const tr = el("tr", sel.includes(r.id) ? "on" : "");
      const tag = r.kind === "proxy" ? ` <span class="mk-tag">${t("proxy")}</span>` : r.kind === "partial" ? ` <span class="mk-tag">${t("partial")}</span>` : "";
      const k = sel.indexOf(r.id);
      tr.innerHTML = `<td>${k >= 0 ? `<span class="mk-dot" style="background:${PAL[k]}"></span>` : ""}${name(r)}${tag}</td><td>${fmt(r.mean, 1)}</td><td>${fmt(r.std, 1)}</td><td>${fmt(r.neg, 1)}%</td><td>${fmt(r.p99)}</td><td>${fmt(r.spread)}</td><td><b>${fmt(r.value)}</b></td><td>${fmt(r.top10 * 100)}%</td>`;
      tr.addEventListener("click", () => {
        const i = sel.indexOf(r.id);
        if (i >= 0) { if (sel.length > 1) sel.splice(i, 1); } else { sel.push(r.id); if (sel.length > 3) sel.shift(); }
        render();
      });
      body.appendChild(tr);
    });
    tb.appendChild(body); wrap.appendChild(tb); c.appendChild(wrap);
    c.appendChild(el("p", "mk-foot", lang === "zh" ? "价格单位都是加元/MWh；负价小时是电价低于 0 的小时占比。" : "Prices in C$/MWh; negative hours = share of hours priced below zero."));

    const grid = el("div", "mk-grid"); root.appendChild(grid);
    // 3. duration curve
    c = card(t("dur_t"), t("dur_s")); grid.appendChild(c);
    const zb = el("button", "mk-btn", zoom ? t("unzoom") : t("zoom")); zb.type = "button";
    zb.addEventListener("click", () => { zoom = !zoom; render(); }); c.appendChild(zb);
    const lim = zoom ? 10 : 100;
    const dc = canvas(c, 280);
    const dopt = baseOpts();
    dopt.scales.x = Object.assign(dopt.scales.x, { type: "linear", min: 0, max: lim, title: { display: true, text: t("dur_x"), color: css("--text-2", "#999") } });
    dopt.scales.y.title = { display: true, text: t("cad"), color: css("--text-2", "#999") };
    if (!zoom) dopt.scales.y.max = 400;
    dopt.plugins.tooltip = { mode: "nearest", intersect: false };
    charts.dur = new Chart(dc, { type: "line", data: { datasets: sel.map((id, k) => ({ label: name(R(id)), data: D.q.filter((q) => q <= lim).map((q) => ({ x: q, y: R(id).dur[q] })), borderColor: PAL[k], backgroundColor: PAL[k], pointRadius: 0, borderWidth: 2, tension: 0.2 })) }, options: dopt });
    // 4. average day
    c = card(t("shape_t"), t("shape_s")); grid.appendChild(c);
    const sc = canvas(c, 280);
    const sopt = baseOpts(); sopt.scales.x.title = { display: true, text: t("shape_x"), color: css("--text-2", "#999") }; sopt.scales.y.title = { display: true, text: t("cad"), color: css("--text-2", "#999") };
    charts.shape = new Chart(sc, { type: "line", data: { labels: [...Array(24).keys()], datasets: sel.map((id, k) => ({ label: name(R(id)), data: R(id).shape, borderColor: PAL[k], backgroundColor: PAL[k], pointRadius: 2, borderWidth: 2, tension: 0.3 })) }, options: sopt });

    // 5. monthly value
    c = card(t("mon_t"), t("mon_s"));
    const months = [...new Set(sel.flatMap((id) => Object.keys(R(id).monthly)))].sort();
    const mc = canvas(c, 260);
    const mopt = baseOpts(); mopt.scales.y.title = { display: true, text: lang === "zh" ? "加元 / MW / 月" : "C$ per MW per month", color: css("--text-2", "#999") };
    charts.mon = new Chart(mc, { type: "bar", data: { labels: months, datasets: sel.map((id, k) => ({ label: name(R(id)), data: months.map((m) => R(id).monthly[m] ?? null), backgroundColor: PAL[k], borderRadius: 3 })) }, options: mopt });

    // 6. fuel
    const g2 = el("div", "mk-grid"); root.appendChild(g2);
    c = card(t("fuel_t"), t("fuel_s")); g2.appendChild(c);
    const F = D.fuel, fm = Object.keys(F.AB_pool).sort();
    const fc = canvas(c, 300);
    const fopt = baseOpts();
    fopt.scales.y.title = { display: true, text: lang === "zh" ? "美元/桶 · 美元/MMBtu × 10" : "US$/bbl · US$/MMBtu × 10", color: css("--text-2", "#999") };
    fopt.scales.y2 = { position: "right", ticks: { color: css("--text-2", "#999") }, grid: { display: false }, title: { display: true, text: "C$/MWh", color: css("--text-2", "#999") } };
    const line = (lab, obj, col, extra) => Object.assign({ label: lab, data: fm.map((m) => obj[m] ?? null), borderColor: col, backgroundColor: col, pointRadius: 0, borderWidth: 2, tension: 0.25, spanGaps: true }, extra || {});
    const hh10 = {}; Object.entries(F.HenryHub_spot).forEach(([k, v]) => (hh10[k] = v * 10));
    charts.fuel = new Chart(fc, { type: "line", data: { labels: fm, datasets: [
      line(t("oil"), F.WTI_spot, "#8b7cf6"), line(t("brent"), F.Brent_spot, "#5b8def"), line(t("wcs"), F.WCS_monthly_AB, "#b08968"),
      line(t("hhm") + " ×10", hh10, "#22c3cf"),
      line(t("abpool"), F.AB_pool, "#f5b528", { yAxisID: "y2", borderWidth: 3, borderDash: [5, 3] }),
    ] }, options: fopt });
    // scatter
    c = card(t("sc_t"), t("sc_s")); g2.appendChild(c);
    const S = D.scatter;
    const xs = [Math.min(...S.hh), Math.max(...S.hh)];
    const pc = canvas(c, 300);
    const popt = baseOpts(); popt.plugins.tooltip = { mode: "nearest", intersect: true };
    popt.scales.x = Object.assign(popt.scales.x, { type: "linear", title: { display: true, text: t("hh"), color: css("--text-2", "#999") } });
    popt.scales.y.title = { display: true, text: t("abp"), color: css("--text-2", "#999") }; popt.scales.y.max = 400;
    charts.sc = new Chart(pc, { type: "scatter", data: { datasets: [
      { label: lang === "zh" ? "每天" : "days", data: S.hh.map((x, i) => ({ x, y: S.ab[i] })), backgroundColor: "rgba(34,195,207,.45)", pointRadius: 2.2 },
      { label: `ŷ = ${S.b0} ${S.b1 < 0 ? "−" : "+"} ${Math.abs(S.b1)}·x  (r = ${S.r})`, type: "line", data: xs.map((x) => ({ x, y: S.b0 + S.b1 * x })), borderColor: "#f5b528", borderWidth: 2.5, pointRadius: 0 },
    ] }, options: popt });

    // 7. math
    const ab = R("alberta");
    const m = card(t("math_t"));
    m.classList.add("mk-math");
    const P = D.battery.P;
    const blocks = lang === "zh" ? [
      ["1 · 一年的电池价值", "每天用同一个线性规划求出最优利润 π_d（完美预知，半满开始、半满结束），再折算成每 MW 每年：", `V=\\frac{365}{N}\\cdot\\frac{1}{P}\\sum_{d=1}^{N}\\pi_d^{*}\\qquad\\text{阿尔伯塔：}\\ \\frac{365}{${ab.days}}\\cdot\\frac{1}{${P}}\\sum\\pi_d^{*}=${fmt(ab.value)}\\ \\text{加元/MW/年}`, "除以 P 是因为利润和功率成正比（网站第 04 节证明过）：同样 2 小时时长的电池，功率翻倍利润也翻倍，所以这个指标能在不同规模之间比较。"],
      ["2 · 价格持续曲线就是分位数函数", "把一年里的小时电价从高到低排序，横轴第 q% 处的值就是：", `D(q)=F^{-1}\\!\\left(1-\\tfrac{q}{100}\\right),\\qquad F(x)=\\Pr(p_t\\le x)`, "电池能赚多少，大致看两样东西：最左边那一截尖峰有多高，以及每天高价和低价之间差多少。所以均价最高的纽约市，电池价值反而不如阿尔伯塔。"],
      ["3 · 利润集中度", "把每天的利润从大到小排序，最好的 10% 的天占全年利润的比例：", `s_{10}=\\frac{\\sum_{d\\in\\text{top }10\\%}\\pi_d^{*}}{\\sum_{d}\\pi_d^{*}}\\qquad\\text{阿尔伯塔：}\\ s_{10}=${fmt(ab.top10 * 100)}\\%`, "如果每天赚得一样多，这个值是 10%。阿尔伯塔一半以上的利润来自最好的 10% 的天，这就是为什么预测尖峰日这么重要。"],
      ["4 · 燃料和电价的相关系数", "皮尔逊相关系数，以及最小二乘回归线：", `r=\\frac{\\sum(x_i-\\bar x)(y_i-\\bar y)}{\\sqrt{\\sum(x_i-\\bar x)^2\\sum(y_i-\\bar y)^2}}=${S.r},\\qquad \\hat\\beta_1=r\\,\\frac{s_y}{s_x}=${S.b1}\\quad(n=${S.n})`, "r 接近 0：在这两年里，天然气便宜还是贵，几乎解释不了阿尔伯塔当天的电价。阿尔伯塔气价一直在每 GJ 1 到 2 加元的低位，电价高低主要看风小不小、天冷不冷、机组有没有停。"],
      ["5 · 美元换算", "美国市场的价格先按当天汇率换成加元：", `p_t^{\\text{CAD}}=p_t^{\\text{USD}}\\cdot e_{d(t)},\\qquad e_d=\\text{加拿大央行当日 USD/CAD}`, "汇率在这两年里变动约 ±5%，对排名几乎没有影响。"],
    ] : [
      ["1 · One year of battery value", "Each day we solve the same linear program for the best profit π_d (perfect foresight, start and end half full), then scale to per-MW per-year:", `V=\\frac{365}{N}\\cdot\\frac{1}{P}\\sum_{d=1}^{N}\\pi_d^{*}\\qquad\\text{Alberta: }\\ \\frac{365}{${ab.days}}\\cdot\\frac{1}{${P}}\\sum\\pi_d^{*}=${fmt(ab.value)}\\ \\text{C\\$/MW/yr}`, "Dividing by P works because profit is linear in power at fixed duration (proved in section 04): double the power and the energy, and every term doubles. So the number is comparable across sizes."],
      ["2 · The duration curve is a quantile function", "Sort the year's hourly prices from high to low; the value at q% is", `D(q)=F^{-1}\\!\\left(1-\\tfrac{q}{100}\\right),\\qquad F(x)=\\Pr(p_t\\le x)`, "What a battery earns depends on how tall the left tip is and how far apart each day's high and low prices are — not on the average level. That is why New York City, with the highest mean price, is worth less than Alberta."],
      ["3 · How concentrated the profit is", "Rank days by profit; the share earned on the best 10% of days is", `s_{10}=\\frac{\\sum_{d\\in\\text{top }10\\%}\\pi_d^{*}}{\\sum_{d}\\pi_d^{*}}\\qquad\\text{Alberta: }\\ s_{10}=${fmt(ab.top10 * 100)}\\%`, "If every day paid the same this would be 10%. Alberta earns more than half its profit on a tenth of its days — which is why forecasting spike days matters so much."],
      ["4 · Correlation between fuel and power", "Pearson correlation and the least-squares slope:", `r=\\frac{\\sum(x_i-\\bar x)(y_i-\\bar y)}{\\sqrt{\\sum(x_i-\\bar x)^2\\sum(y_i-\\bar y)^2}}=${S.r},\\qquad \\hat\\beta_1=r\\,\\frac{s_y}{s_x}=${S.b1}\\quad(n=${S.n})`, "r ≈ 0: in 2025–26 the gas price explains almost nothing about Alberta's daily power price. Alberta gas sat at 1–2 C$/GJ; power prices were set by wind, cold and outages, i.e. by how tight supply was."],
      ["5 · Currency", "US prices are converted at that day's exchange rate:", `p_t^{\\text{CAD}}=p_t^{\\text{USD}}\\cdot e_{d(t)},\\qquad e_d=\\text{Bank of Canada USD/CAD}`, "The rate moved about ±5% over the period, which does not change the ranking."],
    ];
    blocks.forEach(([h, a, f, b]) => { const s = el("div", "mk-step"); s.innerHTML = `<h4>${h}</h4><p>${a}</p><div class="mk-eq">${tex(f)}</div><p>${b}</p>`; m.appendChild(s); });

    // 8. notes
    const n = card(t("notes_t")); n.classList.add("mk-notes");
    const ul = el("ul"); t("notes").forEach((x) => ul.appendChild(el("li", null, x))); n.appendChild(ul);
  }

  window.Markets = {
    init(target, opts) {
      root = target; root.classList.add("mk-root"); lang = (opts && opts.lang) || "en";
      fetch((opts && opts.dataUrl) || "data/markets.json").then((r) => r.json()).then((d) => { D = d; render(); })
        .catch((e) => { root.textContent = "markets data failed to load"; console.error(e); });
    },
    setLang(l) { lang = l; if (D) render(); },
    refreshTheme() { if (D) render(); },
  };
})();
