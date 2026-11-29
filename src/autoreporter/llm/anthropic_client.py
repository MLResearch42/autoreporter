"""Anthropic SDK adapter (supports Anthropic API and Anthropic-compatible gateways)."""

from __future__ import annotations

from typing import Any

import anthropic
import httpx

from autoreporter.config import LLMConfig
from autoreporter.llm.base import ChatMessage, LLMClient, LLMResponse


class AnthropicLLMClient(LLMClient):
    """LLM client backed by the official `anthropic` Python SDK."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        verify: bool | str = config.ca_bundle if config.ca_bundle else config.verify_ssl
        self._http_client = httpx.Client(
            verify=verify,
            timeout=config.timeout,
            headers=config.extra_headers or None,
        )
        client_kwargs: dict[str, Any] = {
            "api_key": config.resolved_api_key(),
            "timeout": config.timeout,
            "max_retries": config.max_retries,
            "http_client": self._http_client,
        }
        if config.base_url:
            client_kwargs["base_url"] = config.base_url
        self._client = anthropic.Anthropic(**client_kwargs)

    @staticmethod
    def build_wire_payload(messages: list[ChatMessage]) -> tuple[str | None, list[dict[str, Any]]]:
        """Convert provider-agnostic messages into Anthropic (system, messages) format."""
        system_parts: list[str] = []
        wire: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "system":
                if msg.text:
                    system_parts.append(msg.text)
                continue
            if not msg.images:
                wire.append({"role": msg.role, "content": msg.text})
            else:
                blocks: list[dict[str, Any]] = []
                if msg.text:
                    blocks.append({"type": "text", "text": msg.text})
                for img in msg.images:
                    if img.label:
                        blocks.append({"type": "text", "text": f"[Image: {img.label}]"})
                    b64, media = img.to_base64()
                    blocks.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media,
                                "data": b64,
                            },
                        }
                    )
                wire.append({"role": msg.role, "content": blocks})
        system_prompt = "\n\n".join(system_parts) if system_parts else None
        return system_prompt, wire

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        target_model = model or self.config.model
        system_prompt, wire_messages = self.build_wire_payload(messages)
        kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": wire_messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
        }
        if system_prompt:
            kwargs["system"] = system_prompt

        response = self._client.messages.create(**kwargs)
        text_parts: list[str] = []
        for block in response.content:
            if getattr(block, "type", None) == "text":
                text_parts.append(getattr(block, "text", ""))
        content = "\n".join(text_parts)

        usage: dict[str, int] = {}
        if response.usage:
            in_tok = int(getattr(response.usage, "input_tokens", 0) or 0)
            out_tok = int(getattr(response.usage, "output_tokens", 0) or 0)
            usage = {
                "prompt_tokens": in_tok,
                "completion_tokens": out_tok,
                "total_tokens": in_tok + out_tok,
            }
        return LLMResponse(text=content, model=response.model or target_model, usage=usage)
