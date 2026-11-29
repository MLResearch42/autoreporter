"""Stage 2: Editorial Planner (resolves theme='auto' and designs the ReportPlan)."""

from __future__ import annotations

from autoreporter.config import BrandingConfig, LLMConfig
from autoreporter.ingest.models import DataBundle
from autoreporter.llm.base import ChatMessage, LLMClient
from autoreporter.pipeline.prompts import PLANNER_SYSTEM_PROMPT
from autoreporter.pipeline.schemas import ReportPlan
from autoreporter.themes.registry import ThemeRegistry


def build_report_plan(
    *,
    llm: LLMClient,
    llm_config: LLMConfig,
    bundle: DataBundle,
    registry: ThemeRegistry,
    theme: str,
    prompt: str | None,
    audience: str,
    tone: str | None,
    max_pages: int | None,
    include_charts: bool,
    branding: BrandingConfig,
) -> ReportPlan:
    """Invoke the Planner LLM to design the structure, charts, tables, and theme choice."""
    auto_theme = theme.strip().lower() == "auto"
    if auto_theme:
        theme_section = (
            "## Theme Selection (`theme='auto'`)\n"
            "Select the single best-fitting theme ID from the catalog below and put its exact ID in `chosen_theme`:\n"
            + registry.format_catalog_for_llm()
        )
    else:
        spec = registry.get(theme)
        theme_section = (
            f"## Active Design Theme (FIXED — set `chosen_theme` to `{spec.id}`)\n"
            f"- **Name:** {spec.name} ({spec.category})\n"
            f"- **Style:** {spec.tagline}\n"
            f"- **Editorial Guidance:** {spec.brief}"
        )

    constraints = [
        f"- **Target Audience:** {audience}",
        f"- **Tone:** {tone or 'Match audience and theme naturally'}",
        f"- **Page Budget:** {f'Maximum {max_pages} pages (strictly respect this)' if max_pages else 'Auto (typically 3-6 pages depending on richness of data)'}",
        f"- **Charts Enabled:** {'Yes — plan 2-4 crisp, high-signal SVG charts (or 1-2 for a brief)' if include_charts else 'No — set charts to []'}",
    ]
    if branding.title:
        constraints.append(f"- **Fixed Title:** {branding.title}")
    if branding.subtitle:
        constraints.append(f"- **Fixed Subtitle:** {branding.subtitle}")
    if max_pages is not None and max_pages <= 2:
        constraints.append("- **Cover Style:** Set `use_compact_cover: true` so page 1 begins immediately with content.")

    user_sections = [
        "## User Instructions\n" + (prompt.strip() if prompt else "Analyze the provided project materials and produce a compelling, comprehensive, executive-ready report."),
        "## Report Constraints\n" + "\n".join(constraints),
        theme_section,
        "## Input Data & Context\n" + bundle.to_prompt_context(),
    ]

    messages = [
        ChatMessage(role="system", text=PLANNER_SYSTEM_PROMPT),
        ChatMessage(role="user", text="\n\n".join(user_sections)),
    ]

    plan = llm.complete_json(
        messages,
        ReportPlan,
        model=llm_config.model,
        temperature=llm_config.temperature,
    )

    # Enforce hard overrides cleanly
    if not auto_theme:
        plan.chosen_theme = registry.get(theme).id
    elif plan.chosen_theme not in registry.theme_ids():
        plan.chosen_theme = registry.theme_ids()[0]

    if branding.title:
        plan.title = branding.title
    if branding.subtitle:
        plan.subtitle = branding.subtitle
    if not include_charts:
        plan.charts = []
    if max_pages is not None:
        plan.target_pages = min(plan.target_pages, max_pages)

    return plan
