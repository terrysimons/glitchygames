"""The machine's load average, for tools that record how loaded the machine was during a run.

A loaded machine slows every number a measurement takes, so the measuring tools note the load
average beside their results. The one rule here: ``os.getloadavg`` exists only on POSIX systems
(Windows has none), so a tool asks this module, never ``os.getloadavg`` itself, and records
``None`` where the platform has no load average (bugs/2026-12-29-browser-tools-read-the-load-
average-windows-lacks.md). ``tests/test_machine_load.py`` fails any script that calls
``os.getloadavg`` directly.
"""

from __future__ import annotations

import os
import sys

type LoadAverages = tuple[float, float, float]


def load_averages() -> LoadAverages | None:
    """Return the one, five and fifteen minute load averages, or None where the platform has none.

    Returns:
        The three averages, or None on Windows, which has no load average.
    """
    if sys.platform == 'win32':
        return None
    return os.getloadavg()


def one_minute_load() -> float | None:
    """Return the one-minute load average, or None where the platform has none.

    Returns:
        The one-minute average, or None on Windows.
    """
    averages = load_averages()
    return None if averages is None else averages[0]


def format_load(*, load: float | None) -> str:
    """Write a load average for a report line: one decimal, or 'n/a' where there is none.

    Args:
        load: The load average, or None.

    Returns:
        The text.
    """
    return 'n/a' if load is None else f'{load:.1f}'
