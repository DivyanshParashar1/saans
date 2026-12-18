"""One live call to the configured chat model, with a tool, to check keys, ids and latency.

cd backend && .venv/bin/python -m saans.chat.smoke                      # uses backend/.env
.venv/bin/python -m saans.chat.smoke --provider openrouter --model qwen3-235b
"""

from __future__ import annotations

import argparse
import os
import sys

from saans.chat.config import get_chat_client
from saans.chat.types import ChatError, ChatMessage, ToolSpec, collect
from saans.envfile import load_env_file

SYSTEM = (
    "You are Saans Didi, a warm health-worker assistant talking to a mother about her child's cough. "
    "Reply in one or two short sentences. Never diagnose or suggest medicine. When the mother states a "
    "symptom, call record_finding for it, then ask one follow-up question."
)
TOOL = ToolSpec(
    "record_finding",
    "Record a symptom the mother just stated, with her exact words.",
    {
        "type": "object",
        "properties": {
            "fact": {"type": "string", "description": "e.g. cough_days, convulsions, fast_breathing"},
            "value": {"description": "true/false or a number"},
            "quote": {"type": "string", "description": "the mother's words"},
        },
        "required": ["fact", "value", "quote"],
    },
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--provider")
    ap.add_argument("--model")
    ap.add_argument("--say", default="She has had a cough for four days and last night she had a fit.")
    args = ap.parse_args(argv)
    load_env_file()
    if args.provider:
        os.environ["CHAT_PROVIDER"] = args.provider
    if args.model:
        os.environ["CHAT_MODEL"] = args.model
    try:
        client = get_chat_client()
        print(f"provider={client.provider} model={client.model_id}")
        r = collect(client.stream(SYSTEM, [ChatMessage.user(args.say)], tools=[TOOL], max_tokens=300))
    except ChatError as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 1
    print(
        f"first token {r.first_token_ms} ms, total {r.total_ms} ms, tokens in/out {r.input_tokens}/{r.output_tokens}"
    )
    print(f"stop: {r.stop_reason}")
    print(f"text: {r.text!r}")
    for c in r.tool_calls:
        print(f"tool: {c.name}({c.arguments})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
