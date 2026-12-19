#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the private runtime on a nested lili with software rendering.

This optional test needs Weston with its headless backend and kiosk shell.
Both compositors and the capture client use a private runtime directory.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


PROBE = """import QtQuick
import Quickshell
import Quickshell.Wayland

ShellRoot {
    FloatingWindow {
        implicitWidth: 90
        implicitHeight: 90
        ScreencopyView {
            anchors.fill: parent
            captureSource: Quickshell.screens[0]
            live: false
            onFrameCaptured: {
                if (hasContent)
                    console.log("FRAME", sourceSize.width, sourceSize.height);
                Qt.callLater(Qt.quit);
            }
        }
        Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
    }
}
"""


@contextmanager
def compositor(env, pattern, *command):
    runtime = Path(env['XDG_RUNTIME_DIR'])
    with subprocess.Popen(command, cwd=runtime, env=env) as process:
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and process.poll() is None:
                for socket in runtime.glob(pattern):
                    if socket.is_socket():
                        yield dict(env, WAYLAND_DISPLAY=socket.name)
                        return
                time.sleep(0.05)
            raise RuntimeError(f'{command[0]} did not create its Wayland socket')
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()


def check(args, width):
    with tempfile.TemporaryDirectory(prefix='screen-') as directory:
        root = Path(directory)
        config = root / 'config.kdl'
        config.write_text('animations { off; }\nhotkey-overlay { skip-at-startup; }\n')
        probe = root / 'shell.qml'
        probe.write_text(PROBE)
        env = dict(PATH='/usr/bin', HOME=directory, XDG_RUNTIME_DIR=directory,
                   XDG_CONFIG_DIRS=directory, LANG='C.UTF-8', USER=os.environ.get('USER', ''),
                   DBUS_SESSION_BUS_ADDRESS=f'unix:path={root}/no-bus',
                   DBUS_SYSTEM_BUS_ADDRESS=f'unix:path={root}/no-bus',
                   LIBGL_ALWAYS_SOFTWARE='1', LP_NUM_THREADS='1', GALLIUM_DRIVER='llvmpipe',
                   NIRI_DISABLE_SYSTEM_MANAGER_NOTIFY='1', QT_QPA_PLATFORM='wayland',
                   QT_QUICK_BACKEND='software', QS_DISABLE_CRASH_HANDLER='1')
        with compositor(env, 'outer', 'weston', '--no-config', '--backend=headless',
                        '--shell=kiosk-shell.so', '--renderer=pixman', f'--width={width}',
                        '--height=600', '--idle-time=0', '--socket=outer') as outer:
            with compositor(outer, 'wayland-*', args.compositor, '-c', config) as inner:
                result = subprocess.run([args.qs, '--no-color', '-p', probe], cwd=root,
                                        env=dict(inner, WAYLAND_DEBUG='client'), timeout=12,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, errors='replace')
                if result.returncode or f'FRAME {width} 600' not in result.stdout:
                    raise RuntimeError(result.stdout[-3000:])
                if not re.search(r'\.global\(\d+, "zwp_linux_dmabuf_v1", 3\)', result.stdout):
                    raise RuntimeError('The nested compositor did not advertise DMA-BUF v3')
                print(f'PASS: captured {width}x600 on DMA-BUF v3')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qs', type=Path, default='/usr/lib/limma/qs')
    parser.add_argument('--compositor', type=Path, default='/usr/bin/lili')
    args = parser.parse_args()
    args.qs = args.qs.resolve()
    args.compositor = args.compositor.resolve()
    check(args, 768)
