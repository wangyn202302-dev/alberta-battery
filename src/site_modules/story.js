/* "One day in the life of the battery" — self-contained scrollytelling module.
 *
 *   <link rel="stylesheet" href="story.css">
 *   <div id="story"></div>
 *   <script src="story.js"></script>
 *   <script>Story.init(document.getElementById('story'), {lang: 'en', dataUrl: 'data/story.json'})</script>
 *
 * API: Story.init(el, {lang, dataUrl, data, ctaHref}) -> Promise
 *      Story.setLang('en'|'zh'), Story.goTo(step[, hour]), Story.destroy()
 * Testing: URL params ?step=1..7 (scrolls there) and &hour=0..23 (step 5 cursor).
 * No dependencies. All drawing is hand-written SVG; every frame is rendered from one
 * numeric "scene" object that is tweened between steps.
 */
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var N_STEPS = 7;

  // ------------------------------------------------------------------ text
  var T = {
    en: {
      kicker: 'One day in the life of the battery',
      date: '26 August 2026 · Alberta pool price',
      unitPrice: 'Price (CAD/MWh)', unitMW: 'Battery (MW)', unitSOC: 'Stored energy (MWh)',
      sell: 'sell', buy: 'buy',
      lg: { price: 'Actual price', fc: 'Night-before forecast', corr: 'Forecast, corrected now',
            pf: 'Perfect foresight', ch: 'Champion (executed)', plan: 'Champion plan (now)',
            pfghost: 'Perfect foresight (ghost)' },
      money: { pf: 'Perfect-foresight profit', ch: 'Champion profit, so far', res: 'Champion profit · capture' },
      ann: { night: 'Night: 0 $/MWh', peak: '18:00 · 973 $/MWh', fcpeak: 'Forecast: 162, at 19:00',
             pfbuy: 'buy at ~0 $', pfsell: 'sell into the spike', cap: '10 MW power cap',
             full: 'tank full · 20 MWh', eff: '10 MWh bought → 8.5 MWh sold back',
             miss: 'filled up at 9.9 $', hit: 'sold 18:00 + 19:00' },
      sum: { title: 'Share of perfect-foresight profit captured · 2026', pf: 'Perfect foresight',
             ch: 'Champion (rolling MPC + correction)', fx: 'Fixed clock' },
      scrub: { play: 'Play', pause: 'Pause', replay: 'Replay', hour: 'Hour' },
      readout: function (o) {
        var s = '<b>' + o.hh + '</b> · ';
        if (o.lastA == null) s += 'Start of day — only the night-before forecast is known. ';
        else s += 'Last hour cost <b>' + o.lastA + '</b> $; the forecast had said ' + o.lastF + ' $' +
          (o.factor > 1.15 ? ' → rest of the forecast <b>raised ×' + o.factor.toFixed(1) + '</b>. '
            : o.factor < 0.87 ? ' → rest of the forecast <b>lowered ×' + o.factor.toFixed(2) + '</b>. ' : '. ');
        s += 'Now: <b>' + o.now + '</b>. Plan: ' + o.plan + '.';
        return s;
      },
      now: function (mw) { return mw > 0.05 ? 'sell ' + mw.toFixed(1) + ' MW' : mw < -0.05 ? 'buy ' + (-mw).toFixed(1) + ' MW' : 'wait'; },
      plan: function (sells, buys) {
        var a = [];
        if (sells.length) a.push('sell at ' + sells.join(', '));
        if (buys.length) a.push('buy at ' + buys.join(', '));
        return a.length ? a.join(' · ') : 'nothing more to do';
      },
      cta: 'Explore any day →',
      steps: [
        ['A calm night, a wild evening',
         '<p>This is 26 August 2026 in Alberta. Each point is the wholesale (pool) price for one hour. Through the night electricity was practically free: <b>0 CAD/MWh</b> for five hours in a row.</p><p>Then at 6 p.m. the price jumped to <b>973 CAD/MWh</b>, just under the market cap of 1,000. Almost all the money a battery could make this day sits in those two or three evening hours.</p>'],
        ['What we knew the night before',
         '<p>The dashed line is our forecast, made the evening before from the next day’s weather forecast. It did see an evening bump — but it topped out at <b>162</b>, six times too low, and it put the peak at <b>7 p.m.</b> instead of 6 p.m.</p><p>Remember that one-hour miss. It matters more than the size of the miss.</p>'],
        ['If we had known everything',
         '<p>Suppose someone handed us the real prices in advance. The best plan is then a small <b>linear program</b>: pick how much to charge or discharge each hour to maximise revenue − purchases − wear.</p><p>It buys at ~0 CAD in the small hours (<span class="story-k story-k--buy">teal bars down</span>), sits full all afternoon, and sells into the 6 and 7 p.m. spike (<span class="story-k story-k--sell">amber bars up</span>). Profit: <b>15,582 CAD</b>. No real strategy can beat this number — it is the ceiling.</p>'],
        ['The physics says no',
         '<p>Why not buy more and sell more? Three limits:</p><ul><li><b>Power:</b> at most 10 MW in or out — the bars stop at the dashed lines.</li><li><b>Tank:</b> 20 MWh — stored energy is flat at the ceiling from 5 a.m. to 6 p.m.</li><li><b>Losses:</b> 92% on the way in, 92% on the way out, so only about <b>85%</b> comes back.</li></ul><p>That is why the second selling hour is 8.4 MW, not 10: after one full hour the tank holds only 9.1 MWh. The day must also end where it began, at 10 MWh.</p>'],
        ['The real thing: plan, act, re-plan',
         '<p>The champion strategy cannot see the future. At the start of <b>every hour</b> it checks how wrong the forecast was in the hour that just ended, shifts the rest of today’s forecast by that surprise (strongly for the next hour, fading later), solves the same linear program again, and carries out only the <b>first hour</b> of the new plan.</p><p>Watch <b>17:00</b>: the last hour cost 161 $ when the forecast said 56 — the forecast is lifted, but the plan still sells at 19:00. At <b>18:00</b> the price has hit 607: the corrected forecast now spikes right away, and the sale moves one hour earlier.</p>'],
        ['98.9% of the ceiling',
         '<p>The champion made <b>15,409 CAD</b>, which is <b>98.9%</b> of perfect foresight. Following the night-before plan blindly would have sold at 7 and 8 p.m. and made only <b>7,447 CAD</b> (48%). Re-planning every hour turned an hour-late forecast into an on-time sale.</p><p>The missing 173 CAD: at midnight it had no idea the night would be free, so it filled up at 9.9 $ — while the perfect plan sold a little then and bought back at 0.</p>'],
        ['One day is not a year',
         '<p>Over all of <b>2026</b> — a year kept out of every tuning decision — the champion captured <b>61.7%</b> of the perfect-foresight profit. A fixed clock (charge at the usually-cheap hours, sell at the usually-expensive ones) captured <b>25.7%</b>.</p><p>Bad days happen too. On 28 May the price sat near the cap for eight hours; the champion bought at 983 $ expecting even more, still had to refill at night, and ended the day at <b>−3,046 CAD</b>.</p>']
      ]
    },
    zh: {
      kicker: '电池的一天',
      date: '2026 年 8 月 26 日 · 阿尔伯塔电价',
      unitPrice: '电价（加元/MWh）', unitMW: '充放电功率（MW）', unitSOC: '电池里的电（MWh）',
      sell: '放电卖', buy: '充电买',
      lg: { price: '真实电价', fc: '前一晚的预测', corr: '此刻修正后的预测',
            pf: '完美预知', ch: '冠军策略（已执行）', plan: '冠军策略（当前计划）',
            pfghost: '完美预知（对照）' },
      money: { pf: '完美预知的利润', ch: '冠军策略到目前的利润', res: '冠军利润 · 拿到的比例' },
      ann: { night: '夜里：0 加元', peak: '18 点 · 973 加元', fcpeak: '预测：最高 162，在 19 点',
             pfbuy: '0 元时充电', pfsell: '高峰时卖出', cap: '功率上限 10 MW',
             full: '充满了 · 20 MWh', eff: '买进 10 MWh → 只能卖出 8.5 MWh',
             miss: '半夜 9.9 元就充了', hit: '18、19 点卖出' },
      sum: { title: '2026 年全年：拿到了完美预知利润的多少', pf: '完美预知',
             ch: '冠军（滚动 MPC + 日内修正）', fx: '固定时钟' },
      scrub: { play: '播放', pause: '暂停', replay: '重放', hour: '小时' },
      readout: function (o) {
        var s = '<b>' + o.hh + '</b> · ';
        if (o.lastA == null) s += '一天刚开始，手里只有前一晚的预测。';
        else s += '上一小时实际 <b>' + o.lastA + '</b> 元，预测说的是 ' + o.lastF + ' 元' +
          (o.factor > 1.15 ? '，于是把后面的预测<b>整体抬高到 ×' + o.factor.toFixed(1) + '</b>。'
            : o.factor < 0.87 ? '，于是把后面的预测<b>压低到 ×' + o.factor.toFixed(2) + '</b>。' : '。');
        s += '现在：<b>' + o.now + '</b>。计划：' + o.plan + '。';
        return s;
      },
      now: function (mw) { return mw > 0.05 ? '放电 ' + mw.toFixed(1) + ' MW' : mw < -0.05 ? '充电 ' + (-mw).toFixed(1) + ' MW' : '等着'; },
      plan: function (sells, buys) {
        var a = [];
        if (sells.length) a.push(sells.join('、') + ' 卖');
        if (buys.length) a.push(buys.join('、') + ' 买');
        return a.length ? a.join('；') : '今天没别的事了';
      },
      cta: '去看任意一天 →',
      steps: [
        ['平静的夜晚，疯狂的傍晚',
         '<p>这是 2026 年 8 月 26 日阿尔伯塔的批发电价，每个点代表一个小时。夜里电几乎不要钱，连着五个小时都是 <b>0 加元/MWh</b>。</p><p>到了傍晚 6 点，价格一下冲到 <b>973</b>，离市场上限 1000 只差一点。这一天电池能赚的钱，几乎全集中在傍晚这两三个小时里。</p>'],
        ['前一天晚上我们知道什么',
         '<p>虚线是前一天晚上做的预测，用的是第二天的天气预报。它确实看出傍晚会涨，但最高只到 <b>162</b>，比真实的低了六倍；而且它以为高峰在<b>晚上 7 点</b>，实际是 6 点。</p><p>先记住这“晚了一小时”。后面会看到，它比“低了六倍”更要命。</p>'],
        ['如果什么都提前知道',
         '<p>假设有人提前把真实电价告诉我们。这时最好的做法可以用一个<b>线性规划</b>算出来：每个小时决定充多少、放多少，让“卖电收入 − 买电花费 − 损耗”最大。</p><p>它在凌晨电价接近 0 的时候充电（<span class="story-k story-k--buy">向下的青色柱</span>），整个下午满电等着，傍晚 6 点、7 点把电卖掉（<span class="story-k story-k--sell">向上的橙色柱</span>）。这一天最多赚 <b>15,582 加元</b>。这是天花板，任何真实策略都超不过它。</p>'],
        ['物理限制',
         '<p>为什么不多买点、多卖点？因为有三条限制：</p><ul><li><b>功率：</b>每小时最多充或放 10 MW，柱子顶到虚线就停了。</li><li><b>容量：</b>最多存 20 MWh，从早上 5 点到傍晚 6 点电量一直顶在上限。</li><li><b>损耗：</b>充进去剩 92%，放出来再剩 92%，买 10 MWh 最后只能卖出大约 <b>8.5 MWh</b>（约 85%）。</li></ul><p>所以第二个卖电小时只有 8.4 MW，不是 10：满放一小时后，电池里只剩 9.1 MWh 了。另外每天结束时电量必须回到开始的 10 MWh。</p>'],
        ['真实情况：边走边改计划',
         '<p>冠军策略看不到未来。它在<b>每个小时开始时</b>做三件事：先看刚过去这一小时预测错了多少；再按这个误差把今天剩下的预测整体挪一挪（下一小时挪得多，越往后挪得越少）；然后重新解一遍同样的线性规划，但只执行新计划的<b>第一个小时</b>。</p><p>注意 <b>17 点</b>：上一小时实际 161 元，预测只说 56，预测被抬高了，但计划还是 19 点卖。到了 <b>18 点</b>，上一小时已经 607 元，修正后的预测显示高峰就在眼前，于是卖电提前了一小时。</p>'],
        ['拿到了天花板的 98.9%',
         '<p>冠军策略这天赚了 <b>15,409 加元</b>，是完美预知的 <b>98.9%</b>。如果死守前一晚的计划，会在晚上 7 点、8 点才卖，只能赚 <b>7,447 加元</b>（48%）。每小时重新规划，把一个“晚了一小时”的预测，变成了一次准时的卖出。</p><p>少掉的 173 元在哪？半夜它不知道后面会有 0 元的电，就在 9.9 元时先充满了；而完美预知是先卖一点，再等 0 元时买回来。</p>'],
        ['一天说明不了一年',
         '<p>看整个 <b>2026 年</b>（这一年完全没参与任何调参），冠军策略平均拿到了完美预知利润的 <b>61.7%</b>。固定时钟（每天在平时便宜的钟点充、平时贵的钟点卖）只拿到 <b>25.7%</b>。</p><p>当然也有很糟的日子。5 月 28 日电价连续八个小时贴着上限，冠军策略在 983 元买了电，指望更高，结果晚上还得把电补回去，这一天亏了 <b>3,046 加元</b>。</p>']
      ]
    }
  };

  // ------------------------------------------------------------------ helpers
  function el(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function h(tag, cls, parent, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    if (parent) parent.appendChild(e);
    return e;
  }
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function zeros(n) { var a = []; for (var i = 0; i < n; i++) a.push(0); return a; }
  function fill(n, v) { var a = []; for (var i = 0; i < n; i++) a.push(v); return a; }
  function lerp(a, b, k) {
    if (typeof b === 'number') return (typeof a === 'number' ? a : b) + (b - (typeof a === 'number' ? a : b)) * k;
    if (Array.isArray(b)) return b.map(function (v, i) { return lerp(a ? a[i] : v, v, k); });
    if (b && typeof b === 'object') { var o = {}; for (var key in b) o[key] = lerp(a ? a[key] : undefined, b[key], k); return o; }
    return b;
  }
  function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
  function fmt(n) { return Math.round(n).toLocaleString('en-US'); }
  function hh(i) { return (i < 10 ? '0' : '') + i + ':00'; }

  // ------------------------------------------------------------------ module state
  var S = null;

  function baseScene() {
    return {
      split: 0, priceClip: 24, priceOp: 1, futureOp: 1, fcOp: 0, corrOp: 0, corr: zeros(24),
      pfBar: zeros(24), pfBarOp: 0, pfGhost: 0, chBar: zeros(24), chBarOp: 0, chClip: 24,
      planBar: zeros(24), planOp: 0,
      pfSoc: fill(25, 10), pfSocOp: 0, chSoc: fill(25, 10), chSocOp: 0, planSoc: fill(25, 10),
      capOp: 0, cursor: 0, cursorOp: 0, dayOp: 1, sumOp: 0, sumW: [0, 0, 0],
      money: 0, moneyOp: 0,
      ann: { night: 0, peak: 0, fcpeak: 0, pfbuy: 0, pfsell: 0, cap: 0, full: 0, eff: 0, miss: 0, hit: 0 }
    };
  }

  function sceneFor(step, hour) {
    var D = S.data, s = baseScene();
    if (step >= 1) { s.priceClip = 24; s.ann.night = 1; s.ann.peak = 1; }
    if (step === 2) { s.fcOp = 1; s.ann.fcpeak = 1; }
    if (step === 3 || step === 4) {
      s.split = 1; s.fcOp = 0; s.pfBar = D.pf.net.slice(); s.pfBarOp = 1; s.pfSoc = D.pf.soc.slice(); s.pfSocOp = 1;
      s.money = D.pf.profit; s.moneyOp = 1; s.ann.night = 0;
      s.ann.pfbuy = step === 3 ? 1 : 0; s.ann.pfsell = step === 3 ? 1 : 0;
    }
    if (step === 4) { s.capOp = 1; s.ann.cap = 1; s.ann.full = 1; s.ann.eff = 1; s.ann.peak = 0.35; }
    if (step === 5) {
      var H = D.hours[hour];
      s.split = 1; s.ann.night = 0; s.ann.peak = 0;
      s.priceClip = Math.max(0, hour - 0.48); s.futureOp = 0.16; s.fcOp = 0.45;
      s.corr = D.f.map(function (v, i) { return i < hour ? v : H.fc[i - hour]; }); s.corrOp = 1;
      s.chBar = D.ch.net.slice(); s.chBarOp = 1; s.chClip = hour; s.chSoc = D.ch.soc.slice(); s.chSocOp = 1;
      s.planBar = D.ch.net.map(function (v, i) { return i < hour ? 0 : H.plan[i - hour]; }); s.planOp = 1;
      s.planSoc = D.ch.soc.map(function (v, i) { return i < hour ? v : H.psoc[i - hour]; });
      s.cursor = hour; s.cursorOp = 1;
      s.money = hour > 0 ? D.ch.cash[hour - 1] : 0; s.moneyOp = 1;
      s.pfSoc = D.pf.soc.slice(); s.pfGhost = 0;
    }
    if (step === 6) {
      s.split = 1; s.ann.night = 0; s.ann.peak = 0;
      s.pfBar = D.pf.net.slice(); s.pfGhost = 1; s.pfSoc = D.pf.soc.slice(); s.pfSocOp = 0.5;
      s.chBar = D.ch.net.slice(); s.chBarOp = 1; s.chSoc = D.ch.soc.slice(); s.chSocOp = 1;
      s.money = D.ch.profit; s.moneyOp = 1; s.ann.miss = 1; s.ann.hit = 1;
    }
    if (step === 7) {
      s.split = 1; s.dayOp = 0; s.sumOp = 1; s.ann.night = 0; s.ann.peak = 0;
      s.chBar = D.ch.net.slice(); s.chSoc = D.ch.soc.slice();
      s.sumW = [D.year.perfect / 100, D.year.champion / 100, D.year.fixed_clock / 100];
    }
    return s;
  }

  // ------------------------------------------------------------------ DOM build
  function build(root) {
    root.classList.add('story');
    root.innerHTML = '';
    var g = h('div', 'story__graphic', root);
    var hud = h('div', 'story__hud', g);
    var head = h('div', 'story__head', hud);
    S.kicker = h('div', 'story__kicker', head);
    S.dateEl = h('div', 'story__date', head);
    var mon = h('div', 'story__money', hud);
    S.moneyLabel = h('div', 'story__money-label', mon);
    S.moneyVal = h('div', 'story__money-val', mon);
    S.legend = h('div', 'story__legend', g);
    var wrap = h('div', 'story__svgwrap', g);
    S.svg = el('svg', { class: 'story__svg', role: 'img' }, wrap);
    S.scrub = h('div', 'story__scrub', g);
    S.playBtn = h('button', 'story__play', S.scrub);
    S.playBtn.type = 'button';
    S.range = h('input', 'story__range', S.scrub);
    S.range.type = 'range'; S.range.min = 0; S.range.max = 23; S.range.step = 1; S.range.value = 0;
    S.readout = h('div', 'story__readout', g);
    S.readout.setAttribute('aria-live', 'polite');

    var steps = h('div', 'story__steps', root);
    S.stepEls = [];
    for (var i = 0; i < N_STEPS; i++) {
      var st = h('div', 'story__step', steps);
      st.setAttribute('data-step', i + 1);
      var card = h('div', 'story__card', st);
      h('div', 'story__num', card, String(i + 1) + ' / ' + N_STEPS);
      h('h3', 'story__title', card);
      h('div', 'story__body', card);
      if (i === N_STEPS - 1) {
        var a = h('a', 'story__cta', card);
        a.href = S.opts.ctaHref || '#data';
      }
      S.stepEls.push(st);
    }
    S.range.addEventListener('input', function () { stopPlay(); setHour(+S.range.value, 280); });
    S.playBtn.addEventListener('click', function () {
      if (S.playing) stopPlay(); else { if (S.hour >= 23) setHour(0, 0); startPlay(); }
    });
    buildSvg();
  }

  function buildSvg() {
    var svg = S.svg, E = {};
    var defs = el('defs', {}, svg);
    var uid = 'st' + Math.random().toString(36).slice(2, 7);
    E.clipP = el('rect', { x: 0, y: 0, width: 0, height: 0 }, el('clipPath', { id: uid + 'p' }, defs));
    E.clipC = el('rect', { x: 0, y: 0, width: 0, height: 0 }, el('clipPath', { id: uid + 'c' }, defs));
    E.day = el('g', { class: 'st-day' }, svg);
    E.grid = el('g', { class: 'st-grid' }, E.day);
    E.axes = el('g', { class: 'st-axes' }, E.day);
    // price panel
    E.priceArea = el('path', { class: 'st-price-area', 'clip-path': 'url(#' + uid + 'p)' }, E.day);
    E.priceFuture = el('path', { class: 'st-price st-price--future' }, E.day);
    E.price = el('path', { class: 'st-price', 'clip-path': 'url(#' + uid + 'p)' }, E.day);
    E.fc = el('path', { class: 'st-fc' }, E.day);
    E.corr = el('path', { class: 'st-corr' }, E.day);
    E.peakDot = el('circle', { class: 'st-peakdot', r: 4 }, E.day);
    // bars
    E.cap = el('g', { class: 'st-cap' }, E.day);
    E.capTop = el('line', { class: 'st-capline' }, E.cap);
    E.capBot = el('line', { class: 'st-capline' }, E.cap);
    E.capSoc = el('line', { class: 'st-capline' }, E.cap);
    E.zero = el('line', { class: 'st-zero' }, E.day);
    function bars(cls, clip) {
      var g = el('g', clip ? { class: cls, 'clip-path': 'url(#' + uid + 'c)' } : { class: cls }, E.day), a = [];
      for (var i = 0; i < 24; i++) a.push(el('rect', { rx: 1.5 }, g));
      return { g: g, r: a };
    }
    E.pfBars = bars('st-bars st-bars--pf');
    E.planBars = bars('st-bars st-bars--plan');
    E.chBars = bars('st-bars st-bars--ch', true);
    // soc
    E.pfSocArea = el('path', { class: 'st-soc-area' }, E.day);
    E.pfSoc = el('path', { class: 'st-soc st-soc--pf' }, E.day);
    E.chSocArea = el('path', { class: 'st-soc-area st-soc-area--ch', 'clip-path': 'url(#' + uid + 'c)' }, E.day);
    E.chSoc = el('path', { class: 'st-soc st-soc--ch', 'clip-path': 'url(#' + uid + 'c)' }, E.day);
    E.planSoc = el('path', { class: 'st-soc st-soc--plan' }, E.day);
    E.cursor = el('g', { class: 'st-cursor' }, E.day);
    E.cursorLine = el('line', {}, E.cursor);
    E.cursorLbl = el('text', { 'text-anchor': 'middle' }, E.cursor);
    E.panelLbls = [0, 1, 2].map(function () { return el('text', { class: 'st-panel-lbl' }, E.day); });
    E.ann = el('g', { class: 'st-ann' }, E.day);
    E.annEls = {};
    ['night', 'peak', 'fcpeak', 'pfbuy', 'pfsell', 'cap', 'full', 'eff', 'miss', 'hit'].forEach(function (k) {
      var g = el('g', {}, E.ann);
      E.annEls[k] = { g: g, line: el('line', {}, g), text: el('text', {}, g) };
    });
    // summary
    E.sum = el('g', { class: 'st-sum' }, svg);
    E.sumTitle = el('text', { class: 'st-sum-title' }, E.sum);
    E.sumRows = [0, 1, 2].map(function (i) {
      var g = el('g', { class: 'st-sum-row st-sum-row--' + i }, E.sum);
      return { g: g, track: el('rect', { class: 'st-sum-track', rx: 3 }, g), bar: el('rect', { class: 'st-sum-bar', rx: 3 }, g),
               lbl: el('text', { class: 'st-sum-lbl' }, g), val: el('text', { class: 'st-sum-val' }, g) };
    });
    S.E = E;
  }

  // ------------------------------------------------------------------ layout + draw
  function measure() {
    var r = S.svg.getBoundingClientRect();
    S.W = Math.max(280, r.width); S.H = Math.max(220, r.height);
    S.svg.setAttribute('viewBox', '0 0 ' + S.W + ' ' + S.H);
    S.narrow = S.W < 560;
  }

  function layout(split) {
    var L = S.narrow ? 38 : 50, R = S.narrow ? 8 : 14, top = 18, bot = 24;
    var W = S.W - L - R, Hi = S.H - top - bot;
    var gap = 16 * split;
    var hp = Hi * (1 - 0.56 * split) - gap;
    var ha = Hi * 0.30 * split;
    var hs = Hi - hp - ha - 2 * gap;
    var p = { y0: top, h: hp }, a = { y0: top + hp + gap, h: ha }, s = { y0: top + hp + gap + ha + gap, h: Math.max(0, hs) };
    return {
      L: L, W: W, p: p, a: a, s: s, bottom: S.H - bot,
      x: function (i) { return L + (i / 24) * W; },
      yp: function (v) { return p.y0 + p.h - (clamp(v, 0, 1050) / 1050) * p.h; },
      ya: function (v) { return a.y0 + a.h / 2 - (v / 11) * (a.h / 2); },
      ys: function (v) { return s.y0 + s.h - (v / 22) * s.h; }
    };
  }

  function linePath(vals, xf, yf, from, to) {
    var d = '';
    for (var i = from; i < to; i++) d += (i === from ? 'M' : 'L') + xf(i).toFixed(1) + ',' + yf(vals[i]).toFixed(1);
    return d;
  }

  function draw(sc) {
    var E = S.E, t = T[S.lang], Ly = layout(sc.split), x = Ly.x, D = S.data;
    var xc = function (i) { return x(i + 0.5); };
    E.day.style.opacity = sc.dayOp;
    E.day.style.display = sc.dayOp < 0.01 ? 'none' : '';
    // grid + axes (rebuilt each frame: cheap, ~20 nodes)
    E.grid.innerHTML = ''; E.axes.innerHTML = '';
    var stepH = S.narrow ? 6 : 3;
    for (var hr = 0; hr <= 24; hr += stepH) {
      el('line', { x1: x(hr), x2: x(hr), y1: Ly.p.y0, y2: Ly.bottom }, E.grid);
      var tx = el('text', { x: x(hr), y: Ly.bottom + 16, 'text-anchor': hr === 0 ? 'start' : hr === 24 ? 'end' : 'middle' }, E.axes);
      tx.textContent = hr === 24 ? '24:00' : hh(hr);
    }
    [0, 250, 500, 750, 1000].forEach(function (v) {
      if (Ly.p.h < 90 && v % 500) return;
      var y = Ly.yp(v);
      el('line', { x1: Ly.L, x2: Ly.L + Ly.W, y1: y, y2: y, class: 'st-hgrid' }, E.grid);
      var tx = el('text', { x: Ly.L - 6, y: y + 4, 'text-anchor': 'end' }, E.axes); tx.textContent = v;
    });
    if (sc.split > 0.02) {
      var op = clamp((sc.split - 0.3) / 0.7, 0, 1);
      [[10, '+10'], [0, '0'], [-10, '−10']].forEach(function (q) {
        var tx = el('text', { x: Ly.L - 6, y: Ly.ya(q[0]) + 4, 'text-anchor': 'end', style: 'opacity:' + op }, E.axes); tx.textContent = q[1];
      });
      [[0, '0'], [10, '10'], [20, '20']].forEach(function (q) {
        var tx = el('text', { x: Ly.L - 6, y: Ly.ys(q[0]) + 4, 'text-anchor': 'end', style: 'opacity:' + op }, E.axes); tx.textContent = q[1];
        el('line', { x1: Ly.L, x2: Ly.L + Ly.W, y1: Ly.ys(q[0]), y2: Ly.ys(q[0]), class: 'st-hgrid', style: 'opacity:' + op }, E.grid);
      });
      var sl = el('text', { x: Ly.L + Ly.W, y: Ly.ya(10) - 3, 'text-anchor': 'end', class: 'st-dir st-dir--sell', style: 'opacity:' + op }, E.axes);
      sl.textContent = '↑ ' + t.sell;
      var bl = el('text', { x: Ly.L + Ly.W, y: Ly.ya(-10) + 12, 'text-anchor': 'end', class: 'st-dir st-dir--buy', style: 'opacity:' + op }, E.axes);
      bl.textContent = '↓ ' + t.buy;
    }
    // panel labels
    var lb = [[t.unitPrice, Ly.p.y0 - 5, 1], [t.unitMW, Ly.a.y0 - 4, sc.split], [t.unitSOC, Ly.s.y0 - 4, sc.split]];
    lb.forEach(function (q, i) {
      var e = E.panelLbls[i]; e.textContent = q[0];
      e.setAttribute('x', Ly.L); e.setAttribute('y', q[1]); e.style.opacity = clamp((q[2] - 0.4) / 0.6, 0, 1);
    });
    // clips
    E.clipP.setAttribute('x', Ly.L - 4); E.clipP.setAttribute('y', 0);
    E.clipP.setAttribute('width', Math.max(0, x(sc.priceClip) - Ly.L + 4)); E.clipP.setAttribute('height', S.H);
    E.clipC.setAttribute('x', Ly.L - 4); E.clipC.setAttribute('y', 0);
    E.clipC.setAttribute('width', Math.max(0, x(sc.chClip) - Ly.L + 4)); E.clipC.setAttribute('height', S.H);
    // price
    var pd = linePath(D.p, xc, Ly.yp, 0, 24);
    E.price.setAttribute('d', pd); E.price.style.opacity = sc.priceOp;
    E.priceFuture.setAttribute('d', pd); E.priceFuture.style.opacity = sc.futureOp < 0.99 ? sc.futureOp : 0;
    E.priceArea.setAttribute('d', pd + 'L' + xc(23) + ',' + Ly.yp(0) + 'L' + xc(0) + ',' + Ly.yp(0) + 'Z');
    var pk = 18;
    E.peakDot.setAttribute('cx', xc(pk)); E.peakDot.setAttribute('cy', Ly.yp(D.p[pk]));
    E.peakDot.style.opacity = sc.priceClip > pk + 0.5 ? sc.ann.peak : 0;
    E.fc.setAttribute('d', linePath(D.f, xc, Ly.yp, 0, 24)); E.fc.style.opacity = sc.fcOp;
    var cf = Math.min(23, Math.round(sc.cursor));
    E.corr.setAttribute('d', linePath(sc.corr, xc, Ly.yp, cf, 24)); E.corr.style.opacity = sc.corrOp;
    // caps
    E.cap.style.opacity = sc.split > 0.02 ? 0.35 + 0.65 * sc.capOp : 0;
    E.cap.classList.toggle('is-hot', sc.capOp > 0.5);
    [[E.capTop, Ly.ya(10)], [E.capBot, Ly.ya(-10)], [E.capSoc, Ly.ys(20)]].forEach(function (q) {
      q[0].setAttribute('x1', Ly.L); q[0].setAttribute('x2', Ly.L + Ly.W); q[0].setAttribute('y1', q[1]); q[0].setAttribute('y2', q[1]);
    });
    E.zero.setAttribute('x1', Ly.L); E.zero.setAttribute('x2', Ly.L + Ly.W);
    E.zero.setAttribute('y1', Ly.ya(0)); E.zero.setAttribute('y2', Ly.ya(0));
    E.zero.style.opacity = sc.split;
    // bars
    var bw = Ly.W / 24, pad = Math.max(1, bw * 0.14);
    function setBars(B, vals, op, inset) {
      B.g.style.opacity = op * clamp(sc.split * 1.5 - 0.5, 0, 1);
      for (var i = 0; i < 24; i++) {
        var v = vals[i] || 0, y0 = Ly.ya(0), y1 = Ly.ya(v), r = B.r[i];
        var ins = inset || 0;
        r.setAttribute('x', x(i) + pad + ins); r.setAttribute('width', Math.max(0, bw - 2 * pad - 2 * ins));
        r.setAttribute('y', Math.min(y0, y1)); r.setAttribute('height', Math.max(0, Math.abs(y1 - y0)));
        r.setAttribute('class', v >= 0 ? 'is-sell' : 'is-buy');
      }
    }
    setBars(E.pfBars, sc.pfBar, Math.max(sc.pfBarOp, sc.pfGhost));
    E.pfBars.g.classList.toggle('is-ghost', sc.pfGhost > 0.5);
    setBars(E.chBars, sc.chBar, sc.chBarOp);
    setBars(E.planBars, sc.planBar, sc.planOp);
    for (var i = 0; i < 24; i++) E.planBars.r[i].style.display = i < cf ? 'none' : '';
    // soc
    var so = clamp(sc.split * 1.5 - 0.5, 0, 1);
    var sp = linePath(sc.pfSoc, x, Ly.ys, 0, 25);
    E.pfSoc.setAttribute('d', sp); E.pfSoc.style.opacity = sc.pfSocOp * so;
    E.pfSoc.classList.toggle('is-ghost', sc.pfGhost > 0.5);
    E.pfSocArea.setAttribute('d', sp + 'L' + x(24) + ',' + Ly.ys(0) + 'L' + x(0) + ',' + Ly.ys(0) + 'Z');
    E.pfSocArea.style.opacity = sc.pfGhost > 0.5 ? 0 : sc.pfSocOp * so;
    var cs = linePath(sc.chSoc, x, Ly.ys, 0, 25);
    E.chSoc.setAttribute('d', cs); E.chSoc.style.opacity = sc.chSocOp * so;
    E.chSocArea.setAttribute('d', cs + 'L' + x(24) + ',' + Ly.ys(0) + 'L' + x(0) + ',' + Ly.ys(0) + 'Z');
    E.chSocArea.style.opacity = sc.chSocOp * so;
    E.planSoc.setAttribute('d', linePath(sc.planSoc, x, Ly.ys, cf, 25)); E.planSoc.style.opacity = sc.planOp * so;
    // cursor
    E.cursor.style.opacity = sc.cursorOp;
    E.cursorLine.setAttribute('x1', x(sc.cursor)); E.cursorLine.setAttribute('x2', x(sc.cursor));
    E.cursorLine.setAttribute('y1', Ly.p.y0 - 2); E.cursorLine.setAttribute('y2', Ly.bottom);
    E.cursorLbl.setAttribute('x', clamp(x(sc.cursor), Ly.L + 18, Ly.L + Ly.W - 18)); E.cursorLbl.setAttribute('y', Ly.p.y0 + 10);
    E.cursorLbl.textContent = hh(cf);
    // annotations
    var A = {
      night: { x: xc(4), y: Ly.yp(0) - 6, tx: xc(4), ty: Ly.yp(0) - (S.narrow ? 24 : 30), anchor: 'middle' },
      peak: { x: xc(18) - 6, y: Ly.yp(D.p[18]), tx: xc(18) - 12, ty: Ly.yp(D.p[18]) + 4, anchor: 'end' },
      fcpeak: { x: xc(19.5), y: Ly.yp(D.f[19]) - 5, tx: Ly.L + Ly.W, lx: xc(19.5), ty: Ly.yp(430), anchor: 'end' },
      pfbuy: { x: 0, y: 0, tx: xc(4.6), ty: Ly.ya(-5), anchor: 'start', noline: true },
      pfsell: { x: xc(17.6), y: Ly.ya(9), tx: xc(17.4), ty: Ly.ya(7), anchor: 'end', noline: true },
      cap: { x: 0, y: 0, tx: xc(11.5), ty: Ly.ya(10) - 4, anchor: 'middle', noline: true },
      full: { x: 0, y: 0, tx: xc(11.5), ty: Ly.ys(20) + 14, anchor: 'middle', noline: true },
      eff: { x: 0, y: 0, tx: xc(11.5), ty: Ly.ys(20) + 30, anchor: 'middle', noline: true },
      miss: { x: 0, y: 0, tx: xc(4.6), ty: Ly.ya(-5), anchor: 'start', noline: true },
      hit: { x: xc(18), y: Ly.ya(10), tx: xc(17.4), ty: Ly.ya(7), anchor: 'end', noline: true }
    };
    Object.keys(E.annEls).forEach(function (k) {
      var a = A[k], o = E.annEls[k], op = sc.ann[k];
      if (k === 'night' || k === 'peak' || k === 'fcpeak') op *= 1;
      if (k !== 'night' && k !== 'peak' && k !== 'fcpeak') op *= clamp(sc.split * 2 - 1, 0, 1);
      if (k === 'peak') op *= clamp(sc.priceClip - 18, 0, 1);
      o.g.style.opacity = op; o.g.style.display = op < 0.01 ? 'none' : '';
      o.g.setAttribute('class', 'st-ann--' + k);
      o.text.textContent = t.ann[k];
      o.text.setAttribute('x', a.tx); o.text.setAttribute('y', a.ty); o.text.setAttribute('text-anchor', a.anchor);
      if (a.noline) o.line.style.opacity = 0;
      else {
        o.line.style.opacity = 1;
        o.line.setAttribute('x1', a.x); o.line.setAttribute('y1', a.y);
        o.line.setAttribute('x2', a.lx != null ? a.lx : a.tx); o.line.setAttribute('y2', a.ty + (a.ty < a.y ? 4 : -12));
        if (k === 'peak') { o.line.style.opacity = 0; }
      }
    });
    // summary bars
    E.sum.style.opacity = sc.sumOp; E.sum.style.display = sc.sumOp < 0.01 ? 'none' : '';
    if (sc.sumOp > 0.01) {
      var sx = S.narrow ? 12 : 40, sw = S.W - 2 * sx, y0 = S.H * 0.2, rowH = Math.min(78, (S.H * 0.7) / 3);
      E.sumTitle.setAttribute('x', sx); E.sumTitle.setAttribute('y', y0 - 18); E.sumTitle.textContent = t.sum.title;
      var labels = [t.sum.pf, t.sum.ch, t.sum.fx];
      var vals = [D.year.perfect, D.year.champion, D.year.fixed_clock];
      E.sumRows.forEach(function (row, i) {
        var y = y0 + i * rowH, bh = Math.min(26, rowH * 0.36);
        row.lbl.setAttribute('x', sx); row.lbl.setAttribute('y', y + 14); row.lbl.textContent = labels[i];
        row.track.setAttribute('x', sx); row.track.setAttribute('y', y + 22); row.track.setAttribute('width', sw); row.track.setAttribute('height', bh);
        row.bar.setAttribute('x', sx); row.bar.setAttribute('y', y + 22); row.bar.setAttribute('width', Math.max(0, sw * sc.sumW[i])); row.bar.setAttribute('height', bh);
        var wv = sw * sc.sumW[i], inside = wv > 70;
        row.val.setAttribute('x', inside ? sx + wv - 8 : sx + wv + 8); row.val.setAttribute('y', y + 22 + bh / 2 + 5);
        row.val.setAttribute('text-anchor', inside ? 'end' : 'start'); row.val.setAttribute('class', 'st-sum-val' + (inside ? ' is-inside' : ''));
        row.val.textContent = (vals[i] * (sc.sumW[i] / (vals[i] / 100 || 1))).toFixed(1) + '%';
      });
    }
    // money HUD
    S.moneyVal.parentNode.style.opacity = sc.moneyOp;
    var mtxt = fmt(sc.money) + ' CAD';
    if (S.step === 6) mtxt += ' · ' + (sc.money / D.pf.profit * 100).toFixed(1) + '%';
    S.moneyVal.textContent = mtxt;
  }

  // ------------------------------------------------------------------ tween engine
  function animateTo(target, dur) {
    S.target = target;
    if (S.reduced || !dur) { S.cur = target; draw(S.cur); return; }
    S.from = S.cur; S.t0 = performance.now(); S.dur = dur;
    if (!S.raf) S.raf = requestAnimationFrame(tick);
  }
  function tick(now) {
    var k = clamp((now - S.t0) / S.dur, 0, 1);
    S.cur = lerp(S.from, S.target, ease(k));
    draw(S.cur);
    S.raf = k < 1 ? requestAnimationFrame(tick) : 0;
  }

  // ------------------------------------------------------------------ steps / hours
  function setStep(n, opts) {
    opts = opts || {};
    if (n === S.step && !opts.force) return;
    var prev = S.step;
    S.step = n;
    S.stepEls.forEach(function (e, i) { e.classList.toggle('is-active', i + 1 === n); });
    S.root.setAttribute('data-step', n);
    stopPlay();
    var dur = opts.instant ? 0 : 800;
    if (n === 1 && prev < 1 && !opts.instant && !S.reduced) {
      // first arrival: draw the day from left to right
      var s0 = sceneFor(1, 0); s0.priceClip = 0; s0.ann.peak = 0; s0.ann.night = 0;
      S.cur = s0; draw(s0); dur = 1800;
    }
    if (n === 5) {
      var start = opts.hour != null ? opts.hour : (S.reduced ? 18 : 0);
      S.hour = start; S.range.value = start;
      animateTo(sceneFor(5, start), dur);
      if (!S.reduced && opts.hour == null) S.playTimer = setTimeout(startPlay, dur + 300);
    } else {
      animateTo(sceneFor(n, S.hour), dur);
    }
    updateChrome();
  }

  function setHour(hr, dur) {
    S.hour = clamp(hr, 0, 23); S.range.value = S.hour;
    if (S.step === 5) animateTo(sceneFor(5, S.hour), dur);
    updateReadout();
  }
  function startPlay() {
    if (S.reduced) return;
    S.playing = true; updateChrome();
    var go = function () {
      if (!S.playing) return;
      if (S.hour >= 23) { stopPlay(); return; }
      setHour(S.hour + 1, 300);
      var dwell = (S.hour === 17 || S.hour === 18) ? 1700 : S.hour >= 12 ? 520 : 340;
      S.playTimer = setTimeout(go, dwell);
    };
    S.playTimer = setTimeout(go, 200);
  }
  function stopPlay() {
    clearTimeout(S.playTimer); S.playTimer = 0;
    if (S.playing) { S.playing = false; updateChrome(); }
  }

  function updateReadout() {
    var t = T[S.lang];
    if (S.step !== 5) { S.readout.innerHTML = ''; return; }
    var H = S.data.hours[S.hour], beta1 = S.data.beta[0];
    var sells = [], buys = [];
    H.plan.forEach(function (v, j) { var i = S.hour + j; if (v > 0.05) sells.push(hh(i)); else if (v < -0.05) buys.push(hh(i)); });
    S.readout.innerHTML = t.readout({
      hh: hh(S.hour), lastA: H.lastA, lastF: H.lastF, factor: Math.exp(beta1 * H.e),
      now: t.now(H.did), plan: t.plan(sells, buys)
    });
  }

  function updateChrome() {
    var t = T[S.lang], n = S.step;
    S.kicker.textContent = t.kicker;
    S.dateEl.textContent = t.date;
    S.moneyLabel.textContent = n === 5 ? t.money.ch : n === 6 ? t.money.res : t.money.pf;
    var items = [];
    if (n >= 1 && n <= 6) items.push(['price', t.lg.price]);
    if (n === 2 || n === 5) items.push(['fc', t.lg.fc]);
    if (n === 5) items.push(['corr', t.lg.corr]);
    if (n === 3 || n === 4) items.push(['pf', t.lg.pf]);
    if (n === 5 || n === 6) items.push(['ch', t.lg.ch]);
    if (n === 5) items.push(['plan', t.lg.plan]);
    if (n === 6) items.push(['pfghost', t.lg.pfghost]);
    S.legend.innerHTML = items.map(function (q) {
      return '<span class="story__chip story__chip--' + q[0] + '"><i></i>' + q[1] + '</span>';
    }).join('');
    S.scrub.classList.toggle('is-on', n === 5);
    S.readout.classList.toggle('is-on', n === 5);
    S.playBtn.textContent = S.playing ? '❚❚ ' + t.scrub.pause : (S.hour >= 23 ? '↺ ' + t.scrub.replay : '▶ ' + t.scrub.play);
    S.playBtn.hidden = !!S.reduced;   // reduced motion: no autoplay, drag the slider instead
    S.range.setAttribute('aria-label', t.scrub.hour);
    updateReadout();
  }

  function renderText() {
    var t = T[S.lang];
    S.root.setAttribute('lang', S.lang === 'zh' ? 'zh-CN' : 'en');
    S.stepEls.forEach(function (st, i) {
      st.querySelector('.story__title').textContent = t.steps[i][0];
      st.querySelector('.story__body').innerHTML = t.steps[i][1];
      var a = st.querySelector('.story__cta'); if (a) a.textContent = t.cta;
    });
    S.svg.setAttribute('aria-label', t.kicker + ' — ' + t.date);
    updateChrome();
    if (S.cur) draw(S.cur);
  }

  // ------------------------------------------------------------------ observers
  function observe() {
    if (S.io) S.io.disconnect();
    var mobile = window.matchMedia('(max-width: 799px)').matches;
    // trigger line: middle of the viewport on desktop, 72% down on mobile (below the sticky chart)
    var rm = mobile ? '-72% 0px -27% 0px' : '-50% 0px -49% 0px';
    S.io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) setStep(+en.target.getAttribute('data-step'));
      });
    }, { rootMargin: rm, threshold: 0 });
    S.stepEls.forEach(function (e) { S.io.observe(e); });
  }

  function onResize() {
    measure();
    if (S.cur) draw(S.cur);
    var mobile = window.matchMedia('(max-width: 799px)').matches;
    if (mobile !== S.mobile) { S.mobile = mobile; observe(); }
  }

  // ------------------------------------------------------------------ public API
  function init(root, opts) {
    if (S) destroy();
    opts = opts || {};
    S = { root: root, opts: opts, lang: opts.lang === 'zh' ? 'zh' : 'en', step: 0, hour: 0, playing: false,
          reduced: window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches };
    var load = opts.data ? Promise.resolve(opts.data)
      : fetch(opts.dataUrl || 'data/story.json').then(function (r) { return r.json(); });
    return load.then(function (data) {
      S.data = data;
      build(root);
      if (S.reduced) root.classList.add('is-reduced');
      measure();
      S.cur = sceneFor(1, 0); S.cur.priceClip = 0; S.cur.ann.peak = 0; S.cur.ann.night = 0;
      renderText();
      draw(S.cur);
      S.mobile = window.matchMedia('(max-width: 799px)').matches;
      S.ro = new ResizeObserver(function () { onResize(); });
      S.ro.observe(S.svg);
      // test hooks: ?step=N&hour=H
      var q = new URLSearchParams(location.search), qs = +q.get('step'), qh = q.get('hour');
      if (qs >= 1 && qs <= N_STEPS) {
        S.lockUntil = 1;
        var target = S.stepEls[qs - 1];
        requestAnimationFrame(function () {
          target.scrollIntoView({ block: S.mobile ? 'end' : 'center' });
          setStep(qs, { instant: true, force: true, hour: qh != null ? clamp(+qh, 0, 23) : (qs === 5 ? 18 : null) });
          setTimeout(observe, 400);
        });
      } else observe();
      return Story;
    });
  }

  function setLang(lang) {
    if (!S) return;
    S.lang = lang === 'zh' ? 'zh' : 'en';
    renderText();
  }

  function goTo(n, hour) {
    if (!S) return;
    var t = S.stepEls[n - 1];
    if (t) t.scrollIntoView({ behavior: S.reduced ? 'auto' : 'smooth', block: 'center' });
    setStep(n, { force: true, hour: hour });
  }

  function destroy() {
    if (!S) return;
    stopPlay();
    if (S.io) S.io.disconnect();
    if (S.ro) S.ro.disconnect();
    if (S.raf) cancelAnimationFrame(S.raf);
    S.root.innerHTML = ''; S.root.classList.remove('story');
    S = null;
  }

  var Story = { init: init, setLang: setLang, goTo: goTo, destroy: destroy, _text: T };
  window.Story = Story;
})();
