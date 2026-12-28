"""Publishing a directory to the site: what is uploaded, how, what is deleted, and what is refused.

Only the network is replaced (botocore's Stubber answers the AWS calls); files are real
(``tmp_path``) and so is the site in ``src/website``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import boto3
import pytest
from botocore import UNSIGNED
from botocore.config import Config
from botocore.stub import ANY, Stubber

from glitchy_site.games_site import SITE_STAMP_NAME
from glitchy_site.publish import (
    PublishError,
    PublishRefusedError,
    SiteClients,
    SiteTarget,
    cache_control_for,
    content_type_for,
    main,
    plan_publish,
    publish,
    site_target,
)

WEBSITE_DIRECTORY = Path(__file__).resolve().parents[2] / 'src' / 'website'
STACK_NAME = 'GlitchyGamesSite'
BUCKET_NAME = 'site-bucket'
DISTRIBUTION_ID = 'E2EXAMPLE'


@pytest.mark.parametrize(
    ('file_name', 'content_type'),
    [
        ('index.html', 'text/html; charset=utf-8'),
        ('boot.js', 'text/javascript'),
        ('touch_controls.mjs', 'text/javascript'),
        ('core.css', 'text/css'),
        ('boot_config.json', 'application/json'),
        ('pyodide.asm.wasm', 'application/wasm'),
        ('arcade-mockup.png', 'image/png'),
        ('glitchygames.zip', 'application/zip'),
        ('pygame_ce-2.5-cp314-pyodide.whl', 'application/zip'),
        ('pyscript.toml', 'text/plain; charset=utf-8'),
        ('no-extension', 'application/octet-stream'),
    ],
)
def test_content_types(file_name, content_type):
    """Each file is served as what it is; .wasm as application/wasm, which browsers require."""
    assert content_type_for(path=Path(file_name)) == content_type


def test_html_is_cached_briefly_and_the_rest_for_a_day():
    """Pages show a deploy within a minute; other files may be cached a day."""
    assert cache_control_for(key='index.html') == 'public, max-age=60'
    assert cache_control_for(key='games/paddleslap/index.html') == 'public, max-age=60'
    assert cache_control_for(key='arcade-mockup.png') == 'public, max-age=86400'


def test_the_plan_uploads_every_file_and_deletes_what_is_gone(tmp_path):
    """Every local file is uploaded under its relative path; bucket keys with no file go."""
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'games' / 'a').mkdir(parents=True)
    (tmp_path / 'games' / 'a' / 'index.html').write_text('<!doctype html>', encoding='utf-8')

    plan = plan_publish(
        source_directory=tmp_path, existing_etags={'index.html': '"stale"', 'old.png': '"x"'}
    )

    assert [upload.key for upload in plan.uploads] == ['games/a/index.html', 'index.html']
    assert plan.uploads[1].local_path == tmp_path / 'index.html'
    assert plan.uploads[1].content_type == 'text/html; charset=utf-8'
    assert plan.uploads[1].cache_control == 'public, max-age=60'
    assert plan.deletions == ('old.png',)


def test_dotfiles_are_neither_uploaded_nor_kept(tmp_path):
    """Finder's .DS_Store (and any dot-directory) never reaches the site."""
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / '.DS_Store').write_bytes(b'\x00')
    (tmp_path / '.hidden').mkdir()
    (tmp_path / '.hidden' / 'secret.txt').write_text('x', encoding='utf-8')

    plan = plan_publish(source_directory=tmp_path, existing_etags={'.DS_Store': '"x"'})

    assert [upload.key for upload in plan.uploads] == ['index.html']
    assert plan.deletions == ('.DS_Store',)


def test_well_known_files_are_published(tmp_path):
    """.well-known/ (security.txt, domain verifications) is the one dot-directory a site serves.

    A dotfile inside it is still left out.
    """
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / '.well-known').mkdir()
    (tmp_path / '.well-known' / 'security.txt').write_text('Contact: x', encoding='utf-8')
    (tmp_path / '.well-known' / '.DS_Store').write_bytes(b'\x00')
    (tmp_path / 'games' / '.well-known').mkdir(parents=True)
    (tmp_path / 'games' / '.well-known' / 'x.txt').write_text('x', encoding='utf-8')

    plan = plan_publish(
        source_directory=tmp_path, existing_etags={'.well-known/security.txt': '"old"'}
    )

    assert [upload.key for upload in plan.uploads] == ['.well-known/security.txt', 'index.html']
    assert plan.deletions == ()


def md5_etag(data: bytes) -> str:
    """Return the ETag S3 gives a single-part upload of these bytes: their MD5, quoted."""
    return f'"{hashlib.md5(data, usedforsecurity=False).hexdigest()}"'


def test_files_the_bucket_already_holds_are_not_uploaded_again(tmp_path):
    """A file whose MD5 is its key's ETag is unchanged: no upload, and no new old version."""
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'engine.zip').write_bytes(b'same bytes')
    (tmp_path / 'game.zip').write_bytes(b'new bytes')

    plan = plan_publish(
        source_directory=tmp_path,
        existing_etags={
            'engine.zip': md5_etag(b'same bytes'),
            'game.zip': md5_etag(b'old bytes'),
            'index.html': md5_etag(b'<!doctype html>'),
        },
    )

    assert [upload.key for upload in plan.uploads] == ['game.zip']
    assert plan.unchanged == ('engine.zip', 'index.html')
    assert plan.deletions == ()


def test_a_multipart_etag_is_never_taken_for_unchanged(tmp_path):
    """A multipart upload's ETag (an MD5 of the parts' MD5s, then -<parts>) is no file's MD5.

    The publisher only ever uploads in one part, so such a key was written by something else:
    it is uploaded again, after which its ETag is comparable.
    """
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    digest = hashlib.md5(b'<!doctype html>', usedforsecurity=False).hexdigest()

    plan = plan_publish(source_directory=tmp_path, existing_etags={'index.html': f'"{digest}-1"'})

    assert [upload.key for upload in plan.uploads] == ['index.html']


def test_upload_all_uploads_unchanged_files_too(tmp_path):
    """--upload-all: a change to the served Content-Type or Cache-Control reaches every file.

    An ETag says nothing of a key's headers, so only a full upload rewrites them.
    """
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')

    plan = plan_publish(
        source_directory=tmp_path,
        existing_etags={'index.html': md5_etag(b'<!doctype html>')},
        upload_all=True,
    )

    assert [upload.key for upload in plan.uploads] == ['index.html']
    assert plan.unchanged == ()


def test_pages_are_uploaded_after_every_other_file(tmp_path):
    """Mid-deploy, a new page never names a script or wheel the bucket does not hold yet."""
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'about.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'games' / 'a').mkdir(parents=True)
    (tmp_path / 'games' / 'a' / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'games' / 'a' / 'boot.js').write_text('', encoding='utf-8')
    (tmp_path / 'z.png').write_bytes(b'\x89PNG')

    plan = plan_publish(source_directory=tmp_path, existing_etags={})

    assert [upload.key for upload in plan.uploads] == [
        'games/a/boot.js',
        'z.png',
        'about.html',
        'games/a/index.html',
        'index.html',
    ]


def refused_sources(tmp_path: Path) -> dict[str, Path]:
    """Return the sources publishing must refuse, by name."""
    a_file = tmp_path / 'a-file.html'
    a_file.write_text('<!doctype html>', encoding='utf-8')
    empty = tmp_path / 'empty'
    empty.mkdir()
    without_index = tmp_path / 'without-index'
    without_index.mkdir()
    (without_index / 'other.html').write_text('<!doctype html>', encoding='utf-8')
    return {
        'missing': tmp_path / 'missing',
        'a file': a_file,
        'empty': empty,
        'without index.html': without_index,
    }


@pytest.fixture
def aws_clients(monkeypatch) -> dict[str, object]:
    """Return S3, CloudFormation and CloudFront clients that never reach AWS unstubbed.

    The developer's own AWS profile is not read: a test must not depend on it.
    """
    monkeypatch.delenv('AWS_PROFILE', raising=False)
    monkeypatch.delenv('AWS_DEFAULT_PROFILE', raising=False)
    # Unsigned: no credentials are needed, since the Stubber answers before anything is sent
    unsigned = Config(signature_version=UNSIGNED)
    session = boto3.Session(region_name='us-east-1')
    return {
        's3_client': session.client('s3', config=unsigned),
        'cloudformation_client': session.client('cloudformation', config=unsigned),
        'cloudfront_client': session.client('cloudfront', config=unsigned),
    }


@pytest.mark.parametrize('source_name', ['missing', 'a file', 'empty', 'without index.html'])
def test_publishing_refuses_a_missing_empty_or_index_less_source(
    tmp_path, source_name, aws_clients
):
    """A wrong source must never empty the bucket: refused before any AWS call, by name."""
    source = refused_sources(tmp_path)[source_name]
    clients = aws_clients
    stubbers = [Stubber(client) for client in clients.values()]
    for stubber in stubbers:
        stubber.activate()

    with pytest.raises(PublishRefusedError, match=re.escape(str(source))):
        publish(source_directory=source, clients=SiteClients(**clients))

    for stubber in stubbers:
        stubber.assert_no_pending_responses()


def describe_stacks_response() -> dict:
    """Return CloudFormation's description of the site stack with its two outputs."""
    return {
        'Stacks': [
            {
                'StackName': STACK_NAME,
                'CreationTime': datetime(2026, 10, 28, tzinfo=UTC),
                'StackStatus': 'CREATE_COMPLETE',
                'Outputs': [
                    {'OutputKey': 'SiteBucketName', 'OutputValue': BUCKET_NAME},
                    {'OutputKey': 'SiteDistributionId', 'OutputValue': DISTRIBUTION_ID},
                ],
            }
        ]
    }


def test_the_site_target_comes_from_the_stack_outputs(aws_clients):
    """The bucket and distribution are read from the site stack, never configured by hand."""
    cloudformation_client = aws_clients['cloudformation_client']
    with Stubber(cloudformation_client) as stubber:
        stubber.add_response(
            'describe_stacks', describe_stacks_response(), {'StackName': STACK_NAME}
        )

        target = site_target(cloudformation_client=cloudformation_client, stack_name=STACK_NAME)

    assert target == SiteTarget(bucket_name=BUCKET_NAME, distribution_id=DISTRIBUTION_ID)


def test_publish_uploads_then_deletes_then_invalidates(tmp_path, aws_clients):
    """Changed files first (no page is ever missing), then stale keys go, then one /* invalidation.

    A file the bucket holds already (its ETag is its MD5) is not uploaded.
    """
    (tmp_path / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (tmp_path / 'arcade-mockup.png').write_bytes(b'\x89PNG')
    (tmp_path / 'unchanged.png').write_bytes(b'kept')
    clients = aws_clients
    stubbers = {name: Stubber(client) for name, client in clients.items()}
    stubbers['cloudformation_client'].add_response(
        'describe_stacks', describe_stacks_response(), {'StackName': STACK_NAME}
    )
    stubbers['s3_client'].add_response(
        'list_objects_v2',
        {
            'IsTruncated': False,
            'Contents': [
                {'Key': 'index.html', 'ETag': md5_etag(b'<!doctype html> before')},
                {'Key': 'old.png', 'ETag': md5_etag(b'old')},
                {'Key': 'unchanged.png', 'ETag': md5_etag(b'kept')},
            ],
        },
        {'Bucket': BUCKET_NAME},
    )
    for key, content_type, cache_control in (
        ('arcade-mockup.png', 'image/png', 'public, max-age=86400'),
        ('index.html', 'text/html; charset=utf-8', 'public, max-age=60'),
    ):
        stubbers['s3_client'].add_response(
            'put_object',
            {},
            {
                'Bucket': BUCKET_NAME,
                'Key': key,
                'Body': ANY,
                'ContentType': content_type,
                'CacheControl': cache_control,
            },
        )
    stubbers['s3_client'].add_response(
        'delete_objects',
        {'Deleted': [{'Key': 'old.png'}]},
        {'Bucket': BUCKET_NAME, 'Delete': {'Objects': [{'Key': 'old.png'}], 'Quiet': True}},
    )
    stubbers['cloudfront_client'].add_response(
        'create_invalidation',
        {
            'Location': 'https://cloudfront.amazonaws.com/invalidation/I1',
            'Invalidation': {
                'Id': 'I1',
                'Status': 'InProgress',
                'CreateTime': datetime(2026, 10, 28, tzinfo=UTC),
                'InvalidationBatch': {
                    'Paths': {'Quantity': 1, 'Items': ['/*']},
                    'CallerReference': 'reference',
                },
            },
        },
        {
            'DistributionId': DISTRIBUTION_ID,
            'InvalidationBatch': {
                'Paths': {'Quantity': 1, 'Items': ['/*']},
                'CallerReference': ANY,
            },
        },
    )
    for stubber in stubbers.values():
        stubber.activate()

    plan = publish(source_directory=tmp_path, stack_name=STACK_NAME, clients=SiteClients(**clients))

    for stubber in stubbers.values():
        stubber.assert_no_pending_responses()
    assert plan.deletions == ('old.png',)
    assert plan.unchanged == ('unchanged.png',)


def test_a_dry_run_prints_the_plan_and_touches_nothing(capsys):
    """--dry-run plans against an empty bucket, prints each upload, and needs no credentials."""
    exit_code = main(['--source', str(WEBSITE_DIRECTORY), '--without-games', '--dry-run'])

    assert exit_code == 0
    output = capsys.readouterr().out
    assert 'upload index.html (text/html; charset=utf-8, public, max-age=60)' in output
    assert 'upload arcade-mockup.png (image/png, public, max-age=86400)' in output


def test_a_refused_source_exits_1_with_its_reason(tmp_path, capsys):
    """The command line reports a refusal on stderr and exits 1 rather than raising."""
    exit_code = main(['--source', str(tmp_path / 'missing'), '--without-games', '--dry-run'])

    assert exit_code == 1
    assert str(tmp_path / 'missing') in capsys.readouterr().err


def test_the_website_is_publishable():
    """The site is its page, its 404 page and the owner's mockup, as HTML and PNG."""
    plan = plan_publish(source_directory=WEBSITE_DIRECTORY, existing_etags={})

    assert [(upload.key, upload.content_type) for upload in plan.uploads] == [
        ('arcade-mockup.png', 'image/png'),
        ('404.html', 'text/html; charset=utf-8'),
        ('index.html', 'text/html; charset=utf-8'),
    ]


def test_the_website_loads_nothing_from_elsewhere():
    """The page is self-contained: its only outside URL is a link to the repository."""
    page = (WEBSITE_DIRECTORY / 'index.html').read_text(encoding='utf-8')

    assert 'src="http' not in page
    assert page.count('href="http') == 1
    assert 'href="https://github.com/terrysimons/glitchygames"' in page
    assert 'src="arcade-mockup.png"' in page


def test_the_website_links_the_games():
    """The home page links the browser games, which the publisher serves at /games/."""
    page = (WEBSITE_DIRECTORY / 'index.html').read_text(encoding='utf-8')

    assert 'href="/games/"' in page


def test_the_404_page_works_at_any_depth():
    """CloudFront serves 404.html for a missing file at any path (glitchy_site.site_stack).

    So it loads nothing and links only by absolute path: a relative URL would resolve against
    the missing file's folder, /games/nope/ say.
    """
    page = (WEBSITE_DIRECTORY / '404.html').read_text(encoding='utf-8')

    assert '<title>' in page
    assert 'src=' not in page
    assert 'href="/"' in page
    assert 'href="/games/"' in page
    assert all(
        link.startswith(('/', 'https://'))
        for link in (part.split('"', 1)[0] for part in page.split('href="')[1:])
    )


# --- publishing the website with the browser games (--games, --commit)


def make_games_site(directory: Path, *, commit: str) -> Path:
    """Write a games site as ``build_browser_bundle.py all`` lays it out, stamped with a commit.

    Returns:
        The directory.
    """
    (directory / 'paddleslap').mkdir(parents=True)
    (directory / 'paddleslap' / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (directory / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    (directory / SITE_STAMP_NAME).write_text(
        json.dumps({'commit': commit, 'games': ['paddleslap']}), encoding='utf-8'
    )
    return directory


HEAD = 'a' * 40


def test_a_dry_run_with_the_games_plans_them_under_games(tmp_path, capsys):
    """--games composes the website with the games site at games/, checked against --commit."""
    games = make_games_site(tmp_path / 'games', commit=HEAD)

    exit_code = main([
        '--source',
        str(WEBSITE_DIRECTORY),
        '--games',
        str(games),
        '--commit',
        HEAD,
        '--dry-run',
    ])

    assert exit_code == 0
    output = capsys.readouterr().out
    assert 'upload index.html (text/html; charset=utf-8, public, max-age=60)' in output
    assert 'upload games/index.html (text/html; charset=utf-8, public, max-age=60)' in output
    assert 'upload games/paddleslap/index.html' in output
    assert f'upload games/{SITE_STAMP_NAME} (application/json' in output


def test_games_built_from_another_commit_are_refused_before_any_aws_call(
    tmp_path, capsys, aws_clients, monkeypatch
):
    """A stale games site stops the publish with its reason, exit status 1, nothing sent."""
    games = make_games_site(tmp_path / 'games', commit='b' * 40)
    stubbers = [Stubber(client) for client in aws_clients.values()]
    for stubber in stubbers:
        stubber.activate()
    monkeypatch.setattr(
        'glitchy_site.publish.boto3.Session',
        lambda **_: pytest.fail('a refused publish must not make an AWS session'),
    )

    exit_code = main(['--source', str(WEBSITE_DIRECTORY), '--games', str(games), '--commit', HEAD])

    assert exit_code == 1
    error = capsys.readouterr().err
    assert f'built from {"b" * 40}, not {HEAD}' in error
    assert 'scripts.build_browser_bundle all' in error


@pytest.mark.parametrize(
    'arguments',
    [
        pytest.param([], id='neither'),
        pytest.param(['--games', 'build/browser/site', '--without-games'], id='both'),
        pytest.param(['--games', 'build/browser/site'], id='games-without-commit'),
        pytest.param(['--without-games', '--commit', HEAD], id='commit-without-games'),
    ],
)
def test_the_games_are_always_named_one_way_or_the_other(arguments, capsys):
    """A publish replaces the whole site: one that would delete the games must say so.

    So a publish names its games site (with the commit it must be built from) or says
    --without-games; the command line refuses anything else (exit status 2).
    """
    with pytest.raises(SystemExit) as exit_info:
        main(['--source', str(WEBSITE_DIRECTORY), '--dry-run', *arguments])

    assert exit_info.value.code == 2
    assert capsys.readouterr().err


def add_invalidation_response(stubber: Stubber) -> None:
    """Queue CloudFront's answer to the publish's one /* invalidation."""
    stubber.add_response(
        'create_invalidation',
        {
            'Location': 'https://cloudfront.amazonaws.com/invalidation/I1',
            'Invalidation': {
                'Id': 'I1',
                'Status': 'InProgress',
                'CreateTime': datetime(2026, 10, 28, tzinfo=UTC),
                'InvalidationBatch': {
                    'Paths': {'Quantity': 1, 'Items': ['/*']},
                    'CallerReference': 'reference',
                },
            },
        },
        {
            'DistributionId': DISTRIBUTION_ID,
            'InvalidationBatch': {
                'Paths': {'Quantity': 1, 'Items': ['/*']},
                'CallerReference': ANY,
            },
        },
    )


def test_keys_s3_could_not_delete_fail_the_publish_after_the_invalidation(
    tmp_path, aws_clients, monkeypatch
):
    """DeleteObjects answers 200 even when keys fail; their Errors must not pass in silence.

    The uploads have landed by then, so the distribution is still invalidated first: otherwise
    edges serve a day-old asset under a new page (assets are cached a day, pages a minute).
    Every batch is tried, and the failures of all of them are named.
    """
    monkeypatch.setattr('glitchy_site.publish.DELETE_BATCH_SIZE', 1)
    (tmp_path / 'index.html').write_text('<!doctype html> new', encoding='utf-8')
    clients = aws_clients
    stubbers = {name: Stubber(client) for name, client in clients.items()}
    stubbers['cloudformation_client'].add_response(
        'describe_stacks', describe_stacks_response(), {'StackName': STACK_NAME}
    )
    stubbers['s3_client'].add_response(
        'list_objects_v2',
        {
            'IsTruncated': False,
            'Contents': [
                {'Key': 'index.html', 'ETag': md5_etag(b'<!doctype html>')},
                {'Key': 'a.png', 'ETag': md5_etag(b'a')},
                {'Key': 'b.png', 'ETag': md5_etag(b'b')},
                {'Key': 'c.png', 'ETag': md5_etag(b'c')},
            ],
        },
        {'Bucket': BUCKET_NAME},
    )
    stubbers['s3_client'].add_response(
        'put_object',
        {},
        {
            'Bucket': BUCKET_NAME,
            'Key': 'index.html',
            'Body': ANY,
            'ContentType': 'text/html; charset=utf-8',
            'CacheControl': 'public, max-age=60',
        },
    )
    for key, response in (
        ('a.png', {'Errors': [{'Key': 'a.png', 'Code': 'AccessDenied', 'Message': 'Denied'}]}),
        ('b.png', {}),
        ('c.png', {'Errors': [{'Key': 'c.png', 'Code': 'InternalError', 'Message': 'Oops'}]}),
    ):
        stubbers['s3_client'].add_response(
            'delete_objects',
            response,
            {'Bucket': BUCKET_NAME, 'Delete': {'Objects': [{'Key': key}], 'Quiet': True}},
        )
    add_invalidation_response(stubbers['cloudfront_client'])
    for stubber in stubbers.values():
        stubber.activate()

    with pytest.raises(PublishError, match=r'2 stale keys') as failure:
        publish(source_directory=tmp_path, stack_name=STACK_NAME, clients=SiteClients(**clients))

    for stubber in stubbers.values():
        stubber.assert_no_pending_responses()
    assert 'a.png: AccessDenied' in str(failure.value)
    assert 'c.png: InternalError' in str(failure.value)
    assert 'invalidated' in str(failure.value)
