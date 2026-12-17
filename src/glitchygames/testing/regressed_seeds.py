"""A seeded test's seeds: a fresh one every run, every seed that once failed, and the report.

PYTEST_DONT_REWRITE: the plugin makes no assertions, and its tests load it into in-process
pytester runs after the suite has imported it.

The owner's rule (2026-11-15): a test that draws from a seed runs a fresh random seed every run,
then every seed that once failed it, parametrized, so a fix can't quietly regress and a new
failure is caught with its seed in hand. This module is the one way a test does that, in the
engine's tests and every member's (bugs/2026-12-16-driver-comparison-compared-two-different-games.md
replaced the copies each suite kept, and the seeds tests drew by hand)::

    @pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
    def test_something(seed_case, request):
        seed = regressed_seeds.resolve_seed(
            seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
        )

``seed_cases`` gives the cases: ``random``, then each saved seed. ``resolve_seed`` turns a case
into the seed and records it on the running test, and this plugin (the root conftest loads it)
adds the seed and where to save it (``saved_in``) to the test's report when the test fails, by
an assertion or any exception. A suite that keeps its saved seeds in files
(``<directory>/<test>.json``: ``{"<vector>": [seed, ...]}``) uses
``SeedFixtures(directory=...)``, which names the file as the place to save.

A fresh seed comes from the system in a plain run, so it differs from run to run. In a driver
comparison every run of a test must play the same game, or the comparison compares two different
games (417 frames against 402: the bug record above). So a comparison draws one key
(``fresh_seed_key``) and gives it to every one of its runs: as ``--fresh-seed-key KEY`` on the
command line (``nox -s compare-drivers``, on the machine and in the Linux container), or in the
environment as GLITCHYGAMES_FRESH_SEED_KEY (a local run's comparison, tests/driver_comparison.py:
its dummy side's xdist workers, its native run and the re-runs that save images inherit it). With
a key, a test's fresh seed is derived from the key and the test's node id alone
(``frame_fingerprints.SeededDraws``), so it is the same in every run of that comparison, whatever
the worker, the test order or the machine, and a new comparison draws a new key, so new games. The
option wins over the variable. A saved seed is used as it is: its game never changes.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames.testing.frame_fingerprints import SeededDraws

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable


# The case drawn fresh at every run (a stable id, so parallel workers and a split CI job's
# machines collect the same tests)
FRESH_CASE: Final = 'random'
# The bits of a fresh seed unless a test asks for others (the engine's master seed takes 64)
DEFAULT_SEED_BITS: Final = 31
# The vector of a test with one
DEFAULT_VECTOR: Final = 'default'
# What makes a run's fresh seeds repeatable: the option, or the variable a run's children inherit
FRESH_SEED_KEY_OPTION: Final = '--fresh-seed-key'
FRESH_SEED_KEY_VARIABLE: Final = 'GLITCHYGAMES_FRESH_SEED_KEY'
# Where resolve_seed keeps a running test's seed on its node
SEED_ATTRIBUTE: Final = 'regressed_seed'
# The failed report's section
REPORT_SECTION: Final = 'regressed seed'


class ResolvedSeed(BaseModel):
    """A running test's seed, and where to save it should the test fail."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    seed: int
    saved_in: str


def seed_cases(*, saved: Iterable[int] = ()) -> list[str | int]:
    """Return a test's seed cases: a fresh one, then every saved seed.

    A test that tries several fresh seeds a run parametrizes ``FRESH_CASE`` itself, each with an
    id of its own (``random 1``): a fresh seed depends on the test's node id.

    Args:
        saved: The seeds that once failed the test (or this vector of it), oldest first.

    Returns:
        ``random``, then the saved seeds (pytest names each case by its value).

    """
    return [FRESH_CASE, *saved]


def saved_seeds(*, directory: Path, test: str, vector: str = DEFAULT_VECTOR) -> list[int]:
    """Return the seeds that once failed a test vector, from the suite's fixture files.

    Args:
        directory: The suite's fixture folder (``fixtures/regressed_seeds``).
        test: The test's fixture name.
        vector: The test vector (``players-4``, or ``default`` for a test with one).

    Returns:
        The seeds, oldest first (none without a fixture file: the first failure makes it).

    """
    path = directory / f'{test}.json'
    if not path.exists():
        return []
    seeds: dict[str, list[int]] = json.loads(path.read_text(encoding='utf-8'))
    return list(seeds.get(vector, []))


def fixture_location(*, directory: Path, test: str, vector: str = DEFAULT_VECTOR) -> str:
    """Return where a failing seed of a test vector is saved, for the report.

    Returns:
        ``under "<vector>" in <folder>/<test>.json``.

    """
    return f'under "{vector}" in {directory.name}/{test}.json'


def fresh_seed_key(config: pytest.Config) -> str | None:
    """Return the key that makes this run's fresh seeds repeatable, if any.

    Args:
        config: The run's configuration.

    Returns:
        ``--fresh-seed-key``, else GLITCHYGAMES_FRESH_SEED_KEY, else None (a plain run).

    """
    # None where the plugin is not loaded (a pytester project of its own)
    key: str | None = config.getoption(FRESH_SEED_KEY_OPTION, default=None)
    return key or os.environ.get(FRESH_SEED_KEY_VARIABLE) or None


def fresh_seed(*, node: pytest.Item, bits: int = DEFAULT_SEED_BITS) -> int:
    """Return a test's fresh seed: from the system, or from the run's key and the test.

    Args:
        node: The running test.
        bits: How many bits the seed has.

    Returns:
        A seed below ``2**bits``.

    """
    key = fresh_seed_key(node.config)
    if key is None:
        # From the system: it must differ from run to run
        return random.SystemRandom().getrandbits(bits)
    return SeededDraws(key=f'{key}:{node.nodeid}').randbits(bits)


def resolve_seed(
    case: str | int, *, node: pytest.Item, saved_in: str, bits: int = DEFAULT_SEED_BITS
) -> int:
    """Return a case's seed (a fresh one for ``random``, else the saved seed), recorded.

    Args:
        case: ``random`` or a saved seed.
        node: The running test (``request.node``): the seed is kept on it for the report.
        saved_in: Where a failing seed is saved (``fixture_location``, or a constant's name).
        bits: How many bits a fresh seed has.

    Returns:
        The seed.

    """
    seed = fresh_seed(node=node, bits=bits) if case == FRESH_CASE else int(case)
    setattr(node, SEED_ATTRIBUTE, ResolvedSeed(seed=seed, saved_in=saved_in))
    return seed


def recorded_seed(node: pytest.Item) -> int | None:
    """Return the seed a running test resolved, if any.

    Returns:
        The seed, or None.

    """
    resolved: ResolvedSeed | None = getattr(node, SEED_ATTRIBUTE, None)
    return None if resolved is None else resolved.seed


def failure_note(*, seed: int, saved_in: str) -> str:
    """Return what to do with a failing seed: where it is saved.

    Returns:
        The note, for a report or an assertion message.

    """
    return f'seed {seed}: save it {saved_in}, and keep it once the fix is in'


def seed_report(node: pytest.Item) -> str | None:
    """Return what a failed seeded test reports: its seed and where to save it.

    Returns:
        The note, or None for a test that took no seed.

    """
    resolved: ResolvedSeed | None = getattr(node, SEED_ATTRIBUTE, None)
    if resolved is None:
        return None
    return failure_note(seed=resolved.seed, saved_in=resolved.saved_in)


class SeedFixtures(BaseModel):
    """A suite's saved seeds kept in files: ``<directory>/<test>.json``, ``{"<vector>": [...]}``.

    The cases, the seed and the failure note of a test vector, with the file named as the place
    to save a failing seed.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    directory: Path

    def saved(self, *, test: str, vector: str = DEFAULT_VECTOR) -> list[int]:
        """Return the seeds that once failed a test vector.

        Returns:
            The seeds, oldest first (none without a fixture file).

        """
        return saved_seeds(directory=self.directory, test=test, vector=vector)

    def cases(self, *, test: str, vector: str = DEFAULT_VECTOR) -> list[str | int]:
        """Return a test vector's seed cases: a fresh one, then every saved seed.

        Returns:
            ``random``, then the saved seeds.

        """
        return seed_cases(saved=self.saved(test=test, vector=vector))

    def location(self, *, test: str, vector: str = DEFAULT_VECTOR) -> str:
        """Return where a failing seed of a test vector is saved.

        Returns:
            The place, for a note.

        """
        return fixture_location(directory=self.directory, test=test, vector=vector)

    def resolve(
        self,
        case: str | int,
        *,
        node: pytest.Item,
        test: str,
        vector: str = DEFAULT_VECTOR,
        bits: int = DEFAULT_SEED_BITS,
    ) -> int:
        """Return a case's seed, recorded on the running test with this vector's file.

        Returns:
            The seed.

        """
        return resolve_seed(
            case, node=node, saved_in=self.location(test=test, vector=vector), bits=bits
        )

    def failure_note(self, *, seed: int, test: str, vector: str = DEFAULT_VECTOR) -> str:
        """Return a failing seed's note, naming this vector's file.

        Returns:
            The note, for an assertion message.

        """
        return failure_note(seed=seed, saved_in=self.location(test=test, vector=vector))


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--fresh-seed-key``.

    Args:
        parser: pytest's option parser.

    """
    parser.addoption(
        FRESH_SEED_KEY_OPTION,
        metavar='KEY',
        default=None,
        help=(
            "derive each seeded test's fresh seed from KEY and its node id (a driver "
            'comparison gives all its runs one key, so they play the same games)'
        ),
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Add a failed seeded test's seed, and where to save it, to its report.

    Returns:
        The report.

    Yields:
        To the report's making.

    """
    report = yield
    note = seed_report(item)
    if report.failed and note is not None:
        report.sections.append((REPORT_SECTION, note))
    del call
    return report
