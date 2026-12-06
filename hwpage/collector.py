#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""hwpage-collect: read-only hardware report of one Linux server, as JSON on stdout.

Runs lshw, lsblk, smartctl and lspci, reads /sys, and (on Proxmox VE) asks pvesh
for VMs/containers. Changes nothing on the system. Python 3.9+, standard library
only; missing tools are skipped and listed in "missing".

Run as root: without it lshw, smartctl and lspci return much less.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys

VERSION = "0.5.0"
SCHEMA = 1

# smartctl -x sections that are large and not shown on the page
SMART_DROP = ("ata_log_directory", "ata_smart_error_log", "ata_smart_self_test_log", "ata_sct_capabilities",
              "ata_device_statistics", "ata_phy_event_counters", "ata_smart_selective_self_test_log",
              "nvme_error_information_log", "nvme_self_test_log")
# virtual block devices that are not physical disks
VIRTUAL_DISK = re.compile(r"^(zd|rbd|loop|nbd|ram|zram|dm-|md|sr)\d")
# virtual network interfaces not worth listing (Proxmox firewall, taps, veths, docker)
VIRTUAL_NIC = re.compile(r"^(lo|tap\d|veth|fwbr|fwln|fwpr|docker|br-[0-9a-f]{12}|virbr)")
USB_PORT = re.compile(r"^\d+-\d+(\.\d+)*$")

missing = []


def have(tool):
    if shutil.which(tool):
        return True
    if tool not in missing:
        missing.append(tool)
    return False


def run(cmd, timeout=120):
    if not have(cmd[0]):
        return ""
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                              timeout=timeout).stdout
    except Exception:
        return ""


def js(cmd, default, timeout=120):
    try:
        return json.loads(run(cmd, timeout) or "null") or default
    except ValueError:
        return default


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def usb_port(sysfs_path):
    """USB port of a device (e.g. "2-1.4") from its /sys path, or None if not on USB."""
    try:
        parts = os.path.realpath(sysfs_path).split("/")
    except OSError:
        return None
    ports = [p for p in parts if USB_PORT.match(p)]
    return ports[-1] if ports else None


def link_name(path):
    try:
        return os.path.basename(os.readlink(path))
    except OSError:
        return None


# ---------------------------------------------------------------- system

def collect_os():
    rel = {}
    for line in (read("/etc/os-release", "") or "").splitlines():
        k, _, v = line.partition("=")
        rel[k] = v.strip('"')
    out = {"name": rel.get("PRETTY_NAME"), "kernel": os.uname().release, "arch": os.uname().machine}
    m = re.search(r"pve-manager/(\S+)", run(["pveversion"], 30)) if shutil.which("pveversion") else None
    if m:
        out["pve_version"] = m.group(1)
    return out


def collect_firmware():
    """Boot mode, Secure Boot and TPM, from /sys (no mokutil, no tpm2-tools)."""
    out = {"uefi": os.path.isdir("/sys/firmware/efi"), "secure_boot": None, "tpm": None}
    try:  # EFI variable: 4 attribute bytes, then 1 = enabled
        with open("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c", "rb") as f:
            out["secure_boot"] = f.read()[-1:] == b"\x01"
    except OSError:
        pass
    if os.path.isdir("/sys/class/tpm/tpm0"):
        major = read("/sys/class/tpm/tpm0/tpm_version_major")
        out["tpm"] = {"2": "2.0", "1": "1.2"}.get(major, major or "?")
    return out


def collect_cpu_vulns():
    """/sys/devices/system/cpu/vulnerabilities: {name: kernel's status text}."""
    root = "/sys/devices/system/cpu/vulnerabilities"
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return {}
    return {n: read(os.path.join(root, n), "") for n in names}


def _mts(v):
    m = re.match(r"(\d+)\s*(MT/s|MHz)", v or "")
    return int(m.group(1)) if m else None


def collect_dimms():
    """RAM modules from dmidecode: rated and configured speed (lshw gives only one of them)."""
    if not shutil.which("dmidecode"):  # optional: lshw has the rest
        return None
    out, cur = [], None
    for line in run(["dmidecode", "-t", "17"], 60).splitlines():
        if line.startswith("Memory Device"):
            cur = {}
            out.append(cur)
        elif cur is not None and line.startswith("\t") and ":" in line and not line.startswith("\t\t"):
            k, v = line.strip().split(":", 1)
            cur[k.strip()] = v.strip()
    dimms = []
    for d in out:
        if not d.get("Size") or d["Size"].startswith(("No Module", "Unknown", "0")):
            continue
        dimms.append({"locator": d.get("Locator"), "bank": d.get("Bank Locator"), "size": d.get("Size"),
                      "type": d.get("Type"), "speed_mts": _mts(d.get("Speed")),
                      "configured_mts": _mts(d.get("Configured Memory Speed") or d.get("Configured Clock Speed")),
                      "manufacturer": d.get("Manufacturer"), "part": (d.get("Part Number") or "").strip() or None,
                      "serial": d.get("Serial Number"), "rank": d.get("Rank")})
    return dimms


def collect_edac():
    """Memory error counters of ECC controllers (empty without ECC RAM)."""
    out = []
    for mc in sorted(glob.glob("/sys/devices/system/edac/mc/mc[0-9]*")):
        dimms = []
        for d in sorted(glob.glob(mc + "/dimm[0-9]*") + glob.glob(mc + "/rank[0-9]*")):
            ce, ue = read(d + "/dimm_ce_count"), read(d + "/dimm_ue_count")
            dimms.append({"label": read(d + "/dimm_label") or os.path.basename(d),
                          "ce": int(ce) if (ce or "").isdigit() else None, "ue": int(ue) if (ue or "").isdigit() else None})
        ce, ue = read(mc + "/ce_count"), read(mc + "/ue_count")
        out.append({"mc": os.path.basename(mc), "ce": int(ce) if (ce or "").isdigit() else None,
                    "ue": int(ue) if (ue or "").isdigit() else None, "dimms": dimms})
    return out


def collect_lshw():
    tree = js(["lshw", "-json", "-quiet"], {})
    return tree[0] if isinstance(tree, list) and tree else tree


def collect_lsblk():
    cols = "NAME,KNAME,PKNAME,TYPE,TRAN,SIZE,MODEL,SERIAL,REV,WWN,ROTA,HCTL,FSTYPE,MOUNTPOINT,LABEL,PARTLABEL"
    return js(["lsblk", "-J", "-b", "-o", cols], {}).get("blockdevices", [])


def collect_smart():
    out = []
    for line in run(["smartctl", "--scan-open"]).splitlines():
        m = re.match(r"^(\S+)\s+-d\s+(\S+)", line)
        if not m:
            continue
        dev, typ = m.groups()
        d = js(["smartctl", "-j", "-x", "-d", typ, dev], {})
        for k in SMART_DROP:
            d.pop(k, None)
        out.append({"device": dev, "type": typ, "data": d})
    return out


def collect_pci():
    out, cur = [], None
    for line in run(["lspci", "-vv", "-nn"]).splitlines():
        if line and not line[0].isspace():
            m = re.match(r"^(\S+)\s+(.+?)\s+\[([0-9a-f]{4})\]:\s+(.*)$", line)
            cur = ({"slot": m.group(1), "class": m.group(2), "class_id": m.group(3), "device": m.group(4)} if m
                   else {"slot": line.split()[0], "device": line})
            out.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("Subsystem:"):
            cur["subsystem"] = s.split(":", 1)[1].strip()
        elif s.startswith("Kernel driver in use:"):
            cur["driver"] = s.split(":", 1)[1].strip()
        elif s.startswith("Physical Slot:"):
            cur["physical_slot"] = s.split(":", 1)[1].strip()
        elif s.startswith(("LnkCap:", "LnkSta:")):
            sp = re.search(r"Speed ([0-9.]+GT/s)", s)
            w = re.search(r"Width (x\d+)", s)
            key = "link_max" if s.startswith("LnkCap:") else "link_now"
            cur[key] = " ".join(x.group(1) for x in (w, sp) if x)
            if key == "link_now" and "downgraded" in s:
                cur["downgraded"] = True
    for p in out:  # PCIe AER error counters since boot
        base = "/sys/bus/pci/devices/" + (p["slot"] if p["slot"].count(":") == 2 else "0000:" + p["slot"])
        aer = {}
        for kind, f in (("correctable", "aer_dev_correctable"), ("nonfatal", "aer_dev_nonfatal"),
                        ("fatal", "aer_dev_fatal")):
            m = re.search(r"^TOTAL_ERR_\w+\s+(\d+)", read(base + "/" + f, "") or "", re.M)
            if m:
                aer[kind] = int(m.group(1))
        if aer:
            p["aer"] = aer
    return out


# ---------------------------------------------------------------- disk roles

def storage_maps():
    """Lookups for what uses a block device: LVM VG, Ceph OSD, ZFS pool."""
    vg_of = {}
    for line in run(["pvs", "--noheadings", "-o", "pv_name,vg_name"], 60).splitlines():
        f = line.split()
        if len(f) == 2:
            vg_of[os.path.realpath(f[0])] = f[1]
    osd_of = {}
    if shutil.which("ceph-volume"):  # optional: absent on nodes without Ceph, not reported as missing
        for osd_id, lvs in (js(["ceph-volume", "lvm", "list", "--format", "json"], {}, 60) or {}).items():
            for lv in lvs if isinstance(lvs, list) else []:
                for dev in lv.get("devices", []):
                    osd_of[os.path.realpath(dev)] = osd_id
    return vg_of, osd_of


def roles_of(node, vg_of, osd_of):
    """Roles of a disk, from the disk itself and everything on it (partitions, LVs, ...)."""
    roles = []

    def add(r):
        if r and r not in roles:
            roles.append(r)

    def visit(n):
        dev = os.path.realpath("/dev/" + n["name"])
        fs = n.get("fstype") or ""
        if dev in osd_of:
            add("Ceph OSD." + osd_of[dev])
        elif fs == "LVM2_member":
            vg = vg_of.get(dev, "")
            add("Ceph" if vg.startswith("ceph-") else ("LVM " + vg).strip())
        elif fs == "zfs_member":
            add(("ZFS " + (n.get("label") or "")).strip())
        elif fs == "linux_raid_member":
            add(("mdraid " + (n.get("label") or "")).strip())
        elif fs == "swap":
            add("swap")
        elif fs == "ceph_bluestore":
            add("Ceph")
        mp = n.get("mountpoint")
        if mp and mp != "[SWAP]" and n.get("type") in ("part", "disk", "crypt", "lvm"):
            add(mp)
        if n.get("type") in ("part", "disk", "crypt", "lvm", "raid1", "raid0", "raid5", "raid6", "raid10"):
            for c in n.get("children", []) or []:
                visit(c)

    visit(node)
    if any(r.startswith("Ceph OSD") for r in roles):  # the OSD's own LV shows up as plain "Ceph" too
        roles = [r for r in roles if r != "Ceph"]
    return roles


def collect_disks(lsblk):
    """Per physical disk: USB port and roles (what the prototype took from nb-inventory)."""
    vg_of, osd_of = storage_maps()
    out = []
    for b in lsblk:
        name = b.get("name", "")
        if b.get("type") != "disk" or VIRTUAL_DISK.match(name):
            continue
        out.append({"name": name, "usb_port": usb_port("/sys/block/%s/device" % name),
                    "roles": roles_of(b, vg_of, osd_of)})
    return out


# ---------------------------------------------------------------- network

def collect_nics():
    addrs = {}
    for a in js(["ip", "-j", "addr"], [], 30):
        addrs[a.get("ifname")] = [i["local"] + "/" + str(i["prefixlen"]) for i in a.get("addr_info", [])
                                 if i.get("family") == "inet" and i.get("scope") == "global"]
    out = []
    for name in sorted(os.listdir("/sys/class/net")):
        base = "/sys/class/net/" + name
        if VIRTUAL_NIC.match(name) or not os.path.isdir(base):  # bonding_masters is a file
            continue
        if os.path.isdir(base + "/bridge"):
            kind = "bridge"
        elif os.path.isdir(base + "/bonding"):
            kind = "bond"
        elif os.path.exists("/proc/net/vlan/" + name):
            kind = "vlan"
        elif os.path.exists(base + "/device"):
            kind = "wireless" if os.path.isdir(base + "/wireless") else "physical"
        else:
            kind = "virtual"
        speed = read(base + "/speed")  # read fails (EINVAL) when the link is down
        out.append({
            "name": name, "kind": kind, "state": read(base + "/operstate"),
            "speed_mbps": int(speed) if speed and speed.lstrip("-").isdigit() and int(speed) > 0 else None,
            "mac": read(base + "/address"), "mtu": int(read(base + "/mtu", "0") or 0) or None,
            "master": link_name(base + "/master"),
            "driver": link_name(base + "/device/driver") if kind in ("physical", "wireless") else None,
            "usb_port": usb_port(base + "/device") if os.path.exists(base + "/device") else None,
            "ipv4": addrs.get(name, []),
            # error counters since boot (dropped packets are not errors: unknown protocols, filtered VLANs)
            "errors": {k: int(read(base + "/statistics/" + f, "0") or 0)
                       for k, f in (("rx", "rx_errors"), ("tx", "tx_errors"), ("crc", "rx_crc_errors"))}
            if kind in ("physical", "wireless") else None,
        })
    return out


# ---------------------------------------------------------------- USB

USB_CLASSES = {"01": "audio", "02": "communications", "03": "HID", "05": "physical", "06": "image", "07": "printer",
               "08": "mass storage", "0a": "CDC data", "0b": "smart card", "0d": "content security", "0e": "video",
               "0f": "healthcare", "10": "audio/video", "11": "billboard", "dc": "diagnostic", "e0": "wireless",
               "ef": "misc", "fe": "application", "ff": "vendor specific"}


def udev_props(dev):
    """Properties udev stored for a device ("189:2"): names from the hardware database that lsusb shows."""
    out = {}
    if not dev:
        return out
    try:
        with open("/run/udev/data/c" + dev, errors="replace") as f:
            for line in f:
                if line.startswith("E:") and "=" in line:
                    k, v = line[2:].rstrip("\n").split("=", 1)
                    out[k] = v
    except OSError:
        pass
    return out


def collect_usb():
    root = "/sys/bus/usb/devices"
    out = []
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return out
    for port in entries:
        if not USB_PORT.match(port):
            continue  # root hubs (usb1) and interfaces (1-2:1.0)
        d = os.path.join(root, port)
        if read(d + "/bDeviceClass") == "09":
            continue  # hubs
        ifaces = [i for i in entries if i.startswith(port + ":")]
        drivers = sorted({link_name(os.path.join(root, i, "driver")) for i in ifaces} - {None})
        classes = [read(d + "/bDeviceClass")]
        if classes[0] in (None, "00", "ef"):  # class set per interface
            classes = [read(os.path.join(root, i, "bInterfaceClass")) for i in sorted(ifaces)]
        names = []
        for c in classes:
            n = USB_CLASSES.get((c or "").lower())
            if n and n not in names:
                names.append(n)
        power = re.match(r"(\d+)mA", read(d + "/bMaxPower") or "")
        db = udev_props(read(d + "/dev"))
        out.append({"port": port, "id": "%s:%s" % (read(d + "/idVendor", "?"), read(d + "/idProduct", "?")),
                    "manufacturer": read(d + "/manufacturer"), "product": read(d + "/product"),
                    "vendor_db": db.get("ID_VENDOR_FROM_DATABASE"), "product_db": db.get("ID_MODEL_FROM_DATABASE"),
                    "serial": read(d + "/serial"), "speed_mbps": read(d + "/speed"),
                    "usb_version": (read(d + "/version") or "").strip() or None,
                    "max_power_ma": int(power.group(1)) if power else None, "classes": names,
                    "driver": ", ".join(drivers) or None})
    return out


# ---------------------------------------------------------------- sensors (hwmon)

HWMON = re.compile(r"^(temp|fan|in|power)(\d+)_(input|average)$")
SCALE = {"temp": 1000.0, "fan": 1.0, "in": 1000.0, "power": 1e6}   # m°C, rpm, mV, µW -> °C, rpm, V, W


def collect_sensors():
    """Temperatures, fans, voltages and power from /sys/class/hwmon – what lm-sensors shows, without lm-sensors."""
    root = "/sys/class/hwmon"
    out = []
    try:
        chips = sorted(os.listdir(root), key=lambda x: int(re.sub(r"\D", "", x) or 0))
    except OSError:
        return out
    for chip in chips:
        base = os.path.join(root, chip)
        try:
            files = os.listdir(base)
        except OSError:
            continue
        readings = []
        for f in sorted(files):
            m = HWMON.match(f)
            if not m or (m.group(3) == "average" and m.group(1) + m.group(2) + "_input" in files):
                continue
            kind, idx = m.group(1), int(m.group(2))
            pre = os.path.join(base, "%s%d_" % (kind, idx))

            def num(name):
                v = read(pre + name)
                try:
                    return int(v) / SCALE[kind]
                except (TypeError, ValueError):
                    return None
            value = num(m.group(3))
            if value is None:
                continue  # e.g. a Wi-Fi card that is down
            r = {"type": kind, "index": idx, "label": read(pre + "label") or None, "value": round(value, 3)}
            for lim in ("min", "max", "crit"):
                v = num(lim)
                # drivers fill unused limits with absolute zero or ~65000 °C
                if v is not None and not (kind == "temp" and (v <= -273 or v >= 1000)):
                    r[lim] = round(v, 3)
            unset = r.get("max") is not None and r.get("max") <= (r.get("min") or 0)
            if unset:  # limits the BIOS never programmed (min = max = 0): no limits, and their alarm means nothing
                r.pop("min", None)
                r.pop("max", None)
            alarms = [read(pre + a) for a in ("alarm", "crit_alarm", "max_alarm") if read(pre + a) is not None]
            if alarms and not unset:
                r["alarm"] = any(a == "1" for a in alarms)
            if kind == "temp" and (value <= 0 or ("max" not in r and "crit" not in r and value >= 125)):
                continue  # an unconnected input (0 or below in a running server) or an unpopulated slot
            readings.append(r)
        if readings:
            out.append({"chip": read(base + "/name"), "device": link_name(base + "/device"),
                        "readings": sorted(readings, key=lambda r: (r["type"], r["index"]))})
    return out


# ---------------------------------------------------------------- Proxmox guests

MAC = re.compile(r"\b([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\b")


def collect_guests(with_ips):
    if not shutil.which("pvesh"):
        return None  # not a Proxmox node: no section at all
    node = socket.gethostname().split(".")[0]
    out = []
    for kind in ("qemu", "lxc"):
        for g in js(["pvesh", "get", "/nodes/%s/%s" % (node, kind), "--output-format", "json"], [], 60):
            vmid = g.get("vmid")
            cfg = js(["pvesh", "get", "/nodes/%s/%s/%s/config" % (node, kind, vmid), "--output-format", "json"], {}, 30)
            item = {"vmid": vmid, "kind": kind, "name": g.get("name"), "status": g.get("status"),
                    "cpus": g.get("cpus"), "maxmem_mb": round((g.get("maxmem") or 0) / 2 ** 20),
                    "maxdisk_gb": round((g.get("maxdisk") or 0) / 1e9),
                    "onboot": bool(int(cfg.get("onboot") or 0)),
                    "description": (cfg.get("description") or "")[:1000],
                    "nets": guest_nets(cfg), "ips": []}
            if with_ips and g.get("status") == "running":
                item["ips"] = guest_ips(node, kind, vmid)
            out.append(item)
    return sorted(out, key=lambda g: int(g["vmid"] or 0))


def guest_nets(cfg):
    """netN lines of a VM/container config: qemu 'virtio=MAC,bridge=..', lxc 'name=eth0,hwaddr=MAC,..'."""
    out = []
    for key in sorted((k for k in cfg if re.match(r"^net\d+$", k)), key=lambda k: int(k[3:])):
        conf = str(cfg[key])
        opts = dict(p.split("=", 1) for p in conf.split(",") if "=" in p)
        m = MAC.search(conf)
        out.append({"id": key, "mac": m.group(1).lower() if m else None, "bridge": opts.get("bridge"),
                    "vlan": opts.get("tag"), "conf": conf})
    return out


def guest_ips(node, kind, vmid):
    if kind == "lxc":
        ifs = js(["pvesh", "get", "/nodes/%s/lxc/%s/interfaces" % (node, vmid), "--output-format", "json"], [], 15)
        cand = [(i.get("name"), i.get("hwaddr"), (i.get("inet") or "").partition("/")[0],
                 (i.get("inet") or "").partition("/")[2]) for i in ifs]
    else:  # needs qemu-guest-agent in the VM; short timeout because a missing agent hangs
        res = js(["pvesh", "get", "/nodes/%s/qemu/%s/agent/network-get-interfaces" % (node, vmid),
                  "--output-format", "json"], {}, 15)
        cand = [(i.get("name"), i.get("hardware-address"), a.get("ip-address"), a.get("prefix"))
                for i in res.get("result", []) for a in i.get("ip-addresses", []) if a.get("ip-address-type") == "ipv4"]
    return [{"if": n, "ip": ip, "prefix": int(p) if str(p).isdigit() else None,
             "mac": None if not mac or mac.strip("0:") == "" else mac.lower()}
            for n, mac, ip, p in cand
            if ip and not ip.startswith("127.") and not re.match(r"^(docker|br-|veth|lo$)", n or "")]


def boot_time():
    """When the error counters started (they reset at boot)."""
    for line in (read("/proc/stat", "") or "").splitlines():
        if line.startswith("btime "):
            return datetime.datetime.fromtimestamp(int(line.split()[1]), datetime.timezone.utc).astimezone().isoformat(
                timespec="seconds")
    return None


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Read-only hardware report of this server as JSON (for hwpage).")
    ap.add_argument("--no-guests", action="store_true", help="skip Proxmox VMs/containers")
    ap.add_argument("--no-guest-ips", action="store_true", help="skip guest IPs (guest agent queries)")
    ap.add_argument("--pretty", action="store_true", help="indented JSON")
    ap.add_argument("--version", action="version", version="hwpage-collect " + VERSION)
    a = ap.parse_args()

    if os.geteuid() != 0:
        print("hwpage-collect: not root, the report will be incomplete (serials, SMART, PCIe links)", file=sys.stderr)

    lsblk = collect_lsblk()
    out = {
        "schema": SCHEMA,
        "collector": "hwpage-collect " + VERSION,
        "collected_at": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "host": socket.gethostname(),
        "os": collect_os(),
        "lshw": collect_lshw(),
        "lsblk": lsblk,
        "disks": collect_disks(lsblk),
        "smart": collect_smart(),
        "pci": collect_pci(),
        "nics": collect_nics(),
        "usb": collect_usb(),
        "sensors": collect_sensors(),
        "firmware": collect_firmware(),
        "cpu_vulnerabilities": collect_cpu_vulns(),
        "dimms": collect_dimms(),
        "edac": collect_edac(),
        "boot_time": boot_time(),
    }
    if not a.no_guests:
        guests = collect_guests(not a.no_guest_ips)
        if guests is not None:
            out["guests"] = guests
    out["missing"] = missing
    json.dump(out, sys.stdout, indent=1 if a.pretty else None, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
