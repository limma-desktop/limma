#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the built command against the help available to each desktop locale."""

from configparser import ConfigParser
import gettext
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(sys.argv[1]).resolve(strict=True)
welcome = ConfigParser(interpolation=None)
welcome.read(ROOT / 'shell/limma-welcome.desktop', encoding='utf-8')
names = welcome['Desktop Entry']


def help_text(language, *args):
    env = {'LANG': language + '.UTF-8', 'LIMMA_LOCALE_DIR': directory, 'PATH': '/nonexistent'}
    reply = subprocess.run([BINARY, *args], env=env, capture_output=True, text=True, check=True)
    assert not reply.stderr, reply.stderr
    return reply.stdout.removesuffix('\n')


with TemporaryDirectory() as directory:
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
            localized = catalogue.gettext(original)
            if language != 'en':
                assert localized != original, (language, command, 'missing translation')
            assert help_text(language, *command) == localized, (language, command)
        default = help_text(language)
        assert default == help_text(language, '--help'), language
        if language != 'en_XA':
            name = names['Name' if language == 'en' else f'Name[{language}]']
            assert name in default, (language, name)
        print(f'PASS: {language} desktop and command help')
