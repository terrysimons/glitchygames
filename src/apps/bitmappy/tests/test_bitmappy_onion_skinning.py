#!/usr/bin/env python3
"""Tests for onion skinning functionality."""

import math
from pathlib import Path
from types import SimpleNamespace

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    running_editor_with_posted_input,
)

from bitmappy.onion_skinning import (
    DEFAULT_ONION_WINDOW_FRAMES,
    OnionSkinningManager,
    default_onion_window,
    get_onion_skinning_manager,
)
from glitchygames.checks import required
from glitchygames.engine_context import EngineContext
from glitchygames.sprites.sprite_text import sprite_text_from_frames


def switched_on_manager() -> OnionSkinningManager:
    """Return a new manager with onion skinning switched on (it starts off), for marks to show.

    Returns:
        OnionSkinningManager: The manager.

    """
    manager = OnionSkinningManager()
    manager.toggle_global_onion_skinning()
    return manager


class TestOnionSkinningManager:
    """Test cases for OnionSkinningManager."""

    def test_initialization(self):
        """Test that OnionSkinningManager initializes correctly."""
        manager = OnionSkinningManager()

        assert manager.onion_skinning_enabled == {}
        assert manager.global_onion_skinning_enabled is False
        assert math.isclose(manager.onion_transparency, 0.5)

    def test_toggle_frame_onion_skinning(self):
        """Test toggling onion skinning for a specific frame."""
        manager = switched_on_manager()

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
        manager = switched_on_manager()

        # Enable onion skinning for frames 0 and 2
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation1', 2)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation1', 2)

    def test_multiple_animations(self):
        """Test onion skinning across multiple animations."""
        manager = switched_on_manager()

        # Enable onion skinning for different animations
        manager.toggle_frame_onion_skinning('animation1', 0)
        manager.toggle_frame_onion_skinning('animation2', 1)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert manager.is_frame_onion_skinned('animation2', 1)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert not manager.is_frame_onion_skinned('animation2', 0)

    def test_get_onion_skinned_frames_old_approach(self):
        """Test the old approach for getting onion skinned frames (deprecated)."""
        manager = switched_on_manager()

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
        manager = switched_on_manager()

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

    def test_global_onion_skinning_is_reported_off_at_startup_and_follows_its_toggle(self):
        """is_global_onion_skinning_enabled reports the startup False, then each toggle's state.

        Covered on purpose: the suite once reached it only from other files' tests, so this file
        alone left it uncovered (coverage that followed the test order).
        """
        manager = OnionSkinningManager()

        assert manager.is_global_onion_skinning_enabled() is False
        manager.toggle_global_onion_skinning()
        assert manager.is_global_onion_skinning_enabled() is True
        manager.toggle_global_onion_skinning()
        assert manager.is_global_onion_skinning_enabled() is False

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
        manager = switched_on_manager()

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
        manager = switched_on_manager()

        # Set state for animation1
        state = {0: True, 1: False, 2: True}
        manager.set_animation_onion_state('animation1', state)

        assert manager.is_frame_onion_skinned('animation1', 0)
        assert not manager.is_frame_onion_skinned('animation1', 1)
        assert manager.is_frame_onion_skinned('animation1', 2)

    def test_get_onion_skinned_frames_new_approach(self):
        """Test the new get_onion_skinned_frames method that returns all non-current frames."""
        manager = switched_on_manager()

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
        manager.toggle_global_onion_skinning()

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
        """No frame is on, global onion skinning is off and transparency is 0.5, for every test.

        Then it leaves state behind on purpose: any later test on this worker that saw it would
        fail this same check, as the film strip tests once drew the indicator from leftovers.
        """
        manager = get_onion_skinning_manager()

        assert manager.onion_skinning_enabled == {}
        assert manager.global_onion_skinning_enabled is False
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
        get_onion_skinning_manager().toggle_global_onion_skinning()
    with second.active():
        get_onion_skinning_manager().toggle_frame_onion_skinning('walk', 1)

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


class _Animations:
    """A stand-in edited sprite whose animations can come and go (deleted, brought back)."""

    def __init__(self, **animations: list[object]) -> None:
        self.animations: dict[str, list[object]] = dict(animations)


def _following_manager(*, count: int, marked: set[int]) -> tuple[OnionSkinningManager, _Frames]:
    """Return a manager following a stand-in sprite's frames, the given frames marked by hand."""
    manager = switched_on_manager()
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

    def test_a_mark_set_before_its_animation_is_back_stays_on_its_index(self):
        """An animation deleted and brought back (undo): marks set meanwhile keep their index.

        Once the frames are there, the marks follow them like any other.
        """
        manager = switched_on_manager()
        sprite = _Animations(walk=[object(), object()])
        manager.follow_frames(source=sprite)
        manager.toggle_frame_onion_skinning('run', 1)

        sprite.animations['run'] = [object() for _ in range(3)]
        marked_when_back = manager.get_animation_onion_state('run')
        sprite.animations['run'].insert(0, object())

        assert marked_when_back == {1: True}
        assert manager.get_animation_onion_state('run') == {0: False, 1: False, 2: True, 3: False}

    def test_default_marks_for_an_animation_not_in_the_sprite_are_kept(self):
        """Marks set (as a load does) for an animation the sprite lacks are kept, by index."""
        manager, _frames = _following_manager(count=2, marked=set())

        manager.set_animation_onion_state('run', {0: True, 2: True})

        assert manager.get_animation_onion_state('run') == {0: True, 2: True}

    def test_a_manager_following_no_sprite_keeps_marks_by_index(self):
        """Without follow_frames (no edited sprite) marks stay where they were set."""
        manager = switched_on_manager()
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

        assert manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=0, frame_count=8
        )

        assert manager.get_animation_onion_state('walk') == {6: True}

    def test_turning_off_leaves_the_marks(self):
        """O turning onion skinning off changes no mark, even with none marked."""
        manager = switched_on_manager()

        assert not manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=3, frame_count=8
        )

        assert manager.get_animation_onion_state('walk') == {}

    def test_marks_of_another_animation_do_not_count(self):
        """Only the current animation's marks decide whether O marks the window."""
        manager = OnionSkinningManager()
        manager.toggle_frame_onion_skinning('run', 1)

        manager.toggle_global_onion_skinning_at_frame(
            animation='walk', current_frame=0, frame_count=4
        )

        assert manager.get_animation_onion_state('walk') == {0: True, 1: True, 2: True}


class TestResetForASprite:
    """Opening a sprite starts its onion skinning afresh: nothing marked, onion skinning off."""

    def test_no_frame_is_marked_and_onion_skinning_is_off(self):
        """Each animation of the sprite: no frame marked; onion skinning turned off."""
        manager = switched_on_manager()
        manager.toggle_frame_onion_skinning('walk', 1)

        manager.reset_for_sprite(frame_counts={'walk': 3, 'idle': 1})

        assert manager.onion_skinning_enabled == {
            'walk': {0: False, 1: False, 2: False},
            'idle': {0: False},
        }
        assert not manager.is_global_onion_skinning_enabled()

    def test_the_previous_sprites_marks_are_gone(self):
        """Marks of animations the new sprite lacks, and of ones it shares, do not carry over."""
        manager = OnionSkinningManager()
        manager.set_animation_onion_state('walk', {0: True, 1: False, 2: False})
        manager.set_animation_onion_state('gone', {0: True})

        manager.reset_for_sprite(frame_counts={'walk': 3})

        assert manager.onion_skinning_enabled == {'walk': {0: False, 1: False, 2: False}}


SPRITES = Path(__file__).parent.parent / 'src' / 'bitmappy' / 'resources' / 'sprites'
# Two sprites with the same one animation, 'burn', of 4 frames
FLAME = SPRITES / 'flame.8-bit+.sprite.gg.toml'
BOMB = SPRITES / 'bomb.8-bit+.sprite.gg.toml'
WALK_FRAMES = 8
WALK_COLOR = (200, 30, 40, 255)
# The thumbnail corner the onion indicator is drawn in (a 12-pixel circle, 2 pixels in)
INDICATOR_CORNER = 16
# The indicator's square in a thumbnail: 12 pixels, 2 in from the top-right corner, holding a
# circle of radius 6 drawn at INDICATOR_ALPHA in yellow (film_strip_rendering)
INDICATOR_SIZE = 12
INDICATOR_MARGIN = 2
INDICATOR_YELLOW = (255, 255, 0)
INDICATOR_ALPHA = 200
# A blend rounds by at most this much per channel, here and on its way to the screen
BLEND_TOLERANCE = 2
# The indicator's yellow over any thumbnail: strong red and green, little blue (the checkerboard
# is gray and the walk sprite's pixel red, so neither reads as yellow)
INDICATOR_MINIMUM_RED_GREEN = 180
INDICATOR_MAXIMUM_BLUE = 100


def _is_indicator_yellow(pixel: pygame.Color) -> bool:
    """Whether a screen pixel is the onion indicator's yellow.

    Returns:
        bool: True for the indicator's yellow.

    """
    return (
        pixel.r >= INDICATOR_MINIMUM_RED_GREEN
        and pixel.g >= INDICATOR_MINIMUM_RED_GREEN
        and pixel.b <= INDICATOR_MAXIMUM_BLUE
    )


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
        """Drop a file on the canvas, as from the desktop, then settle.

        The hand moves over the canvas and the drop comes, posted as the player's input and
        delivered by the engine's frame (``drop_file_at``).
        """
        self.drop_file_at(path.resolve(), position=self.scene.canvas.rect.center)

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

    def shown_thumbnails(self) -> set[int]:
        """The frames whose thumbnails the current animation's film strip shows now."""
        layouts = self.scene.film_strip_sprites[self.animation].film_strip_widget.frame_layouts
        return {frame for animation, frame in layouts if animation == self.animation}

    def indicated_frames(self) -> set[int]:
        """The frames whose thumbnail shows the yellow onion indicator on the screen.

        Read from the screen at each shown thumbnail's top-right corner, where the indicator is
        drawn (``film_strip_rendering._render_onion_skinning_indicator``): a film strip told
        nothing keeps its old thumbnails on the screen, and only the screen shows that. A sprite
        with yellow of its own in that corner reads as marked (bomb.toml's frame 1 does), so
        the tests that read it use the walk sprite, red on transparent.
        """
        sprite = self.scene.film_strip_sprites[self.animation]
        screen = required(pygame.display.get_surface(), what='the display surface')
        indicated = set()
        for (animation, frame), thumbnail in sprite.film_strip_widget.frame_layouts.items():
            if animation != self.animation:
                continue
            corner = pygame.Rect(
                sprite.rect.x + thumbnail.right - INDICATOR_CORNER,
                sprite.rect.y + thumbnail.y,
                INDICATOR_CORNER,
                INDICATOR_CORNER,
            ).clip(screen.get_rect())
            pixels = (
                screen.get_at((x, y))
                for x in range(corner.left, corner.right)
                for y in range(corner.top, corner.bottom)
            )
            if any(_is_indicator_yellow(pixel) for pixel in pixels):
                indicated.add(frame)
        return indicated

    def indicator_square_on_screen(self, index: int) -> dict[tuple[int, int], pygame.Color]:
        """The screen pixels of a thumbnail's indicator square, 12 pixels 2 in from its corner.

        Returns:
            dict[tuple[int, int], pygame.Color]: Each pixel, by its place in the square.

        """
        sprite = self.scene.film_strip_sprites[self.animation]
        thumbnail = sprite.film_strip_widget.frame_layouts[self.animation, index]
        left = sprite.rect.x + thumbnail.x + thumbnail.width - INDICATOR_SIZE - INDICATOR_MARGIN
        top = sprite.rect.y + thumbnail.y + INDICATOR_MARGIN
        screen = required(pygame.display.get_surface(), what='the display surface')
        return {
            (x, y): screen.get_at((left + x, top + y))
            for x in range(INDICATOR_SIZE)
            for y in range(INDICATOR_SIZE)
        }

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
    with running_editor_with_posted_input(_RunningEditor) as editor:
        yield editor


@pytest.mark.draws_frames
class TestOnionSkinningStartsOff:
    """Onion skinning starts off, so the first O always shows it: one press, never two."""

    def test_it_is_off_at_launch_with_no_indicator(self, running_editor):
        """The editor opens with onion skinning off and no thumbnail marked on the screen."""
        editor = running_editor
        editor.settle()

        assert not get_onion_skinning_manager().is_global_onion_skinning_enabled()
        assert editor.indicated_frames() == set()

    def test_a_loaded_sprite_shows_no_onion_layers_until_o(self, running_editor, tmp_path):
        """File > Load: no layer on the canvas, no indicator on the film strip."""
        editor = running_editor

        editor.open_file(walk_sprite_file(tmp_path))

        assert editor.onion_pixels_shown() == 0
        assert editor.indicated_frames() == set()

    def test_one_o_after_a_load_shows_the_window_and_its_indicators(self, running_editor, tmp_path):
        """The first O marks three frames, draws their layers and shows their indicators."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))

        editor.press_o()

        assert editor.marked_frames() == {0, 1, 2}
        assert editor.onion_pixels_shown() > 0
        assert editor.indicated_frames() == editor.marked_frames() & editor.shown_thumbnails()

    def test_a_second_o_hides_the_layers_and_the_indicators(self, running_editor, tmp_path):
        """O again: no layer and no indicator on the screen; the marks stay for the next O."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.press_o()

        editor.press_o()

        assert editor.onion_pixels_shown() == 0
        assert editor.indicated_frames() == set()
        assert editor.marked_frames() == {0, 1, 2}

    def test_the_indicator_on_the_screen_is_a_circle_with_nothing_around_it(
        self, running_editor, tmp_path
    ):
        """The screen around the circle is the thumbnail as it is without the indicator.

        The square's corners lie wholly outside the circle: they are unchanged. The circle's
        center is the indicator's yellow blended at its alpha over the plain thumbnail.
        """
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.press_o()
        marked = editor.indicator_square_on_screen(1)
        editor.press_o()
        plain = editor.indicator_square_on_screen(1)

        last = INDICATOR_SIZE - 1
        for corner in ((0, 0), (last, 0), (0, last), (last, last), (1, 0), (0, 1)):
            assert marked[corner] == plain[corner]
        half = INDICATOR_SIZE // 2
        center, under = marked[half, half], plain[half, half]
        for shown, color, background in zip(
            (center.r, center.g, center.b),
            INDICATOR_YELLOW,
            (under.r, under.g, under.b),
            strict=True,
        ):
            blended = background + (color - background) * INDICATOR_ALPHA / 255
            assert abs(shown - blended) <= BLEND_TOLERANCE

    def test_one_o_on_the_startup_canvas_shows_painted_frames(self, running_editor):
        """The owner's sequence: add painted frames to the startup canvas, then a single O."""
        editor = running_editor
        editor.settle()
        for added in range(3):
            editor.add_frame_after(added, pixel=added + 1)
        editor.select_frame(0)

        editor.press_o()

        assert editor.marked_frames() == {0, 1, 2}
        assert editor.onion_pixels_shown() > 0
        assert editor.indicated_frames() == {0, 1, 2}


@pytest.mark.draws_frames
class TestOpeningASpriteInTheEditor:
    """Every way of opening a sprite gives it the same onion skinning, and O shows and hides it."""

    def test_after_file_load_o_shows_hides_and_shows_the_layers(self, running_editor):
        """File > Load shows no layer; O shows them, O again hides them, a third O shows them."""
        editor = running_editor

        editor.open_file(FLAME)

        assert editor.marked_frames() == set()
        assert editor.onion_pixels_shown() == 0
        editor.press_o()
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
            'burn': {0: False, 1: False, 2: False, 3: False}
        }
        assert not get_onion_skinning_manager().is_global_onion_skinning_enabled()

    def test_a_dropped_sprite_file_gets_the_same_onion_skinning(self, running_editor, tmp_path):
        """A sprite file dropped on the canvas: as File > Load, nothing marked, onion off."""
        editor = running_editor
        editor.open_file(FLAME)
        editor.press_o()

        editor.drop_file(walk_sprite_file(tmp_path))

        assert get_onion_skinning_manager().onion_skinning_enabled == {
            'walk': dict.fromkeys(range(WALK_FRAMES), False)
        }
        assert editor.onion_pixels_shown() == 0
        assert editor.indicated_frames() == set()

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
        without_layers = editor.canvas_screen_digest()

        editor.press_o()
        with_layers = editor.canvas_screen_digest()
        editor.press_o()

        assert with_layers != without_layers
        assert editor.canvas_screen_digest() != with_layers

    def test_the_onion_fader_changes_the_screen(self, running_editor):
        """The MasterHUB onion fader's new translucency reaches the screen in its frame."""
        editor = running_editor
        editor.open_file(FLAME)
        editor.press_o()
        half = editor.canvas_screen_digest()

        editor.scene.set_onion_skin_transparency(1.0)
        editor.run_frame()

        assert editor.canvas_screen_digest() != half

    @pytest.mark.parametrize('turns', ['off', 'on'])
    def test_o_repaints_the_canvas_once_in_its_frame(self, running_editor, mocker, turns):
        """O asks for one repaint, which the canvas makes before it is drawn, turning off or on."""
        editor = running_editor
        editor.open_file(FLAME)
        if turns == 'off':
            editor.press_o()
        redraws = mocker.spy(type(editor.scene.canvas.canvas_renderer), 'force_redraw')

        editor.press_key(pygame.K_o)

        assert redraws.call_count == 1

    def test_the_onion_fader_repaints_the_canvas_once_in_its_frame(self, running_editor, mocker):
        """Fader moves made before a frame are one repaint in that frame, none before it."""
        editor = running_editor
        editor.open_file(FLAME)
        editor.press_o()
        redraws = mocker.spy(type(editor.scene.canvas.canvas_renderer), 'force_redraw')

        editor.scene.set_onion_skin_transparency(0.8)
        editor.scene.set_onion_skin_transparency(1.0)
        before_the_frame = redraws.call_count
        editor.run_frame()

        assert before_the_frame == 0
        assert redraws.call_count == 1

    def test_o_with_frames_marked_by_hand_leaves_the_marks(self, running_editor):
        """On, off and on again: frames the user marked stay, the window never applied."""
        editor = running_editor
        editor.open_file(FLAME)
        editor.shift_click(3)

        editor.press_o()
        editor.press_o()
        editor.press_o()

        assert editor.marked_frames() == {3}
        assert editor.indicated_frames() == {3} & editor.shown_thumbnails()

    @pytest.mark.parametrize('current_frame', range(8))
    def test_o_with_no_frame_marked_marks_three_frames_and_shows_them(
        self, running_editor, current_frame, tmp_path
    ):
        """On an 8-frame sprite with nothing marked, one O marks the window and draws it."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.select_frame(current_frame)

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
        """O on the 1-frame canvas, add 3 frames, O off and on: three marked, shown."""
        editor = running_editor
        editor.settle()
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
        """O's marks are defaults: O off, a frame switch, O on marks the window at the new frame."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.press_o()
        editor.press_o()
        editor.select_frame(4)

        editor.press_o()

        assert editor.marked_frames() == {3, 4, 5}

    def test_inserting_a_frame_before_marked_frames_keeps_the_marks_on_them(
        self, running_editor, tmp_path
    ):
        """O's window marked; a frame inserted first: the same frames stay marked."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.press_o()
        marked_before = {id(editor.frame_at(index)) for index in editor.marked_frames()}

        editor.insert_frame(0)

        assert editor.marked_frames() == {1, 2, 3}
        assert {id(editor.frame_at(index)) for index in editor.marked_frames()} == marked_before

    def test_deleting_a_frame_keeps_the_other_frames_marks(self, running_editor, tmp_path):
        """O's window at frame 4 (3-5); unmarked frame 0 deleted: the same frames, now 2-4."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.select_frame(4)
        editor.press_o()

        editor.delete_frame(0)

        assert editor.marked_frames() == {2, 3, 4}

    def test_moving_a_frame_moves_its_mark(self, running_editor, tmp_path):
        """O's window 0-2; marked frame 0 moved to index 3: marks 0-2 become 0, 1 and 3."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.press_o()

        editor.move_frame(0, 3)

        assert editor.marked_frames() == {0, 1, 3}

    def test_a_frame_marked_by_hand_is_never_replaced_by_the_window(self, running_editor, tmp_path):
        """A hand mark on frame 6 survives O off and on at frame 0, and frames moving under it."""
        editor = running_editor
        editor.open_file(walk_sprite_file(tmp_path))
        editor.shift_click(6)

        editor.press_o()
        editor.press_o()
        assert editor.marked_frames() == {6}
        editor.insert_frame(0)

        assert editor.marked_frames() == {7}


def test_the_managers_capture_puts_its_marks_and_settings_back():
    """Rule 7 of glitchygames/engine_context.py: a failed engine build puts the slot back.

    The engine's own invariant (tests/engine/test_failed_engine_build.py) never imports a member,
    so the member's slot proves its capture here: every mark, hand mark and setting changed after
    the capture is as it was after the restore, in the same dicts and sets.
    """
    manager = OnionSkinningManager()
    manager.toggle_frame_onion_skinning('walk', 2)
    walk_marks = manager.onion_skinning_enabled['walk']
    restore = manager.capture_state()

    manager.toggle_frame_onion_skinning('walk', 2)
    manager.toggle_frame_onion_skinning('walk', 5)
    manager.toggle_frame_onion_skinning('run', 1)
    manager.toggle_global_onion_skinning()
    manager.set_transparency(0.25)
    restore()

    assert manager.onion_skinning_enabled == {'walk': {2: True}}
    assert manager.onion_skinning_enabled['walk'] is walk_marks
    assert manager.global_onion_skinning_enabled is False
    assert manager.onion_transparency == 0.5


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


class TestOnionSkinningRename:
    """A renamed animation keeps its marks (by hand or default) and the frames they are on."""

    def test_the_marks_move_to_the_new_name(self):
        manager = switched_on_manager()
        manager.toggle_frame_onion_skinning('walk', 1)
        manager.set_animation_onion_state('run', {0: True})
        manager._frames_seen['walk'] = [object()]

        manager.rename_animation(old_name='walk', new_name='stroll')

        assert manager.is_frame_onion_skinned('stroll', 1)
        assert not manager.is_frame_onion_skinned('walk', 1)
        assert 'walk' not in manager.onion_skinning_enabled
        assert 'walk' not in manager._hand_marked
        assert 'walk' not in manager._frames_seen
        assert manager._hand_marked['stroll'] == {1}
        assert len(manager._frames_seen['stroll']) == 1
        assert manager.is_frame_onion_skinned('run', 0)

    def test_an_animation_without_marks_is_left_alone(self):
        manager = switched_on_manager()

        manager.rename_animation(old_name='walk', new_name='stroll')

        assert manager.onion_skinning_enabled == {}
        assert manager._hand_marked == {}
        assert manager._frames_seen == {}
