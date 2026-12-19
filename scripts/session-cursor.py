#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Restore the previous toolkit cursor when the compositor stops."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from gi.repository import Gio, GLib


KEY = 'cursor-theme'
THEMES = {'LIMMA-Dark', 'LIMMA-White'}


def toolkit():
    source = Gio.SettingsSchemaSource.get_default()
    if source is None:
        raise ValueError('Toolkit settings are unavailable')
    fixed, _ = source.list_schemas(True)
    interfaces = []
    for name in fixed:
        schema = source.lookup(name, True)
        if all(schema.has_key(key) for key in (KEY, 'cursor-size', 'gtk-theme')):
            interfaces.append(schema)
    if len(interfaces) != 1:
        raise ValueError('Cannot identify a unique toolkit cursor schema')
    return Gio.Settings.new_full(interfaces[0], None, None)


def user_value(settings):
    value = settings.get_user_value(KEY)
    return None if value is None else value.unpack()


def save(path):
    settings = toolkit()
    value = user_value(settings)
    # A retry must not replace the original preference with the session theme.
    if value in THEMES and path.is_file():
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        temporary = Path(work) / path.name
        temporary.write_text(json.dumps([settings.props.schema_id, value]))
        temporary.chmod(0o600)
        temporary.replace(path)


def restore(path):
    if not path.is_file():
        return
    name, before = json.loads(path.read_text())
    settings = toolkit()
    if name != settings.props.schema_id or (before is not None and not isinstance(before, str)):
        raise ValueError('Invalid saved cursor preference')
    # A later choice made outside the desktop takes precedence.
    current = user_value(settings)
    if current in THEMES and current != before:
        if before is None:
            settings.reset(KEY)
        else:
            settings.set_string(KEY, before)
        Gio.Settings.sync()
        if user_value(settings) != before:
            raise ValueError('Could not restore the cursor preference')
    path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['save', 'restore'])
    args = parser.parse_args()
    try:
        runtime = Path(os.environ['XDG_RUNTIME_DIR'])
        if not runtime.is_absolute():
            raise ValueError('Invalid runtime directory')
        path = runtime / 'limma-session-cursor.json'
        (save if args.action == 'save' else restore)(path)
    except (OSError, ValueError, TypeError, KeyError, GLib.Error) as error:
        parser.exit(1, f'Cursor preference unavailable. {error}\n')


if __name__ == '__main__':
    main()
