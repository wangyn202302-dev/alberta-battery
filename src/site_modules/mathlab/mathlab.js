/* Math Lab / 数学实验室 — interactive derivations for the Alberta battery study.
 * API:  MathLab.init(el, { lang: 'en'|'zh', dataBase: 'data/' })   MathLab.setLang('en'|'zh')
 * Needs (optional but recommended) globals: katex (0.16.x), Chart (4.x).
 * Everything is computed in the browser; data/mathlab.json holds real Alberta inputs. */
(function () {
  "use strict";
  const TX = String.raw;
  const RM = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  let root = null, body = null, nav = null, lang = "en", data = null, active = 0, dataBase = "data/";
  let live = { charts: [], cleanup: [] };
  const state = {};

  /* ---------------- helpers ---------------- */
  const L = (o) => (o && typeof o === "object" && ("en" in o || "zh" in o) ? (o[lang] ?? o.en) : o);
  function h(tag, attrs, kids) {
    const e = document.createElement(tag);
    if (attrs) for (const k in attrs) {
      const v = attrs[k];
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "html") e.innerHTML = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    if (kids != null) (Array.isArray(kids) ? kids : [kids]).forEach((c) => c != null && e.append(c.nodeType ? c : document.createTextNode(c)));
    return e;
  }
  function tex(el, s) {
    if (window.katex) {
      try { window.katex.render(s, el, { displayMode: true, throwOnError: false, strict: "ignore", trust: false }); return; } catch (e) { /* fall through */ }
    }
    el.textContent = s;
  }
  function inlineTex(s) {
    const sp = h("span", { class: "ml-itex" });
    if (window.katex) { try { window.katex.render(s, sp, { displayMode: false, throwOnError: false, strict: "ignore" }); return sp; } catch (e) {} }
    sp.textContent = s; return sp;
  }
  // number for TeX: thin-space thousands, \infty
  function n(x, d = 2) {
    if (x === Infinity) return "\\infty";
    if (x === -Infinity) return "-\\infty";
    if (!Number.isFinite(x)) return "\\text{--}";
    const s = Math.abs(x).toFixed(d);
    const [a, b] = s.split(".");
    const g = a.replace(/\B(?=(\d{3})+(?!\d))/g, "\\,");
    return (x < 0 && +s !== 0 ? "-" : "") + g + (b ? "." + b : "");
  }
  const np = (x, d = 2) => (x < 0 ? "(" + n(x, d) + ")" : n(x, d)); // parenthesised if negative
  function fmt(x, d = 0) {
    if (!Number.isFinite(x)) return "–";
    return x.toLocaleString(lang === "zh" ? "zh-CN" : "en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const money = (x, d = 0) => (x < 0 ? "−C$" : "C$") + fmt(Math.abs(x), d);
  function mulberry32(a) { return function () { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  function gauss(rng) { let u = 0; while (u === 0) u = rng(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rng()); }
  function quantile(sorted, q) { if (!sorted.length) return NaN; const p = (sorted.length - 1) * q, i = Math.floor(p), f = p - i; return sorted[i] + (sorted[Math.min(i + 1, sorted.length - 1)] - sorted[i]) * f; }
  const mean = (a) => a.reduce((s, v) => s + v, 0) / (a.length || 1);
  const sd = (a) => { const m = mean(a); return Math.sqrt(a.reduce((s, v) => s + (v - m) * (v - m), 0) / Math.max(1, a.length - 1)); };
  function invNorm(p) { // Acklam
    const a = [-3.969683028665376e1, 2.209460984245205e2, -2.759285104469687e2, 1.38357751867269e2, -3.066479806614716e1, 2.506628277459239];
    const b = [-5.447609879822406e1, 1.615858368580409e2, -1.556989798598866e2, 6.680131188771972e1, -1.328068155288572e1];
    const c = [-7.784894002430293e-3, -3.223964580411365e-1, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
    const d = [7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416];
    const pl = 0.02425; let q, r;
    if (p < pl) { q = Math.sqrt(-2 * Math.log(p)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    if (p > 1 - pl) { q = Math.sqrt(-2 * Math.log(1 - p)); return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    q = p - 0.5; r = q * q; return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  }
  function hist(vals, nb, lo, hi) {
    if (lo == null) { lo = Math.min(...vals); hi = Math.max(...vals); }
    if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
    const w = (hi - lo) / nb, c = new Array(nb).fill(0);
    for (const v of vals) { let i = Math.floor((v - lo) / w); if (i < 0) i = 0; if (i >= nb) i = nb - 1; c[i]++; }
    return { lo, w, counts: c, centers: c.map((_, i) => lo + (i + 0.5) * w) };
  }
  function debounce(fn, ms) { let t; return () => { clearTimeout(t); t = setTimeout(fn, ms); }; }
  function rafThrottle(fn) { let q = false; return () => { if (q) return; q = true; requestAnimationFrame(() => { q = false; fn(); }); }; }

  /* ---------------- colours & charts ---------------- */
  let _cv;
  function rgba(col, a) {
    if (!_cv) _cv = document.createElement("canvas").getContext("2d");
    _cv.fillStyle = "#000"; _cv.fillStyle = col || "#888";
    const s = _cv.fillStyle;
    if (s[0] === "#") { const r = parseInt(s.slice(1, 3), 16), g = parseInt(s.slice(3, 5), 16), b = parseInt(s.slice(5, 7), 16); return `rgba(${r},${g},${b},${a})`; }
    const m = s.match(/[\d.]+/g); return m ? `rgba(${m[0]},${m[1]},${m[2]},${a})` : s;
  }
  function C() {
    const cs = getComputedStyle(root), g = (k) => cs.getPropertyValue(k).trim();
    return { text: g("--ml-text"), text2: g("--ml-text-2"), border: g("--ml-border"), accent: g("--ml-accent"), buy: g("--ml-buy"), sell: g("--ml-sell"),
      good: g("--ml-good"), bad: g("--ml-bad"), surface: g("--ml-surface"), bg: g("--ml-bg") };
  }
  function merge(a, b) { for (const k in b) { if (b[k] && typeof b[k] === "object" && !Array.isArray(b[k]) && a[k] && typeof a[k] === "object") merge(a[k], b[k]); else a[k] = b[k]; } return a; }
  function chart(parent, type, cfgData, opts, height) {
    const box = h("div", { class: "ml-chart", style: `height:${height || 240}px` });
    const cv = h("canvas", { role: "img", "aria-label": opts && opts._label ? opts._label : "chart" });
    box.append(cv); parent.append(box);
    if (!window.Chart) { box.append(h("p", { class: "ml-note", text: "Chart.js not loaded" })); return null; }
    const c = C();
    const base = {
      responsive: true, maintainAspectRatio: false, animation: false, resizeDelay: 0,
      interaction: { mode: "nearest", intersect: false },
      plugins: { legend: { labels: { color: c.text2, boxWidth: 12, font: { size: 11 } } },
        tooltip: { backgroundColor: c.surface, titleColor: c.text, bodyColor: c.text, borderColor: c.border, borderWidth: 1 } },
      scales: { x: { ticks: { color: c.text2, maxRotation: 0, autoSkip: true, font: { size: 10 } }, grid: { color: rgba(c.border, 0.45) }, title: { color: c.text2, font: { size: 11 } } },
        y: { ticks: { color: c.text2, font: { size: 10 } }, grid: { color: rgba(c.border, 0.45) }, title: { color: c.text2, font: { size: 11 } } } },
    };
    if (opts) { delete opts._label; merge(base, opts); }
    const ch = new window.Chart(cv, { type, data: cfgData, options: base });
    live.charts.push(ch);
    return ch;
  }
  function setupCanvas(cv, cssH) {
    const dpr = window.devicePixelRatio || 1, w = cv.parentElement.clientWidth || 320;
    cv.style.width = w + "px"; cv.style.height = cssH + "px";
    cv.width = Math.round(w * dpr); cv.height = Math.round(cssH * dpr);
    const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h: cssH };
  }
  function onResize(el, fn) {
    if (typeof ResizeObserver === "undefined") return;
    let lw = el.clientWidth;
    const ro = new ResizeObserver(() => { if (Math.abs(el.clientWidth - lw) > 2) { lw = el.clientWidth; fn(); } });
    ro.observe(el); live.cleanup.push(() => ro.disconnect());
  }

  /* ---------------- UI building blocks ---------------- */
  function slider(parent, s, key, o, cb) {
    const out = h("output");
    const inp = h("input", { type: "range", min: o.min, max: o.max, step: o.step, value: s[key], "aria-label": L(o.label) });
    const paint = () => { const p = ((+inp.value - o.min) / (o.max - o.min)) * 100; inp.style.setProperty("--p", p + "%"); out.innerHTML = ""; out.append(o.fmt ? o.fmt(+inp.value) : inp.value); };
    inp.addEventListener("input", () => { s[key] = +inp.value; paint(); cb && cb(); });
    paint();
    const f = h("div", { class: "ml-field" }, [h("label", null, [h("span", { class: "ml-flab" }, [o.sym ? inlineTex(o.sym) : null, " ", L(o.label)]), out]), inp,
      o.hint ? h("span", { class: "ml-hint", text: L(o.hint) }) : null]);
    parent.append(f);
    inp._paint = paint;
    return inp;
  }
  function select(parent, s, key, options, label, cb) {
    const sel = h("select", { "aria-label": L(label) }, options.map((o) => h("option", { value: o.value, text: L(o.label) })));
    sel.value = String(s[key]);
    sel.addEventListener("change", () => { s[key] = isNaN(+sel.value) ? sel.value : +sel.value; cb && cb(); });
    parent.append(h("div", { class: "ml-field" }, [h("label", null, [h("span", { class: "ml-flab", text: L(label) })]), sel]));
    return sel;
  }
  const btn = (label, onclick, cls) => h("button", { type: "button", class: "ml-btn " + (cls || ""), onclick }, L(label));
  function step(parent, num, title) {
    const t = h("div", { class: "ml-tex" }), note = h("div", { class: "ml-snote" });
    parent.append(h("div", { class: "ml-step" }, [h("div", { class: "ml-stephead" }, [h("span", { class: "ml-stepn", text: num }), h("span", { text: L(title) })]), t, note]));
    return { t, note };
  }
  function stat(parent, label, cls) { const v = h("b"); parent.append(h("div", { class: "ml-stat " + (cls || "") }, [h("span", { text: L(label) }), v])); return v; }
  function shell(panel, w) {
    const head = h("header", { class: "ml-whead" }, [h("h3", { class: "ml-wtitle", text: L(w.title) }), h("p", { class: "ml-lead", text: L(w.lead) })]);
    const controls = h("div", { class: "ml-card ml-controls" }, [h("h4", { class: "ml-ch", text: L(T.controls) })]);
    const math = h("div", { class: "ml-card ml-math" }, [h("h4", { class: "ml-ch", text: L(T.derivation) })]);
    const vis = h("div", { class: "ml-card ml-vis" });
    const explain = h("div", { class: "ml-card ml-explain" }, [h("h4", { class: "ml-ch", text: L(T.plain) })]);
    const wrap = h("div", { class: "ml-grid" }, [h("div", { class: "ml-col" }, [controls, math]), h("div", { class: "ml-col" }, [vis, explain])]);
    panel.append(head, wrap);
    if (w.explain) L(w.explain).forEach((p) => explain.append(h("p", { html: p })));
    return { controls, math, vis, explain };
  }
  const T = {
    controls: { en: "Parameters", zh: "参数" },
    derivation: { en: "Derivation (numbers update live)", zh: "推导（数字随滑块实时代入）" },
    plain: { en: "In plain words", zh: "说人话" },
    day: { en: "Real Alberta day", zh: "阿尔伯塔真实日期" },
    loading: { en: "Loading data…", zh: "正在加载数据…" },
    fail: { en: "Could not load data/mathlab.json", zh: "数据 data/mathlab.json 加载失败" },
    title: { en: "Math Lab", zh: "数学实验室" },
    sub: { en: "Every model on this site, opened up: the formula, the derivation with your numbers plugged in, and a picture you can poke.", zh: "把这个网站用到的每个模型拆开看：公式、代入你自己数字的推导过程，再配一张能随手拨弄的图。" },
    reseed: { en: "New random draw", zh: "重新抽样" },
  };
  function dayOptions() {
    return data.days.map((d, i) => ({ value: i, label: { en: `${d.date} · spread $${Math.round(d.spread)}`, zh: `${d.date} · 日内价差 $${Math.round(d.spread)}` } }));
  }
  const defaultDay = () => Math.max(0, data.days.findIndex((d) => d.date === "2025-12-21"));

  /* ---------------- DP solver (shared) ---------------- */
  function dpSolve(pr, b) {
    const g = b.grid, nn = Math.round(b.E / g), N1 = nn + 1, i0 = Math.round(b.s0 / g), Tn = pr.length;
    const up = Math.floor((b.P * b.eta_c) / g + 1e-9), dn = Math.floor(b.P / b.eta_d / g + 1e-9);
    const V = new Float64Array((Tn + 1) * N1).fill(-Infinity);
    const pol = new Int32Array(Tn * N1).fill(-1);
    V[Tn * N1 + i0] = 0;
    for (let t = Tn - 1; t >= 0; t--) {
      const p = pr[t], cb = -p * g / b.eta_c, db = (p - b.w) * g * b.eta_d, base = (t + 1) * N1;
      for (let i = 0; i < N1; i++) {
        let best = -Infinity, bj = -1;
        const lo = Math.max(0, i - dn), hi = Math.min(nn, i + up);
        for (let j = lo; j <= hi; j++) {
          const v = V[base + j]; if (v === -Infinity) continue;
          const k = j - i, r = k > 0 ? cb * k : -db * k, tot = r + v;
          if (tot > best) { best = tot; bj = j; }
        }
        V[t * N1 + i] = best; pol[t * N1 + i] = bj;
      }
    }
    const path = [i0 * g], acts = []; let i = i0;
    for (let t = 0; t < Tn; t++) { const j = pol[t * N1 + i]; if (j < 0) break; acts.push((j - i) * g); i = j; path.push(i * g); }
    return { V, pol, nn, N1, Tn, g, i0, up, dn, value: V[i0], path, acts };
  }
  const reward = (p, ds, b) => (ds > 0 ? (-p * ds) / b.eta_c : (p - b.w) * -ds * b.eta_d);
  // fast value-only DP with fixed scratch buffers (used by Monte Carlo)
  function dpValueFactory(b) {
    const g = b.grid, nn = Math.round(b.E / g), N1 = nn + 1, i0 = Math.round(b.s0 / g);
    const up = Math.floor((b.P * b.eta_c) / g + 1e-9), dn = Math.floor(b.P / b.eta_d / g + 1e-9);
    let A = new Float64Array(N1), B = new Float64Array(N1);
    return function (pr, off, len) {
      A.fill(-Infinity); A[i0] = 0;
      for (let t = off + len - 1; t >= off; t--) {
        const p = pr[t], cb = -p * g / b.eta_c, db = (p - b.w) * g * b.eta_d;
        for (let i = 0; i < N1; i++) {
          let best = -Infinity; const lo = Math.max(0, i - dn), hi = Math.min(nn, i + up);
          for (let j = lo; j <= hi; j++) { const v = A[j]; if (v === -Infinity) continue; const k = j - i; const tot = (k > 0 ? cb * k : -db * k) + v; if (tot > best) best = tot; }
          B[i] = best;
        }
        const tmp = A; A = B; B = tmp;
      }
      return A[i0];
    };
  }

  /* ================= WIDGETS ================= */
  const W = [];

  /* ---- 1. LP geometry ---- */
  function lp2(q) {
    const e = q.eta, e2 = e * e;
    const cons = [
      { a: 1, b: 0, r: q.P, id: "Pc" }, { a: 0, b: 1, r: q.P, id: "Pd" }, { a: e, b: 0, r: q.E, id: "E" },
      { a: -e2, b: 1, r: 0, id: "S" }, { a: -1, b: 0, r: 0, id: "c0" }, { a: 0, b: -1, r: 0, id: "d0" }];
    const pts = [];
    for (let i = 0; i < cons.length; i++) for (let j = i + 1; j < cons.length; j++) {
      const A = cons[i], B = cons[j], det = A.a * B.b - B.a * A.b;
      if (Math.abs(det) < 1e-12) continue;
      const x = (A.r * B.b - B.r * A.b) / det, y = (A.a * B.r - B.a * A.r) / det;
      if (cons.every((k) => k.a * x + k.b * y <= k.r + 1e-9) && !pts.some((p) => Math.abs(p.x - x) < 1e-7 && Math.abs(p.y - y) < 1e-7)) pts.push({ x, y });
    }
    const cx = mean(pts.map((p) => p.x)), cy = mean(pts.map((p) => p.y));
    pts.sort((p, r) => Math.atan2(p.y - cy, p.x - cx) - Math.atan2(r.y - cy, r.x - cx));
    let best = 0;
    pts.forEach((p, i) => { p.z = (q.p2 - q.w) * p.y - q.p1 * p.x; if (p.z > pts[best].z + 1e-9) best = i; });
    return { pts, best, z: pts[best].z, opt: pts[best] };
  }
  W.push({
    id: "lp", short: { en: "LP geometry", zh: "线性规划几何" },
    title: { en: "1 · Linear programming in 2-D: why the optimum sits on a corner", zh: "1 · 二维线性规划：为什么最优解总在角上" },
    lead: { en: "A toy battery that may charge c MW in hour 1 and discharge d MW in hour 2. Every constraint is a straight line, so the feasible set is a polygon. Turn the price sliders and watch the objective line rotate until it last touches a vertex.", zh: "一个玩具电池：第 1 小时充电 c MW，第 2 小时放电 d MW。每条约束都是一条直线，所以可行域是个多边形。拖动两个价格，看目标函数的等值线怎么转，最后贴住的总是某个顶点。" },
    explain: {
      en: ["The objective <i>z</i> = (p₂−w)d − p₁c is a plane tilted over the (c, d) floor. Its contour lines are parallel straight lines; pushing the line in the direction of the gradient arrow increases profit. The last point of the polygon the line touches is optimal — and for a polygon that is always a corner (or a whole edge if the line is parallel to it). The simplex method exploits exactly this: hop from vertex to neighbouring vertex while z improves.",
        "The <b>shadow price</b> λ<sub>E</sub> answers: if the battery could store one more MWh, how many dollars more would we earn? When the energy cap is not the binding wall, the answer is 0 — extra space is useless. On the real 24-hour LP the same numbers come out of the solver as dual variables."],
      zh: ["目标函数 <i>z</i> = (p₂−w)d − p₁c 可以想成架在 (c, d) 平面上的一块斜板。它的等高线是一族平行直线，顺着梯度箭头的方向推，利润就越来越大。直线离开多边形之前碰到的最后一点就是最优解——对多边形来说，这一点一定是个顶点（如果直线刚好和某条边平行，那就是整条边）。单纯形法就是利用这一点：只在顶点之间跳，每跳一步 z 都变大，直到跳不动为止。",
        "<b>影子价格</b> λ<sub>E</sub> 回答的是：如果电池能多存 1 MWh，能多赚多少钱？如果能量上限这堵墙根本没碰到，答案就是 0——多出来的空间没用。真实的 24 小时线性规划里，求解器给出的对偶变量就是同样的东西。"],
    },
    init: () => ({ p1: 30, p2: 120, E: 8, eta: 0.92, P: 10, w: 2 }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = rafThrottle(() => update());
      slider(ui.controls, s, "p1", { sym: "p_1", label: { en: "hour-1 price (buy) C$/MWh", zh: "第 1 小时电价（买）C$/MWh" }, min: 0, max: 200, step: 1 }, upd);
      slider(ui.controls, s, "p2", { sym: "p_2", label: { en: "hour-2 price (sell) C$/MWh", zh: "第 2 小时电价（卖）C$/MWh" }, min: 0, max: 200, step: 1 }, upd);
      slider(ui.controls, s, "E", { sym: "E", label: { en: "energy cap MWh", zh: "能量上限 MWh" }, min: 1, max: 14, step: 0.5 }, upd);
      slider(ui.controls, s, "eta", { sym: "\\eta", label: { en: "one-way efficiency", zh: "单程效率" }, min: 0.6, max: 1, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      slider(ui.controls, s, "w", { sym: "w", label: { en: "wear C$/MWh discharged", zh: "损耗成本 C$/MWh（放电）" }, min: 0, max: 40, step: 1 }, upd);
      const svgBox = h("div", { class: "ml-svgbox" }); ui.vis.append(svgBox);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sZ = stat(stats, { en: "optimal profit z*", zh: "最优利润 z*" }), sV = stat(stats, { en: "optimal vertex (c, d)", zh: "最优顶点 (c, d)" }), sL = stat(stats, { en: "shadow price λ_E", zh: "影子价格 λ_E" });
      const s1 = step(ui.math, 1, { en: "Objective", zh: "目标函数" });
      const s2 = step(ui.math, 2, { en: "Constraints (each one is a half-plane)", zh: "约束（每一条都是一个半平面）" });
      const s3 = step(ui.math, 3, { en: "Evaluate z at every vertex", zh: "在每个顶点上算 z" });
      const s4 = step(ui.math, 4, { en: "Dual / shadow price of the energy cap", zh: "能量上限的对偶变量（影子价格）" });
      function update() {
        const r = lp2(s), e = s.eta, e2 = e * e, c = C();
        const eps = 0.01, zp = lp2({ ...s, E: s.E + eps }).z, zm = lp2({ ...s, E: Math.max(1e-4, s.E - eps) }).z;
        const lam = (zp - zm) / (s.E + eps - Math.max(1e-4, s.E - eps));
        const binding = Math.abs(e * r.opt.x - s.E) < 1e-6;
        tex(s1.t, TX`\max_{c,d}\; z=(p_2-w)\,d-p_1\,c=(${n(s.p2, 0)}-${n(s.w, 0)})\,d-${n(s.p1, 0)}\,c`);
        s1.note.textContent = L({ en: "Buy c MWh at p₁, sell d MWh at p₂, pay wear w on what we discharge.", zh: "以 p₁ 买入 c，以 p₂ 卖出 d，放电部分还要付损耗 w。" });
        tex(s2.t, TX`\begin{aligned}0\le c&\le P=${n(s.P, 0)}\\0\le d&\le P=${n(s.P, 0)}\\ \eta c\le E&\;\Rightarrow\; c\le \tfrac{E}{\eta}=${n(s.E / e)}\\ \tfrac{d}{\eta}\le \eta c&\;\Rightarrow\; d\le \eta^2 c=${n(e2, 3)}\,c\end{aligned}`);
        s2.note.textContent = L({ en: "Last line: the energy we take out (d/η) cannot exceed what got in (ηc). The battery starts empty.", zh: "最后一行：取出的能量 d/η 不能超过存进去的 ηc。电池从空的开始。" });
        tex(s3.t, TX`\begin{array}{c|c|c}(c,\,d) & z & \\\hline ` + r.pts.map((p, i) => TX`(${n(p.x)},\,${n(p.y)}) & ${n(p.z)} & ${i === r.best ? "\\leftarrow\\max" : ""}`).join("\\\\") + TX`\end{array}`);
        s3.note.textContent = L({ en: "Only " + r.pts.length + " candidates — checking corners is enough.", zh: "只有 " + r.pts.length + " 个候选点——检查顶点就够了。" });
        const tail = binding ? TX`=(p_2-w)\eta-\frac{p_1}{\eta}=${np(s.p2 - s.w, 0)}\cdot${n(e)}-\frac{${n(s.p1, 0)}}{${n(e)}}=${n((s.p2 - s.w) * e - s.p1 / e)}` : TX`=0\;\;(\text{cap not binding})`;
        tex(s4.t, TX`\lambda_E=\frac{\partial z^*}{\partial E}\approx\frac{z^*(E+\varepsilon)-z^*(E-\varepsilon)}{2\varepsilon}=${n(lam)}\\[2pt]` + tail);
        s4.note.textContent = binding
          ? L({ en: "The energy wall is touching the optimum, so one more MWh of storage is worth λ_E dollars here.", zh: "最优点正好顶在能量上限这堵墙上，所以多 1 MWh 容量就值 λ_E 美元。" })
          : L({ en: "The optimum is held by another constraint (power or prices), so extra storage earns nothing.", zh: "最优点被别的约束（功率或价格）卡住了，多给容量也赚不到更多。" });
        sZ.textContent = money(r.z, 2); sV.textContent = `(${r.opt.x.toFixed(2)}, ${r.opt.y.toFixed(2)})`; sL.textContent = "C$" + lam.toFixed(2) + "/MWh";
        // SVG
        const Wd = 360, Ht = 300, m = { l: 40, r: 14, t: 12, b: 34 }, max = s.P * 1.15;
        const X = (v) => m.l + (v / max) * (Wd - m.l - m.r), Y = (v) => Ht - m.b - (v / max) * (Ht - m.t - m.b);
        const lines = [];
        const seg = (x1, y1, x2, y2, col, dash, lab, lx, ly) => { lines.push(`<line x1="${X(x1)}" y1="${Y(y1)}" x2="${X(x2)}" y2="${Y(y2)}" stroke="${col}" stroke-width="1.3" ${dash ? 'stroke-dasharray="4 3"' : ""}/>`); if (lab) lines.push(`<text x="${X(lx)}" y="${Y(ly)}" fill="${col}" font-size="10">${lab}</text>`); };
        seg(s.P, 0, s.P, max, c.text2, true, "c=P", s.P + 0.1, max * 0.95);
        seg(0, s.P, max, s.P, c.text2, true, "d=P", max * 0.82, s.P + 0.25);
        seg(s.E / e, 0, s.E / e, max, c.sell, true, "ηc=E", Math.min(s.E / e, max) - 1.3, max * 0.88);
        const xe = Math.min(max, max / e2); seg(0, 0, xe, e2 * xe, c.buy, true, "d=η²c", Math.min(xe, max) * 0.55, e2 * Math.min(xe, max) * 0.55 + 0.6);
        // objective iso-lines: (p2-w) y - p1 x = k
        const a = s.p2 - s.w, b = s.p1, iso = [];
        const isoLine = (k, col, wdt, dash) => {
          let P1, P2;
          if (Math.abs(a) < 1e-9) { const x = -k / b; P1 = [x, 0]; P2 = [x, max]; } else { P1 = [0, k / a]; P2 = [max, (k + b * max) / a]; }
          iso.push(`<line x1="${X(P1[0])}" y1="${Y(P1[1])}" x2="${X(P2[0])}" y2="${Y(P2[1])}" stroke="${col}" stroke-width="${wdt}" ${dash ? 'stroke-dasharray="2 4"' : ""}/>`);
        };
        const span = Math.max(1, Math.abs(a) + Math.abs(b)) * max;
        for (let i = -3; i <= 3; i++) if (i) isoLine(r.z + (i * span) / 8, rgba(c.accent, 0.35), 1, true);
        isoLine(r.z, c.accent, 2.2, false);
        const gl = Math.hypot(a, b) || 1, gx = (-b / gl) * max * 0.18, gy = (a / gl) * max * 0.18;
        const poly = r.pts.map((p) => `${X(p.x)},${Y(p.y)}`).join(" ");
        const ticks = [];
        for (let v = 0; v <= max; v += s.P / 5) { ticks.push(`<text x="${X(v)}" y="${Ht - m.b + 14}" text-anchor="middle" fill="${c.text2}" font-size="10">${+v.toFixed(1)}</text><text x="${m.l - 6}" y="${Y(v) + 3}" text-anchor="end" fill="${c.text2}" font-size="10">${+v.toFixed(1)}</text>`); }
        svgBox.innerHTML = `<svg viewBox="0 0 ${Wd} ${Ht}" class="ml-svg" role="img" aria-label="feasible region">
          <defs><clipPath id="mlclip"><rect x="${m.l}" y="${m.t}" width="${Wd - m.l - m.r}" height="${Ht - m.t - m.b}"/></clipPath>
          <marker id="mlarr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${c.accent}"/></marker></defs>
          <line x1="${m.l}" y1="${Y(0)}" x2="${Wd - m.r}" y2="${Y(0)}" stroke="${c.border}"/><line x1="${m.l}" y1="${Y(0)}" x2="${m.l}" y2="${m.t}" stroke="${c.border}"/>
          ${ticks.join("")}
          <text x="${Wd - m.r}" y="${Ht - 4}" text-anchor="end" fill="${c.text}" font-size="11">c (MW) →</text>
          <text x="${m.l + 4}" y="${m.t + 10}" fill="${c.text}" font-size="11">↑ d (MW)</text>
          <g clip-path="url(#mlclip)">
            <polygon points="${poly}" fill="${rgba(c.accent, 0.16)}" stroke="${c.accent}" stroke-width="1.5"/>
            ${lines.join("")}${iso.join("")}
          </g>
          ${r.pts.map((p, i) => `<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="${i === r.best ? 7 : 4}" fill="${i === r.best ? c.good : c.surface}" stroke="${i === r.best ? c.text : c.text2}" stroke-width="1.5"/>`).join("")}
          <line x1="${X(r.opt.x)}" y1="${Y(r.opt.y)}" x2="${X(r.opt.x + gx)}" y2="${Y(r.opt.y + gy)}" stroke="${c.accent}" stroke-width="2" marker-end="url(#mlarr)"/>
          <text x="${X(r.opt.x) + 9}" y="${Y(r.opt.y) - 9}" fill="${c.text}" font-size="11" font-weight="700">z* = ${r.z.toFixed(1)}</text>
        </svg>`;
      }
      update();
    },
  });

  /* ---- 2. Break-even spread ---- */
  W.push({
    id: "spread", short: { en: "Break-even spread", zh: "盈亏平衡价差" },
    title: { en: "2 · Break-even spread: when is a buy-low / sell-high trip worth it?", zh: "2 · 盈亏平衡价差：低买高卖什么时候才划算？" },
    lead: { en: "Losses in the battery mean the sell price must beat the buy price by a margin. The heat-map checks all 276 (buy hour, sell hour) pairs of a real Alberta day.", zh: "电池充放电有损耗，所以卖价必须比买价高出一截才赚钱。下面的热力图把一个真实阿尔伯塔日子里全部 276 对（买入小时，卖出小时）都检查一遍。" },
    explain: {
      en: ["Each MWh bought shrinks to η² MWh by the time it is sold (η on the way in, η on the way out). With η = 0.92 that is ~85 %. So a trip only pays if the sell price is above p_buy/η² + w — not just above p_buy.",
        "Green cells are profitable pairs (darker = more C$/MWh). Notice how few there are on a calm day and how a single evening spike lights up a whole column. Click a row to set p_buy to that hour's price."],
      zh: ["每买进 1 MWh，充进去打个 η 折，放出来再打个 η 折，最后只剩 η² MWh 能卖。η = 0.92 时大约是 85%。所以只是“卖价高于买价”还不够，卖价要高过 p_buy/η² + w 才真正赚钱。",
        "绿色格子是赚钱的组合（颜色越深每 MWh 赚得越多）。你会发现平静的日子里绿格子少得可怜，而傍晚一个价格尖峰就能把整整一列点亮。点击某一行，可以把 p_buy 设成那个小时的电价。"],
    },
    init: () => ({ day: defaultDay(), eta: 0.92, w: 2, pb: null }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = rafThrottle(() => update());
      let pbIn;
      select(ui.controls, s, "day", dayOptions(), T.day, () => { const pr = data.days[s.day].prices; s.pb = Math.round(Math.min(...pr)); pbIn.value = s.pb; pbIn._paint(); update(); });
      if (s.pb == null) s.pb = Math.round(Math.min(...data.days[s.day].prices));
      slider(ui.controls, s, "eta", { sym: "\\eta", label: { en: "one-way efficiency", zh: "单程效率" }, min: 0.6, max: 1, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      slider(ui.controls, s, "w", { sym: "w", label: { en: "wear C$/MWh", zh: "损耗 C$/MWh" }, min: 0, max: 50, step: 1 }, upd);
      pbIn = slider(ui.controls, s, "pb", { sym: "p_{buy}", label: { en: "buy price C$/MWh", zh: "买入价 C$/MWh" }, min: 0, max: 300, step: 1 }, upd);
      const s1 = step(ui.math, 1, { en: "Energy that survives the round trip", zh: "跑完一圈还剩多少能量" });
      const s2 = step(ui.math, 2, { en: "Profit per MWh bought", zh: "每买 1 MWh 的利润" });
      const s3 = step(ui.math, 3, { en: "Break-even condition", zh: "盈亏平衡条件" });
      const s4 = step(ui.math, 4, { en: "Required spread", zh: "需要多大的价差" });
      const hmWrap = h("div", { class: "ml-canvaswrap" }); const cv = h("canvas", { class: "ml-canvas", role: "img", "aria-label": "buy hour by sell hour profit heat-map" });
      const tip = h("div", { class: "ml-tip", hidden: true }); hmWrap.append(cv, tip); ui.vis.append(hmWrap);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sN = stat(stats, { en: "profitable pairs", zh: "赚钱的组合" }), sB = stat(stats, { en: "best pair", zh: "最佳组合" }), sBE = stat(stats, { en: "break-even sell price", zh: "保本卖价" });
      const ch = chart(ui.vis, "line", { labels: [...Array(24).keys()], datasets: [] }, { plugins: { legend: { display: true } }, scales: { x: { title: { display: true, text: L({ en: "hour", zh: "小时" }) } }, y: { title: { display: true, text: "C$/MWh" } } } }, 200);
      let geo = null;
      function pi(pb, ps) { return s.eta * s.eta * (ps - s.w) - pb; }
      function draw() {
        const pr = data.days[s.day].prices, c = C();
        const H = Math.min(440, Math.max(300, hmWrap.clientWidth * 0.82));
        const { ctx, w } = setupCanvas(cv, H);
        const pl = 30, pt = 18, pb = 26, cell = Math.min((w - pl - 6) / 24, (H - pt - pb) / 24);
        geo = { pl, pt, cell };
        ctx.clearRect(0, 0, w, H);
        let mx = 0; for (let i = 0; i < 24; i++) for (let j = i + 1; j < 24; j++) mx = Math.max(mx, pi(pr[i], pr[j]));
        for (let i = 0; i < 24; i++) for (let j = 0; j < 24; j++) {
          const x = pl + j * cell, y = pt + i * cell;
          if (j <= i) { ctx.fillStyle = rgba(c.border, 0.12); }
          else { const v = pi(pr[i], pr[j]); ctx.fillStyle = v > 0 ? rgba(c.good, 0.25 + 0.75 * Math.sqrt(v / (mx || 1))) : rgba(c.border, 0.5); }
          ctx.fillRect(x + 0.5, y + 0.5, cell - 1, cell - 1);
        }
        // row whose price is closest to pb
        let ri = 0; pr.forEach((p, i) => { if (Math.abs(p - s.pb) < Math.abs(pr[ri] - s.pb)) ri = i; });
        ctx.strokeStyle = c.accent; ctx.lineWidth = 2; ctx.strokeRect(pl, pt + ri * cell, cell * 24, cell);
        ctx.fillStyle = c.text2; ctx.font = "10px system-ui, sans-serif"; ctx.textAlign = "center";
        for (let j = 0; j < 24; j += 3) ctx.fillText(j, pl + (j + 0.5) * cell, pt + 24 * cell + 12);
        ctx.textAlign = "right"; for (let i = 0; i < 24; i += 3) ctx.fillText(i, pl - 4, pt + (i + 0.6) * cell);
        ctx.textAlign = "left"; ctx.fillStyle = c.text; ctx.fillText(L({ en: "sell hour →", zh: "卖出小时 →" }), pl, pt - 6);
        ctx.save(); ctx.translate(10, pt + 12 * cell); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center"; ctx.fillText(L({ en: "buy hour", zh: "买入小时" }), 0, 0); ctx.restore();
      }
      function cellAt(ev) { if (!geo) return null; const r = cv.getBoundingClientRect(); const j = Math.floor((ev.clientX - r.left - geo.pl) / geo.cell), i = Math.floor((ev.clientY - r.top - geo.pt) / geo.cell); return i >= 0 && i < 24 && j >= 0 && j < 24 ? { i, j } : null; }
      cv.addEventListener("mousemove", (ev) => {
        const q = cellAt(ev); if (!q || q.j <= q.i) { tip.hidden = true; return; }
        const pr = data.days[s.day].prices, v = pi(pr[q.i], pr[q.j]);
        tip.hidden = false; tip.textContent = `${L({ en: "buy", zh: "买" })} ${q.i}:00 @ C$${pr[q.i].toFixed(1)} → ${L({ en: "sell", zh: "卖" })} ${q.j}:00 @ C$${pr[q.j].toFixed(1)} : ${v >= 0 ? "+" : ""}${v.toFixed(1)} C$/MWh`;
        const r = hmWrap.getBoundingClientRect(); tip.style.left = Math.min(ev.clientX - r.left + 12, r.width - 220) + "px"; tip.style.top = ev.clientY - r.top + 12 + "px";
      });
      cv.addEventListener("mouseleave", () => (tip.hidden = true));
      cv.addEventListener("click", (ev) => { const q = cellAt(ev); if (!q) return; s.pb = Math.round(data.days[s.day].prices[q.i]); pbIn.value = s.pb; pbIn._paint(); update(); });
      onResize(hmWrap, draw);
      function update() {
        const pr = data.days[s.day].prices, e2 = s.eta * s.eta, be = s.pb / e2 + s.w, c = C();
        tex(s1.t, TX`1\ \text{MWh}\xrightarrow{\ \times\eta\ }${n(s.eta)}\xrightarrow{\ \times\eta\ }\eta^2=${n(e2, 4)}\ \text{MWh}`);
        s1.note.textContent = L({ en: `Round-trip efficiency ${(e2 * 100).toFixed(1)} %: ${((1 - e2) * 100).toFixed(1)} % of every MWh is lost as heat.`, zh: `往返效率 ${(e2 * 100).toFixed(1)}%：每 1 MWh 有 ${((1 - e2) * 100).toFixed(1)}% 变成了热量。` });
        tex(s2.t, TX`\begin{aligned}\pi(p_b,p_s)&=\eta^2\,(p_s-w)-p_b\\&=${n(e2, 4)}\,(p_s-${n(s.w, 0)})-${n(s.pb, 0)}\end{aligned}`);
        s2.note.textContent = L({ en: "Wear w is charged per MWh actually delivered.", zh: "损耗 w 按真正卖出去的电量计。" });
        tex(s3.t, TX`\begin{aligned}\pi>0&\iff p_s\,\eta^2>p_b+w\,\eta^2\\&\iff p_s>\frac{p_b}{\eta^2}+w=\frac{${n(s.pb, 0)}}{${n(e2, 4)}}+${n(s.w, 0)}=${n(be)}\end{aligned}`);
        s3.note.textContent = "";
        tex(s4.t, TX`p_s-p_b>p_b\Big(\frac{1}{\eta^2}-1\Big)+w=${n(s.pb * (1 / e2 - 1) + s.w)}\ \$/\text{MWh}`);
        s4.note.textContent = L({ en: "The required spread grows with the buy price — cheap hours are doubly valuable.", zh: "需要的价差随买入价一起变大——所以便宜的时段格外值钱。" });
        let cnt = 0, best = { v: -Infinity }; for (let i = 0; i < 24; i++) for (let j = i + 1; j < 24; j++) { const v = pi(pr[i], pr[j]); if (v > 0) cnt++; if (v > best.v) best = { v, i, j }; }
        sN.textContent = `${cnt} / 276`; sB.textContent = `${best.i}:00 → ${best.j}:00 (+C$${best.v.toFixed(0)})`; sBE.textContent = "C$" + be.toFixed(1);
        draw();
        if (ch) {
          ch.data.datasets = [
            { label: L({ en: "price", zh: "电价" }), data: pr, borderColor: c.accent, backgroundColor: pr.map((p) => (p > be ? c.good : c.accent)), pointRadius: pr.map((p) => (p > be ? 4 : 2)), tension: 0.2 },
            { label: L({ en: "break-even sell price", zh: "保本卖价" }), data: pr.map(() => be), borderColor: c.sell, borderDash: [5, 4], pointRadius: 0 },
            { label: "p_buy", data: pr.map(() => s.pb), borderColor: c.buy, borderDash: [2, 3], pointRadius: 0 }];
          ch.update("none");
        }
      }
      update();
    },
  });

  /* ---- 3. Dynamic programming ---- */
  W.push({
    id: "dp", short: { en: "Dynamic programming", zh: "动态规划" },
    title: { en: "3 · The exact daily optimum by dynamic programming (Bellman)", zh: "3 · 用动态规划（Bellman 方程）求每天的精确最优" },
    lead: { en: "Chop the state of charge into a grid, then work backwards from midnight: the value of being at charge level s at hour t is the best 'reward now + value later'. The colour map is V_t(s), shaded within each hour (bright = the most valuable charge level at that hour; red = cannot get back to s₂₄ in time); the white line is the optimal path.", zh: "把电量切成网格，从半夜往回倒推：t 时刻电量为 s 的“价值”，等于“现在这一步的收益 + 之后的价值”中最大的那个。色块图就是 V_t(s)，每一列单独着色（越亮表示那个小时里越值钱的电量；红色表示来不及回到 s₂₄），白线是最优路径。" },
    explain: {
      en: ["Bellman's insight: an optimal plan has optimal tails. Whatever you did before hour t, from (t, s) onward you should play the best possible remaining game, worth V_t(s). So we can fill the table one column at a time, from hour 24 back to hour 0, each cell asking only about the next column.",
        "The answer is exact for the grid. A finer grid (0.1 MWh) gets within a few dollars of the linear program, which works with continuous charge levels — the small gap is the price of discretising. Click any cell of the map to see its Bellman equation with real numbers."],
      zh: ["Bellman 的核心想法是：最优策略的“后半段”也必须是最优的。不管 t 点之前你做了什么，从 (t, s) 出发，你都应该把剩下的部分玩到最好，这部分能拿到的就是 V_t(s)。所以表格可以一列一列地填：从第 24 小时倒着填回第 0 小时，每个格子只需要看下一列。",
        "在给定网格上这个答案是精确的。网格越细（比如 0.1 MWh），结果和线性规划（电量可以取连续值）就只差几块钱——这点差距就是“离散化”的代价。点击色块图上任意一格，可以看到那一格的 Bellman 方程代入真实数字之后的样子。"],
    },
    init: () => ({ day: defaultDay(), P: 10, E: 20, eta: 0.92, w: 2, grid: 0.5, sel: null }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = rafThrottle(() => { s.sel = null; update(true); });
      select(ui.controls, s, "day", dayOptions(), T.day, upd);
      slider(ui.controls, s, "P", { sym: "P", label: { en: "power MW", zh: "功率 MW" }, min: 2, max: 20, step: 1 }, upd);
      slider(ui.controls, s, "E", { sym: "E", label: { en: "energy MWh", zh: "能量 MWh" }, min: 4, max: 40, step: 2 }, upd);
      slider(ui.controls, s, "eta", { sym: "\\eta", label: { en: "one-way efficiency", zh: "单程效率" }, min: 0.7, max: 1, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      slider(ui.controls, s, "w", { sym: "w", label: { en: "wear C$/MWh", zh: "损耗 C$/MWh" }, min: 0, max: 40, step: 1 }, upd);
      select(ui.controls, s, "grid", [1, 0.5, 0.25, 0.1].map((g) => ({ value: g, label: { en: `SOC grid ${g} MWh`, zh: `电量网格 ${g} MWh` } })), { en: "discretisation", zh: "离散步长" }, upd);
      const play = btn({ en: "▶ Animate backward induction", zh: "▶ 播放倒推过程" }, () => animate());
      ui.controls.append(h("div", { class: "ml-row" }, [play]));
      const s1 = step(ui.math, 1, { en: "State, action, reward", zh: "状态、动作、收益" });
      const s2 = step(ui.math, 2, { en: "Bellman equation at the selected cell", zh: "选中格子的 Bellman 方程" });
      const s3 = step(ui.math, 3, { en: "Answer and check against the LP", zh: "结果，并和线性规划对比" });
      const hmWrap = h("div", { class: "ml-canvaswrap" }); const cv = h("canvas", { class: "ml-canvas", role: "img", "aria-label": "value function heat-map" });
      hmWrap.append(cv); ui.vis.append(hmWrap);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sDP = stat(stats, { en: "DP optimum V₀(s₀)", zh: "DP 最优值 V₀(s₀)" }), sLP = stat(stats, { en: "LP optimum (continuous)", zh: "LP 最优值（连续）" }), sGap = stat(stats, { en: "gap LP − DP", zh: "差距 LP − DP" });
      const ch = chart(ui.vis, "bar", { labels: [...Array(24).keys()], datasets: [] }, {
        scales: { y: { title: { display: true, text: "C$/MWh" } }, y2: { position: "right", min: 0, grid: { display: false }, ticks: { color: C().text2, font: { size: 10 } }, title: { display: true, text: "SOC MWh", color: C().text2 } } } }, 200);
      let res = null, reveal = 25, anim = 0, geo = null;
      const bat = () => ({ P: s.P, E: s.E, eta_c: s.eta, eta_d: s.eta, w: s.w, grid: s.grid, s0: s.E / 2 });
      function draw() {
        if (!res) return;
        const c = C(), H = Math.min(380, Math.max(260, hmWrap.clientWidth * 0.62));
        const { ctx, w } = setupCanvas(cv, H);
        const pl = 34, pr = 8, pt = 10, pb = 24, cw = (w - pl - pr) / 25, rh = (H - pt - pb) / res.N1;
        geo = { pl, pt, cw, rh };
        ctx.clearRect(0, 0, w, H);
        for (let t = 0; t <= 24; t++) {
          let lo = Infinity, hi = -Infinity; // colour relative within each column: V_t(s) - max_s V_t(s)
          for (let i = 0; i < res.N1; i++) { const v = res.V[t * res.N1 + i]; if (v > -Infinity) { if (v < lo) lo = v; if (v > hi) hi = v; } }
          for (let i = 0; i < res.N1; i++) {
          const v = res.V[t * res.N1 + i], x = pl + t * cw, y = pt + (res.nn - i) * rh;
          if (t < reveal) { ctx.fillStyle = rgba(c.border, 0.15); }
          else if (v === -Infinity) ctx.fillStyle = rgba(c.bad, 0.12);
          else { const f = (v - lo) / (hi - lo || 1); ctx.fillStyle = rgba(c.accent, 0.08 + 0.9 * f); }
          ctx.fillRect(x, y, cw + 0.5, rh + 0.5);
        } }
        if (reveal === 0) {
          ctx.strokeStyle = c.text; ctx.lineWidth = 2.5; ctx.beginPath();
          res.path.forEach((sv, t) => { const x = pl + (t + 0.5) * cw, y = pt + (res.nn - sv / res.g + 0.5) * rh; t ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.stroke();
        }
        if (s.sel) { ctx.strokeStyle = c.sell; ctx.lineWidth = 2; ctx.strokeRect(pl + s.sel.t * cw, pt + (res.nn - s.sel.i) * rh, cw, Math.max(rh, 3)); }
        ctx.fillStyle = c.text2; ctx.font = "10px system-ui, sans-serif"; ctx.textAlign = "center";
        for (let t = 0; t <= 24; t += 4) ctx.fillText(t, pl + (t + 0.5) * cw, H - 8);
        ctx.textAlign = "right"; [0, 0.5, 1].forEach((f) => ctx.fillText((s.E * f).toFixed(0), pl - 4, pt + (1 - f) * res.nn * rh + rh * 0.5 + 3));
        ctx.save(); ctx.translate(9, pt + (H - pt - pb) / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center"; ctx.fillText("SOC (MWh)", 0, 0); ctx.restore();
      }
      function animate() {
        cancelAnimationFrame(anim);
        if (RM) { reveal = 0; draw(); return; }
        const t0 = performance.now(), dur = 2200;
        const tick = (now) => { const f = Math.min(1, (now - t0) / dur); reveal = Math.round(25 * (1 - f)); draw(); if (f < 1) anim = requestAnimationFrame(tick); };
        anim = requestAnimationFrame(tick);
      }
      live.cleanup.push(() => cancelAnimationFrame(anim));
      cv.addEventListener("click", (ev) => {
        if (!geo || !res) return; const r = cv.getBoundingClientRect();
        const t = Math.floor((ev.clientX - r.left - geo.pl) / geo.cw), i = res.nn - Math.floor((ev.clientY - r.top - geo.pt) / geo.rh);
        if (t >= 0 && t < 24 && i >= 0 && i <= res.nn) { s.sel = { t, i }; update(false); }
      });
      onResize(hmWrap, draw);
      function update(recompute) {
        const pr = data.days[s.day].prices, b = bat(), c = C();
        if (recompute || !res) res = dpSolve(pr, b);
        if (!s.sel) { // default: the hour with the biggest discharge on the optimal path
          let bt = 0; res.acts.forEach((a, t) => { if (a < res.acts[bt]) bt = t; }); s.sel = { t: bt, i: Math.round(res.path[bt] / res.g) };
        }
        const { t, i } = s.sel, p = pr[t], sv = i * res.g;
        tex(s1.t, TX`\begin{aligned}s&\in\{0,${n(res.g, res.g < 0.5 ? 2 : 1)},\dots,${n(s.E, 0)}\}\ \text{MWh},\quad s_0=s_{24}=${n(s.E / 2, 0)}\\ \Delta s&=s'-s\in\big[-\tfrac{P}{\eta},\,P\eta\big]=[${n(-s.P / s.eta)},\,${n(s.P * s.eta)}]\\ r_t(\Delta s)&=\begin{cases}-p_t\,\Delta s/\eta & \Delta s>0\ (\text{charge})\\ (p_t-w)\,|\Delta s|\,\eta & \Delta s\le 0\ (\text{discharge})\end{cases}\end{aligned}`);
        s1.note.textContent = L({ en: `${res.N1} states × 24 hours × up to ${res.up + res.dn + 1} moves ≈ ${fmt(res.N1 * 24 * (res.up + res.dn + 1))} evaluations — instant.`, zh: `${res.N1} 个状态 × 24 小时 × 最多 ${res.up + res.dn + 1} 种动作 ≈ ${fmt(res.N1 * 24 * (res.up + res.dn + 1))} 次计算，瞬间完成。` });
        const cand = [];
        for (let j = Math.max(0, i - res.dn); j <= Math.min(res.nn, i + res.up); j++) { const v = res.V[(t + 1) * res.N1 + j]; const ds = (j - i) * res.g; cand.push({ j, ds, r: reward(p, ds, b), v, tot: reward(p, ds, b) + v }); }
        cand.sort((a, z) => z.tot - a.tot);
        const show = cand.slice(0, 3); const idle = cand.find((q) => q.ds === 0); if (idle && !show.includes(idle)) show.push(idle);
        const dg = res.g < 0.5 ? 2 : 1;
        const rowsT = show.map((q, k) => {
          const rr = q.ds > 0 ? TX`-${n(p, 2)}\cdot\frac{${n(q.ds, dg)}}{${n(s.eta)}}` : q.ds < 0 ? TX`${np(p - s.w, 2)}\cdot${n(-q.ds, dg)}\cdot${n(s.eta)}` : "0";
          return TX`s'=${n(q.j * res.g, dg)}:&\ \ ${rr}+${np(q.v, 1)}=${n(q.tot, 1)}${k === 0 && q.tot > -Infinity ? "\\ \\leftarrow\\max" : ""}`;
        }).join("\\\\");
        tex(s2.t, TX`\begin{aligned}V_{${t}}(${n(sv, dg)})&=\max_{s'}\big[r_{${t}}(s'-s)+V_{${t + 1}}(s')\big],\quad p_{${t}}=${n(p)}\\` + rowsT + TX`\end{aligned}`);
        s2.note.textContent = L({ en: `Hour ${t}, SOC ${sv.toFixed(dg)} MWh: best ${show.length > 0 ? "move" : ""} Δs = ${show[0] ? show[0].ds.toFixed(dg) : "–"} MWh. Click another cell to inspect it.`, zh: `第 ${t} 小时、电量 ${sv.toFixed(dg)} MWh：最优动作 Δs = ${show[0] ? show[0].ds.toFixed(dg) : "–"} MWh。点别的格子换一个看。` });
        const d = data.days[s.day], def = s.P === 10 && s.E === 20 && Math.abs(s.eta - 0.92) < 1e-9 && s.w === 2;
        const lp = def ? d.lp : NaN;
        tex(s3.t, TX`V_0(s_0)=${n(res.value)}` + (def ? TX`\qquad z^*_{LP}=${n(lp)}\qquad \frac{z^*_{LP}-V_0}{z^*_{LP}}=${n((100 * (lp - res.value)) / lp, 2)}\%` : ""));
        s3.note.textContent = def
          ? L({ en: `Python check (same algorithm) for this day — grid 1 / 0.5 / 0.25 / 0.1 MWh: $${d.dp["1.0"]} / $${d.dp["0.5"]} / $${d.dp["0.25"]} / $${d.dp["0.1"]}; LP $${d.lp}. The DP can never beat the LP (it searches a subset), and the gap shrinks as the grid is refined.`,
            zh: `同一算法的 Python 复核（这一天，网格 1 / 0.5 / 0.25 / 0.1 MWh）：$${d.dp["1.0"]} / $${d.dp["0.5"]} / $${d.dp["0.25"]} / $${d.dp["0.1"]}；LP 为 $${d.lp}。DP 只在网格点上搜索，所以永远不会超过 LP；网格越细差距越小。` })
          : L({ en: "LP reference is precomputed for the default battery (10 MW / 20 MWh / η 0.92 / w $2) — reset those to compare.", zh: "LP 参考值只为默认电池（10 MW / 20 MWh / η 0.92 / w $2）预先算好，把参数调回默认即可对比。" });
        sDP.textContent = money(res.value, 0); sLP.textContent = def ? money(lp, 0) : "—"; sGap.textContent = def ? money(lp - res.value, 2) : "—";
        if (recompute) reveal = 0;
        draw();
        if (ch) {
          ch.data.datasets = [
            { type: "bar", label: L({ en: "price", zh: "电价" }), data: pr, backgroundColor: res.acts.map((a) => (a > 1e-9 ? c.buy : a < -1e-9 ? c.sell : rgba(c.text2, 0.4))), yAxisID: "y", order: 2 },
            { type: "line", label: L({ en: "SOC (end of hour)", zh: "电量（小时末）" }), data: res.path.slice(1), borderColor: c.text, backgroundColor: c.text, pointRadius: 2, yAxisID: "y2", order: 1, stepped: false }];
          ch.options.scales.y2.max = s.E; ch.update("none");
        }
      }
      update(true);
    },
  });

  /* ---- 4. Monte Carlo price simulation ---- */
  W.push({
    id: "mc", short: { en: "Monte Carlo prices", zh: "蒙特卡洛电价" },
    title: { en: "4 · Simulating prices: mean-reverting jump-diffusion + risk (VaR, CVaR)", zh: "4 · 模拟电价：均值回复跳跃扩散 + 风险度量（VaR、CVaR）" },
    lead: { en: "Alberta prices hover around a level, wiggle, and occasionally spike. A stochastic differential equation captures that. We simulate N months, run the exact DP battery on every simulated day, and look at the whole distribution of monthly profit.", zh: "阿尔伯塔电价围绕某个水平上下波动，偶尔猛地冲高。一条随机微分方程就能描述这种行为。我们模拟 N 个月的价格，在每个模拟出来的日子上跑一遍精确的 DP 电池调度，最后看月利润的整个分布。" },
    explain: {
      en: ["κ is the pull back to the mean (half-life ln2/κ hours), σ the everyday noise, and the jump term J·dN adds rare upward spikes arriving at rate λ per hour. The defaults are fitted to the selected real month by regressing Δx on x. Compare the fan (5–95 % and 25–75 % bands) with the real month: does the model look like Alberta?",
        "Battery profit is driven almost entirely by spikes, so the profit histogram is skewed. VaR answers 'how bad is a bad month' (the worst (1−α) quantile); CVaR averages over all months worse than that, so it also sees how bad the tail is — which is why risk managers prefer it."],
      zh: ["κ 表示“往均值拉回来”的力度（半衰期是 ln2/κ 小时），σ 是日常的小幅噪声，跳跃项 J·dN 则以每小时 λ 的频率加入偶发的向上尖峰。默认参数是用所选的真实月份拟合出来的（把 Δx 对 x 做回归）。把扇形图（5–95% 和 25–75% 区间）和真实月份放在一起比一比：这个模型像不像阿尔伯塔？",
        "电池的利润几乎全靠尖峰，所以利润直方图是偏的。VaR 回答“差的月份能差到什么程度”（最差的 (1−α) 分位数）；CVaR 则把比这还差的所有月份取平均，连尾部有多惨也考虑进去了——这就是风控更喜欢 CVaR 的原因。"],
    },
    init: () => { const f = data.months[1].fit; return { month: 1, kappa: f.kappa, mu: f.mu, sigma: f.sigma, lam: f.lam, jump: f.jump, A: 1, N: 120, alpha: 0.95, seed: 7 }; },
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = debounce(() => update(), 120);
      const ins = {};
      select(ui.controls, s, "month", data.months.map((m, i) => ({ value: i, label: { en: "Real month " + m.month, zh: "真实月份 " + m.month } })), { en: "compare with", zh: "对照月份" }, () => {
        const f = data.months[s.month].fit; Object.assign(s, { kappa: f.kappa, mu: f.mu, sigma: f.sigma, lam: f.lam, jump: f.jump });
        for (const k in ins) { ins[k].value = s[k]; ins[k]._paint(); } update();
      });
      ins.kappa = slider(ui.controls, s, "kappa", { sym: "\\kappa", label: { en: "mean reversion /h", zh: "回复速度 /小时" }, min: 0.01, max: 1, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      ins.mu = slider(ui.controls, s, "mu", { sym: "\\mu", label: { en: "long-run level C$/MWh", zh: "长期均值 C$/MWh" }, min: 0, max: 150, step: 1 }, upd);
      ins.sigma = slider(ui.controls, s, "sigma", { sym: "\\sigma", label: { en: "volatility C$/√h", zh: "波动率 C$/√小时" }, min: 0, max: 80, step: 0.5 }, upd);
      ins.lam = slider(ui.controls, s, "lam", { sym: "\\lambda", label: { en: "jump rate per hour", zh: "跳跃频率（每小时）" }, min: 0, max: 0.1, step: 0.002, fmt: (v) => v.toFixed(3) }, upd);
      ins.jump = slider(ui.controls, s, "jump", { sym: "\\bar J", label: { en: "mean jump size C$/MWh", zh: "平均跳跃幅度 C$/MWh" }, min: 0, max: 600, step: 5 }, upd);
      slider(ui.controls, s, "A", { sym: "a", label: { en: "daily-shape strength", zh: "日内形状强度" }, min: 0, max: 2, step: 0.1, fmt: (v) => v.toFixed(1), hint: { en: "μ_t = μ + a·(real hourly profile − its mean)", zh: "μ_t = μ + a·(真实月份的小时均价曲线 − 其均值)" } }, upd);
      slider(ui.controls, s, "N", { sym: "N", label: { en: "simulated months", zh: "模拟月数" }, min: 20, max: 400, step: 10 }, upd);
      slider(ui.controls, s, "alpha", { sym: "\\alpha", label: { en: "confidence level", zh: "置信水平" }, min: 0.8, max: 0.99, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      ui.controls.append(h("div", { class: "ml-row" }, [btn(T.reseed, () => { s.seed = (s.seed * 7919 + 13) % 100000; update(); })]));
      const s1 = step(ui.math, 1, { en: "The SDE", zh: "随机微分方程" });
      const s2 = step(ui.math, 2, { en: "Euler–Maruyama discretisation (Δt = 1 h)", zh: "Euler–Maruyama 离散化（Δt = 1 小时）" });
      const s3 = step(ui.math, 3, { en: "What the parameters imply", zh: "参数意味着什么" });
      const s4 = step(ui.math, 4, { en: "Monte Carlo estimate of expected profit", zh: "期望利润的蒙特卡洛估计" });
      const s5 = step(ui.math, 5, { en: "Tail risk", zh: "尾部风险" });
      const fan = chart(ui.vis, "line", { labels: [], datasets: [] }, { interaction: { mode: "index", intersect: false }, plugins: { tooltip: { enabled: false } },
        scales: { x: { ticks: { callback: function (v) { return v % 120 === 0 ? (L({ en: "day ", zh: "第" }) + (v / 24 + 1) + L({ en: "", zh: "天" })) : ""; }, autoSkip: false } }, y: { title: { display: true, text: "C$/MWh" }, min: 0 } } }, 230);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sM = stat(stats, { en: "mean monthly profit", zh: "月利润均值" }), sR = stat(stats, { en: "real month (DP)", zh: "真实月份（DP）" }), sV = stat(stats, { en: "VaR / CVaR (profit)", zh: "VaR / CVaR（利润）" });
      const hc = chart(ui.vis, "bar", { labels: [], datasets: [] }, { plugins: { legend: { display: false } }, scales: { x: { title: { display: true, text: L({ en: "monthly profit, $k (default battery)", zh: "月利润（千美元，默认电池）" }) } }, y: { title: { display: true, text: L({ en: "months", zh: "月数" }) } } } }, 200);
      const HRS = 720, DAYS = 30;
      const bat = { ...data.battery, grid: 1 };
      const dpv = dpValueFactory({ P: bat.P, E: bat.E, eta_c: bat.eta_c, eta_d: bat.eta_d, w: bat.w, grid: 1, s0: bat.s0 });
      function update() {
        const m = data.months[s.month], real = m.prices.slice(0, HRS), sh = m.shape, shm = mean(sh), c = C();
        const rng = mulberry32(s.seed * 2654435761);
        const paths = [];
        for (let k = 0; k < s.N; k++) {
          const x = new Float64Array(HRS); let v = real[0];
          for (let t = 0; t < HRS; t++) {
            const mut = s.mu + s.A * (sh[t % 24] - shm);
            v = v + s.kappa * (mut - v) + s.sigma * gauss(rng) + (rng() < s.lam ? -s.jump * Math.log(1 - rng()) : 0);
            v = Math.min(999.99, Math.max(0, v)); x[t] = v;
          }
          paths.push(x);
        }
        const qs = [0.05, 0.25, 0.5, 0.75, 0.95].map(() => new Array(HRS));
        const col = new Float64Array(s.N);
        for (let t = 0; t < HRS; t++) { for (let k = 0; k < s.N; k++) col[k] = paths[k][t]; col.sort(); [0.05, 0.25, 0.5, 0.75, 0.95].forEach((q, j) => (qs[j][t] = quantile(col, q))); }
        const prof = paths.map((x) => { let tot = 0; for (let d = 0; d < DAYS; d++) tot += dpv(x, d * 24, 24); return tot; });
        let realProf = 0; for (let d = 0; d < DAYS; d++) realProf += dpv(real, d * 24, 24);
        const sorted = [...prof].sort((a, b) => a - b), Em = mean(prof), se = sd(prof) / Math.sqrt(s.N);
        const q = quantile(sorted, 1 - s.alpha), tail = sorted.filter((v) => v <= q), cvar = mean(tail);
        const halfLife = Math.log(2) / s.kappa, statSd = s.sigma / Math.sqrt(2 * s.kappa - s.kappa * s.kappa > 0 ? 2 * s.kappa - s.kappa * s.kappa : 1e-9);
        tex(s1.t, TX`\begin{gathered}dX_t=\kappa\,(\mu_t-X_t)\,dt+\sigma\,dW_t+J\,dN_t\\ N_t\sim\text{Poisson}(\lambda t),\quad J\sim\text{Exp}(\text{mean }\bar J=${n(s.jump, 0)})\end{gathered}`);
        s1.note.textContent = L({ en: "Drift pulls X toward μ_t; dW is Brownian noise; dN jumps by 1 with probability λ dt.", zh: "漂移项把 X 拉向 μ_t；dW 是布朗运动噪声；dN 在 dt 时间内以概率 λdt 跳 1。" });
        tex(s2.t, TX`\begin{gathered}X_{k+1}=X_k+\kappa(\mu_{t_k}-X_k)\Delta t+\sigma\sqrt{\Delta t}\,Z_k+J_kB_k\\ =X_k+${n(s.kappa, 2)}\,(\mu_{t_k}-X_k)+${n(s.sigma, 1)}\,Z_k+J_k B_k\\ Z_k\sim\mathcal N(0,1),\quad B_k\sim\text{Bern}(\lambda\Delta t=${n(s.lam, 3)})\end{gathered}`);
        s2.note.textContent = L({ en: `then clipped to AESO's [$0, $999.99] price limits. ${s.N} paths × ${HRS} hours = ${fmt(s.N * HRS)} steps.`, zh: `然后截断在 AESO 的价格上下限 [$0, $999.99] 内。${s.N} 条路径 × ${HRS} 小时 = ${fmt(s.N * HRS)} 步。` });
        tex(s3.t, TX`\begin{gathered}t_{1/2}=\frac{\ln 2}{\kappa}=${n(halfLife, 1)}\,\text{h},\qquad \text{sd}_\infty=\frac{\sigma}{\sqrt{2\kappa-\kappa^2}}=${n(statSd, 1)}\\ \mathbb E[\#\text{jumps per month}]=720\lambda=${n(720 * s.lam, 1)}\end{gathered}`);
        s3.note.textContent = L({ en: "sd∞ is the stationary spread of the discrete AR(1) without jumps (≈ σ/√(2κ) when κ is small).", zh: "sd∞ 是不含跳跃时离散 AR(1) 的平稳标准差（κ 小时约等于 σ/√(2κ)）。" });
        tex(s4.t, TX`\hat{\mathbb E}[\Pi]=\frac1N\sum_{i=1}^{N}\Pi_i=${n(Em, 0)}\\ \text{s.e.}=\frac{s_\Pi}{\sqrt N}=\frac{${n(sd(prof), 0)}}{\sqrt{${s.N}}}=${n(se, 0)}`);
        s4.note.textContent = L({ en: "Each Π_i = sum over 30 simulated days of the exact DP profit (1 MWh grid). Quadruple N to halve the standard error.", zh: "每个 Π_i 是 30 个模拟日的精确 DP 利润之和（1 MWh 网格）。想让标准误减半，N 要变成 4 倍。" });
        tex(s5.t, TX`\begin{aligned}L&=-\Pi,\quad \mathrm{VaR}_{${n(s.alpha, 2)}}=Q_{${n(s.alpha, 2)}}(L)=-Q_{${n(1 - s.alpha, 2)}}(\Pi)=${n(-q, 0)}\\ \mathrm{CVaR}_{${n(s.alpha, 2)}}&=\mathbb E\,[L\mid L\ge \mathrm{VaR}]=-\tfrac{1}{${tail.length}}\textstyle\sum_{\Pi_i\le ${n(q, 0)}}\Pi_i=${n(-cvar, 0)}\end{aligned}`);
        s5.note.textContent = L({ en: `Read as: in the worst ${Math.round((1 - s.alpha) * 100)} % of months profit is at most ${money(q)}, and averages ${money(cvar)} there. (Negative VaR = even bad months make money.)`, zh: `意思是：最差的 ${Math.round((1 - s.alpha) * 100)}% 的月份里，利润不超过 ${money(q)}，平均只有 ${money(cvar)}。（VaR 为负说明连坏月份也是赚钱的。）` });
        sM.textContent = money(Em); sR.textContent = money(realProf); sV.textContent = `${money(q)} / ${money(cvar)}`;
        if (fan) {
          const band = rgba(c.accent, 0.18), band2 = rgba(c.accent, 0.32);
          fan.data.labels = [...Array(HRS).keys()];
          fan.data.datasets = [
            { label: "5%", data: qs[0], borderWidth: 0, pointRadius: 0, fill: false },
            { label: "5–95%", data: qs[4], borderWidth: 0, pointRadius: 0, backgroundColor: band, fill: "-1" },
            { label: "25%", data: qs[1], borderWidth: 0, pointRadius: 0, fill: false },
            { label: "25–75%", data: qs[3], borderWidth: 0, pointRadius: 0, backgroundColor: band2, fill: "-1" },
            { label: L({ en: "median", zh: "中位数" }), data: qs[2], borderColor: c.accent, borderWidth: 1.2, pointRadius: 0 },
            { label: L({ en: "one simulated path", zh: "一条模拟路径" }), data: Array.from(paths[0]), borderColor: rgba(c.sell, 0.7), borderWidth: 0.8, pointRadius: 0 },
            { label: L({ en: "real ", zh: "真实 " }) + m.month, data: real, borderColor: c.text, borderWidth: 1, pointRadius: 0 }];
          fan.options.plugins.legend.labels.filter = (it) => !["5%", "25%"].includes(it.text);
          fan.update("none");
        }
        if (hc) {
          const hh = hist(prof, 24);
          hc.data.labels = hh.centers.map((v) => (v / 1000).toFixed(0));
          hc.data.datasets = [{ data: hh.counts, backgroundColor: hh.centers.map((v) => (v <= q ? c.bad : c.accent)), barPercentage: 1, categoryPercentage: 1 }];
          hc.update("none");
        }
      }
      update();
    },
  });

  /* ---- 5. AR(1) rolling correction ---- */
  W.push({
    id: "ar1", short: { en: "AR(1) correction", zh: "AR(1) 滚动修正" },
    title: { en: "5 · Rolling correction: forecast errors that remember (AR(1))", zh: "5 · 滚动修正：会“记仇”的预测误差（AR(1)）" },
    lead: { en: "If the forecast was too low this hour, it is probably too low next hour too. An AR(1) model turns that into a formula: shift the next forecasts by φᵏ·eₜ, a correction that fades out.", zh: "如果这个小时预测偏低了，下个小时多半也偏低。AR(1) 模型把这种直觉变成公式：把接下来的预测整体挪 φᵏ·eₜ，这个修正量会随时间慢慢消退。" },
    explain: {
      en: ["Why φ·eₜ and not something else? For any guess g, the expected squared error E[(e_{t+1} − g)² | eₜ] is smallest when g is the conditional mean, and since ε_{t+1} is independent noise with mean 0 the conditional mean is exactly φ·eₜ. Repeating the argument k times gives φᵏ·eₜ.",
        "The MSE chart shows the payoff: right after an observation the corrected forecast's error variance is only σ², versus σ²/(1−φ²) if we ignore the information. The advantage fades as k grows, because φᵏ → 0: far-ahead hours learn nothing from now. That is the whole logic of the rolling MPC on this site."],
      zh: ["为什么是 φ·eₜ 而不是别的？对任意猜测 g，条件均方误差 E[(e_{t+1} − g)² | eₜ] 在 g 取条件期望时最小；而 ε_{t+1} 是均值为 0 的独立噪声，所以条件期望恰好就是 φ·eₜ。把这个论证重复 k 次就得到 φᵏ·eₜ。",
        "均方误差那张图展示了好处：刚观测完误差时，修正后的预测误差方差只有 σ²，而不利用这个信息的话是 σ²/(1−φ²)。随着 k 变大，优势逐渐消失，因为 φᵏ → 0：太远的小时从“现在”学不到东西。这就是本站滚动 MPC 的全部逻辑。"],
    },
    init: () => ({ phi: 0.8, sigma: 20, H: 12, seed: 3 }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = rafThrottle(() => update());
      slider(ui.controls, s, "phi", { sym: "\\varphi", label: { en: "persistence", zh: "持续性" }, min: 0, max: 0.98, step: 0.01, fmt: (v) => v.toFixed(2) }, upd);
      slider(ui.controls, s, "sigma", { sym: "\\sigma", label: { en: "innovation sd C$/MWh", zh: "新息标准差 C$/MWh" }, min: 2, max: 60, step: 1 }, upd);
      slider(ui.controls, s, "H", { sym: "H", label: { en: "hours ahead", zh: "往后看几小时" }, min: 4, max: 24, step: 1 }, upd);
      ui.controls.append(h("div", { class: "ml-row" }, [btn(T.reseed, () => { s.seed++; update(); })]));
      const s1 = step(ui.math, 1, { en: "Model", zh: "模型" });
      const s2 = step(ui.math, 2, { en: "Optimal one-step predictor", zh: "最优一步预测" });
      const s3 = step(ui.math, 3, { en: "k steps ahead: the correction decays", zh: "往后 k 步：修正量衰减" });
      const s4 = step(ui.math, 4, { en: "How much it helps", zh: "能帮多大忙" });
      const c1 = chart(ui.vis, "line", { labels: [], datasets: [] }, { scales: { x: { title: { display: true, text: L({ en: "hour (0 = now)", zh: "小时（0 = 现在）" }) } }, y: { title: { display: true, text: L({ en: "forecast error C$/MWh", zh: "预测误差 C$/MWh" }) } } } }, 220);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sO = stat(stats, { en: "this path: open-loop RMSE", zh: "这条路径：不修正 RMSE" }), sC = stat(stats, { en: "this path: corrected RMSE", zh: "这条路径：修正后 RMSE" }), sHL = stat(stats, { en: "correction half-life", zh: "修正量半衰期" });
      const c2 = chart(ui.vis, "line", { labels: [], datasets: [] }, { scales: { x: { title: { display: true, text: "k" } }, y: { min: 0, title: { display: true, text: L({ en: "mean squared error", zh: "均方误差" }) } } } }, 200);
      function update() {
        const rng = mulberry32(s.seed * 99991 + 1), c = C(), phi = s.phi, sg = s.sigma, H = s.H, PAST = 24;
        const statVar = (sg * sg) / (1 - phi * phi);
        const e = [Math.sqrt(statVar) * gauss(rng)];
        for (let t = 1; t <= PAST + H; t++) e.push(phi * e[t - 1] + sg * gauss(rng));
        const now = e[PAST];
        const labels = []; for (let t = -PAST; t <= H; t++) labels.push(t);
        const fc = labels.map((t) => (t < 0 ? null : now * Math.pow(phi, t)));
        const bandU = labels.map((t) => (t < 0 ? null : now * Math.pow(phi, t) + 1.645 * sg * Math.sqrt((1 - Math.pow(phi, 2 * t)) / (1 - phi * phi))));
        const bandL = labels.map((t) => (t < 0 ? null : now * Math.pow(phi, t) - 1.645 * sg * Math.sqrt((1 - Math.pow(phi, 2 * t)) / (1 - phi * phi))));
        let so = 0, sc = 0; for (let k = 1; k <= H; k++) { const a = e[PAST + k]; so += a * a; sc += (a - now * Math.pow(phi, k)) ** 2; }
        // Monte Carlo MSE curves
        const M = 3000, mo = new Array(H + 1).fill(0), mc = new Array(H + 1).fill(0);
        for (let r = 0; r < M; r++) { const e0 = Math.sqrt(statVar) * gauss(rng); let x = e0; for (let k = 1; k <= H; k++) { x = phi * x + sg * gauss(rng); mo[k] += x * x; mc[k] += (x - e0 * Math.pow(phi, k)) ** 2; } }
        const ks = [...Array(H + 1).keys()].slice(1);
        tex(s1.t, TX`\begin{gathered}e_t=\varphi\,e_{t-1}+\varepsilon_t,\qquad \varphi=${n(phi)}\\ \varepsilon_t\overset{iid}{\sim}\mathcal N(0,\sigma^2)=\mathcal N(0,${n(sg, 0)}^2)\end{gathered}`);
        s1.note.textContent = L({ en: "e = actual price − forecast. φ near 1: errors linger; φ = 0: each hour is a fresh surprise.", zh: "e = 实际价格 − 预测。φ 接近 1：误差会赖着不走；φ = 0：每个小时都是全新的意外。" });
        tex(s2.t, TX`\hat e_{t+1}=\mathbb E[e_{t+1}\mid e_t]=\varphi e_t+\underbrace{\mathbb E[\varepsilon_{t+1}]}_{0}\\=${n(phi)}\times${np(now, 1)}=${n(phi * now, 1)}`);
        s2.note.textContent = L({ en: `Right now the simulated error is e_t = ${now.toFixed(1)} C$/MWh.`, zh: `当前模拟出的误差 e_t = ${now.toFixed(1)} C$/MWh。` });
        const ex = [1, 2, 3, 6, H].filter((k, i, a) => k <= H && a.indexOf(k) === i);
        tex(s3.t, TX`\mathbb E[e_{t+k}\mid e_t]=\varphi^k e_t\\ ` + ex.map((k, i) => TX`k{=}${k}\!:\ ${n(Math.pow(phi, k) * now, 1)}` + (i % 3 === 2 ? "\\\\" : ",\\quad ")).join(""));
        s3.note.textContent = L({ en: "These are the dashed accent points in the top chart, with a 90 % band ±1.645·σ·√((1−φ²ᵏ)/(1−φ²)).", zh: "就是上图里的虚线预测点；阴影是 90% 区间 ±1.645·σ·√((1−φ²ᵏ)/(1−φ²))。" });
        tex(s4.t, TX`\begin{aligned}\text{open loop: }&\ \mathbb E[e_{t+k}^2]=\frac{\sigma^2}{1-\varphi^2}=${n(statVar, 0)}\\ \text{corrected: }&\ \mathbb E[(e_{t+k}-\varphi^k e_t)^2]=\sigma^2\,\frac{1-\varphi^{2k}}{1-\varphi^2}\\ k{=}1:&\ \ \sigma^2=${n(sg * sg, 0)}\ \ (-${n(100 * phi * phi, 0)}\%)\end{aligned}`);
        s4.note.textContent = L({ en: "Lines = formulas, dots = 3,000 simulated paths. They agree.", zh: "线是公式，点是 3000 条模拟路径的结果，两者吻合。" });
        sO.textContent = "C$" + Math.sqrt(so / H).toFixed(1); sC.textContent = "C$" + Math.sqrt(sc / H).toFixed(1); sHL.textContent = phi > 0 ? (Math.log(2) / -Math.log(phi)).toFixed(1) + L({ en: " h", zh: " 小时" }) : "0";
        if (c1) {
          c1.data.labels = labels;
          c1.data.datasets = [
            { label: L({ en: "actual error", zh: "实际误差" }), data: e.slice(0, PAST + H + 1), borderColor: c.text, borderWidth: 1.2, pointRadius: 0 },
            { label: "90%", data: bandL, borderWidth: 0, pointRadius: 0, fill: false },
            { label: L({ en: "90% band", zh: "90% 区间" }), data: bandU, borderWidth: 0, pointRadius: 0, backgroundColor: rgba(c.accent, 0.18), fill: "-1" },
            { label: L({ en: "corrected forecast φᵏeₜ", zh: "修正预测 φᵏeₜ" }), data: fc, borderColor: c.accent, borderDash: [5, 4], pointRadius: 2 },
            { label: L({ en: "open loop (0)", zh: "不修正（0）" }), data: labels.map((t) => (t < 0 ? null : 0)), borderColor: c.sell, borderDash: [2, 3], pointRadius: 0 }];
          c1.options.plugins.legend.labels.filter = (it) => it.text !== "90%";
          c1.update("none");
        }
        if (c2) {
          c2.data.labels = ks;
          c2.data.datasets = [
            { label: L({ en: "open loop (formula)", zh: "不修正（公式）" }), data: ks.map(() => statVar), borderColor: c.sell, pointRadius: 0 },
            { label: L({ en: "corrected (formula)", zh: "修正后（公式）" }), data: ks.map((k) => (sg * sg * (1 - Math.pow(phi, 2 * k))) / (1 - phi * phi)), borderColor: c.accent, pointRadius: 0 },
            { label: L({ en: "open loop (sim)", zh: "不修正（模拟）" }), data: ks.map((k) => mo[k] / M), borderColor: c.sell, backgroundColor: c.sell, showLine: false, pointRadius: 3 },
            { label: L({ en: "corrected (sim)", zh: "修正后（模拟）" }), data: ks.map((k) => mc[k] / M), borderColor: c.accent, backgroundColor: c.accent, showLine: false, pointRadius: 3 }];
          c2.update("none");
        }
      }
      update();
    },
  });

  /* ---- 6. Bootstrap ---- */
  W.push({
    id: "boot", short: { en: "Bootstrap CI", zh: "Bootstrap 置信区间" },
    title: { en: "6 · Bootstrap confidence intervals: how many live days do we need?", zh: "6 · Bootstrap 置信区间：到底要多少天实盘数据？" },
    lead: { en: "Real data: the daily profit difference between phase 7's switch rule and the champion D_weather. Resample the first n days with replacement thousands of times and see how uncertain the average gain really is.", zh: "真实数据：第七阶段“切换规则”和冠军策略 D_weather 每天的利润差。对前 n 天做有放回的重抽样几千次，看看平均收益到底有多不确定。" },
    explain: {
      en: ["The bootstrap pretends the sample is the population: drawing n days with replacement from our n days mimics drawing a fresh n days from Alberta. The spread of the resampled means estimates the sampling noise — no normality assumption needed, which matters here because ~85 % of days have a difference of exactly 0 and a few days carry everything.",
        "The CI width shrinks like 1/√n (the width-vs-n chart): to halve it you need four times as many days. If the true gain is about the full-sample mean, the interval only clears zero once n ≳ (z·s/mean)² days — that is the honest answer to 'how long must we paper-trade?'"],
      zh: ["Bootstrap 的思路是“把样本当总体”：从这 n 天里有放回地抽 n 天，就相当于从阿尔伯塔重新抽一批 n 天。重抽样均值的离散程度，就估计了抽样误差——完全不需要假设正态分布。这一点在这里很要紧，因为约 85% 的日子差值恰好是 0，全部的差别都压在少数几天上。",
        "置信区间的宽度按 1/√n 缩小（见“区间宽度–n”图）：想把它缩一半，天数得翻四倍。如果真实收益差不多就是全样本均值，那要等 n ≳ (z·s/均值)² 天，区间才会整体离开 0——这就是“模拟盘要跑多久”的老实答案。"],
    },
    init: () => ({ period: "2026_holdout", n: 90, B: 2000, conf: 0.9, seed: 11 }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = debounce(() => update(), 80);
      let nIn;
      select(ui.controls, s, "period", [{ value: "2026_holdout", label: { en: "2026 hold-out (342 days)", zh: "2026 留出集（342 天）" } }, { value: "2025_design", label: { en: "2025 design (306 days)", zh: "2025 设计集（306 天）" } }], { en: "data", zh: "数据" },
        () => { const N = data.boot[s.period].length; nIn.max = N; if (s.n > N) s.n = N; nIn.value = s.n; nIn._paint(); update(); });
      nIn = slider(ui.controls, s, "n", { sym: "n", label: { en: "days in the sample (first n)", zh: "样本天数（取前 n 天）" }, min: 10, max: data.boot[s.period].length, step: 1 }, upd);
      slider(ui.controls, s, "B", { sym: "B", label: { en: "bootstrap resamples", zh: "重抽样次数" }, min: 200, max: 10000, step: 100 }, upd);
      slider(ui.controls, s, "conf", { sym: "1-\\alpha", label: { en: "confidence", zh: "置信水平" }, min: 0.8, max: 0.99, step: 0.01, fmt: (v) => Math.round(v * 100) + "%" }, upd);
      ui.controls.append(h("div", { class: "ml-row" }, [btn(T.reseed, () => { s.seed++; update(); })]));
      const s1 = step(ui.math, 1, { en: "Sample mean", zh: "样本均值" });
      const s2 = step(ui.math, 2, { en: "Resample with replacement", zh: "有放回地重抽样" });
      const s3 = step(ui.math, 3, { en: "Percentile interval", zh: "分位数区间" });
      const s4 = step(ui.math, 4, { en: "Why width ∝ 1/√n, and how many days", zh: "为什么宽度 ∝ 1/√n，要多少天" });
      const hc = chart(ui.vis, "bar", { labels: [], datasets: [] }, { plugins: { legend: { display: false } }, scales: { x: { title: { display: true, text: L({ en: "bootstrap mean of daily difference (C$/day)", zh: "每日差值的 bootstrap 均值（C$/天）" }) } }, y: { title: { display: true, text: L({ en: "count", zh: "次数" }) } } } }, 210);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sMn = stat(stats, { en: "sample mean", zh: "样本均值" }), sCI = stat(stats, { en: "CI", zh: "置信区间" }), sN = stat(stats, { en: "days to clear 0", zh: "区间离开 0 所需天数" });
      const wc = chart(ui.vis, "line", { labels: [], datasets: [] }, { scales: { x: { type: "linear", title: { display: true, text: "n" } }, y: { min: 0, title: { display: true, text: L({ en: "CI width C$/day", zh: "区间宽度 C$/天" }) } } } }, 200);
      function bootMeans(x, B, rng) { const m = new Float64Array(B), k = x.length; for (let b = 0; b < B; b++) { let t = 0; for (let i = 0; i < k; i++) t += x[(rng() * k) | 0]; m[b] = t / k; } return m.sort(); }
      function update() {
        const all = data.boot[s.period], x = all.slice(0, s.n), c = C(), rng = mulberry32(s.seed * 7 + 5);
        const m = mean(x), sx = sd(x), a = (1 - s.conf) / 2, z = invNorm(1 - a);
        const bm = bootMeans(x, s.B, rng), lo = quantile(bm, a), hi = quantile(bm, 1 - a);
        const mAll = mean(all), sAll = sd(all), nStar = Math.ceil((z * sAll / mAll) ** 2);
        const zeros = x.filter((v) => v === 0).length;
        tex(s1.t, TX`\begin{gathered}\bar x=\frac1n\sum_{i=1}^{n}x_i=\frac{${n(x.reduce((p, v) => p + v, 0), 0)}}{${s.n}}=${n(m)}\ \$/\text{day}\\ s=\sqrt{\tfrac{1}{n-1}\textstyle\sum(x_i-\bar x)^2}=${n(sx, 1)}\end{gathered}`);
        s1.note.textContent = L({ en: `${zeros} of these ${s.n} days are exactly 0 (both strategies did the same thing).`, zh: `这 ${s.n} 天里有 ${zeros} 天差值恰好为 0（两个策略做了一样的事）。` });
        tex(s2.t, TX`\begin{gathered}x^*_{1},\dots,x^*_{n}\ \overset{iid}{\sim}\ \text{Uniform}\{x_1,\dots,x_n\}\\ \bar x^{*}_b=\tfrac1n\textstyle\sum_i x^*_i,\quad b=1,\dots,${s.B}\end{gathered}`);
        s2.note.textContent = "";
        tex(s3.t, TX`\text{CI}_{${Math.round(s.conf * 100)}\%}=\big[Q_{${n(a, 3)}}(\bar x^*),\ Q_{${n(1 - a, 3)}}(\bar x^*)\big]=[${n(lo, 1)},\ ${n(hi, 1)}]`);
        s3.note.textContent = lo > 0 ? L({ en: "The interval is above 0: evidence of a real gain at this confidence.", zh: "区间整体在 0 以上：在这个置信水平下，收益是真实的。" }) : L({ en: "The interval contains 0: we cannot yet tell the gain apart from luck.", zh: "区间包含 0：还分不清这点收益是真本事还是运气。" });
        tex(s4.t, TX`\text{SE}(\bar x)=\frac{\sigma}{\sqrt n}\ \Rightarrow\ \text{width}\approx 2z\frac{s}{\sqrt n}\\[2pt]=2(${n(z, 3)})\frac{${n(sx, 0)}}{\sqrt{${s.n}}}=${n(2 * z * sx / Math.sqrt(s.n), 1)}\\[4pt] n^*\approx\Big(\frac{z\,s}{\bar x}\Big)^2=\Big(\frac{${n(z, 3)}\cdot${n(sAll, 0)}}{${n(mAll, 1)}}\Big)^2\approx${mAll > 0 ? fmt(nStar) : "\\infty"}\ \text{days}`);
        s4.note.textContent = L({ en: `Using all ${all.length} days of this period for s and x̄. Bootstrap width here: ${(hi - lo).toFixed(1)}.`, zh: `s 和 x̄ 用这一时期全部 ${all.length} 天估计。当前 bootstrap 宽度：${(hi - lo).toFixed(1)}。` });
        sMn.textContent = money(m, 1); sCI.textContent = `[${lo.toFixed(1)}, ${hi.toFixed(1)}]`; sN.textContent = mAll > 0 ? "≈ " + fmt(nStar) : "∞";
        if (hc) {
          const hh = hist(Array.from(bm), 32);
          hc.data.labels = hh.centers.map((v) => v.toFixed(0));
          hc.data.datasets = [{ data: hh.counts, backgroundColor: hh.centers.map((v) => (v < lo || v > hi ? rgba(c.text2, 0.35) : v < 0 ? c.bad : c.good)), barPercentage: 1, categoryPercentage: 1 }];
          hc.update("none");
        }
        if (wc) {
          const ns = []; for (let k = 10; k <= all.length; k += Math.max(5, Math.round(all.length / 30))) ns.push(k);
          const rng2 = mulberry32(s.seed * 13 + 1);
          const bw = ns.filter((_, i) => i % 3 === 0).map((k) => { const bb = bootMeans(all.slice(0, k), 400, rng2); return { x: k, y: quantile(bb, 1 - a) - quantile(bb, a) }; });
          wc.data.datasets = [
            { label: L({ en: "theory 2z·s/√n", zh: "理论 2z·s/√n" }), data: ns.map((k) => ({ x: k, y: (2 * z * sAll) / Math.sqrt(k) })), borderColor: c.accent, pointRadius: 0 },
            { label: L({ en: "bootstrap, first n days", zh: "bootstrap（前 n 天）" }), data: bw, borderColor: c.sell, backgroundColor: c.sell, showLine: false, pointRadius: 3 },
            { label: L({ en: "current n", zh: "当前 n" }), data: [{ x: s.n, y: hi - lo }], borderColor: c.text, backgroundColor: c.text, pointRadius: 6, showLine: false }];
          wc.update("none");
        }
      }
      update();
    },
  });

  /* ---- 7. Winner's curse ---- */
  W.push({
    id: "overfit", short: { en: "Winner's curse", zh: "赢家诅咒" },
    title: { en: "7 · Overfitting and the winner's curse", zh: "7 · 过拟合与“赢家诅咒”" },
    lead: { en: "Test K strategies that are all worthless (true edge = 0) on one year of noisy data, crown the best one, then watch it next year. Phase 7 compared 26 variants — this is why the 2026 hold-out mattered.", zh: "拿 K 个其实毫无本事（真实优势 = 0）的策略，在一年的嘈杂数据上比一比，选出“冠军”，再看它第二年的表现。第七阶段比了 26 个变体——这就是为什么 2026 留出集那么重要。" },
    explain: {
      en: ["Every strategy's yearly average is true edge + noise. Pick the maximum of K noisy numbers and you are mostly picking the luckiest noise. Next year the luck is redrawn, so the champion falls back to its true edge — here zero. The more candidates you try, the more impressive the fake winner looks: roughly σ_m·√(2 ln K).",
        "Defences: keep a hold-out you look at once, penalise the number of things you tried, and prefer simple rules. The scatter shows one experiment (each dot a strategy; x = 2025, y = 2026): no correlation at all."],
      zh: ["每个策略的年均收益 = 真实优势 + 噪声。从 K 个带噪声的数里挑最大的，挑出来的主要是“运气最好的噪声”。第二年运气重新洗牌，冠军就会跌回它的真实水平——这里就是 0。试的候选越多，假冠军看起来就越厉害：大约是 σ_m·√(2 ln K)。",
        "怎么防？留一份只看一次的留出集；试了多少个方案要心里有数（并做相应惩罚）；尽量用简单的规则。散点图是一次实验（每个点是一个策略，横轴 2025，纵轴 2026）：两者毫无相关。"],
    },
    init: () => ({ K: 26, sigma: 500, D: 300, trials: 500, seed: 5 }),
    mount(panel, s) {
      const ui = shell(panel, this);
      const upd = debounce(() => update(), 80);
      slider(ui.controls, s, "K", { sym: "K", label: { en: "strategies tried", zh: "尝试的策略数" }, min: 1, max: 500, step: 1 }, upd);
      slider(ui.controls, s, "sigma", { sym: "\\sigma", label: { en: "daily noise sd C$/day", zh: "每日噪声标准差 C$/天" }, min: 50, max: 1500, step: 10 }, upd);
      slider(ui.controls, s, "D", { sym: "D", label: { en: "days per year", zh: "每年天数" }, min: 30, max: 365, step: 5 }, upd);
      slider(ui.controls, s, "trials", { sym: "R", label: { en: "repeated experiments", zh: "重复实验次数" }, min: 100, max: 3000, step: 100 }, upd);
      ui.controls.append(h("div", { class: "ml-row" }, [btn(T.reseed, () => { s.seed++; update(); })]));
      const s1 = step(ui.math, 1, { en: "Observed edge = 0 + noise", zh: "观测到的优势 = 0 + 噪声" });
      const s2 = step(ui.math, 2, { en: "Expected maximum of K normals", zh: "K 个正态变量最大值的期望" });
      const s3 = step(ui.math, 3, { en: "Next year (independent noise)", zh: "第二年（噪声独立）" });
      const sc = chart(ui.vis, "scatter", { datasets: [] }, { scales: { x: { title: { display: true, text: L({ en: "2025 mean edge C$/day (selection)", zh: "2025 平均优势 C$/天（用于挑选）" }) } }, y: { title: { display: true, text: L({ en: "2026 mean edge C$/day", zh: "2026 平均优势 C$/天" }) } } } }, 220);
      const stats = h("div", { class: "ml-stats" }); ui.vis.append(stats);
      const sA = stat(stats, { en: "champion, 2025 (avg)", zh: "冠军 2025 平均" }), sB = stat(stats, { en: "champion, 2026 (avg)", zh: "冠军 2026 平均" }), sT = stat(stats, { en: "√(2 ln K) rule", zh: "√(2 ln K) 估计" });
      const hc = chart(ui.vis, "bar", { labels: [], datasets: [] }, { scales: { x: { title: { display: true, text: "C$/day" } }, y: { title: { display: true, text: L({ en: "experiments", zh: "实验次数" }) } } } }, 200);
      function update() {
        const rng = mulberry32(s.seed * 31 + 7), c = C(), sm = s.sigma / Math.sqrt(s.D);
        const b25 = [], b26 = []; let first = null;
        for (let r = 0; r < s.trials; r++) {
          let best = -Infinity; const pts = r === 0 ? [] : null;
          for (let k = 0; k < s.K; k++) { const a = sm * gauss(rng); if (pts) pts.push(a); if (a > best) best = a; }
          const nxt = sm * gauss(rng);
          if (pts) first = { pts: pts.map((x) => ({ x, y: x === best ? nxt : sm * gauss(rng) })), best: { x: best, y: nxt } };
          b25.push(best); b26.push(nxt);
        }
        const approx = s.K > 1 ? sm * Math.sqrt(2 * Math.log(s.K)) : 0, blom = sm * invNorm((s.K - 0.375) / (s.K + 0.25));
        tex(s1.t, TX`\hat m_k=\underbrace{0}_{\text{true edge}}+\frac1D\sum_{d=1}^{D}\varepsilon_{k,d}\sim\mathcal N\Big(0,\frac{\sigma^2}{D}\Big)\\ \sigma_m=\frac{${n(s.sigma, 0)}}{\sqrt{${s.D}}}=${n(sm, 1)}`);
        s1.note.textContent = "";
        tex(s2.t, TX`\mathbb E\big[\max_{k\le K}\hat m_k\big]\approx\sigma_m\sqrt{2\ln K}\\=${n(sm, 1)}\sqrt{2\ln ${s.K}}=${n(approx, 1)}\\[3pt]\text{Blom: }\sigma_m\,\Phi^{-1}\!\big(\tfrac{K-0.375}{K+0.25}\big)=${n(blom, 1)}\\ \text{simulated: }${n(mean(b25), 1)}`);
        s2.note.textContent = L({ en: "√(2 ln K) is the large-K asymptote (it overshoots for small K); Blom's formula is accurate for any K.", zh: "√(2 ln K) 是 K 很大时的渐近式（K 小时会偏大）；Blom 公式对任何 K 都很准。" });
        tex(s3.t, TX`\mathbb E\big[\hat m^{2026}_{k^*}\big]=\mathbb E\big[\hat m^{2026}_{k^*}\mid k^*\big]=0\\(\text{simulated: }${n(mean(b26), 1)})`);
        s3.note.textContent = L({ en: `With K = 26 and real-ish noise (σ ≈ $500/day, D = 300), a fake winner shows ≈ $${(500 / Math.sqrt(300) * invNorm((26 - 0.375) / 26.25)).toFixed(0)}/day in-sample.`, zh: `K = 26、噪声接近真实（σ ≈ $500/天，D = 300）时，假冠军在样本内能显示约 $${(500 / Math.sqrt(300) * invNorm((26 - 0.375) / 26.25)).toFixed(0)}/天 的“优势”。` });
        sA.textContent = money(mean(b25), 1); sB.textContent = money(mean(b26), 1); sT.textContent = money(approx, 1);
        if (sc && first) {
          sc.data.datasets = [
            { label: L({ en: "strategies (one experiment)", zh: "各策略（一次实验）" }), data: first.pts, backgroundColor: rgba(c.text2, 0.55), pointRadius: 3 },
            { label: L({ en: "champion", zh: "冠军" }), data: [first.best], backgroundColor: c.sell, borderColor: c.text, pointRadius: 7 }];
          sc.update("none");
        }
        if (hc) {
          const lo = Math.min(...b26, ...b25), hi = Math.max(...b26, ...b25);
          const h1 = hist(b25, 30, lo, hi), h2 = hist(b26, 30, lo, hi);
          hc.data.labels = h1.centers.map((v) => v.toFixed(0));
          hc.data.datasets = [
            { label: L({ en: "champion in 2025 (selected)", zh: "冠军 2025（被选中时）" }), data: h1.counts, backgroundColor: rgba(c.sell, 0.75), barPercentage: 1, categoryPercentage: 1 },
            { label: L({ en: "same champion in 2026", zh: "同一冠军 2026" }), data: h2.counts, backgroundColor: rgba(c.accent, 0.6), barPercentage: 1, categoryPercentage: 1 }];
          hc.update("none");
        }
      }
      update();
    },
  });

  /* ---------------- shell / API ---------------- */
  function teardown() { live.charts.forEach((c) => { try { c.destroy(); } catch (e) {} }); live.cleanup.forEach((f) => { try { f(); } catch (e) {} }); live = { charts: [], cleanup: [] }; }
  function renderNav() {
    nav.innerHTML = "";
    W.forEach((w, i) => {
      const b = h("button", { type: "button", role: "tab", class: "ml-tab", "aria-selected": i === active ? "true" : "false", id: "ml-tab-" + w.id, "aria-controls": "ml-panel",
        tabindex: i === active ? "0" : "-1", onclick: () => show(i) }, [h("span", { class: "ml-tabn", text: i + 1 }), h("span", { text: L(w.short) })]);
      b.addEventListener("keydown", (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const j = (active + (e.key === "ArrowRight" ? 1 : W.length - 1)) % W.length; show(j); nav.children[j].focus(); } });
      nav.append(b);
    });
  }
  function show(i) {
    active = i; teardown(); renderNav();
    body.innerHTML = ""; body.setAttribute("aria-labelledby", "ml-tab-" + W[i].id);
    const w = W[i];
    if (!state[w.id]) state[w.id] = w.init();
    const panel = h("div", { class: "ml-panel" }); body.append(panel);
    try { w.mount(panel, state[w.id]); } catch (e) { panel.append(h("p", { class: "ml-note", text: "Error: " + e.message })); console.error(e); }
  }
  function render() {
    root.innerHTML = "";
    root.classList.add("ml");
    root.append(h("div", { class: "ml-top" }, [h("h2", { class: "ml-title", text: L(T.title) }), h("p", { class: "ml-sub", text: L(T.sub) })]));
    nav = h("div", { class: "ml-tabs", role: "tablist", "aria-label": L(T.title) }); root.append(nav);
    body = h("div", { class: "ml-body", role: "tabpanel", id: "ml-panel" }); root.append(body);
    if (!data) { body.append(h("p", { class: "ml-note", text: L(T.loading) })); renderNav(); return; }
    show(active);
  }
  const MathLab = {
    init(el, o) {
      o = o || {}; root = typeof el === "string" ? document.querySelector(el) : el; lang = o.lang === "zh" ? "zh" : "en";
      dataBase = o.dataBase != null ? o.dataBase : "data/"; if (dataBase && !dataBase.endsWith("/")) dataBase += "/";
      render();
      const p = o.data ? Promise.resolve(o.data) : fetch(dataBase + "mathlab.json").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
      return p.then((d) => { data = d; render(); return MathLab; }).catch((e) => { console.error("MathLab:", e); if (body) body.innerHTML = ""; body && body.append(h("p", { class: "ml-note", text: L(T.fail) })); });
    },
    setLang(l) { lang = l === "zh" ? "zh" : "en"; if (root) render(); },
    show(i) { if (data) show(typeof i === "string" ? Math.max(0, W.findIndex((w) => w.id === i)) : i); },
    refreshTheme() { if (root && data) show(active); },
    _dp: dpSolve,
  };
  window.MathLab = MathLab;
})();
