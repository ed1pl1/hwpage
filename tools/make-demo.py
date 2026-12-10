#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn real hwpage-collect reports into fictional demo data.

  tools/make-demo.py data/ examples/demo/ --names node1 node2 ...

Replaces serial numbers, UUIDs, WWNs, MAC and IP addresses, host and guest
names with deterministic fakes, drops guest descriptions, keeps the hardware models.
Name the source files after the hosts (pve1.json…): file names are replaced as host names. Then checks that no
original identifier is left anywhere in the output and refuses to write if one is.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

SECRET_KEYS = {"serial", "serial_number", "uuid", "wwn", "wwid", "guid", "nqn", "mac", "eui64", "nguid"}
PLACEHOLDER = re.compile(r"to be filled|default string|not specified|not available|^none$|^0+$|^0123456789|o\.e\.m", re.I)
MODEL_KEYS = {"model", "model_name", "model_family", "product", "description", "device", "subsystem"}
NUM_SECRET_KEYS = {"naa", "oui", "id", "ext_id"}  # inside wwn / eui64 dicts
MAC = re.compile(r"\b[0-9a-f]{2}(?::[0-9a-f]{2}){5}\b", re.I)
UUID = re.compile(r"\b[0-9a-f]{8}(?:-{1,2}[0-9a-f]{4}){3}-{1,2}[0-9a-f]{12}\b", re.I)  # also LVM's "--" form
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
ALNUM = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"


def h(s, n=8):
    return int(hashlib.sha256(("hwpage-demo:" + s).encode()).hexdigest()[:n], 16)


def fake_serial(s):
    out, x = [], h(s, 32)
    for ch in s:  # keep length and shape: letters stay letters, digits stay digits
        x, r = divmod(x, 34) if x else (h(s + str(len(out)), 32), 0)
        if ch.isdigit():
            out.append(str(r % 10))
        elif ch.isalpha():
            c = ALNUM[r % 24]
            out.append(c if ch.isupper() else c.lower())
        else:
            out.append(ch)
    return "".join(out)


def fake_mac(m):
    x = h(m.lower(), 8)
    return "02:00:%02x:%02x:%02x:%02x" % (x >> 24 & 255, x >> 16 & 255, x >> 8 & 255, x & 255)


class Faker:
    def __init__(self, host_names):
        self.map = {}          # original string -> fake, applied as substrings
        self.nets = {}         # original /24 -> documentation /24
        self.host_names = host_names
        self.names = set()     # model / product names: their parts are never replaced

    def ip(self, ip):
        a = ip.split(".")
        if a[0] in ("127", "0", "255") or ip.startswith("169.254."):
            return ip
        net = ".".join(a[:3])
        if net not in self.nets:
            pool = ["192.0.2", "198.51.100", "203.0.113", "10.20.30", "10.20.40", "10.20.50"]
            self.nets[net] = pool[len(self.nets) % len(pool)] if len(self.nets) < len(pool) else "10.99.%d" % len(self.nets)
        return self.nets[net] + "." + a[3]

    def learn(self, o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                self.learn(v, k)
        elif isinstance(o, list):
            for v in o:
                self.learn(v, key)
        elif isinstance(o, str):
            if key in MODEL_KEYS:
                self.names.add(o)
            for m in MAC.findall(o):
                self.map.setdefault(m, fake_mac(m))
                self.map.setdefault(m.replace(":", ""), fake_mac(m).replace(":", ""))  # enx<mac> names
            for u in UUID.findall(o):
                x = hashlib.sha256(("hwpage-demo:" + u.lower()).encode()).hexdigest()
                self.map.setdefault(u, re.sub(r"[0-9a-f]", lambda m, it=iter(x): next(it), u.lower()))
            for ip in IPV4.findall(o):
                if all(int(p) < 256 for p in ip.split(".")):
                    self.map.setdefault(ip, self.ip(ip))
            if key in SECRET_KEYS and not MAC.fullmatch(o.strip()) and not PLACEHOLDER.search(o):
                # whole value, and its parts for board serials like /SERIAL/CN.../ or nqn strings;
                # only tokens with a digit, so words like "Samsung" in an nqn stay untouched
                for part in [o.strip()] + re.split(r"[/\s:]+", o.strip()):
                    if len(part) >= 5 and re.search(r"\d", part):
                        self.map.setdefault(part, fake_serial(part))

    def apply(self, o, key=""):
        if isinstance(o, dict):
            return {k: self.apply(v, k) for k, v in o.items()}
        if isinstance(o, list):
            return [self.apply(v, key) for v in o]
        if isinstance(o, bool):
            return o
        if isinstance(o, int) and key in NUM_SECRET_KEYS:
            return h(str(o), 6)
        if isinstance(o, str):
            for k in self.keys:
                if k in o:
                    o = o.replace(k, self.map[k])
            return o
        return o

    def finish(self):
        # a serial-like part that also occurs in a model name ("512GB" in an nqn) is not an identifier
        for k in [k for k in self.map if any(k in n for n in self.names) and not MAC.search(k) and not IPV4.search(k)]:
            del self.map[k]
        self.map.update(self.host_names)
        self.keys = sorted(self.map, key=len, reverse=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--names", nargs="+", help="new host names, in the order of the source files")
    ap.add_argument("--guest-prefix", default="vm")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.src, "*.json")))
    reports = [json.load(open(f, encoding="utf-8")) for f in files]
    names = a.names or ["node%d" % (i + 1) for i in range(len(reports))]
    if len(names) != len(reports):
        sys.exit("--names: %d names for %d reports" % (len(names), len(reports)))

    hosts = {}
    for r, f, n in zip(reports, files, names):
        hosts[r.get("host") or os.path.basename(f)[:-5]] = n
        hosts[os.path.basename(f)[:-5]] = n
    gnum = 0
    for r in reports:
        for g in r.get("guests", []):
            if g.get("description"):  # free text written by people: may name anything, so it is not kept
                g["description"] = ""
            gnum += 1
            g["name"] = "%s-%s-%d" % (a.guest_prefix, {"qemu": "app", "lxc": "ct"}.get(g.get("kind"), "x"), gnum)

    fk = Faker(hosts)
    for r in reports:
        fk.learn(r)
    fk.finish()
    out = [fk.apply(r) for r in reports]
    for r, n in zip(out, names):
        r["host"] = n

    # nothing identifying may survive
    text = json.dumps(out, ensure_ascii=False)
    leaks = sorted(k for k in fk.map if len(k) >= 4 and k in text and k not in fk.map.values())
    leaks += sorted(m for m in set(MAC.findall(text)) if not m.lower().startswith("02:00:"))
    if leaks:
        sys.exit("refusing to write, identifiers left: %s" % ", ".join(leaks[:20]))

    os.makedirs(a.dst, exist_ok=True)
    for r, n in zip(out, names):
        with open(os.path.join(a.dst, n + ".json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
            f.write("\n")
    print("%d reports -> %s (%d identifiers replaced)" % (len(out), a.dst, len(fk.map)))


if __name__ == "__main__":
    main()
