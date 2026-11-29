"""OpenAI SDK adapter (compatible with OpenAI, Gemini OpenAI-compat, vLLM, LiteLLM)."""

from __future__ import annotations

from typing import Any

import openai

from autoreporter.config import LLMConfig
from autoreporter.llm.base import ChatMessage, LLMClient, LLMResponse, build_httpx_verify

# Maximum number of parameter-compatibility downgrades attempted for a single request.
_MAX_PARAM_ADJUSTMENTS = 3


def _adjust_kwargs_for_bad_request(
    kwargs: dict[str, Any], error: openai.BadRequestError
) -> str | None:
    """Mutate ``kwargs`` to work around a parameter the endpoint/model rejected.

    Returns a short tag describing the adjustment, or ``None`` if nothing applicable was found.
    Handles the common incompatibilities across OpenAI reasoning models (o1/o3/o4/gpt-5:
    ``max_completion_tokens`` only, fixed temperature) and OpenAI-compatible gateways that do not
    implement ``response_format``.
    """
    body = getattr(error, "body", None)
    param = ""
    if isinstance(body, dict):
        err_obj = body.get("error", body)
        if isinstance(err_obj, dict):
            param = str(err_obj.get("param") or "")
    msg = f"{error} {param}".lower()

    if "max_tokens" in kwargs and ("max_completion_tokens" in msg or param == "max_tokens"):
        kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
        return "max_completion_tokens"
    if "temperature" in kwargs and "temperature" in msg:
        kwargs.pop("temperature")
        return "temperature"
    if "response_format" in kwargs and (
        "response_format" in msg or "json_object" in msg or "json mode" in msg
    ):
        kwargs.pop("response_format")
        return "response_format"
    if "response_format" in kwargs:
        # Generic 400 from a gateway while in JSON mode: JSON mode is the most likely culprit and
        # the prompt already demands JSON, so dropping it is safe. Not remembered for later calls
        # because the 400 may have had an unrelated cause (e.g. context length).
        kwargs.pop("response_format")
        return "response_format_unconfirmed"
    return None


class OpenAILLMClient(LLMClient):
    """LLM client backed by the official `openai` Python SDK."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        # Use the SDK's own client class: newer SDK majors are built on `httpx2` and reject (or
        # fail mid-request with) a plain `httpx.Client`. DefaultHttpxClient also keeps the SDK's
        # connection-pool / redirect defaults.
        self._http_client = openai.DefaultHttpxClient(
            verify=build_httpx_verify(config.ca_bundle, config.verify_ssl),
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
        # Per-model parameter downgrades learned from earlier 400 responses, so later calls in the
        # pipeline do not pay for the same failed request again.
        self._learned_adjustments: dict[str, set[str]] = {}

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

    @staticmethod
    def _apply_learned(kwargs: dict[str, Any], learned: set[str]) -> None:
        if "max_completion_tokens" in learned and "max_tokens" in kwargs:
            kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
        if "temperature" in learned:
            kwargs.pop("temperature", None)
        if "response_format" in learned:
            kwargs.pop("response_format", None)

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

        learned = self._learned_adjustments.setdefault(target_model, set())
        self._apply_learned(kwargs, learned)

        adjustments = 0
        while True:
            try:
                response = self._client.chat.completions.create(**kwargs)
                break
            except openai.BadRequestError as err:
                if adjustments >= _MAX_PARAM_ADJUSTMENTS:
                    raise
                tag = _adjust_kwargs_for_bad_request(kwargs, err)
                if tag is None:
                    raise
                learned.add(tag)
                adjustments += 1

        if not response.choices:
            raise RuntimeError(
                f"LLM endpoint returned no choices for model {target_model!r} "
                "(possibly blocked by a content filter or gateway policy)."
            )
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
        return LLMResponse(
            text=content,
            model=response.model or target_model,
            usage=usage,
            truncated=getattr(choice, "finish_reason", None) == "length",
        )
