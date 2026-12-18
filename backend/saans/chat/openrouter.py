"""OpenRouter chat completions (OpenAI format), streamed over server-sent events. Standard library only."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from saans.chat.types import ChatError, ChatEvent, ChatMessage, Done, TextDelta, ToolCall, ToolSpec

URL = "https://openrouter.ai/api/v1/chat/completions"
_RETRY_STATUS = {408, 429, 500, 502, 503, 504}
_STOP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}

# (url, headers, body bytes, timeout) -> (status, iterable of raw lines). Swappable in tests.
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, Iterable[bytes]]]


def _urllib_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, Iterable[bytes]]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 (fixed https URL)
    except urllib.error.HTTPError as e:
        return e.code, [e.read()]
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ChatError(f"openrouter unreachable: {e}") from e
    return resp.status, resp


def to_openai_messages(system: str, messages: list[ChatMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {
                            "name": c.name,
                            "arguments": json.dumps(c.arguments, ensure_ascii=False),
                        },
                    }
                    for c in m.tool_calls
                ]
            out.append(msg)
            continue
        for r in m.tool_results:
            out.append({"role": "tool", "tool_call_id": r.tool_call_id, "content": r.content})
        if m.text:
            out.append({"role": "user", "content": m.text})
    return out


def to_openai_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
        }
        for t in tools
    ]


def _parse_args(raw: str, name: str) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ChatError(f"tool call {name!r} has invalid JSON arguments") from e
    if not isinstance(val, dict):
        raise ChatError(f"tool call {name!r} arguments are not an object")
    return val


def parse_sse(lines: Iterable[bytes]) -> Iterator[ChatEvent]:
    """Turn OpenRouter's stream into events. Tool-call fragments are joined and emitted once complete."""
    pending: dict[int, dict[str, str]] = {}
    stop = "end_turn"
    usage: dict[str, Any] = {}
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue  # blank lines and ": OPENROUTER PROCESSING" keep-alives
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError:
            continue
        if chunk.get("error"):
            raise ChatError(f"openrouter error: {chunk['error'].get('message', chunk['error'])}")
        usage = chunk.get("usage") or usage
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                yield TextDelta(delta["content"])
            for tc in delta.get("tool_calls") or []:
                slot = pending.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                fn = tc.get("function") or {}
                slot["id"] = tc.get("id") or slot["id"]
                slot["name"] = fn.get("name") or slot["name"]
                slot["args"] += fn.get("arguments") or ""
            if choice.get("finish_reason"):
                stop = _STOP.get(choice["finish_reason"], choice["finish_reason"])
    for i in sorted(pending):
        s = pending[i]
        yield ToolCall(id=s["id"] or f"call_{i}", name=s["name"], arguments=_parse_args(s["args"], s["name"]))
    yield Done(stop, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))


class OpenRouterChatClient:
    provider = "openrouter"

    def __init__(
        self,
        model_id: str,
        api_key: str,
        *,
        timeout_s: float = 30.0,
        retries: int = 2,
        transport: Transport = _urllib_transport,
        sleep=time.sleep,
    ) -> None:
        if not api_key:
            raise ChatError("no OpenRouter API key (set OPENROUTER_API_KEY or OPENROUTER_SECRET_ID)")
        self.model_id = model_id
        self._key = api_key
        self._timeout = timeout_s
        self._retries = retries
        self._transport = transport
        self._sleep = sleep

    def stream(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> Iterator[ChatEvent]:
        body: dict[str, Any] = {
            "model": self.model_id,
            "messages": to_openai_messages(system, messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "usage": {"include": True},
            # Demo data only, but providers must not keep or train on health conversations.
            "provider": {"data_collection": "deny"},
        }
        if tools:
            body["tools"] = to_openai_tools(tools)
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "X-Title": "Saans Check",
        }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        last = ""
        for attempt in range(self._retries + 1):
            status, lines = self._transport(URL, headers, payload, self._timeout)
            if status == 200:
                yield from parse_sse(lines)
                return
            detail = b"".join(lines).decode("utf-8", errors="replace")[:300]
            last = f"HTTP {status}: {detail}"
            if status not in _RETRY_STATUS:
                break
            if attempt < self._retries:
                self._sleep(0.5 * 2**attempt)
        raise ChatError(f"openrouter {self.model_id} failed: {last}")
