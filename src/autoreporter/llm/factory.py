"""Factory for creating OpenAI or Anthropic LLM clients."""

from __future__ import annotations

from autoreporter.config import LLMConfig
from autoreporter.llm.anthropic_client import AnthropicLLMClient
from autoreporter.llm.base import LLMClient
from autoreporter.llm.openai_client import OpenAILLMClient


def create_llm_client(config: LLMConfig) -> LLMClient:
    """Instantiate the appropriate SDK-backed LLM client from config."""
    provider = config.resolved_provider()
    if provider == "anthropic":
        return AnthropicLLMClient(config)
    return OpenAILLMClient(config)
