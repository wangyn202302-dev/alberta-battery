/* Live forward-test dashboard module.
   Usage:  <link rel="stylesheet" href="live.css"> <div id="live"></div> <script src="live.js"></script>
           Live.init(document.getElementById('live'), {lang: 'en', dataUrl: 'data/live.json'});
           Live.setLang('zh');
   Needs Chart.js 4 (loaded from jsDelivr automatically if window.Chart is missing). */
(function () {
  'use strict';
  var CHART_SRC = 'https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js';
  var TZ = 'America/Edmonton';
  var DAY = 86400000;

  var T = {
    en: {
      shT: 'Experiment: shadow strategies (not part of the record above)', shSub: 'Computed every night from the same frozen plans, written to their own file (shadow_ledger.csv), never used for the trades above. Only days from {d} count: the rules were fixed before those plans were frozen.',
      shWait: 'No clean days yet: the first one is {d}. Earlier backtests (results/v8) are in-sample, so no conclusion yet.', shDays: 'clean days', shGap: 'vs champion',
      sh_D_weather: 'Champion D_weather (live)', sh_calm_h4: 'Calm-day hurdle, 4 C$/MWh', sh_calm_h10: 'Calm-day hurdle, 10 C$/MWh', sh_intraday_ew: 'Intraday re-forecast (weighted errors)',
      title: 'Live forward test', running: 'Running since', starts: 'Starts', settled: 'days settled', missing: 'missing',
      updated: 'last updated', ab: 'Alberta time', ago: 'ago', justNow: 'just now', h: 'h', m: 'min', d: 'd',
      st_green: 'Live', st_amber: 'Degraded', st_red: 'Stale', st_idle: 'Warming up', st_sim: 'Replay', st_wait: 'Awaiting first settlement',
      sim: 'Historical replay — simulated, not live',
      planTitleTom: "Tomorrow's plan", planTitleToday: "Today's plan", planTitle: 'Latest frozen plan',
      planSub: 'Frozen before the day starts; never edited afterwards. Forecast price, 10–90% scenario band and the schedule the switch rule follows.',
      frozen: 'frozen', spikeP: 'spike probability', thr: 'threshold',
      pick: 'Switch rule picked', whyD: 'p < {t}: keep the champion (deterministic D_weather).',
      whyF: 'p ≥ {t}: hand the day to the stochastic F18 policy (expected schedule shown).',
      fcPrice: 'Forecast price ($/MWh)', band: '10–90% scenarios', charge: 'Charge (buy)', discharge: 'Discharge (sell)',
      fcMax: 'Forecast peak', fcMean: 'Forecast mean', planVal: 'Plan value on forecast',
      noPlanT: 'No plan frozen yet', noPlanP: 'The first plan freezes around 23:30 Alberta time the night before {d}. It is written once and never edited.',
      kpiSub: 'Cumulative profit and capture (share of perfect-foresight profit) on settled days.',
      champ: 'Champion · D_weather', sw: 'Switch rule', fixed: 'Fixed clock', perfect: 'Perfect foresight', f18: 'F18 stochastic',
      capture: 'capture', perDay: '/day', loss: 'loss days',
      diffT: 'Switch − champion', diffSub: 'capture difference, bootstrap 90% CI',
      needs: 'needs ≥10 days', soFar: '{n} of 10 days', share: 'P(switch better)', ci: '90% CI',
      cumT: 'Cumulative profit', cumSub: 'Settled days only; perfect foresight is the ceiling (dashed).',
      calT: 'Daily capture', calSub: 'Switch-rule profit ÷ perfect-foresight profit, one square per day.',
      lowC: 'low', highC: 'high', median: 'Median day', best: 'Best day', worst: 'Worst day', calMissing: 'missing', calPending: 'upcoming', calPlanned: 'plan frozen', neg: 'loss',
      recentT: 'Recent days', recentSub: 'Click a row for the hourly forecast vs actual price.',
      c_date: 'Date', c_dec: 'Decision', c_p: 'p', c_fmax: 'Fcst max', c_amax: 'Actual max', c_sw: 'Switch', c_champ: 'Champion',
      c_perf: 'Perfect', c_cap: 'Capture',
      actual: 'Actual price', forecast: 'Forecast', noHourly: 'Hourly prices for this day are not available.',
      missingDay: 'missing', missingNote: 'no plan frozen before the day began',
      emptyCumT: 'First settlement on the night of {d}', emptyCumP: 'Each day is replayed against actual AESO pool prices the following night. Nothing is backfilled.',
      s1: 'Plan freezes', s1d: 'Around 23:30 Alberta time, before the day starts', s2: 'Day trades on real prices', s2d: 'AESO pool price, hour by hour',
      s3: 'Settlement', s3d: 'Replay the frozen plan, compare with perfect foresight', s4: 'Ten settled days', s4d: 'Bootstrap CI for switch − champion appears',
      emptyTable: 'Rows appear here after the first settlement.', loadErr: 'Could not load live data.',
      hr: 'Hour', mw: 'MW', price: '$/MWh'
    },
    zh: {
      shT: '实验：影子策略（不计入上面的实盘记录）', shSub: '每晚用同一份冻结计划一起算，单独记在 shadow_ledger.csv，从不用于上面的交易。只算 {d} 起的日子：规则在这些计划冻结之前就定好了。',
      shWait: '还没有干净的数据，第一天是 {d}。之前的回测（results/v8）都是样本内，现在还不能下结论。', shDays: '干净天数', shGap: '比冠军',
      sh_D_weather: '冠军 D_weather（实盘）', sh_calm_h4: '平静日门槛 4 加元/MWh', sh_calm_h10: '平静日门槛 10 加元/MWh', sh_intraday_ew: '日内重新预测（加权误差）',
      title: '实盘前向测试', running: '开始于', starts: '将于', settled: '天已结算', missing: '天缺失',
      updated: '最后更新', ab: '阿尔伯塔时间', ago: '前', justNow: '刚刚', h: '小时', m: '分钟', d: '天',
      st_green: '运行中', st_amber: '部分异常', st_red: '已停更', st_idle: '准备中', st_sim: '回放', st_wait: '等待首次结算',
      sim: '历史回放 · 模拟数据，非实盘',
      planTitleTom: '明日计划', planTitleToday: '今日计划', planTitle: '最新冻结计划',
      planSub: '在当天开始前冻结，之后不再修改。图中为预测电价、10–90% 情景区间，以及切换规则实际执行的充放电计划。',
      frozen: '冻结于', spikeP: '尖峰概率', thr: '阈值',
      pick: '切换规则选择', whyD: 'p < {t}：沿用冠军策略（确定性 D_weather）。',
      whyF: 'p ≥ {t}：交给随机规划 F18（图中为期望计划）。',
      fcPrice: '预测电价（$/MWh）', band: '10–90% 情景', charge: '充电（买入）', discharge: '放电（卖出）',
      fcMax: '预测峰值', fcMean: '预测均价', planVal: '按预测估值',
      noPlanT: '尚未冻结计划', noPlanP: '第一份计划将于 {d} 前一晚阿尔伯塔时间 23:30 左右冻结，写入后不再修改。',
      kpiSub: '已结算日的累计利润与捕获率（占完美预知利润的比例）。',
      champ: '冠军 · D_weather', sw: '切换规则', fixed: '固定时钟', perfect: '完美预知', f18: 'F18 随机规划',
      capture: '捕获率', perDay: '/天', loss: '亏损天数',
      diffT: '切换 − 冠军', diffSub: '捕获率差值，bootstrap 90% 置信区间',
      needs: '需要 ≥10 天', soFar: '已有 {n} / 10 天', share: '切换更优的概率', ci: '90% 区间',
      cumT: '累计利润', cumSub: '仅计已结算日；虚线为完美预知上限。',
      calT: '每日捕获率', calSub: '切换规则利润 ÷ 完美预知利润，每格一天。',
      lowC: '低', highC: '高', median: '中位数', best: '最好一天', worst: '最差一天', calMissing: '缺失', calPending: '未到', calPlanned: '已冻结计划', neg: '亏损',
      recentT: '最近交易日', recentSub: '点击一行查看当天逐小时预测与实际电价。',
      c_date: '日期', c_dec: '决策', c_p: 'p', c_fmax: '预测最高', c_amax: '实际最高', c_sw: '切换', c_champ: '冠军',
      c_perf: '完美', c_cap: '捕获率',
      actual: '实际电价', forecast: '预测', noHourly: '这一天没有逐小时电价数据。',
      missingDay: '缺失', missingNote: '当天开始前没有冻结计划',
      emptyCumT: '首次结算在 {d} 夜间', emptyCumP: '每一天都在次日夜间用 AESO 实际电价回放结算，不做任何补录。',
      s1: '冻结计划', s1d: '阿尔伯塔时间 23:30 左右，当天开始之前', s2: '按真实电价交易', s2d: 'AESO 逐小时池价',
      s3: '结算', s3d: '回放冻结的计划，与完美预知对比', s4: '满 10 个结算日', s4d: '显示切换 − 冠军的 bootstrap 置信区间',
      emptyTable: '首次结算后这里会出现记录。', loadErr: '无法加载实盘数据。',
      hr: '小时', mw: 'MW', price: '$/MWh'
    }
  };

  var instances = [];
  var curLang = 'en';
  var chartPromise = null;
  var tipEl = null;

  // ------------------------------------------------------------------ helpers
  function t(k, vars) {
    var s = (T[curLang] && T[curLang][k]) || T.en[k] || k;
    if (vars) Object.keys(vars).forEach(function (v) { s = s.replace('{' + v + '}', vars[v]); });
    return s;
  }
  function h(tag, attrs, html) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === 'class') e.className = attrs[k]; else if (k === 'style') e.style.cssText = attrs[k]; else e.setAttribute(k, attrs[k]);
    });
    if (html != null) e.innerHTML = html;
    return e;
  }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function isNum(x) { return typeof x === 'number' && isFinite(x); }
  function money(x, dp) {
    if (!isNum(x)) return '—';
    var s = Math.abs(x).toLocaleString(curLang === 'zh' ? 'zh-CN' : 'en-CA', { maximumFractionDigits: dp || 0, minimumFractionDigits: dp || 0 });
    return (x < 0 ? '−$' : '$') + s;
  }
  function pct(x, dp) { return isNum(x) ? (x * 100).toFixed(dp == null ? 1 : dp) + '%' : '—'; }
  function pp(x) { return isNum(x) ? (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(2) + ' pp' : '—'; }
  function dUTC(ds) { var p = ds.split('-'); return new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])); }
  function dStr(d) { return d.toISOString().slice(0, 10); }
  function fmtDay(ds, withDow) {
    var o = { month: 'short', day: 'numeric', timeZone: 'UTC' };
    if (withDow) o.weekday = 'short';
    return new Intl.DateTimeFormat(curLang === 'zh' ? 'zh-CN' : 'en-CA', o).format(dUTC(ds));
  }
  function albertaToday() {
    return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
  }
  function wall(iso) { return iso ? iso.slice(0, 16).replace('T', ' ') : '—'; }     // wall-clock part of an ISO string with offset
  function ago(iso) {
    if (!iso) return '';
    var ms = Date.now() - Date.parse(iso);
    if (!isFinite(ms)) return '';
    if (ms < 90e3) return t('justNow');
    var m = Math.round(ms / 60e3);
    if (m < 90) return m + ' ' + t('m') + ' ' + t('ago');
    var hh = Math.round(m / 60);
    if (hh < 48) return hh + ' ' + t('h') + ' ' + t('ago');
    return Math.round(hh / 24) + ' ' + t('d') + ' ' + t('ago');
  }
  function css(el, name, fb) { var v = getComputedStyle(el).getPropertyValue(name).trim(); return v || fb; }
  var _cv;
  function rgba(color, a) {             // any CSS colour -> rgba() with alpha (via canvas normalisation)
    _cv = _cv || document.createElement('canvas').getContext('2d');
    _cv.fillStyle = '#000'; _cv.fillStyle = color;
    var c = _cv.fillStyle;
    if (c[0] === '#') {
      var n = parseInt(c.slice(1), 16);
      return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
    }
    return c.replace(/rgba?\(([^)]+)\)/, function (_, inner) { var p = inner.split(','); return 'rgba(' + p[0] + ',' + p[1] + ',' + p[2] + ',' + a + ')'; });
  }
  function palette(el) {
    return {
      text: css(el, '--lv-text', '#14181f'), text2: css(el, '--lv-text-2', '#5d6675'), border: css(el, '--lv-border', '#e3e6eb'),
      accent: css(el, '--lv-accent', '#3b6cf6'), buy: css(el, '--lv-buy', '#1592a8'), sell: css(el, '--lv-sell', '#e09422'),
      good: css(el, '--lv-good', '#1f9d55'), bad: css(el, '--lv-bad', '#d64545'), surface: css(el, '--lv-surface', '#fff')
    };
  }
  function loadChart() {
    if (window.Chart) return Promise.resolve(window.Chart);
    if (!chartPromise) chartPromise = new Promise(function (res, rej) {
      var s = document.createElement('script'); s.src = CHART_SRC; s.async = true;
      s.onload = function () { res(window.Chart); }; s.onerror = function () { chartPromise = null; rej(new Error('Chart.js failed')); };
      document.head.appendChild(s);
    });
    return chartPromise;
  }
  function tip(evt, html) {
    if (!tipEl) { tipEl = h('div', { class: 'lv-tip', role: 'tooltip' }); document.body.appendChild(tipEl); }
    if (!html) { tipEl.style.display = 'none'; return; }
    tipEl.innerHTML = html; tipEl.style.display = 'block';
    var r = evt.target.getBoundingClientRect(), w = tipEl.offsetWidth;
    var x = Math.min(window.innerWidth - w - 8, Math.max(8, r.left + r.width / 2 - w / 2));
    var y = r.top - tipEl.offsetHeight - 8; if (y < 8) y = r.bottom + 8;
    tipEl.style.left = x + 'px'; tipEl.style.top = y + 'px';
  }
  function baseOpts(P) {
    return {
      responsive: true, maintainAspectRatio: false, animation: { duration: 350 },
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: { backgroundColor: P.text, titleColor: P.surface, bodyColor: P.surface, padding: 8, boxPadding: 4, usePointStyle: true }
      },
      scales: {}
    };
  }
  function axis(P, extra) {
    var a = { grid: { color: rgba(P.border, 0.7), drawTicks: false }, border: { display: false },
      ticks: { color: P.text2, font: { size: 11 }, padding: 6 } };
    if (extra) Object.keys(extra).forEach(function (k) { a[k] = extra[k]; });
    return a;
  }
  var HOURS = Array.from({ length: 24 }, function (_, i) { return (i < 10 ? '0' : '') + i; });

  // ------------------------------------------------------------------ status
  function status(D) {
    var today = albertaToday();
    if (!D.n_settled) {
      var deadline = D.first_settle_night ? dStr(new Date(dUTC(D.first_settle_night).getTime() + 2 * DAY)) : null;
      if (deadline && today > deadline) return { cls: 'is-red', label: t('st_red') };
      return { cls: 'is-idle', label: D.latest_plan ? t('st_wait') : t('st_idle') };
    }
    if (D.simulated) return { cls: 'is-idle', label: t('st_sim') };
    var age = Date.now() - Date.parse(D.last_settled_iso || D.generated_iso);
    if (age > 2 * DAY) return { cls: 'is-red', label: t('st_red') };
    var recentMiss = (D.calendar || []).slice(-7).some(function (c) { return c.status === 'missing'; });
    var planBehind = !D.simulated && (!D.latest_plan || D.latest_plan.date < today);
    if (recentMiss || planBehind) return { cls: 'is-amber', label: t('st_amber') };
    return { cls: 'is-green', label: t('st_green') };
  }

  // ------------------------------------------------------------------ sections
  function renderStrip(D) {
    var s = status(D);
    var el = h('div', { class: 'lv-card lv-strip' });
    var since = D.first_plan_day ? (D.n_settled || (D.first_plan_day <= albertaToday() && D.latest_plan) ? t('running') : t('starts')) + ' <b>' + esc(D.first_plan_day) + '</b>' : '';
    el.innerHTML = '<span class="lv-strip-title">' + t('title') + '</span>' +
      '<span class="lv-pill ' + s.cls + '">' + s.label + '</span>' +
      (D.simulated ? '<span class="lv-chip">' + t('sim') + '</span>' : '') +
      '<div class="lv-meta">' +
      (since ? '<span>' + since + '</span>' : '') +
      '<span><b>' + D.n_settled + '</b> ' + t('settled') + '</span>' +
      '<span><b>' + D.n_missing + '</b> ' + t('missing') + '</span>' +
      '<span>' + t('updated') + ' <b>' + wall(D.generated_iso) + '</b> (' + t('ab') + ') · ' + ago(D.generated_iso) + '</span>' +
      '</div>';
    return el;
  }

  function gauge(p, thr, P) {
    var cx = 56, cy = 54, r = 42, sw = 10;
    function pt(v) { var a = Math.PI * (1 - v); return [cx + r * Math.cos(a), cy - r * Math.sin(a)]; }
    function arc(v0, v1) { var a = pt(v0), b = pt(v1); return 'M' + a[0].toFixed(2) + ' ' + a[1].toFixed(2) + ' A' + r + ' ' + r + ' 0 0 1 ' + b[0].toFixed(2) + ' ' + b[1].toFixed(2); }
    var v = Math.max(0, Math.min(1, p || 0)), col = v >= thr ? P.sell : P.accent;
    var t0 = pt(thr), ti = [cx + (r - sw) * Math.cos(Math.PI * (1 - thr)), cy - (r - sw) * Math.sin(Math.PI * (1 - thr))],
      to = [cx + (r + sw - 2) * Math.cos(Math.PI * (1 - thr)), cy - (r + sw - 2) * Math.sin(Math.PI * (1 - thr))];
    return '<svg class="lv-gauge" viewBox="-16 0 136 72" role="img" aria-label="' + t('spikeP') + ' ' + pct(p, 0) + '">' +
      '<path d="' + arc(0, 1) + '" fill="none" stroke="' + rgba(P.border, 1) + '" stroke-width="' + sw + '" stroke-linecap="round"/>' +
      (v > 0.005 ? '<path d="' + arc(0, v) + '" fill="none" stroke="' + col + '" stroke-width="' + sw + '" stroke-linecap="round"/>' : '') +
      '<line x1="' + ti[0].toFixed(1) + '" y1="' + ti[1].toFixed(1) + '" x2="' + to[0].toFixed(1) + '" y2="' + to[1].toFixed(1) + '" stroke="' + P.text + '" stroke-width="1.5"/>' +
      '<text x="' + cx + '" y="' + (cy - 4) + '" text-anchor="middle">' + pct(p, 0) + '</text>' +
      '<text class="lv-gauge-lbl" x="' + cx + '" y="' + (cy + 10) + '" text-anchor="middle">' + t('spikeP') + '</text>' +
      '<text class="lv-gauge-lbl" text-anchor="' + (thr < 0.5 ? 'end' : 'start') + '" x="' + (to[0] + (thr < 0.5 ? -1 : 1)).toFixed(1) + '" y="' + (to[1] - 1).toFixed(1) + '">' + Math.round(thr * 100) + '%</text>' +
      '</svg>';
  }

  function renderPlan(D, inst, P) {
    var card = h('div', { class: 'lv-card' });
    var pl = D.latest_plan;
    if (!pl) {
      card.innerHTML = '<h3 class="lv-h">' + t('planTitleTom') + '</h3>' +
        '<div class="lv-empty"><div class="lv-empty-ico">◔</div><h4>' + t('noPlanT') + '</h4><p>' +
        t('noPlanP', { d: esc(D.first_plan_day || '—') }) + '</p></div>';
      return card;
    }
    var today = albertaToday();
    var title = D.simulated ? t('planTitle') : pl.date > today ? t('planTitleTom') : pl.date === today ? t('planTitleToday') : t('planTitle');
    var thr = isNum(pl.switch_threshold) ? pl.switch_threshold : 0.2;
    var isF = pl.decision === 'F18';
    card.innerHTML =
      '<div class="lv-plan-head"><div><h3 class="lv-h">' + title + ' · ' + fmtDay(pl.date, true) + '</h3>' +
      '<p class="lv-sub" style="max-width:440px">' + t('planSub') + '</p></div>' +
      '<div class="lv-decision">' + gauge(pl.p_weather, thr, P) +
      '<div><div class="lv-muted" style="font-size:12px">' + t('pick') + '</div>' +
      '<span class="lv-badge"' + (isF ? ' style="background:' + rgba(P.sell, .16) + ';color:' + P.text + '"' : '') + '>' + (isF ? 'F18' : 'D_weather') + '</span>' +
      '<div class="lv-why">' + t(isF ? 'whyF' : 'whyD', { t: thr.toFixed(2) }) + '</div>' +
      '<div class="lv-why">' + t('frozen') + ' ' + esc(pl.run_ts || '') + '</div></div></div></div>' +
      '<div class="lv-chart is-price"><canvas aria-label="' + t('fcPrice') + '"></canvas></div>' +
      '<div class="lv-chart is-strip"><canvas aria-label="' + t('mw') + '"></canvas></div>' +
      '<div class="lv-legend"><span><i class="is-line" style="background:' + P.accent + '"></i>' + t('fcPrice') + '</span>' +
      (pl.band_lo ? '<span><i style="background:' + rgba(P.accent, .18) + '"></i>' + t('band') + '</span>' : '') +
      '<span><i style="background:' + P.buy + '"></i>' + t('charge') + '</span>' +
      '<span><i style="background:' + P.sell + '"></i>' + t('discharge') + '</span></div>' +
      '<div class="lv-plan-stats"><div><small>' + t('fcMax') + '</small><b>' + money(pl.forecast_max) + '</b></div>' +
      '<div><small>' + t('fcMean') + '</small><b>' + money(pl.forecast_mean) + '</b></div>' +
      '<div><small>' + t('planVal') + '</small><b>' + money(isF ? pl.f18_value : pl.d_value) + '</b></div></div>';
    inst.after.push(function (Chart) {
      var net = pl.chosen_net_mw || pl.d_net_mw || [];
      var ds = [];
      if (pl.band_lo && pl.band_hi) {
        ds.push({ type: 'line', label: '90%', data: pl.band_hi, borderWidth: 0, pointRadius: 0, fill: '+1', backgroundColor: rgba(P.accent, .14), order: 2, yAxisID: 'y' });
        ds.push({ type: 'line', label: '10%', data: pl.band_lo, borderWidth: 0, pointRadius: 0, fill: false, order: 2, yAxisID: 'y' });
      }
      ds.push({ type: 'line', label: t('forecast'), data: pl.forecast, borderColor: P.accent, borderWidth: 2.2, pointRadius: 0, tension: .25, order: 1, yAxisID: 'y' });
      var o = baseOpts(P);
      o.plugins.tooltip.filter = function (it) { return it.dataset.label !== '90%' && it.dataset.label !== '10%'; };
      o.plugins.tooltip.callbacks = {
        title: function (it) { return t('hr') + ' ' + it[0].label + ':00'; },
        label: function (it) { return ' ' + t('forecast') + ': $' + it.raw.toFixed(1); }
      };
      o.scales.x = axis(P, { grid: { display: false }, ticks: { display: false } });
      o.scales.y = axis(P, { beginAtZero: true, afterFit: function (sc) { sc.width = 46; },
        ticks: { color: P.text2, font: { size: 10.5 }, maxTicksLimit: 5, callback: function (v) { return '$' + v; } } });
      var cv = card.querySelectorAll('canvas');
      inst.charts.push(new Chart(cv[0], { data: { labels: HOURS, datasets: ds }, options: o }));
      var mx = Math.max(10, Math.max.apply(null, net.map(Math.abs)));
      var o2 = baseOpts(P);
      o2.plugins.tooltip.callbacks = {
        title: function (it) { return t('hr') + ' ' + it[0].label + ':00'; },
        label: function (it) { var v = it.raw; return ' ' + (v < 0 ? t('charge') : v > 0 ? t('discharge') : '—') + (v ? ': ' + Math.abs(v).toFixed(1) + ' MW' : ''); }
      };
      o2.scales.x = axis(P, { grid: { display: false }, ticks: { color: P.text2, font: { size: 10.5 }, maxRotation: 0, autoSkip: true, autoSkipPadding: 6 } });
      o2.scales.y = axis(P, { min: -mx, max: mx, afterFit: function (sc) { sc.width = 46; },
        ticks: { color: P.text2, font: { size: 10 }, stepSize: mx, callback: function (v) { return v === 0 ? '0' : (v > 0 ? '+' : '−') + Math.abs(v) + ' MW'; } },
        grid: { color: function (c) { return c.tick && c.tick.value === 0 ? P.text2 : 'transparent'; }, drawTicks: false } });
      inst.charts.push(new Chart(cv[1], { data: { labels: HOURS, datasets: [{ type: 'bar', label: t('mw'), data: net,
        backgroundColor: net.map(function (v) { return v < 0 ? P.buy : P.sell; }), borderRadius: 2, barPercentage: .85, categoryPercentage: .92 }] }, options: o2 }));
    });
    return card;
  }

  function spark(vals, P) {
    var v = vals.filter(isNum); if (v.length < 2) return '';
    var w = 64, hgt = 22, n = vals.length, mn = Math.min(0, Math.min.apply(null, v)), mx = Math.max(1, Math.max.apply(null, v));
    var pts = vals.map(function (x, i) { return isNum(x) ? (i / (n - 1) * w).toFixed(1) + ',' + (hgt - 2 - (x - mn) / (mx - mn) * (hgt - 4)).toFixed(1) : null; }).filter(Boolean);
    return '<svg class="lv-spark" viewBox="0 0 ' + w + ' ' + hgt + '" aria-hidden="true"><polyline fill="none" stroke="' + P.accent + '" stroke-width="1.6" stroke-linejoin="round" points="' + pts.join(' ') + '"/></svg>';
  }

  function renderKpis(D, P) {
    var wrap = h('div', { class: 'lv-kpis' });
    var S = D.summary || {}, days = (D.recent || []).slice().reverse();
    var defs = [['D_weather', 'champ', 'is-champ'], ['switch', 'sw', ''], ['fixed_clock', 'fixed', '']];
    defs.forEach(function (d) {
      var s = S[d[0]] || {};
      var caps = days.filter(function (r) { return r.status === 'settled'; }).map(function (r) { return r['capture_' + d[0]]; });
      wrap.appendChild(h('div', { class: 'lv-kpi ' + d[2] },
        '<div class="lv-kpi-name">' + t(d[1]) + '</div>' +
        '<div class="lv-kpi-val' + (s.total_profit < 0 ? ' is-neg' : '') + (D.n_settled ? '' : ' lv-ghost') + '">' + (D.n_settled ? money(s.total_profit) : '$—') + '</div>' +
        '<div class="lv-kpi-row"><span>' + t('capture') + ' <b>' + pct(s.capture) + '</b>' +
        (D.n_settled ? '<br>' + money(s.mean_daily) + t('perDay') : '') + '</span>' + spark(caps, P) + '</div>'));
    });
    // perfect-foresight reference tile
    var pf = S.perfect || {};
    wrap.appendChild(h('div', { class: 'lv-kpi' },
      '<div class="lv-kpi-name">' + t('perfect') + '</div>' +
      '<div class="lv-kpi-val' + (D.n_settled ? '' : ' lv-ghost') + '">' + (D.n_settled ? money(pf.total_profit) : '$—') + '</div>' +
      '<div class="lv-kpi-row"><span>' + t('capture') + ' <b>100%</b>' + (D.n_settled ? '<br>' + money(pf.mean_daily) + t('perDay') : '') + '</span></div>'));
    // switch - champion
    var ci = D.switch_ci, n = D.n_settled;
    var body = '<div class="lv-kpi-name">' + t('diffT') + ' · <span class="lv-muted">' + t('diffSub') + '</span></div>';
    if (ci && n >= 10 && isNum(ci.lo) && isNum(ci.hi)) {
      var lo = Math.min(ci.lo, 0, ci.diff_capture), hi = Math.max(ci.hi, 0, ci.diff_capture), pad = (hi - lo) * 0.15 || 0.01;
      lo -= pad; hi += pad;
      var X = function (v) { return ((v - lo) / (hi - lo) * 100).toFixed(2) + '%'; };
      body += '<div class="lv-kpi-val' + (ci.diff_capture < 0 ? ' is-neg' : '') + '">' + pp(ci.diff_capture) +
        ' <span class="lv-muted" style="font-size:13px;font-weight:500">(' + money(ci.diff_profit) + ')</span></div>' +
        '<div class="lv-ci"><div class="lv-ci-axis"></div><div class="lv-ci-bar" style="left:' + X(ci.lo) + ';width:calc(' + X(ci.hi) + ' - ' + X(ci.lo) + ')"></div>' +
        '<div class="lv-ci-zero" style="left:' + X(0) + '"></div><div class="lv-ci-pt" style="left:' + X(ci.diff_capture) + '"></div></div>' +
        '<div class="lv-ci-lbl"><span>' + t('ci') + ' [' + pp(ci.lo) + ', ' + pp(ci.hi) + ']</span><span>' + t('share') + ' ' + pct(ci.share_gt0, 0) + '</span></div>';
    } else {
      body += '<div class="lv-kpi-val lv-muted" style="font-size:17px">' + (ci && isNum(ci.diff_capture) ? pp(ci.diff_capture) + ' · ' : '') + t('needs') + '</div>' +
        '<div class="lv-progress"><div style="width:' + Math.min(100, n * 10) + '%"></div></div>' +
        '<div class="lv-ci-lbl" style="margin-top:4px"><span>' + t('soFar', { n: n }) + '</span></div>';
    }
    wrap.appendChild(h('div', { class: 'lv-kpi is-wide' }, body));
    var col = h('div');
    col.appendChild(h('div', { class: 'lv-sub', style: 'margin:0 0 8px' }, t('kpiSub')));
    col.appendChild(wrap);
    return col;
  }

  function steps(D) {
    var fp = D.first_plan_day || '—', fs = D.first_settle_night || '—';
    var today = albertaToday(), planned = !!D.latest_plan;
    var ten = D.first_plan_day ? dStr(new Date(dUTC(D.first_plan_day).getTime() + 10 * DAY)) : '—';
    var st = [planned ? 'is-done' : 'is-next', planned && today >= fp ? 'is-done' : (planned ? 'is-next' : ''), planned && today >= fp ? 'is-next' : '', ''];
    return '<ol class="lv-steps">' +
      '<li class="' + st[0] + '"><div>' + t('s1') + '<small>' + t('s1d') + '</small></div><time>' + esc(fp) + '</time></li>' +
      '<li class="' + st[1] + '"><div>' + t('s2') + '<small>' + t('s2d') + '</small></div><time>' + esc(fp) + '</time></li>' +
      '<li class="' + st[2] + '"><div>' + t('s3') + '<small>' + t('s3d') + '</small></div><time>' + esc(fs) + '</time></li>' +
      '<li class="' + st[3] + '"><div>' + t('s4') + '<small>' + t('s4d') + '</small></div><time>' + esc(ten) + '</time></li></ol>';
  }

  function renderCum(D, inst, P) {
    var card = h('div', { class: 'lv-card' });
    if (!D.n_settled) {
      card.innerHTML = '<h3 class="lv-h">' + t('cumT') + '</h3><div class="lv-empty" style="padding-bottom:4px"><div class="lv-empty-ico">⏱</div><h4>' +
        t('emptyCumT', { d: esc(D.first_settle_night || '—') }) + '</h4><p>' + t('emptyCumP') + '</p></div>' + steps(D);
      return card;
    }
    card.innerHTML = '<h3 class="lv-h">' + t('cumT') + '</h3><p class="lv-sub">' + t('cumSub') + '</p><div class="lv-chart is-tall"><canvas></canvas></div>';
    inst.after.push(function (Chart) {
      var C = D.cumulative, labels = C.dates.map(function (d) { return fmtDay(d); });
      var single = C.dates.length < 2;
      var line = function (key, label, color, extra) {
        var o = { type: 'line', label: label, data: C[key], borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: single ? 4 : 0,
          pointHoverRadius: 4, tension: .2, pointStyle: 'line' };
        if (extra) Object.keys(extra).forEach(function (k) { o[k] = extra[k]; });
        return o;
      };
      var ds = [
        line('perfect', t('perfect'), P.text2, { borderDash: [5, 4], borderWidth: 1.5 }),
        line('switch', t('sw'), P.text, { borderWidth: 2.2 }),
        line('D_weather', t('champ'), P.accent, { borderWidth: 2.6, fill: { target: 'origin', above: rgba(P.accent, .07) } }),
        line('F18', t('f18'), P.sell, { borderWidth: 1.5, hidden: true }),
        line('fixed_clock', t('fixed'), rgba(P.text2, .8), { borderWidth: 1.5, borderDash: [2, 3] })
      ];
      var o = baseOpts(P);
      o.plugins.legend = { display: true, position: 'bottom', labels: { color: P.text2, usePointStyle: true, pointStyleWidth: 18, boxHeight: 6, font: { size: 11.5 }, padding: 12 } };
      o.plugins.tooltip.itemSort = function (a, b) { return b.raw - a.raw; };
      o.plugins.tooltip.callbacks = { label: function (it) { return ' ' + it.dataset.label + ': ' + money(it.raw); } };
      o.scales.x = axis(P, { grid: { display: false }, ticks: { color: P.text2, font: { size: 10.5 }, maxRotation: 0, autoSkip: true } });
      o.scales.y = axis(P, { beginAtZero: true, ticks: { color: P.text2, font: { size: 11 }, callback: function (v) { return money(v); } } });
      inst.charts.push(new Chart(card.querySelector('canvas'), { data: { labels: labels, datasets: ds }, options: o }));
    });
    return card;
  }

  function capColor(c) {
    if (!isNum(c)) return '';
    if (c < 0) return 'background:' + 'color-mix(in srgb, var(--lv-bad) 70%, var(--lv-bg))';
    var lv = c < .2 ? 18 : c < .4 ? 38 : c < .6 ? 58 : c < .8 ? 78 : 100;
    return 'background:color-mix(in srgb, var(--lv-accent) ' + lv + '%, var(--lv-bg))';
  }

  function renderCal(D) {
    var card = h('div', { class: 'lv-card' });
    card.innerHTML = '<h3 class="lv-h">' + t('calT') + '</h3><p class="lv-sub">' + t('calSub') + '</p>';
    var cal = (D.calendar || []).slice();
    var by = {}; cal.forEach(function (c) { by[c.date] = c; });
    var first = D.first_plan_day || (cal[0] && cal[0].date);
    if (!first) return card;
    var last = cal.length ? cal[cal.length - 1].date : first;
    var minEnd = dStr(new Date(dUTC(first).getTime() + 34 * DAY));
    if (last < minEnd) last = minEnd;                                          // always show ≥5 weeks so the grid reads as a calendar
    var start = dUTC(first); start = new Date(start.getTime() - ((start.getUTCDay() + 6) % 7) * DAY);   // Monday
    var end = dUTC(last); end = new Date(end.getTime() + (6 - (end.getUTCDay() + 6) % 7) * DAY);
    var grid = h('div', { class: 'lv-cal', role: 'grid' });
    var dows = curLang === 'zh' ? ['一', '', '三', '', '五', '', '日'] : ['Mon', '', 'Wed', '', 'Fri', '', 'Sun'];
    grid.appendChild(h('div', { class: 'lv-cal-mon' }, ''));
    dows.forEach(function (d) { grid.appendChild(h('div', { class: 'lv-cal-dow' }, d)); });
    var monFmt = new Intl.DateTimeFormat(curLang === 'zh' ? 'zh-CN' : 'en-CA', { month: 'short', timeZone: 'UTC' });
    var lastMon = -1;
    for (var w = start; w <= end; w = new Date(w.getTime() + 7 * DAY)) {
      var mLabel = '', d0 = w < dUTC(first) ? dUTC(first) : w;
      if (d0.getUTCMonth() !== lastMon) { mLabel = monFmt.format(d0); lastMon = d0.getUTCMonth(); }
      grid.appendChild(h('div', { class: 'lv-cal-mon' }, mLabel));
      for (var i = 0; i < 7; i++) {
        var d = new Date(w.getTime() + i * DAY), ds = dStr(d), c = by[ds];
        if (ds < first) { grid.appendChild(h('div', { class: 'lv-cell is-blank' })); continue; }
        var stt = c ? c.status : 'pending';
        var cell = h('div', { class: 'lv-cell is-' + stt, tabindex: '0', 'data-d': ds, style: stt === 'settled' ? capColor(c.capture) : '' });
        grid.appendChild(cell);
      }
    }
    var showTip = function (e) {
      var ds = e.target.getAttribute && e.target.getAttribute('data-d'); if (!ds) return;
      var c = by[ds] || { status: 'pending' }, msg = '<b>' + fmtDay(ds, true) + '</b> · ';
      if (c.status === 'settled') msg += t('capture') + ' ' + pct(c.capture) + ' · ' + money(c.profit);
      else msg += t(c.status === 'missing' ? 'calMissing' : c.status === 'planned' ? 'calPlanned' : 'calPending');
      tip(e, msg);
    };
    grid.addEventListener('mouseover', showTip);
    grid.addEventListener('focusin', showTip);
    grid.addEventListener('mouseleave', function () { tip(null, null); });
    grid.addEventListener('focusout', function () { tip(null, null); });
    var wrap = h('div', { class: 'lv-cal-wrap' }); wrap.appendChild(grid); card.appendChild(wrap);
    card.appendChild(h('div', { class: 'lv-cal-scale' },
      t('lowC') + ' ' + [0.1, 0.3, 0.5, 0.7, 0.9].map(function (c) { return '<span class="lv-cell is-settled" style="' + capColor(c) + '"></span>'; }).join('') + ' ' + t('highC') +
      '<span class="lv-gap"></span><span class="lv-cell is-settled" style="' + capColor(-1) + '"></span> ' + t('neg') +
      '<span class="lv-gap"></span><span class="lv-cell is-missing"></span> ' + t('calMissing') +
      '<span class="lv-gap"></span><span class="lv-cell is-pending"></span> ' + t('calPending')));
    var st = cal.filter(function (c) { return c.status === 'settled' && isNum(c.capture); });
    if (st.length) {
      var srt = st.slice().sort(function (a, b) { return a.capture - b.capture; });
      var med = srt.length % 2 ? srt[(srt.length - 1) / 2].capture : (srt[srt.length / 2 - 1].capture + srt[srt.length / 2].capture) / 2;
      var best = srt[srt.length - 1], worst = srt[0];
      card.appendChild(h('div', { class: 'lv-cal-stats' },
        '<div><small>' + t('median') + '</small><b>' + pct(med, 0) + '</b></div>' +
        '<div><small>' + t('best') + '</small><b>' + pct(best.capture, 0) + '</b><span>' + fmtDay(best.date) + '</span></div>' +
        '<div><small>' + t('worst') + '</small><b>' + pct(worst.capture, 0) + '</b><span>' + fmtDay(worst.date) + '</span></div>'));
    }
    return card;
  }

  function renderTable(D, inst, P) {
    var card = h('div', { class: 'lv-card' });
    card.innerHTML = '<h3 class="lv-h">' + t('recentT') + '</h3><p class="lv-sub">' + t('recentSub') + '</p>';
    var rows = D.recent || [];
    if (!rows.length) { card.appendChild(h('div', { class: 'lv-empty' }, '<p>' + t('emptyTable') + '</p>')); return card; }
    var tw = h('div', { class: 'lv-table-wrap' });
    var tb = h('table', { class: 'lv-table' });
    tb.innerHTML = '<thead><tr><th>' + t('c_date') + '</th><th>' + t('c_dec') + '</th><th class="lv-hide-sm">' + t('c_p') + '</th><th class="lv-hide-sm">' + t('c_fmax') +
      '</th><th>' + t('c_amax') + '</th><th>' + t('c_sw') + '</th><th class="lv-hide-sm">' + t('c_champ') + '</th><th class="lv-hide-sm">' + t('c_perf') +
      '</th><th>' + t('c_cap') + '</th></tr></thead>';
    var body = h('tbody');
    rows.forEach(function (r) {
      var tr;
      if (r.status !== 'settled') {
        tr = h('tr', { class: 'lv-row is-missing' }, '<td>' + fmtDay(r.date, true) + '</td><td colspan="8"><span class="lv-neg">' + t('missingDay') + '</span> · ' + t('missingNote') + '</td>');
        body.appendChild(tr); return;
      }
      var cap = r.capture_switch, isF = r.decision === 'F18';
      var sgn = function (v) { return '<span class="' + (v < 0 ? 'lv-neg' : '') + '">' + money(v) + '</span>'; };
      tr = h('tr', { class: 'lv-row', tabindex: '0', 'aria-expanded': 'false' },
        '<td>' + fmtDay(r.date, true) + '</td>' +
        '<td><span class="lv-dec' + (isF ? ' is-f18' : '') + '">' + esc(r.decision || '—') + '</span></td>' +
        '<td class="lv-hide-sm">' + (isNum(r.p_weather) ? r.p_weather.toFixed(2) : '—') + '</td>' +
        '<td class="lv-hide-sm">' + money(r.fc_max) + '</td>' +
        '<td>' + money(r.max_price) + (r.spike ? ' ⚡' : '') + '</td>' +
        '<td>' + sgn(r.profit_switch) + '</td>' +
        '<td class="lv-hide-sm">' + sgn(r.profit_D_weather) + '</td>' +
        '<td class="lv-hide-sm lv-muted">' + money(r.profit_perfect) + '</td>' +
        '<td>' + pct(cap, 0) + '<span class="lv-capbar"><i style="width:' + Math.max(0, Math.min(100, (cap || 0) * 100)) + '%;' + (cap < 0 ? 'background:' + P.bad : '') + '"></i></span></td>');
      var detail = null, chart = null;
      var toggle = function () {
        var open = tr.classList.toggle('is-open'); tr.setAttribute('aria-expanded', open);
        if (!open) { if (detail) detail.remove(); if (chart) { chart.destroy(); inst.charts.splice(inst.charts.indexOf(chart), 1); } detail = chart = null; return; }
        detail = h('tr', { class: 'lv-detail' });
        var td = h('td', { colspan: '9' }); detail.appendChild(td); tr.after(detail);
        if (!r.hourly_actual && !r.hourly_fc) { td.innerHTML = '<span class="lv-muted">' + t('noHourly') + '</span>'; return; }
        td.innerHTML = '<div class="lv-chart"><canvas></canvas></div><div class="lv-legend">' +
          '<span><i class="is-line" style="background:' + P.text + '"></i>' + t('actual') + '</span>' +
          '<span><i class="is-dash" style="border-color:' + P.accent + '"></i>' + t('forecast') + '</span>' +
          '<span><i style="background:' + P.buy + '"></i>' + t('charge') + '</span><span><i style="background:' + P.sell + '"></i>' + t('discharge') + '</span></div>';
        loadChart().then(function (Chart) {
          var net = r.hourly_net || [];
          var ds = [];
          if (r.hourly_actual) ds.push({ type: 'line', label: t('actual'), data: r.hourly_actual, borderColor: P.text, borderWidth: 2, pointRadius: 0, tension: .2, order: 1, yAxisID: 'y' });
          if (r.hourly_fc) ds.push({ type: 'line', label: t('forecast'), data: r.hourly_fc, borderColor: P.accent, borderDash: [5, 3], borderWidth: 1.8, pointRadius: 0, tension: .2, order: 1, yAxisID: 'y' });
          if (net.length) ds.push({ type: 'bar', label: t('mw'), data: net, backgroundColor: net.map(function (v) { return rgba(v < 0 ? P.buy : P.sell, .75); }), borderRadius: 2, order: 3, yAxisID: 'y2' });
          var o = baseOpts(P);
          o.plugins.tooltip.callbacks = { title: function (it) { return t('hr') + ' ' + it[0].label + ':00'; },
            label: function (it) { return it.dataset.type === 'bar' ? ' ' + it.raw.toFixed(1) + ' MW' : ' ' + it.dataset.label + ': $' + (+it.raw).toFixed(1); } };
          o.scales.x = axis(P, { grid: { display: false }, ticks: { color: P.text2, font: { size: 10 }, maxRotation: 0, autoSkip: true } });
          o.scales.y = axis(P, { beginAtZero: true, ticks: { color: P.text2, font: { size: 10.5 }, callback: function (v) { return '$' + v; } } });
          o.scales.y2 = axis(P, { position: 'right', suggestedMin: -10, suggestedMax: 10, grid: { display: false }, ticks: { color: P.text2, font: { size: 10 } } });
          if (!detail) return;
          chart = new Chart(td.querySelector('canvas'), { data: { labels: HOURS, datasets: ds }, options: o });
          inst.charts.push(chart);
        }).catch(function () { td.innerHTML = '<span class="lv-muted">' + t('noHourly') + '</span>'; });
      };
      tr.addEventListener('click', toggle);
      tr.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } });
      body.appendChild(tr);
    });
    tb.appendChild(body); tw.appendChild(tb); card.appendChild(tw);
    return card;
  }

  function renderShadow(D) {
    var S = D.shadow; if (!S) return null;
    var card = h('div', { class: 'lv-card' });
    card.innerHTML = '<h3 class="lv-h">' + t('shT') + '</h3><p class="lv-sub">' + t('shSub').replace('{d}', esc(S.first_oos)) + '</p>';
    if (!S.n) { card.appendChild(h('div', { class: 'lv-empty' }, '<p>' + t('shWait').replace('{d}', esc(S.first_oos)) + '</p>')); return card; }
    var rows = S.rows.map(function (r) {
      var cap = r.capture == null ? '–' : (100 * r.capture).toFixed(1) + '%';
      var gap = r.name === 'D_weather' || r.diff == null ? '' : (r.diff >= 0 ? '+' : '') + (100 * r.diff).toFixed(1) + ' pp';
      return '<tr><td>' + esc(t('sh_' + r.name)) + '</td><td>' + cap + '</td><td>' + gap + '</td></tr>';
    }).join('');
    var tw = h('div', { class: 'lv-table-wrap' });
    tw.innerHTML = '<table class="lv-table"><thead><tr><th>' + esc(S.n + ' ' + t('shDays')) + '</th><th>' + t('c_cap') + '</th><th>' + t('shGap') + '</th></tr></thead><tbody>' + rows + '</tbody></table>';
    card.appendChild(tw);
    return card;
  }

  // ------------------------------------------------------------------ render / API
  function render(inst) {
    inst.charts.forEach(function (c) { c.destroy(); }); inst.charts = []; inst.after = [];
    var el = inst.el; el.innerHTML = ''; el.classList.add('lv'); el.setAttribute('lang', curLang === 'zh' ? 'zh-CN' : 'en');
    if (inst.error) { el.appendChild(h('div', { class: 'lv-card lv-error' }, t('loadErr') + ' <span class="lv-muted">(' + esc(inst.error) + ')</span>')); return; }
    var D = inst.data; if (!D) return;
    var P = palette(el);
    el.appendChild(renderStrip(D));
    var top = h('div', { class: 'lv-top' }); top.appendChild(renderPlan(D, inst, P)); top.appendChild(renderKpis(D, P)); el.appendChild(top);
    var mid = h('div', { class: 'lv-mid' }); mid.appendChild(renderCum(D, inst, P)); mid.appendChild(renderCal(D)); el.appendChild(mid);
    el.appendChild(renderTable(D, inst, P));
    var sh = renderShadow(D); if (sh) el.appendChild(sh);
    if (inst.after.length) loadChart().then(function (Chart) {
      Chart.defaults.font.family = getComputedStyle(el).fontFamily;
      inst.after.forEach(function (f) { try { f(Chart); } catch (e) { console.error('[Live]', e); } });
    }).catch(function (e) { console.warn('[Live] charts unavailable:', e.message); });
  }

  var Live = {
    init: function (el, opts) {
      opts = opts || {};
      if (opts.lang) curLang = opts.lang === 'zh' ? 'zh' : 'en';
      var inst = { el: el, charts: [], after: [], data: opts.data || null, error: null };
      instances.push(inst);
      if (inst.data) { render(inst); return Promise.resolve(inst.data); }
      el.classList.add('lv'); el.setAttribute('aria-busy', 'true');
      return fetch(opts.dataUrl || 'data/live.json', { cache: 'no-cache' })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function (d) { inst.data = d; el.removeAttribute('aria-busy'); render(inst); return d; })
        .catch(function (e) { inst.error = e.message; el.removeAttribute('aria-busy'); render(inst); });
    },
    setLang: function (lang) { curLang = lang === 'zh' ? 'zh' : 'en'; instances.forEach(render); },
    refresh: function () { instances.forEach(render); }
  };
  if (window.matchMedia) {
    var mq = window.matchMedia('(prefers-color-scheme: dark)');
    (mq.addEventListener ? mq.addEventListener.bind(mq, 'change') : mq.addListener.bind(mq))(function () { Live.refresh(); });
  }
  window.Live = Live;
})();
