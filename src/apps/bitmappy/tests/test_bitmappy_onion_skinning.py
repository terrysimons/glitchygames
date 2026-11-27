#!/usr/bin/env python3
"""Tests for onion skinning functionality."""

import math
from pathlib import Path
from types import SimpleNamespace

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    running_editor_manager,
)

from bitmappy.onion_skinning import (
    DEFAULT_ONION_WINDOW_FRAMES,
    OnionSkinningManager,
    default_onion_window,
    get_onion_skinning_manager,
)
from glitchygames import events
from glitchygames.engine_context import EngineContext
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.sprites.sprite_text import sprite_text_from_frames


class TestOnionSkinningManager:
    """Test cases for OnionSkinningManager."""

    def test_initialization(self):
        """Test that OnionSkinningManager initializes correctly."""
        manager = OnionSkinningManager()

        assert manager.onion_skinning_enabled == {}
        assert manager.global_onion_skinning_enabled is True
        assert math.isclose(manager.onion_transparency, 0.5)

    def test_toggle_frame_onion_skinning(self):
        """Test toggling onion skinning for a specific frame."""
        manager = OnionSkinningManager()

        # Initially disabled
        assert not manager.is_frame_onion_skinned('animation1', 0)

        # Toggle on
        result = manager.toggle_frame_onion_skinning('animation1', 0)
        assert result is True
        assert manager.is_frame_onion_skinned('animation1', 0)

        # Toggle off
        result = manager.toggle_frame_onion_skinning('animation1', 0)
        assert result is False
        assert not manager.is_frame_onion_skinned('animation1', 0)

    def test_multiple_frames_same_animation(self):
        """Test onion skinning for multiple frames in the same animation."""
        manager = OnionSkinningManager()

        # Enable onion skinning for frames 0 and 2
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation1', 2)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation1', 2)

    def test_multiple_animations(self):
        """Test onion skinning across multiple animations."""
        manager = OnionSkinningManager()

        # Enable onion skinning for different animations
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation2', 1)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert manager.is_frame_onion_skinned('animation2', 1)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert not manager.is_frame_onion_skinned('animation2', 0)

    def test_get_onion_skinned_frames_old_approach(self):
        """Test the old approach for getting onion skinned frames (deprecated)."""
        manager = OnionSkinningManager()

        # Enable onion skinning for frames 0, 2, and 4
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation1', 2)
        manager.toggle_frame_onion_skinning('animation1', 4)

        # Test the old individual frame checking approach
        assert manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation1', 2)
        assert not manager.is_frame_onion_skinned('animation1', 3)
        assert manager.is_frame_onion_skinned('animation1', 4)

    def test_global_onion_skinning_toggle(self):
        """Test global onion skinning toggle."""
        manager = OnionSkinningManager()

        # Enable a frame
        manager.toggle_frame_onion_skinning('animation1', 0)
        assert manager.is_frame_onion_skinned('animation1', 0)

        # Disable global onion skinning
        manager.toggle_global_onion_skinning()
        assert not manager.global_onion_skinning_enabled
        assert not manager.is_frame_onion_skinned('animation1', 0)

        # Re-enable global onion skinning
        manager.toggle_global_onion_skinning()
        assert manager.global_onion_skinning_enabled
        assert manager.is_frame_onion_skinned('animation1', 0)

    def test_global_onion_skinning_is_reported_on_at_startup_and_follows_its_toggle(self):
        """is_global_onion_skinning_enabled reports the startup True, then each toggle's state.

        Covered on purpose: the suite once reached it only from other files' tests, so this file
        alone left it uncovered (coverage that followed the test order).
        """
        manager = OnionSkinningManager()

        assert manager.is_global_onion_skinning_enabled() is True
        manager.toggle_global_onion_skinning()
        assert manager.is_global_onion_skinning_enabled() is False
        manager.toggle_global_onion_skinning()
        assert manager.is_global_onion_skinning_enabled() is True

    def test_set_transparency(self):
        """Test setting onion skinning transparency."""
        manager = OnionSkinningManager()

        # Test valid transparency values
        manager.set_transparency(0.3)
        assert math.isclose(manager.onion_transparency, 0.3)

        manager.set_transparency(0.8)
        assert math.isclose(manager.onion_transparency, 0.8)

        # Test clamping
        manager.set_transparency(1.5)
        assert math.isclose(manager.onion_transparency, 1.0)

        manager.set_transparency(-0.5)
        assert math.isclose(manager.onion_transparency, 0.0, abs_tol=1e-9)

    def test_clear_animation_onion_skinning(self):
        """Test clearing onion skinning for an animation."""
        manager = OnionSkinningManager()

        # Enable onion skinning for multiple frames
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation1', 1)
        manager.toggle_frame_onion_skinning('animation2', 0)

        # Clear animation1
        manager.clear_animation_onion_skinning('animation1')

        assert not manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation2', 0)  # animation2 should be unaffected

    def test_clearing_an_animation_with_no_onion_state_changes_nothing(self):
        """Clearing an animation that was never onion-skinned is a no-op for every animation.

        Its own branch, covered on purpose: the suite once reached it only through state that
        earlier tests left in the shared manager, so its coverage followed the test order
        (CircleCI's coverage-combine-linux at 99.99% under a rolled order, #257).
        """
        manager = OnionSkinningManager()
        manager.toggle_frame_onion_skinning('animation1', 0)
        before = {name: dict(frames) for name, frames in manager.onion_skinning_enabled.items()}

        manager.clear_animation_onion_skinning('never-skinned')

        assert manager.onion_skinning_enabled == before
        assert 'never-skinned' not in manager.onion_skinning_enabled

    def test_get_animation_onion_state(self):
        """Test getting onion skinning state for an animation."""
        manager = OnionSkinningManager()

        # Enable onion skinning for some frames
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation1', 2)

        state = manager.get_animation_onion_state('animation1')
        expected = {0: True, 2: True}
        assert state == expected

    def test_set_animation_onion_state(self):
        """Test setting onion skinning state for an animation."""
        manager = OnionSkinningManager()

        # Set state for animation1
        state = {0: True, 1: False, 2: True}
        manager.set_animation_onion_state('animation1', state)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation1', 2)

    def test_get_onion_skinned_frames_new_approach(self):
        """Test the new get_onion_skinned_frames method that returns all non-current frames."""
        manager = OnionSkinningManager()

        # Test with global onion skinning enabled
        assert manager.global_onion_skinning_enabled is True

        # Should return all frames except current when global is enabled
        onion_frames = manager.get_onion_skinned_frames(
            'animation1',
            1,
            5,
        )  # 5 total frames, current is 1
        expected_frames = {0, 2, 3, 4}  # All frames except 1
        assert onion_frames == expected_frames

        # Test with global onion skinning disabled
        manager.global_onion_skinning_enabled = False
        onion_frames = manager.get_onion_skinned_frames('animation1', 1, 5)
        assert onion_frames == set()  # Should return empty set


class TestOnionSkinningIntegration:
    """Integration tests for onion skinning functionality."""

    def test_global_manager_singleton(self):
        """get_onion_skinning_manager returns the same manager each time within one context."""
        manager1 = get_onion_skinning_manager()
        manager2 = get_onion_skinning_manager()

        assert manager1 is manager2

    def test_manager_state_persistence(self):
        """Test that manager state persists across calls."""
        manager = get_onion_skinning_manager()

        # Enable onion skinning for a frame
        manager.toggle_frame_onion_skinning('test_animation', 0)

        # Get manager again and check state
        manager2 = get_onion_skinning_manager()
        assert manager2.is_frame_onion_skinned('test_animation', 0)

    def test_error_handling(self):
        """Test error handling in onion skinning operations."""
        manager = OnionSkinningManager()

        # Test with invalid animation names
        assert not manager.is_frame_onion_skinned('nonexistent', 0)

        # Test with negative frame indices
        assert not manager.is_frame_onion_skinned('animation1', -1)

        # Test transparency clamping
        manager.set_transparency(2.0)
        assert math.isclose(manager.onion_transparency, 1.0)

        manager.set_transparency(-1.0)
        assert math.isclose(manager.onion_transparency, 0.0, abs_tol=1e-9)


class TestEveryTestGetsAFreshSharedManager:
    """The conftest's autouse ``fresh_onion_skinning_manager`` resets the default context's."""

    def test_the_shared_manager_starts_in_its_startup_state(self):
        """No frame is on, global onion skinning is on and transparency is 0.5, for every test.

        Then it leaves state behind on purpose: any later test on this worker that saw it would
        fail this same check, as the film strip tests once drew the indicator from leftovers.
        """
        manager = get_onion_skinning_manager()

        assert manager.onion_skinning_enabled == {}
        assert manager.global_onion_skinning_enabled is True
        assert math.isclose(manager.onion_transparency, 0.5)
        manager.toggle_frame_onion_skinning('left_behind', 0)
        manager.toggle_global_onion_skinning()


def check_onion_skinning_manager(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own onion skinning, and the default context sees neither's.

    Args:
        first: One context.
        second: Another.

    """
    with first.active():
        get_onion_skinning_manager().toggle_frame_onion_skinning('walk', 0)
    with second.active():
        get_onion_skinning_manager().toggle_frame_onion_skinning('walk', 1)
        get_onion_skinning_manager().toggle_global_onion_skinning()

    with first.active():
        first_manager = get_onion_skinning_manager()
        assert first_manager.is_frame_onion_skinned('walk', 0)
        assert not first_manager.onion_skinning_enabled['walk'].get(1, False)
        assert first_manager.is_global_onion_skinning_enabled()
    with second.active():
        second_manager = get_onion_skinning_manager()
        assert second_manager.onion_skinning_enabled['walk'] == {1: True}
        assert not second_manager.is_global_onion_skinning_enabled()
    assert first_manager is not second_manager
    assert get_onion_skinning_manager().onion_skinning_enabled == {}


WINDOW_FRAME_COUNTS = (1, 2, 3, 4, 8)
EVERY_POSITION = [
    pytest.param(frame_count, current_frame, id=f'{current_frame}-of-{frame_count}')
    for frame_count in WINDOW_FRAME_COUNTS
    for current_frame in range(frame_count)
]


class _Frames:
    """A stand-in edited sprite: each animation's live list of frames (what the editor changes)."""

    def __init__(self, count: int) -> None:
        self.walk: list[object] = [object() for _ in range(count)]

    @property
    def animations(self) -> dict[str, list[object]]:
        return {'walk': self.walk}


def _following_manager(*, count: int, marked: set[int]) -> tuple[OnionSkinningManager, _Frames]:
    """Return a manager following a stand-in sprite's frames, the given frames marked by hand."""
    manager = OnionSkinningManager()
    frames = _Frames(count)
    manager.follow_frames(source=frames)
    for frame in sorted(marked):
        manager.toggle_frame_onion_skinning('walk', frame)
    return manager, frames


def _marked(manager: OnionSkinningManager) -> set[int]:
    return {frame for frame, on in manager.get_animation_onion_state('walk').items() if on}


class TestMarksFollowTheirFrames:
    """Whatever changes the frame list, each mark stays on its frame (by identity)."""

    def test_an_inserted_frame_takes_no_mark_and_shifts_none(self):
        manager, frames = _following_manager(count=4, marked={1, 3})

        frames.walk.insert(0, object())

        assert _marked(manager) == {2, 4}

    def test_a_deleted_frame_takes_its_mark_and_leaves_the_others(self):
        manager, frames = _following_manager(count=4, marked={1, 3})

        del frames.walk[1]

        assert _marked(manager) == {2}

    def test_a_moved_frame_takes_its_mark_with_it(self):
        manager, frames = _following_manager(count=4, marked={0})

        frames.walk.insert(3, frames.walk.pop(0))

        assert _marked(manager) == {3}

    def test_a_frame_replaced_in_place_keeps_the_mark_there(self):
        """A frame put in place of one that is gone (a PNG dropped on a thumbnail): same mark."""
        manager, frames = _following_manager(count=3, marked={1})

        frames.walk[1] = object()

        assert _marked(manager) == {1}

    def test_hand_marks_follow_too_so_o_keeps_them(self):
        """A hand mark moved by an insert is still the user's: O does not apply its window."""
        manager, frames = _following_manager(count=4, marked={3})
        frames.walk.insert(0, object())
        manager.global_onion_skinning_enabled = False

        manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=0, frame_count=len(frames.walk)
        )

        assert _marked(manager) == {4}

    def test_o_replaces_default_marks_with_its_window_over_the_frames_now(self):
        """Defaults only (as a load sets): O recomputes the window from the frame count now."""
        manager, frames = _following_manager(count=1, marked=set())
        manager.set_animation_onion_state('walk', {0: True})
        frames.walk.extend(object() for _ in range(4))
        manager.global_onion_skinning_enabled = False

        manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=4, frame_count=len(frames.walk)
        )

        assert _marked(manager) == {2, 3, 4}

    def test_a_manager_following_no_sprite_keeps_marks_by_index(self):
        """Without follow_frames (no edited sprite) marks stay where they were set."""
        manager = OnionSkinningManager()
        manager.toggle_frame_onion_skinning('walk', 2)

        assert _marked(manager) == {2}


class TestTheDefaultOnionWindow:
    """O with no frame marked marks three frames around the current one (the owner, 2026-11-26).

    First frame: it and the next two; last frame: the two before and it; any other: the one
    before, it and the one after. An animation of fewer than three frames marks all of them.
    """

    @pytest.mark.parametrize(('frame_count', 'current_frame'), EVERY_POSITION)
    def test_the_window_is_three_frames_around_the_current_one(self, frame_count, current_frame):
        """Exactly three frames (or all, when fewer), in a row, holding the current frame."""
        window = default_onion_window(current_frame=current_frame, frame_count=frame_count)

        assert len(window) == min(DEFAULT_ONION_WINDOW_FRAMES, frame_count)
        assert current_frame in window
        assert window == frozenset(range(min(window), max(window) + 1))
        assert min(window) >= 0
        assert max(window) < frame_count
        if frame_count >= DEFAULT_ONION_WINDOW_FRAMES:
            if current_frame == 0:
                assert window == {0, 1, 2}
            elif current_frame == frame_count - 1:
                assert window == {frame_count - 3, frame_count - 2, frame_count - 1}
            else:
                assert window == {current_frame - 1, current_frame, current_frame + 1}

    @pytest.mark.parametrize(('frame_count', 'current_frame'), EVERY_POSITION)
    def test_turning_on_with_no_frame_marked_marks_the_window(self, frame_count, current_frame):
        """O turning onion skinning on over an unmarked animation marks the window, only."""
        manager = OnionSkinningManager()
        manager.toggle_global_onion_skinning()

        assert manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=current_frame, frame_count=frame_count
        )

        marked = {
            frame for frame in range(frame_count) if manager.is_frame_onion_skinned('walk', frame)
        }
        assert marked == default_onion_window(current_frame=current_frame, frame_count=frame_count)

    def test_turning_on_with_a_frame_marked_leaves_the_marks(self):
        """A frame already marked: O only turns onion skinning on."""
        manager = OnionSkinningManager()
        manager.toggle_frame_onion_skinning('walk', 6)
        manager.toggle_global_onion_skinning()

        assert manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=0, frame_count=8
        )

        assert manager.get_animation_onion_state('walk') == {6: True}

    def test_turning_off_leaves_the_marks(self):
        """O turning onion skinning off changes no mark, even with none marked."""
        manager = OnionSkinningManager()

        assert not manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=3, frame_count=8
        )

        assert manager.get_animation_onion_state('walk') == {}

    def test_marks_of_another_animation_do_not_count(self):
        """Only the current animation's marks decide whether O marks the window."""
        manager = OnionSkinningManager()
        manager.toggle_frame_onion_skinning('run', 1)
        manager.toggle_global_onion_skinning()

        manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=0, frame_count=4
        )

        assert manager.get_animation_onion_state('walk') == {0: True, 1: True, 2: True}


class TestResetForASprite:
    """Opening a sprite starts its onion skinning afresh: every frame but the first, global on."""

    def test_every_frame_but_the_first_is_marked_and_onion_skinning_is_on(self):
        """Each animation of the sprite: frames after the first marked; global turned on."""
        manager = OnionSkinningManager()
        manager.toggle_global_onion_skinning()

        manager.reset_for_sprite(frame_counts={'walk': 3, 'idle': 1})

        assert manager.onion_skinning_enabled == {
            'walk': {0: False, 1: True, 2: True},
            'idle': {0: False},
        }
        assert manager.is_global_onion_skinning_enabled()

    def test_the_previous_sprites_marks_are_gone(self):
        """Marks of animations the new sprite lacks, and of ones it shares, do not carry over."""
        manager = OnionSkinningManager()
        manager.set_animation_onion_state('walk', {0: True, 1: False, 2: False})
        manager.set_animation_onion_state('gone', {0: True})

        manager.reset_for_sprite(frame_counts={'walk': 3})

        assert manager.onion_skinning_enabled == {'walk': {0: False, 1: True, 2: True}}


SPRITES = Path(__file__).parent.parent / 'src' / 'bitmappy' / 'resources' / 'sprites'
# Two sprites with the same one animation, 'burn', of 4 frames
FLAME = SPRITES / 'flame.toml'
BOMB = SPRITES / 'bomb.toml'
WALK_FRAMES = 8
WALK_COLOR = (200, 30, 40, 255)


def walk_sprite_file(directory: Path) -> Path:
    """Write an 8-frame sprite, written by the engine, whose frame i shows one pixel in column i.

    Every frame's pixel shows wherever every other frame is transparent, so any marked frame's
    onion layer draws on the canvas (a shipped sprite may hide its onion layers under the current
    frame's opaque pixels).

    Returns:
        Path: The file.

    """
    frames = []
    for column in range(WALK_FRAMES):
        frame = pygame.Surface((WALK_FRAMES, 1), pygame.SRCALPHA)
        frame.fill((0, 0, 0, 0))
        frame.set_at((column, 0), WALK_COLOR)
        frames.append(frame)
    sprite_file = directory / 'walk.toml'
    sprite_file.write_text(
        sprite_text_from_frames(frames=frames, frame_intervals=[0.1] * WALK_FRAMES, name='walk'),
        encoding='utf-8',
    )
    return sprite_file


class _RunningEditor(RunningEditor):
    """The real editor, opening, dropping and showing sprites and pressing O."""

    def open_file(self, path: Path) -> None:
        """Open a sprite as File > Load does (the opened file's handler), then run a frame."""
        self.scene.load_opened_file(path)
        self.settle()

    def drop_file(self, path: Path) -> None:
        """Drop a file on the canvas, as from the desktop, then run a frame.

        A drop carries no position: the handler reads the frame's polled mouse position, which
        a running frame takes from the real pointer (on a real driver a posted motion does not
        move it), so the position is installed and the scene's drop handler called directly.
        """
        set_current_input(
            snapshot=InputSnapshot(
                pressed_scancodes=frozenset(),
                modifiers=0,
                mouse_position=self.scene.canvas.rect.center,
                mouse_buttons=(False, False, False),
                mouse_focused=True,
            )
        )
        self.scene.on_drop_file_event(
            events.HashableEvent(pygame.DROPFILE, file=str(path.resolve()))
        )
        self.run_frame()

    def press_o(self) -> None:
        """Press O, then let the editor go idle (what O changed is on the screen by then)."""
        self.press_key(pygame.K_o)
        self.settle()

    def select_frame(self, frame_index: int) -> None:
        """Show a frame on the canvas, as selecting it in the film strip does, then run a frame.

        (The strip shows only some thumbnails at a time, so a click cannot reach every frame.)
        """
        self.scene.canvas.show_frame(self.animation, frame_index)
        self.run_frame()
        assert self.scene.canvas.current_frame == frame_index

    @property
    def animation(self) -> str:
        return self.scene.canvas.current_animation

    @property
    def frame_count(self) -> int:
        return len(self.scene.canvas.animated_sprite.frames[self.animation])

    @property
    def film_strip_events(self):
        """The current animation's film strip event handler (what its tabs and buttons call)."""
        widget = self.scene.film_strip_sprites[self.animation].film_strip_widget
        return widget.event_handler

    def frame_at(self, index: int):
        return self.scene.canvas.animated_sprite.frames[self.animation][index]

    def insert_frame(self, index: int) -> None:
        """Insert a blank frame before a frame, as its film strip tab does, then let it settle."""
        self.film_strip_events.insert_frame_at_tab(
            SimpleNamespace(insertion_type='before', target_frame_index=index)
        )
        self.settle()

    def add_frame_after(self, index: int, pixel: int) -> None:
        """Add a frame after a frame, as its tab does, painted with one pixel so its onion shows."""
        self.film_strip_events.insert_frame_at_tab(
            SimpleNamespace(insertion_type='after', target_frame_index=index)
        )
        added = self.frame_at(index + 1)
        pixels = list(added.pixels)
        pixels[pixel] = WALK_COLOR
        added.set_pixel_data(pixels)
        self.settle()

    def delete_frame(self, index: int) -> None:
        """Delete a frame, as its film strip removal button does, then let it settle."""
        self.film_strip_events.remove_frame(self.animation, index)
        self.settle()

    def move_frame(self, old_index: int, new_index: int) -> None:
        """Move a frame to another place, through the editor's frame reorder command."""
        from bitmappy.history.commands import FrameReorderCommand

        assert FrameReorderCommand(
            editor=self.scene,
            old_index=old_index,
            new_index=new_index,
            animation_name=self.animation,
        ).execute()
        self.settle()

    def shift_click(self, index: int) -> None:
        """Mark or unmark a frame by hand, as a Shift+click on its thumbnail does."""
        self.film_strip_events.toggle_onion_skinning(self.animation, index)
        self.settle()

    def marked_frames(self) -> set[int]:
        state = get_onion_skinning_manager().get_animation_onion_state(self.animation)
        return {frame for frame, marked in state.items() if marked}

    def onion_pixels_shown(self) -> int:
        """Count the screen pixels over the canvas the onion layers change.

        The screen, not the canvas's image: a repaint that never reaches the screen shows nothing.
        The comparison is the canvas drawn without onion layers, through the same redraw.
        """
        shown = self.canvas_screen_bytes()
        onion = get_onion_skinning_manager()
        saved = onion.global_onion_skinning_enabled
        onion.global_onion_skinning_enabled = False
        self.scene.canvas.force_redraw()
        self.settle()
        plain = self.canvas_screen_bytes()
        onion.global_onion_skinning_enabled = saved
        self.scene.canvas.force_redraw()
        self.settle()
        return sum(
            shown[index : index + 3] != plain[index : index + 3]
            for index in range(0, len(shown), 3)
        )


@pytest.fixture
def running_editor():
    """The real editor in the engine's frame harness.

    Yields:
        The running editor.

    """
    with running_editor_manager() as manager:
        yield _RunningEditor(manager)


@pytest.mark.draws_frames
class TestOpeningASpriteInTheEditor:
    """Every way of opening a sprite gives it the same onion skinning, and O shows and hides it."""

    def test_file_load_shows_onion_layers_and_o_hides_and_shows_them(self, running_editor):
        """File > Load marks every frame but the first; O hides the layers, O again shows them."""
        editor = running_editor

        editor.open_file(FLAME)

        assert editor.marked_frames() == {1, 2, 3}
        assert editor.onion_pixels_shown() > 0
        editor.press_o()
        assert editor.onion_pixels_shown() == 0
        editor.press_o()
        assert editor.onion_pixels_shown() > 0

    def test_a_second_sprite_does_not_inherit_the_first_ones_marks(self, running_editor):
        """Opening a sprite with the same animation names starts from its own defaults."""
        editor = running_editor
        editor.open_file(FLAME)
        get_onion_skinning_manager().set_animation_onion_state('burn', {0: True})

        editor.open_file(BOMB)

        assert get_onion_skinning_manager().onion_skinning_enabled == {
            'burn': {0: False, 1: True, 2: True, 3: True}
        }

    def test_a_dropped_sprite_file_gets_the_same_onion_skinning(self, running_editor):
        """A sprite file dropped on the canvas: the same marks as File > Load, layers drawn."""
        editor = running_editor
        editor.open_file(FLAME)
        get_onion_skinning_manager().set_animation_onion_state('burn', {0: True})

        editor.drop_file(BOMB)

        assert get_onion_skinning_manager().onion_skinning_enabled == {
            'burn': {0: False, 1: True, 2: True, 3: True}
        }
        assert editor.onion_pixels_shown() > 0

    def test_a_dropped_png_keeps_no_marks_of_the_last_sprite(self, running_editor, tmp_path):
        """A PNG dropped on the canvas becomes a sprite with its own state only."""
        editor = running_editor
        editor.open_file(FLAME)
        image = tmp_path / 'dot.png'
        dot = pygame.Surface((4, 4), pygame.SRCALPHA)
        dot.fill((0, 0, 0, 0))
        dot.set_at((1, 1), WALK_COLOR)
        pygame.image.save(dot, str(image))

        editor.drop_file(image)

        assert get_onion_skinning_manager().onion_skinning_enabled == {editor.animation: {0: False}}

    def test_a_new_sprite_has_no_marks_of_the_last_one(self, running_editor):
        """A new canvas holds only its own animation's state: nothing marked."""
        editor = running_editor
        editor.open_file(FLAME)

        editor.scene.on_new_file_event('32x32')
        editor.run_frame()

        assert get_onion_skinning_manager().onion_skinning_enabled == {editor.animation: {0: False}}

    def test_o_changes_the_screen_and_o_again_changes_it_back(self, running_editor):
        """What O shows or hides reaches the screen, not only the canvas's image."""
        editor = running_editor
        editor.open_file(FLAME)
        with_layers = editor.canvas_screen_digest()

        editor.press_o()
        without_layers = editor.canvas_screen_digest()
        editor.press_o()

        assert without_layers != with_layers
        assert editor.canvas_screen_digest() != without_layers

    def test_the_onion_fader_changes_the_screen(self, running_editor):
        """The MasterHUB onion fader's new translucency reaches the screen in its frame."""
        editor = running_editor
        editor.open_file(FLAME)
        half = editor.canvas_screen_digest()

        editor.scene.set_onion_skin_transparency(1.0)
        editor.run_frame()

        assert editor.canvas_screen_digest() != half

    @pytest.mark.parametrize('turns', ['off', 'on'])
    def test_o_repaints_the_canvas_once_in_its_frame(self, running_editor, mocker, turns):
        """O asks for one repaint, which the canvas makes before it is drawn, turning off or on."""
        editor = running_editor
        editor.open_file(FLAME)
        if turns == 'on':
            editor.press_o()
        redraws = mocker.spy(type(editor.scene.canvas.canvas_renderer), 'force_redraw')

        editor.press_key(pygame.K_o)

        assert redraws.call_count == 1

    def test_the_onion_fader_repaints_the_canvas_once_in_its_frame(self, running_editor, mocker):
        """Fader moves made before a frame are one repaint in that frame, none before it."""
        editor = running_editor
        editor.open_file(FLAME)
        redraws = mocker.spy(type(editor.scene.canvas.canvas_renderer), 'force_redraw')

        editor.scene.set_onion_skin_transparency(0.8)
        editor.scene.set_onion_skin_transparency(1.0)
        before_the_frame = redraws.call_count
        editor.run_frame()

        assert before_the_frame == 0
        assert redraws.call_count == 1

    def test_o_with_frames_marked_by_hand_leaves_the_marks(self, running_editor):
        """Off then on again: frames the user marked are as they were, the window not applied."""
        editor = running_editor
        editor.open_file(FLAME)
        get_onion_skinning_manager().set_animation_onion_state(editor.animation, {})
        editor.shift_click(3)

        editor.press_o()
        editor.press_o()

        assert editor.marked_frames() == {3}

    @pytest.mark.parametrize('current_frame', range(8))
    def test_o_with_no_frame_marked_marks_three_frames_and_shows_them(
        self, running_editor, current_frame, tmp_path
    ):
        """On an 8-frame sprite with nothing marked, O (off, then on) marks the window and draws."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.select_frame(current_frame)
        get_onion_skinning_manager().set_animation_onion_state(editor.animation, {})

        editor.press_o()
        editor.press_o()

        assert editor.marked_frames() == default_onion_window(
            current_frame=current_frame, frame_count=editor.frame_count
        )
        assert len(editor.marked_frames()) == DEFAULT_ONION_WINDOW_FRAMES
        assert editor.onion_pixels_shown() > 0


@pytest.mark.draws_frames
class TestOnionMarksFollowTheirFrames:
    """Marks stay on their frames, and O recomputes marks it or a load made, never the user's."""

    def test_o_on_the_startup_canvas_then_three_frames_added_marks_three(self, running_editor):
        """The owner's case: O, O on the 1-frame canvas, add 3 frames, O, O: three marked, shown."""
        editor = running_editor
        editor.settle()
        editor.press_o()
        editor.press_o()
        for added in range(3):
            editor.add_frame_after(added, pixel=added + 1)
        assert editor.frame_count == 4

        editor.press_o()
        editor.press_o()

        assert editor.marked_frames() == default_onion_window(
            current_frame=editor.scene.canvas.current_frame, frame_count=editor.frame_count
        )
        assert len(editor.marked_frames()) == DEFAULT_ONION_WINDOW_FRAMES
        assert editor.onion_pixels_shown() > 0

    def test_a_loaded_sprites_marks_are_replaced_by_the_window_on_o(self, running_editor, tmp_path):
        """A load's marks are defaults: O off and on marks the 3-frame window at this frame."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.select_frame(4)

        editor.press_o()
        editor.press_o()

        assert editor.marked_frames() == {3, 4, 5}

    def test_inserting_a_frame_before_marked_frames_keeps_the_marks_on_them(
        self, running_editor, tmp_path
    ):
        """Every frame but the first marked; a frame inserted first: the same frames stay marked."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        marked_before = {id(editor.frame_at(index)) for index in editor.marked_frames()}

        editor.insert_frame(0)

        assert editor.marked_frames() == set(range(2, WALK_FRAMES + 1))
        assert {id(editor.frame_at(index)) for index in editor.marked_frames()} == marked_before

    def test_deleting_a_frame_keeps_the_other_frames_marks(self, running_editor, tmp_path):
        """The unmarked first frame deleted: every frame left was marked, and still is."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))

        editor.delete_frame(0)

        assert editor.marked_frames() == set(range(WALK_FRAMES - 1))

    def test_moving_a_frame_moves_its_mark(self, running_editor, tmp_path):
        """The unmarked first frame moved to index 3: index 3 is unmarked, every other marked."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))

        editor.move_frame(0, 3)

        assert editor.marked_frames() == set(range(WALK_FRAMES)) - {3}

    def test_a_frame_marked_by_hand_is_never_replaced_by_the_window(self, running_editor, tmp_path):
        """A hand mark on frame 6 survives O off and on at frame 0, and frames moving under it."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        get_onion_skinning_manager().set_animation_onion_state(editor.animation, {})
        editor.shift_click(6)

        editor.press_o()
        editor.press_o()
        assert editor.marked_frames() == {6}
        editor.insert_frame(0)

        assert editor.marked_frames() == {7}


# Every Bitmappy slot, with the check that proves its values never leak between contexts: the
# member's own isolation checks, which tests/test_engine_context_source_guards.py finds in this
# file by name (the engine's tests never import a member)
MEMBER_ISOLATION_CHECKS = {
    'bitmappy.onion_skinning.manager': check_onion_skinning_manager,
}


@pytest.mark.parametrize('slot_name', sorted(MEMBER_ISOLATION_CHECKS))
def test_no_bitmappy_slot_value_leaks_between_two_contexts(slot_name):
    """Two contexts beside the default one: each keeps its own value of the slot."""
    MEMBER_ISOLATION_CHECKS[slot_name](
        first=EngineContext(name='first'), second=EngineContext(name='second')
    )


if __name__ == '__main__':
    pytest.main([__file__])
