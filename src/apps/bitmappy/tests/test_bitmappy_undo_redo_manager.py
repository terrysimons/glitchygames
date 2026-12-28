#!/usr/bin/env python3
"""Tests for the core UndoRedoManager functionality."""

import gc
import logging
import weakref

import pytest

from bitmappy.history.undo_redo import DroppedStep, OperationType, UndoRedoManager

UNDO_REDO_LOGGER = 'bitmappy.history.undo_redo'

# A command that raises also logs the error it raised, as well as the failure
RAISES_OR_RETURNS_FALSE = [
    pytest.param(
        True,
        id='raises',
        marks=[
            pytest.mark.expected_log(
                'ERROR', 'bitmappy.history.undo_redo', 'Error undoing failing command'
            ),
            pytest.mark.expected_log(
                'ERROR', 'bitmappy.history.undo_redo', 'Error redoing failing command'
            ),
        ],
    ),
    pytest.param(False, id='returns_false'),
]


class TestUndoRedoManager:
    """Test the core undo/redo manager functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        self.manager = UndoRedoManager(max_history=5)

    def test_initialization(self):
        """Test manager initialization."""
        assert self.manager.max_history == 5
        assert len(self.manager.undo_stack) == 0
        assert len(self.manager.redo_stack) == 0
        assert not self.manager.can_undo()
        assert not self.manager.can_redo()
        assert self.manager.get_undo_description() is None
        assert self.manager.get_redo_description() is None

    def test_undo_with_no_operations(self):
        """Test undo when no operations are available."""
        assert not self.manager.can_undo()
        assert self.manager.undo() is False

    def test_redo_with_no_operations(self):
        """Test redo when no operations are available."""
        assert not self.manager.can_redo()
        assert self.manager.redo() is False

    def test_frame_command_pushed_while_undoing_keeps_the_frame_redo_history(self):
        """A frame command pushed by an undo in progress does not clear that frame's redos."""

        class FrameCommand:
            """A frame command that only names itself."""

            operation_type = OperationType.CANVAS_BRUSH_STROKE
            timestamp = 0.0

            def __init__(self, description):
                self.description = description

            def execute(self):
                return True

            def undo(self):
                return True

        manager = self.manager

        class PushesFrameCommandOnUndo(FrameCommand):
            """A global command whose undo records a frame command, as nested edits do."""

            def undo(self):
                manager.push_frame_command('walk', 0, FrameCommand('pushed during undo'))
                return True

        # The frame's redo comes from undoing its own stroke (a new step ends every redo)
        manager.push_command(PushesFrameCommandOnUndo('global stroke'))
        manager.push_frame_command('walk', 0, FrameCommand('frame stroke'))
        assert manager.undo_frame('walk', 0)
        frame_redo = manager.frame_redo_stacks['walk', 0][-1]

        assert manager.undo() is True
        assert manager.frame_redo_stacks['walk', 0] == [frame_redo]
        assert [command.description for command in manager.frame_undo_stacks['walk', 0]] == [
            'pushed during undo',
        ]


class _FailingCommand:
    """A command whose undo and execute fail by raising or by returning False."""

    operation_type = OperationType.CANVAS_BRUSH_STROKE
    timestamp = 0.0
    description = 'failing command'

    def __init__(self, *, raises: bool) -> None:
        self.raises = raises

    def _fail(self) -> bool:
        if self.raises:
            msg = 'command broke'
            raise RuntimeError(msg)
        return False

    def execute(self) -> bool:
        return self._fail()

    def undo(self) -> bool:
        return self._fail()


class TestFailedCommandsLeaveTheHistory:
    """A command that fails its undo or redo is dropped, raised or not.

    The owner, 2026-12-27: it was put back (BUGS.md #178.11), and then every later undo
    retried it and the steps behind it could never be reached.
    """

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
    )
    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to redo: failing command'
    )
    @pytest.mark.parametrize('raises', RAISES_OR_RETURNS_FALSE)
    def test_a_failed_global_undo_and_redo_drop_the_command(self, raises):
        manager = UndoRedoManager()
        command = _FailingCommand(raises=raises)
        manager.push_command(command)

        assert manager.undo() is False
        assert manager.undo_stack == []
        assert manager.redo_stack == []
        assert manager.dropped_step == DroppedStep(action='undo', description='failing command')
        assert not manager.is_undoing

        manager.redo_stack.append(command)
        assert manager.redo() is False
        assert manager.redo_stack == []
        assert manager.undo_stack == []
        assert manager.dropped_step == DroppedStep(action='redo', description='failing command')
        assert manager.at_head_of_history
        assert not manager.is_redoing

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo frame command for idle[0]'
    )
    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to redo frame command for idle[0]'
    )
    @pytest.mark.parametrize('raises', RAISES_OR_RETURNS_FALSE)
    def test_a_failed_frame_undo_and_redo_drop_the_command(self, raises):
        manager = UndoRedoManager()
        command = _FailingCommand(raises=raises)
        manager.push_frame_command('idle', 0, command)

        assert manager.undo_frame('idle', 0) is False
        assert manager.frame_undo_stacks['idle', 0] == []
        assert manager.frame_redo_stacks['idle', 0] == []

        manager.frame_redo_stacks['idle', 0].append(command)
        assert manager.redo_frame('idle', 0) is False
        assert manager.frame_redo_stacks['idle', 0] == []
        assert manager.frame_undo_stacks['idle', 0] == []
        assert not (manager.is_undoing or manager.is_redoing)

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Error undoing failing command'
    )
    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
    )
    def test_a_raising_undo_is_logged(self, caplog):
        manager = UndoRedoManager()
        manager.push_command(_FailingCommand(raises=True))

        manager.undo()

        assert 'Error undoing failing command' in caplog.text


class _Frame:
    """A frame: only its identity matters to the manager."""


class _Step:
    """A frame command that does nothing: only where it is kept matters here."""

    description = 'a step'
    operation_type = OperationType.CANVAS_PIXEL_CHANGE
    timestamp = 0.0

    def execute(self) -> bool:
        return True

    def undo(self) -> bool:
        return True


def _following(animations: dict[str, list[_Frame]]) -> UndoRedoManager:
    manager = UndoRedoManager()
    manager.follow_frames(frames=lambda: animations)
    return manager


def _changes():
    """Each way frames move (insert before, delete before, move, rename), as (name, change).

    The change takes the animations and the stepped frame and returns where that frame is now.

    Returns:
        list: The parameters.

    """

    def insert_before(animations, frame):
        animations['idle'].insert(0, _Frame())
        return 'idle', 2

    def delete_before(animations, frame):
        animations['idle'].pop(0)
        return 'idle', 0

    def move_to_the_end(animations, frame):
        animations['idle'].remove(frame)
        animations['idle'].append(frame)
        return 'idle', 2

    def rename(animations, frame):
        animations['walk'] = animations.pop('idle')
        return 'walk', 1

    return [
        pytest.param(insert_before, id='insert before'),
        pytest.param(delete_before, id='delete before'),
        pytest.param(move_to_the_end, id='move'),
        pytest.param(rename, id='rename'),
    ]


class TestAFramesStacksFollowTheFrame:
    """Following the sprite's frames, a frame's stacks are the frame's, wherever it goes."""

    @pytest.mark.parametrize('change', _changes())
    def test_the_step_is_where_its_frame_is_and_nowhere_else(self, change):
        """After the change, only the stepped frame's new place has the step to undo."""
        animations = {'idle': [_Frame(), _Frame(), _Frame()]}
        manager = _following(animations)
        stepped = animations['idle'][1]
        manager.push_frame_command('idle', 1, _Step())

        animation, index = change(animations, stepped)

        assert [
            (name, place)
            for name, frames in animations.items()
            for place in range(len(frames))
            if manager.can_undo_frame(name, place)
        ] == [(animation, index)]
        assert manager.undo_frame(animation, index)
        assert manager.can_redo_frame(animation, index)

    def test_a_deleted_frame_put_back_has_its_step_again(self):
        """The same frame object put back (an undone delete) has its own stack again."""
        animations = {'idle': [_Frame(), _Frame()]}
        manager = _following(animations)
        manager.push_frame_command('idle', 1, _Step())

        deleted = animations['idle'].pop(1)
        assert not manager.can_undo_frame('idle', 0)
        animations['idle'].insert(1, deleted)

        assert manager.can_undo_frame('idle', 1)

    def test_a_place_with_no_frame_has_nothing_to_undo(self):
        """Asked about an animation or index the sprite does not have, there is nothing to undo."""
        manager = _following({'idle': [_Frame()]})

        assert not manager.can_undo_frame('idle', 5)
        assert not manager.can_undo_frame('missing', 0)


class TestTheLogNamesAFramesStepWhereTheFrameIsNow:
    """Ctrl+Z and Ctrl+Y log a frame's step as animation[index], or by its key once it is gone."""

    @pytest.mark.parametrize('direction', ['undo', 'redo'])
    def test_a_step_on_a_frame_still_in_the_sprite_is_named_where_the_frame_is_now(
        self, caplog, direction
    ):
        """A frame moved by an insert before it is named at its new index."""
        animations = {'walk': [_Frame()], 'idle': [_Frame(), _Frame()]}
        manager = _following(animations)
        manager.push_frame_command('idle', 1, _Step())
        if direction == 'redo':
            assert manager.undo_latest_step()
        animations['idle'].insert(0, _Frame())

        with caplog.at_level(logging.DEBUG, logger=UNDO_REDO_LOGGER):
            assert manager.undo_latest_step() if direction == 'undo' else manager.redo_latest_step()

        done = 'Undid' if direction == 'undo' else 'Redid'
        assert f'{done} frame command for idle[2]: a step' in caplog.messages

    @pytest.mark.parametrize('direction', ['undo', 'redo'])
    def test_a_step_on_a_frame_no_longer_in_the_sprite_is_named_by_its_key(self, caplog, direction):
        """A frame taken out of the sprite (by no step) is named by the frame itself."""
        animations = {'walk': [_Frame()], 'idle': [_Frame(), _Frame()]}
        manager = _following(animations)
        stepped = animations['idle'][1]
        manager.push_frame_command('idle', 1, _Step())
        if direction == 'redo':
            assert manager.undo_latest_step()
        animations['idle'].remove(stepped)

        with caplog.at_level(logging.DEBUG, logger=UNDO_REDO_LOGGER):
            assert manager.undo_latest_step() if direction == 'undo' else manager.redo_latest_step()

        done = 'Undid' if direction == 'undo' else 'Redid'
        assert f'{done} frame command for {stepped}: a step' in caplog.messages


class _Recorded:
    """A step that writes its name to a shared log when it is undone or redone."""

    operation_type = OperationType.CANVAS_PIXEL_CHANGE
    timestamp = 0.0

    def __init__(self, name: str, log: list[str]) -> None:
        self.description = name
        self._log = log

    def execute(self) -> bool:
        self._log.append(f'redo {self.description}')
        return True

    def undo(self) -> bool:
        self._log.append(f'undo {self.description}')
        return True


class TestOneTimeline:
    """Ctrl+Z undoes the latest step, whichever stack it is on, and Ctrl+Y redoes in turn.

    A frame's own steps (its paints) and the editor's steps (adding a frame, selecting one) make
    one history, in the order they were done: undo never jumps back past a later step because
    the frame on the canvas has older steps of its own.
    """

    @staticmethod
    def _three_steps(log: list[str]) -> UndoRedoManager:
        """Paint frame 0, select a frame, paint frame 0 again, in that order.

        Returns:
            UndoRedoManager: The manager holding the three steps.

        """
        manager = _following({'idle': [_Frame(), _Frame()]})
        manager.push_frame_command('idle', 0, _Recorded('first paint', log))
        manager.push_command(_Recorded('selection', log))
        manager.push_frame_command('idle', 0, _Recorded('second paint', log))
        return manager

    def test_undo_goes_back_in_the_order_the_steps_were_done(self):
        """The second paint, then the selection, then the first paint: never the paints first."""
        log: list[str] = []
        manager = self._three_steps(log)

        while manager.undo_latest_step():
            pass

        assert log == ['undo second paint', 'undo selection', 'undo first paint']

    def test_redo_goes_forward_in_the_same_order(self):
        """Redo repeats the steps in the order they were first done."""
        log: list[str] = []
        manager = self._three_steps(log)
        while manager.undo_latest_step():
            pass
        log.clear()

        while manager.redo_latest_step():
            pass

        assert log == ['redo first paint', 'redo selection', 'redo second paint']

    def test_nothing_to_undo_or_redo_does_nothing(self):
        """Past the start undo returns False, past the end redo returns False."""
        log: list[str] = []
        manager = self._three_steps(log)

        assert not manager.redo_latest_step()
        for _ in range(3):
            assert manager.undo_latest_step()
        assert not manager.undo_latest_step()
        assert log == ['undo second paint', 'undo selection', 'undo first paint']

    def test_a_new_step_after_undoing_ends_every_redo(self):
        """A step done after undoing starts a new history: nothing undone can be redone."""
        log: list[str] = []
        manager = self._three_steps(log)
        manager.undo_latest_step()
        manager.undo_latest_step()

        manager.push_frame_command('idle', 1, _Recorded('other frame paint', log))

        assert not manager.redo_latest_step()

    def test_a_step_wrapped_after_it_was_pushed_is_the_one_undone(self):
        """The editor wraps an action's step to restore the selection: the wrapper is undone."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.push_command(_Recorded('action', log))
        manager.undo_stack[-1] = _Recorded('action with its selection', log)

        assert manager.undo_latest_step()

        assert log == ['undo action with its selection']

    @pytest.mark.parametrize('on_a_frame', [False, True], ids=['editor steps', 'frame steps'])
    def test_steps_past_the_history_limit_are_forgotten_in_order(self, on_a_frame):
        """With room for two steps, three pushed: the last two are undone, the first is gone."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.max_history = 2
        for name in ('one', 'two', 'three'):
            if on_a_frame:
                manager.push_frame_command('idle', 0, _Recorded(name, log))
            else:
                manager.push_command(_Recorded(name, log))

        while manager.undo_latest_step():
            pass

        assert log == ['undo three', 'undo two']


class _FailsToRedo(_Recorded):
    """A step that undoes but fails to be redone."""

    def execute(self) -> bool:
        return False


class TestOneTimelineFailuresAndLimits:
    """A failed step leaves the timeline; steps pushed by an undo are not on the timeline."""

    @pytest.mark.parametrize(
        'on_a_frame',
        [
            pytest.param(
                False,
                id='editor step',
                marks=pytest.mark.expected_log(
                    'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
                ),
            ),
            pytest.param(
                True,
                id='frame step',
                marks=pytest.mark.expected_log(
                    'ERROR',
                    'bitmappy.history.undo_redo',
                    'Failed to undo frame command for idle[0]',
                ),
            ),
        ],
    )
    def test_a_step_that_fails_to_undo_leaves_the_history(self, on_a_frame):
        """Undo returns False; the step and its timeline entry are gone, and it has no redo."""
        manager = _following({'idle': [_Frame()]})
        if on_a_frame:
            manager.push_frame_command('idle', 0, _FailingCommand(raises=False))
        else:
            manager.push_command(_FailingCommand(raises=False))

        assert not manager.undo_latest_step()

        assert manager.undo_timeline == []
        assert manager.redo_timeline == []
        assert manager.dropped_step == DroppedStep(action='undo', description='failing command')
        assert not manager.undo_latest_step()
        assert manager.dropped_step is None

    @pytest.mark.parametrize(
        'on_a_frame',
        [
            pytest.param(
                False,
                id='editor step',
                marks=pytest.mark.expected_log(
                    'ERROR', 'bitmappy.history.undo_redo', 'Failed to redo: step'
                ),
            ),
            pytest.param(
                True,
                id='frame step',
                marks=pytest.mark.expected_log(
                    'ERROR',
                    'bitmappy.history.undo_redo',
                    'Failed to redo frame command for idle[0]',
                ),
            ),
        ],
    )
    def test_a_step_that_fails_to_redo_leaves_the_history(self, on_a_frame):
        """Redo returns False and the step is gone, with its timeline entry."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        if on_a_frame:
            manager.push_frame_command('idle', 0, _FailsToRedo('step', log))
        else:
            manager.push_command(_FailsToRedo('step', log))
        assert manager.undo_latest_step()

        assert not manager.redo_latest_step()

        assert manager.redo_timeline == []
        assert manager.undo_timeline == []
        assert manager.dropped_step == DroppedStep(action='redo', description='step')

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', "Failed to undo frame command for ('idle', 0)"
    )
    def test_a_frame_not_followed_is_named_by_its_key(self):
        """Without frames to follow, a failed frame step's log names the frame by its key."""
        manager = UndoRedoManager()
        manager.push_frame_command('idle', 0, _FailingCommand(raises=False))

        assert not manager.undo_latest_step()

    def test_a_frame_redo_asked_during_an_undo_does_nothing(self):
        """Redo on a frame while an undo is running is refused (no step runs inside another)."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.push_frame_command('idle', 0, _Recorded('step', log))
        assert manager.undo_latest_step()
        manager.is_undoing = True

        assert not manager.redo_frame('idle', 0)

        assert log == ['undo step']

    def test_steps_an_undo_pushes_past_the_limit_leave_the_timeline_alone(self):
        """A frame step pushed by an undo is not on the timeline, so dropping it drops no entry."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.max_history = 1

        class PushesTwoFrameStepsOnUndo(_Recorded):
            def undo(self) -> bool:
                manager.push_frame_command('idle', 0, _Recorded('nested one', log))
                manager.push_frame_command('idle', 0, _Recorded('nested two', log))
                return super().undo()

        manager.push_command(PushesTwoFrameStepsOnUndo('editor step', log))

        assert manager.undo_latest_step()

        assert manager.undo_timeline == []
        assert [step.description for step in manager.frame_undo_stacks[_frame_of(manager)]] == [
            'nested two'
        ]


def _frame_of(manager: UndoRedoManager) -> object:
    """The key of the one frame of a manager following a one-frame animation.

    Returns:
        object: The frame.

    """
    return manager._frame_key('idle', 0)


class TestForgettingEditorSteps:
    """``forget_editor_steps`` drops chosen editor steps and keeps the one history in order.

    Used when a controller's slot is freed (the owner, 2026-12-07): the departed pad's steps go,
    and every other step, editor or frame, is undone and redone in the order it was done.
    """

    @staticmethod
    def _interleaved(log: list[str]) -> UndoRedoManager:
        """Paint, editor step A, editor step B, paint, editor step C, in that order.

        Returns:
            UndoRedoManager: The manager holding the five steps.

        """
        manager = _following({'idle': [_Frame()]})
        manager.push_frame_command('idle', 0, _Recorded('first paint', log))
        manager.push_command(_Recorded('step a', log))
        manager.push_command(_Recorded('step b', log))
        manager.push_frame_command('idle', 0, _Recorded('second paint', log))
        manager.push_command(_Recorded('step c', log))
        return manager

    def test_undo_skips_only_the_forgotten_steps(self):
        log: list[str] = []
        manager = self._interleaved(log)

        dropped = manager.forget_editor_steps(matching=lambda step: step.description == 'step b')
        while manager.undo_latest_step():
            pass

        assert dropped == 1
        assert log == ['undo step c', 'undo second paint', 'undo step a', 'undo first paint']

    def test_redo_skips_the_forgotten_steps_undone_before(self):
        log: list[str] = []
        manager = self._interleaved(log)
        while manager.undo_latest_step():
            pass
        log.clear()

        dropped = manager.forget_editor_steps(
            matching=lambda step: step.description in {'step a', 'step c'}
        )
        while manager.redo_latest_step():
            pass

        assert dropped == 2
        assert log == ['redo first paint', 'redo step b', 'redo second paint']
        assert manager.at_head_of_history is True

    @pytest.mark.parametrize('undone', [0, 1, 2, 3, 4, 5])
    @pytest.mark.parametrize('forgotten', [set(), {'step a'}, {'step b', 'step c'}])
    def test_each_timeline_names_one_editor_entry_per_editor_step(self, undone, forgotten):
        """The invariant: a timeline's editor entries count its stack's steps, at every point."""
        from bitmappy.history.undo_redo import EDITOR_STACK

        log: list[str] = []
        manager = self._interleaved(log)
        for _ in range(undone):
            manager.undo_latest_step()

        manager.forget_editor_steps(matching=lambda step: step.description in forgotten)

        assert manager.undo_timeline.count(EDITOR_STACK) == len(manager.undo_stack)
        assert manager.redo_timeline.count(EDITOR_STACK) == len(manager.redo_stack)
        remaining = {step.description for step in [*manager.undo_stack, *manager.redo_stack]}
        assert remaining == {'step a', 'step b', 'step c'} - forgotten


class TestADroppedStepIsToldAndTheHistoryBehindItIsReached:
    """What the timelines hold after a failure, steps before and after the failed one."""

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo frame command for idle[0]'
    )
    def test_the_step_before_a_failed_undo_is_the_next_undo_whichever_stack_holds_it(self):
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.push_frame_command('idle', 0, _Recorded('older paint', log))
        manager.push_command(_Recorded('editor step', log))
        manager.push_frame_command('idle', 0, _FailingCommand(raises=False))

        assert not manager.undo_latest_step()
        assert manager.undo_latest_step()
        assert manager.undo_latest_step()

        assert log == ['undo editor step', 'undo older paint']
        assert not manager.undo_latest_step()

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to redo: broken')
    def test_a_failed_redo_drops_the_steps_undone_before_it_and_counts_them(self):
        """Steps redone after it rest on a result it never brought back: they go with it."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.push_command(_FailsToRedo('broken', log))
        manager.push_command(_Recorded('later editor step', log))
        manager.push_frame_command('idle', 0, _Recorded('later paint', log))
        for _ in range(3):
            assert manager.undo_latest_step()

        assert not manager.redo_latest_step()

        assert manager.dropped_step == DroppedStep(
            action='redo',
            description='broken',
            redo_steps_dropped=('later editor step', 'later paint'),
        )
        assert manager.redo_timeline == []
        assert manager.redo_stack == []
        assert not any(manager.frame_redo_stacks.values())
        assert not manager.redo_latest_step()

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
    )
    def test_steps_undone_before_a_failed_undo_can_still_be_redone(self):
        """They were made after the failed step, on the state it still has: redo is sound."""
        log: list[str] = []
        manager = _following({'idle': [_Frame()]})
        manager.push_command(_FailingCommand(raises=False))
        manager.push_command(_Recorded('later step', log))
        assert manager.undo_latest_step()

        assert not manager.undo_latest_step()
        assert manager.redo_latest_step()

        assert log == ['undo later step', 'redo later step']
        assert manager.undo_timeline == ['editor']

    def test_a_dropped_step_is_told_once(self):
        """The next undo or redo, whatever it does, clears what the last one dropped."""
        manager = UndoRedoManager()
        manager.dropped_step = DroppedStep(action='undo', description='old')

        assert not manager.redo_latest_step()

        assert manager.dropped_step is None


class TestAStepThatFailsIsRolledBack:
    """``guard_steps_with``: a copy before each step, put back when the step fails."""

    @staticmethod
    def _guarded(*, parts_left=(), copy_raises=False, put_back_raises=False):
        """A manager guarding its steps with a copy that records its put-backs.

        Returns:
            tuple: The manager, the list of copies taken and the list of copies put back.

        """
        taken: list[str] = []
        put_back: list[str] = []

        def copy_state():
            if copy_raises:
                msg = 'no copy'
                raise RuntimeError(msg)
            taken.append('copy')
            held = f'copy {len(taken)}'

            def put_state_back():
                if put_back_raises:
                    msg = 'cannot put back'
                    raise RuntimeError(msg)
                put_back.append(held)
                return parts_left

            return put_state_back

        manager = UndoRedoManager()
        manager.guard_steps_with(copy_state=copy_state)
        return manager, taken, put_back

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to undo')
    def test_a_failed_step_has_its_copy_put_back(self, caplog):
        manager, _, put_back = self._guarded()
        manager.push_command(_FailingCommand(raises=False))

        assert not manager.undo()

        assert put_back == ['copy 1']
        assert manager.dropped_step == DroppedStep(
            action='undo', description='failing command', rolled_back=True
        )
        assert 'what it changed was rolled back' in caplog.text

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to undo')
    def test_parts_the_put_back_leaves_make_the_roll_back_incomplete(self, caplog):
        """rolled_back is True only when everything was put back; the parts left are named."""
        manager, _, put_back = self._guarded(parts_left=('the onion skin marks',))
        manager.push_command(_FailingCommand(raises=False))

        assert not manager.undo()

        assert put_back == ['copy 1']
        assert manager.dropped_step == DroppedStep(
            action='undo',
            description='failing command',
            rolled_back=False,
            not_rolled_back=('the onion skin marks',),
        )
        assert 'NOT rolled back: the onion skin marks' in caplog.text

    def test_a_step_that_succeeds_puts_nothing_back(self):
        manager, taken, put_back = self._guarded()
        manager.push_command(_Step())

        assert manager.undo()

        assert len(taken) == 1
        assert put_back == []
        assert manager.dropped_step is None

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to undo')
    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Could not copy the state')
    def test_a_copy_that_fails_lets_the_step_run_unguarded(self):
        manager, _, put_back = self._guarded(copy_raises=True)
        manager.push_command(_FailingCommand(raises=False))

        assert not manager.undo()

        assert put_back == []
        assert manager.dropped_step == DroppedStep(action='undo', description='failing command')

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to undo')
    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Could not roll back')
    def test_a_put_back_that_raises_leaves_everything_not_rolled_back(self):
        manager, *_ = self._guarded(put_back_raises=True)
        manager.push_command(_FailingCommand(raises=False))

        assert not manager.undo()

        assert manager.dropped_step == DroppedStep(
            action='undo',
            description='failing command',
            not_rolled_back=('everything the step changed',),
        )

    @pytest.mark.parametrize(
        'step_fails',
        [
            pytest.param(
                True,
                id='fails',
                marks=pytest.mark.expected_log(
                    'ERROR', 'bitmappy.history.undo_redo', 'Failed to undo'
                ),
            ),
            pytest.param(False, id='succeeds'),
        ],
    )
    def test_the_copy_is_not_kept_after_the_step(self, step_fails):
        class HeldCopy:
            def __call__(self):
                return ()

        held = []

        def copy_state():
            held.append(weakref.ref(copy := HeldCopy()))
            return copy

        manager = UndoRedoManager()
        manager.guard_steps_with(copy_state=copy_state)
        manager.push_command(_FailingCommand(raises=False) if step_fails else _Step())

        manager.undo()
        gc.collect()

        assert len(held) == 1
        assert held[0]() is None

    def test_a_direct_undo_forgets_what_an_earlier_step_dropped(self):
        """undo() and redo() (tests only; the editor uses the latest-step calls) reset it too."""
        manager = UndoRedoManager()
        manager.dropped_step = DroppedStep(action='undo', description='old')
        manager.push_command(_Step())

        assert manager.undo()

        assert manager.dropped_step is None

    @pytest.mark.expected_log('ERROR', 'bitmappy.history.undo_redo', 'Failed to redo')
    def test_a_timeline_entry_with_no_step_names_no_step(self):
        """A timeline longer than its stacks (never made by the editor) does not break the drop."""
        manager = UndoRedoManager()
        manager.redo_stack.append(_FailingCommand(raises=False))
        manager.redo_timeline.extend(['editor', 'editor', ('idle', 0)])

        assert not manager.redo()

        assert manager.dropped_step == DroppedStep(action='redo', description='failing command')
