"""Tests for scripts/supply_chain_tools.py: development runs the syft and grype CircleCI pins.

The release tarballs are built here the way anchore's are (a gzip tar holding the executable);
only the download itself is replaced (``httpx2.get``: the network). The configuration is a small
CircleCI parameter block shaped like .circleci/continue_config.yml's, and the real one is read
too, so the pins the script installs are the pins CI installs.
"""

from __future__ import annotations

import hashlib
import io
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING

import httpx2
import pytest
from scripts import supply_chain_tools

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHA256_HEX_LENGTH = 64
EXECUTABLE_CONTENT = b'#!/bin/sh\necho pinned\n'


def release_tarball(*, tool: str) -> bytes:
    """Build a release tarball: a gzip tar holding the tool's executable, as anchore ships.

    Returns:
        The tarball's bytes.

    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as release:
        member = tarfile.TarInfo(name=tool)
        member.size = len(EXECUTABLE_CONTENT)
        release.addfile(member, io.BytesIO(EXECUTABLE_CONTENT))
        license_member = tarfile.TarInfo(name='LICENSE')
        license_member.size = 1
        release.addfile(license_member, io.BytesIO(b'x'))
    return buffer.getvalue()


def write_configuration(*, path: Path, tool: str, tarball: bytes, hash_override: str = '') -> Path:
    """Write a CircleCI parameter block pinning one tool, hashed for ``tarball`` on every platform.

    Returns:
        The configuration's path.

    """
    sha256 = hash_override or hashlib.sha256(tarball).hexdigest()
    upper = tool.upper()
    lines = ['parameters:', f'  {upper}_VERSION:', '    type: string', '    default: "2.3.4"']
    for operating_system in ('LINUX', 'DARWIN'):
        for architecture in ('AMD64', 'ARM64'):
            lines += [
                f'  {upper}_{operating_system}_{architecture}_SHA256:',
                '    type: string',
                f'    default: "{sha256}"',
            ]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path


def serve(*, mocker: MockerFixture, content: bytes):
    """Replace the download with an answer of ``content``.

    Returns:
        The patched ``httpx2.get``.

    """
    response = mocker.Mock(content=content)
    response.raise_for_status.return_value = None
    return mocker.patch.object(httpx2, 'get', return_value=response)


def test_the_pins_are_read_from_circleci_configuration_not_copied():
    """The versions and every hash come from the pipeline parameters CircleCI installs from."""
    for tool in supply_chain_tools.SUPPLY_CHAIN_TOOLS:
        version = supply_chain_tools.pinned_version(tool=tool)
        assert version in (PROJECT_ROOT / '.circleci' / 'continue_config.yml').read_text(
            encoding='utf-8'
        )
        for operating_system in ('LINUX', 'DARWIN'):
            for architecture in ('AMD64', 'ARM64'):
                name = f'{tool.upper()}_{operating_system}_{architecture}_SHA256'
                assert (
                    len(supply_chain_tools.pipeline_parameter_default(name=name))
                    == SHA256_HEX_LENGTH
                )


def test_a_missing_parameter_is_an_error_naming_it(tmp_path):
    """A configuration without the parameter says which one."""
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=b'x')

    with pytest.raises(supply_chain_tools.SupplyChainToolError, match='GRYPE_VERSION'):
        supply_chain_tools.pinned_version(tool='grype', configuration_path=configuration)


@pytest.mark.parametrize(
    ('system', 'machine', 'expected'),
    [
        ('darwin', 'arm64', ('darwin', 'arm64')),
        ('darwin', 'x86_64', ('darwin', 'amd64')),
        ('linux', 'aarch64', ('linux', 'arm64')),
        ('linux', 'AMD64', ('linux', 'amd64')),
    ],
)
def test_the_release_platform_uses_the_names_of_the_release_tarballs(system, machine, expected):
    """Go's operating system and architecture names, from this machine's."""
    assert supply_chain_tools.release_platform(system=system, machine=machine) == expected


@pytest.mark.parametrize(('system', 'machine'), [('win32', 'AMD64'), ('darwin', 'ppc')])
def test_a_platform_without_a_pinned_release_is_refused(system, machine):
    """No hash is pinned for it, so nothing is downloaded."""
    with pytest.raises(supply_chain_tools.SupplyChainToolError, match='No pinned syft or grype'):
        supply_chain_tools.release_platform(system=system, machine=machine)


def test_the_tool_lives_under_the_engines_cache_folder_by_name_and_version(tmp_path):
    """<cache>/tools/<tool>/<version>, the layout the coordinator's manual install used."""
    assert (
        supply_chain_tools.tool_directory(tool='syft', version='1.57.1', cache_root=tmp_path)
        == tmp_path / 'tools' / 'syft' / '1.57.1'
    )


def test_the_default_cache_is_the_engines_platform_cache_folder():
    """The same root as the sound cache and fonts: glitchygames.state.paths."""
    from glitchygames.state.paths import CACHE_APP_NAME, get_cache_directory

    assert supply_chain_tools.tool_directory(tool='syft', version='1.57.1') == (
        get_cache_directory(CACHE_APP_NAME) / 'tools' / 'syft' / '1.57.1'
    )


def test_the_release_url_is_the_github_release_asset():
    """The address CircleCI's install step builds, for the platform's tarball."""
    assert supply_chain_tools.release_url(
        tool='syft', version='1.57.1', operating_system='darwin', architecture='arm64'
    ) == (
        'https://github.com/anchore/syft/releases/download/v1.57.1/syft_1.57.1_darwin_arm64.tar.gz'
    )


def test_install_downloads_checks_and_extracts_only_the_executable(tmp_path, mocker):
    """The pinned tarball is downloaded, hash-checked and its executable installed, runnable."""
    tarball = release_tarball(tool='syft')
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=tarball)
    download = serve(mocker=mocker, content=tarball)

    directory = supply_chain_tools.install_tool(
        tool='syft',
        configuration_path=configuration,
        cache_root=tmp_path / 'cache',
        system='darwin',
        machine='arm64',
    )

    assert directory == tmp_path / 'cache' / 'tools' / 'syft' / '2.3.4'
    assert (directory / 'syft').read_bytes() == EXECUTABLE_CONTENT
    # Only the executable, and no staging folder left behind
    assert [entry.name for entry in directory.iterdir()] == ['syft']
    assert download.call_args.args == (
        'https://github.com/anchore/syft/releases/download/v2.3.4/syft_2.3.4_darwin_arm64.tar.gz',
    )


@pytest.mark.skipif(sys.platform == 'win32', reason='Windows files have no executable bit')
def test_the_installed_tool_is_executable(tmp_path, mocker):
    """The installed tool can be run: its execute bits are set."""
    tarball = release_tarball(tool='syft')
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=tarball)
    serve(mocker=mocker, content=tarball)

    directory = supply_chain_tools.install_tool(
        tool='syft',
        configuration_path=configuration,
        cache_root=tmp_path / 'cache',
        system='darwin',
        machine='arm64',
    )

    assert (directory / 'syft').stat().st_mode & 0o111


def test_install_refuses_a_tarball_that_is_not_the_pinned_one_and_extracts_nothing(
    tmp_path, mocker
):
    """A hash mismatch fails before extraction: no executable, no folder content."""
    tarball = release_tarball(tool='syft')
    configuration = write_configuration(
        path=tmp_path / 'config.yml', tool='syft', tarball=tarball, hash_override='0' * 64
    )
    serve(mocker=mocker, content=tarball)

    with pytest.raises(supply_chain_tools.SupplyChainToolError, match=r'not the 0{64} pinned'):
        supply_chain_tools.install_tool(
            tool='syft',
            configuration_path=configuration,
            cache_root=tmp_path / 'cache',
            system='darwin',
            machine='arm64',
        )

    assert not (tmp_path / 'cache').exists()


def test_install_reports_a_failed_download(tmp_path, mocker):
    """A network failure is a refusal naming the address, not a traceback."""
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=b'x')
    mocker.patch.object(httpx2, 'get', side_effect=httpx2.ConnectError('offline'))

    with pytest.raises(supply_chain_tools.SupplyChainToolError, match=r'syft_2\.3\.4_darwin_arm64'):
        supply_chain_tools.install_tool(
            tool='syft',
            configuration_path=configuration,
            cache_root=tmp_path / 'cache',
            system='darwin',
            machine='arm64',
        )


def test_an_installed_tool_is_not_downloaded_again(tmp_path, mocker):
    """The second entry into the directory is instant: nothing is fetched."""
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=b'x')
    installed = tmp_path / 'cache' / 'tools' / 'syft' / '2.3.4'
    installed.mkdir(parents=True)
    (installed / 'syft').write_bytes(b'already here')
    download = serve(mocker=mocker, content=b'')

    directory = supply_chain_tools.install_tool(
        tool='syft', configuration_path=configuration, cache_root=tmp_path / 'cache'
    )

    assert directory == installed
    download.assert_not_called()


def test_a_tarball_without_the_executable_is_refused(tmp_path, mocker):
    """A release that holds no such file fails, not a half install."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as release:
        directory_member = tarfile.TarInfo(name='syft')
        directory_member.type = tarfile.DIRTYPE
        release.addfile(directory_member)
    tarball = buffer.getvalue()
    configuration = write_configuration(path=tmp_path / 'config.yml', tool='syft', tarball=tarball)
    serve(mocker=mocker, content=tarball)

    with pytest.raises(supply_chain_tools.SupplyChainToolError, match='no regular file'):
        supply_chain_tools.install_tool(
            tool='syft',
            configuration_path=configuration,
            cache_root=tmp_path / 'cache',
            system='linux',
            machine='x86_64',
        )

    assert not (tmp_path / 'cache' / 'tools' / 'syft' / '2.3.4' / 'syft').exists()


def test_the_reported_version_is_read_from_the_version_line():
    """What `syft version` prints, a real shape: the Version line among others."""
    output = 'Application:   syft\nVersion:       1.57.1\nBuildDate:     2026-12-01T00:00:00Z\n'

    assert supply_chain_tools.reported_version(version_output=output) == '1.57.1'
    assert supply_chain_tools.reported_version(version_output='nothing useful') is None


def test_main_prints_the_pinned_version(capsys):
    """`pinned TOOL` prints CircleCI's version: the nox session's source of the pin."""
    status = supply_chain_tools.main(['pinned', 'syft'])

    assert status == 0
    assert capsys.readouterr().out == f'{supply_chain_tools.pinned_version(tool="syft")}\n'


def test_main_install_prints_each_tools_folder(tmp_path, mocker, capsys):
    """`install` prints one folder per tool, for .envrc's PATH_add."""
    mocker.patch.object(
        supply_chain_tools,
        'install_tool',
        side_effect=lambda *, tool: tmp_path / tool,
    )

    status = supply_chain_tools.main(['install'])

    assert status == 0
    assert capsys.readouterr().out == f'{tmp_path / "syft"}\n{tmp_path / "grype"}\n'


def test_main_install_fails_with_the_reason_on_standard_error(mocker, capsys):
    """A refused install exits non-zero, saying why, and prints no folder."""
    mocker.patch.object(
        supply_chain_tools,
        'install_tool',
        side_effect=supply_chain_tools.SupplyChainToolError('hash mismatch'),
    )

    status = supply_chain_tools.main(['install'])

    assert status == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert 'hash mismatch' in captured.err


def test_envrc_installs_the_pinned_tools_and_no_longer_asks_homebrew_for_them():
    """The .envrc puts the pinned folders on PATH; brew installs PulseAudio only."""
    envrc = (PROJECT_ROOT / '.envrc').read_text(encoding='utf-8')

    assert 'python -m scripts.supply_chain_tools install' in envrc
    assert 'PATH_add' in envrc
    assert 'brew install "$supply_chain_tool"' not in envrc
    assert [line.strip() for line in envrc.splitlines() if 'brew install' in line] == [
        'brew install pulseaudio'
    ]
