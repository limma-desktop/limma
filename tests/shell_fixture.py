# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the shell launcher with an explicit fixture program search path."""
from pathlib import Path
import runpy
import shutil

ROOT = Path(__file__).resolve().parent.parent
RENDER = runpy.run_path(str(ROOT / 'scripts/render-paths'))


def shell_wrapper(directory, search_path, *, qs=None):
    directory.mkdir(parents=True, exist_ok=True)
    # Pin the selected test program at render time, including an intentionally
    # missing executable. The installed shell remains independent of PATH.
    program = qs or shutil.which('qs', path=search_path) or directory / 'qs'
    values = RENDER['paths'](system={'TRUSTED_PATH': search_path, 'QS': str(program)})
    wrapper = directory / 'limma-shell'
    wrapper.write_text(RENDER['substitute']((ROOT / 'scripts/limma-shell').read_text(), values))
    wrapper.chmod(0o755)
    (directory / 'limma_paths.py').write_text(RENDER['modules'](values)[0])
    for name in ('limma-shell-health', 'limma-session-files', 'limma-shell-trusted'):
        (directory / name).symlink_to(ROOT / 'scripts' / name)
    return wrapper
