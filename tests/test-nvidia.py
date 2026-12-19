#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise packaged graphics policy without hardware or host service calls."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'packaging/limma-nvidia'
NAMES = ('NVD_BACKEND', 'LIBVA_DRIVER_NAME', '__GLX_VENDOR_LIBRARY_NAME')


class NvidiaTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='limma-nvidia-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.sysfs = self.base / 'sys'
        self.runtime_dir = self.base / 'runtime'
        self.runtime_dir.mkdir()
        for source in (PACKAGE / 'runtime.py', PACKAGE / 'graphics.py'):
            shutil.copyfile(source, self.runtime_dir / source.name)
        spec = importlib.util.spec_from_file_location('nvidia_fixture', self.runtime_dir / 'runtime.py')
        self.runtime = importlib.util.module_from_spec(spec)
        with (patch.object(sys, 'path', list(sys.path)), patch.dict(sys.modules),
              patch.object(sys, 'dont_write_bytecode', True)):
            sys.modules.pop('graphics', None)
            spec.loader.exec_module(self.runtime)

    def gpu(self, card, vendor=0x10de, device=0x2684, driver='nvidia', active=False):
        pci = self.sysfs / f'bus/pci/devices/0000:0{card}:00.0'
        pci.mkdir(parents=True)
        for name, value in [('vendor', vendor), ('device', device), ('class', 0x030000)]:
            (pci / name).write_text(hex(value))
        if driver:
            (pci / 'driver').symlink_to(self.sysfs / 'bus/pci/drivers' / driver)
        drm = self.sysfs / f'class/drm/card{card}'
        drm.mkdir(parents=True)
        (drm / 'device').symlink_to(pci)
        connector = self.sysfs / f'class/drm/card{card}-DP-1'
        connector.mkdir()
        (connector / 'status').write_text('connected')
        (connector / 'enabled').write_text('enabled' if active else 'disabled')
        return pci, connector

    def test_hybrid_intel_scanout_keeps_automatic_video_selection(self):
        self.gpu(0, 0x8086, 0x5917, 'i915', True)
        self.gpu(1)
        self.assertEqual(self.runtime.environment(self.sysfs), {'NVD_BACKEND': 'direct'})

    def test_nvidia_desktop_and_connected_but_disabled_output(self):
        _, connector = self.gpu(0, active=True)
        self.assertEqual(self.runtime.environment(self.sysfs),
                         dict(zip(NAMES, ('direct', 'nvidia', 'nvidia'))))
        (connector / 'enabled').write_text('disabled')
        self.assertEqual(self.runtime.environment(self.sysfs), {'NVD_BACKEND': 'direct'})

    def test_non_open_device_does_not_get_session_policy(self):
        self.gpu(0, device=0x1b80, active=True)
        self.assertEqual(self.runtime.environment(self.sysfs), {})

    def test_mixed_active_displays_and_unplugging(self):
        self.gpu(0, 0x8086, 0x5917, 'i915', True)
        _, connector = self.gpu(1, active=True)
        self.assertEqual(self.runtime.environment(self.sysfs), {'NVD_BACKEND': 'direct'})
        (connector / 'status').write_text('disconnected')
        self.assertEqual(self.runtime.environment(self.sysfs), {'NVD_BACKEND': 'direct'})

    def test_no_nvidia_or_nouveau_has_no_environment(self):
        self.gpu(0, 0x1002, 0x73df, 'amdgpu', True)
        self.assertEqual(self.runtime.environment(self.sysfs), {})
        self.gpu(1, driver='nouveau', active=True)
        self.assertEqual(self.runtime.environment(self.sysfs), {})

    def executable(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def session_fixture(self):
        binary = self.base / 'bin'
        binary.mkdir()
        for name in ('readlink', 'env'):
            (binary / name).symlink_to(shutil.which(name))
        # Session activation commands resolve to a recorder, never the host.
        recorder = f'''#!{sys.executable}
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
base = pathlib.Path(os.environ['FIXTURE'])
with (base / 'calls').open('a') as stream:
    stream.write(json.dumps([name, args, dict(os.environ)]) + '\\n')
if name == 'systemctl' and args == ['--user', '--wait', 'start', 'lili.service']:
    (base / 'launched').write_text((base / 'manager').read_text())
if name == 'cat':
    print('fixture-session-token')
if name == 'systemctl' and 'is-active' in args:
    sys.exit(1)
if name in ('systemctl', 'dbus-update-activation-environment', 'limma-session-import-environment'):
    path = base / ('dbus' if name.startswith('dbus') else 'manager')
    state = json.loads(path.read_text()) if path.exists() else {{}}
    if name == 'limma-session-import-environment' or '--all' in args:
        state.update(os.environ)
    elif 'unset-environment' in args:
        for key in args[args.index('unset-environment') + 1:]:
            state.pop(key, None)
    else:
        for arg in args:
            if '=' in arg:
                key, value = arg.split('=', 1)
                state[key] = value
    path.write_text(json.dumps(state))
    # dbus-broker forwards UpdateActivationEnvironment to SetEnvironment.
    if name == 'dbus-update-activation-environment':
        manager_path = base / 'manager'
        manager = json.loads(manager_path.read_text()) if manager_path.exists() else {{}}
        if '--all' in args:
            manager.update(os.environ)
        else:
            manager.update(arg.split('=', 1) for arg in args if '=' in arg)
        manager_path.write_text(json.dumps(manager))
'''
        for name in ('lili', 'systemctl', 'dbus-update-activation-environment',
                     'limma-session-import-environment', 'cat'):
            self.executable(binary / name, recorder)
        policy = self.base / 'session.sh'
        text = (PACKAGE / 'session.sh').read_text().replace(
            '/usr/lib/limma/nvidia/runtime.py environment',
            shlex.quote(str(self.runtime_dir / 'runtime.py')) + ' environment --sysfs-root ' + shlex.quote(str(self.sysfs)))
        policy.write_text(text)
        wrapper = self.base / 'wrapper'
        self.executable(wrapper, (ROOT / 'scripts/lili-session').read_text().replace(
            '$LIMMA_DATADIR/nvidia/session.sh', str(policy)))
        shutil.copyfile(ROOT / 'scripts/paths', self.base / 'paths')
        env = {'PATH': str(binary), 'HOME': str(self.base / 'home'), 'SHELL': '',
               'FIXTURE': str(self.base)}
        return wrapper, env

    def test_actual_compositor_wrapper_sources_optional_policy(self):
        self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=env, check=True, timeout=5)
        calls = [json.loads(line) for line in (self.base / 'calls').read_text().splitlines()]
        self.assertEqual([entry[0] for entry in calls], ['lili'])
        self.assertEqual({name: calls[-1][2][name] for name in NAMES},
                         dict(zip(NAMES, ('direct', 'nvidia', 'nvidia'))))
        self.assertFalse((self.runtime_dir / '__pycache__').exists())
        (self.base / 'session.sh').unlink()
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=env, check=True, timeout=5)
        last = json.loads((self.base / 'calls').read_text().splitlines()[-1])
        self.assertTrue(all(name not in last[2] for name in NAMES))

    def test_relogin_clears_manager_without_empty_dbus_broker_assignments(self):
        pci, connector = self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        (self.base / 'manager').write_text(json.dumps(dict.fromkeys(NAMES, 'stale')))
        (self.base / 'dbus').write_text(json.dumps(dict.fromkeys(NAMES, 'previous')))
        subprocess.run(['/bin/bash', str(wrapper)], env=env, check=True, timeout=5)
        first = json.loads((self.base / 'launched').read_text())
        self.assertEqual({key: first[key] for key in NAMES}, dict(zip(NAMES, ('direct', 'nvidia', 'nvidia'))))
        (connector / 'status').write_text('disconnected')
        (pci / 'driver').unlink()
        subprocess.run(['/bin/bash', str(wrapper)], env=env, check=True, timeout=5)
        calls = [json.loads(line) for line in (self.base / 'calls').read_text().splitlines()]
        imports = [entry for entry in calls if entry[0] == 'limma-session-import-environment']
        self.assertEqual(len(imports), 2)
        self.assertEqual({key: imports[0][2][key] for key in NAMES},
                         dict(zip(NAMES, ('direct', 'nvidia', 'nvidia'))))
        self.assertTrue(all(key not in imports[1][2] for key in NAMES))
        launched = json.loads((self.base / 'launched').read_text())
        self.assertTrue(all(key not in launched for key in NAMES))
        manager = json.loads((self.base / 'manager').read_text())
        dbus = json.loads((self.base / 'dbus').read_text())
        self.assertTrue(all(key not in manager for key in NAMES))
        self.assertEqual({key: dbus[key] for key in NAMES}, dict.fromkeys(NAMES, 'previous'))
        self.assertFalse(any(key.startswith('LIMMA_NVIDIA_AUTO_') for key in dbus))
        for imported in imports:
            prior = calls[calls.index(imported) - 1]
            self.assertEqual(prior[1][:2], ['--user', 'unset-environment'])
        updates = [args for name, args, _ in calls if name == 'dbus-update-activation-environment']
        self.assertEqual(updates.count(['--all']), 2)
        for args in updates:
            if args != ['--all']:
                # Logout may clear desktop variables, never send empty driver settings.
                self.assertEqual({arg for arg in args if not arg.startswith('XDG_')},
                                 {'WAYLAND_DISPLAY=', 'DISPLAY=', 'NIRI_SOCKET=',
                                  'LIMMA_SOFTWARE_RENDERING=', 'XCURSOR_THEME='})
        for name in ('WAYLAND_DISPLAY', 'DISPLAY', 'NIRI_SOCKET'):
            self.assertNotIn(name, manager)
            self.assertEqual(dbus[name], '')

    def test_profile_overrides_survive_compositor_and_manager_import(self):
        self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        overrides = dict(zip(NAMES, ('egl', 'iHD', 'mesa')))
        env.update(overrides)
        for args in (['--compositor'], []):
            subprocess.run(['/bin/bash', str(wrapper), *args], env=env, check=True, timeout=5)
        calls = [json.loads(line) for line in (self.base / 'calls').read_text().splitlines()]
        for entry in calls:
            if entry[0] in ('lili', 'limma-session-import-environment'):
                self.assertEqual({name: entry[2][name] for name in NAMES}, overrides)
        launched = json.loads((self.base / 'launched').read_text())
        self.assertEqual({name: launched[name] for name in NAMES}, overrides)
        manager = json.loads((self.base / 'manager').read_text())
        self.assertEqual({name: manager.get(name) for name in NAMES}, overrides)

    def test_logout_drops_automatic_settings_but_keeps_profile_values(self):
        self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        env.update(LIBVA_DRIVER_NAME='nvidia', NVD_BACKEND='')
        subprocess.run(['/bin/bash', str(wrapper)], env=env, check=True, timeout=5)
        launched = json.loads((self.base / 'launched').read_text())
        self.assertEqual(launched['__GLX_VENDOR_LIBRARY_NAME'], 'nvidia')
        manager = json.loads((self.base / 'manager').read_text())
        self.assertNotIn('__GLX_VENDOR_LIBRARY_NAME', manager)
        self.assertFalse(any(key.startswith('LIMMA_NVIDIA_AUTO_') for key in manager))
        self.assertEqual(manager.get('LIBVA_DRIVER_NAME'), 'nvidia')
        self.assertEqual(manager.get('NVD_BACKEND'), '')
        dbus = json.loads((self.base / 'dbus').read_text())
        self.assertNotIn('__GLX_VENDOR_LIBRARY_NAME', dbus)
        self.assertFalse(any(key.startswith('LIMMA_NVIDIA_AUTO_') for key in dbus))
        self.assertEqual(dbus.get('LIBVA_DRIVER_NAME'), 'nvidia')
        self.assertEqual(dbus.get('NVD_BACKEND'), '')

    def test_inherited_policy_refreshes_but_changed_profile_value_survives(self):
        _, connector = self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=env, check=True, timeout=5)
        last = json.loads((self.base / 'calls').read_text().splitlines()[-1])
        inherited = last[2]
        inherited['LIBVA_DRIVER_NAME'] = 'iHD'
        (connector / 'enabled').write_text('disabled')
        subprocess.run(['/bin/bash', str(wrapper), '--compositor'], env=inherited, check=True, timeout=5)
        last = json.loads((self.base / 'calls').read_text().splitlines()[-1])[2]
        self.assertEqual(last['LIBVA_DRIVER_NAME'], 'iHD')
        self.assertNotIn('__GLX_VENDOR_LIBRARY_NAME', last)
        self.assertNotIn('LIMMA_NVIDIA_AUTO_LIBVA_DRIVER_NAME', last)
        self.assertEqual(last['NVD_BACKEND'], 'direct')

    def test_login_profile_runs_before_automatic_graphics_policy(self):
        self.gpu(0, active=True)
        wrapper, env = self.session_fixture()
        binary = Path(env['PATH'])
        self.executable(binary / 'bash', '#!/bin/bash\nexec /bin/bash "$@"\n')
        self.executable(binary / 'grep', '#!/bin/bash\nexec /usr/bin/grep "$@"\n')
        profile = binary / 'profile-shell'
        self.executable(profile, '''#!/bin/bash
set -eu
[[ ! -v LIMMA_NVIDIA_AUTO_LIBVA_DRIVER_NAME ]]
export LIBVA_DRIVER_NAME=nvidia
exec /bin/bash -c "$2"
''')
        shells = self.base / 'shells'
        shells.write_text(str(profile) + '\n')
        wrapper.write_text(wrapper.read_text().replace('/etc/shells', str(shells)))
        env['SHELL'] = str(profile)
        subprocess.run(['/bin/bash', str(wrapper)], env=env, check=True, timeout=5)
        launched = json.loads((self.base / 'launched').read_text())
        self.assertEqual(launched['LIBVA_DRIVER_NAME'], 'nvidia')
        self.assertNotIn('LIMMA_NVIDIA_AUTO_LIBVA_DRIVER_NAME', launched)

if __name__ == '__main__':
    unittest.main()
