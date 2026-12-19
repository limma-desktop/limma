# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Refuse package and repository changes while the running root is not the next boot's root.

After a restore is prepared (mode `pending`) or while a recovery snapshot runs (`snapshot`),
changes land in a root that the next restart discards. Repository changes share this check.
"""
import json
import os
from pathlib import Path

try:
    from limma_paths import BINDIR
    ROLLBACK = str(Path(BINDIR) / 'limma-rollback')
except ModuleNotFoundError:
    ROLLBACK = 'limma-rollback'


def restore_status(run, executable):
    """A desktop installation can have no system restore provider."""
    try:
        return run([executable, 'status', '--json'])
    except FileNotFoundError as error:
        # An installed helper with a missing interpreter or a broken link
        # cannot establish whether a restore is pending.
        if error.filename != executable or os.path.lexists(executable):
            raise
        return None


def require_update_root(run, pending, unknown):
    """Raise RuntimeError(pending) on a restored or snapshot root, RuntimeError(unknown) if unsure.

    run: the caller's runner, called with an argument list; returns returncode and stdout.
    """
    result = restore_status(run, ROLLBACK)
    if result is None:
        return
    try:
        mode = json.loads(result.stdout)['mode'] if result.returncode == 0 else ''
    except (ValueError, KeyError, TypeError):
        mode = ''
    if mode in ('pending', 'snapshot'):
        raise RuntimeError(pending)
    if mode not in ('normal', 'unsupported'):
        raise RuntimeError(unknown)
