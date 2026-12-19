#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Publication check for LIMMA. Every commit is checked before it reaches the public repository.

  limma_guard.py --build-baseline TREE                 print the baseline of an already published tree
  limma_guard.py --repo PATH --base SHA --head SHA --rules RULES.json [--baseline FILE] [--no-lines]

A line or a file that is already public in the baseline tree passes as it is, also after the project
rename. Everything new is checked against the private rule set. Exit status: 0 pass, 1 stop.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys

ZERO = '0' * 40
VERB = re.compile(r'\b(?:wrote|written|generated|created|reviewed)\b', re.I)
MEDIA = {'png', 'jpg', 'jpeg', 'webp', 'gif', 'ico', 'ttf', 'otf', 'woff', 'woff2', 'mp4', 'webm', 'ogg', 'oga', 'wav'}
MEDIA_LIMIT = 25 * 1024 * 1024
COMMENT = re.compile(r'^[\s#/*;<!\-]*')
# systemd unit instances such as getty@tty1.service look like mail addresses to the address rule
UNIT = re.compile(r'^[\w.-]+@[\w.-]*\.(?:service|socket|target|timer|mount|automount|path|slice|scope|device|swap)$', re.I)


def norm(line):
    value = line.rstrip().lower().replace('niri-emaki', '\u00a7c').replace('niri', '\u00a7c').replace('lili', '\u00a7c')
    return hashlib.sha1(value.replace('emaki', '\u00a7').replace('limma', '\u00a7').encode('utf-8', 'surrogateescape')).hexdigest()[:16]


def git(repo, *args, data=False):
    out = subprocess.run(['git', '-C', repo, *args], check=True, capture_output=True)
    return out.stdout if data else out.stdout.decode('utf-8', 'surrogateescape')


def build_baseline(tree):
    lines, blobs, paths = set(), set(), set()
    for entry in git(tree, 'ls-tree', '-r', 'HEAD').splitlines():
        meta, path = entry.split('\t', 1)
        _, kind, blob = meta.split()
        if kind != 'blob':
            continue
        blobs.add(blob)
        paths.add(norm(path))
        paths.add(norm(path.rsplit('/', 1)[-1]))
        data = git(tree, 'cat-file', 'blob', blob, data=True)
        if b'\0' in data[:8192]:
            continue
        for line in data.decode('utf-8', 'surrogateescape').splitlines():
            if line.strip():
                lines.add(norm(line))
    for value in sorted(blobs):
        print('B ' + value)
    for value in sorted(paths):
        print('P ' + value)
    for value in sorted(lines):
        print('L ' + value)


class Check:
    def __init__(self, rules, baseline, show_lines):
        expressions = rules['expressions']
        self.rx = {k: re.compile(v, re.I | re.M) for k, v in expressions.items()}
        self.core = re.compile(rules['core'], re.I)
        self.identity = rules['identity']
        self.signoff = 'Signed-off-by: ' + self.identity
        self.guards = [re.compile(g['expression'], g.get('flags', re.I)) for g in rules['guards']]
        spdx = rules.get('spdx', '')
        if not spdx.startswith('SPDX-License-Identifier:'):
            spdx = 'SPDX-License-Identifier: ' + spdx
        self.permitted = {rules.get('copyright', ''), spdx}
        self.lines, self.blobs, self.paths = set(), set(), set()
        for row in baseline:
            kind, _, value = row.strip().partition(' ')
            {'L': self.lines, 'B': self.blobs, 'P': self.paths}.get(kind, set()).add(value)
        self.show = show_lines
        self.stops, self.notes = [], []

    def serious(self, index, line, match):
        word = match.group()
        if self.rx['ambiguous'].fullmatch(word) or UNIT.match(word):
            return False
        # the Russian «модель» is the same ambiguous word as «model» (a window model, a data model)
        if word.lower().startswith('модел'):
            return False
        # a product name inside a longer ordinary word is not that name: «llamada», «opuscule»
        if index in (1, 2):
            before = line[match.start() - 1] if match.start() > 0 else ' '
            tail = re.match(r'[^\W\d_]*', line[match.end():]).group().lower()
            if before.isalpha() or tail not in ('', 's', 'es'):
                return False
        return True

    def text(self, where, line):
        if not line.strip() or line == self.signoff or norm(line) in self.lines:
            return
        if COMMENT.sub('', line).strip() in self.permitted:
            return
        hits = []
        for name in ('strict', 'secret', 'internal'):
            if self.rx[name].search(line):
                hits.append(name)
        if VERB.search(line) and self.rx['attribution'].search(line):
            hits.append('attribution')
        if self.core.search(line):
            hits.append('core')
        for i, guard in enumerate(self.guards):
            if any(self.serious(i, line, m) for m in guard.finditer(line)):
                hits.append('guard%d' % i)
        shown = (': ' + line.strip()[:200]) if self.show else ''
        if hits:
            self.stops.append('%s [%s]%s' % (where, ','.join(hits), shown))
        elif self.rx['ambiguous'].search(line):
            self.notes.append('%s [ambiguous]%s' % (where, shown))

    def commit(self, repo, sha):
        head = git(repo, 'show', '-s', '--format=%an <%ae>%n%cn <%ce>%n%ad%n%cd', '--date=raw', sha).splitlines()
        if head[0] != self.identity or head[1] != self.identity:
            self.stops.append('%s identity: %s / %s' % (sha[:10], head[0], head[1]))
        for stamp in head[2:4]:
            if not stamp.endswith('+0000'):
                self.stops.append('%s date offset is not +0000: %s' % (sha[:10], stamp))
        for line in git(repo, 'show', '-s', '--format=%B', sha).splitlines():
            self.text('%s message' % sha[:10], line)
        parents = git(repo, 'show', '-s', '--format=%P', sha).split()
        base = parents[0] if parents else '4b825dc642cb6eb9a060e54bf8d69288fbee4904'
        for row in git(repo, 'diff-tree', '-r', '--no-renames', '--numstat', base, sha).splitlines():
            added, _, path = row.split('\t', 2)
            known = norm(path) in self.paths or norm(path.rsplit('/', 1)[-1]) in self.paths
            if not known:
                self.text('%s path %s' % (sha[:10], path), path)
            if self.rx['path'].search(path) and not known:
                self.stops.append('%s path %s [path]' % (sha[:10], path))
            info = git(repo, 'ls-tree', sha, '--', path).split()
            if not info:
                continue
            blob = info[2]
            size = int(git(repo, 'cat-file', '-s', blob).strip())
            if added == '-':
                ext = path.rsplit('.', 1)[-1].lower() if '.' in path else ''
                if blob in self.blobs:
                    continue
                if ext not in MEDIA or size > MEDIA_LIMIT:
                    self.stops.append('%s path %s [binary %s, %d bytes]' % (sha[:10], path, ext or 'none', size))
                continue
            if size > MEDIA_LIMIT:
                self.stops.append('%s path %s [text file of %d bytes]' % (sha[:10], path, size))
        patch = git(repo, 'diff-tree', '-r', '--no-renames', '-p', '-U0', '--no-color', base, sha)
        path, number = '', 0
        for line in patch.splitlines():
            if line.startswith('+++ '):
                path = line[6:] if line.startswith('+++ b/') else line[4:]
            elif line.startswith('@@'):
                match = re.search(r'\+(\d+)', line)
                number = int(match.group(1)) if match else 0
            elif line.startswith('+') and not line.startswith('+++'):
                self.text('%s %s:%d' % (sha[:10], path, number), line[1:])
                number += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build-baseline')
    parser.add_argument('--repo')
    parser.add_argument('--base', default='')
    parser.add_argument('--head')
    parser.add_argument('--rules')
    parser.add_argument('--baseline')
    parser.add_argument('--no-lines', action='store_true')
    args = parser.parse_args()
    if args.build_baseline:
        build_baseline(args.build_baseline)
        return 0
    rules = json.load(open(args.rules, encoding='utf-8'))
    baseline = open(args.baseline, encoding='utf-8') if args.baseline else []
    check = Check(rules, baseline, not args.no_lines)
    span = args.head if not args.base or args.base == ZERO else args.base + '..' + args.head
    commits = git(args.repo, 'rev-list', '--reverse', span).split()
    for sha in commits:
        check.commit(args.repo, sha)
    for note in check.notes[:50]:
        print('NOTE ' + note)
    for stop in check.stops[:200]:
        print('STOP ' + stop)
    print('%s: %d commits, %d stops, %d notes' % ('PASS' if not check.stops else 'STOP', len(commits),
                                                   len(check.stops), len(check.notes)))
    return 1 if check.stops else 0


if __name__ == '__main__':
    sys.exit(main())
