# SPDX-License-Identifier: GPL-3.0-or-later
"""Page languages. English is the source text; other languages map it to a translation.

To add a language: copy PL, translate the values, add it to LANGS.
"""

# texts used in template.html, as {{KEY}}
UI = {
    "SEARCH": "Search: model, serial number, MAC, slot…",
    "EXPAND": "Expand all",
    "COLLAPSE": "Collapse all",
    "THEME": "Theme",
    "GENERATED": "generated",
    "FOOTER": "Data: lshw, lsblk, smartctl, lspci (hwpage-collect on each server, fetched over SSH)",
    "ICONS": "hardware icons: hardinfo2 (GPL-2.0-or-later)",
}

PL = {
    # template
    "Search: model, serial number, MAC, slot…": "Szukaj: model, nr seryjny, MAC, slot…",
    "Expand all": "Rozwiń wszystko",
    "Collapse all": "Zwiń wszystko",
    "Theme": "Motyw",
    "generated": "wygenerowano",
    "Data: lshw, lsblk, smartctl, lspci (hwpage-collect on each server, fetched over SSH)":
        "Dane: lshw, lsblk, smartctl, lspci (hwpage-collect na każdym serwerze, pobierane przez SSH)",
    "hardware icons: hardinfo2 (GPL-2.0-or-later)": "ikony sprzętu: hardinfo2 (GPL-2.0-or-later)",
    "Server hardware": "Sprzęt serwerów",
    # sections
    "System, board, BIOS": "System, płyta, BIOS",
    "Processor": "Procesor",
    "Memory": "Pamięć RAM",
    "Disks": "Dyski",
    "Network": "Sieć",
    "Virtual machines and containers": "Maszyny wirtualne i kontenery",
    "All PCI devices": "Wszystkie urządzenia PCI",
    "Bridges, bonds, VLANs and tunnels": "Mostki, bondy, VLAN-y i tunele",
    # system
    "Vendor": "Producent",
    "Model": "Model",
    "Serial number": "Nr seryjny",
    "Chassis": "Obudowa",
    "Motherboard": "Płyta główna",
    "Board serial": "Nr seryjny płyty",
    "BIOS date": "Data BIOS",
    "Operating system": "System",
    "Kernel": "Jądro",
    "Collector": "Kolektor",
    # table heads
    "Cores / threads": "Rdzenie / wątki",
    "Max clock": "Maks. zegar",
    "Socket": "Gniazdo",
    "Microcode": "Mikrokod",
    "Slot": "Slot",
    "Size": "Rozmiar",
    "Type": "Typ",
    "Part number": "Nr części",
    "Clock": "Zegar",
    "Disk": "Dysk",
    "Interface": "Interfejs",
    "Role": "Rola",
    "Power-on hours": "Godz. pracy",
    "Temp.": "Temp.",
    "Wear": "Zużycie",
    "Written": "Zapisane",
    "Card": "Karta",
    "Link": "Link",
    "Speed": "Prędkość",
    "Max.": "Maks.",
    "Driver": "Sterownik",
    "Bridge": "Mostek",
    "Location": "Gdzie",
    "Place": "Lokalizacja",
    "Sensors": "Czujniki",
    "Chip": "Układ",
    "Sensor": "Czujnik",
    "Value": "Wartość",
    "High": "Wysoka",
    "Critical": "Krytyczna",
    "Cores ({n})": "Rdzenie ({n})",
    "rpm": "obr./min",
    "fan {n}": "wentylator {n}",
    "limit": "próg",
    "Chipset": "Chipset",
    "Network card": "Karta sieciowa",
    "rack {rack}": "szafa {rack}",
    "No location": "Bez lokalizacji",
    "State": "Stan",
    "Members": "Członkowie",
    "Class": "Klasa",
    "Device": "Urządzenie",
    "Link now": "Łącze teraz",
    "Link max.": "Łącze maks.",
    "Subsystem": "Podsystem",
    "Port": "Port",
    "Name": "Nazwa",
    # values
    "no data": "brak danych",
    "empty": "pusty",
    "port": "port",
    "n/a": "brak",
    "wear": "zużycie",
    "reallocated": "realokowane",
    "pending": "oczekujące",
    "uncorrectable": "nieodczytywalne",
    "CRC errors": "błędy CRC",
    "media errors": "błędy nośnika",
    "below max.": "poniżej maks.",
    "USB network adapter": "karta sieciowa USB",
    "bridge": "mostek",
    "bond": "bond",
    "vlan": "VLAN",
    "virtual": "wirtualny",
    "old reading: the values are not current": "stary odczyt: wartości nie są aktualne",
    "reading {when}": "odczyt {when}",
    "at {time}": "o {time}",
    # firmware, CPU vulnerabilities, error counters
    "Boot": "Rozruch",
    "Booted": "Uruchomiony",
    "legacy BIOS": "BIOS (legacy)",
    "on": "włączony",
    "off": "wyłączony",
    "none": "brak",
    "Rated": "Znamionowo",
    "below rated": "poniżej znamionowej",
    "Errors": "Błędy",
    "correctable": "korygowalne",
    "nonfatal": "niekrytyczne",
    "fatal": "krytyczne",
    "errors since boot: {e}": "błędy od uruchomienia: {e}",
    "network errors since boot: {e}": "błędy sieci od uruchomienia: {e}",
    "ECC errors since boot: corrected {ce}, uncorrected {ue}": "błędy ECC od uruchomienia: skorygowane {ce}, nieskorygowane {ue}",
    "Vulnerability": "Podatność",
    "vulnerable": "podatny",
    "mitigated": "załatane",
    "vulnerable: {n}": "podatności: {n}",
    "CPU vulnerabilities: {bad} of {n} not mitigated": "Podatności CPU: niezałatane {bad} z {n}",
    "{n} more: not affected": "pozostałe {n}: nie dotyczy",
    # USB classes
    "Power": "Pobór",
    "mass storage": "pamięć masowa",
    "wireless": "bezprzewodowe",
    "communications": "komunikacja",
    "printer": "drukarka",
    "image": "obraz",
    "video": "wideo",
    "smart card": "karta chipowa",
    "vendor specific": "własna producenta",
    "application": "aplikacja",
    "diagnostic": "diagnostyka",
    "misc": "różne",
    # hardware changes
    "Hardware changes": "Zmiany sprzętu",
    "Date": "Data",
    "Component": "Podzespół",
    "Change": "Zmiana",
    "added": "dodano",
    "removed": "usunięto",
    "changed": "zmieniono",
    "previous data {when}": "poprzednie dane {when}",
    "Version": "Wersja",
    "watched since {date}": "śledzone od {date}",
    "none since {date}": "brak od {date}",
    "no hardware changes since {date}": "brak zmian sprzętu od {date}",
    "hardware changed {date}": "zmiana sprzętu {date}",
    # with values
    "{size} · {used} of {slots} slots used": "{size} · zajęte {used} z {slots} slotów",
    "{n} pcs": "{n} szt.",
    # plural forms: (1, 2-4, 5+)
    "{n} interfaces": ("{n} interfejs", "{n} interfejsy", "{n} interfejsów"),
    "{n} devices": ("{n} urządzenie", "{n} urządzenia", "{n} urządzeń"),
    "{n} servers": ("{n} serwer", "{n} serwery", "{n} serwerów"),
    "{n} sensors": ("{n} czujnik", "{n} czujniki", "{n} czujników"),
    "{n} changes": ("{n} zmiana", "{n} zmiany", "{n} zmian"),
    "warnings: {n}": "uwagi: {n}",
    "disks: {n}": "dysków: {n}",
    "data from {when}": "dane z {when}",
    "data is {n} days old": ("dane sprzed {n} dnia", "dane sprzed {n} dni", "dane sprzed {n} dni"),
    "missing tools on the server: {tools}": "brak narzędzi na serwerze: {tools}",
}

# English plural forms: (1, other)
EN = {
    "{n} interfaces": ("{n} interface", "{n} interfaces"),
    "{n} devices": ("{n} device", "{n} devices"),
    "{n} servers": ("{n} server", "{n} servers"),
    "{n} sensors": ("{n} sensor", "{n} sensors"),
    "{n} changes": ("{n} change", "{n} changes"),
    "data is {n} days old": ("data is {n} day old", "data is {n} days old"),
}

LANGS = {"en": EN, "pl": PL}


def plural_pl(n):
    if n == 1:
        return 0
    return 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2


PLURAL = {"pl": plural_pl, "en": lambda n: 0 if n == 1 else 1}


class translator:
    def __init__(self, lang):
        if lang not in LANGS:
            raise ValueError("unknown language %r (available: %s)" % (lang, ", ".join(sorted(LANGS))))
        self.lang = lang
        self.table = LANGS[lang]

    def __call__(self, text, **kw):
        if text is None:
            return ""
        s = self.table.get(text, text)
        if isinstance(s, tuple):  # plural forms, chosen by n
            s = s[PLURAL[self.lang](int(kw.get("n", 0)))]
        return s.format(**kw) if kw else s

    def ui(self):
        return {k: self(v) for k, v in UI.items()}
