#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise Store navigation, password changes and missing terminal feedback."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from runtime_fixture import runtime_path
import reaper

reaper.guard()
ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='settings-maintenance-page-') as temporary:
    base = Path(temporary)
    shutil.copytree(ROOT / 'shell', base / 'shell')
    shutil.copyfile(ROOT / 'tests/fixtures/SettingsMaintenancePageTest.qml', base / 'shell/test.qml')
    definitions = base / 'shell/qmldir'
    for name in ('SettingsMaintenancePage', 'SettingsPowerPage'):
        if f'{name} 1.0 {name}.qml' not in definitions.read_text():
            with definitions.open('a') as stream:
                stream.write(f'\n{name} 1.0 {name}.qml\n')
    for part in ('home', 'config', 'data', 'cache', 'state', 'bin'):
        (base / part).mkdir(mode=0o700)
    # Keep the shared update launcher and replace only the external program.
    service = base / 'shell/UpdateService.qml'
    launch = 'AppLaunch.command("limma-store", ["limma-store", "--updates"])'
    assert service.read_text().count(launch) == 1
    content = service.read_text().replace('id: service', 'id: service\n    property bool storeOpened: false')
    service.write_text(content.replace(launch, '["limma-store", "--updates"]\n'
                                              '        onExited: code => service.storeOpened = code === 0'))
    helper_source = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
base = Path(os.environ['FIXTURE_ROOT'])
with (base / 'calls.jsonl').open('a') as stream:
    stream.write(json.dumps([name, *sys.argv[1:]]) + '\\n')
if name == 'limma-terminal':
    assert sys.argv[1:] == ['--change-password', '--json']
    marker = base / 'password-attempts'
    attempt = int(marker.read_text()) if marker.exists() else 0
    marker.write_text(str(attempt + 1))
    outcomes = [('changed', 'Password changed.'), ('unchanged', 'Password not changed.'),
                ('unconfirmed', 'The password change could not be confirmed. Check the password window.')]
    state, message = outcomes[min(attempt, 2)]
    print(json.dumps({'schema_version': 1, 'status': state, 'message': message}))
    sys.exit(0)
if name == 'limma-settings-power':
    print(json.dumps({'state': 'ready', 'values': {}, 'defaults': {}, 'batteries': []}))
    sys.exit(0)
assert name == 'limma-store' and sys.argv[1:] == ['--updates']
'''
    for command in ('limma-store', 'limma-terminal', 'limma-settings-power'):
        helper = base / 'bin' / command
        helper.write_text(helper_source)
        helper.chmod(0o700)
    env = dict(os.environ, HOME=str(base / 'home'), XDG_CONFIG_HOME=str(base / 'config'),
               XDG_CONFIG_DIRS=str(base / 'config'), XDG_DATA_HOME=str(base / 'data'),
               XDG_DATA_DIRS=str(base / 'data'), XDG_CACHE_HOME=str(base / 'cache'),
               XDG_STATE_HOME=str(base / 'state'), XDG_RUNTIME_DIR=str(runtime_path(base)),
               QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
               QT_QUICK_CONTROLS_STYLE='Basic', QML_DISABLE_DISK_CACHE='1',
               PATH=str(base / 'bin') + os.pathsep + os.environ['PATH'],
               FIXTURE_ROOT=str(base),
               DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(base / 'no-bus'),
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(base / 'no-system-bus'))
    for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'NIRI_SOCKET', 'QT_QPA_PLATFORMTHEME'):
        env.pop(key, None)
    result = subprocess.run(['qs', '-p', str(base / 'shell/test.qml'), '--no-color'],
                            env=env, capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    assert result.returncode == 0 and 'MAINTENANCE_PAGE_RESULT 2 0' in output, output
    for error in ('ReferenceError', 'TypeError', 'Binding loop', 'Unable to assign', 'Cannot assign'):
        assert error not in output, output
    calls = [json.loads(line) for line in (base / 'calls.jsonl').read_text().splitlines()]
    assert [call for call in calls if call[0] == 'limma-terminal'] == [
        ['limma-terminal', '--change-password', '--json']] * 3, calls
    assert [call for call in calls if call[0] == 'limma-store'] == [['limma-store', '--updates']], calls
    assert calls[-1] == ['limma-store', '--updates'], calls
    assert [call for call in calls if call[0] == 'limma-settings-power'] == [
        ['limma-settings-power', 'status', '--json']], calls
    # Restrict lookup to the fixture executables for missing-command cases.
    # The interpreter symlink is the only additional executable they need.
    (base / 'bin/python3').symlink_to(shutil.which('python3'))
    (base / 'bin/limma-terminal').unlink()
    missing_env = dict(env, PATH=str(base / 'bin'), MAINTENANCE_FIXTURE_MODE='missing-terminal')
    result = subprocess.run([shutil.which('qs'), '-p', str(base / 'shell/test.qml'), '--no-color'],
                            env=missing_env, capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    assert result.returncode == 0 and 'MAINTENANCE_PAGE_RESULT 2 0' in output, output
    for error in ('ReferenceError', 'TypeError', 'Binding loop', 'Unable to assign', 'Cannot assign'):
        assert error not in output, output
print('PASS: Store opening, password changes, navigation and missing terminal')
