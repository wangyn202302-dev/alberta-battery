# Alberta battery storage dispatch

**Live site:** https://chinookforecast.github.io/


How much money can a 10 MW / 20 MWh battery make in Alberta's electricity market (AESO pool price), and how close can realistic strategies get to the theoretical maximum?

Data: AESO hourly pool prices, 2025-01-01 to 2026-12-08 (`src/fetch_prices.py`). Battery parameters: `src/config.py`.

## Results so far (profit, CAD)

| Strategy | Sees the future? | 2025 | 2026 (to Dec 8) |
|---|---|---|---|
| Linear program, perfect foresight (daily) | yes, today's prices | 1,153,000 | 759,000 |
| Fixed clock (cheapest / priciest hours of past 30 days) | no | 272,000 | 195,000 |
| Threshold (past 30-day percentiles) | no | 142,000 | 100,000 |
| Persistence (assume tomorrow = today) | no | 137,000 | 99,000 |

The best simple rule captures about 24% of the perfect-foresight upper bound. Closing that gap is the next phase: price forecasting, rolling-horizon optimization, and stochastic programming over price scenarios.

## Phase 2: no peeking at the future (2025-03-01 to 2026-12-08, 648 days)

Share of the perfect-foresight profit captured (1,780,004 CAD over these days):

| Strategy | Capture |
|---|---|
| Hourly MPC + intraday forecast correction | 52% |
| Day-ahead LP on point forecast (LightGBM blend) | 48% |
| Stochastic MPC, 50 scenarios, reweight + shift | 45% |
| Two-stage day-ahead stochastic program | 42% |
| Fixed clock rule | 25% |

Findings: forecasting plus optimization doubles the best rule. Re-planning only helps when new information enters (intraday correction). The stochastic program did not beat the point forecast because the scenarios are biased high and do not discriminate spike days; with a fully first-stage day schedule the objective is linear in price, so the two-stage plan equals the plan on the scenario mean (VSS = 0). A CVaR term cuts the worst day by about a third at a small cost in mean profit. About 61% of the upper bound sits in 80 spike days that no model here anticipates.

## Phase 3: calibrated scenarios + spike-day probability

Spike-day model (logistic regression, monthly refit, D-1 info only): AUC 0.68 (2026 hold-out 0.70); the top 20% riskiest days contain 42% of spike days. AESO's public historical forecast report only keeps near-real-time forecast vintages, so it cannot be used as day-ahead information. v2 scenarios: 80% coverage of the 10-90% band, spike scenarios 20% on spike days vs 12% on calm days.

Stochastic MPC with v2 scenarios: 49.9% capture (up from 44.9%), best of all strategies on spike days (60.5% vs 57.4%) but weak on calm days (33% vs 44%) because scenario spread makes it overtrade. Deterministic MPC with intraday correction remains best overall at 52.1%.

## Phase 4: combining deterministic and stochastic MPC (2025 tuning, 2026 hold-out)

With parameters chosen on 2025 only and frozen, no combination beats deterministic MPC with intraday correction on the 2026 hold-out (52.4%). Switching by spike probability: no gain (best +0.3 pts, 90% bootstrap interval -1.6 to +2.6). A calm-day-tuned stochastic MPC topped 2025 in-sample (53.2%) but fell to 47.2% on hold-out: clear overfitting. An oracle switch would reach 62.6%, so picking the right days is worth ~10 points, but the current spike model cannot pick them. Next lever: real day-ahead supply information, now being archived hourly.

## Layout
- `src/battery_lp.py` reusable LP; `src/lp_optimal.py` perfect foresight; `src/baselines.py` rules; `src/eda.py` price analysis
- `src/forecast.py` day-ahead point forecasts and scenarios (no look-ahead)
- `src/rolling_mpc.py` day-ahead and hourly MPC; `src/stochastic.py` scenario LP with non-anticipativity, stochastic MPC, CVaR
- `src/archive_aeso.py` hourly snapshots of AESO real-time reports that have no public history (supply/demand, 7-day available capability by fuel, supply surplus, forecast vintages) into `data/archive/`
- `analysis/`, `results/*/` figures, CSVs and Chinese summaries

## Nightly job

`src/nightly.sh` (started on the Mac by launchd through `src/nightly_launch.py`) pulls the latest code, runs paper trading and the oil & gas update, builds the site into `.site_build`, checks it with `src/check_site.py`, publishes it to chinookforecast.github.io only if both pass, and pushes the day's data (prices, forecast history, weather, plans, ledger, oil & gas) back to this repository. If the pull fails it still trades but does not publish.

### Nightly on GitHub (in use since 2026-12-20; the Mac job is unloaded)

`.github/workflows/nightly.yml` runs the same script on GitHub Actions. GitHub's scheduled runs started about 7 hours late every night from 2026-12-21, and a Claude scheduled task could not start the run instead (its sessions cannot be given access to this repository, so GitHub answers 403). So the workflow uses "keeper" runs: started at 11:00, 14:30 and 17:50 Alberta time (Alberta Time, UTC-6 all year since 2026-11-01), each one waits on the runner until 23:20 if that is at most 5 h 30 min away and then runs live, otherwise it runs at once. Together they cover a start delay from 0 to about 12 hours. A plain run at 23:25 settles and refreshes the site when it comes, and a day with no plan by 00:45 is reported once.

- **Problems:** `nightly.sh` lists problems (failed pull, trading, oil & gas, build or check, push, and on the last try a day with no frozen plan) and exits 1; the workflow then opens or comments on an issue labelled `nightly`, which GitHub emails to the repository owner.
- **Real-browser check:** `src/shot_site.py` opens every page (English and Chinese, desktop and phone) in Chromium before publishing; a JavaScript error or a page that fails to load stops the publish. Screenshots are kept as the run's `site-shots` artifact, and manual check/publish runs also put them on the `site-shots` branch.
- Frozen plan `.npz` files are committed, because the next night's runner settles from them.

To switch over (done 2026-12-20):
1. Settings > Secrets and variables > Actions: add `EIA_API_KEY` (from `secrets/eia_api_key.txt`) and `PAGES_TOKEN` (fine-grained personal access token, repository chinookforecast/chinookforecast.github.io, Contents: read and write).
2. Actions > Nightly update > Run workflow, mode `check` (build and test only), then mode `live`.
3. After a good live run: `launchctl unload` the Mac job, then uncomment the `schedule` in the workflow. Never run both, or two machines try to freeze the same day.

## Phase 5: weather forecasts

Adding archived day-ahead weather forecasts (temperature, 100 m wind, solar radiation; Open-Meteo Previous Runs, no look-ahead) to the price forecast lifts MPC + correction from 52.4% to **61.7%** of perfect foresight on the 2026 hold-out (+9.2 pp, 90% CI +5.7 to +13.2). Wind is the single most important feature. See `results/v5/summary.md`.

## Phase 6: stochastic MPC rematch

Scenarios rebuilt around the weather forecast are better (lower CRPS), but stochastic MPC still loses to D_weather on calm days; no 2025-chosen rule beats 61.7% on 2026. See `results/v6/summary.md`.

## Phase 7: why stochastic MPC loses on calm days

Cause is scenario spread (spike fat tail + calm noise), not intraday conditioning. Shrinking spread (g=0.5) closes the calm-day gap; switch rule reaches 63.2% vs 61.7% on 2026 but CI includes 0 and the hold-out had been seen. D_weather stays champion. See `results/v7/summary.md`.

## Phase 8: daily paper trading (live forward test)

`src/paper_trade.py daily` runs every night (on GitHub from 23:25 Alberta time; on the Mac it was 00:10): appends new prices, settles yesterday's frozen plans on actual prices, and freezes today's plan (zero look-ahead by construction). Historical replay reproduces results/v7 daily profits exactly. Ledger in `data/paper/ledger.csv`; see `data/paper/README.txt`.

## Phase 9: shadow strategies (experiment, from 2026-12-21)

Two ideas run next to the live paper trades without changing them (`src/shadow.py`): a calm-day hurdle (on low-spike-chance days the plan treats each discharged MWh as 4 or 10 C$ more costly, so it only cycles on wider spreads) and an intraday re-forecast that corrects the rest of the day with a weighted mean of all of today's errors instead of only the last one. They are settled from the same frozen plans into `data/paper/shadow_ledger.csv` and `shadow_summary.csv`, and the site shows them as an experiment. `src/run_v8.py` chose the parameters on 2025 (`results/v8/summary.md`); 2026 had already been used for earlier choices and disagrees with the 2025 pick for the hurdle, so the only clean test is the live days from 2026-12-21 on.

## Oil & gas review (2026-12-20)

- Daily WTI / Henry Hub bands: no look-ahead found (EWMA uses returns up to the last published day; lambda 0.94 is the RiskMetrics constant, not tuned). Replayed coverage is close to 80% (WTI 81%, HH 82%).
- Monthly nowcast: WCS beats copying the last official number by a wide margin, but its 80% band is too wide (it caught 90% when replayed the way it is made). Alberta gas: two months ahead it beats copying (22% vs 25% average miss), one month ahead it loses (16.5% vs 15.6%), and its 80% band caught only about 60%. The page now says so.
- Fix: a month is frozen only once EIA has published a day after it (before, a month could be frozen on a partial average).
- Experiment (frozen in `data/oilgas/frozen_monthly.csv`, columns `s_*`, not shown as the estimate): gas = average in logs of the nowcast and the last official number, band from the 5-95% quantiles of its last 36 errors; WCS band from the 10-90% quantiles of the last 60 errors. Chosen after looking at 2012-2026, so only months frozen from 2026-11 on count as a test.
