"""Frame management classes for sprite animation.

This module contains:
- FrameManager: Centralized frame state management with observer pattern
- SpriteFrame: Represents a single frame of an animated sprite
"""

from __future__ import annotations

from typing import TYPE_CHECKING, override

import pygame

# Imported under another name so it does not shadow SpriteFrame.opaque_bounds in reading
from glitchygames.collision.bounds import opaque_bounds as measure_opaque_bounds

from .frame_surface import build_frame_surface, filled_with_transparency

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.sprites.animated import AnimatedSprite


class FrameManager:
    """Centralized frame state management for animation system."""

    def __init__(self, animated_sprite: AnimatedSprite) -> None:
        """Initialize with reference to the animated sprite."""
        self.animated_sprite = animated_sprite
        self._current_animation = ''
        self._current_frame = 0
        self._observers: list[object] = []

    def add_observer(self, observer: object) -> None:
        """Add an observer that will be notified of frame changes."""
        if observer not in self._observers:
            self._observers.append(observer)

    def remove_observer(self, observer: object) -> None:
        """Remove an observer."""
        if observer in self._observers:
            self._observers.remove(observer)

    def notify_observers(
        self,
        change_type: str,
        old_value: str | int,
        new_value: str | int,
    ) -> None:
        """Notify all observers of a frame change."""
        for observer in self._observers:
            on_frame_change = getattr(observer, 'on_frame_change', None)
            if callable(on_frame_change):
                on_frame_change(change_type, old_value, new_value)

    @property
    def current_animation(self) -> str:
        """The current animation name."""
        return self._current_animation

    @current_animation.setter
    def current_animation(self, value: str) -> None:
        """Set the current animation and notify observers."""
        if value != self._current_animation:
            old_value = self._current_animation
            self._current_animation = value
            self._current_frame = 0  # Reset frame when animation changes
            self.notify_observers('animation', old_value, value)

    @property
    def current_frame(self) -> int:
        """The current frame index."""
        return self._current_frame

    @current_frame.setter
    def current_frame(self, value: int) -> None:
        """Set the current frame and notify observers."""
        if value != self._current_frame:
            old_value = self._current_frame
            self._current_frame = value
            self.notify_observers('frame', old_value, value)

    def set_frame(self, frame_index: int) -> bool:
        """Set the current frame with bounds checking.

        Returns:
            bool: True if the frame was set successfully, False otherwise.

        """
        animation_data = self.animated_sprite.animation_data
        if self._current_animation in animation_data:
            max_frames = len(animation_data[self._current_animation])
            if 0 <= frame_index < max_frames:
                self.current_frame = frame_index
                return True
        return False

    def set_animation(self, animation_name: str) -> bool:
        """Set the current animation with validation.

        Returns:
            bool: True if the animation was set successfully, False otherwise.

        """
        if animation_name in self.animated_sprite.animation_data:
            self.current_animation = animation_name
            return True
        return False

    def get_frame_data(self) -> SpriteFrame | None:
        """Get the current frame data.

        Returns:
            The frame data for the current animation and frame, or None if not available.

        """
        animation_data = self.animated_sprite.animation_data
        if self._current_animation in animation_data and self._current_frame < len(
            animation_data[self._current_animation],
        ):
            return animation_data[self._current_animation][self._current_frame]
        return None

    def get_frame_count(self) -> int:
        """Get the number of frames in the current animation.

        Returns:
            int: The number of frames, or 0 if no current animation.

        """
        animation_data = self.animated_sprite.animation_data
        if self._current_animation in animation_data:
            return len(animation_data[self._current_animation])
        return 0


class SpriteFrame:
    """Represents a single frame of an animated sprite.

    A frame made by ``sharing`` points at a compiled sprite's surface and pixels, shared with
    every sprite loaded from the same text (glitchygames/sprites/compiled_sprites.py). Its public
    ``image`` and ``pixels`` copy them on their first read (copy-on-write, the owner, 2026-11-18):
    whatever a caller then does, drawing into the surface from C included, reaches only this
    frame's copy. The engine reads through ``read_only_image`` and ``read_only_pixels``, which
    never copy, so a sprite that is only played keeps sharing (``is_sharing``).
    """

    def __init__(
        self,
        surface: pygame.Surface,
        duration: float = 0.5,
        hitbox: pygame.Rect | None = None,
    ) -> None:
        """Initialize a sprite frame.

        Args:
            surface: The pygame surface for this frame
            duration: How long this frame should be displayed (in seconds)
            hitbox: Optional collision hitbox rect (offset from frame origin).
                    If None, hitbox defaults to the full frame dimensions.

        """
        self._image = surface
        # True while _image is a compiled sprite's surface, shared with other frames (sharing)
        self._image_is_shared = False
        self._rect = pygame.Rect((0, 0), surface.get_size())
        self.duration = duration
        # A list of this frame's own, or a compiled sprite's tuple while _pixels_are_shared
        self._pixels: Sequence[tuple[int, ...]] = []
        self._pixels_are_shared = False
        # The compile's drawn surface of these pixels at scale 1, for a frame made by sharing
        self._shared_drawn_surface: pygame.Surface | None = None
        # What every frame sharing one compile frame shares beyond its pixels (its fingerprint,
        # its mirror): one object per compile frame, kept on it (see shared_surfaces); None for a
        # frame of its own
        self._shared_surfaces: SharedFrameSurfaces | None = None
        # The pixel rows this frame was loaded from, glyph for glyph, or None for a frame built
        # in code or whose rows the load had to repair. A save writes them back while the
        # frame's pixels still match them (AnimatedSprite._rows_kept_from_load), so two glyphs
        # sharing a color both survive
        self.loaded_pixel_rows: tuple[str, ...] | None = None
        self._hitbox: pygame.Rect | None = hitbox
        # (surface measured, its visible-pixel bounds); see opaque_bounds()
        self._opaque_bounds_cache: tuple[pygame.Surface, pygame.Rect] | None = None

    @classmethod
    def sharing(
        cls,
        template: SpriteFrame,
        *,
        drawn_surface: pygame.Surface | None = None,
        shared_surfaces: SharedFrameSurfaces | None = None,
    ) -> SpriteFrame:
        """Return a new frame pointing at template's surface and pixels, copied on first read.

        The rect and hitbox are the new frame's own copies; the duration and loaded pixel rows
        are template's values.

        Args:
            template: A compiled sprite's frame.
            drawn_surface: The compile's drawn surface of template at scale 1, shared while the
                pixels are (``shared_drawn_surface``).
            shared_surfaces: What every sprite sharing template shares beyond its pixels (its
                fingerprint and mirror), kept while the pixels are shared: the compile's one
                object for template (``CompiledSprite.shared_frame_surfaces``). None makes one
                of the frame's own from drawn_surface, with no fingerprint.

        Returns:
            SpriteFrame: The new frame, sharing.

        """
        hitbox = None if template._hitbox is None else template._hitbox.copy()
        frame = cls(template._image, duration=template.duration, hitbox=hitbox)
        frame._image_is_shared = True
        frame._rect = template._rect.copy()
        frame._pixels = template._pixels
        frame._pixels_are_shared = True
        frame._shared_drawn_surface = drawn_surface
        frame._shared_surfaces = (
            shared_surfaces
            if shared_surfaces is not None
            else SharedFrameSurfaces(drawn_surface=drawn_surface, fingerprint=None)
        )
        frame.loaded_pixel_rows = template.loaded_pixel_rows
        # Measured from the same surface, so still true of it (opaque_bounds copies its rect)
        frame._opaque_bounds_cache = template._opaque_bounds_cache
        return frame

    @property
    def is_sharing(self) -> bool:
        """Whether this frame still points at a compiled sprite's surface and pixels, both."""
        return self._image_is_shared and self._pixels_are_shared

    @property
    def image(self) -> pygame.Surface:
        """The frame's surface, the frame's own: a shared one is copied on this first read."""
        if self._image_is_shared:
            self._image = self._image.copy()
            self._image_is_shared = False
        return self._image

    @image.setter
    def image(self, new_image: pygame.Surface) -> None:
        """Set the image."""
        self._image = new_image
        self._image_is_shared = False

    @property
    def read_only_image(self) -> pygame.Surface:
        """The frame's current surface, shared or its own, never copied: never change it."""
        return self._image

    @property
    def pixels(self) -> list[tuple[int, ...]]:
        """The frame's pixels as a list of its own: shared ones are copied on this first read.

        Always a list the caller may change in place: pixels given as a tuple (as a compile's
        templates hold them) read back as an equal list, the frame's own, so a write in place
        never reaches pixels another frame may share.
        """
        if self._pixels_are_shared or not isinstance(self._pixels, list):
            self._pixels = list(self._pixels)
            self._pixels_are_shared = False
        return self._pixels

    @pixels.setter
    def pixels(self, new_pixels: Sequence[tuple[int, ...]]) -> None:
        """Set the pixels (kept as given, as a plain attribute would keep them)."""
        self._pixels = new_pixels
        self._pixels_are_shared = False

    @property
    def shared_drawn_surface(self) -> pygame.Surface | None:
        """The compile's drawn surface at scale 1 while the pixels are still shared, else None.

        Shared by every sprite drawing this frame: never change it in place (as for
        AnimatedSprite.unlit_frame_surface).
        """
        return self._shared_drawn_surface if self._pixels_are_shared else None

    @property
    def shared_surfaces(self) -> SharedFrameSurfaces | None:
        """What this frame shares with every sprite of its compile, while its pixels are shared.

        None for a frame whose pixels were written since, or one built in code.
        """
        return self._shared_surfaces if self._pixels_are_shared else None

    @property
    def read_only_pixels(self) -> Sequence[tuple[int, ...]]:
        """The frame's current pixels, shared or its own, never copied: never change them."""
        return self._pixels

    @property
    def rect(self) -> pygame.Rect:
        """The sprite stack pygame.Rect."""
        return self._rect

    @rect.setter
    def rect(self, new_rect: pygame.Rect) -> None:
        """Set the rect."""
        self._rect = new_rect

    @property
    def hitbox(self) -> pygame.Rect:
        """The collision hitbox for this frame.

        Returns the explicit hitbox if one was set, otherwise the full frame rect. That
        fallback is only SpriteFrame's own value: AnimatedSprite.hitbox, which is what
        collision uses, resolves an explicit frame hitbox first, then the sprite-level
        default hitbox, then the frame's visible pixels (see its resolution order), and
        checks has_explicit_hitbox rather than relying on this fallback. Always returns a
        valid pygame.Rect.
        """
        if self._hitbox is not None:
            return self._hitbox
        return self._rect

    @hitbox.setter
    def hitbox(self, value: pygame.Rect | None) -> None:
        """Set the collision hitbox, or None to clear the explicit hitbox."""
        self._hitbox = value

    def opaque_bounds(self) -> pygame.Rect:
        """Return the visible-pixel bounds of this frame's image, measured once per surface.

        Animation frame images are treated as immutable, so the bounds are cached (a frame
        still sharing a compile's surface keeps them with the compile: one measure for every
        sprite sharing it). The
        cached value is tied to the surface it was measured from: assigning a new ``image``
        (as Papyrus's prepare_papyrus_sprite does after loading) measures the new surface.
        Drawing into a frame's surface in place is not detected: change a frame's pixels with
        ``set_pixel_data``, which gives it a new surface.

        Returns:
            pygame.Rect: A new rect (see glitchygames.collision.bounds.opaque_bounds).

        """
        shared_surfaces = self._shared_surfaces if self._image_is_shared else None
        if shared_surfaces is not None:
            # Still the compile's surface, which no sprite changes in place: the first sprite
            # to ask measures it for every sprite sharing the frame
            cached_entry = shared_surfaces.opaque_bounds_cache
        else:
            cached_entry = self._opaque_bounds_cache
        if cached_entry is not None and cached_entry[0] is self._image:
            return cached_entry[1].copy()
        visible_bounds = measure_opaque_bounds(self._image)
        if shared_surfaces is not None:
            shared_surfaces.opaque_bounds_cache = (self._image, visible_bounds)
        else:
            self._opaque_bounds_cache = (self._image, visible_bounds)
        return visible_bounds.copy()

    @property
    def has_explicit_hitbox(self) -> bool:
        """Whether this frame has an explicitly set hitbox.

        When False, the hitbox property returns the full frame rect as a fallback.
        """
        return self._hitbox is not None

    def __getitem__(self, index: int) -> SpriteFrame:
        """Return a sprite from the stack.

        Returns:
            'SpriteFrame': The item at the given index.

        """
        return self

    def get_size(self) -> tuple[int, int]:
        """Return the size of the surface.

        Returns:
            tuple[int, int]: The size.

        """
        return self._image.get_size()

    def get_alpha(self) -> int | None:
        """Return the alpha value of the surface.

        Returns:
            int | None: The alpha.

        """
        return self._image.get_alpha()

    def get_colorkey(self) -> tuple[int, int, int, int] | None:
        """Return the colorkey of the surface.

        Returns:
            tuple[int, int, int, int] | None: The colorkey.

        """
        return self._image.get_colorkey()

    def get_pixel_data(self) -> list[tuple[int, ...]]:
        """Get pixel data as a list of RGB or RGBA tuples.

        Returns:
            list[tuple[int, ...]]: The pixel data.

        """
        if self._pixels:
            return list(self._pixels)
        # Extract pixels from the surface
        width, height = self._image.get_size()
        extracted_pixels: list[tuple[int, int, int, int]] = []
        for y in range(height):
            for x in range(width):
                # Surface.get_at always returns an RGBA Color
                color = self._image.get_at((x, y))
                extracted_pixels.append((color.r, color.g, color.b, color.a))
        return extracted_pixels  # ty: ignore[invalid-explicit-return]

    def set_pixel_data(self, pixels: Sequence[tuple[int, ...]]) -> None:
        """Set pixel data from a sequence of RGB or RGBA tuples.

        Accepts a read-only ``Sequence`` (rather than ``list``) so callers can pass
        lists of fixed-arity tuples such as ``list[tuple[int, int, int, int]]``;
        ``list`` is invariant, so those would not match ``list[tuple[int, ...]]``.
        The input is always copied into a new list.

        The frame's image becomes a new surface of the same size, built from the pixels the way
        a loaded frame's is (``frame_surface.build_frame_surface``), so it draws exactly them:
        only alpha 0 hides, a translucent pixel keeps its alpha, opaque magenta is visible.
        Written into the old surface in place, a surface without per-pixel alpha drew the key
        as opaque magenta and translucent pixels opaque, a keyed one hid any pixel of its
        colorkey's color, and the visible bounds stayed measured from the old pixels. Pixels
        past width * height are ignored; positions past the last pixel given draw nothing.
        """
        self.pixels = list(pixels)
        width, height = self._image.get_size()
        drawn = filled_with_transparency(pixels=self._pixels, count=width * height)
        self.image = build_frame_surface(width=width, height=height, pixels=drawn)

    @override
    def __repr__(self) -> str:
        """Return string representation of the frame.

        Returns:
            str: The string representation.

        """
        hitbox_info = f', hitbox={self._hitbox}' if self._hitbox is not None else ''
        return f'SpriteFrame(size={self._image.get_size()}, duration={self.duration}{hitbox_info})'


class SharedFrameSurfaces:
    """What every sprite sharing one compile frame shares beyond its pixels.

    One per compile frame, kept by the compile (``CompiledSprite.shared_frame_surfaces``) and
    handed to every frame sharing it (``SpriteFrame.sharing``), so it lives in
    ``ENGINE_SPRITE_CACHE`` with the compile (the harness empties the cache around every test):

    - ``drawn_surface``: the frame drawn at scale 1 (``SpriteFrame.shared_drawn_surface``);
    - ``fingerprint``: what names the frame's pixels among every compile's frames: a digest of the
      compile's key (its text's digest, source and loading class) with the frame's index and
      animation (``AnimatedSprite._apply_compiled_sprite``), so lighting keys a frame's cached
      stages without reading its pixels;
    - ``mirrored_drawn_surface()``: the drawn surface mirrored left to right, made on the first
      call by any sprite, so every sprite drawing the frame mirrored shares one mirror: four kids
      facing right flip each frame once between them.

    Never change a surface it holds in place. The cache covers the mirror as it covers the
    frames: ``changed_entries`` reports a mirror that no longer matches a fresh flip of its drawn
    surface (``mirror_is_unchanged``), and a built mirror counts against the cache's byte limit
    (``mirror_byte_count``).
    """

    def __init__(self, *, drawn_surface: pygame.Surface | None, fingerprint: str | None) -> None:
        """Hold the frame's drawn surface and fingerprint; the mirror is made on first use.

        Args:
            drawn_surface: The frame drawn at scale 1, or None.
            fingerprint: What names the frame's pixels, or None.

        """
        self.drawn_surface = drawn_surface
        self.fingerprint = fingerprint
        self._mirrored_drawn_surface: pygame.Surface | None = None
        # (the compile frame's surface, its visible-pixel bounds): measured by the first frame
        # sharing it, read by every other (never changed in place, like the surface itself)
        self.opaque_bounds_cache: tuple[pygame.Surface, pygame.Rect] | None = None

    def mirrored_drawn_surface(self) -> pygame.Surface | None:
        """Return the drawn surface mirrored left to right, made once, or None without one.

        Returns:
            pygame.Surface | None: The shared mirror.

        """
        if self.drawn_surface is None:
            return None
        if self._mirrored_drawn_surface is None:
            self._mirrored_drawn_surface = pygame.transform.flip(
                self.drawn_surface, flip_x=True, flip_y=False
            )
        return self._mirrored_drawn_surface

    @property
    def mirror_byte_count(self) -> int:
        """The bytes of the built mirror's pixels; 0 before it is built."""
        mirrored = self._mirrored_drawn_surface
        if mirrored is None:
            return 0
        return mirrored.get_width() * mirrored.get_height() * mirrored.get_bytesize()

    def mirror_is_unchanged(self) -> bool:
        """Say whether the built mirror still matches a fresh flip of the drawn surface.

        Its pixels, colorkey and surface alpha are compared; a mirror not built yet is unchanged.

        Returns:
            bool: False when something wrote into the shared mirror.

        """
        mirrored = self._mirrored_drawn_surface
        if mirrored is None or self.drawn_surface is None:
            return True
        fresh = pygame.transform.flip(self.drawn_surface, flip_x=True, flip_y=False)
        return pygame.image.tobytes(mirrored, 'RGBA') == pygame.image.tobytes(fresh, 'RGBA') and (
            mirrored.get_colorkey(),
            mirrored.get_alpha(),
        ) == (fresh.get_colorkey(), fresh.get_alpha())
