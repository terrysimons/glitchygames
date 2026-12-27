# The AI Service Keeps Working for a Client That Left

- **Description**: when the client of a request that needs a model went away, the local AI service
  did not notice. The model went on writing an answer nobody would read, and the request kept its
  slot and its claim on the models. Chat that is not streamed, embeddings, and a streamed chat whose
  model had not yet begun to answer were all affected.
- **Status**: Resolved (2026-12-16)
- **Priority**: Medium. Quitting Bitmappy while it waits for the AI is enough: the worker is stopped
  after 2 s, and the model goes on until it has answered. The service waits for it for up to 900 s
  (`request_timeout_seconds`), and Bitmappy asks for an answer of up to 262,144 tokens.
- **Reproduction**: 2026-12-16, macOS, the real service app with a fake model server that holds its
  answer: a client sent a chat request and closed its connection. The claim (`SessionTracker.requests`)
  was still held 1 s and 6 s later, and was given back only once the model answered. Not run: the real
  models.
- **Root Cause**: the endpoints awaited the model server, and nothing looked at the client's
  connection meanwhile: a server tells an app of a disconnect only when the app asks (`receive`).
  `ClaimedStreamingResponse` did, but only once the model had sent its headers.
- **Fix**: `answer_from_a_model` (`app.py`), the one path of every request that asks a model, waits
  for the disconnect beside the answer. When the client leaves first it cancels the request to the
  model server, which closes that connection, and gives the claim back once. llama-server (b12167,
  `server_response_reader::next` and `stop` in `server-queue.cpp`) checks the connection every
  second while it has no result and cancels the task. Read in its source, not run with real models.
- **Not covered**: the health reads of `/health/ready`, `/v1/models`, `/v1/status` and a session's
  welcome, which are bounded by 1 s timeouts and start no model work.
- **Known limits**: a client that sends a second request on the same connection before the first is
  answered (pipelining), then leaves, is not noticed: the model goes on and the claim stays held
  until it answers. uvicorn's h11 protocol pauses reading at the pipelined request, so it never sees
  the close. It was so before the fix too, and Bitmappy's client never pipelines.
- **Test gap**: the tests of a client that leaves were all of streamed requests whose model had
  begun to answer.
- **Regression tests**: `services/ai-service/tests/test_client_leaves.py`: every request that asks a
  model, over real sockets, and a guard that a new POST endpoint joins them.
- **Related**: [A killed Bitmappy leaves its AI worker
  running](2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md), whose triage found this.
- **Reporter**: Claude
- **Date Reported**: 2026-12-16
- **Files**: `services/ai-service/src/glitchygames_ai_service/app.py`,
  `services/ai-service/tests/test_client_leaves.py`
