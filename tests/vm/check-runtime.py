#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the installed shell runtime offscreen, optionally alongside a system Quickshell."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


PROBE = '''import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Widgets

ShellRoot {
    property Item icon: IconImage { source: "" }
    property FileView probe: FileView {}
    Component.onCompleted: {
        console.log("LIMMA runtime imports ready")
        Qt.callLater(Qt.quit)
    }
}
'''


def check(system):
    private = Path('/usr/lib/limma/qs')
    paths = runpy.run_path('/usr/libexec/limma/limma_paths.py')
    if Path(paths['QS']) != private:
        raise ValueError('The installed shell selects a different runtime')
    if system and private.samefile(system):
        raise ValueError('The private and system runtimes share an executable')

    with tempfile.TemporaryDirectory(prefix='qs-', dir='/tmp') as work:
        root = Path(work)
        env = dict(os.environ, HOME=work, XDG_CONFIG_HOME=str(root / 'config'),
                   XDG_DATA_HOME=str(root / 'data'), XDG_CACHE_HOME=str(root / 'cache'),
                   XDG_RUNTIME_DIR=work, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
                   DBUS_SESSION_BUS_ADDRESS=f'unix:path={root}/bus')
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'WAYLAND_SOCKET', 'NIRI_SOCKET'):
            env.pop(key, None)

        def run(*args):
            result = subprocess.run(args, env=env, cwd=work, text=True, timeout=15,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode:
                raise ValueError(f'{args[0]} exited with {result.returncode}. {result.stdout[-1200:]}')
            return result.stdout.strip()

        versions = {'private': run(private, '--version')}
        if 'distributed by LIMMA' not in versions['private']:
            raise ValueError('Missing the packaged LIMMA build identity')
        if system:
            versions['system'] = run(system, '--version')
        config = root / 'shell.qml'
        config.write_text(PROBE)
        output = run(private, '-p', config, '--no-color')
        if 'LIMMA runtime imports ready' not in output:
            raise ValueError(f'Runtime imports did not complete. {output[-1200:]}')
        return versions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--system-qs', type=Path, help='also require a separate executable such as /usr/bin/qs')
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.system_qs)))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Runtime check failed. {error}\n')


if __name__ == '__main__':
    main()
