#!/bin/bash
# Nightly: paper trading -> rebuild site -> push the site to chinookforecast.github.io
# and the ledger/plans to this repo. (docs/ here only holds redirects to the new address.)
# launchd starts this through src/nightly_launch.py (macOS blocks launchd bash from ~/Documents).
cd "$(dirname "$0")/.." || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
.venv/bin/python src/paper_trade.py daily
# Alberta oil & gas: fetch EIA / Alberta / BoC data, freeze tomorrow's ranges, score past ones
.venv/bin/python src/oilgas/fetch.py && .venv/bin/python src/oilgas/model.py
[ -d .site/.git ] || git clone -q https://github.com/chinookforecast/chinookforecast.github.io.git .site
git -C .site pull -q --rebase origin main 2>/dev/null
.venv/bin/python src/build_site.py --template src/site_template_v3.html --out .site
touch .site/.nojekyll
git -C .site add -A
if ! git -C .site diff --cached --quiet; then
  git -C .site commit -q -m "Nightly update $(date +%F)" && git -C .site push -q origin HEAD:main && echo "site pushed $(date)"
fi
for f in data/paper/ledger.csv data/paper/running_summary.csv data/paper/plans data/oilgas/frozen_daily.csv; do [ -e "$f" ] && git add "$f"; done
if ! git diff --cached --quiet; then
  git commit -q -m "Nightly ledger $(date +%F)" && git push -q origin main && echo "ledger pushed $(date)"
fi
