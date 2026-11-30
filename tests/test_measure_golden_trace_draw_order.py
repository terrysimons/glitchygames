"""scripts/measure_golden_trace_draw_order.py: the golden traces' draw order, measured.

The comparison is checked on fabricated traces, each planting one kind of difference; the
command line runs PaddleSlap's golden trace for real (it is fast) and, with the harness's run
replaced by a baseline with two sprites swapped, sees the difference and exits as diverged.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from scripts import measure_golden_trace_draw_order
from scripts.measure_golden_trace_draw_order import (
    LISTED_FRAMES,
    describe_measurement,
    measure_trace,
    run,
)
from scripts.record_golden_traces import golden_path

from glitchygames.exit_codes import ExitCode
from glitchygames.replay.driver import DrawOrderPair
from glitchygames.tracing import read_trace

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def _sprite(sprite_id: str, *, visible: bool = True) -> dict[str, Any]:
    return {'id': sprite_id, 'rect': [0, 0, 4, 4], 'visible': visible}


def _trace(*frames: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        'frames': [
            {'frame': frame_number, 'scene': 'Game', 'sprites': sprites}
            for frame_number, sprites in enumerate(frames)
        ]
    }


def test_identical_traces_differ_in_nothing():
    """The same trace twice: no frame differs in any way."""
    trace = _trace([_sprite('Ball#0'), _sprite('Ball#1')])
    measurement = measure_trace(baseline=trace, current=trace)
    assert measurement.frames_compared == 1
    assert measurement.draw_order_frames == []
    assert measurement.group_order_frame_count == 0
    assert measurement.visible_set_frame_count == 0


def test_two_visible_sprites_swapped_are_a_draw_order_frame():
    """Swapped visible sprites: one draw-order frame, with the pair both ways round."""
    baseline = _trace([_sprite('Ball#0'), _sprite('Ball#1')], [_sprite('Ball#0')])
    current = _trace([_sprite('Ball#1'), _sprite('Ball#0')], [_sprite('Ball#0')])
    measurement = measure_trace(baseline=baseline, current=current)
    (frame,) = measurement.draw_order_frames
    assert frame.frame == 0
    assert frame.baseline == DrawOrderPair(
        first_id='Ball#0', first_place=0, second_id='Ball#1', second_place=1
    )
    assert frame.current == DrawOrderPair(
        first_id='Ball#1', first_place=0, second_id='Ball#0', second_place=1
    )
    assert measurement.group_order_frame_count == 1


def test_an_invisible_sprite_moved_changes_only_the_group_order():
    """An invisible sprite elsewhere in the group is not a draw-order difference."""
    baseline = _trace([_sprite('Ball#0'), _sprite('Hidden#0', visible=False), _sprite('Ball#1')])
    current = _trace([_sprite('Hidden#0', visible=False), _sprite('Ball#0'), _sprite('Ball#1')])
    measurement = measure_trace(baseline=baseline, current=current)
    assert measurement.draw_order_frames == []
    assert measurement.group_order_frame_count == 1
    assert measurement.visible_set_frame_count == 0


def test_a_sprite_hidden_in_one_run_is_a_visible_set_frame_not_an_order_one():
    """A sprite visible in one run only is counted as a visibility difference."""
    baseline = _trace([_sprite('Ball#0'), _sprite('Ball#1')])
    current = _trace([_sprite('Ball#0', visible=False), _sprite('Ball#1')])
    measurement = measure_trace(baseline=baseline, current=current)
    assert measurement.draw_order_frames == []
    assert measurement.visible_set_frame_count == 1


def test_the_description_lists_at_most_the_first_differing_frames():
    """The summary line counts every frame; at most LISTED_FRAMES are listed."""
    swapped_frame_count = LISTED_FRAMES + 2
    baseline = _trace(*[[_sprite('Ball#0'), _sprite('Ball#1')]] * swapped_frame_count)
    current = _trace(*[[_sprite('Ball#1'), _sprite('Ball#0')]] * swapped_frame_count)
    lines = describe_measurement(
        game_key='example', measurement=measure_trace(baseline=baseline, current=current)
    )
    assert lines[0] == (
        f'example: {swapped_frame_count} frames; draw order differs in {swapped_frame_count}; '
        f'group order (invisible sprites included) in {swapped_frame_count}; visible sprites '
        'differ in 0'
    )
    assert lines[1] == (
        '  frame 0: baseline Ball#0 before Ball#1 (visible places 0, 1), current Ball#1 before '
        'Ball#0 (visible places 0, 1)'
    )
    assert len(lines) == 1 + LISTED_FRAMES


@pytest.mark.draws_frames
def test_paddleslaps_golden_trace_keeps_its_draw_order(capsys):
    """PaddleSlap's real run draws as its baseline did, so the run exits as a success."""
    assert run(arguments=['paddleslap']) == ExitCode.SUCCESS
    assert capsys.readouterr().out.startswith('paddleslap: 900 frames; draw order differs in 0;')


def test_a_run_drawing_two_sprites_the_other_way_round_exits_as_diverged(mocker, capsys):
    """A planted swap in the run is listed and the run exits as diverged."""
    swapped = copy.deepcopy(read_trace(path=golden_path('paddleslap')))
    sprites = swapped['frames'][300]['sprites']
    sprites[0], sprites[1] = sprites[1], sprites[0]
    mocker.patch.object(measure_golden_trace_draw_order, 'record_trace', return_value=swapped)

    assert run(arguments=['paddleslap']) == ExitCode.REPLAY_DIVERGED
    output = capsys.readouterr().out
    assert 'draw order differs in 1;' in output
    assert '  frame 300: baseline ' in output


def test_an_unknown_game_is_an_argument_error():
    """A game without a golden trace is refused as an argument error."""
    with pytest.raises(SystemExit) as exit_info:
        run(arguments=['no_such_game'])
    assert exit_info.value.code == ExitCode.ARGUMENT_PARSER_ERROR
