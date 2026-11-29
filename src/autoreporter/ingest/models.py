"""Data models for ingested and profiled report inputs."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class DatasetProfile:
    """Deterministic statistical profile of a tabular dataset."""

    name: str
    rel_path: str
    row_count: int
    col_count: int
    columns: list[dict[str, Any]]
    top_correlations: list[dict[str, Any]] = field(default_factory=list)
    sample_head: str = ""
    sample_tail: str = ""

    def to_markdown(self) -> str:
        lines = [
            f"### Tabular Dataset: `{self.name}` (file: `{self.rel_path}`)",
            f"- **Shape:** {self.row_count:,} rows × {self.col_count} columns",
            "- **Columns:**",
        ]
        for col in self.columns:
            desc = f"  - `{col['name']}` ({col['dtype']}, missing: {col['missing_pct']:.1f}%"
            if "mean" in col:
                desc += (
                    f", min={col['min']}, p25={col['p25']}, median={col['median']}, "
                    f"mean={col['mean']}, p75={col['p75']}, max={col['max']}, std={col['std']}"
                )
            elif "top_values" in col:
                top_str = ", ".join(f"{k!r} ({v})" for k, v in col["top_values"])
                desc += f", unique={col['nunique']}, top: {top_str}"
            desc += ")"
            lines.append(desc)
        if self.top_correlations:
            corr_str = ", ".join(
                f"{c['col_a']} vs {c['col_b']}: r={c['r']:+.3f}" for c in self.top_correlations
            )
            lines.append(f"- **Strongest Numeric Correlations:** {corr_str}")
        if self.sample_head:
            lines.append(f"- **Sample First Rows:**\n```csv\n{self.sample_head.strip()}\n```")
        if self.sample_tail:
            lines.append(f"- **Sample Last Rows:**\n```csv\n{self.sample_tail.strip()}\n```")
        return "\n".join(lines)


@dataclass
class TextDocument:
    """Ingested narrative, Markdown, JSON, or ML experiment log document."""

    name: str
    rel_path: str
    kind: str
    char_count: int
    line_count: int
    content: str
    truncated: bool = False

    def to_markdown(self) -> str:
        note = " *(excerpted — full file available at path for Python scripts)*" if self.truncated else ""
        return (
            f"### Document: `{self.name}` ({self.kind}, {self.line_count:,} lines, file: `{self.rel_path}`){note}\n"
            f"```text\n{self.content.strip()}\n```"
        )


@dataclass
class ImageAsset:
    """User-supplied existing image (PNG/JPG/SVG) staged for direct inclusion."""

    name: str
    rel_path: str
    width: int | None = None
    height: int | None = None

    def to_markdown(self) -> str:
        dims = f" ({self.width}×{self.height}px)" if self.width and self.height else ""
        return f"- `{self.rel_path}`{dims} (user-provided figure `{self.name}`)"


@dataclass
class DataBundle:
    """Normalized collection of all inputs staged inside the report build workspace."""

    workdir: Path
    datasets: list[DatasetProfile] = field(default_factory=list)
    documents: list[TextDocument] = field(default_factory=list)
    images: list[ImageAsset] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_prompt_context(self) -> str:
        sections: list[str] = []
        if self.datasets:
            sections.append("## Tabular Datasets\n" + "\n\n".join(d.to_markdown() for d in self.datasets))
        if self.documents:
            sections.append("## Narrative, Markdown & Log Inputs\n" + "\n\n".join(d.to_markdown() for d in self.documents))
        if self.images:
            sections.append(
                "## User-Supplied Images (available to embed directly via `#figure_block`)\n"
                + "\n".join(img.to_markdown() for img in self.images)
            )
        if not sections:
            return "(No structured input data provided.)"
        return "\n\n---\n\n".join(sections)
