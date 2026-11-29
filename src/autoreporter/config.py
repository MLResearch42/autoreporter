"""Configuration and result models for AutoReporter."""

from __future__ import annotations

import os
from datetime import date as _date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class LLMConfig(BaseModel):
    """Configuration for connecting to an OpenAI- or Anthropic-compatible LLM endpoint."""

    provider: Literal["auto", "openai", "anthropic"] = Field(
        default_factory=lambda: os.environ.get("AUTOREPORTER_PROVIDER", "auto").lower()  # type: ignore[arg-type]
    )
    model: str = Field(
        default_factory=lambda: os.environ.get("AUTOREPORTER_MODEL", "gpt-4o")
    )
    base_url: str | None = Field(
        default_factory=lambda: os.environ.get("AUTOREPORTER_BASE_URL") or None
    )
    api_key: str | None = Field(
        default=None,
        description="API key. Falls back to AUTOREPORTER_API_KEY or provider env vars.",
    )
    vision_model: str | None = Field(
        default_factory=lambda: os.environ.get("AUTOREPORTER_VISION_MODEL") or None,
        description="Optional separate model name for Visual QA; defaults to `model`.",
    )
    ca_bundle: str | None = Field(
        default_factory=lambda: os.environ.get("AUTOREPORTER_CA_BUNDLE") or None,
        description="Optional path to corporate TLS CA bundle PEM file.",
    )
    verify_ssl: bool = Field(default=True)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    timeout: float = Field(default=180.0, gt=0)
    max_retries: int = Field(default=3, ge=0)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=8192, gt=0)

    @field_validator("provider", mode="before")
    @classmethod
    def _normalize_provider(cls, value: Any) -> str:
        if isinstance(value, str):
            val = value.strip().lower()
            if val in {"auto", "openai", "anthropic"}:
                return val
        raise ValueError(f"provider must be 'auto', 'openai', or 'anthropic', got {value!r}")

    def resolved_provider(self) -> Literal["openai", "anthropic"]:
        """Resolve 'auto' into either 'openai' or 'anthropic'."""
        if self.provider != "auto":
            return self.provider
        if self.base_url:
            lower_url = self.base_url.lower().rstrip("/")
            if "anthropic" in lower_url:
                return "anthropic"
            # OpenAI-compatible proxies (Gemini OpenAI-compat, LiteLLM, vLLM, internal gateways).
            # The Anthropic SDK appends `/v1/messages` itself, so a base_url ending in `/v1` is an
            # OpenAI-style endpoint even when it serves `claude-*` model names.
            if "openai" in lower_url or lower_url.endswith("/v1"):
                return "openai"
        if self.model.lower().startswith("claude"):
            return "anthropic"
        return "openai"

    def _looks_like_gemini(self) -> bool:
        url = (self.base_url or "").lower()
        return "generativelanguage.googleapis.com" in url or self.model.lower().startswith("gemini")

    def resolved_api_key(self) -> str:
        """Resolve the API key from explicit config or environment variables."""
        if self.api_key:
            return self.api_key
        env_key = os.environ.get("AUTOREPORTER_API_KEY")
        if env_key:
            return env_key
        provider = self.resolved_provider()
        if provider == "anthropic":
            for name in ("ANTHROPIC_API_KEY",):
                val = os.environ.get(name)
                if val:
                    return val
        else:
            # Never ship an OpenAI key to Google (or vice versa) when both are set.
            names = (
                ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY")
                if self._looks_like_gemini()
                else ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
            )
            for name in names:
                val = os.environ.get(name)
                if val:
                    return val
        raise ValueError(
            "No API key configured. Pass `api_key` in LLMConfig or set "
            "AUTOREPORTER_API_KEY (or OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY)."
        )

    def resolved_vision_model(self) -> str:
        """Return the model name to use for vision-based review stages."""
        return self.vision_model or self.model


class BrandingConfig(BaseModel):
    """Optional report metadata, branding, and closed-network handling banners."""

    title: str | None = None
    subtitle: str | None = None
    author: str | None = None
    organization: str | None = None
    report_date: str = Field(default_factory=lambda: _date.today().strftime("%B %d, %Y"))
    logo_path: str | Path | None = None
    classification: str | None = Field(
        default=None,
        description="Optional classification/handling banner shown in headers/footers (e.g. 'INTERNAL USE ONLY').",
    )


class QARoundResult(BaseModel):
    """Summary of a single Visual QA review iteration."""

    round_number: int
    score: float
    passed: bool
    summary: str
    issue_count: int
    applied_typst_patch: bool = False
    rebuilt_charts: list[str] = Field(default_factory=list)


class ReportResult(BaseModel):
    """Structured result returned by `generate_report`."""

    pdf_path: Path
    page_count: int
    theme: str
    title: str
    typst_source_path: Path | None = None
    chart_paths: list[Path] = Field(default_factory=list)
    table_paths: list[Path] = Field(default_factory=list)
    intermediates_dir: Path | None = None
    plan: dict[str, Any] | None = None
    qa_score: float | None = None
    qa_history: list[QARoundResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
