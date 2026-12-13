r"""Is this machine's native audio working, and which failed tests say it was not?

``nox -s compare-drivers`` runs the suite on the native driver (cocoa on macOS). On 2026-11-20
macOS CoreAudio broke under that run twice: once ``pygame.mixer.init`` hung (SDL's audio thread
crashed in AudioQueueNewOutput and pygame-ce's parachute handler spun forever on it, bugs/
2026-11-20-a-crash-on-the-audio-thread-hung-the-process.md, #252; the run hung until it was
killed by hand), once every mixer start failed with ``CoreAudio error
(AudioQueueStart): -66681`` (the run took 7202 s instead of 341 s, and the session blamed 235
tests for "different frames" that really had no audio). Both are this machine's audio, not the
change being pushed. Two commands here keep them from looking like a frame difference:

``probe``
    Reads the plan (``scripts/driver_configurations.py plan``'s plan.json) and, for each
    configuration that would use a native audio driver on this machine (not ``dummy``, not the
    Linux container), opens and closes one pygame mixer at the engine's settings in a child
    process with a time limit. An error or a hang stops the session at once (exit
    ``SERVICE_UNAVAILABLE``) with a message naming it. A configuration with the dummy audio
    driver (Wayland, X11, x11-macos) needs no probe.

``classify``
    Reads the differing tests and the junit reports of the native runs, and prints JSON:
    the tests whose failure carries a mixer-unavailable message (``audio``) and the others
    (``frames``). The session reports the first as audio failures, never as frame differences.

When the probe finds native audio not working on macOS it first saves an evidence folder, then
prints the folder's path in its failure message. The 2026-12-12 failure (-66681, repeating until
``sudo killall coreaudiod``) left nothing to analyse, because the restart destroyed the live state
(bugs/2026-12-12-native-audio-probe-failed-and-evidence-was-lost.md). The folder is
``audio-failure-evidence/<UTC timestamp>/`` beside plan.json (so beside the comparison's other
outputs, kept with the failed run), and holds one file per collector:

- ``coreaudiod-log-15m.txt``: coreaudiod's whole log, every level, for the last 15 minutes
  (``log show --info --debug``; the probe child has exited by then and its pid is not kept, so
  its own lines are not collected separately; they carry its process name in the same log, and
  the folder's other files name what was running).
- ``audio-devices.json``: ``system_profiler SPAudioDataType -json`` (devices, the default output
  and input, transport). ``ioreg`` lists no audio devices on this macOS (they are driver-kit
  objects, checked 2026-12-12), so it is not collected. A CoreAudio-level list of device IDs needs
  a call into CoreAudio; none is available without a new dependency, and making one in this
  process could hang as the mixer can.
- ``hal-plug-ins.json``: the HAL plug-ins installed (``/Library/Audio/Plug-Ins/HAL`` and the
  user's), each with its bundle id and version, from the bundle's Info.plist.
- ``processes.txt``: every running process (``ps``), for matching third-party audio software
  (virtual-device drivers, recorders) against the log.
- ``summary.json``: the probe's error, the time, the macOS version (also ``macos-version.txt``,
  from ``sw_vers``) and each
  collector's outcome (ok, exited N, timed out, or the error that stopped it).

Not collectable without sudo: coreaudiod's client list (``lsof`` or ``sample`` on a root-owned
process), so which process holds the device is read from the log and ``processes.txt`` instead.
Every collector has its own time limit and its failure is recorded in ``summary.json``, never
raised: collecting evidence never changes the probe's result or exit code. Linux and Windows
collect nothing: the Linux configurations use the dummy audio driver (no probe), and Windows' wasapi
has no log or state of a service to keep that this probe could read; add a collector (PulseAudio
or PipeWire state) here if a native Linux audio configuration is ever probed.

``child`` is the probe's child: it opens and closes the mixer and exits ``SUCCESS``, or exits
``SERVICE_UNAVAILABLE`` with pygame's error on stderr.

Usage:
    uv run python -m scripts.native_audio_health probe --plan plan.json
    uv run python -m scripts.native_audio_health classify --tests-file FILE --junit RUN/junit.xml
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import plistlib
import sys
import xml.etree.ElementTree as ET  # ruff: ignore[suspicious-xml-etree-import] — our own pytest's junit.xml, not untrusted input
from pathlib import Path
from typing import TYPE_CHECKING, Final, TextIO
from xml.parsers.expat import ExpatError

from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, TimeoutExpired, run_command
from scripts.driver_configurations import DriverPlan

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# The mixer the engine opens (CLAUDE.md, Sound Synthesis: 44100 Hz, signed 16-bit, stereo,
# 512-sample buffer)
MIXER_FREQUENCY: Final = 44100
MIXER_SIZE: Final = -16
MIXER_CHANNELS: Final = 2
MIXER_BUFFER: Final = 512
# A healthy mixer start takes well under a second; a hung mixer start never returns
PROBE_TIMEOUT_SECONDS: Final = 30.0
DUMMY_AUDIO_DRIVER: Final = 'dummy'
# What pygame and SDL say when the audio device could not start, or no mixer is running: the
# texts a failing test carries (junit.xml) when its sound had no device
AUDIO_UNAVAILABLE_MARKERS: Final = ('CoreAudio error', 'mixer not initialized')
RETRY_ADVICE: Final = (
    "This is this machine's audio, not the change being pushed. Run it again; if it keeps "
    'failing, restart the audio daemon (sudo killall coreaudiod).'
)
EVIDENCE_DIRECTORY_NAME: Final = 'audio-failure-evidence'
# Each collector's own limit: the log of a busy machine is the slow one
COLLECTOR_TIMEOUT_SECONDS: Final = 120.0
EVIDENCE_LOG_WINDOW: Final = '15m'
HAL_PLUG_IN_DIRECTORIES: Final = (
    Path('/Library/Audio/Plug-Ins/HAL'),
    Path.home() / 'Library' / 'Audio' / 'Plug-Ins' / 'HAL',
)
# (file name, command): the documented commands, run as given (never through a shell)
EVIDENCE_COMMANDS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    (
        f'coreaudiod-log-{EVIDENCE_LOG_WINDOW}.txt',
        (
            '/usr/bin/log',
            'show',
            '--last',
            EVIDENCE_LOG_WINDOW,
            '--style',
            'compact',
            '--info',
            '--debug',
            '--predicate',
            'process == "coreaudiod"',
        ),
    ),
    ('audio-devices.json', ('/usr/sbin/system_profiler', 'SPAudioDataType', '-json')),
    ('processes.txt', ('/bin/ps', '-axo', 'pid,ppid,user,etime,command')),
    ('macos-version.txt', ('/usr/bin/sw_vers',)),
)


class AudioProbeResult(BaseModel):
    """What probing one configuration's native audio found."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    configuration: str
    working: bool
    # Why it is not working (empty when it is)
    detail: str = ''


class CollectorOutcome(BaseModel):
    """How one evidence collector ended (its failure is recorded, never raised)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    # ``ok``, ``exited N``, ``timed out after N s`` or the error that stopped it
    status: str


class AudioClassification(BaseModel):
    """The differing tests, split by whether their failure says audio was unavailable."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    audio: tuple[str, ...]
    frames: tuple[str, ...]


def native_audio_configurations(*, plan: DriverPlan) -> list[tuple[str, dict[str, str]]]:
    """Return the planned configurations that would use a native audio driver on this machine.

    Args:
        plan: The plan (plan.json).

    Returns:
        Each such configuration's name and environment: not the dummy audio driver, not run in
        the Linux container (which has its own audio).

    """
    chosen: list[tuple[str, dict[str, str]]] = []
    for configuration in plan.configurations:
        audio_driver = configuration.environment.get('SDL_AUDIODRIVER', DUMMY_AUDIO_DRIVER)
        if configuration.runs_in_linux_container or audio_driver == DUMMY_AUDIO_DRIVER:
            continue
        chosen.append((configuration.name, configuration.environment))
    return chosen


def child_command() -> list[str]:
    """Return the probe child's command line.

    Returns:
        This script's ``child`` command, in this interpreter.

    """
    return [sys.executable, '-m', 'scripts.native_audio_health', 'child']


def probe_native_audio(
    *,
    configuration: str,
    environment: Mapping[str, str],
    timeout_seconds: float = PROBE_TIMEOUT_SECONDS,
    command: Sequence[str] | None = None,
) -> AudioProbeResult:
    """Open and close one native mixer in a child process, with a time limit.

    Args:
        configuration: The configuration's name (for the message).
        environment: The variables its runs set (SDL_AUDIODRIVER), over this process's.
        timeout_seconds: Kill the child after this long: a hung mixer start never returns.
        command: The child's command line (None: ``child_command()``; a test passes a fake).

    Returns:
        The result: working, or why not (the child's error, or the hang).

    """
    try:
        finished = run_command(
            command=child_command() if command is None else command,
            environment={**os.environ, **environment},
            timeout_seconds=timeout_seconds,
            capture_output=OutputCapture.TOGETHER,
        )
    except TimeoutExpired:
        return AudioProbeResult(
            configuration=configuration,
            working=False,
            detail=f'opening the mixer did not return within {timeout_seconds:g} s (it hung)',
        )
    if finished.returncode == ExitCode.SUCCESS:
        return AudioProbeResult(configuration=configuration, working=True)
    return AudioProbeResult(
        configuration=configuration,
        working=False,
        detail=(finished.stdout or '').strip() or f'the probe exited {finished.returncode}',
    )


def failure_texts(*, junit_path: Path) -> dict[str, str]:
    """Return every failed or errored test's failure text in a junit report, by junit key.

    Args:
        junit_path: A pytest ``--junitxml`` file.

    Returns:
        ``classname.name`` to the failure's message and body.

    """
    texts: dict[str, str] = {}
    for case in ET.parse(junit_path).getroot().iter('testcase'):  # ruff: ignore[suspicious-xml-element-tree-usage]
        key = f'{case.get("classname", "")}.{case.get("name", "")}'
        for problem in (*case.findall('failure'), *case.findall('error')):
            texts[key] = f'{texts.get(key, "")}\n{problem.get("message", "")}\n{problem.text or ""}'
    return texts


def junit_key(*, nodeid: str) -> str:
    """Return the junit ``classname.name`` of a pytest node id.

    Args:
        nodeid: e.g. ``tests/test_a.py::TestB::test_c[x/y]``.

    Returns:
        e.g. ``tests.test_a.TestB.test_c[x/y]``: the path and classes dotted, the parameter
        text left as it is.

    """
    head, bracket, parameters = nodeid.partition('[')
    path, _, rest = head.partition('::')
    dotted = path.removesuffix('.py').replace('/', '.')
    if rest:
        dotted = f'{dotted}.{rest.replace("::", ".")}'
    return f'{dotted}{bracket}{parameters}'


def classify_differing_tests(
    *, nodeids: Sequence[str], junit_paths: Sequence[Path]
) -> AudioClassification:
    """Split the differing tests by whether any run's failure says audio was unavailable.

    Args:
        nodeids: The tests found to present different frames.
        junit_paths: The junit reports of the runs on native drivers.

    Returns:
        The audio failures and the remaining (frame) differences, each in the given order.

    """
    texts: dict[str, str] = {}
    for junit_path in junit_paths:
        for key, text in failure_texts(junit_path=junit_path).items():
            texts[key] = f'{texts.get(key, "")}\n{text}'
    audio: list[str] = []
    frames: list[str] = []
    for nodeid in nodeids:
        text = texts.get(junit_key(nodeid=nodeid), '')
        if any(marker in text for marker in AUDIO_UNAVAILABLE_MARKERS):
            audio.append(nodeid)
        else:
            frames.append(nodeid)
    return AudioClassification(audio=tuple(audio), frames=tuple(frames))


def open_and_close_mixer(*, error_output: TextIO) -> ExitCode:
    """Open and close one mixer at the engine's settings (the probe child's work).

    Args:
        error_output: Where pygame's error goes.

    Returns:
        ``SUCCESS``, or ``SERVICE_UNAVAILABLE`` when pygame could not open the mixer.

    """
    import pygame

    try:
        pygame.mixer.init(
            frequency=MIXER_FREQUENCY,
            size=MIXER_SIZE,
            channels=MIXER_CHANNELS,
            buffer=MIXER_BUFFER,
        )
    except pygame.error as error:
        error_output.write(f'pygame.error: {error}\n')
        return ExitCode.SERVICE_UNAVAILABLE
    pygame.mixer.quit()
    return ExitCode.SUCCESS


def is_macos() -> bool:
    """Return whether this machine is macOS (the only platform whose evidence is collected).

    Returns:
        True on macOS.

    """
    return sys.platform == 'darwin'


def collect_command_output(*, name: str, command: Sequence[str], folder: Path) -> CollectorOutcome:
    """Run one evidence command with a time limit and save its output (never raises).

    Args:
        name: The file in ``folder`` that gets its output.
        command: The program and its arguments.
        folder: The evidence folder.

    Returns:
        How it ended; a command that exited non-zero still has its output saved.

    """
    try:
        finished = run_command(
            command=command,
            environment=os.environ,
            timeout_seconds=COLLECTOR_TIMEOUT_SECONDS,
            capture_output=OutputCapture.TOGETHER,
        )
        (folder / name).write_text(finished.stdout or '', encoding='utf-8')
    except TimeoutExpired:
        return CollectorOutcome(
            name=name, status=f'timed out after {COLLECTOR_TIMEOUT_SECONDS:g} s'
        )
    except OSError as error:
        return CollectorOutcome(name=name, status=f'{type(error).__name__}: {error}')
    status = 'ok' if finished.returncode == ExitCode.SUCCESS else f'exited {finished.returncode}'
    return CollectorOutcome(name=name, status=status)


def installed_hal_plug_ins(
    *, directories: Sequence[Path] = HAL_PLUG_IN_DIRECTORIES
) -> list[dict[str, str]]:
    """List the HAL plug-ins installed, with bundle id and version (an unreadable one is named).

    Args:
        directories: Where HAL plug-in bundles (``*.driver``) live.

    Returns:
        One entry per bundle: path, bundle id, version and build, or the path and its error.

    """
    plug_ins: list[dict[str, str]] = []
    for directory in directories:
        # glob skips a folder it cannot read or that is absent (no HAL plug-ins there)
        for bundle in sorted(directory.glob('*.driver')):
            try:
                with (bundle / 'Contents' / 'Info.plist').open('rb') as plist_file:
                    info = plistlib.load(plist_file)
            except (OSError, plistlib.InvalidFileException, ExpatError, ValueError) as error:
                plug_ins.append({'path': str(bundle), 'error': f'{type(error).__name__}: {error}'})
                continue
            plug_ins.append({
                'path': str(bundle),
                'bundle_id': str(info.get('CFBundleIdentifier', '')),
                'version': str(info.get('CFBundleShortVersionString', '')),
                'build': str(info.get('CFBundleVersion', '')),
            })
    return plug_ins


def collect_evidence(
    *, output_directory: Path, result: AudioProbeResult, macos: bool | None = None
) -> Path | None:
    """Save the perishable evidence of a failed native audio probe (see the module docstring).

    Args:
        output_directory: The comparison's output folder (beside plan.json).
        result: The failed probe's result: its configuration and error.
        macos: Whether this is macOS (None: ask ``is_macos()``). Nothing is collected elsewhere.

    Returns:
        The evidence folder, or None when nothing was collected (not macOS, or the folder could
        not be made). Never raises: collecting must not change the probe's result.

    """
    if not (is_macos() if macos is None else macos):
        return None
    taken_at = clock.raw_wall_clock_time()
    folder = output_directory / EVIDENCE_DIRECTORY_NAME / taken_at.strftime('%Y%m%dT%H%M%SZ')
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    outcomes = [
        collect_command_output(name=name, command=command, folder=folder)
        for name, command in EVIDENCE_COMMANDS
    ]
    try:
        (folder / 'hal-plug-ins.json').write_text(
            json.dumps(installed_hal_plug_ins(), indent=2) + '\n', encoding='utf-8'
        )
        outcomes.append(CollectorOutcome(name='hal-plug-ins.json', status='ok'))
    except OSError as error:
        outcomes.append(
            CollectorOutcome(name='hal-plug-ins.json', status=f'{type(error).__name__}: {error}')
        )
    summary = {
        'configuration': result.configuration,
        'probe_error': result.detail,
        'taken_at_utc': taken_at.isoformat(),
        'macos_version': platform.mac_ver()[0],
        'collectors': [outcome.model_dump() for outcome in outcomes],
    }
    with contextlib.suppress(OSError):
        (folder / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    return folder


def run_probe(*, plan_path: Path, log: TextIO) -> ExitCode:
    """Probe every configuration that uses native audio; stop at the first that fails.

    Args:
        plan_path: plan.json.
        log: Where the verdict goes.

    Returns:
        ``SUCCESS`` when every probed mixer opened (or none needed a probe),
        ``SERVICE_UNAVAILABLE`` otherwise.

    """
    plan = DriverPlan.model_validate_json(plan_path.read_text(encoding='utf-8'))
    for configuration, environment in native_audio_configurations(plan=plan):
        result = probe_native_audio(configuration=configuration, environment=environment)
        if not result.working:
            # Before anything is retried or restarted: the live state is perishable
            evidence = collect_evidence(output_directory=plan_path.parent, result=result)
            evidence_line = f'Evidence saved in {evidence}\n' if evidence else ''
            log.write(
                f'{configuration}: native audio is not working: {result.detail}\n'
                f'{evidence_line}{RETRY_ADVICE}\n'
            )
            return ExitCode.SERVICE_UNAVAILABLE
        log.write(f'{configuration}: native audio opens and closes\n')
    return ExitCode.SUCCESS


def run_classify(*, tests_file: Path, junit_paths: Sequence[Path], output: TextIO) -> ExitCode:
    """Print the differing tests split into audio failures and frame differences, as JSON.

    Args:
        tests_file: The differing tests' node ids, one per line.
        junit_paths: The native runs' junit reports.
        output: Where the JSON goes.

    Returns:
        ``SUCCESS``.

    """
    nodeids = [line for line in tests_file.read_text(encoding='utf-8').splitlines() if line]
    classification = classify_differing_tests(nodeids=nodeids, junit_paths=junit_paths)
    output.write(classification.model_dump_json() + '\n')
    return ExitCode.SUCCESS


def argument_parser() -> argparse.ArgumentParser:
    """Return the command line parser.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands = parser.add_subparsers(dest='command', required=True)
    probe = commands.add_parser('probe', help='open and close a native mixer, with a time limit')
    probe.add_argument('--plan', type=Path, required=True)
    classify = commands.add_parser('classify', help='split differing tests: audio or frames')
    classify.add_argument('--tests-file', type=Path, required=True)
    classify.add_argument('--junit', type=Path, action='append', default=[])
    commands.add_parser('child', help="the probe's child: open and close a mixer")
    return parser


def run(*, arguments: Sequence[str]) -> ExitCode:
    """Run a command: see the module docstring.

    Args:
        arguments: The command line, without the program name.

    Returns:
        The exit code.

    """
    options = argument_parser().parse_args(arguments)
    if options.command == 'probe':
        return run_probe(plan_path=options.plan, log=sys.stderr)
    if options.command == 'classify':
        return run_classify(
            tests_file=options.tests_file, junit_paths=options.junit, output=sys.stdout
        )
    return open_and_close_mixer(error_output=sys.stdout)


def main() -> None:
    """Command line: see the module docstring."""
    os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
    sys.exit(run(arguments=sys.argv[1:]))


if __name__ == '__main__':
    main()
