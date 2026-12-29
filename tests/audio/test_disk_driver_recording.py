"""Reading the file SDL's disk audio driver names (tests/audio/disk_driver_recording.py).

SDL 2.32.10's Windows ``SDL_getenv`` shares one buffer between calls, so with
``SDL_DISKAUDIOFILE`` and ``SDL_DISKAUDIODELAY`` both set the driver writes a file named by the
delay's value (CircleCI job 9180, 2026-12-28). The tests here build the driver's output from its
contract (SDL_diskaudio.c's log line), as Windows produces it, on every platform.
"""

import pytest

from tests.audio import channel_fade_probe
from tests.audio.channel_fade_analysis import record_attempt, run_probe
from tests.audio.disk_driver_recording import (
    DiskRecording,
    named_recording,
    record_with_disk_driver,
)

SDL_LINE = (
    '2026-12-28 08:16:56.254 python[1:2] CRITICAL: You are using the SDL disk i/o audio driver!\n'
    '2026-12-28 08:16:56.254 python[1:2] CRITICAL:  Writing to file [{name}].\n'
)


def test_the_recording_is_the_file_sdl_names_not_the_one_asked_for(tmp_path):
    """On Windows with both variables set SDL names "30", relative to the working folder."""
    (tmp_path / '30').write_bytes(b'\x00\x01')
    asked_for = tmp_path / 'bus-fade.raw'

    path = named_recording(output=SDL_LINE.format(name='30'), folder=tmp_path)

    assert path == tmp_path / '30'
    assert path != asked_for


def test_an_absolute_name_is_the_recording(tmp_path):
    """On macOS and Linux SDL names the whole path it was given."""
    recording = tmp_path / 'bus-fade.raw'
    recording.write_bytes(b'\x00\x01')

    assert named_recording(output=SDL_LINE.format(name=recording), folder=tmp_path) == recording


def test_a_missing_named_file_fails_loudly_with_the_folder_listing(tmp_path):
    """The failure names the file, the folder and what the folder holds."""
    (tmp_path / 'other.raw').write_bytes(b'')

    with pytest.raises(AssertionError, match=r"(?s)'30', which is not a file in .*\['other.raw'\]"):
        named_recording(output=SDL_LINE.format(name='30'), folder=tmp_path)


def test_output_without_the_line_fails_loudly(tmp_path):
    """No log line means the disk driver was not the one recording."""
    with pytest.raises(AssertionError, match='no "Writing to file'):
        named_recording(output='nothing here', folder=tmp_path)


def test_a_real_probe_records_in_its_own_folder_and_the_named_file_is_the_recording(tmp_path):
    """The child runs in the recording's folder: the repository root is never written to."""
    partial = tmp_path / 'stalled-start.raw'

    probe = run_probe(channel_fade_probe.STALLED_START, partial=partial)

    assert probe.failure is None, probe.failure
    assert probe.recording == partial
    assert probe.sdl_environment['SDL_DISKAUDIOFILE'] == str(partial)


def test_a_failed_child_has_no_recording_and_says_why(tmp_path):
    """A child that exits non-zero is reported by its output, not searched for a file."""
    probe = record_with_disk_driver(
        module=channel_fade_probe.__name__,
        arguments=['no-such-case'],
        requested=tmp_path / 'x.raw',
        timeout_seconds=120,
    )

    assert probe.failure
    assert probe.recording is None


def test_a_recording_under_another_name_is_a_failure_of_the_attempt(tmp_path, mocker):
    """record_attempt leaves the recording in ``partial``; another name is reported, not read."""
    other = tmp_path / '30'
    probe = DiskRecording(returncode=0, output='log', sdl_environment={}, recording=other)
    mocker.patch('tests.audio.channel_fade_analysis.run_probe', return_value=probe)

    failure = record_attempt('bus-fade', partial=tmp_path / 'bus-fade.partial')

    assert failure is not None
    assert str(other) in failure
