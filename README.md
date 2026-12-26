# hwpage

**What exactly is inside every server – on one static page, without installing agents.**
For small Proxmox / homelab clusters: RAM per slot and the speed it really runs at, disks with SMART, PCIe link widths,
sensors, USB, VMs – and what changed since last week.

**[Live demo](https://ed1pl1.github.io/hwpage/)** ([po polsku](https://ed1pl1.github.io/hwpage/pl/)) ·
[what it reads](DATA-SOURCES.md) · [releases](https://github.com/ed1pl1/hwpage/releases)

[![hwpage](docs/screenshot.png)](https://ed1pl1.github.io/hwpage/)

```sh
docker run -d -p 8080:80 -v ./config:/config:ro -v hwpage-data:/data ghcr.io/ed1pl1/hwpage   # config/hosts.yml + SSH key
```

One read-only Python script runs on each server (`lshw`, `lsblk`, `smartctl`, `lspci`, `/sys`), its JSON comes back
over SSH, and the page is rebuilt from it once a day. Nothing listens on the servers, nothing is uploaded anywhere.

## What it shows

- **a tree of places**: site › location (floor, room…) › rack › servers, from hosts.yml or read from NetBox; every
  level folds, and shows its server count and warnings
- **one line per server**, with model, CPU, RAM, disks, data age and warnings: SMART failed, reallocated/pending
  sectors, CRC errors, hot disks, worn-out SSDs, stale data
- **system**: vendor, model, serial number, motherboard, BIOS, OS, kernel, Proxmox VE version
- **CPU** with the vulnerabilities the kernel reports, and **RAM per slot**: vendor, part number, serial number, the speed
  it runs at vs. its rated speed, empty slots, ECC error counters
- **boot and security**: UEFI or legacy, Secure Boot, TPM version, time of the last boot
- **error counters since boot**: PCIe (AER), network cards (RX/TX/CRC), ECC memory – a growing count points at a bad
  slot, cable or module before it fails
- **disks**: model, serial number, firmware, interface and USB port, role (ZFS pool, LVM VG, Ceph OSD, mdraid, mount point),
  SMART status, power-on hours, temperature, wear, data written. Uses lsblk + smartctl, because lshw misses SATA disks on some controllers
- **network cards**: driver, firmware, negotiated and maximum speed, bridge, IP, USB port; bridges, bonds and VLANs
- **PCIe link width and speed**, now vs. maximum: a card in a slot too narrow for it is flagged
- **sensors**: temperatures (CPU, chipset, NVMe, GPU, board), fans, voltages and power from `/sys/class/hwmon` – what
  lm-sensors shows, without installing it – with the hardware's own limits; the CPU temperature is in the server line.
  It is the reading of the last fetch, labelled with its time; a reading from an older fetch is greyed out and raises no warnings
- **hardware change history**: what was added, removed or changed between two fetches – a disk (by serial number), a RAM
  module, a card, a BIOS or firmware version, a RAM clock – with dates; a recent change is marked in the server line
- **USB devices** with the names lsusb gives them (also for devices that do not report a name), class, USB version, speed
  and power – a USB 3 device running at USB 2 speed is flagged – and on Proxmox VE the **VMs and containers** of each node
- search (model, serial number, MAC, slot…), expand/collapse, light/dark theme, English or Polish

Why not something else: Scrutiny shows SMART only; NetBox is an inventory without hardware details (hwpage can read
the places from it, and its reports can feed it);
hw-probe uploads your data to a public database; hardinfo2 is a desktop application.

## Quick start

1. **On each server** install the tools (Debian / Proxmox VE: `apt install lshw smartmontools pciutils`) and
   allow an SSH key to log in. Installing the collector is optional:

   ```sh
   install -m 755 hwpage/collector.py /usr/local/sbin/hwpage-collect
   ```

2. **On the machine that builds the page**, list the servers in `hosts.yml` (see [examples/hosts.yml](examples/hosts.yml)):

   ```yaml
   defaults:
     user: root
     push: true        # send the collector over SSH: nothing to install on the servers
   hosts:
     - pve1.example.lan
     - pve2.example.lan
   ```

3. Fetch and build:

   ```sh
   python3 -m hwpage run            # = hwpage fetch && hwpage build  ->  www/index.html
   python3 -m hwpage run --lang pl --title "Serwery"
   ```

   Serve `www/` with any web server, and refresh it from cron or a systemd timer.

Python 3.9+ and the standard library only (PyYAML is used for `hosts.yml` when installed).
`pip install .` adds the `hwpage` and `hwpage-collect` commands.

### Docker

The image fetches on start and then once a day (at a fixed hour with `HWPAGE_AT`), and serves the page with nginx:

```sh
mkdir config && cp examples/hosts.yml config/ && cp ~/.ssh/hwpage config/id_ed25519
docker run -d --name hwpage -p 8080:80 -v ./config:/config:ro -v hwpage-data:/data ghcr.io/ed1pl1/hwpage
```

See [examples/docker-compose.yml](examples/docker-compose.yml): `HWPAGE_LANG`, `HWPAGE_TITLE`, `HWPAGE_AT` (local time of the
daily refresh, e.g. `03:00`, or `03:00,15:00`), `HWPAGE_INTERVAL` (seconds between refreshes, when `HWPAGE_AT` is not set),
`HWPAGE_STALE_DAYS`, `TZ` (e.g. `Europe/Warsaw`, for the dates on the page). Without `config/known_hosts` the container trusts each server's host key on first connect
and remembers it in `/data/known_hosts`.

**The page lists serial numbers, MAC and IP addresses.** Keep it on your LAN or put a login in front of it:
[examples/oauth2-proxy](examples/oauth2-proxy/docker-compose.yml) shows hwpage behind oauth2-proxy with Keycloak (any OpenID Connect provider works).

## Restricting the SSH key

The collector only reads, but it needs root for serial numbers, SMART and PCIe link details. Limit the key to running it,
from the address of the machine that builds the page. On each server, in `/root/.ssh/authorized_keys`:

```
command="/usr/local/sbin/hwpage-collect",restrict,from="192.0.2.10" ssh-ed25519 AAAA... hwpage
```

With a forced command, `push` cannot be used: install the collector (step 1) and keep the default `command: hwpage-collect`.
With a non-root user, add `user ALL=(root) NOPASSWD: /usr/local/sbin/hwpage-collect` to sudoers and set `sudo: true`
(the forced command then becomes `sudo -n /usr/local/sbin/hwpage-collect`).

## hosts.yml

| Key | Default | |
|---|---|---|
| `host` | | address or name, required |
| `name` | first part of `host` | file name `data/<name>.json` (and `data/history/<name>.json`), page anchor |
| `user` | `root` | SSH user |
| `port`, `identity`, `jump` | | `ssh -p`, `-i`, `-J` |
| `command` | `hwpage-collect` | remote command when the collector is installed |
| `push` | `false` | send the collector over SSH stdin to `python3 -` instead |
| `sudo` | `false` | run as `sudo -n …` |
| `python` | `python3` | interpreter for `push` |
| `timeout` | `300` | seconds per host |
| `ssh_options` | `[]` | extra `ssh -o` options |
| `site` | | where the server stands: place, e.g. a town or a building |
| `location` | | room inside the site; `/` nests, e.g. `Floor 1/Server room` |
| `rack` | | rack, optional |
| `netbox_name` | `name` | device name in NetBox, when it differs |

Every key can be set under `defaults:` or per host. A host that fails keeps its previous data; the page shows its age
and warns after `--stale-days` (default 8).

### Places and NetBox

The page groups servers by site and location. These come from hosts.yml, or – when you keep your inventory in
[NetBox](https://netbox.dev) – from NetBox, which then is the source of truth: hwpage reads the device with the host's
name, its site, location with all parent locations, and rack. Hosts that NetBox does not know fall back to hosts.yml.
hwpage only reads from NetBox; a read-only API token is enough.

```yaml
netbox:
  url: https://netbox.example.lan
  token_file: /config/netbox-token   # or the HWPAGE_NETBOX_TOKEN environment variable
  # link_url: https://netbox.example.lan   # address for the "NetBox" links on the page, when it differs from url
  # ca: /config/ca.crt               # private CA
  # verify: false                    # skip TLS verification
```

`hwpage fetch` and `hwpage run` save the places to `data/places.json`; `hwpage places` refreshes only them. If NetBox
cannot be reached, each host keeps its previous place.

## Hardware change history

After every fetch, `hwpage fetch` and `hwpage run` compare each new report with the previous one and save the
differences to `data/history/<name>.json`. Recorded: system and board (model, serial number), BIOS version and date,
CPU (model, microcode), RAM modules per slot (size, part number, serial number, clock), disks by serial number (size,
firmware), network cards by MAC (firmware), PCI and USB devices by vendor:device ID. Not recorded: software versions,
sensors, SMART counters, link state, VMs.

The first report of a server is the starting point. A part of a report that is missing (say lshw was not installed
for a while) is not compared, so it does not show up as removed. Each change says between which two reports it
happened; with a daily fetch, that is the day.

```sh
python3 -m hwpage history                 # all recorded changes, oldest first
python3 -m hwpage history pve1 --days 30  # one server, last 30 days
```

The page shows them in each server's "Hardware changes" section, and marks a change from the last 30 days in the
server line. Keep `data/` (in Docker: the `/data` volume) – it holds the history.

## Collector output

Which tools and files each part of the page comes from, which packages they need and what is not used:
**[DATA-SOURCES.md](DATA-SOURCES.md)**.

`hwpage-collect` (or `python3 -m hwpage collect`) prints one JSON object, `schema: 1`:

| Key | Source | Content |
|---|---|---|
| `host`, `collected_at`, `os` | `os-release`, `uname`, `pveversion` | system, kernel, Proxmox VE version |
| `lshw` | `lshw -json` | the whole tree: board, BIOS, CPU, RAM per slot, cards |
| `lsblk` | `lsblk -J -b` | block device tree |
| `disks` | lsblk, `pvs`, `ceph-volume`, `/sys` | per physical disk: `usb_port`, `roles` |
| `smart` | `smartctl --scan-open`, `smartctl -j -x` | SMART of every disk, without the large logs |
| `pci` | `lspci -vv -nn` | devices, driver, PCIe link now/max, `downgraded` |
| `nics` | `/sys/class/net`, `ip -j addr` | interfaces: kind, state, speed, MAC, bridge, driver, USB port, IPv4 |
| `usb` | `/sys/bus/usb/devices`, `/run/udev/data` | USB devices except hubs: own and hardware-database names (as lsusb shows them), class, USB version, speed, max. power, driver |
| `firmware` | `/sys/firmware/efi`, `/sys/class/tpm` | `uefi`, `secure_boot`, `tpm` version |
| `cpu_vulnerabilities` | `/sys/devices/system/cpu/vulnerabilities` | kernel status per vulnerability |
| `dimms` | `dmidecode -t 17` | per module: locator, rated and configured speed (MT/s), part number |
| `edac` | `/sys/devices/system/edac` | ECC memory controllers: corrected / uncorrected errors, per DIMM |
| `boot_time` | `/proc/stat` | last boot; error counters (`pci[].aer`, `nics[].errors`, `edac`) count from here |
| `sensors` | `/sys/class/hwmon` | per chip: temperatures, fans, voltages, power with min/max/crit and alarms (limits the BIOS left unset are dropped) |
| `guests` | `pvesh` | Proxmox VE only: VMs and containers, resources, onboot, description, network interfaces (`nets`: MAC, bridge, VLAN) and IPs (with prefix and MAC) |
| `missing` | | tools that were not found (their sections stay empty) |

Options: `--no-guests`, `--no-guest-ips` (skip asking QEMU guest agents), `--pretty`. About 5 s per server.

## Demo

Live: **https://ed1pl1.github.io/hwpage/** (Polish: [/pl/](https://ed1pl1.github.io/hwpage/pl/)), rebuilt by
[tools/build-demo.py](tools/build-demo.py), which moves the demo's dates to the day of the build.

[examples/demo](examples/demo) holds reports of three real machines with every serial number, UUID, WWN, MAC and IP address
and every host name replaced (by [tools/make-demo.py](tools/make-demo.py), which refuses to write if any original identifier is left):

```sh
python3 -m hwpage build -d examples/demo -o /tmp/hwpage-demo --stale-days 100000
```

## Development

```sh
python3 -m unittest discover -s tests     # no root, SSH or hardware needed
python3 -m hwpage build -d examples/demo -o /tmp/www --stale-days 100000
```

A tag `vX.Y.Z` (matching `hwpage.__version__`) publishes the Docker image to `ghcr.io/ed1pl1/hwpage` and creates a GitHub release.

## License

GPL-3.0-or-later. Hardware icons from [hardinfo2](https://github.com/hardinfo2/hardinfo2) (GPL-2.0-or-later), see [hwpage/icons/README.md](hwpage/icons/README.md).
