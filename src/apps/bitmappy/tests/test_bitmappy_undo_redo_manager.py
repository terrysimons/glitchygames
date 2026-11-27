#!/usr/bin/env python3
"""Tests for the core UndoRedoManager functionality."""

import pytest

from bitmappy.history.undo_redo import OperationType, UndoRedoManager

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
        frame_redo = FrameCommand('frame redo')
        manager.push_frame_command('walk', 0, FrameCommand('frame stroke'))
        manager.frame_redo_stacks['walk', 0].append(frame_redo)

        class PushesFrameCommandOnUndo(FrameCommand):
            """A global command whose undo records a frame command, as nested edits do."""

            def undo(self):
                manager.push_frame_command('walk', 0, FrameCommand('pushed during undo'))
                return True

        manager.push_command(PushesFrameCommandOnUndo('global stroke'))

        assert manager.undo() is True
        assert manager.frame_redo_stacks['walk', 0] == [frame_redo]
        assert [command.description for command in manager.frame_undo_stacks['walk', 0]] == [
            'frame stroke',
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


class TestFailedCommandsStayInTheHistory:
    """A command that fails its undo or redo is put back, raised or not (BUGS.md #178.11)."""

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
    )
    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.undo_redo', 'Failed to redo: failing command'
    )
    @pytest.mark.parametrize('raises', RAISES_OR_RETURNS_FALSE)
    def test_a_failed_global_undo_and_redo_keep_the_command(self, raises):
        manager = UndoRedoManager()
        command = _FailingCommand(raises=raises)
        manager.push_command(command)

        assert manager.undo() is False
        assert manager.undo_stack == [command]
        assert not manager.is_undoing

        manager.undo_stack.clear()
        manager.redo_stack.append(command)
        assert manager.redo() is False
        assert manager.redo_stack == [command]
        assert not manager.is_redoing

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.undo_redo', 'Failed to undo frame command for idle[0]'
    )
    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.undo_redo', 'Failed to redo frame command for idle[0]'
    )
    @pytest.mark.parametrize('raises', RAISES_OR_RETURNS_FALSE)
    def test_a_failed_frame_undo_and_redo_keep_the_command(self, raises):
        manager = UndoRedoManager()
        command = _FailingCommand(raises=raises)
        manager.push_frame_command('idle', 0, command)

        assert manager.undo_frame('idle', 0) is False
        assert manager.frame_undo_stacks['idle', 0] == [command]

        manager.frame_undo_stacks['idle', 0].clear()
        manager.frame_redo_stacks['idle', 0].append(command)
        assert manager.redo_frame('idle', 0) is False
        assert manager.frame_redo_stacks['idle', 0] == [command]
        assert not (manager.is_undoing or manager.is_redoing)

    @pytest.mark.expected_log(
        'ERROR', 'bitmappy.history.undo_redo', 'Error undoing failing command'
    )
    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.undo_redo', 'Failed to undo: failing command'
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
