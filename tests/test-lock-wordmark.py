#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare lock motion and physical pixels with an independent offscreen renderer."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

import reaper
from runtime_fixture import short_runtime

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/lock'


def geometry():
    subprocess.run([sys.executable, str(ROOT / 'scripts/build-lock-wordmark'), '--check'], check=True)
    source = (ROOT / 'shell/LockWordmarkData.js').read_text()
    pixels = json.loads(re.search(r'var PIXELS = (\[.*\]);', source, re.S).group(1))
    assert len({tuple(p[:2]) for p in pixels}) == len(pixels) == 4480
    assert {p[2] for p in pixels} == set(range(5))
    assert {p[4] for p in pixels} == set(range(4))
    return pixels


def render(profile, env, scale, pixels):
    output = profile / 'wordmark.png'
    output.unlink(missing_ok=True)
    run = subprocess.run(['qs', '-p', str(profile / 'LockWordmarkTest.qml'), '--no-color'],
                         env=dict(env, QT_SCALE_FACTOR=str(scale)), text=True, timeout=60,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert run.returncode == 0 and 'LOCK_WORDMARK_COMPLETE' in run.stdout, run.stdout
    assert not any(token in run.stdout for token in ('ERROR', 'WARN', 'Failed to start IPC server')), run.stdout
    with Image.open(output) as saved:
        image = saved.convert('RGBA')
    assert image.size == (round(640 * scale), round(360 * scale)), image.size
    palette = [(176, 30, 120, 255), (236, 42, 85, 255), (255, 106, 42, 255), (255, 182, 46, 255)]
    x0 = image.width - round(40 * scale) - 200
    y0 = image.height - round(40 * scale) - 48
    expected = {(x0 + x, y0 + y): palette[color] for x, y, _, _, color in pixels}
    points = image.load()
    actual = {(x, y): points[x, y] for y in range(image.height) for x in range(image.width) if points[x, y][3]}
    assert actual == expected, (scale, len(actual), len(expected), image.getbbox(), run.stdout)
    print(f'PASS: lock wordmark motion, lifecycle and {len(expected)} exact physical pixels at DPR {scale}')


def main():
    reaper.guard()
    pixels = geometry()
    with tempfile.TemporaryDirectory() as work, short_runtime() as runtime:
        profile = Path(work)
        for name in ('LockWordmark.qml', 'LockWordmark.js', 'LockWordmarkData.js'):
            shutil.copyfile(ROOT / 'shell' / name, profile / name)
        for name in ('LockWordmarkTest.qml', 'WordmarkReference.js'):
            shutil.copyfile(FIXTURES / name, profile / name)
        (profile / 'qmldir').write_text('LockWordmark 1.0 LockWordmark.qml\n')
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
                   QML_DISABLE_DISK_CACHE='1', HOME=work, XDG_RUNTIME_DIR=runtime,
                   XDG_CACHE_HOME=str(profile / 'cache'), XDG_CONFIG_HOME=str(profile / 'config'),
                   XDG_STATE_HOME=str(profile / 'state'), XDG_DATA_HOME=str(profile / 'data'),
                   DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(profile / 'no-session'),
                   DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(profile / 'no-system'))
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'NIRI_SOCKET', 'QT_LOGGING_RULES', 'QT_SCREEN_SCALE_FACTORS'):
            env.pop(key, None)
        for scale in (1, 1.25, 2):
            render(profile, env, scale, pixels)


if __name__ == '__main__':
    main()
