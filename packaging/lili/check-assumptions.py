#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stop a rebase until changes to non-exhaustive fork assumptions are reviewed.

Run against the source AFTER applying every package patch. These fingerprints
are review gates, not behavioral proofs. Do not regenerate them automatically:
follow the corresponding section of packaging/REBASE.md, extend the Rust tests,
and only then record the reviewed source hashes here.
"""
from hashlib import sha256
from pathlib import Path
import re
import sys

# Reviewed source: v26.04 with the desktop patches. Whole-file hashes
# deliberately reject even benign edits: a new width-changing layout path or
# a new action/render path must not slip past a narrow text-pattern check.
REVIEWED = {
    'src/trusted_keyboard.rs': (
        '558841f99d0eb5b32bfa26cd66337028e024c6418f384d7416f205aa133e61f3',
        'startup keymap snapshot and physical safety matching (B2b2)'),
    'src/tests/trusted_binds.rs': (
        '8ac77119a4f69441b0d69e6affb5ace120203daa852dbc81ac268f5319b6af7d',
        'physical keymap reload, binding and capture regressions (B2b2)'),
    'src/trusted_binds.rs': (
        '79027817290e14f34f8b5a13c644e3830b5b49d7096e3d329d535d0172732abd',
        'startup safety capture, exact packaged identity and missing-bind recovery (B2b2)'),
    'src/trusted_client.rs': (
        '5fa82583fd5d93afb567a12e7339b468aa718c99eb269f1e4864879b4da1f92a',
        'private connection, immutable launch environment, bounded in-process Quickshell IPC heartbeat restart and the shell PID on its casts and one-shot login delivery (A6, N81S, FX9, FX19)'),
    'src/trusted_prompt.rs': (
        'b188b3c5d45f3267f25b13b4e317887575e9dbb7f8613b38a7a956f90feab78c',
        'trusted role input boundary, lock gating and proof rendering (A6)'),
    'src/handlers/mod.rs': (
        '3f6d54cf1a7d3fbfc0a8c6877d759eda58eb784d045bf278d0ac5930efb191f1',
        'virtual pointer, selection and drag handlers (A6)'),
    'src/handlers/xdg_shell.rs': (
        'e0570bb9984804994a7a3213d66a253167bdf3772f4843a8d57ba6174cdb1eff',
        'popup, move and resize grab refusal (A6)'),
    'src/ipc/server.rs': (
        '1c20056d390b484418b76ad1cf997c6bc859f63dffae8ded27fff5198e041846',
        'quit acknowledgement, fixed restart, trusted state and input-picking refusal (A6)'),
    'src/utils/spawning.rs': (
        '376613abb6f8078c4386988525ed80009c8ca84c66c727f1b47dad99423d7995',
        'child environment snapshot inputs (A6)'),
    'src/main.rs': (
        'cac59aed6e5963c0ee2ac6c4c2946b0ad24742bd635f7767279396da48df19bd',
        'standalone config selection, session desktop and renderer identity, startup-only trusted command and private login handoff capture (A6, FX19)'),
    'niri-config/src/lib.rs': (
        'ebeef33ead8186969ae863a6b86d5fd1b24f812b2d4a9537d4ffafa0d5776b6a',
        'singleton trusted startup configuration (A6)'),
    'niri-ipc/src/lib.rs': (
        '241adf45d0cfb8658f6cf4dfe24e91b128178d325b59f27902890267a13e45e6',
        'fixed restart and trusted status protocol without a proof action (A6); the optional '
        'limma_tile_pos_in_view and limma_capture_safe window layout fields (X9)'),
    'src/tests/trusted_prompt.rs': (
        '25f1c885e6bbbfe83cd5a27ffcb54355fbc7f72b3ae514f040a120a9dd434148',
        'identity, input, proof pixel, lock and cast PID regressions (A6, N81S)'),
    'src/handlers/layer_shell.rs': (
        '84e9205d4fd0015991eb7b465c1ea300763faae19a785697933eea351ca72d22',
        'persistent layer keyboard focus (N6c)'),
    'src/layer/mapped.rs': (
        '94a3c9fb9c39f3828dba0860bf5423e950855435c4bc530d4f9872f55801b561',
        'persistent layer keyboard focus (N6c)'),

    'src/layout/scrolling.rs': (
        '3c5fb5dc2a522afb57c09bd1073c8ce27b0f9b242a9fad954bc6dd60bd41d45a',
        'wallpaper camera assignments and width changes (465); fullscreen inset origin, '
        'height and IPC position (N81M4); tiled IPC positions at the target view (X9)'),
    'src/layout/workspace.rs': (
        'b1ed50875066b589c37bb7525d3b6ff5f80cf8c40dd846bbc32f05c85ab094e4',
        'fullscreen inset marker accepted only from the trusted shell connection (N81M5)'),
    'src/layout/tests/limma_wallpaper.rs': (
        '0fa24a3314dc26216c97b0813781242c140334be4747e8651ab99dc8d392d8ad',
        'wallpaper camera regression coverage (465)'),
    'niri-config/src/binds.rs': (
        '6ceb4cb116e393f263cfbe53107f374eceb8236faef3c9ef734496053f9737ab',
        'new navigation actions and the wildcard match (753)'),
    'src/input/mod.rs': (
        'd32bc29d6d5298f76cafd3e5ea10816a881bd8be22c8936f4d98ea5e0d40aee0',
        'session exit, navigation action classification, safety dispatch and atomic window keyboard handover (753, B2b, X9c)'),
    'src/tests/limma_switcher_handover.rs': (
        '93e02f4620cf95386d885ee1fdafdd2fa87244195605f8e760398c51e040d681',
        'window and previous-window keyboard delivery, both layer commit orders and focus boundaries (X9c)'),
    'src/cursor.rs': (
        'e9cc29129eafa86517afe0a2d6e90038dfe7678da9d9d37d2e2f1afa0c75240f',
        'geometry, damage and opaque-region output scales (754)'),
    'src/niri.rs': (
        '7eaa1479a99de32af6098004658cd7a1e44461536e7cdd869efb0aede1203b5e',
        'own-layer exclusion, cursor scales, locked rendering static blur and keyboard arbitration, frozen bindings and the trusted shell PID (230, 464, 754, N6c, B2b, N81S); strip mode in wallpaper status (T11)'),
    'src/render_helpers/xray.rs': (
        'a79da416c0b2bfc37d5d8f6dbb25894a9f10de3d0b522d57339026d4a31d09ae',
        'static blur opaque coverage and geometry tests (230)'),
    'src/render_helpers/shaders/postprocess.frag': (
        '98f8e0727ba175e38986f689c5e315ddf31b14140e42091e391f41e3c47f2c1b',
        'static blur background alpha composition (230)'),
    'src/screencasting/mod.rs': (
        '9913848744951389449df9d67f73458d73a4d642e3abc5661b2929c415492abb',
        'cursor capture scales and locked window blanking (754)'),
}
CURSOR_PATHS = {
    'src/cursor.rs', 'src/niri.rs', 'src/screencasting/mod.rs',
    'src/tests/lock_capture.rs', 'src/trusted_prompt.rs',
}
CAPTURE_PROTOCOL = re.compile(r'image[_-]copy[_-]capture')
CURSOR_PATH = re.compile(r'\bCursorRenderElement\b|\brender_pointer\s*\(')
# Release code reads the fullscreen inset (workspace.rs); a #[cfg(test)] above its accessor
# compiles under `cargo test` but breaks `cargo build --release` (N81M5).
TEST_ONLY_INSET_ACCESSOR = re.compile(r'#\[cfg\(test\)\]\s*pub fn fullscreen_top_inset\b')


def check(source):
    failures = []
    for relative, (expected, reason) in REVIEWED.items():
        path = source / relative
        if not path.is_file():
            failures.append(f'{relative}: missing reviewed source ({reason})')
        elif sha256(path.read_bytes()).hexdigest() != expected:
            failures.append(f'{relative}: source changed; review {reason} and extend its tests')

    scrolling = source / 'src/layout/scrolling.rs'
    if scrolling.is_file() and TEST_ONLY_INSET_ACCESSOR.search(scrolling.read_text()):
        failures.append('src/layout/scrolling.rs: fullscreen_top_inset() is test-only but release '
                        'code calls it; a release build cannot compile (N81M5)')

    cursor_paths = set()
    for path in sorted((source / 'src').rglob('*.rs')):
        text = path.read_text()
        relative = path.relative_to(source).as_posix()
        if CAPTURE_PROTOCOL.search(text):
            failures.append(f'{relative}: new image-copy capture protocol; propagate the requesting '
                            'client through every capture path and test own-layer exclusion')
        if CURSOR_PATH.search(text):
            cursor_paths.add(relative)
    if cursor_paths != CURSOR_PATHS:
        failures.append('cursor render path inventory changed: review output scale at every caller '
                        f'(found {sorted(cursor_paths)})')
    return failures


def main(argv):
    if len(argv) != 2:
        print(f'Usage: {argv[0]} PATCHED_NIRI_SOURCE', file=sys.stderr)
        return 2
    failures = check(Path(argv[1]))
    if failures:
        for failure in failures:
            print(f'niri rebase guard: {failure}', file=sys.stderr)
        print('See packaging/REBASE.md, Silent-break places; do not refresh hashes without review.',
              file=sys.stderr)
        return 1
    print('niri rebase guards passed (capture, wallpaper camera, navigation actions, cursor scale, layer focus, trusted prompt)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
