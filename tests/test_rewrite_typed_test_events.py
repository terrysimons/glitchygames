"""Tests for scripts/rewrite_typed_test_events.py: tests build typed events, not HashableEvent.

plans/2026-11-26-ty-checks-the-tests.md, step 1: a test that builds a key event as
``HashableEvent(pygame.KEYDOWN, ...)`` gets a ``KeyEvent`` at run time, but a type checker sees a
``HashableEvent`` and refuses it where a handler declares ``KeyEvent``. The tool rewrites each such
construction to the class the engine gives its event type (``EVENT_CLASSES``).
"""

from __future__ import annotations

import textwrap

import pytest
from scripts.rewrite_typed_test_events import rewritten_source, untyped_constructions

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def _source(text: str) -> str:
    return textwrap.dedent(text).lstrip()


def test_a_bare_construction_becomes_its_typed_class_and_is_imported():
    """``HashableEvent(pygame.KEYDOWN, ...)`` becomes ``KeyEvent(...)``, imported at top level."""
    text = _source(
        """
        import pygame

        from glitchygames.events import HashableEvent


        def test_key():
            event = HashableEvent(pygame.KEYDOWN, key=pygame.K_a)
            other = HashableEvent(
                pygame.MOUSEBUTTONDOWN, pos=(1, 2), button=1
            )
        """
    )

    rewritten = rewritten_source(text=text)

    assert 'event = KeyEvent(pygame.KEYDOWN, key=pygame.K_a)' in rewritten
    assert 'other = MouseButtonEvent(\n        pygame.MOUSEBUTTONDOWN' in rewritten
    assert 'from glitchygames.events import KeyEvent, MouseButtonEvent\n' in rewritten
    compile(rewritten, '<rewritten>', 'exec')


def test_a_module_qualified_construction_keeps_its_module():
    """``events.HashableEvent(pygame.KEYUP, ...)`` becomes ``events.KeyEvent(...)``, no import."""
    text = _source(
        """
        import pygame

        from glitchygames import events

        EVENT = events.HashableEvent(pygame.KEYUP, key=1)
        """
    )

    rewritten = rewritten_source(text=text)

    assert 'EVENT = events.KeyEvent(pygame.KEYUP, key=1)' in rewritten
    assert 'from glitchygames.events import' not in rewritten


def test_an_event_type_without_a_typed_class_is_left_alone():
    """A type the engine has no class for (a user event) stays a HashableEvent."""
    text = _source(
        """
        import pygame

        from glitchygames.events import HashableEvent

        EVENT = HashableEvent(pygame.USEREVENT, code=3)
        """
    )

    assert rewritten_source(text=text) == text
    assert untyped_constructions(text=text) == []


def test_a_class_already_imported_is_not_imported_twice():
    """A file that already imports ``KeyEvent`` gets no second import of it."""
    text = _source(
        """
        import pygame

        from glitchygames.events import HashableEvent, KeyEvent

        EVENT = HashableEvent(pygame.KEYDOWN, key=1)
        """
    )

    rewritten = rewritten_source(text=text)

    assert rewritten.count('KeyEvent') == 2
    assert 'EVENT = KeyEvent(pygame.KEYDOWN, key=1)' in rewritten


def test_the_check_names_every_construction_left_untyped():
    """``untyped_constructions`` lists each one with its line; a rewritten source has none."""
    text = _source(
        """
        import pygame

        from glitchygames.events import HashableEvent

        FIRST = HashableEvent(pygame.KEYDOWN, key=1)
        SECOND = HashableEvent(pygame.MOUSEMOTION, pos=(0, 0))
        """
    )

    assert untyped_constructions(text=text) == [
        '5: HashableEvent(pygame.KEYDOWN -> KeyEvent',
        '6: HashableEvent(pygame.MOUSEMOTION -> MouseMotionEvent',
    ]
    assert untyped_constructions(text=rewritten_source(text=text)) == []


def test_a_type_given_by_keyword_is_rewritten_too():
    """``HashableEvent(type=pygame.KEYUP, ...)`` becomes ``KeyEvent(type=pygame.KEYUP, ...)``."""
    text = _source(
        """
        import pygame

        from glitchygames.events import HashableEvent

        EVENT = HashableEvent(type=pygame.KEYUP, key=1)
        """
    )

    rewritten = rewritten_source(text=text)

    assert 'EVENT = KeyEvent(type=pygame.KEYUP, key=1)' in rewritten
    assert untyped_constructions(text=text) == ['5: HashableEvent(type=pygame.KEYUP -> KeyEvent']
