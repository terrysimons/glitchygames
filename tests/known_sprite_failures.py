"""The sprite files each repository sprite check is known to fail on today, by exact path.

The checks the sprite audit found missing (plans/2026-11-25-sprite-cleanup.md, Task 2) fail on
today's files. The owner (2026-11-25) wants them committed green but never blind, so each check
has an explicit list of the files it fails on, with its reason and the task that removes them,
rather than an xfail (which would hide a new failure and never notice a fixed file).
tests/test_workspace_sprite_files.py holds every list to three rules:

- an unlisted file that fails the check fails its test (nothing new slips in);
- a listed file that now passes fails its test, asking for its entry's removal (the lists only
  shrink);
- a listed path that is not an actual sprite file fails (no stale entries).

Each list is marked TO FIX (a task of the plan removes it), OWNER DECISION (open: whether the
rule holds at all) or LATER (another plan's work, not format version 2). Paths are written from
the repository's root.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Callable


class KnownSpriteFailures(BaseModel):
    """The files one check is known to fail on, and why.

    Attributes:
        check: The test that runs the check, without test_.
        status: TO FIX, OWNER DECISION or LATER.
        reason: What the files share, in one line.
        removed_by: The task that removes the entries.
        paths: The files, from the repository's root.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    check: str
    status: str
    reason: str
    removed_by: str
    paths: frozenset[str]


def check_against_known_failures(
    *, known_failures: KnownSpriteFailures, name: str, run_check: Callable[[], object]
) -> None:
    """Run a check on one file, holding it to the file's entry in a known-failure list.

    Args:
        known_failures: The check's list.
        name: The file, from the repository's root.
        run_check: Runs the check on the file (raises AssertionError on a failure).

    Raises:
        AssertionError: An unlisted file fails (the check's own message), or a listed file
            passes (naming the entry to remove).

    """
    if name not in known_failures.paths:
        run_check()
        return
    try:
        run_check()
    except AssertionError:
        return
    message = (
        f'{name} now passes {known_failures.check}: remove it from its known-failure list '
        f'({known_failures.status}, tests/known_sprite_failures.py)'
    )
    raise AssertionError(message)


# TO FIX: no [glitchygames] header (version 0) (Task 5)
HEADER_HAS_THE_CURRENT_VERSION = KnownSpriteFailures(
    check='header_has_the_current_version',
    status='TO FIX',
    reason='no [glitchygames] header (version 0)',
    removed_by='Task 5',
    paths=frozenset({
        'scripts/animated.toml',
        'scripts/animation.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/soldier.toml',
        'tests/fixtures/sprites/colors.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# TO FIX: no [colors."█"] entry (Task 4)
TRANSPARENCY_KEY_ENTRY_IS_PRESENT = KnownSpriteFailures(
    check='transparency_key_entry_is_present',
    status='TO FIX',
    reason='no [colors."█"] entry',
    removed_by='Task 4',
    paths=frozenset({
        'scripts/animated.toml',
        'scripts/animation.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bomb.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_grey.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_outline.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bush.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/checker.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/colors.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/cross.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/crossbow.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dead_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/demon_sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dirt.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dirt2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_left.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_right.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/flail.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/ghosty.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/girl.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/glimmer.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/gold.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grave.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grey_grass.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/hedge.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/icy_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/jewel.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pine_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pitchfork.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/plate_armor.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/purple_key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/rainbow-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/roygbiv-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/save-sparkle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scepter.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scroll.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom5.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom6.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sign.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump-n-jiggle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime_jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/small_heart.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/snow_berry_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/static.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tapestry.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/throne.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tumbleweed.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/background_gear.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/chain_link.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/clock_face.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/cogs.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/elevator.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/moving_gear.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/platforms.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/tinker.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/channel_changer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/exit_door.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_hands.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_lamp.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_snacks.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_dot.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_pointer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_chair_reader.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lost.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/pizza_teen.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/saved.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/zap.toml',
        'src/glitchygames/assets/eraser.toml',
        'src/glitchygames/assets/raspberry.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'tests/fixtures/sprites/colors.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# TO FIX: opaque magenta on a glyph other than █ used as the key (. and others) (Task 4)
NO_KEY_STAND_IN = KnownSpriteFailures(
    check='no_key_stand_in',
    status='TO FIX',
    reason='opaque magenta on a glyph other than █ used as the key (. and others)',
    removed_by='Task 4',
    paths=frozenset({
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bomb.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_outline.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bush.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/checker.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/cross.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/crossbow.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dead_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/demon_sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_left.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_right.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/flail.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/ghosty.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/girl.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/gold.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grave.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/hedge.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/icy_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/jewel.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pine_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pitchfork.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/plate_armor.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/purple_key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/rainbow-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/roygbiv-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/save-sparkle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scepter.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scroll.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom5.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom6.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sign.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump-n-jiggle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime_jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/small_heart.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/snow_berry_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/static.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tapestry.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/throne.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tumbleweed.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/background_gear.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/chain_link.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/clock_face.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/cogs.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/elevator.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/moving_gear.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/platforms.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/tinker.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/channel_changer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/exit_door.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_hands.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_lamp.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_snacks.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_dot.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_pointer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_chair_reader.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lost.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/pizza_teen.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/saved.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/zap.toml',
        'src/glitchygames/assets/eraser.toml',
        'src/glitchygames/assets/raspberry.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# TO FIX: not in the writer's layout (the header-less files) (Task 5)
WRITER_ROUND_TRIP_KEEPS_THE_TEXT = KnownSpriteFailures(
    check='writer_round_trip_keeps_the_text',
    status='TO FIX',
    reason="not in the writer's layout (the header-less files)",
    removed_by='Task 5',
    paths=frozenset({
        'scripts/animated.toml',
        'scripts/animation.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/soldier.toml',
        'tests/fixtures/sprites/colors.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# TO FIX: a save adds namespace to every frame (Task 5)
SAVE_KEEPS_THE_PARSED_DOCUMENT = KnownSpriteFailures(
    check='save_keeps_the_parsed_document',
    status='TO FIX',
    reason='a save adds namespace to every frame',
    removed_by='Task 5',
    paths=frozenset({
        'scripts/animated.toml',
    }),
)

# TO FIX: unused palette entries (the unused . keys, girl's 4, QuickLook player's c) (Task 4)
EVERY_PALETTE_ENTRY_IS_DRAWN = KnownSpriteFailures(
    check='every_palette_entry_is_drawn',
    status='TO FIX',
    reason="unused palette entries (the unused . keys, girl's 4, QuickLook player's c)",
    removed_by='Task 4',
    paths=frozenset({
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_outline.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/checker.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/girl.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/elevator.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/moving_gear.toml',
        'src/games/clockwork-keep/src/clockwork_keep/sprites/platforms.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
    }),
)

# TO FIX: no profile in [sprite] (Task 5)
PROFILE_IS_DECLARED = KnownSpriteFailures(
    check='profile_is_declared',
    status='TO FIX',
    reason='no profile in [sprite]',
    removed_by='Task 5',
    paths=frozenset({
        'scripts/animated.toml',
        'scripts/animation.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/soldier.toml',
        'tests/fixtures/sprites/colors.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# TO FIX: . and █ both opaque magenta in QuickLook slime-jump-alpha (Task 3)
PALETTE_COLORS_ARE_UNIQUE = KnownSpriteFailures(
    check='palette_colors_are_unique',
    status='TO FIX',
    reason='. and █ both opaque magenta in QuickLook slime-jump-alpha',
    removed_by='Task 3',
    paths=frozenset({
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
    }),
)

# TO FIX: Bitmappy slime-jump.toml and slime_jump.toml are one file twice (Task 7)
NO_BYTE_IDENTICAL_COPIES = KnownSpriteFailures(
    check='no_byte_identical_copies',
    status='TO FIX',
    reason='Bitmappy slime-jump.toml and slime_jump.toml are one file twice',
    removed_by='Task 7',
    paths=frozenset({
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime_jump.toml',
    }),
)

# OWNER DECISION: [sprite] name differs from the file stem (whether it must match is open) (Task 7)
SPRITE_NAME_MATCHES_THE_FILE_STEM = KnownSpriteFailures(
    check='sprite_name_matches_the_file_stem',
    status='OWNER DECISION',
    reason='[sprite] name differs from the file stem (whether it must match is open)',
    removed_by='Task 7',
    paths=frozenset({
        'scripts/animated.toml',
        'scripts/animation.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/battle_axe.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/berry_bush.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/berry_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/big_heart.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bomb.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/book.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_grey.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/brick_wall_outline.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/bush.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/checker.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/colors.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/cross.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/crossbow.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dead_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/demon_sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dirt.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dirt2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/dungeon_door2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_left.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_right.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_down.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_stairs_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/exit_up.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/flail.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/flame.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/girl.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/glimmer.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/gold.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grass_tuft2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grave.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/grey_grass.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/hedge.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/icy_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/jewel.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pine_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/pitchfork.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/plate_armor.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/purple_key.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/rainbow-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/roygbiv-slime.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/save-sparkle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scepter.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/scroll.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shield4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom1.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom2.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom3.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom4.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom5.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/shroom6.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sign.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump-n-jiggle.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime-jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/slime_jump.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/small_heart.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/snow_berry_tree.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/static.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/sword.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tapestry.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/throne.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/toadstool.toml',
        'src/apps/bitmappy/src/bitmappy/resources/sprites/tumbleweed.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/argent.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/athanor.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/augur.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/bramble.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/cantrip.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/cinder.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/diode.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/farad.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ferro.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/fuse.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/glamour.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/grimwire.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/henry.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/hertz.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/hex.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/joule.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/kelvin.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/lich.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/nixie.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/nyx.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ogham.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ohm.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/patch.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/puca.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/qubit.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/relay.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/retort.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/strix.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/tempest.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/triode.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/watt.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/wyrd.toml',
        'src/games/brave-adventurer/src/brave_adventurer_papyrus/sprites/player.toml',
        'src/games/paddleslap/src/paddleslap/sprites/ball.toml',
        'src/games/paddleslap/src/paddleslap/sprites/paddle_left.toml',
        'src/games/paddleslap/src/paddleslap/sprites/paddle_right.toml',
        'src/glitchygames/assets/eraser.toml',
        'src/glitchygames/assets/raspberry.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/small_heart.toml',
        'tests/fixtures/sprites/colors.toml',
        'tests/fixtures/sprites/foo2.toml',
        'tests/fixtures/sprites/girl.toml',
        'tests/fixtures/sprites/static.toml',
    }),
)

# LATER: frame_interval not whole 1/60 s ticks (the physics plan's tick, not this plan)
FRAME_INTERVALS_ARE_WHOLE_SIXTIETHS = KnownSpriteFailures(
    check='frame_intervals_are_whole_sixtieths',
    status='LATER',
    reason='frame_interval not whole 1/60 s ticks',
    removed_by="the physics plan's tick, not this plan",
    paths=frozenset({
        'src/apps/bitmappy/src/bitmappy/resources/sprites/colors.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/argent.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/athanor.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/augur.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/bramble.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/cantrip.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/cinder.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/diode.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/farad.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ferro.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/fuse.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/glamour.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/grimwire.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/henry.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/hertz.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/hex.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/joule.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/kelvin.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/lich.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/nixie.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/nyx.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ogham.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/ohm.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/patch.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/puca.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/qubit.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/relay.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/retort.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/strix.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/tempest.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/triode.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/watt.toml',
        'src/demos/mascot-demo/src/mascot_demo/sprites/wyrd.toml',
        'src/games/paddleslap/src/paddleslap/sprites/ball.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/channel_changer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/exit_door.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_dex.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_bag_theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_hands.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_lamp.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/intro_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/june.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_dot.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/laser_pointer.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_chair_reader.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lawn_zombie.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/lost.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/marisol.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/pizza_teen.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/saved.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/theo.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/tv.toml',
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/sprites/zap.toml',
        'tests/fixtures/sprites/colors.toml',
    }),
)

# LATER: float literals in [[transition]] conditions (the physics plan's tick, its 3.7)
TRANSITION_CONDITIONS_HAVE_NO_FLOAT_LITERALS = KnownSpriteFailures(
    check='transition_conditions_have_no_float_literals',
    status='LATER',
    reason='float literals in [[transition]] conditions',
    removed_by="the physics plan's tick (its 3.7), not this plan",
    paths=frozenset({
        'src/games/brave-adventurer/src/brave_adventurer_papyrus/sprites/cobra.toml',
        'src/games/brave-adventurer/src/brave_adventurer_papyrus/sprites/player.toml',
        'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
    }),
)

KNOWN_SPRITE_FAILURES: tuple[KnownSpriteFailures, ...] = (
    HEADER_HAS_THE_CURRENT_VERSION,
    TRANSPARENCY_KEY_ENTRY_IS_PRESENT,
    NO_KEY_STAND_IN,
    WRITER_ROUND_TRIP_KEEPS_THE_TEXT,
    SAVE_KEEPS_THE_PARSED_DOCUMENT,
    EVERY_PALETTE_ENTRY_IS_DRAWN,
    PROFILE_IS_DECLARED,
    PALETTE_COLORS_ARE_UNIQUE,
    NO_BYTE_IDENTICAL_COPIES,
    SPRITE_NAME_MATCHES_THE_FILE_STEM,
    FRAME_INTERVALS_ARE_WHOLE_SIXTIETHS,
    TRANSITION_CONDITIONS_HAVE_NO_FLOAT_LITERALS,
)
