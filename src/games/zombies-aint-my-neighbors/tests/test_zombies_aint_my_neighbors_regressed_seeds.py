"""The game's saved seeds parse, so every one of them runs (the owner's rule, 2026-11-15).

The helper that runs them, a fresh seed with each, and reports a failing seed is the engine's
(src/glitchygames/testing/regressed_seeds.py, tested in tests/testing/test_regressed_seeds.py);
the game keeps only its fixtures.
"""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE_DIRECTORY = Path(__file__).resolve().parent / 'fixtures' / 'regressed_seeds'


def test_every_saved_fixture_is_a_mapping_of_vectors_to_seeds():
    """The fixtures parse: each vector holds a list of whole numbers."""
    paths = sorted(FIXTURE_DIRECTORY.glob('*.json'))

    assert paths, FIXTURE_DIRECTORY
    for path in paths:
        seeds = json.loads(path.read_text(encoding='utf-8'))
        assert isinstance(seeds, dict), path
        for vector, values in seeds.items():
            assert all(isinstance(value, int) for value in values), (path, vector)
