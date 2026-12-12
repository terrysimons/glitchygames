"""Test that a replay of the Mascot demo compares its depth order (the forest's middle layer).

The forest draws the owl in front of a trunk when its feet are below the trunk's foot and
behind it when above (``mascot_demo.forest.depth_sort``), so the draw order is part of what the
demo shows. A replay compares each frame's visible sprites' draw order with the recording's
(rule 8 of glitchygames/replay/driver.py; the owner, 2026-11-24): a recorded walk past the near
trunk replays with no divergence, and a replay whose depth sort is changed (the owl always in
front) diverges on the draw order, though no sprite moves or hides.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import pygame
import pytest

import mascot_demo
from glitchygames.replay.driver import DRAW_ORDER_FIELD, SPRITE_DIVERGENCE, DrawOrderPair
from glitchygames.replay.tools.golden_traces import SCREEN_RESOLUTION, InputScript
from glitchygames.replay.tools.scripted_sessions import record_scripted_session
from glitchygames.tracing import read_trace_result
from mascot_demo import forest
from mascot_demo.forest import FOREST_LAYOUT, native_to_world
from mascot_demo.game import WINDOW_HEIGHT_PER_SCALE_STEP
from tests.demo_runs import serve_fixed_frame_time
from tests.replay.replay_helpers import replay_through_engine

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.sprites import AnimatedSprite

# The walk: Down held from frame 1 for this many frames carries the owl's feet from above the
# near trunk's foot (behind it) to below it (in front) at the session's 800x480
WALK_FRAMES = 150
SESSION_FRAMES = WALK_FRAMES + 10
SESSION_SEED = 20261124


def session_window_size() -> tuple[int, int]:
    """Return the scripted session's window size (its ``--resolution``).

    Returns:
        (width, height).

    """
    width, height = SCREEN_RESOLUTION.split('x')
    return int(width), int(height)


def near_trunk_id(*, frame: dict[str, Any]) -> str:
    """Return the recorded id of the near trunk: the sprite whose base is the layout's.

    Returns:
        The id.

    """
    (placed,) = [piece for piece in FOREST_LAYOUT if piece.piece_name == 'near_trunk']
    window_size = session_window_size()
    base_x, base_y = native_to_world(
        native_x=placed.native_x,
        native_y=placed.native_y,
        scale=max(1, window_size[1] // WINDOW_HEIGHT_PER_SCALE_STEP),
        window_size=window_size,
    )
    (trunk_id,) = [
        sprite['id']
        for sprite in frame['sprites']
        if (sprite['rect'][0] + sprite['rect'][2] / 2, sprite['rect'][1] + sprite['rect'][3])
        == (base_x, base_y)
    ]
    return trunk_id


def drawn_before(*, frame: dict[str, Any], sprite_id: str) -> list[str]:
    """Return the ids of the sprites a frame draws before (behind) one sprite.

    Returns:
        The ids, in draw order.

    """
    ids = [sprite['id'] for sprite in frame['sprites']]
    return ids[: ids.index(sprite_id)]


def record_walk_past_the_near_trunk(*, mocker: MockerFixture, path: Path) -> list[dict[str, Any]]:
    """Record the owl walking down past the near trunk's foot through the real engine.

    ``GameEngine._shutdown`` quits pygame, which would leave the demo's cached fonts unusable
    for the replay that follows (and later tests on the worker), so the quit is patched, as
    tests/replay/tools/test_scripted_sessions.py does.

    Returns:
        The recorded frames.

    """
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    # The throb follows the frame clock: a fixed frame time, so every driver draws the same
    serve_fixed_frame_time(mocker=mocker)
    script = InputScript()
    script.tap(1, pygame.K_DOWN, held_frames=WALK_FRAMES)
    record_scripted_session(
        scene_class=mascot_demo.Game,
        script=script,
        frame_count=SESSION_FRAMES,
        path=path,
        polled_input=True,
        stand_in_devices=(),
        random_seed=SESSION_SEED,
    )
    return read_trace_result(path=path).trace['frames']


def walking_owl_id(*, frames: list[dict[str, Any]]) -> str:
    """Return the owl's id: the one sprite behind the near trunk first and in front of it last.

    The walk crosses the trunk's foot line, so the recording holds both depth orders.

    Returns:
        The id.

    """
    first_frame, last_frame = frames[0], frames[-1]
    trunk_id = near_trunk_id(frame=first_frame)
    behind_first = set(drawn_before(frame=first_frame, sprite_id=trunk_id))
    behind_last = set(drawn_before(frame=last_frame, sprite_id=trunk_id))
    (owl_id,) = behind_first - behind_last
    return owl_id


@pytest.mark.draws_frames
def test_a_recorded_walk_past_the_near_trunk_replays_with_no_divergence(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The live demo, replayed, sorts its middle layer as recorded on every frame."""
    path = tmp_path / 'walk.jsonl.gz'
    frames = record_walk_past_the_near_trunk(mocker=mocker, path=path)
    # The owl crosses from behind the trunk to in front of it: the order is really compared
    walking_owl_id(frames=frames)

    replay = replay_through_engine(mocker=mocker, scene_class=mascot_demo.Game, path=path)

    assert replay.result.divergence is None
    assert replay.result.end_reason == 'end_of_recording'
    assert replay.result.frames_replayed == len(frames)


@pytest.mark.draws_frames
def test_a_replay_whose_depth_sort_always_puts_the_owl_in_front_diverges_on_the_draw_order(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A depth order that moves no sprite still diverges, naming the owl and a piece."""
    path = tmp_path / 'walk.jsonl.gz'
    frames = record_walk_past_the_near_trunk(mocker=mocker, path=path)
    owl_id = walking_owl_id(frames=frames)
    recorded_depth_sort = forest.depth_sort

    def owl_always_in_front(
        *,
        group: pygame.sprite.LayeredDirty[Any],
        sprites_and_base_y: Iterable[tuple[AnimatedSprite, float]],
    ) -> None:
        # The demo gives the owl last (Game.sort_middle_layer); it sorts below every base
        *pieces, (owl, _) = list(sprites_and_base_y)
        recorded_depth_sort(group=group, sprites_and_base_y=[*pieces, (owl, math.inf)])

    mocker.patch.object(mascot_demo.game, 'depth_sort', owl_always_in_front)

    replay = replay_through_engine(mocker=mocker, scene_class=mascot_demo.Game, path=path)

    divergence = replay.result.divergence
    assert divergence is not None
    # Frame 0: the owl starts above the near trunk's foot, so it was recorded behind the trunk
    assert (divergence.frame_number, divergence.kind, divergence.field) == (
        0,
        SPRITE_DIVERGENCE,
        DRAW_ORDER_FIELD,
    )
    assert isinstance(divergence.expected, DrawOrderPair)
    assert isinstance(divergence.actual, DrawOrderPair)
    # Recorded, the owl was drawn behind a piece; replayed, that piece is behind the owl
    piece_id = divergence.expected.second_id
    assert divergence.expected.first_id == owl_id
    assert (divergence.actual.first_id, divergence.actual.second_id) == (piece_id, owl_id)
    assert owl_id in drawn_before(frame=frames[0], sprite_id=piece_id)
    assert replay.result.affected_sprite_ids == [owl_id, piece_id]
    assert replay.result.end_reason == 'diverged'
