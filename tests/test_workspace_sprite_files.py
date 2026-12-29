"""Every actual sprite file in the repository passes the engine's checks of a sprite file.

The sprite files are discovered, not listed (tests/repository_sprite_files.py): every file the
repository tracks whose content is a sprite's (``[sprite]``, ``kind = "sprite"`` or animation
frames; ``glitchygames.testing.sprite_files.repository_sprite_files``), wherever it lives: games,
demos, Bitmappy, the engine's assets, test fixtures, ``scripts/`` and QuickLook. So a sprite that
moves, or a new member's, is checked without anyone adding it (Drawing Fire's soldier dropped out
of the checks once when it left examples/: the Part 2 draft audit's M5). Only the listed files are
left out, each by exact path with its reason (tests/repository_sprite_files.py: the legacy fixtures,
QuickLook's edge cases, a non-sprite); every other one is an actual sprite file and gets every
check (plans/2026-11-25-sprite-cleanup.md, Task 1).

The checks are glitchygames.testing.sprite_files, which the engine runs on its own sprites
(tests/sprites/test_engine_sprite_files.py); a member may also run them from its own tests
(Papyrus's, and Bitmappy's sprite library), with checks of its own beside them.

The checks the sprite audit found missing (the plan's Task 2) fail on today's files. Each such
test holds its check to an explicit known-failure list (tests/known_sprite_failures.py): a new
failing file fails, a listed file that passes fails until its entry is removed, and a listed path
that is no actual sprite file fails, so the lists only shrink as the plan's tasks land.

The files are read from the source tree by path: nothing here imports a member.
"""

from __future__ import annotations

import difflib
import tomllib
from pathlib import Path

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import BitmappySprite, animated, sprite_toml
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.bitmappy_sprite import _glyph_colors
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.frame_surface import build_frame_surface
from glitchygames.sprites.pixel_utils import (
    create_surface_from_colors,
    extract_pixel_colors,
    rgba_pixels_of,
)
from glitchygames.sprites.pixel_utils import surface_rgba_pixels as pixel_surface_rgba_pixels
from glitchygames.sprites.sprite_text import (
    sprite_to_text,
    surface_rgba_pixels,
)
from glitchygames.sprites.sprite_toml import (
    parse_sprite_toml,
    split_sprite_text,
    write_sprite_toml,
)
from glitchygames.testing import sprite_files
from tests.known_sprite_failures import (
    COLOR_KEYS_ARE_DECLARED,
    EVERY_PALETTE_ENTRY_IS_DRAWN,
    FRAME_INTERVALS_ARE_WHOLE_SIXTIETHS,
    HEADER_HAS_THE_CURRENT_VERSION,
    KNOWN_SPRITE_FAILURES,
    NO_BYTE_IDENTICAL_COPIES,
    NO_KEY_STAND_IN,
    PALETTE_COLORS_ARE_UNIQUE,
    SAVE_KEEPS_THE_PARSED_DOCUMENT,
    TEXT_IS_IN_THE_WRITERS_LAYOUT,
    TRANSITION_CONDITIONS_HAVE_NO_FLOAT_LITERALS,
    TRANSPARENCY_KEY_ENTRY_IS_PRESENT,
    WRITER_ROUND_TRIP_KEEPS_THE_TEXT,
    KnownSpriteFailures,
    check_against_known_failures,
)
from tests.ledger_repositories import git
from tests.legacy_sprite_fixtures import legacy_sprite_fixture_files
from tests.repository_sprite_files import (
    LISTED_SPRITE_FILES,
    NOT_SPRITE_FILES,
    PROJECT_ROOT,
    QUICKLOOK_EDGE_CASE_SPRITE_FILES,
    QUICKLOOK_OLD_STYLE_GOLDEN_SPRITE_FILES,
    REPOSITORY_ACTUAL_ANIMATED_SPRITE_FILES,
    REPOSITORY_ACTUAL_SPRITE_FILES,
    REPOSITORY_SPRITE_FILES,
    repository_sprite_file_id,
)
from tests.sprites.frame_surface_reference import (
    canonical_pixels_per_pixel,
    canvas_surface_pixel_by_pixel,
    extract_pixel_colors_per_pixel,
    frame_pixels_per_pixel,
    frame_surface_pixel_by_pixel,
    glyph_colors_per_pixel,
    glyph_rows_of_pixels,
    inflate_pixel_by_pixel,
    loaded_image_pixel_by_pixel,
    rgba_pixels_per_pixel,
    surface_identity,
    surface_pixels_per_pixel,
    toml_chars_per_pixel,
)
from tests.workspace_sprite_files import (
    MEMBER_ANIMATED_SPRITE_FILES,
    MEMBER_SPRITE_FILES,
    member_sprite_files,
    sprite_file_id,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BITMAPPY_LIBRARY_PREFIX = 'apps/bitmappy/src/bitmappy/resources/sprites/'
# Every actual sprite file (tests/repository_sprite_files.py): every tracked sprite file found by
# content, all but the listed ones (tests/repository_sprite_files.py)
ACTUAL_SPRITE_FILES = REPOSITORY_ACTUAL_SPRITE_FILES
ACTUAL_ANIMATED_SPRITE_FILES = REPOSITORY_ACTUAL_ANIMATED_SPRITE_FILES
LEGACY_FIXTURE_FILES = frozenset(legacy_sprite_fixture_files())
# The sprite audit's counts (.ledger/triage-tools/sprite-audit/report.md, 2026-11-25): 181 actual
# sprite files besides the 3 legacy fixtures, one of them untracked (the Zombies demo's, which a
# tracked-files discovery does not find), so 180 tracked, less Bitmappy's slime_jump.toml, a copy of
# slime-jump.toml the owner had deleted (2026-11-26): 179, less Bitmappy's static.toml, which the
# owner deleted (2026-11-27): 178, less girl, grass_tuft2 and save-sparkle, retired with the
# upgraded library (2026-11-27): 175, and the owner's tardigrade (2026-11-28): 176, plus the
# Christmas tree, moved from the engine package's top folder into assets/ (2026-12-06): 177;
# QuickLook's
# 12 edge-case files among them are listed here, so not actual
# A Bitmappy library sprite added or removed moves this, and Bitmappy's own library count in its
# sprite_library_support module
TRACKED_SPRITE_FILES_IN_THE_AUDIT = 177
KNOWN_FAILURE_STATUSES = frozenset({'TO FIX', 'OWNER DECISION', 'LATER'})
# Bitmappy's colors.toml and its copy: frame 4 is all B, opaque magenta, a color demo the owner
# wants drawn magenta under the alpha rule (2026-11-25): visible magenta, not a key stand-in
INTENDED_VISIBLE_MAGENTA_FILES = (
    'src/apps/bitmappy/src/bitmappy/resources/sprites/colors.8-bit+.sprite.gg.toml',
    'tests/fixtures/sprites/colors.toml',
)
# The audit's row 8: QuickLook's deliberate edge cases, 58 findings in these 12 files
QUICKLOOK_EDGE_CASE_FILES_IN_THE_AUDIT = frozenset(
    f'src/quicklook/{folder}/{name}.toml'
    for folder in ('Tests/SpriteCoreTests/Golden', 'tools/fixtures')
    for name in (
        'crlf-animated',
        'crlf-static',
        'ragged-animated',
        'ragged-static',
        'rows-edge-cases',
        'rows-static-pyramid',
    )
)


@pytest.fixture
def display():
    """Give AnimatedSprite a real display for loading and saving."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


def test_the_members_sprites_are_found():
    """Every member that ships sprites is found: Drawing Fire's, Papyrus's and Bitmappy's."""
    found = {sprite_file_id(sprite_file) for sprite_file in MEMBER_SPRITE_FILES}

    assert 'games/drawing-fire/src/drawing_fire/sprites/soldier.toml' in found
    assert 'games/brave-adventurer/src/brave_adventurer_papyrus/sprites/cobra.toml' in found
    assert any(name.startswith('apps/bitmappy/src/bitmappy/resources/sprites/') for name in found)
    assert MEMBER_ANIMATED_SPRITE_FILES


def test_an_installed_engine_sprite_is_named_without_the_repository(mocker, tmp_path):
    """Under a non-editable install the engine's sprites are not below the repository's src/.

    nox -s test installs the engine into site-packages, so its sprites found through the
    package are there: the id is then the path below the engine's parent folder, the same under
    either install.
    """
    mocker.patch('tests.workspace_sprite_files.PROJECT_ROOT', tmp_path)
    engine_sprite = next((Path(sprite_toml.__file__).parent.parent / 'assets').glob('*.toml'))

    assert sprite_file_id(engine_sprite) == f'glitchygames/assets/{engine_sprite.name}'


def test_the_bitmappy_library_is_among_the_files_checked():
    """The checks below cover Bitmappy's sprite library (its toadstool among it) as well."""
    found = {sprite_file_id(sprite_file) for sprite_file in MEMBER_SPRITE_FILES}

    assert any(name.startswith(BITMAPPY_LIBRARY_PREFIX) for name in found)
    assert 'toadstool.8-bit+.sprite.gg.toml' in {
        sprite_file.name for sprite_file in MEMBER_SPRITE_FILES
    }


def test_a_new_members_sprite_is_found_and_a_toml_without_a_sprite_is_not(tmp_path):
    """Discovery reads the workspace: a member's sprite is found wherever it is in its package."""
    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "glitchygames"\n\n'
        '[tool.uv.workspace]\nmembers = ["src/games/space-game"]\n',
        encoding='utf-8',
    )
    member = tmp_path / 'src' / 'games' / 'space-game'
    art = member / 'src' / 'space_game' / 'art' / 'ships'
    art.mkdir(parents=True)
    (member / 'pyproject.toml').write_text(
        '[project]\nname = "space-game"\n\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/space_game"]\n',
        encoding='utf-8',
    )
    (art / 'ship.toml').write_text('[sprite]\nname = "ship"\n', encoding='utf-8')
    # A table header written another way is still a sprite's
    (art / 'tug.toml').write_text('[ sprite ]  # the tug\nname = "tug"\n', encoding='utf-8')
    (art / 'settings.toml').write_text('[speed]\nmaximum = 3\n', encoding='utf-8')

    assert member_sprite_files(project_root=tmp_path) == [art / 'ship.toml', art / 'tug.toml']


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_values_match_the_schema(sprite_file):
    """Every value in a member's sprite has the loaders' type and range."""
    sprite_files.check_values_match_the_schema(sprite_file=sprite_file)


def test_the_actual_sprite_files_cover_every_kind_and_leave_out_only_the_listed_files():
    """The engine's, members', fixtures', scripts' and QuickLook's sprites are checked."""
    checked = {repository_sprite_file_id(sprite_file) for sprite_file in ACTUAL_SPRITE_FILES}

    assert 'src/glitchygames/assets/raspberry.toml' in checked
    assert 'src/demos/mascot-demo/src/mascot_demo/sprites/argent.toml' in checked
    assert 'tests/fixtures/sprites/colors.toml' in checked
    assert 'scripts/animated.toml' in checked
    assert 'src/quicklook/Tests/SpriteCoreTests/Golden/soldier.toml' in checked
    assert LEGACY_FIXTURE_FILES
    assert LEGACY_FIXTURE_FILES.isdisjoint(ACTUAL_SPRITE_FILES)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_palette_colors_are_unique(sprite_file):
    """No two glyphs of an actual sprite's palette share a color, the transparency key included."""
    check_against_known_failures(
        known_failures=PALETTE_COLORS_ARE_UNIQUE,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_rows_have_equal_lengths(sprite_file):
    """Every pixel row of a member's sprite is the same width."""
    sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_ANIMATED_SPRITE_FILES, ids=repository_sprite_file_id)
def test_animation_timings_survive_a_save_round_trip(sprite_file, tmp_path):
    """Save writes each animation's timing back."""
    sprite_files.check_animation_timings_survive_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_hitboxes_survive_a_save_round_trip_unchanged(sprite_file, tmp_path):
    """Save writes exactly the hitboxes the file defined."""
    sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
        sprite_file=sprite_file, directory=tmp_path
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_pixels_survive_a_save_round_trip(sprite_file, tmp_path):
    """Load, save and reload give every frame the same pixels."""
    sprite_files.check_pixels_survive_a_save_round_trip(sprite_file=sprite_file, directory=tmp_path)


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_metadata_survives_a_save_round_trip(sprite_file, tmp_path):
    """Name, description, frame_anchor and hitbox survive a save."""
    sprite_files.check_metadata_survives_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_transitions_survive_a_save_round_trip(sprite_file, tmp_path):
    """Every [[transition]] is written back in order."""
    sprite_files.check_transitions_survive_a_save_round_trip(
        sprite_file=sprite_file, directory=tmp_path
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_a_version_two_write_keeps_every_pixel(sprite_file):
    """Written as version 2 on request (Task 5b step 3), each sprite keeps every pixel."""
    sprite_files.check_version_two_write_keeps_every_pixel(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_text_and_file_loads_agree(sprite_file):
    """The text of a sprite file loads to the sprite the file does (RGBA frames, metadata, ...)."""
    sprite_files.check_text_and_file_loads_agree(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_shipped_sprite_file_round_trips(sprite_file):
    """Parsing a shipped sprite, writing it and parsing the text gives an equal document."""
    text = sprite_file.read_text(encoding='utf-8')
    document = parse_sprite_toml(text=text, source_name=str(sprite_file))
    written = write_sprite_toml(data=document)
    assert parse_sprite_toml(text=written, source_name=str(sprite_file)) == document


def test_a_shipped_multi_animation_sprite_splits_into_loadable_frames_with_equal_pixels():
    """Every frame of a real sprite is written, loads, and keeps its source pixels."""
    (sprite_file,) = [
        path
        for path in MEMBER_SPRITE_FILES
        if path.as_posix().endswith('brave_adventurer_papyrus/sprites/player.toml')
    ]
    text = sprite_file.read_text(encoding='utf-8')
    source = parse_sprite_toml(text=text, source_name='source')
    source_pixels = [
        frame['pixels'] for animation in source['animation'] for frame in animation['frame']
    ]
    assert len(source['animation']) > 1
    written = [
        parse_sprite_toml(text=each, source_name='split') for each in split_sprite_text(text=text)
    ]
    assert [document['sprite']['pixels'] for document in written] == source_pixels
    for document in written:
        assert set(document['colors']) <= set(source['colors'])


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_save_writes_the_sprites_text(sprite_file, tmp_path):
    """Saving a loaded sprite writes exactly the text sprite_to_text gives for it."""
    sprite_files.check_save_writes_the_sprites_text(sprite_file=sprite_file, directory=tmp_path)


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_both_sprite_classes_save_the_same_text(sprite_file, tmp_path):
    """BitmappySprite saves a loaded file exactly as AnimatedSprite does: one writer."""
    sprite_files.check_both_sprite_classes_save_the_same_text(
        sprite_file=sprite_file, directory=tmp_path
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_save_keeps_the_parsed_document(sprite_file):
    """Saving a loaded sprite gives back the document its file parses to, palette and all."""
    check_against_known_failures(
        known_failures=SAVE_KEEPS_THE_PARSED_DOCUMENT,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_save_keeps_the_parsed_document(
            sprite_file=sprite_file
        ),
    )


# Task 1: every sprite file found by content, and the lists of the ones left out


def test_discovery_finds_every_tracked_sprite_file_the_audit_found_and_the_listed_ones():
    """The audit's 179 tracked sprite files are all found (181, less two).

    Of them, the 3 legacy fixtures, QuickLook's 12 edge cases and its old-style golden are listed;
    every other one is actual. The non-sprite ``wrong_kind.toml`` is found too (it declares
    ``kind = "sprite"``) and is listed.
    """
    found = set(REPOSITORY_SPRITE_FILES)
    listed_and_found = found & set(LISTED_SPRITE_FILES)
    non_sprites = {PROJECT_ROOT / relative for relative in NOT_SPRITE_FILES}

    assert len(found - non_sprites - LEGACY_FIXTURE_FILES) == TRACKED_SPRITE_FILES_IN_THE_AUDIT
    assert listed_and_found == set(LISTED_SPRITE_FILES)
    assert len(ACTUAL_SPRITE_FILES) == len(found) - len(listed_and_found)
    assert 'src/demos/zombie-demo/src/zombie_demo/sprites/zombie.toml' not in {
        repository_sprite_file_id(sprite_file) for sprite_file in REPOSITORY_SPRITE_FILES
    }


def test_discovery_finds_the_frame_only_files_and_no_toml_without_a_sprite():
    """QuickLook's frame-only files (no ``[sprite]``) are found; pyproject and sound files not."""
    found = {repository_sprite_file_id(sprite_file) for sprite_file in REPOSITORY_SPRITE_FILES}

    assert 'src/quicklook/tools/fixtures/rows-edge-cases.toml' in found
    assert 'pyproject.toml' not in found
    assert not {name for name in found if name.endswith('pyproject.toml')}
    for sprite_file in REPOSITORY_SPRITE_FILES:
        document = tomllib.loads(sprite_file.read_text(encoding='utf-8'))
        assert sprite_files.is_sprite_document(document=document), sprite_file


def test_an_unlisted_sprite_file_in_a_fixtures_folder_is_found_and_actual(tmp_path):
    """A new tracked fixture is found by content and, unlisted, is held to every check."""
    git(repository=tmp_path, arguments=['init', '--quiet'])
    fixtures = tmp_path / 'tests' / 'fixtures' / 'sprites'
    fixtures.mkdir(parents=True)
    (fixtures / 'new.toml').write_text('[sprite]\nname = "new"\n', encoding='utf-8')
    (fixtures / 'frames.toml').write_text(
        '[[animation]]\n[[animation.frame]]\npixels = "a"\n', encoding='utf-8'
    )
    (fixtures / 'settings.toml').write_text('[speed]\nmaximum = 3\n', encoding='utf-8')
    (fixtures / 'untracked.toml').write_text('[sprite]\nname = "untracked"\n', encoding='utf-8')
    git(
        repository=tmp_path,
        arguments=[
            'add',
            'tests/fixtures/sprites/new.toml',
            'tests/fixtures/sprites/frames.toml',
            'tests/fixtures/sprites/settings.toml',
        ],
    )

    found = sprite_files.repository_sprite_files(repository_root=tmp_path)

    assert found == [fixtures / 'frames.toml', fixtures / 'new.toml']
    assert not set(found) & set(LISTED_SPRITE_FILES)


def test_every_listed_sprite_file_exists_and_none_is_also_actual():
    """Each list holds only existing files, each with a reason, and no listed file is checked."""
    assert len(QUICKLOOK_EDGE_CASE_SPRITE_FILES) == len(QUICKLOOK_EDGE_CASE_FILES_IN_THE_AUDIT)
    for listed_file, reason in LISTED_SPRITE_FILES.items():
        assert listed_file.is_file(), listed_file
        assert reason, listed_file
    assert set(LISTED_SPRITE_FILES).isdisjoint(ACTUAL_SPRITE_FILES)
    assert {
        repository_sprite_file_id(listed_file)
        for listed_file in LISTED_SPRITE_FILES
        if 'quicklook' in listed_file.parts
    } == QUICKLOOK_EDGE_CASE_FILES_IN_THE_AUDIT | {
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml'
    }
    assert set(QUICKLOOK_OLD_STYLE_GOLDEN_SPRITE_FILES) == {
        'src/quicklook/Tests/SpriteCoreTests/Golden/slime-jump-alpha.toml'
    }


# Task 2: the checks the sprite audit found missing, each run over every actual sprite file and
# held to its known-failure list (tests/known_sprite_failures.py;
# plans/2026-11-25-sprite-cleanup.md)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_header_has_the_current_version(sprite_file):
    """Every actual sprite file has the [glitchygames] header at the current version (Task 5)."""
    check_against_known_failures(
        known_failures=HEADER_HAS_THE_CURRENT_VERSION,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_header_has_the_current_version(
            sprite_file=sprite_file
        ),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_transparency_key_entry_is_present(sprite_file):
    """Every actual sprite file has [colors."█"], opaque magenta (Task 4)."""
    check_against_known_failures(
        known_failures=TRANSPARENCY_KEY_ENTRY_IS_PRESENT,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_transparency_key_entry_is_present(
            sprite_file=sprite_file
        ),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_no_key_stand_in(sprite_file):
    """No glyph but █ stands in for the key as opaque magenta (Task 4, before the alpha rule)."""
    check_against_known_failures(
        known_failures=NO_KEY_STAND_IN,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_no_key_stand_in(sprite_file=sprite_file),
    )


@pytest.mark.parametrize('relative_path', INTENDED_VISIBLE_MAGENTA_FILES)
def test_the_color_demo_frame_of_magenta_is_visible_magenta_not_a_stand_in(relative_path):
    """colors.toml frame 4, all opaque magenta B, is meant drawn (the owner, 2026-11-25)."""
    sprite_files.check_no_key_stand_in(sprite_file=PROJECT_ROOT / relative_path)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_no_fully_transparent_color_stands_in_for_the_key(sprite_file):
    """No alpha-0 color other than the key covers half a frame's border (none today)."""
    sprite_files.check_no_fully_transparent_color_stands_in_for_the_key(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_writer_round_trip_keeps_the_text(sprite_file):
    """Saving an actual sprite file's parsed document over its text gives back its text."""
    check_against_known_failures(
        known_failures=WRITER_ROUND_TRIP_KEEPS_THE_TEXT,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_writer_round_trip_keeps_the_text(
            sprite_file=sprite_file
        ),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_text_is_in_the_writers_layout(sprite_file):
    """The writer's conservation invariant: an actual file is its document's new-file text."""
    check_against_known_failures(
        known_failures=TEXT_IS_IN_THE_WRITERS_LAYOUT,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file),
    )


# QuickLook's two goldens carrying hand-written comments (restored in #346)
FILES_WITH_HAND_WRITTEN_COMMENTS = frozenset({
    'src/quicklook/Tests/SpriteCoreTests/Golden/player.toml',
    'src/quicklook/Tests/SpriteCoreTests/Golden/soldier.toml',
})


def test_the_quicklook_goldens_keep_their_comments_through_an_unchanged_save():
    """Saving each golden's parsed document over its text gives the text, comments and all."""
    for name in sorted(FILES_WITH_HAND_WRITTEN_COMMENTS):
        text = (PROJECT_ROOT / name).read_text(encoding='utf-8')
        assert text.count('\n#') >= 2, name
        document = parse_sprite_toml(text=text, source_name=name)
        assert write_sprite_toml(data=document, original_text=text) == text


def _one_line_edit(document: dict) -> tuple[str, str]:
    """Change one line's worth of a document in place: a pixel, else a color's red channel.

    The pixel is the first glyph of the first row drawn in two glyphs or more, changed to
    another glyph of its frame; a document with no such row (Bitmappy's colors.toml: one glyph
    per frame) has its first color's red channel changed instead.

    Returns:
        The line before and after the change, as the file writes it.

    """
    sprite = document.get('sprite', {})
    frames = [sprite] + [
        frame for animation in document.get('animation', []) for frame in animation.get('frame', [])
    ]
    for frame in frames:
        pixels = frame.get('pixels', '')
        rows = pixels.split('\n')
        for row_number, row in enumerate(rows):
            other_glyphs = sorted(set(pixels) - {'\n', row[:1]})
            if row and other_glyphs:
                rows[row_number] = other_glyphs[0] + row[1:]
                frame['pixels'] = '\n'.join(rows)
                return row, rows[row_number]
    color = next(iter(document['colors'].values()))
    red = color['red']
    color['red'] = red ^ 1
    return f'red = {red}', f'red = {color["red"]}'


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_a_one_line_edit_saved_over_a_file_changes_only_that_line(sprite_file):
    """Every actual file: one glyph (or channel) changed, the save changes that line alone.

    A file without the header (version 0) also gains the header, as every save writes the
    current version.
    """
    text = sprite_file.read_text(encoding='utf-8')
    document = parse_sprite_toml(text=text, source_name=str(sprite_file))
    old_line, new_line = _one_line_edit(document)
    saved = write_sprite_toml(data=document, original_text=text)
    assert parse_sprite_toml(text=saved, source_name='saved') == document
    original_lines = text.split('\n')
    saved_lines = saved.split('\n')
    removed: list[str] = []
    added: list[str] = []
    # autojunk off: a large file's repeated pixel rows would otherwise be skipped as junk
    matcher = difflib.SequenceMatcher(a=original_lines, b=saved_lines, autojunk=False)
    for operation, original_start, original_end, saved_start, saved_end in matcher.get_opcodes():
        if operation != 'equal':
            removed.extend(original_lines[original_start:original_end])
            added.extend(saved_lines[saved_start:saved_end])
    header_lines = (
        []
        if sprite_toml.HEADER_TABLE in tomllib.loads(text)
        else sprite_toml.sprite_header_text().split('\n')[:-1]
    )
    assert removed == [old_line]
    assert sorted(added) == sorted([*header_lines, new_line])


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_hitboxes_are_inside_their_frames(sprite_file):
    """Every hitbox has a size and lies inside its frames (none outside today)."""
    sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=sprite_file)


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_palette_entry_is_drawn(sprite_file):
    """Every palette entry but █ is drawn (Task 4 drops the unused . keys)."""
    check_against_known_failures(
        known_failures=EVERY_PALETTE_ENTRY_IS_DRAWN,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_every_palette_entry_is_drawn(sprite_file=sprite_file),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_color_keys_are_declared(sprite_file):
    """Every actual sprite declares color_budget and color_palette (Task 5b, version 2)."""
    check_against_known_failures(
        known_failures=COLOR_KEYS_ARE_DECLARED,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_color_keys_are_declared(sprite_file=sprite_file),
    )


def test_stems_stay_apart_under_the_gg_separator():
    """No actual sprite's planned .gg. name reads as another's companion (Task 7's pin)."""
    sprite_files.check_stems_stay_apart_under_the_gg_separator(sprite_files=ACTUAL_SPRITE_FILES)


def test_no_byte_identical_copies():
    """No two actual sprite files hold the same text, but the listed pair (Task 7 decides it)."""
    sprite_files.check_no_byte_identical_copies(
        sprite_files=[
            sprite_file
            for sprite_file in ACTUAL_SPRITE_FILES
            if repository_sprite_file_id(sprite_file) not in NO_BYTE_IDENTICAL_COPIES.paths
        ]
    )


def test_the_listed_copies_are_still_copies():
    """A listed pair that is no longer one file twice is taken off its list."""
    listed = [PROJECT_ROOT / relative for relative in sorted(NO_BYTE_IDENTICAL_COPIES.paths)]
    for sprite_file in listed[:1]:
        check_against_known_failures(
            known_failures=NO_BYTE_IDENTICAL_COPIES,
            name=repository_sprite_file_id(sprite_file),
            run_check=lambda: sprite_files.check_no_byte_identical_copies(sprite_files=listed),
        )


@pytest.mark.parametrize(
    'known_failures', KNOWN_SPRITE_FAILURES, ids=lambda known_failures: known_failures.check
)
def test_every_known_failure_is_an_actual_sprite_file(known_failures):
    """Each list names only actual sprite files (a moved or deleted one is a stale entry)."""
    actual = {repository_sprite_file_id(sprite_file) for sprite_file in ACTUAL_SPRITE_FILES}

    stale = sorted(known_failures.paths - actual)

    assert not stale, (
        f'{known_failures.check}: not actual sprite files, remove them from the list: {stale}'
    )
    assert known_failures.reason
    assert known_failures.removed_by
    assert known_failures.status in KNOWN_FAILURE_STATUSES


def test_an_unlisted_failure_fails_and_a_listed_one_is_tolerated():
    """The known-failure rule, on a stand-in check: new failures fail, listed ones do not."""
    known_failures = KnownSpriteFailures(
        check='stand_in',
        status='TO FIX',
        reason='a stand-in',
        removed_by='this test',
        paths=frozenset({'listed.toml'}),
    )

    def failing_check() -> None:
        message = 'the check fails'
        raise AssertionError(message)

    with pytest.raises(AssertionError, match='the check fails'):
        check_against_known_failures(
            known_failures=known_failures, name='new.toml', run_check=failing_check
        )
    check_against_known_failures(
        known_failures=known_failures, name='listed.toml', run_check=failing_check
    )
    check_against_known_failures(
        known_failures=known_failures, name='new.toml', run_check=lambda: None
    )


def test_a_listed_file_that_passes_asks_for_its_entry_to_go():
    """The lists only shrink: a fixed file left on its list fails, naming it."""
    known_failures = KnownSpriteFailures(
        check='stand_in',
        status='TO FIX',
        reason='a stand-in',
        removed_by='this test',
        paths=frozenset({'fixed.toml'}),
    )

    with pytest.raises(
        AssertionError, match=r'fixed\.toml now passes stand_in: remove it from its known-failure'
    ):
        check_against_known_failures(
            known_failures=known_failures, name='fixed.toml', run_check=lambda: None
        )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_frame_intervals_are_whole_sixtieths(sprite_file):
    """Every frame_interval is whole 1/60 s ticks: LATER, the physics plan's tick, not version 2."""
    check_against_known_failures(
        known_failures=FRAME_INTERVALS_ARE_WHOLE_SIXTIETHS,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_frame_intervals_are_whole_sixtieths(
            sprite_file=sprite_file
        ),
    )


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_transition_conditions_have_no_float_literals(sprite_file):
    """No transition condition holds a float: LATER, the physics plan's tick, not version 2."""
    check_against_known_failures(
        known_failures=TRANSITION_CONDITIONS_HAVE_NO_FLOAT_LITERALS,
        name=repository_sprite_file_id(sprite_file),
        run_check=lambda: sprite_files.check_transition_conditions_have_no_float_literals(
            sprite_file=sprite_file
        ),
    )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_builds_the_same_surface_as_pixel_by_pixel(sprite_file):
    """The one-array frame builder draws exactly what the per-pixel builder did, every frame.

    Sprite clean-up Task 5b step 2, option A: the conservation check for the faster builder.
    """
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            pixels = frame.get_pixel_data()
            built = build_frame_surface(width=width, height=height, pixels=pixels)
            reference = frame_surface_pixel_by_pixel(width, height, pixels)
            assert surface_identity(built) == surface_identity(reference), (
                f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_loaded_frame_image_is_the_per_pixel_image(sprite_file):
    """A loaded frame's own image is built in one array write, byte for byte as set_at built it.

    The compile cache plan's build step 1 (plans/2026-12-28-persistent-sprite-compile-cache.md):
    ``create_alpha_surface`` and ``create_indexed_surface`` no longer loop per pixel. The
    sprite pixel fingerprints see the drawn surface, never this image, so this compares the
    image of every frame of every repository sprite: size, kind, colorkey and every pixel.
    """
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            reference = loaded_image_pixel_by_pixel(width, height, frame.read_only_pixels)
            assert surface_identity(frame.read_only_image) == surface_identity(reference), (
                f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_inflates_and_paints_as_the_per_pixel_loops_did(sprite_file):
    """``BitmappySprite.inflate`` and Bitmappy's canvas surface match their ``set_at`` loops.

    Every frame of every repository sprite, as glyph rows (``inflate``) and as the canvas's
    pixel list (``create_surface_from_colors``): size, kind and every pixel.
    """
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            pixels = frame.read_only_pixels
            rows, color_map = glyph_rows_of_pixels(width, height, pixels)
            where = f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            inflated, _ = BitmappySprite.inflate(
                width=width, height=height, pixels=rows, color_map=color_map
            )
            assert surface_identity(inflated) == surface_identity(
                inflate_pixel_by_pixel(width, height, rows, color_map)
            ), where
            painted = create_surface_from_colors(width=width, height=height, colors=pixels)
            assert surface_identity(painted) == surface_identity(
                canvas_surface_pixel_by_pixel(width, height, pixels)
            ), where


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frames_glyph_colors_are_the_per_pixel_lookups(sprite_file):
    """The editor's two glyph decoders match their per-pixel loops on every repository frame.

    ``extract_pixel_colors`` (the save-side check) and Bitmappy's ``_glyph_colors`` (the legacy
    color-list builder) read the palette once per glyph; each frame's rows are decoded both ways.
    """
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            rows, color_map = glyph_rows_of_pixels(width, height, frame.read_only_pixels)
            where = f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            assert extract_pixel_colors(rows, width, height, color_map) == (
                extract_pixel_colors_per_pixel(rows, width, height, color_map)
            ), where
            assert _glyph_colors(rows, color_map) == glyph_colors_per_pixel(rows, color_map)[0], (
                where
            )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_sprite_saves_the_text_the_per_pixel_check_saved(sprite_file, monkeypatch):
    """A save's kept-rows check decides as the per-pixel one did: the saved text is the same.

    Every repository sprite is written once with the engine's check and once with the per-pixel
    decoding and per-pixel as-written conversion it replaced; the two texts must be identical,
    byte for byte (a different decision would write a frame's rows by color instead).
    """
    sprite = AnimatedSprite(str(sprite_file))
    text = sprite_to_text(sprite=sprite)

    monkeypatch.setattr(animated, 'extract_pixel_colors', extract_pixel_colors_per_pixel)
    monkeypatch.setattr(
        animated,
        '_as_written_pixels',
        lambda *, pixels: [animated._as_written_rgba(pixel=pixel) for pixel in pixels],
    )

    assert sprite_to_text(sprite=sprite) == text


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_sprite_saved_by_color_saves_the_text_the_per_pixel_writer_saved(
    sprite_file, monkeypatch
):
    """Writing every frame by color gives the same text with the per-pixel writer put back.

    A save keeps a frame's loaded rows when its pixels are unchanged, so the by-color writer
    (``_convert_pixels_to_toml_chars``) runs only for edited frames. Here every frame is treated
    as edited, once with the writer and once with the per-pixel loop it replaced; the two texts
    must be identical, byte for byte.
    """
    sprite = AnimatedSprite(str(sprite_file))
    monkeypatch.setattr(AnimatedSprite, '_rows_kept_from_load', lambda self, *, frame: None)

    text = sprite_to_text(sprite=sprite)
    monkeypatch.setattr(
        AnimatedSprite,
        '_convert_pixels_to_toml_chars',
        staticmethod(toml_chars_per_pixel),
    )

    assert sprite_to_text(sprite=sprite) == text


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frames_pixels_read_back_from_its_surface_as_get_at_gave_them(sprite_file):
    """A frame with no pixel list reads its surface to the pixels ``get_at`` gave, every frame."""
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            image = frame.read_only_image
            assert SpriteFrame(image.copy()).get_pixel_data() == surface_pixels_per_pixel(image), (
                f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            )


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frames_save_from_surface_pixels_are_what_the_per_pixel_loops_made(sprite_file):
    """Save-from-surface's canonical pixels and the canvas's RGBA pixels match the old loops."""
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        where = f'{repository_sprite_file_id(sprite_file)} {animation_name}'
        for frame in frames:
            assert pixel_surface_rgba_pixels(
                surface=frame.read_only_image, transparent_pixel=(255, 0, 255, 0)
            ) == canonical_pixels_per_pixel(surface_rgba_pixels(surface=frame.read_only_image)), (
                where
            )
        for frame in frames:
            assert rgba_pixels_of(frame.read_only_pixels) == rgba_pixels_per_pixel(
                frame.read_only_pixels
            ), where


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_image_of_the_sliced_compile_is_the_per_pixel_image(sprite_file):
    """The loading card's compile (``compile_file_in_slices``) builds the same images.

    A game that must not stall compiles a file a slice at a time and loads it after; that
    compile runs the same frame builder as the whole load, and its frames are what the sprite
    then shares.
    """
    for _ in AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)):
        pass
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            reference = loaded_image_pixel_by_pixel(width, height, frame.read_only_pixels)
            assert surface_identity(frame.read_only_image) == surface_identity(reference), (
                f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            )


def _compare_every_plan_with_the_per_pixel_plan(monkeypatch, *, load, label):
    """Run ``load`` with every frame plan checked against the per-pixel plan it replaced.

    Returns:
        How many plans were compared.

    """
    real_plan = AnimatedSprite._frame_plan
    compared = []

    def checked_plan(*, normalized, color_map, duration, hitbox):
        plan = real_plan(
            normalized=normalized, color_map=color_map, duration=duration, hitbox=hitbox
        )
        pixels, needs_alpha = frame_pixels_per_pixel(
            normalized.rows, normalized.width, normalized.height, color_map
        )
        assert (plan.pixels, plan.needs_alpha) == (pixels, needs_alpha), label
        compared.append(plan)
        return plan

    monkeypatch.setattr(AnimatedSprite, '_frame_plan', staticmethod(checked_plan))
    load()
    return len(compared)


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_plan_of_the_whole_load_is_the_per_pixel_plan(sprite_file, monkeypatch):
    """The plan stage looks colors up once per glyph, and plans what the per-pixel loops did.

    Every frame of every repository sprite: the same pixels (tuple for tuple, so the same
    shapes, RGB or RGBA) and the same alpha decision as ``extract_pixel_colors``,
    ``needs_alpha_channel`` and ``convert_pixels_to_*``, which stay as the reference.
    """
    compared = _compare_every_plan_with_the_per_pixel_plan(
        monkeypatch,
        load=lambda: AnimatedSprite(str(sprite_file)),
        label=repository_sprite_file_id(sprite_file),
    )

    assert compared


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_plan_of_the_sliced_compile_is_the_per_pixel_plan(sprite_file, monkeypatch):
    """The loading card's compile (``compile_file_in_slices``) plans the same pixels."""

    def compile_in_slices():
        for _ in AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)):
            pass

    compared = _compare_every_plan_with_the_per_pixel_plan(
        monkeypatch, load=compile_in_slices, label=repository_sprite_file_id(sprite_file)
    )

    assert compared


def _durations_the_file_wrote(*, document):
    """Each animation's frame durations as the file wrote them, as (type name, value) pairs.

    Returns:
        Animation name to the sorted pairs: a frame's own ``frame_interval``, else its
        animation's, else the 0.5 s default.

    """
    durations = {}
    for animation in document.get('animation', []):
        animation_interval = animation.get('frame_interval', 0.5)
        durations[animation.get('namespace', 'default')] = sorted(
            (type(number).__name__, number)
            for number in (
                frame.get('frame_interval', animation_interval)
                for frame in animation.get('frame', [])
            )
        )
    return durations


def _durations_the_frames_hold(*, sprite, names):
    """Return the loaded frames' durations in ``_durations_the_file_wrote``'s shape."""
    return {
        name: sorted(
            (type(frame.duration).__name__, frame.duration) for frame in sprite.animations[name]
        )
        for name in names
    }


# QuickLook's golden sprites are left out of ACTUAL_SPRITE_FILES (edge cases), and two of them
# (ragged-animated, rows-edge-cases) have a whole-number frame_interval. Each one's repaired rows
# log a warning apiece (tests/test_quicklook_golden_frames.py declares the same counts); the
# static ones are skipped before they load.
QUICKLOOK_GOLDEN_DIRECTORY = (
    Path(__file__).resolve().parents[1] / 'src/quicklook/Tests/SpriteCoreTests/Golden'
)
QUICKLOOK_REPAIRED_ROWS = {
    'ragged-animated.toml': 1,
    'rows-edge-cases.toml': 8,
}
QUICKLOOK_GOLDEN_SPRITE_CASES = tuple(
    pytest.param(
        path,
        marks=pytest.mark.expected_log(
            'WARNING',
            'game.sprites.animated',
            'pixel rows repaired',
            count=QUICKLOOK_REPAIRED_ROWS[path.name],
        ),
    )
    if path.name in QUICKLOOK_REPAIRED_ROWS
    else path
    for path in sorted(QUICKLOOK_GOLDEN_DIRECTORY.glob('*.toml'))
)


@pytest.mark.usefixtures('display', 'declared_warnings_only')
@pytest.mark.parametrize(
    'sprite_file',
    [*ACTUAL_SPRITE_FILES, *QUICKLOOK_GOLDEN_SPRITE_CASES],
    ids=repository_sprite_file_id,
)
def test_every_loaded_frame_keeps_the_durations_number_in_type_and_value(sprite_file):
    """A frame's duration is the file's number exactly (an int stays an int), whole load and slices.

    The test gap: ``FramePlan`` converted a ``frame_interval = 1`` to ``1.0``, and a save wrote it
    back as ``1.0``. Every animated repository sprite, loaded whole and compiled in slices.
    """
    document = tomllib.loads(sprite_file.read_text(encoding='utf-8'))
    expected = _durations_the_file_wrote(document=document)
    if not expected:
        pytest.skip('a still picture: its one frame has no frame_interval to keep')

    for _ in AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)):
        pass
    for sprite in (AnimatedSprite(str(sprite_file)), AnimatedSprite(str(sprite_file))):
        assert _durations_the_frames_hold(sprite=sprite, names=expected) == expected, (
            repository_sprite_file_id(sprite_file)
        )
