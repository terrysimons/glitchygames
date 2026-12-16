"""Seeds that once failed a UI test, kept as fixtures and run with a fresh seed every time.

The owner's rule (2026-11-15), as the Zombies game keeps it
(src/games/zombies-aint-my-neighbors/tests/regressed_seeds.py; an engine test never reaches a
member's, so this is the engine's own, smaller one): a test takes ``seed`` from ``seed_cases``
(a fresh ``random`` case, then every saved seed), resolves it with ``resolve_seed`` (which records
it on the running test), and a failed report names the seed and where to save it
(``seed_report``, added by this directory's conftest). The fixtures are
``fixtures/regressed_seeds/<test>.json``: ``{"<vector>": [seed, ...]}``. A test with no fixture
file has no saved seeds: the first failure creates the file.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Final

FIXTURE_DIRECTORY: Final = Path(__file__).resolve().parent / 'fixtures' / 'regressed_seeds'
# The case drawn fresh at every run (a stable id, so parallel workers collect the same tests)
RANDOM_CASE: Final = 'random'
# Bounds only the fresh case's draw
SEED_LIMIT: Final = 2**31
# Where resolve_seed keeps a running test's seed on its node
SEED_ATTRIBUTE: Final = 'regressed_seed'


def saved_seeds(*, test: str, vector: str) -> list[int]:
    """Return the seeds that once failed a test vector (none without a fixture file).

    Returns:
        The seeds, oldest first.

    """
    path = FIXTURE_DIRECTORY / f'{test}.json'
    if not path.exists():
        return []
    seeds: dict[str, list[int]] = json.loads(path.read_text(encoding='utf-8'))
    return list(seeds.get(vector, []))


def seed_cases(*, test: str, vector: str) -> list[str | int]:
    """Return a test vector's seed cases: a fresh random one, then every saved seed.

    Returns:
        ``random``, then the saved seeds.

    """
    return [RANDOM_CASE, *saved_seeds(test=test, vector=vector)]


def resolve_seed(case: str | int, *, node: Any, test: str, vector: str) -> int:
    """Return a case's seed (a fresh one for ``random``, else the saved seed), recorded on the node.

    Returns:
        The seed.

    """
    # A fresh seed comes from the system: it must differ from run to run
    seed = random.SystemRandom().randrange(SEED_LIMIT) if case == RANDOM_CASE else int(case)
    setattr(node, SEED_ATTRIBUTE, (seed, test, vector))
    return seed


def seed_report(node: Any) -> str | None:
    """Return what a failed seeded test reports: its seed and where to save it.

    Returns:
        The note, or None for a test that took no seed.

    """
    recorded = getattr(node, SEED_ATTRIBUTE, None)
    if recorded is None:
        return None
    seed, test, vector = recorded
    return (
        f'seed {seed}: save it under "{vector}" in '
        f'{FIXTURE_DIRECTORY.name}/{test}.json, and keep it once the fix is in'
    )
