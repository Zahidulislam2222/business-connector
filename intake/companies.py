"""The two outside AI services: speech to text, and Claude for the fixed forms. No tools, no browsing, no chat."""

from __future__ import annotations

import base64
import json
import math
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

import anthropic
import httpx

from connector.settings import Settings

from .gateway import MICRO, Answer, CallFailed

PROMPTS = Path(__file__).parent / "prompts"
QUOTE_VERSION, MESSAGE_VERSION = "quote.v1", "message.v1"
KEYTERMS_MAX = 100


@dataclass(frozen=True)
class Form:
    version: str
    prompt: str
    schema: dict[str, Any]


def form(version: str) -> Form:
    return Form(
        version,
        (PROMPTS / f"{version}.md").read_text(encoding="utf-8"),
        json.loads((PROMPTS / f"{version}.json").read_text(encoding="utf-8")),
    )


class Speech(Protocol):
    def worst(self, seconds: int) -> float: ...

    async def hear(self, sound: bytes, seconds: int, words: list[str]) -> Answer[str]: ...


class Writer(Protocol):
    def worst(self, form: Form, text: str, photos: list[bytes]) -> float: ...

    async def fill(self, form: Form, text: str, photos: list[bytes]) -> Answer[dict[str, Any]]: ...


class OpenRouterSpeech:
    """Only companies that keep nothing and train on nothing may serve the request (`zdr`, `data_collection`)."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings, self._http = settings, http

    def worst(self, seconds: int) -> float:
        # Services round up; twice the price of the stated length is safely above the bill.
        return 2 * max(seconds, 15) / 3600 * self._settings.speech_dollars_per_hour

    async def hear(self, sound: bytes, seconds: int, words: list[str]) -> Answer[str]:
        settings = self._settings
        body: dict[str, Any] = {
            "model": settings.speech_model,
            "input_audio": {"data": base64.b64encode(sound).decode(), "format": "m4a"},
            "language": settings.speech_language,
            "provider": {"zdr": True, "data_collection": "deny"},
        }
        if words:
            body["keyterms"] = words[:KEYTERMS_MAX]
        try:
            answer = await self._http.post(
                settings.openrouter_url + "/audio/transcriptions",
                json=body,
                headers={"Authorization": f"Bearer {settings.openrouter_key.get_secret_value()}"},
                timeout=settings.ai_timeout,
            )
        except httpx.TimeoutException as problem:
            raise CallFailed("speech_timeout") from problem
        except httpx.HTTPError as problem:
            raise CallFailed("speech_unreachable", spent=0) from problem
        if answer.status_code != 200:
            again = answer.status_code >= 500 or answer.status_code == 429
            raise CallFailed(f"speech_{answer.status_code}", again=again, spent=0)
        try:
            data = answer.json()
            text, usage = str(data["text"]), data.get("usage") or {}
        except (ValueError, KeyError, TypeError) as problem:
            raise CallFailed("speech_unreadable") from problem
        cost = usage.get("cost")
        dollars = float(cost) if cost is not None else seconds / 3600 * settings.speech_dollars_per_hour
        return Answer(text.strip(), math.ceil(dollars * MICRO))


class ClaudeWriter:
    def __init__(self, settings: Settings, http_client: Any = None) -> None:
        self._settings, self._http_client = settings, http_client

    @cached_property
    def _client(self) -> anthropic.AsyncAnthropic:
        # The gateway does the retries, because each one needs its own money set aside.
        return anthropic.AsyncAnthropic(
            api_key=self._settings.anthropic_key.get_secret_value(),
            max_retries=0,
            timeout=self._settings.ai_timeout,
            http_client=self._http_client,
        )

    def _dollars(self, tokens_in: int, tokens_out: int) -> float:
        settings = self._settings
        return (tokens_in * settings.draft_dollars_in + tokens_out * settings.draft_dollars_out) / 1_000_000

    def worst(self, form: Form, text: str, photos: list[bytes]) -> float:
        # A token is never shorter than one byte of text, and a photo costs at most about 5,000.
        letters = len((form.prompt + json.dumps(form.schema) + text).encode())
        return self._dollars(letters + 1_000 + 5_000 * len(photos), self._settings.draft_max_tokens)

    async def fill(self, form: Form, text: str, photos: list[bytes]) -> Answer[dict[str, Any]]:
        settings = self._settings
        content: list[Any] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.b64encode(photo).decode(),
                },
            }
            for photo in photos
        ]
        content.append({"type": "text", "text": text})
        wanted: Any = {
            "effort": settings.draft_effort,
            "format": {"type": "json_schema", "schema": form.schema},
        }
        try:
            reply = await self._client.messages.create(
                model=settings.draft_model,
                max_tokens=settings.draft_max_tokens,
                system=form.prompt,
                messages=[{"role": "user", "content": content}],
                output_config=wanted,
            )
        except anthropic.APITimeoutError as problem:
            raise CallFailed("writer_timeout") from problem
        except anthropic.APIConnectionError as problem:
            raise CallFailed("writer_unreachable", spent=0) from problem
        except anthropic.APIStatusError as problem:
            again = problem.status_code >= 500 or problem.status_code == 429
            raise CallFailed(f"writer_{problem.status_code}", again=again, spent=0) from problem
        usage = reply.usage
        tokens_in = (
            usage.input_tokens + (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
        )
        cost = math.ceil(self._dollars(tokens_in, usage.output_tokens) * MICRO)
        if reply.stop_reason != "end_turn":
            # A refusal stays a refusal; an answer that broke the form or was cut off may work the second time.
            raise CallFailed(f"writer_{reply.stop_reason}", again=reply.stop_reason != "refusal", spent=cost)
        words = [block.text for block in reply.content if block.type == "text"]
        try:
            value = json.loads(words[-1])
        except (IndexError, ValueError) as problem:
            raise CallFailed("writer_unreadable", spent=cost) from problem
        if not isinstance(value, dict):
            raise CallFailed("writer_unreadable", spent=cost)
        return Answer(value, cost)
