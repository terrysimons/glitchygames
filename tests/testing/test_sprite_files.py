"""The sprite-file checks (glitchygames/testing/sprite_files.py): good sprites pass, bad ones fail.

Each ``check_*`` runs on a good synthetic sprite written to ``tmp_path`` (it passes) and on a bad
one (it raises ``AssertionError`` naming the sprite file). A save that loses data is injected by
patching ``AnimatedSprite.save`` to write an altered file, since the real writer keeps everything.
"""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from glitchygames.display_mode import set_display_mode
from glitchygames.sprites import AnimatedSprite
from glitchygames.testing import sprite_files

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
    '[[transition]]\nfrom = "walk"\nto = "walk"\n\n'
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
    original text altered the way a lossy writer would alter it.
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

    def test_a_one_frame_animation_is_skipped(self, tmp_path):
        """A one-frame animation is saved in the static format: skipped."""
        sprite_file = write_sprite(
            directory=tmp_path, name='blinker.toml', text=ONE_FRAME_ANIMATED_SPRITE
        )
        with pytest.raises(pytest.skip.Exception, match='static format'):
            sprite_files.check_hitboxes_survive_a_save_round_trip_unchanged(
                sprite_file=sprite_file, directory=tmp_path
            )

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
        """A document with no [colors] table has no alpha to set aside."""
        text = '[sprite]\nname = "none"\n'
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
            mocker=mocker, find='[[transition]]\nfrom = "walk"\nto = "walk"\n\n', replace=''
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
