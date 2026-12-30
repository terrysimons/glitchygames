"""The ``disk_sprite_cache`` fixture: turn the sprite cache's disk layer on, and prove it was used.

The test harness sets ``GLITCHYGAMES_SPRITE_CACHE_ROOT`` empty (tests/harness.py), so cache
``disk`` runs as ``ram`` and no test writes to a user's cache folder. A test of the disk layer
asks for this fixture instead: it points the root at a fresh folder of the test's own (child
processes, such as golden replays, inherit it) and fails the test at teardown when no file was
written or read there (modeled on ``disk_sound_cache``, tests/disk_sound_cache.py; checked by
tests/test_disk_sprite_cache_fixture.py). The folder starts empty, so a read needs a write in the
same test first.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from glitchygames.sprites.disk_cache import SPRITE_CACHE_ROOT_VARIABLE

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def disk_sprite_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point the sprite cache's root at a fresh folder; fail the test if nothing used it.

    Yields:
        The cache root (sprites go under ``<root>/<game>/sprites/<compile version>/``).
    """
    root = tmp_path / 'sprite-cache'
    root.mkdir()
    monkeypatch.setenv(SPRITE_CACHE_ROOT_VARIABLE, str(root))
    yield root
    if not any(path.is_file() for path in root.rglob('*')):
        pytest.fail(
            f'disk_sprite_cache: no file was written or read under {root}: the test asked for '
            'the disk layer but never used it (did cache disk run as ram?)'
        )
