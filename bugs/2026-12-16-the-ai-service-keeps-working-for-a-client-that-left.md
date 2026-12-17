# The AI Service Keeps Working for a Client That Left

- **Description**: when the client of a chat request that is not streamed goes away, the local AI
  service does not notice. The model goes on writing an answer nobody will read, and the request keeps
  its slot and its claim on the models.
- **Status**: Open
- **Priority**: Medium. Quitting Bitmappy while it waits for the AI is enough: the worker is stopped
  after 2 s, and the model goes on until it has answered. The service waits for it for up to 900 s
  (`request_timeout_seconds`), and Bitmappy asks for an answer of up to 262,144 tokens.
- **Reproduction**: 2026-12-16, macOS, the real service app with a fake model server that holds its
  answer: a client sent a chat request and closed its connection. The claim (`SessionTracker.requests`)
  was still held 1 s and 6 s later, and was given back only once the model answered. Not run: the real
  models.
- **Root Cause**: `create_chat_completion` (`app.py`) awaits the model server's whole answer, and
  nothing looks at the client's connection meanwhile. A streamed request is covered:
  `ClaimedStreamingResponse` closes the model's stream when the client leaves.
- **Likely fix**: wait for the client's disconnect beside the model's answer, and cancel the request
  to the model server when the client leaves first, which closes that connection. Or ask the model
  server for a stream in both cases. Not tried, nor whether llama-server then stops.
- **Test gap**: the tests of a client that leaves (`test_session.py`) are all of streamed requests.
- **Related**: [A killed Bitmappy leaves its AI worker
  running](2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md), whose triage found this.
- **Reporter**: Claude
- **Date Reported**: 2026-12-16
- **Files**: `services/ai-service/src/glitchygames_ai_service/app.py`
