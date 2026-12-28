"""Move every measured row and the old benchmarks into the performance bucket, once.

Plan: plans/2026-12-12-performance-data-in-s3-4-migration.md (design: plans/2026-12-12-
performance-data-in-s3-design.md, "Moving the data (one time)"). A record kept in the tree and
re-runnable: everything already uploaded is a no-op. The owner runs it (it writes to AWS); the
tests run it only against ``tests/s3_bucket_fake.py``'s bucket.

What it does, in order (``migrate``):

1. The account check (``performance_store.check_account``): nothing is read from git or written
   before it passes. No report line names the account or the bucket.
2. ``git fetch origin main gh-pages``, so ``origin/main`` and ``origin/gh-pages`` are current
   (the report names their commits): a stale ref would miss placements.
3. Gather the rows (``gather_rows``): every file in the ledger directory, untracked row files of
   each ``--worktree`` the owner names, then the rows of the published ledger the others lack;
   one row per ``LedgerRow.key``, the first source winning. Each row is uploaded as its own
   object at ``performance_store.row_key`` (the bytes ``upload_rows`` would write).
4. Archive ``.benchmarks/`` under ``archive/benchmarks-2026/<path below .benchmarks/>``.
5. Write the placements manifest ``history/v1/placements.jsonl`` last, once.
6. Verify (``verify``): every source object is stored with the same SHA-256, and each prefix holds
   as many objects as there are sources. Any problem exits non-zero saying "not verified".

Placement of a row (its ``placement``): where the page built today shows it, taken from the very
call the build makes (``performance_pages.merged_ledger`` with ``include_uncommitted_changes``
False, which ``build_performance_pages`` makes for a published build), so this script cannot
disagree with the page: a row the call returns is placed at that row's commit; a row it leaves out
(a row file that did not land and is not published, a row that measured uncommitted changes) is
uploaded but has no manifest line. Every row is placed where the page built today shows it (the
owner, 2026-12-28); the stricter rule (a recorded commit on main, no uncommitted changes) applies
only to rows measured from now on. The call reads this checkout's ledger directory, its HEAD's
history and the local ``origin/gh-pages``; run it in the primary checkout on an up-to-date main
(the report names HEAD, ``origin/main`` and ``origin/gh-pages``).

A row that names no commit is shown today, but on no graph: ``performance_series`` leaves a row
without a commit out of every series, and only the ledger file the build writes carries it. Its
manifest line says so with ``NO_COMMIT`` where a commit goes, so the page built from the bucket
can keep it in the ledger file and draw it nowhere, as today. The manifest is one format
(``PlacementLine``, read back by ``parse_manifest``): a key and a commit, or ``NO_COMMIT``.

Run it before any Raspberry Pi uploads a row: verification requires each prefix to hold exactly
the objects this run stored, so another upload there reads "not verified" (the extra keys are
named). Verification covers only the prefixes this run had sources for.

The checkout must be exactly main: after the fetch (and before gathering) the real run and
``--dry-run`` refuse unless HEAD equals ``origin/main`` and no tracked file of the ledger directory
is changed (``refuse_unless_on_main``; the refusal names both commits), because the placements
follow HEAD's history and the manifest is permanent. Untracked row files are the data and do not
count.

The manifest is written once and never changed, so look before you write: ``--dry-run`` does the
account check, the fetch and the gathering, prints the counts (placed, placed with no commit,
unplaced, skipped, conflicts), the worktrees used and the commits, and writes nothing to the
bucket. Compare it with today's page, then run it without ``--dry-run``. Any skipped row file (a
truncated or unreadable one) or conflict stops the real run before anything is written.

The script never deletes anything, local or remote. Deleting the row files is sub-plan 5's
cutover, after the owner reports a verified run.

Usage (the owner, logged in with ``aws login --region us-east-1 --profile glitchygames``)::

    env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION direnv exec .
    uv run python -m scripts.migrate_performance_rows --dry-run --worktree PATH [--worktree PATH]
    uv run python -m scripts.migrate_performance_rows --worktree PATH [--worktree PATH ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final, Self

from pydantic import BaseModel, ConfigDict, field_validator

from glitchygames.code_tree import run_git
from glitchygames.exit_codes import ExitCode
from glitchygames.recording_metrics import (
    ROW_FILE_SUFFIX,
    LedgerRow,
    ledger_text,
    parse_ledger,
    published_ledger_text,
)
from glitchygames.replay.tools.measure import UnreadableLedgerError
from glitchygames.replay.tools.performance_pages import LedgerInputs, merged_ledger
from glitchygames.replay.tools.settings import ProjectSettings, load_project_settings
from scripts.performance_store import (
    PLACEMENTS_KEY,
    ROWS_PREFIX,
    ConflictingRowError,
    CredentialSource,
    MissingRowError,
    MissingTargetSettingError,
    RowBucket,
    StoreRequestError,
    UnkeyableRowError,
    check_account,
    open_bucket,
    parse_row_key,
    put_row,
    row_key,
    stored_sha256,
    target,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence


PROJECT_ROOT: Final = Path(__file__).resolve().parent.parent
BENCHMARKS_DIRECTORY: Final = '.benchmarks'
ARCHIVE_PREFIX: Final = 'archive/'
ARCHIVE_DIRECTORY_KEY: Final = f'{ARCHIVE_PREFIX}benchmarks-2026/'
REMOTE_REFS: Final = ('main', 'gh-pages')
WORKTREE_ARGUMENT: Final = '--worktree'
NOT_VERIFIED: Final = 'not verified'
NAMED_KEY_LIMIT: Final = 5
# Where a commit goes in a manifest line for a row that names none (shown only in the ledger file)
NO_COMMIT: Final = 'no-commit'
COMMIT_PATTERN: Final = re.compile(r'[0-9a-f]{40}')


class NotACheckoutError(ValueError):
    """A ``--worktree`` path that is no checkout of this repository, or has no ledger directory."""


class CheckoutNotOnMainError(RuntimeError):
    """HEAD is not exactly ``origin/main``, or tracked ledger files differ from HEAD's."""


class ManifestMismatchError(RuntimeError):
    """The stored placements manifest differs from the one this run would write."""


class MigrationRow(BaseModel):
    """One row to upload, with where it came from and where it is shown.

    Attributes:
        row: The row.
        object_key: Its object's key (``performance_store.row_key``).
        body: The object's bytes (what ``performance_store.upload_rows`` would write).
        source: The row file's path, or ``gh-pages``.
        placement: The commit it is shown at, ``NO_COMMIT`` when today's page shows it with none,
            or None when today's page does not show it.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    row: LedgerRow
    object_key: str
    body: bytes
    source: str
    placement: str | None


class PlacementLine(BaseModel):
    """One line of the placements manifest: a row's object key and where it is shown.

    Attributes:
        key: The row's object key.
        commit: The commit it is shown at (40 lower-case hex digits), or ``NO_COMMIT``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    key: str
    commit: str

    @field_validator('commit')
    @classmethod
    def _commit_or_no_commit(cls, value: str) -> str:
        """Refuse anything but a full commit or ``NO_COMMIT``.

        Returns:
            The value.

        Raises:
            ValueError: It is neither.

        """
        if value != NO_COMMIT and COMMIT_PATTERN.fullmatch(value) is None:
            message = f'{value!r} is neither a 40-digit commit nor {NO_COMMIT!r}'
            raise ValueError(message)
        return value


class GatheredRows(BaseModel):
    """Every row the migration uploads.

    Attributes:
        rows: One per ``LedgerRow.key`` (and per object key), the first source winning.
        skipped: What was left out, each as ``<where>: <why>`` (unreadable files, unkeyable rows).
        conflicts: Rows whose object key another row already holds.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    rows: tuple[MigrationRow, ...]
    skipped: tuple[str, ...]
    conflicts: tuple[str, ...]


class MigrationReport(BaseModel):
    """What a migration did (no account number, no bucket name).

    Attributes:
        uploaded: Objects stored now, by prefix (``prefix_of``).
        already_there: Objects already stored with the same bytes, by prefix.
        skipped: What was left out (``GatheredRows.skipped``).
        conflicts: Rows left out for another row's object key, and objects whose key holds other
            bytes.
        origin_main: ``origin/main``'s commit after the fetch.
        origin_gh_pages: ``origin/gh-pages``'s commit after the fetch.
        placed: Rows in the manifest (0 when it was not written: a conflict).
        problems: What ``verify`` found (empty when verified).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    uploaded: dict[str, int]
    already_there: dict[str, int]
    skipped: tuple[str, ...]
    conflicts: tuple[str, ...]
    origin_main: str
    origin_gh_pages: str
    placed: int
    problems: tuple[str, ...]

    @property
    def verified(self: Self) -> bool:
        """Whether the run is verified: no problem, no conflict and nothing skipped."""
        return not (self.problems or self.conflicts or self.skipped)


def prefix_of(*, key: str) -> str:
    """Return the prefix verification counts a key under.

    Returns:
        ``replay-rows/v1/<platform>/<machine-slug>/`` for a row, else the first path part
        (``archive/``, ``history/``).

    """
    if key.startswith(ROWS_PREFIX):
        parts = parse_row_key(key=key)
        return f'{ROWS_PREFIX}{parts.platform}/{parts.machine_slug}/'
    return key.partition('/')[0] + '/'


def refuse_unless_checkout(*, repository: Path, worktree: Path, settings: ProjectSettings) -> None:
    """Refuse a worktree path that is not a checkout of this repository with a ledger directory.

    Raises:
        NotACheckoutError: It is not a directory, not a checkout of this repository (another
            repository's, or none), or holds no ledger directory (the message names the path).

    """
    if not worktree.is_dir():
        message = f'{worktree}: not a directory'
        raise NotACheckoutError(message)
    try:
        theirs = run_git(repository=worktree, arguments=['rev-parse', '--git-common-dir'])
        ours = run_git(repository=repository, arguments=['rev-parse', '--git-common-dir'])
    except RuntimeError as error:
        message = f'{worktree}: not a git checkout ({error})'
        raise NotACheckoutError(message) from error
    if (worktree / theirs).resolve() != (repository / ours).resolve():
        message = f'{worktree}: not a checkout of this repository ({repository})'
        raise NotACheckoutError(message)
    if not (worktree / settings.ledger_directory).is_dir():
        message = f'{worktree}: has no {settings.ledger_directory}/ directory'
        raise NotACheckoutError(message)


def row_file_rows(*, directory: Path) -> tuple[dict[str, tuple[LedgerRow, ...]], list[str]]:
    """Read each row file of a directory, leniently.

    Returns:
        File name -> its readable rows, and what was skipped (each file that is unreadable or
        has lines that are not rows, named by its path).

    """
    rows_by_name: dict[str, tuple[LedgerRow, ...]] = {}
    skipped: list[str] = []
    for path in sorted(directory.glob(f'*{ROW_FILE_SUFFIX}')):
        try:
            parsed = parse_ledger(text=path.read_bytes().decode('utf-8'))
        except (OSError, UnicodeDecodeError) as error:
            skipped.append(f'{path}: the row file cannot be read ({error})')
            continue
        if parsed.unreadable_lines:
            skipped.append(f'{path}: {parsed.unreadable_lines} lines could not be read')
        if parsed.rows:
            rows_by_name[path.name] = parsed.rows
    return rows_by_name, skipped


def shown_by_today_page(
    *, repository: Path, settings: ProjectSettings
) -> tuple[dict[str, str], list[str]]:
    """Return where the page built today shows each row it shows: ``LedgerRow.key`` -> placement.

    The build's own call (``merged_ledger``, ``include_uncommitted_changes`` False), not a copy of
    its rules.

    Returns:
        The commit each shown row is at (``NO_COMMIT`` for one that names none), and what stopped
        the page from being built from this checkout (an unreadable ledger: then nothing is
        placed, and the run stops on it).

    """
    try:
        shown = merged_ledger(
            ledger=LedgerInputs(
                project_root=repository,
                settings=settings,
                pending_path=repository / settings.pending_ledger,
            ),
            include_uncommitted_changes=False,
        ).rows
    except UnreadableLedgerError as error:
        return {}, [str(error)]
    return {row.key: NO_COMMIT if row.commit is None else row.commit for row in shown}, []


def gather_rows(
    *, repository: Path, worktrees: Sequence[Path], settings: ProjectSettings
) -> GatheredRows:
    """Gather every row from the four sources into one set, each row once.

    The sources, first winning: the ledger directory of ``repository``, each worktree's, then the
    rows of the published ledger the others lack. A row is one ``LedgerRow.key``.

    Args:
        repository: This repository's checkout (its ``origin/main`` and ``origin/gh-pages`` are
            read as they are: ``migrate`` fetches them first).
        worktrees: Other checkouts of this repository whose row files are not committed.
        settings: The project's settings.

    Returns:
        The rows, the files and rows left out, and the object-key conflicts.

    A worktree that is not a checkout of this repository with a ledger directory raises
    ``NotACheckoutError`` before anything is read.

    """
    for worktree in worktrees:
        refuse_unless_checkout(repository=repository, worktree=worktree, settings=settings)
    published_rows = parse_ledger(
        text=published_ledger_text(
            project_root=repository, published_ledger=settings.published_ledger
        )
    ).rows
    by_object_key: dict[str, MigrationRow] = {}
    seen: set[str] = set()
    skipped: list[str] = []
    conflicts: list[str] = []
    shown, unbuildable = shown_by_today_page(repository=repository, settings=settings)
    skipped.extend(unbuildable)

    def add(*, row: LedgerRow, source: str) -> None:
        if row.key in seen:
            return
        seen.add(row.key)
        try:
            object_key = row_key(row=row)
        except UnkeyableRowError as error:
            skipped.append(f'{source}: {error}')
            return
        if object_key in by_object_key:
            holder = by_object_key[object_key].source
            conflicts.append(f'{source}: {object_key} is already the object of {holder}')
            return
        by_object_key[object_key] = MigrationRow(
            row=row,
            object_key=object_key,
            body=ledger_text(rows=[row]).encode('utf-8'),
            source=source,
            placement=shown.get(row.key),
        )

    for directory in (
        repository / settings.ledger_directory,
        *(worktree / settings.ledger_directory for worktree in worktrees),
    ):
        rows_by_name, unreadable = row_file_rows(directory=directory)
        skipped.extend(unreadable)
        for file_name, rows in rows_by_name.items():
            for row in rows:
                add(row=row, source=str(directory / file_name))
    for row in published_rows:
        add(row=row, source='gh-pages')
    return GatheredRows(
        rows=tuple(sorted(by_object_key.values(), key=lambda gathered: gathered.object_key)),
        skipped=tuple(skipped),
        conflicts=tuple(conflicts),
    )


def placements(*, rows: Sequence[MigrationRow]) -> list[PlacementLine]:
    """Return a line for each row today's page shows, sorted by object key.

    Returns:
        The placements.

    """
    return sorted(
        (
            PlacementLine(key=gathered.object_key, commit=gathered.placement)
            for gathered in rows
            if gathered.placement is not None
        ),
        key=lambda line: line.key,
    )


def manifest_text(*, placements: Sequence[PlacementLine]) -> str:
    """Return the placements manifest: one JSON object per line, keys sorted.

    Returns:
        ``{"commit": ..., "key": ...}`` per placement, in the order given (sorted by key).

    """
    return ''.join(
        json.dumps(line.model_dump(), sort_keys=True, separators=(',', ':')) + '\n'
        for line in placements
    )


def parse_manifest(*, text: str) -> list[PlacementLine]:
    """Read a placements manifest (the one format ``manifest_text`` writes).

    A line that is not a ``PlacementLine`` raises ``ValueError`` (pydantic's ``ValidationError``).

    Returns:
        Its lines, in order.

    """
    return [PlacementLine.model_validate_json(line) for line in text.splitlines() if line.strip()]


def archive_sources(*, benchmarks_directory: Path) -> dict[str, bytes]:
    """Read the old benchmark files for the archive.

    Returns:
        ``archive/benchmarks-2026/<path below the directory>`` -> bytes (none when it is missing).

    """
    if not benchmarks_directory.is_dir():
        return {}
    return {
        f'{ARCHIVE_DIRECTORY_KEY}{path.relative_to(benchmarks_directory).as_posix()}': (
            path.read_bytes()
        )
        for path in sorted(benchmarks_directory.rglob('*'))
        if path.is_file()
    }


def write_manifest(*, bucket: RowBucket, text: str) -> None:
    """Write the manifest once; a stored one must be byte-equal.

    Raises:
        ManifestMismatchError: One is stored and differs (naming the first differing line).

    """
    body = text.encode('utf-8')
    if bucket.put_if_absent(key=PLACEMENTS_KEY, body=body):
        return
    stored = bucket.get(key=PLACEMENTS_KEY)
    if stored == body:
        return
    stored_lines = stored.decode('utf-8').splitlines()
    new_lines = text.splitlines()
    for number in range(max(len(stored_lines), len(new_lines))):
        stored_line = stored_lines[number] if number < len(stored_lines) else '(no line)'
        new_line = new_lines[number] if number < len(new_lines) else '(no line)'
        if stored_line != new_line:
            message = (
                f"the stored placements manifest differs from this run's at line {number + 1}: "
                f'stored {stored_line}, this run {new_line}'
            )
            raise ManifestMismatchError(message)
    message = "the stored placements manifest differs from this run's in its line endings"
    raise ManifestMismatchError(message)


def named_keys(*, keys: Iterable[str]) -> str:
    """Return keys for a message: up to ``NAMED_KEY_LIMIT`` of them, sorted, then how many more.

    Returns:
        The keys, ``none`` for no keys.

    """
    ordered = sorted(keys)
    if not ordered:
        return 'none'
    shown = ', '.join(ordered[:NAMED_KEY_LIMIT])
    more = len(ordered) - NAMED_KEY_LIMIT
    return f'{shown} and {more} more' if more > 0 else shown


def verify(*, sources: Mapping[str, bytes], bucket: RowBucket) -> list[str]:
    """Check every source object is stored with the same SHA-256, and each prefix's count.

    Args:
        sources: Object key -> the bytes it must hold.
        bucket: The bucket.

    Returns:
        The problems, each naming the key or prefix (empty when verified).

    """
    problems: list[str] = []
    for key, body in sorted(sources.items()):
        try:
            stored = stored_sha256(bucket=bucket, key=key)
        except MissingRowError:
            problems.append(f'{key}: missing from the bucket')
            continue
        if stored != hashlib.sha256(body).hexdigest():
            problems.append(f'{key}: its stored SHA-256 differs from the source bytes')
    expected = Counter(prefix_of(key=key) for key in sources)
    for prefix, count in sorted(expected.items()):
        stored_keys = set(bucket.list_keys(prefix=prefix))
        if len(stored_keys) != count:
            wanted = {key for key in sources if prefix_of(key=key) == prefix}
            problems.append(
                f'{prefix}: the bucket holds {len(stored_keys)} objects, sources {count}; '
                f'extra in the bucket: {named_keys(keys=stored_keys - wanted)}; '
                f'missing from it: {named_keys(keys=wanted - stored_keys)}'
            )
    return problems


def fetch_remote_refs(*, repository: Path, settings: ProjectSettings) -> tuple[str, str]:
    """Fetch ``origin``'s main and gh-pages, and name the commits the remote-tracking refs hold.

    Returns:
        ``origin/main``'s and ``origin/gh-pages``'s commits.

    """
    run_git(repository=repository, arguments=['fetch', '--quiet', 'origin', *REMOTE_REFS])
    return (
        run_git(repository=repository, arguments=['rev-parse', settings.landed_ref]),
        run_git(
            repository=repository,
            arguments=['rev-parse', settings.published_ledger_ref or 'origin/gh-pages'],
        ),
    )


class MigrationPlan(BaseModel):
    """What a run would do, before it writes anything.

    Attributes:
        gathered: The rows, what was skipped, and the conflicts.
        worktrees: The worktrees used, as given.
        origin_main: ``origin/main``'s commit after the fetch.
        origin_gh_pages: ``origin/gh-pages``'s commit after the fetch.
        head: This checkout's HEAD (the history the placements are computed from).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    gathered: GatheredRows
    worktrees: tuple[str, ...]
    origin_main: str
    origin_gh_pages: str
    head: str


def plan_migration(
    *, repository: Path, worktrees: Sequence[Path], account_check: Callable[[], None]
) -> MigrationPlan:
    """Check the account, fetch, and gather: everything a run does before it writes.

    Args:
        repository: This repository's checkout.
        worktrees: Other checkouts holding uncommitted row files.
        account_check: Raises unless the credentials are the expected account's
            (``performance_store.check_account``, bound); runs before anything else.

    Returns:
        The plan.

    """
    account_check()
    settings = load_project_settings(project_root=repository)
    origin_main, origin_gh_pages = fetch_remote_refs(repository=repository, settings=settings)
    head = refuse_unless_on_main(repository=repository, settings=settings, origin_main=origin_main)
    return MigrationPlan(
        gathered=gather_rows(repository=repository, worktrees=worktrees, settings=settings),
        worktrees=tuple(str(worktree) for worktree in worktrees),
        origin_main=origin_main,
        origin_gh_pages=origin_gh_pages,
        head=head,
    )


def dry_run_text(*, plan: MigrationPlan, archive_files: int) -> str:
    """Return what a dry run prints: the counts, the worktrees and the commits (no account).

    Returns:
        The text; its last line says nothing was written, and whether a real run would stop.

    """
    rows = plan.gathered.rows
    with_commit = [row for row in rows if row.placement not in {None, NO_COMMIT}]
    without_commit = [row for row in rows if row.placement == NO_COMMIT]
    lines = [
        f'HEAD {plan.head}',
        f'origin/main {plan.origin_main}',
        f'origin/gh-pages {plan.origin_gh_pages}',
        *(f'worktree {worktree}' for worktree in plan.worktrees),
        f'rows to upload: {len(rows)} (archive files: {archive_files})',
        f'placed at a commit: {len(with_commit)}',
        f'placed with no commit: {len(without_commit)}',
        (
            f"unplaced (today's page does not show them): "
            f'{len(rows) - len(with_commit) - len(without_commit)}'
        ),
        f'skipped: {len(plan.gathered.skipped)}',
        f'conflicts: {len(plan.gathered.conflicts)}',
        *(f'skipped {entry}' for entry in plan.gathered.skipped),
        *(f'conflict {entry}' for entry in plan.gathered.conflicts),
    ]
    blocked = plan.gathered.skipped or plan.gathered.conflicts
    lines.append(
        'dry run: nothing was written; a real run would stop before writing anything'
        if blocked
        else 'dry run: nothing was written'
    )
    return '\n'.join(lines) + '\n'


def refuse_unless_on_main(*, repository: Path, settings: ProjectSettings, origin_main: str) -> str:
    """Refuse unless HEAD is exactly ``origin/main`` and no tracked ledger file is changed.

    The placements follow HEAD's history and the manifest is permanent, so what happens to be
    checked out must not decide them. ``noxfile.py``'s ``docs-deploy`` check ("HEAD is on
    origin/main", an ancestor test) is a nox session helper that takes a session, and a script
    may not import the noxfile; it is also weaker (a checkout behind main passes it), so this is
    its own, stricter check. Untracked row files are the data to migrate and do not count.

    Args:
        repository: This repository's checkout.
        settings: The project's settings (the ledger directory).
        origin_main: ``origin/main``'s commit, after the fetch.

    Returns:
        HEAD's commit.

    Raises:
        CheckoutNotOnMainError: HEAD differs from ``origin_main`` (both are named), or a tracked
            file of the ledger directory is modified, staged or deleted (the files are named).

    """
    head = run_git(repository=repository, arguments=['rev-parse', 'HEAD'])
    if head != origin_main:
        message = (
            f'HEAD {head} is not origin/main {origin_main}: check out an up-to-date main, '
            f"because the placements follow HEAD's history and the manifest is written once"
        )
        raise CheckoutNotOnMainError(message)
    changed = run_git(
        repository=repository,
        arguments=[
            'status',
            '--porcelain',
            '--untracked-files=no',
            '--',
            settings.ledger_directory,
        ],
    )
    if changed:
        message = (
            f'tracked files of {settings.ledger_directory}/ differ from HEAD {head}, so the '
            f'placements would not match main:\n{changed}'
        )
        raise CheckoutNotOnMainError(message)
    return head


def migrate(
    *,
    repository: Path,
    worktrees: Sequence[Path],
    bucket: RowBucket,
    benchmarks_directory: Path,
    account_check: Callable[[], None],
) -> MigrationReport:
    """Upload every row and the archive, then the manifest last, then verify.

    Anything skipped (an unreadable row file, an unkeyable row) or in conflict stops the run
    before anything is written: the manifest is permanent, so a row left out now could never be
    placed later.

    Args:
        repository: This repository's checkout.
        worktrees: Other checkouts holding uncommitted row files.
        bucket: The bucket (the fake in every test).
        benchmarks_directory: The old ``.benchmarks/`` directory.
        account_check: Raises unless the credentials are the expected account's
            (``performance_store.check_account``, bound); runs before anything else.

    Returns:
        The report; ``verified`` is True when nothing is wrong.

    """
    plan = plan_migration(repository=repository, worktrees=worktrees, account_check=account_check)
    gathered = plan.gathered
    if gathered.skipped or gathered.conflicts:
        return MigrationReport(
            uploaded={},
            already_there={},
            skipped=gathered.skipped,
            conflicts=gathered.conflicts,
            origin_main=plan.origin_main,
            origin_gh_pages=plan.origin_gh_pages,
            placed=0,
            problems=(
                (
                    'nothing was written: a skipped or conflicting row would be missing from the '
                    'manifest, which is written once; fix them and run again'
                ),
            ),
        )
    archive = archive_sources(benchmarks_directory=benchmarks_directory)
    sources: dict[str, bytes] = {row.object_key: row.body for row in gathered.rows}
    sources.update(archive)
    uploaded: Counter[str] = Counter()
    already_there: Counter[str] = Counter()
    conflicts: list[str] = []
    for key, body in sorted(sources.items()):
        try:
            stored_now = put_row(bucket=bucket, key=key, body=body)
        except ConflictingRowError as error:
            conflicts.append(str(error))
            sources.pop(key)
            continue
        (uploaded if stored_now else already_there)[prefix_of(key=key)] += 1
    placed = placements(rows=gathered.rows)
    if not conflicts:
        text = manifest_text(placements=placed)
        write_manifest(bucket=bucket, text=text)
        sources[PLACEMENTS_KEY] = text.encode('utf-8')
    return MigrationReport(
        uploaded=dict(uploaded),
        already_there=dict(already_there),
        skipped=gathered.skipped,
        conflicts=tuple(conflicts),
        origin_main=plan.origin_main,
        origin_gh_pages=plan.origin_gh_pages,
        placed=0 if conflicts else len(placed),
        problems=tuple(verify(sources=sources, bucket=bucket)),
    )


def report_text(*, report: MigrationReport) -> str:
    """Return the report as printed: counts per prefix, what was left out, verified or not.

    Returns:
        The text (no account number, no bucket name).

    """
    lines = [
        f'origin/main {report.origin_main}',
        f'origin/gh-pages {report.origin_gh_pages}',
    ]
    prefixes = sorted(set(report.uploaded) | set(report.already_there))
    lines.extend(
        f'{prefix}: uploaded {report.uploaded.get(prefix, 0)}, '
        f'already there {report.already_there.get(prefix, 0)}'
        for prefix in prefixes
    )
    lines.append(f'placements in the manifest: {report.placed}')
    lines.extend(f'skipped {entry}' for entry in report.skipped)
    lines.extend(f'conflict {entry}' for entry in report.conflicts)
    lines.extend(f'problem {entry}' for entry in report.problems)
    lines.append('verified' if report.verified else NOT_VERIFIED)
    return '\n'.join(lines) + '\n'


def build_parser() -> argparse.ArgumentParser:
    """Return the command line's parser.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(
        prog='python -m scripts.migrate_performance_rows',
        description=(
            'Copy every measured row and the old benchmarks into the performance bucket, '
            "then verify them. Run it with --dry-run first and compare its counts with today's "
            'page: the placements manifest is written once and never changed. It refuses '
            'unless HEAD is exactly origin/main (after its fetch) and no tracked ledger file '
            'differs from HEAD. Run it before any '
            'Raspberry Pi uploads a row: verification needs each prefix to hold exactly what this '
            'run stored, so an earlier upload reads "not verified" (the extra keys are named). A '
            'skipped row file or a conflict stops a real run before anything is written.'
        ),
    )
    parser.add_argument(
        WORKTREE_ARGUMENT,
        dest='worktrees',
        type=Path,
        action='append',
        default=[],
        help='another checkout of this repository holding uncommitted row files (repeatable)',
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help=(
            'check the account, fetch and gather, print the counts, the worktrees and the '
            'commits, and write nothing to the bucket'
        ),
    )
    return parser


def run_command(*, parsed: argparse.Namespace) -> int:
    """Run a dry run or the migration, printing what it did.

    Returns:
        0 when it is clean (a dry run: nothing skipped or in conflict; a run: every object
        verified); ``ExitCode.UNUSABLE_INPUT`` otherwise.

    """
    store_target = target()
    account_check = partial(
        check_account, store_target=store_target, credentials=CredentialSource.PROFILE
    )
    benchmarks_directory = PROJECT_ROOT / BENCHMARKS_DIRECTORY
    if parsed.dry_run:
        plan = plan_migration(
            repository=PROJECT_ROOT, worktrees=parsed.worktrees, account_check=account_check
        )
        archive_files = len(archive_sources(benchmarks_directory=benchmarks_directory))
        sys.stdout.write(dry_run_text(plan=plan, archive_files=archive_files))
        blocked = plan.gathered.skipped or plan.gathered.conflicts
        return ExitCode.UNUSABLE_INPUT if blocked else ExitCode.SUCCESS
    report = migrate(
        repository=PROJECT_ROOT,
        worktrees=parsed.worktrees,
        bucket=open_bucket(store_target=store_target, credentials=CredentialSource.PROFILE),
        benchmarks_directory=benchmarks_directory,
        account_check=account_check,
    )
    sys.stdout.write(report_text(report=report))
    return ExitCode.SUCCESS if report.verified else ExitCode.UNUSABLE_INPUT


def main(arguments: list[str] | None = None) -> int:
    """Run the migration against the real bucket (or ``--dry-run``: write nothing).

    Returns:
        0 when it is clean; non-zero otherwise (``not verified`` on standard output, or the
        reason on standard error).

    """
    try:
        return run_command(parsed=build_parser().parse_args(arguments))
    except MissingTargetSettingError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.OPTIONS_REFUSED
    except (StoreRequestError, MissingRowError) as error:
        sys.stderr.write(f'{error}\n{NOT_VERIFIED}\n')
        return ExitCode.SERVICE_UNAVAILABLE
    # Not a service failure: a refused account or worktree, a differing manifest, a git failure
    except (
        NotACheckoutError,
        CheckoutNotOnMainError,
        ManifestMismatchError,
        RuntimeError,
    ) as error:
        sys.stderr.write(f'{error}\n{NOT_VERIFIED}\n')
        return ExitCode.UNUSABLE_INPUT


if __name__ == '__main__':
    sys.exit(main())
