# SPDX-License-Identifier: GPL-3.0-or-later
"""Build: data/*.json (from hwpage-collect) -> one static, searchable index.html."""
import datetime
import glob
import html
import json
import os
import re
import shutil
import sys

from . import __version__, history as history_mod, places as places_mod
from .i18n import translator

HERE = os.path.dirname(os.path.abspath(__file__))
PLACEHOLDER = re.compile(r"to be filled|default string|system product name|system version|not specified|"
                         r"^none$|^0+$|o\.e\.m", re.I)
TEMP_WARN, TEMP_BAD = 55, 65   # °C
CPU_CHIPS = ("coretemp", "k10temp", "zenpower")
CHIP_NAMES = [("coretemp", "CPU"), ("k10temp", "CPU"), ("zenpower", "CPU"), ("nvme", "NVMe"), ("drivetemp", "Disk"),
              ("nouveau", "GPU"), ("amdgpu", "GPU"), ("radeon", "GPU"), ("i915", "GPU"), ("pch_", "Chipset"),
              ("acpitz", "ACPI"), ("dell_smm", "Dell SMM"), ("iwlwifi", "Wi-Fi"), ("r8169", "Network card"),
              ("igc", "Network card"), ("nct", "Motherboard"), ("it87", "Motherboard"), ("f718", "Motherboard"),
              ("asus", "Motherboard"), ("gigabyte", "Motherboard")]
WEAR_WARN = 90                 # % of rated endurance used
SENSOR_OLD_HOURS = 20          # sensors read longer ago (a failed fetch) are greyed out, without warnings
RECENT_DAYS = 30
AER_WARN = 100                 # correctable PCIe errors since boot worth a warning (a few are normal)               # a hardware change this recent is shown in the server line


def E(x):
    return html.escape("" if x is None else str(x))


def clean(x):
    return "" if x is None or PLACEHOLDER.search(str(x)) else str(x).replace("(To Be Filled By O.E.M.)", "").strip()


def model_of(vendor, product):
    v, p = clean(vendor), clean(product)
    return p if v and p.lower().startswith(v.split()[0].lower()) else ("%s %s" % (v, p)).strip()


def walk(n):
    yield n
    for c in n.get("children", []) or []:
        yield from walk(c)


def size(b, dec=0, si=False):
    if not b:
        return ""
    b = float(b)
    if si:
        return "%.1f TB" % (b / 1e12) if b >= 1e12 else "%.0f GB" % (b / 1e9)
    return "%.*f GiB" % (dec, b / 2 ** 30)


def hz(v):
    return "%.0f MHz" % (int(v) / 1e6) if v else ""


def mbps(v):
    """Link speed in Mbit/s (number or string) -> '2.5 Gbit/s' / '480 Mbit/s'."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    return "%g Gbit/s" % (v / 1000) if v >= 1000 else "%g Mbit/s" % v


def thousands(n):
    return "{:,}".format(n).replace(",", " ")


# A location is a floor, a basement or a room only by its name; anything else is a room
BASEMENT = re.compile(r"basement|cellar|suteren|piwnic|podziemi|keller|untergeschoss|sous-sol", re.I)
FLOOR = re.compile(r"floor|storey|\blevel(?![a-z])|attic|pi[eę]tr|parter|poddasz|strych|poziom|etage|geschoss|étage", re.I)


def location_icon(name):
    return "basement" if BASEMENT.search(name) else "floor" if FLOOR.search(name) else "room"


def icon(name, cls="ic"):
    return '<img class="%s" src="icons/%s.svg" alt="">' % (cls, name)


def badge(text, kind):
    return '<span class="b %s">%s</span>' % (kind, E(text))


def first(x):
    return x[0] if isinstance(x, list) and x else x


class Page:
    def __init__(self, lang, stale_days):
        self.t = translator(lang)
        self.stale_days = stale_days

    # ------------------------------------------------------------ html helpers

    def table(self, head, rows, cls=""):
        if not rows:
            return '<p class="muted">%s</p>' % E(self.t("no data"))
        h = "".join("<th>%s</th>" % E(self.t(x)) for x in head)
        r = "".join("<tr>" + "".join("<td>%s</td>" % c for c in row) + "</tr>" for row in rows)
        return '<div class="tw"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, h, r)

    def section(self, ic, title, body, extra="", open_=True):
        return ('<details class="sec"%s><summary>%s<span>%s</span><span class="extra">%s</span></summary>'
                '<div class="body">%s</div></details>' % (" open" if open_ else "", icon(ic), E(self.t(title)), extra, body))

    def kv(self, pairs):
        return '<dl class="kv">' + "".join("<dt>%s</dt><dd>%s</dd>" % (E(self.t(k)), v)
                                           for k, v in pairs if v not in ("", None)) + "</dl>"

    # ------------------------------------------------------------ SMART

    def smart_info(self, s):
        t = self.t
        d = s.get("data", {}) or {}
        nv = d.get("nvme_smart_health_information_log", {}) or {}
        attrs = {a["id"]: a for a in (d.get("ata_smart_attributes", {}) or {}).get("table", []) if "id" in a}

        def raw(i):
            return attrs.get(i, {}).get("raw", {}).get("value")

        written = ""
        if nv.get("data_units_written"):
            written = size(nv["data_units_written"] * 512000, si=True)
        elif raw(241) is not None:
            written = size(raw(241) * (d.get("logical_block_size") or 512), si=True)
        wear = nv.get("percentage_used")
        if wear is None and (d.get("endurance_used") or {}).get("current_percent") is not None:
            wear = d["endurance_used"]["current_percent"]
        problems = []
        for i, name in ((5, "reallocated"), (197, "pending"), (198, "uncorrectable"), (199, "CRC errors")):
            if raw(i):
                problems.append("%s: %s" % (t(name), raw(i)))
        if nv.get("media_errors"):
            problems.append("%s: %s" % (t("media errors"), nv["media_errors"]))
        if nv.get("critical_warning"):
            problems.append("critical warning: %s" % nv["critical_warning"])
        return {"ok": (d.get("smart_status") or {}).get("passed"), "hours": (d.get("power_on_time") or {}).get("hours"),
                "temp": (d.get("temperature") or {}).get("current"), "written": written, "wear": wear,
                "problems": problems, "fw": d.get("firmware_version"), "model": d.get("model_name"),
                "serial": d.get("serial_number"), "family": d.get("model_family"),
                "iface": ((d.get("interface_speed") or {}).get("current") or {}).get("string")}

    # ------------------------------------------------------------ one server

    def sensors(self, inv, warn, old=False):
        """Sensors section and the CPU temperature for the summary line. old: a reading from a past fetch,
        shown greyed out and without warnings, since it says nothing about now."""
        t = self.t
        rows, cpu_temp = [], None
        units = {"temp": "%.0f °C", "fan": "%.0f " + t("rpm"), "in": "%.2f V", "power": "%.1f W"}
        for c in inv.get("sensors") or []:
            chip = c.get("chip") or "?"
            name = next((t(n) for pre, n in CHIP_NAMES if chip.startswith(pre)), chip)
            where = '<div class="muted">%s%s</div>' % (E(chip), " · " + E(c["device"]) if c.get("device") else "")
            readings = c.get("readings") or []
            cores = [r for r in readings if r["type"] == "temp" and re.match(r"^Core \d+$", r.get("label") or "")]
            if chip in CPU_CHIPS:
                temps = [r for r in readings if r["type"] == "temp"]
                pkg = next((r for r in temps if (r.get("label") or "").startswith(("Package", "Tctl", "Tdie"))), None)
                if temps:
                    cpu_temp = (pkg or max(temps, key=lambda r: r["value"]))["value"]
            shown = [r for r in readings if r not in cores]
            if len(cores) > 1:  # one row for all cores: min–max
                hot = max(cores, key=lambda r: r["value"])
                shown.append(dict(hot, label=t("Cores ({n})", n=len(cores)),
                                  text="%.0f–%.0f °C" % (min(r["value"] for r in cores), hot["value"])))
            elif cores:
                shown += cores
            for i, r in enumerate(shown):
                kind, v = r["type"], r["value"]
                label = r.get("label") or (t("fan {n}", n=r["index"]) if kind == "fan" else "%s%d" % (kind, r["index"]))
                txt = r.get("text") or units[kind] % v
                state = "plain"
                if old:
                    pass
                elif kind == "temp":
                    if r.get("alarm") or (r.get("crit") is not None and v >= r["crit"]):
                        state = "bad"
                    elif r.get("max") is not None and v >= r["max"]:
                        state = "warn"
                    if state != "plain":
                        warn.append("%s %s: %.0f °C (%s %.0f °C)" % (name, label, v, t("limit"),
                                                                     r.get("max") if r.get("max") is not None else r["crit"]))
                elif kind == "fan" and (r.get("alarm") or (r.get("min") and v < r["min"])):
                    state = "bad"  # a 0 rpm fan without a minimum may just be an empty header
                    warn.append("%s %s: %s" % (name, label, txt))
                lim = lambda k: E(units[kind] % r[k]) if r.get(k) is not None and kind in ("temp", "in") else ""
                rows.append([E(name) + where if i == 0 else "", E(label), badge(txt, "muted" if old else state),
                             lim("max"), lim("crit")])
        html = self.table(["Chip", "Sensor", "Value", "High", "Critical"], rows)
        if old and rows:
            html = '<p class="muted">%s</p>' % E(t("old reading: the values are not current")) + html
        return html, ("CPU %.0f °C" % cpu_temp if cpu_temp is not None else ""), len(rows)

    def changes(self, hist):
        """Changes section from data/history/<host>.json: (html, extra, last change date if recent, open)."""
        t = self.t
        rows, recent = [], None
        for e in reversed((hist or {}).get("events") or []):
            when, ts = e.get("at") or "", None
            try:
                ts = datetime.datetime.fromisoformat(when)
                if ts.tzinfo is None:
                    ts = ts.astimezone()
                when = ts.astimezone().strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                pass
            if ts and recent is None and (datetime.datetime.now(ts.tzinfo) - ts).days < RECENT_DAYS:
                recent = ts.astimezone().strftime("%Y-%m-%d")
            prev = ""
            try:
                prev = '<div class="muted">%s</div>' % E(t("previous data {when}", when=datetime.datetime.fromisoformat(
                    e["prev"]).astimezone().strftime("%Y-%m-%d %H:%M")))
            except (KeyError, TypeError, ValueError):
                pass
            for i, c in enumerate(e.get("changes") or []):
                kind = {"added": "ok", "removed": "warn"}.get(c["op"], "plain")
                txt = badge(t(c["op"]), kind) + " " + E(c["name"])
                if c.get("fields"):
                    txt += '<ul class="chg">' + "".join("<li>%s: %s → %s</li>" % (E(t(f)), E(o or "–"), E(n or "–"))
                                                        for f, o, n in c["fields"]) + "</ul>"
                rows.append([E(when) + prev if i == 0 else "", E(t(history_mod.KINDS.get(c["kind"], c["kind"]))), txt])
        since = ""
        if (hist or {}).get("since"):
            try:
                since = datetime.datetime.fromisoformat(hist["since"]).astimezone().strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                pass
        if rows:
            body = self.table(["Date", "Component", "Change"], rows)
            extra = t("{n} changes", n=len(rows)) + (" · " + t("watched since {date}", date=since) if since else "")
        else:
            body = '<p class="muted">%s</p>' % E(t("no hardware changes since {date}", date=since) if since else t("no data"))
            extra = t("none since {date}", date=since) if since else ""
        return body, extra, recent

    def local_time(self, iso):
        try:
            return datetime.datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return ""

    def boot_text(self, fw):
        if not fw:
            return ""
        if not fw.get("uefi"):
            return self.t("legacy BIOS")
        sb = fw.get("secure_boot")
        return "UEFI" + ("" if sb is None else ", Secure Boot " + self.t("on" if sb else "off"))

    def vulns(self, inv):
        """CPU vulnerabilities the kernel reports: (html, number vulnerable). Not server warnings: most cannot be
        fixed from the server (no microcode for old CPUs, or locked by the BIOS), and would mark it forever."""
        t = self.t
        v = inv.get("cpu_vulnerabilities") or {}
        rows, bad = [], 0
        for name, txt in sorted(v.items(), key=lambda x: (not x[1].startswith("Vulnerable"), x[0])):
            if txt.startswith("Not affected"):
                continue
            kind = "warn" if txt.startswith("Vulnerable") else "ok" if "Mitigation" in txt else "plain"
            if kind == "warn":
                bad += 1
            rows.append([E(name), badge(t("vulnerable") if kind == "warn" else t("mitigated") if kind == "ok" else "?", kind),
                         E(txt)])
        if not v:
            return "", 0
        n_ok = sum(1 for x in v.values() if x.startswith("Not affected"))
        return ('<details class="sub"%s><summary>%s</summary>%s<p class="muted">%s</p></details>'
                % (" open" if bad else "", E(t("CPU vulnerabilities: {bad} of {n} not mitigated", bad=bad, n=len(v))),
                   self.table(["Vulnerability", "State", "Kernel"], rows),
                   E(t("{n} more: not affected", n=n_ok)) if n_ok else "")), bad

    def place_text(self, p):
        if not p:
            return ""
        txt = " › ".join(x for x in [p.get("site")] + list(p.get("location") or []) if x)
        if p.get("rack"):
            txt += (", " if txt else "") + self.t("rack {rack}", rack=p["rack"])
        return txt

    def node(self, inv, place=None, hist=None):
        t = self.t
        lshw = inv.get("lshw") or {}
        nodes = list(walk(lshw))
        osinfo = inv.get("os") or {}
        warn = []

        # --- system, board, BIOS
        core = next((n for n in nodes if n.get("id") == "core"), {})
        fw = next((n for n in nodes if n.get("id") == "firmware"), {})
        sysinfo = self.kv([
            ("Vendor", E(clean(lshw.get("vendor")))), ("Model", E(clean(lshw.get("product")))),
            ("Serial number", E(clean(lshw.get("serial")))), ("Chassis", E((lshw.get("configuration") or {}).get("chassis"))),
            ("Motherboard", E(" ".join(x for x in (clean(core.get("vendor")), clean(core.get("product"))) if x))),
            ("Board serial", E(clean(core.get("serial")))),
            ("BIOS", E(" ".join(x for x in (fw.get("vendor"), fw.get("version")) if x))), ("BIOS date", E(fw.get("date"))),
            ("Operating system", E(osinfo.get("name"))), ("Kernel", E(osinfo.get("kernel"))),
            ("Proxmox VE", E(osinfo.get("pve_version"))),
            ("Boot", E(self.boot_text(inv.get("firmware")))),
            ("TPM", E((inv.get("firmware") or {}).get("tpm") or (t("none") if "firmware" in inv else ""))),
            ("Booted", E(self.local_time(inv.get("boot_time")))),
            ("Collector", E(inv.get("collector"))),
            ("Place", (E(self.place_text(place)) + (' <a href="%s">NetBox</a>' % E(place["url"]) if (place or {}).get("url") else "")
                       if place else ""))])

        # --- CPU
        cpus = [n for n in nodes if n.get("class") == "processor" and n.get("product")]
        cpu_rows = []
        for c in cpus:
            cf = c.get("configuration", {}) or {}
            cpu_rows.append([E(c.get("product")), E("%s / %s" % (cf.get("cores", "?"), cf.get("threads", "?"))),
                             E(hz(c.get("capacity"))), E(c.get("slot")), E(cf.get("microcode"))])
        cpu_html = self.table(["Model", "Cores / threads", "Max clock", "Socket", "Microcode"], cpu_rows)
        vuln_html, vuln_bad = self.vulns(inv)
        cpu_html += vuln_html

        # --- RAM
        banks = [n for n in nodes if n.get("class") == "memory" and str(n.get("id", "")).startswith("bank")]
        sysmem = next((n for n in nodes if n.get("class") == "memory" and n.get("description") == "System Memory"), {})
        ram_rows, used = [], 0
        dimms = {d.get("locator"): d for d in inv.get("dimms") or []}
        for b in sorted(banks, key=lambda x: x.get("slot", "")):
            empty = "[empty]" in (b.get("description") or "")
            used += not empty
            desc = (b.get("description") or "").replace("[empty]", "").strip()
            dm = {} if empty else dimms.get(b.get("slot")) or {}
            clock, rated = E(hz(b.get("clock"))), ""
            if dm.get("configured_mts"):  # dmidecode: what it runs at, and what the module is rated for
                clock = E("%d MT/s" % dm["configured_mts"])
                if dm.get("speed_mts"):
                    rated = E("%d MT/s" % dm["speed_mts"])
                    if dm["configured_mts"] < dm["speed_mts"]:
                        clock += " " + badge(t("below rated"), "warn")
            ram_rows.append([E(b.get("slot")), badge(t("empty"), "muted") if empty else E(size(b.get("size"))), E(desc),
                             "" if empty else E(clean(b.get("vendor"))), "" if empty else E(clean(b.get("product"))),
                             "" if empty else E(clean(b.get("serial"))), "" if empty else clock, rated])
        ram_total = size(sysmem.get("size")) or size(sum(b.get("size") or 0 for b in banks))
        ram_extra = t("{size} · {used} of {slots} slots used", size=ram_total, used=used, slots=len(banks)) if banks else ram_total
        ram_html = self.table(["Slot", "Size", "Type", "Vendor", "Part number", "Serial number", "Clock", "Rated"],
                              ram_rows)
        edac = inv.get("edac") or []
        if edac:  # ECC memory: error counters since boot
            ce = sum(m.get("ce") or 0 for m in edac)
            ue = sum(m.get("ue") or 0 for m in edac)
            per = ", ".join("%s: %s/%s" % (d["label"], d.get("ce") or 0, d.get("ue") or 0)
                            for m in edac for d in m.get("dimms") or [] if d.get("ce") or d.get("ue"))
            txt = t("ECC errors since boot: corrected {ce}, uncorrected {ue}", ce=ce, ue=ue)
            ram_html += '<p>%s%s</p>' % (badge(txt, "bad" if ue else "warn" if ce else "ok"),
                                         ' <span class="muted">%s</span>' % E(per) if per else "")
            if ce or ue:
                warn.append(txt + (" (%s)" % per if per else ""))

        # --- disks: lsblk + smartctl + roles/USB port from the collector
        smart_by_dev = {s["device"].replace("/dev/", ""): s for s in inv.get("smart", [])}
        dinfo = {d["name"]: d for d in inv.get("disks", [])}
        disk_rows = []
        for b in inv.get("lsblk", []):
            name = b.get("name", "")
            if name not in dinfo:
                continue
            di = dinfo[name]
            s = smart_by_dev.get(name) or smart_by_dev.get(re.sub(r"n\d+$", "", name))
            si = self.smart_info(s) if s else {}
            tran = (b.get("tran") or "").upper()
            if di.get("usb_port"):
                tran += " (%s %s)" % (t("port"), di["usb_port"])
            if si.get("ok") is True:
                st = badge("OK", "ok")
            elif si.get("ok") is False:
                st = badge("FAILED", "bad")
                warn.append("%s: SMART FAILED" % name)
            else:
                st = badge(t("n/a"), "muted")
            if si.get("problems"):
                st += " " + badge(", ".join(si["problems"]), "warn")
                warn.append("%s: %s" % (name, ", ".join(si["problems"])))
            temp, temp_html = si.get("temp"), ""
            if temp is not None:
                temp_html = badge("%s °C" % temp, "bad" if temp >= TEMP_BAD else "warn" if temp >= TEMP_WARN else "plain")
                if temp >= TEMP_BAD:
                    warn.append("%s: %s °C" % (name, temp))
            wear = si.get("wear")
            wear_html = ""
            if wear is not None:
                wear_html = badge("%s %%" % wear, "warn") if wear >= WEAR_WARN else E("%s %%" % wear)
                if wear >= WEAR_WARN:
                    warn.append("%s: %s %s %%" % (name, t("wear"), wear))
            usb = "USB" in tran
            ic = "media-usb" if usb else "chip" if name.startswith("nvme") else "hdd"
            fam = '<div class="muted">%s</div>' % E(si["family"]) if si.get("family") else ""
            iface = '<div class="muted">%s</div>' % E(si["iface"]) if si.get("iface") else ""
            disk_rows.append([icon(ic, "ics") + E(name), E(si.get("model") or b.get("model")) + fam,
                              E(si.get("serial") or b.get("serial")), E(si.get("fw") or b.get("rev")),
                              E(size(b.get("size"), si=True)), E(tran) + iface, E(", ".join(di.get("roles") or [])), st,
                              E(thousands(si["hours"]) if si.get("hours") is not None else ""), temp_html, wear_html,
                              E(si.get("written"))])
        disk_html = self.table(["Disk", "Model", "Serial number", "Firmware", "Size", "Interface", "Role", "SMART",
                                "Power-on hours", "Temp.", "Wear", "Written"], disk_rows)

        # --- network: lshw cards + state/speed/IP/USB port from the collector
        nics = {n["name"]: n for n in inv.get("nics", [])}
        net_rows, seen = [], set()

        def net_row(name, product, vendor, mac, cf, capacity, businfo):
            n = nics.get(name, {})
            seen.add(name)
            now = mbps(n.get("speed_mbps")) or (cf.get("speed") or "")
            cap = "%g Gbit/s" % (capacity / 1e9) if capacity else ""
            if cap and n.get("speed_mbps") and n["speed_mbps"] * 1e6 > capacity:
                cap = ""  # lshw reports a lower capacity than the negotiated speed (USB NICs)
            up = n.get("state") == "up" or (not n and cf.get("link") == "yes")
            link = badge("up", "ok") if up else badge("down", "muted")
            master = n.get("master") or ""
            ips = n.get("ipv4") or (nics.get(master, {}).get("ipv4") if master else []) or []
            where = "USB %s %s" % (t("port"), n["usb_port"]) if n.get("usb_port") else businfo or ""
            ic = "wireless" if n.get("kind") == "wireless" or cf.get("wireless") else \
                "media-usb" if n.get("usb_port") else "network-interface"
            errs = {k: v for k, v in (n.get("errors") or {}).items() if v}
            err_html = ""
            if errs:
                err_html = badge(" · ".join("%s %s" % (k.upper(), thousands(v)) for k, v in sorted(errs.items())), "warn")
                warn.append("%s: %s" % (name, t("network errors since boot: {e}", e=", ".join(
                    "%s %s" % (k.upper(), v) for k, v in sorted(errs.items())))))
            net_rows.append([icon(ic, "ics") + E(name), E(product) + '<div class="muted">%s</div>' % E(vendor), E(mac),
                             link, E(now), E(cap), E(cf.get("driver") or n.get("driver")), E(cf.get("firmware")),
                             E(master), E(", ".join(ips)), E(where), err_html])

        for n in nodes:
            if n.get("class") != "network" or not n.get("logicalname"):
                continue
            name = first(n["logicalname"])
            cf = n.get("configuration", {}) or {}
            nic = nics.get(name, {})
            prod = n.get("product") or (t("USB network adapter") + " (%s)" % cf.get("driver", "") if nic.get("usb_port") else "")
            net_row(name, prod, n.get("vendor"), n.get("serial") or nic.get("mac"), cf, n.get("capacity"), n.get("businfo"))
        for name, n in sorted(nics.items()):  # physical NICs lshw did not see
            if name not in seen and n.get("kind") in ("physical", "wireless"):
                net_row(name, t("USB network adapter") if n.get("usb_port") else "", "", n.get("mac"), {}, None, "")
        virt = [[E(n["name"]), E(t(n.get("kind"))), badge(n.get("state") or "?", "ok" if n.get("state") == "up" else "muted"),
                 E(", ".join(sorted(m for m, x in nics.items() if x.get("master") == n["name"]))),
                 E(", ".join(n.get("ipv4") or [])), E(n.get("mac"))]
                for n in inv.get("nics", []) if n.get("kind") in ("bridge", "bond", "vlan", "virtual")]
        net_html = self.table(["Interface", "Card", "MAC", "Link", "Speed", "Max.", "Driver", "Firmware", "Bridge", "IP",
                               "Location", "Errors"], net_rows)
        if virt:
            net_html += ('<details class="sub"><summary>%s (%d)</summary>%s</details>'
                         % (E(t("Bridges, bonds, VLANs and tunnels")), len(virt),
                            self.table(["Interface", "Type", "State", "Members", "IP", "MAC"], virt)))

        # --- PCI / PCIe
        pci_rows = []
        for p in inv.get("pci", []):
            aer = {k: v for k, v in (p.get("aer") or {}).items() if v}
            aer_html = ""
            if aer:
                serious = aer.get("fatal") or aer.get("nonfatal")
                aer_html = badge(", ".join("%s %s" % (t(k), thousands(v)) for k, v in sorted(aer.items())),
                                 "bad" if serious else "warn")
                if serious or aer.get("correctable", 0) >= AER_WARN:
                    warn.append("PCIe %s: %s" % (p.get("slot"), t("errors since boot: {e}", e=", ".join(
                        "%s %s" % (t(k), v) for k, v in sorted(aer.items())))))
            if not p.get("link_now") and not p.get("link_max") and not aer:
                continue
            lw = E(p.get("link_now", ""))
            if p.get("downgraded") or (p.get("link_now") and p.get("link_max") and p["link_now"] != p["link_max"]):
                lw += " " + badge(t("below max."), "warn")
            pci_rows.append([E(p.get("slot")), E(p.get("class")), E(p.get("device")), lw, E(p.get("link_max")),
                             E(p.get("driver")), aer_html])
        pci_all = [[E(p.get("slot")), E(p.get("class")), E(p.get("device")), E(p.get("subsystem")), E(p.get("driver"))]
                   for p in inv.get("pci", [])]
        pci_html = (self.table(["Slot", "Class", "Device", "Link now", "Link max.", "Driver", "Errors"], pci_rows)
                    + '<details class="sub"><summary>%s (%d)</summary>' % (E(t("All PCI devices")), len(pci_all))
                    + self.table(["Slot", "Class", "Device", "Subsystem", "Driver"], pci_all) + "</details>")

        # --- USB
        usb_rows = []
        for u in sorted(inv.get("usb", []), key=lambda x: [int(p) for p in re.findall(r"\d+", x.get("port", ""))]):
            # the device's own name, else the name from the hardware database (as lsusb shows it)
            prod = E(u.get("product") or u.get("product_db"))
            if u.get("product") and u.get("product_db") and u["product_db"].lower() != u["product"].lower():
                prod += '<div class="muted">%s</div>' % E(u["product_db"])
            ver = re.match(r"\s*(\d+)\.(\d)", u.get("usb_version") or "")
            speed = E(mbps(u.get("speed_mbps")))
            try:
                if ver and int(ver.group(1)) >= 3 and float(u.get("speed_mbps") or 0) <= 480:
                    speed += " " + badge(t("below max."), "warn")  # a USB 3 device in a USB 2 port or cable
            except ValueError:
                pass
            usb_rows.append([E(u.get("port")), E(u.get("id")), E(u.get("manufacturer") or u.get("vendor_db")), prod,
                             E(", ".join(t(c) for c in u.get("classes") or [])), E(u.get("serial")),
                             E("%s.%s" % ver.groups() if ver else ""), speed,
                             E("%d mA" % u["max_power_ma"] if u.get("max_power_ma") else ""), E(u.get("driver"))])
        usb_html = self.table(["Port", "ID", "Vendor", "Device", "Class", "Serial number", "USB", "Speed", "Power",
                               "Driver"], usb_rows)

        # --- Proxmox guests (only when the collector found pvesh)
        guests_html = ""
        if "guests" in inv:
            g_rows = [[E(g.get("vmid")), E("VM" if g.get("kind") == "qemu" else "LXC"), E(g.get("name")),
                       badge(g.get("status", ""), "ok" if g.get("status") == "running" else "muted"), E(g.get("cpus")),
                       E("%g GiB" % round((g.get("maxmem_mb") or 0) / 1024, 1)), E("%s GB" % g.get("maxdisk_gb")),
                       E(", ".join(i["ip"] for i in g.get("ips", [])))] for g in inv["guests"]]
            guests_html = self.section("guests", "Virtual machines and containers",
                                       self.table(["VMID", "Type", "Name", "State", "vCPU", "RAM", "Disk", "IP"], g_rows),
                                       E(len(g_rows)), False)

        # --- data age
        age_days, when = None, inv.get("collected_at") or ""
        try:
            ts = datetime.datetime.fromisoformat(when)
            age_days = (datetime.datetime.now(ts.tzinfo) - ts).total_seconds() / 86400
            when = ts.astimezone().strftime("%Y-%m-%d %H:%M")  # same zone as "generated"
        except (TypeError, ValueError):
            pass
        if age_days is not None and age_days > self.stale_days:
            warn.insert(0, t("data is {n} days old", n=int(age_days)))
        if inv.get("missing"):
            warn.append(t("missing tools on the server: {tools}", tools=", ".join(inv["missing"])))

        n_warn = len(warn)
        sens_old = age_days is not None and age_days * 24 > SENSOR_OLD_HOURS
        sens_html, cpu_temp, sens_n = self.sensors(inv, warn, sens_old)
        sens_warn = warn[n_warn:]
        read_at = ""
        if age_days is not None:
            read_at = t("reading {when}", when=when) if sens_old or not cpu_temp else t("at {time}", time=when[-5:])
        if cpu_temp and read_at:  # a one-off reading, not the temperature now
            cpu_temp += " " + read_at
        chg_html, chg_extra, chg_recent = self.changes(hist)
        cpu0 = cpus[0].get("product", "") if cpus else ""
        body = (self.section("dmi", "System, board, BIOS", sysinfo)
                + self.section("processor", "Processor", cpu_html, E(cpu0) + (" " + badge(
                    t("vulnerable: {n}", n=vuln_bad), "warn") if vuln_bad else ""))
                + self.section("memory", "Memory", ram_html, E(ram_extra))
                + self.section("hdd", "Disks", disk_html, E(t("{n} pcs", n=len(disk_rows))))
                + self.section("network-interface", "Network", net_html, E(t("{n} interfaces", n=len(net_rows))))
                + (self.section("dmi", "Sensors", sens_html,
                                E(cpu_temp or " · ".join(x for x in (t("{n} sensors", n=sens_n), read_at) if x)),
                                bool(sens_warn)) if "sensors" in inv else "")
                + self.section("pci", "PCI / PCIe", pci_html, "", False)
                + self.section("usb", "USB", usb_html, E(t("{n} devices", n=len(usb_rows))), False)
                + (self.section("devices", "Hardware changes", chg_html, E(chg_extra), bool(chg_recent))
                   if hist is not None else "")
                + guests_html)
        return {"host": inv.get("host") or inv["_name"], "id": inv["_name"],
                "model": (model_of(lshw.get("vendor"), lshw.get("product")) if clean(lshw.get("product"))
                          else model_of(core.get("vendor"), core.get("product"))),  # no DMI product: show the board
                "cpu": cpu0, "ram": ram_extra, "place": self.place_text(place), "cpu_temp": cpu_temp,
                "disks": len(disk_rows), "warn": warn, "when": when, "changed": chg_recent}, body

    # ------------------------------------------------------------ whole page

    def node_html(self, s, body):
        t = self.t
        st = badge(t("warnings: {n}", n=len(s["warn"])), "warn") if s["warn"] else badge("OK", "ok")
        if s.get("changed"):
            st += " " + badge(t("hardware changed {date}", date=s["changed"]), "info")
        warn = ('<ul class="warn">' + "".join("<li>%s</li>" % E(w) for w in s["warn"]) + "</ul>") if s["warn"] else ""
        line2 = " · ".join(E(x) for x in (s["cpu"], s.get("cpu_temp"), s["ram"], t("disks: {n}", n=s["disks"]),
                                          t("data from {when}", when=s["when"])) if x)
        return ('<details class="node" id="%s"><summary>%s<div class="nt"><div><span class="nh">%s</span> %s '
                '<span class="extra">%s</span></div><div class="muted">%s</div></div></summary>%s%s</details>'
                % (E(s["id"]), icon("computer", "icl"), E(s["host"]), st, E(s["model"]), line2, warn, body))

    def render(self, invs, title, places=None, histories=None):
        t = self.t
        places = places or {}
        histories = histories or {}
        # tree: site > location > … > rack > servers; servers without a place in their own branch
        tree = {"kids": {}, "nodes": []}
        grouped = any(places.get(inv["_name"]) for inv in invs)
        for inv in sorted(invs, key=lambda i: i["_name"]):
            s, body = self.node(inv, places.get(inv["_name"]), histories.get(inv["_name"]))
            item = (s, self.node_html(s, body))
            p = places.get(inv["_name"])
            # (name, icon): the icon also keeps a rack apart from a location of the same name
            none = (t("No location"), "devices")
            path = ([(p["site"], "site") if p.get("site") else none]
                    + [(x, location_icon(x)) for x in p.get("location") or []]
                    + ([(t("rack {rack}", rack=p["rack"]), "rack")] if p.get("rack") else [])) if p else [none]
            br = tree
            for key in (path if grouped else []):
                br = br["kids"].setdefault(key, {"kids": {}, "nodes": []})
            br["nodes"].append(item)

        def count(br):
            n, w = len(br["nodes"]), sum(1 for s, _ in br["nodes"] if s["warn"])
            for k in br["kids"].values():
                kn, kw = count(k)
                n, w = n + kn, w + kw
            return n, w

        def html_of(br, depth):
            out = "".join(h for _, h in br["nodes"])
            for name, ic in sorted(br["kids"], key=lambda x: (x[1] == "devices", x[0].lower(), x[1])):
                k = br["kids"][name, ic]
                n, w = count(k)
                extra = E(t("{n} servers", n=n)) + (" " + badge(t("warnings: {n}", n=w), "warn") if w else "")
                out += ('<details class="place d%d" open><summary>%s<span class="pn">%s</span><span class="extra">%s</span>'
                        '</summary><div class="pbody">%s</div></details>'
                        % (depth, icon(ic),
                           E(name), extra, html_of(k, depth + 1)))
            return out

        nodes_html = html_of(tree, 0)
        with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
            tpl = f.read()
        values = {
            "LANG": t.lang, "TITLE": E(title or t("Server hardware")),
            "NODES": nodes_html or '<p class="muted">%s</p>' % E(t("no data")),
            "NOW": E(datetime.datetime.now().strftime("%Y-%m-%d %H:%M")), "VERSION": __version__,
        }
        values.update({k: E(v) for k, v in t.ui().items()})
        return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), m.group(0)), tpl)


def load(datadir, quiet=False):
    invs = []
    for f in sorted(glob.glob(os.path.join(datadir, "*.json"))):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError) as e:
            if not quiet:
                print("hwpage build: skipping %s: %s" % (f, e), file=sys.stderr)
            continue
        if os.path.basename(f) == places_mod.FILE:
            continue
        if not isinstance(d, dict) or "schema" not in d:
            if quiet:
                continue
            print("hwpage build: skipping %s: not a hwpage-collect report" % f, file=sys.stderr)
            continue
        d["_name"] = os.path.splitext(os.path.basename(f))[0]
        invs.append(d)
    return invs


def build(datadir, outdir, lang="en", title=None, stale_days=8):
    invs = load(datadir)
    page = Page(lang, stale_days).render(invs, title, places_mod.load(datadir), history_mod.load(datadir))
    os.makedirs(outdir, exist_ok=True)
    icons = os.path.join(outdir, "icons")
    os.makedirs(icons, exist_ok=True)
    for svg in glob.glob(os.path.join(HERE, "icons", "*.svg")):
        shutil.copyfile(svg, os.path.join(icons, os.path.basename(svg)))
    tmp = os.path.join(outdir, ".index.html.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(tmp, os.path.join(outdir, "index.html"))
    print("hwpage build: %d servers -> %s" % (len(invs), os.path.join(outdir, "index.html")))
    return 0
