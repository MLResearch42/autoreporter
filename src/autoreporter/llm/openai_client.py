"""OpenAI SDK adapter (compatible with OpenAI, Gemini OpenAI-compat, vLLM, LiteLLM)."""

from __future__ import annotations

from typing import Any

import httpx
import openai

from autoreporter.config import LLMConfig
from autoreporter.llm.base import ChatMessage, LLMClient, LLMResponse


class OpenAILLMClient(LLMClient):
    """LLM client backed by the official `openai` Python SDK."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        verify: bool | str = config.ca_bundle if config.ca_bundle else config.verify_ssl
        self._http_client = httpx.Client(
            verify=verify,
            timeout=config.timeout,
            headers=config.extra_headers or None,
        )
        self._client = openai.OpenAI(
            api_key=config.resolved_api_key(),
            base_url=config.base_url,
            timeout=config.timeout,
            max_retries=config.max_retries,
            http_client=self._http_client,
        )

    @staticmethod
    def build_wire_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
        """Convert provider-agnostic messages into OpenAI Chat Completions wire format."""
        wire: list[dict[str, Any]] = []
        for msg in messages:
            if not msg.images:
                wire.append({"role": msg.role, "content": msg.text})
            else:
                parts: list[dict[str, Any]] = []
                if msg.text:
                    parts.append({"type": "text", "text": msg.text})
                for img in msg.images:
                    if img.label:
                        parts.append({"type": "text", "text": f"[Image: {img.label}]"})
                    b64, media = img.to_base64()
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{media};base64,{b64}",
                                "detail": "high",
                            },
                        }
                    )
                wire.append({"role": msg.role, "content": parts})
        return wire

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
        wire_messages = self.build_wire_messages(messages)
        kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": wire_messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.BadRequestError:
            if json_mode and "response_format" in kwargs:
                # Some OpenAI-compatible gateways/models reject response_format
                kwargs.pop("response_format", None)
                response = self._client.chat.completions.create(**kwargs)
            else:
                raise

        choice = response.choices[0]
        content = choice.message.content or ""
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else getattr(part, "text", "")
                for part in content
            )

        usage: dict[str, int] = {}
        if response.usage:
            usage = {
                "prompt_tokens": int(response.usage.prompt_tokens or 0),
                "completion_tokens": int(response.usage.completion_tokens or 0),
                "total_tokens": int(response.usage.total_tokens or 0),
            }
        return LLMResponse(text=content, model=response.model or target_model, usage=usage)
