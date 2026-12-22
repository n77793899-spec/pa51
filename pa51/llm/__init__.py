"""LLM 客户端与并发网关。"""
from .client import (
    ROUTER_SYSTEM_PROMPT,
    ChatClient,
    ChatResult,
    MockChatClient,
    OpenAICompatClient,
    build_router_messages,
    create_client,
    parse_router_output,
)
from .gateway import LLMGateway

__all__ = [
    "ROUTER_SYSTEM_PROMPT",
    "ChatClient",
    "ChatResult",
    "LLMGateway",
    "MockChatClient",
    "OpenAICompatClient",
    "build_router_messages",
    "create_client",
    "parse_router_output",
]
