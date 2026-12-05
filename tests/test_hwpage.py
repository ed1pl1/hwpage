# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests that need no root, no SSH and no hardware: python3 -m unittest discover -s tests"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hwpage import build, config, fetch, i18n  # noqa: E402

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
        for k in ("host", "os", "lsblk", "disks", "smart", "pci", "nics", "usb", "missing"):
            self.assertIn(k, d)


if __name__ == "__main__":
    unittest.main()
