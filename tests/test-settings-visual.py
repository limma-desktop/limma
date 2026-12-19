#!/usr/bin/env python3
# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture the settings surface through its real Qt shader path in isolation."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = Path(os.environ.get('LIMMA_SETTINGS_VISUAL_OUTPUT', ROOT / '.cache/evidence/settings-visual'))
spec = importlib.util.spec_from_file_location('render_shell', ROOT / 'tests/render-shell.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)
OUTPUT.mkdir(parents=True, exist_ok=True)
account = dict(state='ready', name='LIMMA Test User', login='limma', administrator=True)
with tempfile.TemporaryDirectory(prefix='settings-visual-') as temporary:
    profile = Path(temporary)
    config = profile / 'config' / 'wpaperd'
    config.mkdir(parents=True)
    (config / 'config.toml').write_text('[default]\npath = ' + json.dumps(str(ROOT / 'art/wallpaper/ring.png')) + '\n')
    wallpaper = json.loads(subprocess.check_output(
        [sys.executable, '-B', str(ROOT / 'shell/helpers/wallpaper.py'), '1240', '810', '1', '', 'sharp'],
        env=dict(os.environ, XDG_CONFIG_HOME=str(profile / 'config'), XDG_CACHE_HOME=str(profile / 'cache')), text=True))
    assert wallpaper['state'] == 'ready', wallpaper
    qml = profile / 'shell'
    shutil.copytree(ROOT / 'shell', qml)
    shutil.copyfile(ROOT / 'tests/fixtures/SettingsVisualTest.qml', qml / 'SettingsVisualTest.qml')
    # Exercise the real page's asynchronous helper protocol with stable details.
    details = dict(version='local',
                   computer='LIMMA Test Computer', processor='Eight-core processor',
                   graphics='Integrated graphics', memory='16 GiB',
                   disk='512 GiB total, 320 GiB free', firmware='UEFI 1.2',
                   kernel='6.12.0', window_manager='lili')
    binaries = profile / 'bin'
    binaries.mkdir()

    def status_helper(name, **payload):
        helper = binaries / ('limma-settings-' + name)
        response = dict(schema_version=1, status='ready', **payload)
        helper.write_text('#!' + sys.executable + '\nimport sys\n'
                          'assert sys.argv[1:] == ["status", "--json"]\n'
                          'print(' + repr(json.dumps(response)) + ')\n')
        helper.chmod(0o755)

    status_helper('about', details=details)
    status_helper('privacy', encryption=dict(state='encrypted', mounts=[dict(mount='/', state='encrypted')]),
                  portals=dict(state='ready', rows=[], unavailable=[]), lock=dict(state='ready', delay=300),
                  reports=dict(saved='/fixture/reports', runtime=None))
    status_helper('storage', filesystems=[dict(path='/', filesystem='ext4', pool='fixture',
                  total_bytes=80 << 30, used_bytes=25 << 30, available_bytes=55 << 30, shared_with=None)],
                  categories={kind: dict(bytes=amount, reason='') for kind, amount in
                              [('snapshots', 0), ('cache', 3 << 30), ('logs', 256 << 20), ('trash', 42 << 20)]})
    platform = qml / 'Platform.qml'
    platform.write_text(platform.read_text().replace(
        'readonly property string dataDir: "/usr/share/limma"',
        'readonly property string dataDir: ' + json.dumps(str(ROOT))))
    for page in ('appearance', 'displays', 'keyboard', 'wifi', 'about', 'privacy', 'storage', 'wallpaper', 'panel', 'windows'):
        stats = OUTPUT / (page + '.json')
        log = renderer.render(qml / 'SettingsVisualTest.qml',
                              png=OUTPUT / (page + '.png'), stats=stats,
                              properties={'requestedPage': page}, width=1240, height=810,
                              warmup=700, milliseconds=100, ready_property='ready',
                              shader_dir=ROOT / '.cache/shell-shaders',
                              extra_env={'PATH': os.pathsep.join([str(binaries), str(ROOT / 'tests/fixtures/compositor'), os.environ['PATH']]),
                                         'LIMMA_LANGUAGE': 'en',
                                         'LIMMA_FIXTURE_WALLPAPER': wallpaper['texture'],
                                         'LIMMA_FIXTURE_ACCOUNT': json.dumps(account),
                                         'LIMMA_FIXTURE_PICTURE': str(ROOT / 'art/wallpaper/fallback.png'),
                                         'QT_QUICK_CONTROLS_STYLE': 'Basic'})
        (OUTPUT / (page + '.log')).write_text(log)
        for error in ('ReferenceError', 'TypeError', 'Binding loop', 'Unable to assign',
                      'Cannot assign', 'Process failed to start', 'Cannot create delegate', 'Required property', 'Failed to deserialize', 'Failed to find shader'):
            assert error not in log, log
        result = json.loads(stats.read_text())
        assert result['readiness_reached'] and 'llvmpipe' in result['renderer'], result
        state = result['fixture_end']
        assert state['graphics_api'] == 3, state
        expected = page
        assert state['actual_page'] == expected, state
        if page == 'about':
            assert state['about_details'] == details, state
            assert state['version_label'] == 'Local build', state
            assert state['wordmark_visible'], state
            assert 'Could not load icon' not in log, log
        assert state['keyboard_connected'], state
        assert (OUTPUT / (page + '.png')).stat().st_size > 1000
        print(f'PASS: {page}: Qt shader capture; visible page {expected}')
