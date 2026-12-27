"""The browser's MasterHUB bridge (browser/masterhub_bridge.py) on the desktop: banner, heartbeat.

The bridge runs only in Pyodide; these load it on a stand-in page (tests/browser_page_stand_ins.py)
built from the page's contract: ``getElementById`` answers JavaScript's null (Pyodide's ``jsnull``,
not None) for a missing element, intervals run only when the test lets one period pass, and
``Date.now()`` is set by the test. In Chrome, a Bitmappy page with no hub raised
``AttributeError: 'JsNull' object has no attribute 'style'`` from the heartbeat 15 s after the
editor opened, and the heartbeat kept running after the game ended
(bugs/2026-12-13-browser-page-lookup-misses-js-null.md).
"""

from __future__ import annotations

import types
from typing import TYPE_CHECKING

import pytest

from tests.browser_page_stand_ins import StandInElement, StandInPage, load_browser_module

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from bitmappy.editor import BitmapEditorScene


def load_bridge(*, mocker: MockerFixture, page: StandInPage) -> types.ModuleType:
    """Load browser/masterhub_bridge.py on ``page``.

    Returns:
        The module.
    """
    return load_browser_module(mocker=mocker, page=page, module_name='masterhub_bridge')


def banners(*, page: StandInPage, bridge: types.ModuleType) -> list[StandInElement]:
    """Return the page's "not connected" banners.

    Returns:
        Every element in the page with the banner's id.
    """
    return [
        element
        for element in page.document.body.children
        if element.id == bridge.DISCONNECTED_BANNER_ID
    ]


def hub_message(*, bridge: types.ModuleType, message_type: str) -> types.SimpleNamespace:
    """Return a message event from the hub (``event.data`` with the hub's source).

    Returns:
        The event.
    """
    return types.SimpleNamespace(
        data=types.SimpleNamespace(source=bridge.HUB_SOURCE, type=message_type)
    )


def test_the_banner_is_made_when_the_page_has_none_and_then_toggled(mocker: MockerFixture):
    """The first "disconnected" makes one banner and shows it; later calls show and hide it."""
    page = StandInPage()
    bridge = load_bridge(mocker=mocker, page=page)

    bridge.show_disconnected(disconnected=True)
    made = banners(page=page, bridge=bridge)
    bridge.show_disconnected(disconnected=False)
    hidden_display = made[0].style.display
    bridge.show_disconnected(disconnected=True)

    assert len(made) == 1
    assert made[0].textContent == 'MasterHUB not connected'
    assert hidden_display == 'none'
    assert banners(page=page, bridge=bridge) == made  # reused, never a second one
    assert made[0].style.display == 'block'


def pings(*, page: StandInPage, bridge: types.ModuleType) -> list[object]:
    """Return the heartbeat pings posted to the page's parent.

    Returns:
        Each posted message of the ping type.
    """
    return [
        message
        for message in page.window.parent.posted
        if getattr(message, 'type', None) == bridge.PING_TYPE
    ]


def test_a_page_opened_directly_pings_nothing_and_never_shows_the_banner(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """Not framed (window.parent is window): no interval starts, however long the page runs."""
    page = StandInPage(framed=False)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)

    page.date.milliseconds += 100 * bridge.DISCONNECT_AFTER_MS
    page.window.run_interval_callbacks()

    assert page.window.intervals == {}
    assert pings(page=page, bridge=bridge) == []
    assert banners(page=page, bridge=bridge) == []
    assert page.document.lookups == []


def test_a_framed_page_with_no_hub_pings_but_never_shows_the_banner(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """Framed, hub never heard: pings go out, but no disconnect path and no banner."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    mark_disconnected = mocker.spy(bridge.MasterHubPush, 'mark_hub_disconnected')
    bridge.MasterHubBridge().install(bitmap_editor)

    for _period in range(10):
        page.date.milliseconds += bridge.HEARTBEAT_INTERVAL_MS
        page.window.run_interval_callbacks()

    assert len(pings(page=page, bridge=bridge)) == 10
    assert mark_disconnected.call_count == 0
    assert banners(page=page, bridge=bridge) == []


def test_a_hub_that_spoke_and_went_quiet_shows_the_banner_and_its_word_hides_it(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """Ready, then silent past DISCONNECT_AFTER_MS: banner; any word from the hub: hidden."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    mark_disconnected = mocker.spy(bridge.MasterHubPush, 'mark_hub_disconnected')
    bridge.MasterHubBridge().install(bitmap_editor)
    (_type, listener) = page.window.listeners[0]
    listener(hub_message(bridge=bridge, message_type=bridge.READY_TYPE))
    banners_after_ready = banners(page=page, bridge=bridge)

    page.date.milliseconds += bridge.DISCONNECT_AFTER_MS  # not yet past it
    page.window.run_interval_callbacks()
    shown_before = banners(page=page, bridge=bridge)
    page.date.milliseconds += 1
    page.window.run_interval_callbacks()
    shown_after = [banner.style.display for banner in banners(page=page, bridge=bridge)]
    listener(hub_message(bridge=bridge, message_type='pong'))

    assert banners_after_ready == []  # the first word shows nothing and makes no banner
    assert shown_before == []
    assert shown_after == ['block']
    assert mark_disconnected.call_count == 1
    assert [banner.style.display for banner in banners(page=page, bridge=bridge)] == ['none']


def test_the_heartbeat_stops_when_the_game_ends(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """After stop (the game ended): no interval, no listener, proxies released, no tick runs."""
    page = StandInPage()
    bridge = load_bridge(mocker=mocker, page=page)
    bridge_handle = bridge.MasterHubBridge()
    bridge_handle.install(bitmap_editor)
    page.window.run_interval_callbacks()
    pings_while_running = len(pings(page=page, bridge=bridge))

    bridge_handle.stop()
    page.date.milliseconds += 10 * bridge.DISCONNECT_AFTER_MS
    page.window.run_interval_callbacks()

    assert pings_while_running == 1
    assert page.window.intervals == {}
    assert page.window.listeners == []
    assert all(proxy.destroyed for proxy in page.proxies)
    assert len(pings(page=page, bridge=bridge)) == pings_while_running  # no tick after the end
    assert banners(page=page, bridge=bridge) == []


def test_stopping_twice_or_before_any_install_does_nothing_more(mocker: MockerFixture):
    """A game that ends before the editor opened has nothing to stop; a second stop is a no-op."""
    page = StandInPage()
    bridge = load_bridge(mocker=mocker, page=page)
    bridge_handle = bridge.MasterHubBridge()

    bridge_handle.stop()
    bridge_handle.stop()

    assert page.window.cleared_intervals == []


def test_the_bridge_wires_only_the_bitmappy_editor(mocker: MockerFixture):
    """Any other scene is refused before anything is wired to the page."""
    page = StandInPage()
    bridge = load_bridge(mocker=mocker, page=page)

    with pytest.raises(TypeError, match='wires only the Bitmappy editor'):
        bridge.MasterHubBridge().install(object())

    assert page.window.intervals == {}


@pytest.mark.parametrize(('framed', 'expected'), [(False, False), (True, True)])
def test_is_framed_compares_the_windows_as_javascript_does(
    mocker: MockerFixture, *, framed: bool, expected: bool
):
    """``window.parent`` is ``window`` at the top: only ``==``/``!=`` see it (``is`` never does)."""
    page = StandInPage(framed=framed)
    bridge = load_bridge(mocker=mocker, page=page)

    assert page.js.window is not page.js.window  # every read is a new proxy, as in Pyodide
    assert bridge.is_framed() is expected


def test_a_parent_that_cannot_be_read_counts_as_framed(mocker: MockerFixture):
    """A cross-origin parent can refuse the read (a JavaScript error): that means it is framed."""
    page = StandInPage(framed=False)
    page.window.parent_read_error = page.pyodide_ffi.JsException('SecurityError')
    bridge = load_bridge(mocker=mocker, page=page)

    assert bridge.is_framed() is True


@pytest.mark.parametrize('payload', ['a string', types.SimpleNamespace(type='ready')])
def test_a_message_that_is_not_the_hubs_is_ignored(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene, payload: object
):
    """A string, or an object with no ``source``, is not the hub: no error, nothing connects."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)
    push_now = mocker.spy(bridge.MasterHubPush, 'push_now')
    (_type, listener) = page.window.listeners[0]

    listener(types.SimpleNamespace(data=payload))

    assert push_now.call_count == 0
    assert banners(page=page, bridge=bridge) == []


def test_stopping_twice_after_an_install_clears_each_thing_once(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """A second stop finds nothing left: no second clear, no second destroy."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge_handle = bridge.MasterHubBridge()
    bridge_handle.install(bitmap_editor)

    bridge_handle.stop()
    cleared_after_first = list(page.window.cleared_intervals)
    bridge_handle.stop()

    assert len(cleared_after_first) == 1
    assert page.window.cleared_intervals == cleared_after_first
    assert page.window.listeners == []
    assert page.proxies
    assert [proxy.destroy_count for proxy in page.proxies] == [1] * len(page.proxies)


def test_the_hub_can_go_quiet_and_come_back_twice(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """Each quiet spell shows the banner again; it is the one banner, reused."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)
    (_type, listener) = page.window.listeners[0]
    displays: list[list[str]] = []

    listener(hub_message(bridge=bridge, message_type='pong'))
    for _cycle in range(2):
        page.date.milliseconds += bridge.DISCONNECT_AFTER_MS + 1
        page.window.run_interval_callbacks()
        displays.append([banner.style.display for banner in banners(page=page, bridge=bridge)])
        listener(hub_message(bridge=bridge, message_type='pong'))
        displays.append([banner.style.display for banner in banners(page=page, bridge=bridge)])

    assert displays == [['block'], ['none'], ['block'], ['none']]


def hub_event(*, bridge: types.ModuleType, **fields: object) -> types.SimpleNamespace:
    """Return a message event from the hub carrying ``fields`` (type, knob, delta, ...).

    Returns:
        The event.
    """
    return types.SimpleNamespace(data=types.SimpleNamespace(source=bridge.HUB_SOURCE, **fields))


def test_a_hub_knob_turn_nudges_the_color_channel_it_drives(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """A knob_delta from the hub changes the editor's color: knob 2 is red, clamped to 0-255."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)
    (_type, listener) = page.window.listeners[0]
    red, green, blue, alpha = bitmap_editor.get_current_color()
    start = (max(red, 20), green, blue, alpha)
    bitmap_editor.apply_color(red=start[0], green=green, blue=blue, alpha=alpha)

    listener(hub_event(bridge=bridge, type=bridge.KNOB_DELTA_TYPE, knob=2, delta=-10))
    after_turn = bitmap_editor.get_current_color()
    listener(hub_event(bridge=bridge, type=bridge.KNOB_DELTA_TYPE, knob=2, delta=-1000))

    assert after_turn == (start[0] - 10, green, blue, alpha)
    assert bitmap_editor.get_current_color() == (0, green, blue, alpha)


def test_a_hub_fader_move_sets_the_color_it_drives(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """A fader message from the hub sets the color's alpha (fader 3), absolute 0-100."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)
    (_type, listener) = page.window.listeners[0]
    red, green, blue, _alpha = bitmap_editor.get_current_color()

    listener(hub_event(bridge=bridge, type=bridge.FADER_TYPE, fader=3, position=0))

    assert bitmap_editor.get_current_color() == (red, green, blue, 0)


def test_a_second_word_from_a_connected_hub_keeps_it_connected_and_shows_no_banner(
    mocker: MockerFixture, bitmap_editor: BitmapEditorScene
):
    """Once connected, further hub messages change nothing on the page (no banner is made)."""
    page = StandInPage(framed=True)
    bridge = load_bridge(mocker=mocker, page=page)
    bridge.MasterHubBridge().install(bitmap_editor)
    (_type, listener) = page.window.listeners[0]

    listener(hub_message(bridge=bridge, message_type='pong'))
    page.date.milliseconds += bridge.HEARTBEAT_INTERVAL_MS
    listener(hub_message(bridge=bridge, message_type='pong'))
    page.date.milliseconds += bridge.DISCONNECT_AFTER_MS - 1
    page.window.run_interval_callbacks()

    assert banners(page=page, bridge=bridge) == []
