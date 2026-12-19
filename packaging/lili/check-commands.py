#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check compositor command help and the diagnostic outside a session."""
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
