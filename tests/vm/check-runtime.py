#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the installed shell runtime offscreen, optionally alongside a system Quickshell."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import time


PROBE = '''import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Widgets

ShellRoot {
    property Item icon: IconImage { source: "" }
    property FileView probe: FileView {}
    Timer {
        interval: 100
        running: true
        repeat: true
        onTriggered: {
            if (DesktopEntries.applications.values.some(entry => entry.id === "runtime-fixture")) {
                console.log("LIMMA runtime imports ready")
                Qt.quit()
            }
        }
    }
}
'''


IPC_PROBE = '''import Quickshell
import Quickshell.Io

ShellRoot {
    IpcHandler {
        target: "runtime"
        function identify(): string { return "%s" }
    }
}
'''


def check_coexistence(root, env, private, system, run):
    """Two configurations share a runtime directory and the same IPC target."""
    panel = root / 'desktop panel'
    commands = {'system': [system], 'private': [private, '-p', panel]}
    env['LIMMA_SHELL_DIR'] = str(panel)
    for name, directory in (('system', root / 'config/quickshell'), ('private', panel)):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'shell.qml').write_text(IPC_PROBE % name)

    def identify(name):
        client = [system, 'ipc'] if name == 'system' else ['/usr/bin/limma-shell']
        deadline = time.monotonic() + 5
        while True:
            reply = subprocess.run([*client, 'call', 'runtime', 'identify'], env=env, cwd=root,
                                   capture_output=True, text=True, timeout=3)
            if reply.returncode == 0:
                # Qt can print locale diagnostics before the reply on stdout.
                answer = reply.stdout.rstrip().rpartition('\n')[2]
                if answer == name:
                    return
                raise ValueError(f'Expected {name} IPC reply, received {answer!r}')
            if time.monotonic() >= deadline:
                raise ValueError(f'No IPC reply from {name}. {reply.stderr[-500:]}')
            time.sleep(0.05)

    @contextmanager
    def instance(name):
        process = subprocess.Popen([*commands[name], '-n'], env=env, cwd=root,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            identify(name)
            yield
            if process.poll() is not None:
                raise ValueError(f'{name} instance stopped unexpectedly')
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    for first, second in (('system', 'private'), ('private', 'system')):
        with instance(first):
            with instance(second):
                # A duplicate must exit without replacing either running instance.
                run(*commands[second], '-n')
                identify(first)
                identify(second)
            identify(first)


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
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'WAYLAND_SOCKET', 'NIRI_SOCKET',
                    'QS_CONFIG_NAME', 'QS_CONFIG_PATH', 'QS_MANIFEST'):
            env.pop(key, None)
        apps = root / 'data/applications'
        apps.mkdir(parents=True)
        (apps / 'runtime-fixture.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Runtime fixture\nExec=true\n')
        env.update(XDG_DATA_DIRS=str(root / 'system'), XDG_CONFIG_DIRS=str(root / 'defaults'),
                   XDG_STATE_HOME=str(root / 'state'))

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
        for executable in (private, system):
            if executable:
                output = run(executable, '-p', config, '--no-color')
                if 'LIMMA runtime imports ready' not in output:
                    raise ValueError(f'{executable} imports did not complete. {output[-1200:]}')
        if system:
            check_coexistence(root, env, private, system, run)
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
