"""The Mascot demo's wheel holds every owl sprite, for an installed demo, and not the art code."""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

import pytest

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


# The owl art code, a member of its own (src/demos/mascot-demo-art): never in the demo's wheel
ART_PACKAGE = 'mascot_demo_art'


@pytest.fixture(scope='module')
def member_wheel(tmp_path_factory):
    """Build the member's wheel once for this module's tests.

    Returns:
        The wheel's path.

    """
    uv = shutil.which('uv')
    assert uv is not None, 'uv is not on PATH: it builds the member wheel'
    output_directory = tmp_path_factory.mktemp('wheel')

    completed = run_command(
        command=[
            uv,
            'build',
            '--package',
            'mascot-demo',
            '--wheel',
            '--out-dir',
            str(output_directory),
        ],
        environment=os.environ,
        timeout_seconds=WHEEL_BUILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=PROJECT_ROOT,
    )

    assert completed.returncode == 0, completed.stdout
    (wheel,) = output_directory.glob('mascot_demo-*.whl')
    return wheel


def test_the_owl_sprites_ship_in_the_wheel(member_wheel):
    """The member's wheel holds every sprite file, byte for byte as the package has them."""
    wheel = member_wheel
    package_sprites = PROJECT_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo'
    with zipfile.ZipFile(wheel) as archive:
        for wheel_path in SPRITE_WHEEL_PATHS:
            assert wheel_path in archive.namelist()
            shipped = (package_sprites / 'sprites' / Path(wheel_path).name).read_bytes()
            assert archive.read(wheel_path) == shipped


def test_the_owl_generators_do_not_ship_in_the_wheel(member_wheel):
    """The wheel holds mascot_demo only: the art code ships in its own member's wheel."""
    with zipfile.ZipFile(member_wheel) as archive:
        names = archive.namelist()

    assert any(name.startswith('mascot_demo/') for name in names), names
    assert [name for name in names if name.startswith(f'{ART_PACKAGE}/')] == []
