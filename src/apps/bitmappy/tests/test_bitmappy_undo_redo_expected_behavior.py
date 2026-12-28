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

import json
import random
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pygame
import pytest
from pydantic import BaseModel, ConfigDict
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager

from bitmappy import film_strip_rendering
from bitmappy.film_strip_rendering import THUMBNAIL_PADDING
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites import SpriteFactory
from glitchygames.testing import regressed_seeds

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pytest_mock import MockerFixture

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


def _strips_without_their_own_animation(editor: UndoingEditor) -> list[str]:
    """The film strips that name no animation of their own, or lack their delete tab.

    Every strip is its animation's, whether or not the editor is on it: it names that animation
    and, while there are several, has its delete tab (a strip with no current animation builds no
    tabs). The animation is found by the name the strip is kept under.

    Returns:
        list[str]: What is wrong, one entry per strip and fault.

    """
    animations = editor.scene.canvas.animated_sprite.animation_data
    found = []
    for name, strip_sprite in editor.scene.film_strip_sprites.items():
        widget = strip_sprite.film_strip_widget
        if widget.current_animation not in animations:
            found.append(f'{name} names {widget.current_animation!r}, not an animation')
        elif widget.current_animation != name:
            found.append(f'{name} names {widget.current_animation!r}')
        has_delete_tab = any(type(tab).__name__ == 'FilmStripDeleteTab' for tab in widget.film_tabs)
        if len(animations) > 1 and not has_delete_tab:
            found.append(f'{name} has no delete tab')
    return found


class TestEveryStripKeepsItsOwnAnimation:
    """A strip the editor is not on still names its own animation and has its tabs."""

    @staticmethod
    def _editor_with_two_animations(editor: UndoingEditor) -> None:
        editor.click_tab(animation=FIRST_ANIMATION, tab_class_name='FilmStripTab')
        editor.settle()

    @staticmethod
    @pytest.mark.draws_frames
    def test_after_an_add_a_delete_an_undo_and_a_redo():
        """Every strip has its delete tab after each of the moves that change the selection."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            checks = []
            TestEveryStripKeepsItsOwnAnimation._editor_with_two_animations(editor)
            checks.append(('add', _strips_without_their_own_animation(editor)))
            editor.press_with_control(pygame.K_z)
            editor.press_with_control(pygame.K_y)
            checks.append(('undo then redo', _strips_without_their_own_animation(editor)))
            added = editor.scene.selected_animation
            editor.scene.film_strip_coordinator.delete_animation(added, confirmed=True)
            editor.settle()
            checks.append(('delete', _strips_without_their_own_animation(editor)))
            editor.press_with_control(pygame.K_z)
            checks.append(('undo of the delete', _strips_without_their_own_animation(editor)))
            editor.press_with_control(pygame.K_y)
            checks.append(('redo of the delete', _strips_without_their_own_animation(editor)))
        assert [(move, found) for move, found in checks if found] == []

    @staticmethod
    @pytest.mark.draws_frames
    def test_after_a_file_is_loaded(tmp_path):
        """Opening a file of two animations gives each strip its own animation and tabs."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            TestEveryStripKeepsItsOwnAnimation._editor_with_two_animations(editor)
            saved = tmp_path / 'two.toml'
            editor.scene.canvas.on_save_file_event(str(saved))
            editor.scene.load_opened_file(saved)
            editor.settle()
            found = _strips_without_their_own_animation(editor)
        assert found == []


# ---------------------------------------------------------------------------
# Seeded random walks, checked against a model of what the editor should hold
# ---------------------------------------------------------------------------
#
# The invariant that catches the class "an action leaves one part of the editor out of step with
# the rest" (bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md and
# bugs/2026-12-16-pasting-a-frame-left-its-film-strip-picture-stale.md).
#
# The test keeps its own model of the sprite: the animations in order, each frame's painted pixels
# and duration, and the selection. The model is changed by what each action MEANS (a stroke paints
# its pixels, a paste copies the clipboard's pixels and duration, an add inserts a blank frame at
# the tab's place), never by reading the editor, and it keeps the history as snapshots: an undo
# goes back one snapshot, a redo forward one, a new action drops the redo ones. After every action,
# undo and redo the editor is held to the model in every place the player sees or saves it: the
# sprite, each film strip's frames and the preview durations, the canvas and the film strip
# thumbnails (sampled where the model paints), the frame counters, and the saved file read back by
# the normal loader.
#
# Each run draws a fresh seed and runs every seed saved in fixtures/regressed_seeds/
# undo_redo_walk.json (a list of integers; a missing file means no saved seeds). A failure names
# its seed: add it to that file.

CANVAS_SIZE = 32
# The canvas pixels the walk paints: on a thumbnail they sit inside its border and above its
# frame counter, where their color can be read
PAINT_RANGE = range(2, 22)
LONGEST_STROKE = 4
UNPAINTED_SAMPLE_STRIDE = 3
NEW_FRAME_DURATION = 0.5
NEW_ANIMATION_DURATION = 1.0
WALK_MOVES = 16
SAVED_SEEDS_FILE = Path(__file__).parent / 'fixtures' / 'regressed_seeds' / 'undo_redo_walk.json'
FRESH_WALKS = 3
# One sub-step of a move: what the player does, and the call that does it (and updates the model)
WalkStep = tuple[str, 'Callable[[], None]']
Pixel = tuple[int, int]
Rgb = tuple[int, int, int]


def _resolve_walk_seed(seed: str | int, *, node: pytest.Item) -> int:
    """Return a walk's seed: a saved one, or a fresh one (glitchygames/testing/regressed_seeds.py).

    Returns:
        The seed, which a failure reports with where to save it.

    """
    return regressed_seeds.resolve_seed(
        seed, node=node, saved_in=f'in {SAVED_SEEDS_FILE.name} (a JSON list)', bits=32
    )


def _saved_walk_seeds() -> list[int]:
    if not SAVED_SEEDS_FILE.exists():
        return []
    return list(json.loads(SAVED_SEEDS_FILE.read_text(encoding='utf-8')))


class _FrameModel(BaseModel):
    """A frame should hold the pixels painted on it (the rest transparent) and its duration."""

    model_config = ConfigDict(extra='forbid')

    painted: dict[Pixel, Rgb]
    duration: float

    def pixel_data(self) -> list[tuple[int, int, int, int]]:
        """The frame's pixels, row by row, as the sprite holds them.

        Returns:
            list[tuple[int, int, int, int]]: One RGBA tuple per canvas pixel.

        """
        return [
            (*self.painted[x, y], 255) if (x, y) in self.painted else TRANSPARENCY_KEY_COLOR
            for y in range(CANVAS_SIZE)
            for x in range(CANVAS_SIZE)
        ]


class _SpriteModel(BaseModel):
    """What the sprite should hold: its animations in order, and the selected frame."""

    model_config = ConfigDict(extra='forbid')

    animations: dict[str, list[_FrameModel]]
    selected_animation: str
    selected_frame: int

    def selected(self) -> _FrameModel:
        """The frame the canvas shows.

        Returns:
            _FrameModel: The selected frame.

        """
        return self.animations[self.selected_animation][self.selected_frame]


def _new_blank_frame(*, duration: float) -> _FrameModel:
    return _FrameModel(painted={}, duration=duration)


class _WalkingEditor(UndoingEditor):
    """The undoing editor with what a walk needs to choose and make its steps."""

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

    def rest_the_mouse(self) -> None:
        """Move the mouse off every widget and draw, so no thumbnail is drawn hovered."""
        self.run_frame(
            pygame.event.Event(pygame.MOUSEMOTION, pos=(1, 1), rel=(0, 0), buttons=(0, 0, 0))
        )
        self.settle()

    def press_with_control_in_one_frame(self, key: int) -> None:
        """Press a key with Control held and run the one frame that handles it: no idle frames.

        What the screen shows afterwards is what the player sees in the frame of the key press.
        """
        held = {
            'key': key,
            'mod': pygame.KMOD_LCTRL,
            'unicode': pygame.key.name(key),
            'scancode': 0,
        }
        self.run_frame(
            pygame.event.Event(pygame.KEYDOWN, **held), pygame.event.Event(pygame.KEYUP, **held)
        )

    def tabs(self, animation: str, *, tab_class_name: str) -> list[Any]:
        """The tabs of one kind on an animation's film strip (FilmTabWidget or FilmStripTab).

        Returns:
            list[Any]: The tabs.

        """
        return [
            tab
            for tab in self.strip_sprite(animation).film_strip_widget.film_tabs
            if type(tab).__name__ == tab_class_name
        ]

    def click_the_tab(self, animation: str, tab: Any) -> None:
        """Click a tab of an animation's film strip."""
        sprite = self.strip_sprite(animation)
        self.click((sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery))

    def shown_frames(self, animation: str) -> list[int]:
        """The frames whose thumbnails are on the animation's strip now (a long strip shows some).

        Returns:
            list[int]: Their indexes, in order.

        """
        return sorted(
            index
            for (name, index) in self.strip_sprite(animation).film_strip_widget.frame_layouts
            if name == animation
        )

    def selection(self) -> tuple[str, int]:
        """The selected animation and frame.

        Returns:
            tuple[str, int]: The editor's selection.

        """
        return (self.scene.selected_animation, self.scene.selected_frame)


class _CounterTexts:
    """The last frame counter ("2/3") drawn on each thumbnail, by (animation, frame)."""

    def __init__(self, mocker: MockerFixture) -> None:
        self.texts: dict[tuple[str, int], str] = {}
        self._drawing: tuple[str, int] | None = None
        real_counter_font = film_strip_rendering._counter_font
        real_draw = film_strip_rendering.FilmStripRendering._draw_frame_number
        recorder = self

        class RecordingFont:
            def __init__(self, font: Any) -> None:
                self._font = font

            def render(self, text: str, **keywords: Any) -> Any:
                # Only a thumbnail's counter: the preview's counter uses the same font calls
                if recorder._drawing is not None:
                    recorder.texts[recorder._drawing] = text
                return self._font.render(text, **keywords)

        def draw_frame_number(
            rendering: Any,
            surface: pygame.Surface,
            animation_name: str,
            frame_index: int,
        ) -> None:
            recorder._drawing = (animation_name, frame_index)
            try:
                real_draw(rendering, surface, animation_name, frame_index)
            finally:
                recorder._drawing = None

        mocker.patch.object(
            film_strip_rendering.FilmStripRendering, '_draw_frame_number', draw_frame_number
        )
        mocker.patch.object(
            film_strip_rendering,
            '_counter_font',
            lambda size: RecordingFont(real_counter_font(size)),
        )


class _Walk:
    """One random walk: moves made in the editor and in the model, and the checks between them."""

    def __init__(
        self,
        *,
        editor: _WalkingEditor,
        chooser: random.Random,
        counters: _CounterTexts,
        saved: Path,
    ) -> None:
        self.editor = editor
        self.chooser = chooser
        self.counters = counters
        self.saved = saved
        self.model = _SpriteModel(
            animations={FIRST_ANIMATION: [_new_blank_frame(duration=NEW_FRAME_DURATION)]},
            selected_animation=FIRST_ANIMATION,
            selected_frame=0,
        )
        # The name nobody chose for the only animation, and whether one frame loops when saved
        self.unchosen_name: str | None = FIRST_ANIMATION
        self.one_frame_loops = True
        self.clipboard: _FrameModel | None = None
        # The model after each undo step, and where the editor is among them
        self.history = [self.model.model_copy(deep=True)]
        self.position = 0
        # What a blank canvas and a blank thumbnail show (a checkerboard), read from the new editor
        editor.rest_the_mouse()
        self.blank_canvas_colors = {color for _, color in self._canvas_colors()}
        screen = required(pygame.display.get_surface(), what='the display surface')
        self.blank_thumbnail_colors = {
            color for _, color in self._thumbnail_colors_on_screen(screen)
        }

    # --- the moves ---

    def start_from_a_renamed_still(self) -> None:
        """Open a file of one renamed frame that does not loop, made by the editor itself.

        The start canvas is saved as a still picture, opened, renamed, saved and opened again.
        """
        still_name = 'animated_sprite'
        for name_in_the_file in (still_name, 'renamed_still'):
            if name_in_the_file != still_name:
                self.editor.scene.film_strip_coordinator.on_animation_rename(
                    still_name, name_in_the_file
                )
            self.editor.scene.canvas.on_save_file_event(str(self.saved))
            self.editor.scene.load_opened_file(self.saved)
            self.editor.discard_changes_if_asked()
            self.editor.settle()
        (frames,) = self.model.animations.values()
        self.model = _SpriteModel(
            animations={name_in_the_file: frames},
            selected_animation=name_in_the_file,
            selected_frame=0,
        )
        self.unchosen_name = None
        self.one_frame_loops = False
        self.history = [self.model.model_copy(deep=True)]

    def run(self, *, moves: int) -> None:
        """Make random moves, then undo every step that is left, then redo them all."""
        self.check(where='the start')
        for _ in range(moves):
            move = self.chooser.choice(['action'] * 6 + ['undo'] * 3 + ['redo'] * 2)
            if move == 'undo':
                self.undo()
            elif move == 'redo':
                self.redo()
            else:
                self.take_an_action()
        while self.position > 0:
            self.undo()
        while self.position < len(self.history) - 1:
            self.redo()

    def undo(self) -> None:
        """Press Ctrl+Z: the model goes back one snapshot (not past the start)."""
        self.editor.press_with_control_in_one_frame(pygame.K_z)
        self.position = max(self.position - 1, 0)
        self.model = self.history[self.position].model_copy(deep=True)
        self.check_the_screen_at_once(where='in the frame of an undo')
        self.editor.settle()
        self.check(where='after an undo')

    def redo(self) -> None:
        """Press Ctrl+Y: the model goes forward one snapshot (not past the last)."""
        self.editor.press_with_control_in_one_frame(pygame.K_y)
        self.position = min(self.position + 1, len(self.history) - 1)
        self.model = self.history[self.position].model_copy(deep=True)
        self.check_the_screen_at_once(where='in the frame of a redo')
        self.editor.settle()
        self.check(where='after a redo')

    def take_an_action(self) -> None:
        """Do one action: each sub-step that makes an undo step also drops the redo history."""
        for description, do in self.choose_action():
            steps_before = self.editor.undo_steps()
            do()
            if self.editor.undo_steps() != steps_before:
                del self.history[self.position + 1 :]
                self.history.append(self.model.model_copy(deep=True))
                self.position += 1
            else:
                # A click on the selected frame, a copy: no step, so nothing the model holds changed
                assert self.model == self.history[self.position], (
                    f'{description} changed the model but made no undo step'
                )
            self.check(where=f'after "{description}"')

    def choose_action(self) -> list[WalkStep]:
        """Choose what to do next, as the sub-steps (clicks, the action) it takes.

        Returns:
            list[WalkStep]: Each sub-step's description and what runs it.

        """
        chooser = self.chooser
        animation = chooser.choice(self.editor.visible_strips())
        frame = chooser.choice(self.editor.shown_frames(animation))
        kinds = ['select', 'paint', 'paint', 'stroke', 'stroke', 'add_frame', 'add_frame']
        kinds += ['add_animation', 'rename', 'copy_paste', 'copy_paste']
        if len(self.model.animations[animation]) > 1:
            kinds.append('delete_frame')
        if len(self.model.animations) > 1:
            kinds += ['delete_animation', 'delete_animation']
        kind = chooser.choice(kinds)
        # A strip the editor is not on may have lost its tabs (a to-do in plans/future-work.md:
        # strips blanked by a selection change); the player selects it first, a step here too
        tab_kinds = {'add_frame': 'FilmTabWidget', 'add_animation': 'FilmStripTab'}
        if kind in tab_kinds and not self.editor.tabs(animation, tab_class_name=tab_kinds[kind]):
            kind = 'select'
        select = self._select_step(animation, frame)
        steps_by_kind: dict[str, Callable[[], list[WalkStep]]] = {
            'select': lambda: [select],
            'paint': lambda: [self._stroke_step(single_pixel=True)],
            'stroke': lambda: [self._stroke_step(single_pixel=False)],
            'add_frame': lambda: [select, self._add_frame_step(animation)],
            'add_animation': lambda: [self._add_animation_step(animation)],
            'rename': lambda: [self._rename_step(animation)],
            'copy_paste': lambda: [select, *self._copy_and_paste_steps()],
            'delete_frame': lambda: [select, self._delete_frame_step(animation, frame)],
            'delete_animation': lambda: [self._delete_animation_step(animation)],
        }
        return steps_by_kind[kind]()

    def _select_step(self, animation: str, frame: int) -> WalkStep:
        def select() -> None:
            self.editor.click_frame(animation=animation, frame=frame)
            self.model.selected_animation = animation
            self.model.selected_frame = frame

        return (f'select {animation}[{frame}]', select)

    def _stroke_step(self, *, single_pixel: bool) -> WalkStep:
        chooser = self.chooser
        color = (chooser.randrange(1, 255), chooser.randrange(1, 255), chooser.randrange(1, 255))
        if single_pixel:
            pixels = [(chooser.choice(PAINT_RANGE), chooser.choice(PAINT_RANGE))]
        else:
            dx, dy = chooser.choice([(1, 0), (0, 1), (1, 1)])
            x = chooser.randrange(PAINT_RANGE.start, PAINT_RANGE.stop - LONGEST_STROKE)
            y = chooser.randrange(PAINT_RANGE.start, PAINT_RANGE.stop - LONGEST_STROKE)
            length = chooser.randrange(2, LONGEST_STROKE + 1)
            pixels = [(x + step * dx, y + step * dy) for step in range(length)]

        def stroke() -> None:
            if single_pixel:
                self.editor.paint(x=pixels[0][0], y=pixels[0][1], color=color)
            else:
                self.editor.drag(pixels, color=color)
            self.model.selected().painted.update(dict.fromkeys(pixels, color))

        return (f'paint {pixels} {color}', stroke)

    def _add_frame_step(self, animation: str) -> WalkStep:
        def add_frame() -> None:
            # The strip's tabs, between and around its frames: "before frame N" or "after frame N"
            tab = self.chooser.choice(self.editor.tabs(animation, tab_class_name='FilmTabWidget'))
            index = tab.target_frame_index + (1 if tab.insertion_type == 'after' else 0)
            self.editor.click_the_tab(animation, tab)
            self.model.animations[animation].insert(
                index, _new_blank_frame(duration=NEW_FRAME_DURATION)
            )
            self.model.selected_animation = animation
            self.model.selected_frame = index

        return (f'add a frame to {animation}', add_frame)

    def _add_animation_step(self, animation: str) -> WalkStep:
        def add_animation() -> None:
            names_before = set(self.model.animations)
            (tab,) = self.editor.tabs(animation, tab_class_name='FilmStripTab')[:1]
            self.editor.click_the_tab(animation, tab)
            # The name is the editor's to choose; where the animation goes and what it holds are not
            (new_name,) = (
                set(self.editor.scene.canvas.animated_sprite.animation_data) - names_before
            )
            animations: dict[str, list[_FrameModel]] = {}
            for name, frames in self.model.animations.items():
                animations[name] = frames
                if name == animation:
                    animations[new_name] = [_new_blank_frame(duration=NEW_ANIMATION_DURATION)]
            self.model.animations = animations
            self.model.selected_animation = new_name
            self.model.selected_frame = 0

        return (f'add an animation after {animation}', add_animation)

    def _rename_step(self, animation: str) -> WalkStep:
        new_name = f'renamed_{self.chooser.randrange(10**6)}'

        def rename() -> None:
            self.editor.scene.film_strip_coordinator.on_animation_rename(animation, new_name)
            self.editor.run_frame()
            self.model.animations = {
                (new_name if name == animation else name): frames
                for name, frames in self.model.animations.items()
            }
            # The canvas follows the animation it shows to its new name
            if self.model.selected_animation == animation:
                self.model.selected_animation = new_name
            self.check_the_screen_at_once(where='in the frame of a rename')
            self.editor.settle()

        return (f'rename {animation}', rename)

    def _copy_and_paste_steps(self) -> list[WalkStep]:
        """Copy the selected frame, select another (or it) and paste: the steps after a select."""
        target_animation = self.chooser.choice(self.editor.visible_strips())
        target_frame = self.chooser.choice(self.editor.shown_frames(target_animation))

        def copy() -> None:
            self.editor.press_with_control(pygame.K_c)
            self.clipboard = self.model.selected().model_copy(deep=True)

        def paste() -> None:
            self.editor.press_with_control_in_one_frame(pygame.K_v)
            copied = required(self.clipboard, what='the copied frame')
            self.model.animations[self.model.selected_animation][self.model.selected_frame] = (
                copied.model_copy(deep=True)
            )
            self.check_the_screen_at_once(where='in the frame of a paste')
            self.editor.settle()

        return [
            ('copy', copy),
            self._select_step(target_animation, target_frame),
            (f'paste into {target_animation}[{target_frame}]', paste),
        ]

    def _delete_frame_step(self, animation: str, frame: int) -> WalkStep:
        def delete_frame() -> None:
            # What the delete confirmation dialog calls when the user confirms
            self.editor.strip_sprite(animation).film_strip_widget._remove_frame(animation, frame)
            self.editor.settle()
            del self.model.animations[animation][frame]
            self._take_the_editors_selection()

        return (f'delete {animation}[{frame}]', delete_frame)

    def _delete_animation_step(self, animation: str) -> WalkStep:
        def delete_animation() -> None:
            # What the delete confirmation dialog calls when the user confirms
            self.editor.scene.film_strip_coordinator.delete_animation(animation, confirmed=True)
            self.editor.settle()
            del self.model.animations[animation]
            self._take_the_editors_selection()

        return (f'delete {animation}', delete_animation)

    def _take_the_editors_selection(self) -> None:
        """Where the selection goes after a delete is the editor's to say.

        It must be a frame the model has; the model takes it, and an undo must give the earlier
        one back.
        """
        animation, frame = self.editor.selection()
        assert animation in self.model.animations, f'the selection is on {animation!r}'
        assert 0 <= frame < len(self.model.animations[animation]), (
            f'the selection is on {animation}[{frame}]'
        )
        self.model.selected_animation = animation
        self.model.selected_frame = frame

    # --- the checks ---

    def check(self, *, where: str) -> None:
        """Hold the editor to the model in every place the player sees or saves it."""
        self.editor.rest_the_mouse()
        found = self._sprite_differences() + self._screen_differences() + self._saved_differences()
        # What the screen shows is what the last redraws left; then every strip draws again, and
        # that must show the model too (a drawing wrong from the state, however it got there)
        for film_strip in self.editor.scene.film_strips.values():
            film_strip.mark_dirty()
        self.editor.settle()
        found += [f'after a full redraw, {difference}' for difference in self._screen_differences()]
        assert not found, f'{where}: ' + '; '.join(found[:6])

    def check_the_screen_at_once(self, *, where: str) -> None:
        """Hold the screen to the model in the frame an action ran in, before any idle frame.

        The mouse is where the action left it, so a hovered thumbnail's border may differ; the
        pixels read are inside it.
        """
        found = self._sprite_differences() + self._screen_differences()
        assert not found, f'{where}: ' + '; '.join(found[:6])

    def _sprite_differences(self) -> list[str]:
        sprite = self.editor.scene.canvas.animated_sprite
        model = self.model
        found = self._frame_differences('the sprite', sprite.animation_data, model)
        # One order: animation_order is the animations' own, never a second list
        if sprite.animation_order != list(model.animations):
            found.append(f'animation_order {sprite.animation_order} != {list(model.animations)}')
        # The onion skinning manager keeps marks by animation name: only for animations that exist
        kept_for = get_onion_skinning_manager().animations_kept()
        if not kept_for <= set(model.animations):
            found.append(f'onion marks kept for {sorted(kept_for - set(model.animations))}')
        strips = self.editor.scene.film_strip_sprites
        if set(strips) != set(model.animations):
            found.append(f'film strips {sorted(strips)} != animations {sorted(model.animations)}')
        for name, strip_sprite in strips.items():
            widget = strip_sprite.film_strip_widget
            strip_list = widget.animated_sprite.animation_data.get(name)
            if strip_list is not sprite.animation_data.get(name):
                found.append(f"{name}'s film strip does not hold the sprite's own frame list")
            durations = [frame.duration for frame in model.animations.get(name, [])]
            if widget.preview_frame_durations.get(name) != durations:
                played = widget.preview_frame_durations.get(name)
                found.append(f"{name}'s preview plays {played}, not {durations}")
        # Every strip names its own animation and has its tabs, whether or not the editor is on it
        found += _strips_without_their_own_animation(self.editor)
        if self.editor.selection() != (model.selected_animation, model.selected_frame):
            found.append(f'selection {self.editor.selection()} != {model.selected_animation}')
        return found

    @staticmethod
    def _frame_differences(
        where: str, animation_data: dict[str, list[Any]], model: _SpriteModel
    ) -> list[str]:
        if list(animation_data) != list(model.animations):
            return [f'{where}: animations {list(animation_data)} != {list(model.animations)}']
        found = []
        for name, expected_frames in model.animations.items():
            frames = animation_data[name]
            if len(frames) != len(expected_frames):
                found.append(
                    f'{where}: {name} has {len(frames)} frames, not {len(expected_frames)}'
                )
                continue
            for index, (frame, expected) in enumerate(zip(frames, expected_frames, strict=True)):
                if frame.get_pixel_data() != expected.pixel_data():
                    found.append(f'{where}: {name}[{index}] has other pixels')
                if frame.duration != expected.duration:
                    found.append(
                        f'{where}: {name}[{index}] lasts {frame.duration}, not {expected.duration}'
                    )
        return found

    def _saved_differences(self) -> list[str]:
        self.editor.scene.canvas.on_save_file_event(str(self.saved))
        loaded = SpriteFactory.load_sprite(filename=str(self.saved))
        expected = self.model
        frames = expected.animations.get(self.unchosen_name or '', [])
        is_still_picture = (
            len(expected.animations) == 1
            and len(frames) == 1
            and frames[0].duration == NEW_FRAME_DURATION
        )
        if is_still_picture:
            # The start canvas's animation, never renamed, of one frame of the usual duration is a
            # still picture: its file holds no animation name, so it loads named for the sprite
            expected = expected.model_copy(update={'animations': {'animated_sprite': frames}})
        found = self._frame_differences('the saved file', loaded.animation_data, expected)
        # Several frames loop, also when the opened file had one that did not. One frame does what
        # the opened one did, and a still picture has no looping to hold
        frame_count = sum(len(frames) for frames in self.model.animations.values())
        should_loop = frame_count > 1 or (self.one_frame_loops and not is_still_picture)
        for name in loaded.animation_data:
            is_looping = loaded.get_animation_metadata(name)['is_looping']
            if is_looping is not should_loop:
                found.append(f'the saved file: {name} has is_looping {is_looping}')
        return found

    def _screen_differences(self) -> list[str]:
        found = []
        screen = required(pygame.display.get_surface(), what='the display surface')
        for (x, y), color in self._canvas_colors():
            expected = self.model.selected().painted.get((x, y))
            wrong = color not in self.blank_canvas_colors if expected is None else color != expected
            if wrong:
                found.append(f'canvas pixel ({x}, {y}) shows {color}, not {expected}')
        for (name, index, x, y), color in self._thumbnail_colors_on_screen(screen):
            expected = self.model.animations[name][index].painted.get((x, y))
            wrong = (
                color not in self.blank_thumbnail_colors if expected is None else color != expected
            )
            if wrong:
                found.append(
                    f'thumbnail {name}[{index}] pixel ({x}, {y}) shows {color}, not {expected}'
                )
        for name in self.editor.visible_strips():
            for index in self.editor.shown_frames(name):
                expected_text = f'{index + 1}/{len(self.model.animations[name])}'
                shown_text = self.counters.texts.get((name, index))
                if shown_text != expected_text:
                    found.append(
                        f'thumbnail {name}[{index}] counts {shown_text}, not {expected_text}'
                    )
        return found

    def _canvas_colors(self) -> list[tuple[Pixel, Rgb]]:
        screen = required(pygame.display.get_surface(), what='the display surface')
        colors = []
        for y in range(CANVAS_SIZE):
            for x in range(CANVAS_SIZE):
                red, green, blue, *_ = screen.get_at(self.editor.canvas_point(x=x, y=y))
                colors.append(((x, y), (red, green, blue)))
        return colors

    def _thumbnail_colors_on_screen(
        self, screen: pygame.Surface
    ) -> list[tuple[tuple[str, int, int, int], Rgb]]:
        colors = []
        for name in self.editor.visible_strips():
            strip_sprite = self.editor.strip_sprite(name)
            for index in self.editor.shown_frames(name):
                rect = strip_sprite.film_strip_widget.frame_layouts[name, index]
                painted = self.model.animations[name][index].painted
                scale = (rect.width - 2 * THUMBNAIL_PADDING) / CANVAS_SIZE
                margin = (rect.width - int(CANVAS_SIZE * scale)) // 2
                for x, y in self._sampled_pixels(painted):
                    point = (
                        strip_sprite.rect.x + rect.x + margin + int((x + 0.5) * scale),
                        strip_sprite.rect.y + rect.y + margin + int((y + 0.5) * scale),
                    )
                    red, green, blue, *_ = screen.get_at(point)
                    colors.append(((name, index, x, y), (red, green, blue)))
        return colors

    @staticmethod
    def _sampled_pixels(painted: dict[Pixel, Rgb]) -> list[Pixel]:
        """Every painted pixel, and every few of the unpainted ones."""
        unpainted = [
            (x, y)
            for y in PAINT_RANGE
            for x in PAINT_RANGE
            if (x, y) not in painted and (x + y) % UNPAINTED_SAMPLE_STRIDE == 0
        ]
        return [*painted, *unpainted]


def _walk_with_seed(
    *,
    seed: int,
    mocker: MockerFixture,
    files_directory: Path,
    from_a_renamed_still: bool = False,
) -> None:
    """Take WALK_MOVES random moves, then undo what is left and redo it, holding to the model."""
    counters = _CounterTexts(mocker)
    with running_editor_manager() as manager:
        editor = _WalkingEditor(manager)
        editor.settle()
        walk = _Walk(
            editor=editor,
            chooser=random.Random(seed),
            counters=counters,
            saved=files_directory / 'saved.toml',
        )
        # A failure, by an assertion or an exception, reports its seed and where to save it
        # (_resolve_walk_seed kept it in the test's stash)
        if from_a_renamed_still:
            walk.start_from_a_renamed_still()
        walk.run(moves=WALK_MOVES)


# FRESH_WALKS fresh cases (each its own id, so its own fresh seed), then the saved seeds: the
# order regressed_seeds.seed_cases gives every seeded test
WALK_SEED_CASES = [
    *[
        pytest.param(regressed_seeds.FRESH_CASE, id=f'{regressed_seeds.FRESH_CASE} {number}')
        for number in range(1, FRESH_WALKS + 1)
    ],
    *_saved_walk_seeds(),
]


class TestSeededRandomWalks:
    """Random moves in the real editor, undone and redone, held to a model in every place."""

    @staticmethod
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('seed', WALK_SEED_CASES)
    def test_every_move_leaves_the_editor_as_the_model_says_everywhere(
        seed, tmp_path, mocker, request
    ):
        """A fresh seed and the saved ones: sprite, strips, screen and file match the model."""
        walk_seed = _resolve_walk_seed(seed, node=request.node)
        _walk_with_seed(seed=walk_seed, mocker=mocker, files_directory=tmp_path)

    @staticmethod
    @pytest.mark.draws_frames
    @pytest.mark.parametrize('seed', WALK_SEED_CASES)
    def test_every_move_on_a_reopened_still_does_too(seed, tmp_path, mocker, request):
        """The same from a renamed still, opened again: it loops once it has several frames."""
        walk_seed = _resolve_walk_seed(seed, node=request.node)
        _walk_with_seed(
            seed=walk_seed, mocker=mocker, files_directory=tmp_path, from_a_renamed_still=True
        )
