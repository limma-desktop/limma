#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the desktop translation plugin in a fresh offscreen process."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOCALE = ROOT / 'i18n/locale'


class TranslationStartup(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='limma-translations-')
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def probe(self, qml, language='en', locale=LOCALE):
        entry = self.work / 'shell.qml'
        entry.write_text(qml)
        env = dict(os.environ, HOME=str(self.work), XDG_RUNTIME_DIR=str(self.work),
                   XDG_CONFIG_HOME=str(self.work / 'config'), XDG_CACHE_HOME=str(self.work / 'cache'),
                   LIMMA_LANGUAGE=language, LIMMA_LOCALE_DIR=str(locale),
                   QML_IMPORT_PATH=str(ROOT / '.cache/i18n-native/qml'), QML_DISABLE_DISK_CACHE='1',
                   QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
        for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'NIRI_SOCKET'):
            env.pop(name, None)
        result = subprocess.run(['qs', '-p', str(entry), '--no-color'], env=env, text=True, timeout=15,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn('Binding loop', result.stdout)
        return result.stdout

    def test_installer_catalogue_cannot_override_desktop_messages(self):
        shutil.copy(LOCALE / 'programs_en.qm', self.work / 'programs_en.qm')
        shutil.copy(LOCALE / 'programs_fr.qm', self.work / 'installer_en.qm')
        output = self.probe("""import QtQuick
import Quickshell
import LIMMA.I18n
ShellRoot {
    Component.onCompleted: Qt.callLater(() => {
        console.log("DOMAIN_TEST", qsTranslate("ManagerView", "Updates"),
                    typeof TimeZones, typeof WindowIdentity, typeof InstallerLanguage);
        Qt.quit();
    })
}
""", locale=self.work)
        self.assertIn('DOMAIN_TEST Updates object object undefined', output)


if __name__ == '__main__':
    unittest.main()
