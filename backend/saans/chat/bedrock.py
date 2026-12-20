"""Amazon Bedrock ConverseStream: the same chat interface, for when Bedrock access is available."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from saans.chat.types import ChatError, ChatEvent, ChatMessage, Done, TextDelta, ToolCall, ToolSpec
from saans.llm.strict_json import parse_object

_RETRY_CODES = {
    "ThrottlingException",
    "ServiceUnavailableException",
    "InternalServerException",
    "ModelTimeoutException",
}
_STREAM_ERRORS = (
    "internalServerException",
    "modelStreamErrorException",
    "validationException",
    "throttlingException",
    "serviceUnavailableException",
)


def to_converse_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        content: list[dict[str, Any]] = []
        if m.role == "user":
            content += [
                {"toolResult": {"toolUseId": r.tool_call_id, "content": [{"text": r.content}]}}
                for r in m.tool_results
            ]
            if m.text:
                content.append({"text": m.text})
        else:
            if m.text:
                content.append({"text": m.text})
            content += [
                {"toolUse": {"toolUseId": c.id, "name": c.name, "input": c.arguments}} for c in m.tool_calls
            ]
        if content:  # Converse rejects empty turns
            out.append({"role": m.role, "content": content})
    return out


def to_tool_config(tools: list[ToolSpec]) -> dict[str, Any]:
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": {"json": t.parameters},
                }
            }
            for t in tools
        ]
    }


def parse_stream(stream: Any) -> Iterator[ChatEvent]:
    tools: dict[int, dict[str, str]] = {}
    stop = None
    usage: dict[str, Any] = {}
    for ev in stream:
        for key in _STREAM_ERRORS:
            if key in ev:
                raise ChatError(f"bedrock stream {key}: {ev[key].get('message', '')}")
        if "contentBlockStart" in ev:
            start = ev["contentBlockStart"].get("start", {}).get("toolUse")
            if start:
                idx = ev["contentBlockStart"].get("contentBlockIndex", 0)
                if idx in tools or not start.get("toolUseId") or not start.get("name"):
                    raise ChatError("invalid tool call")
                tools[idx] = {"id": start.get("toolUseId", ""), "name": start.get("name", ""), "args": ""}
        elif "contentBlockDelta" in ev:
            idx = ev["contentBlockDelta"].get("contentBlockIndex", 0)
            delta = ev["contentBlockDelta"].get("delta", {})
            if "text" in delta and delta["text"]:
                yield TextDelta(delta["text"])
            elif "toolUse" in delta:
                if idx not in tools:
                    raise ChatError("tool input without a tool start")
                tools[idx]["args"] += delta["toolUse"].get("input", "")
        elif "contentBlockStop" in ev:
            idx = ev["contentBlockStop"].get("contentBlockIndex", 0)
            if idx in tools:
                t = tools.pop(idx)
                try:
                    args = parse_object(t["args"]) if t["args"].strip() else {}
                except ValueError as e:
                    raise ChatError(f"tool call {t['name']!r} has invalid JSON arguments") from e
                yield ToolCall(id=t["id"], name=t["name"], arguments=args)
        elif "messageStop" in ev:
            stop = ev["messageStop"].get("stopReason", stop)
        elif "metadata" in ev:
            usage = ev["metadata"].get("usage", {}) or usage
    if tools or stop not in {"end_turn", "tool_use"}:
        raise ChatError("Bedrock response incomplete or blocked")
    yield Done(stop, int(usage.get("inputTokens") or 0), int(usage.get("outputTokens") or 0))


class BedrockChatClient:
    provider = "bedrock"

    def __init__(
        self,
        model_id: str,
        region: str,
        *,
        client: Any = None,
        timeout_s: float = 30.0,
        retries: int = 2,
        hosted: bool = False,
        profile: str | None = None,
        sleep=time.sleep,
    ) -> None:
        self.model_id = model_id
        self._retries = retries
        self._sleep = sleep
        # ``profile``: a named local AWS profile (e.g. another account's Bedrock); the Lambda never sets it.
        session = boto3.Session(profile_name=profile) if profile else boto3
        self._client = client or session.client(
            "bedrock-runtime",
            region_name=region,
            config=Config(
                read_timeout=timeout_s,
                connect_timeout=1 if hosted else 5,
                retries={"total_max_attempts": 1} if hosted else {"max_attempts": 1},
            ),
        )

    def stream(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> Iterator[ChatEvent]:
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "system": [{"text": system}],
            "messages": to_converse_messages(messages),
            "inferenceConfig": {"maxTokens": max_tokens, "temperature": temperature},
        }
        if tools:
            kwargs["toolConfig"] = to_tool_config(tools)
        last: Exception | None = None
        for attempt in range(self._retries + 1):
            try:
                resp = self._client.converse_stream(**kwargs)
            except ClientError as e:
                last = e
                if e.response.get("Error", {}).get("Code", "") not in _RETRY_CODES:
                    break
            except BotoCoreError as e:
                last = e
            else:
                try:
                    yield from parse_stream(resp["stream"])
                except (ClientError, BotoCoreError) as e:  # failures inside the event stream
                    raise ChatError(f"bedrock {self.model_id} stream failed: {e}") from e
                return
            if attempt < self._retries:
                self._sleep(0.5 * 2**attempt)
        raise ChatError(f"bedrock {self.model_id} failed: {last}") from last
