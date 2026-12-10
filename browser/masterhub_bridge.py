"""Browser-only bridge: post bitmappy's canvas to a MasterHUB web hub in a sibling iframe.

This runs only in the browser bundle (PyScript/Pyodide), where ``js`` and ``pyodide.ffi`` exist, so
it lives here in the browser layer rather than in the type-checked bitmappy package. It builds a
``postMessage`` poster, wires a ``MasterHubPush`` to the editor scene's canvas, and listens for the
hub's messages: a "ready" announcement to re-post the current sprite when the hub (re)connects,
"knob_delta" turns that nudge the editor's R/G/B color channels (the knobs are the picker), and
"fader" moves that set the color's H/S/V/alpha or the onion-skin translucency (the faders).

It also runs a heartbeat: every few seconds it posts a "ping" and expects the hub to answer (a
"pong", or any message at all, is proof of life). If the hub goes quiet it runs the disconnect path
-- ``MasterHubPush.mark_hub_disconnected``, which forgets what was pushed so the next contact
re-handshakes from scratch -- and shows a "not connected" banner that clears when the hub speaks
again.
"""

from typing import TYPE_CHECKING

import js
from pyodide.ffi import create_proxy

from bitmappy.editor import BitmapEditorScene
from bitmappy.masterhub_push import (
    BITMAPPY_SOURCE,
    COLOR_TYPE,
    FADER_COLORS_TYPE,
    FADER_TYPE,
    FRAME_TYPE,
    KEY_TYPE,
    KNOB_COLORS_TYPE,
    KNOB_DELTA_TYPE,
    RGB,
    MasterHubPush,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pyodide.ffi import JsProxy

HUB_SOURCE = 'masterhub-hub'  # the hub's messages to us
READY_TYPE = 'ready'  # the hub is up and wants the current sprite
PING_TYPE = 'ping'  # bitmappy -> hub heartbeat: are you still there?
HEARTBEAT_INTERVAL_MS = 5000  # ping the hub this often
DISCONNECT_AFTER_MS = 12000  # no word from the hub for this long -> treat it as disconnected
DISCONNECTED_BANNER_ID = 'masterhub-disconnected'
DISCONNECTED_BANNER_STYLE = (
    'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#b00020;'
    'color:#fff;font:600 13px system-ui,sans-serif;text-align:center;padding:4px'
)


def _post(message: JsProxy) -> None:
    """Post a message to the page holding this one (the hub's sibling frame listens there)."""
    js.window.parent.postMessage(message, '*')


def _message(*, message_type: str) -> JsProxy:
    """Start a ``masterhub-bitmappy`` message of a type.

    Returns:
        The JavaScript object, its source and type set.
    """
    message = js.Object.new()
    message.source = BITMAPPY_SOURCE
    message.type = message_type
    return message


def screen_poster(*, message_type: str) -> Callable[[bytes, int, int], None]:
    """Make a poster of one screen: a ``Uint8Array`` of RGBA pixels with its width and height.

    Returns:
        The poster.
    """

    def poster(pixels: bytes, width: int, height: int) -> None:
        array = js.Uint8Array.new(len(pixels))
        array.assign(pixels)
        message = _message(message_type=message_type)
        message.pixels = array
        message.width = width
        message.height = height
        _post(message)

    return poster


def colors_poster(*, message_type: str) -> Callable[[Sequence[RGB]], None]:
    """Make a poster of an LED legend: a list of ``[r, g, b]`` triples.

    Returns:
        The poster.
    """

    def poster(colors: Sequence[RGB]) -> None:
        array = js.Array.new()
        for red, green, blue in colors:
            triple = js.Array.new()
            triple.push(red)
            triple.push(green)
            triple.push(blue)
            array.push(triple)
        message = _message(message_type=message_type)
        message.colors = array
        _post(message)

    return poster


def post_color(red: int, green: int, blue: int, alpha: int) -> None:
    """Post the colorwell's color."""
    message = _message(message_type=COLOR_TYPE)
    message.red = red
    message.green = green
    message.blue = blue
    message.alpha = alpha
    _post(message)


def show_disconnected(*, disconnected: bool) -> None:
    """Show or hide the "not connected" banner (made the first time it is needed)."""
    banner = js.document.getElementById(DISCONNECTED_BANNER_ID)
    if banner is None:
        banner = js.document.createElement('div')
        banner.id = DISCONNECTED_BANNER_ID
        banner.textContent = 'MasterHUB not connected'
        banner.setAttribute('style', DISCONNECTED_BANNER_STYLE)
        js.document.body.appendChild(banner)
    banner.style.display = 'block' if disconnected else 'none'


class HubConnection:
    """The hub's messages and the heartbeat: whether the hub is still there, and what it asks."""

    def __init__(self, *, push: MasterHubPush) -> None:
        """Watch the hub for ``push``, connected until it goes quiet."""
        self.push = push
        self.last_seen: float = js.Date.now()
        self.connected = True

    def on_message(self, event: JsProxy) -> None:
        """Handle one message from the page: only the hub's count."""
        data = event.data
        if not data or data.source != HUB_SOURCE:
            return
        self.last_seen = js.Date.now()  # any word from the hub is proof it is still there
        if not self.connected:
            # The hub is back: the next push re-handshakes (mark_hub_disconnected reset the state).
            self.connected = True
            show_disconnected(disconnected=False)
        if data.type == READY_TYPE:
            self.push.push_now()
        elif data.type == KNOB_DELTA_TYPE:
            # A knob turn from the hub: nudge the color channel that knob drives (the RGB picker).
            self.push.apply_knob_delta(knob=data.knob, delta=data.delta)
        elif data.type == FADER_TYPE:
            # A fader move from the hub: set its target (H/S/V/alpha of the color, or onion skin).
            self.push.apply_fader(fader=data.fader, position=data.position)

    def heartbeat_tick(self) -> None:
        """Ping the hub, and run the disconnect path once it has been quiet too long."""
        _post(_message(message_type=PING_TYPE))
        if self.connected and js.Date.now() - self.last_seen > DISCONNECT_AFTER_MS:
            # The hub stopped answering: run the real disconnect path and say so on screen.
            self.connected = False
            self.push.mark_hub_disconnected()
            show_disconnected(disconnected=True)


def install(scene: object) -> None:
    """Wire the scene's canvas to the sibling MasterHUB hub iframe and attach the push to the scene.

    Posts two ``masterhub-bitmappy`` screen messages (each a ``Uint8Array`` of RGBA pixels plus
    width and height) to ``window.parent`` whenever they change: a ``frame`` (the selected strip's
    playing preview frame, for the dial) and a ``key`` (the idle first frame, for the center key);
    a ``knob_colors`` and a ``fader_colors`` message (each a list of ``[r, g, b]`` triples) carry
    the fixed M003K knob and M005S fader LED legends; and it re-posts all of them when the hub
    announces ``ready`` (so a freshly (re)connected hub shows the sprite and relights the controls).

    Raises:
        TypeError: If ``scene`` is not Bitmappy's editor (the only scene that installs it).
    """
    if not isinstance(scene, BitmapEditorScene):
        message = f'the MasterHUB bridge wires only the Bitmappy editor, not {scene!r}'
        raise TypeError(message)
    push = MasterHubPush(
        scene,
        post_dial=screen_poster(message_type=FRAME_TYPE),
        post_key=screen_poster(message_type=KEY_TYPE),
        post_knob_colors=colors_poster(message_type=KNOB_COLORS_TYPE),
        post_fader_colors=colors_poster(message_type=FADER_COLORS_TYPE),
        post_color=post_color,
    )
    connection = HubConnection(push=push)
    js.window.addEventListener('message', create_proxy(connection.on_message))
    js.window.setInterval(create_proxy(connection.heartbeat_tick), HEARTBEAT_INTERVAL_MS)
    scene.set_masterhub_push(push)
