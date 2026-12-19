#!/bin/bash
# Nightly: paper trading -> rebuild site -> push updated site + ledger to GitHub (Pages redeploys).
cd "$(dirname "$0")/.." || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
.venv/bin/python src/paper_trade.py daily
.venv/bin/python src/build_site.py --template src/site_template_v3.html --out docs
git add docs data/paper/ledger.csv data/paper/running_summary.csv data/paper/plans 2>/dev/null
if ! git diff --cached --quiet; then
  git commit -q -m "Nightly update $(date +%F)" && git push -q origin main && echo "pushed $(date)"
fi
