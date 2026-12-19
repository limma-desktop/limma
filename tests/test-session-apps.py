#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify login-time file associations without using the account's desktop files."""
import configparser
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/session-apps.py'
WRAPPER = (ROOT / 'scripts/lili-session').read_text()
SETUP = WRAPPER[WRAPPER.index('limma_session_environment()'):WRAPPER.index('limma_nvidia_session_policy()')]


class SessionApps(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / 'personal'
        self.apps = self.root / 'system data/applications'
        self.runtime = self.root / 'runtime'
        self.layer = self.runtime / 'limma-applications'
        for directory in (self.config, self.apps, self.runtime, self.root / 'data/applications'):
            directory.mkdir(parents=True)
        self.env = dict(PATH='/usr/bin', HOME=temp.name, LC_ALL='C', XDG_RUNTIME_DIR=str(self.runtime),
                        XDG_CONFIG_HOME=str(self.config), XDG_DATA_HOME=str(self.root / 'data'),
                        XDG_DATA_DIRS=str(self.apps.parent), XDG_CONFIG_DIRS='/fixture/custom',
                        LIMMA_DATADIR='/fixture/limma', LIMMA_LIBEXECDIR=str(HELPER.parent))
        self.entry('luciole-chooser', 'NoDisplay=true\n')
        self.entry('other.luciole', 'Exec=other\n')
        self.entry('vendor.luciole')

    def entry(self, name, extra=''):
        (self.apps / f'{name}.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Files\nExec=luciole %F\n'
            'MimeType=inode/directory;application/zip;text/html;application/x-tar;\n' + extra)

    def setup_session(self):
        output = subprocess.check_output(
            ['/bin/bash', '-c', SETUP + '''
limma_session_environment
limma_session_environment
printf '%s\\n' "$LIMMA_FILE_MANAGER_ID" "$XDG_CONFIG_DIRS"
'''], env=self.env, text=True)
        return output.splitlines()

    def test_default_file_manager_uses_installed_id(self):
        (self.root / 'bin').mkdir()
        (self.root / 'bin/luciole').symlink_to('/usr/bin/true')
        self.env['PATH'] = str(self.root / 'bin') + ':/usr/bin'
        manager, dirs = self.setup_session()
        self.assertEqual(manager, 'vendor.luciole')
        self.assertEqual(dirs.split(':'), [str(self.root / '.local/state/limma/defaults'), str(self.layer),
                                         '/fixture/limma/xdg', '/fixture/custom'])
        config = configparser.ConfigParser()
        config.read(self.layer / 'mimeapps.list')
        self.assertEqual(dict(config['Default Applications']),
                         {mime: 'vendor.luciole.desktop' for mime in
                          ('inode/directory', 'application/zip', 'application/x-tar')})
        self.assertFalse((self.config / 'mimeapps.list').exists())

        def folder_handler():
            result = subprocess.check_output(['gio', 'mime', 'inode/directory'], text=True,
                                             env=dict(self.env, XDG_CONFIG_DIRS=dirs))
            return result.splitlines()[0].split()[-1]

        self.assertEqual(folder_handler(), 'vendor.luciole.desktop')
        self.entry('personal')
        saved = '[Default Applications]\ninode/directory=personal.desktop;\n'
        personal = self.config / 'mimeapps.list'
        personal.write_text(saved)
        self.setup_session()
        self.assertEqual(folder_handler(), 'personal.desktop')
        subprocess.run(['python3', '-I', HELPER, '--clear'], env=self.env, check=True)
        self.assertFalse(self.layer.exists())
        self.assertEqual(personal.read_text(), saved)

    def test_hidden_override_blocks_lower_priority_entry(self):
        (self.root / 'data/applications/vendor.luciole.desktop').write_text('[Desktop Entry]\nHidden=true\n')
        manager, dirs = self.setup_session()
        self.assertFalse(manager)
        self.assertNotIn(str(self.layer), dirs)
        self.assertFalse(self.layer.exists())

    def test_no_runtime_means_no_writes(self):
        del self.env['XDG_RUNTIME_DIR']
        self.assertFalse(self.setup_session()[0])
        self.assertFalse((self.config / 'mimeapps.list').exists())

    def test_runtime_link_is_ignored(self):
        self.layer.symlink_to(self.config)
        self.assertFalse(self.setup_session()[0])
        self.assertFalse((self.config / 'mimeapps.list').exists())


if __name__ == '__main__':
    unittest.main()
