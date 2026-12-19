# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the shell with a private desktop registry and the packaged Store icon."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.cache/theme-pictures'
spec = importlib.util.spec_from_file_location('render_shell', ROOT / 'tests/render-shell.py')
RENDER = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RENDER)


def stage(source, destination):
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source / 'shell', destination)
    for name in ('ShellRender.qml', 'SystemFixture.qml', 'ThemeShots.qml'):
        shutil.copyfile(source / 'tests/fixtures' / name, destination / name)
    with (destination / 'qmldir').open('a') as module:
        module.write('SystemFixture 1.0 SystemFixture.qml\n')
    # Resolve intermediate weights identically across separate Qt processes.
    profile = WORK / 'font-profile'
    if profile.exists():
        shutil.rmtree(profile)
    (profile / 'cache').mkdir(parents=True)
    RENDER.shipped_font_config(profile)
    for font in (profile / 'fonts').iterdir():
        face = font.resolve().stem
        if face.startswith('NotoSans-') and face.split('-', 1)[1] not in {
                'Regular', 'Bold', 'Italic', 'BoldItalic'}:
            font.unlink()


def wallpaper():
    config = WORK / 'config'
    (config / 'wpaperd').mkdir(parents=True, exist_ok=True)
    path = json.dumps(str(ROOT / 'art/wallpaper/ring.png'))
    (config / 'wpaperd/config.toml').write_text(f'[default]\npath = {path}\n')
    env = dict(os.environ, XDG_CONFIG_HOME=str(config), XDG_CACHE_HOME=str(WORK / 'cache'))
    env.pop('NIRI_SOCKET', None)
    result = json.loads(subprocess.check_output([
        sys.executable, '-B', str(ROOT / 'shell/helpers/wallpaper.py'), '1536', '960', '1', '', 'sharp'
    ], env=env, timeout=20))
    assert result['state'] == 'ready', result
    return result['texture']


def environment():
    data = WORK / 'data'
    apps = data / 'applications'
    icons = data / 'icons/hicolor/scalable/apps'
    for directory in (apps, icons):
        directory.mkdir(parents=True, exist_ok=True)
    (icons.parents[1] / 'index.theme').write_text(
        '[Icon Theme]\nName=Fixture\nDirectories=scalable/apps\n'
        '[scalable/apps]\nSize=48\nType=Scalable\nContext=Applications\n')
    shutil.copy(ROOT / 'update-manager/limma-store.svg', icons)
    shutil.copy(ROOT / 'update-manager/limma-store.desktop', apps)
    for name in ('Browser', 'Editor', 'Files'):
        (apps / f'fixture-{name.lower()}.desktop').write_text(
            f'[Desktop Entry]\nType=Application\nName={name}\nExec=true\n'
            f'Icon={ROOT / "art/icons/limma-welcome.svg"}\nTerminal=false\n')
    return dict(XDG_DATA_HOME=str(data), XDG_DATA_DIRS=str(data), QS_ICON_THEME='hicolor',
                FONTCONFIG_FILE=str(WORK / 'font-profile/fonts.conf'),
                XDG_CONFIG_HOME=str(WORK / 'config'), LIMMA_BIN='', LIMMA_SETTINGS_PROFILE='',
                LIMMA_SHELL_TRAY='0', LIMMA_SHELL_NOTIFICATIONS='0', LIMMA_TEST_MPRIS='0',
                LIMMA_TEST_SYSTEM='0', LIMMA_SHELL_GLASS_RENDERER='rhi', QT_HASH_SEED='0',
                QT_QUICK_CONTROLS_STYLE='Basic', PYTHONDONTWRITEBYTECODE='1')


def capture(staged, target, shot, theme='light', accent='orange', shader_dir=None, reference_text=False):
    log = RENDER.render(
        staged / 'ThemeShots.qml', png=target.with_suffix('.png'), stats=target.with_suffix('.json'),
        properties=dict(shot=shot, theme=theme, accent=accent, wallpaper=wallpaper()),
        width=1536, height=960, warmup=1500, milliseconds=100, ready_property='ready',
        shader_dir=shader_dir or ROOT / '.cache/shell-shaders',
        extra_env=dict(environment(), QML_DISABLE_DISTANCEFIELD='1' if reference_text else '0'))
    target.with_suffix('.log').write_text(log)
    for error in ('ReferenceError', 'TypeError', 'Binding loop', 'Unable to assign', 'Cannot assign',
                  'Cannot create delegate', 'Required property', 'Failed to deserialize', 'Failed to find shader'):
        assert error not in log, log
    stats = json.loads(target.with_suffix('.json').read_text())
    assert stats['readiness_reached'] and 'llvmpipe' in stats['renderer'], stats
    state = stats['fixture_end']
    assert state['graphics_api'] == 3 and state['nativeText'] == reference_text, state
    assert state['dark'] == (theme == 'dark'), state
    if shot in ('notification', 'reminder'):
        assert state['notificationVisible'], state
    print('PASS render', target.name, flush=True)
