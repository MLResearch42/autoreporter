"""Theme registry, token schemas, and workspace staging for curated Typst themes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from pydantic import BaseModel, Field


class ThemeColors(BaseModel):
    bg: str
    surface: str
    surface_alt: str
    ink: str
    ink_muted: str
    primary: str
    accent: str
    border: str
    success: str
    warning: str
    danger: str
    cover_bg: str
    cover_ink: str
    cover_muted: str
    cover_accent: str
    chart_palette: list[str] = Field(min_length=5)


class ThemeFonts(BaseModel):
    heading: str
    body: str
    mono: str


class ThemeLayout(BaseModel):
    page_margin_x: str = "0.78in"
    page_margin_y: str = "0.82in"
    page_margin_right: str | None = None  # wider right margin (sidenotes); defaults to page_margin_x
    body_size: str = "9.8pt"
    leading: str = "0.68em"
    radius: str = "4pt"
    cover_style: str = "full_bleed"
    dark_body: bool = False


class ThemeSpec(BaseModel):
    """Complete metadata & design tokens for a curated AutoReporter theme."""

    id: str
    name: str
    tagline: str
    category: str
    best_for: str
    colors: ThemeColors
    fonts: ThemeFonts
    layout: ThemeLayout
    brief: str


class ThemeRegistry:
    """Discovers, validates, and stages bundled Typst themes."""

    def __init__(self, themes_root: Path | None = None) -> None:
        self.themes_root = (themes_root or Path(__file__).resolve().parent).resolve()
        self._cache: dict[str, ThemeSpec] = {}
        self._load_all()

    def _load_all(self) -> None:
        for entry in sorted(self.themes_root.iterdir()):
            if not entry.is_dir():
                continue
            tokens_file = entry / "tokens.json"
            typ_file = entry / "theme.typ"
            if tokens_file.is_file() and typ_file.is_file():
                data = json.loads(tokens_file.read_text(encoding="utf-8"))
                spec = ThemeSpec.model_validate(data)
                self._cache[spec.id] = spec

    def list_themes(self) -> list[ThemeSpec]:
        return list(self._cache.values())

    def theme_ids(self) -> list[str]:
        return list(self._cache.keys())

    def get(self, theme_id: str) -> ThemeSpec:
        key = theme_id.strip().lower()
        if key not in self._cache:
            available = ", ".join(self.theme_ids())
            raise KeyError(f"Unknown theme {theme_id!r}. Available themes: {available}")
        return self._cache[key]

    def theme_dir(self, theme_id: str) -> Path:
        spec = self.get(theme_id)
        return self.themes_root / spec.id

    def stage_into(self, theme_id: str, workdir: Path, page_size: str = "letter") -> ThemeSpec:
        """Copy base_components.typ, theme.typ, tokens.json, and ar_theme.py into workdir."""
        spec = self.get(theme_id)
        workdir.mkdir(parents=True, exist_ok=True)
        src_dir = self.theme_dir(spec.id)

        base_typ = self.themes_root / "base_components.typ"
        shutil.copy2(base_typ, workdir / "base_components.typ")
        shutil.copy2(src_dir / "theme.typ", workdir / "theme.typ")
        shutil.copy2(src_dir / "tokens.json", workdir / "tokens.json")

        # Write a tiny zero-dependency helper that LLM chart scripts can `import ar_theme`
        from autoreporter.themes.mpl_bridge import render_chart_helper_module

        (workdir / "ar_theme.py").write_text(
            render_chart_helper_module(spec, page_size),
            encoding="utf-8",
        )
        return spec

    def format_catalog_for_llm(self) -> str:
        """Compact summary of all available themes for `theme='auto'` selection."""
        lines = []
        for spec in self.list_themes():
            lines.append(
                f"- `{spec.id}` ({spec.name} — {spec.category}): {spec.tagline}. Best for: {spec.best_for}"
            )
        return "\n".join(lines)
