#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve the installed file manager and prepare session-only associations."""
import configparser
import os
from pathlib import Path
import re
import shlex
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


def main():
    runtime = os.environ.get('XDG_RUNTIME_DIR', '')
    if not Path(runtime).is_absolute() or ':' in runtime:
        return
    layer = Path(runtime) / 'limma-applications'
    if layer.is_symlink():
        return
    if sys.argv[1:] == ['--clear']:
        if layer.is_dir():
            (layer / 'mimeapps.list').unlink(missing_ok=True)
            layer.rmdir()
        return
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
