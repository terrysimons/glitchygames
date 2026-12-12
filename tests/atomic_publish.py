"""One way for a stand-in child to publish a file another process polls: atomically.

A file one process writes and another polls (a pid, a ready marker) must never be seen
half-written: ``Path.write_text`` creates the file empty, then writes, and a poller (or the stop
that follows it) in between reads an empty file
(bugs/2026-12-09-orphan-test-read-an-empty-pid-file.md). The stand-ins run as child processes, so
the helper is source text, ``PUBLISH_FILE_SOURCE``, put at the top of each stand-in's source.
``publish_file(path, text)`` writes ``<name>.partial`` and ``os.replace``s it onto the name, which
no poller looks for; the guard in tests/test_atomic_publish.py fails a stand-in that writes
a polled file with a plain ``write_text``.
"""

from __future__ import annotations

import textwrap

PUBLISH_FILE_SOURCE = textwrap.dedent(
    """
    import os
    from pathlib import Path


    def publish_file(path, text):
        path = Path(path)
        partial = path.with_name(path.name + '.partial')
        partial.write_text(text, encoding='utf-8')
        os.replace(partial, path)
    """
)
