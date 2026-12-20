# Phase 8: two shadow strategies (chosen on 2025, 2026 already seen)

Days: 648 (2025-03-01 to 2026-12-08); calm = spike chance < 0.2. Hurdle 0 / weight 0 reproduce v7 D_weather (max abs diff 4.97e-05 C$).

| variant | 2025 capture | 2025 calm | vs D 2025 [90% CI] | 2026 capture | 2026 calm | vs D 2026 [90% CI] |
|---|---|---|---|---|---|---|
| calm_h0 | 56.7% | 51.8% | +0.00 pp [+0.0, +0.0] | 61.7% | 60.8% | +0.00 pp [+0.0, +0.0] |
| calm_h2 | 57.0% | 52.4% | +0.35 pp [+0.1, +0.7] | 61.7% | 60.9% | +0.07 pp [-0.3, +0.4] |
| calm_h4 | 57.6% | 53.5% | +0.92 pp [+0.1, +1.8] | 61.8% | 61.0% | +0.14 pp [-0.4, +0.7] |
| calm_h6 | 58.0% | 54.1% | +1.29 pp [+0.3, +2.4] | 59.8% | 57.9% | -1.83 pp [-3.7, -0.2] |
| calm_h10 | 58.5% | 55.1% | +1.81 pp [+0.2, +3.6] | 59.2% | 56.9% | -2.44 pp [-4.3, -0.7] |
| ew_0 | 56.7% | 51.8% | +0.00 pp [+0.0, +0.0] | 61.7% | 60.8% | +0.00 pp [+0.0, +0.0] |
| ew_0.25 | 56.7% | 50.9% | +0.02 pp [-2.0, +2.0] | 62.3% | 61.4% | +0.65 pp [-1.6, +3.2] |
| ew_0.5 | 56.5% | 50.5% | -0.20 pp [-2.4, +1.9] | 61.0% | 60.1% | -0.63 pp [-3.2, +2.1] |
| ew_0.75 | 51.3% | 46.3% | -5.34 pp [-8.6, -2.3] | 59.0% | 58.6% | -2.68 pp [-6.2, +0.8] |

2025 alone picks hurdle = 10 C$/MWh and EW weight = 0.25.
2026 is not a clean hold-out (it was used to pick D_weather and the switch rule), but it shows hurdles of 6 and 10 losing, the classic sign of fitting 2025's noise. So the shadow ledger tracks both hurdle 10 (the 2025 pick) and hurdle 4 (gains in 2025, neutral in 2026; chosen after seeing 2026, so it is not a clean pick either), plus EW weight 0.25.
Note: 'calm' here means a low spike chance the night before (what the plan knows); v7's calm/spike split used the actual day, so its calm capture numbers are lower.
Neither idea changes the live strategy. The clean test is the live days from 2026-12-21 on, recorded in data/paper/shadow_ledger.csv.
