"""Which font hosts a browser page can read (glitchygames/fonts/browser_hosts.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from glitchygames.fonts.browser_hosts import (
    BROWSER_UNREADABLE_HOSTS,
    face_unreadable_in_the_browser,
    unreadable_host_reason,
    url_host,
)
from glitchygames.fonts.catalog import (
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontLicense,
    FontSource,
    GithubSource,
    LicenseArtifact,
    UrlSource,
)
from glitchygames.fonts.resolver import FontRequest

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

GITLAB = UrlSource(kind='url', url='https://gitlab.com/example/face/-/raw/v1/Face.ttf')
RAW = UrlSource(kind='url', url='https://raw.githubusercontent.com/example/face/v1/Face.ttf')
RELEASE = GithubSource(kind='github', repository='example/face', tag='v1', asset='Face.ttf')
BUNDLED = BundledSource(kind='bundled', path='core/face/Face.ttf')
RELEASE_NOTICE = LicenseArtifact(
    kind='notice',
    origin='https://github.com/example/face/releases/download/v1/NOTICE',
    sha256='0' * 64,
    bytes=10,
)


def request_with(
    *, sources: tuple[FontSource, ...], artifacts: tuple[LicenseArtifact, ...] = ()
) -> FontRequest:
    """Make a request for a face with these file sources and fetched artifacts.

    Returns:
        The request.
    """
    file = FontFile(format='ttf', sha256='1' * 64, bytes=100, sources=sources)
    entry = FontEntry(
        id='face-regular',
        family='Face',
        designer='A Designer',
        description='A face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        required_artifacts=artifacts,
        files=(file,),
    )
    return FontRequest(
        catalog=FontCatalog(directory=Path('catalog'), fonts=(entry,)), entry=entry, file=file
    )


def test_a_urls_host_is_named_and_a_url_without_one_names_none():
    """A committed artifact's relative path has no host, so no host's rule."""
    assert url_host(url='https://cdn.jsdelivr.net/fontsource/x.ttf') == 'cdn.jsdelivr.net'
    assert not url_host(url='core/face/OFL.txt')


def test_only_an_unreadable_host_has_a_reason():
    """The reason is the measured one; a readable host has none."""
    assert unreadable_host_reason(url=GITLAB.url) == BROWSER_UNREADABLE_HOSTS['gitlab.com']
    assert unreadable_host_reason(url=RAW.url) is None


@pytest.mark.parametrize(
    ('sources', 'artifacts', 'host'),
    [
        ((GITLAB,), (), 'gitlab.com'),
        ((RELEASE, GITLAB), (), 'github.com'),
        ((BUNDLED, GITLAB), (), 'gitlab.com'),
        ((RAW,), (RELEASE_NOTICE,), 'github.com'),
    ],
    ids=['only-gitlab', 'every-source-unreadable', 'bundled-beside-gitlab', 'artifact-on-github'],
)
def test_a_face_with_nothing_readable_cannot_be_downloaded_in_the_browser(
    sources: tuple[FontSource, ...], artifacts: tuple[LicenseArtifact, ...], host: str
):
    """Every remote source unreadable, or an artifact the face needs on an unreadable host."""
    reason = face_unreadable_in_the_browser(
        request=request_with(sources=sources, artifacts=artifacts)
    )

    assert reason == BROWSER_UNREADABLE_HOSTS[host]


@pytest.mark.parametrize(
    'sources',
    [(RAW,), (GITLAB, RAW), (RELEASE, RAW), (BUNDLED,)],
    ids=['raw', 'gitlab-then-raw', 'release-then-raw', 'bundled-only'],
)
def test_a_face_with_a_readable_source_can_be_downloaded(sources: tuple[FontSource, ...]):
    """One readable source is enough: the fetcher skips the others and asks it."""
    assert face_unreadable_in_the_browser(request=request_with(sources=sources)) is None


def test_a_face_whose_artifacts_are_readable_or_committed_can_be_downloaded():
    """A fetched artifact on a readable host, or one committed beside the catalog, is no bar."""
    raw_notice = RELEASE_NOTICE.model_copy(
        update={'origin': 'https://raw.githubusercontent.com/example/face/v1/NOTICE'}
    )
    committed = RELEASE_NOTICE.model_copy(update={'origin': 'core/face/NOTICE'})
    request = request_with(sources=(RAW,), artifacts=(raw_notice, committed))

    assert face_unreadable_in_the_browser(request=request) is None
