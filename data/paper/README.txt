Phase 8 - daily paper trading (forward test)
Runs every night 23:10 Vancouver time (= 00:10 Alberta) via ~/Library/LaunchAgents/com.alberta-battery.paper-trade.plist
  update -> append new AESO prices; settle -> replay frozen days on actual prices -> ledger.csv, running_summary.csv; plan -> freeze today's plan in plans/
Strategies: D_weather (champion), switch rule (F18 if p_weather>=0.2 else D_weather), perfect foresight, fixed clock.
Missed nights (Mac asleep) are recorded as missing, never backfilled.
plans_superseded/2026-12-19.*: an afternoon test plan (12-18 evening prices filled forward); removed before 12-19 began so tonight's run re-freezes a clean plan.
Log: ~/Library/Logs/paper-trade.log
Stop: launchctl bootout gui/$(id -u)/com.alberta-battery.paper-trade
Nightly job also rebuilds docs/ via src/build_site.py
