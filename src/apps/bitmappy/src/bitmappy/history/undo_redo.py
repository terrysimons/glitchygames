#!/usr/bin/env python3
"""Undo/Redo Manager for Bitmappy Editor.

This module provides a comprehensive undo/redo system that works across both
canvas (pixel-level) and film strip (frame-level) operations.

Commands implement the UndoRedoCommand protocol (see commands.py) and carry
their own execute/undo logic so the manager only pushes, pops, and invokes.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Mapping, Sequence

    type StepRollback = Callable[[], Sequence[str]]

    from bitmappy.history.commands import UndoRedoCommand

LOG = logging.getLogger(__name__)


class OperationType(Enum):
    """Types of operations that can be undone/redone."""

    # Canvas operations
    CANVAS_PIXEL_CHANGE = 'canvas_pixel_change'
    CANVAS_BRUSH_STROKE = 'canvas_brush_stroke'
    CANVAS_FLOOD_FILL = 'canvas_flood_fill'
    CANVAS_COLOR_CHANGE = 'canvas_color_change'
    CANVAS_PAN = 'canvas_pan'

    # Film strip operations
    FILM_STRIP_FRAME_ADD = 'film_strip_frame_add'
    FILM_STRIP_FRAME_DELETE = 'film_strip_frame_delete'
    FILM_STRIP_FRAME_REORDER = 'film_strip_frame_reorder'
    FILM_STRIP_ANIMATION_ADD = 'film_strip_animation_add'
    FILM_STRIP_ANIMATION_DELETE = 'film_strip_animation_delete'
    FILM_STRIP_ANIMATION_RENAME = 'film_strip_animation_rename'

    # Cross-area operations
    FRAME_COPY = 'frame_copy'
    FRAME_PASTE = 'frame_paste'
    ANIMATION_COPY = 'animation_copy'
    ANIMATION_PASTE = 'animation_paste'

    # Frame selection operations
    FRAME_SELECTION = 'frame_selection'

    # Controller position operations
    CONTROLLER_POSITION_CHANGE = 'controller_position_change'
    CONTROLLER_MODE_CHANGE = 'controller_mode_change'


# ---------------------------------------------------------------------------
# UndoRedoManager
# ---------------------------------------------------------------------------


class DroppedStep(BaseModel):
    """A step that failed to be undone or redone, and so left the history.

    Attributes:
        action: Whether the step failed to be undone or redone.
        description: The step's description (what the player is told).
        redo_steps_dropped: The descriptions of the steps redone after it that went with it (a
            redo only: they were made on a result that was never brought back), in the order
            they would have been redone.
        rolled_back: Whether everything the step could change was put back: True only when the
            roll back ran and left nothing.
        not_rolled_back: The parts the roll back could not put back (it raised, or the part is
            not in the copy); what the step changed there stays.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    action: Literal['undo', 'redo']
    description: str
    # The descriptions of the steps redone after it that went with it, oldest first (a redo only)
    redo_steps_dropped: tuple[str, ...] = ()
    # Whether everything the step could change was put back (see ``guard_steps_with``)
    rolled_back: bool = False
    # The parts that could not be put back, when the roll back ran but left some (they stay as
    # the step left them)
    not_rolled_back: tuple[str, ...] = ()


# The undo timeline's entry for the editor's own stack (a frame's entry is the frame's key)
EDITOR_STACK = 'editor'


class UndoRedoManager:
    """Manages undo/redo command stacks for the Bitmappy editor.

    Commands are objects that implement the ``UndoRedoCommand`` protocol
    (``execute()`` and ``undo()`` methods).  The manager pushes and pops
    commands from the undo/redo stacks and invokes the appropriate method.

    A frame's own stacks are asked for by animation name and frame index, but belong to the
    frame: once the manager follows the edited sprite's frames (``follow_frames``), the index is
    read as the frame object there now (``_frame_key``), so inserting, deleting or moving frames,
    or renaming the animation, never hands one frame's history to another, and a deleted frame
    put back (the same object) has its history again
    (bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md). Without a sprite to
    follow, a frame's stacks are kept by (animation, index).

    The stacks are where steps are kept; the timelines are their order. Every step pushed adds
    an entry naming its stack (``EDITOR_STACK`` or a frame's key) to the undo timeline, so
    ``undo_latest_step`` undoes the latest step whichever stack holds it, and
    ``redo_latest_step`` redoes in the order steps were undone: one history, as done
    (bugs/2026-11-29-undo-jumped-back-past-later-steps-on-another-frame.md). A step pushed
    outside undo and redo starts a new history, so it clears every redo.

    A step that fails to be undone or redone (it raised or answered False) leaves the history
    (the owner, 2026-12-27; it reverses the earlier rule that history is never lost, as a failed
    step kept as the latest was retried by every later Ctrl+Z and the steps behind it could never
    be reached): it is dropped from its stack, with no redo, and ``dropped_step`` says what was
    dropped so the editor can tell the player. A failed redo also drops the steps after it that
    were undone (they rest on the result it never brought back). A step that fails
    halfway is rolled back (the owner, 2026-12-27): ``guard_steps_with`` gives the manager a copy
    and a put-back function, a copy is held while each step runs and put back if it fails, so a
    failed step changes nothing, and the next press undoes the step before it
    (bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md).
    """

    def __init__(self, max_history: int = 50) -> None:
        """Initialize the undo/redo manager.

        Args:
            max_history: Maximum number of commands to keep in history.

        """
        self.max_history = max_history

        # Global command stacks
        self.undo_stack: list[UndoRedoCommand] = []
        self.redo_stack: list[UndoRedoCommand] = []

        # Reentrancy guards
        self.is_undoing = False
        self.is_redoing = False
        self.at_head_of_history = True

        # Frame-specific command stacks for per-frame canvas edits, by frame (``_frame_key``)
        self.frame_undo_stacks: dict[Hashable, list[UndoRedoCommand]] = {}
        self.frame_redo_stacks: dict[Hashable, list[UndoRedoCommand]] = {}

        # The step that failed to be undone or redone and was dropped by the latest undo or redo
        # (None when that one dropped nothing), for the editor to tell the player
        self.dropped_step: DroppedStep | None = None
        # Copies the state a step can change, and returns what puts it back (``guard_steps_with``)
        self._copy_state: Callable[[], StepRollback] | None = None
        # Whether the latest failed step's changes were put back, and the parts that were not
        self._last_step_rolled_back = False
        self._last_step_parts_left: tuple[str, ...] = ()
        # The exception the latest command step raised (None: it answered False, or did not fail)
        self._last_step_error: Exception | None = None

        # The edited sprite's frames, by animation, read when a frame's stacks are asked for
        self._frames_of: Callable[[], Mapping[str, Sequence[Hashable]]] | None = None

        # Current frame being edited — used by frame selection tracking
        self.current_frame: tuple[str, int] | None = None

        # The order of the steps on every stack: each entry names the stack holding one step
        # (EDITOR_STACK, or a frame's key), oldest first
        self.undo_timeline: list[Hashable] = []
        self.redo_timeline: list[Hashable] = []

        LOG.debug('UndoRedoManager initialized with max_history=%s', max_history)

    # -- Rolling back a failed step ------------------------------------------

    def guard_steps_with(self, *, copy_state: Callable[[], StepRollback]) -> None:
        """Roll back a step that fails halfway (the owner, 2026-12-27).

        Before each undo or redo step runs, ``copy_state`` copies what the step can change and
        returns the function that puts that copy back (the copy and its put-back are one pair).
        If the step fails (raises or answers False), the manager calls it, so a failed step
        changes nothing. The copy is held only while the step runs. The put-back returns the
        names of the parts it could not put back (none when it put everything back); a put-back
        that raises counts as not putting back anything.

        Args:
            copy_state: Copies the state a step can change; returns the put-back function.

        """
        self._copy_state = copy_state

    # -- Frames -------------------------------------------------------------

    def follow_frames(self, *, frames: Callable[[], Mapping[str, Sequence[Hashable]]]) -> None:
        """Keep each frame's own stacks with the frame: read an index as the frame there now.

        Args:
            frames: Returns the edited sprite's frames, by animation, as they are when called
                (the live lists, so a frame inserted, deleted or moved is seen at once).

        """
        self._frames_of = frames

    def _frame_key(self, animation: str, frame: int) -> Hashable:
        """The key of a frame's own stacks: the frame object at that place, when one is there.

        Returns:
            Hashable: The frame object, or (animation, frame) without a sprite to follow or a
            frame at that place.

        """
        if self._frames_of is not None:
            frames = self._frames_of().get(animation)
            if frames is not None and 0 <= frame < len(frames):
                return frames[frame]
        return (animation, frame)

    # -- Query methods ------------------------------------------------------

    def can_undo(self) -> bool:
        """Check if undo is available.

        Returns:
            True if undo is available, False otherwise.

        """
        return len(self.undo_stack) > 0 and not self.is_undoing

    def can_redo(self) -> bool:
        """Check if redo is available.

        Returns:
            True if redo is available, False otherwise.

        """
        return len(self.redo_stack) > 0 and not self.is_redoing

    def can_undo_frame(self, animation: str, frame: int) -> bool:
        """Check if undo is available for a specific frame.

        Args:
            animation: Name of the animation.
            frame: Frame index.

        Returns:
            True if undo is available for this frame, False otherwise.

        """
        frame_key = self._frame_key(animation, frame)
        return (
            frame_key in self.frame_undo_stacks
            and len(self.frame_undo_stacks[frame_key]) > 0
            and not self.is_undoing
        )

    def can_redo_frame(self, animation: str, frame: int) -> bool:
        """Check if redo is available for a specific frame.

        Args:
            animation: Name of the animation.
            frame: Frame index.

        Returns:
            True if redo is available for this frame, False otherwise.

        """
        frame_key = self._frame_key(animation, frame)
        return (
            frame_key in self.frame_redo_stacks
            and len(self.frame_redo_stacks[frame_key]) > 0
            and not self.is_redoing
        )

    def get_undo_description(self) -> str | None:
        """Get description of the next undo operation.

        Returns:
            Description string, or None if nothing to undo.

        """
        if not self.can_undo():
            return None
        return self.undo_stack[-1].description

    def get_redo_description(self) -> str | None:
        """Get description of the next redo operation.

        Returns:
            Description string, or None if nothing to redo.

        """
        if not self.can_redo():
            return None
        return self.redo_stack[-1].description

    def set_current_frame(self, animation: str, frame: int) -> None:
        """Set the current frame being edited.

        Args:
            animation: Name of the animation.
            frame: Frame index.

        """
        self.current_frame = (animation, frame)
        LOG.debug('Current frame set to: %s[%s]', animation, frame)

    # -- Push commands onto stacks ------------------------------------------

    def push_command(self, command: UndoRedoCommand) -> None:
        """Push a command onto the global undo stack.

        This clears the redo stack (standard undo/redo branching semantics).

        Args:
            command: The command to push.

        """
        if self.is_undoing or self.is_redoing:
            LOG.debug('Skipping command push during undo/redo')
            return

        # A new step starts a new history: nothing undone can be redone (standard branching)
        self._clear_every_redo()

        self.undo_stack.append(command)
        self.undo_timeline.append(EDITOR_STACK)

        # Maintain history limit
        if len(self.undo_stack) > self.max_history:
            removed = self.undo_stack.pop(0)
            self._forget_oldest_entry(EDITOR_STACK)
            LOG.debug('Removed oldest command: %s', removed.description)

        self.at_head_of_history = True
        LOG.debug(
            'Pushed command: %s (undo stack size: %s)',
            command.description,
            len(self.undo_stack),
        )

    def push_frame_command(self, animation: str, frame: int, command: UndoRedoCommand) -> None:
        """Push a command onto a frame-specific undo stack.

        Args:
            animation: Animation name.
            frame: Frame index.
            command: The command to push.

        """
        frame_key = self._frame_key(animation, frame)

        if frame_key not in self.frame_undo_stacks:
            self.frame_undo_stacks[frame_key] = []
        if frame_key not in self.frame_redo_stacks:
            self.frame_redo_stacks[frame_key] = []

        if not self.is_undoing and not self.is_redoing:
            # A new step starts a new history: nothing undone can be redone
            self._clear_every_redo()

        self.frame_undo_stacks[frame_key].append(command)
        if not self.is_undoing and not self.is_redoing:
            self.undo_timeline.append(frame_key)

        if len(self.frame_undo_stacks[frame_key]) > self.max_history:
            self.frame_undo_stacks[frame_key].pop(0)
            self._forget_oldest_entry(frame_key)

        LOG.debug('Pushed frame command for %s[%s]: %s', animation, frame, command.description)

    def _descriptions_of_the_redo_steps(self) -> tuple[str, ...]:
        """The description of every step that can be redone, in the order it would be redone.

        Returns:
            tuple[str, ...]: The descriptions.

        """
        editor_steps = iter(reversed(self.redo_stack))
        frame_steps = {key: iter(reversed(stack)) for key, stack in self.frame_redo_stacks.items()}
        descriptions: list[str] = []
        for stack_key in reversed(self.redo_timeline):
            step_source = editor_steps if stack_key == EDITOR_STACK else frame_steps.get(stack_key)
            step = next(step_source or iter(()), None)
            if step is not None:
                descriptions.append(step.description)
        return tuple(descriptions)

    def _drop_failed_step(
        self, command: UndoRedoCommand, *, action: Literal['undo', 'redo'], where: str
    ) -> None:
        """Leave a step that failed to be undone or redone out of the history, and say so.

        The step is already off its stack. A failed redo also drops every step undone (they were
        made on the result the failed step never brought back). Every dropped step is logged at
        ERROR, whatever the log level setting, with the exception when the step raised.

        Args:
            command: The failed step.
            action: Whether it failed to be undone or redone.
            where: How the log names where the step was kept ('' for the editor's stack).

        """
        redo_steps_dropped: tuple[str, ...] = ()
        if action == 'redo':
            redo_steps_dropped = self._descriptions_of_the_redo_steps()
            self._clear_every_redo()
            self.at_head_of_history = True
        self.dropped_step = DroppedStep(
            action=action,
            description=command.description,
            redo_steps_dropped=redo_steps_dropped,
            rolled_back=self._last_step_rolled_back,
            not_rolled_back=self._last_step_parts_left,
        )
        error = self._last_step_error
        parts_left = ', '.join(self._last_step_parts_left) or 'everything it changed'
        not_rolled_back = f'NOT rolled back: {parts_left}'
        LOG.error(
            'Failed to %s%s: %s (the step is dropped from the history; %s; %s; %s)',
            action,
            where,
            command.description,
            f'it raised {error!r}' if error is not None else 'it answered False',
            'what it changed was rolled back' if self._last_step_rolled_back else not_rolled_back,
            f'also dropped, undone after it: {", ".join(redo_steps_dropped)}'
            if redo_steps_dropped
            else 'no other step dropped',
            exc_info=error,
        )

    def _run_command_step(
        self, step: Callable[[], bool], action: str, command: UndoRedoCommand
    ) -> bool:
        """Run a command's undo or execute, treating an exception as a failed step.

        Deliberately broad: an undo or redo must never crash the editor. The caller drops a
        failed command from the history, so one that raises is dropped like one that returns
        False (BUGS.md #178 item 11: a raising global command used to escape to the caller and
        was lost without the editor knowing; the owner, 2026-12-27: a failed step is dropped).

        Args:
            step: command.undo or command.execute.
            action: 'undoing' or 'redoing', for the log.
            command: The command, for the log.

        Returns:
            The step's result, or False if it raised.

        """
        # Whatever an earlier step dropped was told then (a direct undo or redo resets it here)
        self.dropped_step = None
        self._last_step_error = None
        self._last_step_rolled_back = False
        self._last_step_parts_left = ()
        held_copy = self._hold_copy_of_state(command)
        try:
            succeeded = step()
        except Exception as error:
            LOG.exception('Error %s %s', action, command.description)
            self._last_step_error = error
            succeeded = False
        if not succeeded and held_copy is not None:
            self._roll_back(held_copy, command)
        return succeeded

    def _hold_copy_of_state(self, command: UndoRedoCommand) -> StepRollback | None:
        """Copy the state the step about to run can change, when a guard is set.

        Returns:
            StepRollback | None: What puts the copy back, or None without a guard or when the
            copy failed (logged: the step then runs without a roll back).

        """
        if self._copy_state is None:
            return None
        try:
            return self._copy_state()
        except Exception:
            LOG.exception(
                'Could not copy the state before %s: it runs unguarded', command.description
            )
            return None

    def _roll_back(self, put_back: StepRollback, command: UndoRedoCommand) -> None:
        """Put the copy back after a failed step, and note what could not be put back."""
        try:
            parts_left = tuple(put_back())
        except Exception:
            LOG.exception('Could not roll back %s: it stays half applied', command.description)
            parts_left = ('everything the step changed',)
        self._last_step_parts_left = parts_left
        self._last_step_rolled_back = not parts_left

    def undo(self) -> bool:
        """Undo the last global command.

        The editor never calls this: it goes through ``undo_latest_step`` and ``redo_latest_step``,
        which keep the timelines. A direct call (tests only) leaves the timelines alone, so a
        step it moves or drops leaves its timeline entry as it was.

        Returns:
            True if undo was successful, False otherwise.

        """
        if not self.can_undo():
            LOG.debug('Cannot undo: no commands available')
            return False

        self.is_undoing = True
        try:
            command = self.undo_stack.pop()
            LOG.debug('Undoing: %s', command.description)

            success = self._run_command_step(command.undo, 'undoing', command)

            if success:
                self.redo_stack.append(command)
                self.at_head_of_history = False
                LOG.debug('Successfully undone: %s', command.description)
            else:
                # A step that failed (raised or returned False) leaves the history, or every
                # later undo would retry it and the steps behind it could never be reached
                self._drop_failed_step(command, action='undo', where='')

            return success
        finally:
            self.is_undoing = False

    def redo(self) -> bool:
        """Redo the last undone global command.

        The editor never calls this: it goes through ``undo_latest_step`` and ``redo_latest_step``,
        which keep the timelines. A direct call (tests only) leaves the timelines alone, so a
        step it moves or drops leaves its timeline entry as it was.

        Returns:
            True if redo was successful, False otherwise.

        """
        if not self.can_redo():
            LOG.debug('Cannot redo: no commands available')
            return False

        self.is_redoing = True
        try:
            command = self.redo_stack.pop()
            LOG.debug('Redoing: %s', command.description)

            success = self._run_command_step(command.execute, 'redoing', command)

            if success:
                self.undo_stack.append(command)
                if not self.redo_stack:
                    self.at_head_of_history = True
                LOG.debug('Successfully redone: %s', command.description)
            else:
                self._drop_failed_step(command, action='redo', where='')

            return success
        finally:
            self.is_redoing = False

    def undo_frame(self, animation: str, frame: int) -> bool:
        """Undo the last command for a specific frame.

        The editor never calls this: it goes through ``undo_latest_step`` and ``redo_latest_step``,
        which keep the timelines. A direct call (tests only) leaves the timelines alone, so a
        step it moves or drops leaves its timeline entry as it was.

        Args:
            animation: Name of the animation.
            frame: Frame index.

        Returns:
            True if undo was successful, False otherwise.

        """
        return self._undo_on_frame(self._frame_key(animation, frame), label=f'{animation}[{frame}]')

    def _undo_on_frame(self, frame_key: Hashable, *, label: str) -> bool:
        """Undo the last command on one frame's stack.

        Args:
            frame_key: The frame's key (``_frame_key``).
            label: How the log names the frame.

        Returns:
            True if undo was successful, False otherwise.

        """
        if not self.frame_undo_stacks.get(frame_key):
            LOG.debug('No undo commands available for %s', label)
            return False

        if self.is_undoing or self.is_redoing:
            LOG.debug('Already in undo/redo operation')
            return False

        command = self.frame_undo_stacks[frame_key].pop()
        self.is_undoing = True
        try:
            success = self._run_command_step(command.undo, 'undoing', command)
            if success:
                self.frame_redo_stacks.setdefault(frame_key, []).append(command)
                LOG.debug('Undid frame command for %s: %s', label, command.description)
            else:
                self._drop_failed_step(command, action='undo', where=f' frame command for {label}')
            return success
        finally:
            self.is_undoing = False

    def redo_frame(self, animation: str, frame: int) -> bool:
        """Redo the last undone command for a specific frame.

        The editor never calls this: it goes through ``undo_latest_step`` and ``redo_latest_step``,
        which keep the timelines. A direct call (tests only) leaves the timelines alone, so a
        step it moves or drops leaves its timeline entry as it was.

        Args:
            animation: Name of the animation.
            frame: Frame index.

        Returns:
            True if redo was successful, False otherwise.

        """
        return self._redo_on_frame(self._frame_key(animation, frame), label=f'{animation}[{frame}]')

    def _redo_on_frame(self, frame_key: Hashable, *, label: str) -> bool:
        """Redo the last undone command on one frame's stack.

        Args:
            frame_key: The frame's key (``_frame_key``).
            label: How the log names the frame.

        Returns:
            True if redo was successful, False otherwise.

        """
        if not self.frame_redo_stacks.get(frame_key):
            LOG.debug('No redo commands available for %s', label)
            return False

        if self.is_undoing or self.is_redoing:
            LOG.debug('Already in undo/redo operation')
            return False

        command = self.frame_redo_stacks[frame_key].pop()
        self.is_redoing = True
        try:
            success = self._run_command_step(command.execute, 'redoing', command)
            if success:
                self.frame_undo_stacks.setdefault(frame_key, []).append(command)
                LOG.debug('Redid frame command for %s: %s', label, command.description)
            else:
                self._drop_failed_step(command, action='redo', where=f' frame command for {label}')
            return success
        finally:
            self.is_redoing = False

    # -- One timeline --------------------------------------------------------

    def _clear_every_redo(self) -> None:
        """Forget every step undone: the editor's, every frame's, and their order."""
        if self.redo_stack:
            LOG.debug('Clearing %s redo commands', len(self.redo_stack))
        self.redo_stack.clear()
        for stack in self.frame_redo_stacks.values():
            stack.clear()
        self.redo_timeline.clear()

    def _label_of(self, frame_key: Hashable) -> str:
        """Name a frame's stack for the log: where the frame is now, as animation[index].

        Returns:
            str: The name (the key itself, for a frame no longer in the sprite or not followed).

        """
        if self._frames_of is not None:
            for animation, frames in self._frames_of().items():
                for index, frame in enumerate(frames):
                    if frame is frame_key:
                        return f'{animation}[{index}]'
        return str(frame_key)

    def _forget_oldest_entry(self, stack_key: Hashable) -> None:
        """Drop the oldest timeline entry for a stack whose oldest step was just dropped."""
        if stack_key in self.undo_timeline:
            self.undo_timeline.remove(stack_key)

    def undo_latest_step(self) -> bool:
        """Undo the latest step, whichever stack holds it (Ctrl+Z).

        Returns:
            True if a step was undone, False when there is none or it failed (a failed step is
            dropped from the history, and ``dropped_step`` names it).

        """
        self.dropped_step = None
        if not self.undo_timeline or self.is_undoing or self.is_redoing:
            return False
        stack_key = self.undo_timeline.pop()
        success = (
            self.undo()
            if stack_key == EDITOR_STACK
            else self._undo_on_frame(stack_key, label=self._label_of(stack_key))
        )
        if success:
            self.redo_timeline.append(stack_key)
        return success

    def redo_latest_step(self) -> bool:
        """Redo the step undone last, whichever stack holds it (Ctrl+Y).

        Returns:
            True if a step was redone, False when there is none or it failed (a failed step is
            dropped from the history with the steps after it, and ``dropped_step`` names it).

        """
        self.dropped_step = None
        if not self.redo_timeline or self.is_undoing or self.is_redoing:
            return False
        stack_key = self.redo_timeline.pop()
        success = (
            self.redo()
            if stack_key == EDITOR_STACK
            else self._redo_on_frame(stack_key, label=self._label_of(stack_key))
        )
        if success:
            self.undo_timeline.append(stack_key)
        return success

    # -- History management -------------------------------------------------

    def forget_editor_steps(self, *, matching: Callable[[UndoRedoCommand], bool]) -> int:
        """Drop every step on the editor's stacks (undo and redo) that ``matching`` picks.

        Each dropped step's timeline entry goes with it, so the timelines still name one
        ``EDITOR_STACK`` entry per editor step, in order: the n-th editor entry of a timeline
        is the n-th step of its stack. Used when a controller's slot is freed, so a pad that
        takes the slot never undoes or redoes the departed pad's steps (the owner, 2026-12-07).

        Args:
            matching: Returns True for a step to drop.

        Returns:
            int: The number of steps dropped.

        """
        dropped = self._forget_matching_steps(
            stack=self.undo_stack, timeline=self.undo_timeline, matching=matching
        )
        dropped += self._forget_matching_steps(
            stack=self.redo_stack, timeline=self.redo_timeline, matching=matching
        )
        if not self.redo_stack:
            self.at_head_of_history = True
        if dropped:
            LOG.debug('Forgot %s editor steps', dropped)
        return dropped

    @staticmethod
    def _forget_matching_steps(
        *,
        stack: list[UndoRedoCommand],
        timeline: list[Hashable],
        matching: Callable[[UndoRedoCommand], bool],
    ) -> int:
        """Drop a stack's matching steps and their editor entries in its timeline, in place.

        Returns:
            int: The number of steps dropped.

        """
        dropped_positions = {position for position, step in enumerate(stack) if matching(step)}
        if not dropped_positions:
            return 0
        kept_timeline: list[Hashable] = []
        editor_position = 0
        for entry in timeline:
            if entry == EDITOR_STACK:
                is_dropped = editor_position in dropped_positions
                editor_position += 1
                if is_dropped:
                    continue
            kept_timeline.append(entry)
        timeline[:] = kept_timeline
        stack[:] = [
            step for position, step in enumerate(stack) if position not in dropped_positions
        ]
        return len(dropped_positions)

    def clear_history(self) -> None:
        """Clear all undo/redo history: the global stacks and every frame's stacks.

        A frame's stacks kept past a new sprite would be undone (or redone) into a later sprite
        with the same names, when they were kept by animation name and frame index
        (BUGS.md #150), and a frame no longer in the sprite has nothing left to undo. The current
        frame is kept: it is where the editor is, not a step, and
        the next frame selection records it as the frame to go back to.
        """
        LOG.debug('Clearing undo/redo history')
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.frame_undo_stacks.clear()
        self.frame_redo_stacks.clear()
        self.undo_timeline.clear()
        self.redo_timeline.clear()
        self.at_head_of_history = True
