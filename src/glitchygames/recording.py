"""Gameplay recording: ``--record-trace PATH`` writes a live session as a sprite trace.

A recording is a trace in the format of ``glitchygames/tracing.py`` (gzip JSON Lines, a
header line, then one keyframe or delta line per frame), so the tools that read golden
traces read recordings too. On top of the sprite fields it records what an exact replay
(``--replay-trace``, glitchygames/replay/driver.py) needs. ``GameEngine`` installs
``RecordingSources`` around the run's doors (glitchygames/sources.py), so everything the run
takes in is recorded where it passes through them. The instant-replay journal
(glitchygames/instant_replay.py) records a scene's frames in memory in this same format,
built by the same functions (``event_batch_records``, ``recorded_frame``).

- Header: ``source: "recording"``, ``frame_seconds: null`` (frame times vary; each frame
  carries its own), plus what ``GameEngine`` adds: game and scene class names (and
  ``game_module``, the game class's module, optional: older recordings lack it; and ``game``,
  the game class's logical name, glitchygames/logical_names.py, which replays compare,
  optional: recordings made before logical names lack it), engine,
  pygame and Python versions, every command-line option, the screen size, the start time
  (``recorded_at``, ISO 8601; the recorded run's wall clock, and its replay's, is this stamp
  plus the frame clock: ``RecordingSources.wall_clock_time``) and
  ``random_seed`` (see ``glitchygames/randomness.py``). And what the run took in before
  recording started (format version 3): ``saves``, a snapshot of every save store opened
  so far (see Saves below; in a run started with ``--record-trace``, each store as it was
  first opened, before the first scene's ``setup()`` could write to it:
  ``LiveSources.first_open_save_snapshots``); ``devices``, the descriptors of devices opened
  so far (``kind``,
  ``device_index``, ``instance_id``, ``name``, ``guid`` and the axis, button, hat and ball
  counts; glitchygames/input/devices.py); ``midi_ports`` (only when a MIDI port was opened),
  the MIDI ports opened so far (``kind``, ``port_id``, ``name``, ``interface``); and
  ``device_enumeration``, the enumeration and
  open answers given so far (``call``, ``device_index``, ``value``, ``error``), in order.
  And ``measurement_runs``: each run's provenance, newest first (``MeasurementRun``: machine,
  whether it paced its frames, versions, ``measured_at``, ``rebaselined_from``, the hash
  scheme); one entry for a fresh recording, and a rebaseline puts its own in front
  (glitchygames/recording_history.py).
  And ``fonts`` (``FONTS_HEADER_FIELD``, ``fonts_header``): every font the game declares
  (``resolver.declared_font_ids``) as it resolved at the game's start, one ``FontRecord`` each
  (``font_id``, and either ``sha256``, the catalog SHA-256 of the file its own face was drawn
  from, or ``fallback_id``, the face the fallback chain drew it with; glitchygames/fonts/
  fallback.py). A replay pins them or refuses (glitchygames/replay/driver.py, rule 1). It needed
  no format version: a header field is never compared, and a recording without it (every one
  made before it) pins nothing.
- Exactly one frame line per main-loop frame, numbered 0, 1, 2, ... in order: transition
  frames, paused frames, frames where nothing changed, and a final frame whose active scene
  is None (``scene: null``, no sprites) included.
- Each frame: ``dt``, the frame's raw delta time (``SceneManager.dt``). A transition's
  ``update`` receives it as is; scene logic (``Scene.dt_tick``) and the camera aim receive
  ``min(dt, MAX_FRAME_SECONDS)`` when the scene sets that cap, which a replay re-derives from
  the scene class's attribute. And ``event_batches``: one batch per time the engine read
  SDL's queue that frame (``GameEngine._pump_events``, the only place it does), in order, each
  holding the raw events exactly as pygame returned them, before any dispatch, discarding
  (transitions) or unhandled-event reporting. Every pump's batch is kept, including empty
  ones, so a replay can hand batch N to pump call N without guessing. What was delivered,
  discarded or unhandled is a deterministic function of the batch and the game state, which
  replay re-derives. Pumps after the final recorded frame (while the engine terminates and
  shuts down) belong to no frame and are not recorded.
- Format version 3 adds five frame fields, and later recordings two more that needed no
  format version (``scene_start`` and ``redelivered_events``, below), each written only on
  frames where it is not empty: ``input_changes``, the frame's polled input (see Polled input
  below) as the fields that changed since the previous frame's snapshot
  (``glitchygames.input.state.snapshot_changes``; the first frame's against ``IDLE_INPUT``;
  a change of the held keys holds ``held_key_codes`` too, the key codes they were held as,
  absent in recordings made before, which then read keys through the replaying machine's
  keymap); ``control_events``, the
  supervisor actions recorded in the frame, in order (``ControlEvent.to_json``:
  ``{"kind": ..., **data}``; glitchygames/supervision.py); ``devices_opened``, descriptors of
  devices opened in the frame; ``midi_ports_opened``, descriptors of MIDI ports opened in the
  frame; ``saves_opened``, a snapshot of each save namespace first
  opened in the frame, taken before the game could write to it;
  ``device_enumeration``, the enumeration and open answers given in the frame (failures
  included, with their ``error``); and ``scene_start``, the start of the scene that began in
  the frame (``SceneStart.to_json``: ``scene_class`` (qualified name), ``scene_module``
  (optional: older recordings lack it), ``scene`` (the scene class's logical name, which a
  playback's lookup compares; optional: recordings made before logical names lack it),
  ``arguments``,
  ``construction_random_states``, ``construction_frame_clock_seconds``,
  ``setup_random_states``, ``setup_frame_clock_seconds``, ``saves`` and
  ``first_logic_frame``, whose ``presses_dropped_before`` is written only when not empty: an
  engine from before it starts no in-game playback at a scene start that has it;
  glitchygames/scene_start.py), written on the scene's first logic frame
  (the first frame whose ``dt_tick`` runs on it: frame 0 for the scene set up before the first
  frame, the frame after a ``next_scene`` switch, the first frame after a transition's ride;
  scene_start.py rule 7), once per scene: resuming it from the pause screen does not write it
  again, and a scene that never runs a logic frame (set up and switched away from within one
  frame, or still arriving when the recording stops) has no ``scene_start`` at all. Frame 0
  holds the first scene's start only when the run was started with ``--record-trace`` (or
  ``--rebaseline``): those runs capture scene starts from their start, while a recording
  started later in the run (``GameEngine.start_trace_recording``) holds the starts of scenes
  built after it began.
  ``scene_start`` needed no format version: readers pass frame fields they do not use through
  unchanged (glitchygames/tracing.py), and a replay never compares it (the replayed code
  captures its own); a recording without it replays as before and cannot be played in-game.
  And ``redelivered_events``: the events a playback scope held for the live game, delivered
  before the frame's first pump (see Playback scopes below), likewise version-free; a replay
  never serves it (it redelivers them itself), a playback starting on the frame does.
- Every frame a recorder writes holds two histories, newest first, index ``i`` being
  ``measurement_runs[i]`` (glitchygames/recording_history.py, the contract):
  ``content_hash``, the frame's content hash (64 bits of SHA-256 of its content fields as
  JSON decodes them, re-encoded compact and sorted; every frame field is content or a
  measurement, and the hash refuses any other), and ``processing_seconds``, its processing
  time (glitchygames/replay/
  processing.py; None when not measured). Diagnostics: a replay never compares them or serves
  them to the game. A rebaseline stacks its own in front of the replayed frame's; each list
  keeps ``CONTENT_HASH_HISTORY_DEPTH`` / ``PROCESSING_SECONDS_HISTORY_DEPTH`` entries (10).
  A recording's own hash for any run is derived from them (``recording_content_hash``).
- A frame in which the audio engine did work (compiles, decodes, cache reads, live chunks;
  glitchygames/audio/accounting.py) also holds ``audio_seconds`` (its total, to the
  microsecond) and ``audio_work`` (``[kind, name, microseconds]`` per piece, at most 32), this
  run's alone: measurements no hash covers, never compared or served (sound engine impl spec
  11.0). Only the recording doors write them (``end_frame(audio_frame=...)``).
- A frame whose active scene is a different scene object from the previous frame's is a
  keyframe, even when both scenes have the same class (two floors of one game).

Event records
-------------

``{"type": <number>, "name": <pygame's event name>, "origin": "external" | "internal",
"attributes": {...}}``, with every attribute of the event.

Origin: ``internal`` means engine or game code posted the event; ``external`` means it came
from SDL (keyboard, mouse, controller, joystick, touch, window, device, drop, the OS asking
to quit). Replay re-injects only external events and takes internal ones from the live queue,
where the code that posted them posts them again. The rule:

- An event posted through ``post_input_event()`` is external, whatever its type: it is input
  to the game from outside its logic (a supervisor driving it, a test harness, a tool), which
  a replay serves from the recording. When the replayed code posts it again (a supervisor the
  game's own setup() added), that copy is dropped, so it arrives once either way.
- A type at or above ``pygame.USEREVENT`` (FPSEVENT, GAMEEVENT, MENUEVENT, any
  ``pygame.event.custom_type()``) is internal: SDL never generates those. So a run's start
  drops the ones still queued from an earlier run in the process
  (``discard_custom_events_queued_before_the_run``, BUGS.md #276): they would be taken for
  the run's own.
- An SDL-type event posted through ``post_event()`` (every post in the engine goes through
  it, such as the QUIT that ``quit_game()`` posts) is internal: while recording,
  ``post_event`` remembers each event it posted, and the next pump matches it (same type and
  attributes) to the batch.
- Anything else is external.

A recording made over a replay (``--rebaseline``, glitchygames/replay/rebaseline.py) takes each
event's origin from the replay's merge instead (``ReplayedRecording.last_batch_origins``): served
recorded events are external, the replayed code's posts internal, so nothing is classified again.

Limits: an SDL-type event a game posts with ``pygame.event.post`` directly (not
``post_event``) is recorded as external, so replay would deliver it twice; games should post
through ``post_event``. A posted event identical to an SDL event in the same batch is told
apart only by count (the first match is the internal one; the two are indistinguishable).
Posts the next pump does not return (the queue was cleared, or the type is blocked) are
forgotten at that pump. ``GameEngine`` owns the tracker for the whole run (and forgets the
posts after every pump), so posts made before recording started are known too; outside an
engine run, they are classified by type alone.

The instant-replay journal writes two more frame fields no recorder writes (version-free, never
compared): ``resume_bridge``, what its scene resumed with after a playback scope, and
``playback_answers``, what its playback requests got (glitchygames/instant_replay.py).

Playback scopes
---------------

A recording wraps the run's installed doors, never a playback scope's (glitchygames/replay/
playback.py pushes ``PlaybackSources`` on top of them; glitchygames/sources.py). While a scope
plays a recording to a rebuilt scene, each recorded frame holds what the live session did:

- ``event_batches``: the batches the installed doors' pump returned, which the scope pumps once
  per pump of the frame: the player's real input (only the scope's exit check sees it), the
  window's QUIT, and the playback scene's own posts (internal). Replaying the session therefore
  replays the exit press and the scene's posts as they happened. The live game's input posts
  (``post_input_event``) of SDL types are recorded external and are the player's input in the
  scope too (glitchygames/replay/playback.py, rule 5), so a replay of the session, run without
  the supervisor that posted them, serves them to the same exit check (BUGS.md #196). Their
  input posts of any other type (a game event) are recorded external too: the scope holds
  them and they reach the live game after it, and a replay of the session, which serves them
  from the recording, holds them by that recorded origin and delivers them after the scope
  the same way.
- ``input_changes``: the player's polled input (the scope reads the installed doors' snapshot
  every frame, then serves the recording's to the scene).
- ``dt``: the installed doors' frame times (the live measurements), not the played
  recording's that the frames ran with (the scope serves those, and serves them again when the
  session is replayed). The scope's first frame's time was read as the live frame before it
  ended and advanced the live frame clock and FPS event timer, so a replay of the session must
  be served it there (BUGS.md #196).
- The sprites: the active scene's, which is the playback scene.
- ``control_events``: a ``playback`` marker (``{"kind": "playback", "source": <"demo" or
  "instant">, "frames": <frames to play>}``; glitchygames/supervision.py) on the frame the
  scope began. It is not applied again: replaying the session starts the scope again from the
  recorded input, and the marker is compared.
- No ``saves_opened``, ``devices_opened`` or ``device_enumeration`` from the playback scene:
  its saves are a sandbox and its devices the played recording's stand-ins, so nothing passes
  through the installed doors.
- No ``scene_start``: a scene that ends a frame while scoped doors are active (the playback
  scene, or a scene it switched to) is not one the live session began, so its start is never
  written (``RecordingSources._unrecorded_scene_start``).
- After the scope: the events it held for the live game (the live game's own posts and the
  player's releases, device events and window, app, clipboard, locale and keyboard layout
  changes, in the order they were pumped) are delivered
  before the next pump (``sources.redeliver_events``). That frame records them in its
  ``redelivered_events`` field (event records with their origins); its ``event_batches`` do
  not hold them. A replay of the session does not serve the field: it holds and redelivers
  the events the same way from the scope frames' batches. A playback starting on that frame
  (a scene whose first logic frame follows the scope) serves them before its first pump
  (glitchygames/replay/driver.py, rule 18). The playback scene's own posts still queued as the
  scope ended are not in any batch: the live doors drop them as they read the queue
  (``sources.discard_scope_posts``), so the recording never holds them, and a replay of the
  session drops them the same way. The posts the live game's own supervisors and handlers made
  during the scope (``live_game_posts``) are posted again as it ends, so the next frame's
  ``event_batches`` hold them, once each; a replay of the session posts them again the same
  way. Their input posts of SDL types are not among them: those were the player's input
  (above), held, if at all, with the player's events.

Polled input
------------

Input read by polling, outside the event queue (held keys, modifiers, the mouse, device axes,
buttons and hats on the joystick layer, and controller axes and buttons), is not in any batch.
Code reads it from the frame's ``InputSnapshot`` (``glitchygames.input.state.current_input()``),
never from pygame; the snapshot is taken once per frame through the doors, right after the
frame's pump, and recorded as the frame's ``input_changes``, so polled input replays exactly.

Saves
-----

The header's ``saves`` and a frame's ``saves_opened`` map each save namespace (a game's app
name) to ``glitchygames.state.sandbox.save_namespace_snapshot`` of its store: slot name -> the
envelope ``load_raw`` returned, or ``{"__unreadable__": {"kind": "corrupt" | "os_error",
"message": ...}}`` for a slot that could not be read, each with its ``"__file_extension__"``
and an optional ``"__listing__"`` (what ``list_slots`` reported). The format is described in
glitchygames/state/sandbox.py.

Attribute values
----------------

Stored JSON-safe by ``json_safe_value`` and read back by ``value_from_json``:

- ``None``, ``bool``, ``str`` (any Unicode, written as is), ``int`` (int subclasses such as
  enums are stored as their int value) and finite ``float`` values are stored as themselves.
  Other numbers (``numbers.Integral`` and ``numbers.Real``, such as numpy's ``int64`` and
  ``float32``) and numpy scalars whose ``item()`` is a bool, int or float (``numpy.bool_``)
  are stored as the plain JSON number or bool.
- A ``tuple`` (and a pygame ``Vector2``/``Vector3``) is a JSON array, and every JSON array
  reads back as a tuple: pygame puts tuples on events (``pos``, ``rel``, ``buttons``, a hat's
  ``value``) and games compare them with tuples, so replay must restore the type.
- Every other value is a JSON object with one ``__tag__`` key:
  ``{"__list__": [...]}``, ``{"__mapping__": {...}}`` (a dict with string keys),
  ``{"__pairs__": [[key, value], ...]}`` (a dict with other keys),
  ``{"__float__": "nan" | "inf" | "-inf"}``, ``{"__bytes__": "<hex>"}``.
- pygame objects are references: a ``pygame.Window`` is ``{"__ref__": "window", "id": n}``
  (``Window.id``) and a joystick is ``{"__ref__": "joystick", "instance_id": n}``; they read
  back as ``RecordedReference``. (Controller events carry ``instance_id`` integers, not
  objects.)
- A value nothing above covers (a sprite in a MENUEVENT payload, any other Python object)
  is ``{"__unrepresentable__": "<module.Class>"}`` and reads back as
  ``UnrepresentableValue``. The event is never dropped and recording never fails on a value.

The trace encoding reserves the frame fields ``kind``, ``changed``, ``added``, ``removed`` and
``order``; the recorder's own fields (``dt``, ``event_batches`` and the format-3 fields) avoid
them.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import numbers
import weakref
import zlib
from collections.abc import Mapping, Sized
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, Self, TypedDict, Unpack, cast

import numpy as np
import pygame

from glitchygames.engine_context import (
    ContextSlot,
    SlotRestore,
    capture_list_items,
    current_context,
)
from glitchygames.events.base import (
    LEGACY_CUSTOM_EVENT_TYPES,
    NAMED_CUSTOM_EVENT_TYPES,
    event_type_name,
)
from glitchygames.fonts.fallback import recorded_font
from glitchygames.input.state import IDLE_INPUT, snapshot_changes
from glitchygames.output_files import already_exists_message
from glitchygames.recording_history import (
    AUDIO_SECONDS_FIELD,
    AUDIO_WORK_FIELD,
    CONTENT_HASH_FIELD,
    PROCESSING_SECONDS_DIGITS,
    PROCESSING_SECONDS_FIELD,
    add_frame_histories,
)
from glitchygames.sources import (
    frame_clock_seconds,
    has_scoped_sources,
    pending_redelivered_events,
)
from glitchygames.state.sandbox import save_namespace_snapshot
from glitchygames.tracing import StableSpriteIds, TraceFormatError, TraceWriter, sample_scene_frame

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path
    from types import TracebackType

    from glitchygames.audio.accounting import AudioFrameAccount
    from glitchygames.input.devices import DeviceRegistry
    from glitchygames.input.state import InputSnapshot
    from glitchygames.scene_start import SceneStart
    from glitchygames.scenes import Scene
    from glitchygames.sources import EngineSources, SourcesLifecycle
    from glitchygames.state.manager import SaveManager
    from glitchygames.supervision import ControlEvent
    from glitchygames.tracing import JsonValue

LOG = logging.getLogger('game.recording')
LOG.addHandler(logging.NullHandler())

# The header's ``source`` field for traces recorded from play
RECORDING_SOURCE = 'recording'

# Frame fields a recording adds to each sprite frame
DT_FIELD = 'dt'
EVENT_BATCHES_FIELD = 'event_batches'
# Frame fields format version 3 adds (each written only on frames where it is not empty)
INPUT_CHANGES_FIELD = 'input_changes'
CONTROL_EVENTS_FIELD = 'control_events'
DEVICES_OPENED_FIELD = 'devices_opened'
# MIDI ports opened in the frame (MidiPortDescriptor.to_json; glitchygames/input/devices.py), a
# field of their own so recordings made before MIDI ports existed load unchanged
MIDI_PORTS_OPENED_FIELD = 'midi_ports_opened'
SAVES_OPENED_FIELD = 'saves_opened'
# A scene's start (glitchygames/scene_start.py), on its first logic frame
SCENE_START_FIELD = 'scene_start'
# Events a playback scope held for the live game, delivered before the frame's first pump
# (glitchygames/sources.py redeliver_events)
REDELIVERED_EVENTS_FIELD = 'redelivered_events'
# Written by the instant-replay journal only (glitchygames/instant_replay.py), never by a
# recorder: what a scene resumed with after a playback scope (on the first frame after it), and
# the answers its playback requests got in the frame
RESUME_BRIDGE_FIELD = 'resume_bridge'
PLAYBACK_ANSWERS_FIELD = 'playback_answers'
# Device enumeration answers (glitchygames/input/devices.py): a header field for answers given
# before recording started, and a frame field for answers given during that frame
DEVICE_ENUMERATION_FIELD = 'device_enumeration'
# The frame fields format version 3 adds, in RecordedFrameFields order (a version-2 frame has
# none of them)
RECORDING_FORMAT_THREE_FIELDS = (
    INPUT_CHANGES_FIELD,
    CONTROL_EVENTS_FIELD,
    DEVICES_OPENED_FIELD,
    MIDI_PORTS_OPENED_FIELD,
    SAVES_OPENED_FIELD,
    DEVICE_ENUMERATION_FIELD,
    SCENE_START_FIELD,
    REDELIVERED_EVENTS_FIELD,
    PROCESSING_SECONDS_FIELD,
    CONTENT_HASH_FIELD,
)
# Header fields format version 3 adds
SAVES_HEADER_FIELD = 'saves'
# The game class's logical name (glitchygames/logical_names.py), which replays compare. Here, not
# in replay/driver.py, so the instant-replay journal can name it without importing the driver,
# which scenes must not import (BUGS.md #224 item 16)
GAME_HEADER_FIELD = 'game'
DEVICES_HEADER_FIELD = 'devices'
# The MIDI ports opened before the first frame (MidiPortDescriptor.to_json), absent when none were
MIDI_PORTS_HEADER_FIELD = 'midi_ports'
# An instant-replay journal's live devices as its scene started: {'input_mode': ..., 'devices':
# [descriptor, ...]}, which its playback scope adopts (glitchygames/instant_replay.py, rule 10;
# BUGS.md #184.3). A recording file has none: its scope opens the header's devices as the
# recorded engine did
SCENE_START_DEVICES_HEADER_FIELD = 'scene_start_devices'
# The recording's start time (ISO 8601): the origin of a recorded or replayed run's wall clock
RECORDED_AT_HEADER_FIELD = 'recorded_at'
# The named custom event types the recording was made with, by name (the engine's and any a game
# registered: ``glitchygames.events.base.NAMED_CUSTOM_EVENT_TYPES``): a replay moves its event
# records to this process's ids (``custom_event_type_remap``; BUGS.md #211.1). A recording
# without it was made with ``LEGACY_CUSTOM_EVENT_TYPES``
CUSTOM_EVENT_TYPES_HEADER_FIELD = 'custom_event_types'
# The declared fonts as they resolved at the game's start (``fonts_header``; resolver.FontRecord):
# a replay pins them or refuses (glitchygames/replay/driver.py, rule 1). Absent in a recording
# made before it, which pins nothing
FONTS_HEADER_FIELD = 'fonts'

# Event record fields and origins
EVENT_TYPE_FIELD = 'type'
EVENT_NAME_FIELD = 'name'
EVENT_ORIGIN_FIELD = 'origin'
EVENT_ATTRIBUTES_FIELD = 'attributes'
EXTERNAL_ORIGIN = 'external'
INTERNAL_ORIGIN = 'internal'
# Every custom event type (FPSEVENT, any pygame.event.custom_type()): SDL generates none of them
CUSTOM_EVENT_TYPES = tuple(range(pygame.USEREVENT, pygame.NUMEVENTS))

# Tags for attribute values JSON has no direct form for
LIST_TAG = '__list__'
MAPPING_TAG = '__mapping__'
PAIRS_TAG = '__pairs__'
FLOAT_TAG = '__float__'
BYTES_TAG = '__bytes__'
REFERENCE_TAG = '__ref__'
UNREPRESENTABLE_TAG = '__unrepresentable__'

# Reference kinds and the field holding each one's identifier
WINDOW_REFERENCE = 'window'
JOYSTICK_REFERENCE = 'joystick'
REFERENCE_IDENTIFIER_FIELDS = {WINDOW_REFERENCE: 'id', JOYSTICK_REFERENCE: 'instance_id'}

# Containers json_safe_value converts item by item
type JsonSafeContainer = (
    tuple[object, ...] | list[object] | dict[object, object] | pygame.Vector2 | pygame.Vector3
)

_NON_FINITE_FLOAT_NAMES = {'nan': math.nan, 'inf': math.inf, '-inf': -math.inf}
_KEY_VALUE_PAIR_LENGTH = 2


@dataclasses.dataclass(frozen=True)
class RecordedReference:
    """A pygame object an event referred to, read back from a recording.

    Attributes:
        kind: ``'window'`` or ``'joystick'``.
        identifier: The window's ``id`` or the joystick's instance id.

    """

    kind: str
    identifier: int


@dataclasses.dataclass(frozen=True)
class UnrepresentableValue:
    """An event attribute a recording could not store, read back from it.

    Attributes:
        type_name: The value's ``module.QualifiedClassName``.

    """

    type_name: str


@dataclasses.dataclass
class InternalEventPosts:
    """Events engine or game code posted (``post_event``) that no pump has returned yet.

    One per engine context; where its posts go (SDL's one queue) is sub-plan 6's
    (plans/2026-10-25-engine-context.md).

    Attributes:
        owners: Who wants posts tracked, each claim held by the object that made it: the engine
            for its run, each open ``GameplayRecorder``, and a replay's sources while installed
            (``start_tracking_internal_posts``). A claim is released only by its own owner, so
            an earlier run's late release never takes the new run's.
        pending: (type, attributes) of each tracked post, in posting order.
        live_game_code_running: True while a supervisor or control event handler the live
            game added runs inside a playback scope (``SceneManager._run_live_or_scope_code``):
            what it posts is the live game's, not the scope's (glitchygames/replay/playback.py,
            rule 4).
        live_game_posts: The very entries of ``pending`` (the same tuple objects) posted while
            ``live_game_code_running``, until the scope's next pump or its end sorts them out.
        input_posts: The very entries of ``pending`` posted through ``post_input_event``
            (input to the game, recorded as external), until the posts are forgotten.

    """

    owners: list[object] = dataclasses.field(default_factory=list)
    pending: list[tuple[int, dict[str, Any]]] = dataclasses.field(default_factory=list)
    live_game_code_running: bool = False
    live_game_posts: list[tuple[int, dict[str, Any]]] = dataclasses.field(default_factory=list)
    input_posts: list[tuple[int, dict[str, Any]]] = dataclasses.field(default_factory=list)

    @property
    def is_tracking(self) -> bool:
        """True while at least one owner holds the tracker."""
        return len(self.owners) > 0

    @property
    def owner_count(self) -> int:
        """How many owners hold the tracker."""
        return len(self.owners)


def _capture_internal_posts(posts: InternalEventPosts) -> SlotRestore:
    """Capture the internal-post tracker: a failed build gives its owner back.

    Rule 7 of glitchygames/engine_context.py.

    Args:
        posts: The context's tracker.

    Returns:
        Puts the owners, the flag and the same entries back.

    """
    restore_owners = capture_list_items(posts.owners)
    live_game_code_running = posts.live_game_code_running
    restore_pending = capture_list_items(posts.pending)
    restore_live_game_posts = capture_list_items(posts.live_game_posts)
    restore_input_posts = capture_list_items(posts.input_posts)

    def restore() -> None:
        restore_owners()
        posts.live_game_code_running = live_game_code_running
        restore_pending()
        restore_live_game_posts()
        restore_input_posts()

    return restore


# Each engine context's internal-post tracker (glitchygames.engine_context)
INTERNAL_POSTS_SLOT: ContextSlot[InternalEventPosts] = ContextSlot(
    name='glitchygames.recording.internal_posts',
    factory=InternalEventPosts,
    capture=_capture_internal_posts,
)


def _internal_posts() -> InternalEventPosts:
    """Return the current engine context's internal-post tracker.

    Returns:
        The tracker (made with no owners and nothing pending on first read).

    """
    return current_context().value(slot=INTERNAL_POSTS_SLOT)


@dataclasses.dataclass
class PrivateEventQueue:
    """An inner context's own event queue (audit rows S5 and S6).

    SDL has one queue for the process, and the context that owns the window reads it. While
    ``enabled``, this context's posts (``post_event``, ``post_input_event``) go here instead,
    and its replay doors drain this instead of SDL's queue (and never block real input at SDL,
    which belongs to the context that owns the window), so an inner game never takes an event
    another context posted, nor leaves one for it to take.

    An enabled queue accepts every post: SDL's blocking of an event type (``set_blocked``) does
    not apply to it, and every post is reported as posted. Only replay doors drain it
    (``ReplaySources``), so only a replaying context may enable it, or its posts would pile up
    undrained: ``InnerGame`` (glitchygames/inner_game.py), the one that enables it, only replays.

    Attributes:
        enabled: True when the context posts to and drains this queue (an inner game's start
            turns it on); False: SDL's queue is used, as for every ordinary game.
        events: The posted events no drain has taken yet, in posting order.

    """

    enabled: bool = False
    events: list[pygame.event.Event] = dataclasses.field(default_factory=list)


def _capture_private_event_queue(queue: PrivateEventQueue) -> SlotRestore:
    """Capture the context's private event queue (rule 7 of glitchygames/engine_context.py).

    Args:
        queue: The context's queue.

    Returns:
        Puts its switch and the same events back.

    """
    enabled = queue.enabled
    restore_events = capture_list_items(queue.events)

    def restore() -> None:
        queue.enabled = enabled
        restore_events()

    return restore


PRIVATE_EVENT_QUEUE_SLOT: ContextSlot[PrivateEventQueue] = ContextSlot(
    name='glitchygames.recording.private_event_queue',
    factory=PrivateEventQueue,
    capture=_capture_private_event_queue,
)


def private_event_queue() -> PrivateEventQueue:
    """Return the current engine context's private event queue.

    Returns:
        The queue (``enabled`` False on first read: SDL's queue is used).

    """
    return current_context().value(slot=PRIVATE_EVENT_QUEUE_SLOT)


def start_tracking_internal_posts(*, owner: object) -> None:
    """Claim the internal-post tracker for ``owner`` (tracking runs from the first claim).

    A ``GameplayRecorder`` claims it while open, a replay's sources while installed, and the
    engine for its run, so closing a recorder never switches tracking off under a live replay.
    A claim is the owner's own: claiming twice is one claim.

    Args:
        owner: The object holding the claim, the one to release it (compared by identity).

    """
    internal_posts = _internal_posts()
    if not any(held is owner for held in internal_posts.owners):
        internal_posts.owners.append(owner)


def stop_tracking_internal_posts(*, owner: object) -> None:
    """Release ``owner``'s claim; with no claim left tracking stops and pending posts go.

    An owner that holds no claim changes nothing, not raises: a claim can be gone before its
    owner releases it (a failed build's restore, a recorder closed twice), and a release made
    past a build's commit point (an earlier replay told it is uninstalled) must never take
    another run's claim nor fail the build.

    Args:
        owner: The object that claimed the tracker.

    """
    internal_posts = _internal_posts()
    held_claims = [held for held in internal_posts.owners if held is not owner]
    if len(held_claims) == len(internal_posts.owners):
        # Routine (a late release, a recorder closed twice): debug, so an unbalanced one is findable
        LOG.debug('Post tracking: %r released a claim it does not hold', owner)
        return
    internal_posts.owners[:] = held_claims
    if not internal_posts.owners:
        internal_posts.pending.clear()
        internal_posts.live_game_posts.clear()
        internal_posts.input_posts.clear()


def begin_tracking_internal_posts_for_a_run(*, owner: object) -> None:
    """Start the run's tracking: no post pending, the run's claim held, earlier claims left.

    An earlier run's claims (its engine, an open recorder, a replay still installed) stay with
    their owners, who release them (a failed build puts them back; a successful one releases
    them once it stands), so this never forgets a claim it did not make.

    Args:
        owner: The engine whose run it is.

    """
    internal_posts = _internal_posts()
    internal_posts.pending.clear()
    internal_posts.live_game_code_running = False
    internal_posts.live_game_posts.clear()
    internal_posts.input_posts.clear()
    start_tracking_internal_posts(owner=owner)


def reset_internal_post_tracking() -> None:
    """Forget every owner and every pending post (a test, an engine context starting over)."""
    internal_posts = _internal_posts()
    internal_posts.owners.clear()
    internal_posts.pending.clear()
    internal_posts.live_game_code_running = False
    internal_posts.live_game_posts.clear()
    internal_posts.input_posts.clear()


def discard_custom_events_queued_before_the_run() -> list[pygame.event.Event]:
    """Drop every custom-type event already in SDL's queue as a run starts (BUGS.md #276).

    A type at or above ``pygame.USEREVENT`` is internal by type alone (``event_origin``), so
    one an earlier run in this process left queued (a test's, a finished game's) was recorded
    as this run's own internal event, or taken by a replay for one its code posted: either way
    a divergence at frame 0. ``GameEngine.__init__`` calls this as it starts tracking the run's
    posts, before any of the run's code can post. SDL-type events stay, in their order: they
    are input, which a recording keeps as external and a replay serves.

    An inner game's context drains a private queue, never SDL's (whose events belong to the
    context that owns the window), and with no display there is no queue: neither discards.

    Returns:
        The events dropped, in queue order (``put_back_custom_events`` gives them back when the
        build that dropped them fails); empty when nothing was dropped.
    """
    if private_event_queue().enabled or not pygame.display.get_init():
        return []
    return pygame.event.get(eventtype=CUSTOM_EVENT_TYPES, pump=False)


def put_back_custom_events(*, events: list[pygame.event.Event]) -> None:
    """Queue again the events ``discard_custom_events_queued_before_the_run`` dropped.

    For a build that failed: the earlier run goes on, and its queued posts are still its own.
    They are posted to SDL's queue as they were, not tracked as new posts (the earlier run's
    tracker is back as it was: each is still in it). They go after whatever SDL-type events are
    queued now: events of one type keep their order; SDL hands over several types type by type (the
    discard's own order), and their place among input events is not kept (the discard took only
    the custom ones out).

    Args:
        events: What the discard returned.

    """
    if private_event_queue().enabled or not pygame.display.get_init():
        return
    for event in events:
        pygame.event.post(event)


def discard_events_left_at_the_runs_end() -> None:
    """Empty the run's event queue as its teardown ends (BUGS.md #276).

    Whatever is left is the ending run's own (a QUIT or custom event it posted and never
    pumped, input it never read): none of it is a later run's. Quitting pygame empties SDL's
    queue as well, but a host that keeps pygame running between runs (the test harness, a
    program running games one after another) would otherwise hand the next run a stale QUIT,
    which ends it at once, or a custom event it takes for its own (see
    ``discard_custom_events_queued_before_the_run``, which still guards against events
    posted between runs).

    An inner game's context empties its private queue and leaves SDL's to the context that
    owns the window; with no display there is no queue to empty.
    """
    queue = private_event_queue()
    if queue.enabled:
        queue.events.clear()
        return
    if pygame.display.get_init():
        pygame.event.clear()


def forget_pending_posts() -> None:
    """Forget every pending post, input posts included (after a pump: matched or never returned).

    The live game's posts made inside a playback scope (``live_game_posts``) are not touched:
    the scope sorts those out itself.
    """
    internal_posts = _internal_posts()
    internal_posts.pending.clear()
    internal_posts.input_posts.clear()


def pending_internal_posts() -> list[tuple[int, dict[str, Any]]]:
    """Return the tracker's posts no pump has returned yet: its own list, not a copy.

    ``event_origin`` removes each match from it, so a pump classifying its batch with it
    consumes the posts it matched.

    Returns:
        (type, attributes) of each pending post, in posting order.

    """
    return _internal_posts().pending


def live_game_code_running() -> bool:
    """Report whether the live game's own supervisor or handler runs inside a playback scope.

    Returns:
        ``InternalEventPosts.live_game_code_running``.

    """
    return _internal_posts().live_game_code_running


def set_live_game_code_running(*, running: bool) -> None:
    """Note whether the live game's own code runs inside a playback scope (its posts are its).

    ``SceneManager._run_live_or_scope_code`` sets it around each supervisor and control event
    handler, and restores what it was after.

    Args:
        running: True while a supervisor or handler the live game added runs in a scope.

    """
    _internal_posts().live_game_code_running = running


def live_game_posts() -> list[tuple[int, dict[str, Any]]]:
    """Return the pending posts the live game's code made inside a playback scope (its own list).

    Each is the very entry of ``pending_internal_posts()`` (the same object, so ``is`` tells
    it from an equal post the scope made). The scope's pumps hold the ones they return for the
    live game, and its end leaves the rest pending for the live game's next pump
    (glitchygames/replay/playback.py, rules 4 and 5); both take them off this list.

    Returns:
        The entries, in posting order.

    """
    return _internal_posts().live_game_posts


def is_input_post(*, post: tuple[int, dict[str, Any]]) -> bool:
    """Report whether a pending post was made through ``post_input_event`` (input to the game).

    Args:
        post: An entry of ``pending_internal_posts()`` (or a copy of that list).

    Returns:
        True when it is one of the input posts (by identity, not equality).

    """
    return any(post is input_post for input_post in _internal_posts().input_posts)


def pending_code_post_count() -> int:
    """Return how many pending posts are the game's own (``post_event``), not input posts.

    What a scene start or a resume bridge counts as the earlier internal events its replay
    serves from the recording: input posts are recorded as external, which a replay always
    serves.

    Returns:
        The number of pending posts not made through ``post_input_event``.

    """
    return sum(1 for post in _internal_posts().pending if not is_input_post(post=post))


def is_live_game_post(*, post: tuple[int, dict[str, Any]]) -> bool:
    """Report whether a pending post is one the live game's code made inside a playback scope.

    Args:
        post: An entry of ``pending_internal_posts()`` (or a copy of that list).

    Returns:
        True when it is one of ``live_game_posts()`` (by identity, not equality).

    """
    return any(post is live_game_post for live_game_post in _internal_posts().live_game_posts)


def post_event(event: pygame.event.Event) -> bool:
    """Post an event from engine or game code; a recording marks it ``origin: internal``.

    Use this instead of ``pygame.event.post`` so recordings can tell code-posted events from
    SDL's (see the module docstring for the rule).

    Args:
        event: The event to post.

    Returns:
        True if pygame queued the event (False if its type is blocked).

    """
    return _post_tracked(event=event, is_input=False)


def post_input_event(event: pygame.event.Event) -> bool:
    """Post an event that is input to the game; a recording marks it ``origin: external``.

    For code outside the game's logic that drives it, as a player would: a supervisor, a test
    harness, a tool (BUGS.md #84). A replay (``--replay-trace``, an instant replay, a demo)
    serves the recorded event whether or not it runs the poster again; a copy the replayed
    code posts (a supervisor the game's own setup() added) is dropped, so the game gets it
    once. Use ``post_event`` for the game's own posts, which a replay expects it to make again.
    Any event type may be posted, custom game events included. While a playback scope plays,
    an input post of an SDL type is the player's input (a press ends a demo); any other
    reaches the game after the scope, live and replayed alike (glitchygames/replay/playback.py,
    rule 5; BUGS.md #196).

    Args:
        event: The event to post.

    Returns:
        True if pygame queued the event (False if its type is blocked: a replay blocks real
        input types, and serves the recorded event instead).

    """
    return _post_tracked(event=event, is_input=True)


def _post_tracked(*, event: pygame.event.Event, is_input: bool) -> bool:
    """Post ``event`` and, while posts are tracked, remember it (``post_event``).

    Args:
        event: The event to post.
        is_input: True for ``post_input_event``'s posts.

    Returns:
        True if pygame queued the event.

    """
    # An inner context's posts go to its own queue, never SDL's (audit row S5)
    queue = private_event_queue()
    if queue.enabled:
        queue.events.append(event)
        was_posted = True
    else:
        was_posted = bool(pygame.event.post(event))
    internal_posts = _internal_posts()
    if was_posted and internal_posts.is_tracking:
        post = (event.type, dict(event.dict))
        internal_posts.pending.append(post)
        if is_input:
            internal_posts.input_posts.append(post)
        if internal_posts.live_game_code_running:
            internal_posts.live_game_posts.append(post)
    return was_posted


def _non_finite_float_name(value: float) -> str:
    if math.isnan(value):
        return 'nan'
    return 'inf' if value > 0 else '-inf'


def _json_safe_scalar(value: float | str | None) -> JsonValue:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return str(value)
    if isinstance(value, int):
        return int(value)
    if math.isfinite(value):
        return float(value)
    return {FLOAT_TAG: _non_finite_float_name(value)}


def _json_safe_number(value: numbers.Real | np.generic[Any]) -> JsonValue:
    """Store a number that is not a Python bool, int or float (a numpy scalar) as one.

    ``numbers.Integral`` and ``numbers.Real`` cover numpy's integer and floating scalars;
    ``numpy.bool_`` is neither, so any other numpy scalar is unwrapped with ``item()``.

    Returns:
        A plain JSON value, or an ``__unrepresentable__`` tag when the scalar has no plain form.

    """
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return _json_safe_scalar(float(value))
    plain_value = value.item()
    if isinstance(plain_value, (bool, int, float)):
        return _json_safe_scalar(plain_value)
    return _json_safe_object(value)


def _json_safe_container(value: JsonSafeContainer) -> JsonValue:
    if isinstance(value, list):
        return {LIST_TAG: [json_safe_value(item) for item in value]}
    if isinstance(value, dict):
        if all(isinstance(key, str) for key in value):
            return {MAPPING_TAG: {str(key): json_safe_value(item) for key, item in value.items()}}
        return {
            PAIRS_TAG: [
                [json_safe_value(key), json_safe_value(item)] for key, item in value.items()
            ]
        }
    # A tuple or a vector
    return [json_safe_value(item) for item in cast('Iterable[object]', value)]


def _json_safe_object(value: object) -> dict[str, Any]:
    if isinstance(value, pygame.Window):
        return {REFERENCE_TAG: WINDOW_REFERENCE, 'id': value.id}
    if isinstance(value, pygame.joystick.JoystickType):
        return {REFERENCE_TAG: JOYSTICK_REFERENCE, 'instance_id': value.get_instance_id()}
    value_class = type(value)
    return {UNREPRESENTABLE_TAG: f'{value_class.__module__}.{value_class.__qualname__}'}


def recorded_start_time(*, header: Mapping[str, Any]) -> datetime | None:
    """Return a header's ``recorded_at`` as an aware datetime (UTC when it has no offset).

    A ``recorded_at`` string that is not ISO 8601 raises ``datetime.fromisoformat``'s
    ValueError.

    Args:
        header: A recording's header fields.

    Returns:
        The start time, or None when the header has no ``recorded_at`` string.

    """
    recorded_at = header.get(RECORDED_AT_HEADER_FIELD)
    if not isinstance(recorded_at, str):
        return None
    start = datetime.fromisoformat(recorded_at)
    return start if start.tzinfo is not None else start.replace(tzinfo=UTC)


def json_safe_value(value: object) -> JsonValue:
    """Convert an event attribute value to a JSON-safe form ``value_from_json`` reverses.

    Args:
        value: Any value pygame (or a game) put on an event.

    Returns:
        A value ``json.dumps(..., allow_nan=False)`` accepts. The module docstring lists the
        forms. A value it cannot store becomes an ``__unrepresentable__`` tag.

    """
    if value is None or isinstance(value, (bool, str, int, float)):
        return _json_safe_scalar(value)
    # pygame-ce's key states are a tuple that refuses iteration: unrepresentable, never a raise
    if isinstance(value, (tuple, list, dict, pygame.Vector2, pygame.Vector3)) and not isinstance(
        value, pygame.key.ScancodeWrapper
    ):
        return _json_safe_container(cast('JsonSafeContainer', value))
    if isinstance(value, (bytes, bytearray)):
        return {BYTES_TAG: bytes(value).hex()}
    if isinstance(value, (numbers.Real, np.generic)):
        return _json_safe_number(cast('numbers.Real | np.generic[Any]', value))
    return _json_safe_object(value)


def _malformed(encoded: object) -> TraceFormatError:
    return TraceFormatError(f'Malformed recorded value {encoded!r}')


def _reference_from_json(encoded: dict[str, Any]) -> RecordedReference:
    kind = encoded[REFERENCE_TAG]
    identifier_field = REFERENCE_IDENTIFIER_FIELDS.get(kind)
    if identifier_field is None or set(encoded) != {REFERENCE_TAG, identifier_field}:
        raise _malformed(encoded)
    identifier = encoded[identifier_field]
    if isinstance(identifier, bool) or not isinstance(identifier, int):
        raise _malformed(encoded)
    return RecordedReference(kind=kind, identifier=identifier)


def _list_from_json(encoded: dict[str, Any], payload: object) -> list[object]:
    if not isinstance(payload, list):
        raise _malformed(encoded)
    return [value_from_json(item) for item in cast('list[object]', payload)]


def _mapping_from_json(encoded: dict[str, Any], payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise _malformed(encoded)
    return {
        str(key): value_from_json(item) for key, item in cast('dict[str, object]', payload).items()
    }


def _pairs_from_json(encoded: dict[str, Any], payload: object) -> dict[object, object]:
    if not isinstance(payload, list) or not all(
        isinstance(pair, list) and len(cast('list[object]', pair)) == _KEY_VALUE_PAIR_LENGTH
        for pair in cast('list[object]', payload)
    ):
        raise _malformed(encoded)
    return {
        value_from_json(key): value_from_json(item)
        for key, item in cast('list[list[object]]', payload)
    }


def _float_from_json(encoded: dict[str, Any], payload: object) -> float:
    if not isinstance(payload, str) or payload not in _NON_FINITE_FLOAT_NAMES:
        raise _malformed(encoded)
    return _NON_FINITE_FLOAT_NAMES[payload]


def _bytes_from_json(encoded: dict[str, Any], payload: object) -> bytes:
    if not isinstance(payload, str):
        raise _malformed(encoded)
    try:
        return bytes.fromhex(payload)
    except ValueError as error:
        raise _malformed(encoded) from error


def _unrepresentable_from_json(encoded: dict[str, Any], payload: object) -> UnrepresentableValue:
    if not isinstance(payload, str):
        raise _malformed(encoded)
    return UnrepresentableValue(type_name=payload)


# Single-key tag -> its decoder (each raises TraceFormatError on a payload of the wrong form)
_TAG_DECODERS: dict[str, Callable[[dict[str, Any], object], object]] = {
    LIST_TAG: _list_from_json,
    MAPPING_TAG: _mapping_from_json,
    PAIRS_TAG: _pairs_from_json,
    FLOAT_TAG: _float_from_json,
    BYTES_TAG: _bytes_from_json,
    UNREPRESENTABLE_TAG: _unrepresentable_from_json,
}


def _tagged_value_from_json(encoded: dict[str, Any]) -> object:
    if REFERENCE_TAG in encoded:
        return _reference_from_json(encoded)
    if len(encoded) != 1:
        raise _malformed(encoded)
    tag, payload = next(iter(encoded.items()))
    decoder = _TAG_DECODERS.get(tag)
    if decoder is None:
        raise _malformed(encoded)
    return decoder(encoded, payload)


def value_from_json(encoded: object) -> object:
    """Rebuild an event attribute value from its ``json_safe_value`` form.

    A JSON object that is not one of the tagged forms raises ``TraceFormatError``.

    Args:
        encoded: The value as read back from JSON.

    Returns:
        The original value; a ``RecordedReference`` for a pygame object, an
        ``UnrepresentableValue`` for a value the recording could not store.

    """
    if isinstance(encoded, list):
        return tuple(value_from_json(item) for item in cast('list[object]', encoded))
    if isinstance(encoded, dict):
        return _tagged_value_from_json(cast('dict[str, Any]', encoded))
    return encoded


def decoded_options(*, recorded: Mapping[str, Any]) -> dict[str, object]:
    """Return a recording's options as the run had them (its header holds them JSON-safe).

    Every reader of a header's option values goes through here: a list, say, is stored tagged
    (``json_safe_value``).

    Args:
        recorded: The header's ``options``, or some of them.

    Returns:
        The options by name, each read back with ``value_from_json``.

    """
    return {name: value_from_json(value) for name, value in recorded.items()}


# Options naming the MIDI ports a run opens: a replay and a playback scope open the recorded ones
# through the recorded answers (MidiEventManager.args; absent from a recording that predates them)
RECORDED_PORT_NAME_OPTIONS: tuple[str, ...] = ('midi_input', 'midi_output')


def recorded_port_names(*, options: object) -> dict[str, tuple[str, ...]]:
    """Return the MIDI port names a recording's options hold, refusing malformed ones.

    The one check of them, for a replay and a playback scope alike
    (``replay.driver.decoded_replay_sources`` makes it before either begins). Malformed ones are
    refused, as every other malformed part of a header is (a seed, a screen size, a tagged value
    of an unknown form): naming no port instead would play a run that had a port without it, and
    report the recording's divergence, not its damage.

    Args:
        options: The header's ``options``, as the header holds them.

    Returns:
        The names by option (``RECORDED_PORT_NAME_OPTIONS``): none for an option the recording
        does not hold (it predates it) or holds as null.

    Raises:
        TraceFormatError: If the options are no mapping, or an option is not a list of names.

    """
    if not isinstance(options, Mapping):
        message = f'The recording header options is not a mapping: {options!r}'
        raise TraceFormatError(message)
    held_options = cast('Mapping[str, Any]', options)
    decoded = decoded_options(
        recorded={
            name: held_options[name] for name in RECORDED_PORT_NAME_OPTIONS if name in held_options
        }
    )
    return {
        name: _port_names(option=name, decoded=decoded.get(name))
        for name in RECORDED_PORT_NAME_OPTIONS
    }


def _port_names(*, option: str, decoded: object) -> tuple[str, ...]:
    if decoded is None:
        return ()
    if isinstance(decoded, (list, tuple)):
        names = cast('Sequence[object]', decoded)
        texts = tuple(name for name in names if isinstance(name, str))
        if len(texts) == len(names):
            return texts
    message = f'The recording header option {option} is not a list of port names: {decoded!r}'
    raise TraceFormatError(message)


def event_to_record(*, event: pygame.event.Event, origin: str) -> dict[str, Any]:
    """Describe a pygame event as a JSON-safe record, with every attribute.

    Args:
        event: The raw pygame event.
        origin: ``EXTERNAL_ORIGIN`` or ``INTERNAL_ORIGIN``.

    Returns:
        ``{"type": <number>, "name": <pygame's event name>, "origin": ..., "attributes":
        {...}}``.

    """
    return {
        EVENT_TYPE_FIELD: event.type,
        EVENT_NAME_FIELD: event_type_name(event.type),
        EVENT_ORIGIN_FIELD: origin,
        EVENT_ATTRIBUTES_FIELD: {
            str(name): json_safe_value(value) for name, value in event.dict.items()
        },
    }


def event_from_record(record: dict[str, Any]) -> pygame.event.Event:
    """Rebuild a pygame event from its record.

    Args:
        record: A record written by ``event_to_record`` (read back from JSON).

    Returns:
        An event with the recorded type and attribute values.

    Raises:
        TraceFormatError: If the record is malformed.

    """
    try:
        event_type = int(record[EVENT_TYPE_FIELD])
        attributes = {
            str(name): value_from_json(value)
            for name, value in record[EVENT_ATTRIBUTES_FIELD].items()
        }
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        message = f'Malformed event record {record!r} ({error!r})'
        raise TraceFormatError(message) from error
    return pygame.event.Event(event_type, attributes)


def take_internal_post(
    *, event: pygame.event.Event, pending: list[tuple[int, dict[str, Any]]]
) -> bool:
    """Remove the first post in ``pending`` with ``event``'s type and attributes, if any.

    Args:
        event: An event a pump returned.
        pending: Posts not yet matched to a pumped event (``pending_internal_posts()`` or a
            copy of it).

    Returns:
        True when a post matched (and was removed): code posted ``event``.

    """
    return take_matching_post(event=event, pending=pending) is not None


def take_matching_post(
    *, event: pygame.event.Event, pending: list[tuple[int, dict[str, Any]]]
) -> tuple[int, dict[str, Any]] | None:
    """Remove and return the first post in ``pending`` with ``event``'s type and attributes.

    The very entry is returned, so ``is_input_post`` and ``is_live_game_post`` can tell it
    from an equal post.

    Args:
        event: An event a pump returned.
        pending: Posts not yet matched to a pumped event (``pending_internal_posts()`` or a
            copy of it).

    Returns:
        The matched post, or None when code did not post ``event``.

    """
    for index, post in enumerate(pending):
        event_type, attributes = post
        if event_type == event.type and attributes == event.dict:
            del pending[index]
            return post
    return None


def event_origin(*, event: pygame.event.Event, pending: list[tuple[int, dict[str, Any]]]) -> str:
    """Decide whether a pumped event came from SDL or from code (see the module docstring).

    Args:
        event: An event the pump returned.
        pending: Posts not yet matched to a pumped event; a match is removed from it.

    Returns:
        ``INTERNAL_ORIGIN`` or ``EXTERNAL_ORIGIN``.

    """
    post = take_matching_post(event=event, pending=pending)
    if post is not None and is_input_post(post=post):
        return EXTERNAL_ORIGIN
    if post is not None or event.type >= pygame.USEREVENT:
        return INTERNAL_ORIGIN
    return EXTERNAL_ORIGIN


def fonts_header(*, font_ids: Iterable[str], game_package: str | None) -> list[dict[str, Any]]:
    """Return the header's ``FONTS_HEADER_FIELD`` value: each declared font as it resolves now.

    Args:
        font_ids: The game's declared fonts (``resolver.declared_font_ids``), in order.
        game_package: The game's top-level package (``resolver.game_font_package``), or None.

    Returns:
        One ``FontRecord`` per id, JSON-safe (``font_id``, ``sha256``, ``fallback_id``), in order:
        the face's own file by its SHA-256, or the fallback face that draws it
        (``fallback.recorded_font``).

    """
    return [
        recorded_font(font_id=font_id, game_package=game_package).model_dump(mode='json')
        for font_id in font_ids
    ]


def custom_event_types_header() -> dict[str, int]:
    """Return the header's ``CUSTOM_EVENT_TYPES_HEADER_FIELD`` value for a recording made now.

    Returns:
        Every named custom event type (the engine's and the games'), as this process allocated
        them.

    """
    return dict(NAMED_CUSTOM_EVENT_TYPES)


def custom_event_type_remap(*, header: Mapping[str, Any]) -> dict[int, int]:
    """Return how a recording's named custom event ids move to this process's (BUGS.md #211.1).

    Something that calls ``pygame.event.custom_type()`` before glitchygames is imported (or a
    game that registers its types in another order) shifts the ids, so a recording made in one
    process may name FPSEVENT by another id than a replaying one does. The header names the ids
    it was made with (``CUSTOM_EVENT_TYPES_HEADER_FIELD``; without it,
    ``LEGACY_CUSTOM_EVENT_TYPES``). A name this process has not registered is left as recorded,
    and so is an id allocated straight from pygame: the recording has no name for it.

    Args:
        header: The recording's header fields.

    Returns:
        Recorded id -> this process's id, for each id that differs (empty: nothing moves).

    Raises:
        TraceFormatError: If the header's field is not a mapping of names to integer ids.

    """
    recorded = header.get(CUSTOM_EVENT_TYPES_HEADER_FIELD, LEGACY_CUSTOM_EVENT_TYPES)
    if not isinstance(recorded, dict | MappingProxyType) or not all(
        isinstance(name, str) and type(event_type) is int
        for name, event_type in cast('Mapping[object, object]', recorded).items()
    ):
        message = (
            f'The recording header {CUSTOM_EVENT_TYPES_HEADER_FIELD} must map event names to '
            f'integer ids, not {recorded!r}'
        )
        raise TraceFormatError(message)
    recorded_types = cast('Mapping[str, int]', recorded)
    return {
        recorded_types[name]: event_type
        for name, event_type in NAMED_CUSTOM_EVENT_TYPES.items()
        if name in recorded_types and recorded_types[name] != event_type
    }


def remapped_event_records(
    *, frames: Sequence[dict[str, Any]], remap: Mapping[int, int]
) -> Sequence[dict[str, Any]]:
    """Return the frames with their event records' types moved by ``custom_event_type_remap``.

    A frame's event records are its ``EVENT_BATCHES_FIELD`` batches and its
    ``REDELIVERED_EVENTS_FIELD``. Only a frame with a record that moves is copied (shallowly,
    with new record lists): frames share their records (``read_trace_result``'s
    ``share_records``), so none is changed in place.

    Args:
        frames: The recording's decoded frames.
        remap: Recorded id -> this process's id.

    Returns:
        The frames (the same sequence when nothing moves).

    """
    if not remap:
        return frames

    def moved(record: dict[str, Any]) -> dict[str, Any]:
        event_type = record.get(EVENT_TYPE_FIELD)
        if type(event_type) is not int or event_type not in remap:
            return record
        return {**record, EVENT_TYPE_FIELD: remap[event_type]}

    def frame_moved(frame: dict[str, Any]) -> dict[str, Any]:
        batches = frame.get(EVENT_BATCHES_FIELD)
        redelivered = frame.get(REDELIVERED_EVENTS_FIELD)
        if not batches and not redelivered:
            return frame
        moved_frame = dict(frame)
        if batches:
            moved_frame[EVENT_BATCHES_FIELD] = [
                [moved(record) for record in batch] for batch in batches
            ]
        if redelivered:
            moved_frame[REDELIVERED_EVENTS_FIELD] = [moved(record) for record in redelivered]
        return moved_frame

    return [frame_moved(frame) for frame in frames]


def event_batch_records(
    *,
    raw_events: Iterable[pygame.event.Event],
    pending: list[tuple[int, dict[str, Any]]],
    origins: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return one pumped batch as event records (a recorder's and the instant-replay journal's).

    Args:
        raw_events: The batch, in the order the pump returned it.
        pending: Posts not yet matched to a pumped event, which classify the batch when
            ``origins`` is None (each match is removed from it).
        origins: Each event's origin, when the pump already knows it (a replay's merge).

    Returns:
        The records (``event_to_record``), in batch order.

    """
    if origins is None:
        return [
            event_to_record(event=event, origin=event_origin(event=event, pending=pending))
            for event in raw_events
        ]
    return [
        event_to_record(event=event, origin=origin)
        for event, origin in zip(raw_events, origins, strict=True)
    ]


def recorded_frame(
    *,
    frame_number: int,
    scene: Scene | None,
    sprite_ids: StableSpriteIds,
    dt: float,
    event_batches: list[list[dict[str, Any]]],
    **frame_fields: Unpack[RecordedFrameFields],
) -> dict[str, Any]:
    """Return one frame as a recording holds it (a recorder's and the instant-replay journal's).

    The scene's sprites (``sample_scene_frame``), ``dt``, ``event_batches``, then the
    format-3 fields (``RecordedFrameFields``, see the module docstring), each only when given
    and not empty, so idle frames stay small.

    Args:
        frame_number: The frame's number in its recording.
        scene: The active scene at the end of the frame (None once the game has ended).
        sprite_ids: The recording's sprite ids.
        dt: The frame's raw delta time.
        event_batches: The frame's pumped batches, as event records.
        **frame_fields: The frame's format-3 fields, by keyword.

    Returns:
        The full frame record.

    """
    frame_record = sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=sprite_ids)
    frame_record[DT_FIELD] = dt
    frame_record[EVENT_BATCHES_FIELD] = event_batches
    for field_name, value in frame_fields.items():
        # Omitted: a field not given or None, and an empty container (every format-3 field
        # is a dict or list). Any other value is written, so a future scalar field's 0 or
        # False is kept, not dropped as "empty"
        is_empty_container = isinstance(value, Sized) and len(value) == 0
        if value is not None and not is_empty_container:
            frame_record[field_name] = value
    return frame_record


class TraceRecordingAlreadyStartedError(RuntimeError):
    """GameEngine.start_trace_recording() was called while the engine was already recording."""


def as_an_os_error(*, error: OSError | zlib.error) -> OSError:
    """Return a failed write's error as an ``OSError``: a compression failure is one too.

    The stream a recording is compressed into can fail without the operating system being
    involved (``zlib.error``); it is a failed write like a full disk, and is reported and ends
    the run the same way (``RecordingWriteError``).

    Args:
        error: What the trace writer raised.

    Returns:
        The error itself when it is an ``OSError``, else an ``OSError`` carrying its message.

    """
    if isinstance(error, OSError):
        return error
    return OSError(f'the recording could not be compressed ({error})')


class RecordingWriteError(OSError):
    """A recording's file could not be written part way (the disk filled, it went away).

    ``GameplayRecorder.record_frame`` raises it once it has abandoned the recording (what was
    written before stays readable); the engine ends the run with
    ``ExitCode.CANNOT_WRITE_OUTPUT`` and one error line, as it refuses an unwritable output
    before the run (BUGS.md #82).

    Attributes:
        path: The recording's file.

    """

    def __init__(self, *, path: Path, cause: OSError) -> None:
        """Name the file and the operating system's reason.

        Args:
            path: The recording's file.
            cause: The error the write raised.

        """
        super().__init__(cause.errno, f'{path} could not be written: {cause.strerror or cause}')
        self.path = path


class RecordedFrameFields(TypedDict, total=False):
    """The format-3 frame fields ``GameplayRecorder.record_frame`` takes by keyword.

    Each key is the frame field's name (the ``*_FIELD`` constants). Keyword arguments rather
    than parameters, so ``record_frame`` keeps one parameter per concept (dt, scene, fields).

    Attributes:
        input_changes: The frame's polled-input changes (``snapshot_changes``).
        control_events: The frame's control events (``ControlEvent.to_json``), in order.
        devices_opened: Descriptors of devices opened in the frame (``to_json``).
        midi_ports_opened: Descriptors of MIDI ports opened in the frame (``to_json``).
        saves_opened: Save namespaces first opened in the frame, each snapshotted.
        device_enumeration: Enumeration answers given in the frame (``to_json``).
        scene_start: The start of the scene that began in the frame (``SceneStart.to_json``).
        redelivered_events: Event records delivered before the frame's first pump that no door
            pumped in it (a playback scope's held events; ``event_to_record``).
        resume_bridge: What the scene resumed with after a playback scope
            (``ResumeBridge.model_dump``; the instant-replay journal's only).
        playback_answers: What the scene's playback requests got in the frame, in order (the
            instant-replay journal's only).

    """

    input_changes: dict[str, Any] | None
    control_events: list[dict[str, Any]] | None
    devices_opened: list[dict[str, Any]] | None
    midi_ports_opened: list[dict[str, Any]] | None
    saves_opened: dict[str, Any] | None
    device_enumeration: list[dict[str, Any]] | None
    scene_start: dict[str, Any] | None
    redelivered_events: list[dict[str, Any]] | None
    resume_bridge: dict[str, Any] | None
    playback_answers: list[bool] | None


class RecordedFrameFieldSource(Protocol):
    """A recording's frames, as a recording made over its replay copies them."""

    def recorded_frame_histories(self, *, frame_index: int) -> dict[str, Any]:
        """Return a frame's recorded histories (``content_hash``, ``processing_seconds``).

        Args:
            frame_index: The recording's frame index.

        Returns:
            Whichever the frame has; none past the end.

        """
        ...

    def recorded_frame_fields(self, *, frame_index: int) -> dict[str, Any]:
        """Return a frame's recorded saves and device fields (whichever it has; none past the end).

        Args:
            frame_index: The recording's frame index.

        Returns:
            Its ``saves_opened``, ``devices_opened`` and ``device_enumeration``.

        """
        ...


class ReplayedRecording(Protocol):
    """Doors that serve a recording (a replay's), which a recording made over them copies.

    ``RecordingSources`` given one (``--rebaseline``) record what these doors served instead of
    asking the live trackers: each event's origin from the replay's merge, and each frame's
    saves and device fields from the recording being replayed.
    """

    @property
    def recording(self) -> RecordedFrameFieldSource:
        """The recording being replayed."""
        ...

    def last_batch_origins(self) -> list[str]:
        """Return each event's origin in the batch the last pump returned."""
        ...


class GameplayRecorder:
    """Write a live session to a trace file, one frame per ``record_frame()``.

    ``GameEngine`` creates it for ``--record-trace`` and installs ``RecordingSources`` around
    the run's doors: they hand it every batch the event pump returns (``record_event_batch``)
    and, once per frame after rendering, the frame's fields (``record_frame``).
    ``GameEngine._shutdown`` closes it. Every frame is flushed to ``<path>.partial`` as it is
    written, so a killed process leaves every finished frame readable there, and the recording's
    own path is only written when it closes (``TraceWriter``). While open, it owns the
    internal-post tracker, to tell internal events from external ones.

    A write that fails (``OSError``) abandons the recording: it is closed as far as it can be,
    ``write_failed`` is set and nothing more is written. ``record_frame`` then raises
    ``RecordingWriteError``; a failing ``close`` only logs it, so the teardown goes on (the
    engine reads ``write_failed`` and exits ``ExitCode.CANNOT_WRITE_OUTPUT``).

    Attributes:
        write_failed: True once a write of the file failed.
    """

    def __init__(
        self, *, path: Path, header: dict[str, Any], replace_existing: bool = True
    ) -> None:
        """Create the file, write the header and start tracking code-posted events.

        Args:
            path: The recording's file (parent directories are created).
            header: Header fields to add to ``source`` and ``frame_seconds``.
            replace_existing: The recording streams into ``<path>.partial`` and is moved into
                place when it closes (``TraceWriter``): True replaces a file at ``path`` (a tool
                that re-records on purpose), False never does (a taken name fails the close:
                ``write_failed``, the finished partial file kept).

        """
        self._header = {'source': RECORDING_SOURCE, 'frame_seconds': None, **header}
        self._writer = TraceWriter(
            path=path, header=self._header, replace_existing=replace_existing
        )
        self._sprite_ids = StableSpriteIds()
        self._event_batches: list[list[dict[str, Any]]] = []
        self._previous_scene: Scene | None = None
        self._is_closed = False
        self.write_failed = False
        start_tracking_internal_posts(owner=self)

    @property
    def path(self) -> Path:
        """The recording's file."""
        return self._writer.path

    @property
    def partial_path(self) -> Path:
        """The file the recording streams into until it closes (where a killed run leaves it)."""
        return self._writer.partial_path

    @property
    def frame_count(self) -> int:
        """How many frames have been written."""
        return self._writer.frame_count

    @property
    def header(self) -> Mapping[str, Any]:
        """The header written to the file (read-only)."""
        return MappingProxyType(self._header)

    @property
    def is_closed(self) -> bool:
        """True once ``close()`` has run."""
        return self._is_closed

    def record_event_batch(
        self, *, raw_events: Iterable[pygame.event.Event], origins: list[str] | None = None
    ) -> None:
        """Add one batch the event pump returned to the current frame, exactly as returned.

        Args:
            raw_events: The batch, in the order the pump returned it.
            origins: Each event's origin, when the pump already knows it (a replay's merge:
                served recorded events are external, passed-through live events internal);
                None classifies the batch with the internal-post tracker.

        """
        pending = _internal_posts().pending
        batch = event_batch_records(raw_events=raw_events, pending=pending, origins=origins)
        if origins is None and pending:
            # Posted but not returned: the queue was cleared or the type is blocked
            LOG.debug('Forgetting %d posted events the pump did not return', len(pending))
            pending.clear()
        self._event_batches.append(batch)

    def record_frame(
        self,
        *,
        dt: float,
        scene: Scene | None,
        processing_seconds: float | None = None,
        previous_histories: Mapping[str, Any] | None = None,
        audio_frame: AudioFrameAccount | None = None,
        **frame_fields: Unpack[RecordedFrameFields],
    ) -> None:
        """Write the frame just finished: its dt, its event batches and the scene's sprites.

        The format-3 fields (``RecordedFrameFields``, see the module docstring) are written
        only when given and not empty, so idle frames stay small. Every frame also gets its
        histories (glitchygames/recording_history.py): its content hash and processing time,
        in front of ``previous_histories`` (a rebaseline's: the replayed frame's). A frame
        that did audio work gets its ``audio_seconds`` (to the microsecond) and ``audio_work``
        measurements, which no hash covers (sound engine impl spec 11.0).

        Args:
            dt: The frame's raw delta time (scene logic received it capped at the scene's
                MAX_FRAME_SECONDS, when the scene sets one).
            scene: The active scene at the end of the frame (None once the game has ended).
            processing_seconds: The frame's processing time, or None when not measured.
            previous_histories: The frame's earlier ``content_hash`` and ``processing_seconds``
                histories, or None for a fresh recording.
            audio_frame: The frame's audio work, or None when the game has no audio engine.
            **frame_fields: The frame's format-3 fields, by keyword.

        """
        if self._is_closed:
            # Abandoned after a failed write (or closed): nothing more is written
            return
        frame_record = recorded_frame(
            frame_number=self._writer.frame_count,
            scene=scene,
            sprite_ids=self._sprite_ids,
            dt=dt,
            event_batches=self._event_batches,
            **frame_fields,
        )
        add_frame_histories(
            frame_record=frame_record,
            processing_seconds=processing_seconds,
            previous_histories=previous_histories,
        )
        if audio_frame is not None and audio_frame.audio_work:
            frame_record[AUDIO_SECONDS_FIELD] = round(
                audio_frame.audio_seconds, PROCESSING_SECONDS_DIGITS
            )
            frame_record[AUDIO_WORK_FIELD] = [list(piece) for piece in audio_frame.audio_work]
        is_new_scene_object = self._writer.frame_count > 0 and scene is not self._previous_scene
        failure: OSError | None = None
        try:
            self._writer.write_frame(frame_record=frame_record, force_keyframe=is_new_scene_object)
        except (OSError, zlib.error) as error:
            failure = as_an_os_error(error=error)
        if failure is not None:
            write_error = RecordingWriteError(path=self.path, cause=failure)
            # One line, no traceback: the reason is the operating system's, not a bug
            LOG.error('%s', write_error.strerror)
            self.write_failed = True
            self.close()
            raise write_error from failure
        self._previous_scene = scene
        self._event_batches = []

    def close(self) -> None:
        """Finish the file, give up tracking posts, and log the path and frame count (once)."""
        if self._is_closed:
            return
        self._is_closed = True
        stop_tracking_internal_posts(owner=self)
        self._previous_scene = None
        failure: OSError | None = None
        try:
            self._writer.close()
        except (OSError, zlib.error) as error:
            failure = as_an_os_error(error=error)
        if failure is not None:
            # Logged once (one line, no traceback): after a failed frame write the close may
            # fail too
            if not self.write_failed:
                if isinstance(failure, FileExistsError):
                    # Taken after the pre-run check: the finished recording is kept aside
                    LOG.error(
                        '%s; the recording is kept as %s',
                        already_exists_message(path=self.path),
                        self._writer.partial_path,
                    )
                else:
                    LOG.error('%s', RecordingWriteError(path=self.path, cause=failure).strerror)
            self.write_failed = True
            return
        if self.write_failed:
            LOG.info(
                'Kept the %d frames recorded to %s before it failed',
                self.frame_count,
                self._writer.partial_path,
            )
            return
        LOG.info('Recorded %d frames to %s', self.frame_count, self.path)

    def discard(self) -> None:
        """Give up the recording: nothing is published and the partial file is removed (once).

        For a run whose recording must not replace its destination, a rebaseline that ended early
        (glitchygames/replay/rebaseline.py, rule 4).
        """
        if self._is_closed:
            return
        self._is_closed = True
        stop_tracking_internal_posts(owner=self)
        self._previous_scene = None
        self._writer.abandon()
        LOG.info('Discarded the %d frames recorded for %s', self.frame_count, self.path)

    def __enter__(self) -> Self:
        """Return the recorder for a ``with`` block.

        Returns:
            This recorder.

        """
        return self

    def __exit__(
        self,
        _exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the recorder when the ``with`` block ends."""
        self.close()


class RecordingSources:
    """Doors that record everything passing through them (implements EngineSources).

    ``GameEngine.start_trace_recording`` installs them around the run's doors (``inner``)
    before the first frame. Every read is served by ``inner``; what the run takes in is written
    to the recorder:

    - ``pump_events``: each batch, raw, with its events' origins (``record_event_batch``).
    - ``input_snapshot``: the frame's polled input, recorded at ``end_frame`` as its changes
      from the snapshot recorded the frame before (``IDLE_INPUT`` before the first).
    - ``saves``: a namespace first opened while recording is snapshotted into the frame's
      ``saves_opened`` before the game can write to it (namespaces already in the header's
      ``saves`` are not).
    - ``devices``: the registry's opened-device descriptors and enumeration answers, taken at
      ``end_frame`` into ``devices_opened`` and ``device_enumeration``.
    - ``captures_scene_starts``: True while recording, so every scene built captures its start
      (glitchygames/scene_start.py); ``end_frame`` writes the start of a scene that ends
      a frame active for the first time into that frame's ``scene_start`` (once per scene).
    - ``end_frame``: writes the frame (with its control events), then lets ``inner`` end it.

    Over a replay (``replayed`` given: ``--rebaseline``), what the replay served is recorded
    as served: each batch's origins come from ``replayed.last_batch_origins()``, and each
    frame's ``saves_opened``, ``devices_opened`` and ``device_enumeration`` are copied from the
    replayed recording's frame (``replayed.recording.recorded_frame_fields``), not snapshotted
    or taken from the registry. Frames are matched by count: both start at frame 0 and end one
    frame per ``end_frame``.

    Once the recorder is closed (``GameEngine.stop_trace_recording``, as the run ends) they only
    delegate.

    Attributes:
        inner: The doors read through.
        random_seed: The run's master seed (``inner``'s).

    """

    def __init__(
        self,
        *,
        inner: EngineSources,
        recorder: GameplayRecorder,
        replayed: ReplayedRecording | None = None,
    ) -> None:
        """Wrap ``inner`` and record to ``recorder``.

        Args:
            inner: The doors to read through (the run's live doors, or a replay's).
            recorder: The open recorder; its header's ``saves`` lists the namespaces already
                recorded.
            replayed: The replay ``inner`` is when recording over a replay (``--rebaseline``):
                origins and saves and device fields are copied from it. None for live doors.

        """
        self.inner = inner
        self._replayed = replayed
        self.random_seed = inner.random_seed
        self._recorder = recorder
        # The wall clock's origin (wall_clock_time)
        self._recorded_at = recorded_start_time(header=recorder.header)
        self._recorded_save_namespaces: set[str] = set(recorder.header.get(SAVES_HEADER_FIELD, {}))
        self._recorded_snapshot: InputSnapshot = IDLE_INPUT
        self._frame_snapshot: InputSnapshot | None = None
        self._frame_saves_opened: dict[str, Any] = {}
        # Events a playback scope held, delivered before this frame's first pump
        self._frame_redelivered_events: list[dict[str, Any]] = []
        # Scenes whose start a frame already holds (weak: a scene left behind is not kept alive)
        self._scenes_with_recorded_start: weakref.WeakSet[Scene] = weakref.WeakSet()

    @property
    def opened_save_namespaces(self) -> Mapping[str, SaveManager]:
        """Every save store ``inner`` opened so far, by namespace."""
        return self.inner.opened_save_namespaces

    @property
    def captures_scene_starts(self) -> bool:
        """True while recording (the frames hold the starts); once closed, ``inner``'s."""
        return not self._recorder.is_closed or self.inner.captures_scene_starts

    @property
    def stop_requested(self) -> bool:
        """Whether ``inner`` wants the run to end."""
        return self.inner.stop_requested

    @property
    def lifecycle(self) -> SourcesLifecycle:
        """``inner``'s: recording adds no state of its own to start, stop or apply again."""
        return self.inner.lifecycle

    def pump_events(self) -> list[pygame.event.Event]:
        """Return ``inner``'s next batch, recorded exactly as returned.

        Returns:
            The batch, in queue order.

        """
        raw_events = self.inner.pump_events()
        if self._recorder.is_closed:
            return raw_events
        # Waiting for this pump's batch (GameEngine._pump_events takes them after it): the
        # frame records them, so a playback starting on this frame delivers them too
        self._frame_redelivered_events.extend(
            event_to_record(event=event, origin=origin)
            for event, origin in pending_redelivered_events()
        )
        if self._replayed is None:
            # Live inner doors: origins come from the internal-post tracker
            self._recorder.record_event_batch(raw_events=raw_events)
        else:
            # A replay's merge already knows them (its pump consumed the tracker's posts)
            self._recorder.record_event_batch(
                raw_events=raw_events, origins=self._replayed.last_batch_origins()
            )
        return raw_events

    def frame_seconds(self, *, measured: float) -> float:
        """Return ``inner``'s frame time for logic.

        Returns:
            Seconds.

        """
        return self.inner.frame_seconds(measured=measured)

    def performance_frame_seconds(self, *, measured: float, frame_seconds: float) -> float:
        """Return ``inner``'s frame time for FPS events and the performance statistics.

        Returns:
            Seconds.

        """
        return self.inner.performance_frame_seconds(measured=measured, frame_seconds=frame_seconds)

    def paced_frame_seconds(self) -> float | None:
        """Return how ``inner`` paces the frame starting now (not recorded: it changes no input).

        Returns:
            Seconds, or None for the target FPS.

        """
        return self.inner.paced_frame_seconds()

    def hold_frame(self) -> bool:
        """Return whether ``inner`` holds the frame (not recorded: a held frame never runs).

        Returns:
            True to run no frame now.

        """
        return self.inner.hold_frame()

    @property
    def presents_frames(self) -> bool:
        """Whether ``inner`` presents the frames as they run."""
        return self.inner.presents_frames

    @property
    def draws_overlay(self) -> bool:
        """Whether ``inner`` draws an overlay of its own."""
        return self.inner.draws_overlay

    def draw_under_overlays(self, *, surface: pygame.Surface) -> None:
        """Let ``inner`` draw what sits under the debug overlay (never recorded)."""
        self.inner.draw_under_overlays(surface=surface)

    def draw_overlay(self, *, surface: pygame.Surface) -> None:
        """Let ``inner`` draw its overlay (never recorded: it is drawn on the presented frame)."""
        self.inner.draw_overlay(surface=surface)

    def input_snapshot(self) -> InputSnapshot:
        """Return ``inner``'s polled input, remembered for this frame's ``input_changes``.

        Returns:
            The snapshot.

        """
        snapshot = self.inner.input_snapshot()
        self._frame_snapshot = snapshot
        return snapshot

    def devices(self) -> DeviceRegistry:
        """Return ``inner``'s device registry (its answers are taken at ``end_frame``).

        Returns:
            The registry.

        """
        return self.inner.devices()

    def saves(self, *, namespace: str) -> SaveManager:
        """Return ``inner``'s store, snapshotted first if recording has not seen it yet.

        Args:
            namespace: The game's app name.

        Returns:
            The store.

        """
        store = self.inner.saves(namespace=namespace)
        # Over a replay, the frame's recorded saves_opened is copied at end_frame instead
        if (
            self._replayed is None
            and not self._recorder.is_closed
            and namespace not in self._recorded_save_namespaces
        ):
            self._recorded_save_namespaces.add(namespace)
            self._frame_saves_opened[namespace] = save_namespace_snapshot(saves=store)
        return store

    def wall_clock_time(self) -> datetime:
        """Return the recording's start time plus the frame clock: what its replay serves.

        A replay's wall clock is the header's ``recorded_at`` plus its frame clock
        (glitchygames/replay/driver.py, rule 9), so a recorded run reads the same, and game
        code that reads the wall clock (a save's timestamp shown on screen) replays exactly.
        The frame clock sums the frames' real times, so this stays close to the real time. A
        header without ``recorded_at`` (a recorder made outside the engine) reads ``inner``'s.

        Returns:
            Timezone-aware time.

        """
        if self._recorded_at is None:
            return self.inner.wall_clock_time()
        return self._recorded_at + timedelta(seconds=frame_clock_seconds())

    def control_events_for_frame(self, *, frame_number: int) -> list[ControlEvent]:
        """Return the control events ``inner`` schedules for ``frame_number``.

        Returns:
            The control events.

        """
        return self.inner.control_events_for_frame(frame_number=frame_number)

    def end_frame(  # ruff: ignore[too-many-arguments] - the EngineSources door's signature
        self,
        *,
        frame_number: int,
        dt: float,
        scene: Scene | None,
        control_events: list[ControlEvent],
        processing_seconds: float | None = None,
        audio_frame: AudioFrameAccount | None = None,
    ) -> None:
        """Write the frame with everything that passed through the doors, then end it inside.

        The device answers are taken before ``inner.end_frame``, which discards untaken ones.
        Over a replay, the saves and device fields are the replayed recording's frame's.
        """
        if not self._recorder.is_closed:
            if self._replayed is None:
                registry = self.inner.devices()
                devices_opened = [
                    descriptor.to_json() for descriptor in registry.take_opened_descriptors()
                ]
                midi_ports_opened = [
                    descriptor.to_json() for descriptor in registry.take_opened_midi_ports()
                ]
                device_enumeration = [
                    answer.to_json() for answer in registry.take_enumeration_answers()
                ]
                saves_opened = self._frame_saves_opened
            else:
                # The frame being recorded is the replay's current one: both count from 0
                recorded_fields = self._replayed.recording.recorded_frame_fields(
                    frame_index=self._recorder.frame_count
                )
                devices_opened = recorded_fields.get(DEVICES_OPENED_FIELD, [])
                midi_ports_opened = recorded_fields.get(MIDI_PORTS_OPENED_FIELD, [])
                device_enumeration = recorded_fields.get(DEVICE_ENUMERATION_FIELD, [])
                saves_opened = recorded_fields.get(SAVES_OPENED_FIELD, {})
            scene_start = self._unrecorded_scene_start(scene=scene)
            input_changes: dict[str, Any] = {}
            if self._frame_snapshot is not None:
                input_changes = snapshot_changes(
                    previous=self._recorded_snapshot, current=self._frame_snapshot
                )
                self._recorded_snapshot = self._frame_snapshot
            self._recorder.record_frame(
                dt=dt,
                scene=scene,
                input_changes=input_changes,
                control_events=[control_event.to_json() for control_event in control_events],
                devices_opened=devices_opened,
                midi_ports_opened=midi_ports_opened,
                saves_opened=saves_opened,
                device_enumeration=device_enumeration,
                scene_start=None if scene_start is None else scene_start.to_json(),
                redelivered_events=self._frame_redelivered_events,
                # This run's own measurement, over a replay too (a rebaseline's NEW holds the
                # current code's times in front of OLD's)
                processing_seconds=processing_seconds,
                audio_frame=audio_frame,
                previous_histories=(
                    None
                    if self._replayed is None
                    else self._replayed.recording.recorded_frame_histories(
                        frame_index=self._recorder.frame_count
                    )
                ),
            )
        self._frame_snapshot = None
        self._frame_saves_opened = {}
        self._frame_redelivered_events = []
        self.inner.end_frame(
            frame_number=frame_number,
            dt=dt,
            scene=scene,
            control_events=control_events,
            processing_seconds=processing_seconds,
            audio_frame=audio_frame,
        )

    def _unrecorded_scene_start(self, *, scene: Scene | None) -> SceneStart | None:
        """Return the start of the scene ending this frame, unless a frame already holds it.

        A start is complete once its first logic frame began (glitchygames/scene_start.py,
        rule 7: at the top of that frame), so the first frame that ends with it active and
        complete is its first logic frame: frame 0 for the scene set up before the first frame.
        Resuming it from the pause screen does not record it again. A scene that never runs a
        logic frame (set up and switched away from within one frame) is never written. Nor is
        the start of a scene that ends a frame while scoped doors are active (a playback
        scope's scene; see Playback scopes in the module docstring): the live session did not
        begin it.

        Args:
            scene: The active scene at the end of the frame.

        Returns:
            The start to write, or None (no scene, no capture, or already written).

        """
        if scene is None or scene in self._scenes_with_recorded_start:
            return None
        # Scoped doors serve this frame (a playback scope): its scene is not the session's
        if has_scoped_sources():
            return None
        # None while scene starts are not captured (live play)
        start_capture = scene.scene_start_capture
        if (
            start_capture is None
            or start_capture.start is None
            or start_capture.start.first_logic_frame is None
        ):
            return None
        self._scenes_with_recorded_start.add(scene)
        return start_capture.start
