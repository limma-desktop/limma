#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the login export import with a fake manager, never the live session."""
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import reaper
reaper.guard()  # nothing this test starts outlives it

ROOT = Path(__file__).resolve().parent.parent
source = (ROOT / 'scripts/lili-session').read_text()
start = source.index('limma-session-import-environment\n')
end = source.index('systemctl --user set-environment', start)
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    stub = path / 'systemctl'
    stub.write_text('#!/usr/bin/python3\nimport json, os, sys\n'
                    'assert sys.argv[1:3] == ["--user", "import-environment"]\n'
                    'values={k: os.environ[k] for k in sys.argv[3:]}\n'
                    'assert all(v.encode("utf-8") is not None for v in values.values())\n'
                    'print(json.dumps(values))\n')
    stub.chmod(0o700)
    exports = dict(DEBUGINFOD_URLS='https://fixture.invalid', VSSCRIPT_PATH='/profile/scripts',
                   LIMMA_LOGIN_HANDOFF='fixture-token', QT_TEST='a\nb $`literal`', GTK_TEST='', XCURSOR_THEME='test', EDITOR='test editor')
    (path / 'limma-session-import-environment').symlink_to(ROOT / 'scripts/limma-session-import-environment')
    env = dict(exports, BAD_UTF8='invalid\udcff', PATH=tmp, PWD='/ignored', OLDPWD='/ignored', SHLVL='5', TERM='xterm',
               MAIL='/ignored', MOTD_SHOWN='pam', _='/ignored')
    result = subprocess.run(['/bin/bash', '-c', source[start:end]], env=env,
                            text=True, capture_output=True, check=True)
    observed = json.loads(result.stdout)
    assert all(observed.get(k) == v for k, v in exports.items()), observed
    assert not set(observed) & {'_', 'PWD', 'OLDPWD', 'SHLVL', 'TERM', 'MAIL', 'MOTD_SHOWN'}, observed
    assert observed['PATH'] == tmp
    assert 'BAD_UTF8' not in observed
    assert observed['LIMMA_LOGIN_HANDOFF'] == 'fixture-token'
print('PASS explicit import preserves arbitrary exports and excludes shell/tty locals')

# Run the real compositor wrapper with only installed helper/binary paths redirected.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    helper = base / 'prepare.py'
    helper.write_text('import os\nprint(os.environ.get("FIXTURE_PNG", ""))\n')
    wrapper = base / 'session'
    wrapper.write_text(source.replace('$LIMMA_DATADIR/shell/helpers/session-start.py', str(helper)))
    (base / 'paths').write_text('LIMMA_DATADIR=/fixture/data\n')
    unrelated = base / '.config/niri/config.kdl'
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text('unrelated-setting\n')
    for tool in ('readlink', 'timeout', 'python3'):
        (base / tool).symlink_to('/usr/bin/' + tool)
    compositor = base / 'lili'
    compositor.write_text('#!/usr/bin/python3\nimport json,os,sys\nfrom pathlib import Path\n'
                          'Path(os.environ["RESULT"] + ".args").write_text(json.dumps(sys.argv[1:]))\n'
                          'assert "NIRI_CONFIG" not in os.environ\n'
                          'assert os.environ["XDG_CURRENT_DESKTOP"] == os.environ["XDG_SESSION_DESKTOP"] == "limma"\n'
                          'assert os.environ["XDG_SESSION_TYPE"] == "wayland"\n'
                          'Path(os.environ["RESULT"]).write_text(json.dumps({k:v for k,v in os.environ.items() if k.startswith("LIMMA_")}))\n')
    compositor.chmod(0o700)
    logger = base / 'systemd-cat'
    logger.write_text('#!/bin/sh\n/bin/cat >/dev/null\n')
    logger.chmod(0o700)
    for marker, png in (('', ''), ('stale', ''), ('fresh', '/fixture/frame.png')):
        env = dict(PATH=str(base), HOME=str(base), RESULT=str(base / 'result'),
                   NIRI_CONFIG=str(unrelated), LIMMA_LOGIN_HANDOFF=marker, FIXTURE_PNG=png,
                   LIMMA_SESSION_TAKEOVER='stale', LIMMA_STARTUP_COVER='stale')
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=env, check=True, timeout=3)
        args = json.loads((base / 'result.args').read_text())
        assert args == ['--session', '-c', '/fixture/data/niri/fork.kdl'], args
        assert unrelated.read_text() == 'unrelated-setting\n'
        actual = json.loads((base / 'result').read_text())
        assert actual.get('LIMMA_SESSION_TAKEOVER') == ('1' if png else None), actual
        assert actual.get('LIMMA_STARTUP_COVER') == (png or None), actual

    (base / 'paths').write_text('LIMMA_DATADIR=/fixture/data\nLIMMA_LIBEXECDIR="$HOME"\n')
    (base / 'session-cursor.py').write_text(
        'import os, sys\n'
        'assert sys.argv[1:] == ["save"]\n'
        'sys.exit(int(os.environ["SAVE_STATUS"]))\n')
    cli = base / 'limma'
    cli.write_text('#!/bin/bash\nif [[ $* == "settings sync-cursor" ]]; then : > "$HOME/synced"; fi\n')
    cli.chmod(0o700)
    for code in (1, 0):
        env = dict(PATH=str(base), HOME=str(base), RESULT=str(base / 'result'), SAVE_STATUS=str(code))
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=env, check=True, timeout=5)
        assert (base / 'synced').exists() == (code == 0)
    print('PASS session startup only changes the toolkit cursor after saving its previous value')

    # Exercise both the direct fallback and the entry used by managed settings.
    if binary := shutil.which('lili'):
        for config in (ROOT / 'niri').glob('*.kdl'):
            with (base / config.name).open('w') as stream:
                subprocess.run([sys.executable, str(ROOT / 'scripts/render-paths'), '--text', str(config)],
                               stdout=stream, check=True)
        direct = dict(os.environ, HOME=str(base), XDG_CONFIG_HOME=str(base / '.config'),
                      NIRI_CONFIG=str(unrelated))
        direct.pop('LILI_CONFIG', None)
        version = subprocess.check_output([binary, '--version'], env=direct, text=True, timeout=5)
        assert version.startswith('lili '), version
        # The standalone binary may be tested before the packaged desktop is installed.
        result = subprocess.run([binary, 'validate'], env=direct, text=True, capture_output=True, timeout=10)
        assert result.returncode == 0 or 'fork.kdl' in result.stderr, result.stderr
        assert 'unrelated-setting' not in result.stderr, result.stderr
        for entry in ('fork.kdl', 'fork-system.kdl'):
            subprocess.run([binary, 'validate'], check=True, timeout=10,
                           env=dict(direct, LILI_CONFIG=str(base / entry)))
            subprocess.run([binary, 'validate', '-c', str(base / entry)], check=True, timeout=10,
                           env=dict(direct, LILI_CONFIG=str(unrelated)))
        assert unrelated.read_text() == 'unrelated-setting\n'
        print('PASS existing niri settings stay separate from both session entry points')
print('PASS TTY/invalid handoff leaves takeover unset; prepared fresh handoff enables it')

# The session owns an earlier XDG layer, keeping package/user files untouched.
xdg_start = source.index('# Packaged autostart overrides')
xdg_end = source.index('# Config selection.', xdg_start)
for state in ('', '/fixture/state', 'relative-state'):
    for value in ('', '/etc/xdg', '/custom:/etc/xdg', '/usr/share/limma/xdg:/etc/xdg'):
        env = {'PATH': '/usr/bin', 'HOME': '/fixture/home',
               'XDG_CONFIG_DIRS': value, 'XDG_STATE_HOME': state, 'LIMMA_DATADIR': '/usr/share/limma'}
        managed = (state if state.startswith('/') else '/fixture/home/.local/state') + '/limma/defaults'
        inherited = value if value.startswith('/usr/share/limma/xdg:') else '/usr/share/limma/xdg:' + (value or '/etc/xdg')
        expected = managed + ':' + inherited
        for _ in range(2):
            result = subprocess.run(['/bin/bash', '-c', source[xdg_start:xdg_end] + '\nprintf %s "$XDG_CONFIG_DIRS"'],
                                    env=env, text=True, capture_output=True, check=True)
            assert result.stdout == expected, result.stdout
            env['XDG_CONFIG_DIRS'] = result.stdout
print('PASS managed and packaged layers keep their order once, preserving custom directories')

# The shell starts through the user manager and the session wrapper, in either
# order. Repeated entry must leave every existing data directory in place.
with tempfile.TemporaryDirectory(prefix='session data ') as tmp:
    private = Path(tmp) / 'desktop'
    (private / 'applications').mkdir(parents=True)
    for original in ('', '/custom:/usr/share', f'/first:{private}:/last'):
        env = dict(PATH='/usr/bin', HOME=tmp, LIMMA_DATADIR=tmp, XDG_DATA_DIRS=original,
                   LIMMA_XDG_DATA_DIRS_DEFAULT='/local:/system')
        expected = original if str(private) in original.split(':') else f"{original or '/local:/system'}:{private}"
        for _ in range(2):
            result = subprocess.run(['/bin/bash', '-c', source[xdg_start:xdg_end] + '\nprintf %s "$XDG_DATA_DIRS"'],
                                    env=env, text=True, capture_output=True, check=True)
            assert result.stdout == expected, result.stdout
            env['XDG_DATA_DIRS'] = result.stdout
print('PASS shell launchers use a single session data directory after existing entries')

# A bus-activated folder handler can outlive its last window. Restrict shutdown
# to transient activations so independently managed services stay untouched.
unit = (ROOT / 'systemd/lili.service').read_text()
stops = [line.split(' stop ', 1)[1] for line in unit.splitlines()
         if line.startswith('ExecStop=') and 'systemctl --user ' in line and ' stop ' in line]
patterns = [pattern for command in stops for pattern in command.split()]
transient = {'dbus-:1.2-org.freedesktop.FileManager1@0.service',
             'dbus-:1.43-org.freedesktop.impl.portal.desktop.luciole@16.service'}
others = {'dbus-:1.2-org.freedesktop.FileManager10@0.service',
          'dbus-:1.2-org.freedesktop.Notifications@0.service',
          'org.freedesktop.FileManager1.service', 'file-manager.service'}
matched = {name for name in transient | others if any(fnmatchcase(name, pattern) for pattern in patterns)}
assert matched == transient, matched
print('PASS the session stops only transient folder and file chooser activations before closing the display')

# A failed compositor still needs cleanup. Keep failures in unrelated user units intact.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    wrapper = base / 'session'
    wrapper.write_text(source)
    (base / 'desktop/applications').mkdir(parents=True)
    (base / 'paths').write_text('LIMMA_DATADIR="$HOME"\nLIMMA_XDG_DATA_DIRS_DEFAULT=/local:/system\n')
    (base / 'readlink').symlink_to('/usr/bin/readlink')
    (base / 'limma-session-import-environment').symlink_to(ROOT / 'scripts/limma-session-import-environment')
    for tool in ('systemctl', 'dbus-update-activation-environment'):
        stub = base / tool
        stub.write_text('''#!/bin/bash
printf '%s %s\\n' "${0##*/}" "$*" >> "$CALLS"
case "$*" in
    "--user -q is-active "*) exit 3 ;;
    "--user --wait start lili.service") exit "$RESULT" ;;
esac
exit 0
''')
        stub.chmod(0o700)
    calls = base / 'calls'
    for code, original, cursor, menu in ((0, None, None, None), (7, '/custom:/etc/xdg', 'Profile Cursor', 'site-'),
                                         (0, '/etc/xdg', '', ''), (0, None, None, 'personal-')):
        env = dict(HOME=tmp, PATH=tmp, SHELL='', CALLS=str(calls), RESULT=str(code))
        if original:
            env['XDG_CONFIG_DIRS'] = original
            env['XDG_DATA_DIRS'] = '/custom:/system'
        if cursor is not None:
            env['XCURSOR_THEME'] = cursor
        if menu is not None:
            env['XDG_MENU_PREFIX'] = menu
        calls.write_text('')
        result = subprocess.run(['/bin/bash', str(wrapper)], env=env, timeout=5)
        assert result.returncode == code, result.returncode
        events = calls.read_text().splitlines()
        resets = [line.split()[3:] for line in events if line.startswith('systemctl --user reset-failed')]
        assert resets and all(resets), resets
        units = {'lili.service', 'limma-shell.service', 'another.service', 'lili-player.service'}
        matched = {unit for unit in units for patterns in resets if any(fnmatchcase(unit, p) for p in patterns)}
        assert matched == {'lili.service', 'limma-shell.service'}, matched
        start = events.index('systemctl --user --wait start lili.service')
        stop = events.index('systemctl --user start --job-mode=replace-irreversibly limma-shutdown.target')
        restore = ('set-environment XDG_CONFIG_DIRS=' + original if original else 'unset-environment XDG_CONFIG_DIRS')
        assert start < stop < events.index('systemctl --user ' + restore), events
        data = env.get('XDG_DATA_DIRS')
        reset = 'set-environment XDG_DATA_DIRS=' + data if data else 'unset-environment XDG_DATA_DIRS'
        assert 'systemctl --user ' + reset in events[stop:], events
        assert any(line.startswith('dbus-update-activation-environment ') and
                   'XDG_DATA_DIRS=' + (data or '/local:/system') in line.split() for line in events[stop:]), events
        assert any(line.startswith('dbus-update-activation-environment ') and
                   'XDG_MENU_PREFIX=' + (menu or '') in line.split() for line in events[stop:]), events
        menu_events = [line for line in events[stop:] if line.startswith('systemctl ') and 'XDG_MENU_PREFIX' in line]
        if menu is None:
            assert len(menu_events) == 1 and 'unset-environment' in menu_events[0], menu_events
        else:
            assert menu_events == ['systemctl --user set-environment XDG_MENU_PREFIX=' + menu], menu_events
        for name in ('NIRI_SOCKET', 'WAYLAND_DISPLAY', 'DISPLAY', 'LIMMA_SOFTWARE_RENDERING'):
            assert any('unset-environment' in line and name in line.split() for line in events[stop:]), name
            assert any(line.startswith('dbus-update-activation-environment ') and
                       name + '=' in line.split() for line in events[stop:]), name
        assert any(line.startswith('dbus-update-activation-environment ') and
                   line.endswith('XCURSOR_THEME=' + (cursor or '')) for line in events[stop:]), events
        cursor_events = [line for line in events[stop:] if line.startswith('systemctl ') and 'XCURSOR_THEME' in line]
        if cursor is None:
            assert len(cursor_events) == 1 and 'unset-environment' in cursor_events[0], cursor_events
        else:
            assert cursor_events == ['systemctl --user set-environment XCURSOR_THEME=' + cursor], cursor_events
print('PASS session closure preserves the startup status and unrelated service failures')
