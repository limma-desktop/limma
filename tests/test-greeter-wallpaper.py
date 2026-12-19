#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unprivileged publication, real inotify updates and the greeter's read boundary.

All image/config fixtures are synthetic. No root, home reads, systemd or session bus.
The wallpaper helper's existing test remains unchanged for the C8/user code path.
"""
from runtime_fixture import runtime_path
import hashlib
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import errno
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from unittest.mock import patch, MagicMock
from urllib.parse import unquote, urlparse
from types import SimpleNamespace

from PIL import Image
import reaper
reaper.guard()  # nothing this test starts outlives it

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / 'shell/helpers'))
import wallpaper

spec = importlib.util.spec_from_file_location('publish_wallpaper', ROOT / 'shell/helpers/publish-wallpaper.py')
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
provision_spec = importlib.util.spec_from_loader('greeter_provision', SourceFileLoader('greeter_provision', str(ROOT / 'scripts/limma-greeter-provision')))
provisioner = importlib.util.module_from_spec(provision_spec)
provision_spec.loader.exec_module(provisioner)


def png(color, size=(24, 16)):
    output = io.BytesIO()
    Image.new('RGB', size, color).save(output, format='PNG')
    return output.getvalue()


def write_config(path, image, suffix=''):
    path.write_text('[default]\npath = ' + json.dumps(str(image)) + '\nmode = "center"\noffset = 0.5\n' + suffix)


def image_from(config):
    return Path(tomllib.loads(config.read_text())['default']['path'])


def until(predicate, message, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.04)
    raise AssertionError(message)


def purge_checks(base):
    for uid, mode, accepted in ((0, 0o755, True), (1000, 0o755, False), (0, 0o777, False)):
        with patch.object(provisioner.os, 'fstat', return_value=SimpleNamespace(st_uid=uid, st_mode=mode)):
            try:
                provisioner.require_root_directory(-1)
            except ValueError:
                assert not accepted
            else:
                assert accepted
    offline = base / 'purge-root'
    published_base = offline / 'var/lib/limma-greeter'
    users = published_base / 'users'
    output = users / 'fixture'
    (output / 'wpaperd').mkdir(parents=True)
    (output / 'wpaperd/config.toml').write_text('never read this as root')
    (output / 'wallpaper-fixture.image').write_bytes(b'published copy')
    os.mkfifo(output / 'never-open-fifo')
    state = published_base / 'state/state.json'
    state.parent.mkdir()
    state.write_text('selection state is retained')
    outside = base / 'outside-purge'
    outside.mkdir()
    sentinel = outside / 'private-source'
    sentinel.write_text('source is never opened or removed')
    (output / 'file-link').symlink_to(sentinel)
    os.link(sentinel, output / 'hard-link')
    (output / 'directory-link').symlink_to(outside, target_is_directory=True)
    original_open = os.open
    def directory_open(path, flags, *args, **kwargs):
        assert flags & os.O_DIRECTORY, ('purge attempted to open file contents', path)
        return original_open(path, flags, *args, **kwargs)
    # Simulate root identity/ownership checks only; every actual operation stays
    # inside this user-owned fixture. fchown is recorded, never performed as root.
    def root_context():
        stack = ExitStack()
        stack.enter_context(patch.object(provisioner.os, 'getuid', return_value=0))
        stack.enter_context(patch.object(provisioner.os, 'geteuid', return_value=0))
        stack.enter_context(patch.object(provisioner, 'require_root_directory'))
        stack.enter_context(patch.object(provisioner.os, 'open', side_effect=directory_open))
        ownership = stack.enter_context(patch.object(provisioner.os, 'fchown'))
        return stack, ownership
    context, ownership = root_context()
    with context:
        provisioner.purge_published(offline)
        assert ownership.call_count >= 4, ownership.call_args_list
        assert all(call.args[1:] == (0, 0) for call in ownership.call_args_list)
    assert not users.exists() and not list(published_base.glob('.purge-published-*'))
    assert sentinel.read_text() == 'source is never opened or removed'
    assert state.read_text() == 'selection state is retained'

    # Root-level users link is unlinked without opening its target.
    users.symlink_to(outside, target_is_directory=True)
    context, _ = root_context()
    with context:
        provisioner.purge_published(offline)
    assert not users.is_symlink() and sentinel.exists()
    # A symlink in the fixed ancestor chain is refused before any deletion.
    saved_base = published_base.with_name('saved-greeter')
    published_base.rename(saved_base)
    published_base.symlink_to(outside, target_is_directory=True)
    context, _ = root_context()
    with context:
        try:
            provisioner.purge_published(offline)
            raise AssertionError('purge followed a system ancestor symlink')
        except OSError:
            pass
    assert sentinel.exists()
    published_base.unlink()
    saved_base.rename(published_base)

    # Failure after detach must be explicit and leave a private quarantine.
    (output / 'wpaperd').mkdir(parents=True)
    (output / 'wpaperd/config.toml').write_text('interrupted copy')
    original_rmdir = os.rmdir
    def obstructed_rmdir(name, *args, **kwargs):
        if name == 'fixture':
            raise OSError(errno.ENOTEMPTY, 'simulated concurrent writer')
        return original_rmdir(name, *args, **kwargs)
    context, _ = root_context()
    error = io.StringIO()
    with context, patch.object(provisioner.os, 'rmdir', side_effect=obstructed_rmdir), \
            patch.object(sys, 'argv', ['provision', '--root', str(offline), '--purge-published']), redirect_stderr(error):
        assert provisioner.main() == 1
    assert 'purge incomplete' in error.getvalue()
    assert 'WARNING' in error.getvalue() and str(published_base) in error.getvalue()
    quarantines = list(published_base.glob('.purge-published-*'))
    assert not users.exists() and len(quarantines) == 1
    assert stat.S_IMODE(quarantines[0].stat().st_mode) == 0o700
    context, _ = root_context()
    with context:
        provisioner.purge_published(offline)
    assert not list(published_base.glob('.purge-published-*'))
    assert state.exists() and sentinel.exists()
    # A mounted/different-device subtree is refused before ownership changes.
    mount_parent = base / 'purge-device-check'
    (mount_parent / 'mounted').mkdir(parents=True)
    mount_fd = os.open(mount_parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with patch.object(provisioner.os, 'fchown') as ownership:
            try:
                provisioner.purge_tree(mount_fd, 'mounted', os.fstat(mount_fd).st_dev + 1,
                                      {'entries': 0, 'deadline': time.monotonic() + 10})
                raise AssertionError('purge crossed a filesystem boundary')
            except ValueError:
                pass
            ownership.assert_not_called()
            with patch.object(provisioner, 'mount_id', side_effect=[11, 12]):
                try:
                    provisioner.purge_tree(mount_fd, 'mounted', os.fstat(mount_fd).st_dev,
                                           {'entries': 0, 'deadline': time.monotonic() + 10})
                    raise AssertionError('purge crossed a bind mount on the same device')
                except ValueError as error:
                    assert 'mount' in str(error)
                ownership.assert_not_called()
    finally:
        os.close(mount_fd)
    assert (mount_parent / 'mounted').is_dir()
    users.mkdir()
    context, ownership = root_context()
    with context, patch.object(provisioner, 'mount_id', side_effect=[11, 12]):
        try:
            provisioner.purge_published(offline)
            raise AssertionError('purge detached a directory inside a mounted greeter root')
        except ValueError as error:
            assert 'mounted greeter' in str(error)
        ownership.assert_not_called()
    assert users.is_dir()
    # Uninstall never claims a directory owned by an unrelated account.
    actual_ids = (None, os.getuid(), os.getgid())
    context, _ = root_context()
    with context, patch.object(provisioner, 'account_ids', return_value=(None, actual_ids[1] + 1, actual_ids[2])):
        try:
            provisioner.purge_published(offline, uninstall=True)
            raise AssertionError('purge accepted private state with a different owner')
        except ValueError as error:
            assert 'unexpected greeter directory' in str(error)
    assert not users.exists() and state.exists()
    # A subsequent wallpaper purge leaves interrupted private cleanup for uninstall.
    (published_base / 'cache/fixture').mkdir(parents=True)
    context, _ = root_context()
    with context, patch.object(provisioner, 'account_ids', return_value=actual_ids):
        with patch.object(provisioner.os, 'rmdir', side_effect=obstructed_rmdir):
            try:
                provisioner.purge_published(offline, uninstall=True)
                raise AssertionError('incomplete service cleanup reported success')
            except OSError as error:
                assert error.errno == errno.ENOTEMPTY
        provisioner.purge_published(offline)
        assert len(list(published_base.glob('.purge-private-*'))) == 1
        provisioner.purge_published(offline, uninstall=True)
        assert not published_base.exists() and sentinel.exists()
    # The entry bound must also bound enumeration: never materialize an entire
    # user-controlled directory before checking the deletion budget.
    limited = mount_parent / 'limited'
    limited.mkdir()
    for name in ('first', 'second', 'third'):
        (limited / name).write_bytes(b'bounded fixture')
    original_scandir = os.scandir
    enumeration = {'yielded': 0, 'closed': False}
    class BoundedEntries:
        def __init__(self, descriptor):
            self.iterator = original_scandir(descriptor)
        def __enter__(self):
            return self
        def __iter__(self):
            return self
        def __next__(self):
            enumeration['yielded'] += 1
            assert enumeration['yielded'] <= 2, 'purge eagerly enumerated past its budget'
            return next(self.iterator)
        def __exit__(self, *exception):
            self.iterator.close()
            enumeration['closed'] = True
    mount_fd = os.open(mount_parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with patch.object(provisioner.os, 'fchown'), \
                patch.object(provisioner.os, 'scandir', side_effect=BoundedEntries), \
                patch.object(provisioner.os, 'listdir', side_effect=AssertionError('eager purge enumeration')):
            try:
                provisioner.purge_tree(mount_fd, 'limited', os.fstat(mount_fd).st_dev,
                                      {'entries': 4094, 'deadline': time.monotonic() + 10})
                raise AssertionError('purge exceeded its entry budget')
            except ValueError as error:
                assert str(error) == 'purge limit'
    finally:
        os.close(mount_fd)
    assert enumeration == {'yielded': 2, 'closed': True}
    assert len(list(limited.iterdir())) == 2
    # An old install without this tree is a harmless no-op, even in staging.
    provisioner.purge_published(base / 'old-install')


def stage_login(base):
    """Verify the split installation without exposing a system directory to the test."""
    stage = base / 'staged'
    existing = ('etc/niri/config.kdl', 'etc/greetd/config.toml', 'etc/pam.d/greetd',
                'etc/os-release', 'etc/xdg/limma/settings.toml')
    for filename in existing:
        target = stage / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('local settings')

    def install(component):
        subprocess.run(['make', '-s', 'install-' + component, 'PREFIX=/usr', f'DESTDIR={stage}'],
                       cwd=ROOT, check=True)
        assert {path.relative_to(stage).as_posix() for path in (stage / 'etc').rglob('*')
                if not path.is_dir()} == set(existing)
        assert all((stage / name).read_text() == 'local settings' for name in existing)

    units = stage / 'usr/lib/systemd'
    provision = stage / 'usr/bin/limma-greeter-provision'
    wants = units / 'user/lili.service.d/login.conf'
    install('session')
    assert not provision.exists() and not wants.exists()
    install('login')
    assert os.access(provision, os.X_OK)
    assert (stage / 'usr/lib/pam.d/limma-greetd').is_file()
    assert 'limma-greeter-provision --pam-session' in (stage / 'usr/lib/pam.d/limma-greetd').read_text()
    assert 'Alias=display-manager.service' in (units / 'system/limma-login.service').read_text()
    for name in ('limma-greeter-wallpaper.path', 'limma-greeter-wallpaper-watch.service'):
        assert name in wants.read_text() and (units / 'user' / name).is_file()
    assert not (stage / 'var/lib/limma-greeter').exists()
    return stage


def package_removal_checks(base):
    """Run the login removal script against a temporary filesystem without elevated access."""
    package = ROOT / 'packaging/limma-config'
    login = (package / 'PKGBUILD').read_text().split('package_limma-login() {', 1)[1].split('}', 1)[0]
    assert 'install=limma-login.install' in login
    scriptlet = package / 'limma-login.install'
    provisioner_path = '/usr/bin/limma-greeter-provision'
    assert scriptlet.read_text().count(provisioner_path) == 1
    assert subprocess.run(['bash', '-n', str(scriptlet)]).returncode == 0
    if shutil.which('shellcheck'):
        lint = subprocess.run(['shellcheck', '-s', 'bash', str(scriptlet)], capture_output=True, text=True)
        assert lint.returncode == 0, lint.stdout
    fixture = base / 'package-removal'
    empty_path = fixture / 'no-commands'
    empty_path.mkdir(parents=True)
    log = fixture / 'calls.jsonl'
    command = fixture / 'provisioner'
    copy = fixture / scriptlet.name
    copy.write_text(scriptlet.read_text().replace(provisioner_path, str(command)))
    environment = {'PATH': str(empty_path), 'FIXTURE_LOG': str(log),
                   'FIXTURE_PROVISIONER': str(ROOT / 'scripts/limma-greeter-provision')}

    def calls():
        lines = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return [json.loads(line) for line in lines]

    def scriptlet_run(script, **extra):
        # As libalpm runs it: source the file, call one function with the old version.
        return subprocess.run([shutil.which('bash'), '-c', '. "$1"; ' + script, 'scriptlet', str(copy), '0.1.2-1'],
                              env=environment | extra, cwd=fixture, capture_output=True, text=True, timeout=30)

    # No side effects while sourcing or upgrading. Only removal purges the copies.
    listed = scriptlet_run('declare -F')
    assert listed.returncode == 0 and not listed.stderr, listed
    assert listed.stdout.splitlines() == ['declare -f pre_remove'], listed.stdout
    assert calls() == []
    warning = 'LIMMA Login could not remove all service data from /var/lib/limma-greeter.\n'
    # No external PATH commands are available during this test.
    command.write_text('#!' + sys.executable + '''
import json, os, sys
with open(os.environ['FIXTURE_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
sys.exit(int(os.environ['FIXTURE_EXIT']))
''')
    command.chmod(0o700)
    for status, expected in (('0', ''), ('1', warning)):
        result = scriptlet_run('pre_remove "$2"', FIXTURE_EXIT=status)
        assert (result.returncode, result.stdout, result.stderr) == (0, '', expected), result
        assert calls() == [['--root', '/', '--purge-installation']]
    command.unlink()
    result = scriptlet_run('pre_remove "$2"')
    assert result.returncode == 0 and result.stderr.endswith(warning), result
    assert calls() == []

    # The real purge, given the root the scriptlet names (pacman chroots into its --root first).
    # Simulated root, as in purge_checks: it may open directories only, never file contents.
    command.write_text('#!' + sys.executable + '''
import importlib.util, json, os, sys
from importlib.machinery import SourceFileLoader
from unittest.mock import patch, MagicMock
sys.dont_write_bytecode = True
with open(os.environ['FIXTURE_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
assert sys.argv[1:] == ['--root', '/', '--purge-installation'], sys.argv
spec = importlib.util.spec_from_loader('provisioner', SourceFileLoader('provisioner', os.environ['FIXTURE_PROVISIONER']))
provisioner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provisioner)
ids = (None, os.getuid(), os.getgid())
provisioner.account_ids = lambda root, user: ids
original_open = os.open
def directory_open(path, flags, *args, **kwargs):
    assert flags & os.O_DIRECTORY, ('purge opened file contents', path)
    return original_open(path, flags, *args, **kwargs)
sys.argv[1:] = ['--root', os.environ['FIXTURE_ROOT'], '--purge-installation']
with patch.object(provisioner.os, 'getuid', return_value=0), patch.object(provisioner.os, 'geteuid', return_value=0), \\
        patch.object(provisioner, 'require_root_directory'), patch.object(provisioner.os, 'fchown'), \\
        patch.object(provisioner.os, 'open', side_effect=directory_open):
    sys.exit(provisioner.main())
''')
    command.chmod(0o700)

    def tree(root):
        # Every entry with its type, mode and contents or link target; link counts are left out.
        entries = {}
        for directory, names, files in os.walk(root):
            for name in names + files:
                path = Path(directory, name)
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    value = os.readlink(path)
                elif stat.S_ISREG(info.st_mode):
                    value = path.read_bytes()
                else:
                    value = None
                entries[str(path.relative_to(root))] = (stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode), value)
        return entries

    root = fixture / 'root'
    greeter = root / 'var/lib/limma-greeter'
    person = root / 'home/fixture'
    (person / 'Pictures').mkdir(parents=True, mode=0o700)
    (person / 'Pictures/PRIVATE_WALLPAPER.png').write_bytes(png('red'))
    (person / 'Pictures/linked.png').write_bytes(png('blue'))
    (person / '.config/wpaperd').mkdir(parents=True)
    write_config(person / '.config/wpaperd/config.toml', person / 'Pictures/PRIVATE_WALLPAPER.png')
    (root / 'var/lib/other').mkdir(parents=True)
    (root / 'var/lib/other/data').write_text('another package')
    greeter.mkdir(mode=0o755)
    published = greeter / 'users/fixture'
    (published / 'wpaperd').mkdir(parents=True)
    (published / 'wpaperd/config.toml').write_text('path = "published copy"\n')
    (published / 'wallpaper-fixture.png').write_bytes(png('red'))
    # Links a person could leave in their publishing directory: removed as entries only.
    (published / 'file-link').symlink_to(person / 'Pictures/PRIVATE_WALLPAPER.png')
    (published / 'directory-link').symlink_to(person / 'Pictures', target_is_directory=True)
    os.link(person / 'Pictures/linked.png', published / 'hard-link')
    for name in ('state', 'handoff', 'home', 'cache', 'config', 'data'):
        (greeter / name).mkdir(mode=0o700)
        (greeter / name / 'service-data').write_text('greeter ' + name)
    (greeter / 'cache/linked').symlink_to(person / 'Pictures', target_is_directory=True)
    before = tree(root)
    first = scriptlet_run('pre_remove "$2"', FIXTURE_ROOT=str(root))
    assert first.returncode == 0 and first.stderr == '', first
    assert 'Published wallpaper copies removed' in first.stdout, first
    after = tree(root)
    # Personal files and other packages survive the complete login removal.
    expected = {path: entry for path, entry in before.items()
                if path != 'var/lib/limma-greeter' and not path.startswith('var/lib/limma-greeter/')}
    assert after == expected, (set(expected) ^ set(after), [path for path in after if after[path] != expected.get(path)])
    # Idempotent: a repeated removal finds nothing and changes nothing.
    second = scriptlet_run('pre_remove "$2"', FIXTURE_ROOT=str(root))
    assert second.returncode == 0 and second.stderr == '', second
    assert tree(root) == after
    assert calls() == [['--root', '/', '--purge-installation']] * 2
    greeter.mkdir()
    (greeter / 'local-file').write_text('retained')
    (greeter / 'state').mkdir()
    result = scriptlet_run('pre_remove "$2"', FIXTURE_ROOT=str(root))
    assert not result.stderr and not (greeter / 'state').exists(), result
    assert (greeter / 'local-file').read_text() == 'retained'
    (greeter / 'cache').symlink_to(person / 'Pictures', target_is_directory=True)
    before = tree(root)
    result = scriptlet_run('pre_remove "$2"', FIXTURE_ROOT=str(root))
    assert result.stderr.endswith(warning) and tree(root) == before, result
    assert calls() == [['--root', '/', '--purge-installation']] * 2
    # A root that never had a greeter, and one whose users entry is unsafe, stay untouched.
    for name in ('never-provisioned', 'unsafe-users'):
        other = fixture / name
        (other / 'var/lib').mkdir(parents=True)
        if name == 'unsafe-users':
            (other / 'var/lib/limma-greeter').mkdir()
            (other / 'var/lib/limma-greeter/users').write_text('not a directory')
        before = tree(other)
        result = scriptlet_run('pre_remove "$2"', FIXTURE_ROOT=str(other))
        assert result.returncode == 0 and tree(other) == before, result
        assert result.stderr.endswith(warning) == (name == 'unsafe-users'), result
        assert calls() == [['--root', '/', '--purge-installation']]


def default_config_checks(base, stage):
    """The session ships a fallback without creating a personal configuration."""
    skel = (stage / 'usr/share/limma/wpaperd/config.toml').read_text()
    installed = '"/usr/share/limma/wallpaper/'
    assert installed in skel
    config_home = base / 'default-config'
    config = config_home / 'wpaperd/config.toml'
    config.parent.mkdir(parents=True)
    config.write_text(skel.replace(installed, json.dumps(str(ROOT / 'art/wallpaper'))[:-1] + '/'))
    destination = base / 'default-published'
    destination.mkdir(mode=0o750)
    destination.chmod(0o2750)
    with patch.dict(os.environ, XDG_CONFIG_HOME=str(config_home)):
        assert publisher.paths()[0] == config
    assert publisher.publish(config, destination) == {'state': 'published', 'images': 1}
    published = tomllib.loads((destination / 'wpaperd/config.toml').read_text())
    image = Path(next(iter(published.values()))['path'])
    assert image.parent == destination
    assert image.read_bytes() == (ROOT / 'art/wallpaper/fallback.png').read_bytes()
    with patch.dict(os.environ, LIMMA_GREETER_WALLPAPER_ROOT=str(destination), XDG_CACHE_HOME=str(base / 'default-cache'),
                    XDG_CONFIG_HOME='/home/DO_NOT_READ/config', HOME='/home/DO_NOT_READ'):
        assert wallpaper.texture(80, 50, 1, 'Fixture', 'sharp')['state'] == 'ready'


def look_publication_checks(base):
    """The look the login screen shows before the password (0.9): the session copies only the
    theme, accent, switch times and cursor of settings.toml next to the published wallpaper, and the
    login screen's reader accepts exactly that copy."""
    state_spec = importlib.util.spec_from_file_location('greeter_state_look', ROOT / 'shell/helpers/greeter-state.py')
    reader = importlib.util.module_from_spec(state_spec)
    state_spec.loader.exec_module(reader)
    home = base / 'look-home'
    settings = home / 'limma/settings.toml'
    settings.parent.mkdir(parents=True)
    destination = base / 'look-users/person'
    destination.mkdir(parents=True, mode=0o750)
    destination.chmod(0o2750)
    copy = destination / 'look.json'
    with patch.dict(os.environ, XDG_CONFIG_HOME=str(home)):
        assert publisher.settings_path() == settings

    def seen():
        return reader.look(SimpleNamespace(users=destination.parent), 'person', os.getuid())

    # Nothing chosen yet: an empty copy, which the login screen reads as its default look.
    assert publisher.publish_look(settings, destination) == {'state': 'published'}
    assert json.loads(copy.read_text()) == {'version': 1} and seen() == {}
    assert stat.S_IMODE(copy.stat().st_mode) == 0o640
    settings.write_text('schema_version = 1\n\n[appearance]\ngaps = 8\nwallpaper = "/home/PRIVATE/Pictures/me.png"\n'
                        'theme = "light"\naccent = "teal"\nlight_time = "06:30"\ndark_time = "20:15"\ncursor = "dark"\n\n'
                        '[defaults]\nbrowser = "PRIVATE.desktop"\n')
    assert publisher.publish_look(settings, destination) == {'state': 'published'}
    assert 'PRIVATE' not in copy.read_text() and 'gaps' not in copy.read_text()
    look = dict(theme='light', accent='teal', light_time='06:30', dark_time='20:15', cursor='dark')
    assert json.loads(copy.read_text()) == dict(look, version=1) and seen() == look
    for cursor in ('automatic', 'white', 'dark', 'limma', 'custom'):
        settings.write_text('schema_version = 1\n[appearance]\ncursor = "' + cursor + '"\n')
        assert publisher.publish_look(settings, destination) == {'state': 'published'}
        assert seen() == ({'cursor': cursor} if cursor in ('automatic', 'white', 'dark') else {})
    # Values outside the fixed forms never cross; a broken file keeps the last good copy.
    settings.write_text('schema_version = 1\n[appearance]\ntheme = "neon"\naccent = "Rose!"\nlight_time = "7"\n')
    assert publisher.publish_look(settings, destination) == {'state': 'published'}
    assert seen() == {}
    settings.write_text('schema_version = 1\n[appearance]\ntheme = "dark"\naccent = "rose"\n')
    publisher.publish_look(settings, destination)
    settings.write_text('[appearance\ntheme = "light"')
    assert publisher.look_attempt(settings, destination) == {'state': 'refused', 'reason': 'config_invalid'}
    settings.write_text('schema_version = 2\n[appearance]\ntheme = "light"\n')
    assert publisher.look_attempt(settings, destination)['state'] == 'refused'
    assert seen() == dict(theme='dark', accent='rose')
    linked = home / 'linked/limma'
    linked.parent.mkdir()
    linked.symlink_to(settings.parent, target_is_directory=True)
    assert publisher.look_attempt(linked / 'settings.toml', destination)['state'] == 'refused'
    assert seen() == dict(theme='dark', accent='rose')
    # The copy goes only into a published directory made for this account (2750).
    settings.write_text('schema_version = 1\n[appearance]\ntheme = "dark"\naccent = "rose"\n')
    destination.chmod(0o750)
    assert publisher.look_attempt(settings, destination) == {'state': 'refused', 'reason': 'output_permissions'}
    destination.chmod(0o2750)

    # The session's watcher follows Settings: a real kernel watch on settings.toml.
    config = home / 'wpaperd/config.toml'
    watcher_code = ('import importlib.util,sys; sys.path.insert(0,sys.argv[1]); '
                    's=importlib.util.spec_from_file_location("publisher",sys.argv[2]); '
                    'm=importlib.util.module_from_spec(s); s.loader.exec_module(m); '
                    'm.watch(m.Path(sys.argv[3]),m.Path(sys.argv[4]),m.Path(sys.argv[5]))')
    watcher = subprocess.Popen([sys.executable, '-B', '-c', watcher_code,
                                str(ROOT / 'shell/helpers'), str(ROOT / 'shell/helpers/publish-wallpaper.py'),
                                str(config), str(destination), str(settings)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        until(lambda: seen() == dict(theme='dark', accent='rose'), 'watcher did not publish the look at start')
        replacement = settings.with_name('.settings.new')
        replacement.write_text('schema_version = 1\n[appearance]\ntheme = "light"\naccent = "violet"\n')
        replacement.replace(settings)
        until(lambda: seen() == dict(theme='light', accent='violet'), 'watcher did not follow a changed look')
        settings.unlink()
        until(lambda: seen() == {}, 'watcher did not return to the default look')
        assert watcher.poll() is None
    finally:
        watcher.terminate()
        watcher.communicate(timeout=5)
    unit = (ROOT / 'systemd/limma-greeter-wallpaper.path').read_text()
    assert 'PathChanged=%h/.config/limma/settings.toml' in unit


def pam_account_provision_checks():
    root = ROOT
    assert 'session    optional    pam_exec.so quiet /usr/bin/python3 -I /usr/bin/limma-greeter-provision --pam-session' in (root / 'greetd/pam').read_text()
    path = root / 'scripts/limma-greeter-provision'
    spec = importlib.util.spec_from_loader('login_provision', SourceFileLoader('login_provision', str(path)))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    with patch.object(tool, 'provision') as provision, patch.object(tool.sys, 'argv', ['provision', '--pam-session']):
        for user in ('first', 'second'):
            with patch.dict(os.environ, {'PAM_TYPE': 'open_session', 'PAM_USER': user}):
                assert tool.main() == 0
            provision.assert_called_with(Path('/'), user)
        assert provision.call_count == 2
        for event, user in (('close_session', 'second'), ('open_session', 'greeter'), ('open_session', 'root'), ('open_session', '')):
            with patch.dict(os.environ, {'PAM_TYPE': event, 'PAM_USER': user}):
                assert tool.main() == 0
        assert provision.call_count == 2


def current_selection_checks(base, mode):
    source = base / ('current-selection-' + mode)
    config = source / 'wpaperd/config.toml'
    config.parent.mkdir(parents=True)
    stale = source / 'old.png'
    ring = source / 'ring.png'
    managed = source / 'chosen.png'
    for path, color in ((stale, 'red'), (ring, 'blue'), (managed, 'green')):
        path.write_bytes(png(color))
    write_config(config, stale)
    original = config.read_bytes()
    destination = source / 'published'
    status = {'mode': mode, 'load_state': 'ready', 'files': {'ring': str(ring)}}
    connection = MagicMock()
    connection.__enter__.return_value = connection
    def response():
        connection.recv.return_value = (json.dumps({'Ok': {'LimmaWallpaper': status}}) + '\n').encode()
    response()
    environment = dict(XDG_CONFIG_HOME=str(source), XDG_CACHE_HOME=str(source / 'cache'), HOME=str(source),
                       NIRI_SOCKET=str(source / 'socket'), LIMMA_GREETER_WALLPAPER_ROOT='')
    with patch.dict(os.environ, environment), patch.object(wallpaper.socket, 'socket', return_value=connection):
        destination.mkdir(mode=0o2750)
        destination.chmod(0o2750)
        status['load_state'] = 'loading'
        response()
        assert publisher.attempt(config, destination) == {'state': 'pending'}
        assert not (destination / 'wpaperd/config.toml').exists(), 'never publish the stale photo during ring startup'
        delays = []
        class Finished(Exception):
            pass
        def changed(delay):
            delays.append(delay)
            if len(delays) == 1:
                status['load_state'] = 'ready'
                response()
                return False
            raise Finished()
        notifier = MagicMock()
        notifier.changed.side_effect = changed
        with patch.object(publisher, 'Inotify', return_value=notifier), patch.object(publisher.time, 'sleep'):
            try:
                publisher.watch(config, destination)
            except Finished:
                pass
        assert delays == [.85, 30], 'pending ring retries within one second, then returns to normal watching'
        assert (destination / 'wpaperd/config.toml').exists()
        # A ring that never finishes loading still gives the login screen a picture, once.
        (destination / 'wpaperd/config.toml').unlink()
        status['load_state'] = 'loading'
        response()
        clock = [100.]
        delays.clear()
        def stalled(delay):
            delays.append(delay)
            clock[0] += 1.25  # Exact in binary: the tenth second is reached on the ninth try.
            if len(delays) == 14:
                raise Finished()
            return False
        notifier.changed.side_effect = stalled
        with patch.object(publisher, 'Inotify', return_value=notifier), patch.object(publisher.time, 'sleep'), \
                patch.object(publisher.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(publisher, 'attempt', wraps=publisher.attempt) as attempts, \
                patch.object(publisher, 'start_image_daemon') as started:
            try:
                publisher.watch(config, destination)
            except Finished:
                pass
        assert delays == [.85] * 8 + [30] * 6, delays
        assert [call.kwargs.get('wait', True) for call in attempts.call_args_list].count(False) == 1, 'one static fallback'
        published = tomllib.loads((destination / 'wpaperd/config.toml').read_text())
        assert Path(published['default']['path']).read_bytes() == ring.read_bytes(), 'the resolved loading ring is published'
        started.assert_not_called()
        # A compositor wallpaper that fails later gets the image daemon back once per failure.
        sequence = ['failed', 'failed', 'ready', 'failed']
        status['load_state'] = sequence[0]
        response()
        delays.clear()
        def flapping(delay):
            delays.append(delay)
            if len(delays) == len(sequence):
                raise Finished()
            status['load_state'] = sequence[len(delays)]
            response()
            return False
        notifier.changed.side_effect = flapping
        with patch.object(publisher, 'Inotify', return_value=notifier), patch.object(publisher.time, 'sleep'), \
                patch.object(publisher, 'start_image_daemon') as started:
            try:
                publisher.watch(config, destination)
            except Finished:
                pass
        assert started.call_count == 2, f'one image daemon start per {mode} failure, never a loop'
        with patch.dict(os.environ, {'NIRI_SOCKET': ''}):
            assert publisher.compositor_wallpaper_failed() is None
        for outcome in (MagicMock(returncode=0), FileNotFoundError(), subprocess.TimeoutExpired('limma-autostart', 5)):
            with patch.object(publisher.subprocess, 'run', side_effect=[outcome]) as run:
                publisher.start_image_daemon()
            # The login opt-out of the wallpaper is honoured; the compositor owns the daemon.
            assert run.call_args.args[0] == ['limma-autostart', 'wallpaper', 'limma-session-wallpaper', '--spawn']
        status['load_state'] = 'failed'
        response()
        assert list(publisher.prepare_publication(config, destination)[0].values()) == [stale.read_bytes()], 'failed assets retain the image daemon fallback'
        status['load_state'] = 'ready'
        response()
        images, published = publisher.prepare_publication(config, destination)
        assert list(images.values()) == [ring.read_bytes()], 'visible ring overrides obsolete wpaperd photo'
        status['files']['ring'] = '~/ring.png'
        response()
        images, published = publisher.prepare_publication(config, destination)
        assert list(images.values()) == [ring.read_bytes()], 'a ~ ring path is expanded as niri does'
        status['files']['ring'] = str(ring)
        response()
        result = wallpaper.texture(24, 16, 1, 'Fixture', 'sharp')
        assert result['state'] == 'ready'
        assert Image.open(Path(unquote(urlparse(result['texture']).path))).getpixel((12, 8)) == (0, 0, 255)
        assert ring in publisher.watch_paths(config)
        settings = source / 'limma/settings.toml'
        settings.parent.mkdir()
        settings.write_text('schema_version = 1\n[appearance]\nwallpaper = ' + json.dumps(str(managed)))
        assert settings in publisher.watch_paths(config)
        status['mode'] = 'image'
        response()
        assert list(publisher.prepare_publication(config, destination)[0].values()) == [managed.read_bytes()]
        settings.unlink()
        assert list(publisher.prepare_publication(config, destination)[0].values()) == [stale.read_bytes()]
        connection.recv.return_value = b'not json\n'
        assert wallpaper.current_wallpaper_config(source) is None
        connection.recv.return_value = b'x' * wallpaper.MAX_CONFIG
        assert wallpaper.current_wallpaper_config(source) is None
        connection.connect.side_effect = TimeoutError()
        assert wallpaper.current_wallpaper_config(source) is None
        assert publisher.attempt(config, destination) == {'state': 'pending'}
        connection.reset_mock()
        with patch.dict(os.environ, LIMMA_GREETER_WALLPAPER_ROOT=str(source)):
            assert wallpaper.texture(24, 16, 1, 'Fixture', 'sharp')['state'] == 'ready'
            connection.connect.assert_not_called()
    assert config.read_bytes() == original, 'selection never rewrites personal configuration'


def main():
    # Inside a live session the real compositor would answer the fixtures' wallpaper queries.
    os.environ.pop('NIRI_SOCKET', None)
    pam_account_provision_checks()
    assert os.getuid() != 0, 'run publishing tests as an ordinary user'
    (ROOT / '.cache').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='cw-', dir=ROOT / '.cache') as temporary:
        base = Path(temporary)
        source = base / 'private-home'
        source.mkdir(mode=0o700)
        config = source / 'config.toml'
        image = source / 'PRIVATE_WALLPAPER.png'
        image.write_bytes(png('red'))
        destination = base / 'published'
        destination.mkdir(mode=0o750)
        destination.chmod(0o2750)
        published_config = destination / 'wpaperd/config.toml'
        cache = base / 'cache'
        environment = dict(os.environ, LIMMA_GREETER_WALLPAPER_ROOT=str(destination),
                           XDG_CONFIG_HOME='/home/DO_NOT_READ/config', HOME='/home/DO_NOT_READ',
                           XDG_CACHE_HOME=str(cache))

        def render():
            with patch.dict(os.environ, environment):
                return wallpaper.texture(80, 50, 1, 'Fixture', 'sharp')

        assert publisher.attempt(config, destination)['state'] == 'unpublished'
        assert render()['state'] == 'config_missing', 'no copy selects the existing flat fallback'
        write_config(config, image)
        assert publisher.publish(config, destination) == {'state': 'published', 'images': 1}
        published = image_from(published_config)
        assert published.read_bytes() == image.read_bytes()
        assert str(source) not in published_config.read_text()
        assert stat.S_IMODE(published.stat().st_mode) == 0o640
        assert stat.S_IMODE(published_config.stat().st_mode) == 0o640
        assert stat.S_IMODE(published_config.parent.stat().st_mode) == 0o2750
        # A login/start with the same data keeps both inodes, allowing warm crops.
        before_image = published.stat()
        before_config = published_config.stat()
        publisher.publish(config, destination)
        assert (published.stat().st_ino, published.stat().st_mtime_ns) == (before_image.st_ino, before_image.st_mtime_ns)
        assert (published_config.stat().st_ino, published_config.stat().st_mtime_ns) == (before_config.st_ino, before_config.st_mtime_ns)
        with patch.object(wallpaper, 'open_no_symlinks', wraps=wallpaper.open_no_symlinks) as opens:
            assert render()['state'] == 'ready'
            assert all(Path(call.args[0]).is_relative_to(destination) for call in opens.call_args_list)
        assert not list(base.glob('**/.publish-*')), 'no incomplete atomic writes'

        # Missing selected source or config revokes the public-facing copy. An
        # editor's brief delete/replace gap is rechecked before removing anything.
        private_bytes = image.read_bytes()
        image.unlink()
        assert publisher.attempt(config, destination)['state'] == 'unpublished'
        assert not published_config.exists() and not list(destination.glob('wallpaper-*.image'))
        assert render()['state'] == 'config_missing'
        image.write_bytes(private_bytes)
        publisher.publish(config, destination)
        source_config = config.read_bytes()
        config.unlink()
        assert publisher.attempt(config, destination)['state'] == 'unpublished'
        assert render()['state'] == 'config_missing'
        config.write_bytes(source_config)
        publisher.publish(config, destination)
        original_bytes = published_config.read_bytes()
        config.unlink()
        replacement = threading.Timer(.04, lambda: config.write_bytes(source_config))
        replacement.start()
        try:
            assert publisher.attempt(config, destination)['state'] == 'published'
        finally:
            replacement.join()
        assert published_config.read_bytes() == original_bytes

        # Both sides restrict plugin selection before load. Even a syntactically
        # recognizable EPS with malformed PostScript must never launch Ghostscript.
        eps = source / 'private-malformed.eps'
        eps.write_bytes(b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 24 16\nmalformed-postscript\nshowpage\n')
        write_config(config, eps)
        with patch('subprocess.Popen') as spawned:
            assert publisher.attempt(config, destination)['state'] == 'refused'
            unsafe_copy = destination / 'direct-upload.image'
            unsafe_copy.write_bytes(eps.read_bytes())
            write_config(published_config, unsafe_copy)
            assert render()['state'] == 'image_invalid'
            spawned.assert_not_called()
        unsafe_copy.unlink()
        write_config(config, image)
        publisher.publish(config, destination)
        # PNG, JPEG and WebP remain supported and revalidated in restricted mode.
        for format_name in ('JPEG', 'WEBP'):
            candidate = source / ('accepted-' + format_name)
            Image.new('RGB', (24, 16), 'red').save(candidate, format=format_name)
            write_config(config, candidate)
            assert publisher.publish(config, destination)['state'] == 'published'
            assert render()['state'] == 'ready'
        write_config(config, image)
        publisher.publish(config, destination)

        original_config = published_config.read_bytes()
        # Refused source selections revoke the old picture. Refusals before a
        # safe destination is opened cannot modify it.
        def refused(revoked=False):
            assert publisher.attempt(config, destination)['state'] == 'refused'
            if revoked:
                assert not published_config.exists()
            elif published_config.exists() and not published_config.is_symlink():
                assert published_config.read_bytes() == original_config

        config_link = source / 'config-link.toml'
        config_link.symlink_to(config)
        assert publisher.attempt(config_link, destination)['state'] == 'refused'
        source_link = base / 'linked-home'
        source_link.symlink_to(source, target_is_directory=True)
        assert publisher.attempt(source_link / 'config.toml', destination)['state'] == 'refused'
        linked_image = source / 'image-link.png'
        linked_image.symlink_to(image)
        write_config(config, linked_image)
        refused(revoked=True)
        write_config(config, source_link / image.name)
        refused(revoked=True)
        write_config(config, image)
        with patch.object(publisher.os, 'geteuid', return_value=0):
            refused()
            assert publisher.attempt(config, destination)['reason'] == 'root_refused'
        with patch.object(publisher.os, 'getuid', return_value=0):
            refused()
        destination_link = base / 'published-link'
        destination_link.symlink_to(destination, target_is_directory=True)
        assert publisher.attempt(config, destination_link)['state'] == 'refused'
        destination.chmod(0o2755)
        refused()
        destination.chmod(0o2750)

        oversize = source / 'oversize.image'
        with oversize.open('wb') as stream:
            stream.truncate(wallpaper.MAX_IMAGE + 1)
        write_config(config, oversize)
        refused(revoked=True)
        write_config(config, image)
        with patch.object(publisher, 'MAX_PIXELS', 100):
            refused(revoked=True)
            assert publisher.attempt(config, destination)['reason'] == 'image_limit'
        assert publisher.refusal(OSError(errno.ELOOP, str(source)))['reason'] == 'symlink'
        assert str(source) not in json.dumps(publisher.refusal(ValueError(str(source))))
        config.write_bytes(b'x' * (wallpaper.MAX_CONFIG + 1))
        refused(revoked=True)
        write_config(config, image)
        fifo = source / 'fifo'
        os.mkfifo(fifo)
        write_config(config, fifo)
        refused(revoked=True)
        write_config(config, image)

        # A file swapped for a link exactly at open cannot escape the fd walk.
        original_open = os.open
        swapped = False
        def racing_open(path, flags, *args, **kwargs):
            nonlocal swapped
            if path == image.name and not swapped:
                swapped = True
                image.rename(source / 'saved.png')
                image.symlink_to(source / 'saved.png')
            return original_open(path, flags, *args, **kwargs)
        with patch.object(wallpaper.os, 'open', side_effect=racing_open):
            refused()
        assert swapped
        image.unlink()
        (source / 'saved.png').rename(image)
        publisher.publish(config, destination)

        # A published image/config link is refused, not followed by the greeter.
        saved = published.read_bytes()
        published.unlink()
        published.symlink_to(image)
        assert render()['state'] == 'image_invalid'
        refused(revoked=True)
        published.unlink()
        published.write_bytes(saved)
        published.chmod(0o640)
        published_config.unlink(missing_ok=True)
        published_config.symlink_to(config)
        assert render()['state'] == 'config_invalid'
        assert publisher.attempt(config, destination)['state'] == 'refused'
        published_config.unlink()
        published_config.write_bytes(original_config)

        # Parent-directory symlinks at the destination are also rejected; neither
        # publisher nor greeter follows the target even when it holds valid data.
        original_directory = destination / 'wpaperd-original'
        published_config.parent.rename(original_directory)
        (destination / 'wpaperd').symlink_to(original_directory, target_is_directory=True)
        assert publisher.attempt(config, destination)['state'] == 'refused'
        assert render()['state'] == 'config_invalid'
        (destination / 'wpaperd').unlink()
        original_directory.rename(destination / 'wpaperd')
        published_config.chmod(0o640)
        with patch.dict(os.environ, environment | {'LIMMA_GREETER_WALLPAPER_ROOT': str(destination_link)}):
            assert wallpaper.texture(80, 50, 1, 'Fixture', 'sharp')['state'] == 'config_invalid'

        # Absolute paths and .. cannot cause even an attempted read outside root.
        write_config(published_config, image)
        with patch.object(wallpaper.os, 'open', wraps=os.open) as opens:
            assert render()['state'] == 'image_invalid'
            assert image.name not in [call.args[0] for call in opens.call_args_list]
        write_config(published_config, destination / '..' / 'private-home' / image.name)
        assert render()['state'] == 'image_invalid'
        published_config.write_bytes(original_config)

        # A failed publication must not keep showing the previous picture.
        image.write_bytes(png('blue'))
        old_atomic = publisher.atomic_write
        def fail_commit(parent, name, data):
            if name == 'config.toml':
                raise OSError('simulated disk failure')
            return old_atomic(parent, name, data)
        with patch.object(publisher, 'atomic_write', side_effect=fail_commit):
            refused(revoked=True)
        assert not published.exists() and render()['state'] == 'config_missing'
        assert publisher.publish(config, destination)['state'] == 'published'
        assert image_from(published_config).read_bytes() == image.read_bytes()

        # Restrictive interactive umask still creates exactly the greeter-readable
        # directory; file modes stay private to the publishing user and greeter.
        another = base / 'published-private'
        another.mkdir()
        another.chmod(0o2750)
        old_umask = os.umask(0o077)
        try:
            publisher.publish(config, another)
        finally:
            os.umask(old_umask)
        assert stat.S_IMODE((another / 'wpaperd').stat().st_mode) == 0o2750

        # The real root-owned users/0711 grants an ordinary user and greeter only
        # search permission. Owner0111 reproduces those effective permissions
        # without root; intermediate descriptor opens must use O_PATH, not read.
        users_gate = base / 'users-search-only'
        users_gate.mkdir()
        gated_destination = users_gate / 'fixture'
        gated_destination.mkdir()
        gated_destination.chmod(0o2750)
        users_gate.chmod(0o111)
        try:
            assert publisher.publish(config, gated_destination)['state'] == 'published'
            with patch.dict(os.environ, environment | {'LIMMA_GREETER_WALLPAPER_ROOT': str(gated_destination)}):
                assert wallpaper.texture(80, 50, 1, 'Fixture', 'sharp')['state'] == 'ready'
        finally:
            users_gate.chmod(0o700)

        # Two generation retention avoids growing /var on repeated source edits.
        for color in ('green', 'orange', 'purple', 'white'):
            image.write_bytes(png(color))
            publisher.publish(config, destination)
        assert len(list(destination.glob('wallpaper-*.image'))) == 2

        # Real kernel watches: same-file write, atomic image replacement, config
        # selecting a new file and then an edit to that newly selected image.
        watcher_code = ('import importlib.util,sys; sys.path.insert(0,sys.argv[1]); '
                        's=importlib.util.spec_from_file_location("publisher",sys.argv[2]); '
                        'm=importlib.util.module_from_spec(s); s.loader.exec_module(m); '
                        'm.watch(m.Path(sys.argv[3]),m.Path(sys.argv[4]))')
        watcher = subprocess.Popen([sys.executable, '-B', '-c', watcher_code,
                                    str(ROOT / 'shell/helpers'), str(ROOT / 'shell/helpers/publish-wallpaper.py'),
                                    str(config), str(destination)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(.2)
            for index, color in enumerate(('black', 'yellow', 'pink')):
                content = png(color)
                if index == 0:
                    image.write_bytes(content)
                elif index == 1:
                    replacement = source / 'replace.png'
                    replacement.write_bytes(content)
                    replacement.replace(image)
                else:
                    image = source / 'NEW_PRIVATE_WALLPAPER.png'
                    image.write_bytes(content)
                    write_config(config, image)
                expected = 'wallpaper-' + hashlib.sha256(content).hexdigest() + '.image'
                until(lambda: image_from(published_config).name == expected, 'real image/config update was not published')
            image.write_bytes(png('cyan'))
            expected = 'wallpaper-' + hashlib.sha256(image.read_bytes()).hexdigest() + '.image'
            until(lambda: image_from(published_config).name == expected, 'newly selected image was not watched')
            image.unlink()
            until(lambda: not published_config.exists() and not list(destination.glob('wallpaper-*.image')),
                  'watcher did not revoke a removed private image')
            assert render()['state'] == 'config_missing'
            image.write_bytes(png('cyan'))
            until(published_config.exists, 'recreated image was not republished')
            config.unlink()
            until(lambda: not published_config.exists(), 'watcher did not revoke a removed config')
            write_config(config, image)
            until(published_config.exists, 'recreated config was not republished')
            assert watcher.poll() is None
        finally:
            watcher.terminate()
            stdout, stderr = watcher.communicate(timeout=5)
        assert not stdout and not stderr, 'watcher must not log source paths or decoder messages'

        # Restricted mode understands each published exact output without changing
        # the older user's conservative config-selection contract.
        write_config(config, image, '\n["Other-1"]\nmode = "fit"\n')
        publisher.publish(config, destination)
        assert render()['state'] == 'ready'
        second_image = source / 'SECOND_PRIVATE_WALLPAPER.png'
        second_image.write_bytes(png('magenta'))
        config.write_text('[default]\nmode = "center"\n'
                          '["DP-1"]\npath = ' + json.dumps(str(image)) + '\n'
                          '["HDMI-A-1"]\npath = ' + json.dumps(str(second_image)) + '\n')
        assert publisher.publish(config, destination)['images'] == 2
        colors = []
        with patch.dict(os.environ, environment):
            for output in ('DP-1', 'HDMI-A-1'):
                with patch.object(wallpaper, 'open_no_symlinks', wraps=wallpaper.open_no_symlinks) as opens:
                    result = wallpaper.texture(80, 50, 1, output, 'sharp')
                assert result['state'] == 'ready', (output, result)
                assert all(Path(call.args[0]).is_relative_to(destination) for call in opens.call_args_list)
                with Image.open(Path(unquote(urlparse(result['texture']).path))) as rendered:
                    colors.append(rendered.getpixel((40, 25)))
        assert colors == [(0, 255, 255), (255, 0, 255)], colors
        safe_config = config.read_text()
        safe_published = published_config.read_text()
        for selector in ('DP-*', 'Dell Monitor'):
            invalid_section = '\n[' + json.dumps(selector) + ']\nmode = "center"\n'
            config.write_text(safe_config + invalid_section)
            assert publisher.attempt(config, destination)['state'] == 'refused'
            published_config.write_text(safe_published + invalid_section)
            with patch.dict(os.environ, environment):
                assert wallpaper.texture(80, 50, 1, 'DP-1', 'sharp')['state'] == 'output_selection_unsupported'
            published_config.write_text(safe_published)
        # Restore a default picture for the real-QS fixture's synthetic output.
        write_config(config, image)
        publisher.publish(config, destination)
        # Exercise the installed QS Process.environment type and inheritance,
        # including the helper's publishedRoot override and separate cache dir.
        qml_home = base / 'qml'
        qml_home.mkdir()
        for name in ('r', 'cache', 'config', 'data', 'state', 'helpers'):
            (qml_home / name).mkdir(mode=0o700)
        injection = qml_home / 'untrusted-python-path'
        injection.mkdir()
        injection_marker = qml_home / 'python-site-was-executed'
        (injection / 'sitecustomize.py').write_text('from pathlib import Path\nPath(' + repr(str(injection_marker)) + ').touch()\n')
        shutil.copy(ROOT / 'shell/WallpaperSource.qml', qml_home)
        shutil.copy(ROOT / 'shell/helpers/wallpaper.py', qml_home / 'helpers')
        (qml_home / 'test.qml').write_text('''import QtQuick
import Quickshell
Scope {
    WallpaperSource {
        outputWidth: 80
        outputHeight: 50
        outputName: "Fixture"
        variant: "sharp"
        publishedRoot: ''' + json.dumps(str(destination)) + '''
        onStateChanged: {
            if (state === "ready") {
                console.log("PUBLISHED_WALLPAPER_READY");
                Qt.quit();
            }
        }
    }
    Timer { interval: 4000; running: true; onTriggered: Qt.exit(2) }
}
''')
        qml_environment = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
                               QML_DISABLE_DISK_CACHE='1', HOME=str(qml_home),
                               XDG_RUNTIME_DIR=str(runtime_path(qml_home)), XDG_CACHE_HOME=str(qml_home / 'cache'),
                               XDG_CONFIG_HOME=str(qml_home / 'config'), XDG_DATA_HOME=str(qml_home / 'data'),
                               XDG_STATE_HOME=str(qml_home / 'state'), LIMMA_PYTHON=sys.executable,
                               PYTHONPATH=str(injection))
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'NIRI_SOCKET', 'DBUS_SESSION_BUS_ADDRESS',
                    'LIMMA_GREETER_WALLPAPER_ROOT'):
            qml_environment.pop(key, None)
        qml = subprocess.run([shutil.which('qs'), '-p', str(qml_home / 'test.qml'), '--no-color'],
                             env=qml_environment, capture_output=True, text=True, timeout=8)
        assert qml.returncode == 0, qml.stdout + qml.stderr
        assert 'PUBLISHED_WALLPAPER_READY' in qml.stdout + qml.stderr, qml.stdout + qml.stderr
        assert list((qml_home / 'cache/limma/wallpaper-sharp').glob('*.png'))
        assert str(source) not in qml.stdout + qml.stderr
        assert not injection_marker.exists(), 'greeter helper must ignore Python user/import environment'
        disabled_marker = qml_home / 'disabled-helper-was-run'
        unused_python = qml_home / 'unused-python'
        unused_python.write_text('#!/bin/sh\ntouch ' + str(disabled_marker) + '\nexit 1\n')
        unused_python.chmod(0o700)
        (qml_home / 'disabled.qml').write_text('''import QtQuick
import Quickshell
Scope {
    WallpaperSource {
        id: disabled
        enabled: false
        outputWidth: 80
        outputHeight: 50
        isolateHelper: true
    }
    WallpaperSource { id: ordinary; enabled: false }
    Timer {
        interval: 250
        running: true
        onTriggered: {
            if (disabled.state !== "disabled" || disabled.texture !== "" || !disabled.helperCommand().includes("-I") || ordinary.helperCommand().includes("-I"))
                Qt.exit(2);
            else
                Qt.quit();
        }
    }
}
''')
        disabled_result = subprocess.run([shutil.which('qs'), '-p', str(qml_home / 'disabled.qml'), '--no-color'],
                                        env=qml_environment | {'LIMMA_PYTHON': str(unused_python)}, capture_output=True,
                                        text=True, timeout=8)
        assert disabled_result.returncode == 0, disabled_result.stdout + disabled_result.stderr
        assert not disabled_marker.exists(), 'disabled greeter source must never launch a helper'
        assert (ROOT / 'systemd/limma-greeter-wallpaper.path').read_text().find('PathChanged=%h/.config/wpaperd/config.toml') >= 0
        assert '--watch' in (ROOT / 'systemd/limma-greeter-wallpaper-watch.service').read_text()
        # Provisioning refuses nonroot before reading any account/user paths.
        with patch.object(provisioner, 'account_ids') as account_reads:
            try:
                provisioner.provision(base, 'fixture')
                raise AssertionError('nonroot provisioner accepted')
            except ValueError:
                pass
            account_reads.assert_not_called()
        offline = base / 'offline'
        (offline / 'etc').mkdir(parents=True)
        (offline / 'etc/passwd').write_text('fixture:x:1001:1001::/unread:/bin/sh\ngreeter:x:947:947::/:/bin/sh\n')
        (offline / 'etc/group').write_text('greeter:x:947:\n')
        assert provisioner.account_ids(offline, 'fixture') == (1001, 947, 947)
        assert provisioner.account_ids(offline, None) == (None, 947, 947)
        (offline / 'var/lib').mkdir(parents=True)
        for no_user in ('', 'root', None):
            created = []
            def record_directory(parent, name, mode, uid, gid):
                created.append((name, mode, uid, gid))
                return os.dup(parent)
            with patch.object(provisioner.os, 'getuid', return_value=0), patch.object(provisioner.os, 'geteuid', return_value=0), \
                    patch.object(provisioner, 'ensure_directory', side_effect=record_directory):
                assert provisioner.provision(offline, no_user) is None
            assert [entry[0] for entry in created] == ['limma-greeter', 'handoff', 'users', 'home', 'state', 'cache', 'config', 'data']
            assert created[:3] == [('limma-greeter', 0o755, 0, 0), ('handoff', 0o711, 947, 947), ('users', 0o711, 0, 0)]
            assert all(entry[1:] == (0o700, 947, 947) for entry in created[3:])
        (offline / 'etc/passwd').unlink()
        (offline / 'etc/passwd').symlink_to(config)
        try:
            provisioner.account_ids(offline, 'fixture')
            raise AssertionError('offline account symlink accepted')
        except OSError:
            pass
        for user, expects_hint in ((None, False), ('fixture', True)):
            hint = io.StringIO()
            with patch.object(provisioner, 'provision', return_value=user), \
                    patch.object(sys, 'argv', ['provision', '--user', user or '']), redirect_stdout(hint):
                assert provisioner.main() == 0
            assert ('systemctl --user daemon-reload' in hint.getvalue()) is expects_hint
            assert ('when each user signs in' in hint.getvalue()) is not expects_hint
        purge_checks(base)
        stage = stage_login(base)
        package_removal_checks(base)
        default_config_checks(base, stage)
        for mode in ('ring', 'strip'):
            current_selection_checks(base, mode)
        look_publication_checks(base)
        watcher_unit =(ROOT / 'systemd/limma-greeter-wallpaper-watch.service').read_text()
        assert 'StartLimitIntervalSec=60' in watcher_unit and 'StartLimitBurst=5' in watcher_unit
        # Started before the compositor, a publisher has no NIRI_SOCKET and keeps the old photo.
        for unit in ('limma-greeter-wallpaper-watch.service', 'limma-greeter-wallpaper.service'):
            assert 'After=lili.service' in (ROOT / 'systemd' / unit).read_text(), unit
    print('Greeter wallpaper: safe publication/removal/purge, PNG/JPEG/WebP-only/no Ghostscript, bounds/symlinks/races, private roots, inotify, isolated QS helpers, optional provisioning/hints, private refusal codes: PASS')


if __name__ == '__main__':
    main()
