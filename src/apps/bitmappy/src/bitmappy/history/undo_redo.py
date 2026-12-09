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
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Mapping, Sequence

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

        # The edited sprite's frames, by animation, read when a frame's stacks are asked for
        self._frames_of: Callable[[], Mapping[str, Sequence[Hashable]]] | None = None

        # Current frame being edited — used by frame selection tracking
        self.current_frame: tuple[str, int] | None = None

        # The order of the steps on every stack: each entry names the stack holding one step
        # (EDITOR_STACK, or a frame's key), oldest first
        self.undo_timeline: list[Hashable] = []
        self.redo_timeline: list[Hashable] = []

        LOG.debug('UndoRedoManager initialized with max_history=%s', max_history)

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

    @staticmethod
    def _run_command_step(step: Callable[[], bool], action: str, command: UndoRedoCommand) -> bool:
        """Run a command's undo or execute, treating an exception as a failed step.

        Deliberately broad: an undo or redo must never crash the editor. The caller puts a
        failed command back on its stack, so one that raises is kept like one that returns
        False (BUGS.md #178 item 11: a raising frame command used to be dropped from the
        history, and a raising global one escaped to the caller and was lost).

        Args:
            step: command.undo or command.execute.
            action: 'undoing' or 'redoing', for the log.
            command: The command, for the log.

        Returns:
            The step's result, or False if it raised.

        """
        try:
            return step()
        except Exception:
            LOG.exception('Error %s %s', action, command.description)
            return False

    def undo(self) -> bool:
        """Undo the last global command.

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
                LOG.warning('Failed to undo: %s', command.description)
                # Put it back if it failed (raised or returned False): history is never lost
                self.undo_stack.append(command)

            return success
        finally:
            self.is_undoing = False

    def redo(self) -> bool:
        """Redo the last undone global command.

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
                LOG.warning('Failed to redo: %s', command.description)
                # Put it back if it failed (raised or returned False): history is never lost
                self.redo_stack.append(command)

            return success
        finally:
            self.is_redoing = False

    def undo_frame(self, animation: str, frame: int) -> bool:
        """Undo the last command for a specific frame.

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
                LOG.warning('Failed to undo frame command for %s', label)
                # Put back whether it raised or returned False (BUGS.md #178 item 11)
                self.frame_undo_stacks[frame_key].append(command)
            return success
        finally:
            self.is_undoing = False

    def redo_frame(self, animation: str, frame: int) -> bool:
        """Redo the last undone command for a specific frame.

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
                LOG.warning('Failed to redo frame command for %s', label)
                # Put back whether it raised or returned False (BUGS.md #178 item 11)
                self.frame_redo_stacks[frame_key].append(command)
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
            True if a step was undone, False when there is none or it failed (a failed step
            stays the latest, as on its own stack).

        """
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
        else:
            self.undo_timeline.append(stack_key)
        return success

    def redo_latest_step(self) -> bool:
        """Redo the step undone last, whichever stack holds it (Ctrl+Y).

        Returns:
            True if a step was redone, False when there is none or it failed.

        """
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
        else:
            self.redo_timeline.append(stack_key)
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
