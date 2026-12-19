#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""The qs in PATH carries the packaged limma-quickshell patches the shell tests can observe.

The shell tests run whatever qs comes first in PATH. A development host can have an older
limma-quickshell than the one the packages pin (0.3.1-1 against 0.3.1-12 on 2026-10-15), and
then a test passes or fails for a watcher or an API the shipped system does not have
(test-launch-handoff waited for a rescan that the packaged watcher never performs). This
check fails first, names each missing patch and says how to get the right qs.

Probed offscreen: 0005 (no WAYLAND_SOCKET in children), 0006 (OnlyShowIn/NotShowIn),
0007 (the desktop-entry watcher), 0008 (Quickshell.iconThemeRevision), 0009
(Quickshell.queryKeyboardModifiers), 0010 (completed-frame damage API), 0012 (desktop command availability),
0013 (local file imports), 0014 (explicit configuration selection),
0017 (desktop entry language preferences). Not observable here:
0001 (needs a compositor's screencopy), 0002 (needs NetworkManager), 0003 (a build fix),
0004 (needs polkitd), 0011 (needs controlled wall time; tested separately),
0015 (needs a compositor without DMA-BUF feedback),
0016 (needs a compositor with an explicit screencopy stride)."""
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent.parent
ENTRY = '[Desktop Entry]\nType=Application\nName={}\nExec=true\n'
PROBED = {'0005', '0006', '0007', '0008', '0009', '0010', '0012', '0013', '0014', '0017'}
# The patches this check was reviewed against: what the recipe applies, in order, with the
# sha256 the PKGBUILD pins. Any change (a patch added, removed, renamed, reordered, applied
# twice or edited) fails here, so that someone decides whether the probe can observe it and
# updates PROBED, the docstring and this list.
REVIEWED = (
    ('0001-wlr-screencopy-raw-wl_output-for-transform.patch',
     '2e96b5360c0dffad47a0e95e0069bc183c05f15abc9217db2cc8a52f607cb581'),
    ('0002-network-nm-name-the-activation-a-connection-failure.patch',
     'e7ceaa1905b5b608e1bf9e5add4f859bfba81bcb00d41b7a928b97bbb8d28b63'),
    ('0003-qt-6.12-moc-includes.patch',
     '3dd3d605e66d7ff29a665b17ac58d77a9697d0acc8c354c366f6801b040ece44'),
    ('0004-services-polkit-one-request-at-a-time.patch',
     'd376af9744c4687d35d2ca63372603fdbd07380cffb5b9fb48aa5a4ef81e9bf5'),
    ('0005-launch-drop-private-wayland-socket.patch',
     '3fa5679080c8c18fb8a131f6a3634a1cc4b36c805cae9d55eb93eae8a5d95753'),
    ('0006-core-desktopentry-honour-onlyshowin-notshowin.patch',
     'c8b60f9a3831b28c570ab42c70439591c528329c60d1a8d8f9ebabfecc2260ea'),
    ('0007-core-desktopentry-watch-directories-created-later.patch',
     'dd329cf29c2afd2de9fdf22f159a2a44f362533316b89219fee5a3a70ac5326d'),
    ('0008-core-find-theme-icons-installed-after-startup.patch',
     '7a2da68e7d47acfca4e0c272f7c0c0568bbec73d0ff40557e2fcd4c98235bbd3'),
    ('0009-core-query-keyboard-modifiers.patch',
     'fe5d8ac271ed0622ee00feebfab59a4b6353414ea66ffe2aefdd077e8fccf58b'),
    ('0010-screencopy-completed-frame-damage.patch',
     'e7d43c87482431b904b46598b50ccb1b85a31d5b7424e9cfd3063d4680d1cef5'),
    ('0011-core-clock-preserve-dst-occurrence.patch',
     'a81230b4dff0726feb98c1df0b6f0e6ce09120598cd9ee69a8632986855a98df'),
    ('0012-core-filter-unavailable-desktop-commands.patch',
     '86deb70bd22ffa65277fa50067d4dded5b752afffa94cd4eb9b1c63886cc3f8a'),
    ('0013-core-scan-local-file-imports.patch',
     '83f82176559755cc51107d8b00c0c122341b384797317f5739c4cd6a5d50f22d'),
    ('0014-launch-isolate-config-selection.patch',
     'd453d63d1d1ff8e2fb40589a8408bfe60e21da87ee744802d854d7e085828ef9'),
    ('0015-wayland-check-dmabuf-feedback-version.patch',
     '3d25e401aac6f6626adafdc6952dbc4ad46017c3fc871e5cde07c73d946e0abf'),
    ('0016-wayland-match-screencopy-buffer-stride.patch',
     'cfe27c9a5af0c63a0869d28e57870c0c9256d1bd8f46439d664b0197bc7835e9'),
    ('0017-core-match-desktop-entry-language-to-shell.patch',
     'a0db5286fc71ae401d289c491cec2600055c9ec31b80bed4cd74616c3a60ddf4'),
)
# tests/build-quickshell-fork.sh installs qs into <directory>/bin.
REMEDY = 'tests/build-quickshell-fork.sh <directory>, then PATH=<directory>/bin:$PATH'
# The remedy printed on failure must name the directory the build script installs qs into.
BUILT_BIN = re.search(r'Run the shell tests with PATH=\$OUT/(\S+):',
                      (ROOT / 'tests/build-quickshell-fork.sh').read_text())[1]
assert f'PATH=<directory>/{BUILT_BIN}:' in REMEDY, f'the remedy names another directory than {BUILT_BIN}: {REMEDY}'


def recipe_patches(recipe):
    """(name, sha256) of each patch the PKGBUILD text applies, in order. ValueError when that
    is not REVIEWED."""
    def array(name):
        found = re.search(rf'^{name}=\((.*?)\)', recipe, re.M | re.S)
        return [item.strip('\'"').split('::')[0] for item in found[1].split()] if found else []
    sources, sums = array('source'), array('sha256sums')
    if len(sources) != len(sums):
        raise ValueError(f'{len(sources)} sources against {len(sums)} sha256sums')
    pinned = dict(zip(sources, sums))
    applied = [(name, pinned.get(name))
               for name in re.findall(r'^\s+patch -Np1 -i "\$srcdir/(\S+)"$', recipe, re.M)]
    if tuple(applied) != REVIEWED:
        raise ValueError('the recipe applies another patch list than the one this check was '
                         'reviewed against; decide whether the probe can observe the change and '
                         f'update PROBED, the docstring and REVIEWED: {applied}')
    return applied


def main():
    from runtime_fixture import runtime_path
    import reaper
    reaper.guard()  # nothing this test starts outlives it
    recipe = (ROOT / 'packaging/limma-quickshell/PKGBUILD').read_text()
    pinned = '{}-{}'.format(*(re.search(rf'^{key}=(\S+)$', recipe, re.M)[1] for key in ('pkgver', 'pkgrel')))
    recipe_patches(recipe)
    # A tree of its own: a busy ancestor would hide or fake the watcher's answers.
    QUIET = ROOT / '.cache/quickshell-fork'
    QUIET.mkdir(parents=True, exist_ok=True)
    qs = shutil.which('qs')
    assert qs, 'no qs in PATH'
    version = subprocess.run([qs, '--version'], capture_output=True, text=True).stdout.strip()

    with tempfile.TemporaryDirectory(prefix='qs-fork-', dir=QUIET) as temporary:
        base = Path(temporary)
        home = base / 'home'
        system = base / 'usr/share'
        (system / 'applications').mkdir(parents=True)
        (system / 'applications/present.desktop').write_text(
            ENTRY.format('Present') + 'Name[fr_FR]=Regional\nName[de]=Preferred\n')
        (system / 'applications/inside.desktop').write_text(ENTRY.format('Inside') + 'OnlyShowIn=limma;\n')
        (system / 'applications/elsewhere.desktop').write_text(ENTRY.format('Elsewhere') + 'OnlyShowIn=other;\n')
        (system / 'applications/excluded.desktop').write_text(ENTRY.format('Excluded') + 'NotShowIn=limma;\n')
        (system / 'applications/available.desktop').write_text(ENTRY.format('Available') + 'TryExec=true\n')
        (system / 'applications/unavailable.desktop').write_text(
            ENTRY.format('Unavailable') + f'TryExec={base}/missing\n')
        (system / 'applications/missing.desktop').write_text(
            ENTRY.format('Missing').replace('Exec=true', f'Exec={base}/missing'))
        for name in ('home', 'config', 'cache', 'state', 'shell'):
            (base / name).mkdir(mode=0o700)
        # Store and Notes import shared files outside their own QML directories.
        script = base / 'shared helpers.js'
        script.write_text('.pragma library\nfunction value() { return 1; }\n')
        (base / 'shell/shell.qml').write_text(
            f'import "{script.as_uri()}" as Shared\n' +
            (ROOT / 'tests/fixtures/QuickshellForkProbe.qml').read_text().replace(
                '    id: root', '    id: root\n    DamageCaptureApi {}', 1))
        shutil.copyfile(ROOT / 'tests/fixtures/DamageCaptureApi.qml', base / 'shell/DamageCaptureApi.qml')
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(base / 'config'),
                   XDG_CONFIG_DIRS=str(base / 'config'), XDG_DATA_HOME=str(home / '.local/share'),
                   XDG_DATA_DIRS=str(system), XDG_CACHE_HOME=str(base / 'cache'),
                   XDG_STATE_HOME=str(base / 'state'), XDG_RUNTIME_DIR=str(runtime_path(base)),
                   XDG_CURRENT_DESKTOP='limma', WAYLAND_SOCKET='198',
                   LANG='C.UTF-8', LC_MESSAGES='C.UTF-8', LC_ALL='C.UTF-8',
                   LIMMA_LANGUAGE='xx:de_AT:fr_FR',
                   QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QML_DISABLE_DISK_CACHE='1',
                   DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(base / 'no-bus'),
                   DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(base / 'no-system-bus'))
        personal = dict(QS_CONFIG_PATH=str(base / 'personal'), QS_CONFIG_NAME='personal',
                        QS_MANIFEST=str(base / 'personal.conf'))
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'NIRI_SOCKET', 'QT_LOGGING_RULES', *personal):
            env.pop(key, None)
        shell = subprocess.Popen([qs, '-p', str(base / 'shell/shell.qml'), '--no-color'], env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = queue.Queue()
        log = []

        def read():
            for line in shell.stdout:
                log.append(line)
                lines.put(line)

        threading.Thread(target=read, daemon=True).start()
        seen = {'ids': None, 'scans': 0, 'revision': None, 'socket': None, 'modifiers': None, 'damage': None}

        def drain(seconds, until=lambda: False):
            end = time.monotonic() + seconds
            while not until():
                try:
                    line = lines.get(timeout=max(.01, end - time.monotonic()))
                except queue.Empty:
                    return
                for key, marker in (('ids', 'FORK_IDS ['), ('scans', 'FORK_SCANS '),
                                    ('revision', 'FORK_REVISION '), ('socket', 'FORK_CHILD_SOCKET '),
                                    ('modifiers', 'FORK_MODIFIERS '), ('damage', 'FORK_DAMAGE ')):
                    if marker in line:
                        value = line.split(marker, 1)[1].strip()
                        seen[key] = value.rstrip(']').split() if key == 'ids' else int(value) if key == 'scans' else value

        missing = []
        try:
            drain(15, lambda: seen['ids'] and seen['revision'] and seen['socket'])
            assert seen['ids'] and seen['revision'] and seen['socket'], \
                'the probe never reported its first state\n' + ''.join(log[-40:])
            if any('Ignoring unresolvable import' in line and script.as_uri() in line for line in log):
                missing.append(('0013', 'the QML scanner could not resolve an existing file URL'))
            # Both the launcher and the IPC subcommand parse configuration options.
            path = str(base / 'shell/shell.qml')
            label = subprocess.run([qs, '-p', path, 'ipc', 'call', 'selection', 'label'], env=env,
                                   capture_output=True, text=True, timeout=5)
            if label.returncode or label.stdout.strip() != 'Preferred':
                missing.append(('0017', f'desktop entry language order: expected Preferred, got {label.stdout.strip()!r}'))
            launch = subprocess.run([qs, '-p', path, '--version'], env=dict(env, **personal),
                                    capture_output=True, text=True, timeout=5)
            if launch.returncode:
                missing.append(('0014', 'personal configuration variables conflict with the launch path'))
            for key, value in personal.items():
                client = subprocess.run([qs, '-p', path, 'ipc', 'call', 'selection', 'probe'],
                                        env=dict(env, **{key: value}), capture_output=True, text=True, timeout=5)
                if client.returncode or client.stdout.strip() != 'selected':
                    missing.append(('0014', f'{key} interferes with the IPC path'))
                    break
            if seen['socket'] != 'unset':
                missing.append(('0005', f'a child inherits WAYLAND_SOCKET={seen["socket"]}'))
            probes = {'available', 'unavailable', 'missing'}
            if probes.intersection(seen['ids']) != {'available'}:
                missing.append(('0012', f'unexpected desktop command availability: {seen["ids"]}'))
            if [entry for entry in seen['ids'] if entry not in probes] != ['inside', 'present']:
                missing.append(('0006', f'unexpected application visibility in LIMMA: {seen["ids"]}'))
            if seen['revision'] != 'number':
                missing.append(('0008', f'typeof Quickshell.iconThemeRevision is {seen["revision"]!r}'))
            if seen['modifiers'] != 'function 0':
                missing.append(('0009', f'Quickshell.queryKeyboardModifiers is {seen["modifiers"]!r}'))
            if seen['damage'] != 'function function true':
                missing.append(('0010', f'completed-frame damage API is {seen["damage"]!r}'))
            drain(.6)
            before = seen['scans']
            # A file saved into a parent of a desktop-entry directory (the home folder, /usr/share).
            (system / 'saved.txt').write_text('')
            (home / 'saved.txt').write_text('')
            drain(1.2)
            if seen['scans'] != before:
                missing.append(('0007', f'a file saved into a parent directory rescanned the entries '
                                        f'({seen["scans"] - before} scans)'))
            # update-desktop-database after a package transaction: tests rely on this rescan.
            before = seen['scans']
            (system / 'applications/mimeinfo.cache').write_text('[MIME Cache]\n')
            drain(5, lambda: seen['scans'] > before)
            assert seen['scans'] > before, ('a change inside an applications directory did not rescan; '
                                            'every limma-quickshell does\n' + ''.join(log[-40:]))
            # The first entry of a new account: ~/.local/share/applications did not exist at startup.
            (home / '.local/share/applications').mkdir(parents=True)
            (home / '.local/share/applications/local.desktop').write_text(ENTRY.format('Local'))
            drain(5, lambda: 'local' in (seen['ids'] or []))
            if 'local' not in (seen['ids'] or []):
                missing.append(('0007', f'a directory created later is not watched: {seen["ids"]}'))
        finally:
            shell.kill()
            shell.wait()

    if missing:
        raise SystemExit(
            f'FAIL: the qs in PATH ({qs}, {version!r}) is not the packaged limma-quickshell {pinned}:\n'
            + ''.join(f'  missing {patch}: {why}\n' for patch, why in missing)
            + 'The shell tests would check behaviour the shipped system does not have. Put the packaged '
              'limma-quickshell first in PATH, or build its patches on this host: '
              f'{REMEDY} (GOTCHAS 2026-10-15 "The shell tests\' qs").')
    print(f'PASS: {qs} ({version}) carries the observable packaged patches '
          f'{", ".join(sorted(PROBED))} of limma-quickshell {pinned}')


if __name__ == '__main__':
    main()
