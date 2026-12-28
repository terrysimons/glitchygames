"""Install and check the syft and grype versions CircleCI pins, for development.

syft writes docs/sbom.cyclonedx.json and names itself in the SBOM's ``metadata.tools``; a
different syft writes a different SBOM, and ``tests/test_ci_config.py`` fails. Homebrew installs
its newest syft, which drifts from CI's pin with every release (syft 1.58.0 against the pinned
1.57.1, the owner, 2026-12-27: "Pin local to CI"). So development uses CI's pins:

- The one source of the versions and the SHA-256 of every release tarball is
  ``.circleci/continue_config.yml``'s pipeline parameters (``SYFT_VERSION``,
  ``SYFT_DARWIN_ARM64_SHA256``, ...); this module reads them, never a copy.
- ``install`` downloads the release tarball of the pinned version into
  ``<platform cache>/glitchygames/tools/<tool>/<version>/`` (the engine's cache folder,
  ``glitchygames.state.paths.get_cache_directory``, so ``~/Library/Caches/glitchygames`` on macOS),
  checks the pinned SHA-256 before extracting anything, and prints the folder. ``.envrc`` adds it
  to ``PATH``, ahead of any Homebrew copy.
- ``nox -s security-scan`` asks ``pinned`` (and ``reported_version`` reads the tool's own
  answer) before it writes the SBOM, and refuses when a tool is not the pinned version.

Usage:
    python -m scripts.supply_chain_tools install        # print each tool's folder
    python -m scripts.supply_chain_tools pinned syft    # print the pinned version
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import re
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

import httpx2

from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

if TYPE_CHECKING:
    from collections.abc import Sequence

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
CIRCLECI_CONFIG_PATH: Final[Path] = PROJECT_ROOT / '.circleci' / 'continue_config.yml'
SUPPLY_CHAIN_TOOLS: Final[tuple[str, ...]] = ('syft', 'grype')
TOOLS_FOLDER: Final[str] = 'tools'
DOWNLOAD_TIMEOUT_SECONDS: Final[float] = 120.0
# Release tarball names use Go's names for the operating system and the architecture
OPERATING_SYSTEMS: Final[dict[str, str]] = {'darwin': 'darwin', 'linux': 'linux'}
ARCHITECTURES: Final[dict[str, str]] = {
    'arm64': 'arm64',
    'aarch64': 'arm64',
    'x86_64': 'amd64',
    'amd64': 'amd64',
}


class SupplyChainToolError(Exception):
    """A pinned tool cannot be found, installed or verified."""


def pipeline_parameter_default(
    *, name: str, configuration_path: Path = CIRCLECI_CONFIG_PATH
) -> str:
    """Read a string pipeline parameter's default from CircleCI's configuration.

    Args:
        name: The parameter, e.g. ``SYFT_VERSION``.
        configuration_path: The CircleCI configuration to read.

    Returns:
        Its default, without quotes.

    Raises:
        SupplyChainToolError: The configuration has no such string parameter.

    """
    configuration = configuration_path.read_text(encoding='utf-8')
    match = re.search(
        rf'^  {name}:\n    type: string\n    default: "(?P<default>[^"]+)"$',
        configuration,
        flags=re.MULTILINE,
    )
    if match is None:
        message = f'{configuration_path} has no string parameter {name}'
        raise SupplyChainToolError(message)
    return match['default']


def pinned_version(*, tool: str, configuration_path: Path = CIRCLECI_CONFIG_PATH) -> str:
    """Return the version CircleCI pins for a tool.

    Args:
        tool: ``syft`` or ``grype``.
        configuration_path: The CircleCI configuration to read.

    Returns:
        The pinned version, e.g. ``1.57.1``.

    """
    return pipeline_parameter_default(
        name=f'{tool.upper()}_VERSION', configuration_path=configuration_path
    )


def release_platform(*, system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    """Name this machine's release tarball platform.

    Args:
        system: ``sys.platform`` by default.
        machine: ``platform.machine()`` by default.

    Returns:
        The operating system and architecture as the release names them, e.g.
        ``('darwin', 'arm64')``.

    Raises:
        SupplyChainToolError: No pinned release exists for this machine.

    """
    system = sys.platform if system is None else system
    machine = platform.machine().lower() if machine is None else machine.lower()
    operating_system = OPERATING_SYSTEMS.get('linux' if system.startswith('linux') else system)
    architecture = ARCHITECTURES.get(machine)
    if operating_system is None or architecture is None:
        message = (
            f'No pinned syft or grype release for {system} {machine}: install the versions '
            f'in {CIRCLECI_CONFIG_PATH} yourself (https://github.com/anchore/syft#installation)'
        )
        raise SupplyChainToolError(message)
    return operating_system, architecture


def tool_directory(*, tool: str, version: str, cache_root: Path | None = None) -> Path:
    """Name the folder one version of a tool is installed in.

    Args:
        tool: ``syft`` or ``grype``.
        version: The pinned version.
        cache_root: The engine's cache folder; the platform's by default.

    Returns:
        ``<cache root>/tools/<tool>/<version>``.

    """
    root = get_cache_directory(CACHE_APP_NAME) if cache_root is None else cache_root
    return root / TOOLS_FOLDER / tool / version


def release_url(*, tool: str, version: str, operating_system: str, architecture: str) -> str:
    """Name a release tarball's download address.

    Returns:
        The GitHub release asset's URL.

    """
    archive = f'{tool}_{version}_{operating_system}_{architecture}.tar.gz'
    return f'https://github.com/anchore/{tool}/releases/download/v{version}/{archive}'


def install_tool(
    *,
    tool: str,
    configuration_path: Path = CIRCLECI_CONFIG_PATH,
    cache_root: Path | None = None,
    system: str | None = None,
    machine: str | None = None,
) -> Path:
    """Install a tool at its pinned version unless it is there, and name its folder.

    The tarball is checked against the pinned SHA-256 before anything is extracted.

    Args:
        tool: ``syft`` or ``grype``.
        configuration_path: The CircleCI configuration holding the pins.
        cache_root: The engine's cache folder; the platform's by default.
        system: Override ``sys.platform`` (tests).
        machine: Override ``platform.machine()`` (tests).

    Returns:
        The folder holding the tool's executable.

    Raises:
        SupplyChainToolError: The download's SHA-256 is not the pinned one, or it failed.

    """
    version = pinned_version(tool=tool, configuration_path=configuration_path)
    directory = tool_directory(tool=tool, version=version, cache_root=cache_root)
    if (directory / tool).is_file():
        return directory
    operating_system, architecture = release_platform(system=system, machine=machine)
    expected_sha256 = pipeline_parameter_default(
        name=f'{tool.upper()}_{operating_system.upper()}_{architecture.upper()}_SHA256',
        configuration_path=configuration_path,
    )
    url = release_url(
        tool=tool, version=version, operating_system=operating_system, architecture=architecture
    )
    try:
        response = httpx2.get(url, follow_redirects=True, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        response.raise_for_status()
    except httpx2.HTTPError as error:
        message = f'Downloading {url} failed: {error}'
        raise SupplyChainToolError(message) from error
    actual_sha256 = hashlib.sha256(response.content).hexdigest()
    if actual_sha256 != expected_sha256:
        message = (
            f'{url} has SHA-256 {actual_sha256}, not the {expected_sha256} pinned in '
            f'{configuration_path}: nothing was extracted'
        )
        raise SupplyChainToolError(message)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        archive = Path(staging) / 'release.tar.gz'
        archive.write_bytes(response.content)
        with tarfile.open(archive) as release:
            member = release.getmember(tool)
            if not member.isfile():
                message = f'{url} holds no regular file named {tool}'
                raise SupplyChainToolError(message)
            member.mode = 0o755
            release.extract(member, path=staging, filter='data')
        # Moved into place last, so a folder holding the tool always holds the whole tool
        (Path(staging) / tool).replace(directory / tool)
    return directory


def reported_version(*, version_output: str) -> str | None:
    """Read the version from what ``syft version`` or ``grype version`` prints.

    Args:
        version_output: The tool's standard output.

    Returns:
        The version on its ``Version:`` line, or None when there is none.

    """
    match = re.search(r'^Version:\s+(\S+)$', version_output, flags=re.MULTILINE)
    return match[1] if match else None


def main(arguments: Sequence[str] | None = None) -> int:
    """Run ``install`` or ``pinned``.

    Args:
        arguments: The command line after the program name; ``sys.argv`` by default.

    Returns:
        The exit status: 0 done, 1 refused.

    """
    parser = argparse.ArgumentParser(description="Install and name CircleCI's syft and grype.")
    subcommands = parser.add_subparsers(dest='command', required=True)
    subcommands.add_parser('install', help='install both pinned tools; print their folders')
    pinned_parser = subcommands.add_parser('pinned', help="print one tool's pinned version")
    pinned_parser.add_argument('tool', choices=SUPPLY_CHAIN_TOOLS)
    options = parser.parse_args(arguments)
    try:
        if options.command == 'pinned':
            sys.stdout.write(f'{pinned_version(tool=options.tool)}\n')
            return 0
        directories = [install_tool(tool=tool) for tool in SUPPLY_CHAIN_TOOLS]
    except SupplyChainToolError as error:
        sys.stderr.write(f'{error}\n')
        return 1
    # One line per folder: each tool has its own (tools/<tool>/<version>)
    sys.stdout.write('\n'.join(str(directory) for directory in directories) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
