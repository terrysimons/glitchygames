"""Each art tool's command line, run as the owner runs it: ``python -m mascot_demo_art.<tool>``.

The member has no console scripts (in this workspace a member's console script is a game, which
the engine's tools power on, verify and measure), so each tool is a module run with ``python -m``.
One child process per tool checks that the module runs its ``main`` and that its arguments and
exit codes reach the command line; what each tool does is tested in this process, in
test_mascot_demo_art.py and test_mascot_demo_art_sheet_and_triage.py. The children run from the
repository root on the dummy SDL drivers and import the installed art package.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command

# src/demos/mascot-demo-art/tests/ -> the repository root, where the tools find the demo
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
# A child imports the engine and the art code from a cold start; allow for a loaded machine
COMMAND_TIMEOUT_SECONDS = 120.0


def run_module(
    module: str, *arguments: str, working_directory: Path = REPOSITORY_ROOT
) -> tuple[int, str]:
    """Run ``python -m <module> <arguments>`` in a child process (from the repository root).

    Returns:
        The child's exit code and its output (standard output and error together).

    """
    environment = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    completed = run_command(
        command=[sys.executable, '-m', module, *arguments],
        environment=environment,
        timeout_seconds=COMMAND_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=working_directory,
    )
    return completed.returncode, completed.stdout


def test_the_build_command_parses_its_arguments_and_exits_with_the_builds_code(tmp_path):
    """``build hertz --output FILE`` writes it (0); ``--only`` alone is refused (2)."""
    built = tmp_path / 'hertz.toml'

    built_code, built_output = run_module('mascot_demo_art.build', 'hertz', '--output', str(built))
    refused_code, refused_output = run_module(
        'mascot_demo_art.build', 'hertz', '--only', 'emotes_a'
    )

    assert built_code == ExitCode.SUCCESS, built_output
    assert f'wrote {built}' in built_output
    assert built.is_file()
    assert refused_code == ExitCode.ARGUMENT_PARSER_ERROR, refused_output
    assert '--only needs --output' in refused_output


def test_the_forest_build_command_writes_every_piece_and_refuses_an_unknown_option(tmp_path):
    """``forest.build --output-directory DIR`` writes the pieces (0); an unknown option exits 2."""
    built_code, built_output = run_module(
        'mascot_demo_art.forest.build', '--output-directory', str(tmp_path)
    )
    refused_code, refused_output = run_module('mascot_demo_art.forest.build', '--owl', 'hertz')

    assert built_code == ExitCode.SUCCESS, built_output
    assert f'wrote {tmp_path / "backdrop.toml"}' in built_output
    assert (tmp_path / 'backdrop.toml').is_file()
    assert refused_code == ExitCode.ARGUMENT_PARSER_ERROR, refused_output
    assert 'unrecognized arguments: --owl' in refused_output


def test_the_forest_build_command_outside_the_repository_exits_66(tmp_path):
    """Run where no demo is above it and given no output directory, the command exits 66.

    Its exit code must reach the command line (``raise SystemExit(main())``), not only ``main``'s
    return value.
    """
    exit_code, output = run_module('mascot_demo_art.forest.build', working_directory=tmp_path)

    assert exit_code == ExitCode.MISSING_INPUT, output
    assert 'run the art tools from inside the glitchygames repository' in output
    assert not list(tmp_path.iterdir())


def test_the_sheet_command_parses_its_arguments_and_exits_with_the_sheets_code(tmp_path):
    """``sheet hertz --animation idle_s --output FILE`` writes it (0); a missing owl exits 66."""
    output = tmp_path / 'sheet.png'

    drawn_code, drawn_output = run_module(
        'mascot_demo_art.sheet', 'hertz', '--animation', 'idle_s', '--output', str(output)
    )
    missing_code, missing_output = run_module(
        'mascot_demo_art.sheet', 'no-such-owl', '--output', str(tmp_path / 'missing.png')
    )

    assert drawn_code == ExitCode.SUCCESS, drawn_output
    assert output.is_file()
    assert missing_code == ExitCode.MISSING_INPUT, missing_output
    assert 'no-such-owl.toml' in missing_output


@pytest.mark.parametrize(
    ('arguments', 'exit_code', 'printed'),
    [
        (('check', 'hertz', '--animation', 'walk_s'), ExitCode.SUCCESS, 'hertz: 0 problems'),
        (('check', 'hertz', '--frame-count', 'idle'), ExitCode.ARGUMENT_PARSER_ERROR, 'NAME=LEAST'),
    ],
)
def test_the_triage_command_parses_its_arguments_and_exits_with_the_checks_code(
    arguments, exit_code, printed
):
    """``triage check`` exits 0 on a clean owl; a frame count without its range is refused (2)."""
    actual_code, output = run_module('mascot_demo_art.triage', *arguments)

    assert actual_code == exit_code, output
    assert printed in output


def test_the_add_owls_command_rewrites_the_demo_of_the_checkout_it_runs_in(tmp_path):
    """Run inside a stand-in checkout holding two owls, it lists those two there and exits 0.

    The stand-in holds the demo's marker, its four owl-list files and two empty sprite files, so
    the repository's own files are never written.
    """
    demo = REPOSITORY_ROOT / 'src' / 'demos' / 'mascot-demo'
    checkout_demo = tmp_path / 'src' / 'demos' / 'mascot-demo'
    for relative in (
        Path('pyproject.toml'),
        Path('src', 'mascot_demo', 'game.py'),
        Path('tests', 'test_mascot_demo.py'),
        Path('tests', 'test_mascot_demo_package_data.py'),
        Path('tests', 'test_mascot_demo_wheel.py'),
    ):
        (checkout_demo / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(demo / relative, checkout_demo / relative)
    sprites = checkout_demo / 'src' / 'mascot_demo' / 'sprites'
    sprites.mkdir()
    for owl in ('hertz', 'nixie'):
        (sprites / f'{owl}.toml').write_text('', encoding='utf-8')

    exit_code, output = run_module('mascot_demo_art.add_owls_to_demo', working_directory=tmp_path)

    assert exit_code == ExitCode.SUCCESS, output
    assert '2 owls in the demo: Nixie, Hertz' in output
    game = (checkout_demo / 'src' / 'mascot_demo' / 'game.py').read_text(encoding='utf-8')
    assert "    'nixie.toml',\n    'hertz.toml',\n)" in game
