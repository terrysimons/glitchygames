"""Tests for sound files: the v1 TOML schema, v0 recipes and the malformed-file corpus."""

import logging
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from glitchygames.audio.assets import (
    FIELDS_ARRIVING_LATER,
    EnvelopeTable,
    SoundEntry,
    SoundFile,
    SoundTable,
    SourceTable,
    WaveTable,
    _checked_pitch,
    _sound_entry,
    _source_from_table,
    _wave_from_table,
    clear_sound_file_cache,
    is_path_reference,
    load_sound_file,
    require_recorded_file,
)
from glitchygames.audio.effects import Effect
from glitchygames.audio.exceptions import GlitchyGamesAudioError, SoundAssetError
from glitchygames.audio.instrument import Instrument, Noise
from glitchygames.audio.pitch import Hz, Midi, Note
from glitchygames.audio.spec import ENVELOPE_PRESETS, EnvelopeSpec, PlaybackDefaults
from glitchygames.audio.waves import Harmonics, Wave, current_wave_registry
from glitchygames.checks import MissingValueError
from glitchygames.engine_context import EngineContext

FIXTURES = Path(__file__).parent / 'fixtures'
MALFORMED = FIXTURES / 'malformed'


@dataclass(frozen=True)
class MalformedCase:
    """One malformed file with the field path and reason its message must hold."""

    path: Path
    expected_path: str
    expected_reason: str

    @property
    def name(self) -> str:
        """The file's name, used as the test id."""
        return self.path.stem


def _malformed_cases() -> list[MalformedCase]:
    with (MALFORMED / 'expected.toml').open('rb') as expected_file:
        expected = tomllib.load(expected_file)
    return [
        MalformedCase(MALFORMED / file_name, table['path'], table['reason'])
        for file_name, table in expected.items()
    ]


MALFORMED_CASES = _malformed_cases()


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_sound_file_cache()
    yield
    clear_sound_file_cache()


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text)
    return path


VALID_HEADER = '[glitchygames]\nkind = "sounds"\nversion = 1\n\n'
VALID_INSTRUMENT = '[instruments.beep.sources.main]\nwave = "square"\n\n'


def test_the_corpus_has_at_least_twenty_cases_and_every_file_has_an_expectation():
    """The corpus has at least twenty cases and every file has an expectation."""
    on_disk = {path.name for path in MALFORMED.glob('*.toml')} - {'expected.toml'}
    assert len(MALFORMED_CASES) >= 20
    assert {case.path.name for case in MALFORMED_CASES} == on_disk


def test_the_pickup_example_loads():
    """The pickup example loads."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'pickups.toml')

    assert sound_file.version == 1
    assert 'coin' in sound_file.sounds
    coin = sound_file.sounds['coin']
    assert isinstance(coin.instrument, Instrument)
    assert coin.instrument is sound_file.instruments['pickup']
    assert coin.instrument_reference == 'pickup'
    assert coin.notes == 'B5:0.06 E6:0.18'
    assert coin.playback_defaults == PlaybackDefaults(bus='effects', volume=0.6)
    assert coin.instrument.envelope == EnvelopeSpec(
        attack=0.002, decay=0.04, sustain=0.0, release=0.02, curve='steps(16)'
    )
    assert coin.file is None
    assert coin.effect is None


def test_every_field_of_the_extras_file_reaches_its_object():
    """Every field of the extras file reaches its object."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'extras.toml')

    assert set(sound_file.waves) == {'organ_pad', 'soft_square', 'fade', 'ghost'}
    assert sound_file.waves['organ_pad'] == Wave.from_harmonics(Harmonics.drawbars('888000000'))
    assert sound_file.waves['soft_square'] == Wave.mix(square=0.7, sine=0.3)
    assert sound_file.waves['fade'] == Wave('sine').blend('saw', amount=0.4)
    assert isinstance(sound_file.waves['ghost'], Wave)

    thump = sound_file.instruments['thump']
    assert thump.envelope == ENVELOPE_PRESETS['percussive']
    assert (thump.drive, thump.seed, thump.normalize, thump.hard_edges) == (2.0, 7, True, True)
    assert thump.filter is not None
    assert (thump.filter.kind, thump.filter.cutoff_hz) == ('low_pass', 1800.0)
    body, rattle = (source for _, source in thump.sources)
    assert body.pitch_curve is not None
    assert (body.pitch_curve.to, body.pitch_curve.seconds) == ('A1', 0.3)
    assert body.pitch_curve.easing == 'ease_out_quad'
    assert body.level == 0.8
    assert rattle.content == Noise('lfsr', bits=7, rate='C5')
    assert (rattle.semitones, rattle.detune_cents, rattle.pitch) == (2.0, 3.5, 'C4')
    assert rattle.envelope == ENVELOPE_PRESETS['pluck']
    assert rattle.filter is not None
    assert (rattle.filter.kind, rattle.filter.cutoff) == ('high_pass', 900.0)


def test_sounds_carry_identity_fields_playback_defaults_and_references():
    """Sounds carry identity fields playback defaults and references."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'extras.toml')

    thump = sound_file.sounds['thump']
    assert (thump.pitch, thump.length, thump.transpose) == ('C2', 0.4, 0.0)
    assert thump.playback_defaults == PlaybackDefaults(priority=80, pan=-0.25, loop=False)
    stab = sound_file.sounds['chord_stab']
    assert stab.chord == ('C4', 'E4', 'G4')
    assert stab.transpose == 2.0
    assert stab.length is None
    cross = sound_file.sounds['cross']
    assert cross.instrument_reference == 'pickups.toml#pickup'
    assert (
        cross.instrument
        == load_sound_file(FIXTURES / 'sounds' / 'pickups.toml').instruments['pickup']
    )
    slap = sound_file.sounds['slap']
    assert slap.instrument is None
    assert slap.file == (FIXTURES / 'sounds' / 'sfx_slap.wav').resolve()
    assert slap.playback_defaults.bus == 'ui'


def test_notes_may_be_a_list_of_pitch_and_seconds_pairs(tmp_path):
    """Notes may be a list of pitch and seconds pairs."""
    path = _write(
        tmp_path,
        'pairs.toml',
        VALID_HEADER + VALID_INSTRUMENT + '[sounds.tune]\ninstrument = "beep"\n'
        'notes = [["C5", 0.1], [440.0, 0.2], ["_", 0.05]]\n',
    )

    assert load_sound_file(path).sounds['tune'].notes == (('C5', 0.1), (440.0, 0.2), ('_', 0.05))


def test_a_noise_source_and_a_pulse_with_duty_and_an_envelope_table(tmp_path):
    """A noise source and a pulse with duty and an envelope table."""
    path = _write(
        tmp_path,
        'duty.toml',
        VALID_HEADER + '[instruments.lead]\nenvelope = { attack = 0.0, decay = 0.1, sustain = 0.5, '
        'release = 0.1 }\n\n[instruments.lead.sources.main]\nwave = "pulse"\nduty = 0.3\n'
        'octave = 1\n\n[instruments.lead.sources.hiss]\nnoise = "white"\nlevel = 0.2\n'
        'detune_cents = -4\n',
    )

    lead = load_sound_file(path).instruments['lead']
    main, hiss = (source for _, source in lead.sources)
    assert lead.envelope == EnvelopeSpec(attack=0.0, decay=0.1, sustain=0.5, release=0.1)
    assert isinstance(main.content, Wave)
    assert main.content.duty == 0.3
    assert main.semitones == 12.0
    assert hiss.content == Noise('white')
    assert hiss.level == 0.2


def test_an_lfsr_source_takes_default_taps_and_a_pitch_rate_follows_the_note(tmp_path):
    """An lfsr source takes default taps and a pitch rate follows the note."""
    path = _write(
        tmp_path,
        'lfsr.toml',
        VALID_HEADER + '[instruments.hiss.sources.main]\nnoise = "lfsr"\n'
        'lfsr = { bits = 15, taps = [14, 13], rate = "pitch" }\n',
    )

    hiss = load_sound_file(path).instruments['hiss']
    assert hiss.sources[0][1].content == Noise('lfsr', bits=15, taps=(14, 13), rate=None)


def test_a_source_may_use_a_wave_defined_in_the_file(tmp_path):
    """A source may use a wave defined in the file."""
    path = _write(
        tmp_path,
        'custom.toml',
        VALID_HEADER + '[waves.ghost]\nharmonics = { octave = 0.5, fundamental = 1.0 }\n\n'
        '[instruments.lead.sources.main]\nwave = "ghost"\n',
    )

    sound_file = load_sound_file(path)
    assert sound_file.instruments['lead'].sources[0][1].content is sound_file.waves['ghost']


def test_waves_may_mix_and_blend_waves_defined_in_the_same_file_in_any_order(tmp_path):
    """Waves may mix and blend waves defined in the same file in any order."""
    path = _write(
        tmp_path,
        'chain.toml',
        VALID_HEADER + '[waves.second]\nblend = { from = "first", to = "sine", amount = 0.5 }\n\n'
        '[waves.first]\nmix = { saw = 1.0, square = 1.0 }\n',
    )

    sound_file = load_sound_file(path)
    assert sound_file.waves['second'] == sound_file.waves['first'].blend('sine', amount=0.5)


def test_waves_that_refer_to_each_other_in_a_circle_are_refused(tmp_path):
    """Waves that refer to each other in a circle are refused."""
    path = _write(
        tmp_path,
        'circle.toml',
        VALID_HEADER + '[waves.a]\nmix = { b = 1.0 }\n\n[waves.b]\nmix = { a = 1.0 }\n',
    )

    with pytest.raises(SoundAssetError, match='circular'):
        load_sound_file(path)


def test_a_wave_may_use_points_with_every_shape_and_named_positions(tmp_path):
    """A wave may use points with every shape and named positions."""
    path = _write(
        tmp_path,
        'shapes.toml',
        VALID_HEADER + '[waves.steppy]\nshape = "steps"\nnormalize = false\n'
        'points = [{ at = 0.0, level = 0.5 }, { at = "half", level = "bottom" }, '
        '{ at = 1.0, level = 0.5 }]\n',
    )

    assert isinstance(load_sound_file(path).waves['steppy'], Wave)


def test_a_v0_recipe_file_loads_each_recipe_as_a_short_name():
    """A v0 recipe file loads each recipe as a short name."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'legacy_recipes.toml')

    assert sound_file.version == 0
    assert set(sound_file.sounds) == {'crunch_one', 'sugar_rush', 'camera_flash'}
    entry = sound_file.sounds['sugar_rush']
    assert isinstance(entry.effect, Effect)
    assert entry.effect.name == 'sugar_rush'
    assert entry.instrument is None
    # An effect plays at its own volume (plans/2026-11-14-sound-migration.md, decision 2)
    assert entry.playback_defaults == PlaybackDefaults(volume=entry.effect.volume)
    assert not sound_file.waves
    assert not sound_file.instruments


def test_a_bad_v0_recipe_names_the_recipe_and_the_file(tmp_path):
    """A bad v0 recipe names the recipe and the file."""
    path = _write(
        tmp_path,
        'legacy.toml',
        '[recipes.bad]\nvolume = 0.5\n[[recipes.bad.tones]]\nwaveform = "sine"\n',
    )

    with pytest.raises(SoundAssetError, match=r'legacy\.toml.*recipes\.bad'):
        load_sound_file(path)


@pytest.mark.expected_log(
    'WARNING', 'game.audio.assets', "unknown field 'recipes.ok.reverb' is ignored"
)
@pytest.mark.expected_log(
    'WARNING', 'game.audio.assets', "unknown field 'recipes.ok.tones[0].wobble' is ignored"
)
@pytest.mark.expected_log(
    'WARNING', 'game.audio.assets', "unknown table 'sounds' in a version 0 file is ignored"
)
def test_a_v0_file_warns_about_unknown_tables_recipe_fields_and_tone_fields_and_still_loads(
    tmp_path, caplog
):
    """A v0 file warns about unknown fields and still loads."""
    path = _write(
        tmp_path,
        'legacy.toml',
        '[recipes.ok]\nvolume = 0.5\nreverb = 3\n\n[[recipes.ok.tones]]\nwaveform = "sine"\n'
        'start_frequency = 440.0\nduration = 0.1\nwobble = 1\n[recipes.ok.tones.envelope]\n'
        'attack = 0.0\ndecay = 0.0\nsustain_level = 1.0\nrelease = 0.0\n\n[sounds.extra]\n',
    )

    with caplog.at_level(logging.WARNING, logger='game.audio.assets'):
        sound_file = load_sound_file(path)

    assert 'ok' in sound_file.sounds
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 3
    assert all(str(path) in message for message in messages)
    assert any("unknown table 'sounds'" in message for message in messages)
    assert any('recipes.ok.reverb' in message for message in messages)
    assert any('recipes.ok.tones[0].wobble' in message for message in messages)


def test_a_clean_v0_file_logs_nothing(caplog):
    """A clean v0 file logs nothing."""
    with caplog.at_level(logging.WARNING, logger='game.audio.assets'):
        load_sound_file(FIXTURES / 'sounds' / 'legacy_recipes.toml')

    assert not caplog.records


def test_a_v0_recipe_that_is_not_a_table_still_names_the_recipe(tmp_path, caplog):
    """A v0 recipe that is not a table still names the recipe."""
    path = _write(tmp_path, 'legacy.toml', '[recipes]\nbad = 5\n')

    with (
        caplog.at_level(logging.WARNING, logger='game.audio.assets'),
        pytest.raises(SoundAssetError, match=r'recipes\.bad'),
    ):
        load_sound_file(path)


@pytest.mark.parametrize('recipes', ['5', '"coin"', '[1, 2]'])
def test_a_v0_file_whose_recipes_are_no_table_names_the_file_and_the_field(tmp_path, recipes):
    """``recipes = 5`` is a SoundAssetError naming the file and ``recipes``, not a crash."""
    path = _write(tmp_path, 'legacy.toml', f'recipes = {recipes}\n')

    with pytest.raises(SoundAssetError, match=r'legacy\.toml: recipes: must be a table of recipes'):
        load_sound_file(path)


@pytest.mark.parametrize('tones', ['[5]', '5'])
def test_a_v0_tone_that_is_not_a_table_is_reported_without_a_warning(tmp_path, tones):
    """A v0 tone that is not a table is reported without a warning."""
    path = _write(tmp_path, 'legacy.toml', f'[recipes.bad]\ntones = {tones}\n')

    with pytest.raises(SoundAssetError, match=r'recipes\.bad'):
        load_sound_file(path)


@pytest.mark.parametrize('case', MALFORMED_CASES, ids=lambda case: case.name)
def test_each_malformed_file_names_its_field_and_reason(case):
    """Each malformed file names its field and reason."""
    with pytest.raises(SoundAssetError) as raised:
        load_sound_file(case.path)

    assert case.expected_path in str(raised.value)
    assert case.expected_reason in str(raised.value)
    assert case.path.name in str(raised.value)


def test_a_typo_suggests_the_field():
    """A typo suggests the field."""
    with pytest.raises(SoundAssetError, match="did you mean 'envelope'"):
        load_sound_file(MALFORMED / 'envelope_typo.toml')


def test_a_later_milestone_field_says_when_it_arrives():
    """A later milestone field says when it arrives."""
    with pytest.raises(SoundAssetError, match='vibrato arrives in M4'):
        load_sound_file(MALFORMED / 'vibrato_in_m2.toml')


def test_every_later_milestone_field_names_its_milestone():
    """Every later milestone field names its milestone; M2's live fields have landed."""
    assert FIELDS_ARRIVING_LATER['bits'] == 'M2'
    assert not {'live', 'parameters', 'routes'} & set(FIELDS_ARRIVING_LATER)
    assert FIELDS_ARRIVING_LATER['wavetable'] == 'M4'
    assert FIELDS_ARRIVING_LATER['reverb'] == 'M5'


def test_every_problem_in_a_file_is_reported_at_once(tmp_path):
    """Every problem in a file is reported at once."""
    path = _write(
        tmp_path,
        'two.toml',
        VALID_HEADER + VALID_INSTRUMENT + '[sounds.a]\ninstrument = "beep"\nvolume = 2.0\n'
        '[sounds.b]\ninstrument = "beep"\nbus = "radio"\n',
    )

    with pytest.raises(SoundAssetError) as raised:
        load_sound_file(path)

    assert 'sounds.a.volume' in str(raised.value)
    assert 'sounds.b.bus' in str(raised.value)


def test_newer_versions_are_refused_and_v0_recipes_load():
    """Newer versions are refused and v0 recipes load."""
    with pytest.raises(SoundAssetError, match='version 99'):
        load_sound_file(MALFORMED / 'version_99.toml')
    assert load_sound_file(FIXTURES / 'sounds' / 'legacy_recipes.toml').version == 0


def test_a_version_below_one_in_a_header_is_refused(tmp_path):
    """A version below one in a header is refused."""
    path = _write(tmp_path, 'zero.toml', '[glitchygames]\nkind = "sounds"\nversion = 0\n')

    with pytest.raises(SoundAssetError, match='version 0'):
        load_sound_file(path)


def test_a_header_without_a_version_is_refused(tmp_path):
    """A header without a version is refused."""
    path = _write(tmp_path, 'noversion.toml', '[glitchygames]\nkind = "sounds"\n')

    with pytest.raises(SoundAssetError, match=r'glitchygames\.version'):
        load_sound_file(path)


def test_a_file_that_is_not_toml_is_refused(tmp_path):
    """A file that is not toml is refused."""
    path = _write(tmp_path, 'broken.toml', '[glitchygames\nkind = ')

    with pytest.raises(SoundAssetError, match=r'broken\.toml.*not valid TOML'):
        load_sound_file(path)


def test_a_missing_file_is_a_sound_asset_error(tmp_path):
    """A missing file is a sound asset error."""
    with pytest.raises(SoundAssetError, match=r'nothing\.toml.*cannot be read'):
        load_sound_file(tmp_path / 'nothing.toml')


def test_sound_asset_errors_are_audio_errors():
    """Sound asset errors are audio errors."""
    assert issubclass(SoundAssetError, GlitchyGamesAudioError)


@pytest.mark.parametrize(
    'reference',
    ['../../outside/slap.wav', '/usr/share/slap.wav', 'sub/../../up.wav'],
)
def test_paths_escaping_the_package_are_refused(tmp_path, reference):
    """Paths escaping the package are refused."""
    path = _write(tmp_path, 'escape.toml', VALID_HEADER + f'[sounds.coin]\nfile = "{reference}"\n')

    with pytest.raises(SoundAssetError, match='escapes'):
        load_sound_file(path)


def test_an_absolute_path_is_refused_on_every_platform(tmp_path):
    """An absolute path is refused as one, on every platform.

    ``/usr/share/slap.wav`` is absolute only on POSIX: on Windows it has no drive, so it is
    refused for leaving the package instead. A path from the temporary directory, written with
    forward slashes (``C:/...`` on Windows), is absolute everywhere.
    """
    reference = (tmp_path / 'elsewhere.wav').resolve().as_posix()
    path = _write(
        tmp_path, 'absolute.toml', VALID_HEADER + f'[sounds.coin]\nfile = "{reference}"\n'
    )

    with pytest.raises(SoundAssetError, match='escapes'):
        load_sound_file(path)


def test_a_recorded_file_must_be_wav_or_ogg(tmp_path):
    """A recorded file must be wav or ogg."""
    (tmp_path / 'clip.mp3').write_bytes(b'')
    wrong = _write(tmp_path, 'wrong.toml', VALID_HEADER + '[sounds.coin]\nfile = "clip.mp3"\n')

    with pytest.raises(SoundAssetError, match=r'\.wav or \.ogg'):
        load_sound_file(wrong)


def test_a_missing_recorded_file_fails_when_requested_not_when_the_file_loads(tmp_path):
    """A missing recorded file fails when requested, not when the file loads."""
    (tmp_path / 'there.wav').write_bytes(b'')
    path = _write(
        tmp_path,
        'mixed.toml',
        VALID_HEADER + VALID_INSTRUMENT + '[sounds.gone]\nfile = "gone.wav"\n\n'
        '[sounds.there]\nfile = "there.wav"\n\n[sounds.beep]\ninstrument = "beep"\n',
    )

    sound_file = load_sound_file(path)

    assert require_recorded_file(sound_file.sounds['there']) == (tmp_path / 'there.wav').resolve()
    assert sound_file.sounds['beep'].instrument is not None
    with pytest.raises(SoundAssetError) as raised:
        require_recorded_file(sound_file.sounds['gone'])
    assert 'sounds.gone.file' in str(raised.value)
    assert 'gone.wav does not exist' in str(raised.value)
    assert 'mixed.toml' in str(raised.value)


def test_require_recorded_file_refuses_an_instrument_sound():
    """Require recorded file refuses an instrument sound."""
    coin = load_sound_file(FIXTURES / 'sounds' / 'pickups.toml').sounds['coin']

    with pytest.raises(SoundAssetError, match=r'sounds\.coin\.file.*not a recorded file'):
        require_recorded_file(coin)


def _package(tmp_path):
    """Make a package with sounds/ and samples/ directories; return (package, sounds)."""
    package = tmp_path / 'game'
    (package / 'sounds').mkdir(parents=True)
    (package / 'samples').mkdir()
    (package / 'samples' / 'coin.wav').write_bytes(b'')
    return package, package / 'sounds'


def test_a_sibling_directory_is_allowed_with_a_package_root_and_refused_without(tmp_path):
    """A sibling directory is allowed with a package root and refused without."""
    package, sounds = _package(tmp_path)
    path = _write(
        sounds, 'pickups.toml', VALID_HEADER + '[sounds.coin]\nfile = "../samples/coin.wav"\n'
    )

    loaded = load_sound_file(path, package_root=package)

    assert loaded.sounds['coin'].file == (package / 'samples' / 'coin.wav').resolve()
    with pytest.raises(SoundAssetError, match='escapes the game package'):
        load_sound_file(path)


def test_the_cache_is_per_package_root(tmp_path):
    """The cache is per package root."""
    package, sounds = _package(tmp_path)
    path = _write(
        sounds, 'pickups.toml', VALID_HEADER + '[sounds.coin]\nfile = "../samples/coin.wav"\n'
    )

    with_root = load_sound_file(path, package_root=package)

    assert load_sound_file(path, package_root=package) is with_root
    with pytest.raises(SoundAssetError):
        load_sound_file(path)


def test_a_path_that_leaves_the_package_root_is_refused(tmp_path):
    """A path that leaves the package root is refused."""
    package, sounds = _package(tmp_path)
    (tmp_path / 'outside.wav').write_bytes(b'')
    path = _write(sounds, 'bad.toml', VALID_HEADER + '[sounds.coin]\nfile = "../../outside.wav"\n')

    escapes = re.escape(f'escapes the game package {package.resolve()}')
    with pytest.raises(SoundAssetError, match=escapes):
        load_sound_file(path, package_root=package)


def test_a_symlink_pointing_outside_the_boundary_is_refused(tmp_path):
    """A symlink pointing outside the boundary is refused."""
    package, sounds = _package(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret.wav').write_bytes(b'')
    (sounds / 'link').symlink_to(outside, target_is_directory=True)
    path = _write(sounds, 'bad.toml', VALID_HEADER + '[sounds.coin]\nfile = "link/secret.wav"\n')

    with pytest.raises(SoundAssetError, match='escapes the game package'):
        load_sound_file(path, package_root=package)


def test_an_instrument_in_another_file_resolves_relative_to_this_file(tmp_path):
    """An instrument in another file resolves relative to this file."""
    (tmp_path / 'library').mkdir()
    _write(tmp_path / 'library', 'shared.toml', VALID_HEADER + VALID_INSTRUMENT)
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "library/shared.toml#beep"\npitch = "C4"\n',
    )

    assert load_sound_file(path).sounds['hello'].instrument is not None


def test_a_missing_instrument_in_another_file_names_the_file(tmp_path):
    """A missing instrument in another file names the file."""
    _write(tmp_path, 'shared.toml', VALID_HEADER + VALID_INSTRUMENT)
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "shared.toml#bep"\npitch = "C4"\n',
    )

    with pytest.raises(SoundAssetError, match=r"shared\.toml has no instrument 'bep'"):
        load_sound_file(path)


def test_an_invalid_file_named_by_an_instrument_reference_is_reported(tmp_path):
    """An invalid file named by an instrument reference is reported."""
    _write(tmp_path, 'shared.toml', '[glitchygames]\nkind = "sprite"\nversion = 1\n')
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "shared.toml#beep"\npitch = "C4"\n',
    )

    with pytest.raises(SoundAssetError, match=r'sounds\.hello\.instrument.*shared\.toml'):
        load_sound_file(path)


def test_files_that_use_each_others_instruments_both_load(tmp_path):
    """Files that use each other's instruments both load."""
    for this, other in (('a', 'b'), ('b', 'a')):
        _write(
            tmp_path,
            f'{this}.toml',
            VALID_HEADER + f'[instruments.{this}_voice.sources.main]\nwave = "sine"\n\n'
            f'[sounds.{this}_hello]\ninstrument = "{other}.toml#{other}_voice"\npitch = "C4"\n',
        )

    loaded_a = load_sound_file(tmp_path / 'a.toml')
    loaded_b = load_sound_file(tmp_path / 'b.toml')

    assert loaded_a.sounds['a_hello'].instrument == loaded_b.instruments['b_voice']
    assert loaded_b.sounds['b_hello'].instrument == loaded_a.instruments['a_voice']


def test_a_broken_sound_in_another_file_does_not_break_a_reference_to_its_instrument(tmp_path):
    """A broken sound in another file does not break a reference to its instrument."""
    _write(
        tmp_path,
        'b.toml',
        VALID_HEADER + VALID_INSTRUMENT + '[sounds.broken]\ninstrument = "nowhere"\nvolume = 9\n',
    )
    path = _write(
        tmp_path,
        'a.toml',
        VALID_HEADER + '[sounds.fine]\ninstrument = "b.toml#beep"\npitch = "C4"\n',
    )

    assert load_sound_file(path).sounds['fine'].instrument is not None
    with pytest.raises(SoundAssetError, match=r'sounds\.broken'):
        load_sound_file(tmp_path / 'b.toml')


def test_a_v0_file_cannot_supply_an_instrument(tmp_path):
    """A v0 file cannot supply an instrument."""
    _write(tmp_path, 'old.toml', '[recipes.ok]\nvolume = 0.5\n')
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "old.toml#ok"\npitch = "C4"\n',
    )

    with pytest.raises(SoundAssetError, match='version 0'):
        load_sound_file(path)


def test_loading_twice_returns_the_cached_file(tmp_path):
    """Loading twice returns the cached file."""
    path = _write(tmp_path, 'one.toml', VALID_HEADER + VALID_INSTRUMENT)

    assert load_sound_file(path) is load_sound_file(path)
    assert load_sound_file(path) is load_sound_file(tmp_path / '.' / 'one.toml')


def test_a_changed_modification_time_reloads_the_file(tmp_path):
    """A changed modification time reloads the file."""
    path = _write(tmp_path, 'one.toml', VALID_HEADER + VALID_INSTRUMENT)
    first = load_sound_file(path)

    path.write_text(VALID_HEADER + VALID_INSTRUMENT + '[sounds.hi]\ninstrument = "beep"\n')
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    second = load_sound_file(path)

    assert second is not first
    assert 'hi' in second.sounds


def test_a_changed_instrument_file_reloads_the_file_that_uses_it(tmp_path):
    """A changed instrument file reloads the file that uses it."""
    shared = _write(tmp_path, 'shared.toml', VALID_HEADER + VALID_INSTRUMENT)
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "shared.toml#beep"\npitch = "C4"\n',
    )
    first = load_sound_file(path)

    shared.write_text(
        VALID_HEADER + '[instruments.beep]\ndrive = 3.0\n[instruments.beep.sources.main]\n'
        'wave = "sine"\n'
    )
    stat = shared.stat()
    os.utime(shared, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    second = load_sound_file(path)

    assert second is not first
    entry = second.sounds['hello']
    assert entry.instrument is not None
    assert entry.instrument.drive == 3.0


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('coin', False),
        ('sfx_slap', False),
        ('sounds/pickups.toml#coin', True),
        ('sounds/pickups.toml', True),
        ('pickups.toml#coin', True),
        ('sfx_slap.wav', True),
        ('music.ogg', True),
        ('sounds/sfx_slap', True),
        ('a.b', False),
    ],
)
def test_is_path_reference(source, expected):
    """Is path reference."""
    assert is_path_reference(source) is expected


def test_sound_entries_and_files_are_frozen():
    """Sound entries and files are frozen."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'pickups.toml')

    assert isinstance(sound_file, SoundFile)
    assert isinstance(sound_file.sounds['coin'], SoundEntry)
    with pytest.raises(AttributeError):
        sound_file.version = 2  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError):
        sound_file.sounds['other'] = sound_file.sounds['coin']  # pyright: ignore[reportIndexIssue]  # ty: ignore[invalid-assignment]


def _sound_text(body):
    return VALID_HEADER + VALID_INSTRUMENT + '[sounds.coin]\ninstrument = "beep"\n' + body


# (file text, TOML path, reason) for problems that need only a few lines of TOML
INLINE_CASES = {
    'filter_is_not_a_table': (
        VALID_HEADER + '[instruments.beep]\nfilter = 5\n' + VALID_INSTRUMENT,
        'instruments.beep.filter',
        'valid dictionary',
    ),
    'pitch_is_a_list': (_sound_text('pitch = ["C4"]\n'), 'sounds.coin.pitch', 'note name'),
    'note_is_not_a_pair': (
        _sound_text('notes = ["C5:0.1"]\n'),
        'sounds.coin.notes',
        'each note is [pitch, seconds]',
    ),
    'note_seconds_are_text': (
        _sound_text('notes = [["C5", "long"]]\n'),
        'sounds.coin.notes',
        'must be a number',
    ),
    'notes_is_a_number': (_sound_text('notes = 5\n'), 'sounds.coin.notes', 'array of [pitch'),
    'two_hundred_fifty_seven_notes': (
        _sound_text('notes = "' + 'C5:0.01 ' * 257 + '"\n'),
        'sounds.coin.notes',
        'at most 256',
    ),
    'unknown_point_position': (
        VALID_HEADER + '[waves.odd]\npoints = [{ at = "middle", level = 0.0 }]\n',
        'waves.odd.points[0].at',
        "unknown position 'middle'",
    ),
    'point_that_is_not_a_table': (
        VALID_HEADER
        + '[waves.odd]\npoints = [{ at = 0.0, level = 0.0 }, { at = 1.0, level = 0.0 }, 5]\n',
        'waves.odd.points[2]',
        'valid dictionary',
    ),
    'unknown_shape': (
        VALID_HEADER + '[waves.odd]\nshape = "wavy"\npoints = [{ at = 0.0, level = 0.0 }]\n',
        'waves.odd.shape',
        "unknown shape 'wavy'",
    ),
    'shape_on_a_mix': (
        VALID_HEADER + '[waves.odd]\nshape = "smooth"\nmix = { sine = 1.0 }\n',
        'waves.odd',
        'applies only to a wave drawn with points',
    ),
    'unknown_filter_type': (
        VALID_HEADER
        + '[instruments.beep]\nfilter = { type = "notch", cutoff = 10.0 }\n'
        + VALID_INSTRUMENT,
        'instruments.beep.filter.type',
        "unknown filter type 'notch'",
    ),
    'unknown_easing': (
        VALID_HEADER + '[instruments.beep.sources.main]\nwave = "sine"\n'
        'pitch_curve = { to = "C5", seconds = 0.1, easing = "bouncy" }\n',
        'instruments.beep.sources.main.pitch_curve.easing',
        "Unknown easing function 'bouncy'",
    ),
    'unknown_noise_kind': (
        VALID_HEADER + '[instruments.beep.sources.main]\nnoise = "brown"\n',
        'instruments.beep.sources.main.noise',
        "unknown noise 'brown'",
    ),
    'unknown_profile': (
        VALID_HEADER + '[instruments.beep]\nprofile = "analog"\n' + VALID_INSTRUMENT,
        'instruments.beep.profile',
        "unknown profile 'analog'",
    ),
    'recorded_file_with_a_pitch': (
        VALID_HEADER + '[sounds.coin]\nfile = "clip.wav"\npitch = "C4"\n',
        'sounds.coin',
        'a recorded file takes no pitch',
    ),
    'sound_named_like_a_path': (
        VALID_HEADER + VALID_INSTRUMENT + '[sounds."a/b"]\ninstrument = "beep"\n',
        'sounds.a/b',
        'would be read as a path',
    ),
    'drawbars_with_levels': (
        VALID_HEADER + '[waves.odd]\nharmonics = { drawbars = "888000000", octave = 0.5 }\n',
        'waves.odd.harmonics',
        'drawbars cannot be combined',
    ),
    'harmonics_all_silent': (
        VALID_HEADER + '[waves.odd]\nharmonics = { fundamental = 0.0 }\n',
        'waves.odd',
        'every level is zero',
    ),
    'instrument_in_a_file_above': (
        VALID_HEADER + VALID_INSTRUMENT + '[sounds.coin]\ninstrument = "../other.toml#beep"\n',
        'sounds.coin.instrument',
        'escapes the game package',
    ),
    'name_that_is_a_builtin_wave': (
        VALID_HEADER + '[waves.sine]\nmix = { square = 1.0 }\n',
        'waves.sine',
        'built-in wave name',
    ),
}


@pytest.mark.parametrize('name', INLINE_CASES)
def test_inline_problems_name_their_field_and_reason(tmp_path, name):
    """Inline problems name their field and reason."""
    text, expected_path, expected_reason = INLINE_CASES[name]
    (tmp_path / 'clip.wav').write_bytes(b'')
    path = _write(tmp_path, f'{name}.toml', text)

    with pytest.raises(SoundAssetError) as raised:
        load_sound_file(path)

    assert expected_path in str(raised.value)
    assert expected_reason in str(raised.value)


def test_a_wave_may_mix_a_wave_registered_in_the_engine_context(tmp_path):
    """A wave may mix a wave registered in the engine context."""
    with EngineContext(name='assets test').active():
        current_wave_registry().register('game_wave', Wave('triangle'))
        path = _write(
            tmp_path,
            'registered.toml',
            VALID_HEADER + '[waves.both]\nmix = { game_wave = 1.0, sine = 1.0 }\n\n'
            '[instruments.lead.sources.main]\nwave = "game_wave"\n',
        )

        sound_file = load_sound_file(path)

    assert isinstance(sound_file.waves['both'], Wave)
    assert sound_file.instruments['lead'].sources[0][1].content == 'game_wave'


def test_a_directory_is_not_a_readable_sound_file(tmp_path):
    """A directory is not a readable sound file."""
    with pytest.raises(SoundAssetError, match='cannot be read'):
        load_sound_file(tmp_path)


def test_a_dependency_that_disappears_makes_the_cached_file_stale(tmp_path):
    """A dependency that disappears makes the cached file stale."""
    shared = _write(tmp_path, 'shared.toml', VALID_HEADER + VALID_INSTRUMENT)
    path = _write(
        tmp_path,
        'user.toml',
        VALID_HEADER + '[sounds.hello]\ninstrument = "shared.toml#beep"\npitch = "C4"\n',
    )
    load_sound_file(path)

    shared.unlink()

    with pytest.raises(SoundAssetError, match=r'shared\.toml'):
        load_sound_file(path)


@pytest.mark.parametrize('curve', ['linear\n', 'steps(4)\n'])
def test_an_envelope_curve_with_a_trailing_newline_is_refused(curve):
    """``$`` alone matches before a final newline; the curve must be the whole string."""
    with pytest.raises(ValueError, match='unknown envelope curve'):
        EnvelopeSpec(attack=0.0, decay=0.0, sustain=1.0, release=0.0, curve=curve)
    with pytest.raises(ValueError, match='unknown envelope curve'):
        EnvelopeTable(attack=0.0, decay=0.0, sustain=1.0, release=0.0, curve=curve)


EFFECT_TABLE = (
    '[effects.jump]\nvolume = 0.35\nnormalize = false\n\n'
    '[[effects.jump.tones]]\nwaveform = "sine"\nstart_frequency = 220.0\nend_frequency = 660.0\n'
    'duration = 0.12\nenvelope = { attack = 0.005, decay = 0.0, sustain_level = 1.0, '
    'release = 0.08 }\n'
)


def test_an_effects_table_in_a_sound_file_is_a_short_name(tmp_path):
    """[effects.<name>] is one of a sound file's tables; its entry carries the effect."""
    sound_file = load_sound_file(_write(tmp_path, 'effects.toml', VALID_HEADER + EFFECT_TABLE))

    entry = sound_file.sounds['jump']
    assert entry.effect is not None
    assert entry.effect.name == 'jump'
    assert entry.effect.normalize is False
    assert entry.effect.tones[0].end_frequency == 660.0


def test_an_effect_plays_at_its_own_volume_by_default(tmp_path):
    """An effect's volume is its default playback volume (overridable in .play())."""
    sound_file = load_sound_file(_write(tmp_path, 'effects.toml', VALID_HEADER + EFFECT_TABLE))

    assert sound_file.sounds['jump'].playback_defaults.volume == 0.35


def test_a_recipe_file_plays_each_effect_at_its_own_volume_too():
    """The older [recipes.*] files keep loading, as effects, at their own volumes."""
    sound_file = load_sound_file(FIXTURES / 'sounds' / 'legacy_recipes.toml')

    for entry in sound_file.sounds.values():
        assert entry.effect is not None
        assert entry.playback_defaults.volume == entry.effect.volume


def test_an_unknown_field_in_an_effect_is_refused_with_a_suggestion(tmp_path):
    """The current format refuses what it does not read, as its other tables do."""
    text = VALID_HEADER + EFFECT_TABLE.replace('volume = 0.35', 'volumme = 0.35')

    with pytest.raises(SoundAssetError, match=r"effects\.jump.*volumme.*did you mean 'volume'"):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


def test_an_unknown_field_in_an_effects_tone_is_refused_with_a_suggestion(tmp_path):
    """A tone's fields are checked the same way."""
    text = VALID_HEADER + EFFECT_TABLE.replace('end_frequency', 'end_frequncy')

    with pytest.raises(
        SoundAssetError,
        match=r"effects\.jump\.tones\[0\].*end_frequncy.*did you mean 'end_frequency'",
    ):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


def test_a_name_that_is_both_a_sound_and_an_effect_is_refused(tmp_path):
    """Short names are unique within a file."""
    text = VALID_HEADER + VALID_INSTRUMENT + '[sounds.jump]\ninstrument = "beep"\n\n' + EFFECT_TABLE

    with pytest.raises(SoundAssetError, match=r'jump.*both.*\[sounds\.jump\].*\[effects\.jump\]'):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


def test_an_invalid_effect_is_refused_naming_it(tmp_path):
    """A bad value (a negative duration) names the effect."""
    text = VALID_HEADER + EFFECT_TABLE.replace('duration = 0.12', 'duration = -1.0')

    with pytest.raises(SoundAssetError, match=r'effects\.jump.*duration must be > 0'):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


def test_an_effect_that_is_not_a_table_is_refused(tmp_path):
    """An effects entry that is a number, not a table, is no effect."""
    text = VALID_HEADER + '[effects]\njump = 3\n'

    with pytest.raises(SoundAssetError, match=r'effects\.jump.*must be a table, got int'):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


def test_a_tone_that_is_not_a_table_is_refused(tmp_path):
    """An effect's tones are tables; a number among them names the effect."""
    text = VALID_HEADER + '[effects.jump]\nvolume = 0.35\ntones = [3]\n'

    with pytest.raises(SoundAssetError, match=r'effects\.jump'):
        load_sound_file(_write(tmp_path, 'effects.toml', text))


LIVE_MOTOR = """
[instruments.motor]
live = true
chunk_seconds = 0.05
tremolo = { rate_hz = 8.0, depth = 0.4 }

[instruments.motor.sources.main]
wave = "saw"

[instruments.motor.filter]
type = "low_pass"
cutoff = 900.0

[instruments.motor.parameters.speed]
range = [0.0, 1.0]
default = 0.25
smoothing_ms = 60
glide = "linear"
unit = "fraction"

[[instruments.motor.routes]]
from = "speed"
to = "pitch"
curve = "exponential"
output = [45.0, 110.0]

[[instruments.motor.routes]]
from = "speed"
to = "filter.cutoff"
output = [300.0, 900.0]

[sounds.motor]
instrument = "motor"
"""


def test_a_live_instrument_loads_with_its_tremolo_parameters_and_routes(tmp_path):
    """The spec's schema (implementation spec 6.1, feature spec 5.4): routes say from and to."""
    from glitchygames.audio.effects import Tremolo
    from glitchygames.audio.live_controls import Parameter, Route

    motor = load_sound_file(_write(tmp_path, 'motor.toml', VALID_HEADER + LIVE_MOTOR)).instruments[
        'motor'
    ]

    assert motor.live
    assert motor.chunk_seconds == 0.05
    assert motor.tremolo == Tremolo(rate_hz=8.0, depth=0.4)
    assert dict(motor.parameters) == {
        'speed': Parameter(
            range=(0.0, 1.0), default=0.25, smoothing_ms=60.0, glide='linear', unit='fraction'
        )
    }
    assert motor.routes == (
        Route(source='speed', destination='pitch', curve='exponential', output=(45.0, 110.0)),
        Route(source='speed', destination='filter.cutoff', output=(300.0, 900.0)),
    )


@pytest.mark.parametrize(
    ('change', 'path', 'reason'),
    [
        (
            ('default = 0.25', 'default = 2.0'),
            'instruments.motor.parameters.speed',
            'outside the range',
        ),
        (
            ('range = [0.0, 1.0]', 'range = [1.0, 0.0]'),
            'instruments.motor.parameters.speed',
            'low to high',
        ),
        (
            ('smoothing_ms = 60', 'smoothing_ms = -1'),
            'instruments.motor.parameters.speed.smoothing_ms',
            'greater than or equal',
        ),
        (
            ('to = "pitch"', 'to = "volume"'),
            'instruments.motor.routes[0].to',
            'unknown destination',
        ),
        (
            ('curve = "exponential"', 'curve = "wobbly"'),
            'instruments.motor.routes[0].curve',
            'unknown curve',
        ),
        (
            ('output = [45.0, 110.0]', 'output = ["A1", "E3"]'),
            'instruments.motor.routes[0].output',
            'numbers',
        ),
        (
            ('from = "speed"\nto = "pitch"', 'from = "rpm"\nto = "pitch"'),
            'instruments.motor',
            'no parameter named',
        ),
        (('to = "filter.cutoff"', 'to = "pitch"'), 'instruments.motor', 'one route to pitch'),
        (
            ('output = [45.0, 110.0]', 'output = [0.0, 110.0]'),
            'instruments.motor.routes[0]',
            'positive output ends',
        ),
        (('chunk_seconds = 0.05', 'chunk_seconds = 0.01'), 'instruments.motor', 'chunk_seconds'),
        (
            ('glide = "linear"', 'glide = "wobbly"'),
            'instruments.motor.parameters.speed.glide',
            'linear',
        ),
        (('depth = 0.4', 'depth = 1.5'), 'instruments.motor.tremolo.depth', 'less than or equal'),
        (('rate_hz = 8.0', 'rate_hz = 0.0'), 'instruments.motor.tremolo.rate_hz', 'greater than'),
        (('live = true', 'live = false'), 'instruments.motor', 'only on a live instrument'),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_a_live_instrument_that_cannot_work_is_refused_where_it_goes_wrong(
    tmp_path, change, path, reason
):
    """Each problem names its place in the file and why."""
    old, new = change
    assert LIVE_MOTOR.count(old) == 1
    text = VALID_HEADER + LIVE_MOTOR.replace(old, new)

    with pytest.raises(SoundAssetError) as raised:
        load_sound_file(_write(tmp_path, 'motor.toml', text))

    assert path in str(raised.value)
    assert reason in str(raised.value)


@pytest.mark.parametrize('pitch', [Note('A4'), Midi(69)])
def test_a_pitch_object_the_engine_accepts_but_a_file_cannot_hold_is_a_value_error(pitch):
    """A pitch in a file is text or a number: a Note or Midi resolve_pitch takes is refused."""
    with pytest.raises(ValueError, match='a pitch is a note name or a float in hertz'):
        _checked_pitch(pitch)


def test_a_float_pitch_in_hertz_is_kept_as_written():
    """Hz is a float: it is a number a file can hold."""
    assert _checked_pitch(Hz(440.0)) == 440.0


def test_a_wave_table_of_no_kind_raises_a_named_error_instead_of_asserting():
    """WaveTable validation requires one kind; a table built around it is a bug, said by name."""
    with pytest.raises(MissingValueError, match=r'^the wave table\'s points is missing$'):
        _wave_from_table(WaveTable.model_construct())


def test_a_source_table_with_neither_wave_nor_noise_raises_a_named_error():
    """SourceTable validation requires a wave or noise; a table built around it is a bug."""
    with pytest.raises(MissingValueError, match=r'^the source table\'s noise is missing$'):
        _source_from_table(
            SourceTable.model_construct(), waves={}, location='sounds.x', problems=[]
        )


def test_a_sound_table_with_neither_instrument_nor_file_raises_a_named_error(tmp_path):
    """SoundTable validation requires an instrument or file; a table built around it is a bug."""
    with pytest.raises(MissingValueError, match=r'^the sound table\'s instrument is missing$'):
        _sound_entry(
            'x',
            SoundTable.model_construct(),
            path=tmp_path / 'x.toml',
            boundary=tmp_path,
            instruments={},
            dependencies={},
            problems=[],
        )


def _write_sound_fixtures(*, folder: Path, line_end: str) -> None:
    """Write every fixture sound file (they refer to each other) with the given line ends."""
    folder.mkdir(exist_ok=True)
    for source in (FIXTURES / 'sounds').glob('*.toml'):
        text = source.read_text(encoding='utf-8')
        (folder / source.name).write_bytes(text.replace('\n', line_end).encode('utf-8'))


def _loaded(path: Path) -> tuple[object, object, object]:
    """Load a sound file afresh (not from the cache) and return what it defines.

    Returns:
        Its sounds, instruments and waves.

    """
    clear_sound_file_cache()
    sound_file = load_sound_file(path)
    return sound_file.sounds, sound_file.instruments, sound_file.waves


@pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
def test_a_sound_file_with_any_line_end_loads_as_with_line_feeds(tmp_path, line_end):
    """A sound file saved on Windows (CRLF) or an old Mac (lone CR) loads as one with LF."""
    _write_sound_fixtures(folder=tmp_path, line_end='\n')
    from_lf = _loaded(tmp_path / 'extras.toml')

    _write_sound_fixtures(folder=tmp_path, line_end=line_end)

    assert _loaded(tmp_path / 'extras.toml') == from_lf


def test_a_sound_file_written_with_the_os_line_ends_loads_as_written(tmp_path):
    """Written in text mode (CRLF on Windows), a sound file reads back as the same sounds."""
    _write_sound_fixtures(folder=tmp_path, line_end='\n')
    from_lf = _loaded(tmp_path / 'extras.toml')
    texts = {path: path.read_text(encoding='utf-8') for path in tmp_path.glob('*.toml')}

    for path, text in texts.items():
        path.write_text(text, encoding='utf-8')

    extras = tmp_path / 'extras.toml'
    assert extras.read_bytes() == texts[extras].replace('\n', os.linesep).encode('utf-8')
    assert _loaded(extras) == from_lf
