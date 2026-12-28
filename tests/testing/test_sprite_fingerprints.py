"""Tests for glitchygames.testing.sprite_fingerprints: what each sprite frame draws, recorded."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pydantic
import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import AnimatedSprite
from glitchygames.testing import sprite_files, sprite_fingerprints
from glitchygames.testing.sprite_fingerprints import (
    AnimationFingerprint,
    FrameFingerprint,
    SpriteFingerprint,
)
from tests.ledger_repositories import git

if TYPE_CHECKING:
    from pathlib import Path

    from glitchygames.sprites import SpriteFrame

DISPLAY_SIZE = (64, 64)
HEADER = 'Written by a test\nsecond line'
COLORS = """[colors."█"]
red = 255
green = 0
blue = 255

[colors."a"]
red = 10
green = 20
blue = 30

[colors."b"]
red = 40
green = 50
blue = 60
"""
# Two animations, written out of name order: "walk" (two frames) before "idle" (one, 4x3)
TWO_ANIMATIONS = f'''[glitchygames]
kind = "sprite"
version = 1

[sprite]
name = "figure"

[[animation]]
namespace = "walk"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "walk"
frame_index = 0
pixels = """
ab
ba
"""

[[animation.frame]]
namespace = "walk"
frame_index = 1
pixels = """
aa
bb
"""

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = """
████
█ab█
████
"""

{COLORS}'''
A = (10, 20, 30, 255)
B = (40, 50, 60, 255)
CLEAR = (0, 0, 0, 0)


@pytest.fixture(autouse=True)
def real_display() -> None:
    """Give the sprites a display to load into."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=DISPLAY_SIZE)


def digest_of(*pixels: tuple[int, int, int, int]) -> str:
    """Return the digest the module's rule gives these RGBA pixels, worked out by hand.

    Returns:
        The first 16 hex digits of the SHA-256 of the pixels' bytes.

    """
    data = bytes(channel for pixel in pixels for channel in pixel)
    return hashlib.sha256(data).hexdigest()[:16]


def fingerprint_of(*, directory: Path, text: str, name: str = 'figure.toml') -> SpriteFingerprint:
    """Write a sprite file and fingerprint it.

    Returns:
        Its fingerprint.

    """
    sprite_file = directory / name
    sprite_file.write_text(text, encoding='utf-8')
    return sprite_fingerprints.sprite_fingerprint(sprite_file=sprite_file, name=name)


def sprite(
    *, path: str = 'figure.toml', frames: dict[str, list[tuple[int, int, str]]] | None = None
) -> SpriteFingerprint:
    """Return a fingerprint from (width, height, digest) frames by animation name.

    Returns:
        The fingerprint.

    """
    animations = frames if frames is not None else {'idle': [(4, 3, '0' * 16)]}
    return SpriteFingerprint(
        path=path,
        animations=tuple(
            AnimationFingerprint(
                name=name,
                frames=tuple(
                    FrameFingerprint(frame=position, width=width, height=height, rgba_digest=digest)
                    for position, (width, height, digest) in enumerate(animation_frames)
                ),
            )
            for name, animation_frames in animations.items()
        ),
    )


# frame_rgba_bytes


def test_a_transparent_pixel_counts_as_clear_whatever_its_color():
    """Alpha 0 draws nothing, so its color is dropped; a visible pixel keeps every channel."""
    surface = pygame.Surface((3, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (10, 20, 30, 0))
    surface.set_at((1, 0), (1, 2, 3, 255))
    surface.set_at((2, 0), (4, 5, 6, 128))

    assert sprite_fingerprints.frame_rgba_bytes(surface=surface) == bytes([
        *CLEAR,
        1,
        2,
        3,
        255,
        4,
        5,
        6,
        128,
    ])


def test_a_pixel_the_colorkey_hides_counts_as_clear():
    """A keyed surface's key pixels draw nothing; its other pixels are opaque."""
    surface = pygame.Surface((2, 1), 0, 32)
    surface.set_colorkey((255, 0, 255))
    surface.set_at((0, 0), (255, 0, 255))
    surface.set_at((1, 0), (5, 6, 7))

    assert sprite_fingerprints.frame_rgba_bytes(surface=surface) == bytes([*CLEAR, 5, 6, 7, 255])


def test_the_pixels_as_stored_keep_the_color_of_a_clear_pixel():
    """``frame_rgba_pixels`` is the surface as stored: a clear pixel keeps its color."""
    surface = pygame.Surface((2, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (255, 0, 255, 0))
    surface.set_at((1, 0), (1, 2, 3, 255))

    assert sprite_fingerprints.frame_rgba_pixels(surface=surface) == [
        [255, 0, 255, 0],
        [1, 2, 3, 255],
    ]


def test_the_bytes_are_the_same_on_every_surface_format():
    """The same picture on a 24-bit, a 32-bit and a per-pixel alpha surface gives the same bytes."""
    pictures = [
        pygame.Surface((2, 2), 0, 24),
        pygame.Surface((2, 2), 0, 32),
        pygame.Surface((2, 2), pygame.SRCALPHA),
    ]
    for surface in pictures:
        surface.fill((9, 8, 7))
        surface.set_at((1, 1), (200, 100, 50))

    found = {sprite_fingerprints.frame_rgba_bytes(surface=surface) for surface in pictures}

    assert found == {bytes([9, 8, 7, 255] * 3 + [200, 100, 50, 255])}


# sprite_fingerprint


def two_animations_drawn() -> SpriteFingerprint:
    """Return the fingerprint TWO_ANIMATIONS draws, worked out by hand from its pixels.

    Returns:
        The fingerprint.

    """
    return SpriteFingerprint(
        path='figure.toml',
        animations=(
            AnimationFingerprint(
                name='idle',
                frames=(
                    FrameFingerprint(
                        frame=0,
                        width=4,
                        height=3,
                        rgba_digest=digest_of(*[CLEAR] * 5, A, B, *[CLEAR] * 5),
                    ),
                ),
            ),
            AnimationFingerprint(
                name='walk',
                frames=(
                    FrameFingerprint(frame=0, width=2, height=2, rgba_digest=digest_of(A, B, B, A)),
                    FrameFingerprint(frame=1, width=2, height=2, rgba_digest=digest_of(A, A, B, B)),
                ),
            ),
        ),
    )


def test_every_frame_of_every_animation_is_fingerprinted_animations_by_name(tmp_path):
    """Animations are sorted by name, frames in order, each its size and drawn pixels' digest."""
    fingerprint = fingerprint_of(directory=tmp_path, text=TWO_ANIMATIONS)

    assert fingerprint == two_animations_drawn()


def test_a_change_to_the_surface_the_sprite_draws_is_seen(tmp_path, mocker):
    """The fingerprint is of what the sprite draws, not of the loaded frame.

    The review's plant: one pixel changed where the engine builds a sprite's drawn image
    (``AnimatedSprite._create_optimized_surface``), the file untouched. Digesting the loaded
    frame (``read_only_image``) missed it: every frame is drawn from a rebuilt surface.
    """
    build_drawn_surface = AnimatedSprite._create_optimized_surface

    def planted(frame: SpriteFrame) -> pygame.Surface:
        surface = build_drawn_surface(frame)
        surface.fill((1, 2, 3), (0, 0, 1, 1))
        return surface

    mocker.patch.object(AnimatedSprite, '_create_optimized_surface', new=staticmethod(planted))

    current = fingerprint_of(directory=tmp_path, text=TWO_ANIMATIONS)

    assert sprite_fingerprints.sprite_differences(
        recorded=two_animations_drawn(), current=current
    ) == [
        "figure.toml animation 'idle' frame 0: pixels changed",
        "figure.toml animation 'walk' frame 0: pixels changed",
        "figure.toml animation 'walk' frame 1: pixels changed",
    ]


def test_drawn_frames_shows_each_frame_in_the_sprites_own_order(tmp_path):
    """Each frame is shown in turn, animations in load order: its image is the sprite's own."""
    sprite_file = tmp_path / 'figure.toml'
    sprite_file.write_text(TWO_ANIMATIONS, encoding='utf-8')
    sprite = sprite_fingerprints.load_sprite_or_refusal(sprite_file=sprite_file, name='figure')
    assert isinstance(sprite, AnimatedSprite)

    shown = [
        (drawn.animation, drawn.frame_index, drawn.frame, drawn.image is sprite.image)
        for drawn in sprite_fingerprints.drawn_frames(sprite=sprite)
    ]

    assert shown == [
        ('walk', 0, sprite.animations['walk'][0], True),
        ('walk', 1, sprite.animations['walk'][1], True),
        ('idle', 0, sprite.animations['idle'][0], True),
    ]


def test_a_refusal_names_the_file_by_its_recorded_name_never_its_path(tmp_path):
    """A loader message holding the file's path reads the same in every checkout."""
    missing = tmp_path / 'missing.toml'

    refusal = sprite_fingerprints.load_sprite_or_refusal(
        sprite_file=missing, name='sprites/missing.toml'
    )

    assert refusal == 'FileNotFoundError: Sprite file not found: sprites/missing.toml'


def test_the_loading_display_leaves_a_callers_display_as_it_was():
    """With pygame started and a display set, the tool's display changes nothing."""
    display = pygame.display.get_surface()

    with sprite_fingerprints.sprite_loading_display():
        assert pygame.display.get_surface() is display

    assert pygame.get_init()
    assert pygame.display.get_surface() is display


def test_the_loading_display_takes_back_the_display_it_set_for_a_caller_with_none():
    """With pygame running but no display set, the 1x1 display is gone again after."""
    pygame.display.quit()
    pygame.display.init()
    assert pygame.display.get_surface() is None

    with sprite_fingerprints.sprite_loading_display():
        assert pygame.display.get_surface() is not None

    assert pygame.get_init()
    assert pygame.display.get_init()
    assert pygame.display.get_surface() is None


def test_the_loading_display_leaves_a_stopped_display_module_stopped_for_a_caller():
    """With pygame running but its display module quit, the display module ends quit again."""
    pygame.display.quit()
    assert not pygame.display.get_init()

    with sprite_fingerprints.sprite_loading_display():
        assert pygame.display.get_surface() is not None

    assert pygame.get_init()
    assert not pygame.display.get_init()
    pygame.display.init()


def test_the_loading_display_starts_and_stops_pygame_for_a_tool():
    """With no pygame running, it starts pygame with a 1x1 display and stops it after."""
    pygame.quit()

    with sprite_fingerprints.sprite_loading_display():
        surface = pygame.display.get_surface()
        assert surface is not None
        assert surface.get_size() == sprite_fingerprints.LOADING_DISPLAY_SIZE

    assert not pygame.get_init()


def test_a_one_pixel_recolor_is_named_by_file_animation_and_frame(tmp_path):
    """Recoloring one pixel of walk's frame 1 fails that frame alone."""
    recorded = fingerprint_of(directory=tmp_path, text=TWO_ANIMATIONS)
    recolored = TWO_ANIMATIONS.replace('aa\nbb', 'aa\nba')

    current = fingerprint_of(directory=tmp_path, text=recolored)

    assert sprite_fingerprints.sprite_differences(recorded=recorded, current=current) == [
        "figure.toml animation 'walk' frame 1: pixels changed"
    ]


def test_a_file_the_loader_refuses_is_recorded_with_its_refusal_not_its_path(tmp_path):
    """The refusal is kept, with the file's own path replaced by its recorded name."""
    sprite_file = tmp_path / 'broken.toml'
    sprite_file.write_text('[sprite]\nname = 3\n', encoding='utf-8')

    fingerprint = sprite_fingerprints.sprite_fingerprint(
        sprite_file=sprite_file, name='fixtures/broken.toml'
    )

    assert fingerprint.animations == ()
    assert fingerprint.load_error.startswith('ValueError: ')
    assert str(tmp_path) not in fingerprint.load_error


def test_repository_fingerprints_are_every_tracked_sprite_named_from_the_root(tmp_path):
    """The repository's sprite discovery decides the files: tracked sprites only, in path order."""
    git(repository=tmp_path, arguments=['init', '--quiet'])
    (tmp_path / 'sprites').mkdir()
    (tmp_path / 'sprites' / 'b.toml').write_text(TWO_ANIMATIONS, encoding='utf-8')
    (tmp_path / 'a.toml').write_text(TWO_ANIMATIONS, encoding='utf-8')
    (tmp_path / 'settings.toml').write_text('[speed]\nmaximum = 3\n', encoding='utf-8')
    (tmp_path / 'untracked.toml').write_text(TWO_ANIMATIONS, encoding='utf-8')
    git(repository=tmp_path, arguments=['add', 'sprites/b.toml', 'a.toml', 'settings.toml'])

    found = sprite_fingerprints.repository_fingerprints(repository_root=tmp_path)

    assert [fingerprint.path for fingerprint in found] == ['a.toml', 'sprites/b.toml']
    assert found[0].animations == found[1].animations != ()


# The recording's text


def test_the_text_reads_back_sorted_by_path_with_its_header():
    """Every value survives the text, files sorted by path; the header is comment lines."""
    fingerprints = [
        sprite(path='z.toml', frames={'idle': [(4, 3, 'a' * 16)], 'walk': [(2, 2, 'b' * 16)] * 2}),
        SpriteFingerprint(path='broken.toml', load_error='ValueError: no sprite'),
        sprite(path='a.toml'),
    ]

    text = sprite_fingerprints.fingerprints_text(fingerprints=fingerprints, header=HEADER)

    assert text.startswith('# Written by a test\n# second line\n')
    assert sprite_fingerprints.parse_fingerprints(text=text) == sorted(
        fingerprints, key=lambda fingerprint: fingerprint.path
    )


def test_the_text_has_one_line_per_frame():
    """A frame is one line, so a re-take's diff names each changed frame's line."""
    text = sprite_fingerprints.fingerprints_text(
        fingerprints=[sprite(frames={'walk': [(2, 2, 'b' * 16), (2, 2, 'c' * 16)]})], header=HEADER
    )

    frame_lines = [line for line in text.splitlines() if 'rgba_digest' in line]
    assert frame_lines == [
        '    {frame = 0, width = 2, height = 2, rgba_digest = "bbbbbbbbbbbbbbbb"},',
        '    {frame = 1, width = 2, height = 2, rgba_digest = "cccccccccccccccc"},',
    ]


def test_the_text_is_not_found_as_a_sprite_file():
    """The repository's sprite discovery never takes the recording for a sprite file."""
    text = sprite_fingerprints.fingerprints_text(
        fingerprints=[sprite(), SpriteFingerprint(path='b.toml', load_error='x')], header=HEADER
    )

    assert not sprite_files.is_sprite_text(text=text)


def test_a_recording_with_a_wrong_value_is_refused():
    """Every value is validated as it is read back."""
    text = sprite_fingerprints.fingerprints_text(fingerprints=[sprite()], header=HEADER)

    with pytest.raises(pydantic.ValidationError):
        sprite_fingerprints.parse_fingerprints(text=text.replace('width = 4', 'width = "4"'))


# Differences


def test_an_unchanged_sprite_has_no_differences():
    """The same fingerprint recorded and now: nothing to report."""
    assert sprite_fingerprints.sprite_differences(recorded=sprite(), current=sprite()) == []


def test_a_sprite_with_no_recorded_fingerprint_is_named():
    """A new sprite file fails until its fingerprints are taken."""
    assert sprite_fingerprints.sprite_differences(recorded=None, current=sprite()) == [
        'figure.toml: no fingerprint recorded'
    ]


def test_a_changed_load_error_is_named():
    """A file that starts or stops loading is a difference."""
    refused = SpriteFingerprint(path='figure.toml', load_error='ValueError: no sprite')

    assert sprite_fingerprints.sprite_differences(recorded=refused, current=sprite()) == [
        "figure.toml: load error 'ValueError: no sprite' -> ''"
    ]


def test_an_animation_in_one_side_only_is_named():
    """An animation added or removed is named, and the shared one still compared."""
    recorded = sprite(frames={'idle': [(4, 3, 'a' * 16)], 'old': [(1, 1, 'a' * 16)]})
    current = sprite(frames={'idle': [(4, 3, 'b' * 16)], 'new': [(1, 1, 'a' * 16)]})

    assert sprite_fingerprints.sprite_differences(recorded=recorded, current=current) == [
        "figure.toml animation 'new': only in the file now",
        "figure.toml animation 'old': only recorded",
        "figure.toml animation 'idle' frame 0: pixels changed",
    ]


def test_a_resized_frame_is_named_with_both_sizes():
    """A size change is reported as one, not as changed pixels."""
    recorded = sprite(frames={'idle': [(4, 3, 'a' * 16)]})
    current = sprite(frames={'idle': [(5, 3, 'b' * 16)]})

    assert sprite_fingerprints.sprite_differences(recorded=recorded, current=current) == [
        "figure.toml animation 'idle' frame 0: size 4x3 -> 5x3"
    ]


def test_a_changed_frame_count_is_named_after_the_frames_both_have():
    """The frames both sides have are compared; the count change is its own line."""
    recorded = sprite(frames={'idle': [(4, 3, 'a' * 16)]})
    current = sprite(frames={'idle': [(4, 3, 'a' * 16), (4, 3, 'b' * 16)]})

    assert sprite_fingerprints.sprite_differences(recorded=recorded, current=current) == [
        "figure.toml animation 'idle': 1 frames recorded, 2 now"
    ]


def test_a_fingerprint_without_its_sprite_file_is_stale():
    """A recorded path no longer found is named; one still found is not."""
    recorded = [sprite(path='gone.toml'), sprite(path='kept.toml')]

    assert sprite_fingerprints.stale_fingerprints(
        recorded=recorded, sprite_file_names=['kept.toml', 'new.toml']
    ) == ['gone.toml: fingerprint recorded, but no such sprite file']


def test_whole_recordings_compare_stale_first_then_each_file_by_path():
    """The re-take's report: stale fingerprints, then every current file's differences."""
    recorded = [sprite(path='gone.toml'), sprite(path='b.toml')]
    current = [sprite(path='c.toml'), sprite(path='b.toml', frames={'idle': [(1, 1, 'f' * 16)]})]

    assert sprite_fingerprints.differences(recorded=recorded, current=current) == [
        'gone.toml: fingerprint recorded, but no such sprite file',
        "b.toml animation 'idle' frame 0: size 4x3 -> 1x1",
        'c.toml: no fingerprint recorded',
    ]
