#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify login-time file associations without using the account's desktop files."""
import configparser
import os
from pathlib import Path
import select
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/session-apps.py'
WRAPPER = (ROOT / 'scripts/lili-session').read_text()
SETUP = WRAPPER[WRAPPER.index('limma_session_environment()'):WRAPPER.index('limma_nvidia_session_policy()')]
BUS_FILE = 'org.freedesktop.FileManager1.service'


class SessionApps(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / 'personal'
        self.apps = self.root / 'system data/applications'
        self.runtime = self.root / 'runtime'
        self.layer = self.runtime / 'limma-applications'
        for directory in (self.config, self.apps, self.runtime, self.root / 'data/applications'):
            directory.mkdir(parents=True)
        self.env = dict(PATH='/usr/bin', HOME=temp.name, LC_ALL='C', XDG_RUNTIME_DIR=str(self.runtime),
                        XDG_CONFIG_HOME=str(self.config), XDG_DATA_HOME=str(self.root / 'data'),
                        XDG_DATA_DIRS=str(self.apps.parent), XDG_CONFIG_DIRS='/fixture/custom',
                        LIMMA_DATADIR='/fixture/limma', LIMMA_LIBEXECDIR=str(HELPER.parent))
        self.entry('luciole-chooser', 'NoDisplay=true\n')
        self.entry('other.luciole', 'Exec=other\n')
        self.entry('vendor.luciole')

    def entry(self, name, extra=''):
        (self.apps / f'{name}.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Files\nExec=luciole %F\n'
            'MimeType=inode/directory;application/zip;text/html;application/x-tar;\n' + extra)

    def setup_session(self):
        output = subprocess.check_output(
            ['/bin/bash', '-c', SETUP + '''
limma_session_environment
limma_session_environment
printf '%s\\n' "$LIMMA_FILE_MANAGER_ID" "$XDG_CONFIG_DIRS"
'''], env=self.env, text=True)
        return output.splitlines()

    def test_default_file_manager_uses_installed_id(self):
        (self.root / 'bin').mkdir()
        (self.root / 'bin/luciole').symlink_to('/usr/bin/true')
        self.env['PATH'] = str(self.root / 'bin') + ':/usr/bin'
        manager, dirs = self.setup_session()
        self.assertEqual(manager, 'vendor.luciole')
        self.assertEqual(dirs.split(':'), [str(self.root / '.local/state/limma/defaults'), str(self.layer),
                                         '/fixture/limma/xdg', '/fixture/custom'])
        config = configparser.ConfigParser()
        config.read(self.layer / 'mimeapps.list')
        self.assertEqual(dict(config['Default Applications']),
                         {mime: 'vendor.luciole.desktop' for mime in
                          ('inode/directory', 'application/zip', 'application/x-tar')})
        self.assertFalse((self.config / 'mimeapps.list').exists())

        def folder_handler():
            result = subprocess.check_output(['gio', 'mime', 'inode/directory'], text=True,
                                             env=dict(self.env, XDG_CONFIG_DIRS=dirs))
            return result.splitlines()[0].split()[-1]

        self.assertEqual(folder_handler(), 'vendor.luciole.desktop')
        self.entry('personal')
        saved = '[Default Applications]\ninode/directory=personal.desktop;\n'
        personal = self.config / 'mimeapps.list'
        personal.write_text(saved)
        self.setup_session()
        self.assertEqual(folder_handler(), 'personal.desktop')
        subprocess.run(['python3', '-I', HELPER, '--clear'], env=self.env, check=True)
        self.assertFalse(self.layer.exists())
        self.assertEqual(personal.read_text(), saved)

    def test_hidden_override_blocks_lower_priority_entry(self):
        (self.root / 'data/applications/vendor.luciole.desktop').write_text('[Desktop Entry]\nHidden=true\n')
        manager, dirs = self.setup_session()
        self.assertFalse(manager)
        self.assertNotIn(str(self.layer), dirs)
        self.assertFalse(self.layer.exists())

    def test_no_runtime_means_no_writes(self):
        del self.env['XDG_RUNTIME_DIR']
        self.assertFalse(self.setup_session()[0])
        self.assertFalse((self.config / 'mimeapps.list').exists())

    def test_runtime_link_is_ignored(self):
        self.layer.symlink_to(self.config)
        self.assertFalse(self.setup_session()[0])
        self.assertFalse((self.config / 'mimeapps.list').exists())

    def activation_fixture(self):
        self.runtime.chmod(0o700)
        self.login_fixture()
        binaries = self.root / 'bin'
        for name in ('luciole', 'other'):
            binary = binaries / name
            binary.write_text('#!/bin/sh\nexit 1\n')
            binary.chmod(0o700)
        self.entry('personal', 'Exec=other %F\n')
        self.services = self.apps.parent / 'dbus-1/services'
        self.services.mkdir(parents=True)
        for name, binary in (('vendor.' + BUS_FILE, 'luciole'), (BUS_FILE, 'other')):
            (self.services / name).write_text(
                '[D-BUS Service]\nName=org.freedesktop.FileManager1\n'
                f'Exec="{binaries / binary}" --service\n')
        self.override = self.runtime / 'dbus-1/services' / BUS_FILE
        self.override.parent.mkdir(parents=True)
        self.reloads = self.root / 'reloads'
        _, dirs = self.setup_session()
        self.env.update(XDG_CONFIG_DIRS=dirs, XDG_CURRENT_DESKTOP='limma',
                        DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent')

    def run_apps(self, action, **extra):
        subprocess.run(['python3', '-IB', HELPER, action], env=dict(self.env, **extra),
                       check=True, timeout=5)

    def test_ambiguous_folder_activation_follows_the_session_preference(self):
        self.activation_fixture()
        self.run_apps('--bind')
        self.assertTrue(self.override.samefile(self.services / ('vendor.' + BUS_FILE)))
        self.run_apps('--clear')
        self.assertFalse(self.override.is_symlink())
        self.assertFalse(self.layer.exists())
        personal = self.config / 'mimeapps.list'
        saved = '[Default Applications]\ninode/directory=personal.desktop;\n'
        personal.write_text(saved)
        self.setup_session()
        self.run_apps('--bind')
        self.assertTrue(self.override.samefile(self.services / BUS_FILE))
        self.override.unlink()
        self.override.write_text('user replacement\n')
        self.run_apps('--clear')
        self.assertEqual(self.override.read_text(), 'user replacement\n')
        self.assertEqual(personal.read_text(), saved)
        self.assertEqual(len(self.reloads.read_text().splitlines()), 3)

    def test_explicit_service_and_unambiguous_providers_are_untouched(self):
        self.activation_fixture()
        self.override.symlink_to(self.services / BUS_FILE)
        self.run_apps('--bind')
        self.assertEqual(self.override.readlink(), self.services / BUS_FILE)
        self.override.unlink()
        user = self.root / 'data/dbus-1/services/custom.service'
        user.parent.mkdir(parents=True)
        user.symlink_to(self.services / BUS_FILE)
        self.run_apps('--bind')
        self.assertFalse(self.override.is_symlink())
        user.unlink()
        (self.services / BUS_FILE).write_text('[D-BUS Service]\nName=other\nExec=other\n')
        self.run_apps('--bind')
        self.assertFalse(self.override.is_symlink())
        self.assertFalse(self.reloads.exists())

    def test_activation_is_confined_to_the_session(self):
        self.activation_fixture()
        self.run_apps('--bind', XDG_CURRENT_DESKTOP='other')
        self.run_apps('--bind', DBUS_SESSION_BUS_ADDRESS='')
        self.override.parent.rmdir()
        self.override.parent.symlink_to(self.config)
        self.run_apps('--bind')
        self.assertFalse(self.override.is_symlink())
        self.assertFalse(self.reloads.exists())
        self.override.parent.unlink()
        self.run_apps('--bind', RELOAD_STATUS='1')
        self.assertFalse(self.override.is_symlink())
        self.assertTrue(self.reloads.exists())
        self.run_apps('--clear')
        self.assertFalse(self.layer.exists())

    def test_other_sessions_keep_their_folder_handler_without_importing_defaults(self):
        self.activation_fixture()
        self.run_apps('--clear')
        self.env.update(XDG_CURRENT_DESKTOP='other', XDG_CONFIG_DIRS='/fixture/custom')
        personal = self.config / 'mimeapps.list'
        saved = '[Default Applications]\ninode/directory=personal.desktop;\n'
        personal.write_text(saved)
        self.run_apps('--preserve')
        self.assertTrue(self.override.samefile(self.services / BUS_FILE))
        self.assertFalse(self.layer.exists())
        self.assertEqual(personal.read_text(), saved)
        self.run_apps('--release')
        self.assertFalse(self.override.is_symlink())
        self.assertEqual(list(self.runtime.iterdir()), [self.runtime / 'dbus-1'])
        self.assertEqual(len(self.reloads.read_text().splitlines()), 2)

    def test_preserving_the_host_does_not_claim_personal_or_session_activation(self):
        self.activation_fixture()
        for desktop in ('', 'limma', 'other:limma'):
            self.run_apps('--preserve', XDG_CURRENT_DESKTOP=desktop)
            self.assertFalse(self.override.is_symlink())
        self.run_apps('--bind')
        self.run_apps('--release')
        self.assertTrue(self.override.samefile(self.services / ('vendor.' + BUS_FILE)))
        self.run_apps('--clear')
        self.override.symlink_to(self.services / BUS_FILE)
        self.run_apps('--preserve', XDG_CURRENT_DESKTOP='other')
        self.run_apps('--release')
        self.assertEqual(self.override.readlink(), self.services / BUS_FILE)
        self.assertFalse(self.layer.exists())

    def test_host_without_a_conflict_needs_no_runtime_files(self):
        self.activation_fixture()
        self.run_apps('--clear')
        self.override.parent.rmdir()
        (self.services / ('vendor.' + BUS_FILE)).unlink()
        self.run_apps('--preserve', XDG_CURRENT_DESKTOP='other')
        self.assertFalse(self.override.parent.exists())
        self.assertFalse((self.runtime / 'limma-folder-handler').exists())
        self.assertFalse(self.reloads.exists())

    def test_disconnected_bus_does_not_leave_session_defaults(self):
        self.activation_fixture()
        self.run_apps('--bind')
        self.assertTrue(self.override.is_symlink())
        self.run_apps('--clear', RELOAD_STATUS='1')
        self.assertFalse(self.override.is_symlink())
        self.assertFalse(self.layer.exists())

    def test_compositor_service_clears_activation_after_failure(self):
        unit = (ROOT / 'systemd/lili.service').read_text()
        self.assertRegex(unit, r'(?m)^ExecStopPost=.*session-apps\.py --clear$')
        start = WRAPPER[WRAPPER.index('start_compositor()'):WRAPPER.index('exec lili --session')]
        self.assertIn('session-apps.py" --bind', start)

    def login_fixture(self):
        wrapper = self.root / 'lili-session'
        wrapper.write_text(WRAPPER)
        (self.root / 'paths').write_text(':\n')
        scripts = self.root / 'bin'
        scripts.mkdir()
        for name, body in {
            'systemctl': '''
if [[ $* == "--user -q is-active "* ]]; then
    shift 3
    for unit; do
        [[ $unit == "$ACTIVE_UNIT" ]] && exit 0
    done
    exit 3
fi
echo "unit $*" >> "$HOME/calls"
if [[ $* == "--user --wait start lili.service" ]]; then exit "$START_STATUS"; fi
''',
            'systemd-cat': 'cat >/dev/null',
            'dbus-send': '''
[[ $* == *org.freedesktop.DBus.ReloadConfig ]] || exit 2
echo "$*" >> "$HOME/reloads"
exit "${RELOAD_STATUS:-0}"
''',
            'limma-session-import-environment': 'echo "import $LIMMA_FILE_MANAGER_ID" >> "$HOME/calls"',
            'dbus-update-activation-environment': 'echo "bus $* ${LIMMA_FILE_MANAGER_ID-unset}" >> "$HOME/calls"',
        }.items():
            binary = scripts / name
            binary.write_text('#!/bin/bash\n' + body + '\n')
            binary.chmod(0o755)
        self.env.update(PATH=f'{scripts}:/usr/bin', SHELL='/bin/false')
        return wrapper

    def test_rejected_login_preserves_the_active_session(self):
        wrapper = self.login_fixture()
        for unit in ('graphical-session.target', 'niri.service', 'lili.service'):
            with self.subTest(unit=unit):
                original = self.layer / 'mimeapps.list'
                if unit == 'lili.service':
                    self.layer.mkdir(exist_ok=True)
                    original.write_text('Active session\n')
                env = dict(self.env, ACTIVE_UNIT=unit, START_STATUS='0')
                result = subprocess.run(['/bin/bash', wrapper, '-l'], env=env, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertFalse((self.root / 'calls').exists())
                if unit == 'lili.service':
                    self.assertEqual(original.read_text(), 'Active session\n')
                else:
                    self.assertFalse(self.layer.exists())

    def test_only_manual_console_starts_explain_login_failures(self):
        wrapper = self.login_fixture()
        busy = 'Sign out of the current graphical session before starting LIMMA.'
        active = 'graphical-session.target'
        for session, marker, unit, status, expected in (
            ('tty', '', active, 0, busy),
            ('tty', '', '', 9, 'journalctl --user -b -u lili.service'),
            ('tty', '', '', 0, ''),
            ('wayland', '', active, 0, ''),
            ('wayland', '', '', 9, ''),
            ('tty', 'handoff', active, 0, ''),
        ):
            with self.subTest(session=session, marker=marker, unit=unit, status=status):
                env = dict(self.env, XDG_SESSION_TYPE=session, LIMMA_LOGIN_HANDOFF=marker,
                           ACTIVE_UNIT=unit, START_STATUS=str(status))
                master, slave = os.openpty()
                try:
                    result = subprocess.run(['/bin/bash', wrapper, '-l'], env=env,
                                            stdin=slave, stdout=slave, stderr=slave, timeout=5)
                    output = os.read(master, 4096).decode() if select.select([master], [], [], 0)[0] else ''
                finally:
                    os.close(slave)
                    os.close(master)
                self.assertEqual(result.returncode, 1 if unit else status)
                if expected:
                    self.assertEqual(len(output.splitlines()), 1)
                    self.assertIn(expected, output)
                else:
                    self.assertEqual(output, '')

    def test_session_defaults_are_removed_after_logout_or_start_failure(self):
        wrapper = self.login_fixture()
        for status in (0, 9):
            with self.subTest(status=status):
                calls = self.root / 'calls'
                calls.write_text('')
                env = dict(self.env, START_STATUS=str(status))
                result = subprocess.run(['/bin/bash', wrapper, '-l'], env=env, timeout=5)
                self.assertEqual(result.returncode, status)
                events = calls.read_text().splitlines()
                self.assertIn('import vendor.luciole', events)
                self.assertIn('bus --all unset', events)
                self.assertIn('unit --user unset-environment LIMMA_FILE_MANAGER_ID', events)
                self.assertIn('unit --user set-environment XDG_CONFIG_DIRS=/fixture/custom', events)
                self.assertFalse(self.layer.exists())
                self.assertFalse((self.config / 'mimeapps.list').exists())


if __name__ == '__main__':
    unittest.main()
