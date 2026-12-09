"""The page's font download client installer (browser/browser_font_client.py), on the desktop.

The module runs only in Pyodide, where micropip installs packages. These tests load it with a
stand-in micropip built from micropip's contract: ``await micropip.install(requirements,
deps=...)`` installs each requirement (a wheel's URL here) and raises when one cannot be
fetched or installed. The real install was checked in Chrome (the Task 17 report).

What a failed install raises was measured in Chrome with Pyodide 314.0.3's micropip 0.11.1 and
read in that micropip's source, dumped from the page (the Task 17 report, fix round 2):
``FAILED_INSTALLS`` holds one stand-in of each, named and based as the page's classes are
(``micropip.metadata.UnsupportedWheel`` and ``pyodide.ffi.JsException`` are Exception
subclasses there).
"""

from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import types
import zipfile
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
        # As an imported module has: pytest's failure report reads a traceback's modules' specs
        self.__spec__ = importlib.machinery.ModuleSpec('micropip', loader=None)
        self.error = error
        self.installs: list[tuple[list[str], bool]] = []

    async def install(self, requirements: list[str], *, deps: bool = True) -> None:
        """Note the install, then raise the scripted error when there is one."""
        self.installs.append((list(requirements), deps))
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error


class StandInUnsupportedWheelError(Exception):
    """Stands in for ``micropip.metadata.UnsupportedWheel`` (a zip with no .dist-info)."""


class StandInJsExceptionError(Exception):
    """Stands in for ``pyodide.ffi.JsException`` (Pyodide's unpack of a wheel failed)."""


def stand_in_module(name: str, **attributes: object) -> types.ModuleType:
    """Make a module holding the given attributes.

    Returns:
        The module.
    """
    module = types.ModuleType(name)
    module.__spec__ = importlib.machinery.ModuleSpec(name, loader=None)
    for attribute, value in attributes.items():
        setattr(module, attribute, value)
    return module


def load_browser_font_client(
    *,
    mocker: MockerFixture,
    micropip: StandInMicropip,
    page_modules: dict[str, types.ModuleType] | None = None,
) -> types.ModuleType:
    """Load browser/browser_font_client.py with micropip and Pyodide's ffi stood in for.

    Args:
        mocker: The test's mocker.
        micropip: The stand-in micropip.
        page_modules: The page's other modules the installer imports, in place of a page whose
            micropip.metadata has UnsupportedWheel and whose pyodide.ffi has JsException.

    Returns:
        The module.
    """
    if page_modules is None:
        page_modules = {
            'micropip.metadata': stand_in_module(
                'micropip.metadata', UnsupportedWheel=StandInUnsupportedWheelError
            ),
            'pyodide': stand_in_module('pyodide'),
            'pyodide.ffi': stand_in_module('pyodide.ffi', JsException=StandInJsExceptionError),
        }
    mocker.patch.dict('sys.modules', {'micropip': micropip, **page_modules})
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


# Each failure micropip.install raised, or by its source raises, for a wheel URL, as it said it
FAILED_INSTALLS = {
    # Measured: a 404 (micropip opens the error page's body as the wheel) and corrupt bytes
    'missing or corrupt wheel': zipfile.BadZipFile('File is not a zip file'),
    # Measured: a zip with no .dist-info
    'not a wheel': StandInUnsupportedWheelError(
        ".dist-info directory not found in wheel 'notawheel'"
    ),
    # Measured: a member that fails its CRC when Pyodide unpacks the wheel
    'unpack failed': StandInJsExceptionError(
        "zipfile.BadZipFile: Bad CRC-32 for file 'idna/idnadata.py'"
    ),
    # Measured: an origin that cannot be reached (micropip wraps the fetch's OSError)
    'fetch failed': ValueError("Can't fetch wheel from 'http://127.0.0.1:9/x.whl'."),
    # Source: a fetch's OSError for a file: or emfs: URL or the two CDN hosts, unwrapped
    'fetch failed unwrapped': OSError('Failed to fetch'),
    # Source: a checksum mismatch, or micropip's internal errors
    'checksum': RuntimeError('Invalid checksum: expected a, got b'),
    # Source: a URL whose scheme micropip cannot download from
    'unsupported scheme': TypeError("Cannot download from a non-remote location: 'x.whl'"),
}


@pytest.mark.parametrize('error', list(FAILED_INSTALLS.values()), ids=list(FAILED_INSTALLS))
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


@pytest.mark.parametrize(
    'page_modules',
    [
        pytest.param(
            {
                'pyodide': stand_in_module('pyodide'),
                'pyodide.ffi': stand_in_module('pyodide.ffi', JsException=StandInJsExceptionError),
            },
            id='micropip without metadata',
        ),
        pytest.param(
            {
                'micropip.metadata': stand_in_module(
                    'micropip.metadata', UnsupportedWheel=StandInUnsupportedWheelError
                ),
                'pyodide': stand_in_module('pyodide'),
                'pyodide.ffi': stand_in_module('pyodide.ffi'),
            },
            id='pyodide.ffi without JsException',
        ),
    ],
)
def test_a_page_whose_install_failures_cannot_be_named_gives_a_reason_and_installs_nothing(
    mocker: MockerFixture, page_modules: dict[str, types.ModuleType]
):
    """Re-review R3: a Pyodide that moved those classes reaches the error screen, never a crash."""
    micropip = StandInMicropip()
    install = load_browser_font_client(
        mocker=mocker, micropip=micropip, page_modules=page_modules
    ).installer_for(wheel_names=WHEEL_NAMES)

    reason = asyncio.run(install())

    assert reason is not None
    assert 'font download client could not be installed' in reason
    assert micropip.installs == []


def test_an_error_micropip_never_raises_for_an_install_is_not_hidden(mocker: MockerFixture):
    """Only micropip's failures become a reason: any other error is a bug, raised as it is."""
    micropip = StandInMicropip(error=KeyError('a bug'))
    install = load_browser_font_client(mocker=mocker, micropip=micropip).installer_for(
        wheel_names=WHEEL_NAMES
    )

    with pytest.raises(KeyError, match='a bug'):
        asyncio.run(install())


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
