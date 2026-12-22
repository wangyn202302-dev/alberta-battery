#!/bin/bash
# Nightly: pull the latest code -> paper trading + oil & gas -> rebuild the site in a scratch
# folder -> check it -> copy it into the clone of chinookforecast.github.io and push -> push this
# repo's data (ledger, plans, prices, forecast history, oil & gas) so GitHub has the same inputs.
# (docs/ here only holds redirects to the new address.)
# launchd starts this through src/nightly_launch.py (macOS blocks launchd bash from ~/Documents).
cd "$(dirname "$0")/.." || exit 1
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"   # caller's PATH first (Actions' Python)
PY=${PY:-.venv/bin/python}                       # GitHub Actions sets PY=python
PAGES_REPO_URL=${PAGES_REPO_URL:-https://github.com/chinookforecast/chinookforecast.github.io.git}   # Actions adds a token
log() { echo "[nightly $(date '+%F %T')] $*"; }
PROBLEMS=()                                      # anything here makes the run exit 1 (GitHub then opens an issue)
problem() { log "PROBLEM: $*"; PROBLEMS+=("$*"); }

# 1. Latest code first. If the pull fails we still trade and freeze tonight's plans (a missed
#    night is a hole in the record), but we do not publish a site built from code we can't trust.
PUBLISH=1
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || git checkout -q main || { problem "could not switch to main: site not published"; PUBLISH=0; }
if ! git pull -q --rebase --autostash origin main; then
  problem "git pull failed: kept local code, site not published"
  git rebase --abort 2>/dev/null
  PUBLISH=0
fi

# 2. Data jobs (each one may fail on its own without stopping the rest)
if [ -n "$SKIP_TRADE" ]; then log "SKIP_TRADE set: no paper trading this run"; else
  $PY src/paper_trade.py daily; rc=$?
  [ $rc = 0 ] || [ $rc = 2 ] || problem "paper_trade failed (exit $rc, see the log above)"   # 2 = plan refused only
fi

# 2b. Was a plan lost? A plan for day T must be frozen by T 00:45 Alberta time. Once that time has
#     passed with no plan for today, the day is lost: report it once (data/paper/alerted_missing.txt).
#     A run outside the window (for example one GitHub starts hours late) is not a problem by itself.
if [ -z "$SKIP_TRADE" ]; then
  read -r T PAST <<<"$($PY -c "from datetime import datetime;from zoneinfo import ZoneInfo;n=datetime.now(ZoneInfo('America/Edmonton'));print(n.date().isoformat(), int(n.hour*60+n.minute>45))")"
  if [ -f "data/paper/plans/$T.json" ]; then
    log "plan for $T is frozen"
  elif [ "$PAST" = 1 ] && ! grep -qx "$T" data/paper/alerted_missing.txt 2>/dev/null; then
    problem "no plan was frozen for $T before 00:45 Alberta time: that day will be recorded as missing"
    echo "$T" >> data/paper/alerted_missing.txt
  fi
fi

# Alberta oil & gas: fetch EIA / Alberta / BoC data, freeze tomorrow's ranges, score past ones
$PY src/oilgas/fetch.py && $PY src/oilgas/model.py || problem "oil & gas update failed"

# 3. Build into a scratch folder; publish only if the build and the checks pass
if [ "$PUBLISH" = 1 ]; then
  [ -d .site/.git ] || git clone -q "$PAGES_REPO_URL" .site
  BUILD=.site_build
  rm -rf "$BUILD"; mkdir -p "$BUILD"
  cp .site/feed.xml "$BUILD"/ 2>/dev/null   # the RSS feed keeps its last 30 items from the live copy
  if git -C .site pull -q --rebase origin main \
     && $PY src/build_site.py --template src/site_template_v3.html --out "$BUILD" \
     && $PY src/check_site.py "$BUILD" \
     && { [ -z "$SITE_SHOTS" ] || $PY src/shot_site.py "$BUILD" "$SITE_SHOTS"; }; then
    cp -R "$BUILD"/. .site/
    touch .site/.nojekyll
    git -C .site add -A
    if ! git -C .site diff --cached --quiet; then
      { git -C .site commit -q -m "Nightly update $(date +%F)" && git -C .site push -q origin HEAD:main && log "site pushed"; } \
        || problem "site push failed"
    else
      log "site unchanged"
    fi
  else
    problem "build or check failed: the live site was left as it was"
  fi
fi

# 4. Inputs and records back to this repo (small CSV/JSON files, a few MB in all)
git add -u data
for f in data/paper/alerted_missing.txt data/paper/ledger.csv data/paper/running_summary.csv data/paper/shadow_ledger.csv data/paper/shadow_summary.csv data/paper/plans data/paper/plans_superseded \
         data/oilgas/frozen_daily.csv data/oilgas/frozen_monthly.csv data/oilgas/site.json; do
  [ -e "$f" ] && git add "$f"
done
if ! git diff --cached --quiet; then
  { git commit -q -m "Nightly data $(date +%F)" && git push -q origin HEAD:main && log "data pushed"; } || problem "data push failed"
fi

if [ ${#PROBLEMS[@]} -gt 0 ]; then
  printf '%s\n' "${PROBLEMS[@]}" > .nightly_problems
  log "${#PROBLEMS[@]} problem(s) tonight"
  exit 1
fi
rm -f .nightly_problems
