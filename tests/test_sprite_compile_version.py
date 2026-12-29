"""A changed sprite compile fails the suite until ``SPRITE_COMPILE_VERSION`` is bumped.

plans/2026-12-28-persistent-sprite-compile-cache.md, decisions 4 and 12 (the sound engine's
``AUDIO_RENDER_VERSION`` rule applied to sprites): the disk layer names its folder by the compile
version, so a compiler change served from an old file because nobody bumped the number is the
failure this guards. Every sprite file the repository tracks is compiled by the loader and boiled
down to one digest (its plain fields, and per frame its duration, hitbox, rect, rows and pixels,
and the compile's surface fingerprint: ``tests/sprites/sprite_compile_comparison.py``).
``tests/fixtures/sprite_compile_versions.toml`` keeps that digest for each version, append-only:

- a compile that changed with the version unchanged fails (bump the version, add its line);
- a version with no line fails (add it);
- a bump whose digest equals the previous version's fails: a bump must mean something.

The pixel fingerprints (tests/test_repository_sprite_pixel_fingerprints.py) see only what a sprite
draws; this digest also sees what the compile holds besides.
"""

from __future__ import annotations

import hashlib
import itertools
import tomllib
from pathlib import Path

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.disk_cache import SPRITE_COMPILE_VERSION
from tests.repository_sprite_files import REPOSITORY_ACTUAL_SPRITE_FILES, repository_sprite_file_id
from tests.sprites.sprite_compile_comparison import compile_description, compile_text

VERSIONS_PATH = Path(__file__).resolve().parent / 'fixtures' / 'sprite_compile_versions.toml'


@pytest.fixture(scope='module')
def current_digest() -> str:
    """Compile every repository sprite file and digest the lot, once per module.

    Returns:
        The digest of every compile's description, in the files' path order.
    """
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))
    digest = hashlib.sha256()
    for sprite_file in sorted(REPOSITORY_ACTUAL_SPRITE_FILES, key=repository_sprite_file_id):
        name = repository_sprite_file_id(sprite_file)
        compiled = compile_text(text=sprite_file.read_text(encoding='utf-8'), source_name=name)
        digest.update(f'{name}\n{compile_description(compiled=compiled)}\n'.encode())
    return digest.hexdigest()


@pytest.fixture(scope='module')
def recorded_digests() -> dict[int, str]:
    """Read the digest recorded for each compile version.

    Returns:
        Version to digest.
    """
    table = tomllib.loads(VERSIONS_PATH.read_text(encoding='utf-8'))['versions']
    return {int(version): digest for version, digest in table.items()}


def line_to_add(*, digest: str, version: int) -> str:
    """Name the line that records a version's digest.

    Returns:
        The line.
    """
    return f'{version} = "{digest}"'


def test_the_current_compile_version_has_its_digest_recorded(recorded_digests, current_digest):
    """A version with no recorded digest fails, naming the line to add."""
    assert SPRITE_COMPILE_VERSION in recorded_digests, (
        f'SPRITE_COMPILE_VERSION is {SPRITE_COMPILE_VERSION} but {VERSIONS_PATH.name} has no line '
        f'for it: add `{line_to_add(digest=current_digest, version=SPRITE_COMPILE_VERSION)}` '
        'under [versions]'
    )


def test_a_changed_compile_fails_until_the_version_is_bumped(recorded_digests, current_digest):
    """What the loader makes of the repository's sprites is what the version's digest recorded."""
    recorded = recorded_digests.get(SPRITE_COMPILE_VERSION)
    if recorded is None:
        pytest.skip('the version has no recorded digest: the test above fails')

    assert current_digest == recorded, (
        'the loader compiles the repository sprites differently from the digest recorded for '
        f'SPRITE_COMPILE_VERSION {SPRITE_COMPILE_VERSION}: a compile that changed must bump it '
        '(glitchygames/sprites/disk_cache.py), or a cached file made by the old compiler is read. '
        f'Bump it to {SPRITE_COMPILE_VERSION + 1} and add '
        f'`{line_to_add(digest=current_digest, version=SPRITE_COMPILE_VERSION + 1)}` '
        f'under [versions] of {VERSIONS_PATH.name}. If the change was not meant, undo it'
    )


def test_a_bump_that_changed_nothing_fails(recorded_digests):
    """Each version's digest differs from the one before it: a bump must mean something."""
    versions = sorted(recorded_digests)

    for earlier, later in itertools.pairwise(versions):
        assert recorded_digests[earlier] != recorded_digests[later], (
            f'compile versions {earlier} and {later} record the same digest: a bump with no '
            'change to what the loader compiles is refused'
        )


def test_the_recorded_versions_are_one_after_another_from_one(recorded_digests):
    """No gaps, so the history reads as the versions the cache has had."""
    assert sorted(recorded_digests) == list(range(1, len(recorded_digests) + 1))


def test_the_guard_can_fail(mocker, current_digest):
    """A changed compile changes the digest: plant one and see the digest move."""
    sprite_file = min(REPOSITORY_ACTUAL_SPRITE_FILES, key=repository_sprite_file_id)
    text = sprite_file.read_text(encoding='utf-8')
    name = repository_sprite_file_id(sprite_file)
    honest = compile_description(compiled=compile_text(text=text, source_name=name))
    planted = compile_text(text=text, source_name=name)
    first_frame = next(iter(planted.animations.values()))[0]
    first_frame.duration += 1

    assert compile_description(compiled=planted) != honest
    assert len(current_digest) == hashlib.sha256().digest_size * 2
