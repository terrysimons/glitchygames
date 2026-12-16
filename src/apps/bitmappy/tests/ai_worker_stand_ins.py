"""What runs in an AI worker's process in its place: a spawned process imports it by name."""

import threading


def read_nothing(_request_queue: object, _response_queue: object) -> None:
    """Leave every request unread until the process is stopped.

    As a worker still starting, or one waiting for an answer, leaves what is queued behind it.
    """
    threading.Event().wait()
