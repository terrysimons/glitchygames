"""The font flow run as the engine runs it: the font stage, then the steps, on one loader.

``GameEngine._load_stages`` hands the host these two stages; the font tests drive them directly,
with a stand-in screen in place of the display's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from glitchygames.fonts.font_loader import FontScreens, font_stage
from glitchygames.loading.loader import LineScreen, prepare, prepare_async, steps_stage

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from glitchygames.fonts.font_loader import FontStart
    from glitchygames.loading.loader import EventPump, LineLoadStep, LoadOutcome


class FontAndLineScreens(FontScreens, LineScreen, Protocol):
    """A screen drawing both the font flow's frames and a step's line."""


def prepare_fonts(
    *,
    start: FontStart,
    screens: FontAndLineScreens,
    pump_events: EventPump,
    sleep: Callable[[float], None] | None = None,
    steps: Sequence[LineLoadStep] = (),
) -> LoadOutcome:
    """Run the font stage and then the steps, blocking.

    Returns:
        How the pre-game work ended.
    """
    return prepare(
        stages=(
            font_stage(start=start, screens=screens),
            steps_stage(steps=steps, screens=screens),
        ),
        pump_events=pump_events,
        sleep=sleep,
    )


async def prepare_fonts_async(
    *,
    start: FontStart,
    screens: FontAndLineScreens,
    pump_events: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
    steps: Sequence[LineLoadStep] = (),
) -> LoadOutcome:
    """Run the font stage and then the steps, one awaited tick per frame.

    Returns:
        How the pre-game work ended.
    """
    return await prepare_async(
        stages=(
            font_stage(start=start, screens=screens),
            steps_stage(steps=steps, screens=screens),
        ),
        pump_events=pump_events,
        wait_for_tick=wait_for_tick,
    )
