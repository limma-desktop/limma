#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a fresh graphical login from inside the user's session without starting any services."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import time


def query(*arguments):
    return json.loads(subprocess.check_output(arguments, timeout=5))


def startup_wallpaper(probe):
    # The installed client bounds each request to 200 ms. On a software
    # renderer, the first desktop frames can take longer than that.
    deadline = time.monotonic() + 5
    while True:
        try:
            status = probe(os.environ['NIRI_SOCKET'])
        except TimeoutError:
            if time.monotonic() >= deadline:
                raise
        else:
            if (status.get('load_state') != 'loading' or status.get('error')
                    or time.monotonic() >= deadline):
                return status
        time.sleep(0.1)


def check_bar(status):
    """Check the shell's logical hit targets, including after an output scale change."""
    policy = status['bar_policy']
    if not (policy['visible'] and policy['normal_islands'] and policy['workspace_island']):
        return
    width = status['viewport']['width']
    edge = 0
    for name in ('logo', 'workspaces', 'clock', 'system'):
        item = status[name]
        left = item['x']
        right = left + item['width']
        if not edge <= left < right <= width:
            raise ValueError(f'Invalid top bar layout at width {width}: {name} spans '
                             f'{left} to {right}, expected within {edge} to {width}')
        edge = right


def observe(datadir):
    if ('limma' not in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':')
            or os.environ.get('XDG_SESSION_TYPE') != 'wayland'
            or not os.environ.get('WAYLAND_DISPLAY') or not os.environ.get('NIRI_SOCKET')):
        raise ValueError('Run this check inside the LIMMA Wayland session')
    for unit in ('graphical-session.target', 'lili.service'):
        subprocess.run(['systemctl', '--user', 'is-active', '--quiet', unit], check=True, timeout=5)
    outputs = query('lili', 'msg', '--json', 'outputs')
    active = sum(output.get('current_mode') is not None for output in outputs.values())
    if not active:
        raise ValueError('The compositor has no active display')
    # The legacy user service is deliberately skipped for this launch path.
    shell = query('lili', 'msg', '--json', 'trusted-shell')
    if shell.get('configured') is not True or shell.get('running') is not True:
        raise ValueError('The compositor has no running trusted shell')
    status = query('limma-shell', 'call', 'launcher', 'status')
    if status['niri']['connection'] != 'connected' or status.get('headless'):
        raise ValueError('The graphical shell is disconnected')
    check_bar(status)
    apps = status['search']['app_count']
    if type(apps) is not int or apps < 1:
        raise ValueError('The launcher has no applications')
    # Exercise the installed client so a protocol mismatch cannot hide behind
    # a working compositor command or a mock that repeats the same spelling.
    helper = runpy.run_path(str(datadir / 'shell/helpers/wallpaper.py'))
    wallpaper = startup_wallpaper(helper['compositor_wallpaper'])
    if (wallpaper.get('mode') != 'strip' or wallpaper.get('load_state') != 'ready'
            or wallpaper.get('error') or not Path(wallpaper['files']['ring']).is_file()):
        raise ValueError('The installed theme wallpaper is unavailable')
    return dict(active_outputs=active, applications=apps, trusted_shell=True, wallpaper='ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--datadir', type=Path, default=Path('/usr/share/limma'))
    args = parser.parse_args()
    try:
        print(json.dumps(observe(args.datadir)))
    except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Session check failed. {error}\n')


if __name__ == '__main__':
    main()
