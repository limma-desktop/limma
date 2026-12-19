#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check compositor command help, diagnostics and completion output."""
import os
import subprocess
import sys

environment = dict(os.environ, NO_COLOR='1')
environment.pop('NIRI_SOCKET', None)
for args, expected in (
        (['action', 'quit'], 'Exit lili'),
        (['action', 'load-config-file'], 'ask lili'),
        (['output', 'fixture', 'mode'], 'lili msg outputs')):
    result = subprocess.run([sys.argv[1], 'msg', *args, '--help'], env=environment, check=True,
                            capture_output=True, text=True, timeout=5)
    if expected not in ' '.join(result.stdout.split()):
        sys.exit(f'Unexpected help for {args}: {result.stdout}')

outside = subprocess.run([sys.argv[1], 'msg', 'version'], env=environment,
                         capture_output=True, text=True, timeout=5)
if not outside.returncode or 'lili' not in outside.stderr or 'NIRI_SOCKET' not in outside.stderr:
    sys.exit(f'Unexpected diagnostic outside a session: {outside.stderr}')

# All generators must handle an early disconnect and report real write errors.
for shell in ['bash', 'elvish', 'fish', 'power-shell', 'zsh', 'nushell']:
    command = [sys.argv[1], 'completions', shell]
    result = subprocess.run(command, capture_output=True, check=True, timeout=10)
    if b'lili' not in result.stdout:
        sys.exit(f'Empty or unexpected completions for {shell}')
    reader, writer = os.pipe()
    os.close(reader)
    try:
        subprocess.run(command, stdout=writer, check=True, timeout=10)
    finally:
        os.close(writer)
    with open('/dev/full', 'wb') as full:
        result = subprocess.run(command, stdout=full, stderr=subprocess.PIPE, timeout=10)
    if result.returncode != 1 or b'panicked' in result.stderr:
        sys.exit(f'Expected a write error for {shell}, got {result.returncode} and {result.stderr!r}')
