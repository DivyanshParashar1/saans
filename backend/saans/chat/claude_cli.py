"""Local-only chat through headless Claude Code (``claude -p``) on the user's subscription.

For offline testing of the agents without an API key. No tools, MCP servers, settings or saved session are given to
``claude``; our tools are emulated: the model is told to answer with one JSON object to call one, which we parse.
Not for deployment (needs the ``claude`` binary and a logged-in subscription). Set ``CHAT_PROVIDER=claude-cli`` and
``CHAT_MODEL=sonnet`` (any ``claude --model`` alias or id).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Iterator

from saans.chat.types import ChatError, ChatEvent, ChatMessage, Done, TextDelta, ToolCall, ToolSpec

_TOOL_PROTOCOL = """

# Tools
You may call ONE tool per reply. To call a tool, your whole reply must be exactly one JSON object and nothing
else: {{"tool_call": {{"name": "<tool name>", "arguments": {{...}}}}}}
Otherwise reply with plain text for the mother. Tool results appear in the conversation as [tool result].
Available tools (JSON Schema for arguments):
{tools}
"""


def render(messages: list[ChatMessage]) -> str:
    lines: list[str] = []
    for m in messages:
        if m.role == "assistant":
            if m.text:
                lines.append(f"[assistant] {m.text}")
            for c in m.tool_calls:
                lines.append(
                    "[assistant] "
                    + json.dumps(
                        {"tool_call": {"name": c.name, "arguments": c.arguments}}, ensure_ascii=False
                    )
                )
        else:
            for r in m.tool_results:
                lines.append(f"[tool result] {r.content}")
            if m.text:
                lines.append(f"[user] {m.text}")
    lines.append("[assistant]")
    return "\n".join(lines)


def parse_reply(text: str) -> tuple[str, ToolCall | None]:
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    if s.startswith("{") and '"tool_call"' in s:
        try:
            tc = json.loads(s)["tool_call"]
            return "", ToolCall(
                id=f"call_{uuid.uuid4().hex[:8]}", name=tc["name"], arguments=dict(tc.get("arguments") or {})
            )
        except (ValueError, KeyError, TypeError):
            pass
    return text.strip(), None


class ClaudeCliChatClient:
    provider = "claude-cli"

    def __init__(
        self,
        model: str = "sonnet",
        *,
        binary: str = "claude",
        timeout_s: float = 120.0,
        runner=subprocess.run,
    ) -> None:
        if not shutil.which(binary):
            raise ChatError(
                f"{binary!r} not found on PATH (headless Claude Code is needed for CHAT_PROVIDER=claude-cli)"
            )
        self.model_id = model
        self._binary = binary
        self._timeout = timeout_s
        self._run = runner
        self._cwd = tempfile.mkdtemp(prefix="saans-claude-cli-")

    def stream(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 400,
        temperature: float = 0.3,  # not settable through the CLI
    ) -> Iterator[ChatEvent]:
        if tools:
            spec = "\n".join(
                json.dumps({"name": t.name, "description": t.description, "parameters": t.parameters})
                for t in tools
            )
            system += _TOOL_PROTOCOL.format(tools=spec)
        cmd = [
            self._binary, "-p", "--model", self.model_id, "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
            "--system-prompt", system,
        ]  # fmt: skip
        try:
            proc = self._run(
                cmd,
                input=render(messages),
                capture_output=True,
                text=True,
                timeout=self._timeout,
                cwd=self._cwd,
            )
            out = json.loads(proc.stdout)
        except subprocess.TimeoutExpired as e:
            raise ChatError("claude-cli timed out") from e
        except (ValueError, TypeError, OSError) as e:
            raise ChatError(f"claude-cli failed: {e}") from e
        if out.get("is_error") or proc.returncode != 0:
            raise ChatError(f"claude-cli error: {str(out.get('result'))[:300]}")
        text, call = parse_reply(str(out.get("result") or ""))
        usage = out.get("usage") or {}
        if text:
            yield TextDelta(text)
        if call:
            yield call
        yield Done(
            "tool_use" if call else "end_turn",
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
        )
