# Where the data comes from

Everything on the page is read by the collector (`hwpage/collector.py`, installed as `hwpage-collect`) on each
server. It only reads: no settings are changed, nothing is installed, nothing stays running.

## Tools and files

| What | Tool or file | Package (Debian / Proxmox VE) | Root needed |
|---|---|---|---|
| System, board, BIOS, CPU, RAM per slot, cards | `lshw -json` | **lshw** (install) | for serial numbers |
| RAM: speed it runs at and speed the module is rated for | `dmidecode -t 17` | dmidecode (in Proxmox VE) | yes |
| RAM: ECC error counters (only with ECC memory) | `/sys/devices/system/edac/mc` | – | no |
| CPU vulnerabilities and their mitigations | `/sys/devices/system/cpu/vulnerabilities` | – | no |
| Boot mode (UEFI / legacy), Secure Boot | `/sys/firmware/efi`, EFI variable `SecureBoot` | – | yes |
| TPM and its version | `/sys/class/tpm` | – | no |
| Time of the last boot (error counters start there) | `/proc/stat` | – | no |
| Disks, partitions, file systems | `lsblk -J -b` | util-linux | no |
| SMART: health, hours, temperature, wear, firmware | `smartctl --scan-open`, `smartctl -j -x` | **smartmontools** (install) | yes |
| PCI devices, PCIe link width and speed now / max | `lspci -vv -nn` | **pciutils** (install) | for link details |
| PCIe errors (AER): correctable, non-fatal, fatal | `/sys/bus/pci/devices/*/aer_dev_*` | – | no |
| Disk roles: LVM | `pvs` | lvm2 | yes |
| Disk roles: Ceph OSD (only if Ceph is there) | `ceph-volume lvm list` | ceph-volume | yes |
| Disk roles: ZFS, mdraid, mount points | `lsblk` (above) | util-linux | no |
| USB port a disk or network card is plugged into | `/sys/block`, `/sys/class/net` | – | no |
| IP addresses | `ip -j addr` | iproute2 | no |
| Network cards: MAC, link, speed, driver, bridges, bonds, VLANs | `/sys/class/net` | – | no |
| Network card errors: RX, TX, CRC | `/sys/class/net/*/statistics` | – | no |
| USB devices: name, class, USB version, speed, power, driver | `/sys/bus/usb/devices` | – | no |
| USB names from the hardware database (as `lsusb` shows them) | `/run/udev/data` | udev | no |
| Sensors: temperatures, fans, voltages, power, limits | `/sys/class/hwmon` | – (kernel drivers, e.g. `nct6775` for many boards) | no |
| Operating system, kernel | `/etc/os-release`, `uname` | – | no |
| Proxmox VE version | `pveversion` | Proxmox VE | no |
| VMs and containers, their network cards and IPs | `pvesh` (VM IPs through the QEMU guest agent) | Proxmox VE | yes |

Only **lshw**, **smartmontools** and **pciutils** usually need installing:

```sh
apt install lshw smartmontools pciutils
```

A tool that is missing is listed in the report (`missing`) and on the page; its part of the page stays empty.

## Not used, and why

| Tool | Why not |
|---|---|
| `lsusb` | reads the same `/sys` files; its names come from the udev database, which the collector reads directly |
| `sensors` (lm-sensors) | reads the same `/sys/class/hwmon`; only the kernel driver for the board's chip is needed |
| `mokutil` | Secure Boot is read from the EFI variable directly |
| `edac-util`, `rasdaemon`, `mcelog` | ECC counters are read from `/sys` directly; kernel logs are left to monitoring |
| `ethtool` | driver and firmware come from lshw, error counters from `/sys`; SFP module data not read yet |
| `nvme-cli` | smartctl covers NVMe health |
| `ipmitool`, `nvidia-smi` | not part of the collector yet |

## Made by hwpage itself, not read from servers

| What | Where | Source |
|---|---|---|
| Site, location, rack | `data/places.json` | NetBox (read-only API) or `hosts.yml` |
| Hardware change history | `data/history/<name>.json` | comparison of each new report with the previous one |

Readings (sensors, SMART, link state) are from the moment of the last fetch, not live: the page shows when they
were taken. For live values and graphs use a monitoring system.
