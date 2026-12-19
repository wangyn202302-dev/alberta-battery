# Phase 6: weather-centred scenarios + stochastic MPC (fair rematch)

Scenarios rebuilt around the weather forecast (src/scenarios_v3.py), residual pools from its own past errors, weather-analog k-NN option; all tuning on 2025, 2026 hold-out once (src/run_v6.py).

Scenario quality improves (2026 CRPS 19.83 -> 18.38, pinball 10.60 -> 9.79), and S(0,1) gains ~4.5 pp over the old scenarios. But:

| Strategy | 2025 | 2026 | 2026 diff vs D_weather [90% CI] |
|---|---|---|---|
| **D_weather (champion)** | 56.7% | **61.7%** | - |
| S_weather(0,1) | 52.9% | 56.2% | -5.5 [-9.1, -1.6] |
| S_weather CVaR | 52.2% | 55.3% | -6.4 [-10.5, -2.3] |
| Switch rule (2025 choice = never switch) | 56.7% | 61.7% | 0 |
| S(H=10, g=0.5) - best on 2025 | 59.5% | 59.5% | -2.2 [-5.2, +0.9]  (overfit) |
| Blend b=0.4 | 54.5% | 60.4% | -1.3 [-3.8, +1.3] |
| Oracle max(D_weather, S) | 63.0% | 67.3% | +5.6 (not achievable) |

- S matches D on spike days but loses ~12 pp on calm days (39.9% vs 51.9%).
- Likely cause: run_v2 intraday conditioning shifts all scenarios up after a big same-day miss -> battery empties before the real spike.
- Overfitting caught again: analog pools and the H=10 hurdle win on 2025, lose on 2026.
