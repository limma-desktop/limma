#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The optional splash stages only its own theme and license notice."""
import configparser
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

from PIL import Image, ImageColor

ROOT = Path(__file__).resolve().parents[1]
PROMPT = {'entry.png', 'bullet.png', 'lock.png', 'capslock.png', 'keyboard.png', 'keymap-render.png'}


class PlymouthTheme(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='theme build ')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.stage = self.work / 'stage'
        self.spinner = self.work / 'prompt images'
        self.spinner.mkdir()
        for index, name in enumerate(sorted(PROMPT)):
            Image.new('RGB', (2, 2), (index, 0, 0)).save(self.spinner / name)

    def make(self, *targets):
        return subprocess.run(['make', '--no-print-directory', '-j1', *targets,
                               f'DESTDIR={self.stage}', 'PREFIX=/opt/desktop',
                               f'PLYMOUTH_SPINNER_DIR={self.spinner}'],
                              cwd=ROOT, capture_output=True, text=True)

    def test_theme_and_prompt_are_self_contained(self):
        result = self.make('install-plymouth')
        self.assertEqual(result.returncode, 0, result.stderr)
        directory = self.stage / 'opt/desktop/share/plymouth/themes/limma'
        notice = self.stage / 'opt/desktop/share/licenses/limma-plymouth/NOTICE'
        expected = {directory / name for name in PROMPT} | {
            directory / 'watermark.png', directory / 'limma.plymouth', notice}
        self.assertEqual({p for p in self.stage.rglob('*') if p.is_file() or p.is_symlink()}, expected)
        self.assertFalse(any(p.is_symlink() for p in expected))
        for name in PROMPT:
            self.assertEqual((directory / name).read_bytes(), (self.spinner / name).read_bytes())
        config = configparser.ConfigParser()
        config.read(directory / 'limma.plymouth')
        self.assertEqual(config['Plymouth Theme']['Name'], 'LIMMA')
        self.assertEqual(config['Plymouth Theme']['ModuleName'], 'two-step')
        self.assertEqual(config['two-step']['ImageDir'], '/opt/desktop/share/plymouth/themes/limma')
        source = runpy.run_path(str(ROOT / 'scripts/build-lock-wordmark'))
        _, width, height, pixels = source['generate_pixels']()
        colors = [ImageColor.getcolor(color, 'RGBA') for color in source['HOT']]
        with Image.open(directory / 'watermark.png') as mark:
            self.assertEqual(mark.mode, 'RGBA')
            self.assertEqual(mark.size, (width * 3, height * 3))
            self.assertEqual(mark.getchannel('A').histogram()[255], len(pixels) * 9)
            for x, y, _, _, color in pixels:
                self.assertEqual(mark.getpixel((3 * x + 1, 3 * y + 1)), colors[color])

    def test_missing_prompt_image_stops_before_install(self):
        (self.spinner / 'entry.png').unlink()
        result = self.make('install-plymouth')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('entry.png', result.stderr)
        self.assertFalse(self.stage.exists())

    def test_default_install_does_not_stage_a_theme(self):
        result = self.make('-n', 'install')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('plymouth', result.stdout)


if __name__ == '__main__':
    unittest.main()
