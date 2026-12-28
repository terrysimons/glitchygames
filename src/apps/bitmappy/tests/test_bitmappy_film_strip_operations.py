"""Tests for src/apps/bitmappy/src/bitmappy/controllers/film_strip_operations.py.

Drives the FilmStripOperations delegate through the real editor, with a sprite of three
animations loaded through its canvas: its handler, controller selections, collision manager,
controller manager and film strips are the editor's own. What the delegate asks of them is read
from spies on the real methods, reset after the load.
"""

import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import (
    animations_shown_in_slots,
    strip_slot_points,
    write_sprite_of_colored_animations,
)
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    editor_sees_stand_in_pads,
    load_sprite_into_open_canvas,
    running_editor_manager,
)

from bitmappy import onion_skinning
from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.modes import ControllerMode
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.editor import BitmapEditorScene
from bitmappy.film_strip import FilmStripWidget

if TYPE_CHECKING:
    from pathlib import Path

    from bitmappy.controllers.event_handler import ControllerEventHandler
    from bitmappy.onion_skinning import OnionSkinningManager

HANDLER_LOGGER_NAME = 'game.tools.bitmappy.controllers.event_handler'
GRAY = (128, 128, 128)
RED = (255, 0, 0)
# The sprite the editor opens: three animations of 2x2 frames
ANIMATION_FRAME_COUNTS = {'walk': 4, 'run': 2, 'jump': 6}


def _sprite_text(frame_counts: dict[str, int]) -> str:
    """Return a sprite file with the given animations, each frame 2x2 black.

    Returns:
        The file's text.

    """
    parts = ['[glitchygames]\nkind = "sprite"\nversion = 2\n\n[sprite]\nname = "strips"\n\n']
    for animation, frame_count in frame_counts.items():
        parts.append(
            f'[[animation]]\nnamespace = "{animation}"\nframe_interval = 0.5\nloop = true\n\n'
        )
        parts.extend(
            f'[[animation.frame]]\nnamespace = "{animation}"\nframe_index = {index}\n'
            'pixels = """\n##\n##\n"""\n\n'
            for index in range(frame_count)
        )
    parts.extend((
        '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n',
        '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n',
    ))
    return ''.join(parts)


def _open(editor: BitmapEditorScene, directory: Path, frame_counts: dict[str, int]) -> None:
    """Open a sprite with the given animations in the editor, as File > Load does."""
    sprite_file = directory / f'sprite_{len(frame_counts)}.toml'
    sprite_file.write_text(_sprite_text(frame_counts), encoding='utf-8')
    load_sprite_into_open_canvas(editor.canvas, str(sprite_file))


@pytest.fixture(autouse=True)
def fresh_controller_manager(mocker):
    """Give each test its own MultiControllerManager singleton, restoring the shared one after."""
    mocker.patch.object(MultiControllerManager, '_instance', None)


@pytest.fixture
def spies(mocker) -> SimpleNamespace:
    """Watch what the delegate asks of the editor (the real methods still run).

    Returns:
        The spies.

    """
    return SimpleNamespace(
        frame_selected=mocker.spy(BitmapEditorScene, 'on_film_strip_frame_selected'),
        visibility_updates=mocker.spy(BitmapEditorScene, 'update_film_strip_visibility'),
        scroll_arrow_updates=mocker.spy(BitmapEditorScene, 'update_scroll_arrows'),
        selection_state_updates=mocker.spy(BitmapEditorScene, 'update_film_strip_selection_state'),
        redraws=mocker.spy(AnimatedCanvasSprite, 'request_redraw'),
        shown_frames=mocker.spy(AnimatedCanvasSprite, 'show_frame'),
        dirty_marks=mocker.spy(FilmStripWidget, 'mark_dirty'),
        scrolls=mocker.spy(FilmStripWidget, 'update_scroll_for_frame'),
        scans=mocker.spy(MultiControllerManager, 'scan_for_controllers'),
    )


# The stand-in pads plugged in: add_controller_info's controllers 0 and 1 (instance id = 10 + id)
PLUGGED_IN_INSTANCE_IDS = (10, 11)


@pytest.fixture
def editor(tmp_path, spies, mocker) -> BitmapEditorScene:
    """Build a real editor with walk (4 frames), run (2) and jump (6) open.

    It sees stand-in pads for controllers 0 and 1 plugged in, so a scan keeps them.

    Returns:
        BitmapEditorScene: The editor.

    """
    editor_sees_stand_in_pads(mocker, instance_ids=PLUGGED_IN_INSTANCE_IDS)
    editor = BitmapEditorScene(options={'size': '2x2'})
    _open(editor, tmp_path, ANIMATION_FRAME_COUNTS)
    for spy in vars(spies).values():
        spy.reset_mock()
    return editor


@pytest.fixture
def handler(editor: BitmapEditorScene) -> ControllerEventHandler:
    """Return the editor's controller event handler.

    Returns:
        ControllerEventHandler: The handler.

    """
    return editor.controller_handler


def _calls(spy: Any) -> list[tuple[Any, ...]]:
    """Return each call's arguments after ``self``, oldest first.

    Returns:
        The arguments of each call.

    """
    return [call.args[1:] for call in spy.call_args_list]


def _calls_on(spy: Any, instance: object) -> list[tuple[Any, ...]]:
    """Return the arguments (after ``self``) of the calls made on ``instance``.

    Returns:
        The arguments of each call on it, oldest first.

    """
    return [call.args[1:] for call in spy.call_args_list if call.args[0] is instance]


def add_selection(
    editor: BitmapEditorScene,
    controller_id: int,
    animation: str = '',
    frame: int = 0,
    *,
    active: bool = True,
) -> ControllerSelection:
    """Add a controller selection to the editor.

    Returns:
        ControllerSelection: The selection added.

    """
    selection = ControllerSelection(controller_id=controller_id, instance_id=controller_id + 10)
    if animation or frame:
        selection.set_selection(animation, frame)
    if active:
        selection.activate()
    editor.controller_selections[controller_id] = selection
    return selection


def add_controller_info(
    editor: BitmapEditorScene,
    controller_id: int,
    status: ControllerStatus = ControllerStatus.CONNECTED,
    color: tuple[int, int, int] = RED,
) -> ControllerInfo:
    """Add controller info for the controller to the editor's manager.

    Returns:
        ControllerInfo: The info added.

    """
    info = ControllerInfo(
        controller_id=controller_id,
        instance_id=controller_id + 10,
        status=status,
        color=color,
    )
    editor.multi_controller_manager.controllers[info.instance_id] = info
    return info


class TestSelectCurrentFrame:
    """Test the deprecated _select_current_frame."""

    def test_selects_matching_strip(self, spies, handler, editor):
        """The strip named by the editor's selection is selected with its frame."""
        editor.selected_animation = 'run'
        editor.selected_frame = 1

        handler.film_strip._select_current_frame()

        assert _calls(spies.frame_selected) == [(editor.film_strips['run'], 'run', 1)]

    def test_unknown_animation_selects_nothing(self, spies, handler, editor):
        """A selected animation with no strip selects nothing."""
        editor.selected_animation = 'swim'
        editor.selected_frame = 0

        handler.film_strip._select_current_frame()

        assert _calls(spies.frame_selected) == []


class TestDeprecatedSingleControllerMethods:
    """Test that the disabled single-controller methods only log."""

    @pytest.mark.parametrize(
        'disabled_call',
        [
            ('controller_cancel', (), 'Controller cancel action'),
            ('_controller_select_current_frame', (), '_controller_select_current_frame called'),
            ('_controller_previous_frame', (), '_controller_previous_frame called'),
            ('_controller_next_frame', (), '_controller_next_frame called'),
            ('_controller_previous_animation', (), '_controller_previous_animation called'),
            ('_controller_next_animation', (), '_controller_next_animation called'),
            ('_validate_controller_selection', (), '_validate_controller_selection called'),
            ('_initialize_controller_selection', (), '_initialize_controller_selection called'),
            ('_controller_select_frame', ('walk', 2), '_controller_select_frame called'),
        ],
    )
    def test_logs_and_changes_nothing(self, spies, handler, editor, caplog, disabled_call):
        """Each disabled method logs its message and leaves the selections alone."""
        method_name, arguments, expected_message = disabled_call
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=1)
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER_NAME)

        getattr(handler.film_strip, method_name)(*arguments)

        assert expected_message in caplog.text
        assert selection.get_selection() == ('walk', 1)
        assert _calls(spies.frame_selected) == []


class TestMultiControllerActivate:
    """Test multi_controller_activate."""

    @pytest.fixture
    def singleton_manager(self, editor) -> MultiControllerManager:
        """Return the editor's controller manager, the process's one (fresh for each test).

        Returns:
            MultiControllerManager: The singleton.

        """
        assert editor.multi_controller_manager is MultiControllerManager.get_instance()
        return editor.multi_controller_manager

    def test_unknown_controller_is_ignored(self, handler, editor, singleton_manager):
        """Activating a controller without a selection changes nothing."""
        handler.film_strip.multi_controller_activate(controller_id=3)

        assert editor.controller_selections == {}
        assert editor.visual_collision_manager.indicators == {}

    def test_activates_assigns_color_and_starts_on_first_animation(
        self, spies, handler, editor, singleton_manager
    ):
        """A fresh controller is activated, colored, placed and every strip is redrawn."""
        selection = add_selection(editor=editor, controller_id=1, active=False)
        add_controller_info(editor=editor, controller_id=1, color=GRAY)
        film_strip_sprite = editor.film_strip_sprites['walk']
        film_strip_sprite.dirty = 0

        handler.film_strip.multi_controller_activate(controller_id=1)

        assert selection.is_active()
        assert selection.get_selection() == ('walk', 0)
        assert singleton_manager.controllers[11].color == RED
        indicator = editor.visual_collision_manager.indicators[1]
        assert indicator.position == (150, 100)
        assert indicator.color == RED
        assert all(
            len(_calls_on(spies.dirty_marks, strip)) == 1 for strip in editor.film_strips.values()
        )
        assert film_strip_sprite.dirty == 1

    def test_keeps_existing_animation(self, handler, editor, singleton_manager):
        """A controller that already has an animation keeps its selection."""
        selection = add_selection(
            editor=editor, controller_id=0, animation='jump', frame=3, active=False
        )
        add_controller_info(editor=editor, controller_id=0, color=GRAY)

        handler.film_strip.multi_controller_activate(controller_id=0)

        assert selection.is_active()
        assert selection.get_selection() == ('jump', 3)


class TestMultiControllerFrameNavigation:
    """Test multi_controller_previous_frame and multi_controller_next_frame."""

    @pytest.mark.parametrize(
        'method_name', ['multi_controller_previous_frame', 'multi_controller_next_frame']
    )
    def test_unknown_controller_is_ignored(self, handler, editor, method_name):
        """Navigating a controller without a selection changes nothing."""
        getattr(handler.film_strip, method_name)(controller_id=2)

        assert editor.controller_selections == {}

    @pytest.mark.parametrize(
        'method_name', ['multi_controller_previous_frame', 'multi_controller_next_frame']
    )
    @pytest.mark.parametrize('animation', ['', 'swim'])
    def test_invalid_animation_is_ignored(self, handler, editor, method_name, animation):
        """A controller on no animation, or one without a strip, keeps its frame."""
        selection = add_selection(editor=editor, controller_id=0, animation=animation, frame=1)

        getattr(handler.film_strip, method_name)(controller_id=0)

        assert selection.get_selection() == (animation, 1)

    def test_previous_frame_wraps_and_scrolls(self, spies, handler, editor):
        """Previous from frame 0 wraps to the last frame and scrolls the strip there."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=0)
        add_controller_info(editor=editor, controller_id=0)

        handler.film_strip.multi_controller_previous_frame(controller_id=0)

        assert selection.get_selection() == ('walk', 3)
        assert _calls_on(spies.scrolls, editor.film_strips['walk']) == [(3,)]
        assert editor.visual_collision_manager.indicators[0].position == (100, 100)

    def test_next_frame_wraps_and_scrolls(self, spies, handler, editor):
        """Next from the last frame wraps to frame 0 and scrolls the strip there."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=3)

        handler.film_strip.multi_controller_next_frame(controller_id=0)

        assert selection.get_selection() == ('walk', 0)
        assert _calls_on(spies.scrolls, editor.film_strips['walk']) == [(0,)]


class TestMultiControllerAnimationNavigation:
    """Test multi_controller_previous_animation and multi_controller_next_animation."""

    @pytest.mark.parametrize(
        'method_name', ['multi_controller_previous_animation', 'multi_controller_next_animation']
    )
    def test_unknown_controller_is_ignored(self, spies, handler, editor, method_name):
        """Navigating a controller without a selection changes nothing."""
        getattr(handler.film_strip, method_name)(controller_id=2)

        assert editor.controller_selections == {}
        assert spies.visibility_updates.call_count == 0

    def test_previous_animation_wraps_to_last(self, spies, handler, editor):
        """Previous from the first animation wraps to the last and keeps the frame."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=2)

        handler.film_strip.multi_controller_previous_animation(controller_id=0)

        assert selection.get_selection() == ('jump', 2)
        # jump is index 2, past the two visible strips, so the view scrolls down by one
        assert editor.film_strip_scroll_offset == 1
        assert spies.visibility_updates.call_count == 1
        assert spies.scroll_arrow_updates.call_count == 1

    def test_next_animation_clamps_frame(self, handler, editor):
        """Next from walk frame 3 moves to run, clamping to its last frame."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=3)

        handler.film_strip.multi_controller_next_animation(controller_id=0)

        assert selection.get_selection() == ('run', 1)

    def test_next_animation_wraps_to_first(self, handler, editor):
        """Next from the last animation wraps to the first and scrolls up to it."""
        editor.film_strip_scroll_offset = 1
        selection = add_selection(editor=editor, controller_id=0, animation='jump', frame=5)

        handler.film_strip.multi_controller_next_animation(controller_id=0)

        assert selection.get_selection() == ('walk', 3)
        assert editor.film_strip_scroll_offset == 0

    def test_previous_animation_from_unknown_animation_starts_at_first(self, handler, editor):
        """An unknown current animation counts as the first, so previous goes to the last."""
        selection = add_selection(editor=editor, controller_id=0, animation='swim', frame=0)

        handler.film_strip.multi_controller_previous_animation(controller_id=0)

        assert selection.get_selection() == ('jump', 0)

    def test_next_animation_from_unknown_animation_goes_to_second(self, handler, editor):
        """An unknown current animation counts as the first, so next goes to the second."""
        selection = add_selection(editor=editor, controller_id=0, animation='swim', frame=0)

        handler.film_strip.multi_controller_next_animation(controller_id=0)

        assert selection.get_selection() == ('run', 0)

    def test_returning_to_animation_restores_its_frame(self, handler, editor):
        """Going back to an animation restores the frame it was left on."""
        selection = add_selection(editor=editor, controller_id=0, animation='jump', frame=4)
        handler.film_strip.multi_controller_next_animation(controller_id=0)
        selection.set_frame(1)

        handler.film_strip.multi_controller_previous_animation(controller_id=0)

        assert selection.get_selection() == ('jump', 4)

    def test_next_animation_after_a_rename_goes_to_the_strip_shown_below(self, handler, editor):
        """After the middle animation is renamed, next from the first goes to it, on screen.

        bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md:
        the renamed strip went to the end of the editor's strips, so the controller skipped it.
        """
        editor.film_strip_coordinator.on_animation_rename('run', 'sprint')
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=0)

        handler.film_strip.multi_controller_next_animation(controller_id=0)

        assert selection.get_selection() == ('sprint', 0)
        assert editor.film_strip_sprites['sprint'].visible

    def test_next_animation_after_an_insert_goes_to_the_inserted_strip(self, handler, editor):
        """An animation inserted after the first is where next from the first goes.

        bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md:
        the inserted strip went to the end of the editor's strips, so the controller skipped it.
        """
        editor.film_strip_coordinator.add_new_animation(insert_after_index=0)
        inserted = list(editor.canvas.animated_sprite.animation_data)[1]
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=0)

        handler.film_strip.multi_controller_next_animation(controller_id=0)

        assert selection.get_selection() == (inserted, 0)
        assert editor.film_strip_sprites[inserted].visible


class TestUpdateControllerVisualIndicator:
    """Test _update_controller_visual_indicator."""

    def test_unknown_controller_adds_nothing(self, handler, editor):
        """A controller without a selection gets no indicator."""
        handler.film_strip._update_controller_visual_indicator(controller_id=0)

        assert editor.visual_collision_manager.indicators == {}

    @pytest.mark.parametrize('animation', ['', 'swim'])
    def test_invalid_animation_adds_nothing(self, handler, editor, animation):
        """A controller on no animation, or one without a strip, gets no indicator."""
        add_selection(editor=editor, controller_id=0, animation=animation)
        add_controller_info(editor=editor, controller_id=0)

        handler.film_strip._update_controller_visual_indicator(controller_id=0)

        assert editor.visual_collision_manager.indicators == {}

    def test_missing_controller_info_adds_nothing(self, handler, editor):
        """A controller the manager does not know gets no indicator."""
        add_selection(editor=editor, controller_id=0, animation='walk')
        add_controller_info(editor=editor, controller_id=1)

        handler.film_strip._update_controller_visual_indicator(controller_id=0)

        assert editor.visual_collision_manager.indicators == {}

    def test_adds_then_updates_indicator(self, handler, editor):
        """The first call adds the indicator; a later call moves the same one back."""
        add_selection(editor=editor, controller_id=2, animation='walk')
        add_controller_info(editor=editor, controller_id=2)

        handler.film_strip._update_controller_visual_indicator(controller_id=2)
        indicator = editor.visual_collision_manager.indicators[2]
        indicator.position = (0, 0)
        handler.film_strip._update_controller_visual_indicator(controller_id=2)

        assert editor.visual_collision_manager.indicators[2] is indicator
        assert indicator.position == (200, 100)
        assert indicator.instance_id == 12


class TestOnionSkinningToggle:
    """Test multi_controller_toggle_onion_skinning."""

    @pytest.fixture
    def onion_manager(self) -> OnionSkinningManager:
        """Return the test's own onion skinning manager, switched on as the O key leaves it.

        Fresh (the conftest resets it), and onion skinning starts off: switched on here so a
        frame's mark reads as onion-skinned.

        Returns:
            OnionSkinningManager: The manager.

        """
        manager = onion_skinning.get_onion_skinning_manager()
        manager.toggle_global_onion_skinning()
        return manager

    def test_unknown_controller_toggles_nothing(self, spies, handler, editor, onion_manager):
        """A controller without a selection toggles nothing."""
        handler.film_strip.multi_controller_toggle_onion_skinning(controller_id=0)

        assert not any(
            enabled
            for frames in onion_manager.onion_skinning_enabled.values()
            for enabled in frames.values()
        )
        assert spies.redraws.call_count == 0

    def test_no_animation_toggles_nothing(self, handler, editor, onion_manager):
        """A controller on no animation toggles nothing."""
        add_selection(editor=editor, controller_id=0)

        handler.film_strip.multi_controller_toggle_onion_skinning(controller_id=0)

        assert not any(
            enabled
            for frames in onion_manager.onion_skinning_enabled.values()
            for enabled in frames.values()
        )

    def test_toggles_frame_on_and_off(self, spies, handler, editor, onion_manager):
        """Toggling twice turns the frame's onion skinning on, then off, redrawing each time."""
        add_selection(editor=editor, controller_id=0, animation='run', frame=1)

        handler.film_strip.multi_controller_toggle_onion_skinning(controller_id=0)
        enabled_after_first = onion_manager.is_frame_onion_skinned('run', 1)
        handler.film_strip.multi_controller_toggle_onion_skinning(controller_id=0)

        assert enabled_after_first is True
        assert onion_manager.is_frame_onion_skinned('run', 1) is False
        assert spies.redraws.call_count == 2


class TestSelectedFrameVisibilityToggle:
    """Test multi_controller_toggle_selected_frame_visibility."""

    def test_toggles_visibility_and_redraws(self, spies, handler, editor):
        """Each toggle flips the selected frame's visibility and redraws the canvas."""
        handler.film_strip.multi_controller_toggle_selected_frame_visibility(controller_id=0)
        hidden_after_first = editor.selected_frame_visible
        handler.film_strip.multi_controller_toggle_selected_frame_visibility(controller_id=0)

        assert hidden_after_first is False
        assert editor.selected_frame_visible is True
        assert spies.redraws.call_count == 2


class TestMultiControllerSelectCurrentFrame:
    """Test multi_controller_select_current_frame."""

    def test_selects_frame_on_canvas_and_globally(self, spies, handler, editor):
        """An active controller's frame is shown and becomes the global selection."""
        add_selection(editor=editor, controller_id=0, animation='walk', frame=2)

        handler.film_strip.multi_controller_select_current_frame(controller_id=0)

        assert _calls(spies.shown_frames) == [('walk', 2)]
        assert editor.selected_animation == 'walk'
        assert editor.selected_frame == 2
        assert spies.selection_state_updates.call_count == 1

    def test_unknown_controller_selects_nothing(self, spies, handler, editor):
        """A controller without a selection selects nothing."""
        handler.film_strip.multi_controller_select_current_frame(controller_id=0)

        assert _calls(spies.shown_frames) == []

    def test_inactive_controller_selects_nothing(self, spies, handler, editor):
        """An inactive controller selects nothing."""
        add_selection(editor=editor, controller_id=0, animation='walk', frame=1, active=False)
        selected_before = editor.selected_animation

        handler.film_strip.multi_controller_select_current_frame(controller_id=0)

        assert _calls(spies.shown_frames) == []
        assert editor.selected_animation == selected_before

    def test_animation_without_strip_selects_nothing(self, spies, handler, editor):
        """An animation with no strip selects nothing."""
        add_selection(editor=editor, controller_id=0, animation='swim', frame=0)

        handler.film_strip.multi_controller_select_current_frame(controller_id=0)

        assert _calls(spies.shown_frames) == []

    def test_out_of_bounds_frame_selects_nothing(self, spies, handler, editor):
        """A frame past the animation's end selects nothing."""
        add_selection(editor=editor, controller_id=0, animation='run', frame=5)
        selected_before = editor.selected_frame

        handler.film_strip.multi_controller_select_current_frame(controller_id=0)

        assert _calls(spies.shown_frames) == []
        assert editor.selected_frame == selected_before


class TestMultiControllerCancel:
    """Test _multi_controller_cancel."""

    def test_deactivates_controller(self, handler, editor):
        """Cancelling deactivates the controller's selection."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk')

        handler.film_strip._multi_controller_cancel(controller_id=0)

        assert selection.is_active() is False

    def test_unknown_controller_is_ignored(self, handler, editor):
        """Cancelling a controller without a selection changes nothing."""
        selection = add_selection(editor=editor, controller_id=0, animation='walk')

        handler.film_strip._multi_controller_cancel(controller_id=1)

        assert selection.is_active() is True


class TestScrollToControllerAnimation:
    """Test _scroll_to_controller_animation.

    The screen tests run the real editor in the frame harness over a sprite whose animations
    each have their own color (idle, walk, run, jump; two strip slots), and read which animation
    each slot shows off the display after idle frames.
    """

    SCREEN_ANIMATIONS = ('idle', 'walk', 'run', 'jump')

    def _open_on_screen(self, manager, tmp_path) -> tuple[RunningEditor, list[tuple[int, int]]]:
        """Open the colored sprite in the running editor and find the strip slots.

        Returns:
            tuple[RunningEditor, list[tuple[int, int]]]: The running editor, and a screen point
                in each slot, top first (read with the view at the top).

        """
        running_editor = RunningEditor(manager)
        running_editor.scene.load_opened_file(
            write_sprite_of_colored_animations(
                directory=tmp_path, animation_names=list(self.SCREEN_ANIMATIONS)
            )
        )
        running_editor.settle()
        slot_points = strip_slot_points(running_editor.scene)
        assert animations_shown_in_slots(running_editor.scene, slot_points=slot_points) == [
            'idle',
            'walk',
        ]
        return running_editor, slot_points

    @staticmethod
    def _scroll_to(running_editor: RunningEditor, animation_name: str) -> None:
        """Ask the controller code to scroll to an animation, then let the editor draw."""
        handler = running_editor.scene.controller_handler
        handler.film_strip._scroll_to_controller_animation(animation_name=animation_name)
        running_editor.settle()

    @staticmethod
    def _show_from(running_editor: RunningEditor, offset: int) -> None:
        """Scroll the view to an offset, as the scroll arrows do, then let the editor draw."""
        running_editor.scene.film_strip_scroll_offset = offset
        running_editor.scene.update_film_strip_visibility()
        running_editor.settle()

    @pytest.mark.draws_frames
    def test_an_animation_below_is_drawn_in_the_bottom_slot(self, tmp_path):
        """jump, fourth of four, scrolls the view down to show run, then jump at the bottom."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)

            self._scroll_to(running_editor, 'jump')

            assert running_editor.scene.film_strip_scroll_offset == 2
            shown = animations_shown_in_slots(running_editor.scene, slot_points=slot_points)
            assert shown == ['run', 'jump']

    @pytest.mark.draws_frames
    def test_an_animation_above_is_drawn_in_the_top_slot(self, tmp_path):
        """Scrolled down to run and jump, idle scrolls the view up to show idle, then walk."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            self._show_from(running_editor, 2)

            self._scroll_to(running_editor, 'idle')

            assert running_editor.scene.film_strip_scroll_offset == 0
            shown = animations_shown_in_slots(running_editor.scene, slot_points=slot_points)
            assert shown == ['idle', 'walk']

    @pytest.mark.draws_frames
    def test_a_shown_animation_keeps_the_slots(self, tmp_path):
        """Scrolled to walk and run, run is already shown: the slots stay as they were."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            self._show_from(running_editor, 1)

            self._scroll_to(running_editor, 'run')

            shown = animations_shown_in_slots(running_editor.scene, slot_points=slot_points)
            assert shown == ['walk', 'run']

    @pytest.mark.draws_frames
    def test_an_unknown_animation_keeps_the_slots(self, tmp_path):
        """An animation the sprite does not have scrolls nothing on the screen."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            self._show_from(running_editor, 1)

            self._scroll_to(running_editor, 'swim')

            shown = animations_shown_in_slots(running_editor.scene, slot_points=slot_points)
            assert shown == ['walk', 'run']

    @pytest.mark.draws_frames
    def test_scrolling_down_draws_the_up_arrow(self, tmp_path):
        """The up arrow is drawn once the view scrolls down, where nothing was drawn before."""
        with running_editor_manager() as manager:
            running_editor, _slot_points = self._open_on_screen(manager, tmp_path)
            up_arrow = running_editor.scene.scroll_up_arrow
            assert up_arrow is not None
            screen = pygame.display.get_surface()
            assert screen is not None
            arrow_area = up_arrow.rect.clip(screen.get_rect())
            assert arrow_area.width > 0
            assert arrow_area.height > 0
            arrow_before = pygame.image.tobytes(screen.subsurface(arrow_area), 'RGB')

            self._scroll_to(running_editor, 'jump')

            assert pygame.image.tobytes(screen.subsurface(arrow_area), 'RGB') != arrow_before

    @pytest.mark.draws_frames
    def test_opening_a_file_while_scrolled_shows_it_from_the_top(self, tmp_path):
        """Scrolled to run and jump, opening a file of three animations shows its first two.

        The load kept the offset (2), so it showed one strip; then (2026-12-08) clamped it, so it
        showed q and r with p selected. The owner's rule: opening a file always starts at the top,
        its first animation shown and selected
        (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md).
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            self._show_from(running_editor, 2)
            (tmp_path / 'second').mkdir()

            running_editor.scene.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path / 'second', animation_names=['p', 'q', 'r']
                )
            )
            running_editor.settle()

            assert running_editor.scene.film_strip_scroll_offset == 0
            assert running_editor.scene.selected_animation == 'p'
            shown = animations_shown_in_slots(running_editor.scene, slot_points=slot_points)
            assert shown == ['p', 'q']

    @pytest.mark.draws_frames
    def test_undoing_an_append_at_the_deepest_scroll_keeps_both_slots_filled(self, tmp_path):
        """Scrolled to the bottom on jump, append a strip and undo: run and jump are shown.

        The undo rebuilds the strips through on_sprite_loaded, which clamps the scroll offset to
        the last one that fills the slots
        (bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md). Jump stays
        selected and shown, so the scroll to the selection
        (bugs/2026-12-08-undo-and-redo-left-the-selected-animation-scrolled-out-of-view.md) does
        not move the view: without the clamp the offset stays 3 and the second slot is empty.
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            editor = running_editor.scene
            self._show_from(running_editor, 2)
            editor.on_film_strip_frame_selected(editor.film_strips['jump'], 'jump', 0)
            running_editor.settle()
            editor.film_strip_coordinator.add_new_animation()
            running_editor.settle()

            editor.handle_undo()
            running_editor.settle()

            assert editor.selected_animation == 'jump'
            assert editor.film_strip_scroll_offset == len(self.SCREEN_ANIMATIONS) - 2
            shown = animations_shown_in_slots(editor, slot_points=slot_points)
            assert shown == ['run', 'jump']

    @pytest.mark.draws_frames
    def test_redoing_a_delete_while_scrolled_keeps_both_slots_filled(self, tmp_path):
        """Delete idle, undo, scroll to the bottom, redo: two strips are shown, one selected.

        The redo rebuilds three strips at offset 2 and selects the first animation; the clamp
        (bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md) and the scroll to
        the selection together leave both slots filled with the selection in one of them.
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            editor = running_editor.scene
            editor.film_strip_coordinator.delete_animation('idle', confirmed=True)
            editor.handle_undo()
            self._show_from(running_editor, 2)
            editor.handle_redo()
            running_editor.settle()

            names = list(editor.canvas.animated_sprite.animation_data)
            offset = editor.film_strip_scroll_offset
            shown = animations_shown_in_slots(editor, slot_points=slot_points)
            assert shown == names[offset : offset + 2]
            assert None not in shown
            assert editor.selected_animation in shown

    def test_no_film_strips_does_nothing(self, handler, editor):
        """With no film strips (none built yet), nothing scrolls."""
        editor.film_strip_scroll_offset = 1
        editor.film_strips.clear()

        handler.film_strip._scroll_to_controller_animation(animation_name='run')

        assert editor.film_strip_scroll_offset == 1

    def test_unknown_animation_does_nothing(self, spies, handler, editor):
        """An animation with no strip scrolls nothing."""
        handler.film_strip._scroll_to_controller_animation(animation_name='swim')

        assert spies.visibility_updates.call_count == 0
        assert editor.film_strip_scroll_offset == 0

    def test_animation_above_view_scrolls_up(self, handler, editor):
        """An animation above the visible strips scrolls the view up to it."""
        editor.film_strip_scroll_offset = 2

        handler.film_strip._scroll_to_controller_animation(animation_name='run')

        assert editor.film_strip_scroll_offset == 1

    def test_animation_below_view_scrolls_down(self, handler, editor):
        """An animation below the visible strips scrolls the view down to show it last."""
        editor.max_visible_strips = 1

        handler.film_strip._scroll_to_controller_animation(animation_name='jump')

        assert editor.film_strip_scroll_offset == 2

    def test_visible_animation_keeps_offset(self, spies, handler, editor):
        """An animation already visible keeps the offset but refreshes the view."""
        handler.film_strip._scroll_to_controller_animation(animation_name='run')

        assert editor.film_strip_scroll_offset == 0
        assert spies.visibility_updates.call_count == 1
        assert spies.scroll_arrow_updates.call_count == 1


class TestReinitializeMultiControllerSystem:
    """Test reinitialize_multi_controller_system and its helpers."""

    def test_empty_selections_return_without_scanning(self, spies, handler, editor):
        """With no selections (a recreated scene) nothing is scanned or created."""
        add_controller_info(editor=editor, controller_id=0)

        handler.film_strip.reinitialize_multi_controller_system()

        assert spies.scans.call_count == 0
        assert editor.controller_selections == {}

    def test_restores_active_controller_to_first_animation(self, spies, handler, editor):
        """An active controller is reset to the first animation, frame 0, and stays active."""
        selection = add_selection(editor=editor, controller_id=0, animation='jump', frame=4)
        add_controller_info(editor=editor, controller_id=0, status=ControllerStatus.ACTIVE)

        handler.film_strip.reinitialize_multi_controller_system()

        assert spies.scans.call_count == 1
        assert editor.controller_selections[0] is selection
        assert selection.get_selection() == ('walk', 0)
        assert selection.is_active()

    def test_sets_up_a_known_controller_left_without_a_selection(self, handler, editor):
        """A known controller with no selection is set up as a found pad is, mode included.

        ``set_up_slot`` is the one path that sets up a slot: an active selection on the first
        animation and Film Strip mode, so its presses reach a strategy. (The reinit used to make
        an inactive selection with no mode, which the render's set-up then skipped.)
        """
        add_selection(editor=editor, controller_id=0, animation='run', active=False)
        add_controller_info(editor=editor, controller_id=0, status=ControllerStatus.ASSIGNED)
        add_controller_info(editor=editor, controller_id=1, status=ControllerStatus.CONNECTED)

        handler.film_strip.reinitialize_multi_controller_system()

        new_selection = editor.controller_selections[1]
        assert new_selection.instance_id == 11
        assert new_selection.is_active()
        assert new_selection.get_selection() == ('walk', 0)
        assert editor.mode_switcher.get_controller_mode(1) is ControllerMode.FILM_STRIP
        assert editor.controller_selections[0].get_selection() == ('run', 0)

    def test_a_pad_swapped_in_during_the_reinit_starts_fresh(self, handler, editor, mocker):
        """A slot whose pad changed in the reinit's scan is the new pad's, set up fresh.

        The old pad's preserved state (its frame, its mode) stays with the old pad: the new one
        gets its own selection, Film Strip mode, the first animation's frame 0.
        """
        editor_sees_stand_in_pads(mocker, instance_ids=[10])
        handler.scan_for_controllers()
        old_selection = editor.controller_selections[0]
        old_selection.set_selection('jump', 4)
        editor.mode_switcher.register_controller(0, ControllerMode.CANVAS)
        # The pad at slot 0 is swapped for another before the film strips are rebuilt
        editor_sees_stand_in_pads(mocker, instance_ids=[20])

        handler.film_strip.reinitialize_multi_controller_system(
            preserved_controller_selections={0: ('jump', 4)},
        )

        new_selection = editor.controller_selections[0]
        assert new_selection is not old_selection
        assert new_selection.instance_id == 20
        assert new_selection.get_selection() == ('walk', 0)
        assert new_selection.is_active()
        assert editor.mode_switcher.get_controller_mode(0) is ControllerMode.FILM_STRIP

    def test_skips_disconnected_controller(self, handler, editor):
        """A disconnected controller gets no selection."""
        add_selection(editor=editor, controller_id=0, animation='run')
        add_controller_info(editor=editor, controller_id=1, status=ControllerStatus.DISCONNECTED)

        handler.film_strip.reinitialize_multi_controller_system()

        assert 1 not in editor.controller_selections

    def test_preserved_selections_decide_which_controllers_are_active(self, handler, editor):
        """Preserved selections, not the current state, mark a controller active again."""
        selection = add_selection(editor=editor, controller_id=0, animation='jump', active=False)
        add_controller_info(editor=editor, controller_id=0)

        handler.film_strip.reinitialize_multi_controller_system(
            preserved_controller_selections={0: ('jump', 2)},
        )

        assert selection.is_active()
        assert selection.get_selection() == ('walk', 0)

    def test_logs_state(self, handler, editor, caplog):
        """The current selections and film strips are logged first."""
        add_selection(editor=editor, controller_id=0, animation='walk')
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER_NAME)

        handler.film_strip.reinitialize_multi_controller_system()

        assert "Current film_strips: ['walk', 'run', 'jump']" in caplog.text
        assert 'Current controller_selections: [0]' in caplog.text

    def test_logs_recreated_scene(self, spies, handler, editor, caplog):
        """An empty selection map is logged as a recreated scene."""
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER_NAME)

        handler.film_strip.reinitialize_multi_controller_system()

        assert 'scene was likely recreated' in caplog.text
        assert spies.scans.call_count == 0
