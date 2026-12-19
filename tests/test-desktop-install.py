#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the installer against isolated package databases and a local file repository."""
import fcntl
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

INSTALLER = Path(__file__).resolve().parents[1] / 'packaging/desktop'
LOGIN_UNIT = Path('/usr/lib/systemd/system/limma-login.service')
COMPONENTS = {'limma-desktop', 'limma-session', 'limma-shell', 'limma-store', 'limma-notes',
              'limma-themes', 'limma-font-iosevka', 'lili', 'limma-quickshell', 'limma-portal'}
LOCK_FILES = ('usr/bin/limma-lock', 'usr/share/limma/shell/lock.qml',
              'usr/share/limma/shell/LockPam.qml', 'usr/share/limma/shell/LockAuth.qml',
              'usr/libexec/limma/limma_lock_fallback.py', 'usr/libexec/limma/limma_i18n.py',
              'usr/libexec/limma/limma_paths.py',
              'usr/share/limma/shell/GreeterUsers.qml', 'etc/pam.d/limma-lock')
GREETER_FILES = ('usr/share/limma/shell/greeter.qml', 'usr/share/limma/shell/GreeterAuth.qml')
SHELL_MODULES = ('usr/share/limma/shell/NiriService.qml', 'usr/share/limma/shell/AppearanceLogic.js',
                 'usr/share/limma/shell/qmldir', 'usr/lib/qt6/qml/LIMMA/I18n/liblimmai18nplugin.so')
SESSION_HELPERS = ('usr/bin/limma-session-import-environment', 'usr/lib/systemd/user/limma-shutdown.target',
                   'usr/libexec/limma/session-apps.py', 'usr/libexec/limma/session-cursor.py',
                   'usr/lib/systemd/user/limma-folder-handler.service',
                   'usr/lib/systemd/user/graphical-session-pre.target.d/limma-folder-handler.conf')
SESSION_FILES = {
    'lili': ('usr/bin/lili',),
    'limma-quickshell': ('usr/lib/limma/qs',),
    'limma-session': ('usr/bin/lili-session', 'usr/lib/systemd/user/lili.service', *SESSION_HELPERS,
                      'usr/share/wayland-sessions/lili.desktop', 'usr/share/limma/niri/fork.kdl',
                      'usr/share/limma/niri/fork-defaults.kdl',
                      'usr/share/limma/niri/default.kdl', 'usr/share/limma/niri/fork-rules.kdl',
                      'usr/share/limma/niri/shell.kdl', 'usr/share/limma/niri/theme.kdl'),
    'limma-shell': ('usr/bin/limma', 'usr/bin/limma-autostart', 'usr/bin/limma-shell',
                    'usr/bin/limma-shell-trusted', 'usr/libexec/limma/paths',
                    *GREETER_FILES, *LOCK_FILES, *SHELL_MODULES),
    'limma-login': ('usr/bin/limma-greeter-run', 'usr/bin/limma-greeter-compositor',
                    'usr/bin/limma-text-session', 'usr/libexec/limma/limma-login-wait',
                    'usr/lib/systemd/system/limma-login.service', 'usr/lib/pam.d/limma-greetd',
                    'usr/lib/pam.d/limma-greetd-auth', 'usr/share/limma/greetd/config.toml',
                    'usr/share/limma/greetd/niri.kdl'),
}
RUNNER = r'''
source "$1"
root=$2
shift 2
pacman() {
    local -a confirm=(--noconfirm)
    if [[ $1 == -U && -f $root/interactive ]]; then confirm=(); fi
    if [[ $1 == -U && -f $root/stop-before-install ]]; then exit 130; fi
    if [[ $1 == -Qqd && -f $root/query-error ]]; then return 1; fi
    if [[ $1 == -D && -f $root/reason-error ]]; then return 1; fi
    if [[ $1 == -R && -f $root/remove-error ]]; then return 1; fi
    if [[ $1 == -R && -f $root/remove-subset ]]; then
        local -a subset
        mapfile -t subset < "$root/remove-subset"
        set -- -R "${subset[@]}"
    fi
    command pacman --config "$root/pacman.conf" --root "$root" --dbpath "$root/db" \
        --hookdir "$root/hooks" "${confirm[@]}" "$@" || return $?
    if [[ $1 == -Ru && -e $root/new-session ]]; then
        cp "$root/new-session" "$root/sessions/2"
    fi
    if [[ $1 == -U && -f $root/interrupted ]]; then return 130; fi
    if [[ $1 == -U && -f $root/stop-after-install ]]; then exit 130; fi
    if [[ $1 == -R && ( -f $root/stop-after-remove || -f $root/remove-subset ) ]]; then exit 130; fi
}
pactree() {
    if [[ -f $root/tree-unavailable ]]; then return 1; fi
    command pactree --config "$root/pacman.conf" --dbpath "$root/db" "$@"
}
loginctl() {
    if [[ -e $root/session-error ]]; then return 1; fi
    case $1 in
        list-sessions)
            local session
            for session in "$root"/sessions/*; do
                if [[ -f $session ]]; then printf '%s 1000 account\n' "${session##*/}"; fi
            done ;;
        show-session) cat "$root/sessions/$2" ;;
        show-seat)
            [[ $2 == seat0 ]] || return 1
            if [[ -f $root/seat ]]; then cat "$root/seat"; fi ;;
        *) fail "Unexpected session operation: $*" ;;
    esac
}
timeout() {
    [[ $1 == --kill-after=* && $3 == systemctl ]] || fail "Unexpected timeout: $*"
    shift 2
    "$@"
}
systemctl() {
    if [[ $1 == --user && $2 == --machine=*@.host ]]; then
        local uid=${2#--machine=} unit=limma-folder-handler.service directory
        uid=${uid%@.host}
        directory=$root/run/user/$uid
        shift 2
        case "$*" in
            'is-active --quiet graphical-session-pre.target') test -f "$directory/graphical" ;;
            "is-active --quiet $unit") test -f "$directory/running" ;;
            "show $unit -p FragmentPath --value")
                if [[ -e $directory/override ]]; then echo "/local/$unit"; else echo "/usr/lib/systemd/user/$unit"; fi ;;
            "start $unit"|"stop $unit")
                test -f "$root/usr/lib/systemd/user/$unit" || return 1
                echo "$uid $1" >> "$root/folder-actions"
                if [[ $1 == start ]]; then touch "$directory/running"; else rm "$directory/running"; fi ;;
            *) fail "Unexpected user service operation: $*" ;;
        esac
        return
    fi
    if [[ -e $root/offline && $1 == is-active ]]; then return 0; fi
    case "$*" in
        'is-active display-manager.service') test -e "$root/active" && echo active ;;
        'is-active greetd.service') test -e "$root/active-backend" && echo active ;;
        'show limma-login.service '*)
            if [[ -f $root/unit ]]; then cat "$root/unit"; else echo ActiveState=inactive; fi ;;
        'stop limma-login.service')
            if [[ -e $root/stop-error ]]; then return 1; fi
            test -L "$root/etc/systemd/system/display-manager.service" || return 1
            echo stop >> "$root/operations"
            rm -f "$root/unit" "$root/sessions/1" "$root/seat"
            if [[ -e $root/session-switch ]]; then echo 3 > "$root/seat"; fi
            if [[ -e $root/tty-switch ]]; then echo tty3 > "$root/sys/class/tty/tty0/active"; fi ;;
        'start limma-login.service') echo start >> "$root/operations" ;;
        'start getty@tty2.service') echo console >> "$root/operations" ;;
        'enable limma-login.service')
            if [[ -e $root/enable-error ]]; then return 1; fi
            if [[ -e $root/no-alias ]]; then return 0; fi
            if selects_login "$root/etc/systemd/system/display-manager.service"; then return 0; fi
            ln -s /usr/lib/systemd/system/limma-login.service "$root/etc/systemd/system/display-manager.service" ;;
        'daemon-reload') : ;;
        *) fail "Unexpected service operation: $*" ;;
    esac
}
if [[ $1 == pacman ]]; then
    shift
    pacman "$@"
else
    desktop "$@"
fi
'''


def archive(directory, name, *dependencies, provides=()):
    metadata = directory / '.PKGINFO'
    metadata.write_text(f'pkgname = {name}\npkgver = 1-1\npkgdesc = {name}\narch = any\nsize = 0\n'
                        + ''.join(f'depend = {dep}\n' for dep in dependencies)
                        + ''.join(f'provides = {feature}\n' for feature in provides))
    path = directory / f'{name}-1-1-any.pkg.tar.zst'
    files = SESSION_FILES.get(name, ())
    for member in files:
        target = directory / member
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text('fixture\n')
            target.chmod(0o755)
    subprocess.run(['bsdtar', '--zstd', '-cf', path, '-C', directory, '.PKGINFO', *files], check=True)
    return path


class DesktopInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / 'packages'
        cls.repo.mkdir()
        for name in ('existing', 'common', 'old-dependency', 'untouched', 'unrelated', 'luciole', 'greetd'):
            archive(cls.repo, name)
        archive(cls.repo, 'kitty', 'common')
        archive(cls.repo, 'firefox', 'common')
        archive(cls.repo, 'library', 'common')
        archive(cls.repo, 'other-tool', 'library')
        archive(cls.repo, 'primary', provides=('implementation',))
        archive(cls.repo, 'secondary', 'support', provides=('implementation',))
        archive(cls.repo, 'support')
        subprocess.run(['repo-add', '-q', cls.repo / 'fixture.db.tar.gz', *cls.repo.glob('*.zst')],
                       check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.installer = INSTALLER
        self.local = self.root / 'local packages'
        self.alias = self.root / 'etc/systemd/system/display-manager.service'
        self.state = self.root / 'var/lib/limma-desktop'
        for path in ('db', 'cache', 'hooks', 'usr/bin', 'usr/lib/systemd/system',
                     self.alias.parent, self.local):
            (self.root / path).mkdir(parents=True)
        (self.root / 'pacman.conf').write_text(
            f'[options]\nArchitecture = auto\nCacheDir = {self.root}/cache\nLogFile = {self.root}/log\n'
            f'LocalFileSigLevel = Optional\nSigLevel = Optional\n[fixture]\nServer = file://{self.repo}\n')
        (self.root / 'usr/bin/limma-greeter-provision').write_text(
            'from pathlib import Path\nPath(__file__).with_name("provisioned").touch()\n'
            'print("systemctl --user start limma-greeter-wallpaper.service")\n')
        self.publisher = self.root / 'usr/bin/limma-shell-generations'
        self.publisher.write_text('import sys\nassert sys.argv[1:] == ["install"]\n')
        for name in COMPONENTS - {'limma-desktop'} | {'limma-sudo-key'}:
            archive(self.local, name)
        archive(self.local, 'limma-login', 'greetd')
        archive(self.local, 'limma-desktop', *sorted(COMPONENTS - {'limma-desktop'}),
                'kitty', 'luciole', 'firefox', 'library', 'old-dependency')
        self.run_command('pacman', '-Sy', 'existing')
        self.run_command('pacman', '-S', '--asdeps', 'old-dependency', 'untouched')

    def run_command(self, *args, answer='', success=True):
        prefix = [] if args[0] == 'check' else ['fakeroot']
        result = subprocess.run([*prefix, 'bash', '-c', RUNNER, '_', self.installer, self.root, *args],
                                input=answer, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def packages(self, query='-Qq'):
        return set(self.run_command('pacman', query).stdout.splitlines())

    def sessions(self, *entries):
        (self.root / 'run/systemd/system').mkdir(parents=True, exist_ok=True)
        directory = self.root / 'sessions'
        directory.mkdir(exist_ok=True)
        for index, entry in enumerate(entries, 1):
            (directory / str(index)).write_text(entry)

    def active_login(self):
        self.run_command('install', self.local)
        self.sessions('Name=greeter\nClass=greeter\nService=limma-greetd\n',
                      'Name=account\nClass=user\nService=login\n')
        (self.root / 'unit').write_text(f'ActiveState=active\nFragmentPath={LOGIN_UNIT}\n')

    def visible_login(self):
        self.active_login()
        terminal = self.root / 'sys/class/tty/tty0/active'
        terminal.parent.mkdir(parents=True)
        terminal.write_text('tty2\n')
        (self.root / 'seat').write_text('1\n')
        with (self.root / 'sessions/1').open('a') as properties:
            properties.write('TTY=tty2\nSeat=seat0\nActive=yes\n')

    def test_help_before_privileged_operations(self):
        result = subprocess.run([INSTALLER, '--help'], cwd=self.root, text=True,
                                capture_output=True, check=True)
        for line in ('packaging/build.sh --syncdeps', 'sudo packaging/desktop install',
                     'sudo packaging/desktop remove', 'Press Enter to keep', 'Both choices keep personal notes',
                     '    lili-session'):
            self.assertIn(line, result.stdout)
        self.assertFalse(self.state.exists())

    def test_default_output_relative_to_the_checkout(self):
        checkout = self.root / 'source tree'
        self.installer = checkout / 'packaging/desktop'
        self.installer.parent.mkdir(parents=True)
        self.installer.write_bytes(INSTALLER.read_bytes())
        before = self.packages()
        result = self.run_command('install', success=False)
        self.assertIn('packaging/build.sh --syncdeps', result.stderr)
        self.assertEqual(self.packages(), before)
        (checkout / 'build').mkdir()
        self.local.rename(checkout / 'build/packages')
        self.run_command('install')
        self.assertIn('limma-desktop', self.packages())

    def test_keep_display_manager_and_track_only_new_packages(self):
        self.alias.symlink_to('existing.service')
        before = self.packages()
        for _ in range(2):
            self.run_command('install', self.local)
            self.assertEqual(self.alias.readlink(), Path('existing.service'))
            after = self.packages()
            self.assertEqual(after - before,
                             COMPONENTS | {'kitty', 'luciole', 'firefox', 'library', 'common'})
            self.assertEqual(set((self.state / 'added').read_text().splitlines()), after - before)
            self.assertFalse((self.root / 'usr/bin/provisioned').exists())

    def test_preview_matches_install_and_leaves_no_state(self):
        before = self.packages()
        archive(self.local, 'limma-plymouth', 'plymouth')
        result = self.run_command('check', self.local)
        self.assertIn('includes LIMMA Login', result.stdout)
        self.assertNotIn('plymouth', result.stdout)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse((self.root / 'usr/bin/provisioned').exists())
        self.run_command('install', self.local)
        self.assertEqual(set(result.stdout.splitlines()[2:-1]), self.packages() - before)

    def test_preview_keeps_display_manager_and_existing_apps(self):
        self.run_command('pacman', '-S', 'firefox')
        self.alias.symlink_to('existing.service')
        before = self.packages()
        result = self.run_command('check', self.local)
        self.assertIn('existing display manager', result.stdout)
        self.assertNotIn('limma-login', result.stdout.splitlines())
        self.assertNotIn('firefox', result.stdout.splitlines())
        self.assertIn('luciole', result.stdout.splitlines())
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        self.assertFalse(self.state.exists())

    def test_preview_rejects_unresolved_dependencies(self):
        archive(self.local, 'limma-notes', 'missing-library')
        before = self.packages()
        result = self.run_command('check', self.local, success=False)
        self.assertIn('missing-library', result.stderr)
        self.assertNotIn('Preview complete', result.stdout)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_disabled_manager(self):
        unit = self.root / 'usr/lib/systemd/system/other.service'
        unit.write_text('[Install]\nAlias=display-manager.service\n')
        result = self.run_command('install', self.local)
        self.assertIn('Start your display manager', result.stdout)
        self.assertIn('    lili-session', result.stdout)
        self.assertNotIn('sudo systemctl start', result.stdout)
        self.assertNotIn('limma-login', self.packages())
        self.assertFalse(self.alias.is_symlink())

    def test_active_desktops_keep_folder_activation_during_install_and_removal(self):
        self.alias.symlink_to('existing.service')
        self.sessions('Name=account\nClass=user\nService=login\nDesktop=other\n')
        services = self.root / 'usr/share/dbus-1/services'
        services.mkdir(parents=True)
        (services / 'org.freedesktop.FileManager1.service').touch()
        for uid in ('1000', '1001', '1002', '1003', '1004'):
            directory = self.root / 'run/user' / uid
            (directory / 'systemd').mkdir(parents=True)
            for path in ('bus', 'systemd/private'):
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.bind(str(directory / path))
            if uid != '1001':
                (directory / 'graphical').touch()
            if uid == '1002':
                (directory / 'override').touch()
            if uid == '1003':
                (directory / 'bus').unlink()

        calls = self.root / 'folder-actions'
        self.run_command('check', self.local)
        self.assertFalse(calls.exists())
        self.run_command('install', self.local)
        starts = ['1000 start', '1004 start']
        stops = ['1000 stop', '1004 stop']
        self.assertEqual(calls.read_text().splitlines(), starts)
        failure = self.root / 'remove-error'
        failure.touch()
        self.run_command('remove', answer='yes\n', success=False)
        self.assertEqual(calls.read_text().splitlines(), starts + stops + starts)
        failure.unlink()
        calls.unlink()
        self.run_command('remove', answer='yes\n')
        self.assertEqual(calls.read_text().splitlines(), stops)
        self.assertEqual(self.alias.readlink(), Path('existing.service'))

    def test_login_services_without_a_display_manager_alias(self):
        units = self.root / 'usr/lib/systemd/system'
        for name, target in (('ly@.service', 'WantedBy=multi-user.target'),
                             ('ly-kmsconvt@.service', 'WantedBy=multi-user.target'),
                             ('xdm.service', 'Alias=graphical.target.wants/xdm.service')):
            with self.subTest(unit=name):
                path = units / name
                contents = f'[Install]\n{target}\n'
                path.write_text(contents)
                try:
                    preview = self.run_command('check', self.local)
                    self.assertNotIn('limma-login', preview.stdout.splitlines())
                    self.run_command('install', self.local)
                    self.assertNotIn('limma-login', self.packages())
                    self.run_command('remove', answer='y\n')
                    self.assertFalse(self.alias.is_symlink())
                    self.assertEqual(path.read_text(), contents)
                finally:
                    path.unlink()

    def test_masked_display_manager_stays_masked(self):
        self.alias.symlink_to('/dev/null')
        self.run_command('install', self.local)
        self.assertNotIn('limma-login', self.packages())
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), Path('/dev/null'))

    def test_local_unit_with_the_same_filename_is_not_owned_by_the_package(self):
        self.run_command('install', self.local)
        replacement = Path('/etc/systemd/system/limma-login.service')
        self.alias.unlink()
        self.alias.symlink_to(replacement)
        result = self.run_command('install', self.local)
        self.assertNotIn('sudo systemctl start limma-login.service', result.stdout)
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), replacement)

    def test_declining_install_or_upgrade_preserves_previous_state(self):
        baseline = self.packages()
        (self.root / 'interactive').touch()
        self.run_command('install', self.local, answer='n\n', success=False)
        self.assertEqual(self.packages(), baseline)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.alias.is_symlink())
        self.run_command('install', self.local, answer='y\n')
        installed = self.packages()
        receipt = (self.state / 'added').read_bytes()
        self.run_command('install', self.local, answer='n\n', success=False)
        self.assertEqual(self.packages(), installed)
        self.assertEqual((self.state / 'added').read_bytes(), receipt)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.packages(), baseline)

    def test_failed_shell_setup_preserves_the_receipt_before_enabling_login(self):
        before = self.packages()
        original = self.publisher.read_text()
        self.publisher.write_text('raise SystemExit(1)\n')
        result = self.run_command('install', self.local, success=False)
        self.assertIn('LIMMA Shell', result.stderr)
        self.assertIn('install command again', result.stderr)
        self.assertNotIn('LIMMA is installed', result.stdout)
        self.assertFalse((self.root / 'usr/bin/provisioned').exists())
        self.assertFalse(self.alias.is_symlink())
        self.assertTrue((self.state / 'login-pending').is_file())
        self.assertEqual(set((self.state / 'added').read_text().splitlines()), self.packages() - before)
        self.publisher.write_text(original)
        self.run_command('install', self.local)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.packages(), before)

    def test_missing_shell_helper_with_existing_login_allows_removal(self):
        before = self.packages()
        self.alias.symlink_to('existing.service')
        self.publisher.unlink()
        result = self.run_command('install', self.local, success=False)
        self.assertIn('LIMMA Shell', result.stderr)
        self.assertNotIn('Choose LIMMA', result.stdout)
        self.assertFalse((self.state / 'login-pending').exists())
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        self.assertEqual(self.packages(), before)

    def test_excluded_session_entry_is_reported_before_offering_the_session(self):
        self.alias.symlink_to('existing.service')
        before = self.packages()
        config = self.root / 'pacman.conf'
        original = config.read_text()
        entry = 'usr/share/wayland-sessions/lili.desktop'
        config.write_text(original.replace('[options]', f'[options]\nNoExtract = {entry}'))
        result = self.run_command('install', self.local, success=False)
        self.assertNotIn('Choose LIMMA', result.stdout)
        self.assertIn('/' + entry, result.stderr)
        self.assertIn('NoExtract', result.stderr)
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        config.write_text(original)
        self.run_command('install', self.local)
        self.assertTrue((self.root / entry).is_file())
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)

    def test_preserved_session_entry_is_reported_without_overwriting_local_edits(self):
        self.alias.symlink_to('existing.service')
        self.run_command('install', self.local)
        config = self.root / 'pacman.conf'
        original = config.read_text()
        entry = 'usr/share/wayland-sessions/lili.desktop'
        active = self.root / entry
        incoming = self.root / (entry + '.pacnew')
        packaged = active.read_bytes()
        active.write_text('Exec=missing-launcher\n')
        config.write_text(original.replace('[options]', f'[options]\nNoUpgrade = {entry}'))
        result = self.run_command('install', self.local, success=False)
        self.assertNotIn('Choose LIMMA', result.stdout)
        self.assertIn('/' + entry + '.pacnew', result.stderr)
        self.assertIn('NoUpgrade', result.stderr)
        self.assertEqual(active.read_text(), 'Exec=missing-launcher\n')
        self.assertEqual(incoming.read_bytes(), packaged)
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        config.write_text(original)
        self.run_command('install', self.local)
        self.assertEqual(active.read_bytes(), packaged)
        self.assertEqual(incoming.read_bytes(), packaged)
        self.run_command('remove', answer='yes\n')
        self.assertFalse(incoming.exists())

    def make_pending_copy(self, entry='usr/share/limma/niri/fork.kdl'):
        self.alias.symlink_to('existing.service')
        self.run_command('install', self.local)
        active = self.root / entry
        incoming = self.root / (entry + '.pacnew')
        active.write_text('local settings\n')
        config = self.root / 'pacman.conf'
        original = config.read_text()
        config.write_text(original.replace('[options]', f'[options]\nNoUpgrade = {entry}'))
        result = self.run_command('install', self.local, success=False)
        self.assertIn('NoUpgrade', result.stderr)
        self.assertTrue(incoming.is_file())
        config.write_text(original)
        return active, incoming

    def test_remove_discards_only_the_resolved_copy_after_the_transaction(self):
        active, incoming = self.make_pending_copy()
        self.run_command('install', self.local)
        self.assertEqual(incoming.read_bytes(), active.read_bytes())
        blocked = self.root / 'remove-error'
        blocked.touch()
        self.run_command('remove', answer='yes\n', success=False)
        self.assertTrue(incoming.exists())
        blocked.unlink()
        self.run_command('remove', answer='yes\n')
        self.assertFalse(incoming.exists())
        self.assertFalse(active.parent.exists())

    def test_remove_leaves_a_distinct_incoming_configuration(self):
        active, incoming = self.make_pending_copy()
        original = incoming.read_bytes()
        self.assertNotEqual(active.read_bytes(), original)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(incoming.read_bytes(), original)

    def test_remove_cleans_resolved_helpers_and_only_private_directories(self):
        for entry, shared in (('usr/libexec/limma/session-apps.py', 'usr/libexec'),
                              ('usr/lib/limma/qs', 'usr/lib'),
                              ('usr/lib/qt6/qml/LIMMA/I18n/liblimmai18nplugin.so', 'usr/lib/qt6/qml'),
                              ('usr/bin/limma-lock', 'usr/bin')):
            with self.subTest(entry=entry):
                active, incoming = self.make_pending_copy(entry)
                self.run_command('install', self.local)
                self.assertEqual(incoming.read_bytes(), active.read_bytes())
                self.run_command('remove', answer='yes\n')
                self.alias.unlink()
                self.assertFalse(incoming.exists())
                directory = self.root / shared
                self.assertTrue(directory.is_dir())
                if active.parent != directory:
                    self.assertFalse((directory / active.relative_to(directory).parts[0]).exists())

    def test_remove_preserves_a_replaced_session_helper_copy(self):
        active, incoming = self.make_pending_copy('usr/libexec/limma/session-cursor.py')
        self.run_command('install', self.local)
        replacement = active.with_name('replacement')
        replacement.write_bytes(active.read_bytes())
        replacement.replace(incoming)
        self.run_command('remove', answer='yes\n')
        self.assertTrue(incoming.is_file())

    def test_remove_leaves_replaced_and_preexisting_copies_even_when_identical(self):
        active, incoming = self.make_pending_copy()
        other = active.with_name('default.kdl')
        prior = active.with_name('default.kdl.pacnew')
        prior.write_bytes(other.read_bytes())
        self.run_command('install', self.local)
        replacement = active.with_name('saved')
        replacement.write_bytes(active.read_bytes())
        replacement.replace(incoming)
        self.run_command('remove', answer='yes\n')
        self.assertTrue(incoming.exists())
        self.assertTrue(prior.exists())

    def test_remove_preserves_an_incoming_file_edited_in_place(self):
        active, incoming = self.make_pending_copy()
        self.run_command('install', self.local)
        incoming.write_text('personal settings\n')
        active.write_bytes(incoming.read_bytes())
        self.run_command('remove', answer='yes\n')
        self.assertEqual(incoming.read_text(), 'personal settings\n')

    def test_compositor_without_execute_permission_prevents_login_activation(self):
        (self.local / 'usr/bin/lili').chmod(0o644)
        archive(self.local, 'lili')
        result = self.run_command('install', self.local, success=False)
        self.assertIn('Cannot execute /usr/bin/lili', result.stderr)
        self.assertFalse(self.alias.is_symlink())
        self.assertTrue((self.state / 'login-pending').is_file())

    def test_excluded_runtime_or_greeter_prevents_login_activation(self):
        config = self.root / 'pacman.conf'
        original = config.read_text()
        for filename in ('usr/lib/limma/qs', 'usr/share/limma/niri/fork-defaults.kdl',
                         'usr/share/limma/niri/fork-rules.kdl',
                         *GREETER_FILES, *SESSION_FILES['limma-login']):
            with self.subTest(filename=filename):
                config.write_text(original.replace('[options]', f'[options]\nNoExtract = {filename}'))
                result = self.run_command('install', self.local, success=False)
                self.assertIn('/' + filename, result.stderr)
                self.assertFalse(self.alias.is_symlink())
                self.assertFalse((self.root / 'usr/bin/provisioned').exists())
                self.assertTrue((self.state / 'login-pending').is_file())
                self.run_command('remove', answer='yes\n')

    def test_existing_display_manager_does_not_need_the_greeter(self):
        self.alias.symlink_to('existing.service')
        config = self.root / 'pacman.conf'
        excludes = ' '.join(GREETER_FILES)
        config.write_text(config.read_text().replace('[options]', f'[options]\nNoExtract = {excludes}'))
        self.run_command('install', self.local)
        for filename in GREETER_FILES:
            self.assertFalse((self.root / filename).exists())
        self.assertNotIn('limma-login', self.packages())
        self.assertEqual(self.alias.readlink(), Path('existing.service'))

    def test_lock_files_are_needed_even_with_an_existing_display_manager(self):
        self.alias.symlink_to('existing.service')
        config = self.root / 'pacman.conf'
        original = config.read_text()
        for filename in LOCK_FILES:
            with self.subTest(filename=filename):
                config.write_text(original.replace('[options]', f'[options]\nNoExtract = {filename}'))
                result = self.run_command('install', self.local, success=False)
                self.assertIn('/' + filename, result.stderr)
                self.assertNotIn('Choose LIMMA', result.stdout)
                self.assertEqual(self.alias.readlink(), Path('existing.service'))
                self.run_command('remove', answer='yes\n')

    def test_missing_session_files_can_be_restored_by_retrying_installation(self):
        self.alias.symlink_to('existing.service')
        config = self.root / 'pacman.conf'
        original = config.read_text()
        before = self.packages()
        for filename in (*SHELL_MODULES, *SESSION_HELPERS):
            with self.subTest(filename=filename):
                config.write_text(original.replace('[options]', f'[options]\nNoExtract = {filename}'))
                result = self.run_command('install', self.local, success=False)
                self.assertIn('/' + filename, result.stderr)
                self.assertIn('NoExtract', result.stderr)
                self.assertNotIn('LIMMA is installed', result.stdout)
                self.assertEqual(self.alias.readlink(), Path('existing.service'))
                config.write_text(original)
                self.run_command('install', self.local)
                self.assertTrue((self.root / filename).is_file())
                self.run_command('remove', answer='yes\n')
                self.assertEqual(self.packages(), before)

    def test_site_lock_policy_can_differ_from_the_packaged_update(self):
        self.run_command('install', self.local)
        config = self.root / 'pacman.conf'
        entry = 'etc/pam.d/limma-lock'
        active = self.root / entry
        packaged = active.read_bytes()
        local = b'# Site policy\n' + packaged
        active.write_bytes(local)
        config.write_text(config.read_text().replace('[options]', f'[options]\nNoUpgrade = {entry}'))
        self.run_command('install', self.local)
        self.assertEqual(active.read_bytes(), local)
        self.assertEqual((self.root / (entry + '.pacnew')).read_bytes(), packaged)

    def test_retry_when_enabling_login_fails(self):
        before = self.packages()
        failure = self.root / 'enable-error'
        failure.touch()
        result = self.run_command('install', self.local, success=False)
        self.assertIn('LIMMA Login', result.stderr)
        self.assertIn('install command again', result.stderr)
        self.assertTrue((self.state / 'login-pending').is_file())
        self.assertFalse(self.alias.is_symlink())
        failure.unlink()
        self.run_command('install', self.local)
        self.assertFalse((self.state / 'login-pending').exists())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)

    def test_retry_when_a_local_override_suppresses_the_login_alias(self):
        override = self.root / 'no-alias'
        override.touch()
        result = self.run_command('install', self.local, success=False)
        self.assertIn('display-manager.service', result.stderr)
        self.assertIn('install command again', result.stderr)
        self.assertNotIn('LIMMA is installed', result.stdout)
        self.assertTrue((self.state / 'login-pending').is_file())
        self.assertFalse(self.alias.is_symlink())
        override.unlink()
        self.run_command('install', self.local)
        self.assertFalse((self.state / 'login-pending').exists())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_interrupted_install_after_packages_are_committed(self):
        before = self.packages()
        flag = self.root / 'interrupted'
        flag.touch()
        first = self.run_command('install', self.local, success=False)
        self.assertEqual(first.returncode, 130)
        self.assertNotIn('LIMMA is installed', first.stdout)
        self.assertFalse(self.alias.is_symlink())
        self.assertIn('limma-login', self.packages())
        flag.unlink()
        self.run_command('install', self.local)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_running_manager(self):
        (self.root / 'active').touch()
        result = self.run_command('install', self.local)
        self.assertIn('Choose LIMMA in the session menu', result.stdout)
        self.assertIn('    lili-session', result.stdout)
        self.assertNotIn('sudo lili-session', result.stdout)
        self.assertNotIn('Start your display manager', result.stdout)
        self.assertNotIn('sudo systemctl start', result.stdout)
        self.assertNotIn('limma-login', self.packages())

    def test_offline_manager_query_does_not_invent_a_running_service(self):
        before = self.packages()
        (self.root / 'offline').touch()
        preview = self.run_command('check', self.local)
        self.assertIn('limma-login', preview.stdout.splitlines())
        result = self.run_command('install', self.local)
        self.assertIn('sudo systemctl start limma-login.service', result.stdout)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)

    def test_offline_removal_does_not_keep_an_inactive_backend(self):
        before = self.packages()
        self.run_command('install', self.local)
        (self.root / 'offline').touch()
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)

    def test_removal_requires_signing_out_of_a_user_session(self):
        self.run_command('install', self.local)
        before = self.packages()
        self.sessions('Name=account\nClass=user\nService=limma-greetd\nDesktop=\n')
        result = self.run_command('remove', answer='yes\n', success=False)
        self.assertIn('Sign out', result.stderr)
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_removal_checks_the_desktop_even_with_a_different_login_service(self):
        self.alias.symlink_to('existing.service')
        self.run_command('install', self.local)
        before = self.packages()
        for desktop in ('limma', 'lili'):
            self.sessions(f'Name=account\nClass=user\nService=existing\nDesktop={desktop}\n')
            result = self.run_command('remove', success=False)
            self.assertIn('Sign out', result.stderr)
            self.assertEqual(self.packages(), before)
        self.sessions('Name=account\nClass=user\nService=existing\nDesktop=other\n')
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), Path('existing.service'))

    def test_direct_session_from_a_console_has_no_desktop_name(self):
        self.alias.symlink_to('existing.service')
        self.run_command('install', self.local)
        before = self.packages()
        self.sessions('Name=account\nClass=user\nService=login\nDesktop=\nType=wayland\n')
        services = self.root / 'sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/session.slice'
        events = services / 'lili.service/cgroup.events'
        events.parent.mkdir(parents=True)
        events.write_text('populated 1\nfrozen 0\n')
        result = self.run_command('remove', answer='y\n', success=False)
        self.assertIn('Sign out', result.stderr)
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(before, self.packages())
        events.write_text('populated 0\nfrozen 0\n')
        other = services / 'other.service/cgroup.events'
        other.parent.mkdir()
        other.write_text('populated 1\nfrozen 0\n')
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        self.assertEqual(other.read_text(), 'populated 1\nfrozen 0\n')

    def test_removal_rechecks_for_logins_during_the_prompt(self):
        self.run_command('install', self.local)
        before = self.packages()
        self.sessions('Name=account\nClass=user\nService=login\nDesktop=\n')
        (self.root / 'new-session').write_text('Name=account\nClass=user\nService=limma-greetd\n')
        result = self.run_command('remove', answer='y\n', success=False)
        self.assertIn('Sign out', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertFalse((self.state / 'removing').exists())

    def test_removal_stops_if_session_status_is_unavailable(self):
        self.run_command('install', self.local)
        before = self.packages()
        self.sessions()
        (self.root / 'session-error').touch()
        result = self.run_command('remove', success=False)
        self.assertIn('sessions', result.stderr)
        self.assertEqual(self.packages(), before)

    def test_stop_the_packaged_greeter_before_removing_its_files(self):
        before = self.packages()
        self.active_login()
        self.run_command('remove', answer='y\n')
        self.assertEqual((self.root / 'operations').read_text(), 'stop\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.alias.is_symlink())

    def test_offer_text_login_on_the_released_foreground_terminal(self):
        self.visible_login()
        self.run_command('remove', answer='y\n')
        self.assertEqual((self.root / 'operations').read_text(), 'stop\nconsole\n')

    def test_leave_another_foreground_session_alone(self):
        self.visible_login()
        (self.root / 'seat').write_text('2\n')
        self.run_command('remove', answer='y\n')
        self.assertEqual((self.root / 'operations').read_text(), 'stop\n')

    def test_leave_a_changed_terminal_alone(self):
        self.visible_login()
        (self.root / 'tty-switch').touch()
        self.run_command('remove', answer='y\n')
        self.assertEqual((self.root / 'operations').read_text(), 'stop\n')

    def test_leave_a_new_session_on_the_released_seat_alone(self):
        self.visible_login()
        (self.root / 'session-switch').touch()
        self.run_command('remove', answer='y\n')
        self.assertEqual((self.root / 'operations').read_text(), 'stop\n')

    def test_failed_stop_preserves_the_installation(self):
        self.active_login()
        before = self.packages()
        (self.root / 'stop-error').touch()
        result = self.run_command('remove', answer='y\n', success=False)
        self.assertIn('stop LIMMA Login', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_restart_login_when_package_removal_fails(self):
        self.active_login()
        before = self.packages()
        (self.root / 'remove-error').touch()
        self.run_command('remove', answer='y\n', success=False)
        self.assertEqual((self.root / 'operations').read_text(), 'stop\nstart\n')
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_active_login_without_a_verified_greeter_is_left_running(self):
        self.active_login()
        before = self.packages()
        (self.root / 'sessions/1').unlink()
        self.run_command('remove', answer='y\n', success=False)
        self.assertFalse((self.root / 'operations').exists())
        self.assertEqual(self.packages(), before)

    def test_replacement_service_with_the_same_name_is_never_stopped(self):
        self.active_login()
        replacement = Path('/etc/systemd/system/limma-login.service')
        self.alias.unlink()
        self.alias.symlink_to(replacement)
        (self.root / 'unit').write_text(f'ActiveState=active\nFragmentPath={replacement}\n')
        self.sessions('Name=greeter\nClass=greeter\nService=existing\n')
        self.run_command('remove', answer='y\n')
        self.assertFalse((self.root / 'operations').exists())
        self.assertEqual(self.alias.readlink(), replacement)

    def stop_after_install(self):
        flag = self.root / 'stop-after-install'
        flag.touch()
        result = self.run_command('install', self.local, success=False)
        self.assertEqual(result.returncode, 130)
        self.assertIn('limma-desktop', self.packages())
        flag.unlink()

    def test_restart_after_installer_exits_before_writing_receipt(self):
        before = self.packages()
        self.stop_after_install()
        self.assertFalse(self.alias.is_symlink())
        for name in ('limma-login', 'greetd'):
            (self.root / f'usr/lib/systemd/system/{name}.service').write_text(
                '[Install]\nAlias=display-manager.service\n')
        self.run_command('install', self.local)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_remove_after_interrupted_installer_preserves_existing_applications(self):
        self.alias.symlink_to('existing.service')
        self.run_command('pacman', '-S', 'firefox')
        before = self.packages()
        self.stop_after_install()
        self.run_command('pacman', '-S', '--asdeps', 'unrelated')
        result = self.run_command('remove', answer='y\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertEqual(self.packages(), before | {'unrelated'})
        self.assertEqual(self.alias.readlink(), Path('existing.service'))
        self.assertFalse(self.state.exists())

    def test_uncommitted_plan_does_not_claim_an_application_installed_later(self):
        flag = self.root / 'stop-before-install'
        flag.touch()
        result = self.run_command('install', self.local, success=False)
        self.assertEqual(result.returncode, 130)
        flag.unlink()
        self.run_command('pacman', '-S', 'firefox')
        before = self.packages()
        self.run_command('install', self.local)
        result = self.run_command('remove', answer='y\n')
        self.assertNotIn('firefox', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_overlapping_operations_cannot_claim_an_active_plan(self):
        before = self.packages()
        self.state.mkdir(parents=True)
        pending = self.state / 'installing'
        pending.write_text('limma-desktop\n')
        descriptor = os.open(self.state, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for args in (('remove',), ('install', self.local)):
            result = self.run_command(*args, success=False)
            self.assertIn('already running', result.stderr)
        self.run_command('check', self.local)
        self.assertEqual(pending.read_text(), 'limma-desktop\n')
        self.assertEqual(self.packages(), before)

    def test_remove_follows_the_selected_provider_after_interruption(self):
        archive(self.local, 'limma-session', 'implementation')
        (self.root / 'interactive').touch()
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted):
                before = self.packages()
                self.assertIn('primary', self.run_command('check', self.local).stdout.splitlines())
                if interrupted:
                    (self.root / 'stop-after-install').touch()
                self.run_command('install', self.local, answer='2\ny\n', success=not interrupted)
                self.assertTrue({'secondary', 'support'} <= self.packages())
                self.assertNotIn('primary', self.packages())
                self.run_command('remove', answer='y\n')
                self.assertEqual(self.packages(), before)

    def test_interrupted_install_preserves_an_existing_provider(self):
        archive(self.local, 'limma-session', 'implementation')
        self.run_command('pacman', '-S', 'secondary')
        before = self.packages()
        self.stop_after_install()
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)

    def test_default_plan_still_recovers_without_a_dependency_graph(self):
        before = self.packages()
        self.stop_after_install()
        (self.root / 'tree-unavailable').touch()
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_install_login_once(self):
        for _ in range(2):
            result = self.run_command('install', self.local)
            self.assertIn('sudo systemctl start limma-login.service', result.stdout)
            self.assertNotIn('systemctl --user', result.stdout)
            self.assertNotIn('session menu', result.stdout)
            self.assertIn('Sign in', result.stdout)
            self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
            self.assertIn('limma-login', self.packages())
            self.assertTrue((self.root / 'usr/bin/provisioned').exists())

    def fail_provisioning(self):
        script = self.root / 'usr/bin/limma-greeter-provision'
        original = script.read_text()
        script.write_text('raise SystemExit("Cannot create greeter directories")\n')
        result = self.run_command('install', self.local, success=False)
        self.assertIn('Cannot create greeter directories', result.stderr)
        self.assertIn('LIMMA Login', result.stderr)
        self.assertIn('install command again', result.stderr)
        self.assertIn('limma-login', self.packages())
        self.assertFalse(self.alias.is_symlink())
        script.write_text(original)
        for name in ('limma-login', 'greetd'):
            unit = self.root / f'usr/lib/systemd/system/{name}.service'
            unit.write_text('[Install]\nAlias=display-manager.service\n')

    def test_retry_interrupted_login_setup(self):
        before = self.packages()
        self.fail_provisioning()
        self.run_command('install', self.local)
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.alias.unlink()
        self.run_command('install', self.local)
        self.assertFalse(self.alias.is_symlink())
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.packages(), before)

    def test_retry_respects_new_display_manager(self):
        self.fail_provisioning()
        self.alias.symlink_to('other.service')
        self.run_command('install', self.local)
        self.assertEqual(self.alias.readlink(), Path('other.service'))
        self.assertFalse((self.root / 'usr/bin/provisioned').exists())
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.alias.readlink(), Path('other.service'))
        self.assertFalse(self.state.exists())

    def test_retry_respects_disabled_manager(self):
        self.fail_provisioning()
        (self.root / 'usr/lib/systemd/system/other.service').write_text(
            '[Install]\nAlias=display-manager.service\n')
        self.run_command('install', self.local)
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse((self.root / 'usr/bin/provisioned').exists())

    def test_uninstall_after_interrupted_login_setup(self):
        before = self.packages()
        self.fail_provisioning()
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_reject_wrong_archive_before_install(self):
        before = self.packages()
        (self.local / 'limma-sudo-key-1-1-any.pkg.tar.zst').replace(
            self.local / 'limma-shell-1-1-any.pkg.tar.zst')
        result = self.run_command('install', self.local, success=False)
        self.assertIn('No archive for limma-shell', result.stderr)
        self.assertIn('packaging/build.sh --syncdeps limma-config', result.stderr)
        self.assertIn(r'local\ packages', result.stderr)
        self.assertEqual(before, self.packages())
        self.assertFalse(self.state.exists())

    def test_debug_and_other_sibling_archives_are_ignored(self):
        for name in ('lili-debug', 'limma-shell-debug', 'lili-extra'):
            archive(self.local, name)
        preview = self.run_command('check', self.local)
        self.assertIn('lili', preview.stdout.splitlines())
        self.run_command('install', self.local)
        installed = self.packages()
        self.assertIn('lili', installed)
        self.assertTrue(installed.isdisjoint({'lili-debug', 'limma-shell-debug', 'lili-extra'}))

    def test_duplicate_package_versions_stop_before_the_transaction(self):
        before = self.packages()
        (self.local / 'lili-1-1-any.pkg.tar.zst').rename(self.local / 'lili-2-1-any.pkg.tar.zst')
        archive(self.local, 'lili')
        for action in ('check', 'install'):
            result = self.run_command(action, self.local, success=False)
            self.assertIn('Expected one archive for lili', result.stderr)
            self.assertIn('lili-1-1-any.pkg.tar.zst', result.stderr)
            self.assertIn('lili-2-1-any.pkg.tar.zst', result.stderr)
        self.assertEqual(before, self.packages())
        self.assertFalse(self.state.exists())

    def test_enter_keeps_applications_and_their_dependencies(self):
        before = self.packages()
        self.run_command('install', self.local)
        result = self.run_command('remove', answer='\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertEqual(result.stdout.count('Personal notes, settings and caches were kept.'), 1)
        self.assertNotIn('Show in Folder', result.stderr)
        self.assertNotIn('another package requires it', result.stderr)
        apps = {'firefox', 'kitty', 'luciole'}
        self.assertEqual(self.packages(), before | apps | {'common'})
        self.assertTrue(apps <= self.packages('-Qqe'))
        self.assertFalse(self.state.exists())
        self.assertFalse(self.alias.is_symlink())

    def test_explain_why_an_application_requested_for_removal_stays(self):
        self.run_command('pacman', '-S', 'luciole')
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-U', archive(self.local, 'language-pack', 'firefox'))
        result = self.run_command('remove', answer='yes\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertEqual(self.packages(), before | {'firefox', 'language-pack', 'common'})
        self.assertIn('firefox', self.packages('-Qqd'))
        self.assertIn('Kept firefox because another package requires it.', result.stderr)
        self.assertEqual(result.stderr.count('another package requires it'), 1)
        self.assertFalse(self.state.exists())

    def test_explain_duplicate_folder_handlers_only_when_offering_luciole(self):
        services = self.root / 'usr/share/dbus-1/services'
        services.mkdir(parents=True)
        for name in ('org.freedesktop', 'vendor.luciole'):
            (services / f'{name}.FileManager1.service').write_text(
                '[D-BUS Service]\nName=org.freedesktop.FileManager1\n')
        self.run_command('install', self.local)
        result = self.run_command('remove', answer='\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertLess(result.stderr.index('Show in Folder'), result.stderr.index('[y/N]'))
        self.assertIn('luciole', self.packages('-Qqe'))

        self.run_command('pacman', '-R', 'kitty')
        self.run_command('install', self.local)
        result = self.run_command('remove', answer='y\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertNotIn('Show in Folder', result.stderr)
        self.assertNotIn('kitty', self.packages())
        self.assertIn('luciole', self.packages())

    def test_retry_removal_after_interruption_keeps_the_original_answer(self):
        before = self.packages()
        self.run_command('install', self.local)
        flag = self.root / 'stop-after-remove'
        flag.touch()
        first = self.run_command('remove', answer='\n', success=False)
        self.assertEqual(first.returncode, 130)
        self.assertNotIn('limma-desktop', self.packages())
        flag.unlink()
        result = self.run_command('remove', answer='yes\n')
        self.assertNotIn('[y/N]', result.stderr)
        apps = {'firefox', 'kitty', 'luciole'}
        self.assertEqual(self.packages(), before | apps | {'common'})
        self.assertTrue(apps <= self.packages('-Qqe'))
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())

    def remove_login_package(self):
        self.run_command('install', self.local)
        self.run_command('pacman', '-R', 'limma-login')
        (self.root / 'usr/lib/systemd/system/greetd.service').write_text(
            '[Install]\nAlias=display-manager.service\n')
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_remove_after_separate_login_removal_clears_the_stale_alias(self):
        before = self.packages()
        self.remove_login_package()
        result = self.run_command('remove', answer='yes\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertFalse(self.alias.is_symlink())
        self.assertEqual(self.packages(), before)

    def test_reinstall_after_separate_login_removal_restores_the_selected_manager(self):
        self.remove_login_package()
        self.run_command('install', self.local)
        self.assertIn('limma-login', self.packages())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_separate_login_removal_and_manager_switch_survive_reinstallation(self):
        self.remove_login_package()
        self.alias.unlink()
        self.alias.symlink_to('replacement.service')
        self.run_command('install', self.local)
        self.assertNotIn('limma-login', self.packages())
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.alias.readlink(), Path('replacement.service'))

    def test_remove_keeps_the_backend_selected_as_a_standalone_manager(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.alias.unlink()
        self.alias.symlink_to('/usr/lib/systemd/system/greetd.service')
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before | {'greetd'})
        self.assertEqual(self.alias.readlink(), Path('/usr/lib/systemd/system/greetd.service'))

    def test_remove_keeps_the_backend_running_as_a_standalone_manager(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.alias.unlink()
        (self.root / 'active-backend').touch()
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before | {'greetd'})

    def test_retry_keeps_the_backend_selected_during_interrupted_removal(self):
        before = self.packages()
        self.interrupt_after_login_removal('yes\n')
        self.alias.unlink()
        self.alias.symlink_to('../../../usr/lib/systemd/system/greetd.service')
        self.run_command('remove')
        self.assertEqual(self.packages(), before | {'greetd'})
        self.assertEqual(self.alias.readlink(), Path('../../../usr/lib/systemd/system/greetd.service'))

    def test_remove_finishes_after_components_were_uninstalled_separately(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-R', *sorted(COMPONENTS | {'limma-login'}))
        result = self.run_command('remove', answer='yes\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.alias.is_symlink())

    def test_keep_apps_after_separate_removal_with_only_required_dependencies_left(self):
        self.alias.symlink_to('other.service')
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-R', *sorted(COMPONENTS | {'library'}))
        result = self.run_command('remove', answer='\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        apps = {'firefox', 'kitty', 'luciole'}
        self.assertEqual(self.packages(), before | apps | {'common'})
        self.assertTrue(apps <= self.packages('-Qqe'))
        self.assertEqual(self.alias.readlink(), Path('other.service'))
        self.assertFalse(self.state.exists())

    def test_interrupted_cleanup_after_separate_removal_keeps_the_original_choice(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-R', *sorted(COMPONENTS | {'limma-login'}))
        subset = self.root / 'remove-subset'
        subset.write_text('library\n')
        self.run_command('remove', answer='\n', success=False)
        subset.unlink()
        result = self.run_command('remove', answer='yes\n')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before | {'firefox', 'kitty', 'luciole', 'common'})
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())

    def test_remove_finishes_when_all_recorded_packages_are_already_gone(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-R', *sorted(self.packages() - before))
        result = self.run_command('remove')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())
        self.assertIn('not installed', self.run_command('remove').stdout)

    def interrupt_after_login_removal(self, answer):
        self.run_command('install', self.local)
        flag = self.root / 'remove-subset'
        flag.write_text('limma-login\n')
        result = self.run_command('remove', answer=answer, success=False)
        self.assertEqual(result.returncode, 130)
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        flag.unlink()
        self.assertNotIn('limma-login', self.packages())
        self.assertIn('limma-desktop', self.packages())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)

    def test_partial_removal_retains_the_original_application_choice(self):
        before = self.packages()
        self.interrupt_after_login_removal('\n')
        result = self.run_command('remove', answer='yes\n')
        self.assertNotIn('[y/N]', result.stderr)
        apps = {'firefox', 'kitty', 'luciole'}
        self.assertEqual(self.packages(), before | apps | {'common'})
        self.assertTrue(apps <= self.packages('-Qqe'))
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())

    def test_partial_removal_finishes_without_replacing_a_new_manager(self):
        before = self.packages()
        self.interrupt_after_login_removal('yes\n')
        self.alias.unlink()
        self.alias.symlink_to('replacement.service')
        result = self.run_command('remove')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), Path('replacement.service'))
        self.assertFalse(self.state.exists())

    def test_reinstall_does_not_mistake_a_leftover_login_dependency_for_a_manager(self):
        before = self.packages()
        self.interrupt_after_login_removal('yes\n')
        vendor = self.root / 'usr/lib/systemd/system'
        (vendor / 'greetd.service').write_text('[Install]\nAlias=display-manager.service\n')
        result = self.run_command('check', self.local)
        self.assertIn('includes LIMMA Login', result.stdout)
        self.run_command('install', self.local)
        self.assertIn('limma-login', self.packages())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.alias.is_symlink())

    def test_reinstall_after_partial_removal_detects_a_new_manager(self):
        self.interrupt_after_login_removal('yes\n')
        vendor = self.root / 'usr/lib/systemd/system'
        for name in ('greetd.service', 'other.service'):
            (vendor / name).write_text('[Install]\nAlias=display-manager.service\n')
        self.alias.unlink()
        self.run_command('install', self.local)
        self.assertNotIn('limma-login', self.packages())
        self.assertFalse(self.alias.is_symlink())

    def interrupt_before_dependency_cleanup(self, answer, leave=None):
        before = self.packages()
        self.run_command('install', self.local)
        subset = COMPONENTS | {'limma-login'} if leave is None else self.packages() - before - leave
        flag = self.root / 'remove-subset'
        flag.write_text(''.join(name + '\n' for name in sorted(subset)))
        result = self.run_command('remove', answer=answer, success=False)
        self.assertEqual(result.returncode, 130)
        flag.unlink()
        self.assertFalse(self.packages() & COMPONENTS)
        self.assertIn('library', self.packages())
        return before

    def test_resume_after_the_last_desktop_package_was_removed(self):
        before = self.interrupt_before_dependency_cleanup('yes\n')
        result = self.run_command('remove')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())

    def test_remove_discards_only_abandoned_transaction_files(self):
        before = self.packages()
        self.run_command('install', self.local)
        for name in ('added.new', 'installing.new', 'removing.new'):
            (self.state / name).write_text('existing\n')
        unrelated = self.state / 'unrelated.new'
        unrelated.write_text('preserve\n')
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertEqual(list(self.state.iterdir()), [unrelated])
        self.assertEqual(unrelated.read_text(), 'preserve\n')

    def test_resume_keeps_promoted_packages_and_the_original_applications(self):
        before = self.interrupt_before_dependency_cleanup('\n')
        self.run_command('pacman', '-D', '--asexplicit', 'library')
        result = self.run_command('remove', answer='yes\n')
        self.assertNotIn('[y/N]', result.stderr)
        retained = {'firefox', 'kitty', 'luciole', 'library'}
        self.assertEqual(self.packages(), before | retained | {'common'})
        self.assertTrue(retained <= self.packages('-Qqe'))
        self.assertFalse(self.state.exists())

    def test_resume_when_the_only_remaining_dependency_became_shared(self):
        before = self.interrupt_before_dependency_cleanup('yes\n', leave={'library', 'common'})
        self.run_command('pacman', '-S', 'other-tool')
        self.run_command('remove')
        self.assertEqual(self.packages(), before | {'other-tool', 'library', 'common'})
        self.assertFalse(self.state.exists())

    def test_reinstall_reuses_the_unfinished_dependency_receipt(self):
        before = self.interrupt_before_dependency_cleanup('yes\n')
        vendor = self.root / 'usr/lib/systemd/system'
        (vendor / 'greetd.service').write_text('[Install]\nAlias=display-manager.service\n')
        self.run_command('install', self.local)
        self.assertIn('limma-login', self.packages())
        self.run_command('remove', answer='yes\n')
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_retry_after_marking_applications_fails_respects_replacement_manager(self):
        self.run_command('install', self.local)
        flag = self.root / 'reason-error'
        flag.touch()
        self.run_command('remove', answer='\n', success=False)
        flag.unlink()
        self.alias.unlink(missing_ok=True)
        self.alias.symlink_to('replacement.service')
        result = self.run_command('remove')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.alias.readlink(), Path('replacement.service'))
        self.assertTrue({'firefox', 'kitty', 'luciole'} <= self.packages('-Qqe'))
        self.assertFalse(self.state.exists())

    def test_reinstall_after_removal_keeps_the_previous_application_choice(self):
        before = self.packages()
        self.run_command('install', self.local)
        flag = self.root / 'stop-after-remove'
        flag.touch()
        self.run_command('remove', answer='\n', success=False)
        flag.unlink()
        self.assertNotIn('limma-login', self.packages())
        result = self.run_command('check', self.local)
        self.assertIn('includes LIMMA Login', result.stdout)
        self.assertTrue(self.alias.is_symlink())
        self.run_command('install', self.local)
        self.assertIn('limma-login', self.packages())
        self.assertEqual(self.alias.readlink(), LOGIN_UNIT)
        result = self.run_command('remove', answer='yes\n')
        self.assertNotIn('[y/N]', result.stderr)
        apps = {'firefox', 'kitty', 'luciole'}
        self.assertEqual(self.packages(), before | apps | {'common'})
        self.assertTrue(apps <= self.packages('-Qqe'))
        self.assertFalse(self.alias.is_symlink())
        self.assertFalse(self.state.exists())

    def test_remove_after_upgrade_restores_original_installation(self):
        self.run_command('pacman', '-S', 'firefox')
        self.alias.symlink_to('other.service')
        before = self.packages()
        for _ in range(2):
            self.run_command('install', self.local)
        result = self.run_command('remove', answer='Yes\n')
        self.assertEqual(result.stderr.count('[y/N]'), 1)
        self.assertEqual(self.packages(), before)
        self.assertEqual(self.alias.readlink(), Path('other.service'))
        self.assertFalse(self.state.exists())
        self.run_command('remove')

    def test_shared_and_promoted_dependencies_survive(self):
        before = self.packages()
        self.run_command('install', self.local)
        self.run_command('pacman', '-S', 'other-tool')
        self.run_command('pacman', '-D', '--asexplicit', 'common')
        self.alias.unlink()
        self.alias.symlink_to('replacement.service')
        self.run_command('remove', answer='y\n')
        self.assertEqual(self.packages(), before | {'other-tool', 'library', 'common'})
        self.assertEqual(self.alias.readlink(), Path('replacement.service'))

    def test_remove_when_every_package_was_installed_explicitly(self):
        self.run_command('pacman', '-S', 'firefox', 'kitty', 'luciole', 'library', 'greetd')
        before = self.packages()
        self.run_command('pacman', '-D', '--asexplicit', *sorted(before))
        self.run_command('install', self.local)
        self.assertEqual(self.packages(), self.packages('-Qqe'))
        result = self.run_command('remove')
        self.assertNotIn('[y/N]', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertFalse(self.state.exists())

    def test_failed_dependency_query_prevents_removal(self):
        self.run_command('install', self.local)
        before = self.packages()
        (self.root / 'query-error').touch()
        result = self.run_command('remove', success=False)
        self.assertIn('Cannot determine package install reasons', result.stderr)
        self.assertEqual(self.packages(), before)
        self.assertTrue(self.state.exists())

    def test_external_requirement_prevents_partial_removal(self):
        self.run_command('install', self.local)
        extra = archive(self.local, 'additional', 'limma-shell')
        self.run_command('pacman', '-U', extra)
        before = self.packages()
        self.run_command('remove', answer='yes\n', success=False)
        self.assertEqual(self.packages(), before)
        self.assertTrue(self.state.exists())
        self.assertTrue(self.alias.is_symlink())


if __name__ == '__main__':
    unittest.main()
