"""Builders for tests that drive Bitmappy's real editor (``BitmapEditorScene``).

The editor itself is conftest.py's ``bitmap_editor`` fixture (one blank 32x32 frame, on the real
display, with a fresh controller manager). A test that needs a sprite with given animations writes
it with the engine and opens it the way File > Load does, through ``open_sprite``, so the editor
builds its real film strips.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite

if TYPE_CHECKING:
    from pathlib import Path

    from bitmappy.editor import BitmapEditorScene

# The size of a sprite frame written for the editor: small, so a canvas of it is cheap
SPRITE_FRAME_SIZE = (4, 4)
SPRITE_FILE_NAME = 'sprite.toml'


def write_sprite_file(*, directory: Path, frame_counts: dict[str, int]) -> Path:
    """Write a sprite file with the given animations, through the engine's own save.

    Frame ``i`` of every animation has its own color and duration
    (``film_strip_support.make_real_animated_sprite``), so frames can be told apart. A sprite of
    one animation of one frame is saved in the static layout and loads as an animation named for
    the sprite: it is named for that animation, so the name survives.

    Args:
        directory: The folder to write into.
        frame_counts: Animation name to its number of frames, in order.

    Returns:
        The file.

    """
    sprite = make_real_animated_sprite(frame_counts=frame_counts, frame_size=SPRITE_FRAME_SIZE)
    # A sprite of one frame is saved in the static layout, which has no animation names: it
    # loads as one animation named for the sprite, so the sprite takes the animation's name
    sprite.name = next(iter(frame_counts))
    sprite_file = directory / SPRITE_FILE_NAME
    sprite.save(str(sprite_file))
    return sprite_file


def open_sprite(
    *, editor: BitmapEditorScene, directory: Path, frame_counts: dict[str, int]
) -> None:
    """Open a sprite with the given animations in the editor, as File > Load does.

    The editor builds a film strip for each animation and selects frame 0 of the first.

    Args:
        editor: The editor.
        directory: A folder to write the sprite file into (a test's ``tmp_path``).
        frame_counts: Animation name to its number of frames, in order.

    """
    editor.load_opened_file(write_sprite_file(directory=directory, frame_counts=frame_counts))
