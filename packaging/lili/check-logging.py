#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""A disappearing log reader must not turn a successful command into a panic."""
import os
import subprocess
import sys

command = [sys.argv[1], 'validate', '-c', 'resources/default-config.kdl']
environment = dict(os.environ, RUST_LOG='info')
normal = subprocess.run(command, env=environment, capture_output=True, check=True, timeout=10)
if not normal.stderr:
    sys.exit('Expected a log message during configuration validation')

reader, writer = os.pipe()
os.close(reader)
try:
    subprocess.run(command, env=environment, stderr=writer, check=True, timeout=10)
finally:
    os.close(writer)
