"""Unit tests for LLMConfig and OpenAI / Anthropic wire formatting."""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image
from pydantic import BaseModel

from autoreporter.config import LLMConfig
from autoreporter.llm.anthropic_client import AnthropicLLMClient
from autoreporter.llm.base import (
    ChatMessage,
    ImageInput,
    LLMClient,
    LLMResponse,
    extract_code_block,
    extract_json_payload,
)
from autoreporter.llm.openai_client import OpenAILLMClient


def _sample_png(width: int = 200, height: int = 100) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(30, 80, 140)).save(buf, format="PNG")
    return buf.getvalue()


def test_provider_resolution_auto_and_overrides():
    cfg_claude = LLMConfig(provider="auto", model="claude-opus-4-5", api_key="k")
    assert cfg_claude.resolved_provider() == "anthropic"

    cfg_gpt = LLMConfig(provider="auto", model="gpt-5.4", api_key="k")
    assert cfg_gpt.resolved_provider() == "openai"

    cfg_gemini = LLMConfig(
        provider="auto",
        model="gemini-2.5-flash",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        api_key="k",
    )
    assert cfg_gemini.resolved_provider() == "openai"

    # Explicit override for Claude behind an OpenAI-compatible proxy
    cfg_proxy = LLMConfig(
        provider="openai",
        model="claude-opus-4-5",
        base_url="https://internal-gateway.corp/v1",
        api_key="k",
    )
    assert cfg_proxy.resolved_provider() == "openai"


def test_image_downscaling_and_base64():
    big_png = _sample_png(3000, 1500)
    img = ImageInput(data=big_png, label="Page 1")
    b64, media = img.to_base64(max_edge=1568)
    assert media == "image/png"
    decoded = Image.open(io.BytesIO(base64.b64decode(b64)))
    assert max(decoded.size) == 1568
    assert decoded.size[0] > decoded.size[1]


def test_openai_wire_messages_multimodal():
    msgs = [
        ChatMessage(role="system", text="Be helpful."),
        ChatMessage(
            role="user",
            text="Review this page.",
            images=[ImageInput(data=_sample_png(), label="Page 1")],
        ),
    ]
    wire = OpenAILLMClient.build_wire_messages(msgs)
    assert wire[0] == {"role": "system", "content": "Be helpful."}
    assert wire[1]["role"] == "user"
    parts = wire[1]["content"]
    assert parts[0] == {"type": "text", "text": "Review this page."}
    assert parts[1] == {"type": "text", "text": "[Image: Page 1]"}
    assert parts[2]["type"] == "image_url"
    assert parts[2]["image_url"]["url"].startswith("data:image/png;base64,")
    assert parts[2]["image_url"]["detail"] == "high"


def test_anthropic_wire_payload_multimodal():
    msgs = [
        ChatMessage(role="system", text="System rule 1."),
        ChatMessage(role="system", text="System rule 2."),
        ChatMessage(
            role="user",
            text="Inspect layout.",
            images=[ImageInput(data=_sample_png(), label="Page 1")],
        ),
    ]
    system_prompt, wire = AnthropicLLMClient.build_wire_payload(msgs)
    assert system_prompt == "System rule 1.\n\nSystem rule 2."
    assert len(wire) == 1
    blocks = wire[0]["content"]
    assert blocks[0] == {"type": "text", "text": "Inspect layout."}
    assert blocks[1] == {"type": "text", "text": "[Image: Page 1]"}
    assert blocks[2]["type"] == "image"
    assert blocks[2]["source"]["type"] == "base64"
    assert blocks[2]["source"]["media_type"] == "image/png"
    assert len(blocks[2]["source"]["data"]) > 20


def test_extract_json_and_code_helpers():
    raw = 'Here is the plan:\n```json\n{"title": "Q4 Report", "pages": 4}\n```\nDone.'
    assert extract_json_payload(raw) == {"title": "Q4 Report", "pages": 4}

    code = "Sure:\n```typst\n= Heading\nBody\n```"
    assert extract_code_block(code, "typst") == "= Heading\nBody"


class _DummySchema(BaseModel):
    title: str
    count: int


class _FlakyClient(LLMClient):
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages, *, model=None, temperature=None, max_tokens=None, json_mode=False):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(text="not valid json", model="mock")
        return LLMResponse(text='{"title": "Recovered", "count": 3}', model="mock")


def test_complete_json_auto_repair():
    client = _FlakyClient()
    parsed = client.complete_json([ChatMessage(role="user", text="Give JSON")], _DummySchema)
    assert parsed.title == "Recovered"
    assert parsed.count == 3
    assert client.calls == 2


def test_missing_api_key_raises(monkeypatch):
    for var in ("AUTOREPORTER_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    cfg = LLMConfig(provider="openai", model="gpt-4o", api_key=None)
    with pytest.raises(ValueError, match="No API key configured"):
        cfg.resolved_api_key()
