#!/usr/bin/env python3
"""Tests for canvas panning (Ctrl+Shift+Arrow) and the canvas's single-frame save."""

from collections import UserList
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.editor_pixel_loop_reference import shift_pixels_per_pixel
from src.apps.bitmappy.tests.running_editor_support import (
    UndoingEditor,
    load_sprite_into_open_canvas,
    running_editor_with_posted_input,
)

from bitmappy import SPRITE_CONFIG_DIR
from bitmappy.editor import AnimatedCanvasSprite, BitmapEditorScene
from bitmappy.history import CanvasPanCommand
from bitmappy.panning import (
    MAX_PAN_DISTANCE,
    PanSession,
    can_pan_to,
    shift_pixels,
    transparent_pixel_for,
)
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


class TestStaticSaveKeepsSpriteMetadata:
    """The canvas single-frame save keeps transitions, name, frame_anchor and hitbox."""

    def setup_method(self):
        """Create a canvas around a real 8x8 red one-frame sprite (each test replaces it)."""
        animated_sprite = AnimatedSprite()
        frame = SpriteFrame(pygame.Surface((8, 8)))
        frame.set_pixel_data([(255, 0, 0, 255)] * 64)
        animated_sprite.add_animation('test_animation', [frame])
        self.canvas = AnimatedCanvasSprite(
            animated_sprite=animated_sprite,
            pixels_across=8,
            pixels_tall=8,
            pixel_width=16,
            pixel_height=16,
        )

    def test_static_save_keeps_transitions(self, tmp_path):
        """The canvas's single-frame save path keeps the sprite's transitions."""
        import tomllib

        from glitchygames.sprites import AnimatedSprite

        sprite_file = tmp_path / 'single.toml'
        sprite_file.write_text(
            '[sprite]\nname = "single"\n\n'
            '[[animation]]\nnamespace = "idle"\nframe_interval = 0.15\n\n'
            '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
            'pixels = """\n##\n##\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
            '[[transition]]\nfrom = "idle"\nto = "idle"\nwhen = "timer > 1.0"\n',
            encoding='utf-8',
        )
        self.canvas.animated_sprite = AnimatedSprite(str(sprite_file))
        saved_file = tmp_path / 'static.toml'

        self.canvas._save_as_static_sprite(str(saved_file), 'toml')

        saved_transitions = tomllib.loads(saved_file.read_text(encoding='utf-8'))['transition']
        assert saved_transitions == [{'from': 'idle', 'to': 'idle', 'when': 'timer > 1.0'}]

    def test_static_save_keeps_the_sprite_name(self, tmp_path):
        """battle_axe saved through the canvas's single-frame path keeps its name and glyphs."""
        import tomllib

        from glitchygames.sprites import AnimatedSprite

        source_file = SPRITE_CONFIG_DIR / 'battle_axe.8-bit+.sprite.gg.toml'
        self.canvas.animated_sprite = AnimatedSprite(str(source_file))
        saved_file = tmp_path / 'battle_axe.toml'

        self.canvas._save_as_static_sprite(str(saved_file), 'toml')

        original_data = tomllib.loads(source_file.read_text(encoding='utf-8'))
        saved_data = tomllib.loads(saved_file.read_text(encoding='utf-8'))
        assert saved_data['sprite']['name'] == 'bttlaxe.get'
        assert saved_data['sprite']['pixels'] == original_data['sprite']['pixels']

    def test_static_save_keeps_frame_anchor_and_sprite_hitbox(self, tmp_path):
        """A sprite-level hitbox (not stored on the frame) and frame_anchor survive."""
        from glitchygames.sprites import AnimatedSprite, FrameAnchor

        sprite_file = tmp_path / 'anchored.toml'
        sprite_file.write_text(
            '[sprite]\nname = "anchored"\nframe_anchor = "bottom"\n\n'
            '[sprite.hitbox]\noffset_x = 0\noffset_y = 1\nwidth = 2\nheight = 1\n\n'
            '[[animation]]\nnamespace = "idle"\n\n'
            '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
            'pixels = """\n..\n##\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
            '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n',
            encoding='utf-8',
        )
        self.canvas.animated_sprite = AnimatedSprite(str(sprite_file))
        saved_file = tmp_path / 'static.toml'

        self.canvas._save_as_static_sprite(str(saved_file), 'toml')
        reloaded_sprite = AnimatedSprite(str(saved_file))

        assert reloaded_sprite.name == 'anchored'
        assert reloaded_sprite.frame_anchor is FrameAnchor.BOTTOM
        assert reloaded_sprite.default_hitbox == pygame.Rect(0, 1, 2, 1)


# ──────────────────────────────────────────────────────────────────────────────
# Panning in the real editor, driven by real key and mouse events
# ──────────────────────────────────────────────────────────────────────────────

MAGENTA_RGB = (255, 0, 255)
MAGENTA_RGBA = (255, 0, 255, 255)
RED_RGB = (255, 0, 0)
RED_RGBA = (255, 0, 0, 255)
GREEN_RGBA = (0, 255, 0, 255)
BLUE_RGB = (0, 0, 255)
BLUE_RGBA = (0, 0, 255, 255)
PAINT_RED = (200, 10, 10, 255)
PAINT_BLUE = (10, 10, 200, 255)
CONTROL_AND_SHIFT = pygame.KMOD_CTRL | pygame.KMOD_SHIFT


def press_key(editor: UndoingEditor, *, key: int, modifiers: int) -> None:
    """Press a key, the modifiers held, as the player's input, in one frame of the editor.

    Args:
        editor: The running editor.
        key: The key pressed.
        modifiers: The modifier keys held (pygame.KMOD_* bits).

    """
    editor.key_down_with(key, modifiers=modifiers)


def release_key(editor: UndoingEditor, *, key: int, modifiers: int) -> None:
    """Release a key, the modifiers still held, as the player's input, in one frame.

    Args:
        editor: The running editor.
        key: The key released.
        modifiers: The modifier keys still held (pygame.KMOD_* bits).

    """
    editor.key_up_with(key, modifiers=modifiers)


def pan_once(editor: UndoingEditor, *, key: int) -> None:
    """Pan with Ctrl+Shift+<key>: press the arrow and release it, Ctrl and Shift held.

    Args:
        editor: The running editor.
        key: The arrow key.

    """
    press_key(editor, key=key, modifiers=CONTROL_AND_SHIFT)
    release_key(editor, key=key, modifiers=CONTROL_AND_SHIFT)


def paint_pixel(
    editor: UndoingEditor,
    *,
    x: int,
    y: int,
    color: tuple[int, int, int, int],
) -> None:
    """Paint one canvas pixel with a mouse click (press and release), posted as the player's.

    Args:
        editor: The running editor.
        x: The pixel's column.
        y: The pixel's row.
        color: The colour to paint.

    """
    canvas = editor.scene.canvas
    canvas.active_color = color
    position = (
        canvas.rect.x + x * canvas.pixel_width + 1,
        canvas.rect.y + y * canvas.pixel_height + 1,
    )
    editor.mouse_down(position)
    editor.mouse_up(position)


def frame_pixels(editor: BitmapEditorScene) -> list[tuple[int, ...]]:
    """Return the pixel data of the frame the canvas shows.

    Args:
        editor: The editor.

    Returns:
        The frame's pixels, row by row.

    """
    canvas = editor.canvas
    frame = canvas.animated_sprite.animations[canvas.current_animation][canvas.current_frame]
    return frame.get_pixel_data()


def pixel_at(editor: BitmapEditorScene, *, x: int, y: int) -> tuple[int, ...]:
    """Return the frame pixel at a canvas position.

    Args:
        editor: The editor.
        x: The pixel's column.
        y: The pixel's row.

    Returns:
        The pixel's colour.

    """
    return frame_pixels(editor)[y * editor.canvas.pixels_across + x]


def drawn_color_at(editor: BitmapEditorScene, *, x: int, y: int) -> tuple[int, int, int, int]:
    """Return the colour the canvas draws for a pixel (the centre of its square).

    Args:
        editor: The editor.
        x: The pixel's column.
        y: The pixel's row.

    Returns:
        The drawn colour.

    """
    canvas = editor.canvas
    center = (
        x * canvas.pixel_width + canvas.pixel_width // 2,
        y * canvas.pixel_height + canvas.pixel_height // 2,
    )
    drawn = canvas.image.get_at(center)
    return (drawn.r, drawn.g, drawn.b, drawn.a)


def write_sprite_file(path: Path, *, opaque_glyph_color: str) -> Path:
    """Write a 2x2 one-animation ('idle') sprite with one dark pixel at the top left.

    Args:
        path: Where to write it.
        opaque_glyph_color: The TOML body of the dark pixel's colour table.

    Returns:
        The path.

    """
    path.write_text(
        '[sprite]\nname = "two_by_two"\n\n'
        '[[animation]]\nnamespace = "idle"\n\n'
        '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
        'pixels = """\n#.\n..\n"""\n\n'
        f'[colors."#"]\n{opaque_glyph_color}\n\n'
        '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n',
        encoding='utf-8',
    )
    return path


@pytest.fixture
def editor() -> Generator[UndoingEditor]:
    """Run the real editor, its keys and clicks posted as the player's input.

    It starts with one animation of one blank 32x32 frame.

    Yields:
        The running editor.

    """
    with running_editor_with_posted_input(UndoingEditor) as running_editor:
        running_editor.settle()
        yield running_editor


@pytest.mark.draws_frames
class TestPanningInTheRealEditor:
    """Ctrl+Shift+Arrow panning in the running editor, its keys and clicks posted as input."""

    def test_panning_shows_the_moved_pixels_while_the_arrow_is_held(self, editor):
        """The canvas draws the moved picture while Ctrl+Shift+Arrow is still held.

        The renderer drew the frame unless the canvas's _panning_active flag was set, and
        nothing set it, so the canvas kept drawing the unmoved picture until release.
        """
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)

        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        editor.scene.canvas.force_redraw()

        assert drawn_color_at(editor.scene, x=1, y=0) == PAINT_RED
        # The pixel the paint moved off is transparent: the checkerboard shows
        assert drawn_color_at(editor.scene, x=0, y=0)[:3] in {
            CHECKERBOARD_LIGHT,
            CHECKERBOARD_DARK,
        }

    def test_releasing_control_before_the_arrow_still_keeps_the_pan(self, editor):
        """Letting go of Ctrl first, then the arrow, moves the frame as a normal release does.

        The release handler committed only when the arrow came up with Ctrl and Shift
        still held, so the frame kept the old picture while the canvas showed the new one.
        """
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)

        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_LCTRL, modifiers=pygame.KMOD_SHIFT)
        release_key(editor, key=pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT)

        assert pixel_at(editor.scene, x=1, y=0) == PAINT_RED
        assert editor.scene.canvas.pixels == frame_pixels(editor.scene)

    def test_releasing_shift_before_the_arrow_still_keeps_the_pan(self, editor):
        """Letting go of Shift first, then the arrow, moves the frame too."""
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)

        press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_LSHIFT, modifiers=pygame.KMOD_CTRL)
        release_key(editor, key=pygame.K_DOWN, modifiers=pygame.KMOD_CTRL)

        assert pixel_at(editor.scene, x=0, y=1) == PAINT_RED
        assert editor.scene.canvas.pixels == frame_pixels(editor.scene)

    def test_paint_made_after_a_pan_survives_the_next_pan(self, editor):
        """A pixel painted between two pans moves with the second pan.

        Each pan shifted the pixels captured before the frame's first pan, so anything
        painted after it vanished on the next pan.
        """
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)
        pan_once(editor, key=pygame.K_RIGHT)
        paint_pixel(editor, x=5, y=5, color=PAINT_BLUE)

        pan_once(editor, key=pygame.K_RIGHT)

        assert pixel_at(editor.scene, x=2, y=0) == PAINT_RED
        assert pixel_at(editor.scene, x=6, y=5) == PAINT_BLUE

    def test_loading_another_sprite_does_not_pan_the_old_sprites_pixels(
        self,
        editor,
        tmp_path,
    ):
        """Panning a newly loaded sprite moves its own pixels, not the previous sprite's.

        The panning state was keyed by animation name and frame index and was never
        cleared on load, so a sprite with the same names panned the old sprite's pixels.
        """
        first_sprite = write_sprite_file(
            tmp_path / 'first.toml',
            opaque_glyph_color='red = 0\ngreen = 0\nblue = 0',
        )
        second_sprite = write_sprite_file(
            tmp_path / 'second.toml',
            opaque_glyph_color='red = 0\ngreen = 200\nblue = 0',
        )
        load_sprite_into_open_canvas(editor.scene.canvas, str(first_sprite))
        pan_once(editor, key=pygame.K_RIGHT)

        load_sprite_into_open_canvas(editor.scene.canvas, str(second_sprite))
        press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)

        assert editor.scene.canvas.pixels == [
            TRANSPARENCY_KEY_COLOR,
            TRANSPARENCY_KEY_COLOR,
            (0, 200, 0, 255),
            TRANSPARENCY_KEY_COLOR,
        ]

    def test_loading_a_sprite_ends_an_unfinished_pan(self, editor, tmp_path):
        """A pan gesture never finished before a load does not continue on the loaded sprite.

        Finishing it there would record an undo step that restores the old sprite's pixels.
        """
        sprite_path = write_sprite_file(
            tmp_path / 'loaded.toml',
            opaque_glyph_color='red = 0\ngreen = 0\nblue = 0',
        )
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        assert editor.scene.canvas.pan_session is not None, 'precondition: a pan is in progress'

        load_sprite_into_open_canvas(editor.scene.canvas, str(sprite_path))

        assert editor.scene.canvas.pan_session is None

    def test_a_pan_is_undone_and_redone_as_one_step(self, editor):
        """Ctrl+Z after a pan restores the picture from before it; Ctrl+Shift+Z pans again."""
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)
        pixels_before_the_pan = frame_pixels(editor.scene)
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        pixels_after_the_pan = frame_pixels(editor.scene)
        release_key(editor, key=pygame.K_LSHIFT, modifiers=pygame.KMOD_CTRL)
        release_key(editor, key=pygame.K_LCTRL, modifiers=0)

        press_key(editor, key=pygame.K_z, modifiers=pygame.KMOD_CTRL)

        assert frame_pixels(editor.scene) == pixels_before_the_pan
        assert editor.scene.canvas.pixels == pixels_before_the_pan

        press_key(editor, key=pygame.K_z, modifiers=CONTROL_AND_SHIFT)

        assert frame_pixels(editor.scene) == pixels_after_the_pan
        assert pixel_at(editor.scene, x=2, y=0) == PAINT_RED
        assert editor.scene.canvas.pixels == pixels_after_the_pan

    def test_panning_rgba_pixels_fills_with_the_key(self, editor, tmp_path):
        """Pixels uncovered by a pan of RGBA pixel data are the key, magenta at alpha 0.

        The pan once filled with RGB (255, 0, 255) whatever the pixel data held, mixing RGB
        tuples into RGBA data.
        """
        sprite_path = write_sprite_file(
            tmp_path / 'translucent.toml',
            opaque_glyph_color='red = 0\ngreen = 0\nblue = 0\nalpha = 128',
        )
        load_sprite_into_open_canvas(editor.scene.canvas, str(sprite_path))

        pan_once(editor, key=pygame.K_RIGHT)

        assert frame_pixels(editor.scene) == [
            TRANSPARENCY_KEY_COLOR,
            (0, 0, 0, 128),
            TRANSPARENCY_KEY_COLOR,
            TRANSPARENCY_KEY_COLOR,
        ]

    def test_panning_a_new_canvas_fills_with_the_key(self, editor, mocker):
        """A new canvas is all key, and a pan of it uncovers only the key."""
        end_panning = mocker.spy(editor.scene.canvas, 'end_panning')

        pan_once(editor, key=pygame.K_RIGHT)

        # Precondition: the gesture panned one step right, and its release ended it
        assert end_panning.spy_return is not None
        assert end_panning.spy_return.offset_x == 1

        assert all(pixel == TRANSPARENCY_KEY_COLOR for pixel in frame_pixels(editor.scene))

    def test_a_pan_in_progress_does_not_carry_over_to_a_new_canvas(self, editor):
        """A new canvas starts with no pan gesture, even if one was never finished."""
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        assert editor.scene.canvas.pan_session is not None, 'precondition: a pan is in progress'

        editor.scene.on_new_file_event(dimensions='16x16')
        editor.discard_changes_if_asked()

        assert editor.scene.canvas.pan_session is None


@pytest.mark.draws_frames
class TestPanningGesturesInTheRealEditor:
    """How a Ctrl+Shift+Arrow gesture starts, steps, ends and is undone, in the real editor."""

    def test_each_arrow_pans_its_own_way(self, editor):
        """Ctrl+Shift+Left, Right, Up and Down move the pixels left, right, up and down."""
        paint_pixel(editor, x=5, y=5, color=PAINT_RED)

        pan_once(editor, key=pygame.K_LEFT)
        assert pixel_at(editor.scene, x=4, y=5) == PAINT_RED
        pan_once(editor, key=pygame.K_UP)
        assert pixel_at(editor.scene, x=4, y=4) == PAINT_RED
        pan_once(editor, key=pygame.K_RIGHT)
        assert pixel_at(editor.scene, x=5, y=4) == PAINT_RED
        pan_once(editor, key=pygame.K_DOWN)
        assert pixel_at(editor.scene, x=5, y=5) == PAINT_RED

    def test_arrows_without_both_control_and_shift_do_not_pan(self, editor):
        """An arrow with only Ctrl, only Shift or neither leaves the pixels where they are."""
        paint_pixel(editor, x=5, y=5, color=PAINT_RED)

        for modifiers in (0, pygame.KMOD_CTRL, pygame.KMOD_SHIFT):
            press_key(editor, key=pygame.K_LEFT, modifiers=modifiers)
            release_key(editor, key=pygame.K_LEFT, modifiers=modifiers)

        assert pixel_at(editor.scene, x=5, y=5) == PAINT_RED
        assert editor.scene.canvas.pan_session is None

    def test_holding_the_arrow_pans_step_by_step_as_one_undo_step(self, editor):
        """Key repeats while the arrow is held each pan one more pixel; one undo undoes all."""
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)
        pixels_before_the_pan = frame_pixels(editor.scene)

        for _ in range(3):
            press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        assert pixel_at(editor.scene, x=3, y=0) == PAINT_RED

        editor.scene.handle_undo()

        assert frame_pixels(editor.scene) == pixels_before_the_pan

    def test_stepping_back_inside_one_pan_loses_nothing(self, editor):
        """Pixels pushed past the edge come back when the same pan moves them back."""
        paint_pixel(editor, x=31, y=0, color=PAINT_RED)

        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        assert PAINT_RED not in frame_pixels(editor.scene)
        press_key(editor, key=pygame.K_LEFT, modifiers=CONTROL_AND_SHIFT)

        assert pixel_at(editor.scene, x=31, y=0) == PAINT_RED

    def test_a_pan_that_ends_where_it_began_records_no_undo_step(self, editor):
        """Panning right then left in one gesture changes nothing, so nothing is undoable."""
        paint_pixel(editor, x=3, y=3, color=PAINT_RED)
        # A frame's own stacks are kept by the frame itself
        frame = editor.scene.canvas.animated_sprite.animation_data['strip_1'][0]
        undo_steps_before = list(editor.scene.undo_redo_manager.frame_undo_stacks[frame])

        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        press_key(editor, key=pygame.K_LEFT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_LEFT, modifiers=CONTROL_AND_SHIFT)

        assert editor.scene.undo_redo_manager.frame_undo_stacks[frame] == undo_steps_before

    def test_a_pan_stops_ten_pixels_from_where_it_began(self, editor):
        """Steps past ten pixels from the gesture's start are ignored."""
        paint_pixel(editor, x=0, y=0, color=PAINT_RED)

        for _ in range(MAX_PAN_DISTANCE + 2):
            press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)

        assert pixel_at(editor.scene, x=0, y=MAX_PAN_DISTANCE) == PAINT_RED
        assert editor.scene.canvas.pan_session is not None
        assert editor.scene.canvas.pan_session.offset_y == MAX_PAN_DISTANCE

    def test_paint_made_during_a_pan_is_kept_and_undo_restores_the_start(self, editor):
        """A pixel painted while Ctrl+Shift+Arrow is held moves with the next step.

        Undoing the pan restores the frame from before the whole gesture.
        """
        pixels_before_the_pan = frame_pixels(editor.scene)
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        paint_pixel(editor, x=4, y=4, color=PAINT_BLUE)

        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)

        assert pixel_at(editor.scene, x=5, y=4) == PAINT_BLUE
        editor.scene.handle_undo()
        assert frame_pixels(editor.scene) == pixels_before_the_pan

    def test_switching_frames_during_a_pan_records_the_first_frames_pan(
        self,
        editor,
        tmp_path,
    ):
        """A pan on frame 0, then a pan on frame 1 before any key came up, are two undo steps.

        Undo takes them latest first (one timeline): frame 1's pan, then frame 0's, each
        restoring its own frame's pixels.
        """
        sprite_path = tmp_path / 'two_frames.toml'
        sprite_path.write_text(
            '[sprite]\nname = "two_frames"\n\n'
            '[[animation]]\nnamespace = "idle"\n\n'
            '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
            'pixels = """\n#.\n..\n"""\n\n'
            '[[animation.frame]]\nnamespace = "idle"\nframe_index = 1\n'
            'pixels = """\n.#\n..\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
            '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n',
            encoding='utf-8',
        )
        load_sprite_into_open_canvas(editor.scene.canvas, str(sprite_path))
        first_frame_before = frame_pixels(editor.scene)
        press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)
        first_frame_panned = frame_pixels(editor.scene)

        editor.scene.canvas.show_frame('idle', 1)
        second_frame_before = frame_pixels(editor.scene)
        press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)

        assert editor.scene.undo_redo_manager.can_undo_frame('idle', 0) is True
        editor.scene.handle_undo()
        assert frame_pixels(editor.scene) == second_frame_before
        editor.scene.canvas.show_frame('idle', 0)
        assert frame_pixels(editor.scene) == first_frame_panned
        # Showing frame 0 was a selection step, the latest: the next undo takes it back (to
        # frame 1), and the one after it undoes frame 0's pan
        editor.scene.handle_undo()
        assert editor.scene.canvas.current_frame == 1
        editor.scene.handle_undo()
        first_frame = editor.scene.canvas.animated_sprite.animations['idle'][0]
        assert first_frame.get_pixel_data() == first_frame_before

    def test_redo_pressed_mid_pan_finishes_the_pan_first(self, editor):
        """Redo with an arrow still held records the pan and finds nothing to redo (BUGS.md #152).

        It used to apply the redo inside the gesture, with the redo stack kept until the keys
        came up. A pan is a new edit, so it clears the redo stack like any other.
        """
        # Something to move: panning a frame of one color changes nothing and records nothing
        paint_pixel(editor, x=5, y=5, color=PAINT_RED)
        before_any_pan = frame_pixels(editor.scene)
        shown_frame = (editor.scene.canvas.current_animation, editor.scene.canvas.current_frame)
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        release_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)
        editor.scene.handle_undo()
        assert frame_pixels(editor.scene) == before_any_pan
        assert editor.scene.undo_redo_manager.can_redo_frame(*shown_frame) is True

        press_key(editor, key=pygame.K_DOWN, modifiers=CONTROL_AND_SHIFT)
        panned_down = frame_pixels(editor.scene)
        editor.scene.handle_redo()

        assert editor.scene.canvas.pan_session is None
        assert frame_pixels(editor.scene) == panned_down
        assert editor.scene.undo_redo_manager.can_redo_frame(*shown_frame) is False
        editor.scene.handle_undo()
        assert frame_pixels(editor.scene) == before_any_pan

    def test_releasing_another_key_does_not_end_the_pan(self, editor):
        """A key outside Ctrl+Shift+Arrow coming up leaves the gesture going."""
        press_key(editor, key=pygame.K_RIGHT, modifiers=CONTROL_AND_SHIFT)

        release_key(editor, key=pygame.K_a, modifiers=CONTROL_AND_SHIFT)

        assert editor.scene.canvas.pan_session is not None

    def test_releasing_a_pan_key_with_no_pan_records_nothing(self, editor, mocker):
        """Letting go of Ctrl when nothing was panned adds no undo step."""
        undo_frames_before = dict(editor.scene.undo_redo_manager.frame_undo_stacks)
        key_up = mocker.spy(editor.scene, 'on_key_up_event')

        release_key(editor, key=pygame.K_RCTRL, modifiers=0)

        # Precondition: the release reached the editor
        assert [call.args[0].key for call in key_up.call_args_list] == [pygame.K_RCTRL]
        assert editor.scene.undo_redo_manager.frame_undo_stacks == undo_frames_before


# ──────────────────────────────────────────────────────────────────────────────
# The canvas's own pan methods, on a real canvas around a real sprite
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def real_canvas() -> AnimatedCanvasSprite:
    """Build a real 3x2 canvas around a real two-frame sprite ('idle'), with no editor.

    Frame 0 is red, frame 1 is green; both are RGBA.

    Returns:
        The canvas.

    """
    # The autouse conftest fixture already opened the real 800x600 display
    frames = []
    for color in (RED_RGBA, GREEN_RGBA):
        frame = SpriteFrame(pygame.Surface((3, 2), pygame.SRCALPHA))
        frame.set_pixel_data([color] * 6)
        frames.append(frame)
    animated_sprite = AnimatedSprite()
    animated_sprite.add_animation('idle', frames)
    animated_sprite.set_animation('idle')
    return AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        pixels_across=3,
        pixels_tall=2,
        pixel_width=8,
        pixel_height=8,
    )


class TestCanvasPanMethods:
    """AnimatedCanvasSprite.pan_canvas, end_panning and replace_frame_pixels."""

    def test_pan_writes_the_moved_pixels_into_the_frame_and_the_canvas(self, real_canvas):
        """One step right moves the frame's pixels and the canvas's copy together."""
        real_canvas.pan_canvas(1, 0)

        expected_pixels = [TRANSPARENCY_KEY_COLOR, RED_RGBA, RED_RGBA] * 2
        assert real_canvas.animated_sprite.animations['idle'][0].get_pixel_data() == (
            expected_pixels
        )
        assert real_canvas.pixels == expected_pixels
        assert real_canvas.pan_session is not None

    def test_panning_another_frame_starts_a_new_gesture_there(self, real_canvas):
        """A step on another frame starts from that frame's pixels."""
        real_canvas.pan_canvas(0, 1)
        real_canvas.show_frame('idle', 1)

        real_canvas.pan_canvas(0, -1)

        assert real_canvas.pan_session is not None
        assert real_canvas.pan_session.frame_index == 1
        assert real_canvas.pixels == [GREEN_RGBA] * 3 + [TRANSPARENCY_KEY_COLOR] * 3

    def test_end_panning_returns_the_gesture_once(self, real_canvas):
        """Ending hands back the finished gesture, then there is none."""
        real_canvas.pan_canvas(1, 0)

        finished_session = real_canvas.end_panning()

        assert finished_session is not None
        assert finished_session.offset_x == 1
        assert finished_session.changed_the_frame is True
        assert real_canvas.end_panning() is None
        assert real_canvas.pan_session is None

    def test_pan_with_no_frame_shown_does_nothing(self, real_canvas):
        """With the canvas on an animation the sprite lacks, there is nothing to pan."""
        real_canvas.current_animation = 'missing'

        real_canvas.pan_canvas(1, 0)

        assert real_canvas.pan_session is None

    def test_replacing_pixels_of_a_frame_not_shown_leaves_the_canvas(self, real_canvas):
        """Another frame's pixels change; the canvas keeps showing its own frame."""
        canvas_pixels_before = list(real_canvas.pixels)

        real_canvas.replace_frame_pixels(animation='idle', frame_index=1, pixels=[BLUE_RGBA] * 6)

        assert real_canvas.animated_sprite.animations['idle'][1].get_pixel_data() == (
            [BLUE_RGBA] * 6
        )
        assert real_canvas.pixels == canvas_pixels_before


class TestCanvasPanCommand:
    """CanvasPanCommand when its canvas or frame is gone, or its frame has moved."""

    def test_undo_acts_on_the_panned_frame_after_a_frame_goes_in_before_it(
        self, real_canvas, mocker
    ):
        """A frame inserted before the panned one: undo restores the panned frame, now at 2."""
        editor = mocker.Mock(canvas=real_canvas, applying_undo_redo=False)
        frames = real_canvas.animated_sprite.animation_data['idle']
        panned, first = frames[1], frames[0]
        pan_command = CanvasPanCommand(
            editor,
            animation='idle',
            frame=1,
            old_pixels=[GREEN_RGBA] * 6,
            new_pixels=[MAGENTA_RGBA] * 6,
        )
        assert pan_command.execute() is True
        inserted = SpriteFrame(pygame.Surface((3, 2), pygame.SRCALPHA))
        inserted.set_pixel_data([BLUE_RGBA] * 6)
        frames.insert(0, inserted)

        assert pan_command.undo() is True

        assert panned.get_pixel_data() == [GREEN_RGBA] * 6
        assert first.get_pixel_data() == [RED_RGBA] * 6
        assert inserted.get_pixel_data() == [BLUE_RGBA] * 6

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.commands', 'The panned frame is no longer in the sprite'
    )
    def test_redo_on_a_deleted_frame_fails(self, real_canvas, mocker):
        """A pan of a frame that was deleted since cannot be redone."""
        editor = mocker.Mock(canvas=real_canvas, applying_undo_redo=False)
        pan_command = CanvasPanCommand(
            editor,
            animation='idle',
            frame=1,
            old_pixels=[RED_RGBA] * 6,
            new_pixels=[MAGENTA_RGBA] * 6,
        )
        real_canvas.animated_sprite.animation_data['idle'].pop(1)

        assert pan_command.execute() is False


# ──────────────────────────────────────────────────────────────────────────────
# src/apps/bitmappy/src/bitmappy/panning.py
# ──────────────────────────────────────────────────────────────────────────────


# A 3x2 picture, row by row; each pixel is its own number so moves are easy to read
SIX_PIXEL_PICTURE = ((1,), (2,), (3,), (4,), (5,), (6,))


class TestShiftPixels:
    """shift_pixels moves row-by-row pixel data and fills what it uncovers."""

    def test_shift_right_drops_the_last_column(self):
        """Moving right fills the first column and drops the last."""
        assert shift_pixels(
            pixels=SIX_PIXEL_PICTURE, width=3, height=2, offset_x=1, offset_y=0
        ) == [
            TRANSPARENCY_KEY_COLOR,
            (1,),
            (2,),
            TRANSPARENCY_KEY_COLOR,
            (4,),
            (5,),
        ]

    def test_shift_up_and_left(self):
        """Moving up and left keeps only the bottom-right pixels, at the top left."""
        assert (
            shift_pixels(
                pixels=SIX_PIXEL_PICTURE,
                width=3,
                height=2,
                offset_x=-2,
                offset_y=-1,
            )
            == [(6,)] + [TRANSPARENCY_KEY_COLOR] * 5
        )

    def test_shift_past_the_picture_leaves_only_transparency(self):
        """Moving further than the picture is wide leaves nothing of it."""
        assert (
            shift_pixels(
                pixels=SIX_PIXEL_PICTURE,
                width=3,
                height=2,
                offset_x=3,
                offset_y=0,
            )
            == [TRANSPARENCY_KEY_COLOR] * 6
        )


class ReadCountingPixels(UserList):
    """Pixel data that counts how often it is indexed or sliced."""

    reads = 0

    def __getitem__(self, key):
        """Count the read, then answer it.

        Returns:
            The pixel or the slice of pixels.

        """
        self.reads += 1
        return super().__getitem__(key)


class TestShiftPixelsWorksARowAtATime:
    """A pan step copies each row as one slice; it read every pixel of the frame by itself.

    The step runs on every Ctrl+Shift+Arrow press, over a frame of up to a few thousand pixels.
    """

    PICTURE = tuple((x, y, 7, 255) for y in range(5) for x in range(7))

    @pytest.mark.parametrize('offset_x', range(-9, 10))
    @pytest.mark.parametrize('offset_y', range(-7, 8))
    def test_every_offset_moves_the_pixels_the_per_pixel_way(self, offset_x, offset_y):
        """Every offset, past the edges too: the same pixels, in the same places."""
        assert shift_pixels(
            pixels=self.PICTURE, width=7, height=5, offset_x=offset_x, offset_y=offset_y
        ) == shift_pixels_per_pixel(
            pixels=self.PICTURE, width=7, height=5, offset_x=offset_x, offset_y=offset_y
        )

    def test_a_step_reads_a_row_at_a_time(self):
        """A 7 x 5 frame is five reads (one slice a row), not 35 (one a pixel)."""
        pixels = ReadCountingPixels(self.PICTURE)

        shift_pixels(pixels=pixels, width=7, height=5, offset_x=2, offset_y=1)

        assert pixels.reads <= 5

    def test_pixel_data_shorter_than_the_frame_is_refused_as_before(self):
        """Reading past the end of short pixel data raised IndexError; it still does."""
        short_pixels = self.PICTURE[:20]

        with pytest.raises(IndexError):
            shift_pixels_per_pixel(pixels=short_pixels, width=7, height=5, offset_x=0, offset_y=0)
        with pytest.raises(IndexError):
            shift_pixels(pixels=short_pixels, width=7, height=5, offset_x=0, offset_y=0)

    def test_short_pixel_data_a_move_never_reaches_is_not_refused(self):
        """Pixels the move drops are never read, so short data that is not reached works."""
        short_pixels = self.PICTURE[:21]

        assert shift_pixels(
            pixels=short_pixels, width=7, height=5, offset_x=0, offset_y=2
        ) == shift_pixels_per_pixel(pixels=short_pixels, width=7, height=5, offset_x=0, offset_y=2)

    def test_a_frame_with_no_width_has_empty_rows(self):
        """Nothing to move: nothing written, however tall."""
        assert shift_pixels(pixels=[], width=0, height=3, offset_x=1, offset_y=1) == []


class TestTransparentPixelFor:
    """transparent_pixel_for is the transparency key for every kind of pixel data."""

    @pytest.mark.parametrize(
        'pixels',
        [[RED_RGB, MAGENTA_RGB], [RED_RGB, RED_RGBA], []],
        ids=['rgb', 'mixed', 'empty'],
    )
    def test_every_pixel_data_gets_the_key(self, pixels):
        """RGB, mixed or empty pixel data: the fill is the key, magenta at alpha 0."""
        assert transparent_pixel_for(pixels) == TRANSPARENCY_KEY_COLOR


class TestPanLimits:
    """can_pan_to allows up to MAX_PAN_DISTANCE on each axis, either way."""

    @pytest.mark.parametrize(
        ('offset_x', 'offset_y', 'allowed'),
        [
            (0, 0, True),
            (MAX_PAN_DISTANCE, -MAX_PAN_DISTANCE, True),
            (MAX_PAN_DISTANCE + 1, 0, False),
            (0, -MAX_PAN_DISTANCE - 1, False),
        ],
    )
    def test_limits(self, offset_x, offset_y, allowed):
        """Offsets within the limit are allowed; one more pixel on either axis is not."""
        assert can_pan_to(offset_x=offset_x, offset_y=offset_y) is allowed


class TestPanSession:
    """PanSession records one gesture."""

    def test_a_new_session_has_not_changed_the_frame(self):
        """A gesture that has not moved anything has nothing to undo."""
        session = PanSession.starting_from(animation='idle', frame_index=2, pixels=[RED_RGB])

        assert session.changed_the_frame is False
        assert session.is_for(animation='idle', frame_index=2) is True
        assert session.is_for(animation='idle', frame_index=1) is False
        assert session.is_for(animation='walk', frame_index=2) is False

    def test_rebasing_keeps_the_pixels_from_before_the_gesture(self):
        """After an edit the gesture moves the edited pixels; undo still has the first ones."""
        session = PanSession.starting_from(animation='idle', frame_index=0, pixels=[RED_RGB])
        moved_session = session.moved_to(offset_x=1, offset_y=0, panned_pixels=[MAGENTA_RGB])

        rebased_session = moved_session.rebased_on(pixels=[BLUE_RGB])

        assert rebased_session.pixels_before == (RED_RGB,)
        assert rebased_session.source_pixels == (BLUE_RGB,)
        assert (rebased_session.offset_x, rebased_session.offset_y) == (0, 0)
        assert rebased_session.panned_pixels == (BLUE_RGB,)
        assert rebased_session.changed_the_frame is True
