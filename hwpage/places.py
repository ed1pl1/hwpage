# SPDX-License-Identifier: GPL-3.0-or-later
"""Places: where each server stands – site, nested location, rack – saved as data/places.json.

Source of truth, in order:
  1. NetBox (optional `netbox:` section in hosts.yml): the device with the host's name
     (or `netbox_name`), its site, location with all parent locations, and rack;
  2. `site`, `location` ("Floor 1/Room 2"), `rack` set for the host in hosts.yml.
Read-only: hwpage never writes to NetBox. If NetBox cannot be reached, the previous
places.json entry of a host is kept.
"""
import json
import os
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

FILE = "places.json"


def _split(location):
    if not location:
        return []
    if isinstance(location, list):
        return [str(x).strip() for x in location if str(x).strip()]
    return [p.strip() for p in str(location).split("/") if p.strip()]


def from_config(h):
    if not (h.get("site") or h.get("location") or h.get("rack")):
        return None
    return {"site": h.get("site"), "location": _split(h.get("location")), "rack": h.get("rack"), "source": "config"}


class NetBox:
    def __init__(self, cfg):
        self.url = cfg["url"].rstrip("/")
        if not self.url.endswith("/api"):
            self.url += "/api"
        token = cfg.get("token") or os.environ.get("HWPAGE_NETBOX_TOKEN")
        if cfg.get("token_file"):
            with open(os.path.expanduser(cfg["token_file"])) as f:
                token = f.read().strip()
        if not token:
            raise ValueError("netbox: set token_file (or HWPAGE_NETBOX_TOKEN)")
        # NetBox 4.5+ v2 tokens ("nbt_…") use Bearer, older v1 tokens use "Token"
        self.auth = ("Bearer " if token.startswith("nbt_") else "Token ") + token
        if cfg.get("verify") is False:
            self.ctx = ssl._create_unverified_context()
        else:
            self.ctx = ssl.create_default_context(cafile=os.path.expanduser(cfg["ca"]) if cfg.get("ca") else None)
            self.ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)  # private CAs often lack keyUsage
        self.timeout = cfg.get("timeout") or 20
        self.link_url = (cfg.get("link_url") or "").rstrip("/")
        self.locations = None

    def get(self, path, **params):
        params.setdefault("limit", 1000)
        req = urllib.request.Request("%s%s?%s" % (self.url, path, urllib.parse.urlencode(params)),
                                     headers={"Authorization": self.auth, "Accept": "application/json"})
        with urllib.request.urlopen(req, context=self.ctx, timeout=self.timeout) as r:
            return json.load(r)["results"]

    def location_path(self, loc):
        if not loc:
            return []
        if self.locations is None:
            self.locations = {x["id"]: x for x in self.get("/dcim/locations/")}
        path, seen = [], set()
        cur = self.locations.get(loc["id"], loc)
        while cur and cur["id"] not in seen:
            seen.add(cur["id"])
            path.insert(0, cur["name"])
            parent = cur.get("parent")
            cur = self.locations.get(parent["id"]) if parent else None
        return path

    def place(self, name):
        devs = self.get("/dcim/devices/", name=name, limit=2)
        if not devs:
            return None
        d = devs[0]
        link = d.get("display_url") or None
        if link and self.link_url:  # the API address (e.g. a container-local one) is not what browsers use
            link = self.link_url + "/" + urllib.parse.urlsplit(link).path.lstrip("/")
        return {"site": (d.get("site") or {}).get("name"), "location": self.location_path(d.get("location")),
                "rack": (d.get("rack") or {}).get("name"), "source": "netbox",
                "url": link}


def update(hosts, netbox_cfg, datadir):
    """Write datadir/places.json for these hosts. Returns 0, or 1 if NetBox failed for any host."""
    path = os.path.join(datadir, FILE)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    nb, rc = None, 0
    if netbox_cfg:
        try:
            nb = NetBox(netbox_cfg)
        except (OSError, ValueError) as e:
            print("hwpage places: %s" % e, file=sys.stderr)
            rc = 1
    places = {}
    for h in hosts:  # always all hosts of hosts.yml, so removed hosts drop out
        p = None
        if nb:
            try:
                p = nb.place(h.get("netbox_name") or h["name"])
                if p is None:
                    print("hwpage places: %s: no such device in NetBox" % h["name"], file=sys.stderr)
            except (OSError, ValueError, KeyError, urllib.error.URLError) as e:
                print("hwpage places: %s: NetBox: %s – keeping the previous place" % (h["name"], e), file=sys.stderr)
                rc = 1
                p = old.get(h["name"])
        p = p or from_config(h)
        if p:
            places[h["name"]] = p
    os.makedirs(datadir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=datadir, prefix=".places", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(places, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)
    return rc


def load(datadir):
    try:
        with open(os.path.join(datadir, FILE), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}
