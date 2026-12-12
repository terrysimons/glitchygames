#!/usr/bin/env python3
"""Undo and redo, as someone using the editor sees them, in the running editor.

Each scenario is a list of actions done with the mouse (paint, drag, add a frame, click a frame,
add an animation). After every action the editor's state is recorded: every frame's pixels and
the selection. Then Ctrl+Z, once per action, must step back through those states in reverse,
and Ctrl+Y, once per action, forward again. One more Ctrl+Z at the start, or Ctrl+Y at the end,
changes nothing. A frame's own history is undone on that frame before the editor's own steps
(bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md), so this checks that the two
histories together still read as one sequence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

# Colors to paint with: none is the blank canvas's
RED = (200, 20, 20)
GREEN = (20, 200, 20)
BLUE = (20, 20, 200)
GRAY = (90, 90, 90)
FIRST_ANIMATION = 'strip_1'


class Action(NamedTuple):
    """One thing done with the mouse, and how a failure names it."""

    description: str
    do: Callable[[UndoingEditor], None]


def _undo_and_redo_walk(actions: Sequence[Action]) -> None:
    """Do the actions in a running editor, then check undo and redo walk their states."""
    with running_editor_manager() as manager:
        editor = UndoingEditor(manager)
        editor.settle()
        states = [editor.state()]
        for action in actions:
            action.do(editor)
            states.append(editor.state())
            assert states[-1] != states[-2], f'{action.description} changed nothing'

        for steps_back in range(1, len(actions) + 1):
            editor.press_with_control(pygame.K_z)
            undone = actions[-steps_back].description
            assert editor.state() == states[-1 - steps_back], f'undo {steps_back} ({undone})'
        steps_left = editor.undo_steps()
        editor.press_with_control(pygame.K_z)
        assert editor.state() == states[0], 'an undo past the start changed the editor'
        assert editor.undo_steps() == steps_left

        for steps_forward in range(1, len(actions) + 1):
            editor.press_with_control(pygame.K_y)
            redone = actions[steps_forward - 1].description
            assert editor.state() == states[steps_forward], f'redo {steps_forward} ({redone})'
        editor.press_with_control(pygame.K_y)
        assert editor.state() == states[-1], 'a redo past the end changed the editor'


def paint(*, x: int, y: int, color: tuple[int, int, int]) -> Action:
    """Return the action of painting one pixel of the frame on the canvas.

    Returns:
        The action.

    """
    return Action(f'paint ({x}, {y})', lambda editor: editor.paint(x=x, y=y, color=color))


def drag(pixels: list[tuple[int, int]], *, color: tuple[int, int, int]) -> Action:
    """Return the action of painting a stroke over pixels with one mouse drag.

    Returns:
        The action.

    """
    return Action(f'drag over {pixels}', lambda editor: editor.drag(pixels, color=color))


def add_frame(animation: str = FIRST_ANIMATION) -> Action:
    """Return the action of adding a frame with a film strip's frame tab (it selects it).

    Returns:
        The action.

    """
    return Action(
        f'add a frame to {animation}',
        lambda editor: editor.click_tab(animation=animation, tab_class_name='FilmTabWidget'),
    )


def _click_another_frame(editor: UndoingEditor) -> None:
    """Click the thumbnail of a frame other than the selected one, in the same animation."""
    animation, selected = editor.scene.selected_animation, editor.scene.selected_frame
    editor.click_frame(animation=animation, frame=1 if selected == 0 else 0)


CLICK_ANOTHER_FRAME = Action('click another frame', _click_another_frame)
ADD_ANIMATION = Action(
    'add an animation',
    lambda editor: editor.click_tab(animation=FIRST_ANIMATION, tab_class_name='FilmStripTab'),
)


class TestUndoAndRedoWalkBackAndForth:
    """Undo steps back through what was done, one action at a time, and redo steps forward."""

    @staticmethod
    @pytest.mark.draws_frames
    def test_single_pixel_edits():
        """Five pixels painted: five undos clear them in turn, five redos paint them again."""
        _undo_and_redo_walk([
            paint(x=index, y=index, color=(40 * index + 20, 30, 30)) for index in range(5)
        ])

    @staticmethod
    @pytest.mark.draws_frames
    def test_single_pixel_edits_and_drags():
        """Each drag is one step among the clicks, undone and redone whole."""
        _undo_and_redo_walk([
            *[paint(x=index, y=0, color=RED) for index in range(5)],
            drag([(10, 10), (11, 10), (12, 10)], color=GREEN),
            drag([(20, 5), (20, 6), (20, 7)], color=BLUE),
        ])

    @staticmethod
    @pytest.mark.draws_frames
    def test_edits_across_frames():
        """Frames added and painted, and another frame clicked and painted again."""
        _undo_and_redo_walk([
            paint(x=1, y=1, color=RED),
            add_frame(),
            paint(x=2, y=2, color=GREEN),
            add_frame(),
            paint(x=3, y=3, color=BLUE),
            CLICK_ANOTHER_FRAME,
            paint(x=4, y=4, color=GRAY),
        ])

    @staticmethod
    @pytest.mark.draws_frames
    def test_edits_across_animations():
        """A second animation added and painted, after edits on the first."""
        _undo_and_redo_walk([
            paint(x=1, y=1, color=RED),
            add_frame(),
            paint(x=2, y=2, color=GREEN),
            ADD_ANIMATION,
            paint(x=5, y=5, color=BLUE),
        ])

    @staticmethod
    @pytest.mark.draws_frames
    def test_more_undos_and_redos_than_steps():
        """Three edits: extra undos at the start and extra redos at the end change nothing."""
        _undo_and_redo_walk([paint(x=index, y=2, color=RED) for index in range(3)])

    @staticmethod
    @pytest.mark.draws_frames
    def test_mixed_actions_undo_in_reverse_order():
        """Paints, a frame added, frames clicked: undone last first, redone first first."""
        _undo_and_redo_walk([
            paint(x=1, y=1, color=RED),
            add_frame(),
            CLICK_ANOTHER_FRAME,
            paint(x=2, y=2, color=GREEN),
            CLICK_ANOTHER_FRAME,
            paint(x=3, y=3, color=BLUE),
        ])
