"""The lighting pipeline: a frame's stages in order, the free output, and the two caches.

`light_frame` runs albedo -> regions -> shape -> normals -> materials -> contributions -> output
on one frame and returns a `LitFrame`: the lit surface, all drawing needs.
`light_frame_with_stages` returns the same lit frame with every stage map that made it
(`LightingStages`) for the debug panel and the AI layer; the materials and per-light
contributions are recomputed for it, never cached, so ask for them only for the sprite shown.

Two process caches, shaped like `compiled_sprites.SharedSpriteCache` (one per process by design,
a lock held only for a lookup or a store, the least recently used dropped past `limit_bytes`,
`clear()` for the test harness):

- `SHAPE_CACHE` (64 MiB): the maps before lighting (albedo, regions, height, normals), keyed by
  the frame fingerprint, the frame's format, and the shape and normal strategy names with their
  parameters' fingerprints. A `LayeredParameters` fingerprint hashes values only, not which model
  they are for, so the names are in the key.
- `LIT_FRAME_CACHE` (128 MiB): lit frames (the surface only), keyed by `lights.key()`, the light
  model name and its parameters' fingerprint, the material parameters' fingerprint, the output
  mode and the shape-side key. A moved light misses here but still hits `SHAPE_CACHE`.

Each cache counts its lookups (`traffic()`: hits and misses since it was last cleared), one per
lookup: `light_frame` looks the lit frame up once, and the shape side only on a lit-frame miss.
The scene's lighting step reads the counts before and after itself, so the debug overlay's
Lighting panel shows each frame's hits and misses (`CacheTraffic` subtracts). The counts are
process-wide, like the caches: a step's figures are its own only because the games of one process
(the Arcade's inner games) step one after another on one thread.

The frame's size and format (bits per pixel, masks, per-pixel alpha, colorkey and surface alpha)
are put in the keys here, so frames of equal pixel bytes but different sizes or formats never share
an entry; the caller's `frame_fingerprint` need only stand for the pixel bytes.

Cached values are read-only. Every stage map is frozen (its arrays non-writeable), and a
`LitFrame.surface` is shared by every caller that lights the same frame under the same key: never
draw on it or change it in place, as with `unlit_frame_surface()`; blit it, or copy it first. The
test harness fails a test that leaves a cached surface changed (`changed_entries`), with one
blind spot: a surface changed and then evicted before the test ends is no longer in the cache to
check, so it escapes. Shape entries hold only frozen maps, so their check never fires; they rely
on the arrays being non-writeable.

The free output (`OutputMode.FREE`): per sprite pixel (alpha above 0), the total is clipped to
0-1, encoded with `linear_to_srgb`, scaled to 0-255 and rounded once to 8 bits, half to even
(`np.rint`, as `AlbedoMap.as_surface` and `label_regions` round). The output is a copy of the
frame surface, so it has the frame's size, pixel format, flags, colorkey and surface alpha; only
sprite pixels' red, green and blue are written. Every alpha is kept exactly (the albedo's alpha is
the frame's), and a pixel outside the sprite keeps its original RGBA, the magenta key included,
so a fully transparent frame comes back unchanged. On a colorkey frame a lit pixel that rounds to
the key color would vanish, so its blue channel's lowest bit is flipped (255 to 254, 0 to 1).

Memory per cached 32x32 frame: a lit-frame entry is its surface, 4,096 bytes at 32 bits per pixel
(about 32,000 frames in 128 MiB); a shape-side entry is 63,488 bytes (albedo color 24,576, alpha
1,024, opaque mask 1,024, region labels 4,096, heights 8,192, normals 24,576; about 1,050 frames
in 64 MiB). Both scale with the pixel count.

Cost, measured 2026-11-24 on an Apple M4 Max (Python 3.15, three runs of
`pytest tests/benchmarks/test_benchmarks.py -k light_frame --benchmark-only`, other work holding
the load average near 10): one 32x32 frame (a two-color disc) lit by four lights (ambient, one
sun, two points), default strategies, specular on:

- cold, both caches empty (every stage runs): mean 3.5 ms, minimum 3.3 ms;
- a moved light, the shape side cached (materials, contributions and output run): mean 0.37 ms,
  minimum 0.36 ms;
- cached, a lit-frame hit: mean 40 us, minimum 33 us. Each round builds its own lights and
  settings, so this includes the lights' key, the frame's size and format and the settings' four
  parameter fingerprints; a caller that keeps its settings object pays the fingerprints once;
- every stage map of a frame already lit (`light_frame_with_stages`, warm caches): mean 0.32 ms,
  minimum 0.29 ms.

The Pi and browser cost targets (lighting plan 5.6) are to be measured from these benchmarks.
"""

from __future__ import annotations

import enum
import functools
import hashlib
import threading
from collections import OrderedDict
from typing import TYPE_CHECKING, Final, NamedTuple, Protocol, cast

import numpy as np
import pydantic
import pygame

from glitchygames.lighting.color import RgbChannel, linear_to_srgb
from glitchygames.lighting.maps import AlbedoMap, StageMap, albedo_from_surface
from glitchygames.lighting.materials import MaterialMaps, MaterialParameters, material_maps
from glitchygames.lighting.model import LightContributions, LightingInputs, light_contributions
from glitchygames.lighting.normals import NormalMap, compute_normals
from glitchygames.lighting.parameters import (
    LayeredParameters,  # ruff: ignore[typing-only-first-party-import] - pydantic resolves the settings' parameters at runtime
)
from glitchygames.lighting.regions import RegionMap, label_regions
from glitchygames.lighting.revalidating_model import RevalidatingModel
from glitchygames.lighting.shape import HeightField, compute_shape

if TYPE_CHECKING:
    from glitchygames.lighting.lights import SpriteSpaceLights

_BYTE_MAXIMUM = 255.0
# The smallest pixel size pygame.surfarray.pixels3d writes: 24- and 32-bit surfaces
_RGB_BYTES_PER_PIXEL = 3
DEFAULT_SHAPE_CACHE_LIMIT_BYTES = 64 * 1024 * 1024
DEFAULT_LIT_FRAME_CACHE_LIMIT_BYTES = 128 * 1024 * 1024

type ShapeKey = tuple[object, ...]
type LitFrameKey = tuple[object, ...]


class OutputMode(enum.StrEnum):
    """How a lit frame's colors are written (sub-plan 2 adds the profile and the scene's choice)."""

    FREE = 'free'


class LightingSettings(RevalidatingModel):
    """Everything besides the frame and the lights that changes a lit frame.

    The strategy names pick from `SHAPE_STRATEGIES`, `NORMAL_STRATEGIES` and `LIGHT_MODELS`; each
    set of parameters must be that strategy's model. The fingerprints are worked out once per
    settings object, so a caller that keeps its settings pays for them once; a copy (`model_copy`,
    from `RevalidatingModel`) is rebuilt through validation, so it never keeps the original's.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    shape_strategy: str
    shape_parameters: LayeredParameters[pydantic.BaseModel]
    normal_strategy: str
    normal_parameters: LayeredParameters[pydantic.BaseModel]
    materials: LayeredParameters[MaterialParameters]
    light_model: str
    model_parameters: LayeredParameters[pydantic.BaseModel]
    output: OutputMode = OutputMode.FREE

    @functools.cached_property
    def shape_key_part(self) -> tuple[str, str, str, str]:
        """The shape and normal strategy names with their parameters' fingerprints.

        Returns:
            tuple[str, str, str, str]: Shape name and fingerprint, normal name and fingerprint.

        """
        return (
            self.shape_strategy,
            self.shape_parameters.fingerprint(),
            self.normal_strategy,
            self.normal_parameters.fingerprint(),
        )

    @functools.cached_property
    def lit_key_part(self) -> tuple[str, str, str, str]:
        """The light model's name and fingerprint, the materials' fingerprint and the output mode.

        Returns:
            tuple[str, str, str, str]: The parts, in that order.

        """
        return (
            self.light_model,
            self.model_parameters.fingerprint(),
            self.materials.fingerprint(),
            self.output.value,
        )


def _array_bytes(*, stage_map: StageMap) -> int:
    """Count the bytes of a map's numpy arrays (tuples of arrays included).

    Returns:
        int: The byte count.

    """
    total = 0
    for name in type(stage_map).model_fields:
        value: object = getattr(stage_map, name)
        members: tuple[object, ...] = (
            tuple(cast('tuple[object, ...]', value)) if isinstance(value, tuple) else (value,)
        )
        total += sum(member.nbytes for member in members if isinstance(member, np.ndarray))
    return total


class ShapeStages(pydantic.BaseModel):
    """A frame's maps before lighting: what `SHAPE_CACHE` keeps."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    albedo: AlbedoMap
    regions: RegionMap
    height: HeightField
    normals: NormalMap

    @property
    def byte_count(self) -> int:
        """The bytes this entry counts against its cache's limit: its maps' arrays."""
        return sum(
            _array_bytes(stage_map=stage_map)
            for stage_map in (self.albedo, self.regions, self.height, self.normals)
        )

    def content_fingerprint(self) -> str:
        """A digest of the maps, from the fingerprints each map stored when it was made.

        It never changes, and that is not a check: a shape entry relies on its maps' arrays being
        non-writeable (`frozen_copy`), so nothing can change one in place. Kept so both caches
        answer the harness's `changed_entries` alike.

        Returns:
            str: The SHA-256 hex digest.

        """
        digest = hashlib.sha256()
        for stage_map in (self.albedo, self.regions, self.height, self.normals):
            digest.update(stage_map.fingerprint.encode())
        return digest.hexdigest()


def _surface_bytes(*, surface: pygame.Surface) -> int:
    """Count a surface's pixel bytes.

    Returns:
        int: Width times height times bytes per pixel.

    """
    return surface.get_width() * surface.get_height() * surface.get_bytesize()


class LitFrame(pydantic.BaseModel):
    """A lit frame: what drawing needs, and all `LIT_FRAME_CACHE` keeps.

    `surface` is read-only by convention: it is shared through `LIT_FRAME_CACHE`, so never draw on
    it or change it in place (blit it, or copy it first), as with `unlit_frame_surface()`.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    surface: pygame.Surface

    @property
    def byte_count(self) -> int:
        """The bytes this entry counts against its cache's limit: its surface's pixels."""
        return _surface_bytes(surface=self.surface)

    def content_fingerprint(self) -> str:
        """A digest of the surface: its pixels, colorkey and surface alpha.

        Returns:
            str: The SHA-256 hex digest.

        """
        surface = self.surface
        digest = hashlib.sha256(pygame.image.tobytes(surface, 'RGBA'))
        digest.update(repr((surface.get_colorkey(), surface.get_alpha())).encode())
        return digest.hexdigest()


class LightingStages(pydantic.BaseModel):
    """A lit frame and every stage map that made it, for the debug panel and the AI layer.

    Never cached whole: `light_frame_with_stages` reads the shape side from `SHAPE_CACHE` and
    the lit frame from `LIT_FRAME_CACHE` (so `lit.surface` is the shared, read-only one) and
    recomputes the materials and the contributions.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    lit: LitFrame
    albedo: AlbedoMap
    regions: RegionMap
    height: HeightField
    normals: NormalMap
    materials: MaterialMaps
    contributions: LightContributions


class CacheTraffic(NamedTuple):
    """A cache's lookups: how many found a value (hits) and how many did not (misses).

    A NamedTuple, not a pydantic model: read twice per cache on every lighting step.
    """

    hits: int
    misses: int

    def __sub__(self, other: CacheTraffic) -> CacheTraffic:
        """Return the traffic between an earlier reading and this one.

        Args:
            other (CacheTraffic): The earlier reading.

        Returns:
            CacheTraffic: The hits and misses since then.

        """
        return CacheTraffic(hits=self.hits - other.hits, misses=self.misses - other.misses)


class CachedValue(Protocol):
    """What a `LightingCache` keeps: its size and a digest of its contents."""

    @property
    def byte_count(self) -> int:
        """The bytes the value counts against the cache's limit."""
        ...

    def content_fingerprint(self) -> str:
        """A digest of the value's contents.

        Returns:
            str: The digest.

        """
        ...


class LightingCache[KeyT, ValueT: CachedValue]:
    """A process cache of read-only lighting stages, shaped like `SharedSpriteCache`.

    Reads and keeps take one lock, held only for the lookup or the store: the stages are computed
    outside it, so two lights of one frame at once may both compute, and `keep` gives both the
    first. `clear` exists for the test harness, which starts every test with empty caches.
    """

    def __init__(self, *, limit_bytes: int) -> None:
        """Start empty.

        Args:
            limit_bytes (int): The bytes kept before the least recently used are dropped.

        """
        self._values: OrderedDict[KeyT, ValueT] = OrderedDict()
        # Each kept value's content fingerprint when kept (changed_entries)
        self._fingerprints: dict[KeyT, str] = {}
        # Each kept value's byte count when kept, and their running sum (no sum per store)
        self._byte_counts: dict[KeyT, int] = {}
        self._held = 0
        # Lookups since the last clear (traffic)
        self._hits = 0
        self._misses = 0
        self._lock = threading.Lock()
        self.limit_bytes: int = limit_bytes

    def __len__(self) -> int:
        """The number of values kept.

        Returns:
            int: The count.

        """
        return len(self._values)

    @property
    def bytes_held(self) -> int:
        """The bytes every kept value counts against the limit."""
        with self._lock:
            return self._held

    def kept(self, *, key: KeyT) -> ValueT | None:
        """Return the value kept under key, if any (it becomes the most recently used).

        Args:
            key (KeyT): The value's key.

        Returns:
            ValueT | None: The value, or None.

        """
        with self._lock:
            value = self._values.get(key)
            if value is None:
                self._misses += 1
            else:
                self._hits += 1
                self._values.move_to_end(key)
            return value

    def traffic(self) -> CacheTraffic:
        """Return the lookups (`kept`) since the cache was last cleared.

        Returns:
            CacheTraffic: The hits and misses.

        """
        with self._lock:
            return CacheTraffic(hits=self._hits, misses=self._misses)

    def keep(self, *, key: KeyT, value: ValueT) -> ValueT:
        """Keep a fresh value under key, unless one is kept already.

        Args:
            key (KeyT): The value's key.
            value (ValueT): The fresh value.

        Returns:
            ValueT: The value now kept under key: the first one when another call kept one first.

        """
        with self._lock:
            kept = self._values.get(key)
            if kept is not None:
                self._values.move_to_end(key)
                return kept
            self._values[key] = value
            self._fingerprints[key] = value.content_fingerprint()
            self._byte_counts[key] = value.byte_count
            self._held += self._byte_counts[key]
            self._evict_past_the_limit(keep=key)
            return value

    def changed_entries(self) -> list[KeyT]:
        """Return the keys of kept values whose contents changed since they were kept.

        A kept value is never written: a change is a caller drawing on a shared lit surface. The
        test harness fails a test that leaves one.

        Returns:
            list[KeyT]: The changed values' keys, in the cache's order.

        """
        with self._lock:
            return [
                key
                for key, value in self._values.items()
                if value.content_fingerprint() != self._fingerprints[key]
            ]

    def clear(self) -> None:
        """Forget every value and the traffic (the harness's reset; the next light computes)."""
        with self._lock:
            self._values.clear()
            self._fingerprints.clear()
            self._byte_counts.clear()
            self._held = 0
            self._hits = 0
            self._misses = 0

    def _evict_past_the_limit(self, *, keep: KeyT) -> None:
        """Drop the least recently used values, never keep, until the rest fit the limit."""
        for key in list(self._values):
            if self._held <= self.limit_bytes:
                return
            if key == keep:
                continue
            del self._values[key]
            del self._fingerprints[key]
            self._held -= self._byte_counts.pop(key)


# The process's caches of lighting stages (LightingCache)
SHAPE_CACHE: Final[LightingCache[ShapeKey, ShapeStages]] = LightingCache(
    limit_bytes=DEFAULT_SHAPE_CACHE_LIMIT_BYTES
)
LIT_FRAME_CACHE: Final[LightingCache[LitFrameKey, LitFrame]] = LightingCache(
    limit_bytes=DEFAULT_LIT_FRAME_CACHE_LIMIT_BYTES
)


def _shape_stages(*, frame_surface: pygame.Surface, settings: LightingSettings) -> ShapeStages:
    """Compute a frame's maps before lighting.

    Returns:
        ShapeStages: Albedo, regions, height and normals.

    """
    albedo = albedo_from_surface(surface=frame_surface)
    regions = label_regions(albedo=albedo)
    height = compute_shape(
        name=settings.shape_strategy,
        albedo=albedo,
        regions=regions,
        parameters=settings.shape_parameters.resolve(),
    )
    normals = compute_normals(
        name=settings.normal_strategy,
        height=height,
        parameters=settings.normal_parameters.resolve(),
        opaque=albedo.opaque,
    )
    return ShapeStages(albedo=albedo, regions=regions, height=height, normals=normals)


def free_output(
    *, frame_surface: pygame.Surface, albedo: AlbedoMap, total: np.ndarray
) -> pygame.Surface:
    """Write the lit colors of the sprite's pixels into a copy of the frame (see the docstring).

    The free output both ways of lighting a frame share: the keyed lit frames here and the light
    pools' (`glitchygames.lighting.pools`).

    Args:
        frame_surface (pygame.Surface): The frame.
        albedo (AlbedoMap): The frame's albedo (its opaque mask says which pixels are written).
        total (np.ndarray): The linear total per pixel, (H, W, 3).

    Returns:
        pygame.Surface: The copy, the frame's size and format.

    """
    encoded = linear_to_srgb(values=np.clip(total, 0.0, 1.0)) * _BYTE_MAXIMUM
    lit = np.rint(encoded).astype(np.uint8)
    colorkey = frame_surface.get_colorkey()
    if colorkey is not None:
        # Channel by channel: a seventh of np.all over the color axis on a 320x180 frame (0.05 ms
        # against 0.36, measured 2026-11-25)
        red, green, blue = RgbChannel.RED, RgbChannel.GREEN, RgbChannel.BLUE
        is_key = (
            (lit[:, :, red] == colorkey[red])
            & (lit[:, :, green] == colorkey[green])
            & (lit[:, :, blue] == colorkey[blue])
        )
        lit[:, :, blue] ^= is_key.astype(np.uint8)
    output = frame_surface.copy()
    pixels = pygame.surfarray.pixels3d(output)
    # Copied in place where the sprite is, never gathered into a copy first: half the time on a
    # 320x180 frame (1.5 ms against 2.9, measured 2026-11-25)
    np.copyto(pixels, lit.transpose(1, 0, 2), where=albedo.opaque.T[:, :, None])
    del pixels  # unlock the surface
    return output


def _surface_format(*, surface: pygame.Surface) -> tuple[object, ...]:
    """Describe what of a surface's format the pipeline reads or the output copies.

    Returns:
        tuple[object, ...]: Size, bits per pixel, masks, per-pixel alpha, colorkey and surface
            alpha.

    """
    colorkey = surface.get_colorkey()
    return (
        surface.get_size(),
        surface.get_bitsize(),
        surface.get_masks(),
        bool(surface.get_flags() & pygame.SRCALPHA),
        None if colorkey is None else tuple(colorkey),
        surface.get_alpha(),
    )


class _LightingKeys(NamedTuple):
    """One call's cache keys, worked out once (a NamedTuple: built on every call, hit or miss)."""

    shape: ShapeKey
    lit: LitFrameKey


def check_frame(*, frame_surface: pygame.Surface, lights: SpriteSpaceLights) -> None:
    """Refuse a frame the lights are not for, or one the pipeline cannot read.

    Both ways of lighting a frame check it so: the keyed lit frames here and the light pools'
    (`glitchygames.lighting.pools`).

    Args:
        frame_surface (pygame.Surface): The frame.
        lights (SpriteSpaceLights): The lights relative to it.

    Raises:
        ValueError: If the lights are for another size, or the frame has under 24 bits per pixel.

    """
    width, height = frame_surface.get_size()
    if (lights.sprite_width, lights.sprite_height) != (width, height):
        message = (
            f'the lights are for a {lights.sprite_width}x{lights.sprite_height} sprite, '
            f'not this {width}x{height} frame'
        )
        raise ValueError(message)
    if frame_surface.get_bytesize() < _RGB_BYTES_PER_PIXEL:
        message = f'the frame must have 24 or 32 bits per pixel, not {frame_surface.get_bitsize()}'
        raise ValueError(message)


def _shape_key(
    *, frame_surface: pygame.Surface, frame_fingerprint: str, settings: LightingSettings
) -> ShapeKey:
    """Return a frame's shape-side key: its fingerprint, its format and the shape strategies.

    The frame's format is in the key (and so in the lit-frame key, which holds it), so frames of
    equal pixels but different formats (which read as different albedo, or copy out differently)
    never share an entry, whatever the caller's fingerprint covers.

    Returns:
        ShapeKey: The key.

    """
    return (frame_fingerprint, _surface_format(surface=frame_surface), *settings.shape_key_part)


def _lighting_keys(
    *,
    frame_surface: pygame.Surface,
    frame_fingerprint: str,
    lights: SpriteSpaceLights,
    settings: LightingSettings,
) -> _LightingKeys:
    """Check the call and work out its cache keys (`check_frame`, `_shape_key`).

    Returns:
        _LightingKeys: The shape-side and lit-frame keys.

    """
    check_frame(frame_surface=frame_surface, lights=lights)
    shape = _shape_key(
        frame_surface=frame_surface, frame_fingerprint=frame_fingerprint, settings=settings
    )
    # lights.key() is cached on the light set, as is the quantized set light_contributions uses.
    return _LightingKeys(shape=shape, lit=(lights.key(), *settings.lit_key_part, shape))


def _kept_shape_stages(
    *, frame_surface: pygame.Surface, key: ShapeKey, settings: LightingSettings
) -> ShapeStages:
    """Return a frame's maps before lighting from `SHAPE_CACHE`, computing and keeping them first.

    Returns:
        ShapeStages: The kept maps (the first kept, when another call kept them meanwhile).

    """
    stages = SHAPE_CACHE.kept(key=key)
    if stages is None:
        stages = SHAPE_CACHE.keep(
            key=key, value=_shape_stages(frame_surface=frame_surface, settings=settings)
        )
    return stages


def shape_stages(
    *, frame_surface: pygame.Surface, frame_fingerprint: str, settings: LightingSettings
) -> ShapeStages:
    """Return a frame's maps before lighting (albedo, regions, height, normals), cached.

    One lookup in `SHAPE_CACHE`, as the keyed lighting makes on a lit-frame miss; the light pools
    (`glitchygames.lighting.pools`) light from the same maps.

    Args:
        frame_surface (pygame.Surface): The frame, 24 or 32 bits per pixel.
        frame_fingerprint (str): A digest standing for the frame's pixels (its format is added to
            the key here).
        settings (LightingSettings): The strategies and their parameters.

    Returns:
        ShapeStages: The maps, read-only: shared through the cache.

    """
    return _kept_shape_stages(
        frame_surface=frame_surface,
        key=_shape_key(
            frame_surface=frame_surface, frame_fingerprint=frame_fingerprint, settings=settings
        ),
        settings=settings,
    )


def _stages_and_lit_frame(
    *,
    frame_surface: pygame.Surface,
    keys: _LightingKeys,
    lights: SpriteSpaceLights,
    settings: LightingSettings,
    lit_frame_missed: bool,
) -> LightingStages:
    """Run every stage from the shape side on, keeping the shape side and the lit frame.

    Args:
        frame_surface (pygame.Surface): The frame.
        keys (_LightingKeys): The call's cache keys.
        lights (SpriteSpaceLights): The lights relative to the frame.
        settings (LightingSettings): The strategies and parameters.
        lit_frame_missed (bool): The caller looked the lit frame up and missed, so it is not
            looked up (and counted) again; `keep` still gives the first value when another call
            kept one meanwhile.

    Returns:
        LightingStages: The lit frame (the one kept, when another call kept one first) and maps.

    """
    stages = _kept_shape_stages(frame_surface=frame_surface, key=keys.shape, settings=settings)
    materials = material_maps(regions=stages.regions, parameters=settings.materials.resolve())
    contributions = light_contributions(
        inputs=LightingInputs(
            albedo=stages.albedo, normals=stages.normals, materials=materials, lights=lights
        ),
        model=settings.light_model,
        parameters=settings.model_parameters.resolve(),
    )
    lit = None if lit_frame_missed else LIT_FRAME_CACHE.kept(key=keys.lit)
    if lit is None:
        surface = free_output(
            frame_surface=frame_surface, albedo=stages.albedo, total=contributions.total
        )
        lit = LIT_FRAME_CACHE.keep(key=keys.lit, value=LitFrame(surface=surface))
    return LightingStages(
        lit=lit,
        albedo=stages.albedo,
        regions=stages.regions,
        height=stages.height,
        normals=stages.normals,
        materials=materials,
        contributions=contributions,
    )


def light_frame(
    *,
    frame_surface: pygame.Surface,
    frame_fingerprint: str,
    lights: SpriteSpaceLights,
    settings: LightingSettings,
) -> LitFrame:
    """Light one frame, from the caches when its key was lit before (see the module docstring).

    Only sprite pixels (alpha above 0) are written; every other pixel, alpha and the format are
    the frame's. On a colorkey frame, a lit pixel that rounds to exactly the key color (magenta)
    has its blue channel's lowest bit flipped, (255, 0, 255) becoming (255, 0, 254), so it is
    drawn rather than vanishing.

    Args:
        frame_surface (pygame.Surface): The frame, 24 or 32 bits per pixel.
        frame_fingerprint (str): A digest standing for the frame's pixels (its format is added to
            the key here).
        lights (SpriteSpaceLights): The lights relative to the frame, of the frame's size.
        settings (LightingSettings): The strategies, their parameters and the output mode.

    Returns:
        LitFrame: The lit surface, read-only: shared through the cache.

    """
    keys = _lighting_keys(
        frame_surface=frame_surface,
        frame_fingerprint=frame_fingerprint,
        lights=lights,
        settings=settings,
    )
    lit = LIT_FRAME_CACHE.kept(key=keys.lit)
    if lit is not None:
        return lit
    return _stages_and_lit_frame(
        frame_surface=frame_surface,
        keys=keys,
        lights=lights,
        settings=settings,
        lit_frame_missed=True,
    ).lit


def light_frame_with_stages(
    *,
    frame_surface: pygame.Surface,
    frame_fingerprint: str,
    lights: SpriteSpaceLights,
    settings: LightingSettings,
) -> LightingStages:
    """Light one frame as `light_frame` does, and return every stage map too (the debug panel's).

    The shape side comes from `SHAPE_CACHE` and the lit frame from `LIT_FRAME_CACHE` when kept
    (both are kept when not); the materials and contributions are always recomputed, so this
    costs a moved light's relight (see the module docstring), meant for the one sprite a panel
    shows rather than every draw.

    Args:
        frame_surface (pygame.Surface): The frame, 24 or 32 bits per pixel.
        frame_fingerprint (str): A digest standing for the frame's pixels.
        lights (SpriteSpaceLights): The lights relative to the frame, of the frame's size.
        settings (LightingSettings): The strategies, their parameters and the output mode.

    Returns:
        LightingStages: The lit frame (the cached one) and its stage maps.

    """
    keys = _lighting_keys(
        frame_surface=frame_surface,
        frame_fingerprint=frame_fingerprint,
        lights=lights,
        settings=settings,
    )
    return _stages_and_lit_frame(
        frame_surface=frame_surface,
        keys=keys,
        lights=lights,
        settings=settings,
        lit_frame_missed=False,
    )
