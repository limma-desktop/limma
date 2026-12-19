#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the built command against the help available to each desktop locale."""

from configparser import ConfigParser
import gettext
import os
from pathlib import Path
import re
import runpy
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(sys.argv[1]).resolve(strict=True)
welcome = ConfigParser(interpolation=None)
welcome.read(ROOT / 'shell/limma-welcome.desktop', encoding='utf-8')
names = welcome['Desktop Entry']
registry = (ROOT / 'shell/SettingsPageRegistry.qml').read_text(encoding='utf-8')
pages = sorted(re.findall(r'pageId: "([^"]+)"', registry))
page_list = '\n  '.join(', '.join(pages[i:i + 5]) for i in range(0, len(pages), 5))


def help_text(language, *args):
    env = {'LANG': language + '.UTF-8', 'LIMMA_LOCALE_DIR': directory, 'PATH': '/nonexistent'}
    reply = subprocess.run([BINARY, *args], env=env, capture_output=True, text=True, check=True)
    assert not reply.stderr, reply.stderr
    return reply.stdout.removesuffix('\n')


def application_help(root, source, domain, usage, session_hint):
    render = runpy.run_path(str(ROOT / 'scripts/render-paths'))
    values = render['paths'](str(root))
    helpers = Path(values['LIBEXECDIR'])
    helpers.mkdir(parents=True, exist_ok=True)
    (helpers / 'paths').write_text(render['modules'](values)[1])
    shutil.copyfile(ROOT / 'scripts/limma_i18n.py', helpers / 'limma_i18n.py')
    app = root / source.name
    app.write_text(render['substitute'](source.read_text(), values))
    for translation in sorted((ROOT / 'i18n' / domain).glob('*.po')):
        language = translation.stem
        output = root / language / 'LC_MESSAGES' / (domain + '.mo')
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['msgfmt', '--check-format', translation, '-o', output], check=True)
        with output.open('rb') as stream:
            catalogue = gettext.GNUTranslations(stream)
        expected = catalogue.gettext(usage) + '\n'
        env = {'LIMMA_LANGUAGE': language, 'LIMMA_LOCALE_DIR': str(root), 'PATH': '/usr/bin'}
        # Help must work before login without a runtime directory or a window.
        for args, status in [(['--help'], 0), (['-h'], 0), (['--help', 'extra'], 2)]:
            result = subprocess.run(['bash', app, *args], env=env, text=True, capture_output=True, timeout=5)
            assert result.returncode == status, (app.name, args, result)
            assert (result.stdout, result.stderr) == (('', expected) if status else (expected, ''))
        if os.geteuid() != 0:
            # A text login has a runtime directory but no display for Qt.
            tty = dict(env, XDG_RUNTIME_DIR=str(root), XDG_SESSION_TYPE='tty')
            hint = catalogue.gettext(session_hint)
            assert language == 'en' or hint != session_hint, (app.name, language)
            for args in ([], ['--note', '42'] if domain == 'notes' else ['--updates']):
                result = subprocess.run(['bash', app, *args], env=tty, text=True, capture_output=True, timeout=5)
                assert (result.returncode, result.stdout, result.stderr) == (1, '', hint + '\n'), result
                assert not (root / (app.name + '.lock')).exists(), 'Console invocation reached the window lock'
    assert not (helpers / '__pycache__').exists(), f'{app.name} wrote bytecode into the installation'
    print(f'PASS: {app.name} help without a session')


with TemporaryDirectory() as directory:
    apps = Path(directory) / 'apps'
    apps.mkdir()
    # A socket left by an earlier session does not make a console graphical.
    with socket.socket(socket.AF_UNIX) as display:
        display.bind(str(apps / 'wayland-0'))
    application_help(apps, ROOT / 'notes/limma-notes', 'notes',
                     'Usage: limma-notes [--note ID]', 'Sign in to a graphical session to open LIMMA Notes.')
    application_help(apps, ROOT / 'update-manager/limma-store', 'programs',
                     'Usage: limma-store [--status|--check|--updates]',
                     'Sign in to a graphical session to open LIMMA Store.')
    for source in sorted((ROOT / 'i18n/cli').glob('*.po')):
        language = source.stem
        output = Path(directory, language, 'LC_MESSAGES/cli.mo')
        output.parent.mkdir(parents=True)
        subprocess.run(['msgfmt', '--check-format', source, '-o', output], check=True)
        with output.open('rb') as stream:
            catalogue = gettext.GNUTranslations(stream)
        for command in [('--help',), ('help', '--internal'), ('lili', '--help'),
                        ('settings', '--help'), ('report', '--help')]:
            original = help_text('C', *command)
            if command[0] == 'settings':
                assert pages and page_list in original, 'missing settings page names'
                original = original.replace(page_list, '{pages}')
            localized = catalogue.gettext(original)
            if language != 'en':
                assert localized != original, (language, command, 'missing translation')
            assert help_text(language, *command) == localized.replace('{pages}', page_list), (language, command)
        default = help_text(language)
        assert default == help_text(language, '--help'), language
        if language != 'en_XA':
            name = names['Name' if language == 'en' else f'Name[{language}]']
            assert name in default, (language, name)
        print(f'PASS: {language} desktop and command help')
