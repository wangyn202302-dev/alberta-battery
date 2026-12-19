"""Shared battery parameters for every model in this project."""

POWER_MW = 10.0          # max charge / discharge rate
ENERGY_MWH = 20.0        # usable capacity (a 2-hour battery)
ETA_CHARGE = 0.92        # charging efficiency
ETA_DISCHARGE = 0.92     # discharging efficiency  (round trip ~0.85)
SOC_MIN = 0.0            # MWh
SOC_MAX = ENERGY_MWH
SOC_START = 0.5 * ENERGY_MWH   # state of charge at the start of each day; must return here at day end
DEGRADATION_PER_MWH = 2.0      # $ wear cost per MWh discharged

PRICE_FILE = "data/pool_price.csv"   # columns: time (hour start, Mountain), price ($/MWh), demand_mw
