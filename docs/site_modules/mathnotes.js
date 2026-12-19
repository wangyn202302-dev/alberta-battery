/* "The math behind it" panels for the v3 site (site_template_v3.html).
 *
 *   MathNotes.mountAll(lang)   fill every <div class="mathbox" data-math="KEY" data-no="NN">
 *   MathNotes.setLang(lang)    re-render in the other language (keeps open panels open)
 *   MathNotes.phaseEq(p, lang) small equation + caption for phase card p (1..8)
 *
 * Content markup inside the strings below:
 *   $$ ... $$   numbered display equation  (numbered NN.k per panel)
 *   \( ... \)   inline math
 * Every formula mirrors the project code (battery_lp.py, rolling_mpc.py, forecast.py,
 * stochastic.py, run_v2/v3, stoch_v7.py, scenarios_v2.py, weather.py, run_v5.py, paper_trade.py).
 * Needs KaTeX (window.katex); without it the TeX source is shown as text.
 */
(function () {
  "use strict";
  const R = String.raw;

  const UI = {
    en: { kicker: "∑ The math behind it", more: "Show the full derivation", less: "Hide the derivation",
          eqs: (n) => n + " numbered equations" },
    zh: { kicker: "∑ 背后的数学", more: "展开完整推导", less: "收起推导",
          eqs: (n) => n + " 个编号公式" },
  };

  // ------------------------------------------------------------------ the notes
  const NOTES = {
    // ================================================================ 01 problem
    problem: {
      en: {
        title: "Linear programming, duality and the break-even spread",
        chips: ["The full LP", "Why it is linear", "No charge + discharge at once", "Break-even spread", "Shadow price of storage"],
        body: R`
<h5>The full program</h5>
<p>The decision vector is \(x=(c_1,\dots,c_{24},\,d_1,\dots,d_{24},\,s_1,\dots,s_{24})\in\mathbb R^{72}\). \(c_t\) and \(d_t\) are measured on the <b>grid side</b> (energy bought / delivered), so the energy inside the battery changes by \(\eta_c c_t - d_t/\eta_d\). Exactly as in <code>battery_lp.py</code>:</p>
$$ \max_{c,\,d,\,s}\ \sum_{t=1}^{24}\Big[\,p_t\,(d_t-c_t)\;-\;w\,d_t\Big] $$
$$ \begin{aligned} \text{s.t. }\ & s_t = s_{t-1}+\eta_c\,c_t-\frac{d_t}{\eta_d}\\ & 0\le c_t,\ d_t\le \bar P,\qquad 0\le s_t\le \bar E\\ & s_0=s_{24}=\tfrac12\bar E \end{aligned} $$
<dl class="mb-sym">
<dt>\(p_t\)</dt><dd>pool price of hour \(t\) (CAD/MWh) — data, not a decision</dd>
<dt>\(c_t,\ d_t\)</dt><dd>energy bought from / delivered to the grid in hour \(t\) (MWh = MW × 1 h)</dd>
<dt>\(s_t\)</dt><dd>energy stored at the end of hour \(t\) (MWh)</dd>
<dt>\(\eta_c=\eta_d=0.92\)</dt><dd>charge / discharge efficiency</dd>
<dt>\(w=2\)</dt><dd>wear cost per MWh delivered</dd>
<dt>\(\bar P=10,\ \bar E=20\)</dt><dd>power limit (MW) and energy capacity (MWh)</dd>
</dl>

<h5>Why it is linear</h5>
<p>Every constraint has the form \(a^{\top}x=b\) or \(a^{\top}x\le b\), and the objective is a fixed vector times \(x\). There are no products of two decision variables, no \(\max\), no "if". In compact form:</p>
$$ \max_{x}\ \mathbf g^{\top}x\quad\text{s.t.}\quad A x=b,\ \ \ell\le x\le u @@ \mathbf g=\big(-p,\ p-w\mathbf 1,\ \mathbf 0\big) $$
<p>The feasible set is a polyhedron, and a linear function on a polyhedron attains its maximum at a corner (vertex). That is why a solver such as HiGHS finds the exact optimum of these 72 variables in milliseconds.</p>

<h5>It never charges and discharges in the same hour (when \(p_t\ge 0\))</h5>
<p>Suppose an optimal schedule had \(c_t>0\) and \(d_t>0\) in some hour. Lower both a little: \(c_t\to c_t-\varepsilon\) and \(d_t\to d_t-\eta_c\eta_d\,\varepsilon\). The stored energy changes by \(-\eta_c\varepsilon+\eta_c\eta_d\varepsilon/\eta_d=0\), so every \(s_t\) is untouched and the schedule stays feasible. The objective changes by</p>
$$ \Delta=p_t\,\varepsilon-(p_t-w)\,\eta_c\eta_d\,\varepsilon @+ {}=\varepsilon\Big[p_t\,(1-\eta_c\eta_d)+w\,\eta_c\eta_d\Big] $$
<p>With \(p_t\ge0\), \(w>0\) and \(\eta_c\eta_d=0.8464<1\), \(\Delta>0\): the change strictly <i>improves</i> the profit, contradicting optimality. So at the optimum \(c_t\,d_t=0\) — the LP gets this "either/or" behaviour for free, no binary variables needed.</p>
<div class="mb-note warn"><b>When it can fail.</b> \(\Delta<0\) exactly when \(p_t<-\dfrac{w\,\eta_c\eta_d}{1-\eta_c\eta_d}\approx-11\) CAD/MWh. With negative prices you are <i>paid</i> to consume, and burning energy as round-trip losses becomes profitable. Alberta's pool price is floored at 0, and the execution step in <code>rolling_mpc.step()</code> nets any overlap anyway.</div>

<h5>The break-even spread</h5>
<p>Buy 1 MWh in hour \(i\): the battery gains \(\eta_c\) MWh. Emptying it in a later hour \(j\) delivers \(d_j\) with \(d_j/\eta_d=\eta_c\), i.e. \(d_j=\eta_c\eta_d\). The round trip earns</p>
$$ \pi=\eta_c\eta_d\,(p_j-w)-p_i $$
<p>so the trade is worth doing only if</p>
$$ p_j\ >\ \frac{p_i}{\eta_c\eta_d}+w\ \approx\ 1.181\,p_i+2 @@ \Longleftrightarrow\quad p_j\,\eta_c\eta_d>p_i+w\,\eta_c\eta_d $$
<p>Example: buying at 30 CAD needs a selling price above about 37.4 CAD. (Wear is charged per MWh <i>delivered</i>, as in the code, so it is scaled by \(\eta_c\eta_d\).) On a night at 0 CAD any hour above 2 CAD already pays.</p>

<h5>Shadow prices: what is one stored MWh worth?</h5>
<p>Give the dynamics constraint of hour \(t\) a multiplier \(\lambda_t\), the cap \(s_t\le\bar E\) a multiplier \(\mu_t\ge0\) and the floor \(s_t\ge0\) a multiplier \(\nu_t\ge0\). The Lagrangian is</p>
$$ \begin{aligned} \mathcal L={}&\textstyle\sum_t\big[p_t(d_t-c_t)-w\,d_t\big]\\ &-\textstyle\sum_t\lambda_t\big(s_t-s_{t-1}-\eta_c c_t+d_t/\eta_d\big)\\ &-\textstyle\sum_t\mu_t\,(s_t-\bar E)+\sum_t\nu_t\,s_t \end{aligned} $$
<p>Differentiate (the KKT stationarity conditions):</p>
$$ \frac{\partial\mathcal L}{\partial c_t}=\eta_c\lambda_t-p_t,\qquad \frac{\partial\mathcal L}{\partial d_t}=p_t-w-\frac{\lambda_t}{\eta_d} $$
$$ \frac{\partial\mathcal L}{\partial s_t}=-\lambda_t+\lambda_{t+1}-\mu_t+\nu_t=0 @@ \Longrightarrow\ \ \lambda_{t+1}=\lambda_t+\mu_t-\nu_t $$
<p>Because \(c_t\) and \(d_t\) live in boxes \([0,\bar P]\), a positive derivative pushes them to the top and a negative one to zero. This gives the optimal policy as a <b>price band</b>:</p>
$$ \text{charge if } p_t<\eta_c\lambda_t @@ \text{discharge if } p_t>\frac{\lambda_t}{\eta_d}+w @@ \text{otherwise idle} $$
<p>\(\lambda_t\) is the value (CAD/MWh) of one extra MWh sitting in the battery at the end of hour \(t\). It stays constant while the battery is neither full nor empty, jumps up by \(\mu_t\) after an hour in which it is full and down by \(\nu_t\) after an hour in which it is empty. By LP sensitivity (the envelope theorem), with \(s_0\) and \(s_{24}\) held fixed,</p>
$$ \frac{\partial\,\pi^*}{\partial\bar E}=\sum_t\mu_t $$
<p>— the value of one more MWh of capacity is the sum of the jumps of \(\lambda\) at the moments the battery is full: the price gap that an extra MWh could have carried from a cheap hour to an expensive one.</p>`,
      },
      zh: {
        title: "线性规划、对偶和盈亏平衡价差",
        chips: ["完整的 LP", "为什么是线性的", "为什么不会同时充放", "盈亏平衡价差", "储能的影子价格"],
        body: R`
<h5>完整的模型</h5>
<p>决策向量是 \(x=(c_1,\dots,c_{24},\,d_1,\dots,d_{24},\,s_1,\dots,s_{24})\in\mathbb R^{72}\)，一共 72 个数。注意 \(c_t\)、\(d_t\) 都是按<b>电网这一侧</b>算的（从电网买了多少、往电网送了多少），所以电池里面的电量每小时变化 \(\eta_c c_t - d_t/\eta_d\)。和 <code>battery_lp.py</code> 里写的一模一样：</p>
$$ \max_{c,\,d,\,s}\ \sum_{t=1}^{24}\Big[\,p_t\,(d_t-c_t)\;-\;w\,d_t\Big] $$
$$ \begin{aligned} \text{s.t. }\ & s_t = s_{t-1}+\eta_c\,c_t-\frac{d_t}{\eta_d}\\ & 0\le c_t,\ d_t\le \bar P,\qquad 0\le s_t\le \bar E\\ & s_0=s_{24}=\tfrac12\bar E \end{aligned} $$
<dl class="mb-sym">
<dt>\(p_t\)</dt><dd>第 \(t\) 小时的池价（加元/MWh），是已知数据，不是决策</dd>
<dt>\(c_t,\ d_t\)</dt><dd>第 \(t\) 小时从电网买入 / 卖给电网的电量（MWh，功率 × 1 小时）</dd>
<dt>\(s_t\)</dt><dd>第 \(t\) 小时结束时电池里存着的电量（MWh）</dd>
<dt>\(\eta_c=\eta_d=0.92\)</dt><dd>充电效率、放电效率</dd>
<dt>\(w=2\)</dt><dd>每卖出 1 MWh 记的磨损成本</dd>
<dt>\(\bar P=10,\ \bar E=20\)</dt><dd>功率上限（MW）和容量（MWh）</dd>
</dl>

<h5>为什么它是“线性”的</h5>
<p>每一条约束都长成 \(a^{\top}x=b\) 或 \(a^{\top}x\le b\) 的样子，目标函数是一个固定向量乘以 \(x\)。里面没有两个决策变量相乘，没有 \(\max\)，也没有“如果……就……”。写成紧凑形式：</p>
$$ \max_{x}\ \mathbf g^{\top}x\quad\text{s.t.}\quad A x=b,\ \ \ell\le x\le u @@ \mathbf g=\big(-p,\ p-w\mathbf 1,\ \mathbf 0\big) $$
<p>满足所有约束的点组成一个多面体；线性函数在多面体上的最大值一定落在某个“角”（顶点）上。所以像 HiGHS 这样的求解器，几毫秒就能把这 72 个变量的精确最优解找出来。</p>

<h5>为什么最优解里不会同一小时又充又放（电价 \(p_t\ge 0\) 时）</h5>
<p>用反证法。假设某个最优调度在第 \(t\) 小时 \(c_t>0\) 而且 \(d_t>0\)。把两个都调小一点：\(c_t\to c_t-\varepsilon\)，\(d_t\to d_t-\eta_c\eta_d\,\varepsilon\)。电池里的电量变化是 \(-\eta_c\varepsilon+\eta_c\eta_d\varepsilon/\eta_d=0\)，所以每个 \(s_t\) 都没动，调度仍然可行。而利润变化了</p>
$$ \Delta=p_t\,\varepsilon-(p_t-w)\,\eta_c\eta_d\,\varepsilon @+ {}=\varepsilon\Big[p_t\,(1-\eta_c\eta_d)+w\,\eta_c\eta_d\Big] $$
<p>因为 \(p_t\ge0\)、\(w>0\)、\(\eta_c\eta_d=0.8464<1\)，方括号里一定是正的，也就是说这样一改利润<i>严格变大</i>——和“已经最优”矛盾。所以最优解一定满足 \(c_t\,d_t=0\)。LP 自己就学会了“要么充、要么放”，根本不需要 0-1 整数变量。</p>
<div class="mb-note warn"><b>什么时候会失效？</b>当 \(p_t<-\dfrac{w\,\eta_c\eta_d}{1-\eta_c\eta_d}\approx-11\) 加元/MWh 时 \(\Delta<0\)。电价为负，意味着用电还能收钱，这时候故意又充又放、把电白白耗在损耗里反而赚钱。阿尔伯塔的池价最低是 0，而且 <code>rolling_mpc.step()</code> 执行时也会把同时充放抵消掉，所以在这里不会发生。</div>

<h5>盈亏平衡价差：差多少才值得做一趟</h5>
<p>在第 \(i\) 小时从电网买 1 MWh，电池里只多了 \(\eta_c\) MWh。到后面第 \(j\) 小时把它放完，能送回电网的电量 \(d_j\) 满足 \(d_j/\eta_d=\eta_c\)，也就是 \(d_j=\eta_c\eta_d\)。这一趟赚的钱是</p>
$$ \pi=\eta_c\eta_d\,(p_j-w)-p_i $$
<p>要它大于 0，就得</p>
$$ p_j\ >\ \frac{p_i}{\eta_c\eta_d}+w\ \approx\ 1.181\,p_i+2 @@ \Longleftrightarrow\quad p_j\,\eta_c\eta_d>p_i+w\,\eta_c\eta_d $$
<p>举个例子：30 加元买进，卖价至少要 37.4 加元左右才不亏。（代码里磨损是按<i>卖出</i>的电量记的，所以磨损项也乘了 \(\eta_c\eta_d\)。）如果夜里电价是 0，那么只要后面有一小时超过 2 加元就值得做。</p>

<h5>影子价格：电池里多存 1 MWh 值多少钱</h5>
<p>给第 \(t\) 小时的电量递推约束配一个乘子 \(\lambda_t\)，给上限 \(s_t\le\bar E\) 配 \(\mu_t\ge0\)，给下限 \(s_t\ge0\) 配 \(\nu_t\ge0\)。拉格朗日函数是</p>
$$ \begin{aligned} \mathcal L={}&\textstyle\sum_t\big[p_t(d_t-c_t)-w\,d_t\big]\\ &-\textstyle\sum_t\lambda_t\big(s_t-s_{t-1}-\eta_c c_t+d_t/\eta_d\big)\\ &-\textstyle\sum_t\mu_t\,(s_t-\bar E)+\sum_t\nu_t\,s_t \end{aligned} $$
<p>分别对 \(c_t, d_t, s_t\) 求偏导（这就是 KKT 条件里的“驻点条件”）：</p>
$$ \frac{\partial\mathcal L}{\partial c_t}=\eta_c\lambda_t-p_t,\qquad \frac{\partial\mathcal L}{\partial d_t}=p_t-w-\frac{\lambda_t}{\eta_d} $$
$$ \frac{\partial\mathcal L}{\partial s_t}=-\lambda_t+\lambda_{t+1}-\mu_t+\nu_t=0 @@ \Longrightarrow\ \ \lambda_{t+1}=\lambda_t+\mu_t-\nu_t $$
<p>\(c_t\)、\(d_t\) 都被限制在区间 \([0,\bar P]\) 里：偏导为正就顶到上限，为负就取 0。于是最优策略其实是一个<b>价格带</b>：</p>
$$ \text{charge if } p_t<\eta_c\lambda_t @@ \text{discharge if } p_t>\frac{\lambda_t}{\eta_d}+w @@ \text{otherwise idle} $$
<p>\(\lambda_t\) 的意思是：第 \(t\) 小时结束时电池里多 1 MWh 电，值多少加元。电池既没满也没空的时候，\(\lambda\) 保持不变；某小时电池满了，之后 \(\lambda\) 往上跳 \(\mu_t\)；空了就往下跳 \(\nu_t\)。根据 LP 的灵敏度分析（包络定理），在 \(s_0\)、\(s_{24}\) 固定的前提下</p>
$$ \frac{\partial\,\pi^*}{\partial\bar E}=\sum_t\mu_t $$
<p>也就是说，多 1 MWh 容量值多少钱，等于电池“满了”的那些时刻 \(\lambda\) 往上跳的幅度之和——这正是多出来的那 1 MWh 能从便宜时段搬到昂贵时段的价差。</p>`,
      },
    },

    // ================================================================ 02 story / MPC
    story: {
      en: {
        title: "Receding-horizon control and the intraday error correction",
        chips: ["Who knows what, when", "Re-solved LP", "Log-error model", "β by least squares", "Why re-solving helps"],
        body: R`
<h5>Timing and information</h5>
<p>Here hours are numbered \(h=0,\dots,23\). The price of hour \(h\) is only known after the hour ends. At the start of hour \(h\) the controller knows yesterday's information plus today's finished hours,</p>
$$ \mathcal F_{D,h}=\mathcal F_{D-1}\ \vee\ \sigma\big(p_0,\dots,p_{h-1}\big) $$
<p>(read "\(\vee\,\sigma(\cdot)\)" as "plus everything you can compute from these prices"), and the actual state of charge \(s_{h-1}\).</p>

<h5>The problem re-solved every hour</h5>
$$ \begin{aligned} \max_{c,d,s}\ &\sum_{k=h}^{23}\Big[\hat p^{(h)}_k\,(d_k-c_k)-w\,d_k\Big]\\ \text{s.t. }\ & s_k=s_{k-1}+\eta_c c_k-d_k/\eta_d,\ \ k\ge h\\ & s_{h-1}=\text{measured SOC},\quad s_{23}=10 \end{aligned} $$
<p>Only the first decision \((c_h,d_h)\) is executed and paid at the <i>actual</i> price \(p_h\); then the clock moves on and the problem is solved again with one hour less. Because the day must end at 10 MWh, the horizon shrinks towards midnight ("shrinking-horizon" MPC).</p>

<h5>The error model</h5>
<p>Forecast errors are measured in log space:</p>
$$ e_t=\log(1+p_t)-\log(1+\hat p_t) $$
<p>Why logs: spikes are multiplicative — missing 500 by forecasting 50 is "the same kind" of miss as forecasting 5 when the price is 50 — and \(\log(1+\cdot)\) is still defined at a price of 0. The correction used by the champion (<code>rolling_mpc.corrected</code>):</p>
$$ \log\big(1+\hat p'_k\big)=\log\big(1+\hat p_k\big)+\beta_{k-h+1}\,e_{h-1} @@ k=h,\dots,23 $$
<p>i.e. \(1+\hat p'_k=(1+\hat p_k)\,e^{\beta_j e_{h-1}}\): a multiplicative nudge in the direction of the last surprise. At \(h=0\) the "last surprise" is yesterday's 23:00 error, already known at midnight.</p>

<h5>Fitting \(\beta_j\) by least squares</h5>
<p>Regress the error \(j\) hours later on the current error, through the origin, using all hourly errors of days strictly before today:</p>
$$ \beta_j=\arg\min_{\beta}\ \sum_t\big(e_{t+j}-\beta\,e_t\big)^2 $$
<p>Setting the derivative \(-2\sum_t e_t\,(e_{t+j}-\beta e_t)\) to zero gives</p>
$$ \beta_j=\frac{\sum_t e_t\,e_{t+j}}{\sum_t e_t^{2}}\qquad\text{(clipped to }[0,1]) $$
<p>— the sample autocorrelation of the errors at lag \(j\). It is refitted every day (expanding window) and switched on after 14 days of history. Why it decays: if errors behave like an AR(1) process \(e_{t+1}=\rho\,e_t+\varepsilon_{t+1}\), iterating gives</p>
$$ e_{t+j}=\rho^{\,j}e_t+\sum_{i=1}^{j}\rho^{\,j-i}\varepsilon_{t+i}\ \ \Longrightarrow\ \ \mathbb E\big[e_{t+j}\mid e_t\big]=\rho^{\,j}e_t $$
<p>so \(\beta_j\approx\rho^{\,j}\): a surprise fades geometrically, at a speed the data decides. Nothing is hand-tuned.</p>

<h5>Why re-solving helps — in expectation</h5>
<p>Let \(f(x,p)\) be the day's profit and \(x^0\) the plan fixed at midnight. The open-loop plan is one of the options the hourly controller could pick (it could simply keep it). If the forecast were the true conditional mean, the re-solve picks</p>
$$ \max_{x}\ \mathbb E\big[f(x,p)\mid\mathcal F_{D,h}\big]\ \ge\ \mathbb E\big[f(x^0,p)\mid\mathcal F_{D,h}\big] $$
<p>and taking expectations on both sides (tower property: \(\mathbb E[\mathbb E[\,\cdot\mid\mathcal F]]=\mathbb E[\,\cdot\,]\)) shows the closed loop is at least as good as the open loop. Information can't hurt someone who uses it correctly.</p>
<p>A neat corollary (Bellman's principle of optimality): re-solving with <i>no</i> new information reproduces the remaining part of the old plan. That is why plain MPC on an unchanged forecast is almost identical to the day-ahead plan — all the gain comes from the correction.</p>
<div class="mb-note warn"><b>When it doesn't help.</b> (a) The corrected forecast is not the conditional mean — over-reacting to noise makes MPC chase ghosts. (b) Jensen: \(e^{\mathbb E[\log(1+p)]}-1\le\mathbb E[p]\), so a log-space forecast understates the mean on spiky hours. (c) A deterministic re-solve ignores the value of keeping options open (what section 05 tries to add). (d) The inequality holds on average, not every day: on a single day MPC can lose to the plan.</div>`,
      },
      zh: {
        title: "滚动时域控制（MPC）和日内误差修正",
        chips: ["什么时候知道什么", "每小时重解的 LP", "对数误差模型", "最小二乘求 β", "为什么重解有用"],
        body: R`
<h5>时间线：什么时候知道什么</h5>
<p>这里小时编号用 \(h=0,\dots,23\)。第 \(h\) 小时的电价要等这一小时结束才公布。所以在第 \(h\) 小时开始的那一刻，手里的信息是“昨天为止的一切”再加上今天已经结束的几个小时：</p>
$$ \mathcal F_{D,h}=\mathcal F_{D-1}\ \vee\ \sigma\big(p_0,\dots,p_{h-1}\big) $$
<p>（“\(\vee\,\sigma(\cdot)\)”可以读成“再加上由这些电价能算出来的所有东西”），以及电池此刻真实的电量 \(s_{h-1}\)。</p>

<h5>每小时重新解一次的问题</h5>
$$ \begin{aligned} \max_{c,d,s}\ &\sum_{k=h}^{23}\Big[\hat p^{(h)}_k\,(d_k-c_k)-w\,d_k\Big]\\ \text{s.t. }\ & s_k=s_{k-1}+\eta_c c_k-d_k/\eta_d,\ \ k\ge h\\ & s_{h-1}=\text{measured SOC},\quad s_{23}=10 \end{aligned} $$
<p>解出来以后只执行第一步 \((c_h,d_h)\)，按这一小时<i>实际</i>的电价 \(p_h\) 结算；然后时间往前走一小时，再少一小时重新解。因为每天结束必须回到 10 MWh，规划的窗口越来越短，一直缩到午夜（所以更准确地叫“收缩时域” MPC）。</p>

<h5>误差模型</h5>
<p>预测误差是在对数尺度上量的：</p>
$$ e_t=\log(1+p_t)-\log(1+\hat p_t) $$
<p>为什么取对数？电价尖峰是“成倍”的：实际 500 你报 50，和实际 50 你报 5，其实是同一种程度的失误；而 \(\log(1+\cdot)\) 在电价为 0 时也有定义。冠军策略用的修正（<code>rolling_mpc.corrected</code>）是</p>
$$ \log\big(1+\hat p'_k\big)=\log\big(1+\hat p_k\big)+\beta_{k-h+1}\,e_{h-1} @@ k=h,\dots,23 $$
<p>也就是 \(1+\hat p'_k=(1+\hat p_k)\,e^{\beta_j e_{h-1}}\)：朝着刚刚那次“意外”的方向，把后面的预测按比例推一把。\(h=0\) 时，“刚刚的意外”就是昨天 23 点的误差，午夜时已经知道了。</p>

<h5>用最小二乘求 \(\beta_j\)</h5>
<p>拿“\(j\) 小时之后的误差”对“现在的误差”做过原点的回归，数据只用今天之前所有天的逐小时误差：</p>
$$ \beta_j=\arg\min_{\beta}\ \sum_t\big(e_{t+j}-\beta\,e_t\big)^2 $$
<p>对 \(\beta\) 求导，令 \(-2\sum_t e_t\,(e_{t+j}-\beta e_t)=0\)，就得到</p>
$$ \beta_j=\frac{\sum_t e_t\,e_{t+j}}{\sum_t e_t^{2}}\qquad\text{(clipped to }[0,1]) $$
<p>这其实就是误差在滞后 \(j\) 处的样本自相关系数。每天用“截至昨天”的数据重新估一次（扩展窗口），攒够 14 天历史才启用。为什么它会随 \(j\) 衰减？假设误差像 AR(1) 过程 \(e_{t+1}=\rho\,e_t+\varepsilon_{t+1}\)，一步步往下代：</p>
$$ e_{t+j}=\rho^{\,j}e_t+\sum_{i=1}^{j}\rho^{\,j-i}\varepsilon_{t+i}\ \ \Longrightarrow\ \ \mathbb E\big[e_{t+j}\mid e_t\big]=\rho^{\,j}e_t $$
<p>所以 \(\beta_j\approx\rho^{\,j}\)：一次意外的影响按几何级数慢慢消退，消退多快由数据决定，没有任何手调的参数。</p>

<h5>为什么每小时重解“平均来说”只会更好</h5>
<p>记 \(f(x,p)\) 为当天的利润，\(x^0\) 为午夜定好的计划。午夜计划本身就是每小时控制器可以选的一个选项（它完全可以什么都不改）。如果预测就是真实的条件期望，那么重解选的是</p>
$$ \max_{x}\ \mathbb E\big[f(x,p)\mid\mathcal F_{D,h}\big]\ \ge\ \mathbb E\big[f(x^0,p)\mid\mathcal F_{D,h}\big] $$
<p>两边再取期望（全期望公式：\(\mathbb E[\mathbb E[\,\cdot\mid\mathcal F]]=\mathbb E[\,\cdot\,]\)），就得到滚动控制至少和固定计划一样好。直白地说：会正确使用信息的人，多知道一点不会吃亏。</p>
<p>还有一个漂亮的推论（贝尔曼最优性原理）：如果<i>没有</i>新信息，重解出来的就是原计划剩下的那一段。所以拿不变的预测做 MPC，结果几乎和日前计划一样——全部收益都来自“修正”这一步。</p>
<div class="mb-note warn"><b>什么时候不灵？</b>(a) 修正后的预测不是真正的条件期望——对噪声反应过度，MPC 就会去追“幻影”。(b) 詹森不等式：\(e^{\mathbb E[\log(1+p)]}-1\le\mathbb E[p]\)，在对数尺度上做的预测会系统性地低估尖峰时段的平均电价。(c) 确定性的重解不考虑“留一手”的价值（第 05 节的随机规划想补的就是这个）。(d) 这个不等式是平均意义上的，不是每天都成立：某一天 MPC 完全可能输给原计划。</div>`,
      },
    },

    // ================================================================ 03 data / forecast
    data: {
      en: {
        title: "The forecast as a function, and how it is scored",
        chips: ["No look-ahead = measurability", "Gradient boosting", "The blend weight", "MAE · Spearman ρ · top-k"],
        body: R`
<h5>No look-ahead, stated mathematically</h5>
<p>\(\mathcal F_{D-1}\) is everything known before midnight of day \(D\): prices and load up to 23:00 of \(D-1\) and the weather forecasts already issued. Every input of the forecast is a function of that information only:</p>
$$ \hat p_{D,h}=\Phi\big(x_{D,h}\big),\qquad x_{D,h}\ \text{is }\mathcal F_{D-1}\text{-measurable} $$
<p>"Measurable" is the precise word for "could have been computed at the time". Day-\(D\) load is never used, and the model itself is refitted monthly on days before the month.</p>

<h5>Gradient-boosted trees</h5>
<p>LightGBM learns \(y=\log(1+p)\) as a sum of \(M=400\) small trees (at most 15 leaves), each added with learning rate \(\nu=0.03\):</p>
$$ F_M(x)=\sum_{m=1}^{M}\nu\,T_m(x) @@ T_m\approx\arg\min_{T}\sum_i\omega_i\big(r^{(m)}_i-T(x_i)\big)^2 $$
<p>where \(r^{(m)}_i=y_i-F_{m-1}(x_i)\) is the current residual — the negative gradient of the squared loss \(\tfrac12(y-F)^2\), hence "gradient" boosting. Sample weights \(\omega_i=0.5^{\,\text{age}_i/365}\) give recent days a bit more say. Predicting in log space keeps spikes from dominating the fit.</p>

<h5>The blend</h5>
$$ \hat p_{D,h}=w\,\big(e^{F(x_{D,h})}-1\big)+(1-w)\,\bar p^{\,30}_h @@ \bar p^{\,30}_h=\frac1{30}\sum_{k=1}^{30}p_{D-k,h} $$
<p>\(w=0.7\) for the base forecast, \(w=0.5\) for the weather-informed forecast used by D_weather (chosen on 2025 from \(\{0.5,0.7,0.85,1\}\)). Why mixing helps: if two forecasts have error variances \(\sigma_1^2,\sigma_2^2\) and error correlation \(\rho\), the blend's error variance is</p>
$$ V(w)=w^2\sigma_1^2+(1-w)^2\sigma_2^2+2w(1-w)\,\rho\,\sigma_1\sigma_2 $$
<p>Setting \(V'(w)=0\):</p>
$$ w^*=\frac{\sigma_2^2-\rho\,\sigma_1\sigma_2}{\sigma_1^2+\sigma_2^2-2\rho\,\sigma_1\sigma_2} $$
<p>Unless the errors are perfectly correlated, some mixture beats either forecast alone. The 30-day profile is a calm, low-variance anchor; the model reacts to weather and recent history.</p>

<h5>How the forecast is scored</h5>
$$ \text{MAE}=\frac1N\sum_{i}\big|\hat p_i-p_i\big| @@ \text{RMSE}=\sqrt{\frac1N\sum_i(\hat p_i-p_i)^2} $$
<p>Within each day, rank the 24 actual prices (\(r_h\)) and the 24 forecasts (\(q_h\)). Spearman's rank correlation is</p>
$$ \rho_S=1-\frac{6\sum_h\big(r_h-q_h\big)^2}{n\,(n^2-1)},\qquad n=24 $$
<p>(with ties: the Pearson correlation of the ranks, which is what <code>scipy</code> computes). Ranks matter because the LP mostly needs to know <i>which</i> hours are cheap and which are dear. A forecast that is off by a constant \(a\) changes the objective only by \(-a\,(1-\eta_c\eta_d)\sum_t c_t\), because the energy balance forces \(\sum_t d_t=\eta_c\eta_d\sum_t c_t\) — a small effect through the losses alone.</p>
<p>Top-\(k\) hit rate (\(k=2\)), with \(p_{(i)}\) the \(i\)-th smallest actual price (ties count as hits):</p>
$$ \text{hit}^{\uparrow}_k=\frac1k\sum_{h\in\text{top}_k(\hat p)}\mathbf 1\big\{p_h\ge p_{(n-k+1)}\big\} $$
<p>and the same for the two cheapest hours. If the forecast picks the right two hours to sell and the right two to buy, the battery is already most of the way to the bound.</p>`,
      },
      zh: {
        title: "把预测写成一个函数，以及怎么给它打分",
        chips: ["不看未来 = 可测性", "梯度提升树", "混合权重", "MAE · Spearman ρ · 前 k 命中"],
        body: R`
<h5>用数学语言说“不看未来”</h5>
<p>\(\mathcal F_{D-1}\) 表示第 \(D\) 天零点之前能知道的一切：到 \(D-1\) 天 23 点为止的电价、负荷，以及那时已经发布的天气预报。预测用到的每一个输入，都只能是这些信息的函数：</p>
$$ \hat p_{D,h}=\Phi\big(x_{D,h}\big),\qquad x_{D,h}\ \text{is }\mathcal F_{D-1}\text{-measurable} $$
<p>“可测”就是“当时就算得出来”的严格说法。第 \(D\) 天的负荷从来不用；模型本身每月重训一次，只用当月之前的数据。</p>

<h5>梯度提升树</h5>
<p>LightGBM 学的目标是 \(y=\log(1+p)\)，模型是 \(M=400\) 棵小树（每棵最多 15 片叶子）加起来，每棵乘一个学习率 \(\nu=0.03\)：</p>
$$ F_M(x)=\sum_{m=1}^{M}\nu\,T_m(x) @@ T_m\approx\arg\min_{T}\sum_i\omega_i\big(r^{(m)}_i-T(x_i)\big)^2 $$
<p>其中 \(r^{(m)}_i=y_i-F_{m-1}(x_i)\) 是当前还没解释掉的残差——它正好是平方损失 \(\tfrac12(y-F)^2\) 的负梯度，所以叫“梯度”提升：每棵新树都在专门修前面所有树留下的错。样本权重 \(\omega_i=0.5^{\,\text{age}_i/365}\) 让近期的数据说话分量稍重一点。在对数尺度上预测，能防止几个尖峰把整个模型带偏。</p>

<h5>混合预测</h5>
$$ \hat p_{D,h}=w\,\big(e^{F(x_{D,h})}-1\big)+(1-w)\,\bar p^{\,30}_h @@ \bar p^{\,30}_h=\frac1{30}\sum_{k=1}^{30}p_{D-k,h} $$
<p>基础预测用 \(w=0.7\)；D_weather 用的天气版预测是 \(w=0.5\)（在 2025 年上从 \(\{0.5,0.7,0.85,1\}\) 里挑的）。为什么混一混会更好？设两个预测的误差方差是 \(\sigma_1^2,\sigma_2^2\)，误差相关系数是 \(\rho\)，那么混合后的误差方差是</p>
$$ V(w)=w^2\sigma_1^2+(1-w)^2\sigma_2^2+2w(1-w)\,\rho\,\sigma_1\sigma_2 $$
<p>令 \(V'(w)=0\)，解出</p>
$$ w^*=\frac{\sigma_2^2-\rho\,\sigma_1\sigma_2}{\sigma_1^2+\sigma_2^2-2\rho\,\sigma_1\sigma_2} $$
<p>只要两个误差不是完全相关，总有某个混合比例比单用任何一个都好。30 天均值曲线很“稳”、方差小，像一个锚；模型则负责对天气和近期变化做出反应。</p>

<h5>怎么给预测打分</h5>
$$ \text{MAE}=\frac1N\sum_{i}\big|\hat p_i-p_i\big| @@ \text{RMSE}=\sqrt{\frac1N\sum_i(\hat p_i-p_i)^2} $$
<p>在每一天里，把 24 个实际电价排个名次（\(r_h\)），24 个预测也排名次（\(q_h\)）。Spearman 秩相关系数是</p>
$$ \rho_S=1-\frac{6\sum_h\big(r_h-q_h\big)^2}{n\,(n^2-1)},\qquad n=24 $$
<p>（有并列时就是“名次”之间的皮尔逊相关系数，<code>scipy</code> 算的就是这个。）为什么看名次？因为 LP 最需要知道的是<i>哪几个小时</i>便宜、哪几个小时贵。假如预测整体偏了一个常数 \(a\)，目标函数只变化 \(-a\,(1-\eta_c\eta_d)\sum_t c_t\)：电量守恒要求 \(\sum_t d_t=\eta_c\eta_d\sum_t c_t\)，所以常数偏差只通过损耗那一小部分起作用。</p>
<p>前 \(k\) 命中率（\(k=2\)），\(p_{(i)}\) 表示第 \(i\) 小的实际电价（并列算命中）：</p>
$$ \text{hit}^{\uparrow}_k=\frac1k\sum_{h\in\text{top}_k(\hat p)}\mathbf 1\big\{p_h\ge p_{(n-k+1)}\big\} $$
<p>最便宜的两小时也同样算。只要预测挑对了该卖的两小时和该买的两小时，电池离上限就已经不远了。</p>`,
      },
    },

    // ================================================================ 04 sizer
    sizer: {
      en: {
        title: "Linear in power, diminishing in duration",
        chips: ["Scaling argument", "Concavity of the LP value", "Sorted-price intuition", "Cycles & per-unit profit"],
        body: R`
<h5>Profit is linear in power (for a price-taker)</h5>
<p>A price-taker's actions don't move the price, so \(p\) is fixed data. Write \(\pi^*(\bar P,\bar E)\) for the optimal daily profit (with \(s_0=s_{24}=\bar E/2\)). If \((c,d,s)\) is feasible for \((\bar P,\bar E)\), then \((kc,kd,ks)\) is feasible for \((k\bar P,k\bar E)\): the dynamics are homogeneous, the bounds scale, and \(s_0=k\bar E/2\). The objective is linear, so it is multiplied by \(k\) too. Dividing by \(k\) maps solutions back, so the two problems are the same problem in different units:</p>
$$ \pi^*(k\bar P,\,k\bar E)=k\,\pi^*(\bar P,\bar E) @@ \Longrightarrow\quad \pi^*(P,\,P\,h)=P\cdot\pi^*(1,\,h) $$
<p>That is why the sizer only solves a 1 MW battery for each duration \(h\) and multiplies by the power you pick. It breaks down for a battery big enough to move the price: then revenue looks like \(p(q)\,q\), which is concave in \(q\), and power has diminishing returns as well.</p>

<h5>Profit is concave in duration</h5>
<p>Fix \(P=1\) and let \(x^1, x^2\) be optimal for durations \(h_1, h_2\). For \(\theta\in[0,1]\) the mixture \(x^\theta=\theta x^1+(1-\theta)x^2\) satisfies every constraint with \(h_\theta=\theta h_1+(1-\theta)h_2\), because each constraint is linear in \((x,h)\) jointly. Hence</p>
$$ \pi^*(h_\theta)\ \ge\ \mathbf g^{\top}x^\theta=\theta\,\pi^*(h_1)+(1-\theta)\,\pi^*(h_2) $$
<p>— exactly the definition of a concave function: each extra hour of storage is worth no more than the one before.</p>

<h5>Intuition with sorted prices</h5>
<p>Sort the day's prices \(p_{(1)}\le\dots\le p_{(24)}\). Ignoring losses and the order in time, a 1 MW battery with \(h\) hours buys in the \(h\) cheapest hours and sells in the \(h\) dearest:</p>
$$ \pi(h)\approx\sum_{i=1}^{h}\Big(p_{(25-i)}-p_{(i)}\Big) @@ \Delta\pi(h)=p_{(25-h)}-p_{(h)} $$
<p>As \(h\) grows, \(p_{(25-h)}\) falls and \(p_{(h)}\) rises, so the marginal spread \(\Delta\pi(h)\) shrinks: concavity you can see. With losses and wear, the \(i\)-th pair only pays while \(\eta_c\eta_d\,(p_{(25-i)}-w)>p_{(i)}\) — the break-even rule from section 01. (This is intuition, not the exact LP: the real battery must charge before it discharges and starts half full.)</p>

<h5>Cycles and per-unit profits (as in the sizer)</h5>
$$ \text{cycles/yr}=\frac{\sum_{\text{year}}\sum_t d_t}{\bar E} @@ \frac{\text{profit}}{\text{MWh}}=\frac{\Pi_{\text{yr}}}{\bar E} @@ \frac{\text{profit}}{\text{MW}}=\frac{\Pi_{\text{yr}}}{\bar P} $$
<p>The round-trip slider sets \(\eta_c=\eta_d=\sqrt{\text{RT}}\). The realistic estimate scales the perfect-foresight profit by the champion's capture ratio \(C\) in the 10 MW / 20 MWh study:</p>
$$ \Pi_{\text{real}}\approx C\cdot\Pi_{\text{PF}},\qquad C_{2025}=0.567,\quad C_{2026}=0.617 $$
<p>Strictly, \(C\) was measured for a 2-hour battery; for other durations it is an assumption.</p>`,
      },
      zh: {
        title: "利润对功率是线性的，对时长是边际递减的",
        chips: ["缩放论证", "LP 最优值的凹性", "排序电价的直觉", "循环次数和单位利润"],
        body: R`
<h5>价格接受者：利润和功率成正比</h5>
<p>“价格接受者”的意思是电池怎么充放都不影响电价，所以 \(p\) 就是固定的数据。记 \(\pi^*(\bar P,\bar E)\) 为最优日利润（每天 \(s_0=s_{24}=\bar E/2\)）。如果 \((c,d,s)\) 对 \((\bar P,\bar E)\) 可行，那么 \((kc,kd,ks)\) 对 \((k\bar P,k\bar E)\) 也可行：电量递推是齐次的，上下限一起放大 \(k\) 倍，起点 \(s_0=k\bar E/2\) 也对得上。目标函数是线性的，也正好乘以 \(k\)。反过来除以 \(k\) 又能变回去，所以这两个问题其实是同一个问题、换了个单位：</p>
$$ \pi^*(k\bar P,\,k\bar E)=k\,\pi^*(\bar P,\bar E) @@ \Longrightarrow\quad \pi^*(P,\,P\,h)=P\cdot\pi^*(1,\,h) $$
<p>所以“设计电池”模块只需要对每个时长 \(h\) 解一个 1 MW 的电池，再乘以你选的功率。如果电池大到能影响电价，这个论证就不成立了：收入变成 \(p(q)\,q\) 的形式，对 \(q\) 是凹的，功率也会出现边际递减。</p>

<h5>利润对时长是凹的</h5>
<p>固定 \(P=1\)。设 \(x^1, x^2\) 分别是时长 \(h_1, h_2\) 的最优解。对任意 \(\theta\in[0,1]\)，混合解 \(x^\theta=\theta x^1+(1-\theta)x^2\) 满足时长为 \(h_\theta=\theta h_1+(1-\theta)h_2\) 的所有约束，因为每条约束对 \((x,h)\) 合起来是线性的。于是</p>
$$ \pi^*(h_\theta)\ \ge\ \mathbf g^{\top}x^\theta=\theta\,\pi^*(h_1)+(1-\theta)\,\pi^*(h_2) $$
<p>这正是凹函数的定义：多加一小时的储能，最多和上一小时一样值钱，通常更少。</p>

<h5>用排好序的电价来直观理解</h5>
<p>把当天电价从小到大排：\(p_{(1)}\le\dots\le p_{(24)}\)。先不管损耗和时间先后，一个 1 MW、能存 \(h\) 小时的电池，就是在最便宜的 \(h\) 个小时买、最贵的 \(h\) 个小时卖：</p>
$$ \pi(h)\approx\sum_{i=1}^{h}\Big(p_{(25-i)}-p_{(i)}\Big) @@ \Delta\pi(h)=p_{(25-h)}-p_{(h)} $$
<p>\(h\) 每加 1，卖的那一小时更便宜一点、买的那一小时更贵一点，所以边际价差 \(\Delta\pi(h)\) 越来越小——凹性一眼就能看出来。算上损耗和磨损后，第 \(i\) 对只有在 \(\eta_c\eta_d\,(p_{(25-i)}-w)>p_{(i)}\) 时才值得做，也就是第 01 节的盈亏平衡条件。（这只是直觉，不是精确的 LP：真实电池必须先充后放，而且每天从半满开始。）</p>

<h5>循环次数和单位利润（和模块里的算法一致）</h5>
$$ \text{cycles/yr}=\frac{\sum_{\text{year}}\sum_t d_t}{\bar E} @@ \frac{\text{profit}}{\text{MWh}}=\frac{\Pi_{\text{yr}}}{\bar E} @@ \frac{\text{profit}}{\text{MW}}=\frac{\Pi_{\text{yr}}}{\bar P} $$
<p>往返效率滑块设定 \(\eta_c=\eta_d=\sqrt{\text{RT}}\)。“现实估计”是把完美预知利润乘以冠军策略在 10 MW / 20 MWh 研究里的捕获率 \(C\)：</p>
$$ \Pi_{\text{real}}\approx C\cdot\Pi_{\text{PF}},\qquad C_{2025}=0.567,\quad C_{2026}=0.617 $$
<p>严格来说，\(C\) 是在 2 小时电池上测出来的，套到别的时长上只是一个假设。</p>`,
      },
    },

    // ================================================================ 05 journey / stochastic
    journey: {
      en: {
        title: "Stochastic programs, VSS & EVPI, CVaR and spread shrinking",
        chips: ["Non-anticipativity", "WS · RP · EEV", "Why VSS = 0", "CVaR (Rockafellar–Uryasev)", "Shrink factor g", "Capture ratio"],
        body: R`
<h5>Scenarios and non-anticipativity</h5>
<p>Instead of one forecast, take \(S=50\) price scenarios \(p^\omega\) with probabilities \(\pi_\omega\), and give every scenario its own copy of the decisions \(x^\omega=(c^\omega,d^\omega,s^\omega)\):</p>
$$ \max_{x^1,\dots,x^S}\ \sum_{\omega=1}^{S}\pi_\omega\Big[\sum_t p^\omega_t\,(d^\omega_t-c^\omega_t)-w\,d^\omega_t\Big] $$
<p>Each \(x^\omega\) obeys the battery constraints, and decisions taken before we learn which scenario is true must be identical:</p>
$$ c^\omega_t=c^1_t,\quad d^\omega_t=d^1_t\qquad\forall\,\omega,\ \ t\le n_{\text{shared}} $$
<p>That is non-anticipativity: you cannot act on information you don't have yet (formally, \(x_t\) must be \(\mathcal F_t\)-measurable). \(n_{\text{shared}}=24\) fixes the whole day (two-stage day-ahead); \(n_{\text{shared}}=1\) shares only the current hour and lets later hours react per scenario — "recourse" (stochastic MPC).</p>

<h5>Three benchmark values</h5>
$$ \begin{aligned} \text{WS}&=\mathbb E_\omega\big[\max_x f(x,\omega)\big]\\ \text{RP}&=\max_x\ \mathbb E_\omega\big[f(x,\omega)\big]\\ \text{EEV}&=\mathbb E_\omega\big[f(\bar x,\omega)\big] \end{aligned} $$
<p>WS = "wait and see" (perfect foresight per scenario), RP = the stochastic solution, EEV = the plan \(\bar x=\arg\max_x f(x,\mathbb E\omega)\) built on the average scenario, evaluated on all scenarios. Then</p>
$$ \text{EVPI}=\text{WS}-\text{RP}\ \ge0,\qquad \text{VSS}=\text{RP}-\text{EEV}\ \ge0 $$
<p>Why: for every \(\omega\), \(f(x,\omega)\le\max_x f(x,\omega)\); average, then maximise over \(x\): RP ≤ WS. And \(\bar x\) is just one candidate in the RP maximisation: EEV ≤ RP.</p>

<h5>Why VSS = 0 when the whole day is first-stage</h5>
<p>With \(n_{\text{shared}}=24\) all copies are equal, \(x^\omega=x\), and the feasible set does not depend on \(\omega\) (prices appear only in the objective). The objective is linear in prices:</p>
$$ \begin{aligned} \mathbb E_\omega f(x,p^\omega)&=\textstyle\sum_\omega\pi_\omega\big[(p^\omega)^{\top}(d-c)-w\,\mathbf 1^{\top}d\big]\\ &=(\mathbb E p)^{\top}(d-c)-w\,\mathbf 1^{\top}d\\ &=f(x,\mathbb E p) \end{aligned} $$
<p>So RP and the mean-scenario problem maximise the <i>same</i> function over the <i>same</i> set: same plan, VSS = 0 exactly. Fifty scenarios collapse to their average — what phase 2 found. Stochastic programming only adds value with recourse (later decisions adapt per scenario) or a non-linear risk measure such as CVaR.</p>

<h5>CVaR, and why it is still an LP</h5>
<p>\(\text{CVaR}_\alpha\) of profit is the mean of the worst \(\alpha\) share of outcomes (\(\alpha=0.1\)). Rockafellar and Uryasev showed</p>
$$ \text{CVaR}_\alpha(X)=\max_{\eta\in\mathbb R}\Big\{\eta-\frac1\alpha\,\mathbb E\big[(\eta-X)^+\big]\Big\} $$
<p>Why: the derivative in \(\eta\) is \(1-P(X<\eta)/\alpha\); it vanishes at \(P(X\le\eta^*)=\alpha\), i.e. \(\eta^*\) is the \(\alpha\)-quantile (VaR). Plugging back in, \(\eta^*-\tfrac1\alpha\big(\alpha\eta^*-\mathbb E[X\,\mathbf 1\{X\le\eta^*\}]\big)=\mathbb E[X\mid X\le\eta^*]\). With helper variables \(z_\omega\) the whole thing stays linear:</p>
$$ \begin{aligned} \max\ &\textstyle\sum_\omega\pi_\omega X_\omega+\lambda\Big(\eta-\frac1\alpha\sum_\omega\pi_\omega z_\omega\Big)\\ \text{s.t. }&z_\omega\ge\eta-X_\omega,\quad z_\omega\ge0 \end{aligned} $$
<p>\(X_\omega\) is the profit in scenario \(\omega\) and \(\lambda\) the weight on risk.</p>

<h5>Updating the scenarios during the day</h5>
<p>The stochastic MPC (v2, re-used in v7) reweights scenarios by how well they matched today's finished hours, a tempered Bayes update:</p>
$$ \ell_\omega=-\frac{1}{2\sigma^2}\sum_{k<h}\delta_k\Big(\log\frac{1+p^\omega_k}{1+p_k}\Big)^2 @@ \delta_k=0.5^{(h-1-k)/4} $$
$$ \tilde\pi_\omega\propto\pi_\omega\,e^{\tau\ell_\omega},\qquad \pi'_\omega=(1-\phi)\,\tilde\pi_\omega+\phi\,\pi_\omega $$
<p>with \(\sigma=0.5\), \(\tau=0.3\), \(\phi=0.3\) (the floor keeps weights from collapsing onto one scenario). Each scenario is also shifted by \(\beta_j\) times its own last miss, like section 02.</p>

<h5>Spread shrinking (phase 7, F18)</h5>
<p>With \(f\) the point forecast, every scenario is pulled towards it in log space:</p>
$$ \log(1+\tilde p^\omega_t)=\log(1+f_t) @+ {}+g\,\big[\log(1+p^\omega_t)-\log(1+f_t)\big] $$
<p>\(g=1\) is the original, \(g=0\) collapses to D_weather's LP, F18 uses \(g=0.5\). Why it helps: with recourse, the model's own expected value \(\mathbb E_\omega[\max_y f(y,p^\omega)]\) is a maximum of linear functions, hence convex in the scenario prices — by Jensen it grows with dispersion. Over-dispersed scenarios show the planner money that isn't there (it expected 220% of perfect foresight and realised 36%), so it sold early to chase phantom spikes. Phase 6's hurdle did something similar by planning with wear \(w+H\), \(H=10\): trade only if \(\eta_c\eta_d(p_j-w-H)>p_i\).</p>

<h5>The capture ratio</h5>
$$ C=\frac{\sum_{D}\Pi^{\text{strategy}}_D}{\sum_{D}\Pi^{\text{PF}}_D},\qquad \Delta C_{A,B}=\frac{\sum_D\big(\Pi^{A}_D-\Pi^{B}_D\big)}{\sum_D\Pi^{\text{PF}}_D} $$
<p>A ratio of sums, not the mean of daily ratios: a daily ratio explodes on days whose bound is near zero, while the sum weights each day by how much money was at stake.</p>`,
      },
      zh: {
        title: "随机规划、VSS 与 EVPI、CVaR 和情景散布收缩",
        chips: ["非预期性", "WS · RP · EEV", "为什么 VSS = 0", "CVaR（Rockafellar–Uryasev）", "收缩系数 g", "捕获率"],
        body: R`
<h5>情景和“非预期性”</h5>
<p>不再只用一条预测，而是用 \(S=50\) 条电价情景 \(p^\omega\)，每条有概率 \(\pi_\omega\)。每条情景都配一套自己的决策 \(x^\omega=(c^\omega,d^\omega,s^\omega)\)：</p>
$$ \max_{x^1,\dots,x^S}\ \sum_{\omega=1}^{S}\pi_\omega\Big[\sum_t p^\omega_t\,(d^\omega_t-c^\omega_t)-w\,d^\omega_t\Big] $$
<p>每套 \(x^\omega\) 都要满足电池约束；而且在“还不知道哪条情景是真的”之前做的决定，必须在所有情景里一模一样：</p>
$$ c^\omega_t=c^1_t,\quad d^\omega_t=d^1_t\qquad\forall\,\omega,\ \ t\le n_{\text{shared}} $$
<p>这就是“非预期性”：不能根据还没拿到的信息行动（严格说法是 \(x_t\) 必须 \(\mathcal F_t\)-可测）。\(n_{\text{shared}}=24\) 表示全天计划一次定死（两阶段日前）；\(n_{\text{shared}}=1\) 表示只有当前这一小时共享，后面的小时可以按情景各自应变，这叫“补救”（随机 MPC）。</p>

<h5>三个基准值</h5>
$$ \begin{aligned} \text{WS}&=\mathbb E_\omega\big[\max_x f(x,\omega)\big]\\ \text{RP}&=\max_x\ \mathbb E_\omega\big[f(x,\omega)\big]\\ \text{EEV}&=\mathbb E_\omega\big[f(\bar x,\omega)\big] \end{aligned} $$
<p>WS 是“等着看”（每条情景都完美预知），RP 是随机规划的解，EEV 是先用“平均情景”定一个计划 \(\bar x=\arg\max_x f(x,\mathbb E\omega)\)，再拿到所有情景上去评估。于是</p>
$$ \text{EVPI}=\text{WS}-\text{RP}\ \ge0,\qquad \text{VSS}=\text{RP}-\text{EEV}\ \ge0 $$
<p>为什么？对每个 \(\omega\) 都有 \(f(x,\omega)\le\max_x f(x,\omega)\)；先取平均再对 \(x\) 求最大，就得到 RP ≤ WS。而 \(\bar x\) 只是 RP 那个最大化问题里的一个候选，所以 EEV ≤ RP。EVPI 是“完美信息值多少钱”，VSS 是“考虑不确定性比只看平均多赚多少”。</p>

<h5>为什么全天计划一次定死时 VSS = 0</h5>
<p>\(n_{\text{shared}}=24\) 时所有副本都相等，\(x^\omega=x\)；可行集也不依赖 \(\omega\)（电价只出现在目标函数里）。而目标函数对电价是线性的：</p>
$$ \begin{aligned} \mathbb E_\omega f(x,p^\omega)&=\textstyle\sum_\omega\pi_\omega\big[(p^\omega)^{\top}(d-c)-w\,\mathbf 1^{\top}d\big]\\ &=(\mathbb E p)^{\top}(d-c)-w\,\mathbf 1^{\top}d\\ &=f(x,\mathbb E p) \end{aligned} $$
<p>所以 RP 和“平均情景问题”是在<i>同一个</i>集合上最大化<i>同一个</i>函数：解一样，VSS 精确等于 0。50 条情景最后等价于它们的平均——这就是阶段 2 看到的现象。随机规划要真正有用，必须有“补救”（后面的决策能按情景应变），或者用 CVaR 这种非线性的风险度量。</p>

<h5>CVaR，以及它为什么还是 LP</h5>
<p>利润的 \(\text{CVaR}_\alpha\) 是最差的那 \(\alpha\) 比例结果的平均值（这里 \(\alpha=0.1\)）。Rockafellar 和 Uryasev 证明了</p>
$$ \text{CVaR}_\alpha(X)=\max_{\eta\in\mathbb R}\Big\{\eta-\frac1\alpha\,\mathbb E\big[(\eta-X)^+\big]\Big\} $$
<p>推导：对 \(\eta\) 求导得 \(1-P(X<\eta)/\alpha\)，令它为 0 得 \(P(X\le\eta^*)=\alpha\)，也就是说 \(\eta^*\) 正好是 \(\alpha\) 分位数（VaR）。代回去：\(\eta^*-\tfrac1\alpha\big(\alpha\eta^*-\mathbb E[X\,\mathbf 1\{X\le\eta^*\}]\big)=\mathbb E[X\mid X\le\eta^*]\)，正是“最差 \(\alpha\) 部分的平均”。引入辅助变量 \(z_\omega\)，整个问题仍然是线性的：</p>
$$ \begin{aligned} \max\ &\textstyle\sum_\omega\pi_\omega X_\omega+\lambda\Big(\eta-\frac1\alpha\sum_\omega\pi_\omega z_\omega\Big)\\ \text{s.t. }&z_\omega\ge\eta-X_\omega,\quad z_\omega\ge0 \end{aligned} $$
<p>\(X_\omega\) 是情景 \(\omega\) 下的利润，\(\lambda\) 是对风险的重视程度。</p>

<h5>白天怎么更新情景</h5>
<p>随机 MPC（v2，v7 里沿用）按“今天已经结束的几个小时和哪条情景对得上”来重新加权，相当于一个打了折扣的贝叶斯更新：</p>
$$ \ell_\omega=-\frac{1}{2\sigma^2}\sum_{k<h}\delta_k\Big(\log\frac{1+p^\omega_k}{1+p_k}\Big)^2 @@ \delta_k=0.5^{(h-1-k)/4} $$
$$ \tilde\pi_\omega\propto\pi_\omega\,e^{\tau\ell_\omega},\qquad \pi'_\omega=(1-\phi)\,\tilde\pi_\omega+\phi\,\pi_\omega $$
<p>其中 \(\sigma=0.5\)、\(\tau=0.3\)、\(\phi=0.3\)（这个“保底”让权重不会全压到一条情景上）。每条情景还会按自己上一小时的误差乘以 \(\beta_j\) 平移，和第 02 节一样。</p>

<h5>情景散布收缩（阶段 7 的 F18）</h5>
<p>设 \(f\) 是点预测，在对数尺度上把每条情景往它拉近：</p>
$$ \log(1+\tilde p^\omega_t)=\log(1+f_t) @+ {}+g\,\big[\log(1+p^\omega_t)-\log(1+f_t)\big] $$
<p>\(g=1\) 是原样，\(g=0\) 就退化成 D_weather 的 LP，F18 用的是 \(g=0.5\)。为什么有用？有补救时，模型自己估计的期望利润 \(\mathbb E_\omega[\max_y f(y,p^\omega)]\) 是一堆线性函数取最大，所以对情景电价是凸的——由詹森不等式，情景越分散它越大。散布过大的情景让规划器“看到”了根本不存在的钱（计划时以为能拿到完美预知的 220%，实际只有 36%），于是它为了追情景里的尖峰提前卖电。阶段 6 的“门槛”做的事情类似：规划时把磨损记成 \(w+H\)（\(H=10\)），只有 \(\eta_c\eta_d(p_j-w-H)>p_i\) 才交易。</p>

<h5>捕获率</h5>
$$ C=\frac{\sum_{D}\Pi^{\text{strategy}}_D}{\sum_{D}\Pi^{\text{PF}}_D},\qquad \Delta C_{A,B}=\frac{\sum_D\big(\Pi^{A}_D-\Pi^{B}_D\big)}{\sum_D\Pi^{\text{PF}}_D} $$
<p>是“总和之比”，不是“每天比值的平均”：上限接近 0 的日子，单日比值会爆炸；而用总和，每天的权重自然就是那天有多少钱可赚。</p>`,
      },
    },

    // ================================================================ 06 matters
    matters: {
      en: {
        title: "Spike classifier, wind power curve and degree-hours",
        chips: ["Logistic regression", "Log-loss + L2", "AUC & Brier", "Cubic power curve", "HDH / CDH"],
        body: R`
<h5>Spike-day logistic regression</h5>
<p>Label \(y_D=\mathbf 1\{\max_h p_{D,h}>500\}\). Features \(x_D\) (weather forecasts and price history, all known the day before) are standardised to z-scores.</p>
$$ q_D=P(y_D=1\mid x_D)=\sigma\big(w_0+\mathbf w^{\top}x_D\big) @@ \sigma(z)=\frac{1}{1+e^{-z}} $$
<p>Equivalently the log-odds are linear, \(\log\frac{q}{1-q}=w_0+\mathbf w^{\top}x\): one standard deviation more of feature \(j\) multiplies the odds of a spike by \(e^{w_j}\).</p>

<h5>Fitting: log-loss with an L2 penalty</h5>
$$ \min_{w_0,\mathbf w}\ \tfrac12\|\mathbf w\|^2 @+ {}+C\sum_{D}\Big[-y_D\log q_D-(1-y_D)\log(1-q_D)\Big] $$
<p>The bracket is the negative log of the Bernoulli likelihood \(q^{y}(1-q)^{1-y}\). \(C=0.05\) (strong shrinkage, chosen on 2025). Using \(\sigma'(z)=\sigma(z)\,(1-\sigma(z))\), the derivative of one day's loss in \(z\) is \(-y(1-q)+(1-y)q=q-y\), so</p>
$$ \nabla_{\mathbf w}=\mathbf w+C\sum_D\big(q_D-y_D\big)\,x_D $$
<p>The problem is convex, so the optimum is unique — every refit lands on the same answer.</p>

<h5>Scoring a probability</h5>
$$ \text{AUC}=P\big(q(X^+)>q(X^-)\big) $$
<p>for a random spike day \(X^+\) and a random calm day \(X^-\) (ties count ½) — the Mann–Whitney statistic. 0.5 is a coin flip, 1 a perfect ranking; it ignores calibration.</p>
$$ \text{BS}=\frac1N\sum_D(q_D-y_D)^2 @@ \text{BS}_{\text{clim}}=\bar y\,(1-\bar y) @@ \text{skill}=1-\frac{\text{BS}}{\text{BS}_{\text{clim}}} $$
<p>Where \(\text{BS}_{\text{clim}}\) comes from: always forecasting the base rate \(q=\bar y\), a share \(\bar y\) of days scores \((1-\bar y)^2\) and the rest scores \(\bar y^2\), so \(\bar y(1-\bar y)^2+(1-\bar y)\bar y^2=\bar y(1-\bar y)\approx0.106\) for \(\bar y\approx0.12\). The Brier score rewards both calibration and sharpness.</p>

<h5>The wind-power proxy</h5>
<p>Air of density \(\rho\) crosses a rotor of area \(A\) at speed \(v\): mass flow \(\rho A v\), each kilogram carrying \(\tfrac12v^2\) of kinetic energy:</p>
$$ P_{\text{wind}}=\tfrac12\,\rho\,A\,v^{3} $$
<p>The generic turbine curve in <code>weather.py</code> (\(v\) = 100 m wind speed in m/s) keeps that cube between cut-in and rated speed:</p>
$$ \text{cf}(v)=\begin{cases}0, & v<3\\[2pt] \dfrac{v^{3}-3^{3}}{12^{3}-3^{3}}, & 3\le v\le12\\[2pt] 1, & 12<v\le25\\[2pt] 0, & v>25\end{cases} $$
<p>It is continuous at 3 and 12. Doubling the wind from 5 to 10 m/s raises cf from 0.058 to 0.572 — almost ten times. The proxy averages cf over the three wind sites, \(\overline{\text{cf}}=\tfrac13\sum_i\text{cf}(v_i)\), not cf of the average speed: cf is convex on [3, 12], so by Jensen the two differ.</p>

<h5>Heating and cooling degree-hours</h5>
$$ \text{HDH}_h=\max(0,\,18-T_h) @@ \text{CDH}_h=\max(0,\,T_h-20) $$
<p>\(T_h\) is the mean 2 m forecast temperature of Calgary and Edmonton (°C); daily features average the 24 hours. Demand is roughly V-shaped in temperature (heating below ~18 °C, air conditioning above ~20 °C); the two hinge functions turn the V into straight lines a model can use. A combined "tightness" index adds evening wind:</p>
$$ \text{tight}_D=\frac{\text{HDH}_D+2\,\text{CDH}_D}{10}-\text{cf}^{\,\text{eve}}_D $$
<p>High demand and a calm evening is the classic recipe for a spike.</p>

<h5>Feature importance (gain share)</h5>
$$ \text{share}_j=\frac{\sum_{\text{splits on }j}\text{Gain}}{\sum_{\text{all splits}}\text{Gain}} $$
<p>where the gain of a split is the drop in (weighted) squared loss it achieves; shares are averaged over the monthly refits.</p>`,
      },
      zh: {
        title: "尖峰分类器、风机功率曲线和度时",
        chips: ["逻辑回归", "对数损失 + L2", "AUC 和 Brier", "三次方功率曲线", "采暖 / 制冷度时"],
        body: R`
<h5>尖峰日的逻辑回归</h5>
<p>标签 \(y_D=\mathbf 1\{\max_h p_{D,h}>500\}\)：当天最高价超过 500 记 1，否则记 0。特征 \(x_D\)（天气预报和历史电价，全是前一天就知道的）先标准化成 z 分数。</p>
$$ q_D=P(y_D=1\mid x_D)=\sigma\big(w_0+\mathbf w^{\top}x_D\big) @@ \sigma(z)=\frac{1}{1+e^{-z}} $$
<p>换个写法，对数几率是线性的：\(\log\frac{q}{1-q}=w_0+\mathbf w^{\top}x\)。意思是：第 \(j\) 个特征每多一个标准差，出尖峰的“几率”（odds）就乘以 \(e^{w_j}\)。</p>

<h5>怎么拟合：对数损失加 L2 惩罚</h5>
$$ \min_{w_0,\mathbf w}\ \tfrac12\|\mathbf w\|^2 @+ {}+C\sum_{D}\Big[-y_D\log q_D-(1-y_D)\log(1-q_D)\Big] $$
<p>方括号里是伯努利似然 \(q^{y}(1-q)^{1-y}\) 取负对数。\(C=0.05\)，惩罚很强（在 2025 年上选的）。利用 \(\sigma'(z)=\sigma(z)\,(1-\sigma(z))\)，单日损失对 \(z\) 的导数是 \(-y(1-q)+(1-y)q=q-y\)，于是</p>
$$ \nabla_{\mathbf w}=\mathbf w+C\sum_D\big(q_D-y_D\big)\,x_D $$
<p>这个问题是凸的，最优解唯一——每次重训都会落到同一个答案上。梯度的形式也很好记：“预测概率减真实标签”，再乘特征。</p>

<h5>怎么评价一个概率预测</h5>
$$ \text{AUC}=P\big(q(X^+)>q(X^-)\big) $$
<p>随便抽一个尖峰日 \(X^+\) 和一个平静日 \(X^-\)，模型给尖峰日的概率更高的可能性有多大（并列算一半）——也就是 Mann–Whitney 统计量。0.5 等于抛硬币，1 是完美排序；它只看排序，不管概率准不准。</p>
$$ \text{BS}=\frac1N\sum_D(q_D-y_D)^2 @@ \text{BS}_{\text{clim}}=\bar y\,(1-\bar y) @@ \text{skill}=1-\frac{\text{BS}}{\text{BS}_{\text{clim}}} $$
<p>\(\text{BS}_{\text{clim}}\) 是怎么来的：如果每天都报历史平均频率 \(q=\bar y\)，有 \(\bar y\) 比例的日子得分 \((1-\bar y)^2\)，其余日子得分 \(\bar y^2\)，合起来 \(\bar y(1-\bar y)^2+(1-\bar y)\bar y^2=\bar y(1-\bar y)\)；\(\bar y\approx0.12\) 时约为 0.106。Brier 分数既奖励“报得准”（校准），也奖励“敢下判断”（锐度）。</p>

<h5>风电出力代理</h5>
<p>密度为 \(\rho\) 的空气以速度 \(v\) 穿过面积为 \(A\) 的风轮：每秒流过的质量是 \(\rho A v\)，每千克带着 \(\tfrac12v^2\) 的动能，乘起来</p>
$$ P_{\text{wind}}=\tfrac12\,\rho\,A\,v^{3} $$
<p><code>weather.py</code> 里的通用风机曲线（\(v\) 是 100 米风速，单位 m/s）在切入风速和额定风速之间保留了这个三次方：</p>
$$ \text{cf}(v)=\begin{cases}0, & v<3\\[2pt] \dfrac{v^{3}-3^{3}}{12^{3}-3^{3}}, & 3\le v\le12\\[2pt] 1, & 12<v\le25\\[2pt] 0, & v>25\end{cases} $$
<p>在 3 和 12 处都是连续的。风速从 5 m/s 翻倍到 10 m/s，cf 从 0.058 变成 0.572——将近十倍，这就是为什么风一停电价就容易飞。代理值是三个风电站点 cf 的平均 \(\overline{\text{cf}}=\tfrac13\sum_i\text{cf}(v_i)\)，而不是“平均风速的 cf”：cf 在 [3, 12] 上是凸的，由詹森不等式，两者并不相等。</p>

<h5>采暖度时和制冷度时</h5>
$$ \text{HDH}_h=\max(0,\,18-T_h) @@ \text{CDH}_h=\max(0,\,T_h-20) $$
<p>\(T_h\) 是卡尔加里和埃德蒙顿 2 米气温预报的平均（°C），日特征就是 24 小时的平均。用电量对气温大致是个“V”字：低于 18 °C 左右要供暖，高于 20 °C 左右开空调。这两个“折线函数”把 V 字拆成两条直线，模型就好用了。再把傍晚的风加进来，得到一个“紧张度”指数：</p>
$$ \text{tight}_D=\frac{\text{HDH}_D+2\,\text{CDH}_D}{10}-\text{cf}^{\,\text{eve}}_D $$
<p>用电多、傍晚又没风，就是出尖峰的经典配方。</p>

<h5>特征重要性（增益占比）</h5>
$$ \text{share}_j=\frac{\sum_{\text{splits on }j}\text{Gain}}{\sum_{\text{all splits}}\text{Gain}} $$
<p>一次分裂的“增益”是它让（加权）平方损失下降了多少；占比在每月重训的模型上取平均。</p>`,
      },
    },

    // ================================================================ 07 live
    live: {
      en: {
        title: "A day-level bootstrap for the capture difference",
        chips: ["The statistic", "Resampling days", "Percentile interval", "What a CI means", "Why forward tests are clean"],
        body: R`
<h5>The statistic</h5>
<p>After \(n\) settled days, with \(\Delta_i=\Pi^{\text{switch}}_i-\Pi^{D}_i\) the profit difference and \(\text{PF}_i\) the perfect-foresight profit of day \(i\):</p>
$$ \hat\theta=\frac{\sum_{i=1}^{n}\Delta_i}{\sum_{i=1}^{n}\text{PF}_i} $$
<p>the difference in capture ratio (same ratio-of-sums logic as section 05).</p>

<h5>Resampling days</h5>
<p>Repeat \(B=2000\) times: draw \(n\) indices \(i^*_1,\dots,i^*_n\) uniformly <i>with replacement</i> from \(\{1,\dots,n\}\) and recompute</p>
$$ \hat\theta^{*}_b=\frac{\sum_{k=1}^{n}\Delta_{i^*_k}}{\sum_{k=1}^{n}\text{PF}_{i^*_k}},\qquad b=1,\dots,B $$
<p>The idea: the observed days stand in for the unknown population of days, so the spread of \(\hat\theta^*\) around \(\hat\theta\) imitates the spread of \(\hat\theta\) around the truth \(\theta\).</p>

<h5>The percentile interval</h5>
$$ \text{CI}_{90\%}=\Big[\hat\theta^*_{(0.05)},\ \hat\theta^*_{(0.95)}\Big] @@ \widehat P(\theta>0)=\frac1B\sum_{b}\mathbf 1\{\hat\theta^*_b>0\} $$
<p>shown once \(n\ge10\). Days, not hours, are resampled because hours inside a day are strongly dependent; resampling whole days keeps that structure.</p>
<div class="mb-note"><b>What the interval means.</b> If the test were repeated on fresh days from the same "climate", intervals built this way would contain the true \(\theta\) roughly 90% of the time. It is not "a 90% probability that \(\theta\) is in this interval", and the share above zero is a bootstrap summary, not a p-value.</div>
<div class="mb-note warn"><b>Caveats.</b> Consecutive days are correlated (weather regimes last several days), so a plain bootstrap can be too narrow; a block bootstrap would widen it. And one spike day can carry as much money as thirty calm days, so with few spike days the interval stays wide.</div>

<h5>Why a forward test is clean</h5>
<p>The plan for day \(D\) is written to disk before \(D\) starts, so it is \(\mathcal F_{D-1}\)-measurable by construction — no choice can be made after seeing the outcome. Missed nights stay missing: dropping days selectively would bias \(\hat\theta\) if missingness were related to prices.</p>`,
      },
      zh: {
        title: "按天重抽样的 bootstrap：捕获率差值的置信区间",
        chips: ["统计量", "按天重抽样", "百分位区间", "置信区间到底是什么意思", "为什么前向测试干净"],
        body: R`
<h5>统计量</h5>
<p>结算了 \(n\) 天之后，记 \(\Delta_i=\Pi^{\text{switch}}_i-\Pi^{D}_i\) 为第 \(i\) 天两种策略的利润差，\(\text{PF}_i\) 为那天的完美预知利润：</p>
$$ \hat\theta=\frac{\sum_{i=1}^{n}\Delta_i}{\sum_{i=1}^{n}\text{PF}_i} $$
<p>这就是两者捕获率之差（和第 05 节一样，是“总和之比”）。</p>

<h5>按天重抽样</h5>
<p>重复 \(B=2000\) 次：从 \(\{1,\dots,n\}\) 里<i>有放回地</i>随机抽 \(n\) 个编号 \(i^*_1,\dots,i^*_n\)，重新算一遍</p>
$$ \hat\theta^{*}_b=\frac{\sum_{k=1}^{n}\Delta_{i^*_k}}{\sum_{k=1}^{n}\text{PF}_{i^*_k}},\qquad b=1,\dots,B $$
<p>思路是：手里这 \(n\) 天就当作“所有可能日子”的缩影；\(\hat\theta^*\) 围绕 \(\hat\theta\) 的波动，模仿的是 \(\hat\theta\) 围绕真实值 \(\theta\) 的波动。</p>

<h5>百分位区间</h5>
$$ \text{CI}_{90\%}=\Big[\hat\theta^*_{(0.05)},\ \hat\theta^*_{(0.95)}\Big] @@ \widehat P(\theta>0)=\frac1B\sum_{b}\mathbf 1\{\hat\theta^*_b>0\} $$
<p>攒够 \(n\ge10\) 天才显示。抽的是“天”而不是“小时”，因为同一天里的各小时高度相关；整天整天地抽，才能把这种相关结构保留下来。</p>
<div class="mb-note"><b>区间到底是什么意思？</b>如果在同样“气候”下换一批新的日子重做这个测试，用这种方法造出来的区间，大约 90% 的时候会盖住真实的 \(\theta\)。它不是“\(\theta\) 有 90% 的概率落在这个区间里”；“大于 0 的比例”也只是 bootstrap 的一个概括，不是 p 值。</div>
<div class="mb-note warn"><b>需要小心的地方。</b>相邻的日子也是相关的（一种天气形势往往持续好几天），所以普通 bootstrap 给出的区间可能偏窄，用分块 bootstrap 会更宽。另外一个尖峰日赚的钱可能抵得上三十个平静日，尖峰日少的时候区间自然很宽。</div>

<h5>为什么前向测试是干净的</h5>
<p>第 \(D\) 天的计划在 \(D\) 开始之前就写进文件，所以它天生就是 \(\mathcal F_{D-1}\)-可测的——不可能看了结果再做选择。错过的晚上就记为缺失、绝不补：如果“缺不缺”和电价有关，挑着删日子会让 \(\hat\theta\) 产生偏差。</p>`,
      },
    },

    // ================================================================ 08 methods
    methods: {
      en: {
        title: "Hold-out logic, the winner's curse and no look-ahead",
        chips: ["Selection bias", "How big is the luck?", "Why a hold-out works", "Filtrations", "Price-taker caveat"],
        body: R`
<h5>Selection bias (the winner's curse)</h5>
<p>Try \(M\) strategies on the design year. Each observed score is the true capture plus noise from a finite set of days, \(\hat C_m=C_m+\varepsilon_m\), \(\mathbb E\varepsilon_m=0\). Pick the best, \(\hat m=\arg\max_m\hat C_m\). Then</p>
$$ \mathbb E\big[\hat C_{\hat m}\big]=\mathbb E\Big[\max_m\big(C_m+\varepsilon_m\big)\Big]\ \ge\ \max_m C_m\ \ge\ \mathbb E\big[C_{\hat m}\big] $$
<p>First inequality: for the truly best \(m^0\), \(\max_m(C_m+\varepsilon_m)\ge C_{m^0}+\varepsilon_{m^0}\); take expectations. Second: \(C_{\hat m}\le\max_m C_m\) always. The winning in-sample score is optimistic twice over.</p>

<h5>How big is the luck?</h5>
<p>If all \(C_m\) are equal and \(\varepsilon_m\sim N(0,\sigma^2)\) independently,</p>
$$ \mathbb E\big[\hat C_{\hat m}\big]-C=\sigma\,\mathbb E\Big[\max_{m\le M}Z_m\Big]\ \approx\ \sigma\sqrt{2\ln M} $$
<p>(the approximation is rough for small \(M\)). With \(M=20\) and \(\sigma=2\) pp, \(\mathbb E[\max Z]\approx1.87\): about 3.7 pp of pure luck — the size of the phase 4 and phase 6 "improvements" that vanished on 2026.</p>

<h5>Why the hold-out fixes it — once</h5>
<p>On a hold-out year the noise \(\varepsilon'_m\) is independent of the design noise that drove the choice of \(\hat m\), so</p>
$$ \mathbb E\big[\hat C'_{\hat m}\mid\hat m\big]=C_{\hat m} $$
<p>an unbiased score for the chosen strategy. But only if you look once: every look-then-choose turns the hold-out into design data. That is why 2026 counts as "used up" after phase 7, and why the live test exists.</p>

<h5>No look-ahead as a filtration</h5>
$$ \mathcal F_{D-1}\subseteq\mathcal F_{D,0}\subseteq\mathcal F_{D,1}\subseteq\cdots @@ \mathcal F_{D,h}=\mathcal F_{D-1}\vee\sigma\big(p_{D,0},\dots,p_{D,h-1}\big) $$
<p>Every decision for hour \(h\) of day \(D\) must be \(\mathcal F_{D,h}\)-measurable — information only grows. Weather inputs respect this by using forecasts actually issued at the time (day-1 runs for hours 0–17, day-2 runs for 18–23), and a re-run on truncated data reproduces the results.</p>

<h5>The price-taker caveat</h5>
<p>If the battery moved the price linearly, \(p_t=p^0_t-k\,(d_t-c_t)\) with \(k>0\), revenue would become</p>
$$ \sum_t p^0_t\,(d_t-c_t)-k\sum_t(d_t-c_t)^2 $$
<p>a concave quadratic program with diminishing returns to power. The profits on this site are therefore an upper bound for a battery large enough to matter.</p>`,
      },
      zh: {
        title: "留出期的逻辑、赢家诅咒和“不看未来”",
        chips: ["选择偏差", "运气能有多大", "为什么留出期管用", "信息流（滤子）", "价格接受者假设"],
        body: R`
<h5>选择偏差（赢家诅咒）</h5>
<p>在设计年上试 \(M\) 个策略。每个看到的分数 = 真实捕获率 + 有限天数带来的噪声：\(\hat C_m=C_m+\varepsilon_m\)，\(\mathbb E\varepsilon_m=0\)。挑分数最高的那个，\(\hat m=\arg\max_m\hat C_m\)。那么</p>
$$ \mathbb E\big[\hat C_{\hat m}\big]=\mathbb E\Big[\max_m\big(C_m+\varepsilon_m\big)\Big]\ \ge\ \max_m C_m\ \ge\ \mathbb E\big[C_{\hat m}\big] $$
<p>第一个不等号：对真正最好的那个 \(m^0\)，一定有 \(\max_m(C_m+\varepsilon_m)\ge C_{m^0}+\varepsilon_{m^0}\)，两边取期望即可。第二个：\(C_{\hat m}\le\max_m C_m\) 永远成立。所以“样本内冠军”的分数是双重乐观的：既高估了它自己，它也未必是真冠军。</p>

<h5>运气能有多大</h5>
<p>假设所有 \(C_m\) 其实一样，噪声 \(\varepsilon_m\sim N(0,\sigma^2)\) 相互独立：</p>
$$ \mathbb E\big[\hat C_{\hat m}\big]-C=\sigma\,\mathbb E\Big[\max_{m\le M}Z_m\Big]\ \approx\ \sigma\sqrt{2\ln M} $$
<p>（\(M\) 小的时候这个近似比较粗。）\(M=20\)、\(\sigma=2\) 个百分点时，\(\mathbb E[\max Z]\approx1.87\)：大约 3.7 个点纯粹是运气——和阶段 4、阶段 6 那些到 2026 年就消失的“提升”差不多大。</p>

<h5>为什么留出期能解决问题——但只能用一次</h5>
<p>在留出年上，噪声 \(\varepsilon'_m\) 和挑选 \(\hat m\) 时用到的设计年噪声相互独立，所以</p>
$$ \mathbb E\big[\hat C'_{\hat m}\mid\hat m\big]=C_{\hat m} $$
<p>对选中的策略是无偏的。前提是只看一次：每“看一眼再做选择”，留出期就变成了设计数据。这就是为什么阶段 7 之后 2026 年算“用掉了”，也是做实盘测试的原因。</p>

<h5>把“不看未来”写成信息流</h5>
$$ \mathcal F_{D-1}\subseteq\mathcal F_{D,0}\subseteq\mathcal F_{D,1}\subseteq\cdots @@ \mathcal F_{D,h}=\mathcal F_{D-1}\vee\sigma\big(p_{D,0},\dots,p_{D,h-1}\big) $$
<p>第 \(D\) 天第 \(h\) 小时的每个决定都必须 \(\mathcal F_{D,h}\)-可测——信息只会越来越多，不会“穿越”。天气输入用的是当时真实发布过的预报（0–17 点用提前一天的，18–23 点用提前两天的）；用截断的数据重跑，结果一致。</p>

<h5>价格接受者假设的代价</h5>
<p>如果电池会线性地压低电价，\(p_t=p^0_t-k\,(d_t-c_t)\)，\(k>0\)，收入就变成</p>
$$ \sum_t p^0_t\,(d_t-c_t)-k\sum_t(d_t-c_t)^2 $$
<p>这是一个凹的二次规划，功率也会边际递减。所以对于大到能影响市场的电池，本站的利润只是一个上限。</p>`,
      },
    },
  };

  // ------------------------------------------------------------------ phase-card equations
  const PHASE = {
    1: [R`\bar p_h=\tfrac1{30}\textstyle\sum_{k=1}^{30}p_{D-k,h}`,
        "Buy in the 2 hours with the lowest 30-day mean, sell in the 2 highest.",
        "在 30 天同小时均价最低的 2 小时买、最高的 2 小时卖。"],
    2: [R`\log(1{+}\hat p'_k)=\log(1{+}\hat p_k)+\beta_{j}\,e_{h-1}`,
        "j = k−h+1; β_j is the lag-j autocorrelation of past log errors.",
        "j = k−h+1；β_j 是过去对数误差在滞后 j 处的自相关。"],
    3: [R`q_D=\sigma\big(w_0+\mathbf w^{\top}x_D\big)`,
        "Logistic spike-day probability; it sets the share of spike scenarios.",
        "逻辑回归给出尖峰日概率，决定尖峰情景占多少。"],
    4: [R`\mathbb E\big[\max_m\hat C_m\big]\ \ge\ \max_m C_m`,
        "The best in-sample score is biased upwards — the winner's curse.",
        "样本内最高分天生偏高——赢家诅咒。"],
    5: [R`\hat p=w\,\hat p_{\text{GBM+wx}}+(1-w)\,\bar p^{30},\ w=0.5`,
        "Weather-informed LightGBM blended with the 30-day profile.",
        "加了天气的 LightGBM 和 30 天均值按 0.5 混合。"],
    6: [R`\max_{x}\ \textstyle\sum_\omega\pi_\omega\,f\big(x,p^\omega\big)`,
        "50 weather-centred scenarios, recourse after the current hour.",
        "50 条围绕天气预测的情景，当前小时之后可补救。"],
    7: [R`\tilde\ell^{\,\omega}=\ell^{f}+g\,(\ell^{\,\omega}-\ell^{f}),\ g=\tfrac12`,
        "ℓ = log(1+p): every scenario pulled halfway to the point forecast.",
        "ℓ = log(1+p)：每条情景往点预测拉近一半。"],
    8: [R`\hat\theta^*=\frac{\sum_k\Delta_{i^*_k}}{\sum_k\mathrm{PF}_{i^*_k}}`,
        "Day-level bootstrap of the capture difference, 90% percentile CI.",
        "按天 bootstrap 捕获率差值，取 90% 百分位区间。"],
  };

  // ------------------------------------------------------------------ rendering
  function K(tex, display) {
    if (!window.katex) return '<code class="mb-tex">' + tex.replace(/</g, "&lt;") + "</code>";
    try {
      return katex.renderToString(tex, { displayMode: display, throwOnError: false, strict: "ignore", output: "htmlAndMathml" });
    } catch (e) {
      console.warn("KaTeX", e);
      return '<code class="mb-tex">' + tex.replace(/</g, "&lt;") + "</code>";
    }
  }
  function texify(html, no) {
    let n = 0;
    html = html.replace(/\\\(([\s\S]+?)\\\)/g, (m, tex) => K(tex, false));
    html = html.replace(/\$\$([\s\S]+?)\$\$/g, (m, tex) => {
      n += 1;
      tex = tex.trim();
      let m_;
      if (tex.includes("@@") || tex.includes("@+")) {          // stacked variant for narrow screens
        const cont = tex.includes("@+"), parts = tex.split(cont ? "@+" : "@@").map((x) => x.trim());
        const wide = parts.join(cont ? " " : String.raw`\qquad `);
        const nar = cont ? String.raw`\begin{aligned}&` + parts.join(String.raw`\\&\qquad `) + String.raw`\end{aligned}`
                         : String.raw`\begin{gathered}` + parts.join(String.raw`\\[4pt]`) + String.raw`\end{gathered}`;
        m_ = '<div class="eq-w">' + K(wide, true) + '</div><div class="eq-nw">' + K(nar, true) + "</div>";
      } else m_ = K(tex, true);
      return '<div class="eq"><div class="eq-m">' + m_ + '</div><span class="eq-n">(' + no + "." + n + ")</span></div>";
    });
    return { html, n };
  }

  const state = { lang: "en", open: new Set() };

  function build(el) {
    const key = el.dataset.math, note = NOTES[key];
    if (!note) return;
    const L = state.lang === "zh" ? "zh" : "en", c = note[L], u = UI[L];
    const no = parseInt(el.dataset.no || "0", 10) || 0;
    const { html, n } = texify(c.body, no);
    const open = state.open.has(key), id = "mb-" + key;
    el.classList.toggle("open", open);
    el.innerHTML =
      '<button class="mb-head" type="button" aria-expanded="' + open + '" aria-controls="' + id + '">' +
        '<span class="mb-sig" aria-hidden="true">∑</span>' +
        '<span class="mb-titles"><span class="mb-k">' + u.kicker.replace(/^∑\s*/, "") + '</span><span class="mb-t">' + c.title + "</span></span>" +
        '<span class="mb-chev" aria-hidden="true"></span>' +
      "</button>" +
      '<div class="mb-chips">' + c.chips.map((x) => "<span>" + x + "</span>").join("") + "</div>" +
      '<div class="mb-body" id="' + id + '"><div class="mb-in">' + html + "</div></div>" +
      '<button class="mb-toggle" type="button" aria-expanded="' + open + '" aria-controls="' + id + '">' +
        '<span class="lbl">' + (open ? u.less : u.more) + '</span><span class="cnt">' + u.eqs(n) + '</span><span class="arr" aria-hidden="true">↓</span></button>';
    const body = el.querySelector(".mb-body");
    body.style.maxHeight = open ? "none" : "";
    const toggle = () => setOpen(el, !el.classList.contains("open"));
    body.addEventListener("transitionend", (e) => {
      if (e.target === body && e.propertyName === "max-height" && el.classList.contains("open")) body.style.maxHeight = "none";
    });
    el.querySelector(".mb-head").addEventListener("click", toggle);
    el.querySelector(".mb-toggle").addEventListener("click", toggle);
  }

  function setOpen(el, open) {
    const key = el.dataset.math, body = el.querySelector(".mb-body"), u = UI[state.lang === "zh" ? "zh" : "en"];
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches || /[?&]static\b/.test(location.search);
    open ? state.open.add(key) : state.open.delete(key);
    el.querySelectorAll("[aria-expanded]").forEach((b) => b.setAttribute("aria-expanded", open));
    el.querySelector(".mb-toggle .lbl").textContent = open ? u.less : u.more;
    if (open) {
      el.classList.add("open");
      if (reduce) { body.style.maxHeight = "none"; return; }
      body.style.maxHeight = body.scrollHeight + "px";
    } else {
      if (reduce) { el.classList.remove("open"); body.style.maxHeight = ""; return; }
      body.style.maxHeight = body.scrollHeight + "px";
      void body.offsetHeight;                 // reflow so the collapse animates from the full height
      el.classList.remove("open");
      body.style.maxHeight = "";
      const top = el.getBoundingClientRect().top;
      if (top < 0) el.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  }

  function mountAll(lang) {
    if (lang) state.lang = lang;
    document.querySelectorAll(".mathbox[data-math]").forEach(build);
  }

  function phaseEq(p, lang) {
    const e = PHASE[p];
    if (!e) return "";
    return '<div class="ph-eq">' + K(e[0], true) + '<div class="ph-eq-cap">' + (lang === "zh" ? e[2] : e[1]) + "</div></div>";
  }

  window.MathNotes = { mountAll, setLang: mountAll, phaseEq, open: (key, on = true) => {
    const el = document.querySelector('.mathbox[data-math="' + key + '"]'); if (el) setOpen(el, on); } };
})();
