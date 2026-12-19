#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real cursor validation and GTK readback in private paths, without a compositor."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / '.cache/target/debug/limma'
SCHEMA = 'org.gnome.desktop.interface'

with tempfile.TemporaryDirectory(prefix='cursor-apps-') as temporary:
    base = Path(temporary)
    for name in ('home', 'config', 'state', 'cache', 'runtime', 'data', 'bin'):
        (base / name).mkdir(mode=0o700)
    env = dict(os.environ, HOME=str(base / 'home'), XDG_CONFIG_HOME=str(base / 'config'),
               XDG_STATE_HOME=str(base / 'state'), XDG_CACHE_HOME=str(base / 'cache'),
               XDG_RUNTIME_DIR=str(base / 'runtime'), XDG_DATA_HOME=str(base / 'data'),
               PATH=str(base / 'bin') + os.pathsep + os.environ['PATH'],
               GSETTINGS_BACKEND='keyfile', CURSOR_TEST_ROOT=str(base),
               DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(base / 'no-bus'))
    for key in ('NIRI_SOCKET', 'WAYLAND_DISPLAY', 'DISPLAY', 'LIMMA_SETTINGS_PROFILE'):
        env.pop(key, None)
    activation = base / 'bin/dbus-update-activation-environment'
    activation.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ['CURSOR_TEST_ROOT'], 'activation.json').write_text(json.dumps(sys.argv[1:]))
''')
    activation.chmod(0o700)

    def run(*argv):
        result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, (argv, result.stdout, result.stderr)
        return result.stdout.strip()

    def settings(*argv):
        return json.loads(run(str(BINARY), 'settings', *argv, '--profile-root', str(base), '--json'))

    def session_fragment():
        wrapper = Path(run(str(BINARY), 'settings', 'session-config'))
        fragments = [line.split('"')[1] for line in wrapper.read_text().splitlines()
                     if line.startswith('include "')]
        return Path(fragments[-1]).read_text()

    # A session may restart its compositor or the user may choose another
    # toolkit cursor while it runs. Keep inherited values distinct from overrides.
    stage = base / 'staged'
    run('make', '-s', '-C', ROOT, '-j1', 'install-session', 'PREFIX=/usr', f'DESTDIR={stage}')
    helper = stage / 'usr/libexec/limma/session-cursor.py'
    unit = (stage / 'usr/lib/systemd/user/lili.service').read_text()
    stop = next(line for line in unit.splitlines() if line.startswith('ExecStopPost=-'))
    restore = shlex.split(stop.removeprefix('ExecStopPost=-'))
    restore[restore.index('/usr/libexec/limma/session-cursor.py')] = str(helper)
    default = run('gsettings', 'get', SCHEMA, 'cursor-theme')
    for before, later in ((None, None), ('Original Choice', None), ('Original', 'Later')):
        run('gsettings', 'reset', SCHEMA, 'cursor-theme')
        if before:
            run('gsettings', 'set', SCHEMA, 'cursor-theme', before)
        run(sys.executable, '-IB', helper, 'save')
        assert json.loads(run(str(BINARY), 'settings', 'sync-cursor')) == {'ok': True}
        assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == "'LIMMA-White'"
        run(sys.executable, '-IB', helper, 'save')
        if later:
            run('gsettings', 'set', SCHEMA, 'cursor-theme', later)
        for _ in range(2):
            run(*restore)
        expected = repr(later or before) if before else default
        assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == expected
        if before is None:
            keyfile = base / 'config/glib-2.0/settings/keyfile'
            assert not keyfile.exists() or 'cursor-theme=' not in keyfile.read_text()
        assert not (base / 'runtime/limma-session-cursor.json').exists()

    personal = base / 'home/.config/niri/config.kdl'
    personal.parent.mkdir(parents=True)
    original = b'cursor { xcursor-size 36; hide-when-typing; }\n'
    personal.write_bytes(original)
    for choice, theme in (('white', 'LIMMA-White'), ('dark', 'LIMMA-Dark'), ('automatic', 'LIMMA-White')):
        # This path invokes the installed niri validator on both generated configs.
        reply = settings('set', 'appearance.cursor', choice)
        fragment = (Path(reply['generation_path']) / 'niri.kdl').read_text()
        assert f'cursor {{ xcursor-theme "{theme}"; }}' in fragment
        assert 'xcursor-size' not in fragment and 'hide-when-typing' not in fragment
        source = (base / 'config/limma/settings.toml').read_bytes()
        assert json.loads(run(str(BINARY), 'settings', 'sync-cursor')) == {'ok': True}
        assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == repr(theme)
        assert json.loads((base / 'activation.json').read_text()) == ['--systemd', f'XCURSOR_THEME={theme}']
        assert (base / 'config/limma/settings.toml').read_bytes() == source
        assert personal.read_bytes() == original
    settings('reset', 'appearance.cursor')
    assert json.loads(run(str(BINARY), 'settings', 'sync-cursor')) == {'ok': True}
    assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == "'LIMMA-White'"
    assert personal.read_bytes() == original
    # The same refresh entry point runs when the shell's appearance changes,
    # including the automatic timer. Drive time through a private date helper.
    date = base / 'bin/date'
    date.write_text("#!/bin/sh\nprintf '%s\\n' \"$CURSOR_TEST_TIME\"\n")
    date.chmod(0o700)
    for appearance, clock, expected in [('dark', '12:00', 'LIMMA-Dark'),
                                         ('light', '12:00', 'LIMMA-White'),
                                         ('automatic', '19:00', 'LIMMA-Dark'),
                                         ('automatic', '07:00', 'LIMMA-White')]:
        env['CURSOR_TEST_TIME'] = clock
        settings('set', 'appearance.theme', appearance)
        before = (base / 'config/limma/settings.toml').read_bytes()
        assert json.loads(run(str(BINARY), 'settings', 'sync-appearance')) == {'ok': True}
        assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == repr(expected)
        assert json.loads((base / 'activation.json').read_text()) == ['--systemd', f'XCURSOR_THEME={expected}']
        fragments = list((base / 'runtime/limma-settings').glob('settings-*.kdl'))
        assert any(f'xcursor-theme "{expected}"' in path.read_text() for path in fragments)
        assert (base / 'config/limma/settings.toml').read_bytes() == before
        assert personal.read_bytes() == original
    # Only the LIMMA configuration can override the automatic cursor.
    settings('set', 'appearance.theme', 'light')
    for relative, active in (('niri/config.kdl', False), ('limma/lili.kdl', True)):
        for config in (base / 'home/.config', base / 'config'):
            custom = config / relative
            custom.parent.mkdir(parents=True, exist_ok=True)
            original_cursor = 'cursor { xcursor-theme "Personal-Cursor"; }\n'
            custom.write_text(original_cursor)
            run('gsettings', 'set', SCHEMA, 'cursor-theme', 'Personal-Cursor')
            settings('reset', 'appearance.cursor')
            fragment = session_fragment()
            if active:
                assert 'xcursor-theme' not in fragment, custom
            else:
                assert 'xcursor-theme "LIMMA-White"' in fragment, custom
            run(str(BINARY), 'settings', 'sync-cursor')
            expected = 'Personal-Cursor' if active else 'LIMMA-White'
            assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == repr(expected), custom
            settings('set', 'appearance.cursor', 'dark')
            assert 'xcursor-theme "LIMMA-Dark"' in session_fragment()
            run(str(BINARY), 'settings', 'sync-cursor')
            assert run('gsettings', 'get', SCHEMA, 'cursor-theme') == "'LIMMA-Dark'"
            assert custom.read_text() == original_cursor
            custom.unlink()
    print('PASS cursor validation, GTK readback, activation and separate compositor settings')
