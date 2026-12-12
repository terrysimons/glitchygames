"""Tests for the sound library: one-call sound(), sources, identity, recorded files, mixer."""

import dataclasses

import numpy as np
import pygame
import pytest

from glitchygames.audio.assets import SoundEntry, clear_sound_file_cache, load_sound_file
from glitchygames.audio.effects import Effect, Tone
from glitchygames.audio.exceptions import SoundAssetError, SoundRenderError
from glitchygames.audio.instrument import Instrument
from glitchygames.audio.library import (
    CacheMode,
    SharedSoundCache,
    Sound,
    SoundRequest,
    _compiled_frame_count,
    _decode_recorded_file,
    compile_sound,
)
from glitchygames.audio.pitch import Tuning
from glitchygames.audio.spec import PlaybackDefaults
from glitchygames.audio.synth import Envelope, Waveform, to_pcm16
from glitchygames.audio.waves import Harmonics, Wave, current_wave_registry
from glitchygames.checks import MissingValueError, required
from glitchygames.engine_context import EngineContext
from tests.audio.library_support import (
    FIXTURE_SOUNDS,
    FIXTURES,
    PULSE_CHORD_INSTRUMENT,
    PULSE_INSTRUMENT,
    float_render,
    make_library,
    start_mixer,
    stop_mixer,
    write_wave_file,
)

MUNCHER_LIKE_RECIPE = Effect(
    name='crunch_like',
    tones=(
        Tone(
            waveform=Waveform.NOISE,
            start_frequency=0.0,
            duration=0.045,
            envelope=Envelope(attack=0.001, decay=0.015, sustain_level=0.4, release=0.02),
            volume=0.8,
            high_pass_cutoff=1800.0,
        ),
        Tone(
            waveform=Waveform.SINE,
            start_frequency=700.0,
            end_frequency=350.0,
            duration=0.04,
            envelope=Envelope(attack=0.001, decay=0.01, sustain_level=0.5, release=0.02),
            volume=0.6,
        ),
    ),
    volume=0.18,
    peak=0.9,
)


@pytest.fixture(autouse=True)
def _isolated_context_and_file_cache():
    clear_sound_file_cache()
    with EngineContext(name='sound library test').active():
        yield
    clear_sound_file_cache()


@pytest.fixture(autouse=True)
def _mixer_stopped_afterwards():
    """Stop the mixer after each test so the harness restarts it with the run's format."""
    yield
    stop_mixer()


@pytest.fixture
def no_mixer():
    """Run the test with no mixer."""
    stop_mixer()
    yield
    stop_mixer()


def test_an_instrument_compiles_to_a_named_sound_with_samples_and_a_peak():
    """An instrument compiles to a sound with its int16 samples, a peak and a length."""
    library, _ = make_library()

    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')

    assert sound.name.startswith('instrument-')
    assert sound.is_compiled
    assert not sound.is_live
    samples = required(sound.samples_int16, what='the compiled samples')
    assert samples.dtype == np.int16
    assert sound.length == pytest.approx(len(samples) / 44100)
    assert 0.0 < sound.peak <= 1.0 + 1e-9
    assert sound.playback_defaults == PlaybackDefaults()


def test_a_compiled_sound_keeps_its_int16_samples_only_as_a_disk_hit_does():
    """The float64 render is dropped once the int16 samples and the peak are made from it.

    It was four times the int16 samples' size and only an offline render read it, which compiles
    a copy when a sound holds none (as for a disk hit): the zombies game held 10.7 of its 19.8 MiB
    of sound in it on a first launch (scripts/measure_sound_memory.py; the owner, 2026-11-18).
    """
    library, _ = make_library()

    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    reference = sound.fresh_copy()
    compile_sound(reference)

    assert sound.samples_float is None
    assert reference.samples_float is not None
    np.testing.assert_array_equal(sound.samples_int16, reference.samples_int16)
    assert sound.peak == reference.peak
    assert sound.retained_bytes == required(sound.samples_int16, what='the compiled samples').nbytes


def test_the_generated_name_of_an_instrument_is_stable():
    """Equal instruments get the same generated name, different ones get different names."""
    library, _ = make_library()
    other_library, _ = make_library()

    first = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    again = other_library.sound(
        Instrument(wave='square', envelope='pluck'), scene_sound_directory=None, pitch='C5'
    )
    different = library.sound(Instrument(wave='sine'), scene_sound_directory=None, pitch='C5')

    assert first.name == again.name
    assert first.name != different.name
    np.testing.assert_array_equal(first.samples_int16, again.samples_int16)


def test_notes_chords_length_and_transpose_are_part_of_the_identity():
    """Each identity argument gives a different compiled sound."""
    library, _ = make_library()
    requests = [
        lambda: library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, notes='C5:0.1 E5:0.1'),
        lambda: library.sound(
            PULSE_INSTRUMENT, scene_sound_directory=None, notes=[('C5', 0.1), ('E5', 0.1)]
        ),
        lambda: library.sound(
            PULSE_CHORD_INSTRUMENT, scene_sound_directory=None, chord=['C4', 'E4', 'G4']
        ),
        lambda: library.sound(
            PULSE_CHORD_INSTRUMENT,
            scene_sound_directory=None,
            chord=['C4', 'E4', 'G4'],
            transpose=2.0,
        ),
        lambda: library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5', length=0.1),
    ]

    sounds = [request() for request in requests]

    assert sounds[0] is sounds[1]  # a melody as text or as pairs is one identity
    assert len({id(sound) for sound in sounds}) == 4
    assert requests[2]() is sounds[2]


@pytest.mark.parametrize('mode', [CacheMode.RAM, CacheMode.NONE])
def test_a_live_instrument_is_a_live_sound_that_compiles_nothing(mode):
    """A live sound has no baked audio: it holds its instrument and the pitch it starts at."""
    library, _ = make_library(mode)
    instrument = Instrument(wave='sine', live=True)

    sound = library.sound(instrument, scene_sound_directory=None, pitch='A5')

    assert sound.is_live
    assert sound.live_instrument is instrument
    assert sound.live_frequency == pytest.approx(880.0)
    assert not sound.is_compiled
    assert (library.statistics().compiles, library.statistics().misses) == (0, 0)


def test_a_live_sound_without_a_pitch_starts_at_the_reference_pitch():
    """A noise, or a sound whose pitch route moves it, needs none: it starts at 440 Hz."""
    library, _ = make_library()

    sound = library.sound(Instrument(noise='white', live=True), scene_sound_directory=None)

    assert sound.live_frequency == 440.0


def test_two_live_instruments_differing_only_in_their_controls_are_two_sounds():
    """A live sound is never kept by its spec's key, which holds none of its live controls."""
    from glitchygames.audio.effects import Tremolo

    library, _ = make_library()
    slow = Instrument(wave='saw', live=True, tremolo=Tremolo(rate_hz=2.0, depth=0.3))
    fast = Instrument(wave='saw', live=True, tremolo=Tremolo(rate_hz=9.0, depth=0.3))

    sounds = [library.sound(instrument, scene_sound_directory=None) for instrument in (slow, fast)]

    assert [sound.live_instrument for sound in sounds] == [slow, fast]


@pytest.mark.parametrize(
    'request_arguments', [{'notes': 'C4:0.25 E4:0.25'}, {'chord': ['C4', 'E4']}]
)
def test_a_live_sound_plays_one_pitch(request_arguments):
    """Notes and chords on a live sound are later work (note_on/note_off)."""
    library, _ = make_library()

    with pytest.raises(SoundRenderError, match='one pitch'):
        library.sound(
            Instrument(wave='sine', live=True), scene_sound_directory=None, **request_arguments
        )


def test_a_live_sound_starts_and_a_baked_one_plays():
    """play() bakes and start() is live: each refuses the other kind."""
    library, _ = make_library()
    live = library.sound(Instrument(wave='sine', live=True), scene_sound_directory=None)
    baked = library.sound(Instrument(wave='sine'), scene_sound_directory=None, pitch='A4')

    with pytest.raises(SoundRenderError, match=r'start\(\)'):
        live.play()
    with pytest.raises(SoundRenderError, match=r'play\(\)'):
        baked.start()


@pytest.mark.expected_log(
    'WARNING', 'game.audio.library', 'was not got from an audio engine: its plays are silent'
)
def test_a_live_sound_no_audio_engine_handed_out_starts_silently(caplog):
    """As play(): its handle answers False, and a warning is logged once per sound."""
    library, _ = make_library()
    live = library.sound(Instrument(wave='sine', live=True), scene_sound_directory=None)

    handles = [live.start(), live.start()]

    assert not any(handle.set('anything', 1.0) or handle.is_playing for handle in handles)
    assert caplog.text.count('not got from an audio engine') == 1


def test_v0_recipes_compile_bit_identical_to_today():
    """A v0 recipe compiles through today's renderer, unchanged (impl 10.4)."""
    library, _ = make_library()
    library.add_effects([MUNCHER_LIKE_RECIPE])

    compiled = library.sound('crunch_like', scene_sound_directory=None)

    rendered = MUNCHER_LIKE_RECIPE.render(sample_rate=44100)
    np.testing.assert_array_equal(float_render(compiled), rendered)
    np.testing.assert_array_equal(compiled.samples_int16, to_pcm16(rendered))
    assert compiled.name == 'crunch_like'
    assert compiled.peak == pytest.approx(0.9)
    assert library.sound('crunch_like', scene_sound_directory=None) is compiled
    assert 'crunch_like' in library.names()


def test_v0_recipe_files_in_a_directory_compile_bit_identical():
    """A v0 recipe found through the directory index renders as the recipe does."""
    library, _ = make_library()

    compiled = library.sound('sugar_rush', scene_sound_directory=FIXTURE_SOUNDS)

    from glitchygames.audio.assets import load_sound_file

    recipe = load_sound_file(FIXTURE_SOUNDS / 'legacy_recipes.toml').sounds['sugar_rush'].effect
    rendered = required(recipe, what="the legacy recipe's effect").render(sample_rate=44100)
    np.testing.assert_array_equal(float_render(compiled), rendered)
    np.testing.assert_array_equal(compiled.samples_int16, to_pcm16(rendered))


def test_a_name_in_add_effects_and_in_the_directory_names_both():
    """A name in add_effects and in the directory raises, naming both."""
    library, _ = make_library()
    library.add_effects([dataclasses.replace(MUNCHER_LIKE_RECIPE, name='sugar_rush')])

    with pytest.raises(SoundAssetError, match=r'sugar_rush.*add_effects.*legacy_recipes\.toml'):
        library.sound('sugar_rush', scene_sound_directory=FIXTURE_SOUNDS)


def test_recipes_win_when_the_directory_has_no_such_name():
    """A recipe name the directory lacks resolves from add_effects even with a directory."""
    library, _ = make_library()
    library.add_effects([MUNCHER_LIKE_RECIPE])

    assert library.sound('crunch_like', scene_sound_directory=FIXTURE_SOUNDS).name == 'crunch_like'


def test_short_names_resolve_through_the_scene_sound_directory():
    """A short name compiles the sound file's entry and carries its playback defaults."""
    library, _ = make_library()

    coin = library.sound('coin', scene_sound_directory=FIXTURE_SOUNDS)

    assert coin.name == 'coin'
    assert coin.is_compiled
    assert coin.playback_defaults.volume == pytest.approx(0.6)
    assert library.sound('coin', scene_sound_directory=FIXTURE_SOUNDS) is coin
    assert 'coin' in library.names()


def test_call_arguments_replace_the_entrys_identity_fields():
    """A pitch in the call replaces the file entry's pitch, notes and chord."""
    library, _ = make_library()

    default = library.sound('thump', scene_sound_directory=FIXTURE_SOUNDS)
    higher = library.sound('thump', scene_sound_directory=FIXTURE_SOUNDS, pitch='C3')
    shorter = library.sound('thump', scene_sound_directory=FIXTURE_SOUNDS, length=0.2)
    stab = library.sound('chord_stab', scene_sound_directory=FIXTURE_SOUNDS)
    stab_melody = library.sound(
        'chord_stab', scene_sound_directory=FIXTURE_SOUNDS, notes='C4:0.1', transpose=1.0
    )

    assert len({id(sound) for sound in (default, higher, shorter, stab, stab_melody)}) == 5
    assert shorter.length < default.length


def test_path_references_name_a_file_and_a_sound_in_it():
    """A path with # names a sound in a file, relative to the package root."""
    library, _ = make_library()

    coin = library.sound(
        'sounds/pickups.toml#coin', scene_sound_directory=None, package_root=FIXTURES
    )

    assert coin.is_compiled
    assert coin.playback_defaults.volume == pytest.approx(0.6)


def test_path_reference_errors():
    """A TOML path needs a sound name and a # needs a sound file."""
    library, _ = make_library()

    with pytest.raises(SoundAssetError, match='name a sound'):
        library.sound('sounds/pickups.toml', scene_sound_directory=None, package_root=FIXTURES)
    with pytest.raises(SoundAssetError, match=r'\.toml'):
        library.sound('sounds/sfx_slap.wav#coin', scene_sound_directory=None, package_root=FIXTURES)
    with pytest.raises(KeyError, match='nothing'):
        library.sound(
            'sounds/pickups.toml#nothing', scene_sound_directory=None, package_root=FIXTURES
        )


def test_unknown_names_are_key_errors():
    """An unknown short name, or a short name with no sound directory, is a KeyError."""
    library, _ = make_library()

    with pytest.raises(KeyError, match='nothing_here'):
        library.sound('nothing_here', scene_sound_directory=FIXTURE_SOUNDS)
    with pytest.raises(KeyError, match='no sound directory'):
        library.sound('coin', scene_sound_directory=None)


def test_file_waves_are_registered_before_their_instruments_are_built():
    """Loading a file registers its [waves.*] in the registry."""
    library, _ = make_library()
    assert 'organ_pad' not in current_wave_registry()

    library.sound('chord_stab', scene_sound_directory=FIXTURE_SOUNDS)

    assert 'organ_pad' in current_wave_registry()
    assert 'ghost' in current_wave_registry()


def test_registering_the_same_wave_again_is_a_no_op():
    """A second library requesting from the same file registers equal waves without error."""
    library, _ = make_library()
    other_library, _ = make_library()
    library.sound('chord_stab', scene_sound_directory=FIXTURE_SOUNDS)
    registered = current_wave_registry()['organ_pad']

    other_library.sound('chord_stab', scene_sound_directory=FIXTURE_SOUNDS)

    assert current_wave_registry()['organ_pad'] is registered


def test_a_different_wave_under_a_registered_name_names_the_file():
    """A different wave under an existing name raises, naming the file."""
    current_wave_registry().register(
        'organ_pad', Wave.from_harmonics(Harmonics.drawbars('800000000'))
    )
    library, _ = make_library()

    with pytest.raises(SoundAssetError, match=r'extras\.toml.*organ_pad'):
        library.sound('chord_stab', scene_sound_directory=FIXTURE_SOUNDS)


def test_a_missing_recorded_file_raises_when_first_requested_in_every_mode(tmp_path):
    """A recorded sound whose file is missing raises on request, naming the field."""
    (tmp_path / 'sounds.toml').write_text(
        '[glitchygames]\nkind = "sounds"\nversion = 1\n\n[sounds.slap]\nfile = "missing.wav"\n'
    )
    for mode in (CacheMode.RAM, CacheMode.NONE):
        library, _ = make_library(mode)
        with pytest.raises(SoundAssetError, match=r'sounds\.slap\.file.*does not exist'):
            library.sound('slap', scene_sound_directory=tmp_path)


def test_a_recorded_or_v0_sound_takes_no_identity_arguments(tmp_path):
    """A pitch (or notes, chord, length, transpose) on a recorded or v0 sound is refused."""
    write_wave_file(tmp_path / 'thud.wav')
    library, _ = make_library()
    library.add_effects([MUNCHER_LIKE_RECIPE])

    with pytest.raises(ValueError, match='takes no pitch'):
        library.sound('thud', scene_sound_directory=tmp_path, pitch='C4')
    with pytest.raises(ValueError, match='takes no pitch'):
        library.sound('crunch_like', scene_sound_directory=None, transpose=2.0)


def test_a_recorded_file_compiles_through_the_mixer_when_there_is_one(tmp_path):
    """A recorded file loads as a pygame sound when a mixer exists."""
    path = write_wave_file(tmp_path / 'blip.wav', frames=4410)
    start_mixer(frequency=44100)
    library, accountant = make_library()

    sound = library.sound(str(path), scene_sound_directory=None)

    assert isinstance(sound.mixer_sound(), pygame.mixer.Sound)
    assert sound.name == 'blip'
    assert sound.length == pytest.approx(0.1, abs=0.01)
    assert sound.samples_int16 is not None
    assert sound.peak == pytest.approx(20000 / 32767, abs=0.01)
    assert accountant.compile_log[-1].name == 'blip'
    assert library.sound(str(path), scene_sound_directory=None) is sound


def test_a_stereo_recorded_file_through_the_mixer_is_mixed_to_mono_samples(tmp_path):
    """The mono samples of a stereo recorded file are the channels' average."""
    path = write_wave_file(tmp_path / 'wide.wav', frames=441, channels=2)
    start_mixer(frequency=44100, channels=2)
    library, _ = make_library()

    sound = library.sound(str(path), scene_sound_directory=None)

    samples = required(sound.samples_int16, what='the compiled samples')
    assert samples.ndim == 1
    assert len(samples) == 441


def test_a_recorded_wav_decodes_without_a_mixer(tmp_path, no_mixer):
    """Without a mixer a WAV decodes with the wave module at its own rate."""
    path = write_wave_file(tmp_path / 'blip.wav', frames=480, sample_rate=48000)
    library, _ = make_library()

    sound = library.sound(str(path), scene_sound_directory=None)

    assert sound.samples_int16 is not None
    assert sound.samples_float is None
    assert sound.length == pytest.approx(0.01)
    assert sound.samples_int16[0] == -20000
    assert float_render(sound)[0] == pytest.approx(-20000 / 32767)
    assert sound.mixer_sound() is None


def test_a_stereo_wav_decodes_to_mono_without_a_mixer(tmp_path, no_mixer):
    """A stereo WAV is averaged to mono when decoded without a mixer."""
    path = write_wave_file(tmp_path / 'wide.wav', frames=100, channels=2)
    library, _ = make_library()

    sound = library.sound(str(path), scene_sound_directory=None)

    assert len(required(sound.samples_int16, what='the compiled samples')) == 100


def test_a_corrupt_wav_with_a_mixer_is_a_sound_asset_error(tmp_path):
    """A recorded file the mixer cannot load names the file."""
    broken = tmp_path / 'broken.wav'
    broken.write_bytes(b'not a wave file at all')
    start_mixer()
    library, _ = make_library()

    with pytest.raises(SoundAssetError, match=r'broken\.wav.*cannot be loaded'):
        library.sound(str(broken), scene_sound_directory=None)


def _decode_through(library, cache, path):
    """Request a recorded file and, under cache none (whose request decodes nothing), play it.

    A decode's ``SoundAssetError`` reaches the caller.
    """
    sound = library.sound(str(path), scene_sound_directory=None)
    if cache is CacheMode.NONE:
        library.compile_for_play(sound)


@pytest.mark.parametrize('cache', [CacheMode.RAM, CacheMode.NONE])
def test_ogg_and_odd_wav_formats_need_a_mixer(tmp_path, no_mixer, cache):
    """OGG and non-16-bit WAV files cannot be decoded without a mixer, under either cache.

    Under none the request decodes nothing, so the refusal comes at the first play.
    """
    library, _ = make_library(cache)
    ogg = tmp_path / 'music.ogg'
    ogg.write_bytes(b'OggS')
    eight_bit = write_wave_file(tmp_path / 'eight.wav', frames=10, width=1)

    with pytest.raises(SoundAssetError, match='mixer'):
        _decode_through(library, cache, ogg)
    with pytest.raises(SoundAssetError, match='16-bit'):
        _decode_through(library, cache, eight_bit)


@pytest.mark.parametrize('cache', [CacheMode.RAM, CacheMode.NONE])
def test_a_corrupt_wav_without_a_mixer_is_a_sound_asset_error(tmp_path, no_mixer, cache):
    """A WAV the wave module cannot read names the file (under none, at its first play)."""
    broken = tmp_path / 'broken.wav'
    broken.write_bytes(b'not a wave file at all')
    library, _ = make_library(cache)

    with pytest.raises(SoundAssetError, match=r'broken\.wav'):
        _decode_through(library, cache, broken)


def test_a_recorded_file_recompiles_under_cache_none_every_play(tmp_path, no_mixer):
    """Recorded sounds follow the cache mode too."""
    path = write_wave_file(tmp_path / 'blip.wav')
    library, _ = make_library(CacheMode.NONE)
    sound = library.sound(str(path), scene_sound_directory=None)

    assert not sound.is_compiled
    assert library.statistics().compiles == 0  # nothing decodes until a play or a read
    played = library.compile_for_play(sound)

    assert played.is_compiled
    assert played is not sound
    assert library.statistics().compiles == 1


def test_a_recorded_short_name_resolves_by_its_stem(tmp_path, no_mixer):
    """A recorded file in the directory is a short name by its stem."""
    write_wave_file(tmp_path / 'thud.wav')
    library, _ = make_library()

    assert library.sound('thud', scene_sound_directory=tmp_path).name == 'thud'


def test_a_sound_compiled_without_a_mixer_plays_once_the_mixer_starts(no_mixer):
    """A sound compiled before the mixer started gets its pygame sound once there is a mixer."""
    library, _ = make_library()
    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    assert sound.mixer_sound() is None

    start_mixer(frequency=44100)
    mixer_sound = sound.mixer_sound()

    assert isinstance(mixer_sound, pygame.mixer.Sound)
    assert sound.mixer_sound() is mixer_sound  # built once
    assert mixer_sound.get_length() == pytest.approx(sound.length, abs=0.01)
    channel = pygame.mixer.Channel(0)
    channel.play(mixer_sound)
    assert channel.get_busy()


def test_a_stereo_mixer_gets_the_samples_on_both_channels():
    """With a two-channel mixer the pygame sound duplicates the mono samples."""
    start_mixer(frequency=44100, channels=2)
    library, _ = make_library()

    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    assert sound.samples_int16 is not None
    frames = pygame.sndarray.array(required(sound.mixer_sound(), what='the pygame sound'))

    assert frames.shape == (len(sound.samples_int16), 2)
    np.testing.assert_array_equal(frames[:, 0], sound.samples_int16)
    np.testing.assert_array_equal(frames[:, 1], sound.samples_int16)


def test_a_48000_hz_mixer_compiles_at_its_rate_with_another_identity():
    """A 48 kHz mixer compiles at 48 kHz, a separate identity from the 44.1 kHz sound."""
    start_mixer(frequency=44100)
    library, _ = make_library()
    at_44100 = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    start_mixer(frequency=48000)

    at_48000 = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')

    assert required(at_44100.spec, what='the spec').sample_rate == 44100
    assert required(at_48000.spec, what='the spec').sample_rate == 48000
    assert at_48000 is not at_44100
    assert at_48000.identity_key != at_44100.identity_key
    assert len(required(at_48000.samples_int16, what='the samples at 48 kHz')) == pytest.approx(
        len(required(at_44100.samples_int16, what='the samples at 44.1 kHz')) * 48000 / 44100, abs=2
    )
    assert library.statistics().compiles == 2


def test_a_sound_at_another_rate_than_the_mixer_is_resampled_to_keep_its_pitch():
    """A held sound compiled at 44.1 kHz still lasts its length on a 48 kHz mixer."""
    start_mixer(frequency=44100)
    library, _ = make_library()
    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    start_mixer(frequency=48000)

    mixer_sound = required(sound.mixer_sound(), what='the pygame sound')

    assert mixer_sound.get_length() == pytest.approx(sound.length, abs=0.01)


def test_a_mixer_that_is_not_signed_16_bit_is_refused(mocker):
    """A mixer whose format is not signed 16-bit cannot play the samples."""
    from glitchygames.audio.exceptions import AudioUnavailableError

    library, _ = make_library()
    sound = library.sound(PULSE_INSTRUMENT, scene_sound_directory=None, pitch='C5')
    mocker.patch('pygame.mixer.get_init', return_value=(44100, 32, 1))

    with pytest.raises(AudioUnavailableError, match='signed 16-bit'):
        sound.mixer_sound()


def test_the_fixture_sfx_slap_decodes_without_a_mixer(no_mixer):
    """The bundled recorded fixture is a real WAV that decodes by its short name."""
    library, _ = make_library()

    sound = library.sound('sfx_slap', scene_sound_directory=FIXTURE_SOUNDS)

    assert sound.is_compiled
    assert len(required(sound.samples_int16, what='the compiled samples')) == 400
    assert sound.sample_rate == 44100
    assert sound.peak > 0.0


def test_an_effect_object_is_a_source_and_compiles_to_its_render():
    """audio.sound(Effect(...)) gives a Sound of the effect's own samples (decision 2)."""
    library, _ = make_library()

    compiled = library.sound(MUNCHER_LIKE_RECIPE, scene_sound_directory=None)

    rendered = MUNCHER_LIKE_RECIPE.render(sample_rate=44100)
    np.testing.assert_array_equal(float_render(compiled), rendered)
    np.testing.assert_array_equal(compiled.samples_int16, to_pcm16(rendered))
    assert compiled.name == MUNCHER_LIKE_RECIPE.name
    assert library.sound(MUNCHER_LIKE_RECIPE, scene_sound_directory=None) is compiled
    assert library.statistics().compiles == 1


def test_an_effect_object_plays_at_its_own_volume():
    """The effect's volume is the play's default; a play may still give another."""
    library, _ = make_library()

    compiled = library.sound(MUNCHER_LIKE_RECIPE, scene_sound_directory=None)

    assert compiled.playback_defaults.volume == MUNCHER_LIKE_RECIPE.volume


def test_an_effect_added_by_name_plays_at_its_own_volume():
    """add_effects registers short names whose plays default to each effect's volume."""
    library, _ = make_library()
    library.add_effects([MUNCHER_LIKE_RECIPE])

    compiled = library.sound('crunch_like', scene_sound_directory=None)

    assert compiled.playback_defaults == PlaybackDefaults(volume=MUNCHER_LIKE_RECIPE.volume)


def test_an_effect_takes_no_pitch():
    """An effect is fixed sound: a pitch is a mistake, said so."""
    library, _ = make_library()

    with pytest.raises(ValueError, match=r'crunch_like.*an effect.*takes no pitch'):
        library.sound(MUNCHER_LIKE_RECIPE, scene_sound_directory=None, pitch='C5')


def test_an_effect_in_an_effects_table_sounds_as_in_a_recipe_file(tmp_path):
    """[effects.*] and [recipes.*] are two spellings of one effect: identical samples."""
    recipe_text = (FIXTURE_SOUNDS / 'legacy_recipes.toml').read_text()
    effects_text = '[glitchygames]\nkind = "sounds"\nversion = 1\n\n' + recipe_text.replace(
        '[recipes.', '[effects.'
    ).replace('[[recipes.', '[[effects.')
    (tmp_path / 'effects.toml').write_text(effects_text)
    library, _ = make_library()

    from_recipes = library.sound(
        str(FIXTURE_SOUNDS / 'legacy_recipes.toml') + '#sugar_rush', scene_sound_directory=None
    )
    from_effects = library.sound(
        str(tmp_path / 'effects.toml') + '#sugar_rush', scene_sound_directory=None
    )

    assert from_effects.samples_int16 is not None
    assert from_recipes.samples_int16 is not None
    assert from_effects.samples_int16.tobytes() == from_recipes.samples_int16.tobytes()


def test_a_live_sounds_parameters_go_to_start_not_sound():
    """sound(parameters=) would be ignored by a live sound: refused, naming start()."""
    library, _ = make_library()

    with pytest.raises(SoundRenderError, match=r'start\(parameters='):
        library.sound(
            Instrument(wave='sine', live=True), scene_sound_directory=None, parameters={'x': 1.0}
        )


def test_a_live_sound_from_a_sound_file_is_live_with_its_routes(tmp_path):
    """A file's live instrument reaches start() the same as one built in code."""
    sound_file = tmp_path / 'motor.toml'
    sound_file.write_text(
        '[glitchygames]\nkind = "sounds"\nversion = 1\n\n'
        '[instruments.motor]\nlive = true\n\n'
        '[instruments.motor.sources.main]\nwave = "saw"\n\n'
        '[instruments.motor.parameters.speed]\nrange = [0.0, 1.0]\ndefault = 0.0\n\n'
        '[[instruments.motor.routes]]\nfrom = "speed"\nto = "pitch"\noutput = [45.0, 110.0]\n\n'
        '[sounds.motor]\ninstrument = "motor"\n'
    )
    library, _ = make_library()

    sound = library.sound(f'{sound_file}#motor', scene_sound_directory=None)

    assert sound.is_live
    assert sound.live_instrument is not None
    assert [route.destination for route in sound.live_instrument.routes] == ['pitch']


def _bare_sound() -> Sound:
    """A sound with no spec, mix, effect, recorded file or samples: nothing to compile or keep."""
    return Sound(
        name='bare',
        identity_key='bare-key',
        sample_rate=44100,
        playback_defaults=PlaybackDefaults(),
    )


def test_keeping_an_uncompiled_sound_raises_a_named_error_instead_of_asserting():
    """The shared cache holds samples only; a sound with none is a bug, said by name."""
    with pytest.raises(MissingValueError, match=r'^the sound\'s compiled samples is missing$'):
        SharedSoundCache().keep(_bare_sound())


def test_counting_the_frames_of_a_sound_with_no_source_raises_a_named_error():
    """A sound is a spec, a mix or an effect: one with none cannot be counted."""
    with pytest.raises(MissingValueError, match=r'^the sound\'s effect is missing$'):
        _compiled_frame_count(_bare_sound())


def test_holding_an_uncompiled_sound_raises_a_named_error():
    """The memory accounting needs the samples: an uncompiled sound is refused by name."""
    library, _ = make_library()

    with pytest.raises(MissingValueError, match=r'^the sound\'s compiled samples is missing$'):
        library._hold(_bare_sound())


def test_writing_an_uncompiled_sound_to_disk_raises_a_named_error(mocker):
    """The disk layer stores samples: an uncompiled sound is refused by name, nothing written."""
    library, _ = make_library()
    disk = mocker.Mock()

    with pytest.raises(MissingValueError, match=r'^the sound\'s compiled samples is missing$'):
        library._write_to_disk(_bare_sound(), disk=disk)

    disk.write.assert_not_called()


def test_compiling_a_sound_with_no_source_raises_a_named_error():
    """compile_sound takes a recorded file, spec, mix or effect: a sound with none is a bug."""
    with pytest.raises(MissingValueError, match=r'^the sound\'s effect is missing$'):
        compile_sound(_bare_sound())


def test_decoding_a_sound_with_no_recorded_file_raises_a_named_error():
    """Only a recorded sound is decoded: any other is a bug, said by name."""
    with pytest.raises(MissingValueError, match=r'^the sound\'s recorded file is missing$'):
        _decode_recorded_file(_bare_sound())


def test_a_sound_entry_with_nothing_to_build_from_raises_a_named_error(mocker):
    """An entry names an effect, a file or an instrument; one that names none is a bug."""
    library, _ = make_library()
    mocker.patch.object(library, '_resolve_entry', return_value=SoundEntry(name='empty'))
    request = SoundRequest(source='empty', scene_sound_directory=None)

    with pytest.raises(MissingValueError, match=r'^the sound entry\'s instrument is missing$'):
        library._build(request, sample_rate=44100, tuning=Tuning())


def test_resolving_a_source_that_is_not_a_string_raises_a_named_error():
    """Only a name or a path is resolved through a sound file: an instrument never is."""
    library, _ = make_library()
    request = SoundRequest(source=PULSE_INSTRUMENT, scene_sound_directory=None)

    with pytest.raises(TypeError, match='only a string source names a sound file'):
        library._resolve_entry(request)


def test_taking_a_sound_from_a_file_without_a_name_raises_a_named_error():
    """A sound file entry is always asked for by name: asking without one is a bug."""
    library, _ = make_library()
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'pickups.toml')

    with pytest.raises(
        MissingValueError, match=r'^the requested sound file entry\'s name is missing$'
    ):
        library._entry_in(sound_file, None)
