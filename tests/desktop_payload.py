# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect the same file mapping used by the split package staging targets."""
from pathlib import Path
import runpy
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def files(*components):
    render = runpy.run_path(str(ROOT / 'scripts/render-paths'))
    stage = runpy.run_path(str(ROOT / 'scripts/desktop_files.py'))
    args = SimpleNamespace(core_bin=ROOT / '.cache/target/release/limma',
                           sudo_build=ROOT / '.cache/sudo-build',
                           capture_build=ROOT / '.cache/capture-build')
    payload = stage['Payload'](render['paths'](), args)
    for component in components:
        getattr(payload, component.replace('-', '_'))()
    return {str(name): source for name, (source, mode) in payload.files.items()}
