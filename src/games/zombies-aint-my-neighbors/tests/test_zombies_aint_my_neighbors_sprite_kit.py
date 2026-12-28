"""The sprite kit: the next stage's sprites, built ahead and each used once.

Feature plan 9 (plans/2026-11-15-zombies-aint-my-neighbors-9-sprite-kit.md).
"""

from __future__ import annotations

from collections import Counter

import pygame
import pytest

from glitchygames import clock
from glitchygames.randomness import capture_stream_states, random_stream, reset_streams
from glitchygames.sprites import AnimatedSprite, compiled_sprites
from glitchygames.sprites.compiled_sprites import ENGINE_SPRITE_CACHE
from zombies_aint_my_neighbors import sprite_kit
from zombies_aint_my_neighbors.kid import Kid
from zombies_aint_my_neighbors.neighbor import Neighbor, NeighborEffect
from zombies_aint_my_neighbors.run_state import NeighborKind
from zombies_aint_my_neighbors.sprite_kit import Part, PartKind, SpriteKit
from zombies_aint_my_neighbors.tv import Tv
from zombies_aint_my_neighbors.zap import Zap
from zombies_aint_my_neighbors.zombie import Zombie

DEX = Part(kind=PartKind.KID, variant='dex')
TV = Part(kind=PartKind.TV)
ZOMBIE = Part(kind=PartKind.ZOMBIE)
ZAP = Part(kind=PartKind.ZAP)
DOOR = Part(kind=PartKind.DOOR)
PIZZA_TEEN = Part(kind=PartKind.NEIGHBOR, variant=NeighborKind.PIZZA_TEEN)


# The most one slice of building may do (the spec: a loading card's frame must stay short, so no
# frame builds more than this many frames or draws more than this many surfaces)
LARGEST_SLICE_PIECES = 12
# A bound on the slices a part takes, so a builder that never finishes fails instead of hanging
MOST_SLICES_A_PART_TAKES = 400


def build_until_ready(kit: SpriteKit, *, needs: Counter[Part]) -> int:
    """Call ``build_one_toward`` until nothing is missing.

    Returns:
        How many calls did work.

    """
    slices = 0
    while kit.build_one_toward(needs=needs):
        slices += 1
        assert slices <= MOST_SLICES_A_PART_TAKES * sum(needs.values())
    return slices


def test_building_toward_needs_does_a_slice_a_call_until_they_are_met():
    """Each call does one slice toward the first part missing; once all are ready, none does."""
    kit = SpriteKit()
    needs = Counter({TV: 2, DEX: 1})

    slices = build_until_ready(kit, needs=needs)

    assert slices > sum(needs.values())
    assert kit.ready(TV) == 2
    assert kit.ready(DEX) == 1
    assert kit.is_ready_for(needs=needs)
    assert kit.build_one_toward(needs=needs) is False


def test_no_slice_of_building_a_kid_builds_or_draws_more_than_a_dozen_frames(mocker):
    """The loading card built a whole kid in one frame (109 ms); a slice is a few frames now.

    The test gap: nothing measured the largest slice, so a kid's whole sprite file (94 frames,
    each built and drawn) fitted one tick. Counted in frames built and surfaces drawn (never in
    time, so the slicing is the same on every machine and in every replay).
    """
    frames_built = mocker.spy(AnimatedSprite, '_create_toml_frame')
    surfaces_drawn = mocker.spy(AnimatedSprite, '_create_optimized_surface')
    kit = SpriteKit()
    needs = Counter({DEX: 1})
    largest_frames = 0
    largest_surfaces = 0
    slices = 0

    while True:
        frames_before = frames_built.call_count
        surfaces_before = surfaces_drawn.call_count
        if not kit.build_one_toward(needs=needs):
            break
        slices += 1
        largest_frames = max(largest_frames, frames_built.call_count - frames_before)
        # The slice that makes the kid draws its first frames too: only the compiling slices count
        if kit.ready(DEX) == 0:
            largest_surfaces = max(largest_surfaces, surfaces_drawn.call_count - surfaces_before)
        assert slices <= MOST_SLICES_A_PART_TAKES

    assert frames_built.call_count > LARGEST_SLICE_PIECES
    assert largest_frames <= LARGEST_SLICE_PIECES
    assert largest_surfaces <= LARGEST_SLICE_PIECES
    assert kit.ready(DEX) == 1


def snapshot_of_every_frame(sprite: AnimatedSprite) -> dict[str, list[tuple[object, ...]]]:
    """Return every frame of a sprite as comparable values: pixels, drawn bytes, timing, hitbox.

    Returns:
        Each animation's frames, in order.

    """
    return {
        name: [
            (
                tuple(frame.pixels),
                pygame.image.tobytes(frame.image, 'RGBA'),
                frame.image.get_size(),
                frame.duration,
                frame.hitbox,
            )
            for frame in frames
        ]
        for name, frames in sprite.animations.items()
    }


def test_a_kid_built_in_slices_is_the_kid_built_whole():
    """Slicing changes when the work is done, never what it makes: every frame is the same."""
    ENGINE_SPRITE_CACHE.clear()
    built_whole = snapshot_of_every_frame(
        Kid(look_name='dex', world_x=0.0, world_y=0.0, groups=pygame.sprite.LayeredDirty())
    )
    ENGINE_SPRITE_CACHE.clear()
    kit = SpriteKit()
    build_until_ready(kit, needs=Counter({DEX: 1}))

    built_in_slices = snapshot_of_every_frame(
        kit.take_kid(look_name='dex', groups=pygame.sprite.LayeredDirty())
    )

    assert built_in_slices == built_whole
    assert len(built_whole) > 1


@pytest.mark.parametrize(
    'part',
    [
        DEX,
        TV,
        ZOMBIE,
        ZAP,
        DOOR,
        PIZZA_TEEN,
        Part(kind=PartKind.NEIGHBOR, variant='lawn_chair_reader'),
    ],
    ids=lambda part: f'{part.kind}-{part.variant}',
)
def test_every_sprite_file_a_part_loads_is_compiled_in_slices(part, mocker):
    """No sprite file is compiled whole while a part is built: its slices did every compile.

    The conservation property for the class of bug "a part gains a sprite file the kit does not
    slice" (a whole compile inside one slice is a frame hitch again).
    """
    whole_compiles = mocker.spy(compiled_sprites, 'compile_sprite_text')
    kit = SpriteKit()

    build_until_ready(kit, needs=Counter({part: 1}))

    assert whole_compiles.call_count == 0
    assert kit.ready(part) == 1


def test_building_ahead_draws_no_random_number():
    """A stage draws its random numbers as it is built (scene_start.py rule 4); the kit, none."""
    reset_streams(seed=7)
    random_stream('zombies_aint_my_neighbors.tv-spawns')
    before = capture_stream_states()
    kit = SpriteKit()
    needs = Counter({TV: 4, ZOMBIE: 1, ZAP: 1, DOOR: 1, DEX: 1, PIZZA_TEEN: 1})

    build_until_ready(kit, needs=needs)

    assert capture_stream_states() == before


def test_waiting_sprites_are_in_the_kits_own_group_only():
    """Built sprites wait in the kit's storage group (the removed-sprites guard allows that)."""
    kit = SpriteKit()
    build_until_ready(kit, needs=Counter({DEX: 1}))

    for sprite in kit.storage.sprites():
        assert sprite.groups() == [kit.storage]


def test_taking_a_ready_part_loads_no_sprite_file(mocker):
    """A part built ahead is handed over as it is."""
    kit = SpriteKit()
    build_until_ready(kit, needs=Counter({ZOMBIE: 1}))
    loads = mocker.spy(AnimatedSprite, '__init__')

    zombie = kit.take_zombie(groups=pygame.sprite.LayeredDirty())

    assert loads.call_count == 0
    assert isinstance(zombie, Zombie)
    assert kit.ready(ZOMBIE) == 0


def test_taking_a_part_not_ready_builds_it_at_once(mocker):
    """The card skipped early, or a player joining mid-stage: the part is built on the spot."""
    kit = SpriteKit()
    loads = mocker.spy(AnimatedSprite, '__init__')

    tv = kit.take_tv(groups=pygame.sprite.LayeredDirty())

    assert isinstance(tv, Tv)
    assert loads.call_count > 0


def test_taking_a_kid_moves_it_and_its_props_into_the_group_in_creation_order():
    """A kid's remote, laser pointer, dot and beam come with it, in the order they were made."""
    kit = SpriteKit()
    build_until_ready(kit, needs=Counter({DEX: 1}))
    group = pygame.sprite.LayeredDirty()

    kid = kit.take_kid(look_name='dex', groups=group)

    assert isinstance(kid, Kid)
    # The order Kid.__init__ makes them in, as a kid built straight into the group has
    assert group.sprites() == [kid, kid.remote, kid.laser_pointer, kid.dot, kid.beam]
    assert kit.storage.sprites() == []
    assert all(sprite.groups() == [group] for sprite in group.sprites())


def test_taking_a_neighbor_brings_its_effects():
    """A neighbor's rescue and loss effects come with it."""
    kit = SpriteKit()
    group = pygame.sprite.LayeredDirty()

    neighbor = kit.take_neighbor(kind=NeighborKind.LAWN_CHAIR_READER, groups=group)

    assert isinstance(neighbor, Neighbor)
    assert neighbor.kind == NeighborKind.LAWN_CHAIR_READER
    assert sum(isinstance(sprite, NeighborEffect) for sprite in group.sprites()) == 2


def test_each_part_is_handed_over_once():
    """Taking two zaps after building one gives two different zaps: nothing is handed out twice."""
    kit = SpriteKit()
    build_until_ready(kit, needs=Counter({ZAP: 1}))

    first = kit.take_zap(groups=pygame.sprite.LayeredDirty())
    second = kit.take_zap(groups=pygame.sprite.LayeredDirty())

    assert isinstance(first, Zap)
    assert first is not second


def test_zombies_and_zaps_wait_put_away():
    """Pool sprites are handed over hidden, as a pool keeps them."""
    kit = SpriteKit()
    group = pygame.sprite.LayeredDirty()

    zombie = kit.take_zombie(groups=group)
    zap = kit.take_zap(groups=group)

    assert zombie.hidden
    assert zap.hidden


def test_kids_from_the_kit_share_one_mirrored_frame():
    """Two kids of one look the kit builds draw one shared mirror (the engine's, made once)."""
    kit = SpriteKit()
    group = pygame.sprite.LayeredDirty()
    first = kit.take_kid(look_name='dex', groups=group)
    second = kit.take_kid(look_name='dex', groups=group)

    first.mirrored = True
    second.mirrored = True

    assert first.image is second.image


def test_an_unknown_kid_is_refused():
    """A look with no sprite file is a bug to report, not a sprite to guess."""
    with pytest.raises(ValueError, match='nobody'):
        SpriteKit().take_kid(look_name='nobody', groups=pygame.sprite.LayeredDirty())


def test_a_part_of_the_wrong_type_is_a_builder_bug():
    """The kit's type check names both types rather than handing over the wrong sprite."""
    with pytest.raises(TypeError, match='Expected a Kid, got Zap'):
        sprite_kit._as(Kid, SpriteKit().take_zap(groups=pygame.sprite.LayeredDirty()))


def test_a_part_taken_while_it_is_being_built_is_made_at_once_and_not_built_twice():
    """The stage may take a part the card was part way through: it gets it, the work is dropped."""
    kit = SpriteKit()
    needs = Counter({DEX: 2})
    assert kit.build_one_toward(needs=needs)  # the kid's parse: begun, not finished
    assert kit.ready(DEX) == 0

    kid = kit.take_kid(look_name='dex', groups=pygame.sprite.LayeredDirty())

    assert isinstance(kid, Kid)
    # Nothing of the abandoned build comes back: the next slices build the two kids still missing
    build_until_ready(kit, needs=needs)
    assert kit.ready(DEX) == 2


def test_the_kit_makes_several_small_parts_in_one_slice():
    """Sixteen zombies cost little each once their file is compiled: a slice makes a few."""
    kit = SpriteKit()
    needs = Counter({ZOMBIE: 16})

    slices = build_until_ready(kit, needs=needs)

    assert kit.ready(ZOMBIE) == 16
    assert slices < 16


def test_a_kids_build_in_slices_takes_the_wall_time_it_did_whole(benchmark):
    """Benchmark: the largest slice of a kid's build (the loading card's worst frame) and the total.

    Run: pytest src/games/zombies-aint-my-neighbors/tests -k wall_time --benchmark-only -n 0.
    Before slicing, one frame built the whole kid in about 60-110 ms (the speed round's 109 ms).
    The largest slice's seconds go to the benchmark's ``extra_info`` (a diagnostic, never asserted).
    """
    needs = Counter({DEX: 1})
    largest_slice_seconds = 0.0

    def build_a_kid_in_slices() -> None:
        nonlocal largest_slice_seconds
        ENGINE_SPRITE_CACHE.clear()
        kit = SpriteKit()
        while True:
            started = clock.measured_seconds()
            did_work = kit.build_one_toward(needs=needs)
            largest_slice_seconds = max(largest_slice_seconds, clock.measured_seconds() - started)
            if not did_work:
                break

    benchmark.pedantic(build_a_kid_in_slices, rounds=3, iterations=1)

    benchmark.extra_info['largest_slice_seconds'] = largest_slice_seconds
    assert largest_slice_seconds > 0.0
