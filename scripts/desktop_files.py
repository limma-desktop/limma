# SPDX-License-Identifier: GPL-3.0-or-later
"""Install just the requested desktop component into its own package root."""
from pathlib import Path
import os
import re
import tempfile

ROOT = Path(__file__).resolve().parent.parent
COMPONENTS = ('session', 'shell', 'store', 'notes', 'login', 'sudo-key')


class Payload:
    def __init__(self, values, args):
        self.paths = values
        self.args = args
        self.files = {}
        self.prefix = Path(values['PREFIX'])
        self.bin = Path(values['BINDIR'])
        self.data = Path(values['DATADIR'])
        self.lib = Path(values['LIBEXECDIR'])
        self.share = self.prefix / 'share'
        self.units = self.prefix / 'lib/systemd'
        self.apps = self.share / 'applications'
        self.icons = self.share / 'icons/hicolor/scalable/apps'
        self.actions = self.share / 'polkit-1/actions'

    def add(self, source, destination, mode=0o644):
        destination = Path(destination)
        if not destination.is_absolute() or '..' in destination.parts:
            raise ValueError(f'Invalid package path: {destination}')
        if destination in self.files:
            raise ValueError(f'Duplicate package path: {destination}')
        if not isinstance(source, bytes):
            source = ROOT / source
        self.files[destination] = (source, mode)

    def copy(self, folder, names, destination, mode=0o644):
        for name in names.split():
            self.add(Path(folder) / name, destination / name, mode)

    def scripts(self, names):
        self.copy('scripts', names, self.bin, 0o755)

    def session(self):
        self.copy('scripts', 'session-apps.py session-cursor.py', self.lib)
        self.scripts('lili-session limma-session-import-environment limma-session-wallpaper')
        self.add('niri/lili.desktop', self.share / 'wayland-sessions/lili.desktop')
        self.copy('systemd', 'lili.service limma-shutdown.target limma-folder-handler.service', self.units / 'user')
        self.copy('systemd', 'limma-folder-handler.conf', self.units / 'user/graphical-session-pre.target.d')
        self.copy('niri', 'default.kdl theme.kdl shell.kdl fork.kdl fork-system.kdl fork-defaults.kdl fork-rules.kdl',
                  self.data / 'niri')
        self.add('packaging/limma-sudo-key/sudo-key.kdl', self.data / 'niri/sudo-key.kdl')
        self.add('packaging/limma-nvidia/session.sh', self.data / 'nvidia/session.sh')
        self.copy('packaging/limma-nvidia', 'graphics.py runtime.py', Path(self.paths['LIBDIR']) / 'nvidia')
        xdg = self.data / 'xdg'
        self.copy('packaging/limma-config', 'kdeglobals mimeapps.list', xdg)
        self.add('packaging/limma-config/limma-applications.menu', xdg / 'menus/limma-applications.menu')
        self.add('etc-skel/.config/qt6ct/qt6ct.conf', xdg / 'qt6ct/qt6ct.conf')
        self.add('hypr/hyprlock.conf', xdg / 'hypr/hyprlock.conf')
        self.add('fuzzel/fuzzel.ini', self.data / 'fuzzel/fuzzel.ini')
        self.add('etc-skel/.config/wpaperd/config.toml', self.data / 'wpaperd/config.toml')

    def shell(self):
        self.add(self.args.core_bin, self.bin / 'limma', 0o755)
        self.scripts('limma-autostart limma-config-path limma-idle limma-lock limma-machine-settings '
                     'limma-power limma-qt-check limma-report limma-session-files limma-session-update '
                     'limma-shell limma-shell-generations limma-shell-health limma-shell-trusted '
                     'limma-sleep-guard limma-terminal')
        self.scripts('limma-settings-about limma-settings-apps limma-settings-network '
                     'limma-settings-power limma-settings-privacy limma-settings-storage '
                     'limma-settings-users limma-settings-wallpaper')
        self.copy('scripts', 'limma_session_state.py limma_shell_tree.py '
                  'limma_lock_fallback.py limma_storage.py limma_mounts.py limma_report_redact.py '
                  'limma_privacy_portals.py users_home.py', self.lib)
        self.copy('scripts', 'limma-charge-limit limma-settings-users-root limma-wifi-password',
                  self.lib, 0o755)
        self.add('scripts/limma-wifi-recover', Path(self.paths['LIBDIR']) / 'limma-wifi-recover', 0o755)
        self.copy('update-manager', 'limma_package_lock.py limma_redaction.py', self.lib)
        self.copy('polkit', 'org.limma.charge-limit.policy org.limma.settings-users.policy '
                  'org.limma.storage.policy org.limma.wifi-password.policy org.limma.wifi-recovery.policy',
                  self.actions)
        self.copy('systemd', 'limma-shell.service limma-shell-heal.service limma-shell-recovery.service '
                  'limma-sleep-guard.service limma-idle.service', self.units / 'user')
        self.copy('systemd', 'limma-charge-limit.service', self.units / 'system')
        self.copy('systemd', '90-limma-charge-limit.rules', self.prefix / 'lib/udev/rules.d')
        self.add('packaging/limma-desktop/limma-lock.pam', '/etc/pam.d/limma-lock')
        self.copy('shell', 'limma-welcome.desktop limma-report.desktop', self.data / 'desktop/applications')
        self.copy('art/icons', 'limma-welcome.svg limma-report.svg', self.icons)
        self.copy('art/wallpaper', 'ring.png fallback.png ring-front.png train-frames.png train.json',
                  self.data / 'wallpaper')
        self.add('themes/catalog.json', self.data / 'themes/catalog.json')
        for preview in sorted((ROOT / 'themes/previews').glob('*.jpg')):
            self.add(preview, self.data / 'themes/previews' / preview.name)
        self.add('gtk/LIMMA/gtk-3.0/gtk.css', self.share / 'themes/LIMMA/gtk-3.0/gtk.css')
        self.add('kitty/theme.conf', self.data / 'kitty/theme.conf')
        self.add('qt6ct/limma.conf', self.data / 'qt6ct/limma.conf')
        # Keep build output and Python caches out of the retained shell tree.
        for path in sorted((ROOT / 'shell').rglob('*')):
            relative = path.relative_to(ROOT)
            if relative.as_posix() in ('shell/Platform.qml', 'shell/helpers/limma_paths.py',
                                       'shell/helpers/limma_i18n.py'):
                continue
            if path.name == 'qmldir' or path.suffix in ('.qml', '.js', '.py', '.json', '.png', '.svg', '.frag'):
                self.add(path, self.data / relative)
        for shader in sorted((ROOT / 'shell/shaders').glob('*.frag')):
            name = shader.name + '.qsb'
            self.add('.cache/shell-shaders/' + name, self.data / 'shell/shaders' / name)
        self.copy(self.args.capture_build, 'limma-capture-recorder', self.lib, 0o755)
        self.copy(self.args.capture_build, 'dmabuf.py', self.lib)
        self.copy(self.args.sudo_build, 'limma-sudo', self.bin, 0o755)
        plugin = self.data / 'shell/LIMMA/Sudo'
        self.copy(self.args.sudo_build / 'qml/LIMMA/Sudo', 'liblimmasudoplugin.so', plugin)
        self.copy('sudo', 'qmldir plugins.qmltypes', plugin)

    def notes(self):
        self.copy('notes', 'limma-notes', self.bin, 0o755)
        self.add('notes/backend.py', self.lib / 'notes-backend', 0o755)
        self.copy('notes', 'limma-notes.desktop', self.apps)
        self.copy('notes', 'limma-notes.svg', self.icons)
        self.copy('notes/ui', 'shell.qml', self.share / 'limma-notes/ui')
        self.copy('notes', 'limma-calendar-reminders.service limma-calendar-reminders.timer',
                  self.units / 'user')
        self.add(b'[Unit]\nWants=limma-calendar-reminders.timer\n',
                 self.units / 'user/lili.service.d/notes.conf')

    def store(self):
        self.scripts('limma-update')
        self.copy('update-manager', 'limma-store', self.bin, 0o755)
        self.copy('update-manager', 'limma-store.desktop', self.apps)
        self.copy('update-manager', 'limma-store.svg', self.icons)
        self.copy('update-manager', 'limma-shelf.json development-kits.json', self.share / 'limma-store')
        for page in sorted((ROOT / 'update-manager/ui').iterdir()):
            if page.suffix in ('.qml', '.js'):
                self.add(page, self.share / 'limma-store/ui' / page.name)
        self.copy('update-manager', 'limma-update.service limma-restore-index.service '
                  'limma-restore-index.timer', self.units / 'system')
        self.copy('update-manager', '00-limma-programs.rules', self.share / 'polkit-1/rules.d')
        for policy in sorted((ROOT / 'update-manager').glob('org.limma.*.policy')):
            self.add(policy, self.actions / policy.name)
        self.add('update-manager/programs.py', self.bin / 'limma-programs', 0o755)
        for source, installed in (
                ('backend', 'update-manager-backend'), ('apply', 'limma-update-apply'),
                ('restore', 'limma-update-restore'), ('programs_remove', 'limma-programs-remove'),
                ('programs_flatpak_apply', 'limma-programs-flatpak'),
                ('programs_install', 'limma-programs-install'),
                ('programs_aur_build', 'limma-programs-aur'), ('programs_undo', 'limma-programs-undo')):
            self.add(f'update-manager/{source}.py', self.lib / installed, 0o755)
        for module in ('catalog', 'flatpaks', 'reminder'):
            self.add(f'update-manager/{module}.py', self.lib / f'update_{module}.py')
        self.copy('update-manager', 'limma_update_root.py limma_update_errors.py limma_update_space.py '
                  'limma_update_inhibit.py restore.py programs_catalog.py programs_appstream.py '
                  'programs_arch.py programs_engine.py programs_flatpak.py programs_aur.py '
                  'programs_receipts.py programs_reviews.py programs_kits.py programs_webapps.py',
                  self.lib)

    def login(self):
        self.scripts('limma-greeter-compositor limma-greeter-provision limma-greeter-run limma-text-session')
        self.add('scripts/limma-login-wait', self.lib / 'limma-login-wait', 0o755)
        self.copy('greetd', 'config.toml niri.kdl graphics-failed.txt',
                  self.data / 'greetd')
        self.add('greetd/pam', '/usr/lib/pam.d/limma-greetd')
        self.add('greetd/pam-auth', '/usr/lib/pam.d/limma-greetd-auth')
        self.copy('greetd', 'limma-greeter.conf', self.prefix / 'lib/tmpfiles.d')
        self.copy('systemd', 'limma-login.service', self.units / 'system')
        self.copy('systemd', 'limma-greeter-wallpaper.path limma-greeter-wallpaper.service '
                  'limma-greeter-wallpaper-watch.service', self.units / 'user')
        self.add(b'[Unit]\nWants=limma-greeter-wallpaper.path limma-greeter-wallpaper-watch.service\n',
                 self.units / 'user/lili.service.d/login.conf')

    def sudo_key(self):
        self.copy(self.args.sudo_build, 'limma-sudo-broker', self.lib, 0o755)
        self.copy(self.args.sudo_build, 'pam_limma_sudo.so', self.prefix / 'lib/security')
        self.copy(self.args.sudo_build, 'limma-sudo.service limma-sudo-cleanup.service',
                  self.units / 'system')
        self.copy('sudo', 'limma-sudo-cleanup.timer', self.units / 'system')
        self.copy('packaging/limma-sudo-key', 'sudo-key.installed', self.data)
        # The selector and both fallback service paths belong to this package.
        self.add(self.args.sudo_build / 'limma-sudo-pam', '/usr/lib/pam.d/limma-sudo')
        self.add(self.args.sudo_build / 'limma-sudo-pam', '/etc/pam.d/limma-sudo')
        self.add('sudo/20-limma-pam', '/etc/sudoers.d/20-limma-pam', 0o440)

    def stage(self, root, substitute):
        for absolute, (source, mode) in self.files.items():
            if isinstance(source, bytes):
                data = source
            else:
                data = source.read_bytes()
                if b'\0' not in data:
                    text = substitute(data.decode('utf-8'), self.paths)
                    if re.search(r'@LIMMA_[A-Z_]+@', text):
                        raise ValueError(f'Unresolved install path in {source}')
                    data = text.encode('utf-8')
            destination = root / absolute.relative_to('/')
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.is_symlink():
                raise ValueError(f'Unexpected symlink in package root: {destination}')
            # Replace read-only files and running executables without changing linked copies.
            staged = tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.', delete=False)
            try:
                with staged:
                    staged.write(data)
                    staged.flush()
                    os.fchmod(staged.fileno(), mode)
                os.replace(staged.name, destination)
            except BaseException:
                Path(staged.name).unlink(missing_ok=True)
                raise


def install(args, values, substitute, modules):
    payload = Payload(values, args)
    getattr(payload, args.component.replace('-', '_'))()
    if args.component == 'shell':
        python, shell, qml = modules(values)
        payload.add(python.encode(), payload.lib / 'limma_paths.py')
        payload.add(shell.encode(), payload.lib / 'paths')
        payload.add(python.encode(), payload.data / 'shell/helpers/limma_paths.py')
        payload.add(qml.encode(), payload.data / 'shell/Platform.qml')
    old_mask = os.umask(0o022)
    try:
        payload.stage(args.install, substitute)
    finally:
        os.umask(old_mask)
