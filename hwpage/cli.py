# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import sys

from . import __version__
from .config import ConfigError, load_config
from .i18n import LANGS


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hwpage", description="Agentless hardware inventory page for small clusters.")
    ap.add_argument("--version", action="version", version="hwpage " + __version__)
    sub = ap.add_subparsers(dest="cmd", metavar="command")
    sub.required = True

    def fetch_args(p):
        p.add_argument("-c", "--config", default="hosts.yml", help="hosts file (default: hosts.yml)")
        p.add_argument("-d", "--data", default="data", help="directory for <host>.json (default: data)")
        p.add_argument("-j", "--jobs", type=int, default=8, help="hosts fetched in parallel (default: 8)")
        p.add_argument("--only", nargs="+", metavar="HOST", help="fetch only these hosts (name or address)")

    def build_args(p, data=True):
        if data:
            p.add_argument("-d", "--data", default="data", help="directory with <host>.json (default: data)")
        p.add_argument("-o", "--out", default="www", help="output directory (default: www)")
        p.add_argument("--lang", default="en", choices=sorted(LANGS), help="page language (default: en)")
        p.add_argument("--title", help="page title (default: 'Server hardware' in the page language)")
        p.add_argument("--stale-days", type=float, default=8, help="warn when a server's data is older (default: 8)")

    fetch_args(sub.add_parser("fetch", help="run hwpage-collect on every host over SSH, save data/<host>.json"))
    p = sub.add_parser("places", help="refresh only data/places.json (site/location/rack from NetBox or hosts.yml)")
    p.add_argument("-c", "--config", default="hosts.yml", help="hosts file (default: hosts.yml)")
    p.add_argument("-d", "--data", default="data", help="data directory (default: data)")
    p = sub.add_parser("history", help="show recorded hardware changes (data/history/)")
    p.add_argument("hosts", nargs="*", metavar="HOST", help="only these hosts")
    p.add_argument("-d", "--data", default="data", help="data directory (default: data)")
    p.add_argument("--days", type=float, help="only changes from the last N days")
    build_args(sub.add_parser("build", help="build www/index.html from data/*.json"))
    p = sub.add_parser("run", help="fetch, then build")
    fetch_args(p)
    build_args(p, data=False)
    sub.add_parser("collect", help="run the collector here (same as hwpage-collect)", add_help=False)

    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["collect"]:
        from . import collector
        sys.argv = ["hwpage-collect"] + argv[1:]
        return collector.main()
    a = ap.parse_args(argv)

    if a.cmd == "history":
        from . import history
        return history.show(a.data, a.hosts, a.days)
    if a.cmd in ("fetch", "run", "places"):
        from . import places
        try:
            hosts, netbox = load_config(a.config)
        except (OSError, ConfigError) as e:
            print("hwpage: %s" % e, file=sys.stderr)
            return 2
        rc = 0
        if a.cmd != "places":
            from .fetch import fetch
            rc = fetch(hosts, a.data, a.jobs, a.only)
            from . import history
            history.update(a.data)
        rc = places.update(hosts, netbox, a.data) or rc
        if a.cmd in ("fetch", "places"):
            return rc
        # run: build even if some hosts failed – their old data stays on the page, marked by age
    from .build import build
    rc_build = build(a.data, a.out, a.lang, a.title, a.stale_days)
    return rc_build or (rc if a.cmd == "run" else 0)


def entry():
    sys.exit(main())
