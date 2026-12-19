#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Storage retention fixtures never inspect or change the running package DB."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'update-manager'))
sys.path.insert(0, str(ROOT / 'packaging/limma-config'))
import limma_storage_backend as backend


class Retention(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.database = root / 'database'
        self.cache = root / 'cache'
        self.holds = root / 'holds.json'
        self.cache.mkdir()
        self.database.mkdir()
        self.record(self.database / 'local', 'app', '2-1')
        self.calls = []
        for name, value in [('DATABASE', self.database), ('CACHE', self.cache), ('HOLDS', self.holds)]:
            self.enterContext(patch.object(backend, name, value))
        self.enterContext(patch.object(backend, 'configuration'))
        # Fixture roots are user-owned; production ownership checks are tested
        # separately and every filesystem operation remains inside this fixture.
        self.enterContext(patch.object(backend, 'safe', side_effect=self.fixture_safe))
        self.enterContext(patch.object(backend, 'command', side_effect=self.command))

    def fixture_safe(self, path, directory=False):
        backend.require(not path.is_symlink())
        backend.require(path.is_dir() if directory else path.is_file())
        return path

    def record(self, directory, name, version):
        path = directory / f'{name}-{version}'
        path.mkdir(parents=True)
        (path / 'desc').write_text(f'%NAME%\n{name}\n\n%VERSION%\n{version}\n')

    def archive(self, version, name='app'):
        path = self.cache / f'{name}-{version}-x86_64.pkg.tar.zst'
        path.write_text(name + ' ' + version)
        return path

    def command(self, args):
        self.calls.append(args)
        if args[:2] == ['pacman', '-Qp']:
            return Path(args[-1]).read_text()
        if args[0] == 'vercmp':
            a, b = (int(value.split('-')[0]) for value in args[1:])
            return str((a > b) - (a < b))
        raise AssertionError(args)

    def test_installed_held_and_newest_three_survive(self):
        paths = [self.archive(f'{n}-1') for n in range(1, 8)]
        self.holds.write_text(json.dumps({'holds': {'app': '3-1'}}))
        signature = Path(str(paths[0]) + '.sig')
        signature.write_text('signature')
        orphan = self.archive('1-1', 'unknown')
        answer = backend.cache_inventory()
        self.assertEqual(answer['candidates'], sorted([paths[0], signature, paths[3]]))
        self.assertNotIn(orphan, answer['candidates'])
        self.assertIn('app 2-1', answer['protected_versions'])
        self.assertIn('app 3-1', answer['protected_versions'])
        json.dumps(answer['state'])

    def test_preview_only_queries_package_tools(self):
        paths = [self.archive(f'{n}-1') for n in range(1, 8)]
        self.holds.write_text(json.dumps({'holds': {'app': '3-1'}}))
        answer = backend.cache_inventory()
        self.assertEqual({args[0] for args in self.calls}, {'pacman', 'vercmp'})
        self.assertEqual(answer['candidates'], [paths[0], paths[3]])
        self.assertEqual(answer['protected_versions'], ['app 2-1', 'app 3-1', 'app 5-1', 'app 6-1', 'app 7-1'])
        self.assertTrue(all(path.exists() for path in paths))

    def test_newest_versions_are_kept_separately_for_each_package(self):
        self.record(self.database / 'local', 'tool', '1-1')
        app = [self.archive(f'{n}-1') for n in range(1, 6)]
        tool = [self.archive(f'{n}-1', 'tool') for n in (1, 2, 3, 4, 10)]
        answer = backend.cache_inventory()
        self.assertEqual(answer['candidates'], [app[0], tool[1]])
        self.assertEqual(answer['state']['versions'], answer['protected_versions'])

    def test_corrupt_hold_blocks_every_candidate(self):
        self.holds.write_text('{')
        with self.assertRaises(ValueError):
            backend.cache_inventory()

    def test_symlink_archive_refused(self):
        original = self.archive('1-1')
        link = self.cache / 'link.pkg.tar.zst'
        link.symlink_to(original)
        with self.assertRaises(backend.Refused):
            backend.cache_inventory()

    def test_corrupt_archive_refused(self):
        self.archive('1-1').write_text('not valid metadata')
        with self.assertRaises(backend.Refused):
            backend.cache_inventory()

    def test_metadata_duplicate_refused(self):
        desc = next((self.database / 'local').glob('*/desc'))
        desc.write_text(desc.read_text() + '%VERSION%\n9-1\n')
        with self.assertRaises(backend.Refused):
            backend.read_versions(self.database / 'local')


class Locks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.object(backend, 'DATABASE', self.root))
        self.enterContext(patch.object(backend, 'LOCKS', (self.root / 'guard',)))
        self.enterContext(patch.object(backend, 'configuration'))
        self.enterContext(patch.object(backend, 'safe', side_effect=lambda path, *args: path))
        original = os.fstat
        def owned(fd):
            fields = list(original(fd))
            fields[4] = 0
            return os.stat_result(fields)
        self.enterContext(patch.object(backend.os, 'fstat', side_effect=owned))

    def test_database_lock_exists_only_while_guard_held(self):
        with backend.package_guard():
            self.assertTrue((self.root / 'db.lck').exists())
        self.assertFalse((self.root / 'db.lck').exists())

    def test_existing_database_lock_is_preserved(self):
        lock = self.root / 'db.lck'
        lock.write_text('someone else')
        with self.assertRaises(backend.Refused):
            with backend.package_guard():
                self.fail('must not enter')
        self.assertEqual(lock.read_text(), 'someone else')

    def test_abandoned_database_lock_explains_manual_recovery(self):
        lock = self.root / 'db.lck'
        lock.write_text('gone creator')
        with patch.object(backend, 'lock_message', return_value='The lock appears abandoned. Only then remove it.', create=True):
            with self.assertRaisesRegex(backend.Refused, 'abandoned.*Only then remove'):
                with backend.package_guard():
                    self.fail('must not enter')
        self.assertEqual(lock.read_text(), 'gone creator')

    def test_live_database_lock_says_wait(self):
        lock = self.root / 'db.lck'
        lock.touch()
        with patch.object(backend, 'lock_message', return_value='Wait for it to finish.', create=True):
            with self.assertRaisesRegex(backend.Refused, 'Wait for it to finish'):
                with backend.package_guard():
                    self.fail('must not enter')
        self.assertTrue(lock.exists())

    def test_guard_keeps_descriptor_for_owner_detection(self):
        from limma_package_lock import lock_message, LIVE
        with backend.package_guard():
            self.assertEqual(lock_message(self.root / 'db.lck'), LIVE)

    def test_exception_releases_owned_database_lock(self):
        with self.assertRaisesRegex(RuntimeError, 'fixture'):
            with backend.package_guard():
                raise RuntimeError('fixture')
        self.assertFalse((self.root / 'db.lck').exists())


class Paths(unittest.TestCase):
    def test_storage_coordinates_only_with_the_store(self):
        self.assertEqual(backend.LOCKS, (Path('/run/limma-store.lock'),))

    def test_cache_roots_only_queries_fixed_configuration(self):
        with patch.object(backend, 'command', return_value=str(backend.CACHE) + '/\n') as query, \
             patch.object(backend, 'safe', side_effect=lambda path, *args: path) as validate:
            self.assertEqual(backend.cache_roots(), [backend.CACHE])
        query.assert_called_once_with(['pacman-conf', 'CacheDir'])
        validate.assert_called_once_with(backend.CACHE, True)

    def test_custom_cache_roots_refused(self):
        for value in ('/home/someone/cache\n', str(backend.CACHE) + '/../../other\n',
                      str(backend.CACHE) + '\n/another/cache\n'):
            with self.subTest(value=value), patch.object(backend, 'command', return_value=value):
                with self.assertRaises(backend.Refused):
                    backend.cache_roots()

    def test_inventory_entry_limit_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('one', 'two', 'three'):
                (root / name).touch()
            with self.assertRaises(backend.Refused):
                backend.entries(root, limit=2)

    def test_expired_inventory_never_starts_next_command(self):
        token = backend.DEADLINE.set(1)
        try:
            with patch.object(backend.time, 'monotonic', return_value=2), \
                 patch.object(backend.subprocess, 'run') as run:
                with self.assertRaises(backend.Refused):
                    backend.command(['pacman-conf', 'CacheDir'])
                run.assert_not_called()
        finally:
            backend.DEADLINE.reset(token)

    def test_each_command_uses_remaining_shared_budget(self):
        token = backend.DEADLINE.set(30)
        try:
            result = subprocess.CompletedProcess([], 0, 'ok', '')
            with patch.object(backend.time, 'monotonic', return_value=23), \
                 patch.object(backend.subprocess, 'run', return_value=result) as run:
                backend.command(['pacman-conf', 'CacheDir'])
                self.assertEqual(run.call_args.kwargs['timeout'], 7)
        finally:
            backend.DEADLINE.reset(token)

    def test_world_writable_parent_refused(self):
        with self.assertRaises(backend.Refused):
            backend.safe(Path('/tmp'), True)



if __name__ == '__main__':
    unittest.main()
