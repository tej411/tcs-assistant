"""LLM wrapper: one place for timeouts, JSON/schema validation and token logging.

Any failure raises LLMError. Callers MUST treat LLMError as "uncertain" and fail
safe (ask a clarifying question, or route to approval) - never fail open.
"""
from __future__ import annotations

import json
import time
from typing import Protocol, TypeVar

import openai
from pydantic import BaseModel, ValidationError

from app.services.usage import CallContext, UsageLogger

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind          # timeout | api | invalid_json | schema


class LLMClient(Protocol):
    model: str

    def complete_json(self, system: str, user: str, schema: type[T], *,
                      stage: str, ctx: CallContext | None) -> T: ...


def parse_json_as(schema: type[T], content: str) -> T:
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError) as e:
        raise LLMError("invalid_json", str(e)) from e
    try:
        return schema.model_validate(data)
    except ValidationError as e:
        raise LLMError("schema", str(e)) from e


class OpenAICompatLLM:
    """Works with Ollama (http://localhost:11434/v1) and any OpenAI-compatible API."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout_s: float,
                 usage: UsageLogger | None = None):
        self.model = model
        self.usage = usage
        self.client = openai.OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s, max_retries=0)

    def complete_json(self, system: str, user: str, schema: type[T], *,
                      stage: str, ctx: CallContext | None) -> T:
        start = time.perf_counter()
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                temperature=0,
            )
        except openai.APITimeoutError as e:
            self._log(stage, ctx, 0, 0, start, "timeout")
            raise LLMError("timeout", str(e)) from e
        except openai.OpenAIError as e:
            self._log(stage, ctx, 0, 0, start, "api_error")
            raise LLMError("api", str(e)) from e

        u = resp.usage
        content = resp.choices[0].message.content or ""
        try:
            result = parse_json_as(schema, content)
        except LLMError as e:
            self._log(stage, ctx, u.prompt_tokens if u else 0, u.completion_tokens if u else 0, start, e.kind)
            raise
        self._log(stage, ctx, u.prompt_tokens if u else 0, u.completion_tokens if u else 0, start, None)
        return result

    def _log(self, stage, ctx, p, c, start, error):
        if self.usage:
            self.usage.log(ctx=ctx, stage=stage, model=self.model, prompt_tokens=p, completion_tokens=c,
                           latency_ms=int((time.perf_counter() - start) * 1000), error=error)


class FakeLLM:
    """Deterministic stand-in for tests and for UI work without Ollama.

    responses: stage -> dict (returned as JSON) or str (raw text, e.g. to test invalid JSON)
    mode="timeout" makes every call raise LLMError("timeout")  (T6)
    """

    def __init__(self, responses: dict[str, dict | str] | None = None, mode: str = "ok",
                 usage: UsageLogger | None = None, model: str = "fake-llm"):
        self.responses = responses or {}
        self.mode = mode
        self.usage = usage
        self.model = model
        self.calls: list[dict] = []

    def complete_json(self, system: str, user: str, schema: type[T], *,
                      stage: str, ctx: CallContext | None) -> T:
        self.calls.append({"stage": stage, "system": system, "user": user})
        if self.mode == "timeout":
            raise LLMError("timeout", "simulated")
        raw = self.responses.get(stage)
        if raw is None:
            raise LLMError("api", f"no fake response for stage {stage!r}")
        content = raw if isinstance(raw, str) else json.dumps(raw)
        if self.usage:
            self.usage.log(ctx=ctx, stage=stage, model=self.model, prompt_tokens=len(system + user) // 4,
                           completion_tokens=len(content) // 4, latency_ms=1)
        return parse_json_as(schema, content)
