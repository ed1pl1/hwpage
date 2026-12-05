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

from hwpage import build, config, fetch, i18n, places  # noqa: E402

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
        s, body = build.Page("pl", 100000).node(dict(r, _name="x"))
        self.assertEqual(s["cpu_temp"], "CPU 91 °C")
        self.assertIn("Rdzenie (2)", body)
        self.assertIn("85–90 °C", body)
        self.assertTrue(any("Package id 0: 91 °C" in w for w in s["warn"]))
        self.assertTrue(any("CPU fan" in w for w in s["warn"]))
        self.assertFalse(any("fan1" in w for w in s["warn"]))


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


if __name__ == "__main__":
    unittest.main()
