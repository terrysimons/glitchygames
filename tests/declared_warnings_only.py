"""The warning guard for one test file that opts in: the ``declared_warnings_only`` fixture.

A folder turns the guard on with an autouse fixture in its conftest (glitchygames.testing.
expected_logs). A conftest at the top of ``tests/`` would turn it on for every folder below, so a
file there opts in for itself::

    pytestmark = pytest.mark.usefixtures('declared_warnings_only')

A plugin of its own, loaded after glitchygames.testing.expected_logs (the root conftest's
``pytest_plugins``), so that plugin is registered, and its asserts rewritten, before this
imports it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from glitchygames.testing import expected_logs

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture
def declared_warnings_only(request: pytest.FixtureRequest) -> Generator[None]:
    """Fail the test if it logs a WARNING-or-above record it did not declare.

    Yields:
        None: While the test runs.

    """
    yield from expected_logs.only_declared_warnings(request.node)
