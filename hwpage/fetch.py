# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch: run the collector on every host over SSH and save data/<name>.json.

Two ways to run the collector on a host:
  * installed (default): ssh runs `command` (hwpage-collect). With a restricted
    key (command="...",restrict in authorized_keys) the server forces the command.
  * push: true: the collector is sent over SSH stdin to `python3 -`, nothing is
    installed on the host.
A host that fails keeps its previous data file; the page then shows its age.
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

COLLECTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "collector.py")


def ssh_command(h):
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    if h.get("port"):
        cmd += ["-p", str(h["port"])]
    if h.get("identity"):
        cmd += ["-i", os.path.expanduser(h["identity"]), "-o", "IdentitiesOnly=yes"]
    if h.get("jump"):
        cmd += ["-J", h["jump"]]
    for o in h.get("ssh_options") or []:
        cmd += ["-o", o]
    cmd.append("%s@%s" % (h["user"], h["host"]) if h.get("user") else h["host"])
    remote = [h["python"], "-"] if h.get("push") else shlex.split(h["command"])
    if h.get("sudo"):
        remote = ["sudo", "-n"] + remote
    return cmd + [" ".join(shlex.quote(x) for x in remote)]


def fetch_one(h, outdir):
    stdin = None
    if h.get("push"):
        with open(COLLECTOR, "rb") as f:
            stdin = f.read()
    try:
        p = subprocess.run(ssh_command(h), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=h.get("timeout") or 300)
    except subprocess.TimeoutExpired:
        return h["name"], False, "timeout after %ss" % h.get("timeout")
    except OSError as e:
        return h["name"], False, str(e)
    err = p.stderr.decode("utf-8", "replace").strip().splitlines()
    if p.returncode != 0:
        msg = "ssh exit %d: %s" % (p.returncode, err[-1] if err else "")
        if p.returncode == 127 and not h.get("push"):
            msg += " (install the collector on the host, or set 'push: true')"
        return h["name"], False, msg
    try:
        data = json.loads(p.stdout.decode("utf-8"))
        if not isinstance(data, dict) or "schema" not in data:
            raise ValueError("not a hwpage-collect report")
    except ValueError as e:
        return h["name"], False, "bad output: %s" % e
    path = os.path.join(outdir, h["name"] + ".json")
    fd, tmp = tempfile.mkstemp(dir=outdir, prefix="." + h["name"], suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)
    note = "; ".join(x for x in err if not x.startswith("Warning: Permanently added"))[:200]
    if data.get("missing"):
        note = ("missing: " + ", ".join(data["missing"]) + ("; " + note if note else "")).strip()
    return h["name"], True, note


def fetch(hosts, outdir, jobs=8, only=None):
    os.makedirs(outdir, exist_ok=True)
    if only:
        hosts = [h for h in hosts if h["name"] in only or h["host"] in only]
        if not hosts:
            print("hwpage fetch: no host matches %s" % ", ".join(only), file=sys.stderr)
            return 2
    failed = 0
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for name, ok, msg in ex.map(lambda h: fetch_one(h, outdir), hosts):
            if not ok:
                failed += 1
            print("%-4s %s%s" % ("ok" if ok else "FAIL", name, " – " + msg if msg else ""),
                  file=sys.stdout if ok else sys.stderr)
    return 1 if failed else 0
