"""Tests for src/apps/bitmappy/src/bitmappy/controllers/film_strip_operations.py.

Drives the FilmStripOperations delegate through the real editor, with a sprite of three
animations loaded through its canvas: its handler, controller selections, collision manager,
controller manager and film strips are the editor's own. What the delegate asks of them is read
from spies on the real methods, reset after the load.
"""

import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from bitmappy import onion_skinning
from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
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
    editor.canvas.on_load_file_event(str(sprite_file))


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


@pytest.fixture
def editor(tmp_path, spies) -> BitmapEditorScene:
    """Build a real editor with walk (4 frames), run (2) and jump (6) open.

    Returns:
        BitmapEditorScene: The editor.

    """
    editor = BitmapEditorScene(options={'size': '2x2'})
    # A scan just happened, so scans reuse the known controllers instead of enumerating devices
    editor.multi_controller_manager.last_scan_time = 0.0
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


# The stand-ins of the one test awaiting the owner's decision (a strip whose sprite lacks it)
class FakeAnimatedSprite:
    """An animated sprite stand-in holding frame lists per animation."""

    def __init__(self, frames_by_animation: dict[str, int], current_animation: str) -> None:
        """Build frame lists of the given lengths and pick the current animation."""
        self._animations = {
            animation_name: [f'{animation_name}-frame-{index}' for index in range(frame_count)]
            for animation_name, frame_count in frames_by_animation.items()
        }
        self.current_animation_frame_count = frames_by_animation[current_animation]


class FakeFilmStripWithoutScroll:
    """A film strip widget stand-in that cannot scroll to a frame."""

    def __init__(self, animated_sprite: FakeAnimatedSprite | None) -> None:
        """Record the animated sprite and count dirty marks."""
        self.animated_sprite = animated_sprite
        self.dirty_mark_count = 0

    def mark_dirty(self) -> None:
        """Count a dirty mark."""
        self.dirty_mark_count += 1


class FakeFilmStrip(FakeFilmStripWithoutScroll):
    """A film strip widget stand-in that records the frames it was scrolled to."""

    def __init__(self, animated_sprite: FakeAnimatedSprite | None) -> None:
        """Record the animated sprite, dirty marks and scroll requests."""
        super().__init__(animated_sprite)
        self.scrolled_to_frames: list[int] = []

    def update_scroll_for_frame(self, frame: int) -> None:
        """Record a scroll request."""
        self.scrolled_to_frames.append(frame)


def make_strip(frames_by_animation: dict[str, int], current_animation: str) -> FakeFilmStrip:
    """Build a scrollable film strip around a fake animated sprite.

    Returns:
        FakeFilmStrip: The film strip.

    """
    return FakeFilmStrip(
        FakeAnimatedSprite(
            frames_by_animation=frames_by_animation, current_animation=current_animation
        ),
    )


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

    def test_without_film_strips_selects_nothing(self, spies, handler, editor):
        """An editor with no film strips selects nothing."""
        editor.film_strips = {}  # a state the editor never reaches: awaiting the owner
        editor.selected_animation = 'walk'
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

    def test_with_empty_film_strips_only_activates(
        self, tmp_path, handler, editor, singleton_manager
    ):
        """With empty film strips the controller is activated with no animation."""
        editor.film_strips = {}  # a state the editor never reaches: awaiting the owner
        selection = add_selection(editor=editor, controller_id=0, active=False)

        handler.film_strip.multi_controller_activate(controller_id=0)

        assert selection.is_active()
        assert selection.get_selection() == ('', 0)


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

    @pytest.mark.parametrize(
        'method_name', ['multi_controller_previous_animation', 'multi_controller_next_animation']
    )
    def test_with_empty_film_strips_keeps_selection(self, handler, editor, method_name):
        """With empty film strips the selection is unchanged."""
        editor.film_strips = {}  # a state the editor never reaches: awaiting the owner
        selection = add_selection(editor=editor, controller_id=0, animation='walk', frame=1)

        getattr(handler.film_strip, method_name)(controller_id=0)

        assert selection.get_selection() == ('walk', 1)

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

    def test_animation_missing_from_sprite_selects_nothing(self, spies, handler, editor):
        """A strip whose sprite lacks the animation selects nothing."""
        editor.film_strips['walk'] = make_strip(
            frames_by_animation={'other': 3}, current_animation='other'
        )
        add_selection(editor=editor, controller_id=0, animation='walk', frame=0)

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
    """Test _scroll_to_controller_animation."""

    def test_without_film_strips_does_nothing(self, spies, handler, editor):
        """With no film strips nothing scrolls or updates."""
        editor.film_strips = {}  # a state the editor never reaches: awaiting the owner

        handler.film_strip._scroll_to_controller_animation(animation_name='walk')

        assert spies.visibility_updates.call_count == 0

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

    def test_creates_inactive_selection_for_new_controller(self, handler, editor):
        """A connected controller without a selection gets a new, inactive one."""
        add_selection(editor=editor, controller_id=0, animation='run', active=False)
        add_controller_info(editor=editor, controller_id=0, status=ControllerStatus.ASSIGNED)
        add_controller_info(editor=editor, controller_id=1, status=ControllerStatus.CONNECTED)

        handler.film_strip.reinitialize_multi_controller_system()

        new_selection = editor.controller_selections[1]
        assert new_selection.instance_id == 11
        assert new_selection.is_active() is False
        assert editor.controller_selections[0].get_selection() == ('run', 0)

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

    def test_active_controller_without_film_strips_keeps_selection(self, handler, editor):
        """With no film strips an active controller keeps its old selection."""
        editor.film_strips = {}  # a state the editor never reaches: awaiting the owner
        selection = add_selection(editor=editor, controller_id=0, animation='jump', frame=4)
        add_controller_info(editor=editor, controller_id=0)

        handler.film_strip.reinitialize_multi_controller_system()

        assert selection.get_selection() == ('jump', 4)
        assert selection.is_active()

    @pytest.mark.parametrize('has_film_strips', [True, False])
    def test_logs_state(self, handler, editor, caplog, has_film_strips):
        """The current selections and film strips are logged first."""
        add_selection(editor=editor, controller_id=0, animation='walk')
        if not has_film_strips:
            editor.film_strips = {}  # a state the editor never reaches: awaiting the owner
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER_NAME)

        handler.film_strip.reinitialize_multi_controller_system()

        expected_strips = "['walk', 'run', 'jump']" if has_film_strips else 'None'
        assert f'Current film_strips: {expected_strips}' in caplog.text
        assert 'Current controller_selections: [0]' in caplog.text

    def test_logs_recreated_scene(self, spies, handler, editor, caplog):
        """An empty selection map is logged as a recreated scene."""
        caplog.set_level(logging.DEBUG, logger=HANDLER_LOGGER_NAME)

        handler.film_strip.reinitialize_multi_controller_system()

        assert 'scene was likely recreated' in caplog.text
        assert spies.scans.call_count == 0
