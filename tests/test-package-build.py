#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the package build entry point without installing build dependencies."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageBuild(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        command = self.work / 'makepkg'
        command.write_text('''#!/bin/bash
set -eu
test -f PKGBUILD
test -d "$BUILDDIR" && test -d "$PKGDEST" && test -d "$SRCDEST"
test "$CARGO_BUILD_JOBS" = 3 && test "$CMAKE_BUILD_PARALLEL_LEVEL" = 3
printf '%s %s\\n' "${PWD##*/}" "$*" >> "$PKGDEST/log"
if [[ ${FAIL_RECIPE:-} == "${PWD##*/}" ]]; then exit 9; fi
''')
        command.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{self.work}:/usr/bin', PKGDEST='package files',
                        BUILDDIR='build', SRCDEST='sources', LIMMA_JOBS='3')
        self.log = self.work / 'package files/log'

    def build(self, *args, success=True):
        result = subprocess.run([ROOT / 'packaging/build.sh', *args], env=self.env, cwd=self.work,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_build_all(self):
        self.build('--syncdeps')
        calls = self.log.read_text().splitlines()
        self.assertEqual({line.split()[0] for line in calls},
                         {'limma-config', 'limma-portal', 'limma-themes', 'limma-font-iosevka',
                          'limma-quickshell', 'lili', 'limma-desktop'})
        self.assertEqual(len(calls), 7)
        for line in calls[:-1]:
            self.assertIn('--syncdeps --rmdeps', line)
        self.assertEqual(calls[-1], 'limma-desktop --force --cleanbuild --nodeps')

    def test_select_only_requested_recipes(self):
        self.build('lili', 'limma-themes')
        self.assertEqual(self.log.read_text().splitlines(),
                         ['lili --force --cleanbuild', 'limma-themes --force --cleanbuild'])

    def test_retry_after_interruption_preserves_options_and_order(self):
        self.env['FAIL_RECIPE'] = 'limma-themes'
        result = self.build('--syncdeps', 'lili', 'limma-themes', 'limma-desktop', success=False)
        self.assertEqual(result.returncode, 9)
        self.assertIn('Build stopped at limma-themes', result.stderr)
        retry = result.stderr.splitlines()[-1].split()
        self.assertEqual(retry, ['packaging/build.sh', '--syncdeps', 'limma-themes', 'limma-desktop'])
        del self.env['FAIL_RECIPE']
        self.build(*retry[1:])
        self.assertEqual([line.split()[0] for line in self.log.read_text().splitlines()],
                         ['lili', 'limma-themes', 'limma-themes', 'limma-desktop'])

    def test_retry_does_not_enable_dependency_changes(self):
        self.env['FAIL_RECIPE'] = 'lili'
        result = self.build('lili', success=False)
        self.assertEqual(result.stderr.splitlines()[-1].strip(), 'packaging/build.sh lili')

    def test_reject_misspelled_recipe_before_building(self):
        self.build('lili', 'limma-missing', success=False)
        self.assertFalse(self.log.exists())

    def test_reject_invalid_job_count(self):
        self.env['LIMMA_JOBS'] = '0'
        self.build('lili', success=False)
        self.assertFalse(self.log.exists())

    def test_missing_build_tools(self):
        (self.work / 'dirname').symlink_to('/usr/bin/dirname')
        self.env['PATH'] = str(self.work)
        result = self.build('limma-desktop', success=False)
        self.assertIn('sudo pacman -S --needed base-devel git', result.stderr)
        self.assertFalse(self.log.exists())

    def test_missing_checkout_before_first_recipe(self):
        script = self.work / 'packaging/build.sh'
        script.parent.mkdir()
        script.write_bytes((ROOT / 'packaging/build.sh').read_bytes())
        script.chmod(0o755)
        result = subprocess.run([script, '--syncdeps'], cwd=self.work, env=self.env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('git clone', result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
