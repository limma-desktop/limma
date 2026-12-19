#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real system helper sleep ordering, using a blocking lock fake and no D-Bus."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import importlib.util
import itertools
from types import SimpleNamespace
from unittest.mock import Mock, patch
import reaper
reaper.guard()  # nothing this test starts outlives it

ROOT = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory(prefix='lw-', dir=ROOT / '.cache') as folder:
    profile = Path(folder)
    locker = profile / 'limma-lock'
    locker.write_text('''#!/usr/bin/env python3
import os,sys,time
from pathlib import Path
p=Path(os.environ['LOCK_WIRING_FIXTURE'])
assert sys.argv[1:]==[os.environ['LOCK_WIRING_MODE']]
(p/'started').write_text('1')
deadline=time.monotonic()+3
while not (p/'release').exists():
 if time.monotonic()>deadline:sys.exit(1)
 time.sleep(.01)
if (p/'fail').exists():sys.exit(1)
(p/'confirmed').write_text('1')
''')
    system = profile / 'systemctl'
    system.write_text('''#!/usr/bin/env python3
import os,sys
from pathlib import Path
p=Path(os.environ['LOCK_WIRING_FIXTURE'])
assert sys.argv[1:]==['suspend'] and (p/'confirmed').exists()
(p/'slept').write_text('1')
''')
    locker.chmod(0o700)
    system.chmod(0o700)
    env = dict(os.environ, LIMMA_LOCK=str(locker), LIMMA_SYSTEMCTL=str(system),
               LOCK_WIRING_FIXTURE=str(profile), PYTHONDONTWRITEBYTECODE='1',
               NIRI_SOCKET='', DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(profile / 'none'),
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(profile / 'none-system'))
    for operation, fail in itertools.product(('lock', 'suspend'), (True, False)):
        env['LOCK_WIRING_MODE'] = '--confirm' if operation == 'lock' else '--wait'
        if fail:
            (profile / 'fail').touch()
        else:
            (profile / 'fail').unlink()
        proc = subprocess.Popen([sys.executable, '-B', str(ROOT / 'shell/helpers/system-tools.py')],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=env)
        try:
            proc.stdin.write(json.dumps(dict(op='lock') if operation == 'lock' else dict(op='session', value='suspend', confirmed=True)) + '\n')
            proc.stdin.flush()
            deadline = time.monotonic() + 2
            while not (profile / 'started').exists() and time.monotonic() < deadline:
                time.sleep(.01)
            assert (profile / 'started').exists() and proc.poll() is None
            time.sleep(.1)
            assert not (profile / 'slept').exists(), 'alive but unconfirmed must never suspend'
            (profile / 'release').touch()
            output, error = proc.communicate(timeout=5)
            assert proc.returncode == 0 and not error, (output, error)
            state = json.loads(output)['state']
            assert state == ('lock_failed' if fail else 'locked' if operation == 'lock' else 'requested'), state
            assert (profile / 'slept').exists() == (operation == 'suspend' and not fail)
            print('PASS system helper:', operation, 'fails closed' if fail else 'waits for delayed confirmation')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        for name in ('started', 'release', 'confirmed', 'slept'):
            (profile / name).unlink(missing_ok=True)

# Exercise the same observer used during guest lock and display changes.
spec = importlib.util.spec_from_file_location('lock_vm_fixture', ROOT / 'tests/vm/check-lock.py')
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)
with tempfile.TemporaryDirectory(prefix='lock-observe-') as folder:
    base = Path(folder)
    child = base / 'proc/654'
    child.mkdir(parents=True)
    program = base / 'lib/limma/qs'
    program.parent.mkdir(parents=True)
    program.touch()
    entry = base / 'share/limma/shell/lock.qml'
    identity = {'start': '42', 'boot': 'fixture'}
    record = dict(pid=654, identity=identity, backend='quickshell')
    state = dict(state='locked', backend='quickshell', secure=True, poured=True)
    lock = dict(client=Mock(return_value=state), process_identity=Mock(return_value=identity), QS=str(program))
    (base / 'child.json').write_text(json.dumps(record))
    (child / 'exe').symlink_to(program)
    def argv(*arguments):
        (child / 'cmdline').write_bytes(b'\0'.join(map(os.fsencode, arguments)) + b'\0')
    def confirm(expected=None):
        return vm.confirmed(lock, base, entry, expected, proc=base / 'proc')
    def reject(expected=None):
        try:
            confirm(expected)
        except ValueError:
            return
        raise AssertionError('unconfirmed session reported as locked')

    argv(program, '-p', entry, '--no-color')
    assert confirm(654) == 654
    reject(655)
    for change in (dict(backend='hyprlock'), dict(secure=False), dict(poured=False), dict(state='recovering')):
        lock['client'].return_value = state | change
        reject()
    lock['client'].return_value = state
    for stale in (None, dict(identity, start='43')):
        lock['process_identity'].return_value = stale
        reject()
    lock['process_identity'].return_value = identity
    for arguments in (('python3', '-c', 'exec lock.qml'), ('qs', '-p', entry),
                      (program, '-p', base / 'unlock.qml'), (program, '-p', base / 'lock.qml')):
        argv(*arguments)
        reject()
    argv(program, '-p', entry)
    (child / 'exe').unlink()
    (child / 'exe').symlink_to(sys.executable)
    reject()
    assert all(call.args == (base, 'status') for call in lock['client'].call_args_list)
    print('PASS only a confirmed, unchanged LIMMA Lock child counts as a successful lock')

for second, expected in (({}, 1), ({'Virtual-2': None}, 1), ({'Virtual-2': 0}, 2)):
    modes = {'Virtual-1': 0, **second}
    data = {name: dict(current_mode=mode) for name, mode in modes.items()}
    with patch.object(vm, 'confirmed', return_value=654) as confirmed, \
            patch.object(vm.subprocess, 'run', return_value=SimpleNamespace(stdout=json.dumps(data))) as run:
        result = vm.observe(lock, base, entry, 'lili')
    assert result == dict(locker_pid=654, active_outputs=expected)
    assert run.call_args.args[0] == ['lili', 'msg', '--json', 'outputs']
    assert [call.args[-1] for call in confirmed.call_args_list] == [None, 654]
print('PASS only active outputs count and the locker is checked on both sides of an output query')
