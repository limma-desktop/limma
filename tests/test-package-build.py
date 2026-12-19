#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the package build entry point without installing build dependencies."""
import os
from pathlib import Path
import shlex
import shutil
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

    def test_build_optional_startup_theme_by_name(self):
        self.build('limma-plymouth')
        self.assertEqual(self.log.read_text().splitlines(), ['limma-plymouth --force --cleanbuild'])

    def test_retry_after_interruption_preserves_options_and_order(self):
        self.env['FAIL_RECIPE'] = 'limma-themes'
        self.env['SRCDEST'] = "local sources' $cache"
        result = self.build('--syncdeps', 'lili', 'limma-themes', 'limma-desktop', success=False)
        self.assertEqual(result.returncode, 9)
        self.assertIn('Build stopped at limma-themes', result.stderr)
        retry = shlex.split(result.stderr.splitlines()[-1])
        self.assertEqual(retry[-4:], ['packaging/build.sh', '--syncdeps', 'limma-themes', 'limma-desktop'])
        self.assertEqual(retry[0], 'env')
        expected = {f'{key}={self.work / self.env[key]}' for key in ('PKGDEST', 'BUILDDIR', 'SRCDEST')}
        self.assertEqual(set(retry[1:-4]), expected | {'LIMMA_JOBS=3'})
        fresh = {'PATH': self.env['PATH'], 'HOME': str(self.work)}
        subprocess.run(retry, cwd=ROOT, env=fresh, check=True, capture_output=True)
        self.assertEqual([line.split()[0] for line in self.log.read_text().splitlines()],
                         ['lili', 'limma-themes', 'limma-themes', 'limma-desktop'])

    def test_retry_does_not_enable_dependency_changes(self):
        self.env['FAIL_RECIPE'] = 'lili'
        result = self.build('lili', success=False)
        retry = shlex.split(result.stderr.splitlines()[-1])
        self.assertEqual(retry[-2:], ['packaging/build.sh', 'lili'])
        self.assertNotIn('--syncdeps', retry)

    def test_default_retry_works_without_environment_overrides(self):
        script = self.work / 'packaging/build.sh'
        recipe = script.parent / 'lili'
        recipe.mkdir(parents=True)
        (recipe / 'PKGBUILD').touch()
        shutil.copy(ROOT / 'packaging/build.sh', script)
        (self.work / 'makepkg').write_text('#!/bin/sh\nexit 9\n')
        result = subprocess.run([script, 'lili'], cwd=self.work, env={'PATH': self.env['PATH']},
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 9)
        self.assertEqual(result.stderr.splitlines()[-1].strip(), 'packaging/build.sh lili')

    def test_reject_misspelled_recipe_before_building(self):
        self.build('lili', 'limma-missing', success=False)
        self.assertFalse(self.log.exists())

    def test_reject_invalid_job_count(self):
        self.env['LIMMA_JOBS'] = '0'
        self.build('lili', success=False)
        self.assertFalse(self.log.exists())

    def test_native_builds_respect_the_package_job_limit(self):
        env = dict(self.env, CMAKE_BUILD_PARALLEL_LEVEL='1')
        plan = subprocess.check_output(['make', '--no-print-directory', '-j1', '-n', 'build-i18n', 'build-sudo'],
                                       cwd=ROOT, env=env, text=True)
        commands = [shlex.split(line) for line in plan.splitlines() if line.startswith('cmake --build ')]
        self.assertEqual(len(commands), 2)
        for command in commands:
            self.assertEqual(command[command.index('--parallel') + 1], '1')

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


@unittest.skipUnless(all(shutil.which(tool) for tool in ('cc', 'c++', 'cmake', 'ninja')),
                     'C and C++ compilers, CMake and Ninja required')
class RuntimeBuild(unittest.TestCase):
    def test_source_path_with_spaces(self):
        # Exercise the real recipe flags on two small translation units.
        with tempfile.TemporaryDirectory(prefix='desktop build ') as work:
            source = Path(work) / 'runtime-source'
            source.mkdir()
            (source / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.16)\nproject(probe C CXX)\n'
                'add_executable(probe main.cpp path.c)\n')
            (source / 'path.c').write_text('const char *source(void) { return __FILE__; }\n')
            (source / 'main.cpp').write_text(
                '#include <stdio.h>\nextern "C" const char *source(void);\n'
                'int main() { puts(source()); puts(__FILE__); }\n')
            script = '''
source "$1"
_qt_build_version() { echo test; }
srcdir=$PWD
_pkgname=runtime
pkgver=source
CXXFLAGS=
CMAKE_BUILD_PARALLEL_LEVEL=1
build
build/probe
'''
            result = subprocess.run(['bash', '-ec', script, 'probe', ROOT / 'packaging/limma-quickshell/PKGBUILD'],
                                    cwd=work, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.splitlines()[-2:], ['./runtime-source/path.c', './runtime-source/main.cpp'])


if __name__ == '__main__':
    unittest.main()
