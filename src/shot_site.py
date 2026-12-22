"""Open every page of a built site in a real browser (Chromium via Playwright), save screenshots
and fail if a page does not load or throws a JavaScript error.

    python src/shot_site.py .site_build shots        # nightly.sh runs this when SITE_SHOTS is set

Each page is opened twice: desktop (1280 px wide) and phone (390 px). Redirect pages (old URLs)
are skipped. Output: shots/<lang>_<page>_<desktop|phone>.png and shots/report.txt.
Console errors are listed in the report but only uncaught exceptions and failed loads fail the run.
"""
from __future__ import annotations

import ast
import functools
import http.server
import os
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def redirect_stems() -> set[str]:
    src = open(os.path.join(ROOT, "src", "build_site.py"), encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "REDIRECTS" for t in node.targets):
            return set(ast.literal_eval(node.value))
    return set()


def pages(site: str) -> list[str]:
    skip = redirect_stems()
    out = []
    for sub in ("", "zh/"):
        d = os.path.join(site, sub)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.endswith(".html") and f[:-5] not in skip:
                out.append(sub + f)
    return out


def serve(site: str):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):          # no request lines in the nightly log
            pass
    handler = functools.partial(Quiet, directory=site)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/"


def main(site: str, outdir: str) -> int:
    os.makedirs(outdir, exist_ok=True)
    srv, base = serve(site)
    bad, notes = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for view, size in (("desktop", (1280, 900)), ("phone", (390, 844))):
            ctx = browser.new_context(viewport={"width": size[0], "height": size[1]},
                                      device_scale_factor=1 if view == "desktop" else 2)
            for p in pages(site):
                page = ctx.new_page()
                errs, cons = [], []
                page.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                page.on("console", lambda m, cons=cons: cons.append(m.text) if m.type == "error" else None)
                name = p.replace("/", "_").replace(".html", "")
                name = name if name.startswith("zh_") else "en_" + name
                try:
                    resp = page.goto(base + p, wait_until="networkidle", timeout=45000)
                    if resp is None or resp.status != 200:
                        errs.append(f"HTTP {resp.status if resp else 'no response'}")
                    # sections and charts appear as they scroll into view: scroll through the page first
                    h = page.evaluate("document.documentElement.scrollHeight")
                    for y in range(0, h + size[1], size[1] // 2):
                        page.evaluate(f"window.scrollTo(0, {y})")
                        page.wait_for_timeout(120)
                    page.evaluate("window.scrollTo(0, 0)")
                    page.wait_for_timeout(1500)                 # charts animate in
                    page.screenshot(path=os.path.join(outdir, f"{name}_{view}.png"), full_page=True)
                except Exception as e:                          # noqa: BLE001
                    errs.append(f"load failed: {e}")
                if errs:
                    bad.append(f"{p} ({view}): " + " | ".join(errs))
                if cons:
                    notes.append(f"{p} ({view}) console: " + " | ".join(cons[:5]))
                page.close()
            ctx.close()
        browser.close()
    srv.shutdown()
    report = [f"pages: {len(pages(site))} x 2 views", ""] + (["ERRORS"] + bad + [""] if bad else ["no page errors", ""]) + notes
    open(os.path.join(outdir, "report.txt"), "w").write("\n".join(report) + "\n")
    print("shot_site: " + ("; ".join(bad) if bad else f"OK ({len(pages(site))} pages x 2 views, screenshots in {outdir})"))
    for n in notes:
        print("shot_site note: " + n)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ".site_build", sys.argv[2] if len(sys.argv) > 2 else "shots"))
