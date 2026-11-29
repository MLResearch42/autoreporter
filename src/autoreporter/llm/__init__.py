"""LLM client abstractions for OpenAI and Anthropic SDKs."""

from autoreporter.llm.anthropic_client import AnthropicLLMClient
from autoreporter.llm.base import (
    ChatMessage,
    ImageInput,
    LLMClient,
    LLMResponse,
    extract_code_block,
    extract_json_payload,
)
from autoreporter.llm.factory import create_llm_client
from autoreporter.llm.openai_client import OpenAILLMClient

__all__ = [
    "AnthropicLLMClient",
    "ChatMessage",
    "ImageInput",
    "LLMClient",
    "LLMResponse",
    "OpenAILLMClient",
    "create_llm_client",
    "extract_code_block",
    "extract_json_payload",
]
