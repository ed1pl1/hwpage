# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests that need no root, no SSH and no hardware: python3 -m unittest discover -s tests"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hwpage import build, config, fetch, history, i18n, places  # noqa: E402

DEMO = os.path.join(ROOT, "examples", "demo")


class TestConfig(unittest.TestCase):
    def test_mini_yaml(self):
        doc = config.mini_yaml("a:\n  b: 1   # comment\n  c:\n  - x\n  - y: 2\n    z: no\nd: [1, \"a b\"]\ne: 'q # not a comment'\n")
        self.assertEqual(doc, {"a": {"b": 1, "c": ["x", {"y": 2, "z": False}]}, "d": [1, "a b"], "e": "q # not a comment"})

    def test_example_hosts(self):
        hosts = config.load_hosts(os.path.join(ROOT, "examples", "hosts.yml"))
        self.assertEqual([h["name"] for h in hosts], ["pve1", "pve2", "backup"])
        self.assertEqual(hosts[2]["user"], "hwpage")
        self.assertTrue(hosts[2]["sudo"] and hosts[2]["push"])
        self.assertEqual(hosts[0]["command"], "hwpage-collect")

    def test_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "hosts.yml")
            for text in ("hosts:\n  - host: a\n    colour: red\n", "hosts:\n  - a.x\n  - a.y\n", "nothing: 1\n"):
                with open(p, "w") as f:
                    f.write(text)
                with self.assertRaises(config.ConfigError):
                    config.load_hosts(p)

    def test_ssh_command(self):
        h = dict(config.DEFAULTS, host="h.example", name="h", port=2222, jump="j@b", sudo=True)
        cmd = fetch.ssh_command(h)
        self.assertEqual(cmd[-2:], ["root@h.example", "sudo -n hwpage-collect"])
        self.assertIn("-J", cmd)
        h["push"] = True
        self.assertEqual(fetch.ssh_command(h)[-1], "sudo -n python3 -")


class TestI18n(unittest.TestCase):
    def test_polish_plural(self):
        t = i18n.translator("pl")
        self.assertEqual([t("{n} interfaces", n=n) for n in (1, 2, 5, 12, 22)],
                         ["1 interfejs", "2 interfejsy", "5 interfejsów", "12 interfejsów", "22 interfejsy"])

    def test_every_ui_text_translated(self):
        for v in i18n.UI.values():
            self.assertIn(v, i18n.PL)


class TestBuild(unittest.TestCase):
    def test_demo_page(self):
        for lang in ("en", "pl"):
            with tempfile.TemporaryDirectory() as out:
                build.build(DEMO, out, lang=lang, stale_days=100000)
                page = open(os.path.join(out, "index.html"), encoding="utf-8").read()
                self.assertEqual(re.findall(r'class="nh">([^<]+)', page), ["node1", "node2", "node3"])
                self.assertNotIn("{{", page)
                self.assertIn("Ceph OSD.1", page)
                self.assertTrue(os.path.exists(os.path.join(out, "icons", "hdd.svg")))
                self.assertIn('lang="%s"' % lang, page)

    def test_place_icons(self):
        def tree(places):
            invs = [dict(json.load(open(os.path.join(DEMO, "node3.json"), encoding="utf-8")), _name=n) for n in places]
            page = build.Page("en", 100000).render(invs, None, places)
            for name in set(re.findall(r'src="icons/([\w-]+)\.svg"', page)):
                self.assertTrue(os.path.exists(os.path.join(os.path.dirname(build.__file__), "icons", name + ".svg")), name)
            return re.findall(r'<details class="place d(\d)".*?icons/([\w-]+)\.svg.*?class="pn">([^<]+)', page)
        self.assertEqual(tree({
            "a": {"site": "City", "location": ["Suterena"], "rack": "R1"},
            "b": {"site": "City", "location": ["1. piętro", "Office", "rack R1"], "rack": None},
            "c": {"site": "City", "location": [], "rack": "R1"},
            "d": {"site": None, "location": ["Ground floor"], "rack": None},
            "e": None,
        }), [("0", "site", "City"), ("1", "floor", "1. piętro"), ("2", "room", "Office"), ("3", "room", "rack R1"),
             ("1", "rack", "rack R1"), ("1", "basement", "Suterena"), ("2", "rack", "rack R1"),
             ("0", "devices", "No location"), ("1", "floor", "Ground floor")])

    def test_location_names(self):
        for name, want in (("Suterena", "basement"), ("Piwnica", "basement"), ("Untergeschoss", "basement"),
                           ("2. Obergeschoss", "floor"), ("Level1", "floor"), ("Level 1", "floor"), ("Parter", "floor"),
                           ("PIĘTRO 2", "floor"), ("Office", "room"), ("Serwerownia", "room")):
            self.assertEqual(build.location_icon(name), want, name)

    def test_stale_and_failed_disk(self):
        with tempfile.TemporaryDirectory() as d:
            r = json.load(open(os.path.join(DEMO, "node3.json"), encoding="utf-8"))
            r["collected_at"] = "2000-01-01T00:00:00+00:00"
            r["smart"][0]["data"]["smart_status"] = {"passed": False}
            with open(os.path.join(d, "x.json"), "w") as f:
                json.dump(r, f)
            with open(os.path.join(d, "broken.json"), "w") as f:
                f.write("{not json")
            build.build(d, os.path.join(d, "www"))
            page = open(os.path.join(d, "www", "index.html"), encoding="utf-8").read()
            self.assertIn("SMART FAILED", page)
            self.assertRegex(page, r"data is \d+ days old")


class TestSensors(unittest.TestCase):
    def test_warnings_and_cores(self):
        r = json.load(open(os.path.join(DEMO, "node1.json"), encoding="utf-8"))
        r["sensors"] = [
            {"chip": "coretemp", "device": "coretemp.0", "readings": [
                {"type": "temp", "index": 1, "label": "Package id 0", "value": 91.0, "max": 80.0, "crit": 100.0},
                {"type": "temp", "index": 2, "label": "Core 0", "value": 85.0, "max": 80.0, "crit": 100.0},
                {"type": "temp", "index": 3, "label": "Core 1", "value": 90.0, "max": 80.0, "crit": 100.0}]},
            {"chip": "nct6798", "device": "nct6775.656", "readings": [
                {"type": "fan", "index": 1, "label": None, "value": 0.0},                  # empty header: no warning
                {"type": "fan", "index": 2, "label": "CPU fan", "value": 150.0, "min": 300.0}]}]
        import datetime
        r["collected_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        s, body = build.Page("pl", 100000).node(dict(r, _name="x"))
        self.assertRegex(s["cpu_temp"], r"^CPU 91 °C o \d\d:\d\d$")
        self.assertIn("Rdzenie (2)", body)
        self.assertIn("85–90 °C", body)
        self.assertTrue(any("Package id 0: 91 °C" in w for w in s["warn"]))
        self.assertTrue(any("CPU fan" in w for w in s["warn"]))
        self.assertFalse(any("fan1" in w for w in s["warn"]))
        # a reading from two days ago (failed fetch): greyed out, no warnings, says when
        r["collected_at"] = (datetime.datetime.now().astimezone() - datetime.timedelta(days=2)).isoformat()
        s, body = build.Page("pl", 100000).node(dict(r, _name="x"))
        self.assertRegex(s["cpu_temp"], r"^CPU 91 °C odczyt \d{4}-")
        self.assertIn("stary odczyt", body)
        self.assertEqual(s["warn"], [])


class TestHealth(unittest.TestCase):
    def test_vulns_ram_errors_firmware(self):
        r = json.load(open(os.path.join(DEMO, "node1.json"), encoding="utf-8"))
        r.update({
            "firmware": {"uefi": True, "secure_boot": False, "tpm": "2.0"},
            "cpu_vulnerabilities": {"gather_data_sampling": "Vulnerable: No microcode", "meltdown": "Not affected",
                                    "spectre_v2": "Mitigation: Enhanced IBRS"},
            "dimms": [{"locator": "Controller0-ChannelA-DIMM0", "speed_mts": 3200, "configured_mts": 2400}],
            "edac": [{"mc": "mc0", "ce": 3, "ue": 0, "dimms": [{"label": "DIMM_A1", "ce": 3, "ue": 0}]}],
        })
        r["nics"][0]["errors"] = {"rx": 0, "tx": 0, "crc": 12}
        r["pci"][0]["aer"] = {"correctable": 5, "nonfatal": 0, "fatal": 0}
        r["pci"][1]["aer"] = {"correctable": 0, "nonfatal": 1, "fatal": 0}
        s, body = build.Page("pl", 100000).node(dict(r, _name="x"))
        w = "\n".join(s["warn"])
        self.assertNotIn("gather_data_sampling", w)     # shown in the CPU section, not a server warning
        self.assertIn("gather_data_sampling", body)
        self.assertIn("podatności: 1", body)
        self.assertIn("skorygowane 3", w)
        self.assertIn("CRC 12", w)
        self.assertIn("niekrytyczne 1", w)
        self.assertNotIn("korygowalne 5", w)           # a few correctable PCIe errors: shown, not a warning
        self.assertIn("korygowalne 5", body)
        self.assertIn("2400 MT/s", body)
        self.assertIn("poniżej znamionowej", body)
        self.assertIn("UEFI, Secure Boot wyłączony", body)
        self.assertIn("Podatności CPU: niezałatane 1 z 3", body)


class TestCollector(unittest.TestCase):
    def test_guest_nets(self):
        from hwpage import collector
        nets = collector.guest_nets({"net1": "name=eth1,bridge=vmbr1,hwaddr=BC:24:11:00:00:02,tag=20,type=veth",
                                     "net0": "virtio=BC:24:11:00:00:01,bridge=vmbr0,firewall=1", "onboot": 1})
        self.assertEqual([(n["id"], n["mac"], n["bridge"], n["vlan"]) for n in nets],
                         [("net0", "bc:24:11:00:00:01", "vmbr0", None), ("net1", "bc:24:11:00:00:02", "vmbr1", "20")])

    def test_runs_without_root(self):
        """Missing tools and missing root give a partial report, never a crash."""
        p = subprocess.run([sys.executable, os.path.join(ROOT, "hwpage", "collector.py"), "--no-guests"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(d["schema"], 1)
        for k in ("host", "os", "lsblk", "disks", "smart", "pci", "nics", "usb", "sensors", "missing"):
            self.assertIn(k, d)


class FakeNetBox:
    """Minimal NetBox API on localhost: devices and nested locations."""
    LOCS = [{"id": 1, "name": "0K", "parent": None}, {"id": 2, "name": "Suterena", "parent": {"id": 1}}]
    DEVS = {"node1": {"name": "node1", "site": {"name": "Rzepin"}, "location": {"id": 2, "name": "Suterena"},
                      "rack": None, "display_url": "http://nb/dcim/devices/1/"}}

    def __enter__(self):
        import http.server
        import threading
        import urllib.parse
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(u.query)
                outer.auth = self.headers.get("Authorization")
                if u.path == "/api/dcim/locations/":
                    res = outer.LOCS
                elif u.path == "/api/dcim/devices/":
                    res = [outer.DEVS[q["name"][0]]] if q["name"][0] in outer.DEVS else []
                else:
                    self.send_error(404)
                    return
                body = json.dumps({"results": res}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        return self

    def __exit__(self, *a):
        self.srv.shutdown()


class TestPlaces(unittest.TestCase):
    def hosts(self):
        return [dict(config.DEFAULTS, host="node1", name="node1"),
                dict(config.DEFAULTS, host="node2", name="node2", site="Kutno", location="1K/Biuro", rack="R1"),
                dict(config.DEFAULTS, host="node3", name="node3")]

    def test_config_only(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(places.update(self.hosts(), None, d), 0)
            p = places.load(d)
            self.assertEqual(sorted(p), ["node2"])
            self.assertEqual(p["node2"]["location"], ["1K", "Biuro"])

    def test_netbox_first_then_config(self):
        with tempfile.TemporaryDirectory() as d, FakeNetBox() as nb:
            tok = os.path.join(d, "token")
            with open(tok, "w") as f:
                f.write("nbt_abc.def\n")
            self.assertEqual(places.update(self.hosts(), {"url": nb.url, "token_file": tok,
                                                          "link_url": "https://netbox.example/"}, d), 0)
            self.assertEqual(nb.auth, "Bearer nbt_abc.def")
            p = places.load(d)
            self.assertEqual((p["node1"]["site"], p["node1"]["location"], p["node1"]["source"]),
                             ("Rzepin", ["0K", "Suterena"], "netbox"))
            self.assertEqual(p["node1"]["url"], "https://netbox.example/dcim/devices/1/")
            self.assertEqual(p["node2"]["source"], "config")  # not in NetBox -> hosts.yml
            self.assertNotIn("node3", p)

    def test_netbox_down_keeps_previous(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "places.json"), "w") as f:
                json.dump({"node1": {"site": "Old", "location": [], "rack": None, "source": "netbox"}}, f)
            rc = places.update(self.hosts()[:1], {"url": "http://127.0.0.1:9", "token": "x", "timeout": 2}, d)
            self.assertEqual(rc, 1)
            self.assertEqual(places.load(d)["node1"]["site"], "Old")

    def test_config_netbox_section(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "hosts.yml")
            with open(p, "w") as f:
                f.write("netbox:\n  url: https://nb.example\n  token_file: /x\ndefaults:\n  site: A\n"
                        "hosts:\n  - host: a\n    location: F1/R2\n")
            hosts, nb = config.load_config(p)
            self.assertEqual(nb["url"], "https://nb.example")
            self.assertEqual((hosts[0]["site"], hosts[0]["location"]), ("A", "F1/R2"))
            with open(p, "w") as f:
                f.write("netbox:\n  url: x\n  password: y\nhosts:\n  - a\n")
            with self.assertRaises(config.ConfigError):
                config.load_config(p)

    def test_page_grouped(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("node1", "node2", "node3"):
                shutil.copy(os.path.join(DEMO, n + ".json"), d)
            places.update(self.hosts(), None, d)
            build.build(d, os.path.join(d, "www"), lang="pl", stale_days=100000)
            page = open(os.path.join(d, "www", "index.html"), encoding="utf-8").read()
            self.assertEqual(re.findall(r'class="pn">([^<]+)', page),
                             ["Kutno", "1K", "Biuro", "szafa R1", "Bez lokalizacji"])
            self.assertIn("5 serwerów", "".join(i18n.translator("pl")("{n} servers", n=5)))
            self.assertNotIn('class="card"', page)
            self.assertIn("szafa R1", page)
            self.assertEqual(re.findall(r'class="nh">([^<]+)', page), ["node2", "node1", "node3"])


class TestHistory(unittest.TestCase):
    def report(self, at, **change):
        r = json.load(open(os.path.join(DEMO, "node1.json"), encoding="utf-8"))
        r["collected_at"] = at
        for n in build.walk(r["lshw"]):
            if n.get("id") == "firmware" and "bios" in change:
                n["version"] = change["bios"]
            if n.get("id") == "bank:1" and "ram_serial" in change:
                n["serial"] = change["ram_serial"]
        if change.get("no_disk"):
            r["lsblk"] = [b for b in r["lsblk"] if b["name"] != "nvme0n1"]
        if change.get("no_lshw"):
            r["lshw"] = {}
        for p in r["pci"]:  # a newer pci.ids renames devices: not a hardware change
            if change.get("pci_renamed"):
                p["device"] = p["device"].replace("Intel Corporation", "Intel Corp.")
        return r

    def test_changes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(history.record(d, "n", self.report("2026-11-01T03:00:00+00:00")), [])  # baseline
            self.assertEqual(history.record(d, "n", self.report("2026-11-02T03:00:00+00:00", pci_renamed=True)), [])
            ch = history.record(d, "n", self.report("2026-11-03T03:00:00+00:00", bios="9.99", ram_serial="NEW1",
                                                     no_disk=True))
            self.assertEqual(sorted((c["kind"], c["op"]) for c in ch),
                             [("bios", "changed"), ("disk", "removed"), ("memory", "changed")])
            bios = next(c for c in ch if c["kind"] == "bios")
            self.assertIn(["Version", "5.05", "9.99"], bios["fields"])
            # same report again, or a report without lshw: nothing new; lshw parts are kept, not "removed"
            self.assertEqual(history.record(d, "n", self.report("2026-11-03T03:00:00+00:00")), [])
            self.assertEqual(history.record(d, "n", self.report("2026-11-04T03:00:00+00:00", no_lshw=True,
                                                                no_disk=True)), [])
            ch = history.record(d, "n", self.report("2026-11-05T03:00:00+00:00", bios="9.99", ram_serial="NEW1"))
            self.assertEqual([(c["kind"], c["op"]) for c in ch], [("disk", "added")])
            h = history.load(d)["n"]
            self.assertEqual(len(h["events"]), 2)
            self.assertEqual(h["since"], "2026-11-01T03:00:00+00:00")

    def test_page(self):
        with tempfile.TemporaryDirectory() as d:
            build.build(DEMO, d, lang="pl", stale_days=100000)
            page = open(os.path.join(d, "index.html"), encoding="utf-8").read()
            self.assertEqual(page.count("Zmiany sprzętu"), 3)
            self.assertIn("dodano</span> Samsung SSD 990 EVO 2TB", page)
            self.assertIn("Wersja: 5.03 → 5.05", page)
            self.assertIn("brak zmian sprzętu od", page)


if __name__ == "__main__":
    unittest.main()
