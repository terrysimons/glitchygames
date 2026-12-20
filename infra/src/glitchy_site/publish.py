"""Publish the site: upload what changed, delete what is gone, invalidate the cache.

``nox -s site-publish`` runs it (CircleCI's ``deploy-site`` job, or the owner's Mac). The bucket
and distribution come from the site stack's outputs (``SiteBucketName``, ``SiteDistributionId``),
so nothing names them by hand.

- **The site is the website with the browser games.** ``--games DIRECTORY --commit COMMIT``
  composes ``--source`` (``src/website``) with the games site (``build/browser/site``) at
  ``games/`` (``glitchy_site.games_site.compose_site``), refusing games not built from
  ``COMMIT`` or short a game their stamp lists. ``--without-games`` publishes the source alone,
  which deletes any games the bucket holds: a publish must name one or the other.
- **Order.** Uploads come before deletions, so a visitor never meets a missing page mid-deploy,
  and pages (``.html``) are uploaded after every other file, so a new page never names a script
  or wheel the bucket does not hold yet.
- **Only what changed is uploaded.** A file whose MD5 equals its key's ETag is skipped: the
  publisher uploads in one part (``put_object``), whose ETag under S3-managed encryption is the
  MD5 of the bytes. A multipart ETag (``<hash>-<parts>``) is no file's MD5, so its key is
  uploaded again. An ETag says nothing of a key's Content-Type or Cache-Control: after changing
  ``CONTENT_TYPES`` or the cache settings, publish once with ``--upload-all``.
- **Refusals before any AWS call.** A source that is missing, not a directory, or without
  ``index.html`` (publishing it would empty the site), or a refused games site.
- **Failures.** Keys ``DeleteObjects`` reports in its ``Errors`` (every batch is tried) raise
  ``PublishError`` after the invalidation: the uploads have landed, and without it CloudFront
  would serve day-old assets under the new pages.
- **Dotfiles** are not part of the site, except ``.well-known/`` at the root (``security.txt``,
  domain verifications).

Usage:
    python -m glitchy_site.publish --source src/website --games build/browser/site --commit SHA
    python -m glitchy_site.publish --source src/website --without-games --dry-run
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import mimetypes
import sys
import tempfile
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

import boto3

from glitchy_site.games_site import GamesSiteRefusedError, compose_site
from glitchy_site.settings import REGION, SITE_STACK_NAME

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from botocore.client import BaseClient

# Explicit types for what the site serves (the browser games' bundles included): mimetypes'
# answers vary by platform, and a browser runs WebAssembly only from application/wasm
CONTENT_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript',
    '.mjs': 'text/javascript',
    '.css': 'text/css',
    '.json': 'application/json',
    '.wasm': 'application/wasm',
    '.png': 'image/png',
    '.zip': 'application/zip',
    '.whl': 'application/zip',
    '.toml': 'text/plain; charset=utf-8',
}
DEFAULT_CONTENT_TYPE = 'application/octet-stream'

# Pages show a deploy within a minute; other files may be cached a day (every deploy also
# invalidates the whole distribution)
HTML_CACHE_CONTROL = 'public, max-age=60'
ASSET_CACHE_CONTROL = 'public, max-age=86400'

INVALIDATION_PATHS = ['/*']
DELETE_BATCH_SIZE = 1000
"""S3's most keys per DeleteObjects request."""

# The one dot-directory published: RFC 8615's well-known URIs (security.txt, verifications)
WELL_KNOWN_DIRECTORY = '.well-known'


class PublishRefusedError(ValueError):
    """The source can't be published: publishing it would empty or break the site."""


class PublishError(RuntimeError):
    """S3 failed part of a publish; the site may now differ from the source."""


@dataclasses.dataclass(frozen=True, kw_only=True)
class Upload:
    """One file to upload.

    Attributes:
        local_path: The file.
        key: Its key in the bucket (its POSIX path relative to the source).
        content_type: Its Content-Type.
        cache_control: Its Cache-Control.
        etag: The ETag S3 gives it uploaded in one part: its MD5, in double quotes.

    """

    local_path: Path
    key: str
    content_type: str
    cache_control: str
    etag: str


@dataclasses.dataclass(frozen=True, kw_only=True)
class PublishPlan:
    """What a publish does, uploads before deletions.

    Attributes:
        uploads: The source's files the bucket lacks or holds otherwise: every other file by
            key, then the pages (``.html``) by key.
        unchanged: The keys whose file the bucket already holds (its ETag is the file's MD5),
            sorted; not uploaded.
        deletions: The bucket's keys with no file in the source, sorted.

    """

    uploads: tuple[Upload, ...]
    unchanged: tuple[str, ...]
    deletions: tuple[str, ...]


@dataclasses.dataclass(frozen=True, kw_only=True)
class SiteClients:
    """The AWS clients a publish uses.

    Attributes:
        s3_client: A boto3 S3 client (the bucket).
        cloudformation_client: A boto3 CloudFormation client (the site stack's outputs).
        cloudfront_client: A boto3 CloudFront client (the invalidation).

    """

    s3_client: BaseClient
    cloudformation_client: BaseClient
    cloudfront_client: BaseClient


@dataclasses.dataclass(frozen=True, kw_only=True)
class SiteTarget:
    """Where the site is published.

    Attributes:
        bucket_name: The site's bucket.
        distribution_id: The distribution to invalidate.

    """

    bucket_name: str
    distribution_id: str


def content_type_for(*, path: Path) -> str:
    """Return the Content-Type a file is served with.

    Args:
        path: The file (only its suffix is read).

    Returns:
        ``CONTENT_TYPES``'s answer, else mimetypes', else ``application/octet-stream``.

    """
    suffix = path.suffix.lower()
    if suffix in CONTENT_TYPES:
        return CONTENT_TYPES[suffix]
    guessed_type, _ = mimetypes.guess_type(path.name)
    return guessed_type or DEFAULT_CONTENT_TYPE


def cache_control_for(*, key: str) -> str:
    """Return the Cache-Control a key is served with: brief for pages, a day for the rest.

    Args:
        key: The bucket key.

    Returns:
        The header's value.

    """
    return HTML_CACHE_CONTROL if key.endswith('.html') else ASSET_CACHE_CONTROL


def single_part_etag(*, path: Path) -> str:
    """Return the ETag S3 gives a file uploaded in one part: its MD5 in hex, double-quoted.

    Args:
        path: The file.

    Returns:
        The ETag, as ListObjectsV2 reports it.

    """
    # Not for security: S3 names a single-part upload's ETag by this digest
    digest = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()
    return f'"{digest}"'


def is_published(*, relative_path: Path) -> bool:
    """Return whether a file of the source is part of the site.

    Dotfiles and anything under a dot-directory (``.DS_Store``) are not, except
    ``.well-known/`` at the root, minus its own dotfiles.

    Args:
        relative_path: The file's path relative to the source.

    Returns:
        True to publish it.

    """
    parts = relative_path.parts
    if parts[0] == WELL_KNOWN_DIRECTORY:
        parts = parts[1:]
    return not any(part.startswith('.') for part in parts)


def upload_order(upload: Upload) -> tuple[bool, str]:
    """Return an upload's place: every other file by key, then the pages by key.

    Args:
        upload: The upload.

    Returns:
        The sort key.

    """
    return (upload.key.endswith('.html'), upload.key)


def _refuse_unpublishable(*, source_directory: Path) -> None:
    """Refuse a source whose publishing would empty or break the site.

    Args:
        source_directory: The directory to publish.

    Raises:
        PublishRefusedError: It is missing, not a directory, or has no ``index.html``.

    """
    if not source_directory.is_dir():
        message = f'{source_directory} is not a directory: nothing to publish'
        raise PublishRefusedError(message)
    if not (source_directory / 'index.html').is_file():
        message = f'{source_directory} has no index.html: publishing it would break the site'
        raise PublishRefusedError(message)


def plan_publish(
    *, source_directory: Path, existing_etags: Mapping[str, str], upload_all: bool = False
) -> PublishPlan:
    """Plan a publish: changed files uploaded (pages last), unchanged ones kept, gone ones deleted.

    Files that are not part of the site (``is_published``) are never uploaded, and a bucket key
    for one is deleted. A source that can't be published raises ``PublishRefusedError``
    (``_refuse_unpublishable``).

    Args:
        source_directory: The directory to publish.
        existing_etags: The bucket's keys now, each with its ETag.
        upload_all: Upload every file, unchanged ones too (``--upload-all``: rewrites every
            key's Content-Type and Cache-Control).

    Returns:
        The plan.

    """
    _refuse_unpublishable(source_directory=source_directory)
    files = []
    for path in sorted(source_directory.rglob('*')):
        relative_path = path.relative_to(source_directory)
        if not path.is_file() or not is_published(relative_path=relative_path):
            continue
        key = relative_path.as_posix()
        files.append(
            Upload(
                local_path=path,
                key=key,
                content_type=content_type_for(path=path),
                cache_control=cache_control_for(key=key),
                etag=single_part_etag(path=path),
            )
        )
    unchanged = sorted(
        upload.key
        for upload in files
        # A multipart ETag (<hash>-<parts>) never equals an MD5, so its key is uploaded again
        if not upload_all and existing_etags.get(upload.key) == upload.etag
    )
    unchanged_keys = set(unchanged)
    uploads = sorted(
        (upload for upload in files if upload.key not in unchanged_keys), key=upload_order
    )
    published_keys = {upload.key for upload in files}
    deletions = sorted(set(existing_etags) - published_keys)
    return PublishPlan(
        uploads=tuple(uploads), unchanged=tuple(unchanged), deletions=tuple(deletions)
    )


def site_target(*, cloudformation_client: BaseClient, stack_name: str) -> SiteTarget:
    """Read the site's bucket and distribution from its stack's outputs.

    Args:
        cloudformation_client: A boto3 CloudFormation client.
        stack_name: The site stack (``GlitchyGamesSite``).

    Returns:
        The target.

    """
    response = cloudformation_client.describe_stacks(StackName=stack_name)
    outputs = {
        output['OutputKey']: output['OutputValue']
        for output in response['Stacks'][0].get('Outputs', [])
    }
    return SiteTarget(
        bucket_name=outputs['SiteBucketName'], distribution_id=outputs['SiteDistributionId']
    )


def _bucket_etags(*, s3_client: BaseClient, bucket_name: str) -> dict[str, str]:
    """Return every key in the bucket with its ETag.

    Args:
        s3_client: A boto3 S3 client.
        bucket_name: The bucket.

    Returns:
        Each key's ETag, as S3 lists it (double-quoted).

    """
    etags: dict[str, str] = {}
    for page in s3_client.get_paginator('list_objects_v2').paginate(Bucket=bucket_name):
        etags.update((entry['Key'], entry.get('ETag', '')) for entry in page.get('Contents', []))
    return etags


def publish(
    *,
    source_directory: Path,
    clients: SiteClients,
    stack_name: str = SITE_STACK_NAME,
    upload_all: bool = False,
) -> PublishPlan:
    """Publish a directory: upload what changed, delete stale keys, invalidate the distribution.

    The source is checked before any AWS call (``plan_publish``'s refusal is raised first, so a
    wrong source never empties the bucket).

    Args:
        source_directory: The directory to publish.
        clients: The AWS clients.
        stack_name: The site stack, whose outputs name the bucket and distribution.
        upload_all: Upload unchanged files too (``plan_publish``).

    Returns:
        The plan that was carried out.

    Raises:
        PublishError: S3 could not delete some stale keys (raised after every batch is tried and
            the distribution invalidated, as the uploads have landed).

    """
    _refuse_unpublishable(source_directory=source_directory)
    s3_client = clients.s3_client
    target = site_target(cloudformation_client=clients.cloudformation_client, stack_name=stack_name)
    plan = plan_publish(
        source_directory=source_directory,
        existing_etags=_bucket_etags(s3_client=s3_client, bucket_name=target.bucket_name),
        upload_all=upload_all,
    )
    for upload in plan.uploads:
        s3_client.put_object(
            Bucket=target.bucket_name,
            Key=upload.key,
            Body=upload.local_path.read_bytes(),
            ContentType=upload.content_type,
            CacheControl=upload.cache_control,
        )
    errors = []
    for start in range(0, len(plan.deletions), DELETE_BATCH_SIZE):
        batch = plan.deletions[start : start + DELETE_BATCH_SIZE]
        response = s3_client.delete_objects(
            Bucket=target.bucket_name,
            Delete={'Objects': [{'Key': key} for key in batch], 'Quiet': True},
        )
        # DeleteObjects answers 200 with the keys it could not delete listed in Errors
        errors.extend(response.get('Errors', []))
    # Invalidated even when deletions failed: the uploads have landed, and without it edges
    # serve day-old assets under the new pages (ASSET_CACHE_CONTROL); the stale extras the
    # failed deletions leave behind harm nothing until the next publish removes them
    clients.cloudfront_client.create_invalidation(
        DistributionId=target.distribution_id,
        InvalidationBatch={
            'Paths': {'Quantity': len(INVALIDATION_PATHS), 'Items': INVALIDATION_PATHS},
            # Unique per request: CloudFront treats a repeated reference as the same request
            'CallerReference': uuid.uuid4().hex,
        },
    )
    if errors:
        failures = ', '.join(
            f'{error.get("Key")}: {error.get("Code")} ({error.get("Message")})' for error in errors
        )
        message = (
            f'S3 could not delete {len(errors)} stale keys (the new files are uploaded and the '
            f'distribution invalidated): {failures}'
        )
        raise PublishError(message)
    return plan


def _print_plan(*, plan: PublishPlan) -> None:
    """Print each upload and deletion, one per line.

    Args:
        plan: The plan.

    """
    for upload in plan.uploads:
        sys.stdout.write(f'upload {upload.key} ({upload.content_type}, {upload.cache_control})\n')
    for key in plan.deletions:
        sys.stdout.write(f'delete {key}\n')
    sys.stdout.write(
        f'{len(plan.uploads)} to upload, {len(plan.unchanged)} unchanged, '
        f'{len(plan.deletions)} to delete\n'
    )


def _parsed_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line; ``--games`` needs ``--commit``, and only it does.

    Args:
        argv: The arguments (default: ``sys.argv[1:]``).

    Returns:
        The arguments.

    """
    parser = argparse.ArgumentParser(prog='python -m glitchy_site.publish', description=__doc__)
    parser.add_argument(
        '--source', type=Path, required=True, help="The site's root folder (src/website)"
    )
    games = parser.add_mutually_exclusive_group(required=True)
    games.add_argument(
        '--games',
        type=Path,
        help='The browser games site (build/browser/site), published at games/',
    )
    games.add_argument(
        '--without-games',
        action='store_true',
        help='Publish the source alone: deletes any games the bucket holds',
    )
    parser.add_argument(
        '--commit', help='With --games: the commit being published, which built the games'
    )
    parser.add_argument('--stack', default=SITE_STACK_NAME, help='The site stack')
    parser.add_argument(
        '--upload-all',
        action='store_true',
        help='Upload unchanged files too (after changing a Content-Type or Cache-Control)',
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Print what an empty bucket would get; no credentials, no changes',
    )
    arguments = parser.parse_args(argv)
    if (arguments.games is None) != (arguments.commit is None):
        parser.error('--commit goes with --games, and --games needs it')
    return arguments


def _publish_or_plan(*, arguments: argparse.Namespace, source_directory: Path) -> PublishPlan:
    """Publish a composed or plain source, or plan it for an empty bucket (``--dry-run``).

    Args:
        arguments: The parsed command line.
        source_directory: The folder to publish.

    Returns:
        The plan carried out (or, for a dry run, made).

    """
    if arguments.dry_run:
        return plan_publish(source_directory=source_directory, existing_etags={})
    session = boto3.Session(region_name=REGION)
    return publish(
        source_directory=source_directory,
        clients=SiteClients(
            s3_client=session.client('s3'),
            cloudformation_client=session.client('cloudformation'),
            cloudfront_client=session.client('cloudfront'),
        ),
        stack_name=arguments.stack,
        upload_all=arguments.upload_all,
    )


def _publish_with_or_without_games(*, arguments: argparse.Namespace) -> PublishPlan:
    """Publish (or plan) the source alone, or composed with the games at games/.

    The composed folder is a temporary directory, gone after the publish.

    Args:
        arguments: The parsed command line.

    Returns:
        The plan carried out (or, for a dry run, made).

    """
    if arguments.games is None:
        return _publish_or_plan(arguments=arguments, source_directory=arguments.source)
    # The website is checked before the games are copied beside it
    _refuse_unpublishable(source_directory=arguments.source)
    with tempfile.TemporaryDirectory(prefix='glitchy-site-') as composed:
        compose_site(
            website_directory=arguments.source,
            games_directory=arguments.games,
            head_commit=arguments.commit,
            output_directory=Path(composed),
        )
        return _publish_or_plan(arguments=arguments, source_directory=Path(composed))


def main(argv: Sequence[str] | None = None) -> int:
    """Publish ``--source`` (with ``--games`` at games/) to the site, or plan it (``--dry-run``).

    Credentials come from boto3's usual chain: CircleCI's web identity token
    (``AWS_ROLE_ARN``, ``AWS_WEB_IDENTITY_TOKEN_FILE``) or the owner's profile.

    Args:
        argv: The arguments (default: ``sys.argv[1:]``).

    Returns:
        0 when published (or planned), 1 when the source or the games are refused; argparse
        exits 2 on a wrong command line.

    """
    arguments = _parsed_arguments(argv)
    try:
        plan = _publish_with_or_without_games(arguments=arguments)
    except (PublishRefusedError, GamesSiteRefusedError) as error:
        sys.stderr.write(f'Refused: {error}\n')
        return 1
    _print_plan(plan=plan)
    return 0


if __name__ == '__main__':
    sys.exit(main())
