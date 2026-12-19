#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage the desktop packages separately and check the installed paths."""
import configparser
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import tomllib

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ('session', 'shell', 'store', 'notes', 'login', 'sudo-key')


class InstallPathTests(unittest.TestCase):
    def test_service_and_helper_share_the_selected_state_directory(self):
        for directory in ('/var/opt/limma', '/var/lib/limma/current'):
            with self.subTest(directory=directory):
                def render(source):
                    return subprocess.check_output(
                        ['python3', 'scripts/render-paths', '--localstatedir', directory, '--text', source],
                        cwd=ROOT, text=True)

                settings = directory + '/charge-limits.json'
                self.assertIn(f"STATE = Path('{settings}')", render('scripts/limma-charge-limit'))
                self.assertIn('ConditionPathExists=' + settings, render('systemd/limma-charge-limit.service'))
                self.assertIn(directory + '/shell-generations', render('scripts/limma_shell_tree.py'))
                self.assertIn('/var/lib/limma-greeter/', render('systemd/limma-greeter-wallpaper.path'))

    def test_incomplete_staging_commands_leave_the_target_empty(self):
        with tempfile.TemporaryDirectory(prefix='limma stage ') as destination:
            for args, diagnostic in [
                (['--install', destination], '--component'),
                (['--source', destination, '--component', 'session'], '--install'),
                (['--install', destination, '--component', 'notes', '--prefix', 'relative'], 'PREFIX'),
            ]:
                with self.subTest(args=args):
                    result = subprocess.run(['python3', 'scripts/render-paths', *args], cwd=ROOT,
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(diagnostic, result.stderr.splitlines()[-1])
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertEqual(list(Path(destination).iterdir()), [])

    def test_cli_tracks_changes_to_install_paths_between_builds(self):
        with tempfile.TemporaryDirectory(prefix='limma build ') as directory:
            work = Path(directory)
            target = work / 'cargo target'
            cargo = work / 'cargo'
            cargo.write_text("""#!/bin/sh
set -eu
mkdir -p "$CARGO_TARGET_DIR/release"
printf '%s\\n' "$LIMMA_DATADIR" "$LIMMA_LIBEXECDIR" > "$CARGO_TARGET_DIR/release/limma"
echo "$LIMMA_PREFIX" >> "$CARGO_TARGET_DIR/builds"
""")
            cargo.chmod(0o755)
            # Build hosts may only provide the versioned Python command.
            unversioned = work / 'python'
            unversioned.write_text('#!/bin/sh\nexit 127\n')
            unversioned.chmod(0o755)
            environment = dict(os.environ, PATH=str(work) + os.pathsep + os.environ['PATH'])
            for key in ('LIMMA_PREFIX', 'LIMMA_DATADIR', 'LIMMA_LIBEXECDIR', 'DATADIR', 'LIBEXECDIR'):
                environment.pop(key, None)

            def build(prefix, *options):
                subprocess.run(['make', '-j1', '--no-print-directory', 'check-core-build',
                                f'CARGO_TARGET_DIR={target}', f'PREFIX={prefix}', *options],
                               cwd=ROOT, env=environment, check=True, stdout=subprocess.DEVNULL)
                return (target / 'release/limma').read_text().splitlines()

            defaults = ['/usr/share/limma', '/usr/libexec/limma']
            self.assertEqual(build('/usr'), defaults)
            self.assertEqual(build('/usr'), defaults)
            self.assertEqual(build('/opt/limma'), ['/opt/limma/share/limma', '/opt/limma/libexec/limma'])
            self.assertEqual(build('/opt/limma', 'LIBEXECDIR=/opt/helpers'),
                             ['/opt/limma/share/limma', '/opt/helpers'])
            self.assertEqual(build('/usr'), defaults)
            self.assertEqual((target / 'builds').read_text().splitlines(),
                             ['/usr', '/opt/limma', '/opt/limma', '/usr'])

    def test_shader_compiler_accepts_a_command_or_path_and_explains_missing_tools(self):
        with tempfile.TemporaryDirectory(prefix='limma shaders ') as directory:
            work = Path(directory)
            (work / 'crates').mkdir()
            (work / 'scripts').mkdir()
            shutil.copyfile(ROOT / 'scripts/build-shell-shaders', work / 'scripts/build-shell-shaders')
            (work / 'shell/shaders').mkdir(parents=True)
            (work / 'shell/shaders/sample.frag').write_text('shader')
            output = Path('.cache/shell-shaders/sample.frag.qsb')
            compiler = work / 'tools/custom-qsb'
            compiler.parent.mkdir()
            compiler.write_text("""#!/usr/bin/env python3
from pathlib import Path
import sys
Path(sys.argv[sys.argv.index('-o') + 1]).write_text('compiled')
""")
            compiler.chmod(0o755)
            env = dict(os.environ, PATH=str(compiler.parent) + os.pathsep + os.environ['PATH'])
            env.pop('LIMMA_SHELL_SHADER_DIR', None)

            def build(target, tool):
                return subprocess.run(['make', '-j1', '-B', '-f', ROOT / 'Makefile', target, f'QSB={tool}'],
                                      cwd=work, env=env, text=True, capture_output=True, timeout=10)

            for target in (output, 'shell-shaders'):
                for tool in (compiler.name, compiler):
                    with self.subTest(target=target, tool=tool):
                        result = build(target, tool)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual((work / output).read_text(), 'compiled')
                        (work / output).unlink()
                missing = work / 'missing-qsb'
                result = build(target, missing)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(missing), result.stderr)
                self.assertIn('QSB', result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_moving_desktop_preserves_the_host_python(self):
        with tempfile.TemporaryDirectory(prefix='limma prefix ') as directory:
            stage = Path(directory)
            prefix = stage / 'opt/limma'
            environment = os.environ.copy()
            environment.pop('LIMMA_PYTHON', None)
            for override in (None, '/opt/tools/bin/python3'):
                with self.subTest(override=override):
                    command = ['make', '-j1', '--no-print-directory', 'install-session',
                               'install-store', 'install-notes', f'DESTDIR={stage}', 'PREFIX=/opt/limma']
                    if override:
                        command.append('LIMMA_PYTHON=' + override)
                    subprocess.run(command, cwd=ROOT, env=environment, check=True, stdout=subprocess.DEVNULL)
                    interpreter = override or '/usr/bin/python3'
                    for executable, flags in (('limma-session-wallpaper', ' -IB'),
                                              ('limma-programs', ' -IB'), ('limma-update', ' -IB')):
                        script = prefix / 'bin' / executable
                        self.assertEqual(script.read_text().splitlines()[0], '#!' + interpreter + flags)
                    notes = prefix / 'libexec/limma/notes-backend'
                    self.assertEqual(notes.read_text().splitlines()[0], '#!' + interpreter + ' -B')
                    units = prefix / 'lib/systemd/user'
                    self.assertIn(interpreter + ' -IB /opt/limma/libexec/limma/notes-backend remind',
                                  (units / 'limma-calendar-reminders.service').read_text())
                    self.assertIn(interpreter + ' -IB /opt/limma/libexec/limma/session-cursor.py restore',
                                  (units / 'lili.service').read_text())
                    handler = (units / 'limma-folder-handler.service').read_text()
                    for directive, action in [('ExecStart', '--preserve'), ('ExecStopPost', '--release')]:
                        self.assertIn(f'{directive}={interpreter} -IB /opt/limma/libexec/limma/session-apps.py {action}',
                                      handler)


class StageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='limma stage ')
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        cls.owners = {}
        for component in COMPONENTS:
            stage = cls.work / component
            sentinel = stage / 'usr/share/limma/foreign.conf'
            sentinel.parent.mkdir(parents=True)
            sentinel.write_text('@LIMMA_BINDIR@')
            subprocess.run(['make', '-j1', '--no-print-directory', 'install-' + component,
                            f'DESTDIR={stage}', 'PREFIX=/usr'], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)
            if sentinel.read_text() != '@LIMMA_BINDIR@':
                raise AssertionError('Installation rewrote an unrelated file')
            sentinel.unlink()
            for path in stage.rglob('*'):
                if not (path.is_file() or path.is_symlink()):
                    continue
                name = '/' + path.relative_to(stage).as_posix()
                if name in cls.owners:
                    raise AssertionError(f'{name} is owned by both {cls.owners[name]} and {component}')
                cls.owners[name] = component

    def installed(self, component, name):
        self.assertEqual(self.owners.get(name), component, name)
        return self.work / component / name.lstrip('/')

    def test_build_path_with_spaces(self):
        build = self.work / 'capture build'
        subprocess.run(['make', '-j1', '--no-print-directory', 'build-capture',
                        f'CAPTURE_BUILD={build}'], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        self.assertTrue(os.access(build / 'limma-capture-recorder', os.X_OK))
        self.assertEqual((build / 'dmabuf.py').read_bytes(), (ROOT / 'capture/dmabuf.py').read_bytes())

    def test_session_entry(self):
        entry = self.installed('session', '/usr/share/wayland-sessions/lili.desktop')
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.read(entry)
        fields = desktop['Desktop Entry']
        self.assertEqual(fields['Name'], 'LIMMA')
        self.assertEqual(fields['DesktopNames'], 'limma')
        self.assertEqual(fields['Exec'], 'lili-session')
        unit = self.installed('session', '/usr/lib/systemd/user/lili.service')
        self.installed('session', '/usr/lib/systemd/user/limma-shutdown.target')
        self.assertIn('ExecStart=/usr/bin/lili-session --compositor', unit.read_text())
        self.installed('session', '/usr/bin/lili-session')
        self.installed('session', '/usr/share/limma/xdg/mimeapps.list')
        self.installed('session', '/usr/share/limma/niri/sudo-key.kdl')

    def test_folder_service_only_runs_for_conflicting_providers_in_other_sessions(self):
        units = '/usr/lib/systemd/user/'
        drop_in = self.installed('session', units + 'graphical-session-pre.target.d/limma-folder-handler.conf')
        self.assertIn('Wants=limma-folder-handler.service', drop_in.read_text().splitlines())
        service = self.installed('session', units + 'limma-folder-handler.service').read_text().splitlines()
        for line in ('Before=graphical-session-pre.target', 'PartOf=graphical-session.target',
                     'ConditionEnvironment=!XDG_CURRENT_DESKTOP=limma',
                     'ConditionPathExists=/usr/share/dbus-1/services/org.freedesktop.FileManager1.service',
                     'ConditionPathExistsGlob=/usr/share/dbus-1/services/*luciole*FileManager1.service',
                     'Type=oneshot', 'RemainAfterExit=yes'):
            self.assertIn(line, service)

    def test_isolated_helpers_disable_bytecode_in_package_directories(self):
        for path in ('/usr/bin/limma-shell', '/usr/bin/limma-shell-health',
                     '/usr/bin/limma-settings-wallpaper', '/usr/libexec/limma/limma-wifi-password',
                     '/usr/lib/limma/limma-wifi-recover'):
            with self.subTest(path=path):
                script = self.installed('shell', path)
                self.assertEqual(script.read_text().splitlines()[0], '#!/usr/bin/python3 -IB')

    def test_only_direct_installs_publish_the_shell(self):
        manager = self.installed('shell', '/usr/bin/limma-shell-generations')
        self.assertTrue(os.access(manager, os.X_OK))
        for destination in ('', str(self.work / 'staging')):
            commands = subprocess.check_output(
                ['make', '--no-print-directory', '-n', '-j1', 'install-shell',
                 'PREFIX=/opt/limma', f'DESTDIR={destination}'],
                cwd=ROOT, text=True)
            self.assertEqual(commands.count('limma-shell-generations'), 0 if destination else 1)
            if not destination:
                self.assertIn('"/usr/bin/python3" -IB "/opt/limma/bin/limma-shell-generations" install',
                              commands.splitlines()[-1])

    def test_runtime(self):
        for name in ('limma-lock', 'limma-report', 'limma-settings-about', 'limma-settings-apps'):
            command = self.installed('shell', '/usr/bin/' + name)
            self.assertEqual(command.read_text().splitlines()[0], '#!/usr/bin/python3 -B')
        autostart = self.installed('shell', '/usr/bin/limma-autostart')
        self.assertTrue(os.access(autostart, os.X_OK))
        binary = self.installed('shell', '/usr/bin/limma')
        help_text = subprocess.check_output([binary, '--help'], text=True, env=dict(os.environ, LC_ALL='C'))
        self.assertIn('Usage: limma', help_text)
        self.installed('shell', '/usr/share/limma/shell/Platform.qml')
        self.installed('shell', '/usr/libexec/limma/limma_paths.py')
        paths = self.installed('shell', '/usr/libexec/limma/paths')
        self.assertIn('LIMMA_QS=/usr/lib/limma/qs', paths.read_text())
        self.installed('shell', '/usr/share/limma/shell/LIMMA/Sudo/liblimmasudoplugin.so')
        self.installed('shell', '/usr/lib/qt6/qml/LIMMA/I18n/liblimmai18nplugin.so')
        self.installed('shell', '/usr/share/limma/shell/shaders/dock.frag.qsb')
        self.installed('shell', '/usr/share/limma/themes/catalog.json')
        self.installed('shell', '/usr/bin/limma-sudo')
        for name in ('limma-welcome', 'limma-report'):
            self.installed('shell', f'/usr/share/limma/desktop/applications/{name}.desktop')
            self.assertNotIn(f'/usr/share/applications/{name}.desktop', self.owners)
            self.installed('shell', f'/usr/share/icons/hicolor/scalable/apps/{name}.svg')

    def test_apps(self):
        for component, category in (('store', 'System'), ('notes', 'Office')):
            name = 'limma-' + component
            path = self.installed(component, f'/usr/share/applications/{name}.desktop')
            desktop = configparser.ConfigParser(interpolation=None)
            desktop.read(path)
            fields = desktop['Desktop Entry']
            self.assertEqual(fields['Name'], 'LIMMA ' + component.title())
            self.assertEqual(fields['Exec'], name)
            self.assertEqual(fields['Icon'], name)
            self.assertEqual(fields['Categories'], category + ';')
            self.installed(component, '/usr/bin/' + name)
            self.installed(component, f'/usr/share/{name}/ui/shell.qml')
            self.installed(component, f'/usr/share/icons/hicolor/scalable/apps/{name}.svg')
        self.installed('store', '/usr/libexec/limma/update-manager-backend')
        self.installed('notes', '/usr/libexec/limma/notes-backend')
        self.installed('notes', '/usr/lib/systemd/user/lili.service.d/notes.conf')

    def test_login_is_separate(self):
        unit = self.installed('login', '/usr/lib/systemd/system/limma-login.service')
        config = self.installed('login', '/usr/share/limma/greetd/config.toml')
        self.assertIn('ExecStart=/usr/bin/greetd --config /usr/share/limma/greetd/config.toml',
                      unit.read_text())
        self.assertIn('Alias=display-manager.service', unit.read_text())
        self.assertNotIn('/usr/lib/systemd/system/display-manager.service', self.owners)
        self.assertFalse(any('/greetd.service.d/' in path for path in self.owners))
        settings = tomllib.loads(config.read_text())
        self.assertEqual(settings['general']['service'], 'limma-greetd')
        self.assertEqual(settings['terminal'], {'vt': 'next', 'switch': True})
        self.assertNotIn('Conflicts=', unit.read_text())
        self.assertFalse(any('/greetd/data/wayland-sessions/' in name for name in self.owners))
        self.assertEqual(settings['default_session']['command'], 'limma-greeter-compositor')
        self.installed('login', '/usr/bin/limma-greeter-provision')
        self.installed('login', '/usr/bin/limma-text-session')
        self.installed('login', '/usr/lib/pam.d/limma-greetd')
        auth = self.installed('login', '/usr/lib/pam.d/limma-greetd-auth').read_text()
        self.assertIn('system-local-login', auth)
        self.assertNotIn('expose_authtok', auth)

    def test_login_restart_waits_only_for_the_previous_greeter(self):
        unit = self.installed('login', '/usr/lib/systemd/system/limma-login.service')
        helper = self.installed('login', '/usr/libexec/limma/limma-login-wait')
        self.assertIn('ExecStopPost=-/usr/bin/timeout 3s /usr/libexec/limma/limma-login-wait',
                      unit.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / 'loginctl'
            log = Path(tmp) / 'calls'
            stub.write_text("""#!/bin/bash
case "$*" in
    *"show-user greeter")
        echo user >> "$LOG"
        [[ $MODE != absent ]] || exit 1
        echo '5 7' ;;
    *"show-session 5 7")
        echo session >> "$LOG"
        echo systemd-user
        if [[ $MODE == closing && ! -e $LOG.done ]]; then
            touch "$LOG.done"
            echo limma-greetd
        else
            echo unrelated
        fi ;;
    *) echo unexpected >> "$LOG"; exit 1 ;;
esac
""")
            stub.chmod(0o755)
            for mode, expected in (('closing', 'user session user session'),
                                   ('other', 'user session'), ('absent', 'user')):
                with self.subTest(mode=mode):
                    log.write_text('')
                    subprocess.run([helper], check=True, timeout=3,
                                   env={'PATH': tmp + ':/usr/bin', 'MODE': mode, 'LOG': str(log)})
                    self.assertEqual(log.read_text().split(), expected.split())

    def test_lock_authentication_file(self):
        service = self.installed('shell', '/etc/pam.d/limma-lock')
        self.assertEqual(service.read_bytes(),
                         (ROOT / 'packaging/limma-desktop/limma-lock.pam').read_bytes())
        self.assertEqual(service.stat().st_mode & 0o777, 0o644)

    def test_sudo_build_tracks_the_private_shell_executable(self):
        # Observe recursive builds without replacing the binaries staged above.
        def requested_builds(executable):
            return subprocess.check_output(
                ['make', '-j1', '--no-print-directory', 'check-sudo-build', 'MAKE=echo',
                 'PREFIX=/usr', f'LIMMA_QS={executable}'], cwd=ROOT, text=True).splitlines()

        self.assertEqual(requested_builds('/usr/lib/limma/qs'), [])
        self.assertEqual(requested_builds('/opt/tools/limma/qs'), ['build-sudo'])

    def test_reinstall_replaces_read_only_files_without_changing_linked_copies(self):
        stage = self.work / 'repeat'
        selector = stage / 'etc/sudoers.d/20-limma-pam'
        selector.parent.mkdir(parents=True)
        original = stage / 'previous'
        original.write_bytes(b'previous contents')
        original.chmod(0o440)
        selector.hardlink_to(original)
        expected = self.installed('sudo-key', '/etc/sudoers.d/20-limma-pam')
        for _ in range(2):
            subprocess.run(['make', '-j1', '--no-print-directory', 'install-sudo-key',
                            f'DESTDIR={stage}', 'PREFIX=/usr'], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)
            self.assertEqual(selector.read_bytes(), expected.read_bytes())
            self.assertEqual(selector.stat().st_mode & 0o777, 0o440)
            self.assertEqual(original.read_bytes(), b'previous contents')
            self.assertEqual(original.stat().st_mode & 0o777, 0o440)
            self.assertEqual(list(selector.parent.iterdir()), [selector])

    def test_optional_sudo_service(self):
        self.installed('sudo-key', '/usr/libexec/limma/limma-sudo-broker')
        self.installed('sudo-key', '/usr/lib/security/pam_limma_sudo.so')
        self.installed('sudo-key', '/usr/lib/systemd/system/limma-sudo.service')
        self.installed('sudo-key', '/usr/share/limma/sudo-key.installed')
        selector = self.installed('sudo-key', '/etc/sudoers.d/20-limma-pam')
        self.assertEqual(selector.stat().st_mode & 0o777, 0o440)
        service = self.installed('sudo-key', '/etc/pam.d/limma-sudo')
        self.assertEqual(service.read_bytes(),
                         self.installed('sudo-key', '/usr/lib/pam.d/limma-sudo').read_bytes())
        self.assertIn('auth include sudo', service.read_text())

    def test_no_package_manager_hooks(self):
        for name in self.owners:
            self.assertFalse(name.endswith('.hook'), name)

    def test_only_desktop_files(self):
        for name, owner in self.owners.items():
            path = self.installed(owner, name)
            if not name.startswith('/usr/'):
                self.assertEqual(owner, {'/etc/pam.d/limma-lock': 'shell',
                                         '/etc/pam.d/limma-sudo': 'sudo-key',
                                         '/etc/sudoers.d/20-limma-pam': 'sudo-key'}.get(name), name)
            self.assertFalse(name.startswith(('/usr/lib/initcpio/', '/usr/lib/environment.d/')), name)
            self.assertNotIn('__pycache__', name)
            self.assertNotIn('.wants/', name)
            if path.is_symlink():
                self.assertFalse(os.path.isabs(os.readlink(path)), name)
                self.assertTrue(path.is_file(), name)
                continue
            if name.startswith('/usr/bin/'):
                self.assertTrue(os.access(path, os.X_OK), name)
            data = path.read_bytes()
            if b'\0' not in data:
                self.assertIsNone(re.search(rb'@LIMMA_[A-Z_]+@', data), name)
                self.assertNotIn(os.fsencode(ROOT), data, name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
