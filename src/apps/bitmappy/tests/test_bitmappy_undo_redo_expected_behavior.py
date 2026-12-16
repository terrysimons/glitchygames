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

import hashlib
import json
import random
import secrets
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager

from glitchygames.checks import required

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


# ---------------------------------------------------------------------------
# Seeded random walks: any step, then undo, equals the state before; redo equals the state after
# ---------------------------------------------------------------------------
#
# The invariant that catches the class "an action leaves one part of the editor out of step with
# the rest" (bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md and
# bugs/2026-12-16-pasting-a-frame-left-its-film-strip-picture-stale.md): after every step the
# editor's state is recorded in every place the player sees or saves it (the sprite, each film
# strip's frames, the saved file, the canvas and the film strip thumbnails on the screen); then
# Ctrl+Z, once per step, must give each earlier state back, and Ctrl+Y each later one.
#
# Each run draws a fresh seed and runs every seed saved in fixtures/regressed_seeds/
# undo_redo_walk.json (a list of integers; a missing file means no saved seeds). A failure names
# its seed: add it to that file.

# One action's sub-step: what the player does, and the call that does it
WalkStep = tuple[str, 'Callable[[], None]']
WALK_STEPS = 12
SAVED_SEEDS_FILE = Path(__file__).parent / 'fixtures' / 'regressed_seeds' / 'undo_redo_walk.json'
FRESH_SEED = 'fresh'


def _saved_walk_seeds() -> list[int]:
    if not SAVED_SEEDS_FILE.exists():
        return []
    return list(json.loads(SAVED_SEEDS_FILE.read_text()))


def _digest(value: object) -> str:
    return hashlib.sha256(repr(value).encode()).hexdigest()[:12]


class _WalkingEditor(UndoingEditor):
    """The undoing editor that records everything a step can change, and takes random steps."""

    # Where the saved file of each recorded state is written
    files_directory: Path

    def strip_sprite(self, animation: str):
        """The film strip sprite kept under the animation's name.

        A strip the editor is not on may have no current animation of its own, which the base
        class finds strips by.

        Returns:
            The film strip sprite.

        """
        return self.scene.film_strip_sprites[animation]

    def visible_strips(self) -> list[str]:
        """The animations whose film strips are on the screen now.

        Returns:
            list[str]: Their names.

        """
        return [
            name
            for name, sprite in self.scene.film_strip_sprites.items()
            if sprite.visible and name in self.scene.canvas.animated_sprite.animation_data
        ]

    def record(self) -> dict[str, Any]:
        """Everything the player sees or saves: the sprite, the strips, the file and the screen.

        Returns:
            dict[str, Any]: Each place's state, by name; two recordings are equal when the
            editor is where it was.

        """
        # The mouse rests off every widget, so no thumbnail is drawn hovered
        self.run_frame(
            pygame.event.Event(pygame.MOUSEMOTION, pos=(1, 1), rel=(0, 0), buttons=(0, 0, 0))
        )
        self.settle()
        sprite = self.scene.canvas.animated_sprite
        sprite_frames = {
            name: [
                (_digest(frame.get_pixel_data()), frame.duration, frame.has_explicit_hitbox)
                for frame in frames
            ]
            for name, frames in sprite.animation_data.items()
        }
        strip_frames = {}
        for name, strip_sprite in self.scene.film_strip_sprites.items():
            strip_list = strip_sprite.film_strip_widget.animated_sprite.animation_data.get(name)
            # One list: the strip shows the sprite's frames, never a copy of them
            strip_frames[name] = (
                strip_list is sprite.animation_data.get(name),
                _digest(strip_list),
            )
        saved_path = self.files_directory / 'saved.toml'
        self.scene.canvas.on_save_file_event(str(saved_path))
        saved_text = saved_path.read_text()
        assert tomllib.loads(saved_text)
        screen = required(pygame.display.get_surface(), what='the display surface')
        thumbnails = {}
        for name in self.visible_strips():
            strip_sprite = self.scene.film_strip_sprites[name]
            for (animation, index), rect in strip_sprite.film_strip_widget.frame_layouts.items():
                if animation == name:
                    area = rect.move(strip_sprite.rect.topleft).clip(screen.get_rect())
                    thumbnails[name, index] = _digest(
                        pygame.image.tobytes(screen.subsurface(area), 'RGB')
                    )
        return {
            'sprite': sprite_frames,
            'order': list(sprite.animation_data),
            'strips': strip_frames,
            'saved': saved_text,
            'selected': (self.scene.selected_animation, self.scene.selected_frame),
            'canvas': self.canvas_screen_digest(),
            'thumbnails': thumbnails,
        }

    def take_random_step(self, chooser: random.Random) -> list[WalkStep]:
        """Choose what to do next: one action, as the sub-steps (clicks, the action) it takes.

        Returns:
            list[WalkStep]: Each sub-step's description and what runs it.

        """
        sprite = self.scene.canvas.animated_sprite
        animation = chooser.choice(self.visible_strips())
        # A frame whose thumbnail is on the strip now (a long strip shows some of its frames)
        frame = chooser.choice(self._shown_frames(animation))
        kinds = ['select', 'paint', 'paint', 'add_frame', 'add_frame', 'add_animation', 'rename']
        kinds.append('copy_paste')
        if len(sprite.animation_data[animation]) > 1:
            kinds.append('delete_frame')
        if len(sprite.animation_data) > 1:
            kinds.append('delete_animation')
        kind = chooser.choice(kinds)
        # A strip the editor is not on may have lost its tabs (a to-do in plans/future-work.md:
        # strips blanked by a selection change); the player selects it first, a step here too
        if kind in {'add_frame', 'add_animation'} and not self._has_tabs(animation):
            kind = 'select'
        select = self._select_step(animation, frame)
        if kind == 'paint':
            return [self._paint_step(chooser)]
        if kind == 'copy_paste':
            return [select, *self._copy_and_paste_steps(chooser)]
        if kind == 'rename':
            new_name = f'renamed_{chooser.randrange(10**6)}'
            return [(f'rename {animation}', lambda: self._rename(animation, new_name))]
        steps_by_kind: dict[str, list[WalkStep]] = {
            'select': [select],
            'add_frame': [
                select,
                self._click_tab_step('add a frame to', animation, 'FilmTabWidget'),
            ],
            'add_animation': [
                self._click_tab_step('add an animation after', animation, 'FilmStripTab')
            ],
            'delete_frame': [
                select,
                (f'delete {animation}[{frame}]', lambda: self._delete_frame(animation, frame)),
            ],
            'delete_animation': [
                (f'delete {animation}', lambda: self._delete_animation(animation))
            ],
        }
        return steps_by_kind[kind]

    def _select_step(self, animation: str, frame: int) -> WalkStep:
        return (
            f'select {animation}[{frame}]',
            lambda: self.click_frame(animation=animation, frame=frame),
        )

    def _click_tab_step(self, verb: str, animation: str, tab_class_name: str) -> WalkStep:
        return (
            f'{verb} {animation}',
            lambda: self.click_tab(animation=animation, tab_class_name=tab_class_name),
        )

    def _paint_step(self, chooser: random.Random) -> WalkStep:
        x, y = chooser.randrange(32), chooser.randrange(32)
        color = (chooser.randrange(256), chooser.randrange(256), chooser.randrange(256))
        return (f'paint ({x}, {y})', lambda: self.paint(x=x, y=y, color=color))

    def _copy_and_paste_steps(self, chooser: random.Random) -> list[WalkStep]:
        """Copy the selected frame, select another (or it) and paste: the steps after the select."""
        target_animation = chooser.choice(self.visible_strips())
        target_frame = chooser.choice(self._shown_frames(target_animation))
        return [
            ('copy', lambda: self.press_with_control(pygame.K_c)),
            self._select_step(target_animation, target_frame),
            (
                f'paste into {target_animation}[{target_frame}]',
                lambda: self.press_with_control(pygame.K_v),
            ),
        ]

    def _has_tabs(self, animation: str) -> bool:
        """Whether the animation's strip has its insert tabs (its add-frame and add-animation tabs).

        Returns:
            bool: True when it does.

        """
        return bool(self.strip_sprite(animation).film_strip_widget.film_tabs)

    def _shown_frames(self, animation: str) -> list[int]:
        """The frames whose thumbnails are on the animation's strip now (a long strip shows some).

        Returns:
            list[int]: Their indexes, in order.

        """
        return sorted(
            index
            for (name, index) in self.strip_sprite(animation).film_strip_widget.frame_layouts
            if name == animation
        )

    def _rename(self, animation: str, new_name: str) -> None:
        self.scene.film_strip_coordinator.on_animation_rename(animation, new_name)
        self.settle()

    def _delete_frame(self, animation: str, frame: int) -> None:
        # What the delete confirmation dialog calls when the user confirms
        self.strip_sprite(animation).film_strip_widget._remove_frame(animation, frame)
        self.settle()

    def _delete_animation(self, animation: str) -> None:
        # What the delete confirmation dialog calls when the user confirms
        self.scene.film_strip_coordinator.delete_animation(animation, confirmed=True)
        self.settle()


def _agree(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    """Whether two recordings are one state: every place equal, thumbnails where both show them.

    An undo or redo scrolls the strips only when the canvas's animation changes (the owner,
    2026-12-08), so which thumbnails are on the screen is the view's, not the state's.
    """
    return not _first_difference(expected, actual)


def _first_difference(expected: dict[str, Any], actual: dict[str, Any]) -> str:
    differences = []
    for key, value in expected.items():
        if key == 'thumbnails':
            shown_in_both = value.keys() & actual[key].keys()
            if any(value[place] != actual[key][place] for place in shown_in_both):
                differences.append(f'thumbnails: {value!r} != {actual[key]!r}')
        elif value != actual[key]:
            differences.append(f'{key}: {value!r} != {actual[key]!r}')
    return '; '.join(differences)


def _walk_and_undo_and_redo(*, seed: int, files_directory: Path) -> None:
    """Take WALK_STEPS random steps, then undo each and redo each, comparing every recording."""
    try:
        _walk_with_seed(seed=seed, files_directory=files_directory)
    except Exception as error:
        # The failed report names the seed, whatever failed (an assertion or an exception)
        error.add_note(f'random walk seed {seed}: save it in {SAVED_SEEDS_FILE.name}')
        raise


def _walk_with_seed(*, seed: int, files_directory: Path) -> None:
    chooser = random.Random(seed)
    with running_editor_manager() as manager:
        editor = _WalkingEditor(manager)
        editor.files_directory = files_directory
        editor.settle()
        recordings = [editor.record()]
        descriptions = ['the start']
        for _ in range(WALK_STEPS):
            for description, run_step in editor.take_random_step(chooser):
                steps_before = editor.undo_steps()
                run_step()
                recording = editor.record()
                # A step is what the undo history counts (a click on the selected frame is none)
                if editor.undo_steps() != steps_before:
                    recordings.append(recording)
                    descriptions.append(description)
                else:
                    assert _agree(recording, recordings[-1]), (
                        f'seed {seed}: {description} changed the editor without a step'
                    )
        for steps_back in range(len(recordings) - 1, 0, -1):
            editor.press_with_control(pygame.K_z)
            undone = editor.record()
            assert _agree(undone, recordings[steps_back - 1]), (
                f'seed {seed}: undoing "{descriptions[steps_back]}" did not give back the state'
                f' before it:'
                f' {_first_difference(recordings[steps_back - 1], undone)}'
            )
        for steps_forward in range(1, len(recordings)):
            editor.press_with_control(pygame.K_y)
            redone = editor.record()
            assert _agree(redone, recordings[steps_forward]), (
                f'seed {seed}: redoing "{descriptions[steps_forward]}" did not give back the state'
                f' after it:'
                f' {_first_difference(recordings[steps_forward], redone)}'
            )


class TestSeededRandomWalks:
    """Random steps in the real editor, every one undone and redone, recorded everywhere."""

    @staticmethod
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('seed', [*_saved_walk_seeds(), FRESH_SEED])
    def test_every_step_undoes_and_redoes_to_the_same_state_everywhere(seed, tmp_path):
        """A fresh seed and the saved ones: undo and redo give back sprite, strips, file, screen."""
        walk_seed = secrets.randbits(32) if seed == FRESH_SEED else seed
        _walk_and_undo_and_redo(seed=walk_seed, files_directory=tmp_path)
