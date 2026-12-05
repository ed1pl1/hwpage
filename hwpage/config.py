# SPDX-License-Identifier: GPL-3.0-or-later
"""hosts.yml: which servers to read and how to reach them.

Uses PyYAML when installed; otherwise a small built-in reader that understands
the subset hosts.yml needs (nested mappings, lists of scalars or mappings,
comments, quoted strings, numbers and booleans).
"""
import re

DEFAULTS = {"user": "root", "port": None, "identity": None, "jump": None, "command": "hwpage-collect",
            "push": False, "sudo": False, "python": "python3", "timeout": 300, "ssh_options": [],
            # where the server stands (used when NetBox is not configured or does not know the device)
            "site": None, "location": None, "rack": None, "netbox_name": None}
NETBOX_KEYS = {"url", "link_url", "token_file", "token", "ca", "verify", "timeout"}


class ConfigError(Exception):
    pass


def _scalar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    if re.match(r"^-?\d+$", s):
        return int(s)
    if s.startswith("[") and s.endswith("]"):
        return [_scalar(x) for x in s[1:-1].split(",") if x.strip()]
    return s


def _strip_comment(line):
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            q = None if ch == q else q
        elif ch in "'\"":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        out.append(ch)
    return "".join(out).rstrip()


def mini_yaml(text):
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[:len(raw) - len(raw.lstrip())]:
            raise ConfigError("line %d: tabs are not allowed for indentation" % n)
        s = _strip_comment(raw)
        if s.strip():
            lines.append((len(s) - len(s.lstrip()), s.strip(), n))
    pos = [0]

    def block(indent):
        if pos[0] >= len(lines):
            return None
        if lines[pos[0]][1].startswith("- ") or lines[pos[0]][1] == "-":
            return seq(lines[pos[0]][0])
        return mapping(lines[pos[0]][0])

    def mapping(indent, first=None):
        out = {}
        if first:
            k, v = first
            out[k] = v
        while pos[0] < len(lines):
            ind, s, n = lines[pos[0]]
            if ind < indent:
                break
            if ind > indent or s.startswith("-"):
                raise ConfigError("line %d: unexpected indentation" % n)
            k, sep, v = s.partition(":")
            if not sep:
                raise ConfigError("line %d: expected 'key: value'" % n)
            pos[0] += 1
            if v.strip():
                out[k.strip()] = _scalar(v)
            elif pos[0] < len(lines) and lines[pos[0]][0] > ind:
                out[k.strip()] = block(lines[pos[0]][0])
            elif pos[0] < len(lines) and lines[pos[0]][0] == ind and lines[pos[0]][1].startswith("- "):
                out[k.strip()] = seq(ind)  # list items at the same indent as the key
            else:
                out[k.strip()] = None
        return out

    def seq(indent):
        out = []
        while pos[0] < len(lines):
            ind, s, n = lines[pos[0]]
            if ind != indent or not s.startswith("-"):
                if ind > indent:
                    raise ConfigError("line %d: unexpected indentation" % n)
                break
            item = s[1:].strip()
            pos[0] += 1
            m = re.match(r"^([\w.-]+):(\s+(.*))?$", item)
            if m:  # "- key: value" starts a mapping; its other keys are indented under it
                k, v = m.group(1), m.group(3)
                child = ind + 2 + (len(s[1:]) - len(s[1:].lstrip()) - 1)
                if v:
                    first = (k, _scalar(v))
                elif pos[0] < len(lines) and lines[pos[0]][0] > child:
                    first = (k, block(lines[pos[0]][0]))
                else:
                    first = (k, None)
                out.append(mapping(child, first))
            elif item:
                out.append(_scalar(item))
            else:
                out.append(block(lines[pos[0]][0]) if pos[0] < len(lines) and lines[pos[0]][0] > ind else None)
        return out

    res = block(0) if lines else {}
    if pos[0] < len(lines):
        raise ConfigError("line %d: unexpected content" % lines[pos[0]][2])
    return res


def parse_yaml(text):
    try:
        import yaml
    except ImportError:
        return mini_yaml(text)
    return yaml.safe_load(text)


def load_hosts(path):
    return load_config(path)[0]


def load_config(path):
    """hosts.yml -> (hosts, netbox settings or None)."""
    with open(path) as f:
        doc = parse_yaml(f.read()) or {}
    if isinstance(doc, list):
        doc = {"hosts": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("hosts"), list):
        raise ConfigError("%s: expected a 'hosts:' list" % path)
    base = dict(DEFAULTS)
    unknown = set(doc.get("defaults") or {}) - set(DEFAULTS)
    if unknown:
        raise ConfigError("defaults: unknown keys: %s" % ", ".join(sorted(unknown)))
    base.update(doc.get("defaults") or {})
    hosts, names = [], set()
    for i, h in enumerate(doc["hosts"], 1):
        if isinstance(h, str):
            h = {"host": h}
        if not isinstance(h, dict) or not h.get("host"):
            raise ConfigError("hosts[%d]: needs 'host'" % i)
        unknown = set(h) - set(DEFAULTS) - {"host", "name"}
        if unknown:
            raise ConfigError("hosts[%d] (%s): unknown keys: %s" % (i, h["host"], ", ".join(sorted(unknown))))
        c = dict(base)
        c.update(h)
        c["host"] = str(c["host"])
        c["name"] = str(h.get("name") or c["host"].split(".")[0])
        if not re.match(r"^[\w.-]+$", c["name"]):
            raise ConfigError("hosts[%d]: name %r may contain only letters, digits, '.', '_' and '-'" % (i, c["name"]))
        if c["name"] in names:
            raise ConfigError("hosts[%d]: duplicate name %r (set 'name:')" % (i, c["name"]))
        names.add(c["name"])
        if isinstance(c["ssh_options"], str):
            c["ssh_options"] = [c["ssh_options"]]
        hosts.append(c)
    netbox = doc.get("netbox") if isinstance(doc, dict) else None
    if netbox is not None:
        if not isinstance(netbox, dict) or not netbox.get("url"):
            raise ConfigError("netbox: needs 'url'")
        unknown = set(netbox) - NETBOX_KEYS
        if unknown:
            raise ConfigError("netbox: unknown keys: %s" % ", ".join(sorted(unknown)))
    return hosts, netbox
