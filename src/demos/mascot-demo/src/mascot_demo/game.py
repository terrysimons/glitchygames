"""The Mascot demo's scene: the Lucid Circuit owls to play with, one at a time.

Run it with the ``mascot-demo`` console script or ``python -m mascot_demo``.

Controls:

* Arrow keys, WASD or the numeric keypad move the owl in eight directions (two keys at once
  make a diagonal; keypad 7, 9, 1 and 3 are the diagonals on one key each). It
  plays ``walk_<direction>`` while it moves and ``idle_<direction>`` facing where it last went
  when it stops. Holding Space while moving plays ``fly_<direction>`` instead, and faster;
  holding Space alone hovers in place, playing ``fly_<direction>`` facing where it last went.
* 1 to 9 and 0 play the ten emotes (happy, laugh, love, surprised, confused, sad, angry, sleepy,
  thinking, idea), facing the viewer. An emote plays through once, then the owl returns to
  ``idle_<direction>``. Moving or Space cancels an emote, and an emote key pressed while a
  direction key or Space is held does nothing, so a held key never flickers an emote for one
  frame.
* Tab switches to the next owl in ``OWL_FILES`` (after the last, the first again), Shift+Tab to
  the previous one. The new owl takes over the position, facing and state (walking, flying,
  standing or the emote, which restarts).
* Esc (or Q) quits, as in every demo: the engine's own quit, not this scene's.

Every game object is a sprite: the owl on screen (``AnimatedSprite``, loaded from the TOML files in
``sprites/`` and drawn at an integer scale) and the lines of text. Movement is in ``dt_tick``
(by the frame's ``dt``), and the keys held are read from the frame's input snapshot
(``current_input()``), never from pygame.
"""

from __future__ import annotations

import enum
import math
from pathlib import Path
from typing import TYPE_CHECKING, Final, Self, cast, override

import pygame

from glitchygames.color import WHITE, YELLOW
from glitchygames.engine import GameEngine
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME
from glitchygames.input.state import current_input
from glitchygames.scenes import Scene
from glitchygames.sprites import SpriteFactory
from glitchygames.ui import TextLine
from mascot_demo.controls import (
    DEFAULT_FACING,
    EMOTE_OF_SCANCODE,
    FACING_OF_DIRECTION,
    SHIFT_MODIFIERS,
    SWITCH_SCANCODE,
    fly_is_held,
    held_direction,
)

if TYPE_CHECKING:
    import argparse

    from glitchygames.events.base import KeyEvent
    from glitchygames.sprites import AnimatedSprite

# The sprite files, package data read through the package's own path (never the repository's)
SPRITE_DIRECTORY: Final = Path(__file__).parent / 'sprites'
# The owls, in Tab's order: (name shown, sprite file)
OWL_FILES: Final[tuple[tuple[str, str], ...]] = (
    ('Nixie', 'nixie.toml'),
    ('Grimwire', 'grimwire.toml'),
    ('Triode', 'triode.toml'),
    ('Ohm', 'ohm.toml'),
    ('Hertz', 'hertz.toml'),
    ('Kelvin', 'kelvin.toml'),
    ('Henry', 'henry.toml'),
    ('Watt', 'watt.toml'),
    ('Farad', 'farad.toml'),
    ('Joule', 'joule.toml'),
    ('Diode', 'diode.toml'),
    ('Relay', 'relay.toml'),
    ('Fuse', 'fuse.toml'),
    ('Patch', 'patch.toml'),
    ('Hex', 'hex.toml'),
    ('Qubit', 'qubit.toml'),
    ('Ferro', 'ferro.toml'),
    ('Byte', 'byte.toml'),
    ('Retort', 'retort.toml'),
    ('Argent', 'argent.toml'),
    ('Athanor', 'athanor.toml'),
    ('Augur', 'augur.toml'),
    ('Nyx', 'nyx.toml'),
    ('Cantrip', 'cantrip.toml'),
    ('Wyrd', 'wyrd.toml'),
    ('Cinder', 'cinder.toml'),
    ('Bramble', 'bramble.toml'),
    ('Tempest', 'tempest.toml'),
    ('Lich', 'lich.toml'),
    ('Strix', 'strix.toml'),
    ('Glamour', 'glamour.toml'),
    ('Púca', 'puca.toml'),
    ('Ogham', 'ogham.toml'),
)

# The screen behind the owl: a gunmetal blue, dark enough for the owls' glow to read and light
# enough that dark-bodied owls do not vanish into it
BACKGROUND_COLOR: Final = (38, 54, 80)

# Every frame of every sprite file is this many pixels a side
FRAME_SIZE: Final = 32
# The owl is drawn at the largest whole scale that keeps it under about two fifths of the window's
# height: one scale step per this many pixels of window height (480 high: 6x, 192 pixels)
WINDOW_HEIGHT_PER_SCALE_STEP: Final = 80

# Pixels per second
WALK_SPEED: Final = 140.0
FLY_SPEED: Final = 260.0

# Text
FONT_SIZE: Final = 12
MARGIN: Final = 8
LINE_SPACING: Final = 4
# Pixels between the owl's feet and its name
NAME_GAP: Final = 6
LEGEND_LINES: Final[tuple[str, ...]] = (
    'Arrows / WASD / keypad: move     Space: fly (alone: hover)     Esc: quit',
    'Tab: next owl     Shift+Tab: previous owl',
    '1 happy  2 laugh  3 love  4 surprised  5 confused',
    '6 sad  7 angry  8 sleepy  9 thinking  0 idea',
)


class Pose(enum.Enum):
    """What the owl is doing, which names the animation it plays."""

    IDLE = 'idle'
    WALK = 'walk'
    FLY = 'fly'
    EMOTE = 'emote'


class Game(Scene):
    """The Mascot demo scene: the owls, one on screen (and loaded) at a time."""

    NAME = 'Mascot Demo'
    VERSION = '1.0'

    def __init__(
        self: Self,
        options: dict[str, object],
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Load the first owl, show it and put up the legend.

        Args:
            options (dict[str, object]): The options passed to the game.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]

        super().__init__(options=options, groups=groups)  # type: ignore[arg-type]
        self.background_color = BACKGROUND_COLOR
        self.font = cast(
            'pygame.font.Font',
            FontManager.pygame_font(
                font_config={'font_name': DEFAULT_FONT_NAME, 'font_size': FONT_SIZE}
            ),
        )
        self.owl_scale = max(1, self.screen_height // WINDOW_HEIGHT_PER_SCALE_STEP)
        # Only the owl on screen is loaded: each takes about a tenth of a second to load and
        # holds its scaled frames, so loading every owl up front would cost seconds at start
        # and memory for each owl added. Tab swaps the sprite for the next owl's
        self.active_index = 0
        self.active_owl = self._load_owl(index=self.active_index)
        # What the owl is doing, kept apart from the sprites so Tab hands it to the next owl
        self.facing = DEFAULT_FACING
        self.pose = Pose.IDLE
        self.emote_name: str | None = None
        self.owl_size = FRAME_SIZE * self.owl_scale
        self.position_x = self.screen_width / 2
        self.position_y = (self.screen_height - self.name_room()) / 2
        self.name_line = TextLine(
            font=self.font,
            text=self.active_owl.name,
            color=YELLOW,
            name='Owl name',
            groups=self.all_sprites,
        )
        self.legend_lines = [
            TextLine(
                font=self.font,
                text=line,
                color=WHITE,
                name=f'Legend line {line_number}',
                groups=self.all_sprites,
            )
            for line_number, line in enumerate(LEGEND_LINES)
        ]
        for line_number, legend_line in enumerate(self.legend_lines):
            legend_line.place(
                topleft=(MARGIN, MARGIN + line_number * (self.font.get_linesize() + LINE_SPACING))
            )
        self.show_active_owl(restart=True)

    @classmethod
    def args(cls, parser: argparse.ArgumentParser) -> None:
        """Add game-specific arguments to the global parser.

        Args:
            parser (argparse.ArgumentParser): The argument parser.

        """
        parser.add_argument(
            '-v',
            '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )

    def _load_owl(self: Self, *, index: int) -> AnimatedSprite:
        """Load one owl from its sprite file and add it to the scene at the demo's scale.

        Args:
            index: Its place in ``OWL_FILES``.

        Returns:
            The owl.

        """
        name, file_name = OWL_FILES[index]
        owl = SpriteFactory.load_sprite(filename=str(SPRITE_DIRECTORY / file_name))
        owl.name = name
        owl.scale = self.owl_scale
        # Always redrawn: the owl moves by setting its rect, which marks nothing dirty itself
        owl.dirty = 2
        self.all_sprites.add(owl)
        return owl

    def name_room(self: Self) -> int:
        """Return the height below the owl kept free for its name.

        Returns:
            Pixels: the name's gap and its line.

        """
        return NAME_GAP + self.font.get_linesize()

    @property
    def animation_name(self: Self) -> str:
        """The animation the owl's pose and facing call for (``walk_ne``, ``emote_sad``, ...)."""
        if self.pose is Pose.EMOTE:
            return cast('str', self.emote_name)
        return f'{self.pose.value}_{self.facing}'

    def show_active_owl(self: Self, *, restart: bool) -> None:
        """Show the active owl playing the animation the pose calls for.

        An animation already playing is left alone, so a held key does not restart it every
        frame; ``restart`` plays it from its first frame (a new emote, or a new owl).

        Args:
            restart: Play the animation from the start even if the owl is on it already.

        """
        owl = self.active_owl
        if restart or owl.current_animation != self.animation_name or not owl.is_playing:
            # play(name) starts from the first frame, even on the animation already showing
            owl.play(self.animation_name)
            # An emote plays once; everything else loops until the pose changes
            owl.is_looping = self.pose is not Pose.EMOTE
        self.name_line.text = owl.name
        self.place_active_owl()

    def place_active_owl(self: Self) -> None:
        """Put the owl's center at the demo's position, and its name below it."""
        owl = self.active_owl
        owl.rect.center = (round(self.position_x), round(self.position_y))
        self.name_line.place(
            topleft=(
                round(self.position_x - self.name_line.rect.width / 2),
                round(self.position_y) + self.owl_size // 2 + NAME_GAP,
            )
        )

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Move the owl by the held keys and choose its animation.

        Args:
            dt: The frame's seconds.

        """
        super().dt_tick(dt)
        snapshot = current_input()
        horizontal, vertical = held_direction(snapshot=snapshot)
        flying = fly_is_held(snapshot=snapshot)
        if horizontal or vertical:
            self.facing = FACING_OF_DIRECTION[horizontal, vertical]
            self.pose = Pose.FLY if flying else Pose.WALK
            self.emote_name = None
            self.move(
                horizontal=horizontal,
                vertical=vertical,
                speed=FLY_SPEED if flying else WALK_SPEED,
                dt=dt,
            )
        elif flying:
            # Space alone: hover in place, wings beating, facing where the owl last went
            self.pose = Pose.FLY
            self.emote_name = None
        elif self.pose is not Pose.EMOTE or not self.active_owl.is_playing:
            # Standing still: idle, unless an emote is still playing through
            self.pose = Pose.IDLE
            self.emote_name = None
        self.show_active_owl(restart=False)

    def move(self: Self, *, horizontal: int, vertical: int, speed: float, dt: float) -> None:
        """Move the owl toward a direction, keeping all of it on the screen.

        A diagonal is as fast as a straight line (the direction is normalized).

        Args:
            horizontal: -1, 0 or 1 (right is positive).
            vertical: -1, 0 or 1 (down is positive).
            speed: Pixels per second.
            dt: The frame's seconds.

        """
        length = math.hypot(horizontal, vertical)
        half = self.owl_size / 2
        self.position_x = min(
            max(self.position_x + horizontal / length * speed * dt, half), self.screen_width - half
        )
        self.position_y = min(
            max(self.position_y + vertical / length * speed * dt, half),
            self.screen_height - half - self.name_room(),
        )

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Play an emote (1 to 9, 0), switch owls (Tab, Shift+Tab) or hand any other key on.

        Args:
            event (KeyEvent): The event to handle.

        """
        if event.scancode in EMOTE_OF_SCANCODE:
            self.play_emote(name=EMOTE_OF_SCANCODE[event.scancode])
        elif event.scancode == SWITCH_SCANCODE:
            self.switch_owl(step=-1 if event.mod & SHIFT_MODIFIERS else 1)
        else:
            super().on_key_down_event(event)

    def play_emote(self: Self, *, name: str) -> None:
        """Play an emote through once, facing the viewer, unless a direction or Space is held.

        Args:
            name: The emote's animation name (``emote_happy``).

        """
        snapshot = current_input()
        if any(held_direction(snapshot=snapshot)) or fly_is_held(snapshot=snapshot):
            return
        self.pose = Pose.EMOTE
        self.emote_name = name
        self.show_active_owl(restart=True)

    def switch_owl(self: Self, *, step: int) -> None:
        """Show the next owl (or the previous), with the position, facing and state of this one.

        The owl leaving is taken out of the scene and dropped; the next is loaded in its place.

        Args:
            step: 1 for the next owl in ``OWL_FILES``, -1 for the previous; it wraps around.

        """
        self.active_owl.kill()
        self.active_index = (self.active_index + step) % len(OWL_FILES)
        self.active_owl = self._load_owl(index=self.active_index)
        self.show_active_owl(restart=True)


def main() -> None:
    """Run the main entry point for the demo."""
    GameEngine(game=Game).start()
