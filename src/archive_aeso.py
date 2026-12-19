"""Save snapshots of AESO real-time reports that the AESO does not keep a history of.

Run hourly (launchd: ~/Library/LaunchAgents/com.alberta-battery.aeso-archive.plist).
Each run saves the raw HTML of each report, gzipped, to
    data/archive/<report>/<YYYY-MM-DD>/<HHMM>.html.gz   (Mountain time)
Raw pages are kept on purpose: parsing can be written later without losing anything.

Reports:
  csd          Current Supply Demand: generation by plant/fuel, interchange, reserves (changes every minute)
  capability7  7-day hourly available capability by fuel type, as % of max capability (forward-looking!)
  surplus      Supply surplus outlook for the next hours
  actual_fcst  Today's forecast vs actual pool price and demand; each snapshot = a forecast "vintage"
"""
import gzip
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

BASE = "http://ets.aeso.ca/ets_web/ip/Market/Reports/"
REPORTS = {
    "csd": "CSDReportServlet",
    "capability7": "SevenDaysHourlyAvailableCapabilityReportServlet",
    "surplus": "SupplySurplusReportServlet",
    "actual_fcst": "ActualForecastWMRQHReportServlet",
}
ROOT = Path(__file__).resolve().parent.parent / "data" / "archive"


def main() -> int:
    now = datetime.now(ZoneInfo("America/Edmonton"))
    failures = 0
    for name, servlet in REPORTS.items():
        try:
            r = requests.get(BASE + servlet, params={"contentType": "html"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
            r.raise_for_status()
            if len(r.content) < 1000:
                raise ValueError(f"suspiciously small page ({len(r.content)} bytes)")
            out = ROOT / name / now.strftime("%Y-%m-%d") / (now.strftime("%H%M") + ".html.gz")
            out.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(out, "wb") as f:
                f.write(r.content)
            print(f"{now:%Y-%m-%d %H:%M} ok   {name} {len(r.content)} bytes")
        except Exception as e:  # keep going with the other reports
            failures += 1
            print(f"{now:%Y-%m-%d %H:%M} FAIL {name}: {e}", file=sys.stderr)
    return 1 if failures == len(REPORTS) else 0


if __name__ == "__main__":
    sys.exit(main())
