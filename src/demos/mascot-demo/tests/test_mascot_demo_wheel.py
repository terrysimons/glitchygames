"""The Mascot demo's wheel holds every owl sprite, so an installed demo can read them."""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

from glitchygames.process import OutputCapture, run_command

# src/demos/mascot-demo/tests/ -> the repository root, where `uv build --package` runs
PROJECT_ROOT = Path(__file__).resolve().parents[4]
# The sprites, package data: the demo reads them through mascot_demo's own path
SPRITE_WHEEL_PATHS = tuple(
    f'mascot_demo/sprites/{name}.toml'
    for name in (
        'nixie',
        'grimwire',
        'triode',
        'ohm',
        'hertz',
        'kelvin',
        'henry',
        'watt',
        'farad',
        'joule',
        'diode',
        'relay',
        'fuse',
        'patch',
        'hex',
        'qubit',
        'ferro',
        'byte',
        'retort',
        'argent',
        'athanor',
        'augur',
        'nyx',
        'cantrip',
        'wyrd',
        'cinder',
        'bramble',
        'tempest',
        'lich',
        'strix',
        'glamour',
        'puca',
        'ogham',
    )
)
# Building the member's wheel resolves its build backend: allow for a cold uv cache
WHEEL_BUILD_TIMEOUT_SECONDS = 300.0


def test_the_owl_sprites_ship_in_the_wheel(tmp_path):
    """The member's wheel holds every sprite file, byte for byte as the package has them."""
    uv = shutil.which('uv')
    assert uv is not None, 'uv is not on PATH: it builds the member wheel'

    completed = run_command(
        command=[uv, 'build', '--package', 'mascot-demo', '--wheel', '--out-dir', str(tmp_path)],
        environment=os.environ,
        timeout_seconds=WHEEL_BUILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=PROJECT_ROOT,
    )

    assert completed.returncode == 0, completed.stdout
    (wheel,) = tmp_path.glob('mascot_demo-*.whl')
    package_sprites = PROJECT_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo'
    with zipfile.ZipFile(wheel) as archive:
        for wheel_path in SPRITE_WHEEL_PATHS:
            assert wheel_path in archive.namelist()
            shipped = (package_sprites / 'sprites' / Path(wheel_path).name).read_bytes()
            assert archive.read(wheel_path) == shipped
