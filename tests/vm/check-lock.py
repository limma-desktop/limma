#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Observe an already locked guest session without starting or unlocking it."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


def confirmed(lock, directory, entry, expected=None, proc=Path('/proc')):
    state = lock['client'](directory, 'status')
    if (state.get('backend') != 'quickshell' or state.get('state') != 'locked'
            or state.get('secure') is not True or state.get('poured') is not True):
        raise ValueError(f'LIMMA Lock is not confirmed: {state}')
    child = json.loads((directory / 'child.json').read_bytes())
    pid = child['pid']
    if type(pid) is not int or pid <= 1 or child.get('backend') != state['backend']:
        raise ValueError('Invalid locker record')
    if expected is not None and expected != pid:
        raise ValueError('The locker changed during the check')
    program = Path(lock['QS'])
    process = proc / str(pid)
    argv = (process / 'cmdline').read_bytes().split(b'\0')
    if (not (process / 'exe').samefile(program)
            or argv[:3] != [os.fsencode(program), b'-p', os.fsencode(entry)]):
        raise ValueError('The recorded child is not the installed lock screen')
    identity = lock['process_identity'](pid)
    if not identity or identity != child.get('identity'):
        raise ValueError('The recorded locker process is stale')
    return pid


def observe(lock, directory, entry, compositor, expected=None):
    pid = confirmed(lock, directory, entry, expected)
    result = subprocess.run([compositor, 'msg', '--json', 'outputs'], check=True,
                            capture_output=True, timeout=5)
    outputs = json.loads(result.stdout)
    # A configured but disabled connector does not prove multi-output coverage.
    active = sum(output.get('current_mode') is not None for output in outputs.values())
    confirmed(lock, directory, entry, pid)
    return {'locker_pid': pid, 'active_outputs': active}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--same-child', type=int, help='PID recorded before the display change')
    parser.add_argument('--min-outputs', type=int, default=1)
    args = parser.parse_args()
    executable = shutil.which('limma-lock')
    if not executable:
        parser.error('The installed limma-lock is required')
    lock = runpy.run_path(executable)
    from limma_paths import DATADIR
    try:
        result = observe(lock, lock['runtime_directory'](), Path(DATADIR) / 'shell/lock.qml',
                         Path(executable).with_name('lili'), args.same_child)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Lock check failed. {error}\n')
    print(json.dumps(result))
    if result['active_outputs'] < args.min_outputs:
        parser.exit(77, 'SKIP The guest has too few active outputs.\n')


if __name__ == '__main__':
    sys.exit(main())
