"""Chat model for the talking agent (Saans Didi), behind one interface so the provider is a config change.

Providers: OpenRouter (while Bedrock is unavailable), Amazon Bedrock (ConverseStream), and a scripted fake for
tests. Pick with ``CHAT_PROVIDER`` / ``CHAT_MODEL`` (see ``saans.chat.config`` and ``backend/.env.example``).

MedGemma is not behind this interface: it stays a SageMaker endpoint called as a tool (``saans.llm``).
"""

from saans.chat.types import (
    ChatClient,
    ChatError,
    ChatMessage,
    ChatResult,
    Done,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolSpec,
    collect,
)

__all__ = [
    "ChatClient",
    "ChatError",
    "ChatMessage",
    "ChatResult",
    "Done",
    "TextDelta",
    "ToolCall",
    "ToolResult",
    "ToolSpec",
    "collect",
]
