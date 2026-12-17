"""A stand-in for the local AI service's chat client (glitchygames.ai.local_service).

Built from the client's contract as the sprite service uses it:
``chat.completions.create(**request)`` returns choices whose first message holds the model's
text, or raises (``LocalAIServiceError`` when the service fails). Shared by the sprite
service's, the sprite requests' and the client's tests.
"""

from __future__ import annotations

import types


class FakeAIClient:
    """Stands in for the local service's client: answers a scripted reply, recording requests."""

    def __init__(self, *, reply):
        """Answer `reply` to every request."""
        self.reply = reply
        self.requests: list[dict] = []
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(create=self._create),
        )

    def record_request(self, *, model, messages, max_tokens=None, seed=None):
        """Record a request, taking the keywords of the client's contract.

        The contract is ``glitchygames.ai.chat_models.ChatCompletions.create``: a misspelled or
        unknown keyword is a TypeError, as with the real client. A request records only what was
        sent, as the real client sends only what is given.
        """
        request = {'model': model, 'messages': messages}
        if max_tokens is not None:
            request['max_tokens'] = max_tokens
        if seed is not None:
            request['seed'] = seed
        self.requests.append(request)

    def _create(self, **request):
        self.record_request(**request)
        if isinstance(self.reply, Exception):
            raise self.reply
        message = types.SimpleNamespace(content=self.reply)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])
