"""The Mascot demo's scene: one of the two Lucid Circuit owls, Nixie or Grimwire, to play with.

Run it with the ``mascot-demo`` console script or ``python -m mascot_demo``.

Controls:

* Arrow keys or WASD move the owl in eight directions (two keys at once make a diagonal). It
  plays ``walk_<direction>`` while it moves and ``idle_<direction>`` facing where it last went
  when it stops. Holding Shift while moving plays ``fly_<direction>`` instead, and faster.
* 1 to 9 and 0 play the ten emotes (happy, laugh, love, surprised, confused, sad, angry, sleepy,
  thinking, idea), facing the viewer. An emote plays through once, then the owl returns to
  ``idle_<direction>``. Moving cancels an emote, and an emote key pressed while a direction key
  is held does nothing, so a held key never flickers an emote for one frame.
* Tab switches between Nixie and Grimwire. The other owl takes over the position, facing and
  state (walking, flying, standing or the emote, which restarts).
* Esc (or Q) quits, as in every demo: the engine's own quit, not this scene's.

Every game object is a sprite: the two owls (``AnimatedSprite``, loaded from the TOML files in
``sprites/`` and drawn at an integer scale) and the lines of text. Movement is in ``dt_tick``
(by the frame's ``dt``), and the keys held are read from the frame's input snapshot
(``current_input()``), never from pygame.
"""

from __future__ import annotations

import enum
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Self, cast, override

import pygame

from glitchygames.color import BLACK, WHITE, YELLOW
from glitchygames.engine import GameEngine
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME
from glitchygames.input.state import current_input
from glitchygames.scenes import Scene
from glitchygames.sprites import SpriteFactory
from glitchygames.ui import TextSprite
from mascot_demo.controls import (
    DEFAULT_FACING,
    EMOTE_OF_SCANCODE,
    FACING_OF_DIRECTION,
    SWITCH_SCANCODE,
    held_direction,
    shift_is_held,
)

if TYPE_CHECKING:
    import argparse

    from glitchygames.events.base import KeyEvent
    from glitchygames.sprites import AnimatedSprite

# The sprite files, package data read through the package's own path (never the repository's)
SPRITE_DIRECTORY: Final = Path(__file__).parent / 'sprites'
# The two owls, in Tab's order: (name shown, sprite file)
OWL_FILES: Final[tuple[tuple[str, str], ...]] = (
    ('Nixie', 'nixie.toml'),
    ('Grimwire', 'grimwire.toml'),
)

# Every frame of both sprite files is this many pixels a side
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
    'Arrows / WASD: move     Shift: fly     Tab: switch owl     Esc: quit',
    '1 happy  2 laugh  3 love  4 surprised  5 confused',
    '6 sad  7 angry  8 sleepy  9 thinking  0 idea',
)


class Pose(enum.Enum):
    """What the owl is doing, which names the animation it plays."""

    IDLE = 'idle'
    WALK = 'walk'
    FLY = 'fly'
    EMOTE = 'emote'


class TextLine(TextSprite):
    """One line of the demo's text: a TextSprite in the demo's font, exactly as big as its text.

    TextSprite draws the engine's default font centered in a box of fixed size; the demo's lines
    are the size of their text, drawn from their top-left corner.
    """

    def __init__(
        self: Self,
        *,
        font: pygame.font.Font,
        text: str,
        color: tuple[int, ...],
        name: str,
        groups: pygame.sprite.LayeredDirty[Any],
    ) -> None:
        """Show a line of text (placed with ``place``).

        Args:
            font: The font to draw the text in.
            text: The text (never empty: a sprite is made at least a pixel wide).
            color: The text's color.
            name: The sprite's name.
            groups: The sprite group to add it to.

        """
        # Set before TextSprite's __init__, which draws the text (update_text)
        self.line_font = font
        width, height = font.size(text)
        super().__init__(
            x=0,
            y=0,
            width=width,
            height=height,
            name=name,
            text_color=color,
            text=text,
            groups=groups,
        )

    @override
    def update_text(self: Self, text: str) -> None:
        """Draw the text in the line's font; the sprite takes the text's size.

        Args:
            text: The text.

        """
        self.image = self.line_font.render(text, FontManager.antialias(), self.text_color)
        self.rect.size = self.image.get_size()

    def place(self: Self, *, topleft: tuple[int, int]) -> None:
        """Move the line's top-left corner to ``topleft`` (redrawn only when it moves).

        Args:
            topleft: Where the text starts on the screen.

        """
        if (self.x, self.y) != topleft:
            self.x, self.y = topleft


class Game(Scene):
    """The Mascot demo scene: Nixie and Grimwire, one on screen at a time."""

    NAME = 'Mascot Demo'
    VERSION = '1.0'

    def __init__(
        self: Self,
        options: dict[str, object],
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Load both owls, show the first and put up the legend.

        Args:
            options (dict[str, object]): The options passed to the game.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]

        super().__init__(options=options, groups=groups)  # type: ignore[arg-type]
        self.background_color = BLACK
        self.font = cast(
            'pygame.font.Font',
            FontManager.pygame_font(
                font_config={'font_name': DEFAULT_FONT_NAME, 'font_size': FONT_SIZE}
            ),
        )
        self.owl_scale = max(1, self.screen_height // WINDOW_HEIGHT_PER_SCALE_STEP)
        self.owls = tuple(
            self._load_owl(name=name, file_name=file_name) for name, file_name in OWL_FILES
        )
        self.active_index = 0
        # What the owl is doing, kept apart from the sprites so Tab hands it to the other owl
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

    def _load_owl(self: Self, *, name: str, file_name: str) -> AnimatedSprite:
        """Load one owl from its sprite file and add it to the scene, hidden, at the demo's scale.

        Args:
            name: The name shown for it.
            file_name: Its file in ``sprites/``.

        Returns:
            The owl.

        """
        owl = SpriteFactory.load_sprite(filename=str(SPRITE_DIRECTORY / file_name))
        owl.name = name
        owl.scale = self.owl_scale
        owl.visible = False
        # Always redrawn, so the scene's update hands it the frame's dt to animate by
        owl.dirty = 2
        self.all_sprites.add(owl)
        return owl

    @property
    def active_owl(self: Self) -> AnimatedSprite:
        """The owl on screen."""
        return self.owls[self.active_index]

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
        """Show the active owl (and hide the other) playing the animation the pose calls for.

        An animation already playing is left alone, so a held key does not restart it every
        frame; ``restart`` plays it from its first frame (a new emote, or the other owl).

        Args:
            restart: Play the animation from the start even if the owl is on it already.

        """
        for index, owl in enumerate(self.owls):
            owl.visible = index == self.active_index
        owl = self.active_owl
        if restart or owl.current_animation != self.animation_name or not owl.is_playing:
            owl.play(self.animation_name)
            if restart:
                # play() of the animation already on keeps its frame: a restart rewinds it
                owl.set_frame(0)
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
        if horizontal or vertical:
            self.facing = FACING_OF_DIRECTION[horizontal, vertical]
            flying = shift_is_held(snapshot=snapshot)
            self.pose = Pose.FLY if flying else Pose.WALK
            self.emote_name = None
            self.move(
                horizontal=horizontal,
                vertical=vertical,
                speed=FLY_SPEED if flying else WALK_SPEED,
                dt=dt,
            )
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
        """Play an emote (1 to 9, 0), switch owls (Tab) or hand any other key on.

        Args:
            event (KeyEvent): The event to handle.

        """
        if event.scancode in EMOTE_OF_SCANCODE:
            self.play_emote(name=EMOTE_OF_SCANCODE[event.scancode])
        elif event.scancode == SWITCH_SCANCODE:
            self.switch_owl()
        else:
            super().on_key_down_event(event)

    def play_emote(self: Self, *, name: str) -> None:
        """Play an emote through once, facing the viewer, unless a direction key is held.

        Args:
            name: The emote's animation name (``emote_happy``).

        """
        if any(held_direction(snapshot=current_input())):
            return
        self.pose = Pose.EMOTE
        self.emote_name = name
        self.show_active_owl(restart=True)

    def switch_owl(self: Self) -> None:
        """Show the other owl, with the position, facing and state of the one it replaces."""
        self.active_index = (self.active_index + 1) % len(self.owls)
        for owl in self.owls:
            owl.stop()
        self.show_active_owl(restart=True)


def main() -> None:
    """Run the main entry point for the demo."""
    GameEngine(game=Game).start()
