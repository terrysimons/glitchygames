"""Tests for glitchygames.testing.sprite_baseline: recording today's hitboxes and drawn frames."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pydantic
import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.testing import sprite_baseline
from glitchygames.testing.sprite_baseline import FrameRecord, FrameSurfaceKind, SpriteRecord

if TYPE_CHECKING:
    from pathlib import Path

DISPLAY_SIZE = (64, 64)
COLORS = """[colors."█"]
red = 255
green = 0
blue = 255

[colors."a"]
red = 10
green = 20
blue = 30
"""
# A 4x3 frame with a 2x1 figure in its middle, and no hitbox in the file
FIGURE_IN_A_FRAME = f'''[glitchygames]
kind = "sprite"
version = 1

[sprite]
name = "figure"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = """
████
█aa█
████
"""

{COLORS}'''
DECLARED_HITBOX = FIGURE_IN_A_FRAME.replace(
    '[sprite]\nname = "figure"\n',
    '[sprite]\nname = "figure"\n\n'
    '[sprite.hitbox]\noffset_x = 1\noffset_y = 0\nwidth = 3\nheight = 2\n',
)
# A half-transparent color: the frame draws from a per-pixel alpha surface
TRANSLUCENT = FIGURE_IN_A_FRAME.replace('blue = 30\n', 'blue = 30\nalpha = 128\n')
# Every pixel visible: drawn the same over black and over white
ALL_VISIBLE = FIGURE_IN_A_FRAME.replace('████\n█aa█\n████', 'aaaa\naaaa\naaaa')


@pytest.fixture(autouse=True)
def real_display() -> None:
    """Give the sprites a display to load into."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=DISPLAY_SIZE)


def record_of(*, directory: Path, text: str, name: str = 'figure.toml') -> SpriteRecord:
    """Write a sprite file and record it.

    Returns:
        SpriteRecord: The record.

    """
    sprite_file = directory / name
    sprite_file.write_text(text, encoding='utf-8')
    return sprite_baseline.sprite_record(sprite_file=sprite_file, name=name)


def frame(**changes: object) -> FrameRecord:
    """Return a frame record with plain values, some changed.

    Returns:
        FrameRecord: The record.

    """
    values: dict[str, object] = {
        'animation': 'idle',
        'frame_index': 0,
        'hitbox': (0, 0, 4, 3),
        'hitbox_declared': False,
        'surface': FrameSurfaceKind.KEYED,
        'over_black': '0' * 16,
        'over_white': '1' * 16,
    }
    values.update(changes)
    return FrameRecord.model_validate(values)


def test_an_untagged_animated_frame_collides_as_its_visible_pixels(tmp_path):
    """A frame's key pixels are transparent in its image, so the default fits the figure.

    Before sprite clean-up Task 5b step 2 the frame's image kept the key opaque and this frame
    collided as its whole frame, (0, 0, 4, 3).
    """
    record = record_of(directory=tmp_path, text=FIGURE_IN_A_FRAME)

    (only_frame,) = record.frames
    assert only_frame.animation == 'idle'
    assert only_frame.frame_index == 0
    assert only_frame.hitbox == (1, 1, 2, 1)
    assert only_frame.hitbox_declared is False


def test_a_declared_hitbox_is_recorded_as_declared(tmp_path):
    """A [sprite.hitbox] is what the sprite collides with, and is marked declared."""
    record = record_of(directory=tmp_path, text=DECLARED_HITBOX)

    (only_frame,) = record.frames
    assert only_frame.hitbox == (1, 0, 3, 2)
    assert only_frame.hitbox_declared is True


def test_transparent_pixels_draw_differently_over_black_and_white(tmp_path):
    """The two digests differ exactly when some pixel shows the background."""
    with_key = record_of(directory=tmp_path, text=FIGURE_IN_A_FRAME, name='key.toml')
    all_visible = record_of(directory=tmp_path, text=ALL_VISIBLE, name='visible.toml')

    assert with_key.frames[0].over_black != with_key.frames[0].over_white
    assert all_visible.frames[0].over_black == all_visible.frames[0].over_white


def test_each_surface_kind_is_named(tmp_path):
    """Opaque colors draw keyed, a translucent one per-pixel alpha; a plain surface is opaque."""
    keyed = record_of(directory=tmp_path, text=FIGURE_IN_A_FRAME, name='key.toml')
    per_pixel = record_of(directory=tmp_path, text=TRANSLUCENT, name='translucent.toml')

    assert keyed.frames[0].surface == FrameSurfaceKind.KEYED
    assert per_pixel.frames[0].surface == FrameSurfaceKind.PER_PIXEL_ALPHA
    assert sprite_baseline._surface_kind(surface=pygame.Surface((2, 2))) == (
        FrameSurfaceKind.OPAQUE
    )


def test_a_refused_file_is_recorded_with_its_refusal(tmp_path):
    """A file the engine cannot load is still in the recording, so a comparison sees it."""
    record = record_of(directory=tmp_path, text='[glitchygames]\nkind = "sound"\nversion = 1\n')

    assert record.frames == ()
    assert record.load_error


def test_a_refusal_names_the_file_by_its_recorded_name_not_its_path(tmp_path):
    """A refusal whose message holds the file's path reads the same in every checkout.

    The baseline once kept the absolute path, so two checkouts' recordings differed on it (the
    fingerprints' review, M2): it now loads through the fingerprints' shared load.
    """
    record = sprite_baseline.sprite_record(
        sprite_file=tmp_path / 'missing.toml', name='sprites/missing.toml'
    )

    assert record.load_error == 'FileNotFoundError: Sprite file not found: sprites/missing.toml'


def test_a_recording_reads_back_to_the_same_records(tmp_path):
    """The TOML text round-trips: parsing what was written gives the records, sorted by name."""
    records = [
        record_of(directory=tmp_path, text=DECLARED_HITBOX, name='b.toml'),
        record_of(directory=tmp_path, text=FIGURE_IN_A_FRAME, name='a.toml'),
        SpriteRecord(name='c.toml', load_error='ValueError: refused'),
    ]

    text = sprite_baseline.baseline_text(records=records)

    assert sprite_baseline.parse_baseline(text=text) == sorted(
        records, key=lambda record: record.name
    )


def test_a_recording_with_an_unknown_frame_field_is_refused():
    """Reading back validates every frame: an unknown field is an error, not ignored."""
    text = '[[sprite]]\nname = "a.toml"\n\n[[sprite.frame]]\nanimation = "idle"\ncolour = 1\n'

    with pytest.raises(pydantic.ValidationError, match='colour'):
        sprite_baseline.parse_baseline(text=text)


def test_identical_recordings_have_no_differences():
    """The same records twice compare clean."""
    records = [SpriteRecord(name='a.toml', frames=(frame(),))]

    assert sprite_baseline.differences(before=records, after=records) == []


@pytest.mark.parametrize(
    ('changes', 'expected'),
    [
        ({'hitbox': (1, 1, 2, 1)}, 'a.toml idle[0]: default hitbox (0, 0, 4, 3) -> (1, 1, 2, 1)'),
        (
            {'surface': FrameSurfaceKind.PER_PIXEL_ALPHA},
            'a.toml idle[0]: surface keyed -> per-pixel-alpha',
        ),
        ({'over_white': '2' * 16}, 'a.toml idle[0]: drawn pixels changed'),
    ],
    ids=['hitbox', 'surface', 'drawn pixels'],
)
def test_each_frame_difference_is_one_line(changes, expected):
    """A changed hitbox, surface kind or drawn frame is reported, naming the sprite and frame."""
    before = [SpriteRecord(name='a.toml', frames=(frame(),))]
    after = [SpriteRecord(name='a.toml', frames=(frame(**changes),))]

    assert sprite_baseline.differences(before=before, after=after) == [expected]


def test_sprite_level_differences_are_reported():
    """A sprite in one recording only, a changed refusal and a changed frame list are reported."""
    before = [
        SpriteRecord(name='gone.toml', frames=(frame(),)),
        SpriteRecord(name='refused.toml', load_error='ValueError: old'),
        SpriteRecord(name='shorter.toml', frames=(frame(), frame(frame_index=1))),
    ]
    after = [
        SpriteRecord(name='new.toml', frames=(frame(),)),
        SpriteRecord(name='refused.toml', load_error='ValueError: new'),
        SpriteRecord(name='shorter.toml', frames=(frame(),)),
    ]

    assert sprite_baseline.differences(before=before, after=after) == [
        'gone.toml: only in the baseline',
        'new.toml: only in the new recording',
        "refused.toml: load error 'ValueError: old' -> 'ValueError: new'",
        'shorter.toml: frames 2 -> 1, or their order',
    ]


def test_surface_kinds_are_counted_over_every_frame():
    """Every kind is in the counts, zero or not."""
    records = [
        SpriteRecord(name='a.toml', frames=(frame(), frame(frame_index=1))),
        SpriteRecord(name='b.toml', frames=(frame(surface=FrameSurfaceKind.PER_PIXEL_ALPHA),)),
    ]

    assert sprite_baseline.surface_kind_counts(records=records) == {
        FrameSurfaceKind.KEYED: 2,
        FrameSurfaceKind.PER_PIXEL_ALPHA: 1,
        FrameSurfaceKind.OPAQUE: 0,
    }
