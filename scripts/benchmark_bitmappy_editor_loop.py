r"""Time Bitmappy's whole editor loop, frame by frame: idle, hovering, click-painting and dragging.

Runs the real editor (``BitmapEditorScene``) under the engine's frame harness
(``glitchygames.replay.tools.golden_traces.golden_game``: the real SceneManager frame, events,
update, draw and present, without pacing), on a 64x64 canvas at the default window size
(800x480, so 5x5 cells), and times every frame. Mouse input is posted as real pygame events, so
it reaches the canvas the way a player's does. For each sprite it times:

- ``idle``: frames with no input (the canvas redraws only when marked dirty, so these show
  whether anything redraws it every frame; the redraw count is printed);
- ``hover``: the mouse moving over the canvas with no button held, one pixel per frame (each
  frame outlines a new pixel, so each redraws the canvas);
- ``hover in a pixel``: the mouse moving inside one canvas pixel, one screen pixel per frame (the
  outlined pixel does not change, so these frames redraw nothing);
- ``click``: a click, button down on one frame and up on the next, at a new pixel each time;
- ``drag 1/frame``: a drag across 63 pixels, one motion event per frame;
- ``drag 4/frame``: the same drag, four motion events per frame (a fast mouse);
- ``drag end``: the button-up frame that ends each drag (the stroke's flush and undo);
- ``hover, onion``: the ``hover`` frames with two more frames of the same sprite in the
  animation, both onion skinned at the default translucency (each redraw draws both onion frames
  under the current one).
- ``hold M``: M pressed on one frame and released on the next, again and again (each press and
  each release shows transparency as magenta or as the checkerboard again: one canvas redraw
  each).

Each drag kind starts from the sprite freshly loaded, so every drag paints pixels not yet painted.
Two sprites: ``typical`` (half transparent, half opaque) and ``translucent`` (a third each
transparent, opaque and half-transparent pixels, the canvas's dearest redraw).

The canvas's drag handler is timed per event, and every drag frame records whether it ended
with the frame's image (so its film strip thumbnail and default hitbox) behind its pixels: the
frame's image not yet showing the last painted pixel (``stale`` frames). The editor rebuilds a
painted frame's image once a frame, before drawing (``rebuild_frame_painted_by_drag``), so there
are none; before that change the drag rebuilt it on every third drag event only.

Run from a checkout (any commit with the frame harness); to compare commits, run it in each
checkout, alternating, with ``--label`` naming each::

    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
        uv run python -m scripts.benchmark_bitmappy_editor_loop --label after
    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
        uv run python -m scripts.benchmark_bitmappy_editor_loop \
        --label after --json results.jsonl

Prints one row per sprite and phase: frames timed, median and 95th percentile frame time in
milliseconds, and canvas redraws; then the drag handler's per-event times and stale frames.
``--json PATH`` appends the same rows as JSON lines, for comparing runs.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable

    import pygame

    from bitmappy.animated_canvas import AnimatedCanvasSprite
    from bitmappy.editor import BitmapEditorScene
    from glitchygames.events import MouseMotionEvent
    from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager
    from glitchygames.sprites import BitmappySprite

CANVAS_SIZE = '64x64'
CANVAS_PIXELS = 64
CLICK_ROW = 10
DRAG_ROW = 20
DRAG_PIXELS = 63
FAST_DRAG_EVENTS_PER_FRAME = 4
WARM_UP_FRAMES = 10
PAINT_COLOR = (200, 10, 10, 255)
OPAQUE_COLOR = (40, 90, 200, 255)
TRANSLUCENT_COLOR = (10, 200, 10, 128)
MILLISECONDS_PER_SECOND = 1000
PERCENTILE_CUTS = 20
NINETY_FIFTH_PERCENTILE_CUT = 18
LEFT_BUTTON = 1
ONION_FRAMES = 2
HOLD_M_PRESSES = 20


def sprite_pixels(*, kind: str, transparent: tuple[int, ...]) -> list[tuple[int, ...]]:
    """Return a 64x64 frame's pixels for one kind of sprite.

    Args:
        kind: ``typical`` (the left half transparent, the right half opaque) or ``translucent``
            (a third each transparent, opaque and half-transparent, in diagonal stripes).
        transparent: The transparency key.

    Returns:
        The pixels, row by row.

    """
    if kind == 'typical':
        return [
            transparent if index % CANVAS_PIXELS < CANVAS_PIXELS // 2 else OPAQUE_COLOR
            for index in range(CANVAS_PIXELS * CANVAS_PIXELS)
        ]
    stripes = (transparent, OPAQUE_COLOR, TRANSLUCENT_COLOR)
    return [
        stripes[(index // CANVAS_PIXELS + index) % len(stripes)]
        for index in range(CANVAS_PIXELS * CANVAS_PIXELS)
    ]


def percentile_95(values: list[float]) -> float:
    """Return the 95th percentile of the values (the largest one when there are too few).

    Returns:
        The percentile.

    """
    if len(values) < PERCENTILE_CUTS:
        return max(values)
    return statistics.quantiles(values, n=PERCENTILE_CUTS)[NINETY_FIFTH_PERCENTILE_CUT]


class EditorLoop:
    """The running editor, its canvas instrumented, and the frames it times."""

    def __init__(self, *, manager: GoldenTraceSceneManager) -> None:
        """Start a 64x64 canvas; count its redraws and time its drag handler.

        Args:
            manager: The frame harness's scene manager, the editor active.

        """
        import pygame

        self.pygame = pygame
        self.manager = manager
        scene = cast('BitmapEditorScene', manager.active_scene)
        scene.on_new_file_event(CANVAS_SIZE)
        self.canvas: AnimatedCanvasSprite = scene.canvas
        self.redraws = 0
        self.drag_event_seconds: list[float] = []
        self.stale_drag_frames = 0
        renderer = self.canvas.canvas_renderer
        self._original_redraw = renderer.force_redraw
        self._original_drag = self.canvas.on_left_mouse_drag_event
        renderer.force_redraw = self._counted_redraw
        self.canvas.on_left_mouse_drag_event = self._timed_drag

    def _counted_redraw(self, sprite: BitmappySprite) -> pygame.Surface:
        """Redraw the canvas, counting the redraw.

        Returns:
            The canvas's new image.

        """
        self.redraws += 1
        return self._original_redraw(sprite)

    def _timed_drag(self, event: MouseMotionEvent, trigger: object) -> None:
        """Run the canvas's drag handler, timing it."""
        start = time.perf_counter()
        self._original_drag(event, trigger)
        self.drag_event_seconds.append(time.perf_counter() - start)

    def record_stale_frame(self, *, x: int, y: int) -> None:
        """Count the frame just run as stale if the frame's image does not show a painted pixel."""
        canvas = self.canvas
        frame = canvas.animated_sprite.frames[canvas.current_animation][canvas.current_frame]
        if tuple(frame.read_only_image.get_at((x, y))) != PAINT_COLOR:
            self.stale_drag_frames += 1

    def load(self, *, kind: str) -> None:
        """Put a sprite's pixels on the canvas's frame and settle the display."""
        from glitchygames.color import TRANSPARENCY_KEY_COLOR

        canvas = self.canvas
        pixels = sprite_pixels(kind=kind, transparent=TRANSPARENCY_KEY_COLOR)
        frame = canvas.animated_sprite.frames[canvas.current_animation][canvas.current_frame]
        frame.set_pixel_data(pixels)
        canvas.pixels = list(pixels)
        canvas.active_color = PAINT_COLOR
        canvas.dirty = 1
        for _ in range(WARM_UP_FRAMES):
            self.manager.run_frame()

    def add_onion_frames(self, *, kind: str) -> None:
        """Add ``ONION_FRAMES`` frames of the sprite after the current one, all onion skinned."""
        import pygame

        from bitmappy.onion_skinning import get_onion_skinning_manager
        from glitchygames.color import TRANSPARENCY_KEY_COLOR
        from glitchygames.sprites.frame import SpriteFrame

        canvas = self.canvas
        frames = canvas.animated_sprite.frames[canvas.current_animation]
        size = frames[canvas.current_frame].read_only_image.get_size()
        pixels = sprite_pixels(kind=kind, transparent=TRANSPARENCY_KEY_COLOR)
        onion = get_onion_skinning_manager()
        onion.global_onion_skinning_enabled = True
        for _ in range(ONION_FRAMES):
            frame = SpriteFrame(surface=pygame.Surface(size, pygame.SRCALPHA))
            frame.set_pixel_data(pixels)
            frames.append(frame)
        # Through the manager, so the marks are on these frames (it follows the sprite's frames,
        # and a mark written straight into its dict would land on frames it has not seen)
        marks = onion.get_animation_onion_state(canvas.current_animation)
        marks.update(dict.fromkeys(range(len(frames) - ONION_FRAMES, len(frames)), True))
        onion.set_animation_onion_state(canvas.current_animation, marks)
        canvas.dirty = 1
        for _ in range(WARM_UP_FRAMES):
            self.manager.run_frame()

    def remove_onion_frames(self) -> None:
        """Take the onion frames out again and turn their onion skinning off."""
        from bitmappy.onion_skinning import get_onion_skinning_manager

        canvas = self.canvas
        frames = canvas.animated_sprite.frames[canvas.current_animation]
        del frames[-ONION_FRAMES:]
        get_onion_skinning_manager().set_animation_onion_state(canvas.current_animation, {})
        canvas.dirty = 1
        self.manager.run_frame()

    def cell_center(self, *, x: int, y: int) -> tuple[int, int]:
        """Return the screen position of a canvas pixel's center.

        Returns:
            The position.

        """
        canvas = self.canvas
        return (
            int(canvas.rect.x + x * canvas.pixel_width + canvas.pixel_width // 2),
            int(canvas.rect.y + y * canvas.pixel_height + canvas.pixel_height // 2),
        )

    def frame(self, *, events: list[pygame.event.Event]) -> float:
        """Post the events and run one frame.

        Returns:
            The frame's time in seconds.

        """
        for event in events:
            self.pygame.event.post(event)
        start = time.perf_counter()
        self.manager.run_frame()
        return time.perf_counter() - start

    def button(self, *, kind: int, position: tuple[int, int]) -> pygame.event.Event:
        """Return a left-button event at a position.

        Returns:
            The event.

        """
        return self.pygame.event.Event(kind, pos=position, button=LEFT_BUTTON)

    def motion(
        self, *, position: tuple[int, int], previous: tuple[int, int], held: bool
    ) -> pygame.event.Event:
        """Return a motion event, the left button held or not.

        Returns:
            The event.

        """
        relative = (position[0] - previous[0], position[1] - previous[1])
        buttons = (1, 0, 0) if held else (0, 0, 0)
        return self.pygame.event.Event(
            self.pygame.MOUSEMOTION, pos=position, rel=relative, buttons=buttons
        )


def hover_in_a_pixel_frames(*, loop: EditorLoop) -> list[float]:
    """Move the mouse to and fro inside one canvas pixel, no button held, one step per frame.

    Returns:
        The frames' times in seconds.

    """
    seconds: list[float] = []
    center_x, center_y = loop.cell_center(x=1, y=DRAG_ROW)
    offsets = [-1, 0, 1, 0]
    previous = (center_x, center_y)
    for frame in range(DRAG_PIXELS):
        position = (center_x + offsets[frame % len(offsets)], center_y)
        motion = loop.motion(position=position, previous=previous, held=False)
        seconds.append(loop.frame(events=[motion]))
        previous = position
    return seconds


def hold_m_frames(*, loop: EditorLoop) -> list[float]:
    """Press M on one frame and release it on the next, ``HOLD_M_PRESSES`` times.

    Returns:
        The press and release frames' times in seconds.

    """
    pygame = loop.pygame
    seconds: list[float] = []
    for _ in range(HOLD_M_PRESSES):
        for kind in (pygame.KEYDOWN, pygame.KEYUP):
            key = pygame.event.Event(kind, key=pygame.K_m, mod=0, unicode='m', scancode=0)
            seconds.append(loop.frame(events=[key]))
    return seconds


def hover_frames(*, loop: EditorLoop) -> list[float]:
    """Move the mouse across a canvas row, no button held, one pixel per frame.

    Returns:
        The frames' times in seconds.

    """
    seconds: list[float] = []
    previous = loop.cell_center(x=0, y=DRAG_ROW)
    for x in range(1, DRAG_PIXELS + 1):
        position = loop.cell_center(x=x, y=DRAG_ROW)
        motion = loop.motion(position=position, previous=previous, held=False)
        seconds.append(loop.frame(events=[motion]))
        previous = position
    return seconds


def click_frames(*, loop: EditorLoop, clicks: int) -> list[float]:
    """Click at a new pixel each time: button down on one frame, up on the next.

    Returns:
        The frames' times in seconds.

    """
    pygame = loop.pygame
    seconds: list[float] = []
    for click in range(clicks):
        position = loop.cell_center(x=click % CANVAS_PIXELS, y=CLICK_ROW)
        down = loop.button(kind=pygame.MOUSEBUTTONDOWN, position=position)
        up = loop.button(kind=pygame.MOUSEBUTTONUP, position=position)
        seconds.extend((loop.frame(events=[down]), loop.frame(events=[up])))
    return seconds


def drag_frames(
    *, loop: EditorLoop, drags: int, events_per_frame: int, drag_end_seconds: list[float]
) -> list[float]:
    """Drag across a canvas row, each drag on a row of its own, ``events_per_frame`` per frame.

    Returns:
        The motion frames' times in seconds (each button-up frame's goes to ``drag_end_seconds``).

    """
    pygame = loop.pygame
    seconds: list[float] = []
    for drag in range(drags):
        row = DRAG_ROW + drag % (CANVAS_PIXELS - DRAG_ROW)
        previous = loop.cell_center(x=0, y=row)
        loop.frame(events=[loop.button(kind=pygame.MOUSEBUTTONDOWN, position=previous)])
        for first in range(1, DRAG_PIXELS + 1, events_per_frame):
            events: list[pygame.event.Event] = []
            last = min(first + events_per_frame, DRAG_PIXELS + 1) - 1
            for x in range(first, last + 1):
                position = loop.cell_center(x=x, y=row)
                events.append(loop.motion(position=position, previous=previous, held=True))
                previous = position
            seconds.append(loop.frame(events=events))
            loop.record_stale_frame(x=last, y=row)
        up = loop.button(kind=pygame.MOUSEBUTTONUP, position=previous)
        drag_end_seconds.append(loop.frame(events=[up]))
    return seconds


def time_phases(
    *, loop: EditorLoop, kind: str, idle_frames: int, clicks: int, drags: int
) -> dict[str, tuple[list[float], int | None]]:
    """Time each phase on one sprite.

    Returns:
        Each phase's frame times (seconds) and canvas redraws (None for ``drag end``, whose
        frames are spread between the drags').

    """
    phases: dict[str, tuple[list[float], int | None]] = {}

    def timed(name: str, run: Callable[[], list[float]]) -> None:
        redraws_before = loop.redraws
        seconds = run()
        phases[name] = (seconds, loop.redraws - redraws_before)

    loop.load(kind=kind)
    timed('idle', lambda: [loop.frame(events=[]) for _ in range(idle_frames)])
    timed('hover', lambda: hover_frames(loop=loop))
    timed('hover in a pixel', lambda: hover_in_a_pixel_frames(loop=loop))
    timed('click', lambda: click_frames(loop=loop, clicks=clicks))
    drag_end_seconds: list[float] = []
    loop.drag_event_seconds.clear()
    loop.stale_drag_frames = 0
    for name, events_per_frame in (
        ('drag 1/frame', 1),
        ('drag 4/frame', FAST_DRAG_EVENTS_PER_FRAME),
    ):
        loop.load(kind=kind)
        timed(
            name,
            lambda events_per_frame=events_per_frame: drag_frames(
                loop=loop,
                drags=drags,
                events_per_frame=events_per_frame,
                drag_end_seconds=drag_end_seconds,
            ),
        )
    phases['drag end'] = (drag_end_seconds, None)
    loop.load(kind=kind)
    loop.add_onion_frames(kind=kind)
    timed('hover, onion', lambda: hover_frames(loop=loop))
    loop.remove_onion_frames()
    timed('hold M', lambda: hold_m_frames(loop=loop))
    return phases


def frame_row(*, label: str, sprite: str, phase: str, seconds: list[float]) -> dict[str, object]:
    """Return one printed (and saved) row: a phase's frame count, median and 95th percentile.

    Returns:
        The row.

    """
    frame_milliseconds = [value * MILLISECONDS_PER_SECOND for value in seconds]
    return {
        'label': label,
        'sprite': sprite,
        'phase': phase,
        'frames': len(frame_milliseconds),
        'median_ms': statistics.median(frame_milliseconds),
        'p95_ms': percentile_95(frame_milliseconds),
        'mean_ms': statistics.fmean(frame_milliseconds),
    }


def run(arguments: argparse.Namespace) -> list[dict[str, object]]:
    """Start the editor and time every sprite's phases.

    Returns:
        One row per sprite and phase, and per sprite the drag handler's per-event row.

    """
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    from bitmappy.editor import BitmapEditorScene
    from glitchygames.replay.tools.golden_traces import golden_game

    rows: list[dict[str, object]] = []
    with golden_game(scene_class=BitmapEditorScene, random_seed=1) as manager:
        loop = EditorLoop(manager=manager)
        for sprite in arguments.sprites:
            phases = time_phases(
                loop=loop,
                kind=sprite,
                idle_frames=arguments.idle_frames,
                clicks=arguments.clicks,
                drags=arguments.drags,
            )
            common = {'label': arguments.label, 'sprite': sprite}
            for phase, (seconds, redraws) in phases.items():
                rows.append({
                    **frame_row(**common, phase=phase, seconds=seconds),
                    'redraws': redraws,
                })
            handler_row = frame_row(
                **common, phase='drag handler per event', seconds=loop.drag_event_seconds
            )
            rows.append({**handler_row, 'stale_frames': loop.stale_drag_frames})
    return rows


def print_rows(*, rows: list[dict[str, object]]) -> None:
    """Write the rows as a table to standard output."""
    write = sys.stdout.write
    first = rows[0]
    write(f'{first["label"]}\n')
    write(f'{"sprite":<12} {"phase":<24} {"frames":>6} {"median ms":>10} {"p95 ms":>8}  extra\n')
    for row in rows:
        if 'stale_frames' in row:
            extra = f'stale frames {row["stale_frames"]}, mean {row["mean_ms"]:.3f} ms'
        elif row['redraws'] is not None:
            extra = f'redraws {row["redraws"]}'
        else:
            extra = ''
        write(
            f'{row["sprite"]:<12} {row["phase"]:<24} {row["frames"]:>6} '
            f'{row["median_ms"]:>10.3f} {row["p95_ms"]:>8.3f}  {extra}\n'
        )


def main() -> None:
    """Parse the options, run the benchmark, print the rows and save them if asked."""
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    parser.add_argument('--label', default='this checkout', help='names the run in its rows')
    parser.add_argument(
        '--idle-frames', type=int, default=240, help='idle frames (default: %(default)s)'
    )
    parser.add_argument('--clicks', type=int, default=64, help='clicks (default: %(default)s)')
    parser.add_argument(
        '--drags', type=int, default=8, help='drags of each kind (default: %(default)s)'
    )
    parser.add_argument(
        '--sprites',
        nargs='+',
        choices=('typical', 'translucent'),
        default=['typical', 'translucent'],
        help='the sprites to time (default: both)',
    )
    parser.add_argument(
        '--json', type=Path, default=None, help='append the rows to this JSON lines file'
    )
    arguments = parser.parse_args()
    rows = run(arguments)
    print_rows(rows=rows)
    if arguments.json is not None:
        with arguments.json.open('a', encoding='utf-8') as output:
            output.writelines(json.dumps(row) + '\n' for row in rows)


if __name__ == '__main__':
    main()
