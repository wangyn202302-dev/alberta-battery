# Phase 5: weather forecast features

Source: Open-Meteo Previous Runs API (archived forecasts), 7 Alberta points, temperature_2m / wind_speed_100m / shortwave_radiation.
No look-ahead: hours 0-17 of day D use previous_day1, hours 18-23 use previous_day2. Robustness check: day2 only for all hours.
Protocol: all choices on 2025, 2026 hold-out used once. Code: src/weather.py, src/run_v5.py.

| Strategy | 2025 | 2026 hold-out | 2026 diff vs D [90% CI] |
|---|---|---|---|
| D: MPC + correction (old champion) | 51.8% | 52.4% | - |
| **MPC + correction, blend + weather w=0.5 (new champion)** | **56.7%** | **61.7%** | **+9.2 pp [+5.7, +13.2]** |
| Robust: previous_day2 only | 56.3% | 62.0% | +9.6 pp [+5.2, +14.1] |
| Oracle: ERA5 actual weather (not achievable) | 56.3% | 65.6% | +13.2 pp |

- Spike-day model AUC: 2025 0.648 -> 0.709, 2026 0.700 -> 0.761.
- Weather features = 49.8% of LightGBM gain; top feature is the hourly wind-power proxy (26%).
- 2026 spike days 56.7% -> 69.8%, calm days 47.3% -> 51.9%; same MWh/day, so the gain is timing.
- Switching to stochastic MPC still never helps (best on 2025 = never switch).
- Caveats: wind proxy is a generic power curve, not AESO's wind forecast; Previous Runs archive assumed to be stored in real time.
