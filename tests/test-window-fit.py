#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Resize the actual floating window offscreen, with a private compositor peer."""
import json
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile
import time

import reaper
from runtime_fixture import runtime_path

reaper.guard()
ROOT = Path(__file__).resolve().parents[1]
QML = '''import QtQuick
import Quickshell
import Quickshell.Io

ShellRoot {
    FloatingWindow {
        id: window
        implicitWidth: 800
        implicitHeight: 648
        minimumSize: Qt.size(320, 288)
        WindowFit {
            id: fit
            target: window
            appId: "limma-notes"
            area: Qt.size(1366, 768)
        }
    }
    IpcHandler {
        target: "fixture"
        function area(width: int, height: int): void {
            fit.area = Qt.size(width, height);
        }
        function status(): string {
            return JSON.stringify([fit.active, window.width, window.height]);
        }
    }
}
'''


def exercise(proc, env, server):
    def ipc(*args):
        return subprocess.run(['qs', 'ipc', '--pid', str(proc.pid), 'call', 'fixture', *args],
                              env=env, capture_output=True, text=True, timeout=3)

    def ready(size):
        deadline = time.monotonic() + 5
        while proc.poll() is None and time.monotonic() < deadline:
            reply = ipc('status')
            if reply.returncode == 0 and json.loads(reply.stdout) == [True, *size]:
                return
            time.sleep(0.05)
        raise AssertionError(f'Window did not reach {size}')

    def area(width, height):
        ipc('area', str(width), str(height)).check_returncode()

    def shrink(overrides):
        area(1366, 768)
        area(683, 384)
        connection, _ = server.accept()
        with connection, connection.makefile('rb') as stream:
            connection.settimeout(3)
            assert json.loads(stream.readline()) == 'Windows'
            item = dict(id=7, pid=proc.pid, app_id='limma-notes', is_focused=True, is_floating=True)
            response = {'Ok': {'Windows': [item | overrides]}}
            connection.sendall(json.dumps(response).encode() + b'\n')
            action = stream.readline()
            if action:
                connection.sendall(b'{"Ok":"Handled"}\n')
                assert not stream.readline()
            return action

    ready((800, 648))
    area(1024, 720)
    ready((800, 648))
    assert not select.select([server], [], [], 0.1)[0]
    for other in ({'pid': None}, {'pid': proc.pid + 1}, {'app_id': 'limma-store'},
                  {'is_floating': False}, {'is_focused': False}):
        assert not shrink(other), other
        ready((800, 648))
    assert json.loads(shrink({})) == {'Action': {'CenterWindow': {'id': 7}}}
    ready((635, 288))
    area(1366, 768)
    ready((635, 288))


with tempfile.TemporaryDirectory(prefix='window-fit-') as directory:
    base = Path(directory)
    runtime = runtime_path(base)
    for name in ('WindowFit.qml', 'WindowPresenter.qml'):
        shutil.copyfile(ROOT / 'shell' / name, base / name)
    declarations = (ROOT / 'shell/qmldir').read_text().splitlines(keepends=True)
    (base / 'qmldir').write_text(''.join(line for line in declarations
                                         if line.startswith(('singleton WindowPresenter ', 'WindowFit '))))
    (base / 'shell.qml').write_text(QML)
    env = dict(os.environ, HOME=directory, XDG_RUNTIME_DIR=str(runtime),
               XDG_CONFIG_HOME=str(base / 'config'), XDG_DATA_HOME=str(base / 'data'),
               XDG_CACHE_HOME=str(base / 'cache'), XDG_STATE_HOME=str(base / 'state'),
               QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(runtime / 'no-bus'),
               DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(runtime / 'no-bus'),
               NIRI_SOCKET=str(runtime / 'compositor'))
    for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'WAYLAND_SOCKET', 'QT_QPA_PLATFORMTHEME'):
        env.pop(key, None)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(env['NIRI_SOCKET'])
        server.listen()
        server.settimeout(5)
        with subprocess.Popen(['qs', '--no-color', '-p', str(base)], env=env) as proc:
            try:
                exercise(proc, env, server)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
print('PASS: only a focused floating window owned by this process fits the smaller screen')
