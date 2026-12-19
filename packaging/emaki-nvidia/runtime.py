#!/usr/bin/python3 -I
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Select graphics environment defaults for a single desktop session."""
import argparse
from pathlib import Path
import sys

# Isolated Python deliberately omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from graphics import detect, family

def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ''


def environment(sysfs_root=Path('/sys')):
    devices = detect(sysfs_root)
    nvidia = [gpu for gpu in devices if gpu['vendor'] == 0x10de
              and gpu['driver'] == 'nvidia' and family(gpu['device']) == 'open']
    if not nvidia:
        return {}
    result = {'NVD_BACKEND': 'direct'}
    active = set()
    for gpu in devices:
        for card in gpu['cards']:
            for connector in (sysfs_root / 'class/drm').glob(card + '-*'):
                if read(connector / 'status') == 'connected' and read(connector / 'enabled') == 'enabled':
                    active.add((gpu['vendor'], gpu['driver']))
    # Unknown, disconnected and mixed-vendor displays keep Mesa's automatic
    # selection. Do not infer scanout from PCI order, boot_vga or card0.
    if active == {(0x10de, 'nvidia')}:
        result['__GLX_VENDOR_LIBRARY_NAME'] = 'nvidia'
        result['LIBVA_DRIVER_NAME'] = 'nvidia'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('environment',))
    parser.add_argument('--sysfs-root', type=Path, default=Path('/sys'))
    args = parser.parse_args()
    for name, value in environment(args.sysfs_root).items():
        print(f'{name}={value}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
