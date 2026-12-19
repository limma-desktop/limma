# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Arch producer of the desktop state: pacman transactions and the installed desktop packages.

Only `limma-session-update` reads this module; the session asks that command for its JSON state.
"""
import hashlib
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path

import limma_session_state as session


SESSION_TARGETS = ('limma-session', 'limma-shell', 'lili', 'limma-quickshell', 'qt6-*')
LOCK = Path('/var/lib/pacman/db.lck')
PACKAGES = Path('/var/lib/pacman/local')


def pacman_changes_system(command):
    """Recognize installed-package operations, excluding queries and other roots."""
    operations, options = set(), set()
    arguments = iter(os.fsdecode(arg) for arg in command[1:] if arg)
    paths = {'--root': '/', '--sysroot': '/', '--dbpath': '/var/lib/pacman',
             '-r': '/', '-b': '/var/lib/pacman'}
    values = {'--arch', '--assume-installed', '--cachedir', '--color', '--config',
              '--gpgdir', '--hookdir', '--ignore', '--ignoregroup', '--logfile',
              '--overwrite', '--print-format'}
    long_operations = {'--sync': 'S', '--upgrade': 'U', '--remove': 'R',
                       '--query': 'Q', '--files': 'F', '--database': 'D', '--deptest': 'T'}
    for argument in arguments:
        if argument == '--':
            break
        if argument.startswith('--'):
            option, separator, value = argument.partition('=')
            if option in paths:
                value = value if separator else next(arguments, '')
                if not value or os.path.normpath(value) != paths[option]:
                    return False
            elif option in long_operations:
                operations.add(long_operations[option])
            else:
                options.add(option)
                if option in values and not separator:
                    next(arguments, '')
        elif argument.startswith('-'):
            cluster = argument[1:]
            for index, option in enumerate(cluster):
                if '-' + option in paths:
                    value = cluster[index + 1:] or next(arguments, '')
                    if not value or os.path.normpath(value) != paths['-' + option]:
                        return False
                    break
                if option in 'SURQFDT':
                    operations.add(option)
                else:
                    options.add(option)
    if len(operations) != 1 or not operations.intersection('SUR'):
        return False
    if options.intersection({'p', 'h', 'V', '--print', '--print-format', '--help', '--version'}):
        return False
    if operations == {'S'} and options.intersection(
            {'s', 'i', 'l', 'g', 'c', '--search', '--info', '--list', '--groups', '--clean'}):
        return False
    return not options.intersection({'w', '--downloadonly'})


def transaction_running(lock=None):
    lock = LOCK if lock is None else lock
    if session.readonly_root():
        return False
    try:
        lock_stat = lock.stat()
    except FileNotFoundError:
        lock_stat = None
    for process in session.PROC.iterdir():
        if not process.name.isdecimal() or session.process_start(process.name) is None:
            continue
        try:
            if (process / 'comm').read_text().strip() == 'pacman':
                command = (process / 'cmdline').read_bytes().split(b'\0')
                if not pacman_changes_system(command):
                    continue
                try:
                    if session.root_id(process / 'root') != session.root_id(session.ROOT):
                        continue
                except OSError:
                    # Readers may see pacman arguments but lack access to its root.
                    pass
                return True
        except OSError:
            pass
        # Other clients may hold the same database lock. Its contents are
        # private to the package manager and a stale file has no live holder.
        if lock_stat is not None:
            try:
                for fd in (process / 'fd').iterdir():
                    try:
                        held = fd.stat()
                        if (held.st_dev, held.st_ino) == (lock_stat.st_dev, lock_stat.st_ino):
                            return True
                    except OSError:
                        continue
            except OSError:
                pass
    return False


def state_sources():
    """What a transaction writes that `transaction_running` and `desktop_id` read: the lock comes
    and goes with every transaction, and the database gains or loses an entry per package."""
    return [LOCK, PACKAGES]


def session_component(name):
    return any(fnmatchcase(name, pattern) for pattern in SESSION_TARGETS)


def desktop_packages(packages=None):
    """Installed name-version-release entries of the packages a session runs from."""
    packages = PACKAGES if packages is None else packages
    # Entry names are name-pkgver-pkgrel; neither version field contains a hyphen. The
    # entry's desc also holds the install reason, which pacman -D changes without
    # replacing files, so only the entry name identifies a payload.
    names = (desc.parent.name for desc in packages.glob('*/desc'))
    return sorted(name for name in names
                  if name.count('-') >= 2 and session_component(name.rsplit('-', 2)[0]))


def desktop_id(packages=None):
    """An opaque identity that changes whenever a desktop package is installed, replaced or removed."""
    return hashlib.sha256(json.dumps(desktop_packages(packages)).encode()).hexdigest()[:24]


def session_components(names):
    """The transaction's packages that a running session has loaded."""
    return sorted({name for name in names if session_component(name)})
