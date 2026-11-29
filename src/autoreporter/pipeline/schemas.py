"""Structured Pydantic schemas exchanged between pipeline stages."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PlannedChart(BaseModel):
    """Specification for a single chart to be generated via Python/Matplotlib as SVG."""

    id: str = Field(description="Short snake_case identifier, e.g. 'model_f1_comparison'.")
    output_svg: str = Field(description="Relative output SVG path, e.g. 'charts/model_f1_comparison.svg'.")
    title: str
    chart_type: str = Field(description="e.g. 'grouped_bar', 'line_trend', 'scatter', 'heatmap', 'horizontal_bar'.")
    source_files: list[str] = Field(default_factory=list, description="Relative paths under data/ used to build the chart.")
    description: str = Field(description="Exact data encoding, axes, annotations, and visual story.")
    aspect_ratio: str = Field(default="16:7", description="Recommended width:height ratio, e.g. '16:7' or '4:3'.")


class PlannedTable(BaseModel):
    """Specification for a verified summary CSV table to render via Typst #styled_table(csv(...))."""

    id: str = Field(description="Short snake_case identifier, e.g. 'cohort_summary'.")
    output_csv: str = Field(description="Relative output CSV path, e.g. 'tables/cohort_summary.csv'.")
    caption: str
    source_files: list[str] = Field(default_factory=list)
    description: str = Field(description="Exact columns, grouping, rounding, and rows to compute.")


class PlannedSection(BaseModel):
    """Editorial blueprint for one report section."""

    kicker: str = Field(description="Short uppercase kicker, e.g. '01 / PERFORMANCE'.")
    title: str
    lead: str = Field(description="1-sentence section deck/summary.")
    key_points: list[str] = Field(default_factory=list)
    chart_ids: list[str] = Field(default_factory=list)
    table_ids: list[str] = Field(default_factory=list)
    recommended_components: list[str] = Field(
        default_factory=list,
        description="Suggested Typst components: kpi_strip, callout, two_col, pull_quote, sidenote, styled_table, figure_block.",
    )


class ReportPlan(BaseModel):
    """Stage 2 output: complete editorial & visual plan for the report."""

    chosen_theme: str = Field(description="Theme ID selected (matches requested theme or best fit when 'auto').")
    title: str
    subtitle: str
    kicker: str = Field(default="Technical Report")
    abstract: str = Field(description="2-3 sentence executive abstract for the cover page.")
    use_compact_cover: bool = Field(
        default=False,
        description="True for 1-2 page briefs where a compact masthead fits better than a full cover page.",
    )
    executive_takeaway: str = Field(description="Single bold headline sentence for the Executive Summary.")
    executive_bullets: list[str] = Field(min_length=2, max_length=6)
    sections: list[PlannedSection] = Field(min_length=1)
    charts: list[PlannedChart] = Field(default_factory=list)
    tables: list[PlannedTable] = Field(default_factory=list)
    target_pages: int = Field(ge=1, le=50)
    editorial_notes: str = Field(default="", description="Pacing, density, and visual storytelling strategy.")


class GeneratedArtifactScript(BaseModel):
    """A single Python script producing one or more SVG charts and/or verified CSV tables."""

    script_name: str = Field(description="Filename ending in .py, e.g. 'build_artifacts.py'.")
    expected_outputs: list[str] = Field(
        description="Relative paths produced by this script (e.g. 'charts/foo.svg', 'tables/bar.csv')."
    )
    python_code: str = Field(description="Complete, self-contained runnable Python script.")


class ArtifactScriptBatch(BaseModel):
    """Stage 3 output: Python scripts to compute verified tables and render theme-matched SVG charts."""

    scripts: list[GeneratedArtifactScript] = Field(default_factory=list)


class PageIssue(BaseModel):
    """One concrete visual, layout, or editorial defect spotted during Stage 6 Visual QA."""

    page: int = Field(ge=1)
    severity: Literal["high", "medium", "low"]
    target: Literal["typst", "chart"]
    chart_svg_path: str | None = Field(
        default=None,
        description="If target == 'chart', the relative path e.g. 'charts/foo.svg' to regenerate.",
    )
    description: str
    concrete_fix: str


class VisualReview(BaseModel):
    """Stage 6 output: structured Vision LLM critique of the compiled PDF pages."""

    overall_score: float = Field(ge=1.0, le=10.0)
    passed: bool = Field(
        description="True only if there are NO high-severity layout/overflow/legibility defects and visual polish is publication-grade (>= 8.0)."
    )
    summary: str
    issues: list[PageIssue] = Field(default_factory=list)
