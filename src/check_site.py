"""Sanity checks on a freshly built site, run by nightly.sh before anything is published.

    .venv/bin/python src/check_site.py .site_build      # exit 0 = safe to publish

Reads PAGES and REDIRECTS from build_site.py (without importing it) and checks that every page
exists and carries exactly its own sections, the oil & gas pages ask OilGas for the right view,
every drawer link and #anchor points at something real, the redirect pages are in place, the
Chinese copies under zh/ stay in zh/, and the data files parse. Prints one line per problem.
"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OG_VIEW = {"oil": "oil", "gas": "gas", "record": "record", "oglab": "lab"}
DATA = ["days.json", "summary.json", "tomorrow.json", "live.json", "oilgas.json", "markets.json",
        "sizer.json", "story.json", "mathlab.json"]


def site_config():
    tree = ast.parse(open(os.path.join(ROOT, "src", "build_site.py"), encoding="utf-8").read())
    want = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("PAGES", "REDIRECTS"):
            want[node.targets[0].id] = ast.literal_eval(node.value)
    return want["PAGES"], want["REDIRECTS"]


def check(out, prefix=""):
    pages, redirects = site_config()
    sections = dict(pages)
    probs = []

    def read(name):
        f = os.path.join(out, prefix, name)
        if not os.path.exists(f):
            probs.append(f"missing {prefix}{name}")
            return None
        return open(f, encoding="utf-8").read()

    for stem in ["index"] + [s for s, _ in pages]:
        h = read(f"{stem}.html")
        if h is None:
            continue
        got = re.findall(r'<section id="(\w+)"', h)
        want = ["home"] if stem == "index" else sections[stem]
        if got != want:
            probs.append(f"{prefix}{stem}.html: sections {got}, expected {want}")
        views = re.findall(r'data-og-view="(\w+)"', h)
        if views != ([OG_VIEW[stem]] if stem in OG_VIEW else []):
            probs.append(f"{prefix}{stem}.html: oil & gas view {views}")
        nav = re.search(r'<nav class="dr-nav".*?</nav>', h, re.S)
        hrefs = re.findall(r'<a [^>]*href="([^"]+)"', nav.group(0)) if nav else []
        if len(hrefs) != len(pages):
            probs.append(f"{prefix}{stem}.html: drawer has {len(hrefs)} links, expected {len(pages)}")
        for link in set(re.findall(r'href="((?:zh/)?[a-z]+\.html)(?:#\w+)?"', h)):
            path = link if link.startswith("zh/") else prefix + link
            if not os.path.exists(os.path.join(out, path)):
                probs.append(f"{prefix}{stem}.html: dead link {link}")
        for pg, anc in set(re.findall(r'href="(?:zh/)?([a-z]+)\.html#(\w+)"', h)):
            if anc not in sections.get(pg, []):
                probs.append(f"{prefix}{stem}.html: anchor {pg}.html#{anc} does not exist")
        if 'hreflang="zh-CN"' not in h or 'hreflang="en"' not in h:
            probs.append(f"{prefix}{stem}.html: missing hreflang links")
        if prefix == "zh/":
            if '<html lang="zh-CN">' not in h or '<base href="../">' not in h:
                probs.append(f"{prefix}{stem}.html: not set up as a Chinese page (lang / base)")
            stray = set(re.findall(r'href=\\?"([a-z]+\.html)', h))
            if stray:
                probs.append(f"{prefix}{stem}.html: links that leave the Chinese pages: {sorted(stray)}")
        if "const T = {" not in h or "</html>" not in h:
            probs.append(f"{prefix}{stem}.html: looks truncated")
    for old, target in (redirects.items() if not prefix else ()):   # old URLs only ever existed in English
        h = read(f"{old}.html")
        if h is not None and f"url={target}" not in h:
            probs.append(f"{prefix}{old}.html does not redirect to {target}")
    return probs


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else ".site"
    probs = check(out)
    if os.path.isdir(os.path.join(out, "zh")):
        probs += check(out, "zh/")
    for f in DATA:
        p = os.path.join(out, "data", f)
        try:
            d = json.load(open(p))
            if not d:
                probs.append(f"data/{f} is empty")
        except Exception as e:
            probs.append(f"data/{f}: {e}")
    for p in probs:
        print("check_site:", p)
    print(f"check_site: {'OK' if not probs else str(len(probs)) + ' problem(s)'} ({out})")
    sys.exit(1 if probs else 0)


if __name__ == "__main__":
    main()
