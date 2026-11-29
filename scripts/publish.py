#!/usr/bin/env python3
"""Copy a finished run into the repository. Used by the weekly GitHub Action.

    python3 scripts/publish.py RUN_DIR

Wraps RUN_DIR/site/index.html in a full HTML document as docs/index.html,
copies the PNG figures to docs/figures (dated names plus latest-*.png copies),
and copies the data files back to data/.
"""
import json, os, shutil, sys

run = sys.argv[1]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
docs = os.path.join(root, "docs")
fig_out = os.path.join(docs, "figures")
os.makedirs(fig_out, exist_ok=True)

body = open(os.path.join(run, "site", "index.html"), encoding="utf-8").read()
page = ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        + body.split("<style>", 1)[0] +
        "</head>\n<body>\n<style>" + body.split("<style>", 1)[1] + "\n</body>\n</html>\n")
open(os.path.join(docs, "index.html"), "w", encoding="utf-8").write(page)

manifest = json.load(open(os.path.join(run, "figures", "manifest.json")))
latest = ["latest-net-approval-by-months-in-office.png",
          "latest-net-approval-at-comparison-day.png",
          "latest-lowest-net-approval-by-president.png"]
links = []
for i, item in enumerate(manifest):
    src = os.path.join(run, "figures", item["png"])
    if not os.path.exists(src):
        sys.exit("missing figure " + item["png"])
    shutil.copy(src, os.path.join(fig_out, item["png"]))
    if i < len(latest):
        shutil.copy(src, os.path.join(fig_out, latest[i]))
    links.append(item["png"])

idx = ["<!doctype html><meta charset=\"utf-8\"><title>Figures</title>",
       "<h1>Presidential approval figures</h1><h2>Latest</h2><ul>"]
idx += ['<li><a href="%s">%s</a></li>' % (n, n) for n in latest]
idx += ["</ul><h2>All runs</h2><ul>"]
for n in sorted((f for f in os.listdir(fig_out) if f.endswith(".png") and not f.startswith("latest-")), reverse=True):
    idx.append('<li><a href="%s">%s</a></li>' % (n.replace(" ", "%20"), n))
idx.append("</ul>")
open(os.path.join(fig_out, "index.html"), "w", encoding="utf-8").write("\n".join(idx))

for name in ["history.csv", "latest.json", "polls_clean.csv", "lows.csv",
             "summary_at_anchor.csv", "excluded_rows.csv", "pollsters.csv", "summary.txt"]:
    src = os.path.join(run, "data", name)
    if os.path.exists(src):
        shutil.copy(src, os.path.join(root, "data", name))
print("published", len(links), "figures")
