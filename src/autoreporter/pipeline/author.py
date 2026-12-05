"""Stages 4 & 5: Typst Authoring and Self-Healing Compile-Retry Loop."""

from __future__ import annotations

import shutil
from pathlib import Path

from autoreporter.compiler.typst_runner import CompileResult, TypstCompileError, TypstCompiler
from autoreporter.config import BrandingConfig, LLMConfig
from autoreporter.ingest.models import DataBundle
from autoreporter.llm.base import ChatMessage, LLMClient, extract_code_block
from autoreporter.pipeline.charts import BuiltArtifacts
from autoreporter.pipeline.prompts import AUTHOR_SYSTEM_PROMPT
from autoreporter.pipeline.schemas import ReportPlan
from autoreporter.themes.registry import ThemeSpec

# Page PNGs for Visual QA: the highest resolution at which Letter, A4 and 16:9 pages all fit the
# vision model's image limits natively, so nothing is resampled (checked in the unit tests).
REVIEW_PAGE_PPI = 195.0


def _stage_logo_if_present(branding: BrandingConfig, workdir: Path) -> str | None:
    if not branding.logo_path:
        return None
    src = Path(branding.logo_path)
    if not src.is_file():
        return None
    dest = workdir / f"logo{src.suffix.lower()}"
    shutil.copy2(src, dest)
    return dest.name


_TRUNCATION_WARNING = (
    "The LLM response for report.typ was cut off at max_tokens; the document may be incomplete. "
    "Increase LLMConfig.max_tokens (or reduce max_pages) for longer reports."
)


def compile_with_self_healing(
    *,
    typst_code: str,
    source_path: Path,
    output_pdf_path: Path,
    compiler: TypstCompiler,
    llm: LLMClient,
    llm_config: LLMConfig,
    workdir: Path,
    max_retries: int = 4,
    render_pngs: bool = True,
    warnings: list[str] | None = None,
) -> tuple[str, CompileResult]:
    """Compile `typst_code`; if Typst fails, feed compiler diagnostics back to the LLM to repair."""
    code = typst_code
    last_err: TypstCompileError | None = None
    warned_truncation = False

    for attempt in range(max_retries + 1):
        source_path.write_text(code, encoding="utf-8")
        try:
            res = compiler.compile_pdf(
                source_path,
                output_path=output_pdf_path,
                root=workdir,
                render_pngs=render_pngs,
                ppi=REVIEW_PAGE_PPI,
            )
            return code, res
        except TypstCompileError as exc:
            last_err = exc
            if attempt >= max_retries:
                raise
            diag = exc.format_for_llm(code)
            fix_resp = llm.complete(
                [
                    ChatMessage(role="system", text=AUTHOR_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        text=(
                            f"Your `report.typ` failed Typst compilation (attempt {attempt + 1}/{max_retries}).\n\n"
                            f"{diag}\n\n"
                            f"Full current `report.typ`:\n```typst\n{code}\n```\n\n"
                            "Fix the Typst syntax/reference error while preserving all content and design quality. "
                            "Return ONLY the complete corrected `report.typ` inside ```typst ... ```."
                        ),
                    ),
                ],
                model=llm_config.model,
                temperature=0.1,
            )
            if fix_resp.truncated and warnings is not None and not warned_truncation:
                warned_truncation = True
                warnings.append(_TRUNCATION_WARNING)
            code = extract_code_block(fix_resp.text, "typst")

    assert last_err is not None
    raise last_err


def author_and_compile_report(
    *,
    llm: LLMClient,
    llm_config: LLMConfig,
    compiler: TypstCompiler,
    plan: ReportPlan,
    bundle: DataBundle,
    artifacts: BuiltArtifacts,
    theme_spec: ThemeSpec,
    branding: BrandingConfig,
    page_size: str,
    toc: bool,
    audience: str,
    tone: str | None,
    prompt: str | None,
    workdir: Path,
    max_compile_retries: int = 4,
    render_pngs: bool = True,
    warnings: list[str] | None = None,
) -> tuple[str, CompileResult]:
    """Generate the initial `report.typ` and compile it through the self-healing loop."""
    logo_rel = _stage_logo_if_present(branding, workdir)
    if branding.logo_path and logo_rel is None and warnings is not None:
        warnings.append(f"Logo file not found, rendering without logo: {branding.logo_path}")

    metadata_lines = [
        f"- **Title:** {plan.title}",
        f"- **Subtitle:** {plan.subtitle}",
        f"- **Kicker:** {plan.kicker}",
        f"- **Author:** {branding.author or 'Data Science Team'}",
        f"- **Organization:** {branding.organization or 'none'}",
        f"- **Date:** {branding.report_date}",
        f"- **Classification Banner:** {branding.classification or 'none'}",
        f"- **Logo File:** {logo_rel or 'none'}",
        f"- **Page Size:** {page_size}",
        f"- **Include Table of Contents:** {toc}",
        f"- **Compact Cover (no full-page break):** {plan.use_compact_cover}",
        f"- **Target Pages:** ~{plan.target_pages}",
        f"- **Audience / Tone:** {audience} / {tone or 'natural for theme'}",
    ]

    user_prompt = (
        f"## Active Theme: `{theme_spec.id}` ({theme_spec.name})\n"
        f"{theme_spec.brief}\n\n"
        f"## Document Metadata & Setup\n" + "\n".join(metadata_lines) + "\n\n"
        + (f"## Original User Direction\n{prompt}\n\n" if prompt else "")
        + f"## Approved Editorial Plan\n```json\n{plan.model_dump_json(indent=2)}\n```\n\n"
        + "## Available Generated Charts & Verified Summary Tables\n"
        + artifacts.format_manifest_for_author(workdir)
        + "\n\n"
        + f"## Source Data Context (for accurate narrative citations)\n{bundle.to_prompt_context()}\n\n"
        + "Now author the complete, publication-grade `report.typ` inside a single ```typst ... ``` block."
    )

    resp = llm.complete(
        [
            ChatMessage(role="system", text=AUTHOR_SYSTEM_PROMPT),
            ChatMessage(role="user", text=user_prompt),
        ],
        model=llm_config.model,
        temperature=llm_config.temperature,
    )
    typst_code = extract_code_block(resp.text, "typst")
    if resp.truncated and warnings is not None:
        warnings.append(_TRUNCATION_WARNING)
    source_path = workdir / "report.typ"
    pdf_path = workdir / "report.pdf"

    return compile_with_self_healing(
        typst_code=typst_code,
        source_path=source_path,
        output_pdf_path=pdf_path,
        compiler=compiler,
        llm=llm,
        llm_config=llm_config,
        workdir=workdir,
        max_retries=max_compile_retries,
        render_pngs=render_pngs,
        warnings=warnings,
    )
