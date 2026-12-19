"""Test the Mascot demo's forest (mascot_demo.forest): its place in the window, and depth.

The spec (plans/2026-11-24-engine-lighting-3-owl-forest.md, 5.1; Review Focus 1 and 5 of
plans/2026-11-24-engine-lighting-3-owl-forest-implementation.md): the forest is 320x180 native
pixels drawn at the owl's scale (window height // 160), centered, a smaller window showing its
middle; no window column is left uncovered at a size between two scale steps (1366x768: 4x,
341.5x192 native visible). The owl, the near trunk, stump, ferns and leaves share one layer in
which the sprite whose base (its feet, a trunk's foot) is lower on the screen is drawn in front.
The owl keeps its controls and its edge limits.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.world import position_world_sprites
from mascot_demo import forest
from mascot_demo.forest import (
    FOREST_LAYOUT,
    FOREST_PIECES,
    MIDDLE_FIRST_LAYER,
    TEXT_LAYER,
    BackdropTextError,
    ForestLayer,
    ForestPieceSprite,
    UnknownForestPieceError,
)
from tests.running_game_support import GameStart, running_game_from

if TYPE_CHECKING:
    from glitchygames.sprites import AnimatedSprite

# The owl's figure is this many native pixels a side, centered in its frame (the demo's spec)
FIGURE_NATIVE_SIZE = 32
# The forest's native size and center
NATIVE_WIDTH = 320
NATIVE_HEIGHT = 180
NATIVE_CENTER = (160, 90)
# The window sizes of Review Focus 1: the forest's own, the smallest named, one between steps
WINDOW_SIZES = [(1920, 1080), (800, 480), (1366, 768)]
DEMO_DISPLAY_SIZE = (1728, 972)
SMALL_DISPLAY_SIZE = (800, 480)
FRAME_SECONDS = 0.1
# Frames held toward each edge: far more than any window's width at walking speed
EDGE_FRAMES = 200
# The screen behind the forest
GUNMETAL_BLUE = (38, 54, 80)
# What the screen holds before the backdrop is drawn alone: a stale canvas no sprite draws
STALE_CANVAS_COLOR = (255, 0, 255)
# Native pixels between the owl's feet and the trunk's foot in the depth test
DEPTH_TEST_NATIVE_OFFSET = 6


def hold(*scancodes: int) -> None:
    """Make the frame's polled input hold exactly these keys."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(scancodes),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


def scene_on(size: tuple[int, int]) -> mascot_demo.Game:
    """Return the demo's scene on a window of that size, nothing held (for the fixtures).

    The display mode is set in a fixture, so the test display rule shows the canvas on the new
    display before the test body (tests/display_canvas.py).

    Returns:
        The scene.

    """
    set_display_mode(size=size)
    hold()
    return mascot_demo.Game(options={})


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default 1728 by 972 window.

    Returns:
        The scene.

    """
    return scene_on(DEMO_DISPLAY_SIZE)


@pytest.fixture
def small_scene() -> mascot_demo.Game:
    """Return the demo's scene on an 800 by 480 window.

    Returns:
        The scene.

    """
    return scene_on(SMALL_DISPLAY_SIZE)


@pytest.fixture(params=WINDOW_SIZES, ids=[f'{width}x{height}' for width, height in WINDOW_SIZES])
def scene_on_each_window_size(request: pytest.FixtureRequest) -> mascot_demo.Game:
    """Return the demo's scene on each of Review Focus 1's window sizes.

    Returns:
        The scene.

    """
    return scene_on(request.param)


def frame(scene: mascot_demo.Game, *, seconds: float = FRAME_SECONDS) -> None:
    """Run one frame's logic and sprite update, as the scene manager does."""
    scene.dt_tick(seconds)
    scene.update()


def position_and_render(scene: mascot_demo.Game) -> pygame.Surface:
    """Place the world sprites from the camera, as the engine does each frame, and render.

    Returns:
        The screen.

    """
    assert scene.screen is not None
    position_world_sprites(
        sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
    )
    scene.render(scene.screen)
    return scene.screen


def render_the_backdrop_alone(
    scene: mascot_demo.Game, *, backdrop: ForestPieceSprite
) -> pygame.Surface:
    """Hide every sprite but the backdrop, then place and render the scene from a cleared screen.

    The screen is first filled with a color no sprite or background uses, so a pixel the
    backdrop does not cover can never match it by chance.

    Returns:
        The screen.

    """
    assert scene.screen is not None
    for sprite in scene.all_sprites:
        if sprite is backdrop:
            continue
        if isinstance(sprite, ForestPieceSprite):
            sprite.hidden = True
        else:
            sprite.visible = 0
    scene.screen.fill(STALE_CANVAS_COLOR)
    scene.all_sprites.repaint_rect(scene.screen.get_rect())
    return position_and_render(scene)


def pieces_named(scene: mascot_demo.Game, name: str) -> list[ForestPieceSprite]:
    """Return the scene's forest pieces of one name.

    Returns:
        The pieces.

    """
    return [piece for piece in scene.forest_pieces if piece.forest_piece.name == name]


def owl_feet_y(scene: mascot_demo.Game) -> float:
    """Return the owl's feet line on screen: its figure's bottom, the figure centered in its frame.

    Returns:
        The y.

    """
    return scene.active_owl.rect.centery + FIGURE_NATIVE_SIZE * scene.owl_scale / 2


def put_owl_feet(scene: mascot_demo.Game, *, center_x: float, feet_y: float) -> None:
    """Put the owl with its feet at a point, through the demo's own position (no frame run)."""
    scene.position_x = center_x
    scene.position_y = feet_y - FIGURE_NATIVE_SIZE * scene.owl_scale / 2


def place_owl_feet(scene: mascot_demo.Game, *, center_x: float, feet_y: float) -> None:
    """Put the owl with its feet at a point (``put_owl_feet``), and run a frame."""
    put_owl_feet(scene, center_x=center_x, feet_y=feet_y)
    frame(scene)


def layer_of(scene: mascot_demo.Game, sprite: pygame.sprite.Sprite) -> int:
    """Return a sprite's layer in the scene's group.

    Returns:
        The layer.

    """
    return scene.all_sprites.get_layer_of_sprite(sprite)


def front_pixel_point(front: AnimatedSprite, behind: AnimatedSprite) -> tuple[int, int]:
    """Return a screen point where both sprites draw an opaque pixel, of different colors.

    Returns:
        The point.

    Raises:
        AssertionError: If there is no such point (the test could not check the order).

    """
    overlap = pygame.Rect(front.rect.clip(behind.rect))
    for y_position in range(overlap.top, overlap.bottom):
        for x_position in range(overlap.left, overlap.right):
            front_pixel = front.image.get_at((x_position - front.rect.x, y_position - front.rect.y))
            behind_pixel = behind.image.get_at((
                x_position - behind.rect.x,
                y_position - behind.rect.y,
            ))
            if front_pixel.a == 255 and behind_pixel.a == 255 and front_pixel != behind_pixel:
                return x_position, y_position
    message = 'the two sprites draw no overlapping opaque pixels of different colors'
    raise AssertionError(message)


@pytest.mark.draws_frames
def test_the_forest_is_centered_at_every_window_size(
    scene_on_each_window_size: mascot_demo.Game,
) -> None:
    """The native forest's center lands on the window's center; no window edge is uncovered."""
    scene = scene_on_each_window_size
    size = (scene.screen_width, scene.screen_height)
    width, height = size
    scale = height // 160
    assert scene.owl_scale == scale

    center_x, center_y = forest.native_to_world(
        native_x=NATIVE_CENTER[0], native_y=NATIVE_CENTER[1], scale=scale, window_size=size
    )
    assert abs(center_x - width / 2) <= 0.5
    assert abs(center_y - height / 2) <= 0.5
    # The backdrop drawn: centered on the window, as large as the window at least
    screen = position_and_render(scene)
    (backdrop,) = pieces_named(scene, 'backdrop')
    assert abs(backdrop.rect.centerx - width / 2) <= 0.5
    assert abs(backdrop.rect.centery - height / 2) <= 0.5
    assert backdrop.rect.contains(screen.get_rect())
    # Its native pixel (0, 0) is where the native forest's top-left maps
    corner_x, corner_y = forest.native_to_world(
        native_x=0, native_y=0, scale=scale, window_size=size
    )
    assert corner_x == center_x - NATIVE_CENTER[0] * scale
    assert corner_y == center_y - NATIVE_CENTER[1] * scale
    # Every pixel on the window's edges is the backdrop's own (mirrored) pixel: drawn alone, the
    # backdrop leaves no edge pixel showing the color behind it or the canvas from before
    backdrop_only_screen = render_the_backdrop_alone(scene, backdrop=backdrop)
    edges = [(x_position, 0) for x_position in range(width)]
    edges += [(x_position, height - 1) for x_position in range(width)]
    edges += [(0, y_position) for y_position in range(height)]
    edges += [(width - 1, y_position) for y_position in range(height)]
    differing = [
        point
        for point in edges
        if backdrop_only_screen.get_at(point)[:3]
        != backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))[:3]
    ]
    assert differing == []


@pytest.mark.draws_frames
def test_the_owl_passes_in_front_of_a_trunk_below_its_foot_and_behind_above(
    scene: mascot_demo.Game,
) -> None:
    """Feet below the near trunk's foot: the owl is drawn over it; above: the trunk over the owl."""
    (trunk,) = pieces_named(scene, 'near_trunk')
    trunk_center_x = trunk.world_x + trunk.rect.width / 2
    offset = DEPTH_TEST_NATIVE_OFFSET * scene.owl_scale
    owl = scene.active_owl

    place_owl_feet(scene, center_x=trunk_center_x, feet_y=trunk.base_world_y + offset)
    assert owl_feet_y(scene) == trunk.base_world_y + offset
    screen = position_and_render(scene)
    assert layer_of(scene, owl) > layer_of(scene, trunk)
    point = front_pixel_point(owl, trunk)
    owl_pixel = owl.image.get_at((point[0] - owl.rect.x, point[1] - owl.rect.y))
    assert screen.get_at(point)[:3] == owl_pixel[:3]

    place_owl_feet(scene, center_x=trunk_center_x, feet_y=trunk.base_world_y - offset)
    assert owl_feet_y(scene) == trunk.base_world_y - offset
    screen = position_and_render(scene)
    assert layer_of(scene, owl) < layer_of(scene, trunk)
    point = front_pixel_point(trunk, owl)
    trunk_pixel = trunk.image.get_at((point[0] - trunk.rect.x, point[1] - trunk.rect.y))
    assert screen.get_at(point)[:3] == trunk_pixel[:3]


def test_the_owl_never_leaves_the_screen_in_the_forest(small_scene: mascot_demo.Game) -> None:
    """At 800x480, walking to each edge: the owl stays on screen, in depth order every frame.

    The invariant checked on every frame: the owl is in front of each middle piece exactly when
    its feet are at or below the piece's base.
    """
    scene = small_scene
    window = pygame.Rect(0, 0, *SMALL_DISPLAY_SIZE)
    middle_pieces = [
        piece for piece in scene.forest_pieces if piece.forest_piece.layer is ForestLayer.MIDDLE
    ]
    assert middle_pieces
    passed_in_front = set()
    passed_behind = set()
    for scancode in (pygame.KSCAN_UP, pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN, pygame.KSCAN_LEFT):
        hold(scancode)
        for _ in range(EDGE_FRAMES):
            frame(scene)
            owl = scene.active_owl
            assert window.contains(owl.rect)
            assert window.contains(scene.name_line.rect)
            feet = owl_feet_y(scene)
            for piece in middle_pieces:
                in_front = layer_of(scene, owl) > layer_of(scene, piece)
                assert in_front == (feet >= piece.base_world_y)
                (passed_in_front if in_front else passed_behind).add(piece.forest_piece.name)
    # The walk went both above and below the near trunk's foot
    assert 'near_trunk' in passed_in_front
    assert 'near_trunk' in passed_behind


@pytest.mark.draws_frames
def test_tab_keeps_the_owl_in_the_forest_and_in_place() -> None:
    """The owl Tab brings stands on the same feet line, on the same layer, among the pieces.

    Tab's release changes nothing.
    """
    width, height = DEMO_DISPLAY_SIZE
    start = GameStart(extra_arguments=('--resolution', f'{width}x{height}'))
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        # The window asked for, checked: the test is about the default window's layout
        assert (scene.screen_width, scene.screen_height) == DEMO_DISPLAY_SIZE
        (trunk,) = pieces_named(scene, 'near_trunk')
        put_owl_feet(
            scene,
            center_x=trunk.world_x + trunk.rect.width / 2,
            feet_y=trunk.base_world_y - DEPTH_TEST_NATIVE_OFFSET * scene.owl_scale,
        )
        game.run_frame_taking(FRAME_SECONDS)
        feet_before = owl_feet_y(scene)
        layer_before = layer_of(scene, scene.active_owl)
        assert layer_before < layer_of(scene, trunk)

        game.key_down(pygame.K_TAB)

        assert scene.active_owl.name == 'Grimwire'
        assert owl_feet_y(scene) == feet_before
        assert layer_of(scene, scene.active_owl) == layer_before
        game.key_up(pygame.K_TAB)
        assert scene.active_owl.name == 'Grimwire'
        game.run_frame_taking(FRAME_SECONDS)
        assert layer_of(scene, scene.active_owl) == layer_before


def test_the_text_is_drawn_over_the_forest(scene: mascot_demo.Game) -> None:
    """The owl's name, the legend and the three labels are on the text layer, above the rest."""
    text_lines = [
        scene.name_line,
        *scene.legend_lines,
        scene.lighting_label,
        scene.light_combine_label,
        scene.firefly_flight_label,
    ]
    others = [sprite for sprite in scene.all_sprites if sprite not in text_lines]

    assert all(layer_of(scene, line) == TEXT_LAYER for line in text_lines)
    assert max(layer_of(scene, sprite) for sprite in others) < TEXT_LAYER


def test_the_layers_run_backdrop_far_floor_then_the_middle(scene: mascot_demo.Game) -> None:
    """Each fixed layer is behind the next, and every middle sprite is in front of all of them."""
    layers = {
        layer: {
            layer_of(scene, piece)
            for piece in scene.forest_pieces
            if piece.forest_piece.layer is layer
        }
        for layer in ForestLayer
    }

    assert max(layers[ForestLayer.BACKDROP]) < min(layers[ForestLayer.FAR])
    assert max(layers[ForestLayer.FAR]) < min(layers[ForestLayer.FLOOR])
    assert max(layers[ForestLayer.FLOOR]) < min(layers[ForestLayer.MIDDLE])
    assert min(layers[ForestLayer.MIDDLE]) >= MIDDLE_FIRST_LAYER
    assert layer_of(scene, scene.active_owl) >= MIDDLE_FIRST_LAYER


@pytest.mark.draws_frames
def test_every_piece_is_a_world_sprite_drawn_at_the_owl_scale(
    small_scene: mascot_demo.Game,
) -> None:
    """Each piece in the layout is in the scene, at the owl's scale, standing on its base."""
    scene = small_scene
    scale = scene.owl_scale
    position_and_render(scene)

    assert len(scene.forest_pieces) == len(FOREST_LAYOUT)
    for placed, piece in zip(FOREST_LAYOUT, scene.forest_pieces, strict=True):
        assert piece.forest_piece.name == placed.piece_name
        assert piece in scene.all_sprites
        assert piece.scale == scale
        base_x, base_y = forest.native_to_world(
            native_x=placed.native_x,
            native_y=placed.native_y,
            scale=scale,
            window_size=SMALL_DISPLAY_SIZE,
        )
        if placed.piece_name != 'backdrop':
            assert piece.rect.midbottom == (round(base_x), round(base_y))
        assert piece.base_world_y == base_y


def test_the_firefly_is_placed_by_its_own_module_not_the_layout(scene: mascot_demo.Game) -> None:
    """The firefly is a described piece, placed by ``mascot_demo.firefly``, not the layout.

    Each stands where its body is, not on a layout base, so ``FOREST_LAYOUT`` leaves it out and
    the scene holds exactly its fireflies.
    """
    assert 'firefly' in {piece.name for piece in FOREST_PIECES}
    assert 'firefly' not in {placed.piece_name for placed in FOREST_LAYOUT}
    fireflies = [
        sprite
        for sprite in scene.all_sprites
        if isinstance(sprite, ForestPieceSprite) and sprite.forest_piece.name == 'firefly'
    ]
    assert {id(sprite) for sprite in fireflies} == {id(sprite) for sprite in scene.fireflies}
    assert len(fireflies) == len(scene.fireflies)


def test_the_middle_pieces_are_inside_the_smallest_window() -> None:
    """Every middle piece's base is in the 800x480 window's view of the forest (3x)."""
    scale = SMALL_DISPLAY_SIZE[1] // 160
    for placed in FOREST_LAYOUT:
        if forest.forest_piece_named(name=placed.piece_name).layer is not ForestLayer.MIDDLE:
            continue
        base_x, base_y = forest.native_to_world(
            native_x=placed.native_x,
            native_y=placed.native_y,
            scale=scale,
            window_size=SMALL_DISPLAY_SIZE,
        )
        assert 0 <= base_x < SMALL_DISPLAY_SIZE[0]
        assert 0 <= base_y <= SMALL_DISPLAY_SIZE[1]


def test_the_backdrop_margins_mirror_its_edges() -> None:
    """Each margin is the backdrop's edge reflected: the first glyph next to the edge repeats it."""
    text = 'header\npixels = """\nabc\ndef\n"""\nfooter'

    grown = forest.mirrored_backdrop_text(text=text, columns=2, rows=1)

    assert grown == 'header\npixels = """\nbaabccb\nbaabccb\neddeffe\neddeffe\n"""\nfooter'
    assert forest.mirrored_backdrop_text(text=text, columns=0, rows=0) == text


def test_margins_wider_than_the_backdrop_keep_mirroring() -> None:
    """A margin larger than the backdrop mirrors again past the reflection, never leaving a gap.

    A 1x window much wider (or taller) than 16:9 can need more than 320 columns (or 180 rows) on
    a side; the mirror repeats, reflecting at each copy's edge, so every margin is filled.
    """
    text = 'header\npixels = """\nabc\ndef\n"""\nfooter'

    wider = forest.mirrored_backdrop_text(text=text, columns=7, rows=0)
    taller = forest.mirrored_backdrop_text(text=text, columns=0, rows=5)

    assert wider == ('header\npixels = """\naabccbaabccbaabcc\nddeffeddeffeddeff\n"""\nfooter')
    # Reflected at each copy's edge: abc def | def abc | abc def | def abc ...
    rows_above = ['abc', 'abc', 'def', 'def', 'abc']
    rows_below = ['def', 'abc', 'abc', 'def', 'def']
    expected_rows = [*rows_above, 'abc', 'def', *rows_below]
    assert taller == '\n'.join(['header', 'pixels = """', *expected_rows, '"""', 'footer'])


def test_a_backdrop_without_a_pixels_block_is_refused() -> None:
    """A sprite file laid out otherwise than the engine writes it names the problem."""
    with pytest.raises(BackdropTextError, match='no pixels block'):
        forest.mirrored_backdrop_text(text='[sprite]\nname = "backdrop"\n', columns=1, rows=1)


def test_an_unknown_piece_name_is_refused() -> None:
    """A layout naming no described piece fails loudly, naming it."""
    with pytest.raises(UnknownForestPieceError, match='mushroom'):
        forest.forest_piece_named(name='mushroom')


@pytest.mark.parametrize(
    ('size', 'margins'),
    [((1920, 1080), (0, 0)), ((1728, 972), (0, 0)), ((800, 480), (0, 0)), ((1366, 768), (11, 6))],
    ids=['1920x1080', '1728x972', '800x480', '1366x768'],
)
def test_the_backdrop_grows_only_where_the_window_shows_past_the_forest(
    size: tuple[int, int], margins: tuple[int, int]
) -> None:
    """1366x768 at 4x shows 341.5x192 native: 11 columns and 6 rows more on each side, at most."""
    assert forest.backdrop_margins(scale=size[1] // 160, window_size=size) == margins
