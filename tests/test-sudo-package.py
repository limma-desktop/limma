#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the optional service's package lifecycle without using host services."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = (Path(__file__).resolve().parents[1] / 'packaging/limma-config/limma-sudo-key.install')
RUNNER = r'''
set -eu
source ./install
systemctl() { printf 'systemctl %s\n' "$*"; }
_warning_generation() { printf 'generation %s\n' "$*"; }
pre_remove
rm ./broker
post_remove
'''


class ServicePackage(unittest.TestCase):
    def remove(self, live=True, status=0):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = SCRIPT.read_text().replace('/run/', './run/').replace(
                '/usr/libexec/limma/limma-sudo-broker', './broker')
            (root / 'install').write_text(script)
            broker = root / 'broker'
            broker.write_text(f'#!/bin/sh\necho "broker $*"\nexit {status}\n')
            broker.chmod(0o755)
            if live:
                (root / 'run/systemd/system').mkdir(parents=True)
                (root / 'run/limma-sudo').mkdir()
            return subprocess.run(['bash', '-c', RUNNER], cwd=root, check=True, text=True,
                                  capture_output=True)

    def test_cleanup_while_executable_is_present(self):
        result = self.remove()
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.stdout.splitlines(), [
            'systemctl stop limma-sudo-cleanup.timer limma-sudo-cleanup.service limma-sudo.service',
            'systemctl --no-reload disable limma-sudo-cleanup.timer limma-sudo.service',
            'broker --cleanup',
            'generation remove',
        ])

    def test_offline_removal(self):
        result = self.remove(live=False)
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.stdout.splitlines(), [
            'systemctl --no-reload disable limma-sudo-cleanup.timer limma-sudo.service',
            'generation remove',
        ])

    def test_failed_cleanup_is_reported(self):
        result = self.remove(status=1)
        self.assertIn('retained journals need administrator attention', result.stderr)
        self.assertIn('generation remove', result.stdout)

    def test_remove_only_installation_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = SCRIPT.read_text().replace('/var/lib/limma-sudo', 'state').replace(
                '/usr/share/limma/sudo-key.installed', 'marker')
            (root / 'install').write_text(script)
            (root / 'marker').touch(mode=0o644)
            subprocess.run(['fakeroot', 'bash', '-ec', '''
                source ./install
                post_remove
                test ! -e state
                post_install
                test -s state/installation
                cp state/installation state/1000.warning
                touch state/1001.warning.new state/installation.new state/other
                ln -s ../marker state/1002.warning
                pre_upgrade
                cmp state/1000.warning state/installation
                post_remove
                test -f state/other
                test -L state/1002.warning
                test -f marker
                rm state/other state/1002.warning
                rmdir state
                post_install
                post_remove
                test ! -e state
            '''], cwd=root, check=True)


if __name__ == '__main__':
    unittest.main()
