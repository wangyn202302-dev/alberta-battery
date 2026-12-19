/* "Size your own battery" simulator.
 * Usage:  <div id="sizer"></div>
 *         Sizer.init(document.getElementById('sizer'), {lang: 'en', dataUrl: 'data/sizer.json'})
 *         Sizer.setLang('zh')
 * Needs Chart.js 4 (global `Chart`). Data from build_sizer_data.py.
 */
(function () {
  'use strict';

  function md(iso, lang) {       // '2026-12-17' -> 'Dec 17' / '12月17日'
    var m = +iso.slice(5, 7), d = +iso.slice(8, 10);
    return lang === 'zh' ? m + '月' + d + '日' : T.en.months[m - 1] + ' ' + d;
  }
  var T = {
    en: {
      title: 'Size your own battery',
      sub: 'Drag the sliders — every number is an exact LP result on real Alberta pool prices.',
      year: 'Price year',
      power: 'Power', duration: 'Duration', eff: 'Round-trip efficiency', wear: 'Wear cost',
      energyHint: function (e) { return '= ' + e + ' MWh of storage'; },
      effHint: 'Share of charged energy you get back',
      wearHint: 'Charged per MWh discharged (cell degradation)',
      pf: 'Perfect-foresight profit',
      pfNote: function (y, d, ann) { return md(y.first, 'en') + ' – ' + md(y.last, 'en') + ' · ' + d + ' days' + (ann ? ' · ≈ ' + ann + '/yr' : ''); },
      real: 'Realistic estimate',
      realNote: function (r) { return '× ' + Math.round(r * 100) + '% champion capture ratio'; },
      perMW: 'Per MW', perMWh: 'Per MWh', cycles: 'Cycles / year',
      perMWNote: 'of power', perMWhNote: 'of storage', cyclesNote: 'full charge–discharge',
      chartDur: function (p) { return 'Profit vs duration at ' + p + ' MW'; },
      chartMonth: 'Monthly profit',
      profit: 'Profit', hours: 'h',
      insUp: function (h, h2, x) { return 'Doubling storage from ' + h + ' h to ' + h2 + ' h adds only ' + x + '% profit — most of the money sits in the top few hours of each day.'; },
      insDown: function (h, h2, x) { return 'Halving storage to ' + h2 + ' h would still keep ' + x + '% of the profit — the extra hours earn less and less.'; },
      insWear: function (w) { return 'At ' + w + ' CAD/MWh wear the battery skips shallow price swings — it only cycles when the spread pays for the damage.'; },
      note: function (r25, r26) {
        return 'Assumptions: a small battery is a price-taker (it does not move pool prices), so profit scales linearly with power. ' +
          'Each day is solved as a separate linear program with full knowledge of that day\'s 24 prices, starting and ending half full — an upper bound no real strategy reaches. ' +
          'The realistic estimate multiplies it by the share our best forecast-driven strategy actually captured in the 10 MW / 20 MWh study (' +
          Math.round(r25 * 1000) / 10 + '% in 2025, ' + Math.round(r26 * 1000) / 10 + '% in 2026); for other sizes it is only a rough guide. ' +
          'Between grid points values are linearly interpolated. Days with missing price data are excluded.';
      },
      months: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
      loading: 'Loading price data…', error: 'Could not load simulator data.'
    },
    zh: {
      title: '自己设计一块电池',
      sub: '拖动滑块——每个数字都是用阿尔伯塔真实电价精确求解线性规划得出的。',
      year: '电价年份',
      power: '功率', duration: '时长', eff: '往返效率', wear: '损耗成本',
      energyHint: function (e) { return '= ' + e + ' MWh 储能容量'; },
      effHint: '充进去的电能拿回来多少',
      wearHint: '每放 1 MWh 电计入的电芯老化成本',
      pf: '完美预知利润',
      pfNote: function (y, d, ann) { return md(y.first, 'zh') + '至' + md(y.last, 'zh') + ' · ' + d + ' 天' + (ann ? ' · 折合全年约 ' + ann : ''); },
      real: '现实策略估计',
      realNote: function (r) { return '× 冠军策略捕获率 ' + Math.round(r * 100) + '%'; },
      perMW: '每 MW', perMWh: '每 MWh', cycles: '年循环次数',
      perMWNote: '功率', perMWhNote: '储能容量', cyclesNote: '完整充放一次',
      chartDur: function (p) { return p + ' MW 时利润随时长变化'; },
      chartMonth: '每月利润',
      profit: '利润', hours: '小时',
      insUp: function (h, h2, x) { return '储能从 ' + h + ' 小时加到 ' + h2 + ' 小时（翻倍），利润只多 ' + x + '%——钱主要集中在每天最贵的那几个小时。'; },
      insDown: function (h, h2, x) { return '储能减半到 ' + h2 + ' 小时，仍能保留 ' + x + '% 的利润——多出来的时长越来越不赚钱。'; },
      insWear: function (w) { return '损耗成本 ' + w + ' 加元/MWh 时，电池会放过小的价差——只有价差够抵老化成本才充放。'; },
      note: function (r25, r26) {
        return '假设：小电池是价格接受者（不影响电价），所以利润与功率成正比。' +
          '每天单独求解一个线性规划，事先知道当天 24 小时电价，每天从半满开始、回到半满结束——这是任何真实策略都达不到的上限。' +
          '现实估计 = 上限 × 我们最好的预测驱动策略在 10 MW / 20 MWh 研究中实际拿到的比例（2025 年 ' +
          Math.round(r25 * 1000) / 10 + '%，2026 年 ' + Math.round(r26 * 1000) / 10 + '%）；换成其他尺寸只能当粗略参考。' +
          '网格点之间做线性插值；电价数据缺失的日子不计入。';
      },
      months: ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月'],
      loading: '正在加载电价数据…', error: '模拟器数据加载失败。'
    }
  };

  var S = { lang: 'en', el: null, data: null, year: null, power: 10, dur: 2, rt: 0.85, wear: 2, charts: {}, raf: 0 };

  // ------------------------------------------------------------ interpolation
  function bracket(grid, x) {
    if (x <= grid[0]) return [0, 0, 0];
    var n = grid.length - 1;
    if (x >= grid[n]) return [n, n, 0];
    for (var i = 0; i < n; i++) {
      if (x <= grid[i + 1]) return [i, i + 1, (x - grid[i]) / (grid[i + 1] - grid[i])];
    }
    return [n, n, 0];
  }
  // monthly arrays (per 1 MW) at (h, rt, w), trilinear
  function monthly(key, year, h, rt, w) {
    var d = S.data, A = d[key][year];
    var bh = bracket(d.durations, h), br = bracket(d.round_trips, rt), bw = bracket(d.wears, w);
    var nm = A[0][0][0].length, out = new Array(nm).fill(0);
    for (var a = 0; a < 2; a++) {
      var wh = a ? bh[2] : 1 - bh[2]; if (!wh) continue;
      for (var b = 0; b < 2; b++) {
        var wr = b ? br[2] : 1 - br[2]; if (!wr) continue;
        for (var c = 0; c < 2; c++) {
          var ww = c ? bw[2] : 1 - bw[2]; if (!ww) continue;
          var arr = A[bh[a]][br[b]][bw[c]], k = wh * wr * ww;
          for (var m = 0; m < nm; m++) out[m] += k * arr[m];
        }
      }
    }
    return out;
  }
  function sum(a) { var s = 0; for (var i = 0; i < a.length; i++) s += a[i]; return s; }
  function totalAt(h) { return S.power * sum(monthly('profit', S.year, h, S.rt, S.wear)); }

  // ------------------------------------------------------------ formatting
  function money(v) {
    var neg = v < 0; v = Math.abs(v);
    var s;
    if (S.lang === 'zh') {
      if (v >= 1e8) s = (v / 1e8).toFixed(2) + ' 亿';
      else if (v >= 1e4) s = (v / 1e4).toFixed(v >= 1e6 ? 0 : 1) + ' 万';
      else s = Math.round(v).toLocaleString('zh-CN');
      s += ' 加元';
    } else {
      if (v >= 1e6) s = 'C$' + (v / 1e6).toFixed(2) + 'M';
      else if (v >= 1e4) s = 'C$' + Math.round(v / 1e3) + 'k';
      else s = 'C$' + Math.round(v).toLocaleString('en-CA');
    }
    return (neg ? '−' : '') + s;
  }
  function moneyAxis(v) {          // short tick labels
    if (S.lang === 'zh') return v >= 1e4 ? +(v / 1e4).toFixed(1) + '万' : String(Math.round(v));
    return v >= 1e6 ? 'C$' + +(v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? 'C$' + Math.round(v / 1e3) + 'k' : 'C$' + Math.round(v);
  }
  function fmtH(h) { return (Math.round(h * 10) / 10).toString(); }

  // ------------------------------------------------------------ DOM
  function h(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  function slider(id, min, max, step, val) {
    var f = h('div', 'sz-field');
    f.innerHTML = '<label for="sz-' + id + '"><span data-t="' + id + '"></span><output id="sz-' + id + '-o"></output></label>' +
      '<input type="range" id="sz-' + id + '" min="' + min + '" max="' + max + '" step="' + step + '" value="' + val + '">' +
      '<span class="sz-hint" id="sz-' + id + '-h"></span>';
    return f;
  }

  function build() {
    var el = S.el;
    el.innerHTML = '';
    el.classList.add('sz');
    var head = h('div', 'sz-head');
    head.innerHTML = '<div><h3 class="sz-title" data-t="title"></h3><p class="sz-sub" data-t="sub"></p></div>';
    var seg = h('div', 'sz-seg'); seg.setAttribute('role', 'group');
    Object.keys(S.data.years).forEach(function (y) {
      var b = h('button', null, y); b.type = 'button'; b.dataset.year = y;
      b.addEventListener('click', function () { S.year = y; schedule(); });
      seg.appendChild(b);
    });
    head.appendChild(seg);
    el.appendChild(head);

    var grid = h('div', 'sz-grid');
    var ctr = h('div', 'sz-card sz-controls');
    ctr.appendChild(slider('power', 2, 50, 1, S.power));
    ctr.appendChild(slider('duration', 1, 8, 0.5, S.dur));
    ctr.appendChild(slider('eff', 70, 95, 1, Math.round(S.rt * 100)));
    ctr.appendChild(slider('wear', 0, 10, 0.5, S.wear));
    grid.appendChild(ctr);

    var out = h('div', 'sz-out');
    var k = h('div', 'sz-kpis');
    k.innerHTML =
      kpi('pf', 'sz-hero sz-pf') + kpi('real', 'sz-hero sz-real') +
      kpi('perMW', '') + kpi('perMWh', '') + kpi('cycles', '') + kpi('energy', '');
    out.appendChild(k);
    out.appendChild(h('div', 'sz-insight', '<span id="sz-insight"></span>'));
    var ch = h('div', 'sz-charts');
    ch.innerHTML =
      '<div class="sz-card sz-chart"><h4 id="sz-c1-t"></h4><div class="sz-canvas"><canvas id="sz-c1"></canvas></div></div>' +
      '<div class="sz-card sz-chart"><h4 data-t="chartMonth"></h4><div class="sz-canvas"><canvas id="sz-c2"></canvas></div></div>';
    out.appendChild(ch);
    grid.appendChild(out);
    el.appendChild(grid);
    el.appendChild(h('p', 'sz-note', '<span id="sz-note"></span>'));

    ['power', 'duration', 'eff', 'wear'].forEach(function (id) {
      q('#sz-' + id).addEventListener('input', function (e) {
        var v = parseFloat(e.target.value);
        if (id === 'power') S.power = v;
        else if (id === 'duration') S.dur = v;
        else if (id === 'eff') S.rt = v / 100;
        else S.wear = v;
        schedule();
      });
    });
    makeCharts();
  }
  function kpi(id, cls) {
    return '<div class="sz-kpi ' + cls + '"><div class="sz-kpi-label" id="sz-k-' + id + '-l"></div>' +
      '<div class="sz-kpi-val" id="sz-k-' + id + '"></div><div class="sz-kpi-note" id="sz-k-' + id + '-n"></div></div>';
  }
  function q(sel) { return S.el.querySelector(sel); }
  function set(sel, txt) { var e = q(sel); if (e) e.textContent = txt; }

  // ------------------------------------------------------------ charts
  function cssVar(name, fb) {
    var v = getComputedStyle(S.el).getPropertyValue(name).trim();
    return v || fb;
  }
  function colors() {
    return {
      text2: cssVar('--sz-text-2', '#9aa3b2'), border: cssVar('--sz-border', '#2a2f3a'),
      sell: cssVar('--sz-sell', '#f0a13a'), buy: cssVar('--sz-buy', '#2bb3c0'),
      accent: cssVar('--sz-accent', '#7aa2ff'), surface: cssVar('--sz-surface', '#171a21'),
      text: cssVar('--sz-text', '#e8eaf0')
    };
  }
  var DURS = []; for (var d = 1; d <= 8.001; d += 0.5) DURS.push(d);

  function makeCharts() {
    if (typeof Chart === 'undefined') return;
    var c = colors();
    var axis = function (title) {
      return {
        grid: { color: c.border, drawTicks: false }, border: { display: false },
        ticks: { color: c.text2, padding: 6, font: { size: 11 } },
        title: title ? { display: true, text: title, color: c.text2, font: { size: 11 } } : { display: false }
      };
    };
    var tip = { backgroundColor: c.surface, titleColor: c.text, bodyColor: c.text, borderColor: c.border, borderWidth: 1, displayColors: false };
    S.charts.dur = new Chart(q('#sz-c1'), {
      type: 'line',
      data: { labels: DURS, datasets: [{ data: [], borderColor: c.sell, backgroundColor: c.sell, borderWidth: 2.5, tension: 0.25, fill: false,
        pointRadius: [], pointBackgroundColor: [], pointBorderColor: c.sell, pointBorderWidth: 2 }] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: 'index', intersect: false },
        scales: {
          x: Object.assign(axis(''), { type: 'linear', min: 1, max: 8, ticks: { color: c.text2, stepSize: 1, font: { size: 11 }, callback: function (v) { return v + ' h'; } } }),
          y: Object.assign(axis(''), { beginAtZero: true, ticks: { color: c.text2, font: { size: 11 }, maxTicksLimit: 5, callback: function (v) { return moneyAxis(v); } } })
        },
        plugins: { legend: { display: false }, tooltip: Object.assign({}, tip, {
          callbacks: { title: function (i) { return fmtH(i[0].parsed.x) + ' h · ' + fmtH(i[0].parsed.x * S.power) + ' MWh'; },
                       label: function (i) { return money(i.parsed.y); } } }) }
      }
    });
    S.charts.mon = new Chart(q('#sz-c2'), {
      type: 'bar',
      data: { labels: [], datasets: [{ data: [], backgroundColor: c.sell, borderRadius: 4, maxBarThickness: 28 },
                                     { data: [], backgroundColor: c.buy, borderRadius: 4, maxBarThickness: 28 }] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        scales: {
          x: Object.assign(axis(''), { stacked: false, grid: { display: false }, ticks: { color: c.text2, font: { size: 10 }, autoSkip: true, maxRotation: 0 } }),
          y: Object.assign(axis(''), { beginAtZero: true, ticks: { color: c.text2, font: { size: 11 }, maxTicksLimit: 5, callback: function (v) { return moneyAxis(v); } } })
        },
        plugins: { legend: { display: true, position: 'bottom', labels: { color: c.text2, boxWidth: 10, boxHeight: 10, font: { size: 11 } } },
          tooltip: Object.assign({}, tip, { displayColors: true, callbacks: { label: function (i) { return i.dataset.label + ': ' + money(i.parsed.y); } } }) }
      }
    });
  }

  // ------------------------------------------------------------ render
  function schedule() {
    if (S.raf) return;
    S.raf = requestAnimationFrame(function () { S.raf = 0; render(); });
  }

  function render() {
    if (!S.data) return;
    var t = T[S.lang], y = S.data.years[S.year];
    var days = sum(y.days);
    var prof1 = monthly('profit', S.year, S.dur, S.rt, S.wear);
    var en1 = monthly('energy', S.year, S.dur, S.rt, S.wear);
    var total = S.power * sum(prof1);
    var energyMWh = S.power * S.dur;
    var cap = S.data.capture[S.year] || 0;
    var ann = days < 360 ? money(total / days * 365) : '';
    var cycles = sum(en1) / S.dur * 365 / days;

    // slider readouts
    set('#sz-power-o', S.power + ' MW');
    set('#sz-duration-o', fmtH(S.dur) + ' h');
    set('#sz-duration-h', t.energyHint(fmtH(energyMWh)));
    set('#sz-eff-o', Math.round(S.rt * 100) + '%');
    set('#sz-eff-h', t.effHint);
    set('#sz-wear-o', S.wear.toFixed(1) + (S.lang === 'zh' ? ' 加元/MWh' : ' CAD/MWh'));
    set('#sz-wear-h', t.wearHint);
    S.el.querySelectorAll('input[type=range]').forEach(function (r) {
      r.style.setProperty('--p', ((r.value - r.min) / (r.max - r.min) * 100) + '%');
    });
    S.el.querySelectorAll('.sz-seg button').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.year === S.year ? 'true' : 'false'); });

    // KPIs
    set('#sz-k-pf', money(total)); set('#sz-k-pf-n', t.pfNote(y, days, ann));
    set('#sz-k-real', money(total * cap)); set('#sz-k-real-n', t.realNote(cap));
    set('#sz-k-perMW', money(total / S.power)); set('#sz-k-perMW-n', t.perMWNote);
    set('#sz-k-perMWh', money(total / energyMWh)); set('#sz-k-perMWh-n', t.perMWhNote);
    set('#sz-k-cycles', Math.round(cycles).toString()); set('#sz-k-cycles-n', t.cyclesNote);
    set('#sz-k-energy', fmtH(energyMWh) + ' MWh'); set('#sz-k-energy-n', S.power + ' MW × ' + fmtH(S.dur) + ' h');

    // insight
    var ins;
    if (S.wear >= 7 && S.dur <= 4) ins = t.insWear(S.wear.toFixed(S.wear % 1 ? 1 : 0));
    else if (S.dur <= 4) {
      var h2 = S.dur * 2, up = (totalAt(h2) / total - 1) * 100;
      ins = t.insUp(fmtH(S.dur), fmtH(h2), up.toFixed(0));
    } else {
      var hh = S.dur / 2, keep = totalAt(hh) / total * 100;
      ins = t.insDown(fmtH(S.dur), fmtH(hh), keep.toFixed(0));
    }
    set('#sz-insight', ins);

    // charts
    var c = S.charts;
    if (c.dur) {
      var ds = c.dur.data.datasets[0], pts = [], rad = [], bg = [];
      var col = colors();
      DURS.forEach(function (d) {
        var cur = Math.abs(d - S.dur) < 1e-9;
        pts.push({ x: d, y: totalAt(d) }); rad.push(cur ? 7 : 0); bg.push(cur ? col.text : col.sell);
      });
      ds.data = pts; ds.pointRadius = rad; ds.pointBackgroundColor = bg; ds.pointHoverRadius = rad.map(function (r) { return r ? 8 : 4; });
      c.dur.update('none');
    }
    set('#sz-c1-t', t.chartDur(S.power));
    if (c.mon) {
      c.mon.data.labels = y.months.map(function (m) { return t.months[m - 1]; });
      c.mon.data.datasets[0].data = prof1.map(function (v) { return v * S.power; });
      c.mon.data.datasets[0].label = t.pf;
      c.mon.data.datasets[1].data = prof1.map(function (v) { return v * S.power * cap; });
      c.mon.data.datasets[1].label = t.real;
      c.mon.update('none');
    }
  }

  function applyText() {
    var t = T[S.lang];
    S.el.querySelectorAll('[data-t]').forEach(function (e) {
      var v = t[e.dataset.t]; if (typeof v === 'string') e.textContent = v;
    });
    set('#sz-k-pf-l', t.pf); set('#sz-k-real-l', t.real); set('#sz-k-perMW-l', t.perMW);
    set('#sz-k-perMWh-l', t.perMWh); set('#sz-k-cycles-l', t.cycles);
    set('#sz-k-energy-l', S.lang === 'zh' ? '储能容量' : 'Storage');
    set('#sz-note', t.note(S.data.capture['2025'] || 0, S.data.capture['2026'] || 0));
    render();
  }

  // ------------------------------------------------------------ public API
  function init(el, opts) {
    opts = opts || {};
    if (typeof el === 'string') el = document.querySelector(el);
    S.el = el; S.lang = opts.lang === 'zh' ? 'zh' : 'en';
    el.classList.add('sz');
    el.innerHTML = '<div class="sz-loading">' + T[S.lang].loading + '</div>';
    var got = opts.data ? Promise.resolve(opts.data)
      : fetch(opts.dataUrl || 'data/sizer.json').then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
    return got.then(function (data) {
      S.data = data;
      var ys = Object.keys(data.years);
      S.year = opts.year && data.years[opts.year] ? String(opts.year) : ys[0];
      build(); applyText();
    }).catch(function (e) {
      el.innerHTML = '<div class="sz-loading">' + T[S.lang].error + '</div>';
      console.error('Sizer:', e);
    });
  }
  function setLang(lang) {
    S.lang = lang === 'zh' ? 'zh' : 'en';
    if (S.data && S.el) applyText();
  }
  function refreshTheme() {        // call after the host switches light/dark
    if (!S.data) return;
    Object.keys(S.charts).forEach(function (k) { S.charts[k].destroy(); });
    S.charts = {}; makeCharts(); render();
  }

  window.Sizer = { init: init, setLang: setLang, refreshTheme: refreshTheme };
})();
