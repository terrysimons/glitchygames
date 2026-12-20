"""Debug overlay state: visibility, panel selection and a rolling frame-time history."""

from __future__ import annotations

import collections
import enum
import logging
import math
from typing import TYPE_CHECKING, Any

import pygame

from glitchygames.debug import panels
from glitchygames.fonts.font_manager import TextFont, bundled_font
from glitchygames.sprite_calls import sprite_method

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames.camera import Camera2D
    from glitchygames.debug.panels import DebugFrameInfo
    from glitchygames.debug.protocols import InspectedScene

log: logging.Logger = logging.getLogger('game.debug.overlay')

# The debug text's size at the default --font-size: --font-size, --font-dpi and --font-name apply
# to it as to every engine font (it was a fixed 13 loaded from the bundled Vera's file)
DEBUG_FONT_SIZE = panels.DEBUG_FONT_SIZE

# The overlay's keys: SceneManager.on_key_down_event and a watched replay's real keys
# (glitchygames/replay/driver.py) hand them to DebugOverlay.handle_key
TOGGLE_KEY = pygame.K_F3
NEXT_PANEL_KEY = pygame.K_F4
OVERLAY_KEYS: frozenset[int] = frozenset({TOGGLE_KEY, NEXT_PANEL_KEY})

PERFORMANCE_WINDOW_SECONDS = 5.0
GRAPH_WINDOW_SECONDS = panels.GRAPH_WINDOW_SECONDS  # the graph's time axis
FRAME_HISTORY_LENGTH = 5000  # 5 s at up to 1000 FPS
ONE_PERCENT = 0.01
# Summing frame times in floating point can land a hair above a window length that is
# exactly reached (for example 500 frames of 0.007 s sum to 3.500000000000011 s). Without
# this tolerance the boundary frame would be dropped, so the window would depend on rounding.
WINDOW_TOLERANCE_SECONDS = 1e-9


def load_debug_font() -> TextFont:
    """Return the debug text font (``DEBUG_FONT_SIZE``, relative to --font-size); callers keep it.

    Returns:
        The engine's cached font (pygame's font module must be initialized).

    """
    return bundled_font(bold=False, size=DEBUG_FONT_SIZE, relative=True)


class DebugPanel(enum.Enum):
    """Which panels the overlay draws; F4 cycles in declaration order.

    Attributes:
        ALL (str): Every panel is drawn.
        COLLISION (str): Collision hitbox outlines.
        PHYSICS (str): Velocity arrows and physics state.
        CAMERA (str): Camera position and bounds.
        PERFORMANCE (str): FPS readout, 1% low and frame-time graph.
        AUDIO (str): Audio engine header, audio-time graph, channels, buses and compile log.
        AI (str): The local AI's connection, models and requests.
        LIGHTING (str): The lighting step's figures, and the stages and parameters of the lit
            sprite under the mouse (or the first lit sprite).

    """

    ALL = 'all'
    COLLISION = 'collision'
    PHYSICS = 'physics'
    CAMERA = 'camera'
    PERFORMANCE = 'performance'
    AUDIO = 'audio'
    AI = 'ai'
    LIGHTING = 'lighting'


class DebugOverlay:
    """State for the engine's debug overlay (drawing lives in the panels module).

    The overlay is read-only: it never changes positions, velocities, camera state or
    sprite dirty flags.
    """

    def __init__(self, *, visible: bool = False) -> None:
        """Create the overlay with an empty frame history.

        Args:
            visible (bool): Whether the overlay starts drawn. Defaults to hidden.

        """
        self.is_visible = visible
        self.panel = DebugPanel.ALL
        self._frame_times: collections.deque[float] = collections.deque(
            maxlen=FRAME_HISTORY_LENGTH,
        )
        # Each frame's audio work in seconds by kind, one entry per entry of _frame_times (an
        # empty mapping when none was given), so the audio-time graph shares the frame-time
        # graph's x-axis (sound engine impl spec 10.5)
        self._audio_work: collections.deque[Mapping[str, float]] = collections.deque(
            maxlen=FRAME_HISTORY_LENGTH,
        )
        self._font: TextFont | None = None
        # Every debug_draw hook owner that raised, keyed by id(). Holding the owner keeps it
        # alive, so a freed object's id can never be reused by a new object and wrongly disable it.
        self._disabled_hook_owners: dict[int, object] = {}

    @property
    def font(self) -> TextFont:
        """The overlay's text font, loaded on first use (``load_debug_font``)."""
        if self._font is None:
            self._font = load_debug_font()
        return self._font

    def toggle(self) -> None:
        """Show the overlay if it is hidden, hide it if it is shown."""
        self.is_visible = not self.is_visible

    def handle_key(self, *, key: int) -> None:
        """Act on one of ``OVERLAY_KEYS``: ``TOGGLE_KEY`` toggles, ``NEXT_PANEL_KEY`` cycles.

        Args:
            key (int): The pressed key (any other key does nothing).

        """
        if key == TOGGLE_KEY:
            self.toggle()
        elif key == NEXT_PANEL_KEY:
            self.cycle_panel()

    def cycle_panel(self) -> None:
        """Advance to the next panel in declaration order, wrapping after the last one."""
        all_panels = list(DebugPanel)
        self.panel = all_panels[(all_panels.index(self.panel) + 1) % len(all_panels)]

    def shows(self, panel: DebugPanel) -> bool:
        """Report whether a panel should be drawn.

        Args:
            panel (DebugPanel): The panel to check.

        Returns:
            bool: True when the selected panel is ALL or the same as `panel`.

        """
        return self.panel in {DebugPanel.ALL, panel}

    def record_frame(
        self, *, frame_seconds: float, audio_work_by_kind: Mapping[str, float] | None = None
    ) -> None:
        """Append one frame's duration, and its audio work, to the history.

        Non-positive durations are ignored, since they cannot produce a meaningful FPS; their
        audio work is ignored with them, so the two histories stay aligned.

        Args:
            frame_seconds (float): How long the frame took, in seconds.
            audio_work_by_kind (Mapping[str, float] | None): The frame's audio work in seconds
                by kind (compile, decode, live_chunk, cache_read), or None for no work.

        """
        if frame_seconds > 0.0:
            self._frame_times.append(frame_seconds)
            self._audio_work.append({} if audio_work_by_kind is None else audio_work_by_kind)

    def frame_times(self) -> list[float]:
        """Return the recorded frame durations.

        Returns:
            list[float]: Frame durations in seconds, oldest first.

        """
        return list(self._frame_times)

    def current_fps(self) -> float | None:
        """Return the FPS implied by the newest frame.

        Returns:
            float | None: Frames per second, or None when no frame has been recorded.

        """
        return 1.0 / self._frame_times[-1] if self._frame_times else None

    def _window(self, window_seconds: float) -> list[float]:
        """Return the newest frames whose durations fit inside a time window.

        Frames are walked newest first, accumulating their durations. A frame is included
        while the running total stays within `window_seconds` (plus a rounding tolerance),
        and the walk stops at the first frame that would exceed it.

        Args:
            window_seconds (float): The window length in seconds.

        Returns:
            list[float]: The frames inside the window, oldest first.

        """
        selected_frame_times: list[float] = []
        running_total_seconds = 0.0
        for frame_seconds in reversed(self._frame_times):
            if running_total_seconds + frame_seconds > window_seconds + WINDOW_TOLERANCE_SECONDS:
                break
            running_total_seconds += frame_seconds
            selected_frame_times.append(frame_seconds)
        selected_frame_times.reverse()
        return selected_frame_times

    def one_percent_low_fps(
        self,
        *,
        window_seconds: float = PERFORMANCE_WINDOW_SECONDS,
    ) -> float | None:
        """Return the 1% low FPS over the newest window of frames.

        Takes the window from `_window`, then the slowest `max(1, ceil(0.01 * n))` of its
        `n` frames, and returns the mean of their FPS (1 / frame time).

        Args:
            window_seconds (float): The window length in seconds. Defaults to
                PERFORMANCE_WINDOW_SECONDS.

        Returns:
            float | None: The 1% low in frames per second, or None when the window is empty.

        """
        window_frame_times = self._window(window_seconds)
        if not window_frame_times:
            return None
        slowest_count = max(1, math.ceil(ONE_PERCENT * len(window_frame_times)))
        slowest_frame_times = sorted(window_frame_times, reverse=True)[:slowest_count]
        return sum(1.0 / frame_seconds for frame_seconds in slowest_frame_times) / slowest_count

    def graph_frame_times(self, *, window_seconds: float = GRAPH_WINDOW_SECONDS) -> list[float]:
        """Return the frame durations to plot in the frame-time graph.

        Args:
            window_seconds (float): The window length in seconds. Defaults to
                GRAPH_WINDOW_SECONDS.

        Returns:
            list[float]: Frame durations inside the window, oldest first.

        """
        return self._window(window_seconds)

    def graph_audio_work(
        self, *, window_seconds: float = GRAPH_WINDOW_SECONDS
    ) -> list[Mapping[str, float]]:
        """Return the audio work of the frames the frame-time graph plots.

        Args:
            window_seconds (float): The window length in seconds. Defaults to
                GRAPH_WINDOW_SECONDS.

        Returns:
            list[Mapping[str, float]]: Per frame inside the window, oldest first, the audio work
                in seconds by kind (aligned with `graph_frame_times`).

        """
        frame_count = len(self._window(window_seconds))
        if frame_count == 0:
            return []
        return list(self._audio_work)[-frame_count:]

    def draw(
        self,
        surface: pygame.Surface,
        *,
        scene: InspectedScene,
        screen_offset: tuple[int, int],
        frame_info: DebugFrameInfo,
    ) -> None:
        """Draw the selected panels, the mode line and game hooks onto the presented frame.

        The font is created on the first call only. Built-in panels do not catch errors;
        game hooks that raise are logged once and disabled.

        Args:
            surface (pygame.Surface): The presented frame to draw onto.
            scene (InspectedScene): The active scene (needs `camera`; may have `all_sprites`,
                `collisions`).
            screen_offset (tuple[int, int]): Extra offset applied to the whole frame.
            frame_info (DebugFrameInfo): Per-frame engine readings (FPS target, audio, rumble,
                shake, mouse).

        """
        font = self.font
        camera = scene.camera

        if self.shows(DebugPanel.COLLISION):
            panels.draw_collision_panel(
                surface=surface,
                scene=scene,
                screen_offset=screen_offset,
                font=font,
            )
        if self.shows(DebugPanel.PHYSICS):
            panels.draw_physics_panel(
                surface=surface,
                scene=scene,
                screen_offset=screen_offset,
                font=font,
            )
        if self.shows(DebugPanel.CAMERA):
            panels.draw_camera_panel(
                surface=surface,
                camera=camera,
                screen_offset=screen_offset,
                font=font,
                frame_info=frame_info,
            )
        if self.shows(DebugPanel.PERFORMANCE):
            panels.draw_performance_panel(
                surface=surface,
                overlay=self,
                font=font,
                frame_info=frame_info,
            )
        if self.panel is DebugPanel.AUDIO:
            panels.draw_audio_panel(
                surface=surface,
                overlay=self,
                font=font,
                frame_info=frame_info,
            )
        elif self.panel is DebugPanel.AI:
            panels.draw_ai_panel(surface=surface, font=font, frame_info=frame_info)
        elif self.panel is DebugPanel.LIGHTING:
            panels.draw_lighting_panel(
                surface=surface,
                overlay=self,
                info=frame_info,
                scene=scene,
                screen_offset=screen_offset,
            )
        elif self.panel is DebugPanel.ALL:
            # All panels: the Audio panel contributes only its header, below the camera panel's
            # lines (sound engine feature spec 11.1.1)
            panels.draw_audio_header(
                surface=surface,
                font=font,
                frame_info=frame_info,
                top=panels.ALL_PANEL_AUDIO_HEADER_TOP,
            )
        panels.draw_mode_line(
            surface=surface,
            font=font,
            panel=self.panel,
            inspected_scene_label=frame_info.inspected_scene_label,
        )

        # The Performance, Audio, AI and Lighting panels are text, graphs and pictures over the
        # whole screen: game annotations would sit on top of them
        if self.panel not in {
            DebugPanel.PERFORMANCE,
            DebugPanel.AUDIO,
            DebugPanel.AI,
            DebugPanel.LIGHTING,
        }:
            self._call_hooks(surface=surface, scene=scene, camera=camera)

    def _call_hooks(
        self, *, surface: pygame.Surface, scene: InspectedScene, camera: Camera2D
    ) -> None:
        """Call `debug_draw` on the scene and on every sprite that has one."""
        hook_owners: list[Any] = [scene, *getattr(scene, 'all_sprites', ())]
        for hook_owner in hook_owners:
            if id(hook_owner) in self._disabled_hook_owners:
                continue
            # A sprite of any kind may be in the group: asked first (glitchygames/sprite_calls.py)
            debug_draw = sprite_method(hook_owner, 'debug_draw')
            if debug_draw is None:
                continue
            try:
                debug_draw(surface, camera)
            except Exception:
                log.exception('Debug hook %r failed; disabling it', hook_owner)
                self._disabled_hook_owners[id(hook_owner)] = hook_owner
