#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check what a LIMMA installation adds to the launcher.

Pass an existing applications directory as a baseline to account for installed software.
"""
import argparse
import configparser
import json
from pathlib import Path
import re
import shlex
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APPLICATIONS = {'limma-welcome', 'limma-notes', 'firefox', 'kitty', 'limma-store', 'limma-report'}
DESKTOPS = ('limma',)


ESCAPES = {'s': ' ', 'n': '\n', 't': '\t', 'r': '\r', '\\': '\\', ';': ';'}


def string_list(value):
    """A desktop entry string list: an unescaped ';' ends an element, and \\s, \\n, \\t, \\r,
    \\\\ and \\; decode inside elements (specification, "Possible value types")."""
    items, item, characters = [], '', iter(value)
    for character in characters:
        if character == '\\':
            escaped = next(characters, '')
            item += ESCAPES.get(escaped, '\\' + escaped)
        elif character == ';':
            items.append(item)
            item = ''
        else:
            item += character
    return items + [item] if item else items


def shown_here(entry, desktops=DESKTOPS):
    only = string_list(entry.get('onlyshowin', ''))
    never = string_list(entry.get('notshowin', ''))
    for desktop in desktops:
        if desktop in only:
            return True
        if desktop in never:
            return False
    # A present OnlyShowIn hides the entry from unnamed desktops even when it names none.
    return 'onlyshowin' not in entry


def hidden_ids(catalog):
    return set(json.loads(re.search(r'hiddenIds: (\[[^\n]+\])', catalog.read_text())[1]))


def desktop_entries(directories):
    entries = {}
    for directory in directories:
        for path in sorted(directory.rglob('*.desktop')):
            entry_id = str(path.relative_to(directory)).removesuffix('.desktop').replace('/', '-')
            if entry_id in entries:
                continue
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read(path, encoding='utf-8')
            entries[entry_id] = dict(parser['Desktop Entry']) if parser.has_section('Desktop Entry') else {}
    return entries


def expected_applications(directories):
    for name, entry in desktop_entries(directories).items():
        if 'luciole' not in name.lower() or 'inode/directory' not in string_list(entry.get('mimetype', '')):
            continue
        if entry.get('type') != 'Application' or entry.get('nodisplay') == 'true' or entry.get('hidden') == 'true':
            continue
        command = shlex.split(entry.get('exec', ''))
        if command and Path(command[0]).name == 'luciole':
            return APPLICATIONS | {name}
    raise ValueError('Missing Luciole file manager entry')


def inventory(directories, hidden, desktops=DESKTOPS):
    entries = desktop_entries(directories)
    visible, redundant = set(), set()
    for entry_id, entry in entries.items():
        concealed = entry.get('nodisplay') == 'true' or entry.get('hidden') == 'true' or not shown_here(entry, desktops)
        if concealed and entry_id in hidden:
            redundant.add(entry_id)
        if entry.get('type') == 'Application' and not concealed and entry_id not in hidden:
            visible.add(entry_id)
    return visible, redundant


def check(directories, hidden, expected):
    visible, redundant = inventory(directories, hidden)
    faults = []
    if visible - expected:
        faults.append('Unexpected visible entries: ' + ', '.join(sorted(visible - expected)))
    if expected - visible:
        faults.append('Missing visible entries: ' + ', '.join(sorted(expected - visible)))
    if redundant:
        faults.append('Redundant hidden IDs (already hidden by the package): ' + ', '.join(sorted(redundant)))
    if faults:
        raise ValueError('\n'.join(faults))
    return visible


def self_test():
    with tempfile.TemporaryDirectory(prefix='launcher-inventory-') as temporary:
        apps = Path(temporary)
        def entry(name, extra=''):
            (apps / (name + '.desktop')).write_text('[Desktop Entry]\nType=Application\nName=Fixture\nExec=true\n' + extra)
        entry('app')
        entry('utility')
        entry('helper', 'NoDisplay=true\n')
        check([apps], {'utility'}, {'app'})
        entry('new-dependency')
        try:
            check([apps], {'utility'}, {'app'})
        except ValueError as error:
            assert 'Unexpected visible entries: new-dependency' in str(error)
        else:
            raise AssertionError('A new dependency escaped the inventory check')
        (apps / 'new-dependency.desktop').unlink()
        try:
            check([apps], {'utility', 'helper'}, {'app'})
        except ValueError as error:
            assert 'Redundant hidden IDs' in str(error)
        else:
            raise AssertionError('An already hidden helper remained on the list')
        # OnlyShowIn and NotShowIn also control visibility.
        entry('other-desktops', 'OnlyShowIn=One;Two;\n')
        entry('not-here', 'NotShowIn=limma;\n')
        entry('also-here', 'OnlyShowIn=Other;limma;\n')
        entry('not-other', 'NotShowIn=Other;\n')
        check([apps], {'utility'}, {'app', 'also-here', 'not-other'})
        try:
            check([apps], {'utility', 'other-desktops'}, {'app', 'also-here', 'not-other'})
        except ValueError as error:
            assert 'Redundant hidden IDs (already hidden by the package): other-desktops' in str(error)
        else:
            raise AssertionError('An entry hidden by OnlyShowIn remained on the list')
        for name in ('other-desktops', 'not-here', 'also-here', 'not-other'):
            (apps / (name + '.desktop')).unlink()
        # A present but empty OnlyShowIn names no desktop, so it hides the entry everywhere.
        entry('only-empty', 'OnlyShowIn=\n')
        entry('only-empty-element', 'OnlyShowIn=;\n')
        check([apps], {'utility'}, {'app'})
        assert not shown_here({'onlyshowin': ''}, ()) and shown_here({}, ())
        for name in ('only-empty', 'only-empty-element'):
            (apps / (name + '.desktop')).unlink()
        # List escapes decode before matching: "Test\sDesk" names the desktop "Test Desk".
        assert string_list(r'Test\sDesk;a\;b;c\\;\t\n\r;') == ['Test Desk', 'a;b', 'c\\', '\t\n\r']
        assert string_list('One;Two') == ['One', 'Two'] and string_list(';') == ['']
        assert shown_here({'onlyshowin': r'One;Test\sDesk;'}, ('Test Desk',))
        assert not shown_here({'notshowin': r'Test\sDesk;'}, ('Test Desk',))
        assert shown_here({'onlyshowin': r'a\;b;'}, ('a;b',))
        entry('only-escaped', 'OnlyShowIn=One;Test\\sDesk;\n')
        entry('not-escaped', 'NotShowIn=Test\\sDesk;\n')
        assert inventory([apps], {'utility'})[0] == {'app', 'not-escaped'}
        assert inventory([apps], {'utility'}, ('Test Desk',))[0] == {'app', 'only-escaped'}
        for name in ('only-escaped', 'not-escaped'):
            (apps / (name + '.desktop')).unlink()
        for path in apps.glob('*.desktop'):
            path.unlink()
        existing = {'existing', 'vim', 'mpv', 'bssh'}
        for name in APPLICATIONS | existing:
            entry(name)
        entry('fixture.luciole-chooser', 'NoDisplay=true\n')
        try:
            expected_applications([apps])
        except ValueError as error:
            assert 'Missing Luciole' in str(error)
        else:
            raise AssertionError('A helper was accepted as the file manager')
        (apps / 'fixture.luciole.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Files\nExec=/usr/bin/luciole %F\nMimeType=inode/directory;\n')
        expected = expected_applications([apps])
        assert expected == APPLICATIONS | {'fixture.luciole'}
        check([apps], hidden_ids(ROOT / 'shell/AppCatalog.qml'), expected | existing)
    print('PASS launcher inventory, visibility rules and existing applications')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', action='append', type=Path, default=[])
    parser.add_argument('--applications', action='append', type=Path,
                        help='an application directory, repeat for the system and session directories')
    parser.add_argument('--catalog', type=Path, default=ROOT / 'shell/AppCatalog.qml')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        hidden = hidden_ids(args.catalog)
        existing, _ = inventory(args.baseline, hidden)
        try:
            directories = args.applications or [Path('/usr/share/applications'),
                                                 Path('/usr/share/limma/desktop/applications')]
            actual = check(directories, hidden, expected_applications(directories) | existing)
        except ValueError as error:
            parser.exit(1, str(error) + '\n')
        print(f'PASS launcher inventory ({len(actual)} visible entries)')


if __name__ == '__main__':
    main()
