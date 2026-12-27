"""Tests to increase coverage for glitchygames/tools/controller_selection.py.

Targets uncovered lines in selection state management.
"""

from bitmappy.controllers.selection import (
    ControllerSelection,
    ControllerSelectionState,
    NavigationEntry,
)


class TestControllerSelectionFillDirection:
    """Test fill direction methods."""

    def test_set_fill_direction_horizontal(self):
        """Test setting fill direction to HORIZONTAL."""
        selection = ControllerSelection(controller_id=0, instance_id=0)

        selection.set_fill_direction('HORIZONTAL')

        assert selection.get_fill_direction() == 'HORIZONTAL'

    def test_set_fill_direction_vertical(self):
        """Test setting fill direction to VERTICAL."""
        selection = ControllerSelection(controller_id=0, instance_id=0)

        selection.set_fill_direction('VERTICAL')

        assert selection.get_fill_direction() == 'VERTICAL'

    def test_toggle_fill_direction_switches_between_the_two(self):
        selection = ControllerSelection(controller_id=0, instance_id=0)

        assert selection.get_fill_direction() == 'HORIZONTAL'
        assert selection.toggle_fill_direction() == 'VERTICAL'
        assert selection.get_fill_direction() == 'VERTICAL'
        assert selection.toggle_fill_direction() == 'HORIZONTAL'
        assert selection.get_fill_direction() == 'HORIZONTAL'

    def test_set_fill_direction_invalid(self):
        """Test setting invalid fill direction does nothing."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        original = selection.get_fill_direction()

        selection.set_fill_direction('DIAGONAL')

        assert selection.get_fill_direction() == original


class TestControllerSelectionCloneState:
    """Test clone_state_to method."""

    def test_clone_active_state(self):
        """Test cloning active controller state to another controller."""
        source = ControllerSelection(controller_id=0, instance_id=0)
        target = ControllerSelection(controller_id=1, instance_id=1)

        source.set_selection('walk', 3)
        source.activate()

        source.clone_state_to(target)

        animation, frame = target.get_selection()
        assert animation == 'walk'
        assert frame == 3
        assert target.is_active() is True

    def test_clone_inactive_state(self):
        """Test cloning inactive controller state."""
        source = ControllerSelection(controller_id=0, instance_id=0)
        target = ControllerSelection(controller_id=1, instance_id=1)

        source.set_selection('idle', 0)
        source.deactivate()

        # Activate target first, then clone inactive source
        target.activate()
        source.clone_state_to(target)

        assert target.is_active() is False


class TestControllerSelectionResetToDefault:
    """Test reset_to_default method."""

    def test_reset_clears_all_state(self):
        """Test reset_to_default restores default values."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_selection('walk', 5)
        selection.activate()

        selection.reset_to_default()

        assert not selection.get_animation()
        assert selection.get_frame() == 0
        assert selection.is_active() is False
        assert len(selection.get_navigation_history()) == 0


class TestControllerSelectionNavigationHistory:
    """Test navigation history management."""

    def test_clear_navigation_history(self):
        """Test clearing navigation history."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_animation('walk')
        selection.set_animation('run')

        selection.clear_navigation_history()

        assert len(selection.get_navigation_history()) == 0

    def test_navigation_history_records_changes(self):
        """Test that animation changes are recorded in history."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_animation('walk')
        selection.set_animation('run')

        history = selection.get_navigation_history()
        # History records both the initial empty->walk and walk->run transitions
        assert len(history) == 2
        assert not history[0]['animation']
        assert history[1]['animation'] == 'walk'


class TestControllerSelectionPreserveFrame:
    """Test preserve_frame_for_animation method."""

    def test_preserve_frame_from_history(self):
        """Test frame preservation uses history for known animations."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_selection('walk', 3)
        selection.set_selection('run', 0)

        # Now switch back to 'walk' - should use frame 3 from history
        frame = selection.preserve_frame_for_animation('walk', 10)
        assert frame == 3

    def test_preserve_frame_clamps_to_range(self):
        """Test frame preservation clamps when target exceeds range."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_frame(20)

        frame = selection.preserve_frame_for_animation('new_anim', 5)
        assert frame == 4  # max(0, 5 - 1)

    def test_preserve_frame_clamps_negative(self):
        """Test frame preservation handles negative frame index."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.state.selected_frame = -1

        frame = selection.preserve_frame_for_animation('new_anim', 5)
        assert frame == 0


class TestControllerSelectionStateSummary:
    """Test get_state_summary method."""

    def test_state_summary_contains_expected_keys(self):
        """Test state summary includes all expected fields."""
        selection = ControllerSelection(controller_id=0, instance_id=0)

        summary = selection.get_state_summary()

        assert summary['controller_id'] == 0
        assert summary['instance_id'] == 0
        assert 'selected_animation' in summary
        assert 'selected_frame' in summary
        assert 'is_active' in summary
        assert 'activity_age' in summary
        assert 'navigation_history_count' in summary
        assert 'creation_time' in summary


class TestControllerSelectionActivity:
    """Test activity tracking."""

    def test_update_activity(self):
        """Test update_activity updates the timestamp."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.update_activity()

        age = selection.get_activity_age()
        assert age < 1.0  # Should be very recent

    def test_get_activity_age(self):
        """Test get_activity_age returns a non-negative value."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        age = selection.get_activity_age()
        assert age >= 0.0

    def test_activity_age_before_any_activity_is_infinite(self, mocker):
        """With no activity yet the age is inf, even at elapsed 0.0 (a replay's start)."""
        mocker.patch('glitchygames.clock.elapsed_seconds', return_value=0.0)
        selection = ControllerSelection(controller_id=0, instance_id=0)

        assert selection.get_activity_age() == float('inf')


class TestControllerSelectionUnchangedSelection:
    """Selecting what is already selected records nothing."""

    def test_same_animation_adds_no_history(self):
        """Re-selecting the current animation adds no navigation history."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_animation('walk')

        selection.set_animation('walk')

        navigation_history = selection.get_navigation_history()
        assert [entry['animation'] for entry in navigation_history] == ['']

    def test_same_frame_is_not_activity(self):
        """Re-selecting the current frame leaves the activity time alone."""
        selection = ControllerSelection(controller_id=0, instance_id=0)

        selection.set_frame(0)

        assert selection.state.last_update_time == float('-inf')


class TestControllerSelectionStateHistory:
    """The selection state keeps a navigation history it is given."""

    def test_a_given_history_is_kept(self):
        """A state built with a history keeps that list."""
        history: list[NavigationEntry] = [{'animation': 'run', 'frame': 2, 'timestamp': 0.0}]

        state = ControllerSelectionState(controller_id=0, instance_id=0, navigation_history=history)

        assert state.navigation_history is history


class TestControllerSelectionPreserveFrameFromNegativeHistory:
    """A remembered frame below zero is clamped."""

    def test_a_negative_remembered_frame_becomes_zero(self):
        """A history entry with a negative frame preserves frame 0."""
        selection = ControllerSelection(controller_id=0, instance_id=0)
        assert selection.state.navigation_history is not None
        selection.state.navigation_history.append({
            'animation': 'jump',
            'frame': -3,
            'timestamp': 0.0,
        })

        assert selection.preserve_frame_for_animation('jump', available_frames=4) == 0


class _Frames:
    """A stand-in edited sprite's frames by animation: the live lists the editor changes."""

    def __init__(self, **animations: int) -> None:
        self.by_animation: dict[str, list[object]] = {
            name: [object() for _ in range(count)] for name, count in animations.items()
        }

    def __call__(self) -> dict[str, list[object]]:
        return self.by_animation


def _following(frames: _Frames, *, animation: str, frame: int) -> ControllerSelection:
    selection = ControllerSelection(0, 99, frames=frames)
    selection.set_selection(animation, frame)
    return selection


class TestTheSelectionFollowsItsFrame:
    """A controller's selected frame is a frame, not a place: it stays on it when frames move.

    The same rule as onion marks and a frame's own undo history
    (bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md, the sweep's uncovered
    controller selections).
    """

    def test_a_frame_inserted_before_moves_the_selection_with_its_frame(self):
        frames = _Frames(walk=4)
        selection = _following(frames, animation='walk', frame=1)
        selected = frames()['walk'][1]

        frames()['walk'].insert(0, object())

        assert selection.get_selection() == ('walk', 2)
        assert frames()['walk'][selection.get_frame()] is selected

    def test_a_frame_deleted_before_moves_the_selection_back(self):
        frames = _Frames(walk=4)
        selection = _following(frames, animation='walk', frame=2)

        del frames()['walk'][0]

        assert selection.get_frame() == 1

    def test_a_moved_frame_takes_the_selection_with_it(self):
        frames = _Frames(walk=4)
        selection = _following(frames, animation='walk', frame=0)

        frames()['walk'].insert(3, frames()['walk'].pop(0))

        assert selection.get_frame() == 3

    def test_the_selected_frame_deleted_selects_the_frame_now_in_its_place(self):
        """Gone, the selection keeps its place (the next frame, or the last when it was last)."""
        frames = _Frames(walk=3)
        middle = _following(frames, animation='walk', frame=1)
        last = _following(frames, animation='walk', frame=2)

        del frames()['walk'][1]

        assert middle.get_frame() == 1
        assert last.get_frame() == 1

    def test_a_frame_replaced_in_place_keeps_the_selection_there(self):
        """A frame put in place of the selected one (a picture dropped on it): same place."""
        frames = _Frames(walk=3)
        selection = _following(frames, animation='walk', frame=1)

        frames()['walk'][1] = object()

        assert selection.get_frame() == 1

    def test_another_animation_changing_leaves_the_selection_alone(self):
        frames = _Frames(walk=3, run=3)
        selection = _following(frames, animation='walk', frame=1)

        frames()['run'].insert(0, object())

        assert selection.get_selection() == ('walk', 1)

    def test_cloning_copies_the_frame_where_it_is_now(self):
        frames = _Frames(walk=3)
        source = _following(frames, animation='walk', frame=1)
        target = ControllerSelection(1, 100, frames=frames)
        frames()['walk'].insert(0, object())

        source.clone_state_to(target)

        assert target.get_selection() == ('walk', 2)

    def test_a_selection_following_no_frames_keeps_its_index(self):
        """Without frames to follow (no edited sprite) the selection is the index it was given."""
        selection = ControllerSelection(0, 99)
        selection.set_selection('walk', 2)

        assert selection.get_selection() == ('walk', 2)


class TestReturningToAnAnimationFindsTheFrameLeft:
    """The frame a controller left an animation on is a frame too: it is found where it is now.

    navigation_history kept only the index, so a frame put in or taken out of that animation
    while the controller was elsewhere sent it back to a different frame.
    """

    @staticmethod
    def _left_walk_on(frames: _Frames, *, frame: int) -> ControllerSelection:
        selection = _following(frames, animation='walk', frame=frame)
        selection.set_selection('run', 0)
        return selection

    def test_a_frame_inserted_before_the_one_left_is_allowed_for(self):
        frames = _Frames(walk=4, run=2)
        selection = self._left_walk_on(frames, frame=2)

        frames()['walk'].insert(0, object())

        assert selection.preserve_frame_for_animation('walk', available_frames=5) == 3

    def test_a_frame_deleted_before_the_one_left_is_allowed_for(self):
        frames = _Frames(walk=4, run=2)
        selection = self._left_walk_on(frames, frame=2)

        del frames()['walk'][0]

        assert selection.preserve_frame_for_animation('walk', available_frames=3) == 1

    def test_the_frame_left_deleted_returns_to_its_place(self):
        """Gone, the place it was at (within the animation's frames now)."""
        frames = _Frames(walk=4, run=2)
        selection = self._left_walk_on(frames, frame=3)

        del frames()['walk'][3]

        assert selection.preserve_frame_for_animation('walk', available_frames=3) == 2

    def test_set_animation_remembers_the_frame_left_too(self):
        frames = _Frames(walk=4, run=2)
        selection = _following(frames, animation='walk', frame=1)
        selection.set_animation('run')

        frames()['walk'].insert(0, object())

        assert selection.preserve_frame_for_animation('walk', available_frames=5) == 2


class TestControllerSelectionRename:
    """A renamed animation: the selection and the history entries on it take the new name."""

    def test_the_selection_and_the_history_entries_on_the_animation_take_its_new_name(self):
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_selection('walk', 1)
        selection.set_animation('run')
        selection.set_animation('walk')

        selection.rename_animation(old_name='walk', new_name='stroll')

        assert selection.get_selection() == ('stroll', 1)
        assert [entry['animation'] for entry in selection.get_navigation_history()] == [
            'stroll',
            'run',
        ]

    def test_another_animations_selection_and_entries_are_left_alone(self):
        selection = ControllerSelection(controller_id=0, instance_id=0)
        selection.set_selection('walk', 1)
        selection.set_animation('run')

        selection.rename_animation(old_name='jump', new_name='hop')

        assert selection.get_selection() == ('run', 1)
        assert selection.get_navigation_history()[0]['animation'] == 'walk'
