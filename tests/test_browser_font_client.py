"""The page's font download client installer (browser/browser_font_client.py), on the desktop.

The module runs only in Pyodide, where micropip installs packages. These tests load it with a
stand-in micropip built from micropip's contract: ``await micropip.install(requirements,
deps=...)`` installs each requirement (a wheel's URL here) and raises when one cannot be
fetched or installed. The real install was checked in Chrome (the Task 17 report).
"""

from __future__ import annotations

import asyncio
import importlib.util
import types
from typing import TYPE_CHECKING

import pytest

from glitchygames.fonts.download_client import (
    download_client_ready,
    install_download_client_installer,
)
from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER_FONT_CLIENT_PATH = PROJECT_ROOT / 'browser' / 'browser_font_client.py'
WHEEL_NAMES = ('httpx2-2.16.2-py3-none-any.whl', 'idna-3.20-py3-none-any.whl')


class StandInMicropip(types.ModuleType):
    """micropip as far as the installer uses it: ``install``, awaited, counted."""

    def __init__(self, *, error: Exception | None = None) -> None:
        """Install everything, or raise ``error`` from each install."""
        super().__init__('micropip')
        self.error = error
        self.installs: list[tuple[list[str], bool]] = []

    async def install(self, requirements: list[str], *, deps: bool = True) -> None:
        """Note the install, then raise the scripted error when there is one."""
        self.installs.append((list(requirements), deps))
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error


def load_browser_font_client(
    *, mocker: MockerFixture, micropip: StandInMicropip
) -> types.ModuleType:
    """Load browser/browser_font_client.py with micropip stood in for.

    Returns:
        The module.
    """
    mocker.patch.dict('sys.modules', {'micropip': micropip})
    specification = importlib.util.spec_from_file_location(
        'browser_font_client', BROWSER_FONT_CLIENT_PATH
    )
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@pytest.fixture
def no_installer_after() -> Iterator[None]:
    """Remove the page's installer after the test (the desktop's way).

    Yields:
        None.
    """
    yield
    install_download_client_installer(installer=None)


def test_the_wheels_are_installed_from_the_page_without_asking_an_index(mocker: MockerFixture):
    """Each wheel from wheels/ beside the page, and no dependency looked up (deps=False)."""
    micropip = StandInMicropip()
    client = load_browser_font_client(mocker=mocker, micropip=micropip)
    install = client.installer_for(wheel_names=WHEEL_NAMES)

    assert asyncio.run(install()) is None
    assert micropip.installs == [([f'./wheels/{name}' for name in WHEEL_NAMES], False)]


def test_a_second_download_in_the_page_installs_nothing_again(mocker: MockerFixture):
    """Installed once per page: a later session's call answers at once."""
    micropip = StandInMicropip()
    install = load_browser_font_client(mocker=mocker, micropip=micropip).installer_for(
        wheel_names=WHEEL_NAMES
    )

    async def twice() -> tuple[str | None, str | None]:
        return await install(), await install()

    assert asyncio.run(twice()) == (None, None)
    assert len(micropip.installs) == 1


@pytest.mark.parametrize(
    'error',
    [OSError('Failed to fetch'), ValueError('not a wheel'), RuntimeError('install failed')],
    ids=['fetch', 'wheel', 'install'],
)
def test_a_wheel_that_cannot_be_installed_is_the_reason_and_a_later_try_installs_again(
    mocker: MockerFixture, error: Exception
):
    """The micropip failure is the reason the fonts are missing; the next try installs anew."""
    micropip = StandInMicropip(error=error)
    install = load_browser_font_client(mocker=mocker, micropip=micropip).installer_for(
        wheel_names=WHEEL_NAMES
    )

    reason = asyncio.run(install())

    assert reason is not None
    assert 'font download client' in reason
    assert str(error) in reason
    micropip.error = None
    assert asyncio.run(install()) is None
    assert len(micropip.installs) == 2


def test_a_page_built_without_client_wheels_says_so_and_installs_nothing(mocker: MockerFixture):
    """A bundle built before the client shipped names no wheels: the reason says so."""
    micropip = StandInMicropip()
    install = load_browser_font_client(mocker=mocker, micropip=micropip).installer_for(
        wheel_names=()
    )

    reason = asyncio.run(install())

    assert reason is not None
    assert 'no font download client' in reason
    assert micropip.installs == []


@pytest.mark.usefixtures('no_installer_after')
def test_boot_config_s_wheels_become_the_engine_s_installer(mocker: MockerFixture):
    """boot.py's one call: the engine's download_client_ready then installs those wheels."""
    micropip = StandInMicropip()
    client = load_browser_font_client(mocker=mocker, micropip=micropip)

    client.install_from_boot_config(config={'font_download_wheels': list(WHEEL_NAMES)})

    assert asyncio.run(download_client_ready()) is None
    assert micropip.installs == [([f'./wheels/{name}' for name in WHEEL_NAMES], False)]


@pytest.mark.usefixtures('no_installer_after')
def test_a_boot_config_without_wheels_installs_an_installer_that_says_so(mocker: MockerFixture):
    """An older boot_config.json (no wheels named) still gives a reason, never a crash."""
    micropip = StandInMicropip()
    client = load_browser_font_client(mocker=mocker, micropip=micropip)

    client.install_from_boot_config(config={})

    reason = asyncio.run(download_client_ready())
    assert reason is not None
    assert 'no font download client' in reason


def test_loading_the_module_installs_nothing(mocker: MockerFixture):
    """Imported by boot.py when the page loads: nothing is installed until Download."""
    micropip = StandInMicropip()

    load_browser_font_client(mocker=mocker, micropip=micropip)

    assert micropip.installs == []
