#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the small speech bubble used by Report a problem."""
import argparse
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / 'art/icons/limma-report.svg'
SIZE = 16
HOT = ('#b01e78', '#ec2a55', '#ff6a2a', '#ffb62e')
PALETTE = {'k': '#14100d', 'c': '#f2e6d8', **{str(i): color for i, color in enumerate(HOT)}}


def svg(drawing):
    """Merge adjacent cells of one colour into integer-aligned rectangles."""
    assert len(drawing) == SIZE and all(len(row) == SIZE for row in drawing)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}" '
             f'viewBox="0 0 {SIZE} {SIZE}" shape-rendering="crispEdges">']
    for y, row in enumerate(drawing):
        x = 0
        for cell, group in groupby(row):
            width = len(list(group))
            if cell != '.':
                lines.append(f'  <rect x="{x}" y="{y}" width="{width}" height="1" fill="{PALETTE[cell]}"/>')
            x += width
    return '\n'.join([*lines, '</svg>', ''])


# 'h': the bubble (Hot by position), 'c': cream, 'k': the tile, '.': transparent.
DRAWING = [
    '..kkkkkkkkkkkk..',
    '.kkkkkkkkkkkkkk.',
    'kkkhhhhhhhhhhkkk',
    'kkhhhhhcchhhhhkk',
    'kkhhhhhcchhhhhkk',
    'kkhhhhhcchhhhhkk',
    'kkhhhhhcchhhhhkk',
    'kkhhhhhcchhhhhkk',
    'kkhhhhhhhhhhhhkk',
    'kkhhhhhcchhhhhkk',
    'kkkhhhhhhhhhhkkk',
    'kkkhhhkkkkkkkkkk',
    'kkkhhkkkkkkkkkkk',
    'kkkhkkkkkkkkkkkk',
    '.kkkkkkkkkkkkkk.',
    '..kkkkkkkkkkkk..',
]


SLANT = .4


def rows():
    """Shade the speech bubble from the lower left to the upper right."""
    cells_h = [(x, y) for y, row in enumerate(DRAWING) for x, cell in enumerate(row) if cell == 'h']
    left, top = min(x for x, _ in cells_h), min(y for _, y in cells_h)
    right, bottom = max(x for x, _ in cells_h), max(y for _, y in cells_h)
    span = (bottom - top) + SLANT * (right - left)
    out = []
    for y, row in enumerate(DRAWING):
        cells = []
        for x, cell in enumerate(row):
            if cell == 'h':
                along = ((bottom - y) + SLANT * (x - left)) / span   # 0 … 1
                cell = str(min(len(HOT) - 1, int(along * len(HOT))))
            cells.append(cell)
        out.append(''.join(cells))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='fail if the shipped icon is stale')
    args = parser.parse_args()
    rendered = ("<!-- Copyright (C) 2026 Artur Yakymenko\n"
                "     SPDX-License-Identifier: GPL-3.0-or-later -->\n" + svg(rows()))
    if args.check:
        if not TARGET.is_file() or TARGET.read_text() != rendered:
            parser.exit(1, 'art/icons/limma-report.svg is stale; run python3 art/icons/limma-report.py\n')
        print('PASS: art/icons/limma-report.svg matches its drawing')
        return
    TARGET.write_text(rendered)
    print(f'Wrote {TARGET.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
