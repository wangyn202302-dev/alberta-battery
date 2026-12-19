# Phase 7: fixing stochastic MPC's calm-day losses

Diagnosis (2025 calm days only, n=257): D 43.9% vs S_v2 36.0%.
- Intraday conditioning is NOT the culprit (net +3.0 pp; no intraday info at all = 17.9%).
- Scenario spread is the main cause (-10.9 pp): calm-scenario noise -5.7 pp, spike fat tail -5.2 pp. Scenario mean is biased up (+14.7 vs +4.8 CAD) and per-scenario recourse makes plans over-optimistic (planned 220% of perfect, realised 36%).
- Wear/volume explains only ~0.9 pp. SOC reserve constraints make it worse.
- 2025-12-21: S chased the spike tail in the scenarios (sold early at 19-41, bought back at 580 and 234).

18 fixes + 6 diagnostic variants, all in all_variants.csv (no selection). Chosen on 2025: F18 = v2 conditioning + spread shrink g=0.5.

| Strategy | 2026 | spike / calm | diff vs D_weather [90% CI] |
|---|---|---|---|
| D_weather | 61.7% | 69.8 / 51.9 | - |
| S_v2 (phase 6) | 56.2% | 69.7 / 39.9 | -5.5 [-9.1, -1.6] |
| F18 (g=0.5) | 63.1% | 72.3 / 52.0 | +1.4 [-1.1, +4.2] |
| Switch: F18 if p_weather>=0.2 else D | 63.2% | 72.3 / 52.3 | +1.6 [-0.2, +3.7] |
| Oracle max(D, F18) | 67.2% | - | +5.6 (not achievable) |

Caveats: neither gain is significant at 90%; F18 equals v6's S(H=0,g=0.5), whose 2026 number was already seen, so this is not a clean hold-out. The 2026 hold-out is now "used up" for model selection. D_weather stays champion; the switch rule is a candidate needing fresh out-of-sample days.
