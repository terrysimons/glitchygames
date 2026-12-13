"""What the service knows about this install, read from one JSON file Ansible renders."""

from __future__ import annotations

import os
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

CONFIG_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_AI_SERVICE_CONFIG'
# What ai-service.sh start writes beside the settings file (the ai_service role's
# ai_service_selection_file_name)
SELECTION_FILE_NAME = 'selected-models.json'
# How long the models may be ready with no game's session opened before the service stops them. The
# last session's close has its own grace (Settings.shutdown_grace_seconds); this covers a start no
# session ever followed, such as a game that quit while its launch was under way (ai_link.py,
# rule 6; bugs/2026-12-12-ai-service-models-stay-loaded-when-no-session-opens.md)
UNCLAIMED_MODELS_SECONDS = 120.0
# How long the models may go on loading (some model loading, none yet settled), measured from the
# first such reading, before the window starts anyway: a model that never finishes must not keep
# the others from ever being stopped. An estimate, not a measurement: the Pi tiers' models (about
# 3 GB from an SD card) should load in tens of seconds, so ten minutes leaves a wide margin. Record
# a measured load when the service is next run
LOADING_CAP_SECONDS = 600.0
# How often the service checks whether its models have become ready or have stopped
READINESS_POLL_SECONDS = 5.0


class ModelRole(StrEnum):
    """What a model is for, and the name a client can ask for it by."""

    REASONING = 'reasoning'
    EMBEDDING = 'embedding'


class ModelEntry(BaseModel):
    """One installed model."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    alias: str
    role: ModelRole
    port: int
    # What an embedding model's vectors hold; None for a reasoning model
    dimensions: int | None = None


class Selection(BaseModel):
    """The models one ``ai-service.sh start`` started, by alias: its selection file."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    models: tuple[str, ...]


class Settings(BaseModel):
    """The service's settings.

    Attributes:
        host: Where it listens: loopback, always.
        port: The port games and tools use.
        models: Every model installed here, running or not.
        service_key_file: Holds the token clients send.
        worker_key_file: Holds the token the model servers require.
        control_script: ``ai-service.sh``, which starts and stops the models.
        scalar_file: The local copy of Scalar's script, served by ``/docs``.
        selection_file: Where ``ai-service.sh start`` names the models it started, as
            ``{"models": [ALIAS, ...]}``: on a machine whose memory tier runs no embedding
            model, a reasoning model alone. Always ``SELECTION_FILE_NAME`` beside the settings
            file (``load_settings``), whatever the file says, so settings written before the
            selection existed find it too. None, or no file yet, means any one model of each
            role (plans/lucid-circuit-linux.md, 6.4.1).
        allowed_origins: Browser origins allowed in. Native clients send none.
        shutdown_grace_seconds: How long after the last session closes the models stop.
        unclaimed_models_seconds: How long after the models are ready, with no session opened, they
            stop (``UNCLAIMED_MODELS_SECONDS``). A session opening cancels it.
        readiness_poll_seconds: How often the models' readiness is checked, which starts that wait.
        maximum_concurrent_requests: Requests served at once; more get a 503.
        request_timeout_seconds: The longest one model request may take.
        maximum_message_bytes: The largest WebSocket message accepted.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    host: str = '127.0.0.1'
    port: int = 23231
    models: tuple[ModelEntry, ...]
    service_key_file: Path
    worker_key_file: Path
    control_script: Path
    scalar_file: Path
    selection_file: Path | None = None
    allowed_origins: tuple[str, ...] = ()
    shutdown_grace_seconds: float = 30.0
    unclaimed_models_seconds: float = UNCLAIMED_MODELS_SECONDS
    readiness_poll_seconds: float = READINESS_POLL_SECONDS
    maximum_concurrent_requests: int = 4
    request_timeout_seconds: float = 900.0
    maximum_message_bytes: int = 1_048_576


def load_settings() -> Settings:
    """Read the settings file the environment names.

    Returns:
        The settings.

    """
    path = Path(os.environ[CONFIG_ENVIRONMENT_VARIABLE])
    settings = Settings.model_validate_json(path.read_text(encoding='utf-8'))
    # By convention, not by a key: one rule for settings old and new
    return settings.model_copy(update={'selection_file': path.parent / SELECTION_FILE_NAME})
