/* Alberta oil & gas page.
   OilGas.init(el, {lang, dataUrl}) · OilGas.setLang(l) · OilGas.refreshTheme()
   Two layers per commodity: the next trading day's 80% range for the U.S. benchmark (daily, EIA),
   and a nowcast of Alberta's own price (monthly, Government of Alberta, ~2-month lag).
   Needs Chart.js 4 and (optionally) KaTeX. */
(function () {
  "use strict";
  let root, D, lang = "en", charts = {}, tab = "oil";

  const TX = {
    en: {
      tab_oil: "Crude oil", tab_gas: "Natural gas",
      d_kick: "Layer 1 · daily benchmark", m_kick: "Layer 2 · Alberta's own price",
      oil_d_t: "WTI crude: where will the next trading day land?", gas_d_t: "Henry Hub gas: where will the next trading day land?",
      d_sub: "Nobody can reliably call tomorrow's direction — we tested it, and the best guess for the middle is simply the last price. What <i>can</i> be forecast is how wide the range is, because calm and stormy markets come in stretches.",
      last: "Last published price", band: "80% range for {d}", vol: "Volatility now (annualized)", cover: "Back-test: range held the price",
      band_s: "4 in 5 days should land inside", cover_s: "target 80% · {n} trading days since {y}",
      frozen: "Frozen {f} · made {h} trading day(s) after the last published price ({l})",
      live_t: "Frozen live", live_none: "The first frozen ranges are scored when EIA publishes the prices (about 2–3 trading days later).",
      live_n: "{k} of {n} frozen ranges held the price",
      ch_track: "Last 30 trading days: the range made {h} trading days ahead (bar) vs the actual price (dot)",
      ch_hist: "Two years of prices (left) and how jumpy the market was (right, annualized volatility %)",
      in_band: "inside the range", out_band: "outside", price: "price", volp: "volatility %",
      oil_m_t: "WCS: what is Alberta heavy oil selling for?", gas_m_t: "Alberta gas: what is it worth this month?",
      oil_m_sub: "Alberta's oil sands produce heavy crude (Western Canadian Select). It always sells below WTI: it is harder to refine and has to travel far by pipeline. The Government of Alberta publishes WCS monthly, about two months late. We fill the gap with this month's WTI minus a forecast of the discount.",
      gas_m_sub: "Alberta produces far more gas than it can ship out, so local gas usually sells well below the U.S. Henry Hub price. The province publishes its price monthly, about two months late. We fill the gap with this month's Henry Hub (in C$/GJ) times a forecast of Alberta's ratio to it.",
      pub: "Latest official month: {m}", est: "Estimate for {m}", est_s: "80% range {a} – {b}", partial: "month to date ({n} trading days)",
      disc: "Forecast discount (WTI − WCS)", ratio: "Forecast ratio (Alberta ÷ Henry Hub)",
      bt_oil: "Back-test since 2012, two months ahead: our estimate misses by <b>US${a}</b>/bbl on average; copying the last official number misses by <b>US${b}</b>.",
      bt_gas: "Back-test since 2012, two months ahead: our estimate misses by <b>{a}%</b> on average; copying the last official number misses by <b>{b}%</b>.",
      ch_oil_lvl: "WTI and WCS, monthly average (US$/bbl)", ch_oil_diff: "The discount WTI − WCS (US$/bbl) and its long-run level μ",
      ch_gas_lvl: "Alberta gas vs Henry Hub, both in C$/GJ", ch_gas_ratio: "Alberta's price as a share of Henry Hub",
      ch_seas: "Average change from the previous month, by calendar month (Alberta gas, 2005 →)",
      mu: "long-run level μ", disc_l: "discount", ratio_l: "Alberta ÷ Henry Hub",
      wti: "WTI", wcs: "WCS", abgas: "Alberta gas", hh: "Henry Hub (C$/GJ)", est_l: "estimate",
      ev_2018: "2018: pipelines full, discount > $40", ev_tmx: "May 2024: Trans Mountain expansion opens", ev_lng: "mid-2025: LNG Canada starts",
      mr_t: "Why the discount comes back", mr_p: "Fitted on the last 10 years: when the discount is above its usual level, about <b>{k}%</b> of the gap closes each month (half-life <b>{h} months</b>). That is the whole forecast: today's gap, shrinking toward μ = <b>US${m}</b>.",
      mr_gas: "Alberta's ratio to Henry Hub has averaged <b>{m}</b> over the last 10 years and pulls back with a half-life of <b>{h} months</b>. It is now <b>{l}</b>: Alberta gas is selling for about a third of the U.S. price.",
      math_t: "∑ The math, proved", more: "Show the derivation", less: "Hide the derivation",
      src: "Data: {d}; {m}. Updated every night.",
      mon: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
      unit_oil: "US$/bbl", unit_hh: "US$/MMBtu", unit_gj: "C$/GJ",
    },
    zh: {
      tab_oil: "原油", tab_gas: "天然气",
      d_kick: "第一层 · 每日基准价", m_kick: "第二层 · 阿尔伯塔本地价格",
      oil_d_t: "WTI 原油：下一个交易日会落在哪里？", gas_d_t: "Henry Hub 天然气：下一个交易日会落在哪里？",
      d_sub: "明天是涨是跌，没有人能稳定猜对——我们回测过，中间值的最好猜法就是最新价格本身。能预测的是<i>区间有多宽</i>：市场平静和剧烈波动都是一阵一阵来的。",
      last: "最新公布价格", band: "{d} 的 80% 区间", vol: "当前波动率（年化）", cover: "回测：价格落在区间内的比例",
      band_s: "大约每 5 天有 4 天应落在区间内", cover_s: "目标 80% · {y} 年以来 {n} 个交易日",
      frozen: "冻结于 {f} · 距最新公布价格（{l}）{h} 个交易日",
      live_t: "实盘冻结记录", live_none: "第一批冻结的区间要等 EIA 公布价格后（约 2–3 个交易日）才能打分。",
      live_n: "{n} 个冻结区间里有 {k} 个命中",
      ch_track: "最近 30 个交易日：提前 {h} 个交易日给出的区间（竖条）和实际价格（圆点）",
      ch_hist: "最近两年的价格（左轴）和市场有多剧烈（右轴，年化波动率 %）",
      in_band: "落在区间内", out_band: "落在区间外", price: "价格", volp: "波动率 %",
      oil_m_t: "WCS：阿尔伯塔重油现在卖多少钱？", gas_m_t: "阿尔伯塔天然气：这个月值多少？",
      oil_m_sub: "阿尔伯塔油砂产的是重油（西加拿大精选，WCS）。它总比 WTI 便宜：更难炼，还要靠管道运很远。省政府按月公布 WCS 价格，大约晚两个月。中间这段空白，我们用当月 WTI 减去预测的价差来补上。",
      gas_m_sub: "阿尔伯塔产的天然气远多于能运出去的量，所以本地气价通常远低于美国 Henry Hub。省政府按月公布本地气价，大约晚两个月。我们用当月 Henry Hub（换算成加元/GJ）乘以预测的比例来补上。",
      pub: "最新官方数据：{m}", est: "{m} 估算", est_s: "80% 区间 {a} – {b}", partial: "本月至今（{n} 个交易日）",
      disc: "预测价差（WTI − WCS）", ratio: "预测比例（阿尔伯塔 ÷ Henry Hub）",
      bt_oil: "2012 年以来回测，提前两个月：我们的估算平均偏差 <b>{a} 美元</b>/桶；照抄最新官方数字平均偏差 <b>{b} 美元</b>。",
      bt_gas: "2012 年以来回测，提前两个月：我们的估算平均偏差 <b>{a}%</b>；照抄最新官方数字平均偏差 <b>{b}%</b>。",
      ch_oil_lvl: "WTI 和 WCS 月均价（美元/桶）", ch_oil_diff: "价差 WTI − WCS（美元/桶）和它的长期水平 μ",
      ch_gas_lvl: "阿尔伯塔气价与 Henry Hub，都换算成加元/GJ", ch_gas_ratio: "阿尔伯塔气价占 Henry Hub 的比例",
      ch_seas: "各月相对上个月的平均变化（阿尔伯塔气价，2005 年起）",
      mu: "长期水平 μ", disc_l: "价差", ratio_l: "阿尔伯塔 ÷ Henry Hub",
      wti: "WTI", wcs: "WCS", abgas: "阿尔伯塔气价", hh: "Henry Hub（加元/GJ）", est_l: "估算",
      ev_2018: "2018：管道满载，价差超 40 美元", ev_tmx: "2024 年 5 月：跨山管道扩建投产", ev_lng: "2025 年中：LNG Canada 投产",
      mr_t: "为什么价差会回来", mr_p: "用最近 10 年拟合：价差高于平常水平时，每个月大约收回差距的 <b>{k}%</b>（半衰期 <b>{h} 个月</b>）。预测就是这么简单：今天的差距，朝 μ = <b>{m} 美元</b> 慢慢缩。",
      mr_gas: "最近 10 年，阿尔伯塔气价平均是 Henry Hub 的 <b>{m}</b>，偏离后以 <b>{h} 个月</b>的半衰期往回拉。现在是 <b>{l}</b>：阿尔伯塔的气只卖到美国价格的三分之一左右。",
      math_t: "∑ 数学证明", more: "展开推导", less: "收起推导",
      src: "数据：{d}；{m}。每天晚上更新。",
      mon: ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"],
      unit_oil: "美元/桶", unit_hh: "美元/MMBtu", unit_gj: "加元/GJ",
    },
  };

  // ------------------------------------------------------------------ the math (TeX in $$…$$ / \(…\))
  const R = String.raw;
  const MATH = {
    daily: {
      en: R`<h5>1 · Why the middle of the range is today's price</h5>
<p>Let \(P_t\) be the price and \(r_t=\ln P_t-\ln P_{t-1}\) the daily log return. If tomorrow's return could be predicted from today's, traders would buy or sell until it could not. In the data the correlation between consecutive returns is about \(-0.09\) (WTI) — and a model that uses it forecasts worse than ignoring it. So we treat the log price as a random walk:</p>
$$\ln P_{t+h}=\ln P_t+\sum_{k=1}^{h} r_{t+k},\qquad \mathbb E[r_{t+k}]\approx 0$$
<h5>2 · The width: volatility that remembers</h5>
<p>Returns are not equally wild every day. The EWMA (RiskMetrics) estimate updates the variance with each new return:</p>
$$\sigma_t^2=\lambda\,\sigma_{t-1}^2+(1-\lambda)\,r_t^2,\qquad \lambda=0.94$$
<p>Unrolling it, \(\sigma_t^2=(1-\lambda)\sum_{k\ge0}\lambda^k r_{t-k}^2\): a weighted average of past squared returns whose weights halve every \(\ln 0.5/\ln 0.94\approx 11\) trading days.</p>
<h5>3 · From volatility to an 80% range</h5>
<p>Independent returns add their variances, so \(h\) days ahead the standard deviation grows like \(\sqrt h\). With \(z_{0.9}=1.2816\):</p>
$$\big[\,P_t\,e^{-z_{0.9}\sigma_t\sqrt h},\;P_t\,e^{+z_{0.9}\sigma_t\sqrt h}\,\big]$$
<p>The range is lopsided in dollars (longer on the upside) because it is symmetric in logs.</p>
<h5>4 · Is the range honest?</h5>
<p>A range is calibrated if the price lands inside it as often as promised. Since 2012 the WTI range held the price on 81% of days (target 80%). A fixed, long-run volatility held it 87% of the time — too often, because it is too wide in calm stretches and too narrow in storms.</p>`,
      zh: R`<h5>1 · 为什么区间的中间就是今天的价格</h5>
<p>设 \(P_t\) 为价格，\(r_t=\ln P_t-\ln P_{t-1}\) 为日对数收益。如果明天的收益能用今天的预测出来，交易员会一直买卖，直到预测不出来为止。数据里相邻两天收益的相关系数只有约 \(-0.09\)（WTI），而且用上它的模型反而预测得更差。所以把对数价格当作随机游走：</p>
$$\ln P_{t+h}=\ln P_t+\sum_{k=1}^{h} r_{t+k},\qquad \mathbb E[r_{t+k}]\approx 0$$
<h5>2 · 宽度：会"记仇"的波动率</h5>
<p>收益不是每天都一样剧烈。EWMA（RiskMetrics）每来一个新收益就更新一次方差：</p>
$$\sigma_t^2=\lambda\,\sigma_{t-1}^2+(1-\lambda)\,r_t^2,\qquad \lambda=0.94$$
<p>展开得 \(\sigma_t^2=(1-\lambda)\sum_{k\ge0}\lambda^k r_{t-k}^2\)：过去收益平方的加权平均，权重每 \(\ln 0.5/\ln 0.94\approx 11\) 个交易日减半。</p>
<h5>3 · 从波动率到 80% 区间</h5>
<p>独立的收益方差相加，所以 \(h\) 天后的标准差按 \(\sqrt h\) 增长。取 \(z_{0.9}=1.2816\)：</p>
$$\big[\,P_t\,e^{-z_{0.9}\sigma_t\sqrt h},\;P_t\,e^{+z_{0.9}\sigma_t\sqrt h}\,\big]$$
<p>区间在对数上对称，换成美元就是上面长、下面短。</p>
<h5>4 · 区间诚实吗？</h5>
<p>如果价格落进区间的频率和承诺的一样，区间就是"校准"的。2012 年以来，WTI 区间命中了 81% 的交易日（目标 80%）。用固定的长期波动率，命中 87%——太多了，因为平静时太宽、剧烈时又太窄。</p>`,
    },
    monthly: {
      en: R`<h5>1 · The discount as a mean-reverting process</h5>
<p>Let \(D_t=\text{WTI}_t-\text{WCS}_t\). Pipelines, refinery outages and seasonal blending push it around, but it keeps returning to a typical level \(\mu\). The simplest model with that property is the AR(1) — the discrete-time Ornstein–Uhlenbeck process:</p>
$$D_{t+1}-\mu=\varphi\,(D_t-\mu)+\varepsilon_{t+1},\qquad 0\le\varphi<1$$
<p>\(\mu\) and \(\varphi\) are fitted by least squares on the last 120 months: \(\hat\varphi=\dfrac{\sum (D_t-\bar D)(D_{t+1}-\bar D)}{\sum (D_t-\bar D)^2}\).</p>
<h5>2 · Forecasting \(L\) months ahead</h5>
<p>Apply the recursion \(L\) times; the noise has mean zero, so</p>
$$\mathbb E[D_{t+L}\mid D_t]=\mu+\varphi^{L}(D_t-\mu)$$
<p>The gap shrinks geometrically. The half-life is the \(L\) with \(\varphi^L=\tfrac12\): \(L_{1/2}=\ln\tfrac12/\ln\varphi\).</p>
<h5>3 · The nowcast</h5>
<p>Official data stop \(L\) months back, but this month's WTI is known from the daily layer:</p>
$$\widehat{\text{WCS}}_{t}=\overline{\text{WTI}}_{t}-\big[\mu+\varphi^{L}(D_{t-L}-\mu)\big]$$
<p>For gas the same idea works in logs: with \(b_t=\ln(\text{AB}_t/\text{HH}_t)\) (Henry Hub converted to C$/GJ with \(1\ \text{MMBtu}=1.055\ \text{GJ}\) and the Bank of Canada rate),</p>
$$\widehat{\text{AB}}_t=\text{HH}_t\cdot\exp\!\big(\mu_b+\varphi_b^{L}(b_{t-L}-\mu_b)\big)$$
<h5>4 · The range</h5>
<p>The 80% range is not from a formula: it is the 10th–90th percentile of the errors this exact procedure made in every month since 2012, each time using only data available then.</p>`,
      zh: R`<h5>1 · 把价差看成一个"均值回归"过程</h5>
<p>设 \(D_t=\text{WTI}_t-\text{WCS}_t\)。管道、炼厂检修、季节性调和会推着它跑，但它总会回到一个常见水平 \(\mu\)。有这个性质的最简单模型是 AR(1)，也就是离散时间的 Ornstein–Uhlenbeck 过程：</p>
$$D_{t+1}-\mu=\varphi\,(D_t-\mu)+\varepsilon_{t+1},\qquad 0\le\varphi<1$$
<p>\(\mu\) 和 \(\varphi\) 用最近 120 个月的最小二乘拟合：\(\hat\varphi=\dfrac{\sum (D_t-\bar D)(D_{t+1}-\bar D)}{\sum (D_t-\bar D)^2}\)。</p>
<h5>2 · 往前预测 \(L\) 个月</h5>
<p>把递推式用 \(L\) 次，噪声均值为零，所以</p>
$$\mathbb E[D_{t+L}\mid D_t]=\mu+\varphi^{L}(D_t-\mu)$$
<p>差距按几何级数缩小。半衰期就是让 \(\varphi^L=\tfrac12\) 的 \(L\)：\(L_{1/2}=\ln\tfrac12/\ln\varphi\)。</p>
<h5>3 · 现时估算（nowcast）</h5>
<p>官方数据停在 \(L\) 个月前，但本月的 WTI 从第一层已经知道了：</p>
$$\widehat{\text{WCS}}_{t}=\overline{\text{WTI}}_{t}-\big[\mu+\varphi^{L}(D_{t-L}-\mu)\big]$$
<p>天然气在对数上做同样的事：设 \(b_t=\ln(\text{AB}_t/\text{HH}_t)\)（Henry Hub 用 \(1\ \text{MMBtu}=1.055\ \text{GJ}\) 和加拿大央行汇率换成加元/GJ），</p>
$$\widehat{\text{AB}}_t=\text{HH}_t\cdot\exp\!\big(\mu_b+\varphi_b^{L}(b_{t-L}-\mu_b)\big)$$
<h5>4 · 区间</h5>
<p>80% 区间不是从公式来的：它是这套方法 2012 年以来每个月实际犯过的误差的第 10 到第 90 百分位，每次都只用当时能拿到的数据。</p>`,
    },
  };

  const t = (k, v) => { let s = TX[lang][k]; if (v) Object.entries(v).forEach(([a, b]) => (s = s.split("{" + a + "}").join(b))); return s; };
  const css = (v, fb) => getComputedStyle(document.documentElement).getPropertyValue(v).trim() || fb;
  const fmt = (x, d = 2) => (x == null ? "–" : Number(x).toLocaleString(lang === "zh" ? "zh-CN" : "en-CA", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const mlabel = (m) => { const [y, mo] = m.split("-"); return lang === "zh" ? `${y} 年 ${+mo} 月` : `${TX.en.mon[+mo - 1]} ${y}`; };
  const dlabel = (d) => new Date(d + "T12:00:00").toLocaleDateString(lang === "zh" ? "zh-CN" : "en-CA", { weekday: "short", month: "short", day: "numeric" });
  function tex(html) {
    if (!window.katex) return html;
    return html.replace(/\$\$([\s\S]+?)\$\$/g, (_, s) => katex.renderToString(s, { displayMode: true, throwOnError: false }))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, s) => katex.renderToString(s, { throwOnError: false }));
  }
  function base() {
    const tx = css("--text-2", "#9aa4b2"), gr = css("--grid", "rgba(127,127,127,.15)");
    return { responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: tx, boxWidth: 12 } }, tooltip: { mode: "index", intersect: false } },
      scales: { x: { ticks: { color: tx, maxRotation: 0, autoSkip: true, maxTicksLimit: window.innerWidth < 640 ? 4 : 8 }, grid: { display: false } },
                y: { ticks: { color: tx }, grid: { color: gr } } } };
  }
  // vertical event markers: [{x: label, text}]
  const eventLines = (events) => ({ id: "ev", afterDatasetsDraw(c) {
    const { ctx, chartArea: a, scales: { x } } = c;
    ctx.save(); ctx.font = "11px system-ui, sans-serif"; ctx.fillStyle = css("--text-2", "#888"); ctx.strokeStyle = css("--text-2", "#888");
    events.forEach((e, i) => { const px = x.getPixelForValue(e.x); if (!(px >= a.left && px <= a.right)) return;
      ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(px, a.top); ctx.lineTo(px, a.bottom); ctx.stroke(); ctx.setLineDash([]);
      const w = ctx.measureText(e.text).width, tx = px + 4 + w > a.right ? px - 4 - w : px + 4;
      ctx.fillText(e.text, tx, a.top + 12 + 14 * (i % 3)); });
    ctx.restore(); } });
  function canvas(h) { const w = el("div", "og-cv"); w.style.height = h + "px"; const c = el("canvas"); w.appendChild(c); return [w, c]; }
  function mathBox(key) {
    const box = el("div", "og-math");
    const btn = el("button", "og-math-btn", `<span>${t("math_t")}</span><small>${t("more")}</small>`);
    btn.setAttribute("aria-expanded", "false");
    const body = el("div", "og-math-body", tex(MATH[key][lang]));
    btn.addEventListener("click", () => { const on = !box.classList.contains("open"); box.classList.toggle("open", on);
      btn.setAttribute("aria-expanded", on); btn.querySelector("small").textContent = on ? t("less") : t("more"); });
    box.appendChild(btn); box.appendChild(body); return box;
  }

  // ------------------------------------------------------------------ layer 1: daily
  function daily(c) {
    const X = D.daily[c], N = X.next, B = X.backtest, unit = c === "wti" ? t("unit_oil") : t("unit_hh"), dp = c === "wti" ? 2 : 2;
    const card = el("div", "og-card og-top");
    card.innerHTML = `<div class="og-kick">${t("d_kick")}</div><h3>${t(c === "wti" ? "oil_d_t" : "gas_d_t")}</h3>
      <p class="og-sub">${t("d_sub")}</p>
      <div class="og-tiles">
        <div class="og-tile"><span>${t("last")}</span><b>${fmt(X.last, dp)}</b><small>${unit} · ${dlabel(X.last_date)}</small></div>
        <div class="og-tile hl"><span>${t("band", { d: dlabel(N.target) })}</span><b>${fmt(N.p10, dp)} – ${fmt(N.p90, dp)}</b><small>${t("band_s")}</small></div>
        <div class="og-tile"><span>${t("vol")}</span><b>${fmt(X.ann_vol, 0)}%</b><small>σ = ${fmt(X.sigma_daily * 100, 2)}% / ${lang === "zh" ? "天" : "day"}</small></div>
        <div class="og-tile"><span>${t("cover")}</span><b>${fmt(B.cover, 1)}%</b><small>${t("cover_s", { n: fmt(B.n, 0), y: B.since })}</small></div>
      </div>
      <p class="og-run">${t("frozen", { f: N.frozen_at, h: N.h, l: dlabel(X.last_date) })}</p>`;
    const [w1, c1] = canvas(260); card.appendChild(el("h4", "og-h", t("ch_track", { h: B.h }))); card.appendChild(w1);
    const L = X.live, live = el("p", "og-live", `<b>${t("live_t")}:</b> ` + (L.n ? t("live_n", { k: L.hits, n: L.n }) : t("live_none")));
    card.appendChild(live);
    const [w2, c2] = canvas(240); card.appendChild(el("h4", "og-h", t("ch_hist"))); card.appendChild(w2);
    root.appendChild(card);
    const tr = X.track, good = css("--good", "#17905a"), bad = css("--bad", "#d6452f"), acc = css("--accent", "#0f97a6");
    const o1 = base(); o1.plugins.legend.display = false;
    const lo = Math.min(...tr.map((r) => Math.min(r.p10, r.actual))), hi = Math.max(...tr.map((r) => Math.max(r.p90, r.actual))), pad = (hi - lo) * 0.08;
    const st = hi - lo > 5 ? 1 : 0.1; o1.scales.y.min = Math.floor((lo - pad) / st) * st; o1.scales.y.max = Math.ceil((hi + pad) / st) * st; o1.scales.y.beginAtZero = false;
    charts[c + "tr"] = new Chart(c1, { data: { labels: tr.map((r) => r.date.slice(5)), datasets: [
      { type: "bar", label: "80%", data: tr.map((r) => [r.p10, r.p90]), backgroundColor: "rgba(15,151,166,.22)", borderColor: acc, borderWidth: 1, borderRadius: 4, barPercentage: 0.7 },
      { type: "line", label: t("price"), data: tr.map((r) => r.actual), showLine: false, pointRadius: 4,
        pointBackgroundColor: tr.map((r) => (r.hit ? good : bad)), pointBorderColor: tr.map((r) => (r.hit ? good : bad)) },
    ] }, options: o1 });
    const H = X.history, o2 = base();
    o2.scales.y2 = { position: "right", grid: { display: false }, ticks: { color: css("--text-2", "#999") } };
    charts[c + "h"] = new Chart(c2, { type: "line", data: { labels: H.dates, datasets: [
      { label: `${t("price")} (${unit})`, data: H.values, borderColor: css("--price", "#15213a"), borderWidth: 1.5, pointRadius: 0, tension: 0.1 },
      { label: t("volp"), data: H.sigma, yAxisID: "y2", borderColor: css("--amber", "#e39b0b"), borderWidth: 1.2, pointRadius: 0, tension: 0.2 },
    ] }, options: o2 });
    card.appendChild(mathBox("daily"));
  }

  // ------------------------------------------------------------------ layer 2: monthly Alberta
  function monthly(c) {
    const M = D.monthly, H = M.history, BT = M.backtest, oil = c === "oil", now = M.nowcast;
    const card = el("div", "og-card og-ab");
    const unit = oil ? t("unit_oil") : t("unit_gj"), dp = oil ? 2 : 2;
    const tiles = now.map((r) => {
      const v = oil ? r.wcs : r.gas, lo = oil ? r.wcs_lo : r.gas_lo, hi = oil ? r.wcs_hi : r.gas_hi;
      return `<div class="og-tile hl"><span>${t("est", { m: mlabel(r.month) })}</span><b>${fmt(v, dp)}</b>
        <small>${unit} · ${t("est_s", { a: fmt(lo, dp), b: fmt(hi, dp) })}${r.partial ? " · " + t("partial", { n: r.n_days }) : ""}</small></div>`;
    }).join("");
    const lastI = H.months.indexOf(M.last_published);
    const lastV = oil ? H.wcs[lastI] : H.ab_gas[lastI];
    const r0 = now[now.length - 1];
    const model = oil ? `<div class="og-tile"><span>${t("disc")}</span><b>${fmt(r0.diff_hat, 2)}</b><small>${unit}</small></div>`
      : `<div class="og-tile"><span>${t("ratio")}</span><b>${fmt(r0.basis_hat * 100, 0)}%</b><small>Henry Hub ${fmt(r0.hh_cadgj, 2)} ${t("unit_gj")}</small></div>`;
    card.innerHTML = `<div class="og-kick">${t("m_kick")}</div><h3>${t(oil ? "oil_m_t" : "gas_m_t")}</h3>
      <p class="og-sub">${t(oil ? "oil_m_sub" : "gas_m_sub")}</p>
      <div class="og-tiles">
        <div class="og-tile"><span>${t("pub", { m: mlabel(M.last_published) })}</span><b>${fmt(lastV, dp)}</b><small>${unit}</small></div>
        ${tiles}${model}
      </div>
      <p class="og-bt">${oil ? t("bt_oil", { a: fmt(BT.wcs_mae, 2), b: fmt(BT.wcs_naive_mae, 2) }) : t("bt_gas", { a: fmt(BT.gas_mae_pct, 0), b: fmt(BT.gas_naive_mae_pct, 0) })}</p>`;
    // level chart, from 2015
    const from = H.months.findIndex((m) => m >= "2015-01"), months = H.months.slice(from);
    const sl = (a) => a.slice(from);
    const estMap = {}; now.forEach((r) => (estMap[r.month] = oil ? r.wcs : r.gas));
    const est = months.map((m, i) => (estMap[m] != null ? estMap[m] : (m === M.last_published ? (oil ? H.wcs[from + i] : H.ab_gas[from + i]) : null)));
    const [w1, c1] = canvas(270); card.appendChild(el("h4", "og-h", t(oil ? "ch_oil_lvl" : "ch_gas_lvl"))); card.appendChild(w1);
    const [w2, c2] = canvas(230); card.appendChild(el("h4", "og-h", t(oil ? "ch_oil_diff" : "ch_gas_ratio"))); card.appendChild(w2);
    const dm = oil ? M.diff_model : M.basis_model;
    const k = Math.round((1 - dm.phi) * 100);
    card.appendChild(el("div", "og-note", `<h4>${t("mr_t")}</h4><p>${oil ? t("mr_p", { k, h: fmt(dm.half_life, 1), m: fmt(dm.mu, 1) })
      : t("mr_gas", { m: fmt(dm.mu * 100, 0) + "%", h: fmt(dm.half_life, 1), l: fmt(dm.last * 100, 0) + "%" })}</p>`));
    let c3;
    if (!oil) { const [w3, cc] = canvas(200); c3 = cc; card.appendChild(el("h4", "og-h", t("ch_seas"))); card.appendChild(w3); }
    card.appendChild(mathBox("monthly"));
    card.appendChild(el("p", "og-src", t("src", { d: D.sources.daily, m: D.sources.monthly })));
    root.appendChild(card);
    const amber = css("--amber", "#e39b0b"), teal = css("--teal", "#0f97a6"), ink = css("--price", "#15213a"), neu = css("--neutral", "#a2a7b3");
    const o1 = base();
    const ds = oil ? [
      { label: t("wti"), data: sl(H.wti), borderColor: neu, borderWidth: 1.5, pointRadius: 0, tension: 0.2 },
      { label: t("wcs"), data: sl(H.wcs), borderColor: ink, borderWidth: 2, pointRadius: 0, tension: 0.2 },
    ] : [
      { label: t("hh"), data: sl(H.hh_cadgj), borderColor: neu, borderWidth: 1.5, pointRadius: 0, tension: 0.2 },
      { label: t("abgas"), data: sl(H.ab_gas), borderColor: ink, borderWidth: 2, pointRadius: 0, tension: 0.2 },
    ];
    ds.push({ label: t("est_l"), data: est, borderColor: amber, borderDash: [5, 4], borderWidth: 2, pointRadius: est.map((v, i) => (v != null && estMap[months[i]] != null ? 4 : 0)), pointBackgroundColor: amber, spanGaps: false });
    charts[c + "lvl"] = new Chart(c1, { type: "line", data: { labels: months, datasets: ds }, options: o1 });
    const o2 = base(); o2.plugins.legend.display = true;
    const series = oil ? sl(H.diff) : sl(H.basis).map((v) => (v == null ? null : v * 100));
    const mu = oil ? dm.mu : dm.mu * 100;
    const evs = oil ? [{ x: "2018-10", text: t("ev_2018") }, { x: "2024-05", text: t("ev_tmx") }] : [{ x: "2025-07", text: t("ev_lng") }];
    charts[c + "d"] = new Chart(c2, { type: "line", data: { labels: months, datasets: [
      { label: oil ? t("disc_l") : t("ratio_l") + " %", data: series, borderColor: teal, backgroundColor: "rgba(15,151,166,.12)", fill: true, borderWidth: 2, pointRadius: 0, tension: 0.2 },
      { label: t("mu"), data: months.map(() => mu), borderColor: amber, borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 },
    ] }, options: o2, plugins: [eventLines(evs)] });
    if (c3) {
      const o3 = base(); o3.plugins.legend.display = false;
      charts.seas = new Chart(c3, { type: "bar", data: { labels: TX[lang].mon, datasets: [
        { data: M.seasonality.map((s) => s.pct), backgroundColor: M.seasonality.map((s) => (s.pct >= 0 ? amber : teal)), borderRadius: 4 }] },
        options: Object.assign(o3, { scales: Object.assign(o3.scales, { y: Object.assign(o3.scales.y, { ticks: { color: css("--text-2", "#999"), callback: (v) => v + "%" } }) }) }) });
    }
  }

  function render() {
    Object.values(charts).forEach((c) => c.destroy()); charts = {}; root.innerHTML = "";
    const tabs = el("div", "og-tabs");
    [["oil", t("tab_oil")], ["gas", t("tab_gas")]].forEach(([k, s]) => {
      const b = el("button", k === tab ? "on" : "", s); b.type = "button"; b.setAttribute("aria-pressed", k === tab);
      b.addEventListener("click", () => { if (tab !== k) { tab = k; render(); } }); tabs.appendChild(b);
    });
    root.appendChild(tabs);
    if (tab === "oil") { daily("wti"); monthly("oil"); } else { daily("hh"); monthly("gas"); }
  }
  function load(url) { return D ? Promise.resolve(D) : fetch(url || "data/oilgas.json").then((r) => r.json()).then((d) => (D = d)); }

  window.OilGas = {
    init(target, o) {
      root = target; lang = (o && o.lang) || "en"; root.classList.add("og-root");
      if (/(^|#)gas\b/.test(location.hash)) tab = "gas";
      return load(o && o.dataUrl).then(render).catch((e) => { root.textContent = "Could not load oil & gas data (" + e.message + ")"; });
    },
    setLang(l) { lang = l; if (D && root) render(); },
    refreshTheme() { if (D && root) render(); },
  };
})();
