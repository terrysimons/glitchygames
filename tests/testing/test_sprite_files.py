"""The sprite-file checks (glitchygames/testing/sprite_files.py): good sprites pass, bad ones fail.

Each ``check_*`` runs on a good synthetic sprite written to ``tmp_path`` (it passes) and on a bad
one (it raises ``AssertionError`` naming the sprite file). A save that loses data is injected by
patching ``AnimatedSprite.save`` to write an altered file, since the real writer keeps everything.
"""

from __future__ import annotations

import re
from pathlib import Path

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import AnimatedSprite, BitmappySprite
from glitchygames.testing import sprite_files
from tests.ledger_repositories import git

DISPLAY_SIZE = (96, 64)

COLORS_SECTION = (
    '[colors."#"]\nred = 90\ngreen = 90\nblue = 90\n\n'
    '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n'
)

STATIC_SPRITE = (
    '[sprite]\nname = "rock"\ndescription = """A grey rock."""\nframe_anchor = "bottom"\n'
    'pixels = """\n#.\n##\n"""\n\n'
    '[sprite.hitbox]\noffset_x = 0\noffset_y = 0\nwidth = 2\nheight = 2\n\n'
    f'{COLORS_SECTION}'
)

STATIC_SPRITE_WITHOUT_HITBOX = (
    f'[sprite]\nname = "rock"\npixels = """\n#.\n##\n"""\n\n{COLORS_SECTION}'
)

ANIMATED_SPRITE = (
    '[sprite]\nname = "walker"\n\n'
    '[[animation]]\nnamespace = "walk"\nframe_interval = 0.1\nloop = true\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 0\nframe_interval = 0.25\n'
    'pixels = """\n#.\n##\n"""\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 1\nframe_interval = 0.75\n'
    'pixels = """\n.#\n##\n"""\n\n'
    # A complete transition (from, to and when): one missing its when is skipped with a warning
    '[[transition]]\nfrom = "walk"\nto = "walk"\nwhen = "timer > 1.0"\n\n'
    f'{COLORS_SECTION}'
)

PARTLY_INDEXED_SPRITE = (
    '[sprite]\nname = "mixed"\n\n'
    '[[animation]]\nnamespace = "walk"\nframe_interval = 0.1\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 1\nframe_interval = 0.25\n'
    'pixels = """\n#.\n##\n"""\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_interval = 0.75\n'
    'pixels = """\n.#\n##\n"""\n\n'
    f'{COLORS_SECTION}'
)

ONE_FRAME_ANIMATED_SPRITE = (
    '[sprite]\nname = "blinker"\n\n'
    '[[animation]]\nnamespace = "blink"\nframe_interval = 0.1\nloop = true\n\n'
    '[[animation.frame]]\nnamespace = "blink"\nframe_index = 0\nframe_interval = 0.25\n'
    'pixels = """\n#.\n##\n"""\n\n'
    f'{COLORS_SECTION}'
)

FRAME_HITBOX_SECTION = (
    '[animation.frame.hitbox]\noffset_x = 1\noffset_y = 0\nwidth = 1\nheight = 2\n\n'
)
ONE_FRAME_ANIMATED_SPRITE_WITH_HITBOX = ONE_FRAME_ANIMATED_SPRITE.replace(
    COLORS_SECTION, f'{FRAME_HITBOX_SECTION}{COLORS_SECTION}'
)

UNEVEN_ROWS_SPRITE = f'[sprite]\nname = "ragged"\npixels = """\n#.\n###\n"""\n\n{COLORS_SECTION}'

UNEVEN_FRAME_ROWS_SPRITE = (
    '[sprite]\nname = "ragged"\n\n'
    '[[animation]]\nnamespace = "walk"\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 0\npixels = """\n#.\n###\n"""\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 1\nframe_interval = 0.5\n\n'
    f'{COLORS_SECTION}'
)


@pytest.fixture(autouse=True)
def real_display() -> None:
    """Give AnimatedSprite a real display for loading and saving."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=DISPLAY_SIZE)


def write_sprite(*, directory: Path, name: str, text: str) -> Path:
    """Write a sprite file.

    Returns:
        Path: The file written.

    """
    sprite_file = directory / name
    sprite_file.write_text(text, encoding='utf-8')
    return sprite_file


def save_altered(*, mocker, find: str, replace: str) -> None:
    """Make ``AnimatedSprite.save`` write the sprite's source with ``find`` replaced.

    The real writer keeps everything, so a lossy save is injected: the saved file is the
    original text altered the way a lossy writer would alter it. A ``find`` not in the text
    raises LookupError (not AssertionError, which the checks under test raise): a silent
    no-op would make the "lossy" save faithful and the test pass for the wrong reason.
    """
    original_text_by_name: dict[str, str] = {}
    real_init = AnimatedSprite.__init__

    def remembering_init(self, filename: str = '', *args, **kwargs) -> None:
        real_init(self, filename, *args, **kwargs)
        if filename:
            original_text_by_name[filename] = Path(filename).read_text(encoding='utf-8')
            self.remembered_source = filename

    def altered_save(self, filename: str, file_format: str = 'toml') -> None:
        del file_format
        text = original_text_by_name[self.remembered_source]
        if find not in text:
            message = f'{find!r} is not in {self.remembered_source}: nothing would be altered'
            raise LookupError(message)
        Path(filename).write_text(text.replace(find, replace), encoding='utf-8')

    mocker.patch.object(AnimatedSprite, '__init__', remembering_init)
    mocker.patch.object(AnimatedSprite, 'save', altered_save)


class TestValuesMatchTheSchema:
    """check_values_match_the_schema: the loaders' schema, checked on a shipped file."""

    def test_a_valid_sprite_passes(self, tmp_path):
        """Every value of the right type and range."""
        sprite_file = write_sprite(directory=tmp_path, name='good.toml', text=STATIC_SPRITE)

        sprite_files.check_values_match_the_schema(sprite_file=sprite_file)

    def test_a_bad_value_fails_naming_the_file_and_field(self, tmp_path):
        """A frame_interval of text: the assertion names the file and the field."""
        sprite_file = write_sprite(
            directory=tmp_path,
            name='fast.toml',
            text=(
                '[sprite]\nname = "x"\n\n[[animation]]\nframe_interval = "fast"\n\n'
                '[[animation.frame]]\npixels = "#"\n\n[colors."#"]\nred = 1\ngreen = 2\n'
                'blue = 3\n'
            ),
        )

        with pytest.raises(AssertionError, match=r'fast\.toml.*animation\.0\.frame_interval'):
            sprite_files.check_values_match_the_schema(sprite_file=sprite_file)

    def test_a_file_the_loader_repairs_a_duplicate_key_in_fails(self, tmp_path):
        """The loader keeps the last of a key given twice; a shipped file must not need that."""
        sprite_file = write_sprite(
            directory=tmp_path,
            name='twice.toml',
            text=STATIC_SPRITE.replace('[sprite]\n', '[sprite]\nname = "early"\n', 1),
        )

        with pytest.raises(AssertionError, match=r'twice\.toml is not valid TOML'):
            sprite_files.check_values_match_the_schema(sprite_file=sprite_file)

    def test_a_file_the_loader_splits_a_one_field_color_in_fails(self, tmp_path):
        """The loader splits red = "1, 2, 3"; a shipped file must write each channel itself."""
        sprite_file = write_sprite(
            directory=tmp_path,
            name='one_field.toml',
            text=('[sprite]\nname = "x"\npixels = "#"\n\n[colors."#"]\nred = "1, 2, 3"\n'),
        )

        with pytest.raises(AssertionError, match=r'one_field\.toml.*colors\.#\.red'):
            sprite_files.check_values_match_the_schema(sprite_file=sprite_file)


class TestRowsHaveEqualLengths:
    """check_rows_have_equal_lengths."""

    def test_even_rows_pass(self, tmp_path):
        """A sprite whose rows are one width passes."""
        sprite_file = write_sprite(directory=tmp_path, name='good.toml', text=STATIC_SPRITE)
        sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_a_sprite_without_pixels_passes(self, tmp_path):
        """A file with no pixel block has no rows to compare."""
        sprite_file = write_sprite(
            directory=tmp_path, name='empty.toml', text='[sprite]\nname = "none"\n'
        )
        sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_uneven_static_rows_fail_naming_the_file(self, tmp_path):
        """A static sprite with a long row fails, naming the file, block and lengths."""
        sprite_file = write_sprite(directory=tmp_path, name='bad.toml', text=UNEVEN_ROWS_SPRITE)
        with pytest.raises(AssertionError, match=r'bad\.toml sprite: row widths differ \(2, 3\)'):
            sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_uneven_animation_frame_rows_fail_naming_the_frame(self, tmp_path):
        """A frame with uneven rows fails, naming the animation and frame."""
        sprite_file = write_sprite(
            directory=tmp_path, name='bad_frame.toml', text=UNEVEN_FRAME_ROWS_SPRITE
        )
        with pytest.raises(
            AssertionError, match=r'animation 0 frame 0: row widths differ \(2, 3\)'
        ):
            sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_check_fails_on_glyph_missing_from_palette(self, tmp_path):
        """A glyph with no palette entry draws transparent, which is almost never meant."""
        text = f'[sprite]\nname = "eye"\npixels = """\n#e\n##\n"""\n\n{COLORS_SECTION}'
        sprite_file = write_sprite(directory=tmp_path, name='eye.toml', text=text)
        with pytest.raises(
            AssertionError, match=r"eye\.toml sprite: glyphs not in the palette: 'e'"
        ):
            sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_check_fails_on_blank_interior_line(self, tmp_path):
        """A blank line between rows is a repair, so the strict check fails."""
        text = f'[sprite]\nname = "gap"\npixels = """\n##\n\n##\n"""\n\n{COLORS_SECTION}'
        sprite_file = write_sprite(directory=tmp_path, name='gap.toml', text=text)
        with pytest.raises(AssertionError, match=r'gap\.toml sprite: blank line between rows'):
            sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_check_fails_on_bad_palette_key(self, tmp_path):
        """A palette key that isn't one code point can never match a pixel."""
        text = (
            f'[sprite]\nname = "heart"\npixels = """\n##\n"""\n\n{COLORS_SECTION}\n'
            '[colors."\u2764\ufe0f"]\nred = 255\ngreen = 0\nblue = 0\n'
        )
        sprite_file = write_sprite(directory=tmp_path, name='heart.toml', text=text)
        with pytest.raises(AssertionError, match=r'heart\.toml palette: palette keys'):
            sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)

    def test_check_passes_a_space_pyramid(self, tmp_path):
        """Spaces are the format's transparent pixel: a pyramid drawn with them passes."""
        text = (
            '[sprite]\nname = "pyramid"\n'
            f'pixels = """\n  #  \n ### \n#####\n"""\n\n{COLORS_SECTION}'
        )
        sprite_file = write_sprite(directory=tmp_path, name='pyramid.toml', text=text)
        sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)


def palette_sprite_text(*, colors: dict[str, tuple[int, ...]]) -> str:
    """Return a one-row static sprite drawing every glyph of a palette once.

    Returns:
        str: The sprite file's text; an RGBA color is written with its alpha.

    """
    entries = []
    for glyph, color in colors.items():
        entry = f'[colors."{glyph}"]\nred = {color[0]}\ngreen = {color[1]}\nblue = {color[2]}\n'
        if len(color) == sprite_files.RGBA_CHANNEL_COUNT:
            entry += f'alpha = {color[3]}\n'
        entries.append(entry)
    return f'[sprite]\nname = "swatch"\npixels = """\n{"".join(colors)}\n"""\n\n' + '\n'.join(
        entries
    )


class TestPaletteColorsAreUnique:
    """check_palette_colors_are_unique: every color of a palette is unique, the key included."""

    def test_a_palette_of_unique_colors_passes(self, tmp_path):
        """Distinct colors, one of them the transparency key, pass."""
        sprite_file = write_sprite(directory=tmp_path, name='good.toml', text=STATIC_SPRITE)

        sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_a_sprite_without_colors_passes(self, tmp_path):
        """A file with no [colors] table has nothing to compare."""
        sprite_file = write_sprite(
            directory=tmp_path, name='empty.toml', text='[sprite]\nname = "none"\n'
        )

        sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_two_glyphs_of_one_color_fail_naming_the_file_the_pair_and_the_color(self, tmp_path):
        """slime-jump's case: u and v share a translucent green."""
        text = palette_sprite_text(colors={'u': (34, 121, 84, 137), 'v': (34, 121, 84, 137)})
        sprite_file = write_sprite(directory=tmp_path, name='slime.toml', text=text)

        with pytest.raises(
            AssertionError,
            match=(
                r"slime\.toml: colors: 'u' and 'v' are both \(34, 121, 84, 137\); "
                r'every color in a palette is unique'
            ),
        ):
            sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_an_explicit_opaque_alpha_is_the_same_color_as_no_alpha(self, tmp_path):
        """An explicit alpha = 255 and no alpha are one color, so they collide."""
        text = palette_sprite_text(colors={'G': (255, 255, 255), 'Q': (255, 255, 255, 255)})
        sprite_file = write_sprite(directory=tmp_path, name='argent.toml', text=text)

        with pytest.raises(AssertionError, match=r"'G' and 'Q' are both \(255, 255, 255, 255\)"):
            sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_one_color_at_two_alphas_is_two_colors(self, tmp_path):
        """A halo's two translucent shades of one color are distinct palette colors."""
        text = palette_sprite_text(colors={'H': (190, 220, 255, 56), 'I': (190, 220, 255, 24)})
        sprite_file = write_sprite(directory=tmp_path, name='halo.toml', text=text)

        sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_two_magenta_glyphs_are_a_duplicate(self, tmp_path):
        """The transparency key is one glyph: the old '.' beside '█' fails like any duplicate."""
        text = palette_sprite_text(
            colors={'.': (255, 0, 255), 'a': (20, 90, 160), '█': (255, 0, 255)}
        )
        sprite_file = write_sprite(directory=tmp_path, name='keys.toml', text=text)

        with pytest.raises(AssertionError, match=r"'\.' and '█' are both \(255, 0, 255, 255\)"):
            sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

    def test_every_duplicate_is_named(self, tmp_path):
        """Three glyphs of one color and a second shared color: every pair is in the message."""
        text = palette_sprite_text(
            colors={
                'a': (1, 2, 3),
                'b': (1, 2, 3),
                'c': (1, 2, 3),
                'd': (9, 9, 9),
                'e': (9, 9, 9),
            }
        )
        sprite_file = write_sprite(directory=tmp_path, name='many.toml', text=text)

        with pytest.raises(AssertionError) as raised:
            sprite_files.check_palette_colors_are_unique(sprite_file=sprite_file)

        message = str(raised.value)
        assert "'a' and 'b' are both (1, 2, 3, 255)" in message
        assert "'a' and 'c' are both (1, 2, 3, 255)" in message
        assert "'d' and 'e' are both (9, 9, 9, 255)" in message


class TestAnimationTimings:
    """check_animation_timings_survive_a_save_round_trip."""

    def test_a_faithful_save_passes(self, tmp_path):
        """Timings written back as read pass."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_animation_timings_survive_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_single_frame_sprite_is_skipped(self, tmp_path):
        """A one-frame sprite is saved in the static format, without timing: skipped."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        with pytest.raises(pytest.skip.Exception, match='without timing'):
            sprite_files.check_animation_timings_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=tmp_path
            )

    def test_a_lost_interval_of_a_one_frame_animation_fails(self, tmp_path, mocker):
        """A one-frame animation keeps its [[animation]] table, so its timing is checked too."""
        sprite_file = write_sprite(
            directory=tmp_path, name='blinker.toml', text=ONE_FRAME_ANIMATED_SPRITE
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        try:
            sprite_files.check_animation_timings_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )
        except pytest.skip.Exception as skipped:
            pytest.fail(f'the check skipped it: {skipped}')
        save_altered(mocker=mocker, find='frame_interval = 0.1', replace='frame_interval = 0.5')
        with pytest.raises(AssertionError, match=r'blinker\.toml'):
            sprite_files.check_animation_timings_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )

    def test_a_lost_frame_interval_fails(self, tmp_path, mocker):
        """A writer that hard-codes frame_interval = 0.5 fails the comparison."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        save_altered(mocker=mocker, find='frame_interval = 0.1', replace='frame_interval = 0.5')
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'walker\.toml'):
            sprite_files.check_animation_timings_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )

    def test_frames_are_compared_in_the_order_the_loader_gives_them(self, tmp_path):
        """Only some frames carry a frame_index: the check orders frames as the loader does.

        The first table's frame_index 1 ties with the second's file position 1, so both keep
        the file's order (frame_tables_in_load_order, BUGS.md #232).
        """
        sprite_file = write_sprite(
            directory=tmp_path, name='mixed.toml', text=PARTLY_INDEXED_SPRITE
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_animation_timings_survive_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_dropped_frame_with_its_timing_kept_fails_on_the_reloaded_durations(
        self, tmp_path, mocker
    ):
        """A save that empties a frame's pixels keeps its timing but reloads without the frame."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        save_altered(mocker=mocker, find='pixels = """\n.#\n##\n"""', replace='pixels = """\n"""')
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'walker\.toml walk: reloaded durations'):
            sprite_files.check_animation_timings_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestHitboxes:
    """check_hitboxes_survive_a_save_round_trip_unchanged."""

    def test_a_faithful_save_passes(self, tmp_path):
        """A sprite with a hitbox, and one without, keep exactly what they defined."""
        for name, text in (('a.toml', STATIC_SPRITE), ('b.toml', STATIC_SPRITE_WITHOUT_HITBOX)):
            sprite_file = write_sprite(directory=tmp_path, name=name, text=text)
            saved_directory = tmp_path / f'saved_{name}'
            saved_directory.mkdir()
            sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
                sprite_file=sprite_file, directory=saved_directory
            )

    def test_an_animated_sprite_passes(self, tmp_path):
        """An animated sprite's frame hitboxes (none defined) stay none."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_one_frame_animation_is_checked_and_passes(self, tmp_path):
        """A one-frame animation keeps its [[animation]] table and its frame's hitbox."""
        sprite_file = write_sprite(
            directory=tmp_path, name='blinker.toml', text=ONE_FRAME_ANIMATED_SPRITE_WITH_HITBOX
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        try:
            sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
                sprite_file=sprite_file, directory=saved_directory
            )
        except pytest.skip.Exception as skipped:
            pytest.fail(f'the check skipped it: {skipped}')

    @pytest.mark.parametrize(
        ('find', 'replace'),
        [(FRAME_HITBOX_SECTION, ''), ('width = 1\n', 'width = 2\n')],
        ids=['lost', 'changed'],
    )
    def test_a_one_frame_animation_whose_hitbox_is_lost_or_changed_fails(
        self, tmp_path, mocker, find, replace
    ):
        """A writer that drops or alters the one frame's hitbox fails the comparison."""
        sprite_file = write_sprite(
            directory=tmp_path, name='blinker.toml', text=ONE_FRAME_ANIMATED_SPRITE_WITH_HITBOX
        )
        save_altered(mocker=mocker, find=find, replace=replace)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        try:
            with pytest.raises(AssertionError, match=r'blinker\.toml: saved hitboxes'):
                sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
                    sprite_file=sprite_file, directory=saved_directory
                )
        except pytest.skip.Exception as skipped:
            pytest.fail(f'the check skipped it: {skipped}')

    def test_a_synthesised_hitbox_fails(self, tmp_path, mocker):
        """A writer that adds a hitbox the file never defined fails."""
        sprite_file = write_sprite(
            directory=tmp_path, name='rock.toml', text=STATIC_SPRITE_WITHOUT_HITBOX
        )
        save_altered(
            mocker=mocker,
            find='[colors."#"]',
            replace='[sprite.hitbox]\noffset_x = 0\noffset_y = 0\nwidth = 2\nheight = 2\n\n'
            '[colors."#"]',
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'rock\.toml'):
            sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestPixels:
    """check_pixels_survive_a_save_round_trip."""

    def test_a_faithful_save_passes(self, tmp_path):
        """Pixels written and reloaded are the same."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_pixels_survive_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_changed_pixel_fails_naming_the_frame(self, tmp_path, mocker):
        """A save that flips a pixel fails, naming the file and the frame."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        save_altered(mocker=mocker, find='#.\n##', replace='..\n##')
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'rock\.toml.*frame'):
            sprite_files.check_pixels_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )

    def test_a_lost_frame_fails(self, tmp_path, mocker):
        """A save that drops a frame fails on the frame count."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        save_altered(
            mocker=mocker,
            find='[[animation.frame]]\nnamespace = "walk"\nframe_index = 1\nframe_interval = 0.75\n'
            'pixels = """\n.#\n##\n"""\n\n',
            replace='',
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'walker\.toml.*frames'):
            sprite_files.check_pixels_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestMetadata:
    """check_metadata_survives_a_save_round_trip."""

    def test_a_faithful_save_passes(self, tmp_path):
        """Name, description, frame_anchor and hitbox written and reloaded are the same."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_metadata_survives_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_dropped_description_fails(self, tmp_path, mocker):
        """A save that drops the description fails, naming the file."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        save_altered(mocker=mocker, find='A grey rock.', replace='')
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'rock\.toml'):
            sprite_files.check_metadata_survives_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestSaveWritesTheSpritesText:
    """check_save_writes_the_sprites_text."""

    def test_the_real_save_passes(self, tmp_path):
        """Save and sprite_to_text are one path, so their texts are equal."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_save_writes_the_sprites_text(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_save_that_writes_other_text_fails_naming_the_file(self, tmp_path, mocker):
        """A save that diverges from sprite_to_text fails."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        save_altered(mocker=mocker, find='A grey rock.', replace='')
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'rock\.toml: save wrote text that differs'):
            sprite_files.check_save_writes_the_sprites_text(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestBothSpriteClassesSaveTheSameText:
    """check_both_sprite_classes_save_the_same_text."""

    @pytest.mark.parametrize('text', [STATIC_SPRITE, ANIMATED_SPRITE], ids=['static', 'animated'])
    def test_the_real_saves_pass(self, tmp_path, text):
        """Both classes save through AnimatedSprite.save, so their texts are equal."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=text)
        sprite_files.check_both_sprite_classes_save_the_same_text(
            sprite_file=sprite_file, directory=tmp_path / 'saved'
        )

    def test_a_bitmappy_save_that_drops_the_art_fails_naming_the_file(self, tmp_path, mocker):
        """The bug this check guards: a load that fills the art with magenta saves blank art."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        original = BitmappySprite._take_pixels_of_the_frame

        def blank_art(sprite, *, frame):
            original(sprite, frame=frame)
            sprite.pixels = [(255, 0, 255)] * len(sprite.pixels)

        mocker.patch.object(BitmappySprite, '_take_pixels_of_the_frame', blank_art)

        with pytest.raises(AssertionError, match=r'rock\.toml:\d+: BitmappySprite saves'):
            sprite_files.check_both_sprite_classes_save_the_same_text(
                sprite_file=sprite_file, directory=tmp_path / 'saved'
            )


class TestSaveKeepsTheParsedDocument:
    """check_save_keeps_the_parsed_document."""

    def test_the_real_save_passes(self, tmp_path):
        """A loaded sprite saves back to the document its file parses to."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        sprite_files.check_save_keeps_the_parsed_document(sprite_file=sprite_file)

    def test_an_explicit_opaque_alpha_counts_as_no_alpha(self, tmp_path):
        """A save drops alpha = 255 (BUGS.md #200 item 4): the check allows that one difference."""
        text = STATIC_SPRITE.replace('blue = 90\n', 'blue = 90\nalpha = 255\n')
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=text)
        sprite_files.check_save_keeps_the_parsed_document(sprite_file=sprite_file)

    def test_a_document_without_colors_is_compared_as_it_is(self, tmp_path, mocker):
        """A document with no [colors] table has no alpha to set aside.

        Current version: an older or header-less text would gain [colors] in its upgrade.
        """
        text = '[glitchygames]\nkind = "sprite"\nversion = 2\n\n[sprite]\nname = "none"\n'
        sprite_file = write_sprite(directory=tmp_path, name='none.toml', text=text)
        mocker.patch.object(sprite_files, 'sprite_from_text')
        mocker.patch.object(sprite_files, 'sprite_to_text', return_value=text)
        sprite_files.check_save_keeps_the_parsed_document(sprite_file=sprite_file)

    def test_a_dropped_color_fails_naming_the_table(self, tmp_path, mocker):
        """A save that changes the document fails, naming the file and the table that differs."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        mocker.patch.object(
            sprite_files,
            'sprite_to_text',
            return_value=STATIC_SPRITE.replace('[colors."#"]', '[colors."x"]'),
        )
        with pytest.raises(
            AssertionError, match=r'rock\.toml: a save changes the parsed document \(colors\)'
        ):
            sprite_files.check_save_keeps_the_parsed_document(sprite_file=sprite_file)


class TestTransitions:
    """check_transitions_survive_a_save_round_trip."""

    def test_a_faithful_save_passes(self, tmp_path):
        """Transitions written back as read pass."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_transitions_survive_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_a_sprite_without_transitions_passes(self, tmp_path):
        """No transitions before and none after pass."""
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        sprite_files.check_transitions_survive_a_save_round_trip(
            sprite_file=sprite_file, directory=saved_directory
        )

    def test_dropped_transitions_fail(self, tmp_path, mocker):
        """A writer that drops the [[transition]] sections fails, naming the file."""
        sprite_file = write_sprite(directory=tmp_path, name='walker.toml', text=ANIMATED_SPRITE)
        save_altered(
            mocker=mocker,
            find='[[transition]]\nfrom = "walk"\nto = "walk"\nwhen = "timer > 1.0"\n\n',
            replace='',
        )
        saved_directory = tmp_path / 'saved'
        saved_directory.mkdir()
        with pytest.raises(AssertionError, match=r'walker\.toml'):
            sprite_files.check_transitions_survive_a_save_round_trip(
                sprite_file=sprite_file, directory=saved_directory
            )


class TestAnimatedSpriteFiles:
    """animated_sprite_files."""

    def test_only_files_with_an_animation_are_returned_sorted_across_directories(self, tmp_path):
        """Animated sprites from every directory come back, each directory sorted."""
        first = tmp_path / 'first'
        second = tmp_path / 'second'
        first.mkdir()
        second.mkdir()
        write_sprite(directory=first, name='b_static.toml', text=STATIC_SPRITE)
        animated_b = write_sprite(directory=first, name='b.toml', text=ANIMATED_SPRITE)
        animated_a = write_sprite(directory=first, name='a.toml', text=ANIMATED_SPRITE)
        animated_c = write_sprite(directory=second, name='c.toml', text=ONE_FRAME_ANIMATED_SPRITE)
        write_sprite(directory=second, name='notes.txt', text='[[animation]]')

        assert sprite_files.animated_sprite_files(directories=[first, second]) == [
            animated_a,
            animated_b,
            animated_c,
        ]

    def test_no_directories_give_no_files(self):
        """Nothing in, nothing out."""
        assert sprite_files.animated_sprite_files(directories=[]) == []


# The repository discovery and the checks the sprite audit found missing
# (plans/2026-11-25-sprite-cleanup.md, Tasks 1 and 2)

# A sprite in the current format that passes every check below, in the writer's own layout
CLEAN_SPRITE = '''[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "clean"
color_budget = "8-bit"
color_palette = "32-bit RGBA"

[sprite.hitbox]
offset_x = 0
offset_y = 0
width = 2
height = 2

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = """
█a
a█
"""

[[animation.frame]]
namespace = "idle"
frame_index = 1
pixels = """
a█
█a
"""

[colors]
[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

[colors."a"]
red = 10
green = 20
blue = 30

'''
# A color entry added after the clean sprite's, with its own glyph
EXTRA_COLOR = '\n[colors."{glyph}"]\nred = {red}\ngreen = {green}\nblue = {blue}\n'


def line_of(*, text: str, line_text: str, occurrence: int = 1) -> int:
    """Return the line number (from 1) of the n-th line equal to ``line_text``.

    Returns:
        int: The line.

    """
    numbers = [
        number for number, line in enumerate(text.splitlines(), start=1) if line == line_text
    ]
    return numbers[occurrence - 1]


def clean_sprite_with(*, old: str = '', new: str = '', extra: str = '') -> str:
    """Return the clean sprite with one replacement and text appended.

    Returns:
        str: The sprite file's text.

    """
    text = CLEAN_SPRITE.replace(old, new, 1) if old else CLEAN_SPRITE
    return text + extra


class TestIsSpriteDocument:
    """is_sprite_document: a sprite by content."""

    @pytest.mark.parametrize(
        'document',
        [
            {'sprite': {'name': 'a'}},
            {'glitchygames': {'kind': 'sprite', 'version': 1}},
            {'animation': [{'namespace': 'idle', 'frame': [{'pixels': 'a'}]}]},
        ],
        ids=['a sprite table', 'a sprite header', 'animation frames'],
    )
    def test_a_sprite_is_recognized(self, document):
        assert sprite_files.is_sprite_document(document=document)

    @pytest.mark.parametrize(
        'document',
        [
            {'project': {'name': 'glitchygames'}},
            {'glitchygames': {'kind': 'sound', 'version': 1}},
            {'glitchygames': 3},
            {'animation': [{'namespace': 'idle'}]},
            {'animation': 'not a list'},
        ],
        ids=['pyproject', 'a sound header', 'a header not a table', 'no frames', 'a string'],
    )
    def test_anything_else_is_not(self, document):
        assert not sprite_files.is_sprite_document(document=document)

    def test_broken_toml_is_read_for_the_marks(self):
        """A sprite file that is not valid TOML is still a sprite file (it fails the schema)."""
        assert sprite_files.is_sprite_text(text='[sprite]\nname = \n')
        assert sprite_files.is_sprite_text(text='[[animation]]\nframe = = 1\n')
        assert sprite_files.is_sprite_text(text='kind = "sprite"\nbroken = \n')
        assert not sprite_files.is_sprite_text(text='[speed]\nmaximum = \n')


class TestSpriteFilesByContent:
    """sprite_files_by_content and the repository listing it reads."""

    def test_only_toml_files_holding_a_sprite_are_returned_sorted(self, tmp_path):
        frames = write_sprite(
            directory=tmp_path, name='b.toml', text='[[animation]]\n[[animation.frame]]\n'
        )
        static = write_sprite(directory=tmp_path, name='a.toml', text=STATIC_SPRITE)
        notes = write_sprite(directory=tmp_path, name='notes.txt', text=STATIC_SPRITE)
        settings = write_sprite(directory=tmp_path, name='c.toml', text='[speed]\nmaximum = 3\n')

        assert sprite_files.sprite_files_by_content(
            candidate_files=[frames, notes, settings, tmp_path / 'gone.toml', static]
        ) == [static, frames]

    def test_a_folder_git_does_not_know_fails_rather_than_listing_nothing(self, tmp_path):
        folder = tmp_path / 'not-a-repository'
        folder.mkdir()

        with pytest.raises(RuntimeError, match=r'git ls-files failed in .*not-a-repository'):
            sprite_files.tracked_files(repository_root=folder)

    def test_tracked_files_ignore_a_git_hooks_variables(self, mocker, tmp_path):
        """A GIT_DIR inherited from a hook would list another repository: it is dropped."""
        git(repository=tmp_path, arguments=['init', '--quiet'])
        sprite_file = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        git(repository=tmp_path, arguments=['add', 'rock.toml'])
        mocker.patch.dict(
            'os.environ', {'GIT_DIR': str(Path(sprite_files.__file__).resolve().parent)}
        )

        assert sprite_files.repository_sprite_files(repository_root=tmp_path) == [sprite_file]


class TestSpriteFileLines:
    """sprite_file_lines: where each table is, for the messages."""

    def test_every_table_is_found_and_pixel_rows_are_never_tables(self):
        text = clean_sprite_with(
            old='a█\n█a\n"""\n',
            new='[█\n█a\n"""\n\n[animation.frame.hitbox]\nwidth = 1\n',
            extra=(
                '\n[[transition]]\nfrom = "idle"\nto = "idle"\n\n[swatches.livery]\nhelmet = "a"\n'
            ),
        )

        lines = sprite_files.sprite_file_lines(text=text)

        assert lines.header == 1
        assert lines.sprite == line_of(text=text, line_text='[sprite]')
        assert lines.sprite_hitbox == line_of(text=text, line_text='[sprite.hitbox]')
        assert lines.colors == line_of(text=text, line_text='[colors]')
        assert lines.color_line(glyph='█') == line_of(text=text, line_text='[colors."█"]')
        assert lines.color_line(glyph='a') == line_of(text=text, line_text='[colors."a"]')
        assert lines.animations == [line_of(text=text, line_text='[[animation]]')]
        assert lines.frames == [
            [
                line_of(text=text, line_text='[[animation.frame]]'),
                line_of(text=text, line_text='[[animation.frame]]', occurrence=2),
            ]
        ]
        assert lines.frame_hitboxes == [
            [None, line_of(text=text, line_text='[animation.frame.hitbox]')]
        ]
        assert lines.transitions == [line_of(text=text, line_text='[[transition]]')]

    def test_a_bare_glyph_an_inline_palette_and_no_palette_have_lines(self):
        bare = sprite_files.sprite_file_lines(text='[sprite]\n\n[colors.a]\nred = 1\n')
        inline = sprite_files.sprite_file_lines(text='[sprite]\n\n[colors]\na = {red = 1}\n')
        none = sprite_files.sprite_file_lines(text='[sprite]\nname = "x"\n')

        assert bare.color_line(glyph='a') == 3
        assert inline.color_line(glyph='a') == 3
        assert none.color_line(glyph='a') == 1


class TestHeaderHasTheCurrentVersion:
    """check_header_has_the_current_version."""

    def test_the_current_header_passes(self, tmp_path):
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

        sprite_files.check_header_has_the_current_version(sprite_file=sprite_file)

    def test_no_header_fails_naming_the_file_and_line_1(self, tmp_path):
        text = CLEAN_SPRITE.replace('[glitchygames]\nkind = "sprite"\nversion = 2\n\n', '')
        sprite_file = write_sprite(directory=tmp_path, name='old.toml', text=text)

        with pytest.raises(AssertionError, match=r'old\.toml:1: no \[glitchygames\] header'):
            sprite_files.check_header_has_the_current_version(sprite_file=sprite_file)

    def test_another_version_fails_naming_the_headers_line(self, tmp_path):
        text = '# a comment\n' + CLEAN_SPRITE.replace('version = 2', 'version = 7')
        sprite_file = write_sprite(directory=tmp_path, name='future.toml', text=text)

        with pytest.raises(AssertionError, match=r"future\.toml:2: header kind = 'sprite', ver"):
            sprite_files.check_header_has_the_current_version(sprite_file=sprite_file)

    def test_a_header_that_is_not_a_table_fails(self, tmp_path):
        text = 'glitchygames = 3\n' + STATIC_SPRITE
        sprite_file = write_sprite(directory=tmp_path, name='odd.toml', text=text)

        with pytest.raises(AssertionError, match=r'odd\.toml:None: header kind = None'):
            sprite_files.check_header_has_the_current_version(sprite_file=sprite_file)


class TestTransparencyKeyEntryIsPresent:
    """check_transparency_key_entry_is_present."""

    def test_the_key_entry_passes(self, tmp_path):
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

        sprite_files.check_transparency_key_entry_is_present(sprite_file=sprite_file)

    def test_a_missing_key_fails_naming_the_file_line_and_glyph(self, tmp_path):
        """The old '.' key instead of the block: the message names both."""
        text = CLEAN_SPRITE.replace('[colors."█"]', '[colors."."]').replace('█', '.')
        sprite_file = write_sprite(directory=tmp_path, name='dotted.toml', text=text)
        colors_line = line_of(text=text, line_text='[colors]')

        with pytest.raises(
            AssertionError,
            match=rf"dotted\.toml:{colors_line}: no \[colors\.\"█\"\] entry .* glyph '█' "
            r"\(magenta glyphs instead: \['\.'\]\)",
        ):
            sprite_files.check_transparency_key_entry_is_present(sprite_file=sprite_file)

    def test_a_key_of_another_color_fails_naming_its_line(self, tmp_path):
        text = CLEAN_SPRITE.replace(
            'red = 255\ngreen = 0\nblue = 255', 'red = 1\ngreen = 0\nblue = 1'
        )
        sprite_file = write_sprite(directory=tmp_path, name='odd.toml', text=text)
        key_line = line_of(text=text, line_text='[colors."█"]')

        with pytest.raises(
            AssertionError, match=rf"odd\.toml:{key_line}: glyph '█' is \(1, 0, 1, 0\)"
        ):
            sprite_files.check_transparency_key_entry_is_present(sprite_file=sprite_file)

    def test_an_opaque_key_fails_as_version_ones_form(self, tmp_path):
        text = CLEAN_SPRITE.replace('blue = 255\nalpha = 0\n', 'blue = 255\n', 1)
        sprite_file = write_sprite(directory=tmp_path, name='opaque.toml', text=text)

        with pytest.raises(
            AssertionError,
            match=r"glyph '█' is \(255, 0, 255, 255\); the transparency key is \(255, 0, 255, 0\)",
        ):
            sprite_files.check_transparency_key_entry_is_present(sprite_file=sprite_file)


class TestNoKeyStandIn:
    """check_no_key_stand_in: opaque magenta on another glyph, used as the key."""

    def test_the_block_key_and_translucent_magenta_pass(self, tmp_path):
        """Magenta's RGB is no longer reserved: only an opaque stand-in for the key fails."""
        text = clean_sprite_with(
            old='a█\n█a\n"""',
            new='p█\n█a\n"""',
            extra=EXTRA_COLOR.format(glyph='p', red=255, green=0, blue=255).replace(
                'blue = 255\n', 'blue = 255\nalpha = 128\n'
            ),
        )
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=text)

        sprite_files.check_no_key_stand_in(sprite_file=sprite_file)

    def test_a_glyph_drawn_only_as_whole_frames_of_magenta_is_visible_magenta(self, tmp_path):
        """colors.toml frame 4: a frame all of B, a color demo the owner wants drawn."""
        # Version 1: version 2 reads any opaque magenta as a color and skips the search
        text = clean_sprite_with(
            old='a█\n█a\n"""',
            new='BB\nBB\n"""',
            extra=EXTRA_COLOR.format(glyph='B', red=255, green=0, blue=255),
        ).replace('version = 2', 'version = 1', 1)
        sprite_file = write_sprite(directory=tmp_path, name='colors.toml', text=text)

        sprite_files.check_no_key_stand_in(sprite_file=sprite_file)

    def test_a_magenta_background_around_art_fails_naming_glyph_line_and_frame(self, tmp_path):
        text = clean_sprite_with(
            old='a█\n█a\n"""',
            new='a@\n@a\n"""',
            extra=EXTRA_COLOR.format(glyph='@', red=255, green=0, blue=255),
        ).replace('version = 2', 'version = 1', 1)
        sprite_file = write_sprite(directory=tmp_path, name='door.toml', text=text)
        glyph_line = line_of(text=text, line_text='[colors."@"]')
        frame_line = line_of(text=text, line_text='[[animation.frame]]', occurrence=2)

        with pytest.raises(
            AssertionError,
            match=rf"door\.toml: line {glyph_line}: glyph '@' is opaque magenta and stands in "
            rf"for the key: it is the transparent area around the art of animation 'idle' "
            rf'frame 1 \(line {frame_line}\)',
        ):
            sprite_files.check_no_key_stand_in(sprite_file=sprite_file)

    def test_the_old_dot_key_and_an_unused_magenta_glyph_fail(self, tmp_path):
        extra = EXTRA_COLOR.format(glyph='.', red=255, green=0, blue=255) + EXTRA_COLOR.format(
            glyph='z', red=255, green=0, blue=255
        )
        text = clean_sprite_with(old='a█\n█a\n"""', new='a.\n.a\n"""', extra=extra).replace(
            'version = 2', 'version = 1', 1
        )
        sprite_file = write_sprite(directory=tmp_path, name='old.toml', text=text)
        dot_line = line_of(text=text, line_text='[colors."."]')
        z_line = line_of(text=text, line_text='[colors."z"]')

        with pytest.raises(
            AssertionError,
            match=rf"old\.toml: line {dot_line}: glyph '\.' .* the old transparency key; "
            rf"line {z_line}: glyph 'z' .* never drawn",
        ):
            sprite_files.check_no_key_stand_in(sprite_file=sprite_file)

    def test_in_version_two_opaque_magenta_around_art_is_a_color(self, tmp_path):
        """Version 2 reads opaque magenta as a color of its own: nothing stands in for the key."""
        text = clean_sprite_with(
            old='a█\n█a\n"""',
            new='a@\n@a\n"""',
            extra=EXTRA_COLOR.format(glyph='@', red=255, green=0, blue=255),
        )
        sprite_file = write_sprite(directory=tmp_path, name='door.toml', text=text)

        sprite_files.check_no_key_stand_in(sprite_file=sprite_file)


class TestNoFullyTransparentColorStandsInForTheKey:
    """check_no_fully_transparent_color_stands_in_for_the_key."""

    def test_interior_alpha_zero_and_an_empty_frame_pass(self, tmp_path):
        """Per-pixel alpha inside the art is allowed; a frame with no rows has no border."""
        extra = EXTRA_COLOR.format(glyph='t', red=1, green=2, blue=3).replace(
            'blue = 3\n', 'blue = 3\nalpha = 0\n'
        )
        text = clean_sprite_with(
            old='a█\n█a\n"""',
            new='aaa\nata\naaa\n"""\n\n[[animation.frame]]\npixels = ""',
            extra=extra,
        )
        sprite_file = write_sprite(directory=tmp_path, name='glass.toml', text=text)

        sprite_files.check_no_fully_transparent_color_stands_in_for_the_key(sprite_file=sprite_file)

    @pytest.mark.parametrize(
        'pixels', ['tttt', 'tt\ntt', 'ttt\ntat\nttt'], ids=['one row', 'two rows', 'three rows']
    )
    def test_an_alpha_zero_background_fails_naming_glyph_line_and_frame(self, tmp_path, pixels):
        extra = EXTRA_COLOR.format(glyph='t', red=1, green=2, blue=3).replace(
            'blue = 3\n', 'blue = 3\nalpha = 0\n'
        )
        text = clean_sprite_with(old='a█\n█a\n"""', new=f'{pixels}\n"""', extra=extra)
        sprite_file = write_sprite(directory=tmp_path, name='ghost.toml', text=text)
        glyph_line = line_of(text=text, line_text='[colors."t"]')

        with pytest.raises(
            AssertionError,
            match=rf"ghost\.toml: line {glyph_line}: glyph 't' \(1, 2, 3, 0\) covers \d+% of "
            r"the border of animation 'idle' frame 1",
        ):
            sprite_files.check_no_fully_transparent_color_stands_in_for_the_key(
                sprite_file=sprite_file
            )


class TestWriterRoundTripKeepsTheText:
    """check_writer_round_trip_keeps_the_text: a save over the file's text gives it back."""

    def test_the_writers_own_text_passes(self, tmp_path):
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

        sprite_files.check_writer_round_trip_keeps_the_text(sprite_file=sprite_file)

    def test_comments_and_a_layout_of_its_own_pass(self, tmp_path):
        """A save over the text keeps what the new-file layout would not: comments, blank lines."""
        commented = CLEAN_SPRITE.replace('loop = true\n', 'loop = true  # forever\n\n', 1)
        text = f'# A note\n{commented}'
        sprite_file = write_sprite(directory=tmp_path, name='noted.toml', text=text)

        sprite_files.check_writer_round_trip_keeps_the_text(sprite_file=sprite_file)

    def test_a_file_without_the_header_fails_naming_the_line(self, tmp_path):
        """A save writes the current version, so a header-less file is not kept as it is."""
        text = CLEAN_SPRITE.replace('[glitchygames]\nkind = "sprite"\nversion = 2\n\n', '', 1)
        assert text != CLEAN_SPRITE
        sprite_file = write_sprite(directory=tmp_path, name='old.toml', text=text)

        with pytest.raises(
            AssertionError, match=r"old\.toml:1: a save writes '\[glitchygames\]' where the file"
        ):
            sprite_files.check_writer_round_trip_keeps_the_text(sprite_file=sprite_file)


class TestTextIsInTheWritersLayout:
    """check_text_is_in_the_writers_layout: the document written as a new file is the text."""

    def test_the_writers_own_text_passes(self, tmp_path):
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

        sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)

    def test_a_layout_difference_fails_naming_the_line_and_both_versions(self, tmp_path):
        text = CLEAN_SPRITE.replace('loop = true\n', 'loop = true\n\n', 1)
        sprite_file = write_sprite(directory=tmp_path, name='spaced.toml', text=text)
        line = line_of(text=text, line_text='loop = true') + 2

        with pytest.raises(
            AssertionError,
            match=rf"spaced\.toml:{line}: the writer writes '\[\[animation\.frame\]\]' where "
            r"the file has ''",
        ):
            sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)

    def test_comment_lines_do_not_count(self, tmp_path):
        text = CLEAN_SPRITE.replace('loop = true\n', '# it repeats\n  # """\nloop = true\n', 1)
        sprite_file = write_sprite(directory=tmp_path, name='noted.toml', text='# Top\n' + text)

        sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)

    def test_a_layout_difference_below_a_comment_names_the_files_own_line(self, tmp_path):
        text = '# Top\n' + CLEAN_SPRITE.replace('loop = true\n', 'loop = true\n\n', 1)
        sprite_file = write_sprite(directory=tmp_path, name='spaced.toml', text=text)
        line = line_of(text=text, line_text='loop = true') + 2

        with pytest.raises(AssertionError, match=rf'spaced\.toml:{line}: '):
            sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)

    def test_an_inline_comment_still_fails(self, tmp_path):
        text = CLEAN_SPRITE.replace('loop = true\n', 'loop = true  # repeats\n', 1)
        sprite_file = write_sprite(directory=tmp_path, name='inline.toml', text=text)

        with pytest.raises(AssertionError, match='# repeats'):
            sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)

    @pytest.mark.parametrize('quotes', ['"""', "'''"])
    def test_a_pixel_row_starting_with_the_comment_sign_is_not_a_comment(self, quotes):
        text = f'pixels = {quotes}\n#a\n{quotes}\n# gone\nloop = true\n'

        assert sprite_files.lines_without_comment_lines(text=text) == [
            (1, f'pixels = {quotes}'),
            (2, '#a'),
            (3, quotes),
            (5, 'loop = true'),
            (6, ''),
        ]

    def test_the_other_quotes_inside_a_string_do_not_close_it(self):
        """Three single quotes inside a triple-double-quoted string are text, not its end."""
        text = 'pixels = """\n\'\'\'\n# still pixels\n"""\n# gone\n'

        assert sprite_files.lines_without_comment_lines(text=text) == [
            (1, 'pixels = """'),
            (2, "'''"),
            (3, '# still pixels'),
            (4, '"""'),
            (6, ''),
        ]

    def test_a_missing_final_newline_fails_at_the_end_of_the_file(self, tmp_path):
        sprite_file = write_sprite(
            directory=tmp_path, name='short.toml', text=CLEAN_SPRITE.removesuffix('\n')
        )

        with pytest.raises(AssertionError, match=r"where the file has '<end of file>'"):
            sprite_files.check_text_is_in_the_writers_layout(sprite_file=sprite_file)


class TestHitboxesAreInsideTheirFrames:
    """check_hitboxes_are_inside_their_frames."""

    def test_hitboxes_inside_their_frames_pass(self, tmp_path):
        """The clean sprite's, a frame's own and a static sprite's."""
        animated = write_sprite(
            directory=tmp_path,
            name='clean.toml',
            text=clean_sprite_with(
                old='a█\n█a\n"""\n',
                new=(
                    'a█\n█a\n"""\n\n[animation.frame.hitbox]\noffset_x = 1\nwidth = 1\nheight = 2\n'
                ),
            ),
        )
        static = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)
        without_hitbox = write_sprite(
            directory=tmp_path,
            name='frames.toml',
            text='[[animation]]\n[[animation.frame]]\nframe_index = 0\n',
        )

        sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=animated)
        sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=static)
        sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=without_hitbox)

    def test_a_sprite_hitbox_reaching_outside_fails_naming_its_line(self, tmp_path):
        text = CLEAN_SPRITE.replace('width = 2', 'width = 3', 1)
        sprite_file = write_sprite(directory=tmp_path, name='wide.toml', text=text)
        line = line_of(text=text, line_text='[sprite.hitbox]')

        with pytest.raises(
            AssertionError,
            match=rf'wide\.toml: line {line}: \[sprite\.hitbox\] \(0, 0, 3x2\) reaches outside '
            r"animation 'idle' frame 0 \(2x2",
        ):
            sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=sprite_file)

    def test_an_empty_frame_hitbox_fails_naming_its_line(self, tmp_path):
        text = clean_sprite_with(
            old='a█\n█a\n"""\n',
            new='a█\n█a\n"""\n\n[animation.frame.hitbox]\nwidth = 0\nheight = 2\n',
        )
        sprite_file = write_sprite(directory=tmp_path, name='flat.toml', text=text)
        line = line_of(text=text, line_text='[animation.frame.hitbox]')

        with pytest.raises(
            AssertionError,
            match=rf"flat\.toml: line {line}: the hitbox of animation 'idle' frame 1 is 0x2",
        ):
            sprite_files.check_hitboxes_are_inside_their_frames(sprite_file=sprite_file)


class TestEveryPaletteEntryIsDrawn:
    """check_every_palette_entry_is_drawn."""

    def test_every_entry_drawn_and_an_unused_key_pass(self, tmp_path):
        text = CLEAN_SPRITE.replace('█a\na█', 'aa\naa').replace('a█\n█a', 'aa\naa')
        sprite_file = write_sprite(directory=tmp_path, name='solid.toml', text=text)

        sprite_files.check_every_palette_entry_is_drawn(sprite_file=sprite_file)

    def test_an_unused_entry_fails_naming_glyph_and_line(self, tmp_path):
        text = clean_sprite_with(extra=EXTRA_COLOR.format(glyph='4', red=1, green=2, blue=3))
        sprite_file = write_sprite(directory=tmp_path, name='girl.toml', text=text)
        line = line_of(text=text, line_text='[colors."4"]')

        with pytest.raises(
            AssertionError, match=rf"girl\.toml: line {line}: glyph '4' \(1, 2, 3, 255\) is never"
        ):
            sprite_files.check_every_palette_entry_is_drawn(sprite_file=sprite_file)


class TestColorKeysAreDeclared:
    """check_color_keys_are_declared."""

    def test_both_color_keys_pass(self, tmp_path):
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

        sprite_files.check_color_keys_are_declared(sprite_file=sprite_file)

    @pytest.mark.parametrize('key', ['color_budget', 'color_palette'])
    def test_a_missing_color_key_fails_naming_it_and_the_sprite_line(self, tmp_path, key):
        text = re.sub(rf'{key} = "[^"]*"\n', '', CLEAN_SPRITE)
        sprite_file = write_sprite(directory=tmp_path, name='plain.toml', text=text)
        line = line_of(text=text, line_text='[sprite]')

        with pytest.raises(AssertionError, match=rf'plain\.toml:{line}: no {key} in \[sprite\]'):
            sprite_files.check_color_keys_are_declared(sprite_file=sprite_file)

    def test_a_frame_only_file_fails_at_line_1_naming_both(self, tmp_path):
        sprite_file = write_sprite(
            directory=tmp_path, name='frames.toml', text='[[animation]]\n[[animation.frame]]\n'
        )

        with pytest.raises(
            AssertionError, match=r'frames\.toml:1: no color_budget or color_palette'
        ):
            sprite_files.check_color_keys_are_declared(sprite_file=sprite_file)


class TestStemsStayApartUnderTheGgSeparator:
    """check_stems_stay_apart_under_the_gg_separator: the .gg. separator's pin."""

    @pytest.mark.parametrize(
        ('stem', 'other'),
        [
            ('brick_wall', 'brick_wall_grey'),
            ('brick_wall', 'brick_wall_outline'),
            ('slime-jump', 'slime-jump-n-jiggle'),
            ('slime-jump', 'slime-jump-alpha'),
        ],
    )
    def test_the_audits_prefix_pairs_stay_apart(self, tmp_path, stem, other):
        """A discovery by prefix would pair them; the .gg. separator does not."""
        sprite_files.check_stems_stay_apart_under_the_gg_separator(
            sprite_files=[tmp_path / f'{stem}.toml', tmp_path / f'{other}.toml']
        )

    def test_renamed_files_keep_their_stems(self, tmp_path):
        assert sprite_files.sprite_file_stem(sprite_file=tmp_path / 'ember.gg.toml') == 'ember'
        assert sprite_files.sprite_file_stem(sprite_file=tmp_path / 'ember.toml') == 'ember'

    def test_a_stem_holding_gg_fails_and_its_companion_reading_is_named(self, tmp_path):
        with pytest.raises(
            AssertionError,
            match=r"ember\.gg\.lighting\.toml:1: the stem 'ember\.gg\.lighting' holds '\.gg'; "
            r'.*ember\.gg\.lighting\.toml:1: renamed ember\.gg\.lighting\.gg\.toml, it reads as '
            r"a companion of 'ember'",
        ):
            sprite_files.check_stems_stay_apart_under_the_gg_separator(
                sprite_files=[tmp_path / 'ember.toml', tmp_path / 'ember.gg.lighting.toml']
            )

    def test_the_same_stem_in_two_folders_is_no_pair(self, tmp_path):
        sprite_files.check_stems_stay_apart_under_the_gg_separator(
            sprite_files=[tmp_path / 'a' / 'ember.toml', tmp_path / 'b' / 'ember_glow.toml']
        )


class TestNoByteIdenticalCopies:
    """check_no_byte_identical_copies."""

    def test_different_files_pass(self, tmp_path):
        first = write_sprite(directory=tmp_path, name='a.toml', text=CLEAN_SPRITE)
        second = write_sprite(directory=tmp_path, name='b.toml', text=STATIC_SPRITE)

        sprite_files.check_no_byte_identical_copies(sprite_files=[first, second])

    def test_a_copy_fails_naming_both_files(self, tmp_path):
        first = write_sprite(directory=tmp_path, name='slime-jump.toml', text=CLEAN_SPRITE)
        second = write_sprite(directory=tmp_path, name='slime_jump.toml', text=CLEAN_SPRITE)
        third = write_sprite(directory=tmp_path, name='rock.toml', text=STATIC_SPRITE)

        with pytest.raises(
            AssertionError,
            match=r'identical sprite files: .*slime-jump\.toml:1 = .*slime_jump\.toml:1 \(',
        ):
            sprite_files.check_no_byte_identical_copies(sprite_files=[first, second, third])


class TestFrameIntervalsAreWholeSixtieths:
    """check_frame_intervals_are_whole_sixtieths (later: the physics plan's tick)."""

    def test_whole_sixtieths_pass(self, tmp_path):
        text = clean_sprite_with(
            old='frame_index = 1\n', new='frame_index = 1\nframe_interval = 0.05\n'
        )
        sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=text)

        sprite_files.check_frame_intervals_are_whole_sixtieths(sprite_file=sprite_file)

    def test_off_the_grid_intervals_fail_naming_each_line(self, tmp_path):
        text = CLEAN_SPRITE.replace('frame_interval = 0.5', 'frame_interval = 0.12').replace(
            'frame_index = 1\n', 'frame_index = 1\nframe_interval = 0.09\n'
        )
        sprite_file = write_sprite(directory=tmp_path, name='bomb.toml', text=text)
        animation_line = line_of(text=text, line_text='[[animation]]')
        frame_line = line_of(text=text, line_text='[[animation.frame]]', occurrence=2)

        with pytest.raises(
            AssertionError,
            match=rf"bomb\.toml: line {animation_line}: animation 'idle' frame_interval 0\.12 is "
            rf"7\.2/60 s; line {frame_line}: animation 'idle' frame 1 frame_interval 0\.09 is "
            r'5\.4/60 s',
        ):
            sprite_files.check_frame_intervals_are_whole_sixtieths(sprite_file=sprite_file)


class TestTransitionConditionsHaveNoFloatLiterals:
    """check_transition_conditions_have_no_float_literals (later: the physics plan's tick)."""

    def test_whole_numbers_and_dotted_names_pass(self, tmp_path):
        extra = '\n[[transition]]\nfrom = "v1.2"\nto = "idle"\nwhen = "timer > 3"\n'
        sprite_file = write_sprite(
            directory=tmp_path, name='clean.toml', text=clean_sprite_with(extra=extra)
        )

        sprite_files.check_transition_conditions_have_no_float_literals(sprite_file=sprite_file)

    def test_a_float_condition_or_value_fails_naming_its_line(self, tmp_path):
        extra = (
            '\n[[transition]]\nfrom = "idle"\nto = "strike"\nwhen = "timer > 0.3"\n'
            '\n[[transition]]\nfrom = "strike"\nto = "idle"\ndelay = 0.5\n'
        )
        text = clean_sprite_with(extra=extra)
        sprite_file = write_sprite(directory=tmp_path, name='cobra.toml', text=text)
        first = line_of(text=text, line_text='[[transition]]')
        second = line_of(text=text, line_text='[[transition]]', occurrence=2)

        with pytest.raises(
            AssertionError,
            match=rf"cobra\.toml: line {first}: idle -> strike: when = 'timer > 0\.3'; "
            rf'line {second}: strike -> idle: delay = 0\.5',
        ):
            sprite_files.check_transition_conditions_have_no_float_literals(sprite_file=sprite_file)


def test_the_version_two_check_passes_a_clean_sprite(tmp_path):
    """A sprite the writer writes as version 2 correctly passes."""
    sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)

    sprite_files.check_version_two_write_keeps_every_pixel(sprite_file=sprite_file)


def test_the_version_two_check_names_every_problem_of_the_version_two_text(tmp_path, mocker):
    """A wrong header, key, color keys and pixels are each named."""
    sprite_file = write_sprite(directory=tmp_path, name='clean.toml', text=CLEAN_SPRITE)
    wrong = (
        '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "clean"\n'
        'profile = "8-bit"\npixels = """\naa\naa\n"""\n\n'
        '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\n\n'
        '[colors."a"]\nred = 10\ngreen = 20\nblue = 30\n'
    )
    mocker.patch.object(
        AnimatedSprite,
        'to_text',
        autospec=True,
        side_effect=lambda _sprite, **_options: wrong,
    )

    with pytest.raises(AssertionError) as raised:
        sprite_files.check_version_two_write_keeps_every_pixel(sprite_file=sprite_file)

    message = str(raised.value)
    for problem in (
        'the header is not version 2',
        'is not (255, 0, 255, 0)',
        '[sprite] lacks color_budget',
        '[sprite] lacks color_palette',
        '[sprite] still has profile',
        'differ from the loaded frames',
    ):
        assert problem in message
