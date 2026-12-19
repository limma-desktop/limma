#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve the installed file manager and prepare session-only associations."""
import configparser
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

TYPES = frozenset('''
    inode/directory application/zip application/x-tar application/x-7z-compressed
    application/vnd.rar application/x-rar application/x-rar-compressed
    application/x-compressed-tar application/x-bzip2-compressed-tar
    application/x-bzip-compressed-tar application/x-xz-compressed-tar
    application/x-zstd-compressed-tar application/gzip application/x-bzip2
    application/x-xz application/zstd
'''.split())
BUS_NAME = 'org.freedesktop.FileManager1'
SERVICE = BUS_NAME + '.service'


def file_manager():
    home = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local/share')
    system = os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
    seen = set()
    for base in (home, *system.split(':')):
        if not Path(base).is_absolute():
            continue
        for path in sorted((Path(base) / 'applications').glob('*.desktop')):
            if 'luciole' not in path.name.lower():
                continue
            if path.name in seen or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*\.desktop', path.name):
                continue
            seen.add(path.name)
            try:
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read(path, encoding='utf-8')
                entry = parser['Desktop Entry']
                if entry.get('Type') != 'Application' or entry.getboolean('Hidden', False):
                    continue
                command = shlex.split(entry.get('Exec', ''))
                types = TYPES.intersection(entry.get('MimeType', '').split(';'))
                if (command and Path(command[0]).name == 'luciole' and 'inode/directory' in types
                        and not entry.getboolean('NoDisplay', False)):
                    return path, sorted(types)
            except (OSError, ValueError, KeyError, configparser.Error):
                continue
    return None


def providers(base, pattern='*FileManager1.service'):
    if not base.is_absolute():
        return
    for path in (base / 'dbus-1/services').glob(pattern):
        try:
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(path, encoding='utf-8')
            entry = parser['D-BUS Service']
            command = shlex.split(entry['Exec'])
            if entry['Name'] == BUS_NAME and command and (binary := shutil.which(command[0])):
                yield Path(binary).resolve(), path
        except (OSError, ValueError, KeyError, configparser.Error):
            continue


def reload_bus():
    # The bus does not monitor its runtime service directory.
    try:
        subprocess.run(['dbus-send', '--session', '--print-reply', '--dest=org.freedesktop.DBus',
                        '/org/freedesktop/DBus', 'org.freedesktop.DBus.ReloadConfig'],
                       stdout=subprocess.DEVNULL, check=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def activation(layer, *, clear=False, preserve=False):
    runtime = layer.parent
    info = runtime.stat()
    directory = runtime / 'dbus-1/services'
    if (runtime.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077
            or directory.parent.is_symlink() or directory.is_symlink()):
        return
    link = directory / SERVICE
    anchor = layer / SERVICE
    if clear:
        # A replacement installed during the session belongs to the user.
        owned = link.is_symlink() and link.readlink() == anchor
        if owned:
            link.unlink()
        if anchor.is_symlink():
            anchor.unlink()
        if owned and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
            reload_bus()
        return
    desktop = os.environ.get('XDG_CURRENT_DESKTOP')
    if not desktop or not os.environ.get('DBUS_SESSION_BUS_ADDRESS') or link.exists() or link.is_symlink():
        return
    if preserve:
        if 'limma' in desktop.split(':'):
            return
    elif desktop != 'limma' or not (layer / 'mimeapps.list').is_file():
        return

    # Multiple packages can register the same name. Directory enumeration
    # order must not decide which application receives ShowItems.
    system = os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
    choices = {}
    for base in system.split(':'):
        for binary, path in providers(Path(base)):
            choices.setdefault(binary, path)
    home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    if len(choices) < 2 or not any(p.name == 'luciole' for p in choices) or any(providers(home, '*.service')):
        return
    from gi.repository import Gio
    app = Gio.AppInfo.get_default_for_type('inode/directory', False)
    command = app and app.get_executable()
    binary = command and shutil.which(command)
    if not binary or not (source := choices.get(Path(binary).resolve())):
        return

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    layer.mkdir(mode=0o700, exist_ok=True)
    anchor.symlink_to(source)
    try:
        link.symlink_to(anchor)
    except OSError:
        anchor.unlink()
        return
    if not reload_bus():
        if link.is_symlink() and link.readlink() == anchor:
            link.unlink()
        anchor.unlink()


def main():
    runtime = os.environ.get('XDG_RUNTIME_DIR', '')
    if not Path(runtime).is_absolute() or ':' in runtime:
        return
    # Other desktops must keep their chosen handler without inheriting our
    # associations. Separate ownership also keeps their logout paths independent.
    action = sys.argv[1] if len(sys.argv) == 2 else None
    preserve = action in ('--preserve', '--release')
    layer = Path(runtime) / ('limma-folder-handler' if preserve else 'limma-applications')
    if layer.is_symlink():
        return
    if action in ('--clear', '--release'):
        if layer.is_dir():
            activation(layer, clear=True)
            if not preserve:
                (layer / 'mimeapps.list').unlink(missing_ok=True)
            layer.rmdir()
        return
    if action in ('--bind', '--preserve'):
        activation(layer, preserve=preserve)
        return
    if sys.argv[1:]:
        sys.exit('Unknown session application action')
    resolved = file_manager()
    if not resolved:
        return
    path, types = resolved
    # Let user settings take priority. Never write the account's own mimeapps.list.
    with tempfile.TemporaryDirectory(dir=runtime) as temp:
        env = dict(os.environ, HOME=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   XDG_CURRENT_DESKTOP='limma')
        subprocess.run(['xdg-mime', 'default', path.name, *types], env=env,
                       stdout=subprocess.DEVNULL, timeout=5, check=True)
        layer.mkdir(mode=0o700, exist_ok=True)
        (Path(temp) / 'mimeapps.list').replace(layer / 'mimeapps.list')
        print(path.stem)


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.SubprocessError) as error:
        print(f'Could not prepare session defaults: {error}', file=sys.stderr)
        sys.exit(1)
