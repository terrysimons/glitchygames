"""The real Bitmappy editor in the engine's frame harness, driven by posted pygame events.

Tests that need the whole editor (its scene, canvas, film strips and color well, drawn frame by
frame) subclass ``RunningEditor`` for their own steps and open it with ``running_editor_manager``::

    with running_editor_manager() as manager:
        editor = RunningEditor(manager)
        editor.press_key(pygame.K_m)
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import itertools
from typing import TYPE_CHECKING

import pygame
from pydantic import BaseModel, ConfigDict, Field

from glitchygames import events
from glitchygames.checks import required
from glitchygames.input.devices import ReplayController, ReplayJoystick
from glitchygames.input.input_devices import ConnectedInputDevice, InputMode
from glitchygames.recording import post_input_event
from glitchygames.testing.keys import qwerty_scancode

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from glitchygames.input.devices import DeviceDescriptor
    from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
    from glitchygames.replay.tools.scripted_sessions import PostedPolledInput

# Idle frames that leave a running editor with nothing marked to redraw
IDLE_FRAMES = 5
# Hex digits of a screen digest: enough to tell two pictures apart in a test
SCREEN_DIGEST_LENGTH = 16


# The mouse wheel's buttons: a notch is a press and a release of one (pygame numbers them 4, 5)
WHEEL_BUTTONS = frozenset({4, 5})


class ExpectedDiscards(BaseModel):
    """Posted events a frame's rules are expected to discard, and why (``RunningEditor.run_frame``).

    Attributes:
        events: The events, matched as a delivery is (type and every field posted).
        reason: Why the engine discards them.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    events: tuple[pygame.event.Event, ...]
    reason: str = Field(min_length=1)


class UndeliveredInputError(AssertionError):
    """A frame ended with input it was posted that the engine neither delivered nor discarded.

    A test whose input never arrives would pass on any assertion that something did not happen,
    so ``RunningEditor.run_frame`` fails it here instead (posted equals delivered, plus what the
    engine's own frame discarded by its rules).
    """


def undelivered_events(
    *, posted: Sequence[pygame.event.Event], delivered: Sequence[pygame.event.Event]
) -> list[pygame.event.Event]:
    """The posted events the engine did not deliver, matched in order.

    A posted event is delivered by the first delivered event after the last match with its type
    and every field it was posted with (pygame may add fields of its own on the way). Other
    delivered events (the engine's own posts) match nothing.

    Returns:
        list[pygame.event.Event]: The posted events with no delivery, in posting order.

    """
    undelivered: list[pygame.event.Event] = []
    # Where the search for the next posted event's delivery starts: after the last one matched
    search_start = 0
    for event in posted:
        match = next(
            (
                index
                for index in range(search_start, len(delivered))
                if delivered[index].type == event.type
                and all(
                    delivered[index].dict.get(name) == value for name, value in event.dict.items()
                )
            ),
            None,
        )
        if match is None:
            undelivered.append(event)
        else:
            search_start = match + 1
    return undelivered


class RunningEditor:
    """The running editor: its frame manager and scene, and posting events to a frame."""

    def __init__(self, manager, *, posted_input: PostedPolledInput | None = None) -> None:
        """Hold the frame manager, its active scene (the editor) and what the snapshots follow.

        Args:
            manager: The frame manager.
            posted_input: The posted input the frame's snapshots show
                (``running_editor_with_posted_input``), or None when the snapshots are the live
                doors' own.

        """
        self.manager = manager
        self.scene = manager.active_scene
        self.posted_input = posted_input
        # Where the frame's snapshot shows the pointer (a motion's ``rel`` is from it). Only a
        # motion moves it, as only a motion moves SDL's polled position and the posted input's
        # (``PostedPolledInput.follow``); a button's ``pos`` does not. ``run_frame`` keeps it from
        # every posted motion, whoever built it
        self.mouse_position: tuple[int, int] = (0, 0)
        # The wheel buttons (4, 5) whose press this editor posted and whose release it has not
        self._pressed_wheel_buttons: set[int] = set()

    def undo_steps(self) -> int:
        """Every step undo can take: the global stack and every frame's own stack.

        Returns:
            int: The count.

        """
        undo_redo = self.scene.undo_redo_manager
        return len(undo_redo.undo_stack) + sum(
            len(stack) for stack in undo_redo.frame_undo_stacks.values()
        )

    def run_frame(
        self,
        *frame_events: pygame.event.Event,
        expected_discards: ExpectedDiscards | None = None,
    ) -> None:
        """Post the events as a player's input, then run one frame of the editor.

        Each event goes through ``recording.post_input_event``, as any code driving a game from
        outside its logic posts, and the engine's own frame delivers it (``process_events``,
        through ``HeldPresses``): never ``pygame.event.post``, and never a handler called by hand.

        Every posted event must be delivered to the scene in this frame. The engine keeps no
        record of what it delivered (an instant-replay journal and a recording keep the pumped
        batch, before any discard), so the frame watches its public entries, calling straight
        through to them: ``GameEngine.process_events``'s ``should_discard`` answers and
        ``GameEngine.deliver_pygame_event``. No handler is touched.

        A posted event the frame's rules discarded fails the frame too, but for two:

        - The release of a wheel notch (button 4 or 5) whose press this editor posted: the engine
          drops it when no scene owned the notch (``SceneManager._drops_outside_transition``).
        - The events a caller declares, with its reason, in ``expected_discards``. A declared
          event that is delivered instead fails the frame.

        Args:
            frame_events: The events to post, in order.
            expected_discards: Events this frame's rules are expected to discard, and why.

        Raises:
            AssertionError: The editor's ``mouse_position`` is not where the posted input puts
                the frame's pointer (they are one position, kept in two places).

        A posted event not delivered, its discard neither the wheel-notch release nor declared,
        or a declared discard delivered, raises ``UndeliveredInputError`` (``_check_delivery``).

        """
        for event in frame_events:
            if self.posted_input is not None:
                self.posted_input.follow(event)
            post_input_event(event)
            if event.type == pygame.MOUSEMOTION:
                self.mouse_position = (int(event.pos[0]), int(event.pos[1]))
        snapshot_pointer = None if self.posted_input is None else self.posted_input.mouse_position
        if snapshot_pointer is not None and tuple(snapshot_pointer) != self.mouse_position:
            message = (
                f'the editor puts the mouse at {self.mouse_position}, '
                f'but the frame will show it at {snapshot_pointer}'
            )
            raise AssertionError(message)
        delivered, discarded = self._run_watched_frame()
        self._check_delivery(
            posted=frame_events,
            delivered=delivered,
            discarded=discarded,
            expected_discards=expected_discards,
        )

    def _run_watched_frame(self) -> tuple[list[pygame.event.Event], list[pygame.event.Event]]:
        """Run one frame, noting each event the engine delivered and each its rules discarded.

        The watchers are set on the engine instance for the frame only, and taken off in a
        ``finally``, so the class's methods (and any patch or spy of them) are what the engine
        has again after the frame, whether it ended or raised.

        Returns:
            The delivered events and the discarded ones, each in the order the engine took them.

        """
        engine = required(self.manager.game_engine, what="the running editor's engine")
        process_events = engine.process_events
        deliver = engine.deliver_pygame_event
        delivered: list[pygame.event.Event] = []
        discarded: list[pygame.event.Event] = []

        def watched_processing(
            *, should_discard: Callable[[pygame.event.Event], bool] | None = None
        ) -> bool:
            def watched_discard(event: pygame.event.Event) -> bool:
                is_discarded = should_discard is not None and should_discard(event)
                if is_discarded:
                    discarded.append(event)
                return is_discarded

            return process_events(should_discard=watched_discard)

        def watched_delivery(*, pygame_event: pygame.event.Event) -> bool:
            delivered.append(pygame_event)
            return deliver(pygame_event=pygame_event)

        engine.process_events = watched_processing
        engine.deliver_pygame_event = watched_delivery
        try:
            self.manager.run_frame()
        finally:
            del engine.process_events
            del engine.deliver_pygame_event
        return delivered, discarded

    def _check_delivery(
        self,
        *,
        posted: Sequence[pygame.event.Event],
        delivered: Sequence[pygame.event.Event],
        discarded: Sequence[pygame.event.Event],
        expected_discards: ExpectedDiscards | None,
    ) -> None:
        """Fail a frame whose posted input was not delivered, but for the accepted discards.

        Raises:
            UndeliveredInputError: A posted event was not delivered, and its discard was neither
                the wheel-notch release nor declared; or a declared discard was delivered.

        """
        declared = () if expected_discards is None else expected_discards.events
        declared_but_delivered = [
            event
            for event in declared
            if not undelivered_events(posted=[event], delivered=delivered)
        ]
        if declared_but_delivered:
            message = f'declared as discarded, but delivered: {declared_but_delivered}'
            raise UndeliveredInputError(message)
        unaccepted: list[str] = []
        for event in undelivered_events(posted=posted, delivered=delivered):
            was_discarded = not undelivered_events(posted=[event], delivered=discarded)
            if not was_discarded:
                unaccepted.append(f'{event} (neither delivered nor discarded)')
            elif not (
                self._is_released_wheel_notch(event)
                or not undelivered_events(posted=[event], delivered=declared)
            ):
                unaccepted.append(f'{event} (discarded, and no discard was declared)')
        for event in posted:
            self._note_wheel_notch(event)
        if unaccepted:
            message = f'posted, but not delivered this frame: {", ".join(unaccepted)}'
            raise UndeliveredInputError(message)

    def _is_released_wheel_notch(self, event: pygame.event.Event) -> bool:
        """Say whether an event is the release of a wheel notch this editor posted the press of.

        Returns:
            True for such a release.

        """
        return (
            event.type == pygame.MOUSEBUTTONUP
            and event.dict.get('button') in WHEEL_BUTTONS
            and event.button in self._pressed_wheel_buttons
        )

    def _note_wheel_notch(self, event: pygame.event.Event) -> None:
        """Note a posted press or release of a wheel button (4 or 5)."""
        if event.dict.get('button') not in WHEEL_BUTTONS:
            return
        if event.type == pygame.MOUSEBUTTONDOWN:
            self._pressed_wheel_buttons.add(event.button)
        elif event.type == pygame.MOUSEBUTTONUP:
            self._pressed_wheel_buttons.discard(event.button)

    def key_down_with(self, key: int, *, modifiers: int) -> None:
        """Press a key with modifiers held (held until ``key_up_with``), then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYDOWN, key=key, modifiers=modifiers))

    def key_up_with(self, key: int, *, modifiers: int) -> None:
        """Release a key pressed with modifiers, then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYUP, key=key, modifiers=modifiers))

    def key_down(self, key: int) -> None:
        """Press a key (held until ``key_up``), then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYDOWN, key=key))

    def key_up(self, key: int) -> None:
        """Release a key, then run a frame."""
        self.run_frame(_key_event(event_type=pygame.KEYUP, key=key))

    def press_key(self, key: int) -> None:
        """Press and release a key in one frame."""
        self.run_frame(
            _key_event(event_type=pygame.KEYDOWN, key=key),
            _key_event(event_type=pygame.KEYUP, key=key),
        )

    def settle(self, frames: int = IDLE_FRAMES) -> None:
        """Run idle frames, so whatever was marked to redraw has drawn and been cleared."""
        for _ in range(frames):
            self.run_frame()

    def strip_sprite(self, animation: str):
        """The film strip sprite kept under an animation's name.

        It is found by the name it is kept under, not by the widget's current animation: a strip
        the editor is not on can have no current animation of its own.

        Returns:
            The film strip sprite.

        Raises:
            LookupError: No film strip is kept under the animation's name.

        """
        try:
            return self.scene.film_strip_sprites[animation]
        except KeyError:
            raise LookupError(animation) from None

    def frame_position(self, *, animation: str, frame: int) -> tuple[int, int]:
        """The screen position of a frame's thumbnail in its film strip.

        Returns:
            tuple[int, int]: The thumbnail's center.

        """
        sprite = self.strip_sprite(animation)
        frame_rect = sprite.film_strip_widget.frame_layouts[animation, frame]
        return (sprite.rect.x + frame_rect.centerx, sprite.rect.y + frame_rect.centery)

    def film_strip_indicator_row_colors(
        self, *, animation: str, frame: int
    ) -> set[tuple[int, int, int]]:
        """The screen's colors along the indicator row over a frame's thumbnail.

        The indicators (the keyboard's white triangle and each colored controller's) sit 4 px
        above the thumbnail, so this reads what the player sees there, after the frames drawn.

        Returns:
            set[tuple[int, int, int]]: The RGB colors across the thumbnail's width.

        """
        sprite = self.strip_sprite(animation)
        frame_rect = sprite.film_strip_widget.frame_layouts[animation, frame]
        screen = required(pygame.display.get_surface(), what='the display surface')
        row_y = sprite.rect.y + frame_rect.top - 4
        colors: set[tuple[int, int, int]] = set()
        for x in range(frame_rect.left, frame_rect.right):
            red, green, blue, _ = screen.get_at((sprite.rect.x + x, row_y))
            colors.add((red, green, blue))
        return colors

    def strip_position_off_the_frames(self, animation: str) -> tuple[int, int]:
        """A screen position on a film strip that is on none of its frames.

        Returns:
            tuple[int, int]: The position.

        Raises:
            LookupError: Every position of the strip is on a frame.

        """
        sprite = self.strip_sprite(animation)
        widget = sprite.film_strip_widget
        for strip_y in range(sprite.rect.height // 2, sprite.rect.height):
            for strip_x in range(sprite.rect.width - 1, 0, -1):
                if widget.get_frame_at_position((strip_x, strip_y)) is None:
                    return (sprite.rect.x + strip_x, sprite.rect.y + strip_y)
        raise LookupError(animation)

    def write_picture(self, path: Path, *, color: tuple[int, int, int]) -> Path:
        """Write a PNG the canvas's size, all one color.

        Returns:
            Path: The PNG.

        """
        canvas = self.scene.canvas
        picture = pygame.Surface((canvas.pixels_across, canvas.pixels_tall))
        picture.fill(color)
        pygame.image.save(picture, str(path))
        return path

    def drop_file_at(self, path: Path, *, position: tuple[int, int]) -> None:
        """Drop a file at a screen position, as from the desktop, then settle.

        A drop carries no position: the handler reads the frame's polled mouse position. So the
        hand moves there first, a posted motion the frame's snapshot follows, and the drop comes
        in the same frame; both are posted as the player's input (``post_input_event``) and
        reach the scene through the engine's own frame. The hand then moves back.

        Raises:
            ValueError: The editor's snapshots do not follow the posted input
                (``running_editor_with_posted_input`` opens one that does), so the drop would
                land wherever the live pointer is.

        """
        if self.posted_input is None:
            message = (
                'drop_file_at needs an editor whose snapshots follow the posted input: open it'
                ' with running_editor_with_posted_input'
            )
            raise ValueError(message)
        pointer_before = self.mouse_position
        self.run_frame(
            self.motion_to(position), pygame.event.Event(pygame.DROPFILE, file=str(path))
        )
        # The hand moves away again: a pointer left over the canvas highlights it
        self.run_frame(self.motion_to(pointer_before))
        self.settle()

    def motion_to(
        self, position: tuple[int, int], *, buttons: tuple[int, int, int] = (0, 0, 0)
    ) -> pygame.event.Event:
        """A mouse motion from where the mouse is to a screen position, which it then is at.

        Returns:
            pygame.event.Event: The motion.

        """
        motion = pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=position,
            rel=(position[0] - self.mouse_position[0], position[1] - self.mouse_position[1]),
            buttons=buttons,
        )
        self.mouse_position = position
        return motion

    def canvas_screen_rgb(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The color on the screen at a point of the canvas (canvas coordinates).

        What the player sees, not the canvas's own image: a canvas repainted but never marked to
        redraw keeps its old picture on the screen, and only the screen shows that.
        """
        canvas = self.scene.canvas
        red, green, blue, _ = required(
            pygame.display.get_surface(), what='the display surface'
        ).get_at((
            canvas.rect.x + x,
            canvas.rect.y + y,
        ))
        return (red, green, blue)

    def canvas_screen_digest(self) -> str:
        """A short digest of the screen over the canvas, to compare without printing its bytes."""
        return hashlib.sha256(self.canvas_screen_bytes()).hexdigest()[:SCREEN_DIGEST_LENGTH]

    def canvas_screen_bytes(self) -> bytes:
        """The screen's RGB bytes over the canvas's rectangle (what the player sees of it)."""
        screen = required(pygame.display.get_surface(), what='the display surface')
        area = self.scene.canvas.rect.clip(screen.get_rect())
        return pygame.image.tobytes(screen.subsurface(area), 'RGB')


class UndoingEditor(RunningEditor):
    """The running editor with mouse clicks, film strip clicks and the undo and redo keys.

    It also says what one undo must restore: every frame's pixels and the selection.
    """

    def click(self, position: tuple[int, int]) -> None:
        """Click the left mouse button at a screen position, then let the editor settle."""
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
        self.settle()

    def move_mouse(
        self, position: tuple[int, int], *, buttons: tuple[int, int, int] = (0, 0, 0)
    ) -> None:
        """Move the mouse to a screen position (buttons held as ``buttons`` says), in one frame."""
        self.run_frame(self.motion_to(position, buttons=buttons))

    def mouse_down(self, position: tuple[int, int], *, button: int = 1) -> None:
        """Press a mouse button at a screen position (held until ``mouse_up``), in one frame."""
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=button))

    def mouse_up(self, position: tuple[int, int], *, button: int = 1) -> None:
        """Release a mouse button at a screen position, in one frame."""
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=button))

    def press_button(self, position: tuple[int, int], *, button: int) -> None:
        """Press and release a mouse button at a screen position, then settle."""
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            self.run_frame(pygame.event.Event(event_type, pos=position, button=button))
        self.settle()

    def preview_position(self, animation: str) -> tuple[int, int]:
        """The screen position of the center of an animation's live preview in its film strip.

        Returns:
            tuple[int, int]: The position.

        """
        sprite = self.strip_sprite(animation)
        preview_rect = sprite.film_strip_widget.preview_rects[animation]
        return (sprite.rect.x + preview_rect.centerx, sprite.rect.y + preview_rect.centery)

    def strip_position_off_frames_and_previews(self, animation: str) -> tuple[int, int]:
        """A screen position on a film strip that is on none of its frames, nor its preview.

        Returns:
            tuple[int, int]: The position.

        Raises:
            LookupError: Every position of the strip is on a frame or the preview.

        """
        sprite = self.strip_sprite(animation)
        widget = sprite.film_strip_widget
        for strip_y in range(sprite.rect.height // 2, sprite.rect.height):
            for strip_x in range(sprite.rect.width - 1, 0, -1):
                strip_position = (strip_x, strip_y)
                if (
                    widget.get_frame_at_position(strip_position) is None
                    and widget.get_preview_at_position(strip_position) is None
                ):
                    return (sprite.rect.x + strip_x, sprite.rect.y + strip_y)
        raise LookupError(animation)

    def strip_screen_digest(self, animation: str) -> str:
        """A short digest of the screen over a film strip (what the player sees of it).

        Returns:
            str: The digest.

        """
        screen = required(pygame.display.get_surface(), what='the display surface')
        area = self.strip_sprite(animation).rect.clip(screen.get_rect())
        screen_bytes = pygame.image.tobytes(screen.subsurface(area), 'RGB')
        return hashlib.sha256(screen_bytes).hexdigest()[:SCREEN_DIGEST_LENGTH]

    def press_and_settle(self, key: int) -> None:
        """Press and release a key, then settle (a quit is asked for on the next frame)."""
        self.press_key(key)
        self.settle()

    def empty_place(self) -> tuple[int, int]:
        """A screen position with no sprite under it.

        Returns:
            tuple[int, int]: The position.

        """
        width, height = self.scene.screen_width, self.scene.screen_height
        return next(
            (x, y)
            for y in range(height - 2, 0, -7)
            for x in range(width - 2, 0, -7)
            if not self.scene.sprites_at_position(pos=(x, y))
        )

    def press_with_control(self, key: int) -> None:
        """Press a key with Control held (Ctrl+Z undoes, Ctrl+Y redoes), then settle."""
        held = {
            'key': key,
            'mod': pygame.KMOD_LCTRL,
            'unicode': pygame.key.name(key),
            'scancode': 0,
        }
        self.run_frame(
            pygame.event.Event(pygame.KEYDOWN, **held), pygame.event.Event(pygame.KEYUP, **held)
        )
        self.settle()

    def click_tab(self, *, animation: str, tab_class_name: str) -> None:
        """Click a film strip's tab: FilmStripTab adds an animation, FilmTabWidget a frame."""
        sprite = self.strip_sprite(animation)
        (tab,) = [
            tab
            for tab in sprite.film_strip_widget.film_tabs
            if type(tab).__name__ == tab_class_name
        ][:1]
        self.click((sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery))

    def click_frame(self, *, animation: str, frame: int) -> None:
        """Click a frame's thumbnail in its film strip."""
        self.click(self.frame_position(animation=animation, frame=frame))

    def canvas_point(self, *, x: int, y: int) -> tuple[int, int]:
        """The screen position of the center of a canvas pixel.

        Returns:
            tuple[int, int]: The position.

        """
        canvas = self.scene.canvas
        return (
            canvas.rect.x + x * canvas.pixel_width + canvas.pixel_width // 2,
            canvas.rect.y + y * canvas.pixel_height + canvas.pixel_height // 2,
        )

    def choose_color(self, color: tuple[int, int, int]) -> None:
        """Make ``color`` (opaque) the color the canvas paints with."""
        red, green, blue = color
        self.scene.apply_color(red=red, green=green, blue=blue, alpha=255)

    def paint(self, *, x: int, y: int, color: tuple[int, int, int]) -> None:
        """Paint one canvas pixel in ``color`` with a click, then settle."""
        self.choose_color(color)
        self.click(self.canvas_point(x=x, y=y))

    def drag(self, pixels: list[tuple[int, int]], *, color: tuple[int, int, int]) -> None:
        """Paint a stroke over canvas pixels in ``color`` with one mouse drag, then settle."""
        self.choose_color(color)
        points = [self.canvas_point(x=x, y=y) for x, y in pixels]
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=points[0], button=1))
        for previous, point in itertools.pairwise(points):
            self.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=point,
                    rel=(point[0] - previous[0], point[1] - previous[1]),
                    buttons=(1, 0, 0),
                )
            )
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=points[-1], button=1))
        self.settle()

    def pixel_at(self, *, x: int, y: int) -> tuple[int, int, int]:
        """The RGB of a pixel of the frame on the canvas.

        Returns:
            tuple[int, int, int]: The color.

        """
        red, green, blue, *_ = self.scene.canvas.canvas_interface.get_pixel_at(x, y)
        return (red, green, blue)

    def state(self) -> tuple[dict[str, tuple[str, ...]], tuple[str, int]]:
        """What one undo must restore: every frame's pixels, by animation, and the selection.

        Returns:
            tuple: Each animation's frames, in order, as digests of their pixels, and the
            editor's selected (animation, frame).

        """
        frames_by_animation = {
            name: tuple(
                hashlib.sha256(repr(frame.get_pixel_data()).encode()).hexdigest()
                for frame in frames
            )
            for name, frames in self.scene.canvas.animated_sprite.animation_data.items()
        }
        return frames_by_animation, (self.scene.selected_animation, self.scene.selected_frame)


def _key_event(*, event_type: int, key: int, modifiers: int = 0) -> pygame.event.Event:
    """Return a key event for a key, with these modifiers held (none by default).

    The scancode is the key's US QWERTY position (``qwerty_scancode``), so the frame's
    snapshot can follow the key held (``PostedPolledInput``).

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(
        event_type,
        key=key,
        mod=modifiers,
        unicode=pygame.key.name(key),
        scancode=qwerty_scancode(key=key),
    )


@contextlib.contextmanager
def running_editor_manager(
    *,
    input_mode: InputMode = InputMode.JOYSTICK,
    stand_in_devices: Sequence[DeviceDescriptor] | None = None,
    extra_arguments: Sequence[str] = (),
) -> Generator[object]:
    """Run the real editor in the engine's frame harness, and stop it afterwards.

    Lucid Circuit is off: the editor would otherwise start its AI worker process for nothing.

    Args:
        input_mode: The run's ``--input-mode`` (the golden harness's default, joystick).
        stand_in_devices: Stand-in devices plugged in from the start, or None for none
            (``running_editor_with_devices`` drives them).
        extra_arguments: More command-line arguments for the editor (``--file PATH``).

    Yields:
        The frame manager (its ``active_scene`` is the editor).

    """
    from bitmappy.editor import BitmapEditorScene
    from glitchygames.replay.tools.golden_traces import golden_game

    with golden_game(
        scene_class=BitmapEditorScene,
        random_seed=1,
        extra_arguments=['--no-lucid-circuit', *extra_arguments],
        input_mode=input_mode,
        stand_in_devices=stand_in_devices,
    ) as manager:
        try:
            yield manager
        finally:
            # The run ends as the editor's cleanup() would: the canvas shows the mouse cursor it
            # hid while hovered (tests/leaked_state_guard.py fails a test that ends with it hidden)
            scene = manager.active_scene
            if isinstance(scene, BitmapEditorScene):
                scene.canvas.end_hover()


class DeviceDrivenEditor(RunningEditor):
    """The running editor on stand-in devices, whose posted events the frame's snapshot shows.

    Each posted event is followed by the session's ``PostedPolledInput``, so the frame's input
    snapshot (``current_input()``) agrees with the events, layer by layer, as a real pad's does.
    The events reach the editor through the engine's own dispatch (``InputDevices.dispatches``:
    in auto mode a mapped pad's joystick-layer copy is dropped, rule 1).
    """

    def __init__(self, manager, *, posted_input: PostedPolledInput | None = None) -> None:
        """Hold the frame manager, its editor and the posted input the snapshots show.

        Raises:
            ValueError: No posted input is given: this editor's snapshots must follow it.

        """
        if posted_input is None:
            message = 'A device-driven editor needs the posted input its snapshots follow'
            raise ValueError(message)
        super().__init__(manager, posted_input=posted_input)
        self.posted_input: PostedPolledInput = posted_input

    @property
    def engine(self) -> GoldenTraceEngine:
        """The running engine (the harness's)."""
        return required(self.manager.game_engine, what="the running editor's engine")

    def controller_press(self, *, instance_id: int, button: int) -> None:
        """Press and release a controller-layer button in one frame."""
        self.run_frame(
            controller_button(instance_id=instance_id, button=button, pressed=True),
            controller_button(instance_id=instance_id, button=button, pressed=False),
        )

    def controller_axis(self, *, instance_id: int, axis: int, value: int) -> None:
        """Move a controller-layer axis (int scale; triggers 0..32767), then run a frame."""
        self.run_frame(
            pygame.event.Event(
                pygame.CONTROLLERAXISMOTION, instance_id=instance_id, axis=axis, value=value
            )
        )

    def unplug(self, *, instance_id: int) -> None:
        """Unplug a mapped pad, on both layers, as SDL announces it leaving."""
        self.engine.process_joystick_event(
            events.JoyDeviceRemovedEvent(pygame.JOYDEVICEREMOVED, instance_id=instance_id)
        )
        self.engine.process_controller_event(
            events.ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id)
        )

    def plug_in(self, *, device_index: int) -> None:
        """Plug a mapped pad in at a device index, on both layers, as SDL announces it."""
        self.engine.process_joystick_event(
            events.JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=device_index, guid='g')
        )
        self.engine.process_controller_event(
            events.ControllerDeviceAddedEvent(
                pygame.CONTROLLERDEVICEADDED, device_index=device_index, guid='g'
            )
        )

    def plug_in_new_device(self, *, descriptor: DeviceDescriptor) -> None:
        """Plug in a mapped pad the run did not start with, as SDL announces a new device.

        The run's stand-in registry learns the device first (as SDL would list it at its
        device index, a game controller), and the snapshots follow it from then on; then the
        device-added events arrive. A pad plugged back in under a new instance id is such a
        device too (SDL gives a replugged device a new instance id).

        Raises:
            TypeError: If the run's devices are not stand-ins.

        """
        from glitchygames.input.devices import IS_CONTROLLER_CALL, EnumerationAnswer
        from glitchygames.input.stand_in_devices import StandInDeviceRegistry
        from glitchygames.sources import active_sources

        registry = active_sources().devices()
        if not isinstance(registry, StandInDeviceRegistry):
            message = f'Only a run on stand-in devices can plug in a new one, not {registry!r}'
            raise TypeError(message)
        registry.add_descriptors(descriptors=[descriptor])
        registry.add_enumeration_answers(
            answers=[
                EnumerationAnswer(
                    call=IS_CONTROLLER_CALL, device_index=descriptor.device_index, value=True
                )
            ]
        )
        self.posted_input.plug_in(descriptor=descriptor)
        self.plug_in(device_index=descriptor.device_index)


def controller_button(*, instance_id: int, button: int, pressed: bool) -> pygame.event.Event:
    """Return a controller-layer button press or release, as SDL reports one.

    Returns:
        The CONTROLLERBUTTONDOWN (pressed) or CONTROLLERBUTTONUP event.

    """
    return pygame.event.Event(
        pygame.CONTROLLERBUTTONDOWN if pressed else pygame.CONTROLLERBUTTONUP,
        instance_id=instance_id,
        button=button,
    )


@contextlib.contextmanager
def running_editor_with_posted_input[EditorT: RunningEditor](
    editor_class: type[EditorT],
    *,
    descriptors: Sequence[DeviceDescriptor] | None = None,
    input_mode: InputMode = InputMode.JOYSTICK,
    extra_arguments: Sequence[str] = (),
) -> Generator[EditorT]:
    """Run the real editor, driven by posted input that its frames' snapshots show.

    Every event the editor's ``run_frame`` posts goes through ``post_input_event`` and is
    followed (``PostedPolledInput``), so the frame's snapshot (``current_input()``) agrees with
    the events as a real player's does: a key posted down is held, the mouse is where its last
    event put it. The engine's own frame delivers each event (``process_events``, through
    ``HeldPresses``), as it does a player's.

    Args:
        editor_class: The running editor to drive it with (``UndoingEditor`` for the mouse).
        descriptors: Stand-in devices plugged in from the start (tests/input/
            stand_in_devices.py names the usual ones), or None for the run's own live doors.
        input_mode: The run's ``--input-mode`` (the golden harness's default, joystick).
        extra_arguments: More command-line arguments for the editor (``--size 8x8``).

    Yields:
        The running editor.

    """
    from glitchygames.replay.tools.scripted_sessions import (
        PostedPolledInput,
        polled_input_follows,
    )

    posted_input = PostedPolledInput(descriptors=descriptors or ())
    with (
        running_editor_manager(
            input_mode=input_mode, stand_in_devices=descriptors, extra_arguments=extra_arguments
        ) as manager,
        polled_input_follows(posted_input),
    ):
        yield editor_class(manager, posted_input=posted_input)


@contextlib.contextmanager
def running_editor_with_devices(
    *,
    descriptors: Sequence[DeviceDescriptor],
    input_mode: InputMode = InputMode.AUTO,
) -> Generator[DeviceDrivenEditor]:
    """Run the real editor on stand-in devices, its snapshots following the posted events.

    Args:
        descriptors: The stand-in devices, plugged in from the start (tests/input/
            stand_in_devices.py names the usual ones).
        input_mode: The run's ``--input-mode`` (auto: a mapped pad on its controller layer).

    Yields:
        The running editor.

    """
    with running_editor_with_posted_input(
        DeviceDrivenEditor, descriptors=descriptors, input_mode=input_mode
    ) as editor:
        yield editor


def connected(descriptor: DeviceDescriptor) -> ConnectedInputDevice:
    """Return a stand-in device as the engine lists it in ``Scene.input_devices``.

    The device objects are the engine's replay stand-ins (glitchygames/input/devices.py), which
    answer from the descriptor: a CONTROLLER_KIND descriptor is a mapped pad with its controller
    layer, anything else a joystick with the joystick layer only.

    Returns:
        The device.

    """
    from tests.input.stand_in_devices import STAND_IN_PAD

    if descriptor.kind == STAND_IN_PAD.kind:
        controller = ReplayController(descriptor=descriptor)
        return ConnectedInputDevice(
            descriptor=descriptor, joystick=controller.as_joystick(), controller=controller
        )
    return ConnectedInputDevice(
        descriptor=descriptor, joystick=ReplayJoystick(descriptor=descriptor), controller=None
    )


def stand_in_pad(instance_id: int) -> DeviceDescriptor:
    """Return a mapped stand-in pad with this instance id.

    Returns:
        Its descriptor.

    """
    from tests.input.stand_in_devices import STAND_IN_PAD

    return dataclasses.replace(STAND_IN_PAD, instance_id=instance_id)


def editor_sees_stand_in_pads(mocker, *, instance_ids: Sequence[int]) -> None:
    """Make an editor built without an engine see these mapped stand-in pads plugged in.

    Such an editor's ``input_devices`` (the engine's device list) is otherwise empty, so every
    controller scan would drop the controllers a test sets up. The pads are the engine's own
    stand-in devices; only the list that holds them is put in place, as the zombies game's
    scene tests do.
    """
    from bitmappy.editor import BitmapEditorScene

    mocker.patch.object(
        BitmapEditorScene,
        'input_devices',
        new_callable=mocker.PropertyMock,
        return_value=[connected(stand_in_pad(instance_id)) for instance_id in instance_ids],
    )
