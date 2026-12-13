"""Voice recognition event handling for glitchygames.

This module provides voice recognition capabilities for the glitchygames engine,
allowing users to control the application through voice commands.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from collections.abc import Callable

from glitchygames import clock
from glitchygames.checks import required
from glitchygames.events import ResourceManager
from glitchygames.events.voice_backends import get_microphone_backend

# How long ``stop_listening`` waits for the listening thread to end before it logs "did not stop
# cleanly" and goes on (a game's quit must not hang on a microphone read). Named and sized as
# ai_link.STOP_JOIN_SECONDS is: the product keeps it short; tests patch it to a hang backstop, as
# a thread slow under load would otherwise fail a test through that warning, a wall-clock deadline
STOP_JOIN_SECONDS = 2.0

# Centralized logger for voice recognition
LOG: logging.Logger = logging.getLogger('glitchygames.events.voice')
LOG.addHandler(logging.NullHandler())

# Try to import speech recognition, but don't fail if it's not available
try:
    import speech_recognition as sr

    SPEECH_RECOGNITION_AVAILABLE = True
except ImportError:  # pragma: no cover - speech_recognition is an optional package
    sr = None
    SPEECH_RECOGNITION_AVAILABLE = False  # pyright: ignore[reportConstantRedefinition]


def _open_and_close_once(*, microphone: object) -> None:
    """Open a probe microphone and close it again; an error while closing is only logged.

    Args:
        microphone: A microphone backend instance (a context manager, or not).

    """
    enter = getattr(microphone, '__enter__', None)
    exit_cm = getattr(microphone, '__exit__', None)
    if callable(enter):
        try:
            enter()
        finally:
            try:
                if callable(exit_cm):
                    exit_cm(None, None, None)
            except OSError, RuntimeError:
                LOG.debug('Voice backend cleanup raised error during probe', exc_info=True)


class VoiceEventManager(ResourceManager):
    """Manages voice recognition and command processing."""

    class VoiceEventProxy(ResourceManager):
        """Proxy for voice manager operations (consistency with other managers)."""

        # A proxy belongs to its manager: each construction is a new one (ResourceManager)
        SHARES_INSTANCE: ClassVar[bool] = False

        log: ClassVar[logging.Logger] = LOG

        def __init__(self, game: VoiceEventManager) -> None:
            """Initialize the voice event proxy with a voice event manager."""
            super().__init__(game)
            self.game = game
            self.proxies = [self.game]

        def start_listening(self) -> None:
            """Delegate start_listening to the voice event manager."""
            self.game.start_listening()

        def stop_listening(self) -> None:
            """Delegate stop_listening to the voice event manager."""
            self.game.stop_listening()

        def register_command(self, phrase: str, callback: Callable[[], None]) -> None:
            """Delegate register_command to the voice event manager."""
            self.game.register_command(phrase, callback)

    def __init__(
        self,
        logger: logging.Logger | None = None,
        *,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """Initialize the voice recognition manager.

        Args:
            logger: Optional logger instance. If None, creates a default logger.
            sleep: The listening loop's wait before trying again after an error (tests pass
                one that does not wait); None is glitchygames/clock.py's raw sleep, looked up
                on every wait.

        """
        super().__init__(game=self)
        self._sleep = sleep
        self.log = logger or logging.getLogger(__name__)  # type: ignore[misc] # ty: ignore[invalid-attribute-access]  # instance override of ClassVar is intentional
        self.is_listening = False
        self.listen_thread = None
        self.commands: dict[str, Callable[[], None]] = {}
        self.stop_listening_event = threading.Event()
        # Provide a proxy for API symmetry with other event managers
        self.proxies = [VoiceEventManager.VoiceEventProxy(game=self)]

        # Initialize speech recognition components if available.
        # The explicit `sr is not None` check lets type checkers prove `sr` is the
        # module here; SPEECH_RECOGNITION_AVAILABLE alone cannot narrow `sr`.
        if SPEECH_RECOGNITION_AVAILABLE and sr is not None:
            self.recognizer: Any = sr.Recognizer()
            self.microphone: Any = None
            # Select a backend microphone class
            mic_cls = get_microphone_backend()
            if mic_cls is not None:
                self.microphone = self._probe_microphone_backend(mic_cls)
            if self.microphone is None:
                # Last resort: try built-in sr.Microphone init
                self._setup_microphone()
        else:
            self.recognizer = None
            self.microphone = None
            # The speech package is optional: without it voice commands are simply off
            self.log.info('Speech recognition not available - voice commands disabled')

        # Register default commands
        self._register_default_commands()

    def _probe_microphone_backend(self, mic_cls: type) -> object | None:
        """Probe a microphone backend by opening/closing once and return an instance.

        Args:
            mic_cls: The microphone backend class to probe.

        Returns:
            A microphone instance if probing succeeded, or None on failure.

        """
        backend_name = getattr(mic_cls, '__name__', str(mic_cls))
        try:
            _open_and_close_once(microphone=mic_cls())
            microphone = mic_cls()
        except OSError, RuntimeError:
            self.log.exception('Voice backend probe failed for %s', backend_name)
            return None
        except Exception:
            # Catch-all to prevent unexpected backend errors from crashing initialization
            self.log.exception('Unexpected error while probing voice backend %s', backend_name)
            return None
        self.log.info('Voice backend selected: %s', backend_name)
        return microphone

    def _setup_microphone(self) -> None:
        """Set up the microphone for voice recognition."""
        if not SPEECH_RECOGNITION_AVAILABLE or sr is None:
            self.microphone = None
            return

        try:
            self.microphone = sr.Microphone()
            self.log.info('Microphone initialized successfully')
        except OSError, AttributeError:
            # Optional hardware: voice input stays off
            self.log.warning('Failed to initialize microphone')
            self.microphone = None

    def _register_default_commands(self) -> None:
        """Register default voice commands."""
        # This will be populated by the scene that uses this manager

    def register_command(self, phrase: str, callback: Callable[[], None]) -> None:
        """Register a voice command.

        Args:
            phrase: The phrase to listen for (case-insensitive)
            callback: Function to call when the phrase is detected

        """
        self.commands[phrase.lower()] = callback
        self.log.info("Registered voice command: '%s'", phrase)

    def start_listening(self) -> None:
        """Start listening for voice commands in a separate thread."""
        if not SPEECH_RECOGNITION_AVAILABLE:
            self.log.warning('Cannot start listening: speech recognition not available')
            return

        if self.is_listening:
            self.log.warning('Voice recognition is already listening')
            return

        if not self.microphone:
            self.log.error('Cannot start listening: microphone not available')
            return

        self.is_listening = True
        self.stop_listening_event.clear()
        self.listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.listen_thread.start()
        self.log.info('Voice recognition started')

    def stop_listening(self) -> None:
        """Stop listening for voice commands."""
        if not self.is_listening:
            return

        self.is_listening = False
        self.stop_listening_event.set()

        if self.listen_thread and self.listen_thread.is_alive():
            self.listen_thread.join(timeout=STOP_JOIN_SECONDS)
            # Force cleanup if thread is still alive
            if self.listen_thread.is_alive():
                self.log.warning('Voice recognition thread did not stop cleanly')

        self.log.info('Voice recognition stopped')

    def _listen_loop(self) -> None:
        """Run the main listening loop in a separate thread."""
        # `sr is None` is checked too so the `except sr.*Error` clauses below can
        # never evaluate an attribute on None.
        if not SPEECH_RECOGNITION_AVAILABLE or sr is None:
            self.log.error('Cannot start listen loop: speech recognition not available')
            return

        if self.microphone is None:
            self.log.error('Cannot start listen loop: microphone not available')
            return

        # Open microphone once and keep it open for the duration
        with self.microphone as source:
            # Adjust for ambient noise once at the start
            self.recognizer.adjust_for_ambient_noise(source, duration=1)
            self.log.info('Microphone calibrated for ambient noise')

            while self.is_listening and not self.stop_listening_event.is_set():
                try:
                    self._listen_and_process_once(source=source)
                except sr.WaitTimeoutError:
                    # Timeout is normal, continue listening
                    continue
                except OSError:
                    self.log.error('Error in voice recognition loop')  # ruff: ignore[error-instead-of-exception]
                    self._wait(seconds=1)

    def _wait(self, *, seconds: float) -> None:
        """Wait before listening again: the sleep given, else the raw sleep looked up now.

        Args:
            seconds: How long.

        """
        (clock.raw_sleep if self._sleep is None else self._sleep)(seconds)

    def _listen_and_process_once(self, *, source: object) -> None:
        """Listen for one phrase, recognize it and run its command.

        Args:
            source: The open microphone.

        """
        speech_recognition = required(sr, what='the speech_recognition package')
        # Listen for audio with timeout
        self.log.debug('Listening for voice input...')
        audio = self.recognizer.listen(source, timeout=1, phrase_time_limit=10)

        # Recognize speech
        try:
            text = self.recognizer.recognize_google(audio).lower()
        except speech_recognition.UnknownValueError:
            # Speech was unintelligible, continue listening
            self.log.debug('Could not understand audio')
            return
        except speech_recognition.RequestError:
            self.log.error('Speech recognition service error')  # ruff: ignore[error-instead-of-exception]
            # Wait a bit before trying again
            self._wait(seconds=2)
            return
        self.log.info("Recognized speech: '%s'", text)
        self._process_command(text)

    def _process_command(self, text: str) -> None:
        """Process a recognized voice command.

        Args:
            text: The recognized text (already lowercased)

        """
        # Check for exact matches first
        if text in self.commands:
            self.log.info("Executing voice command: '%s'", text)
            try:
                self.commands[text]()
            except Exception:  # Arbitrary user callbacks can raise anything
                self.log.exception("Error executing voice command '%s'", text)
            return

        # Check for partial matches (commands that contain the text)
        for command_phrase, callback in self.commands.items():
            if command_phrase in text:
                self.log.info(
                    "Executing partial match voice command: '%s' from '%s'",
                    command_phrase,
                    text,
                )
                try:
                    callback()
                except Exception:  # Arbitrary user callbacks can raise anything
                    self.log.exception("Error executing voice command '%s'", command_phrase)
                return

        self.log.debug("No voice command found for: '%s'", text)

    def is_available(self) -> bool:
        """Check if voice recognition is available.

        Returns:
            True if speech_recognition and a microphone are available

        """
        return SPEECH_RECOGNITION_AVAILABLE and self.microphone is not None

    def has_microphone(self) -> bool:
        """Check if a microphone device is available/initialized.

        Returns:
            bool: True if has microphone, False otherwise.

        """
        return self.microphone is not None

    def get_available_commands(self) -> list[str]:
        """Get list of available voice commands.

        Returns:
            List of registered command phrases

        """
        return list(self.commands.keys())
