"""Collision layer system for organizing sprite-vs-sprite collision checks.

CollisionManager groups sprites into named layers and provides efficient
pair-checking between layers with callbacks.

Usage:
    collisions = CollisionManager()
    player_layer = collisions.add_layer('player')
    enemy_layer = collisions.add_layer('enemies')
    player_layer.add(player_sprite)
    enemy_layer.add(cobra_sprite)
    collisions.check_overlap('player', 'enemies', on_player_hit_enemy)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, TypeIs

from glitchygames.collision.bounds import sprite_opaque_bounds, trims_transparent_hitbox
from glitchygames.collision.detection import (
    WorldRectSprite,
    check_aabb_overlap,
    get_collision_rect,
    is_world_rect_sprite,
    snapped_world_position,
)
from glitchygames.sprite_calls import RemovalNotingGroup, engine_groups_that_hear_every_removal_of

if TYPE_CHECKING:
    from collections.abc import Callable

    import pygame


class CollisionLayer:
    """A named group of sprites that participate in collision.

    Sprites in a layer can be checked against sprites in another
    layer (or the same layer for intra-group collisions).

    Args:
        name: Human-readable name for this layer.

    """

    def __init__(self, name: str) -> None:
        """Initialize the collision layer."""
        self.name = name
        self._sprites: list[Any] = []
        # Counts the changes to the membership (add, remove, clear that changed it), so a
        # collision pass walks the layer again only after a callback changed it.
        self.version = 0

    def add(self, sprite: object) -> None:
        """Add a sprite to this layer.

        Args:
            sprite: The sprite to track for collision.

        """
        if sprite not in self._sprites:
            self._sprites.append(sprite)
            self.version += 1

    def remove(self, sprite: object) -> None:
        """Remove a sprite from this layer.

        Args:
            sprite: The sprite to remove.

        """
        if sprite in self._sprites:
            self._sprites.remove(sprite)
            self.version += 1

    def clear(self) -> None:
        """Remove all sprites from this layer."""
        if self._sprites:
            self._sprites.clear()
            self.version += 1

    @property
    def sprites(self) -> list[Any]:
        """All sprites currently in this layer.

        Returns:
            List of sprites in this layer.

        """
        return self._sprites

    def __len__(self) -> int:
        """Number of sprites in this layer.

        Returns:
            Sprite count.

        """
        return len(self._sprites)


class CollisionManager:
    """Manages collision layers and checks between them.

    Provides a clean API for registering sprite groups and running
    collision checks with callbacks. Replaces manual sprite list
    iteration in game code.
    """

    def __init__(self) -> None:
        """Initialize the collision manager."""
        self._layers: dict[str, CollisionLayer] = {}

    def add_layer(self, name: str) -> CollisionLayer:
        """Create and register a named collision layer.

        Args:
            name: Unique name for this layer (e.g., 'player', 'enemies').

        Returns:
            The created CollisionLayer.

        Raises:
            ValueError: If a layer with this name already exists.

        """
        if name in self._layers:
            msg = f"Collision layer '{name}' already exists"
            raise ValueError(msg)
        layer = CollisionLayer(name)
        self._layers[name] = layer
        return layer

    def get_layer(self, name: str) -> CollisionLayer:
        """Get a collision layer by name.

        Args:
            name: The layer name.

        Returns:
            The CollisionLayer.

        Raises:
            KeyError: If no layer with this name exists.

        """
        if name not in self._layers:
            msg = f"No collision layer named '{name}'"
            raise KeyError(msg)
        return self._layers[name]

    def check_overlap(
        self,
        layer_a_name: str,
        layer_b_name: str,
        callback: Callable[[Any, Any], None],
    ) -> None:
        """Check all pairs between two layers, calling callback on collision.

        For each sprite in layer_a that overlaps a sprite in layer_b,
        calls callback(sprite_a, sprite_b). Uses hitbox-aware collision
        rects when available.

        If layer_a and layer_b are the same, checks all unique pairs
        within the layer (no self-collision, no duplicate pairs).

        Every pair is tested against where both sprites are when it is tested: after a
        callback runs, sprite_a's rect is computed again, so a callback that moves
        sprite_a (a knock-back, a teleport) changes which later sprite_b it meets in
        this pass, and sprite_b's rect is read fresh for each pair.

        A sprite a callback removes from its layer, or kills (it was alive in a pygame
        group when the pass began and no longer is), is skipped by every remaining pair
        of the pass, as sprite_a and as sprite_b: a bullet that destroys one enemy does
        not hit a second one later in the pass. A sprite removed and added back is tested
        again. Both layers are iterated as snapshots taken at the start, so a callback
        may add or remove sprites (e.g. collect a pickup) without skipping pairs; a
        sprite added during the pass waits for the next one.

        How a kill is noticed does not change who is skipped: a sprite in the engine's group
        (``RemovalNotingGroup``) says when it leaves a group, so a pass asks ``alive()`` only
        of sprites that left one; a sprite in a plain pygame group says nothing and is asked
        for every pair after the first callback.

        Outcomes depend on layer order: pairs are tested once each, in layer order, and
        a pair already tested earlier in the pass is not tested again after a later
        callback moves a sprite. A sprite_b that overlapped sprite_a's old place and
        comes earlier in the layer has already been tested; only the pairs after the
        callback see the new place.

        Args:
            layer_a_name: Name of the first layer.
            layer_b_name: Name of the second layer.
            callback: Called with (sprite_a, sprite_b) on each collision.

        """
        layer_a = self.get_layer(layer_a_name)
        layer_b = self.get_layer(layer_b_name)

        same_layer = layer_a_name == layer_b_name
        # Snapshots: callbacks may change the layers while we iterate
        sprites_a = list(layer_a.sprites)
        all_sprites_b = sprites_a if same_layer else list(layer_b.sprites)
        watch = _PassWatch(layer_snapshots=[(layer_a, sprites_a), (layer_b, all_sprites_b)])
        # No callback has run yet, so nothing is gone: the pair loop asks only once one has.
        watching = False
        # Only a callback can change where a sprite is, so each sprite's rect is worked out once
        # between callbacks (a same-layer pass meets each sprite once per sprite before it) and
        # the memo is dropped after every callback: later pairs read rects fresh.
        rects: dict[int, pygame.Rect] = {}

        try:
            for index_a, sprite_a in enumerate(sprites_a):
                if watching and watch.may_skip and watch.is_gone(sprite_a):
                    continue
                rect_a = _memoized_collision_rect(rects, sprite_a)

                sprites_b = all_sprites_b[index_a + 1 :] if same_layer else all_sprites_b

                for sprite_b in sprites_b:
                    if watching and watch.may_skip and watch.is_gone(sprite_b):
                        continue
                    rect_b = _memoized_collision_rect(rects, sprite_b)
                    if check_aabb_overlap(rect_a, rect_b):
                        if not watching:
                            watch.before_callback()
                        callback(sprite_a, sprite_b)
                        watching = True
                        watch.after_callback()
                        rects.clear()
                        if watch.may_skip and watch.is_gone(sprite_a):
                            break
                        # The callback may have moved sprite_a: later pairs see it there.
                        rect_a = _memoized_collision_rect(rects, sprite_a)
        finally:
            watch.close()

    def check_single(
        self,
        sprite: object,
        layer_name: str,
        callback: Callable[[Any, Any], None],
    ) -> None:
        """Check one sprite against all sprites in a layer (iterating a snapshot of it).

        After a callback runs, the sprite's rect is computed again, so a callback that
        moves it changes which later sprites in the layer it meets. A layer sprite a
        callback removes from the layer or kills is skipped for the rest of the pass, and
        so is the checked sprite once it is killed (it need not be in the layer, so only
        a kill ends its pass). Outcomes depend on layer order: a sprite already tested
        earlier in the pass is not tested again after a later callback moves the sprite.

        Args:
            sprite: The sprite to check.
            layer_name: Name of the layer to check against.
            callback: Called with (sprite, other) on each collision.

        """
        layer = self.get_layer(layer_name)
        rect = get_sprite_collision_rect(sprite)

        # Snapshot: the callback may change the layer while we iterate
        others = list(layer.sprites)
        watch = _PassWatch(layer_snapshots=[(layer, others)], checked_sprite=sprite)
        watching = False
        try:
            for other in others:
                if other is sprite or (watching and watch.may_skip and watch.is_gone(other)):
                    continue
                other_rect = get_sprite_collision_rect(other)
                if check_aabb_overlap(rect, other_rect):
                    if not watching:
                        watch.before_callback()
                    callback(sprite, other)
                    watching = True
                    watch.after_callback()
                    if watch.may_skip and watch.is_gone(sprite):
                        break
                    rect = get_sprite_collision_rect(sprite)
        finally:
            watch.close()

    @property
    def layer_names(self) -> list[str]:
        """Names of all registered layers."""
        return list(self._layers.keys())


class _GroupMember(Protocol):
    """A pygame sprite: alive() says whether it belongs to any group (kill() ends that)."""

    def alive(self) -> bool:
        """Whether the sprite belongs to any group."""
        ...


def _has_alive(sprite: object) -> TypeIs[_GroupMember]:
    """Whether a sprite has pygame's alive() (plain test sprites and UI stand-ins may not).

    Args:
        sprite: Any object.

    Returns:
        True if the sprite has an alive attribute.

    """
    return hasattr(sprite, 'alive')


def _is_alive_in_a_group(sprite: object) -> bool:
    """Whether a sprite is in a pygame group now (False for one with no alive()).

    Args:
        sprite: Any object.

    Returns:
        True if it has alive() and that says True.

    """
    return _has_alive(sprite) and sprite.alive()


def _memoized_collision_rect(rects: dict[int, pygame.Rect], sprite: object) -> pygame.Rect:
    """A sprite's collision rect, worked out once per memo (the pass clears it after a callback).

    Args:
        rects: The memo, keyed by sprite id.
        sprite: The sprite.

    Returns:
        What get_sprite_collision_rect returns for it.

    """
    key = id(sprite)
    rect = rects.get(key)
    if rect is None:
        rect = rects[key] = get_sprite_collision_rect(sprite)
    return rect


class _PassWatch:
    """What a collision pass needs to know about sprites its callbacks removed or killed.

    A callback may remove a sprite from its layer or kill it (it was alive in a pygame group when
    the first callback was about to run, and is in none now); the pass skips such a sprite for
    its remaining pairs. Nothing changes until a callback runs, so nothing is looked at before
    the first one. After that:

    - Membership: the ids of the snapshot sprites no longer in their layer are worked out from
      the layers as they are now (so a sprite removed and added back is tested again), but only
      when a layer's ``version`` says a callback changed it. A pass costs the walks its changes
      need, not one per callback.
    - Kills, heard: a sprite whose every group is an engine group (``RemovalNotingGroup``) says
      when it leaves one: the pass opens a walk (``begin_walk``, the removal hook's own log) on
      each of those groups just before the first callback and reads the logs after each callback.
      Such a sprite is asked ``alive()`` only once it has been heard leaving a group (it may
      still be in another), so a pair asks nothing while no sprite has left. ``kill()`` through
      any group is heard, a layer or not.
    - Kills, asked: a sprite that is alive in a group but not only in engine groups (a plain
      pygame group says nothing) is asked ``alive()`` when it is about to be tested, which is
      the same as asking after the last callback, as only a callback can change it.

    Attributes:
        layer_snapshots: Each layer with the snapshot of its sprites taken when the pass began.
        checked_sprite: A sprite outside the snapshots whose kill ends the pass (check_single).
        may_skip: False while no sprite can be gone, so the pair loop need not ask ``is_gone``.

    """

    def __init__(
        self,
        *,
        layer_snapshots: list[tuple[CollisionLayer, list[Any]]],
        checked_sprite: object | None = None,
    ) -> None:
        """Watch the snapshots; nothing is read until the first callback."""
        self.layer_snapshots = layer_snapshots
        self.checked_sprite = checked_sprite
        self._heard_alive_at_start: set[int] = set()
        self._asked_alive_at_start: set[int] = set()
        self._versions: list[int] = []
        self._removed_from_layers: set[int] = set()
        # One walk (RemovalNotingGroup.begin_walk) per engine group the watched sprites are in
        self._walks: list[tuple[RemovalNotingGroup, list[tuple[Any, bool]], int]] = []
        self._heard_left: set[int] = set()
        # False while nothing has left a layer or a group (and no plain-group sprite is asked), so
        # the pair loop skips the is_gone call altogether; set once something might have.
        self.may_skip = False

    def before_callback(self) -> None:
        """Once, before the first callback: open the groups' walks, note who is in a group."""
        walked: dict[int, RemovalNotingGroup] = {}
        watched = [sprite for _layer, snapshot in self.layer_snapshots for sprite in snapshot]
        if self.checked_sprite is not None:
            watched.append(self.checked_sprite)
        for sprite in watched:
            engine_groups = engine_groups_that_hear_every_removal_of(sprite)
            if engine_groups is not None:
                self._heard_alive_at_start.add(id(sprite))
                walked.update((id(group), group) for group in engine_groups)
            elif _is_alive_in_a_group(sprite):
                self._asked_alive_at_start.add(id(sprite))
        # Every removal from those groups from now on is noted in their walks, whichever group
        # kill() was called through and whether or not it is a collision layer.
        self._walks = [(group, group.begin_walk(), 0) for group in walked.values()]
        self._versions = [layer.version for layer, _snapshot in self.layer_snapshots]
        self.may_skip = bool(self._asked_alive_at_start)

    def close(self) -> None:
        """End the groups' walks (the pass is over, or a callback raised); safe to call twice."""
        for group, log, _counted in self._walks:
            group.end_walk(log)
        self._walks = []

    def after_callback(self) -> None:
        """Walk the layers again only if a callback changed one; note if anything can be gone."""
        if self._hear_the_groups():
            self.may_skip = True
        for index, (layer, _snapshot) in enumerate(self.layer_snapshots):
            if layer.version != self._versions[index]:
                break
        else:
            return
        self._versions = [layer.version for layer, _snapshot in self.layer_snapshots]
        removed: set[int] = set()
        for layer, snapshot in self.layer_snapshots:
            members = {id(sprite) for sprite in layer.sprites}
            removed.update(id(sprite) for sprite in snapshot if id(sprite) not in members)
        self._removed_from_layers = removed
        self.may_skip = True

    def is_gone(self, sprite: object) -> bool:
        """Whether the pass skips a sprite: removed from its layer or killed by a callback.

        Killed means it was alive in a group when the first callback ran and is in none now; a
        sprite that was never in a group is not killed (alive() is False for it from the start).
        Only meaningful once a callback has run.

        Returns:
            True if a callback removed or killed it.

        """
        key = id(sprite)
        if key in self._removed_from_layers:
            return True
        if key in self._heard_alive_at_start:
            return key in self._heard_left and not _is_alive_in_a_group(sprite)
        return key in self._asked_alive_at_start and not _is_alive_in_a_group(sprite)

    def _hear_the_groups(self) -> bool:
        """Take in what the groups' walks noted since last asked (only a callback can add to it).

        Returns:
            True once any sprite has been heard leaving an engine group.

        """
        for index, (group, log, counted) in enumerate(self._walks):
            if len(log) != counted:
                self._heard_left.update(id(sprite) for sprite, left in log[counted:] if left)
                self._walks[index] = (group, log, len(log))
        return bool(self._heard_left)


class ScreenRectSprite(Protocol):
    """A sprite with only a rect (UI elements), as get_sprite_collision_rect reads it.

    The rect is typed pygame.Rect because get_sprite_collision_rect returns it unchanged as
    its pygame.Rect result; a sprite whose rect is an FRect gets that FRect back.
    """

    @property
    def rect(self) -> pygame.Rect | None:
        """The sprite's screen rect, or None before it has one."""
        ...


def _has_rect(sprite: object) -> TypeIs[ScreenRectSprite]:
    """Whether a sprite has a rect attribute (which may still be None).

    Args:
        sprite: Any object; only the presence of rect is checked.

    Returns:
        True if the sprite has a rect attribute.

    """
    return hasattr(sprite, 'rect')


def get_sprite_collision_rect(sprite: object) -> pygame.Rect:
    """Extract a collision rect from a sprite.

    Handles sprites with world_x/world_y (game objects) and
    sprites with only rect (UI elements).

    Returns:
        A pygame.Rect for collision detection. Sprites with world_x/world_y
        get a rect in world coordinates (see get_collision_rect); sprites with
        only rect get a screen-space rect, trimmed to the visible pixels of
        their image unless they have no image or set
        TRIM_TRANSPARENT_HITBOX = False (then their rect, unchanged); sprites
        with neither get an empty rect.

    """
    import pygame

    if is_world_rect_sprite(sprite):
        return get_collision_rect(sprite, sprite.world_x, sprite.world_y)

    if _has_rect(sprite) and sprite.rect is not None:
        image = getattr(sprite, 'image', None)
        if image is not None and trims_transparent_hitbox(sprite):
            visible_bounds = sprite_opaque_bounds(sprite, image=image)
            return pygame.Rect(
                sprite.rect.x + visible_bounds.x,
                sprite.rect.y + visible_bounds.y,
                visible_bounds.width,
                visible_bounds.height,
            )
        return sprite.rect

    return pygame.Rect(0, 0, 0, 0)


def collision_rect_offset(sprite: WorldRectSprite) -> tuple[int, int]:
    """Return the offset of a world sprite's collision rect from its snapped world position.

    Terrain code uses it to place a sprite so its collision rect (not its whole image) is
    flush against a surface: ``world_x = wall_left - (offset_x + rect.width)`` puts the rect's
    right edge on ``wall_left``, and ``world_x = wall_right - offset_x`` puts its left edge on
    ``wall_right``.

    Args:
        sprite (WorldRectSprite): A sprite with world_x and world_y.

    Returns:
        tuple[int, int]: (offset_x, offset_y) of the collision rect's top-left.

    """
    collision_rect = get_collision_rect(sprite, sprite.world_x, sprite.world_y)
    snapped_world_x, snapped_world_y = snapped_world_position(
        sprite, sprite.world_x, sprite.world_y
    )
    return (collision_rect.x - snapped_world_x, collision_rect.y - snapped_world_y)
