"""The sound library: one-call ``sound()``, the cache modes and compile accounting.

The first request for a sound compiles it, equal requests return the same ``Sound``, and getting a
sound never plays it (feature spec 3.1, impl spec 6.2 and 6.4). With cache ``none`` getting a
sound renders nothing: a ``Sound`` holds only what identifies it and what a game may read of it,
and every play compiles it anew (``compile_for_play``), which forces mid-frame rendering for
benchmarks; a sound played 5 times compiles 5 times (AUD-MEAS-001). The pieces of work are timed
by the library's ``AudioAccountant`` (impl spec 11.0).

What a game may read of a sound (``length``, ``peak``, ``sample_rate``) never depends on the
cache, which is replay-local, so a replay under another mode reads the same, bit for bit. Under
``ram`` the request's compile sets them, and ``release()`` (the memory limit's eviction) keeps
them. Under ``none`` (Rulings R49 and R50) nothing renders or decodes at request:
- a spec's and a version 0 recipe's ``length`` is derived the way the compile sizes its samples
  (``render.rendered_frame_count``, ``Effect.frame_count``), and their ``sample_rate`` is
  the rate they compile at;
- a recorded file's ``length`` and ``sample_rate`` are known only by decoding it (a mixer
  converts it as it loads; a truncated WAV decodes fewer frames than its header claims), so
  they come from a decode on their first read;
- ``peak`` likewise comes from a compile on its first read.
That compile is counted and attributed like any other, and what it gives is kept. A play's
compile gives them too, so a read after a play compiles nothing more.

The engine's own sounds (the CRT power-on's, ``engine_sound``) compile once per process
(the owner, 2026-11-02): their compiled samples are kept in ``ENGINE_SOUND_CACHE``, by identity
key (impl spec 6.2: the key holds the mixer's rate and the tuning, so a mixer restarted at another
rate compiles anew), and every later request, in any library of any engine context, reuses them.
The first compile is counted and attributed like any compile, in the library that asked; a reuse
is a counted hit. They are outside a library's cache mode and memory limit: under ``none`` they
stay compiled and their plays compile nothing, the memory limit never evicts them, and
``bytes_held`` leaves them out. Each library makes its own ``Sound`` of them (its own player and
pygame sound) over the shared samples, which are read-only (impl spec 10.1). The cache is a
read-only cache in the engine context's sense (plans/2026-10-25-engine-context.md, the audit's
read-only rows): values computed only from their keys, never written after they are made.
"""

from __future__ import annotations

import enum
import hashlib
import json
import logging
import sysconfig
import threading
import wave
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol, cast

import numpy as np
import numpy.typing as npt
import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.audio.assets import (
    INSTRUMENT_SEPARATOR,
    RECORDED_SOUND_SUFFIXES,
    SOUND_FILE_SUFFIX,
    ShortNameIndex,
    SoundEntry,
    SoundFile,
    is_path_reference,
    load_sound_file,
    require_recorded_file,
)
from glitchygames.audio.effects import Effect
from glitchygames.audio.exceptions import AudioUnavailableError, SoundAssetError, SoundRenderError
from glitchygames.audio.instrument import UNPITCHED_REFERENCE_HZ, Instrument, build_spec
from glitchygames.audio.mix import Mix, MixedPart, MixRecipe
from glitchygames.audio.pitch import resolve_pitch
from glitchygames.audio.render import render_sound, rendered_frame_count
from glitchygames.audio.spec import (
    AUDIO_RENDER_VERSION,
    PlaybackDefaults,
    SoundSpec,
    identity_key,
)
from glitchygames.audio.synth import (
    PCM16_SCALE,
    SIGNED_16_BIT_FORMAT,
    FloatArray,
    mixer_sample_rate,
    to_pcm16,
)
from glitchygames.audio.voices import SoundHandle
from glitchygames.checks import required

if TYPE_CHECKING:
    from glitchygames.audio.accounting import AudioAccountant
    from glitchygames.audio.disk_cache import CachedSamples, DiskSoundCache
    from glitchygames.audio.live_instrument import LiveSoundHandle
    from glitchygames.audio.pitch import PitchLike, Tuning
    from glitchygames.audio.waves import WaveRegistry

log: logging.Logger = logging.getLogger('game.audio.library')

Int16Array = npt.NDArray[np.int16]


# What ``sound()`` takes, and a game declares in ``Scene.SOUNDS``: a short name or a path, an
# instrument, an effect, or a mix (instrument parts compiled into one sound)
type SoundSource = str | Instrument | Effect | Mix
DEFAULT_MEMORY_LIMIT_BYTES: Final[int] = 256 * 1024 * 1024
GENERATED_NAME_PREFIX: Final[str] = 'instrument'
GENERATED_NAME_DIGITS: Final[int] = 8
IDENTITY_KEY_HEX_DIGITS: Final[int] = 32  # 128 bits, as spec.identity_key
STEREO_CHANNELS: Final[int] = 2
WAVE_SAMPLE_WIDTH_BYTES: Final[int] = 2  # 16-bit PCM
# SoundLibrary's refusal of cache disk without a disk layer
DISK_LAYER_REQUIRED_MESSAGE: Final[str] = 'cache disk needs a disk cache to keep sounds in'


@dataclass(frozen=True, slots=True)
class CompiledSamples:
    """A compiled sound's samples and what a game may read of them, shared read-only.

    Only the int16 samples are kept, however the sound was made: compiled (its float64 render
    dropped, ``Sound.release_float_samples``) or read from the disk layer.

    Attributes:
        samples_int16: Mono signed 16-bit PCM (read-only).
        peak: The loudest magnitude before clipping.
        sample_rate: The rate of the samples.
    """

    samples_int16: Int16Array
    peak: float
    sample_rate: int


class SharedSoundCache:
    """The process's compiled samples by identity key, shared by every engine context.

    The engine's own sounds (the CRT power-on's, ``SoundLibrary.engine_sound``) are pinned: never
    evicted (few and short, about 0.5 MB). A game's sounds are shared the same way, so a second
    engine context (an Arcade tile, or one restarted) compiles nothing the process compiled
    already; past ``limit_bytes`` the least recently used of them go (a library holding one keeps
    it until its own memory limit drops it). Each library still has its own ``Sound`` over the
    shared, read-only arrays.

    Reads (``compiled``) take no lock: an entry never changes once kept. ``lock_for`` is the
    per-key lock a library holds around "look, else compile, then keep", so a sound asked for at
    once by several callers is compiled once (plans/2026-11-14-sound-migration.md). ``clear``
    exists for the test harness, which starts every test with an empty cache.
    """

    def __init__(self) -> None:
        """Start empty."""
        self._compiled: OrderedDict[str, CompiledSamples] = OrderedDict()
        self._pinned: set[str] = set()
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self.limit_bytes = DEFAULT_MEMORY_LIMIT_BYTES

    def __len__(self) -> int:
        """The number of sounds kept.

        Returns:
            The count.
        """
        return len(self._compiled)

    def lock_for(self, identity_key: str) -> threading.Lock:
        """The lock held while a sound is looked up, compiled and kept.

        Args:
            identity_key: The sound's identity key.

        Returns:
            Its lock, the same one for every caller.
        """
        with self._locks_guard:
            return self._locks.setdefault(identity_key, threading.Lock())

    def compiled(self, identity_key: str) -> CompiledSamples | None:
        """The compiled samples of a sound, if this process compiled it already (now most recent).

        Args:
            identity_key: The sound's identity key.

        Returns:
            The samples, or None.
        """
        compiled = self._compiled.get(identity_key)
        if compiled is not None:
            self._compiled.move_to_end(identity_key)
        return compiled

    def keep(self, sound: Sound, *, pinned: bool = False) -> CompiledSamples:
        """Keep a freshly compiled sound's samples, made read-only, for every later request.

        Args:
            sound: The compiled sound.
            pinned: Never evict it (the engine's own sounds).

        Returns:
            The samples kept.

        """
        samples_int16 = required(sound.samples_int16, what="the sound's compiled samples")
        # Shared by every context's Sound: nothing may write them in place
        samples_int16.flags.writeable = False
        compiled = CompiledSamples(
            samples_int16=samples_int16,
            peak=sound.peak,
            sample_rate=sound.sample_rate,
        )
        self._compiled[sound.identity_key] = compiled
        if pinned:
            self._pinned.add(sound.identity_key)
        self._evict_past_the_limit(keep=sound.identity_key)
        return compiled

    def clear(self) -> None:
        """Forget every sound (the test harness's reset; the next request compiles)."""
        self._compiled.clear()
        self._pinned.clear()

    def _evict_past_the_limit(self, *, keep: str) -> None:
        """Drop the least recently used unpinned sounds until the game sounds fit the limit."""
        evictable = [key for key in self._compiled if key not in self._pinned]
        held = sum(_compiled_bytes(self._compiled[key]) for key in evictable)
        for key in evictable:
            if held <= self.limit_bytes:
                return
            if key == keep:
                continue
            held -= _compiled_bytes(self._compiled.pop(key))


def _compiled_bytes(compiled: CompiledSamples) -> int:
    """The bytes a kept sound's samples hold.

    Returns:
        The byte count.
    """
    return compiled.samples_int16.nbytes


# The process's one cache of compiled sounds, the engine's own pinned (SharedSoundCache)
ENGINE_SOUND_CACHE: Final[SharedSoundCache] = SharedSoundCache()


class CacheMode(enum.StrEnum):
    """How compiled audio is kept (feature spec 9.3)."""

    NONE = 'none'
    RAM = 'ram'
    DISK = 'disk'


@dataclass(frozen=True, slots=True)
class CacheStatistics:
    """What the cache has done so far.

    Attributes:
        hits: Requests answered by a sound that was already compiled.
        misses: Requests that needed a compile (a new sound, or one evicted from memory).
        compiles: Compiles and decodes run, including every play under cache ``none``.
        bytes_held: The int16 bytes of the compiled sounds held in memory (the game's: the
            engine's own sounds, shared by the process, are left out).
        disk_hits: Sounds read from the disk layer instead of compiled (cache ``disk``).
        disk_misses: Sounds the disk layer did not hold (or held damaged), so compiled.
        disk_writes: Compiled sounds written to the disk layer.
        shared_hits: Sounds this library did not hold that the process had compiled already
            (another engine context's, or before this library's memory limit dropped them).
    """

    hits: int
    misses: int
    compiles: int
    bytes_held: int
    disk_hits: int = 0
    disk_misses: int = 0
    disk_writes: int = 0
    shared_hits: int = 0


@dataclass(frozen=True, slots=True)
class SoundRequest:
    """One set of ``sound()`` arguments, as the library resolves them.

    Attributes:
        source: A short name, a path, an ``Instrument``, an ``Effect`` or a ``Mix``.
        scene_sound_directory: The scene's sound directory, or None.
        package_root: The game package's directory, or None.
        pitch: A pitch, or None.
        notes: A melody, or None.
        chord: Pitches played together, or None.
        length: Seconds, or None.
        transpose: Semitones.
        parameters: Parameters (a live sound refuses them: ``start`` takes its), or None.
    """

    source: SoundSource
    scene_sound_directory: Path | None
    package_root: Path | None = None
    pitch: PitchLike | None = None
    notes: str | Sequence[tuple[PitchLike, float]] | None = None
    chord: Sequence[PitchLike] | None = None
    length: float | None = None
    transpose: float = 0.0
    parameters: Mapping[str, float] | None = None


class SoundPlayer(Protocol):
    """Plays a sound with its playback arguments (the audio engine's ``Sound.play``)."""

    def __call__(  # ruff: ignore[too-many-arguments] - impl spec 8's playback arguments
        self,
        sound: Sound,
        *,
        volume: float | None,
        pan: float | None,
        bus: str | None,
        priority: int | None,
        loop: bool | None,
        at_frame: int | None,
        persist: bool,
        position: tuple[float, float] | None,
    ) -> SoundHandle:
        """Play ``sound``."""
        ...


class LivePlayback(BaseModel):
    """``Sound.start()``'s playback arguments, as given (None: the sound file's)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    persist: bool
    pan: float | None
    bus: str | None
    priority: int | None


class LiveStarter(Protocol):
    """Starts a live sound on a live pool (the audio engine's ``Sound.start``)."""

    def __call__(  # ruff: ignore[too-many-arguments] - Sound.start's arguments and the sound's
        self,
        sound: Sound,
        *,
        instrument: Instrument,
        frequency: float,
        parameters: Mapping[str, float] | None,
        volume: float | None,
        owner: object | None,
        playback: LivePlayback,
    ) -> LiveSoundHandle:
        """Start ``sound``: ``instrument`` at ``frequency``."""
        ...


class Sound:
    """A sound the library compiled (or, under cache ``none``, will compile at each play).

    Exactly one of ``spec`` (a version 1 sound or an instrument), ``effect`` (version 0),
    ``recorded_file`` and ``mix`` (instrument parts compiled into one sound, ``audio/mix.py``) says
    how it is compiled. ``length``, ``peak`` and ``sample_rate`` are what a
    game may read of it, the same under either cache (see the module docstring): a sound got from
    the library gives all three (under ``none`` the ones not derived come from one compile on
    their first read), and ``release()`` keeps them. A sound neither compiled nor got from a
    library reads ``length`` and ``peak`` as 0.0. A sound the memory limit dropped is compiled
    again, in place, by its next request.

    Attributes:
        name: The short name, the path stem, or a generated ``instrument-<digest>`` name.
        is_live: Whether this is a live sound: it has no baked audio and plays by ``start()``.
        live_instrument: A live sound's instrument, or None.
        live_frequency: The pitch in hertz a live sound starts at (440 when none was given;
            a ``pitch`` route moves it), or None.
        is_engine_sound: Whether this is one of the engine's own sounds (``engine_sound``).
        identity_key: The cache key.
        playback_defaults: The sound file's playback defaults.
        spec: The spec of a version 1 sound, or None.
        effect: The version 0 recipe, or None.
        recorded_file: The WAV/OGG path of a recorded sound, or None.
        mix: The resolved parts of a mix, or None.
        samples_float: Mono float64 samples, or None until compiled.
        samples_int16: The same as signed 16-bit PCM, or None until compiled.
    """

    def __init__(  # ruff: ignore[too-many-arguments] - one construction site
        self,
        *,
        name: str,
        identity_key: str,
        sample_rate: int,
        playback_defaults: PlaybackDefaults,
        spec: SoundSpec | None = None,
        effect: Effect | None = None,
        recorded_file: Path | None = None,
        mix: MixRecipe | None = None,
        live_instrument: Instrument | None = None,
        live_frequency: float | None = None,
    ) -> None:
        """Make an uncompiled sound.

        Args:
            name: The sound's name.
            identity_key: The cache key.
            sample_rate: The rate to compile at.
            playback_defaults: The default playback settings.
            spec: The spec of a version 1 sound.
            effect: The version 0 recipe.
            recorded_file: A recorded sound's file.
            mix: A mix's resolved parts.
            live_instrument: A live sound's instrument.
            live_frequency: The pitch in hertz a live sound starts at.
        """
        self.name = name
        self.identity_key = identity_key
        # The rate to compile at; a recorded file's decode replaces it with the samples' own
        self._sample_rate = sample_rate
        self.playback_defaults = playback_defaults
        self.spec = spec
        self.effect = effect
        self.recorded_file = recorded_file
        self.mix = mix
        self.is_live = spec.live if spec is not None else False
        self.live_instrument = live_instrument
        self.live_frequency = live_frequency
        # The engine's own sound (engine_sound): compiled once per process, never evicted or
        # compiled again for a play, whatever the cache mode
        self.is_engine_sound = False
        # None until known: a compile sets them, or (cache none) describe_lazily's derivation,
        # or a first read's compile through _compile_for_metadata
        self._length: float | None = None
        self._peak: float | None = None
        self._sample_rate_known = True
        self._compile_for_metadata: Callable[[Sound], Sound] | None = None
        self.samples_float: FloatArray | None = None
        self.samples_int16: Int16Array | None = None
        self._mixer_sound: pygame.mixer.Sound | None = None
        self._mixer_settings: tuple[int, int, int] | None = None
        self._mixer_bytes = 0
        # The audio engine that handed the sound out plays it (attach_player)
        self._player: SoundPlayer | None = None
        self._live_starter: LiveStarter | None = None
        self._warned_no_player = False

    def attach_player(self, player: SoundPlayer) -> None:
        """Let ``play()`` go to an audio engine (it attaches itself when it hands the sound out).

        Args:
            player: The engine's play function.
        """
        self._player = player

    def attach_live_starter(self, starter: LiveStarter) -> None:
        """Let ``start()`` go to an audio engine (it attaches itself when it hands the sound out).

        Args:
            starter: The engine's start function.
        """
        self._live_starter = starter

    def start(  # ruff: ignore[too-many-arguments] - impl spec 8's playback arguments, as play()'s
        self,
        *,
        parameters: Mapping[str, float] | None = None,
        volume: float | None = None,
        owner: object | None = None,
        persist: bool = False,
        pan: float | None = None,
        bus: str | None = None,
        priority: int | None = None,
    ) -> LiveSoundHandle:
        """Start a live sound on the context's live pool (``live_instrument``).

        Args:
            parameters: Starting values by name; the rest start at their defaults.
            volume: 0-1; None is the sound file's volume.
            owner: The scene or transition whose life it follows; None is the scene that
                starts it (the scene in setup, else the active scene).
            persist: Outlive its owner, as a baked play's ``persist``; it ends through its
                handle (the pause rules still hold).
            pan: -1 (left) to 1 (right), by the constant-power law every sound pans by (centre
                3 dB down on each side); None is the sound file's.
            bus: The bus whose gain it follows; None is the sound file's.
            priority: 0-100, for stealing on a full live pool; None is the sound file's.

        Its chunk length, its latency, is the instrument's (``Instrument(chunk_seconds=)``).

        Returns:
            Its handle. A sound no audio engine handed out starts nothing: its handle answers
            False, and a warning is logged once per sound.

        Raises:
            SoundRenderError: For a sound that is not live (``play()`` plays those).
        """
        from glitchygames.audio.live_instrument import LiveSoundHandle

        instrument, frequency = self.live_instrument, self.live_frequency
        if instrument is None or frequency is None:
            message = f'{self.name!r} is not a live sound: play() plays it'
            raise SoundRenderError(message)
        if self._live_starter is None:
            self._warn_no_engine()
            return LiveSoundHandle(None)
        return self._live_starter(
            self,
            instrument=instrument,
            frequency=frequency,
            parameters=parameters,
            volume=volume,
            owner=owner,
            playback=LivePlayback(persist=persist, pan=pan, bus=bus, priority=priority),
        )

    def _warn_no_engine(self) -> None:
        if not self._warned_no_player:
            self._warned_no_player = True
            log.warning('%s was not got from an audio engine: its plays are silent', self.name)

    def play(  # ruff: ignore[too-many-arguments] - impl spec 8's playback arguments
        self,
        *,
        volume: float | None = None,
        pan: float | None = None,
        bus: str | None = None,
        priority: int | None = None,
        loop: bool | None = None,
        at_frame: int | None = None,
        persist: bool = False,
        position: tuple[float, float] | None = None,
    ) -> SoundHandle:
        """Play the sound; arguments left as None take the sound file's defaults (impl spec 8).

        Args:
            volume: 0-1.
            pan: -1 (left) to 1 (right).
            bus: The bus name.
            priority: 0-100, for voice stealing.
            loop: Whether it loops until stopped or released.
            at_frame: A frame to start on (M2).
            persist: Whether the voice outlives its scene.
            position: A position for positional audio (M4).

        Returns:
            The handle. A sound no audio engine handed out (a bare library's) has no voices: its
            handle answers False, and a warning is logged once per sound.

        Raises:
            SoundRenderError: For a live sound (``start()`` starts those).
        """
        if self.is_live:
            message = f'{self.name!r} is a live sound: start() starts it'
            raise SoundRenderError(message)
        if self._player is None:
            self._warn_no_engine()
            return SoundHandle(slot=-1, generation=-1)
        return self._player(
            self,
            volume=volume,
            pan=pan,
            bus=bus,
            priority=priority,
            loop=loop,
            at_frame=at_frame,
            persist=persist,
            position=position,
        )

    @property
    def length(self) -> float:
        """Seconds, including the release tail (0.0 for a sound neither compiled nor described)."""
        if self._length is None:
            self._compile_for_unknown_metadata()
        return 0.0 if self._length is None else self._length

    @property
    def peak(self) -> float:
        """The loudest sample's magnitude before clipping (0.0 until known, as ``length``)."""
        if self._peak is None:
            self._compile_for_unknown_metadata()
        return 0.0 if self._peak is None else self._peak

    @property
    def sample_rate(self) -> int:
        """The rate of the samples.

        The rate the sound compiles at (the mixer's at request time), except a recorded file's:
        decoded without a mixer it keeps its file's rate, and loaded through a mixer it is
        converted to the mixer's, known once it is decoded.
        """
        if not self._sample_rate_known:
            self._compile_for_unknown_metadata()
        return self._sample_rate

    def describe_lazily(
        self,
        *,
        length: float | None,
        sample_rate_known: bool,
        compile_for_metadata: Callable[[Sound], Sound],
    ) -> None:
        """Hold what cache ``none`` knows of the sound without compiling it.

        Args:
            length: The derived length, or None when only a compile can tell it.
            sample_rate_known: False when only a compile can tell the rate (a recorded file).
            compile_for_metadata: Compiles a copy of the sound (the library's, counted and
                timed); the first read of a value not yet known calls it once.
        """
        self._length = length
        self._sample_rate_known = sample_rate_known
        self._compile_for_metadata = compile_for_metadata

    def adopt_metadata(self, compiled: Sound) -> None:
        """Keep a compiled copy's length, peak and rate where this sound does not know them yet.

        Args:
            compiled: A compiled copy of this sound (a play's, or a first read's).
        """
        if self._length is None:
            self._length = compiled.length
        if self._peak is None:
            self._peak = compiled.peak
        if not self._sample_rate_known:
            self._sample_rate = compiled.sample_rate
            self._sample_rate_known = True

    def _compile_for_unknown_metadata(self) -> None:
        """Compile a copy for what is not yet known, when the library gave a way to (``none``)."""
        if self._compile_for_metadata is not None:
            self.adopt_metadata(self._compile_for_metadata(self))

    @property
    def retained_bytes(self) -> int:
        """Every byte the sound holds: both sample arrays and the pygame sound's buffer."""
        held = self._mixer_bytes
        for samples in (self.samples_float, self.samples_int16):
            if samples is not None:
                held += samples.nbytes
        return held

    @property
    def is_compiled(self) -> bool:
        """Whether the sound holds its samples."""
        return self.samples_int16 is not None

    def fresh_copy(self, *, sample_rate: int | None = None) -> Sound:
        """Make an uncompiled sound that compiles the same way (cache ``none``, each play).

        Args:
            sample_rate: A rate to compile the copy at instead of this sound's (an offline
                render's); a spec is rebuilt at that rate. A recorded file still decodes at its
                own rate (or the mixer's). None keeps this sound's rate.

        Returns:
            The new sound.
        """
        # The rate it compiles at, read without a first-read compile (a recorded file's decode
        # finds its own rate whatever this is)
        rate = self._sample_rate if sample_rate is None else sample_rate
        spec = self.spec
        if spec is not None and spec.sample_rate != rate:
            spec = replace(spec, sample_rate=rate)
        return Sound(
            name=self.name,
            identity_key=self.identity_key,
            sample_rate=rate,
            playback_defaults=self.playback_defaults,
            spec=spec,
            effect=self.effect,
            recorded_file=self.recorded_file,
            mix=None if self.mix is None else self.mix.at_rate(rate),
        )

    def install(
        self,
        *,
        samples_float: FloatArray | None,
        samples_int16: Int16Array,
        peak: float,
        sample_rate: int,
        mixer_sound: pygame.mixer.Sound | None = None,
    ) -> None:
        """Hold the compiled samples.

        Args:
            samples_float: Mono float64 samples, or None when only int16 samples were kept (a
                disk hit); a caller that needs float samples then compiles a copy.
            samples_int16: The same as signed 16-bit PCM.
            peak: The loudest magnitude before clipping.
            sample_rate: The rate of the samples.
            mixer_sound: A pygame sound already made from them (a recorded file's), or None.
        """
        self.samples_float = samples_float
        self.samples_int16 = samples_int16
        self._peak = peak
        self._sample_rate = sample_rate
        self._sample_rate_known = True
        self._length = len(samples_int16) / sample_rate
        self._mixer_sound = mixer_sound
        self._mixer_settings = pygame.mixer.get_init() if mixer_sound is not None else None
        self._mixer_bytes = len(mixer_sound.get_raw()) if mixer_sound is not None else 0

    def release_float_samples(self) -> None:
        """Drop the float64 samples, keeping the int16 ones and the peak made from them.

        What a library-compiled sound holds, as a disk hit does: playing needs only the int16
        samples, and the float64 render was four times their size (the zombies game held 10.7 of
        its 19.8 MiB of sound in it on a first launch: scripts/measure_sound_memory.py; the
        owner, 2026-11-18). An offline render compiles a copy when a sound holds none
        (``offline._samples_at``).
        """
        self.samples_float = None

    def release(self) -> None:
        """Drop the samples and the pygame sound (the memory limit's eviction; cache ``none``).

        ``length``, ``peak`` and ``sample_rate`` stay: a game may read them whatever the cache.
        """
        self.samples_float = None
        self.samples_int16 = None
        self._mixer_sound = None
        self._mixer_settings = None
        self._mixer_bytes = 0

    def mixer_sound(self) -> pygame.mixer.Sound | None:
        """The pygame sound for the running mixer, built on first use.

        A sound compiled before the mixer started gets its pygame sound here once there is a
        mixer. If the mixer's rate differs from the sound's, the samples are resampled (linearly)
        so the sound keeps its pitch and length; a two-channel mixer gets the mono samples on both
        channels.

        Returns:
            The sound, or None without a mixer or before the sound is compiled.

        Raises:
            AudioUnavailableError: If the mixer is not signed 16-bit.
        """
        settings = pygame.mixer.get_init()
        if settings is None or self.samples_int16 is None:
            return None
        if self._mixer_sound is not None and self._mixer_settings == settings:
            return self._mixer_sound
        rate, sample_format, channel_count = settings
        if sample_format != SIGNED_16_BIT_FORMAT:
            message = f'mixer format {sample_format} is not signed 16-bit'
            raise AudioUnavailableError(message)
        samples = self.samples_int16
        if rate != self.sample_rate:
            samples = _resample(samples, from_rate=self.sample_rate, to_rate=rate)
        frames = (
            samples
            if channel_count == 1
            else np.repeat(samples[:, np.newaxis], channel_count, axis=1)
        )
        # pygame.sndarray.make_sound has incomplete type stubs for its ndarray parameter
        self._mixer_sound = pygame.sndarray.make_sound(np.ascontiguousarray(frames))
        self._mixer_settings = settings
        self._mixer_bytes = int(frames.nbytes)
        return self._mixer_sound


def _effect_entry(effect: Effect) -> SoundEntry:
    """Make an effect's entry: its name, the effect, and its own volume as the play's default.

    Returns:
        The entry.
    """
    return SoundEntry(
        name=effect.name, effect=effect, playback_defaults=PlaybackDefaults(volume=effect.volume)
    )


def _compiled_frame_count(sound: Sound) -> int:
    """The frames a sound's compile makes, known without compiling (a spec's or a recipe's).

    The same counts ``SoundLibrary._describe`` derives a cache ``none`` sound's length from, so
    a disk file of any other length is refused as not this sound's.

    Returns:
        The frame count.

    """
    if sound.spec is not None:
        return rendered_frame_count(sound.spec)
    if sound.mix is not None:
        return sound.mix.frame_count()
    effect = required(sound.effect, what="the sound's effect")
    return effect.frame_count(sample_rate=sound.sample_rate)


def _nothing_plays(_sound: Sound) -> bool:
    """The default ``is_playing``: no sound is playing.

    Returns:
        False.
    """
    return False


def _resample(samples: Int16Array, *, from_rate: int, to_rate: int) -> Int16Array:
    """Resample by linear interpolation (enough to keep a held sound's pitch on a new mixer).

    Returns:
        The samples at the new rate.
    """
    new_length = round(len(samples) * to_rate / from_rate)
    positions = np.arange(new_length) * (from_rate / to_rate)
    resampled = np.interp(positions, np.arange(len(samples)), samples.astype(np.float64))
    return np.round(resampled).astype(np.int16)


def _freeze(value: object) -> object:
    """Make an identity argument hashable, so it can key the request memo.

    Returns:
        The value with lists, tuples and mappings turned into tuples.
    """
    if isinstance(value, Mapping):
        mapping = {str(key): item for key, item in cast('Mapping[object, object]', value).items()}
        return tuple((key, _freeze(mapping[key])) for key in sorted(mapping))
    if isinstance(value, list | tuple):
        return tuple(_freeze(item) for item in cast('Sequence[object]', value))
    return value


def _names_identity(request: SoundRequest) -> bool:
    """Whether a request gives a pitch, notes, chord, length or transpose.

    Returns:
        True if it gives any.
    """
    given = (request.pitch, request.notes, request.chord, request.length)
    return any(argument is not None for argument in given) or bool(request.transpose)


def _digest(payload: Mapping[str, Any]) -> str:
    """The identity key of a payload that is not a ``SoundSpec`` (a recipe or a recorded file).

    Returns:
        32 hex digits.
    """
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()[:IDENTITY_KEY_HEX_DIGITS]


class SoundLibrary:
    """Resolves, compiles and caches sounds (the engine's ``audio.sound`` lives here).

    The memory limit counts every byte a compiled sound retains (``Sound.retained_bytes``).
    """

    def __init__(  # ruff: ignore[too-many-arguments] - mirrors the brief's signature
        self,
        *,
        cache: CacheMode,
        accountant: AudioAccountant,
        waves: WaveRegistry,
        tuning_source: Callable[[], Tuning],
        memory_limit_bytes: int = DEFAULT_MEMORY_LIMIT_BYTES,
        is_playing: Callable[[Sound], bool] = _nothing_plays,
        disk: DiskSoundCache | None = None,
        engine_disk: DiskSoundCache | None = None,
    ) -> None:
        """Make a library.

        Args:
            cache: The cache mode.
            accountant: Where compile and decode times go.
            waves: The registry the wave tables of loaded sound files are registered in; it must
                be the current context's (``build_spec`` looks waves up there).
            tuning_source: Gives the tuning at each request.
            memory_limit_bytes: The bytes compiled sounds may retain (both sample arrays and the
                pygame sound) before the least recently played idle sounds go.
            is_playing: Says whether a sound is playing, so eviction spares it; the mixer
                supplies it. The default says nothing is playing.
            disk: The disk layer, required with cache ``disk`` (memory first, then disk, then
                a compile written to disk; ``audio/disk_cache.py``). It is pruned to its limit
                here, once (impl spec 6.4).
            engine_disk: The engine folder's layer, for the engine's own sounds (``engine_sound``)
                under cache ``disk``, kept once for every game (disk_cache rule 1); pruned here
                too. Without it an engine sound is compiled in memory only, never written to the
                game's folder.

        Raises:
            ValueError: For cache ``disk`` without a disk layer.
        """
        if cache is CacheMode.DISK and disk is None:
            raise ValueError(DISK_LAYER_REQUIRED_MESSAGE)
        self._cache = cache
        self._disk = disk if cache is CacheMode.DISK else None
        self._engine_disk = engine_disk if cache is CacheMode.DISK else None
        for layer in (self._disk, self._engine_disk):
            if layer is not None:
                layer.prune()
        self._accountant = accountant
        self._waves = waves
        self._tuning_source = tuning_source
        self._memory_limit_bytes = memory_limit_bytes
        self._is_playing = is_playing
        self._effects: dict[str, Effect] = {}
        self._indexes: dict[tuple[Path, Path | None], ShortNameIndex] = {}
        # request -> identity key, so a repeated request is a dictionary hit (impl spec 6.2).
        # A sound file edited after its first request is not re-read: hot reload is M4.
        self._memo: dict[tuple[object, ...], str] = {}
        self._sounds: dict[str, Sound] = {}
        # The engine's own sounds this library handed out, by request (engine_sound)
        self._engine_sounds: dict[tuple[object, ...], Sound] = {}
        # Compiled sounds, least recently played first
        self._play_order: OrderedDict[str, Sound] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._compiles = 0
        self._disk_hits = 0
        self._disk_misses = 0
        self._disk_writes = 0
        self._shared_hits = 0
        # The process store's limit follows the libraries' (one --sound-cache-memory a process)
        ENGINE_SOUND_CACHE.limit_bytes = memory_limit_bytes

    def add_effects(self, effects: Iterable[Effect]) -> None:
        """Register effects by name; they are looked up before the sound directory.

        Each plays at its own volume by default, as an ``[effects.*]`` table's does.

        Args:
            effects: The effects.
        """
        for effect in effects:
            self._effects[effect.name] = effect

    def names(self) -> tuple[str, ...]:
        """The names of the added recipes and of every sound requested so far.

        Returns:
            The names, sorted.
        """
        known = set(self._effects)
        known.update(sound.name for sound in self._sounds.values())
        return tuple(sorted(known))

    def statistics(self) -> CacheStatistics:
        """What the cache has done so far.

        Returns:
            The counters.
        """
        return CacheStatistics(
            hits=self._hits,
            misses=self._misses,
            compiles=self._compiles,
            bytes_held=self._bytes_held(),
            disk_hits=self._disk_hits,
            disk_misses=self._disk_misses,
            disk_writes=self._disk_writes,
            shared_hits=self._shared_hits,
        )

    def sound(  # ruff: ignore[too-many-arguments] - impl spec 8
        self,
        source: SoundSource,
        *,
        scene_sound_directory: Path | None,
        package_root: Path | None = None,
        pitch: PitchLike | None = None,
        notes: str | Sequence[tuple[PitchLike, float]] | None = None,
        chord: Sequence[PitchLike] | None = None,
        length: float | None = None,
        transpose: float = 0.0,
        parameters: Mapping[str, float] | None = None,
    ) -> Sound:
        """Get a sound; the first request for an identity compiles it. Getting never plays.

        Arguments given here replace the sound file entry's own: a ``pitch``, ``notes`` or
        ``chord`` replaces all three of the entry's, ``length`` replaces its length, and
        ``transpose`` is added to its transpose. A recorded or version 0 sound, or a mix, takes
        none of them.

        Args:
            source: A short name, a path (``'sounds/pickups.toml#coin'``, ``'sounds/slap.wav'``;
                relative to ``package_root``), an ``Instrument``, or a ``Mix`` (instrument parts
                compiled into one sound, cached as one).
            scene_sound_directory: Where short names are looked up, or None.
            package_root: The game package's directory (paths and file references stay inside it).
            pitch: A pitch.
            notes: A melody.
            chord: Pitches played together.
            length: Seconds per note or chord before release.
            transpose: Semitones to shift notes or a chord.
            parameters: They identify the request; a baked sound ignores them. A live sound's
                are refused here: its starting values go to ``start(parameters=...)``.

        Returns:
            The sound. Under cache ``none`` it holds no samples and nothing was rendered or
            decoded: what is not derived comes from one compile on its first read (see the
            module docstring).
        """
        request = SoundRequest(
            source=source,
            scene_sound_directory=scene_sound_directory,
            package_root=package_root,
            pitch=pitch,
            notes=notes,
            chord=chord,
            length=length,
            transpose=transpose,
            parameters=parameters,
        )
        sound, known = self._lookup(request)
        self._ensure_compiled(sound, known=known)
        return sound

    def compile_for_play(self, sound: Sound) -> Sound:
        """The sound to play: the same one under ``ram``, a fresh compile under ``none``.

        Under ``ram`` a sound the memory limit dropped is compiled again, in place, and counted.
        Playing makes a ``ram`` sound the most recently played.

        Args:
            sound: A sound from ``sound()``.

        The engine's own sounds (``engine_sound``) are always compiled: they play as they are.

        Returns:
            The compiled sound.
        """
        if sound.is_engine_sound:
            return sound
        if self._cache is CacheMode.NONE:
            fresh = self._compiled_copy(sound)
            # A later read of what the sound did not know yet reuses this play's compile
            sound.adopt_metadata(fresh)
            return fresh
        if not sound.is_compiled:
            self._misses += 1
            self._compile_shared(sound)
            self._hold(sound)
        else:
            self._play_order.move_to_end(sound.identity_key)
        return sound

    def engine_sound(
        self, instrument: Instrument, *, pitch: PitchLike | None, length: float | None
    ) -> Sound:
        """Get one of the engine's own sounds (the CRT power-on's): compiled once per process.

        The first request in the process compiles it here, counted, timed and attributed like
        any compile (a miss); every later one, in this library or any other context's, reuses
        the process's compiled samples (a hit) and compiles nothing. The cache mode and the
        memory limit do not apply (see the module docstring).

        Args:
            instrument: The instrument.
            pitch: Its pitch, or None for a noise.
            length: Seconds before the release.

        Returns:
            The library's own ``Sound`` over the shared samples, compiled.
        """
        sample_rate = mixer_sample_rate()
        tuning = self._tuning_source()
        request_key = (instrument, _freeze(pitch), length, sample_rate, tuning)
        handed_out = self._engine_sounds.get(request_key)
        if handed_out is not None:
            self._hits += 1
            return handed_out
        request = SoundRequest(
            source=instrument, scene_sound_directory=None, pitch=pitch, length=length
        )
        sound = self._build(request, sample_rate=sample_rate, tuning=tuning)
        sound.is_engine_sound = True
        if self._compile_shared(sound, pinned=True):
            self._hits += 1
        else:
            self._misses += 1
        self._engine_sounds[request_key] = sound
        return sound

    def _ensure_compiled(self, sound: Sound, *, known: bool) -> None:
        """Count the request and, under ``ram``, compile the sound unless it is already.

        Under ``none`` a new sound is described without rendering (``_describe``). A live
        sound has nothing to compile and is not counted.
        """
        if sound.is_live:
            return
        if self._cache is CacheMode.NONE:
            if known:
                self._hits += 1
            else:
                self._misses += 1
                self._describe(sound)
            return
        if sound.is_compiled:
            self._hits += 1
            return
        self._misses += 1
        self._compile_shared(sound)
        self._hold(sound)

    def _describe(self, sound: Sound) -> None:
        """Give a new cache ``none`` sound what can be known of it without compiling.

        ``length`` is the compile's frame count over the rate it compiles at, the same division
        ``Sound.install`` makes, so it is ``ram``'s bit for bit: a spec's from
        ``rendered_frame_count`` (the renderer's own buffer size), a version 0 recipe's from
        ``Effect.frame_count`` (``mix``'s own). A recorded file's length and rate are known
        only by decoding it, and every peak only by compiling: those come from
        ``_compiled_copy`` on their first read.
        """
        compile_rate = sound.sample_rate  # known for every sound until it is described
        if sound.spec is not None:
            length = rendered_frame_count(sound.spec) / compile_rate
        elif sound.effect is not None:
            length = sound.effect.frame_count(sample_rate=compile_rate) / compile_rate
        elif sound.mix is not None:
            length = sound.mix.frame_count() / compile_rate
        else:
            length = None
        sound.describe_lazily(
            length=length,
            sample_rate_known=sound.recorded_file is None,
            compile_for_metadata=self._compiled_copy,
        )

    def _compiled_copy(self, sound: Sound) -> Sound:
        """Compile a copy of a cache ``none`` sound (timed and counted).

        Returns:
            The compiled copy.
        """
        copy = sound.fresh_copy()
        self._compile(copy)
        return copy

    def _hold(self, sound: Sound) -> None:
        """Keep a compiled sound in memory; over the limit, drop the least recently played."""
        required(sound.samples_int16, what="the sound's compiled samples")
        self._play_order[sound.identity_key] = sound
        self._play_order.move_to_end(sound.identity_key)
        if self._bytes_held() <= self._memory_limit_bytes:
            return
        for candidate in list(self._play_order.values()):
            # The sound just asked for stays, and so does anything that is playing
            if candidate is sound or self._is_playing(candidate):
                continue
            del self._play_order[candidate.identity_key]
            candidate.release()
            if self._bytes_held() <= self._memory_limit_bytes:
                break

    def _bytes_held(self) -> int:
        """Every byte the held sounds retain (a pygame sound built after compiling counts).

        Returns:
            The byte count.
        """
        return sum(held.retained_bytes for held in self._play_order.values())

    def _compile_shared(self, sound: Sound, *, pinned: bool = False) -> bool:
        """Install a sound's samples: the process store's, else the disk layer's, else compiled.

        Under the sound's lock in the process store (``SharedSoundCache.lock_for``), so a sound
        asked for at once is compiled once. Under cache ``disk`` (not for a recorded file, which
        is already a file), a miss takes the disk layer's cross-process write lock and reads
        again before it compiles, so a sound another process just wrote is read, not compiled
        again; without the lock in time it compiles without writing. What was installed is kept
        in the process store (``pinned`` for the engine's own sounds). A disk hit has int16
        samples and the exact peak only (a caller that needs float samples compiles a copy:
        ``offline._samples_at``). Disk reads are timed as ``cache_read`` work; only a compile
        counts as one.

        Returns:
            True when the process store had it (no read, no compile).
        """
        store = ENGINE_SOUND_CACHE
        with store.lock_for(sound.identity_key):
            shared = store.compiled(sound.identity_key)
            if shared is not None:
                self._shared_hits += 0 if pinned else 1
                sound.install(
                    samples_float=None,
                    samples_int16=shared.samples_int16,
                    peak=shared.peak,
                    sample_rate=shared.sample_rate,
                )
                return True
            disk = self._disk_for(sound)
            if disk is None:
                self._compile(sound)
            else:
                self._read_or_compile_and_write(sound, disk=disk)
            store.keep(sound, pinned=pinned)
            return False

    def _disk_for(self, sound: Sound) -> DiskSoundCache | None:
        """Choose the disk layer a sound is read from and written to.

        Returns:
            The engine folder's for an engine sound, the game's for any other, and none for a
            recorded file (already a file) or without that layer.
        """
        if sound.recorded_file is not None:
            return None
        return self._engine_disk if sound.is_engine_sound else self._disk

    def _read_or_compile_and_write(self, sound: Sound, *, disk: DiskSoundCache) -> None:
        """Install a sound from the disk layer, else compile it and write it there (locked)."""
        cached = self._read_from_disk(sound, disk=disk)
        if cached is None:
            with disk.write_lock(identity_key=sound.identity_key) as locked:
                # Another process may have written it while this one waited for the lock
                cached = self._read_from_disk(sound, disk=disk) if locked else None
                if cached is None:
                    self._disk_misses += 1
                    self._compile(sound)
                    if locked:
                        self._write_to_disk(sound, disk=disk)
                    return
        self._disk_hits += 1
        sound.install(
            samples_float=None,
            samples_int16=cached.samples_int16,
            peak=cached.peak,
            sample_rate=sound.sample_rate,
        )

    def _read_from_disk(self, sound: Sound, *, disk: DiskSoundCache) -> CachedSamples | None:
        """Read a sound's file, timed as cache_read work.

        Returns:
            Its samples and peak, or None.
        """
        with self._accountant.measure('cache_read', sound.name):
            return disk.read(
                identity_key=sound.identity_key,
                sample_rate=sound.sample_rate,
                frame_count=_compiled_frame_count(sound),
            )

    def _write_to_disk(self, sound: Sound, *, disk: DiskSoundCache) -> None:
        """Write a compiled sound's file (a write the system refuses is logged, not raised)."""
        samples_int16 = required(sound.samples_int16, what="the sound's compiled samples")
        if disk.write(
            identity_key=sound.identity_key,
            samples_int16=samples_int16,
            peak=sound.peak,
            sample_rate=sound.sample_rate,
        ):
            self._disk_writes += 1

    def _compile(self, sound: Sound) -> None:
        """Compile a sound into itself, timed and counted, keeping its int16 samples only.

        The float64 render is dropped (``Sound.release_float_samples``): a library sound then
        holds what a disk hit holds, whichever way it was made. ``compile_sound`` itself keeps
        both, for an offline render.
        """
        kind = 'decode' if sound.recorded_file is not None else 'compile'
        with self._accountant.measure(kind, sound.name):
            compile_sound(sound)
            sound.release_float_samples()
        self._compiles += 1

    def _lookup(self, request: SoundRequest) -> tuple[Sound, bool]:
        """Find the sound for a request, making (not compiling) it if it is new.

        Returns:
            The sound, and whether it was known already.
        """
        sample_rate = mixer_sample_rate()
        tuning = self._tuning_source()
        source = request.source
        if isinstance(source, Instrument):
            source_key: object = ('instrument', source)
        elif isinstance(source, Effect):
            source_key = ('effect', source)
        elif isinstance(source, Mix):
            source_key = ('mix', source)
        else:
            source_key = ('name', source, request.scene_sound_directory, request.package_root)
        memo_key = (
            source_key,
            _freeze(request.pitch),
            _freeze(request.notes),
            _freeze(request.chord),
            request.length,
            request.transpose,
            _freeze(request.parameters),
            sample_rate,
            tuning,
        )
        remembered = self._memo.get(memo_key)
        if remembered is not None:
            return self._sounds[remembered], True
        sound = self._build(request, sample_rate=sample_rate, tuning=tuning)
        if sound.is_live:
            # No audio to keep, and its spec's key holds none of its live controls (tremolo,
            # parameters, routes): two live instruments may share it
            return sound, False
        existing = self._sounds.get(sound.identity_key)
        if existing is not None:
            self._memo[memo_key] = existing.identity_key
            return existing, True
        self._sounds[sound.identity_key] = sound
        self._memo[memo_key] = sound.identity_key
        return sound, False

    def _build(self, request: SoundRequest, *, sample_rate: int, tuning: Tuning) -> Sound:
        """Resolve a request to an uncompiled sound.

        Returns:
            The sound.

        Raises:
            ValueError: When a recorded or version 0 sound is given a pitch, notes, chord, length
                or transpose.
        """
        if isinstance(request.source, Instrument):
            return self._instrument_sound(
                request.source,
                name=None,
                request=request,
                defaults=PlaybackDefaults(),
                sample_rate=sample_rate,
                tuning=tuning,
            )
        if isinstance(request.source, Mix):
            return self._mix_sound(
                request.source, request=request, sample_rate=sample_rate, tuning=tuning
            )
        entry = (
            _effect_entry(request.source)
            if isinstance(request.source, Effect)
            else self._resolve_entry(request)
        )
        if (entry.effect is not None or entry.file is not None) and _names_identity(request):
            kind = 'an effect' if entry.effect is not None else 'a recorded sound'
            message = (
                f'{entry.name!r} is {kind}: it takes no pitch, notes, chord, length or transpose'
            )
            raise ValueError(message)
        if entry.effect is not None:
            return Sound(
                name=entry.name,
                identity_key=_digest({
                    'effect': entry.effect.to_dict(),
                    'name': entry.name,
                    'sample_rate': sample_rate,
                    'render_version': AUDIO_RENDER_VERSION,
                    'numpy_version': np.__version__,
                    'platform': sysconfig.get_platform(),
                }),
                sample_rate=sample_rate,
                playback_defaults=entry.playback_defaults,
                effect=entry.effect,
            )
        if entry.file is not None:
            path = require_recorded_file(entry)
            status = path.stat()
            return Sound(
                name=entry.name,
                identity_key=_digest({
                    'recorded_file': str(path.resolve()),
                    'modification_time_ns': status.st_mtime_ns,
                    'size': status.st_size,
                    'sample_rate': sample_rate,
                }),
                sample_rate=sample_rate,
                playback_defaults=entry.playback_defaults,
                recorded_file=path,
            )
        instrument = required(entry.instrument, what="the sound entry's instrument")
        return self._instrument_sound(
            instrument,
            name=entry.name,
            request=request,
            defaults=entry.playback_defaults,
            sample_rate=sample_rate,
            tuning=tuning,
            entry=entry,
        )

    def _mix_sound(
        self, mix: Mix, *, request: SoundRequest, sample_rate: int, tuning: Tuning
    ) -> Sound:
        """Build the sound of a mix: each part's spec at this rate and tuning (``audio/mix.py``).

        Each part is named ``<mix name>-part-<index>``, so its seed is the same in every process.
        The key is a digest of the parts' own keys (which hold the render version, numpy and the
        platform), their volumes, the loop and the rate.

        Returns:
            The uncompiled sound.

        Raises:
            ValueError: When the request gives a pitch, notes, chord, length or transpose.
            SoundRenderError: For a live instrument among the parts.
        """
        if _names_identity(request):
            message = f'{mix.name!r} is a mix: its parts carry their notes'
            raise ValueError(message)
        parts: list[MixedPart] = []
        for index, part in enumerate(mix.parts):
            spec = build_spec(
                part.instrument,
                name=f'{mix.name}-part-{index}',
                pitch=None,
                notes=part.notes,
                chord=None,
                length=None,
                transpose=0.0,
                tuning=tuning,
                sample_rate=sample_rate,
                playback_defaults=PlaybackDefaults(),
            )
            if spec.live:
                message = (
                    f'{mix.name!r}: part {index} is a live instrument, which has no samples to mix'
                )
                raise SoundRenderError(message)
            parts.append(MixedPart(spec=spec, volume=part.volume))
        recipe = MixRecipe(
            parts=tuple(parts), loop_seconds=mix.loop_seconds, sample_rate=sample_rate
        )
        return Sound(
            name=mix.name,
            identity_key=_digest({
                'mix': mix.name,
                'parts': [[identity_key(part.spec), part.volume] for part in recipe.parts],
                'loop_seconds': mix.loop_seconds,
                'sample_rate': sample_rate,
            }),
            sample_rate=sample_rate,
            playback_defaults=PlaybackDefaults(),
            mix=recipe,
        )

    def _instrument_sound(  # ruff: ignore[too-many-arguments] - one construction site
        self,
        instrument: Instrument,
        *,
        name: str | None,
        request: SoundRequest,
        defaults: PlaybackDefaults,
        sample_rate: int,
        tuning: Tuning,
        entry: SoundEntry | None = None,
    ) -> Sound:
        """Build the sound of an instrument (given directly, or named by a sound file entry).

        Returns:
            The uncompiled sound.

        Raises:
            SoundRenderError: For a live instrument given notes, a chord or parameters.
        """
        pitch, notes, chord = request.pitch, request.notes, request.chord
        length, transpose = request.length, request.transpose
        if entry is not None:
            if pitch is None and notes is None and chord is None:
                pitch, notes, chord = entry.pitch, entry.notes, entry.chord
            if length is None:
                length = entry.length
            transpose += entry.transpose

        def spec_named(spec_name: str) -> SoundSpec:
            return build_spec(
                instrument,
                name=spec_name,
                pitch=pitch,
                notes=notes,
                chord=chord,
                length=length,
                transpose=transpose,
                tuning=tuning,
                sample_rate=sample_rate,
                playback_defaults=defaults,
            )

        if name is None:
            # The seed derives from the name, so the generated name must be the same in every
            # process: a digest of the spec built under a fixed name, never a hash() or an id()
            digest = identity_key(spec_named(GENERATED_NAME_PREFIX))
            name = f'{GENERATED_NAME_PREFIX}-{digest[:GENERATED_NAME_DIGITS]}'
        spec = spec_named(name)
        if spec.live:
            if request.parameters:
                message = (
                    f'{name!r} is a live sound: give its parameters to start(parameters=...), '
                    'not to sound()'
                )
                raise SoundRenderError(message)
            if notes is not None or chord is not None:
                message = (
                    f'{name!r} is a live sound: it plays one pitch (notes and chords are later '
                    'work)'
                )
                raise SoundRenderError(message)
            return Sound(
                name=name,
                identity_key=identity_key(spec),
                sample_rate=sample_rate,
                playback_defaults=defaults,
                spec=spec,
                live_instrument=instrument,
                live_frequency=(
                    UNPITCHED_REFERENCE_HZ
                    if pitch is None
                    else float(resolve_pitch(pitch, tuning=tuning, sample_rate=sample_rate))
                ),
            )
        return Sound(
            name=name,
            identity_key=identity_key(spec),
            sample_rate=sample_rate,
            playback_defaults=defaults,
            spec=spec,
        )

    def _resolve_entry(self, request: SoundRequest) -> SoundEntry:
        """Find the sound file entry a string names.

        Returns:
            The entry (a recorded file gets one made for it).

        Raises:
            KeyError: For a short name with no sound directory. (Other failures come from the
                helpers: ``SoundAssetError`` for a name in both ``add_effects`` and the
                directory or a bad path, ``KeyError`` for an unknown name.)
            TypeError: If the request's source is not a string (only a string source is
                resolved through a file entry).
        """
        source = request.source
        if not isinstance(source, str):
            message = f'only a string source names a sound file entry, got {type(source).__name__}'
            raise TypeError(message)
        directory = request.scene_sound_directory
        package_root = request.package_root
        if is_path_reference(source):
            return self._path_entry(source, package_root=package_root)
        if source in self._effects:
            self._refuse_name_in_both(source, directory=directory, package_root=package_root)
            return _effect_entry(self._effects[source])
        if directory is None:
            message = f'no sound named {source!r}: the scene has no sound directory'
            raise KeyError(message)
        index = self._index_for(directory, package_root=package_root)
        location = index.resolve(source)
        if location.is_recorded_file:
            return SoundEntry(
                name=location.path.stem, file=location.path, source_path=location.path
            )
        return self._entry_in(index.load(location), location.table_name)

    def _refuse_name_in_both(
        self, name: str, *, directory: Path | None, package_root: Path | None
    ) -> None:
        """Refuse a recipe name the sound directory also defines (Ruling R2).

        Raises:
            SoundAssetError: Naming add_effects and the directory's file.
        """
        if directory is None:
            return
        try:
            location = self._index_for(directory, package_root=package_root).resolve(name)
        except KeyError:
            return
        message = (
            f'the sound name {name!r} is defined in add_effects and in {location.path}; rename one'
        )
        raise SoundAssetError(message)

    def _index_for(self, directory: Path, *, package_root: Path | None) -> ShortNameIndex:
        key = (directory, package_root)
        if key not in self._indexes:
            self._indexes[key] = ShortNameIndex(directory, package_root=package_root)
        return self._indexes[key]

    def _path_entry(self, source: str, *, package_root: Path | None) -> SoundEntry:
        """The entry a path reference names.

        Returns:
            The entry.

        Raises:
            SoundAssetError: For a TOML path without a sound name, a ``#`` on a recorded file, or
                a file that is neither a sound file nor a WAV/OGG.
        """
        file_part, _, table_name = source.partition(INSTRUMENT_SEPARATOR)
        path = Path(file_part)
        if package_root is not None and not path.is_absolute():
            path = package_root / path
        suffix = path.suffix.lower()
        if suffix == SOUND_FILE_SUFFIX:
            if not table_name:
                message = f'{source!r}: name a sound in the file, as {file_part}#<sound>'
                raise SoundAssetError(message)
            return self._entry_in(load_sound_file(path, package_root=package_root), table_name)
        if suffix in RECORDED_SOUND_SUFFIXES and not table_name:
            return SoundEntry(name=path.stem, file=path, source_path=path)
        message = (
            f'{source!r}: a sound path is a {SOUND_FILE_SUFFIX} sound file followed by '
            f'#<sound>, or a {" or ".join(RECORDED_SOUND_SUFFIXES)} file'
        )
        raise SoundAssetError(message)

    def _entry_in(self, sound_file: SoundFile, table_name: str | None) -> SoundEntry:
        """Register a loaded file's waves and take one of its sounds.

        Returns:
            The entry.

        Raises:
            KeyError: When the file defines no such sound. (Registering its waves can raise
                ``SoundAssetError``.)
        """
        self._register_waves(sound_file)
        table_name = required(table_name, what="the requested sound file entry's name")
        if table_name not in sound_file.sounds:
            known = ', '.join(sound_file.sounds) or 'none'
            message = f'{sound_file.path} has no sound {table_name!r} (it defines: {known})'
            raise KeyError(message)
        return sound_file.sounds[table_name]

    def _register_waves(self, sound_file: SoundFile) -> None:
        """Register a file's ``[waves.*]`` before its instruments' specs are built.

        Registering an equal wave under a name again changes nothing.

        Raises:
            SoundAssetError: When a different wave is registered under the name already.
        """
        for wave_name, file_wave in sound_file.waves.items():
            if wave_name in self._waves:
                if self._waves[wave_name] == file_wave:
                    continue
                message = (
                    f'{sound_file.path}: waves.{wave_name}: a different wave is already '
                    f'registered under this name'
                )
                raise SoundAssetError(message)
            self._waves.register(wave_name, file_wave)


def compile_sound(sound: Sound) -> None:
    """Compile a sound into itself: the one compile path (the library's, and offline renders').

    A version 1 sound or instrument renders its spec, a version 0 recipe renders through today's
    renderer, a mix renders and adds its parts (``MixRecipe.render``), and a recorded file is
    decoded. Nothing is timed or counted here: that is the
    caller's (``SoundLibrary._compile``).

    Args:
        sound: The sound, compiled or not; its samples are replaced.

    """
    if sound.recorded_file is not None:
        _decode_recorded_file(sound)
    elif sound.spec is not None:
        rendered = render_sound(sound.spec)
        sound.install(
            samples_float=rendered.samples,
            samples_int16=to_pcm16(rendered.samples),
            peak=rendered.peak,
            sample_rate=sound.sample_rate,
        )
    elif sound.mix is not None:
        mixed = sound.mix.render()
        sound.install(
            samples_float=np.clip(mixed, -1.0, 1.0),
            samples_int16=to_pcm16(mixed),
            peak=float(np.max(np.abs(mixed))),
            sample_rate=sound.sample_rate,
        )
    else:
        effect = required(sound.effect, what="the sound's effect")
        # Version 0 recipes compile through today's renderer, unchanged (impl spec 10.4)
        samples = effect.render(sample_rate=sound.sample_rate)
        sound.install(
            samples_float=samples,
            samples_int16=to_pcm16(samples),
            peak=float(np.max(np.abs(samples))) if len(samples) else 0.0,
            sample_rate=sound.sample_rate,
        )


def _decode_recorded_file(sound: Sound) -> None:
    """Load a recorded sound: through the mixer when there is one, else decode a WAV.

    Raises:
        SoundAssetError: When the file cannot be loaded, or cannot be decoded without a mixer.
    """
    path = required(sound.recorded_file, what="the sound's recorded file")
    settings = pygame.mixer.get_init()
    if settings is not None:
        try:
            mixer_sound = pygame.mixer.Sound(str(path))
        except pygame.error as error:
            message = f'{path}: cannot be loaded: {error}'
            raise SoundAssetError(message) from error
        # pygame.sndarray.array has incomplete type stubs
        frames: Int16Array = pygame.sndarray.array(mixer_sound)
        samples = _as_mono(frames)
        sound.install(
            samples_float=samples / PCM16_SCALE,
            samples_int16=samples,
            peak=float(np.max(np.abs(samples))) / PCM16_SCALE if len(samples) else 0.0,
            sample_rate=int(settings[0]),
            mixer_sound=mixer_sound,
        )
        return
    if path.suffix.lower() != '.wav':
        message = (
            f'{path}: a mixer is needed to decode {path.suffix} files; '
            f'only .wav decodes without one'
        )
        raise SoundAssetError(message)
    try:
        with wave.open(str(path), 'rb') as wave_file:
            width = wave_file.getsampwidth()
            channels = wave_file.getnchannels()
            rate = wave_file.getframerate()
            raw = wave_file.readframes(wave_file.getnframes())
    except (wave.Error, EOFError) as error:
        message = f'{path}: cannot be decoded as a WAV file: {error}'
        raise SoundAssetError(message) from error
    _require_16_bit(path, width)
    # WAV data is little-endian by definition
    interleaved = np.frombuffer(raw, dtype='<i2').reshape(-1, channels)
    samples = _as_mono(interleaved)
    sound.install(
        samples_float=samples / PCM16_SCALE,
        samples_int16=samples,
        peak=float(np.max(np.abs(samples))) / PCM16_SCALE if len(samples) else 0.0,
        sample_rate=rate,
    )


def _require_16_bit(path: Path, width: int) -> None:
    """Refuse a WAV file that is not 16-bit (only those decode without a mixer).

    Raises:
        SoundAssetError: Naming the file and its width.
    """
    if width != WAVE_SAMPLE_WIDTH_BYTES:
        message = f'{path}: only 16-bit WAV files decode without a mixer, got {width * 8}-bit'
        raise SoundAssetError(message)


def _as_mono(frames: Int16Array) -> Int16Array:
    """Average a channel axis away.

    Returns:
        One int16 sample per frame.
    """
    if frames.ndim == 1:
        return frames
    if frames.shape[1] == 1:
        return np.ascontiguousarray(frames[:, 0])
    averaged: FloatArray = np.mean(frames, axis=1, dtype=np.float64)
    return np.round(averaged).astype(np.int16)
