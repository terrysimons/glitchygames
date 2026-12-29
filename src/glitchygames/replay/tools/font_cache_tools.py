"""The ``font-cache-*`` and ``font-credits`` tools: thin commands over the font cache's API.

plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 13 (the owner's decisions 7, 10,
14 and 15). The logic is ``fonts.font_cache``'s (``inventory``, ``verify``, ``clear``, ``fill``,
whose docstring's rules 7 to 10 are the contract) and ``fonts.credits.font_credits``; these only
find the root, the faces and the games, call it and print what it says, one line each on standard
output. Each is a registry tool, so both forms exist, as the ``sound-cache-*`` tools' do (what the
two families share is glitchygames/replay/tools/cache_tools.py):

- ``<game> --font-cache-<action>`` works on that game's faces: its declared fonts
  (``resolver.declared_font_ids``: ``Scene.FONTS`` and a catalog ``--font-name``) and its own
  catalog's faces. No tool runs the game's scenes: each runs in place of the game, from
  ``GameEngine.__init__``.
- ``glitchygames font-cache-<action> --game GAME`` runs each named game that way, as a child.
- ``glitchygames font-cache-<action>`` with no game: ``list``, ``verify`` and ``clear`` work on
  the whole font cache; ``fill`` runs the project's ``[tool.glitchygames] games``, each as a
  child, and then fills every font the project's goldens and bundled demos record in their
  ``fonts`` headers (``replay.driver.recorded_fonts``, the reader a replay uses), fallback faces
  included, so CI can replay them: a replay never downloads (Task 11's refusal names this fill).

The rules:

1. The root is ``GLITCHYGAMES_FONT_CACHE_ROOT``'s (``font_cache.font_cache_root``; children inherit
   it). With it empty there is no disk cache: each cache tool says so and exits
   ``ExitCode.OPTIONS_REFUSED`` before it looks up or starts any game. The tools that write
   (``clear``, ``fill``) refuse the same way, naming the variable, on a read-only root
   (``font_cache`` rule 11: the suite's filled cache); ``list`` and ``verify`` read it.
2. ``font-cache-fill`` downloads even with ``--no-font-downloads`` (decision 7: the fill is the
   request). Only ``GLITCHYGAMES_FONT_DOWNLOADS=never`` stops it (or a value it refuses), with
   ``ExitCode.OPTIONS_REFUSED``, before anything is copied, any game started or any client made.
3. A game's fill asks for its declared fonts and the engine's core faces
   (``catalog.CORE_FACE_IDS``: every face of the twelve core families, the owner's), each
   built by ``resolver.face_request``, whether it is cached or not: the API fills only what it is
   asked for. The command's recorded fonts are each record's file by its SHA-256, or its
   fallback face (pygame's own font needs nothing).
4. A fetch-only face (its license forbids our redistributing it) is fetched only when its terms
   were accepted: ``--accept-terms FACE_ID`` naming it (the operator's yes), passed to the API's
   ``accepted_terms``, which refuses it otherwise. The player's remembered consent file keeps only
   "don't ask again" answers (glitchygames/loading/loader.py rule 2): a face the player said yes to
   was downloaded then, and a fill counts it kept, so no other remembered yes exists.
5. A fill reports, from the API's result, what it kept, copied and fetched, and each face it
   could not make ready, one line each with every reason (the download session logs its failures
   at INFO only), and a fetch-only face whose terms were not accepted; any of these exits
   ``ExitCode.SERVICE_UNAVAILABLE``, so CI fails. A copied face whose missing license artifact
   was then downloaded counts as fetched (``font_cache`` rule 10).
6. A game's clear removes its faces' cache files but never a face another project game declares
   or an engine core face (``keep_font_ids``), so one game's clear never breaks another offline.
   It asks each other game of the project (``[tool.glitchygames] games``, read from the project
   the current directory is in, as ``--verify`` finds it) which fonts it declares, by starting it
   with ``--font-cache-list --declared-fonts`` (a hidden option: it prints the ids, one per
   line) and reading its standard output, waiting at most the project's
   ``game-timeout-seconds`` for each, as ``verify`` does. A game it cannot ask (or that does not
   answer in time) stops the clear before anything is removed. The command with no game clears
   the whole cache. No clear forgets the player's remembered consent (``font_cache`` rule 9).
7. ``verify`` exits ``ExitCode.UNUSABLE_INPUT`` when it found a damaged file; ``font-credits``
   when a game declares an id no catalog holds, as every tool does for a catalog it cannot read.
8. ``font-credits`` lists each face's designer and copyright line (``font_notices``), then
   under it the credit text its license requires players to see (``font_credits``): on a game,
   its declared and own-catalog faces; with no game, every engine face. It reads no cache root
   to start (a fetched artifact is read from it when there is one).
9. Downloads go only through the injected client factory (``client_factory``, defaulting to
   ``fetch.font_client``: the handler seam a test gives its host doubles through). ``fetch`` is
   imported only when a fill starts: this module is on every game's import path (the tool
   registry), and ``fetch`` imports httpx2, which the browser bundle does not install.

Only ``fill`` with no game reads the project's settings on the command (``--project-root`` is the
project); a game's ``clear`` reads them in its own process (rule 6).
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING, Any

from glitchygames.__main__ import PYGAME_BANNER_VARIABLE
from glitchygames.bundled_demos import bundled_demos
from glitchygames.checks import required
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import CORE_FACE_IDS, engine_catalog
from glitchygames.fonts.credits import UnknownFontError, font_credits, font_notices
from glitchygames.fonts.downloads import (
    FontDownloadsVariableError,
    reason_the_variable_forbids_font_downloads,
)
from glitchygames.fonts.font_cache import (
    FONT_CACHE_ROOT_VARIABLE,
    clear,
    fill,
    font_cache_root,
    inventory,
    reason_the_cache_cannot_store,
    verify,
)
from glitchygames.fonts.resolver import (
    PYGAME_DEFAULT_FACE_ID,
    declared_font_ids,
    face_request,
    game_catalog,
    game_font_package,
)
from glitchygames.process import OutputCapture, TimeoutExpired, run_command
from glitchygames.replay.driver import recorded_fonts
from glitchygames.replay.tools.cache_tools import (
    CacheRoot,
    cache_command,
    game_root_or_refusal,
    kilobytes,
    run_each_game,
    say_line,
)
from glitchygames.replay.tools.children import (
    UnknownGameError,
    recorded_game_module,
    resolve_game,
)
from glitchygames.replay.tools.identity import console_script_identity, game_identity
from glitchygames.replay.tools.measure import combined_exit_code
from glitchygames.replay.tools.recordings import golden_paths
from glitchygames.replay.tools.settings import ProjectSettingsError, load_project_settings
from glitchygames.replay.tools.traces import refused, say
from glitchygames.replay.tools.verify import verify_project_root
from glitchygames.scenes import Scene
from glitchygames.tracing import TraceReader

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from glitchygames.fonts.catalog import FontCatalog
    from glitchygames.fonts.credits import FontCredit, FontNotice
    from glitchygames.fonts.fetch import FontClient
    from glitchygames.fonts.font_cache import (
        FontCacheInventory,
        FontClearReport,
        FontFillReport,
        FontVerifyReport,
    )
    from glitchygames.fonts.resolver import FontRequest
    from glitchygames.replay.tools.registry import Tool
    from glitchygames.replay.tools.settings import ProjectSettings

NO_ROOT_MESSAGE = (
    f'{FONT_CACHE_ROOT_VARIABLE} is empty, so there is no font cache (unset it for the '
    "platform's cache folder, or give it a folder)"
)
# Rule 6: the hidden option a game's clear starts another game with, and its tool's flag
DECLARED_FONTS_FLAG = '--declared-fonts'
LIST_FLAG = '--font-cache-list'

type ClientFactory = Callable[[], FontClient]


def _cache(*, writes: bool = False) -> CacheRoot:
    """The font cache's root now (``font_cache.font_cache_root``, read at call time).

    Args:
        writes: Whether the tool writes or removes files: then a read-only root (rule 1) counts
            as no root, its reason the message.

    Returns:
        The root and why it may be missing.
    """
    root = font_cache_root()
    if writes and root is not None:
        cannot_store = reason_the_cache_cannot_store(root=root)
        if cannot_store is not None:
            return CacheRoot(root=None, missing_message=cannot_store)
    return CacheRoot(root=root, missing_message=NO_ROOT_MESSAGE)


# --- What each action says (one place, for the game flag and the command alike) ---


def describe_inventory(found: FontCacheInventory) -> list[str]:
    """One line per cache file, its license artifacts apart, then the total (``font-cache-list``).

    Returns:
        The lines.
    """
    lines = [
        f'{item.font_id} {item.format}: {item.path} ({kilobytes(item.size_bytes)})'
        f'{"" if item.cataloged else " (in no catalog)"}'
        for item in found.files
    ]
    lines.extend(
        f'{item.font_id} license artifact: {item.path} ({kilobytes(item.size_bytes)})'
        f'{"" if item.cataloged else " (in no catalog)"}'
        for item in found.artifacts
    )
    lines.append(
        f'total: {len(found.files)} font files and {len(found.artifacts)} license artifacts, '
        f'{kilobytes(found.total_bytes)} in {found.root}'
    )
    return lines


def describe_verify(report: FontVerifyReport) -> list[str]:
    """Each damaged file and why, each file no catalog pins, then the counts (``verify``).

    Returns:
        The lines.
    """
    lines = [f'{damaged.path}: {damaged.reason}' for damaged in report.damaged]
    lines.extend(f'{path}: in no catalog, so not checked' for path in report.uncataloged)
    lines.append(
        f'checked {report.checked} font cache files: {len(report.damaged)} damaged, '
        f'{len(report.uncataloged)} in no catalog'
    )
    return lines


def describe_clear(report: FontClearReport) -> str:
    """What a clear removed (``font-cache-clear``).

    Returns:
        The line.
    """
    return f'removed {report.removed_files} font cache files ({kilobytes(report.freed_bytes)})'


def describe_fill(report: FontFillReport) -> list[str]:
    """Each face copied and fetched, each one not made ready and why, then the counts (rule 5).

    Returns:
        The lines.
    """
    lines = [f'copied {font_id} from its bundled file' for font_id in report.copied]
    lines.extend(f'fetched {font_id}' for font_id in report.fetched)
    lines.extend(
        f'{failure.font_id}: could not be made ready: {"; ".join(failure.reasons)}'
        for failure in report.failures
    )
    lines.extend(
        f'{font_id}: not fetched: its license forbids our redistributing it, so it is fetched '
        f'only with its terms accepted (--accept-terms {font_id})'
        for font_id in report.terms_not_accepted
    )
    unavailable = len(report.failures) + len(report.terms_not_accepted)
    lines.append(
        f'font cache fill: {len(report.already_kept)} already kept, {len(report.copied)} '
        f'copied, {len(report.fetched)} fetched, {unavailable} unavailable'
    )
    return lines


def fill_exit_code(report: FontFillReport) -> ExitCode:
    """How a fill exits: unavailable when any face asked for is not ready (rule 5).

    Returns:
        ``ExitCode.SERVICE_UNAVAILABLE`` for a failure or a fetch-only face left alone, else
        ``ExitCode.SUCCESS``.
    """
    if report.failures or report.terms_not_accepted:
        return ExitCode.SERVICE_UNAVAILABLE
    return ExitCode.SUCCESS


def describe_credits(notices: Sequence[FontNotice], *, found: Sequence[FontCredit]) -> list[str]:
    """Each face, designer and copyright line, its credit text indented under it (``font-credits``).

    Args:
        notices: Every face asked about, in order (``font_notices``).
        found: The credits their licenses require shown (``font_credits``).

    Returns:
        The lines: per face its heading, its copyright line and its credit text (each indented,
        when it has one), then how many need a credit shown.
    """
    credit_texts = {credit.font_id: credit.text for credit in found}
    lines: list[str] = []
    for notice in notices:
        lines.append(
            f'{notice.family} ({notice.font_id}, {notice.license}), designed by {notice.designer}'
        )
        if notice.copyright is not None:
            lines.append(f'    {notice.copyright}')
        lines.extend(
            f'    {line}' if line else ''
            for line in credit_texts.get(notice.font_id, '').splitlines()
        )
    lines.append(f'{len(found)} of {len(notices)} faces need a credit shown to players')
    return lines


def _say_credits(*, font_ids: Sequence[str], catalogs: Sequence[FontCatalog]) -> None:
    """Print the faces' notices and credits (``describe_credits``).

    An id in none of the catalogs propagates ``font_notices``' ``UnknownFontError``.
    """
    _say_lines(
        describe_credits(
            font_notices(font_ids=font_ids, catalogs=catalogs),
            found=font_credits(font_ids=font_ids, catalogs=catalogs),
        )
    )


def _say_lines(lines: Iterable[str]) -> None:
    for line in lines:
        say_line(line)


# --- The faces a game works on, and the fill's refusal ---


def _scene_class(game: type[Scene] | Scene) -> type[Scene]:
    return type(game) if isinstance(game, Scene) else game


def game_faces(
    *, game: type[Scene] | Scene, options: dict[str, Any]
) -> tuple[tuple[str, ...], tuple[FontCatalog, ...]]:
    """The faces a game's tools work on, and the catalogs that pin them.

    Args:
        game: The game (its class, or a scene of it).
        options: The game's parsed options (``font_name``: ``--font-name``).

    Returns:
        Its declared fonts then its own catalog's faces (lower case, each once), and its own
        catalog (when it has one) before the engine's. A game catalog that cannot be read
        propagates ``OSError``, one that is not valid ``ValueError``, and an id no catalog holds
        ``UnknownFontError`` (a ``ValueError``): each tool refuses them.
    """
    scene_class = _scene_class(game)
    own = game_catalog(game_package=game_font_package(game_class=scene_class))
    declared = declared_font_ids(game_class=scene_class, font_name_option=options.get('font_name'))
    own_faces = () if own is None else tuple(entry.id for entry in own.fonts)
    catalogs = (engine_catalog(),) if own is None else (own, engine_catalog())
    return tuple(dict.fromkeys((*declared, *own_faces))), catalogs


def fill_refusal() -> str | None:
    """Say why no fill may run now (rules 1 and 2), before anything is started.

    Returns:
        Why, or None when a fill may run.
    """
    cache = _cache(writes=True)
    if cache.root is None:
        return cache.missing_message
    try:
        return reason_the_variable_forbids_font_downloads()
    except FontDownloadsVariableError as error:
        return str(error)


def _fill_requests(
    *, wanted: Iterable[tuple[str, str | None]], game_package: str | None, where: str
) -> tuple[list[FontRequest], list[str]]:
    """Build a fill's requests (``resolver.face_request``), and a note for each face left out.

    Args:
        wanted: Each face, with the SHA-256 of the file wanted or None for resolution's file.
        game_package: The game whose catalog is asked first, or None.
        where: Who wants them, for the notes (the game, a recording's path).

    Returns:
        The requests, and one line per face that has nothing a fill can make ready.
    """
    requests: list[FontRequest] = []
    notes: list[str] = []
    for font_id, sha256 in wanted:
        try:
            request = face_request(font_id=font_id, game_package=game_package, sha256=sha256)
        except UnknownFontError:
            notes.append(f'{where}: {font_id}: no catalog holds it, so nothing is filled')
            continue
        if request is None:
            notes.append(
                f'{where}: {font_id}: no catalog lists a file of it a fill can make ready here'
                if sha256 is None
                else f'{where}: {font_id}: no catalog lists its recorded file any more (a '
                "rebaseline draws it with today's file), so nothing is filled"
            )
            continue
        requests.append(request)
    return requests, notes


def _fill_and_report(
    *,
    requests: Sequence[FontRequest],
    accepted_terms: frozenset[str],
    client_factory: ClientFactory | None,
) -> ExitCode:
    """Fill the cache with the requests and report what the API says (rule 5).

    Returns:
        ``fill_exit_code``'s.
    """
    if client_factory is None:
        # Rule 9: imported only now, so no game's import (the browser's) loads httpx2
        from glitchygames.fonts.fetch import font_client

        client_factory = font_client
    report = fill(
        root=font_cache_root(),
        requests=requests,
        client_factory=client_factory,
        accepted_terms=accepted_terms,
    )
    _say_lines(describe_fill(report))
    return fill_exit_code(report)


def _accepted_terms(named: list[str] | None) -> frozenset[str]:
    """The faces ``--accept-terms`` named (none when it was not given), lower case as ids are.

    Returns:
        The ids.
    """
    return frozenset(font_id.lower() for font_id in named or ())


# --- The game flags: one game's faces ---


def _game_action(
    *,
    flag: str,
    game: type[Scene] | Scene,
    options: dict[str, Any],
    action: Callable[[Path, tuple[str, ...], tuple[FontCatalog, ...]], ExitCode],
    writes: bool = False,
) -> ExitCode:
    """Run an action on one game's faces, once the root and the faces are found.

    Args:
        flag: The game flag, for messages.
        game: The game.
        options: The game's parsed options.
        action: What to do with the root, the game's face ids and its catalogs.
        writes: Whether the action writes or removes files (``_cache``'s).

    Returns:
        The action's exit code, or the refusal.
    """
    root = game_root_or_refusal(cache=_cache(writes=writes), flag=flag)
    if isinstance(root, ExitCode):
        return root
    try:
        font_ids, catalogs = game_faces(game=game, options=options)
    except (OSError, ValueError) as error:
        return refused(message=f'{flag}: {error}', exit_code=ExitCode.UNUSABLE_INPUT)
    return action(root, font_ids, catalogs)


def font_cache_list_on_the_game(*, options: dict[str, Any], game: type[Scene] | Scene) -> ExitCode:
    """Run ``--font-cache-list`` on a game: its faces' cache files.

    With the hidden ``--declared-fonts`` (rule 6), print only its declared font ids, one per line.

    Returns:
        ``ExitCode.SUCCESS``; the refusal without a disk cache; ``ExitCode.UNUSABLE_INPUT``
        for a catalog that cannot be read or an id no catalog holds.
    """
    if options.get('declared_fonts'):
        try:
            declared = declared_font_ids(
                game_class=_scene_class(game), font_name_option=options.get('font_name')
            )
        except UnknownFontError as error:
            return refused(message=f'{LIST_FLAG}: {error}', exit_code=ExitCode.UNUSABLE_INPUT)
        _say_lines(declared)
        return ExitCode.SUCCESS

    def list_files(
        root: Path, font_ids: tuple[str, ...], catalogs: tuple[FontCatalog, ...]
    ) -> ExitCode:
        _say_lines(describe_inventory(inventory(root=root, catalogs=catalogs, font_ids=font_ids)))
        return ExitCode.SUCCESS

    return _game_action(flag=LIST_FLAG, game=game, options=options, action=list_files)


def font_cache_verify_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--font-cache-verify`` on a game: read its faces' cache files back.

    Returns:
        ``ExitCode.SUCCESS``, ``ExitCode.UNUSABLE_INPUT`` for a damaged file (or a game whose
        faces cannot be found), or the refusal without a disk cache.
    """

    def check(root: Path, font_ids: tuple[str, ...], catalogs: tuple[FontCatalog, ...]) -> ExitCode:
        report = verify(root=root, catalogs=catalogs, font_ids=font_ids)
        _say_lines(describe_verify(report))
        return ExitCode.UNUSABLE_INPUT if report.damaged else ExitCode.SUCCESS

    return _game_action(flag='--font-cache-verify', game=game, options=options, action=check)


def other_games_declared_fonts(*, game: type[Scene] | Scene) -> frozenset[str] | ExitCode:
    """Ask every other game of the project which fonts it declares (rule 6).

    Args:
        game: This game (left out: its own faces are the ones to clear).

    Returns:
        The ids the others declare; or the refusal (logged): ``ExitCode.UNUSABLE_INPUT`` for
        settings that cannot be read, ``ExitCode.OPTIONS_REFUSED`` for a game that names
        nothing, ``ExitCode.INTERNAL_ERROR`` for a game that did not answer within the project's
        ``game-timeout-seconds`` (stopped), or the exit code of a game that could not say.
    """
    flag = '--font-cache-clear'
    project_root = verify_project_root(given=None)
    try:
        settings = load_project_settings(project_root=project_root)
    except ProjectSettingsError as error:
        return refused(message=f'{flag}: {error}', exit_code=ExitCode.UNUSABLE_INPUT)
    this_game = game_identity(game=game).console_script
    declared: set[str] = set()
    for other in settings.games:
        if other == this_game:
            continue
        cannot_ask = (
            f"{flag}: nothing is removed, since {other}'s declared fonts (which it must keep) "
            'cannot be read'
        )
        try:
            launch = resolve_game(game=other, project_root=project_root)
        except UnknownGameError as error:
            return refused(message=f'{cannot_ask}: {error}', exit_code=ExitCode.OPTIONS_REFUSED)
        try:
            finished = run_command(
                command=[*launch.command, LIST_FLAG, DECLARED_FONTS_FLAG],
                # pygame's banner hidden, so the standard output is the ids alone
                environment={**os.environ, PYGAME_BANNER_VARIABLE: '1'},
                # As verify and measure bound each game they start: an editor or a server
                # among the games never hangs the clear
                timeout_seconds=settings.game_timeout_seconds,
                capture_output=OutputCapture.APART,
                working_directory=project_root,
            )
        except TimeoutExpired:
            return refused(
                message=(
                    f'{cannot_ask}: it did not answer within {settings.game_timeout_seconds:g} '
                    'seconds ([tool.glitchygames] game-timeout-seconds), so it was stopped'
                ),
                exit_code=ExitCode.INTERNAL_ERROR,
            )
        if finished.returncode != ExitCode.SUCCESS:
            sys.stderr.write(finished.stderr or '')
            return refused(
                message=f'{cannot_ask}: it exited {finished.returncode}',
                exit_code=combined_exit_code(statuses=[finished.returncode]),
            )
        declared.update(line.strip() for line in (finished.stdout or '').splitlines())
    declared.discard('')
    return frozenset(declared)


def font_cache_clear_on_the_game(*, options: dict[str, Any], game: type[Scene] | Scene) -> ExitCode:
    """Run ``--font-cache-clear`` on a game: remove its faces' cache files, keeping shared ones.

    Returns:
        ``ExitCode.SUCCESS``; the refusal without a disk cache; ``ExitCode.UNUSABLE_INPUT`` for
        a game whose faces cannot be found; or ``other_games_declared_fonts``' refusal.
    """

    def remove(
        root: Path, font_ids: tuple[str, ...], catalogs: tuple[FontCatalog, ...]
    ) -> ExitCode:
        del catalogs
        others = other_games_declared_fonts(game=game)
        if isinstance(others, ExitCode):
            return others
        keep = others | set(CORE_FACE_IDS)
        say_line(describe_clear(clear(root=root, font_ids=font_ids, keep_font_ids=keep)))
        kept = [font_id for font_id in font_ids if font_id in keep]
        if kept:
            say_line(
                f'kept {", ".join(kept)}: an engine core face or another project game uses each'
            )
        return ExitCode.SUCCESS

    return _game_action(
        flag='--font-cache-clear', game=game, options=options, action=remove, writes=True
    )


def font_cache_fill_on_the_game(
    *,
    options: dict[str, Any],
    game: type[Scene] | Scene,
    client_factory: ClientFactory | None = None,
) -> ExitCode:
    """Run ``--font-cache-fill`` on a game: make its declared fonts and the core faces ready.

    Args:
        options: The game's parsed options (``accept_terms``, ``font_name``).
        game: The game.
        client_factory: Makes the downloads' client (rule 9: a test's host doubles; None is
            ``fetch.font_client``).

    Returns:
        ``fill_exit_code``'s; ``ExitCode.OPTIONS_REFUSED`` with no disk cache or downloads set
        to ``never``; ``ExitCode.UNUSABLE_INPUT`` for an id no catalog holds.
    """
    flag = '--font-cache-fill'
    refusal = fill_refusal()
    if refusal is not None:
        return refused(message=f'{flag}: {refusal}', exit_code=ExitCode.OPTIONS_REFUSED)
    scene_class = _scene_class(game)
    try:
        declared = declared_font_ids(
            game_class=scene_class, font_name_option=options.get('font_name')
        )
    except UnknownFontError as error:
        return refused(message=f'{flag}: {error}', exit_code=ExitCode.UNUSABLE_INPUT)
    requests, notes = _fill_requests(
        wanted=((font_id, None) for font_id in dict.fromkeys((*declared, *CORE_FACE_IDS))),
        game_package=game_font_package(game_class=scene_class),
        where=scene_class.__name__,
    )
    _say_lines(notes)
    return _fill_and_report(
        requests=requests,
        accepted_terms=_accepted_terms(options.get('accept_terms')),
        client_factory=client_factory,
    )


def font_credits_on_the_game(*, options: dict[str, Any], game: type[Scene] | Scene) -> ExitCode:
    """Run ``--font-credits`` on a game: the credits its declared and own-catalog faces need.

    Returns:
        ``ExitCode.SUCCESS``, or ``ExitCode.UNUSABLE_INPUT`` for an id no catalog holds (or a
        catalog that cannot be read).
    """
    try:
        font_ids, catalogs = game_faces(game=game, options=options)
    except (OSError, ValueError) as error:
        return refused(message=f'--font-credits: {error}', exit_code=ExitCode.UNUSABLE_INPUT)
    _say_credits(font_ids=font_ids, catalogs=catalogs)
    return ExitCode.SUCCESS


# --- The commands ---


def _command(
    *,
    tool: Tool,
    arguments: argparse.Namespace,
    whole_root: Callable[[Path], int],
    writes: bool = False,
) -> int:
    """Run a command over the font cache's root (``cache_tools.cache_command``).

    Args:
        tool: The tool.
        arguments: The subcommand's parsed arguments.
        whole_root: What it does with no game named, given the root.
        writes: Whether it writes or removes files (``_cache``'s).

    Returns:
        The exit code.
    """
    return cache_command(
        tool=tool,
        arguments=arguments,
        cache=_cache(writes=writes),
        whole_root=whole_root,
    )


def font_cache_list_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames font-cache-list [--game GAME ...]``.

    Returns:
        The exit code.
    """
    del game_arguments

    def list_files(root: Path) -> int:
        _say_lines(describe_inventory(inventory(root=root, catalogs=(engine_catalog(),))))
        return ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=list_files)


def font_cache_verify_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames font-cache-verify [--game GAME ...]``.

    With no game only the engine's catalog pins files: a game's own faces are checked through
    the game (``--game``).

    Returns:
        The exit code (``ExitCode.UNUSABLE_INPUT`` for a damaged file).
    """
    del game_arguments

    def check(root: Path) -> int:
        report = verify(root=root, catalogs=(engine_catalog(),))
        _say_lines(describe_verify(report))
        return ExitCode.UNUSABLE_INPUT if report.damaged else ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=check)


def font_cache_clear_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames font-cache-clear [--game GAME ...]`` (no game: every cache file).

    Returns:
        The exit code.
    """
    del game_arguments

    def remove(root: Path) -> int:
        say_line(describe_clear(clear(root=root)))
        return ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=remove, writes=True)


def project_recordings(
    *, project_root: Path, settings: ProjectSettings, games: Sequence[str]
) -> list[Path]:
    """The project's goldens, then the demos bundled in its games' packages.

    Args:
        project_root: The project.
        settings: Its settings (``golden-globs``).
        games: Its games; a console script names its package, another form has no demos found.

    Returns:
        The recordings' paths.
    """
    packages: list[str] = []
    for game in games:
        try:
            packages.append(console_script_identity(console_script=game).package)
        except KeyError:
            continue
    demos = [demo.path for demo in bundled_demos(packages=tuple(packages))]
    return [*golden_paths(settings=settings, project_root=project_root), *demos]


def _recorded_requests(*, path: Path) -> tuple[list[FontRequest], list[str]] | str:
    """Build the requests for one recording's ``fonts`` (rule 3).

    Returns:
        The requests and the notes for faces left out, or why the recording cannot be read.
    """
    try:
        with TraceReader(path=path) as reader:
            records = recorded_fonts(header=reader.header)
    # A TraceFormatError is a ValueError
    except (OSError, ValueError) as error:
        return f'{path}: its recorded fonts cannot be read: {error}'
    try:
        game_package: str | None = recorded_game_module(path=path).partition('.')[0]
    except KeyError:
        game_package = None
    wanted = [
        (record.font_id, record.sha256)
        if record.sha256 is not None
        else (required(record.fallback_id, what=f'the fallback face of {record.font_id!r}'), None)
        for record in records
        if record.fallback_id != PYGAME_DEFAULT_FACE_ID
    ]
    return _fill_requests(wanted=wanted, game_package=game_package, where=str(path))


def fill_recorded_fonts(
    *,
    project_root: Path,
    settings: ProjectSettings,
    games: Sequence[str],
    accepted_terms: frozenset[str],
    client_factory: ClientFactory | None,
) -> ExitCode:
    """Fill every font the project's goldens and bundled demos record (rule 3).

    Returns:
        ``fill_exit_code``'s, or ``ExitCode.UNUSABLE_INPUT`` first when a recording's fonts
        cannot be read (each named).
    """
    requests: list[FontRequest] = []
    statuses: list[int] = []
    for path in project_recordings(project_root=project_root, settings=settings, games=games):
        found = _recorded_requests(path=path)
        if isinstance(found, str):
            say_line(found)
            statuses.append(ExitCode.UNUSABLE_INPUT)
            continue
        recorded, notes = found
        _say_lines(notes)
        requests.extend(recorded)
    statuses.append(
        _fill_and_report(
            requests=requests, accepted_terms=accepted_terms, client_factory=client_factory
        )
    )
    return combined_exit_code(statuses=statuses)


def font_cache_fill_command(
    *,
    tool: Tool,
    arguments: argparse.Namespace,
    game_arguments: list[str],
    client_factory: ClientFactory | None = None,
) -> int:
    """Run ``glitchygames font-cache-fill [--accept-terms FACE_ID ...] [--game GAME ...]``.

    Default: the project's ``[tool.glitchygames] games``, then its recordings' fonts (rule 3).

    Returns:
        The combined exit code; ``ExitCode.OPTIONS_REFUSED`` first with no disk cache or
        downloads set to ``never``.
    """
    del game_arguments
    refusal = fill_refusal()
    if refusal is not None:
        say(tool=tool, message=refusal)
        return ExitCode.OPTIONS_REFUSED

    def fill_recordings(root: Path, settings: ProjectSettings, games: list[str]) -> int:
        del root
        return fill_recorded_fonts(
            project_root=arguments.project_root,
            settings=settings,
            games=games,
            accepted_terms=_accepted_terms(arguments.accept_terms),
            client_factory=client_factory,
        )

    return cache_command(
        tool=tool,
        arguments=arguments,
        cache=_cache(),
        whole_root=None,
        after_the_games=fill_recordings,
    )


def font_credits_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames font-credits [--game GAME ...]`` (no game: every engine face).

    Returns:
        The exit code.
    """
    del game_arguments
    named: list[str] | None = arguments.game
    if named is not None:
        return run_each_game(tool=tool, arguments=arguments, games=named)
    engine = engine_catalog()
    font_ids = [entry.id for entry in engine.fonts]
    _say_credits(font_ids=font_ids, catalogs=(engine,))
    return ExitCode.SUCCESS
