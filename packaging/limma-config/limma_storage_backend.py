# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only Arch retention rules; callers alone own preview and deletion."""

from limma_i18n import translation

_ = translation('programs').gettext

from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from functools import cmp_to_key, wraps
from limma_package_lock import HOLDS, lock_message
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

try:
    from limma_paths import TRUSTED_PATH
except ModuleNotFoundError:
    TRUSTED_PATH = '/bin'

ENV = {'PATH': TRUSTED_PATH, 'LC_ALL': 'C'}
DATABASE = Path('/var/lib/pacman')
CACHE = Path('/var/cache/pacman/pkg')
LOCKS = (Path('/run/limma-store.lock'),)
NAME = re.compile(r'[a-zA-Z0-9@_+][a-zA-Z0-9@_.+-]*')
VERSION = re.compile(r'[^\s/\x00]+')
MAX_ENTRIES = 20000
MAX_ARCHIVES = 4096
MAX_OUTPUT = 8 * 1024 * 1024
SCAN_SECONDS = 45
DEADLINE = ContextVar('storage_inventory_deadline', default=None)
ARCHIVE = re.compile(r'.+\.pkg\.tar(?:\.(?:zst|xz|gz|bz2|lrz|lzo|Z))?')


class Refused(RuntimeError):
    """The retention inventory is uncertain; nothing may be removed."""


def require(condition):
    if not condition:
        raise Refused(_('Package retention could not be verified. Nothing was removed.'))


def remaining():
    deadline = DEADLINE.get()
    seconds = SCAN_SECONDS if deadline is None else deadline - time.monotonic()
    if seconds <= 0:
        raise Refused(_('Storage inventory took too long. Nothing was removed.'))
    return seconds


def bounded(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        previous = DEADLINE.get()
        token = DEADLINE.set(min(previous or float('inf'), time.monotonic() + SCAN_SECONDS))
        try:
            return function(*args, **kwargs)
        finally:
            DEADLINE.reset(token)
    return wrapper


def entries(directory, limit=MAX_ENTRIES):
    result = []
    for entry in directory.iterdir():
        remaining()
        require(len(result) < limit)
        result.append(entry)
    return sorted(result)


def command(arguments):
    result = subprocess.run([str(arg) for arg in arguments], env=ENV, cwd='/',
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=remaining())
    require(result.returncode == 0 and len(result.stdout) <= MAX_OUTPUT and len(result.stderr) <= MAX_OUTPUT)
    return result.stdout


def safe(path, directory=False):
    path = Path(path)
    require(path.is_absolute() and '..' not in path.parts)
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        require(not stat.S_ISLNK(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022)
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
    return path


@bounded
def cache_roots():
    """Read the fixed cache layout without taking locks or creating files."""
    caches = command(['pacman-conf', 'CacheDir']).splitlines()
    require(caches in ([str(CACHE) + '/'], [str(CACHE)]))
    return [safe(CACHE, True)]


def configuration():
    require(Path(command(['pacman-conf', 'DBPath']).strip()) == DATABASE)
    safe(DATABASE, True)
    cache_roots()


@contextmanager
def package_guard():
    """Exclude Store operations, then reserve the package database exclusively.

    Previews also reserve the database so installed packages cannot change
    during the scan. Only remove the database lock created by this operation.
    """
    with ExitStack() as stack:
        for path in LOCKS:
            safe(path.parent, True)
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            stream = stack.enter_context(os.fdopen(descriptor, 'w'))
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077)
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        configuration()
        directory = os.open(DATABASE, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        stack.callback(os.close, directory)
        try:
            descriptor = os.open('db.lck', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o600, dir_fd=directory)
        except FileExistsError as error:
            raise Refused(lock_message(DATABASE / 'db.lck')) from error
        stack.callback(os.close, descriptor)
        owned = os.fstat(descriptor)
        try:
            yield
        finally:
            current = os.stat('db.lck', dir_fd=directory, follow_symlinks=False)
            require((current.st_dev, current.st_ino) == (owned.st_dev, owned.st_ino))
            os.unlink('db.lck', dir_fd=directory)


def read_versions(database):
    result = {}
    for entry in entries(safe(database, True)):
        remaining()
        if entry.name == 'ALPM_DB_VERSION':
            continue
        safe(entry, True)
        desc = safe(entry / 'desc')
        require(desc.stat().st_size <= 1024 * 1024)
        lines = desc.read_text().splitlines()
        require(lines.count('%NAME%') == 1 and lines.count('%VERSION%') == 1)
        try:
            name, version = lines[lines.index('%NAME%') + 1], lines[lines.index('%VERSION%') + 1]
        except IndexError as error:
            raise Refused(_('Package metadata is incomplete.')) from error
        require(NAME.fullmatch(name) and VERSION.fullmatch(version) and name not in result)
        result[name] = version
    require(bool(result))
    return result


def hold_versions(path):
    if not path.exists() and not path.is_symlink():
        return {}
    safe(path)
    require(path.stat().st_size < 4 * 1024 * 1024)
    value = json.loads(path.read_text())
    require(isinstance(value, dict) and isinstance(value.get('holds'), dict))
    require(all(NAME.fullmatch(name) and isinstance(version, str) and VERSION.fullmatch(version)
                for name, version in value['holds'].items()))
    return value['holds']


@bounded
def cache_inventory():
    """Call under package_guard for both the preview and its consumption."""
    configuration()
    installed = read_versions(DATABASE / 'local')
    protected = set(installed.items()) | set(hold_versions(HOLDS).items())
    archives = []
    for path in entries(CACHE):
        remaining()
        if not ARCHIVE.fullmatch(path.name):
            continue
        safe(path)
        require(path.stat().st_nlink == 1)
        fields = command(['pacman', '-Qp', '--', str(path)]).split()
        require(len(fields) == 2 and NAME.fullmatch(fields[0]) and VERSION.fullmatch(fields[1]))
        name, version = fields
        # Unknown packages are retained rather than guessed from file names.
        if name in installed:
            require(len(archives) < MAX_ARCHIVES)
            archives.append((path, name, version))
    def compare(left, right):
        value = command(['vercmp', left, right]).strip()
        require(re.fullmatch(r'-?[0-9]+', value))
        return int(value)
    for name in {name for _unused, name, _unused in archives}:
        versions = {version for _unused, package, version in archives if package == name}
        protected.update((name, version) for version in sorted(versions, key=cmp_to_key(compare))[-3:])
    candidates = []
    for path, name, version in archives:
        if (name, version) in protected:
            continue
        candidates.append(path)
        signature = Path(str(path) + '.sig')
        if signature.exists() or signature.is_symlink():
            safe(signature)
            require(signature.stat().st_nlink == 1)
            candidates.append(signature)
    versions = sorted(f'{name} {version}' for name, version in protected)
    return {'roots': [CACHE], 'candidates': sorted(candidates), 'protected_versions': versions,
            'state': {'versions': versions}}
