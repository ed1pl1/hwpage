# SPDX-License-Identifier: GPL-3.0-or-later
"""Hardware change history: data/history/<host>.json.

After every fetch each report is reduced to a snapshot of its hardware (system, board,
BIOS, CPU, RAM modules, disks by serial number, network cards by MAC, PCI and USB
devices by vendor:device ID) and compared with the previous snapshot of that host.
Differences are appended as an event: what was added, removed or changed, between
which two reports. The first report of a host is the baseline and makes no event.

Not recorded: software (kernel, Proxmox), sensors, SMART counters, link state, guests.
A part of the report that is missing (tool not installed, lshw failed) is not compared,
so it does not look like everything was removed.
"""
import collections
import glob
import json
import os
import re
import sys
import tempfile

DIR = "history"
SNAPSHOT = 2        # bump when snapshot() changes: hosts get a new baseline instead of false changes
MAX_EVENTS = 500    # per host, oldest dropped
PLACEHOLDER = re.compile(r"to be filled|default string|not specified|^none$|^0+$|o\.e\.m", re.I)
SKIP_PCI = ("0108", "0200", "0280")      # NVMe and network controllers: covered as disks and network cards
ID = re.compile(r"\[([0-9a-f]{4}:[0-9a-f]{4})\]")
PCI_NOISE = re.compile(r"\[[0-9a-f]{4}:[0-9a-f]{4}\]|\((rev|prog-if) [^()]*(\([^()]*\))?[^()]*\)|\(prog-if.*$")
# USB disks and network adapters are already recorded as disks and network cards
USB_COVERED = {"uas", "usb-storage", "r8152", "cdc_ether", "cdc_ncm", "ax88179_178a", "asix", "rndis_host"}

# kind -> label on the page (an English text, translated by i18n)
KINDS = {"system": "System", "board": "Motherboard", "bios": "BIOS", "cpu": "Processor", "memory": "Memory",
         "disk": "Disk", "nic": "Network card", "pci": "PCI", "usb": "USB"}


def _v(x):
    x = "" if x is None else str(x).strip()
    return "" if PLACEHOLDER.search(x) else x


def _walk(n):
    yield n
    for c in n.get("children", []) or []:
        yield from _walk(c)


def _gib(b):
    return "%g GiB" % round(int(b) / 2 ** 30, 1) if b else ""


def _tb(b):
    if not b:
        return ""
    b = float(b)
    return "%.1f TB" % (b / 1e12) if b >= 1e12 else "%.0f GB" % (b / 1e9)


def _join(*xs):
    return " ".join(x for x in (_v(x) for x in xs) if x)


def _item(name, **fields):
    return {"name": name, "f": {k: v for k, v in fields.items() if v not in ("", None)}}


def _multiset(pairs):
    """[(key, item)] with repeated keys (two identical cards) -> {key, key#2: item}."""
    seen, out = collections.Counter(), {}
    for k, it in sorted(pairs, key=lambda p: p[0]):
        seen[k] += 1
        out[k if seen[k] == 1 else "%s#%d" % (k, seen[k])] = it
    return out


def snapshot(inv):
    """The hardware of one report: {kind: {key: {"name": text, "f": {field: value}}} or None if unknown}."""
    snap = dict.fromkeys(KINDS)
    lshw = inv.get("lshw") or {}
    nodes = list(_walk(lshw)) if lshw else []
    if nodes:
        core = next((n for n in nodes if n.get("id") == "core"), {})
        fw = next((n for n in nodes if n.get("id") == "firmware"), {})
        system = _join(lshw.get("vendor"), lshw.get("product"))
        snap["system"] = {"system": _item(system or "?", Model=system, **{"Serial number": _v(lshw.get("serial"))})}
        snap["board"] = {"board": _item(_join(core.get("vendor"), core.get("product")) or "?",
                                        Model=_join(core.get("vendor"), core.get("product")),
                                        **{"Serial number": _v(core.get("serial"))})} if core else {}
        boot = inv.get("firmware") or {}
        sb = boot.get("secure_boot")
        snap["bios"] = {"bios": _item(_v(fw.get("vendor")) or "BIOS", Version=_v(fw.get("version")),
                                      Date=_v(fw.get("date")), TPM=boot.get("tpm") or ("none" if boot else ""),
                                      **{"Secure Boot": "" if sb is None else ("on" if sb else "off")})} if fw else {}
        cpus = [n for n in nodes if n.get("class") == "processor" and n.get("product")]
        snap["cpu"] = {(_v(c.get("slot")) or c.get("businfo") or str(i)): _item(
            _v(c.get("product")), Model=_v(c.get("product")),
            Microcode=_v((c.get("configuration") or {}).get("microcode"))) for i, c in enumerate(cpus)}
        snap["memory"] = {}
        dimms = {d.get("locator"): d for d in inv.get("dimms") or []}
        for b in nodes:
            if b.get("class") != "memory" or not str(b.get("id", "")).startswith("bank"):
                continue
            if "[empty]" in (b.get("description") or "") or not b.get("size"):
                continue
            slot = _v(b.get("slot")) or b["id"]
            dm = dimms.get(slot) or {}
            # the speed it runs at (dmidecode), else lshw's clock
            clock = "%d MT/s" % dm["configured_mts"] if dm.get("configured_mts") else \
                "%.0f MT/s" % (int(b["clock"]) / 1e6) if b.get("clock") else ""
            snap["memory"][slot] = _item("%s: %s" % (slot, _join(_gib(b.get("size")), b.get("vendor"), b.get("product"))),
                                         Size=_gib(b.get("size")), **{"Part number": _join(b.get("vendor"), b.get("product")),
                                                                      "Serial number": _v(b.get("serial")), "Clock": clock})
    if "lsblk" in inv:
        names = {d["name"] for d in inv.get("disks") or []}
        pairs = []
        for b in inv.get("lsblk") or []:
            if b.get("name") not in names:
                continue
            serial = _v(b.get("serial")) or _v(b.get("wwn"))
            name = _join(b.get("model"), _tb(b.get("size"))) + (", S/N " + serial if serial else "")
            pairs.append((serial or "%s %s" % (_v(b.get("model")), b.get("size")),
                          _item(name, Firmware=_v(b.get("rev")), Size=_tb(b.get("size")))))
        snap["disk"] = _multiset(pairs)
    if "nics" in inv and nodes:  # card names and firmware come from lshw
        cards = {}
        for n in nodes:
            if n.get("class") == "network" and n.get("logicalname"):
                ln = n["logicalname"][0] if isinstance(n["logicalname"], list) else n["logicalname"]
                cards[ln] = n
        snap["nic"] = {}
        for n in inv.get("nics") or []:
            if n.get("kind") not in ("physical", "wireless") or not _v(n.get("mac")):
                continue
            c = cards.get(n["name"], {})
            prod = _join(c.get("vendor"), c.get("product")) or ("USB" if n.get("usb_port") else "")
            snap["nic"][n["mac"].lower()] = _item("%s %s, MAC %s" % (n["name"], prod, n["mac"].lower()),
                                                  Firmware=_v((c.get("configuration") or {}).get("firmware")))
    if inv.get("pci"):  # empty = lspci missing
        pairs = []
        for p in inv["pci"]:
            if (p.get("class_id") or "") in SKIP_PCI:
                continue
            dev, sub = ID.findall(p.get("device") or ""), ID.findall(p.get("subsystem") or "")
            rev = re.search(r"\(rev (\w+)\)", p.get("device") or "")
            # by ID, not by name (a newer pci.ids renames devices) nor by slot (a new card renumbers buses)
            key = "%s%s%s" % (dev[0] if dev else p.get("device"), " " + sub[0] if sub else "",
                              " rev " + rev.group(1) if rev else "")
            name = " ".join(PCI_NOISE.sub("", p.get("device") or "").split())
            pairs.append((key, _item("%s: %s" % (p.get("class") or "?", name))))
        snap["pci"] = _multiset(pairs)
    if "usb" in inv:
        pairs = []
        for u in inv.get("usb") or []:
            if (u.get("id") or "").startswith("1d6b:") or u.get("driver") == "hub":  # root and plain hubs
                continue
            if USB_COVERED & set((u.get("driver") or "").replace(" ", "").split(",")):
                continue
            key = (u.get("id") or "?") + (" " + u["serial"] if _v(u.get("serial")) else "")
            name = _join(u.get("manufacturer") or u.get("vendor_db"), u.get("product") or u.get("product_db"))
            pairs.append((key, _item(name or u.get("id") or "?")))
        snap["usb"] = _multiset(pairs)
    return snap


def diff(old, new):
    """Changes from snapshot old to new; kinds unknown on either side are skipped."""
    out = []
    for kind in KINDS:
        a, b = old.get(kind), new.get(kind)
        if a is None or b is None:
            continue
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append({"kind": kind, "op": "added", "key": k, "name": b[k]["name"]})
            elif k not in b:
                out.append({"kind": kind, "op": "removed", "key": k, "name": a[k]["name"]})
            elif a[k]["f"] != b[k]["f"]:
                fields = [[f, a[k]["f"].get(f, ""), b[k]["f"].get(f, "")]
                          for f in sorted(set(a[k]["f"]) | set(b[k]["f"])) if a[k]["f"].get(f) != b[k]["f"].get(f)]
                out.append({"kind": kind, "op": "changed", "key": k, "name": b[k]["name"], "fields": fields})
    return out


def _path(datadir, name):
    return os.path.join(datadir, DIR, name + ".json")


def load_one(datadir, name):
    try:
        with open(_path(datadir, name), encoding="utf-8") as f:
            h = json.load(f)
        return h if isinstance(h, dict) else None
    except (OSError, ValueError):
        return None


def load(datadir):
    """{host name: history} for the page."""
    out = {}
    for f in sorted(glob.glob(os.path.join(datadir, DIR, "*.json"))):
        h = load_one(datadir, os.path.splitext(os.path.basename(f))[0])
        if h:
            out[os.path.splitext(os.path.basename(f))[0]] = h
    return out


def record(datadir, name, inv):
    """Compare report inv of host name with its history and save. Returns the new changes (list)."""
    at = inv.get("collected_at") or ""
    new = snapshot(inv)
    h = load_one(datadir, name)
    changes = []
    if not h or h.get("snapshot") != SNAPSHOT:
        events = (h or {}).get("events") or []
        h = {"host": inv.get("host") or name, "since": at, "events": events}
    elif h.get("last_at") == at:
        return []
    else:
        old = h.get("last") or {}
        changes = diff(old, new)
        for kind in KINDS:  # unknown now: keep what was known
            if new.get(kind) is None:
                new[kind] = old.get(kind)
        if changes:
            h["events"] = (h.get("events") or []) + [{"at": at, "prev": h.get("last_at"), "changes": changes}]
            h["events"] = h["events"][-MAX_EVENTS:]
    h.update({"snapshot": SNAPSHOT, "last_at": at, "last": new})
    d = os.path.join(datadir, DIR)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.chmod(tmp, 0o640)
    os.replace(tmp, _path(datadir, name))
    return changes


def update(datadir, names=None):
    """Record every report in datadir (or only these host names). Prints new changes; returns 0."""
    from .build import load as load_reports
    for inv in load_reports(datadir, quiet=True):
        if names and inv["_name"] not in names:
            continue
        try:
            for c in record(datadir, inv["_name"], inv):
                print("change %s: %s" % (inv["_name"], describe(c)))
        except OSError as e:
            print("hwpage history: %s: %s" % (inv["_name"], e), file=sys.stderr)
    return 0


def describe(c, t=lambda s, **kw: s.format(**kw) if kw else s):
    """One change as text (t = translator)."""
    txt = "%s %s: %s" % (t(KINDS[c["kind"]]), t(c["op"]), c["name"])
    if c["op"] == "changed":
        txt += " (" + "; ".join("%s %s → %s" % (t(f), o or "–", n or "–") for f, o, n in c.get("fields", [])) + ")"
    return txt


def show(datadir, hosts=None, days=None):
    """`hwpage history`: print recorded changes, oldest first."""
    import datetime
    limit = None
    if days:
        limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    rows = []
    for name, h in load(datadir).items():
        if hosts and name not in hosts:
            continue
        for e in h.get("events") or []:
            try:
                ts = datetime.datetime.fromisoformat(e["at"])
            except (KeyError, TypeError, ValueError):
                continue
            if ts.tzinfo is None:
                ts = ts.astimezone()
            if limit and ts < limit:
                continue
            for c in e.get("changes") or []:
                rows.append((ts, name, describe(c)))
    for ts, name, txt in sorted(rows, key=lambda r: r[0]):
        print("%s  %s  %s" % (ts.strftime("%Y-%m-%d %H:%M"), name, txt))
    if not rows:
        print("no hardware changes recorded" + (" in the last %g days" % days if days else ""))
    return 0
