"""Tests for voice recognition and event handling functionality."""

import contextlib
import logging
import threading

import pytest

from glitchygames.checks import MissingValueError
from glitchygames.events import voice
from glitchygames.events.voice import VoiceEventManager


@pytest.fixture
def voice_logger(mocker):
    """Provide a mock logger to inject into VoiceEventManager.

    Inject this rather than patching 'glitchygames.events.voice.logging.getLogger':
    that path is the global logging.getLogger, and replacing it breaks pytest's own
    logging for every later test.

    Returns:
        Mock: A mock constrained to the logging.Logger interface.

    """
    return mocker.Mock(spec=logging.Logger)


TIMEOUT_2_SECONDS = 2
# Only a hang backstop for the listening thread's own signals (it started, it was told to stop):
# a wait that ran out would be a wall-clock deadline failing as a wrong result under load
HANG_BACKSTOP_SECONDS = 60


@pytest.fixture(autouse=True)
def stop_waits_as_a_hang_backstop(monkeypatch):
    """Make every stop_listening here wait for its thread, bounded only as a hang.

    The product's STOP_JOIN_SECONDS (2 s) keeps a game's quit quick; in a test, a stop that gave
    up after it would log "did not stop cleanly" and fail the test as an undeclared warning under
    load: a wall-clock deadline failing as a wrong result. A test of the giving up patches it.
    """
    monkeypatch.setattr(voice, 'STOP_JOIN_SECONDS', HANG_BACKSTOP_SECONDS)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


class TestVoiceEventProxy:
    """Test VoiceEventProxy delegation methods."""

    def test_proxy_start_listening_delegates(self, mocker):
        """Test that VoiceEventProxy.start_listening delegates to the manager."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        proxy = manager.proxies[0]

        mock_start = mocker.patch.object(manager, 'start_listening')
        proxy.start_listening()
        mock_start.assert_called_once()

    def test_proxy_stop_listening_delegates(self, mocker):
        """Test that VoiceEventProxy.stop_listening delegates to the manager."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        proxy = manager.proxies[0]

        mock_stop = mocker.patch.object(manager, 'stop_listening')
        proxy.stop_listening()
        mock_stop.assert_called_once()

    def test_proxy_register_command_delegates(self, mocker):
        """Test that VoiceEventProxy.register_command delegates to the manager."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        proxy = manager.proxies[0]

        callback = mocker.Mock()
        mock_register = mocker.patch.object(manager, 'register_command')
        proxy.register_command('test', callback)
        mock_register.assert_called_once_with('test', callback)

    def test_proxy_has_game_reference(self, mocker):
        """Test that VoiceEventProxy stores reference to the manager."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        proxy = manager.proxies[0]

        assert proxy.game is manager

    def test_proxy_proxies_list_contains_game(self, mocker):
        """Test that VoiceEventProxy.proxies contains the game reference."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        proxy = manager.proxies[0]

        assert manager in proxy.proxies


class TestProbeMicrophoneBackend:
    """Test _probe_microphone_backend edge cases."""

    def test_probe_success_with_context_manager(self, mocker):
        """Test probing a backend that supports __enter__/__exit__."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()

        # Create a mock backend class that supports context manager protocol
        mock_mic_cls = mocker.Mock()
        mock_probe_instance = mocker.Mock()
        mock_probe_instance.__enter__ = mocker.Mock(return_value=mock_probe_instance)
        mock_probe_instance.__exit__ = mocker.Mock(return_value=False)
        mock_final_instance = mocker.Mock()
        mock_mic_cls.side_effect = [mock_probe_instance, mock_final_instance]

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(type(manager), 'log')

        result = manager._probe_microphone_backend(mock_mic_cls)

        assert result is mock_final_instance

    def test_probe_oserror_returns_none(self, mocker):
        """Test probing a backend that raises OSError."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)

        mock_mic_cls = mocker.Mock(side_effect=OSError('no audio device'))
        mock_mic_cls.__name__ = 'FakeBackend'

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(type(manager), 'log')

        result = manager._probe_microphone_backend(mock_mic_cls)

        assert result is None

    def test_probe_exit_oserror_is_suppressed(self, mocker):
        """Test that OSError during __exit__ cleanup is suppressed."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)

        mock_probe_instance = mocker.Mock()
        mock_probe_instance.__enter__ = mocker.Mock(return_value=mock_probe_instance)
        mock_probe_instance.__exit__ = mocker.Mock(side_effect=OSError('cleanup failed'))

        mock_final_instance = mocker.Mock()

        mock_mic_cls = mocker.Mock()
        mock_mic_cls.side_effect = [mock_probe_instance, mock_final_instance]
        mock_mic_cls.__name__ = 'TestBackend'

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(type(manager), 'log')

        result = manager._probe_microphone_backend(mock_mic_cls)

        assert result is mock_final_instance

    def test_probe_without_context_manager(self, mocker):
        """Test probing a backend that does not support __enter__/__exit__."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)

        # Instance without __enter__ or __exit__
        mock_probe_instance = mocker.Mock(spec=[])
        mock_final_instance = mocker.Mock()

        mock_mic_cls = mocker.Mock()
        mock_mic_cls.side_effect = [mock_probe_instance, mock_final_instance]
        mock_mic_cls.__name__ = 'SimpleBackend'

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(type(manager), 'log')

        result = manager._probe_microphone_backend(mock_mic_cls)

        assert result is mock_final_instance

    def test_probe_logs_selected_backend_name(self, mocker):
        """Test probing logs the selected backend name on success."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)

        mock_probe_instance = mocker.Mock(spec=[])
        mock_final_instance = mocker.Mock()

        mock_mic_cls = mocker.Mock()
        mock_mic_cls.side_effect = [mock_probe_instance, mock_final_instance]
        mock_mic_cls.__name__ = 'CustomBackend'

        manager = VoiceEventManager.__new__(VoiceEventManager)
        log = mocker.patch.object(type(manager), 'log')

        manager._probe_microphone_backend(mock_mic_cls)

        log.info.assert_called_once()
        # Log uses %s format: ("Voice backend selected: %s", backend_name)
        format_args = log.info.call_args[0]
        assert 'Voice backend selected' in format_args[0]
        assert format_args[1] == 'CustomBackend'

    def test_probe_oserror_logs_exception_with_backend_name(self, mocker):
        """Test probing logs exception with backend name on failure."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)

        mock_mic_cls = mocker.Mock(side_effect=OSError('device error'))
        mock_mic_cls.__name__ = 'FailingBackend'

        manager = VoiceEventManager.__new__(VoiceEventManager)
        log = mocker.patch.object(type(manager), 'log')

        manager._probe_microphone_backend(mock_mic_cls)

        log.exception.assert_called_once()
        # Log uses %s format: ("Voice backend probe failed for %s", backend_name)
        format_args = log.exception.call_args[0]
        assert 'Voice backend probe failed' in format_args[0]
        assert format_args[1] == 'FailingBackend'

    def test_probe_unexpected_error_returns_none_and_logs(self, mocker):
        """A backend failing with an unexpected error type is logged and not selected."""
        mock_mic_cls = mocker.Mock(side_effect=ValueError('bad sample rate'))
        mock_mic_cls.__name__ = 'OddBackend'
        manager = VoiceEventManager.__new__(VoiceEventManager)
        voice_logger = mocker.patch.object(VoiceEventManager, 'log')

        result = manager._probe_microphone_backend(mock_mic_cls)

        assert result is None
        voice_logger.exception.assert_called_once_with(
            'Unexpected error while probing voice backend %s', 'OddBackend'
        )

    def test_probe_backend_with_enter_but_no_exit(self, mocker):
        """A backend that can be entered but has no __exit__ is still opened and selected."""

        class EnterOnlyMicrophone:
            """A microphone with __enter__ only."""

            entered_count = 0

            def __enter__(self):
                """Count the open.

                Returns:
                    EnterOnlyMicrophone: This microphone.

                """
                EnterOnlyMicrophone.entered_count += 1
                return self

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(VoiceEventManager, 'log')

        result = manager._probe_microphone_backend(EnterOnlyMicrophone)

        assert isinstance(result, EnterOnlyMicrophone)
        assert EnterOnlyMicrophone.entered_count == 1


class TestSetupMicrophone:
    """Test _setup_microphone edge cases."""

    def test_setup_microphone_oserror(self, mocker):
        """Test _setup_microphone handles OSError gracefully."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Microphone.side_effect = OSError('No audio device')

        manager = VoiceEventManager.__new__(VoiceEventManager)
        log = mocker.patch.object(type(manager), 'log')

        manager._setup_microphone()

        assert manager.microphone is None
        log.warning.assert_called_once()

    def test_setup_microphone_not_available(self, mocker):
        """Test _setup_microphone when speech recognition is not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)

        manager = VoiceEventManager.__new__(VoiceEventManager)
        mocker.patch.object(type(manager), 'log')

        manager._setup_microphone()

        assert manager.microphone is None

    def test_setup_microphone_attribute_error(self, mocker):
        """Test _setup_microphone handles AttributeError gracefully."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Microphone.side_effect = AttributeError('missing attribute')

        manager = VoiceEventManager.__new__(VoiceEventManager)
        log = mocker.patch.object(type(manager), 'log')

        manager._setup_microphone()

        assert manager.microphone is None
        log.warning.assert_called_once()

    def test_setup_microphone_success(self, mocker):
        """Test _setup_microphone succeeds when microphone initializes properly."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone

        manager = VoiceEventManager.__new__(VoiceEventManager)
        log = mocker.patch.object(type(manager), 'log')

        manager._setup_microphone()

        assert manager.microphone is mock_microphone
        log.info.assert_called_once()


class TestListenLoop:
    """Test _listen_loop edge cases and speech recognition paths."""

    @pytest.mark.expected_log(
        'ERROR',
        'glitchygames.events.voice',
        'Cannot start listen loop: speech recognition not available',
    )
    def test_listen_loop_no_speech_recognition(self, mocker):
        """Test _listen_loop exits immediately when speech recognition unavailable."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        # Should exit immediately without error
        manager._listen_loop()

    def test_listening_for_a_phrase_without_speech_recognition_raises_a_named_error(self, mocker):
        """_listen_and_process_once needs the package; _listen_loop checks it before calling."""
        mocker.patch('glitchygames.events.voice.sr', new=None)
        manager = VoiceEventManager()

        with pytest.raises(MissingValueError, match=r'^the speech_recognition package is missing$'):
            manager._listen_and_process_once(source=object())

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.events.voice', 'Cannot start listen loop: microphone not available'
    )
    def test_listen_loop_no_microphone(self, mocker):
        """Test _listen_loop exits when microphone is None."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        manager.microphone = None

        # Should exit immediately without error
        manager._listen_loop()

    def test_listen_loop_recognizes_speech_and_processes_command(self, mocker):
        """Test _listen_loop recognizes speech and calls _process_command."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        # Set up real exception classes before creating manager
        mock_sr.UnknownValueError = type('UnknownValueError', (Exception,), {})
        mock_sr.RequestError = type('RequestError', (Exception,), {})
        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        manager = VoiceEventManager()
        # Ensure the manager has a valid microphone and recognizer for the loop
        manager.microphone = mock_microphone
        manager.recognizer = mock_recognizer
        manager.is_listening = True
        mock_process_command = mocker.patch.object(manager, '_process_command')

        mock_audio = mocker.Mock()
        mock_recognizer.recognize_google.return_value = 'Hello World'

        # After one iteration, stop listening
        call_count = [0]

        def stop_after_first(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] > 1:
                manager.is_listening = False
            return mock_audio

        mock_recognizer.listen.side_effect = stop_after_first

        manager._listen_loop()

        mock_process_command.assert_called_with('hello world')

    def test_listen_loop_handles_unknown_value_error(self, mocker):
        """Test _listen_loop handles UnknownValueError from recognizer."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        mock_sr.UnknownValueError = type('UnknownValueError', (Exception,), {})
        mock_sr.RequestError = type('RequestError', (Exception,), {})
        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        manager = VoiceEventManager()
        # The loop runs only while listening (start_listening sets this before the thread starts)
        manager.is_listening = True
        mock_audio = mocker.Mock()
        mock_recognizer.recognize_google.side_effect = mock_sr.UnknownValueError()
        command_callback = mocker.Mock()
        manager.register_command('jump', command_callback)

        call_count = [0]

        def stop_after_first(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] > 1:
                manager.is_listening = False
            return mock_audio

        mock_recognizer.listen.side_effect = stop_after_first

        # Should not raise: unintelligible speech is skipped and the loop keeps listening
        manager._listen_loop()

        assert call_count[0] == 2
        assert mock_recognizer.recognize_google.call_count == 2
        command_callback.assert_not_called()

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.events.voice', 'Speech recognition service error', count=2
    )
    def test_listen_loop_handles_request_error(self, mocker):
        """Test _listen_loop handles RequestError and waits before retrying."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        mock_sr.UnknownValueError = type('UnknownValueError', (Exception,), {})
        mock_sr.RequestError = type('RequestError', (Exception,), {})
        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        mock_sleep = mocker.Mock()
        manager = VoiceEventManager(sleep=mock_sleep)
        # Ensure manager has microphone and recognizer set for the loop
        manager.microphone = mock_microphone
        manager.recognizer = mock_recognizer
        manager.is_listening = True
        mock_audio = mocker.Mock()
        mock_recognizer.recognize_google.side_effect = mock_sr.RequestError('service unavailable')

        call_count = [0]

        def stop_after_first(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] > 1:
                manager.is_listening = False
            return mock_audio

        mock_recognizer.listen.side_effect = stop_after_first

        manager._listen_loop()

        mock_sleep.assert_called_with(2)

    def test_listen_loop_handles_wait_timeout_error(self, mocker):
        """Test _listen_loop handles WaitTimeoutError by continuing."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        mock_sr.UnknownValueError = type('UnknownValueError', (Exception,), {})
        mock_sr.RequestError = type('RequestError', (Exception,), {})
        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        manager = VoiceEventManager()
        # The loop runs only while listening (start_listening sets this before the thread starts)
        manager.is_listening = True

        call_count = [0]

        def timeout_then_stop(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] > 1:
                manager.is_listening = False
                raise mock_sr.WaitTimeoutError
            raise mock_sr.WaitTimeoutError

        mock_recognizer.listen.side_effect = timeout_then_stop

        # Should not raise: a timeout just listens again
        manager._listen_loop()

        assert call_count[0] == 2
        mock_recognizer.recognize_google.assert_not_called()

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.events.voice', 'Error in voice recognition loop', count=2
    )
    def test_listen_loop_handles_oserror(self, mocker):
        """Test _listen_loop handles OSError and sleeps before retrying."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        mock_sr.UnknownValueError = type('UnknownValueError', (Exception,), {})
        mock_sr.RequestError = type('RequestError', (Exception,), {})
        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        mock_sleep = mocker.Mock()
        manager = VoiceEventManager(sleep=mock_sleep)
        # Ensure manager has microphone and recognizer set for the loop
        manager.microphone = mock_microphone
        manager.recognizer = mock_recognizer
        manager.is_listening = True

        call_count = [0]

        def oserror_then_stop(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] > 1:
                manager.is_listening = False
            msg = 'device error'
            raise OSError(msg)

        mock_recognizer.listen.side_effect = oserror_then_stop

        manager._listen_loop()

        mock_sleep.assert_called_with(1)

    def test_listen_loop_stops_when_stop_event_set(self, mocker):
        """Test _listen_loop stops when stop_listening_event is set."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')

        mock_sr.WaitTimeoutError = type('WaitTimeoutError', (Exception,), {})

        mock_recognizer = mocker.Mock()
        mock_sr.Recognizer.return_value = mock_recognizer

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone
        mock_microphone.__enter__ = mocker.Mock(return_value=mock_microphone)
        mock_microphone.__exit__ = mocker.Mock(return_value=False)

        manager = VoiceEventManager()
        manager.stop_listening_event.set()

        # Loop should exit immediately since stop event is set
        manager._listen_loop()


class TestStartStopListening:
    """Test start_listening and stop_listening edge cases."""

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.events.voice', 'Voice recognition is already listening'
    )
    def test_start_listening_already_listening(self, mocker):
        """Test start_listening when already listening logs warning."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()

        mock_mic_cls = mocker.Mock()
        mock_mic_cls.return_value = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=mock_mic_cls)

        manager = VoiceEventManager()
        manager.is_listening = True

        manager.start_listening()

        # Should not have created a thread
        assert manager.listen_thread is None

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.events.voice', 'Cannot start listening: microphone not available'
    )
    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.events.voice', 'Failed to initialize microphone'
    )
    def test_start_listening_no_microphone(self, mocker):
        """Test start_listening logs error when microphone not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_sr.Microphone.side_effect = OSError('no mic')

        manager = VoiceEventManager()
        manager.microphone = None

        manager.start_listening()

        assert manager.is_listening is False

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.events.voice',
        'Cannot start listening: speech recognition not available',
    )
    def test_start_listening_no_speech_recognition(self, mocker):
        """Test start_listening warns when speech recognition unavailable."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)

        manager = VoiceEventManager()

        manager.start_listening()

        assert manager.is_listening is False

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.events.voice', 'Voice recognition thread did not stop cleanly'
    )
    def test_stop_listening_thread_alive_after_join(self, mocker):
        """Test stop_listening warns when thread does not stop cleanly."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        manager.is_listening = True

        mock_thread = mocker.Mock()
        mock_thread.is_alive.return_value = True
        manager.listen_thread = mock_thread

        manager.stop_listening()

        assert manager.is_listening is False
        mock_thread.join.assert_called_once_with(timeout=voice.STOP_JOIN_SECONDS)

    def test_stop_listening_when_not_listening(self, mocker):
        """Test stop_listening returns early when not listening."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        manager.is_listening = False

        # Should return immediately without any error
        manager.stop_listening()
        assert manager.is_listening is False

    def test_stop_listening_thread_stops_cleanly(self, mocker):
        """Test stop_listening when thread is alive and stops cleanly within timeout."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        manager.is_listening = True

        mock_thread = mocker.Mock()
        # Thread is alive, so join will be called; then is_alive returns False (stopped cleanly)
        mock_thread.is_alive.side_effect = [True, False]
        manager.listen_thread = mock_thread

        manager.stop_listening()

        assert manager.is_listening is False
        mock_thread.join.assert_called_once_with(timeout=voice.STOP_JOIN_SECONDS)

    def test_stop_listening_waits_for_a_thread_that_is_slow_to_end(self, mocker):
        """A thread still ending when the stop is asked is waited for: no warning, no early return.

        The thread is held on an Event the join's own start releases, so it is alive when the join
        begins and ends during it, however long that takes: ordered by the thread's end, not by a
        sleep. (Outlasting the product's 2 s would need a real 2 s wait; the fixture's backstop
        stands in for "longer than the product's wait" by being the wait itself.)
        """
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        manager.is_listening = True
        held = threading.Event()
        thread = threading.Thread(target=held.wait)
        thread.start()
        manager.listen_thread = thread
        real_join = thread.join

        def release_then_join(timeout=None):
            held.set()
            real_join(timeout=timeout)

        mocker.patch.object(thread, 'join', side_effect=release_then_join)

        manager.stop_listening()

        assert not thread.is_alive()
        assert voice.STOP_JOIN_SECONDS == HANG_BACKSTOP_SECONDS

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.events.voice', 'Voice recognition thread did not stop cleanly'
    )
    def test_a_stop_whose_wait_ran_out_warns_and_leaves_the_thread_to_end(
        self, mocker, monkeypatch
    ):
        """With the wait spent (0 s), a thread still running is warned about, then ends itself."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        monkeypatch.setattr(voice, 'STOP_JOIN_SECONDS', 0)
        manager = VoiceEventManager()
        manager.is_listening = True
        held = threading.Event()
        thread = threading.Thread(target=held.wait)
        thread.start()
        manager.listen_thread = thread

        manager.stop_listening()

        assert thread.is_alive()
        assert manager.is_listening is False
        held.set()
        thread.join(timeout=HANG_BACKSTOP_SECONDS)
        assert not thread.is_alive(), 'hung: the held thread never ended'

    def test_start_listening_runs_the_loop_in_a_thread_until_stopped(self, mocker):
        """start_listening starts a daemon thread running the loop; stop_listening ends it."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager()
        manager.microphone = mocker.Mock()
        loop_started = threading.Event()

        def wait_for_stop():
            loop_started.set()
            manager.stop_listening_event.wait(timeout=HANG_BACKSTOP_SECONDS)

        mocker.patch.object(manager, '_listen_loop', side_effect=wait_for_stop)

        manager.start_listening()
        listen_thread = manager.listen_thread
        try:
            assert loop_started.wait(timeout=HANG_BACKSTOP_SECONDS), 'hung: the loop never started'
            assert manager.is_listening is True
            assert listen_thread is not None
            assert listen_thread.daemon is True
            assert listen_thread.is_alive()
        finally:
            manager.stop_listening()

        assert manager.is_listening is False
        assert manager.stop_listening_event.is_set()
        # stop_listening's own join is a hang backstop here (the autouse fixture); the thread's end
        # is what is asserted
        assert listen_thread is not None
        listen_thread.join(timeout=HANG_BACKSTOP_SECONDS)
        assert not listen_thread.is_alive(), 'hung: the listening thread never ended'

    def test_stop_listening_without_a_thread(self, mocker):
        """Stopping a manager marked listening but with no thread just clears the flag."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        manager.is_listening = True
        manager.listen_thread = None

        manager.stop_listening()

        assert manager.is_listening is False
        assert manager.stop_listening_event.is_set()


class TestHasMicrophone:
    """Test has_microphone method."""

    def test_has_microphone_true(self, mocker):
        """Test has_microphone returns True when microphone exists."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        manager.microphone = mocker.Mock()

        assert manager.has_microphone() is True

    def test_has_microphone_false(self, mocker):
        """Test has_microphone returns False when microphone is None."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        assert manager.has_microphone() is False


class TestIsAvailable:
    """Test is_available method."""

    def test_is_available_true_when_speech_and_microphone(self, mocker):
        """Test is_available returns True when both SR and mic are available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()

        assert manager.is_available() is True

    def test_is_available_false_when_no_speech_recognition(self, mocker):
        """Test is_available returns False when SR not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        assert manager.is_available() is False

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.events.voice', 'Failed to initialize microphone'
    )
    def test_is_available_false_when_no_microphone(self, mocker):
        """Test is_available returns False when microphone is None."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        mock_sr.Microphone.side_effect = OSError('no mic')

        manager = VoiceEventManager()

        assert manager.is_available() is False


class TestGetAvailableCommands:
    """Test get_available_commands method."""

    def test_get_available_commands_empty(self, mocker):
        """Test get_available_commands returns empty list when no commands registered."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        result = manager.get_available_commands()
        assert result == []

    def test_get_available_commands_with_registered_commands(self, mocker):
        """Test get_available_commands returns registered command phrases."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        manager.register_command('save', mocker.Mock())
        manager.register_command('undo', mocker.Mock())

        result = manager.get_available_commands()
        assert 'save' in result
        assert 'undo' in result
        assert len(result) == 2


class TestRegisterCommand:
    """Test register_command method."""

    def test_register_command_lowercases_phrase(self, mocker):
        """Test register_command stores the phrase in lowercase."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        manager.register_command('SAVE FILE', callback)

        assert 'save file' in manager.commands
        assert manager.commands['save file'] is callback

    def test_register_command_overwrites_existing(self, mocker):
        """Test register_command overwrites existing command with same phrase."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        first_callback = mocker.Mock()
        second_callback = mocker.Mock()

        manager.register_command('undo', first_callback)
        manager.register_command('undo', second_callback)

        assert manager.commands['undo'] is second_callback


class TestProcessCommandEdgeCases:
    """Test _process_command edge cases."""

    def test_exact_match_executes_callback(self, mocker):
        """Test _process_command executes exact match callback."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        manager.register_command('save', callback)
        manager._process_command('save')

        callback.assert_called_once()

    def test_exact_match_callback_error_is_logged(self, mocker, voice_logger):
        """Test _process_command logs exception when exact match callback raises."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)

        manager = VoiceEventManager(logger=voice_logger)
        callback = mocker.Mock(side_effect=RuntimeError('boom'))

        manager.register_command('crash', callback)
        manager._process_command('crash')

        callback.assert_called_once()
        voice_logger.exception.assert_called_once()

    def test_partial_match_executes_callback(self, mocker):
        """Test _process_command executes partial match callback."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        manager.register_command('save file', callback)

        # "please save file now" contains "save file" as a partial match
        manager._process_command('please save file now')

        callback.assert_called_once()

    def test_partial_match_callback_error(self, mocker, voice_logger):
        """Test _process_command handles errors in partial-match callbacks."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)

        manager = VoiceEventManager(logger=voice_logger)
        callback = mocker.Mock(side_effect=RuntimeError('boom'))

        manager.register_command('save file', callback)

        # "please save file now" contains "save file" as a partial match
        manager._process_command('please save file now')

        callback.assert_called_once()
        voice_logger.exception.assert_called_once()

    def test_no_match_logs_debug(self, mocker, voice_logger):
        """Test _process_command logs debug message when no match found."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)

        manager = VoiceEventManager(logger=voice_logger)
        manager.register_command('save', mocker.Mock())

        manager._process_command('completely different text')

        voice_logger.debug.assert_called()

    def test_exact_match_takes_priority_over_partial(self, mocker):
        """Test _process_command prefers exact match over partial match."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        exact_callback = mocker.Mock()
        partial_callback = mocker.Mock()

        manager.register_command('save', exact_callback)
        manager.register_command('sav', partial_callback)

        manager._process_command('save')

        exact_callback.assert_called_once()
        partial_callback.assert_not_called()


class TestVoiceEventManagerInitialization:
    """Test VoiceEventManager initialization paths."""

    def test_init_without_logger(self, mocker):
        """Test initialization without providing a logger uses default."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        assert manager.log is not None

    def test_init_with_custom_logger(self, mocker):
        """Test initialization with a custom logger."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        custom_logger = mocker.Mock()
        manager = VoiceEventManager(logger=custom_logger)

        assert manager.log is custom_logger

    def test_init_with_sr_available_and_backend(self, mocker):
        """Test initialization when speech recognition is available with a backend."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()

        mock_mic_cls = mocker.Mock()
        mock_probe_instance = mocker.Mock(spec=[])
        mock_final_instance = mocker.Mock()
        mock_mic_cls.side_effect = [mock_probe_instance, mock_final_instance]
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=mock_mic_cls)

        manager = VoiceEventManager()

        assert manager.microphone is mock_final_instance

    def test_init_with_sr_available_no_backend_fallback(self, mocker):
        """Test initialization falls back to sr.Microphone when no backend available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mock_microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mock_microphone

        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager()

        assert manager.microphone is mock_microphone

    def test_init_stop_listening_event_created(self, mocker):
        """Test initialization creates a threading Event for stop signaling."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        assert isinstance(manager.stop_listening_event, threading.Event)
        assert not manager.stop_listening_event.is_set()


class TestVoiceRecognitionManagerNegative:
    """Test VoiceRecognitionManager when speech recognition is NOT available."""

    def test_initialization_without_speech_recognition(self, mocker):
        """Test that VoiceRecognitionManager initializes gracefully without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        # Should initialize without errors
        assert manager is not None
        assert manager.recognizer is None
        assert manager.microphone is None
        assert not manager.is_available()
        assert not manager.is_listening

    def test_register_command_without_speech_recognition(self, mocker):
        """Test that commands can still be registered without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Should be able to register commands even without speech recognition
        manager.register_command('test command', callback)

        # Verify command was registered
        assert 'test command' in manager.commands
        assert manager.commands['test command'] == callback

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.events.voice',
        'Cannot start listening: speech recognition not available',
    )
    def test_start_listening_without_speech_recognition(self, mocker):
        """Test that start_listening fails gracefully without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        # Should not start listening without speech recognition
        manager.start_listening()
        assert not manager.is_listening

    def test_stop_listening_without_speech_recognition(self, mocker):
        """Test that stop_listening works without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        # Should be able to stop listening even if not started
        manager.stop_listening()
        assert not manager.is_listening

    def test_process_command_without_speech_recognition(self, mocker):
        """Test that process_command works without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register a command
        manager.register_command('test command', callback)

        # Should be able to process commands even without speech recognition
        manager._process_command('test command')

        # Verify callback was called
        callback.assert_called_once()

    def test_get_available_commands_without_speech_recognition(self, mocker):
        """Test that get_available_commands works without speech recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register some commands
        manager.register_command('command one', callback)
        manager.register_command('command two', callback)

        # Should be able to get commands even without speech recognition
        commands = manager.get_available_commands()

        # Verify commands list
        assert len(commands) == TIMEOUT_2_SECONDS
        assert 'command one' in commands
        assert 'command two' in commands


class TestVoiceRecognitionManagerWithMicrophoneFailure:
    """Test VoiceRecognitionManager when speech recognition is available but microphone fails."""

    def test_initialization_with_microphone_failure(self, mocker, voice_logger):
        """Test that VoiceRecognitionManager handles microphone initialization failure."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock(
            side_effect=AttributeError('Could not find PyAudio; check installation'),
        )
        # Mock get_microphone_backend so it doesn't try real device probing
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager(logger=voice_logger)

        # Should initialize without errors but without microphone
        assert manager is not None
        assert manager.recognizer is not None
        assert manager.microphone is None
        assert not manager.is_available()
        assert not manager.is_listening

        # A missing microphone is optional hardware: one warning
        voice_logger.warning.assert_called_once()
        call_args = voice_logger.warning.call_args[0][0]
        assert 'Failed to initialize microphone' in call_args
        voice_logger.error.assert_not_called()

    def test_start_listening_with_microphone_failure(self, mocker, voice_logger):
        """Test that start_listening fails when microphone is not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock(
            side_effect=AttributeError('Could not find PyAudio; check installation'),
        )
        # Mock get_microphone_backend so it doesn't try real device probing
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager(logger=voice_logger)

        # Should not start listening without microphone
        manager.start_listening()
        assert not manager.is_listening

        # The missing microphone warns once; asking to listen without one is an error
        voice_logger.warning.assert_called_once()
        assert 'Failed to initialize microphone' in voice_logger.warning.call_args[0][0]
        voice_logger.error.assert_called_once()
        assert (
            'Cannot start listening: microphone not available' in voice_logger.error.call_args[0][0]
        )


class TestVoiceRecognitionManagerPositive:
    """Test VoiceRecognitionManager when speech recognition IS available."""

    def setup_method(self):
        """Initialize voice manager tracking list for cleanup."""
        self.voice_managers = []  # Track voice managers for cleanup

    def teardown_method(self):
        """Clean up test fixtures."""
        # Clean up any voice managers that were created
        for manager in self.voice_managers:
            if hasattr(manager, 'stop_listening'):
                with contextlib.suppress(Exception):
                    manager.stop_listening()  # Ignore cleanup errors
        self.voice_managers.clear()

    def test_voice_manager_initialization(self, mocker):
        """Test that VoiceRecognitionManager initializes correctly."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()

        # Should initialize without errors
        assert manager is not None
        assert manager.recognizer is not None
        assert manager.commands == {}
        assert not manager.is_listening

    def test_voice_manager_initialization_with_mocked_backend(self, mocker):
        """Test that VoiceRecognitionManager initializes correctly with a microphone backend."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()

        # Mock a microphone backend class that probes successfully
        mock_mic_cls = mocker.Mock()
        mock_mic_instance = mocker.Mock()
        mock_mic_cls.return_value = mock_mic_instance
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=mock_mic_cls)

        manager = VoiceEventManager()
        self.voice_managers.append(manager)

        assert manager is not None
        assert manager.recognizer is not None
        assert manager.microphone is not None
        assert manager.is_available()

    def test_voice_manager_initialization_without_speech_recognition_expected(self, mocker):
        """Without speech_recognition installed, the manager starts with nothing to listen with.

        The module records a failed import as ``SPEECH_RECOGNITION_AVAILABLE = False`` and
        ``sr = None``; patching both runs this test whether or not the package is installed.
        """
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        mocker.patch('glitchygames.events.voice.sr', new=None)
        manager = VoiceEventManager()
        self.voice_managers.append(manager)  # Track for cleanup

        # Should handle missing speech recognition gracefully
        assert manager is not None
        assert manager.recognizer is None, (
            'Recognizer should be None when speech recognition is not available'
        )
        assert not manager.is_available(), 'Voice recognition should not be available'

    def test_start_listening_with_mocked_backend(self, mocker):
        """Test that speech recognition initializes recognizer and microphone correctly."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()

        # Mock a microphone backend that probes successfully
        mock_mic_cls = mocker.Mock()
        mock_mic_instance = mocker.Mock()
        mock_mic_cls.return_value = mock_mic_instance
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=mock_mic_cls)

        manager = VoiceEventManager()
        self.voice_managers.append(manager)

        assert manager.recognizer is not None, 'Recognizer should be available'
        assert manager.microphone is not None, 'Microphone should be available'
        assert manager.is_available()

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.events.voice',
        'Cannot start listening: speech recognition not available',
    )
    def test_start_listening_without_speech_recognition_expected(self, mocker):
        """Without speech_recognition installed, start_listening does not start listening.

        Patched as in the test above, so it runs whether or not the package is installed.
        """
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        mocker.patch('glitchygames.events.voice.sr', new=None)
        manager = VoiceEventManager()
        self.voice_managers.append(manager)  # Track for cleanup

        manager.start_listening()

        assert not manager.is_available(), 'Voice recognition should not be available'
        assert manager.recognizer is None, (
            'Recognizer should be None when speech recognition is not available'
        )
        assert not manager.is_listening

    def test_voice_manager_without_microphone(self, mocker, voice_logger):
        """Test VoiceRecognitionManager when microphone is not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock(
            side_effect=AttributeError('Could not find PyAudio; check installation'),
        )
        # Mock get_microphone_backend so it doesn't try real device probing
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager(logger=voice_logger)

        # Should handle missing microphone gracefully
        assert manager is not None
        assert manager.microphone is None
        assert not manager.is_available()

        # A missing microphone is optional hardware: one warning
        voice_logger.warning.assert_called_once()
        call_args = voice_logger.warning.call_args[0][0]
        assert 'Failed to initialize microphone' in call_args
        voice_logger.error.assert_not_called()

    def test_voice_manager_without_speech_recognition(self, mocker):
        """Test VoiceRecognitionManager when speech recognition is not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=False)
        manager = VoiceEventManager()

        # Should handle missing speech recognition gracefully
        assert manager is not None
        assert manager.recognizer is None
        assert manager.microphone is None
        assert not manager.is_available()

    def test_register_command(self, mocker):
        """Test registering voice commands."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register a command
        manager.register_command('test command', callback)

        # Verify command was registered
        assert 'test command' in manager.commands
        assert manager.commands['test command'] == callback

    def test_register_multiple_commands(self, mocker):
        """Test registering multiple voice commands."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback1 = mocker.Mock()
        callback2 = mocker.Mock()

        # Register multiple commands
        manager.register_command('command one', callback1)
        manager.register_command('command two', callback2)

        # Verify both commands were registered
        assert len(manager.commands) == TIMEOUT_2_SECONDS
        assert 'command one' in manager.commands
        assert 'command two' in manager.commands
        assert manager.commands['command one'] == callback1
        assert manager.commands['command two'] == callback2

    def test_get_available_commands(self, mocker):
        """Test getting list of available commands."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register some commands
        manager.register_command('command one', callback)
        manager.register_command('command two', callback)

        # Get available commands
        commands = manager.get_available_commands()

        # Verify commands list
        assert len(commands) == TIMEOUT_2_SECONDS
        assert 'command one' in commands
        assert 'command two' in commands

    def test_start_listening_without_microphone(self, mocker, voice_logger):
        """Test starting listening when microphone is not available."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock(
            side_effect=AttributeError('Could not find PyAudio; check installation'),
        )
        # Mock get_microphone_backend so it doesn't try real device probing
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)

        manager = VoiceEventManager(logger=voice_logger)

        # Should not start listening without microphone
        manager.start_listening()
        assert not manager.is_listening

        # The missing microphone warns once; asking to listen without one is an error
        voice_logger.warning.assert_called_once()
        assert 'Failed to initialize microphone' in voice_logger.warning.call_args[0][0]
        voice_logger.error.assert_called_once()
        assert (
            'Cannot start listening: microphone not available' in voice_logger.error.call_args[0][0]
        )

    def test_stop_listening(self, mocker):
        """Test stopping voice recognition."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()

        # Stop listening (even if not started)
        manager.stop_listening()
        assert not manager.is_listening

    def test_process_command_exact_match(self, mocker):
        """Test processing voice commands with exact matches."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register a command
        manager.register_command('clear the ai sprite box', callback)

        # Process exact match
        manager._process_command('clear the ai sprite box')

        # Verify callback was called
        callback.assert_called_once()

    def test_process_command_partial_match(self, mocker):
        """Test processing voice commands with partial matches."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register a command
        manager.register_command('clear ai sprite box', callback)

        # Process partial match
        manager._process_command('please clear ai sprite box now')

        # Verify callback was called
        callback.assert_called_once()

    def test_process_command_no_match(self, mocker):
        """Test processing voice commands with no matches."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager()
        callback = mocker.Mock()

        # Register a command
        manager.register_command('clear ai sprite box', callback)

        # Process non-matching text
        manager._process_command('hello world')

        # Verify callback was not called
        callback.assert_not_called()

    def test_process_command_callback_error(self, mocker, voice_logger):
        """Test handling errors in command callbacks."""
        mocker.patch('glitchygames.events.voice.SPEECH_RECOGNITION_AVAILABLE', new=True)
        mock_sr = mocker.patch('glitchygames.events.voice.sr')
        mocker.patch('glitchygames.events.voice.get_microphone_backend', return_value=None)
        # Mock the speech recognition module
        mock_sr.Recognizer = mocker.Mock()
        mock_sr.Microphone = mocker.Mock()
        mock_sr.Microphone.return_value = mocker.Mock()

        manager = VoiceEventManager(logger=voice_logger)
        callback = mocker.Mock(side_effect=Exception('Callback error'))

        # Register a command that will raise an error
        manager.register_command('test command', callback)

        # Process command - should not raise exception
        manager._process_command('test command')

        # Verify callback was called despite error
        callback.assert_called_once()

        # Verify the exception was logged (voice.py uses LOG.exception for callback errors)
        voice_logger.exception.assert_called_once()
        # Log uses %s format: ("Error executing voice command '%s'", command)
        format_args = voice_logger.exception.call_args[0]
        assert 'Error executing voice command' in format_args[0]
        assert format_args[1] == 'test command'
