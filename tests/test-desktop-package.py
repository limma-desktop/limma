#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the install set without installing any package."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def fields(package, key, *, component=None):
    result = subprocess.run(['makepkg', '--printsrcinfo'], cwd=ROOT / 'packaging' / package,
                            check=True, text=True, capture_output=True)
    values = []
    selected = component is None
    for line in result.stdout.splitlines():
        name, sep, value = line.strip().partition(' = ')
        if component and name == 'pkgname':
            selected = value == component
        if selected and sep and name == key:
            values.append(value)
    return values


class DesktopPackage(unittest.TestCase):
    def test_install_set(self):
        dependencies = fields('limma-desktop', 'depends')
        self.assertEqual(set(dependencies), {
            'limma-session', 'limma-shell', 'limma-store', 'limma-notes',
            'limma-themes', 'limma-font-iosevka', 'lili', 'limma-quickshell', 'limma-portal',
            'noto-fonts', 'noto-fonts-emoji', 'pulse-native-provider', 'firefox', 'kitty', 'luciole',
        })
        self.assertEqual(len(dependencies), len(set(dependencies)))

    def test_language_data_is_selected_before_ocr(self):
        # The engine asks for a provider if the language data is not selected yet.
        dependencies = fields('limma-config', 'depends')
        self.assertLess(dependencies.index('tesseract-data-eng'), dependencies.index('tesseract'))

    def test_separate_login(self):
        optional = fields('limma-desktop', 'optdepends')
        self.assertIn('limma-login', [item.split(':')[0] for item in optional])

    def test_store_can_decode_catalog_icons(self):
        dependencies = fields('limma-config', 'depends', component='limma-store')
        self.assertTrue({'kimageformats', 'libjxl'} <= set(dependencies))

    def test_components_do_not_force_a_particular_audio_server(self):
        for recipe in ('limma-config', 'limma-quickshell', 'lili'):
            with self.subTest(recipe=recipe):
                self.assertFalse({'pipewire-pulse', 'pulseaudio'} & set(fields(recipe, 'depends')))

    def test_startup_theme_is_standalone(self):
        self.assertEqual(fields('limma-plymouth', 'depends'), ['plymouth'])
        self.assertEqual(fields('limma-plymouth', 'install'), [])
        for package in ('limma-desktop', 'limma-config', 'limma-themes'):
            self.assertFalse({'plymouth', 'limma-plymouth'} & set(fields(package, 'depends')))

    def test_startup_theme_recipe_installs_both_license_files(self):
        with tempfile.TemporaryDirectory(prefix='theme package ') as directory:
            subprocess.run(['bash', '-ec', '''
                startdir=$PWD
                pkgdir=$1
                source ./PKGBUILD
                make() { :; }
                package
            ''', '_', directory], cwd=ROOT / 'packaging/limma-plymouth', check=True)
            licenses = Path(directory) / 'usr/share/licenses/limma-plymouth'
            for source in (ROOT / 'LICENSE', ROOT / 'plymouth/NOTICE'):
                self.assertEqual((licenses / source.name).read_bytes(), source.read_bytes())

    def test_portal_satisfies_compositor(self):
        self.assertIn('xdg-desktop-portal-impl', fields('lili', 'depends'))
        self.assertIn('xdg-desktop-portal-impl', fields('limma-portal', 'provides'))
        self.assertIn('xdg-desktop-portal-gtk', fields('limma-portal', 'depends'))


if __name__ == '__main__':
    unittest.main()
