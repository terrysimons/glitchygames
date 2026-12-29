"""The sprite kit: the next stage's sprites, built ahead and each used once.

Feature plan 9 (plans/2026-11-15-zombies-aint-my-neighbors-9-sprite-kit.md). Building a stage
loads about 340 ms of sprite files; the stage card's two idle seconds build them ahead instead,
a slice of a sprite a frame, and the stage takes them as it is built.

A slice is at most ``PIECES_PER_SLICE`` pieces of work: a part's sprite files are compiled a few
frames at a time (``AnimatedSprite.compile_file_in_slices``: the parse of a file's text, each
frame built, each frame's drawn surface made, each counted in pieces, never in time, so the
slicing is the same on every machine and in every replay), and the part, whose files are then
all in the engine's sprite cache, is made (``PIECES_TO_MAKE_A_PART`` pieces; a slice may make
several small parts). Before, one frame built a
whole kid: 109 ms where a normal frame takes under 1 ms (the speed round's finding, 2026-12-28).

The rules:

1. The kit is handed from scene to scene: the stage card makes one (or is given the last
   stage's), builds into it and gives it to its stage, and a cleared stage gives it to the next
   card. A scene given none makes its own, as a playback's rebuilt scene does, so a replay never
   touches the live game's kit and two games in one process (the Arcade) never share one. Built
   sprites wait, with every companion sprite they made (a kid's remote, laser pointer, dot and
   beam; a neighbor's rescue and loss effects), in the kit's own group, ``storage``, never in a
   scene's.
2. Building only loads: no position and no random number. A stage places what it takes and
   draws every random number as it is built, as a replay rebuilds it from the streams its
   constructor began with (glitchygames/scene_start.py rule 4).
3. Each sprite is handed over once (``take_*``): moved, companions after it in the order they
   were made, out of ``storage`` into the scene's group. Nothing comes back, and a sprite no
   stage takes (a kid for a player who unplugged on the card) stays until the kit is dropped
   (the title makes a new one); no recording samples it. A sprite seen for
   the first time in its own stage gets its replay id as a sprite built there would; a sprite
   reused across stages would not (the plan's finding).
4. Taking a part that is not ready builds it at once, the same way, so a stage's group receives
   its sprites in the same order whether they were built ahead or not.

Not an engine context slot (the owner's first thought): the repository's guards
(tests/test_engine_context_source_guards.py) require an isolation check for every slot in the
engine's own tests, which may never import a member, so a member cannot declare one yet
(feature plan 9).
"""

from __future__ import annotations

from collections import Counter, deque
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, override

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.checks import required
from zombies_aint_my_neighbors.art.palettes import KIDS
from zombies_aint_my_neighbors.channel_changer import (
    LASER_POINTER_SPRITE_NAME,
    REMOTE_SPRITE_NAME,
    ChannelChanger,
    LaserPointer,
)
from zombies_aint_my_neighbors.exit_door import SPRITE_FILE as EXIT_DOOR_FILE
from zombies_aint_my_neighbors.exit_door import ExitDoor
from zombies_aint_my_neighbors.kid import SPRITES_DIRECTORY, Kid
from zombies_aint_my_neighbors.laser import DOT_FILE, LaserDot
from zombies_aint_my_neighbors.neighbor import (
    LOST_EFFECT_NAME,
    SAVED_EFFECT_NAME,
    Neighbor,
    NeighborEffect,
)
from zombies_aint_my_neighbors.run_state import NeighborKind
from zombies_aint_my_neighbors.tv import SPRITE_NAME as TV_SPRITE_NAME
from zombies_aint_my_neighbors.tv import Tv
from zombies_aint_my_neighbors.zap import SPRITE_FILE as ZAP_FILE
from zombies_aint_my_neighbors.zap import Zap
from zombies_aint_my_neighbors.zombie import SPRITE_NAME as ZOMBIE_SPRITE_NAME
from zombies_aint_my_neighbors.zombie import Zombie

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from glitchygames.sprites import AnimatedSprite

# Every kid's look (its sprite file's name)
KID_LOOKS: Final = frozenset(kid.name for kid in KIDS)
# Where a part waits until its stage places it
UNPLACED: Final = 0.0
# The most pieces of work (``glitchygames.sprites.animated.ONE_PIECE``: a frame built, or a frame's
# drawn surface made; a file's parse counts ``PIECES_IN_A_PARSE``, a whole slice) one slice does:
# about 4 ms on the speed round's machine (a piece averages 0.35 ms there), under a frame's share
PIECES_PER_SLICE: Final = 12
# What making a part costs, once its files are compiled (the most measured: a kid's 1.1 ms, a TV's
# 2.1 ms the first time, under 0.5 ms for the rest), so a slice may make several small parts
PIECES_TO_MAKE_A_PART: Final = 3


class PartKind(StrEnum):
    """What a part of a stage is."""

    KID = 'kid'
    TV = 'tv'
    ZOMBIE = 'zombie'
    ZAP = 'zap'
    NEIGHBOR = 'neighbor'
    DOOR = 'door'


class Part(BaseModel):
    """One sprite a stage needs: its kind, and which one (a kid's look, a neighbor's kind)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    kind: PartKind
    variant: str = ''

    @override
    def __hash__(self) -> int:
        """Hash the kind and the variant (a frozen model hashes alike; the type checkers see it).

        Returns:
            The hash.

        """
        return hash((self.kind, self.variant))


class SpriteKit:
    """Sprites built ahead, waiting in a group of their own until a stage takes each one."""

    def __init__(self) -> None:
        """Make an empty kit."""
        self.storage: pygame.sprite.LayeredDirty[Any] = pygame.sprite.LayeredDirty()
        # Each part's built sprites, oldest first: each the part's sprite, then its companions
        self._ready: dict[Part, deque[list[pygame.sprite.Sprite]]] = {}
        # The part being built a slice at a time, and the pieces of its sprite files still to
        # compile (None once they are all compiled: its next slice makes the part)
        self._building_part: Part | None = None
        self._pieces_left: Iterator[int] | None = None
        self._builders: Mapping[PartKind, Callable[[str], pygame.sprite.Sprite]] = {
            PartKind.KID: self._build_kid,
            PartKind.TV: lambda _variant: Tv(groups=self.storage),
            PartKind.ZOMBIE: self._build_zombie,
            PartKind.ZAP: self._build_zap,
            PartKind.NEIGHBOR: lambda variant: Neighbor(
                kind=NeighborKind(variant), world_x=UNPLACED, world_y=UNPLACED, groups=self.storage
            ),
            PartKind.DOOR: lambda _variant: ExitDoor(
                world_x=UNPLACED, world_y=UNPLACED, groups=self.storage
            ),
        }

    def ready(self, part: Part) -> int:
        """Return how many of a part are built and waiting.

        Returns:
            The count.

        """
        return len(self._ready.get(part, ()))

    def is_ready_for(self, *, needs: Counter[Part]) -> bool:
        """Return whether every part a stage needs is built.

        Returns:
            True when nothing is missing.

        """
        return all(self.ready(part) >= count for part, count in needs.items())

    def build_one_toward(self, *, needs: Counter[Part]) -> bool:
        """Do one slice of work toward the first part still missing, in the stage's needs' order.

        A part is built over several calls (a part begun is finished before the next is chosen):
        its sprite files are compiled a few pieces at a time, then the part is made; a call does
        pieces until it has done ``PIECES_PER_SLICE`` (the piece that crosses it included).

        Args:
            needs: Each part the stage takes, and how many.

        Returns:
            True if a slice of work was done; False when every part was ready already.

        """
        spent = 0
        did_work = False
        while spent < PIECES_PER_SLICE:
            if self._building_part is None and not self._begin_next_part(needs=needs):
                break
            did_work = True
            if self._pieces_left is not None:
                spent += self._compile_next_piece(self._pieces_left)
            else:
                part = required(self._building_part, what='the part being built')
                made = self._build(part)
                self._ready.setdefault(part, deque()).append(made)
                self._building_part = None
                spent += PIECES_TO_MAKE_A_PART
        return did_work

    def _begin_next_part(self, *, needs: Counter[Part]) -> bool:
        """Begin the first part still missing, in the stage's needs' order.

        Returns:
            True if there was one; False when every part is ready.

        """
        for part, count in needs.items():
            if self.ready(part) < count:
                self._building_part = part
                self._pieces_left = self._compile_pieces(part)
                return True
        return False

    def _compile_next_piece(self, pieces_left: Iterator[int]) -> int:
        """Do the next piece of the building part's sprite file compiles.

        Returns:
            The piece's cost in pieces (0 when they are all compiled: the part is made next).

        """
        try:
            return next(pieces_left)
        except StopIteration:
            self._pieces_left = None
            return 0

    def _compile_pieces(self, part: Part) -> Iterator[int]:
        """Compile every sprite file a part loads, a piece at a time.

        Yields:
            int: Each piece's cost (``glitchygames.sprites.animated.ONE_PIECE``...), after its
            work is done.

        """
        for sprite_class, filename in _sprite_files(part):
            yield from sprite_class.compile_file_in_slices(filename=filename)

    def take_kid(self, *, look_name: str, groups: pygame.sprite.LayeredDirty[Any]) -> Kid:
        """Hand over a kid (and its props), unplaced.

        Returns:
            The kid.

        Raises:
            ValueError: If no kid has that look.

        """
        if look_name not in KID_LOOKS:
            message = f'No kid looks like {look_name!r} (one of {sorted(KID_LOOKS)})'
            raise ValueError(message)
        return _as(Kid, self._take(Part(kind=PartKind.KID, variant=look_name), groups=groups))

    def take_tv(self, *, groups: pygame.sprite.LayeredDirty[Any]) -> Tv:
        """Hand over a TV, unplaced (``Tv.place`` puts it in the yard).

        Returns:
            The TV.

        """
        return _as(Tv, self._take(Part(kind=PartKind.TV), groups=groups))

    def take_zombie(self, *, groups: pygame.sprite.LayeredDirty[Any]) -> Zombie:
        """Hand over a zombie, put away, as a pool keeps it.

        Returns:
            The zombie.

        """
        return _as(Zombie, self._take(Part(kind=PartKind.ZOMBIE), groups=groups))

    def take_zap(self, *, groups: pygame.sprite.LayeredDirty[Any]) -> Zap:
        """Hand over a zap, put away, as a pool keeps it (its stage sets its bounds).

        Returns:
            The zap.

        """
        return _as(Zap, self._take(Part(kind=PartKind.ZAP), groups=groups))

    def take_neighbor(
        self, *, kind: NeighborKind, groups: pygame.sprite.LayeredDirty[Any]
    ) -> Neighbor:
        """Hand over a neighbor of a kind (and its effects), unplaced.

        Returns:
            The neighbor.

        """
        return _as(Neighbor, self._take(Part(kind=PartKind.NEIGHBOR, variant=kind), groups=groups))

    def take_door(self, *, groups: pygame.sprite.LayeredDirty[Any]) -> ExitDoor:
        """Hand over the exit door, unplaced.

        Returns:
            The door.

        """
        return _as(ExitDoor, self._take(Part(kind=PartKind.DOOR), groups=groups))

    def _take(self, part: Part, *, groups: pygame.sprite.LayeredDirty[Any]) -> pygame.sprite.Sprite:
        """Move a part's oldest built sprites (built now if none wait) into a group.

        Returns:
            The part's sprite.

        """
        waiting = self._ready.get(part)
        if not waiting and self._building_part == part:
            # Taken before it was finished: built now (a file compiled so far stays in the cache)
            self._building_part = None
            self._pieces_left = None
        sprites = waiting.popleft() if waiting else self._build(part)
        for sprite in sprites:
            self.storage.remove(sprite)
            groups.add(sprite)
        return sprites[0]

    def _build(self, part: Part) -> list[pygame.sprite.Sprite]:
        """Build a part in ``storage``.

        Returns:
            The part's sprite, then every companion it made, in the order made.

        """
        before = set(self.storage.sprites())
        sprite = self._builders[part.kind](part.variant)
        made = [other for other in self.storage.sprites() if other not in before]
        return [sprite, *(other for other in made if other is not sprite)]

    def _build_kid(self, look_name: str) -> Kid:
        """Build a kid of a look, unplaced.

        Returns:
            The kid.

        """
        return Kid(
            look_name=look_name,
            world_x=UNPLACED,
            world_y=UNPLACED,
            groups=self.storage,
        )

    def _build_zombie(self, _variant: str) -> Zombie:
        """Build a zombie, put away.

        Returns:
            The zombie.

        """
        zombie = Zombie(world_x=UNPLACED, world_y=UNPLACED, groups=self.storage)
        zombie.put_away()
        return zombie

    def _build_zap(self, _variant: str) -> Zap:
        """Build a zap, put away, inside no yard until its stage gives it one.

        Returns:
            The zap.

        """
        zap = Zap(
            centre=(UNPLACED, UNPLACED),
            direction=(1.0, 0.0),
            bounds=pygame.Rect(0, 0, 0, 0),
            groups=self.storage,
        )
        zap.put_away()
        return zap


def _sprite_files(part: Part) -> tuple[tuple[type[AnimatedSprite], str], ...]:
    """Return every sprite file a part loads when it is built, as its classes pass them to load.

    A file missing here is compiled whole inside the slice that makes the part, a hitch again
    (tests: every sprite file a part loads is compiled in slices).

    Returns:
        Each file's loading class and file name, in the order the part loads them.

    """
    match part.kind:
        case PartKind.KID:
            return (
                (Kid, str(SPRITES_DIRECTORY / f'{part.variant}.toml')),
                (ChannelChanger, str(SPRITES_DIRECTORY / f'{REMOTE_SPRITE_NAME}.toml')),
                (LaserPointer, str(SPRITES_DIRECTORY / f'{LASER_POINTER_SPRITE_NAME}.toml')),
                (LaserDot, str(DOT_FILE)),
            )
        case PartKind.TV:
            return ((Tv, str(SPRITES_DIRECTORY / f'{TV_SPRITE_NAME}.toml')),)
        case PartKind.ZOMBIE:
            return ((Zombie, str(SPRITES_DIRECTORY / f'{ZOMBIE_SPRITE_NAME}.toml')),)
        case PartKind.ZAP:
            return ((Zap, str(ZAP_FILE)),)
        case PartKind.NEIGHBOR:
            return (
                (Neighbor, str(SPRITES_DIRECTORY / f'{part.variant}.toml')),
                (NeighborEffect, str(SPRITES_DIRECTORY / f'{SAVED_EFFECT_NAME}.toml')),
                (NeighborEffect, str(SPRITES_DIRECTORY / f'{LOST_EFFECT_NAME}.toml')),
            )
        case _:
            # PartKind.DOOR, the last kind
            return ((ExitDoor, str(EXIT_DOOR_FILE)),)


def _as[T](kind: type[T], sprite: object) -> T:
    """Return a sprite as the type its part makes.

    Returns:
        The sprite.

    Raises:
        TypeError: If it is another type (a builder bug).

    """
    if not isinstance(sprite, kind):
        message = f'Expected a {kind.__name__}, got {type(sprite).__name__}'
        raise TypeError(message)
    return sprite
