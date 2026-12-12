"""The Mascot demo's console script and ``python -m mascot_demo`` both run its main."""

from __future__ import annotations

import importlib.metadata
from typing import TYPE_CHECKING

import mascot_demo
from glitchygames.testing.entry_points import run_package_as_main

if TYPE_CHECKING:
    from pytest_mock import MockerFixture


def test_the_mascot_demo_console_script_runs_the_demos_main():
    """The ``mascot-demo`` console script's entry point is the package's ``main``."""
    (entry_point,) = importlib.metadata.entry_points(group='console_scripts', name='mascot-demo')

    assert entry_point.value == 'mascot_demo:main'
    assert entry_point.load() is mascot_demo.main


def test_python_dash_m_mascot_demo_runs_the_demos_main(mocker: MockerFixture):
    """``python -m mascot_demo`` runs the package's ``__main__`` with ``main`` replaced."""
    main = mocker.patch.object(mascot_demo, 'main')

    run_package_as_main(package='mascot_demo')

    main.assert_called_once_with()
