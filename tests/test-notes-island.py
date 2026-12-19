#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pinned notes visibility, shared island growth and outside-click dismissal."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from app_scope_fixture import install, launches
from runtime_fixture import runtime_path
import reaper

reaper.guard()
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / '.cache/evidence/notes'
SHOTS.mkdir(parents=True, exist_ok=True)
for theme in ('light', 'dark'):
    with tempfile.TemporaryDirectory(prefix='limma-notes-island-') as temporary:
        base = Path(temporary)
        shutil.copytree(ROOT / 'shell', base / 'shell')
        shutil.copyfile(ROOT / 'tests/fixtures/NotesIslandTest.qml', base / 'shell/test.qml')
        palette = base / 'shell/Appearance.qml'
        source = palette.read_text()
        source = source.replace('readonly property bool dark: Logic.isDark(theme, lightTime, darkTime, now)', f'readonly property bool dark: {str(theme == "dark").lower()}')
        palette.write_text(source)
        for name in ('home', 'config', 'data', 'state', 'cache', 'bin'):
            (base / name).mkdir(mode=0o700)
        for command in ('limma-shell-health',):
            stub = base / 'bin' / command
            stub.write_text('#!/bin/sh\nexit 0\n')
            stub.chmod(0o755)
        notes = base / 'bin/limma-notes'
        notes.write_text('#!/bin/sh\nprintf "%s|%s|%s|%s\\n" "${LIMMA_TEST_SCOPE:+scope}" "$#" "$1" "$2" >> "$HOME/opened"\n')
        notes.chmod(0o755)
        env = dict(os.environ, PATH=str(base / 'bin') + os.pathsep + os.environ['PATH'], HOME=str(base / 'home'),
                   XDG_CONFIG_HOME=str(base / 'config'), XDG_CONFIG_DIRS=str(base / 'config'),
                   XDG_DATA_HOME=str(base / 'data'), XDG_DATA_DIRS=str(base / 'data'), XDG_STATE_HOME=str(base / 'state'),
                   XDG_CACHE_HOME=str(base / 'cache'), XDG_RUNTIME_DIR=str(runtime_path(base)),
                   QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QML_DISABLE_DISK_CACHE='1',
                   LIMMA_BIN='', LIMMA_SETTINGS_PROFILE='', LIMMA_SHELL_NOTIFICATIONS='0', LIMMA_SHELL_TRAY='0',
                   LIMMA_SHELL_CLIPBOARD_RECORDER='0', LIMMA_NOTES_HELPER=str(base / 'absent-helper'),
                   NOTES_SHOT=str(SHOTS / ('island-' + theme + '.png')),
                   DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(base / 'no-bus'),
                   DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(base / 'no-system-bus'))
        for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'NIRI_SOCKET'):
            env.pop(name, None)
        install(base, env)
        result = subprocess.run(['qs', '-p', str(base / 'shell/test.qml'), '--no-color'], env=env,
                                capture_output=True, text=True, timeout=35)
        output = result.stdout + result.stderr
        (SHOTS / ('island-' + theme + '.log')).write_text(output)
        assert result.returncode == 0 and 'NOTES_ISLAND_RESULT 2 0' in output, output
        assert not any(error in output for error in ('TypeError:', 'ReferenceError:', 'Binding loop')), output
        opened = base / 'home/opened'
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and (not opened.exists() or len(opened.read_text().splitlines()) < 2):
            time.sleep(.05)
        calls = sorted(opened.read_text().splitlines())
        assert calls == ['scope|2|--note|clock note', 'scope|2|--note|fixture'], calls
        assert launches(base, ['limma-notes']) == ['limma-notes', 'limma-notes']
print('PASS: both the clock and the pinned list open Notes in separate application scopes')
print('PASS: pinned island presence, growth, in-place snapshots, outside dismissal, last unpin and keyboard return, restart backoff; light/dark screenshots')
