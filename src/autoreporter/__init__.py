"""AutoReporter: Offline-first LLM-driven publication-grade PDF report generator."""

from autoreporter.config import BrandingConfig, LLMConfig, QARoundResult, ReportResult
from autoreporter.pipeline.orchestrator import ReportGenerator, generate_report
from autoreporter.pipeline.schemas import ReportPlan
from autoreporter.themes.registry import ThemeRegistry, ThemeSpec

__version__ = "0.1.0"


def list_themes() -> list[ThemeSpec]:
    """Return metadata for all curated themes bundled in AutoReporter."""
    return ThemeRegistry().list_themes()


__all__ = [
    "BrandingConfig",
    "LLMConfig",
    "QARoundResult",
    "ReportGenerator",
    "ReportPlan",
    "ReportResult",
    "ThemeRegistry",
    "ThemeSpec",
    "__version__",
    "generate_report",
    "list_themes",
]
