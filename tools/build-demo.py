#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the live demo from examples/demo: English at OUT/, Polish at OUT/pl/.

  tools/build-demo.py OUT

The demo reports are from a fixed day. Every date in them (reports, boot time, change
history) is moved by the same amount so the newest report is from the moment of the
build: the page then looks as it does in daily use (fresh sensor readings, no "data is
N days old" warnings, recent hardware changes marked).
"""
import datetime
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hwpage import build  # noqa: E402

DEMO = os.path.join(ROOT, "examples", "demo")
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?([+-]\d\d:\d\d|Z)?$")
DATE_KEYS = {"collected_at", "boot_time", "at", "prev", "since", "last_at"}


def shift(o, delta):
    if isinstance(o, dict):
        return {k: (move(v, delta) if k in DATE_KEYS and isinstance(v, str) and ISO.match(v) else shift(v, delta))
                for k, v in o.items()}
    if isinstance(o, list):
        return [shift(x, delta) for x in o]
    return o


def move(v, delta):
    ts = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    return (ts + delta).isoformat(timespec="seconds")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    reports = {f: json.load(open(os.path.join(DEMO, f), encoding="utf-8"))
               for f in os.listdir(DEMO) if f.endswith(".json") and f != "places.json"}
    newest = max(datetime.datetime.fromisoformat(r["collected_at"]) for r in reports.values())
    delta = datetime.datetime.now(newest.tzinfo) - newest - datetime.timedelta(minutes=5)
    with tempfile.TemporaryDirectory() as tmp:
        for f, r in reports.items():
            with open(os.path.join(tmp, f), "w", encoding="utf-8") as fh:
                json.dump(shift(r, delta), fh, ensure_ascii=False)
        shutil.copy(os.path.join(DEMO, "places.json"), tmp)
        os.makedirs(os.path.join(tmp, "history"))
        for f in os.listdir(os.path.join(DEMO, "history")):
            with open(os.path.join(DEMO, "history", f), encoding="utf-8") as fh:
                h = shift(json.load(fh), delta)
            with open(os.path.join(tmp, "history", f), "w", encoding="utf-8") as fh:
                json.dump(h, fh, ensure_ascii=False)
        build.build(tmp, out, lang="en", title="hwpage demo")
        build.build(tmp, os.path.join(out, "pl"), lang="pl", title="hwpage – demo")
    for page in (os.path.join(out, "index.html"), os.path.join(out, "pl", "index.html")):
        open_example(page)


def open_example(page):
    """Visitors come to see a server, not a folded tree: open node2 with its most telling sections."""
    with open(page, encoding="utf-8") as f:
        s = f.read()
    s = s.replace('<details class="node" id="node2">', '<details class="node" id="node2" open>', 1)
    js = ('<script>{for(const d of document.querySelectorAll("#node2 details.sec"))'
          'd.open=/^(Memory|Pamięć RAM|Hardware changes|Zmiany sprzętu)$/.test(d.querySelector("summary span").textContent)}'
          '</script>')
    s = s.replace("</body>", js + "</body>", 1)
    with open(page, "w", encoding="utf-8") as f:
        f.write(s)


if __name__ == "__main__":
    main()
