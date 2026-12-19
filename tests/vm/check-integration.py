#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the launchers and desktop portal in a fresh login on the test machine."""
import argparse
import json
import os

from gi.repository import Gio, GLib


def owner(bus, portal):
    name = f'org.freedesktop.impl.portal.desktop.{portal}'
    reply = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                          'NameHasOwner', GLib.Variant('(s)', (name,)), None,
                          Gio.DBusCallFlags.NO_AUTO_START, 5000, None)
    return reply.unpack()[0]


def check(other_portal, removed):
    desktop = os.environ.get('XDG_CURRENT_DESKTOP')
    inside = not other_portal
    if not desktop or ('limma' in desktop.split(':')) != inside:
        raise ValueError('Run this check inside the selected desktop session')
    visible = {entry.get_id() for entry in Gio.AppInfo.get_all() if entry.should_show()}
    for name in ('welcome', 'report', 'notes', 'store'):
        expected = not removed and (inside or name in ('notes', 'store'))
        if (f'limma-{name}.desktop' in visible) != expected:
            raise ValueError(f'Unexpected visibility for limma-{name}.desktop')

    # Ask the public interface first. Do not start a backend just to check it.
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    reply = bus.call_sync('org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop',
                          'org.freedesktop.portal.Settings', 'Read',
                          GLib.Variant('(ss)', ('org.freedesktop.appearance', 'color-scheme')),
                          None, Gio.DBusCallFlags.NONE, 10000, None)
    scheme = reply.unpack()[0]
    if scheme not in (0, 1, 2):
        raise ValueError('Unexpected color scheme from the desktop portal')
    if owner(bus, 'limma') != inside:
        raise ValueError('The LIMMA portal is active in the wrong session or missing here')
    if other_portal and not owner(bus, other_portal):
        raise ValueError(f'The expected portal is inactive: {other_portal}')
    return dict(desktop=desktop, portal=other_portal or 'limma', color_scheme=scheme, launchers='ok')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--other-portal', help='test a different desktop with this expected portal backend')
    parser.add_argument('--removed', action='store_true', help='expect no LIMMA launchers after removal')
    args = parser.parse_args()
    if args.removed and not args.other_portal:
        parser.error('--removed requires --other-portal')
    try:
        print(json.dumps(check(args.other_portal, args.removed)))
    except (ValueError, GLib.Error) as error:
        parser.exit(1, f'Integration check failed. {error}\n')


if __name__ == '__main__':
    main()
