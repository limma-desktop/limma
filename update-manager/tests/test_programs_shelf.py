#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop shelf offers optional packages found in configured repositories."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import programs_engine as engine

SHIPPED = Path(engine.__file__).with_name('limma-shelf.json')
KEY = dict(package='limma-sudo-key', title='Sudo key', summary='A key.')
GOOD = dict(version=1, items=[KEY])


def package(name, repository='limma'):
    return dict(repository=repository, package=name, version='0.8.0-1', summary='Packaged summary',
                licence='GPL', downloadSize=10, installedSize=20)


class ShelfFileTests(unittest.TestCase):
    def write(self, value):
        directory = tempfile.TemporaryDirectory(prefix='programs-shelf-')
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'limma-shelf.json'
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def test_a_valid_file_gives_its_items_in_order(self):
        self.assertEqual(engine.shelf_items([self.write(GOOD)]), [KEY])

    def test_a_missing_or_invalid_file_gives_an_empty_shelf(self):
        broken = [
            '{', '[]', dict(GOOD, version=2), dict(GOOD, extra=1), dict(version=1),
            dict(GOOD, items=[dict(KEY, extra=1)]),
            dict(GOOD, items=[dict(KEY, package='--root')]),
            dict(GOOD, items=[dict(KEY, package='LIMMA Key')]),
            dict(GOOD, items=[dict(KEY, title='x' * 65)]),
            dict(GOOD, items=[dict(KEY, summary='x' * 161)]),
            dict(GOOD, items=[dict(KEY, summary='')]),
            dict(GOOD, items=[dict(KEY, title='Sudo‮key')]),
            dict(GOOD, items=[dict(KEY, when=7)]),
            dict(GOOD, items=[dict(KEY, when='../x')]),
            dict(GOOD, items=[KEY, KEY]),
            dict(GOOD, items=[dict(KEY, package='p%d' % number) for number in range(9)]),
        ]
        for value in broken:
            with self.subTest(value=str(value)[:70]):
                # An invalid first file stops the search: the installed copy is not a fallback for it.
                self.assertEqual(engine.shelf_items([self.write(value), SHIPPED]), [])
        missing = Path(tempfile.gettempdir()) / 'no-such-dir-for-limma-shelf' / 'limma-shelf.json'
        self.assertEqual(engine.shelf_items([missing]), [])
        self.assertEqual(engine.shelf_items([missing, self.write(GOOD)]), [KEY])

    def test_the_shipped_file_validates_and_every_item_is_built_here(self):
        items = engine.shelf_items([SHIPPED])
        self.assertEqual([item['package'] for item in items], ['limma-sudo-key'])
        for item in items:
            self.assertTrue(engine.removal.assess(item['package'], 0, item['package'] + '\n', '')['ok'])
        # The window names no shelf package; the data file does.
        ui = Path(engine.__file__).with_name('ui')
        for source in sorted(ui.glob('*.qml')) + sorted(ui.glob('*.js')):
            for item in items:
                self.assertNotIn('"' + item['package'] + '"', source.read_text(), source.name)


class ShelfRowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='programs-shelf-engine-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.legacy = SimpleNamespace(pacman=Mock(return_value=SimpleNamespace(stdout='')),
                                      preview=Mock(), remove=Mock())
        self.engine = engine.Engine(self.legacy, self.root / 'cache')
        self.inventory = self.enterContext(patch.object(engine.arch, 'inventory', return_value=(
            {'limma/limma-sudo-key': package('limma-sudo-key')},
            {'limma-sudo-key': '0.7.0-1'})))
        self.enterContext(patch.object(engine.appstream, 'components', return_value=([], [])))
        self.enterContext(patch.object(engine.flatpak, 'discover', return_value=([], [])))
        self.enterContext(patch.object(engine.receipts, 'DIRECTORY', self.root / 'installs'))
        self.shelf_file = self.root / 'limma-shelf.json'
        self.shelf_file.write_text(json.dumps(GOOD))
        self.enterContext(patch.object(engine, 'storefront_paths',
                                       side_effect=lambda name: [
                                           self.shelf_file if name == engine.SHELF else SHIPPED.with_name(name)]))

    def test_rows_keep_the_repository_state_and_shelf_title(self):
        key, = self.engine.catalog()['shelf']
        self.assertEqual((key['name'], key['summary'], key['shelf']), ('Sudo key', 'A key.', True))
        self.assertEqual((key['installed'], key['installedVersion'], key['actions']), (True, '0.7.0-1', ['remove']))
        self.assertEqual(self.engine.details(key['key'])['program']['name'], 'limma-sudo-key')

    def test_an_unknown_condition_hides_its_item(self):
        self.shelf_file.write_text(json.dumps(dict(GOOD, items=[dict(KEY, when='unknown')])))
        self.assertEqual(self.engine.catalog()['shelf'], [])

    def test_a_package_no_repository_offers_is_left_out(self):
        self.inventory.return_value = ({}, {})
        self.assertEqual(self.engine.catalog()['shelf'], [])

    def test_the_first_configured_repository_wins(self):
        self.inventory.return_value = ({'limma-testing/limma-sudo-key': package('limma-sudo-key', 'limma-testing'),
                                        'limma/limma-sudo-key': package('limma-sudo-key')}, {})
        self.assertEqual([row['target'] for row in self.engine.catalog()['shelf']], ['limma-testing/limma-sudo-key'])

    def test_a_broken_shelf_file_leaves_the_catalog_working(self):
        self.shelf_file.write_text('{')
        answer = self.engine.catalog(scope='packages')
        self.assertTrue(answer['ok'])
        self.assertEqual(answer['shelf'], [])
        self.assertEqual(answer['total'], len(self.inventory.return_value[0]))

    def test_a_shelf_row_installs_through_the_one_target_repository_path(self):
        native = dict(ok=True, code='ready', action='install', kind='arch', target='limma/limma-sudo-key',
                      packages=[], token='b' * 64)
        self.inventory.return_value[1].clear()
        row = self.engine.catalog()['shelf'][-1]
        with patch.object(engine.arch, 'install_plan', return_value=native) as install_plan:
            plan = self.engine.plan('install', row['key'])
        install_plan.assert_called_once_with('limma/limma-sudo-key', cache=self.engine.cache, refresh=True)
        self.assertEqual((plan['ok'], plan['kind'], plan['key']), (True, 'arch', 'package:limma/limma-sudo-key'))


if __name__ == '__main__':
    unittest.main()
