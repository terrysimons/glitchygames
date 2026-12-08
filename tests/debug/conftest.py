"""Fixtures shared by the debug overlay tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from glitchygames.testing import expected_logs
from tests.front_end_probe_warm import front_end_probe_is_warm

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture(autouse=True)
def every_warning_is_expected(request: pytest.FixtureRequest) -> Generator[None]:
    """Fail a test that logs a WARNING-or-above record it did not declare.

    The rules are in glitchygames.testing.expected_logs. First in this file, so it is set up
    before, and torn down after, the fixtures a test asks for: their records count too.
    """
    yield from expected_logs.only_declared_warnings(request.node)


# Imported so pytest registers the autouse fixture for this folder.
__all__ = ['every_warning_is_expected', 'front_end_probe_is_warm']
