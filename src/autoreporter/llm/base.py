"""Provider-agnostic LLM & multimodal vision interface."""

from __future__ import annotations

import base64
import io
import json
import re
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeVar

from PIL import Image
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


def build_httpx_verify(ca_bundle: str | None, verify_ssl: bool) -> bool | ssl.SSLContext:
    """Build the ``verify`` argument for ``httpx.Client`` (corporate CA bundles supported).

    Passing a CA bundle *path string* to httpx is deprecated (httpx >= 0.28), so an explicit
    ``SSLContext`` is created instead. A missing bundle path fails fast with a clear message rather
    than surfacing later as an opaque TLS handshake error.
    """
    if not verify_ssl:
        return False
    if ca_bundle:
        bundle = Path(ca_bundle).expanduser()
        if not bundle.exists():
            raise FileNotFoundError(f"CA bundle not found: {bundle}")
        if bundle.is_dir():
            return ssl.create_default_context(capath=str(bundle))
        return ssl.create_default_context(cafile=str(bundle))
    return True


@dataclass
class ImageInput:
    """An image attached to a multimodal LLM message (serialized as base64)."""

    data: bytes
    media_type: str = "image/png"
    label: str | None = None

    def to_base64(self, max_edge: int = 1568) -> tuple[str, str]:
        """Downscale if larger than `max_edge` px on longest side and return (b64, media_type)."""
        raw = self.data
        media = self.media_type
        try:
            with Image.open(io.BytesIO(raw)) as img:
                w, h = img.size
                longest = max(w, h)
                if longest > max_edge:
                    scale = max_edge / float(longest)
                    new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
                    resized = img.resize(new_size, Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    resized.save(buf, format="PNG", optimize=True)
                    raw = buf.getvalue()
                    media = "image/png"
        except Exception:
            # If bytes are already encoded or non-PIL format, send as-is
            pass
        return base64.b64encode(raw).decode("ascii"), media


@dataclass
class ChatMessage:
    """Provider-agnostic chat message with optional image attachments."""

    role: Literal["system", "user", "assistant"]
    text: str
    images: list[ImageInput] = field(default_factory=list)


@dataclass
class LLMResponse:
    """Normalized LLM text response."""

    text: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    truncated: bool = False  # True when generation stopped because it hit max_tokens


def extract_json_payload(text: str) -> Any:
    """Extract a JSON object or array from raw LLM text (including ```json fences)."""
    stripped = text.strip()
    # Direct parse first
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Look for fenced ```json ... ``` or ``` ... ``` blocks
    fenced = re.findall(r"```(?:json)?\s*\n([\s\S]*?)```", stripped, flags=re.IGNORECASE)
    for candidate in fenced:
        try:
            return json.loads(candidate.strip())
        except json.JSONDecodeError:
            continue

    # Fallback: find outermost { ... } or [ ... ]
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = stripped.find(open_ch)
        end = stripped.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError(f"Could not extract valid JSON from LLM response:\n{stripped[:600]}")


_FENCE_LINE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+.#-]*)\s*$")
_LANG_ALIASES: dict[str, set[str]] = {
    "typst": {"typst", "typ"},
    "python": {"python", "py", "python3"},
    "json": {"json"},
}


def _parse_fenced_blocks(text: str) -> list[tuple[str, str]]:
    """Return ``(language, body)`` for each top-level fenced block, honouring nested fences.

    Typst documents legitimately contain their own raw blocks (```` ```python ... ``` ````), so a
    naive non-greedy regex would cut ``report.typ`` off at the first inner fence. Inner fences that
    open with a language tag are tracked as nested; a bare fence closes the innermost open block.
    A block left unclosed (e.g. the response hit ``max_tokens``) runs to the end of the text.
    """
    lines = text.splitlines()
    blocks: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        opening = _FENCE_LINE.match(lines[i])
        if not opening:
            i += 1
            continue
        fence, lang = opening.group(1), opening.group(2).lower()
        body: list[str] = []
        depth = 0
        j = i + 1
        while j < len(lines):
            inner = _FENCE_LINE.match(lines[j])
            if inner and inner.group(1)[0] == fence[0]:
                if inner.group(2):
                    depth += 1
                elif depth > 0:
                    depth -= 1
                elif len(inner.group(1)) >= len(fence):
                    break
            body.append(lines[j])
            j += 1
        blocks.append((lang, "\n".join(body)))
        i = j + 1
    return blocks


def extract_code_block(text: str, language: str | None = None) -> str:
    """Extract code from a markdown fenced block, or return trimmed text if unfenced."""
    stripped = text.strip()
    blocks = [(lang, body.strip()) for lang, body in _parse_fenced_blocks(stripped)]
    blocks = [(lang, body) for lang, body in blocks if body]
    if language:
        wanted = _LANG_ALIASES.get(language.lower(), {language.lower()})
        matching = [body for lang, body in blocks if lang in wanted]
        if matching:
            return matching[-1]
    if blocks:
        return blocks[-1][1]
    return stripped


class LLMClient(ABC):
    """Abstract interface implemented by OpenAI and Anthropic SDK adapters."""

    @abstractmethod
    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Execute a chat completion (text or multimodal)."""

    def complete_json(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        """Request structured JSON matching a Pydantic model, with one automatic repair retry."""
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        augmented = list(messages)
        schema_note = (
            "\n\nRespond ONLY with a valid JSON object strictly conforming to this JSON Schema "
            "(no markdown prose outside the JSON):\n"
            f"```json\n{schema_json}\n```"
        )
        if augmented and augmented[-1].role == "user":
            last = augmented[-1]
            augmented[-1] = ChatMessage(
                role=last.role,
                text=last.text + schema_note,
                images=last.images,
            )
        else:
            augmented.append(ChatMessage(role="user", text=schema_note.strip()))

        resp = self.complete(
            augmented,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        try:
            payload = extract_json_payload(resp.text)
            return schema.model_validate(payload)
        except (ValueError, ValidationError) as err:
            # One targeted repair pass
            repair_messages = [
                *augmented,
                ChatMessage(role="assistant", text=resp.text),
                ChatMessage(
                    role="user",
                    text=(
                        f"Your previous response failed JSON schema validation with error:\n{err}\n\n"
                        "Return ONLY a corrected valid JSON object matching the schema."
                    ),
                ),
            ]
            repair_resp = self.complete(
                repair_messages,
                model=model,
                temperature=0.0,
                max_tokens=max_tokens,
                json_mode=True,
            )
            payload = extract_json_payload(repair_resp.text)
            return schema.model_validate(payload)
