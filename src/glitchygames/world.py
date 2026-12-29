"""World space: sprites that live in world coordinates and are positioned by the engine."""

from __future__ import annotations

import enum
import logging
import math
import weakref
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable

import pygame

from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.pixel_snap import (
    HALF_PIXEL,
    PixelSnapMode,
    active_default_snap_mode,
    resolve_snap_mode,
    snap_to_pixel,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from glitchygames.camera import Camera2D
    from glitchygames.scenes import Scene

log: logging.Logger = logging.getLogger('game.world')

# Scenes already warned that the game and the engine both moved the camera (warn once each)
_scenes_warned_about_double_update: weakref.WeakSet[Scene] = weakref.WeakSet()

# Sprites this far outside the screen still count as visible, so they never pop in at the edge
CULL_MARGIN_PIXELS = 32


class CoordinateSpace(enum.Enum):
    """Where a sprite's position lives.

    SCREEN: fixed on the screen (HUD, UI). WORLD: moves with the camera.
    """

    SCREEN = 'screen'
    WORLD = 'world'


@runtime_checkable
class WorldPositioned(Protocol):
    """Something with a world position: the static type of a camera follow target.

    Camera2D.follow() and Camera2D.follow_target use it, and Scene.camera_target() reads the
    target's world_x and world_y through it. The members are read-only properties because
    the engine only reads them, so plain attributes and properties (as the example games'
    players use) both match.

    Whether the engine positions a sprite is decided at runtime by its declaration alone,
    ``COORDINATE_SPACE = CoordinateSpace.WORLD`` (is_world_positioned), so the frame accepts
    any sprite in all_sprites; screen_position_for then raises a TypeError naming a declared
    world sprite without world_x/world_y. The declaration is not part of this Protocol: the
    type checker infers ``COORDINATE_SPACE = CoordinateSpace.WORLD`` as a literal type, which
    does not match a mutable protocol attribute typed ``CoordinateSpace``.
    """

    @property
    def world_x(self) -> float:
        """World X of the sprite's top-left."""
        ...

    @property
    def world_y(self) -> float:
        """World Y of the sprite's top-left."""
        ...


class _PositionedSprite(Protocol):
    """The sprite attributes the positioning step writes."""

    rect: pygame.Rect
    dirty: int
    visible: int


def is_world_positioned(sprite: object) -> bool:
    """Report whether the engine positions this sprite (it declared CoordinateSpace.WORLD).

    Args:
        sprite: Any object; sprites without COORDINATE_SPACE are screen space.

    Returns:
        bool: True only when COORDINATE_SPACE is CoordinateSpace.WORLD.

    """
    # Looked up by name: any pygame sprite may be in a scene's group (a game's own DirtySprite,
    # GhostSprite), and one without the declaration is screen space
    return getattr(sprite, 'COORDINATE_SPACE', CoordinateSpace.SCREEN) is CoordinateSpace.WORLD


# The four terms of a sprite's screen position that do not depend on the sprite: the camera's
# x and y and the WORLD shake's x and y, each snapped with one snap mode
_CameraSnapTerms = tuple[int, int, int, int]


def camera_snap_terms(*, camera: Camera2D, mode: PixelSnapMode) -> _CameraSnapTerms:
    """Snap the camera position and the WORLD shake offset with one snap mode.

    These four values are the same for every sprite using the mode, so a frame computes them
    once per mode (position_world_sprites) instead of once per sprite.

    Args:
        camera: The camera whose position and WORLD shake are snapped.
        mode: The snap mode, a sprite's own or the active default.

    Returns:
        _CameraSnapTerms: Snapped camera x, camera y, shake x and shake y.

    """
    # The WORLD shake offset is read, never advanced here: the camera's update or aim, or the
    # engine's still-camera step (SceneManager._advance_still_camera_shake), advances it
    shake_x, shake_y = camera.shake_effect.offset
    return (
        snap_to_pixel(camera.world_x, mode),
        snap_to_pixel(camera.world_y, mode),
        snap_to_pixel(shake_x, mode),
        snap_to_pixel(shake_y, mode),
    )


def _not_a_world_sprite_message(*, sprite: object) -> str:
    """Build the message for a sprite that declares world space but has no world position.

    Args:
        sprite: The offending sprite.

    Returns:
        str: The message to raise a TypeError with.

    """
    return f'{type(sprite).__name__} declares CoordinateSpace.WORLD but has no world_x/world_y'


def _fractional_draw_offset_message(*, sprite: object, draw_offset: tuple[object, object]) -> str:
    """Build the message for a sprite whose draw_offset is not whole pixels.

    Args:
        sprite: The offending sprite.
        draw_offset: The offset it declares.

    Returns:
        str: The message to raise a TypeError with.

    """
    return f'{type(sprite).__name__} draw_offset must be whole pixels (ints), got {draw_offset!r}'


def _screen_position_with_terms(
    *,
    sprite: object,
    camera: Camera2D,
    camera_snap_terms_by_mode: dict[PixelSnapMode, _CameraSnapTerms],
    mode: PixelSnapMode,
) -> tuple[int, int]:
    """Compute screen_position_for, filling camera_snap_terms_by_mode as modes are first seen.

    Args:
        sprite: A sprite declaring CoordinateSpace.WORLD.
        camera: The camera whose position and WORLD shake place the sprite.
        mode: The snap mode to place the sprite with, resolved by the caller (the sprite's own,
            else the active default, which the caller reads only when a sprite needs it and
            then once: it cannot change while the caller loops).
        camera_snap_terms_by_mode: Camera terms already snapped this frame, by snap mode. The
            caller keeps the camera and its shake unchanged while it reuses the dictionary.

    Returns:
        tuple[int, int]: The whole-pixel screen top-left.

    Raises:
        TypeError: If the sprite declares world space but lacks world_x or world_y, or its
            draw_offset is not whole pixels.

    """
    # Looked up by name: sprite is any object (the declaration is checked at runtime only), and
    # one without its world position gets the TypeError below
    world_x = getattr(sprite, 'world_x', None)
    world_y = getattr(sprite, 'world_y', None)
    if world_x is None or world_y is None:
        raise TypeError(_not_a_world_sprite_message(sprite=sprite))

    terms = camera_snap_terms_by_mode.get(mode)
    if terms is None:
        terms = camera_snap_terms(camera=camera, mode=mode)
        camera_snap_terms_by_mode[mode] = terms
    camera_x, camera_y, shake_x, shake_y = terms
    # Looked up by name: only frame-anchored sprites (AnimatedSprite, GhostSprite) have one
    draw_offset_x, draw_offset_y = getattr(sprite, 'draw_offset', (0, 0))
    if not (
        isinstance(draw_offset_x, int)
        and not isinstance(draw_offset_x, bool)
        and isinstance(draw_offset_y, int)
        and not isinstance(draw_offset_y, bool)
    ):
        raise TypeError(
            _fractional_draw_offset_message(
                sprite=sprite, draw_offset=(draw_offset_x, draw_offset_y)
            )
        )
    if mode is PixelSnapMode.NEAREST_HALF_UP:
        # snap_to_pixel's NEAREST_HALF_UP arithmetic inlined: the default mode, and a call per
        # axis per sprite is most of this function's cost
        whole_x = math.floor(world_x)
        whole_y = math.floor(world_y)
        snapped_x = whole_x + 1 if world_x - whole_x >= HALF_PIXEL else whole_x
        snapped_y = whole_y + 1 if world_y - whole_y >= HALF_PIXEL else whole_y
    else:
        snapped_x = snap_to_pixel(world_x, mode)
        snapped_y = snap_to_pixel(world_y, mode)
    return (
        snapped_x - camera_x - shake_x + draw_offset_x,
        snapped_y - camera_y - shake_y + draw_offset_y,
    )


def screen_position_for(*, sprite: object, camera: Camera2D) -> tuple[int, int]:
    """Screen top-left for a world sprite: snap(world) - snap(camera) - shake, plus draw_offset.

    Sprite and camera are snapped separately with the sprite's snap mode, so sprites that move
    with the camera keep a constant on-screen spacing instead of shimmering by a pixel.
    The shake offset is snapped with the same mode, so a +/-0.5 shake is not mirrored (FLOOR
    moves only for -0.5, NEAREST_HALF_UP only for +0.5), as the spec specifies.

    Args:
        sprite: A sprite declaring CoordinateSpace.WORLD.
        camera: The camera whose position and WORLD shake place the sprite.

    Returns:
        tuple[int, int]: The whole-pixel screen top-left. A sprite that declares world space
            but lacks world_x or world_y, or whose draw_offset is not whole pixels, raises a
            TypeError.

    """
    return _screen_position_with_terms(
        sprite=sprite,
        camera=camera,
        camera_snap_terms_by_mode={},
        mode=resolve_snap_mode(sprite=sprite),
    )


def position_world_sprites(
    *, sprites: Iterable[object], camera: Camera2D, screen_size: tuple[int, int]
) -> None:
    """Place every world sprite on screen from the camera and cull it.

    Writes only rect.topleft, dirty (set to 1 when the sprite moved, unless it is 2) and
    visible (on screen within CULL_MARGIN_PIXELS and not hidden). visible is written only when
    it changes, because DirtySprite's visible setter also marks the sprite dirty. Screen-space
    sprites are skipped entirely.

    Args:
        sprites: The sprites to consider (normally the scene's all_sprites).
        camera: The camera to position world sprites from.
        screen_size: The screen (width, height) used for culling.

    """
    cull_rect = pygame.Rect((0, 0), screen_size).inflate(
        2 * CULL_MARGIN_PIXELS, 2 * CULL_MARGIN_PIXELS
    )
    # The camera and its shake are fixed for the frame: snap them once per snap mode
    camera_snap_terms_by_mode: dict[PixelSnapMode, _CameraSnapTerms] = {}
    # The scene's default snap mode is fixed for the frame too: read once, when the first sprite
    # that has no mode of its own needs it, not per sprite and not when every sprite has one
    default_mode: PixelSnapMode | None = None
    for sprite in sprites:
        if not is_world_positioned(sprite):
            continue
        # The same rule as pixel_snap.resolve_snap_mode. Looked up by name: any sprite may be
        # positioned, and only some declare a mode
        mode = getattr(sprite, 'pixel_snap_mode', None)
        if not isinstance(mode, PixelSnapMode):
            if default_mode is None:
                default_mode = active_default_snap_mode()
            mode = default_mode
        new_topleft = _screen_position_with_terms(
            sprite=sprite,
            camera=camera,
            camera_snap_terms_by_mode=camera_snap_terms_by_mode,
            mode=mode,
        )
        positioned_sprite = cast('_PositionedSprite', sprite)
        if positioned_sprite.rect.topleft != new_topleft:
            positioned_sprite.rect.topleft = new_topleft
            # dirty == 2 sprites already redraw every frame; keep their mode
            mark_dirty_for_redraw(positioned_sprite)
        # Looked up by name: a world sprite need not declare hidden (World Space)
        is_visible = positioned_sprite.rect.colliderect(cull_rect) and not getattr(
            sprite, 'hidden', False
        )
        # DirtySprite's visible setter marks the sprite dirty, so write only on a change
        if bool(positioned_sprite.visible) != is_visible:
            positioned_sprite.visible = int(is_visible)


def aim_camera(*, scene: Scene, camera: Camera2D, dt: float) -> None:
    """Move the camera toward the scene's camera target (the engine's camera aim step).

    The target comes from scene.camera_target() (an override, else the camera's follow target).
    None means a manual camera: it is left alone (its WORLD shake still advances, in the scene
    manager's still-camera step at the end of the frame). An axis the camera does not follow
    keeps the camera's current goal on that axis (Camera2D.aim_at). If game code also called
    camera.update() this frame, a warning is logged once per scene and the camera is still
    aimed.

    The double-update warning is tracked per scene, but the manual-update flag it reads
    (Camera2D.updated_by_game_this_frame) is per camera: the scene manager must call
    camera.begin_frame() exactly once per frame, before scene logic, or the flag carries over
    from an earlier frame.

    Args:
        scene: The active scene.
        camera: The scene's camera.
        dt: Delta time in seconds since the last frame.

    """
    target = scene.camera_target()
    if target is None:
        return
    if camera.updated_by_game_this_frame and scene not in _scenes_warned_about_double_update:
        log.warning(
            'camera.update() called by the game while the engine is also aiming the camera; '
            'remove the manual call or stop following (scene %s)',
            scene.NAME,
        )
        _scenes_warned_about_double_update.add(scene)
    target_x, target_y = target
    camera.aim_at(target_x=target_x, target_y=target_y, dt=dt)
