"""Minimal client for the xAI Grok API (OpenAI-compatible chat completions).

The API key is read only from the ``XAI_API_KEY`` environment variable (or passed
explicitly). The model defaults to ``GROK_MODEL`` or ``grok-4``. A custom
``transport`` callable can be injected, which is how the test-suite runs
without network access or a real key.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4"

Transport = Callable[[str, dict, dict, float], dict]


class GrokError(RuntimeError):
    """Raised when the Grok API cannot be reached or returns an error."""


def _http_post(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # pragma: no cover - network path
        body = exc.read().decode("utf-8", "replace")[:500]
        raise GrokError(f"HTTP {exc.code} from Grok API: {body}") from exc
    except urllib.error.URLError as exc:  # pragma: no cover - network path
        raise GrokError(f"Could not reach Grok API: {exc.reason}") from exc


class GrokClient:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        transport: Transport | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("XAI_API_KEY", "")
        self.model = model or os.environ.get("GROK_MODEL") or DEFAULT_MODEL
        self.base_url = (base_url or os.environ.get("XAI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self._transport = transport
        if transport is None and not self.api_key:
            raise GrokError("XAI_API_KEY is not set. Export it first: export XAI_API_KEY=...")

    def chat(self, messages: list[dict], temperature: float = 0.2, json_mode: bool = False, **extra: Any) -> str:
        payload: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        payload.update(extra)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        url = f"{self.base_url}/chat/completions"
        transport = self._transport or _http_post
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                data = transport(url, headers, payload, self.timeout)
                return data["choices"][0]["message"]["content"] or ""
            except (GrokError, KeyError, IndexError, TypeError) as exc:
                last = exc
                if attempt < self.max_retries and self._transport is None:  # pragma: no cover
                    time.sleep(1.5 * (attempt + 1))
        raise GrokError(f"Grok request failed: {last}")

    def chat_json(self, messages: list[dict], temperature: float = 0.1, **extra: Any) -> Any:
        return extract_json(self.chat(messages, temperature=temperature, json_mode=True, **extra))


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and surrounding prose."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise GrokError("Model reply did not contain JSON")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise GrokError(f"Could not parse JSON from model reply: {exc}") from exc


def fake_transport(replies: list[str]) -> Transport:
    """Test helper: returns canned replies in order and records requests."""
    calls: list[dict] = []

    def _t(url: str, headers: dict, payload: dict, timeout: float) -> dict:
        calls.append(payload)
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        return {"choices": [{"message": {"content": reply}}]}

    _t.calls = calls  # type: ignore[attr-defined]
    return _t
