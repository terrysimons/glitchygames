"""Tests for the disk layer of the sound cache (sound engine implementation spec 6.4).

Plan: plans/2026-11-14-sound-cache-on-first-use.md. The layer keeps each compiled sound as a
16-bit mono WAV with the compile's exact peak in a private chunk, so a hit gives back exactly
what the compile made.
"""

from __future__ import annotations

import os
import struct
import sys
from typing import TYPE_CHECKING

import numpy as np
import pytest

from glitchygames.audio import disk_cache
from glitchygames.audio.disk_cache import DiskSoundCache
from glitchygames.browser_platform import BROWSER_PLATFORM

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture

SAMPLE_RATE = 44100
KEY = 'ab' + '0' * 30
OTHER_KEY = 'cd' + '1' * 30
LIMIT_BYTES = 64 * 1024 * 1024


def samples(frame_count: int = 100) -> np.ndarray:
    """Return int16 samples that use the whole range, so a lossy round trip would show."""
    return np.linspace(-32768, 32767, num=frame_count).astype(np.int16)


def make_cache(directory: Path, *, limit_bytes: int = LIMIT_BYTES) -> DiskSoundCache:
    """Return a cache over a folder."""
    return DiskSoundCache(directory=directory, limit_bytes=limit_bytes)


def test_a_written_sound_reads_back_exactly(tmp_path: Path) -> None:
    """The samples come back byte for byte and the peak exactly."""
    cache = make_cache(tmp_path)
    written = samples()

    cache.write(
        identity_key=KEY, samples_int16=written, peak=1.2345678901234567, sample_rate=SAMPLE_RATE
    )
    cached = cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=len(written))

    assert cached is not None
    assert cached.samples_int16.dtype == np.int16
    assert cached.samples_int16.tobytes() == written.tobytes()
    assert cached.peak == 1.2345678901234567


def test_a_sound_never_written_is_a_miss(tmp_path: Path) -> None:
    """Nothing kept for a key reads as None."""
    assert (
        make_cache(tmp_path).read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=100)
        is None
    )


def test_a_sound_is_kept_under_its_key_prefix(tmp_path: Path) -> None:
    """A sound lives at <directory>/<key[:2]>/<key>.wav (spec 6.4)."""
    make_cache(tmp_path).write(
        identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
    )

    assert (tmp_path / KEY[:2] / f'{KEY}.wav').is_file()


def test_the_file_is_a_wav_any_reader_opens(tmp_path: Path) -> None:
    """The standard library's reader opens it: mono, 16-bit, the rate, the frames."""
    import wave

    make_cache(tmp_path).write(
        identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
    )

    with wave.open(str(tmp_path / KEY[:2] / f'{KEY}.wav'), 'rb') as reader:
        assert (
            reader.getnchannels(),
            reader.getsampwidth(),
            reader.getframerate(),
            reader.getnframes(),
        ) == (1, 2, SAMPLE_RATE, 100)


def test_a_written_sound_leaves_no_temporary_file(tmp_path: Path) -> None:
    """Only the sound file is left once a write finishes."""
    make_cache(tmp_path).write(
        identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
    )

    assert sorted(path.name for path in (tmp_path / KEY[:2]).iterdir()) == [f'{KEY}.wav']


def test_writing_again_replaces_the_file(tmp_path: Path) -> None:
    """A second write of a key replaces the first."""
    cache = make_cache(tmp_path)
    cache.write(identity_key=KEY, samples_int16=samples(100), peak=0.5, sample_rate=SAMPLE_RATE)

    cache.write(identity_key=KEY, samples_int16=samples(50), peak=0.25, sample_rate=SAMPLE_RATE)
    cached = cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=50)

    assert cached is not None
    assert cached.peak == 0.25


def _write_then_damage(directory: Path, damage: str) -> Path:
    """Write a good file, then damage it one way; return its path."""
    make_cache(directory).write(
        identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
    )
    path = directory / KEY[:2] / f'{KEY}.wav'
    data = path.read_bytes()
    if damage == 'truncated':
        path.write_bytes(data[: len(data) // 2])
    elif damage == 'not-a-wav':
        path.write_bytes(b'not a wav file at all')
    elif damage == 'no-peak-chunk':
        position = data.index(b'gGpk')
        chunk_size = struct.unpack('<I', data[position + 4 : position + 8])[0]
        without = data[:position] + data[position + 8 + chunk_size :]
        path.write_bytes(without[:4] + struct.pack('<I', len(without) - 8) + without[8:])
    elif damage == 'stereo':
        position = data.index(b'fmt ')
        path.write_bytes(data[: position + 10] + struct.pack('<H', 2) + data[position + 12 :])
    elif damage == 'short-peak-chunk':
        position = data.index(b'gGpk')
        shortened = (
            data[: position + 4]
            + struct.pack('<I', 4)
            + data[position + 8 : position + 12]
            + data[position + 16 :]
        )
        path.write_bytes(shortened[:4] + struct.pack('<I', len(shortened) - 8) + shortened[8:])
    elif damage == 'eight-bit':
        position = data.index(b'fmt ')
        path.write_bytes(data[: position + 22] + struct.pack('<H', 8) + data[position + 24 :])
    return path


@pytest.mark.parametrize(
    'damage',
    ['truncated', 'not-a-wav', 'no-peak-chunk', 'short-peak-chunk', 'stereo', 'eight-bit'],
)
def test_a_damaged_file_is_a_miss_and_is_deleted(tmp_path: Path, damage: str) -> None:
    """Each kind of damage reads as a miss, and the file goes so it is rewritten."""
    path = _write_then_damage(tmp_path, damage)

    assert (
        make_cache(tmp_path).read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=100)
        is None
    )
    assert not path.exists()


def test_a_file_at_another_rate_is_a_miss_and_is_deleted(tmp_path: Path) -> None:
    """A file at another mixer rate is not used."""
    cache = make_cache(tmp_path)
    cache.write(identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=22050)

    assert cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=100) is None
    assert not (tmp_path / KEY[:2] / f'{KEY}.wav').exists()


def test_a_file_of_another_length_is_a_miss_and_is_deleted(tmp_path: Path) -> None:
    """A file whose frame count differs from the compile it stands for is not used."""
    cache = make_cache(tmp_path)
    cache.write(identity_key=KEY, samples_int16=samples(100), peak=0.5, sample_rate=SAMPLE_RATE)

    assert cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=99) is None
    assert not (tmp_path / KEY[:2] / f'{KEY}.wav').exists()


def test_the_size_counts_every_kept_file(tmp_path: Path) -> None:
    """The size is the total of the folder's sound files."""
    cache = make_cache(tmp_path)
    assert cache.size_bytes() == 0

    cache.write(identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE)
    cache.write(identity_key=OTHER_KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE)

    assert cache.size_bytes() == sum(path.stat().st_size for path in tmp_path.rglob('*.wav'))


def test_pruning_removes_the_oldest_written_files_until_under_the_limit(
    tmp_path: Path,
) -> None:
    """The oldest written files go first, and only until the folder fits."""
    writer = make_cache(tmp_path)
    keys = [f'{index:02x}' + '0' * 30 for index in range(4)]
    for key in keys:
        writer.write(
            identity_key=key, samples_int16=samples(1000), peak=0.5, sample_rate=SAMPLE_RATE
        )
    file_size = (tmp_path / keys[0][:2] / f'{keys[0]}.wav').stat().st_size
    for age, key in enumerate(keys):
        # keys[0] written longest ago, keys[3] most recently
        os.utime(tmp_path / key[:2] / f'{key}.wav', (1_000_000 + age, 1_000_000 + age))

    make_cache(tmp_path, limit_bytes=file_size * 2).prune()

    assert sorted(path.stem for path in tmp_path.rglob('*.wav')) == keys[2:]


def test_reading_a_file_writes_nothing(tmp_path: Path) -> None:
    """A hit is a pure read: an SD card wears from writes (the owner, 2026-11-15)."""
    cache = make_cache(tmp_path)
    cache.write(identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE)
    path = tmp_path / KEY[:2] / f'{KEY}.wav'
    os.utime(path, (1_000_000, 1_000_000))
    folder_entries = sorted(tmp_path.rglob('*'))

    cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=100)

    assert path.stat().st_mtime == 1_000_000
    assert sorted(tmp_path.rglob('*')) == folder_entries


def test_pruning_removes_temporary_files_a_killed_writer_left(tmp_path: Path) -> None:
    """A killed writer's temporary file, older than any write takes, never stays."""
    (tmp_path / KEY[:2]).mkdir(parents=True)
    leftover = tmp_path / KEY[:2] / f'{KEY}.wav.writing-12345'
    leftover.write_bytes(b'half a sound')
    os.utime(leftover, (1_000_000, 1_000_000))

    make_cache(tmp_path).prune()

    assert not leftover.exists()


def test_pruning_spares_a_temporary_file_another_writer_is_still_writing(tmp_path: Path) -> None:
    """A fresh temporary file is another process's write in progress, so it stays.

    The engine folder is shared by every game: a game starting must not delete a write another
    game is making.
    """
    (tmp_path / KEY[:2]).mkdir(parents=True)
    in_progress = tmp_path / KEY[:2] / f'{KEY}.wav.writing-12345'
    in_progress.write_bytes(b'half a sound')

    make_cache(tmp_path).prune()

    assert in_progress.exists()


def test_pruning_an_absent_folder_does_nothing(tmp_path: Path) -> None:
    """Pruning creates nothing."""
    make_cache(tmp_path / 'never-made').prune()

    assert not (tmp_path / 'never-made').exists()


def test_the_size_of_an_absent_folder_is_zero(tmp_path: Path) -> None:
    """A folder never written to holds nothing, and asking makes no folder."""
    assert make_cache(tmp_path / 'never-made').size_bytes() == 0
    assert not (tmp_path / 'never-made').exists()


@pytest.mark.parametrize(
    ('size', 'layout'),
    [
        (disk_cache.FORMAT_SIZE, disk_cache.FORMAT_LAYOUT),
        (disk_cache.PEAK_SIZE, disk_cache.PEAK_LAYOUT),
        (disk_cache.CHUNK_HEADER_SIZE, disk_cache.CHUNK_HEADER_LAYOUT),
    ],
)
def test_each_written_size_matches_its_layout(size: int, layout: str) -> None:
    """The sizes are literals (module state must be plain values); each equals its layout's."""
    assert size == struct.calcsize(layout)


def test_an_unset_root_is_the_platform_cache_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without GLITCHYGAMES_SOUND_CACHE_ROOT, sounds go in the platform's cache folder."""
    from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

    monkeypatch.delenv(disk_cache.SOUND_CACHE_ROOT_VARIABLE, raising=False)

    assert disk_cache.sound_cache_root() == get_cache_directory(CACHE_APP_NAME)


def test_a_root_set_to_a_path_is_that_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path in GLITCHYGAMES_SOUND_CACHE_ROOT is used as the cache root."""
    monkeypatch.setenv(disk_cache.SOUND_CACHE_ROOT_VARIABLE, str(tmp_path))

    assert disk_cache.sound_cache_root() == tmp_path


def test_an_empty_root_means_no_disk_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty GLITCHYGAMES_SOUND_CACHE_ROOT turns the disk layer off (the test harness's)."""
    monkeypatch.setenv(disk_cache.SOUND_CACHE_ROOT_VARIABLE, '')

    assert disk_cache.sound_cache_root() is None


def test_each_game_has_its_own_sounds_folder_versioned_by_the_render_version(
    tmp_path: Path,
) -> None:
    """<root>/<game>/sounds/<render_version>/: a game prunes only its own files (2026-11-15).

    A render change reads no old file.
    """
    assert disk_cache.sounds_directory(root=tmp_path, game='mr_muncher', render_version=7) == (
        tmp_path / 'mr_muncher' / 'sounds' / '7'
    )


@pytest.mark.parametrize('game', ['', '.', '..', 'a/b', 'a\\b', 'two words'])
def test_a_game_name_that_is_not_one_plain_folder_name_is_refused(
    tmp_path: Path, game: str
) -> None:
    """A game's folder is one plain name inside the root, never a path out of it."""
    with pytest.raises(ValueError, match='game'):
        disk_cache.sounds_directory(root=tmp_path, game=game, render_version=7)


def test_outside_the_browser_a_write_lock_is_a_lock_file(tmp_path: Path) -> None:
    """On the desktop the lock is the sound's lock file, held through filelock (rule 5a)."""
    cache = make_cache(tmp_path)

    with cache.write_lock(identity_key=KEY) as held:
        assert held is True
        lock_path = tmp_path / KEY[:2] / f'{KEY}.wav{disk_cache.LOCK_SUFFIX}'
        assert lock_path.exists()


def test_in_the_browser_a_write_lock_takes_no_lock_and_needs_no_filelock(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """A page runs one Python process: the lock is held at once, no file and no filelock.

    The browser bundle does not install filelock, so an import of it there stops the page. Here
    filelock is made unimportable the way an absent module is (a None entry in ``sys.modules``),
    so an import would raise ImportError, as on the page. The test never imports filelock itself:
    filelock picks its lock classes from ``sys.platform`` as it is first imported, and a first
    import under the faked platform left every later filelock user on a Windows worker with a
    stub lock that raises (bugs/2026-12-12-filelock-first-imported-under-a-faked-platform.md).
    """
    mocker.patch.dict(sys.modules, {'filelock': None})
    mocker.patch.object(sys, 'platform', BROWSER_PLATFORM)
    cache = make_cache(tmp_path)

    with cache.write_lock(identity_key=KEY) as held:
        assert held is True

    assert not list(tmp_path.rglob(f'*{disk_cache.LOCK_SUFFIX}'))


def test_a_sound_written_in_the_browser_reads_back(tmp_path: Path, mocker: MockerFixture) -> None:
    """Locking nothing changes nothing else: the write under it reads back exactly."""
    mocker.patch.object(sys, 'platform', BROWSER_PLATFORM)
    cache = make_cache(tmp_path)
    written = samples()

    with cache.write_lock(identity_key=KEY) as held:
        assert held
        cache.write(identity_key=KEY, samples_int16=written, peak=0.5, sample_rate=SAMPLE_RATE)

    cached = cache.read(identity_key=KEY, sample_rate=SAMPLE_RATE, frame_count=len(written))
    assert cached is not None
    assert np.array_equal(cached.samples_int16, written)
    assert cached.peak == 0.5


def test_a_written_sound_is_told_to_each_observer_once_it_is_in_place(tmp_path: Path) -> None:
    """The browser's page flushes IndexedDB when told; the file must already be whole (rule 7)."""
    cache = make_cache(tmp_path)
    told: list[tuple[Path, bool]] = []

    def observer(path: Path) -> None:
        told.append((path, path.is_file()))

    disk_cache.observe_sound_writes(observer=observer)
    try:
        written = cache.write(
            identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
        )
    finally:
        disk_cache.stop_observing_sound_writes(observer=observer)

    assert written is True
    assert told == [(cache.path_for(identity_key=KEY), True)]


@pytest.mark.expected_log(
    'WARNING', 'game.audio.disk_cache', 'was not written to the disk cache: in use'
)
def test_a_refused_write_is_told_to_no_observer(tmp_path: Path, mocker: MockerFixture) -> None:
    """Nothing new to keep: a write the system refused flushes nothing."""
    cache = make_cache(tmp_path)
    observer = mocker.Mock()
    mocker.patch.object(disk_cache.Path, 'replace', side_effect=PermissionError('in use'))

    disk_cache.observe_sound_writes(observer=observer)
    try:
        written = cache.write(
            identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE
        )
    finally:
        disk_cache.stop_observing_sound_writes(observer=observer)

    assert written is False
    observer.assert_not_called()


def test_an_observer_that_stopped_is_told_nothing_more(tmp_path: Path) -> None:
    """Stopping twice is harmless, and an observer may stop while it is being told."""
    cache = make_cache(tmp_path)
    told: list[Path] = []

    def observer(path: Path) -> None:
        told.append(path)
        disk_cache.stop_observing_sound_writes(observer=observer)

    disk_cache.observe_sound_writes(observer=observer)
    cache.write(identity_key=KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE)
    cache.write(identity_key=OTHER_KEY, samples_int16=samples(), peak=0.5, sample_rate=SAMPLE_RATE)
    disk_cache.stop_observing_sound_writes(observer=observer)

    assert told == [cache.path_for(identity_key=KEY)]


def test_the_engine_folder_sits_beside_the_games(tmp_path):
    """The engine's sounds have one folder, beside the games'."""
    assert disk_cache.engine_sounds_directory(root=tmp_path, render_version=3) == (
        tmp_path / 'engine' / 'sounds' / '3'
    )


def test_no_game_may_be_named_engine(tmp_path):
    """A game named engine would share the engine's folder: refused."""
    with pytest.raises(ValueError, match='engine'):
        disk_cache.sounds_directory(root=tmp_path, game='engine', render_version=1)
