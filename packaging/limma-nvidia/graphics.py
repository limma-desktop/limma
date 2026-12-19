# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read graphics devices and their current driver from sysfs."""
from pathlib import Path
import re


def _number(path):
    try:
        return int(path.read_text().strip(), 16)
    except (OSError, ValueError):
        return None


def detect(sysfs_root=Path('/sys')):
    """Read cached PCI attributes only; never open config or invoke GPU probes."""
    root = Path(sysfs_root)
    cards = {}
    for card in sorted((root / 'class/drm').glob('card*')):
        if re.fullmatch(r'card[0-9]+', card.name):
            device = (card / 'device').resolve()
            cards.setdefault(device, []).append(card.name)
    paths = set((root / 'bus/pci/devices').glob('*'))
    paths = {path.resolve() for path in paths} | set(cards)
    devices = []
    for path in sorted(paths):
        vendor, device, pci_class = (_number(path / name) for name in ('vendor', 'device', 'class'))
        if pci_class is None or pci_class >> 16 != 3 or vendor is None:
            continue
        devices.append(dict(slot=path.name, vendor=vendor, device=device, **{'class': pci_class},
                            driver=(path / 'driver').resolve().name if (path / 'driver').is_symlink() else '',
                            cards=tuple(cards.get(path, ()))))
    return tuple(devices)


def family(device):
    """Use open modules for Turing and newer; keep other cards on nouveau."""
    return 'open' if device is not None and 0x1e00 <= device <= 0xffff else 'nouveau'
