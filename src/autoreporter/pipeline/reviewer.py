"""Stage 6: Vision-based Visual & Editorial Self-Review Loop."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from autoreporter.compiler.typst_runner import CompileResult, TypstCompileError, TypstCompiler
from autoreporter.config import LLMConfig, QARoundResult
from autoreporter.llm.base import ChatMessage, ImageInput, LLMClient, extract_code_block, fit_ppi
from autoreporter.pipeline.author import compile_with_self_healing
from autoreporter.pipeline.charts import (
    BuiltArtifacts,
    rebuild_chart_for_qa,
    resolve_chart_key,
    svg_size_in,
)
from autoreporter.pipeline.prompts import AUTHOR_SYSTEM_PROMPT, VISUAL_REVIEWER_SYSTEM_PROMPT
from autoreporter.pipeline.schemas import ReportPlan, VisualReview


@dataclass
class QALoopOutput:
    """Best compiled report state and full Visual QA history."""

    typst_code: str
    compile_result: CompileResult
    best_score: float | None
    history: list[QARoundResult]
    warnings: list[str]


def _select_pages_for_review(png_pages: list[bytes], max_images: int = 8) -> list[tuple[int, bytes]]:
    """Return (1-based page_num, png_bytes) pairs, sampling cleanly if report is very long."""
    total = len(png_pages)
    if total <= max_images:
        return [(i + 1, b) for i, b in enumerate(png_pages)]
    # Always include first 3 pages, last 2 pages, and evenly spaced interior pages
    indices = {0, 1, 2, total - 2, total - 1}
    remaining = max_images - len(indices)
    if remaining > 0:
        step = (total - 5) / float(remaining + 1)
        for k in range(1, remaining + 1):
            idx = min(2 + max(1, round(step * k)), total - 3)
            indices.add(idx)
    ordered = sorted(indices)[:max_images]
    return [(idx + 1, png_pages[idx]) for idx in ordered]


# Above 20 images in one request the API applies a stricter per-image size limit.
_MAX_REVIEW_IMAGES = 20


def _chart_previews(
    compiler: TypstCompiler, artifacts: BuiltArtifacts, workdir: Path, limit: int
) -> dict[str, bytes]:
    """Render each generated chart alone, at the highest resolution the vision model accepts."""
    previews: dict[str, bytes] = {}
    for svg in artifacts.chart_paths[: max(0, limit)]:
        try:
            rel = svg.relative_to(workdir).as_posix()
            size = svg_size_in(svg)
            ppi = fit_ppi(*size) if size else 150.0
            previews[rel] = compiler.render_image_png(rel, workdir, ppi)
        except Exception:  # a close-up is an extra; never fail the QA round over one
            continue
    return previews


def _patch_rejection_reason(original: str, patched: str, truncated: bool = False) -> str | None:
    """Return why a QA patch looks degenerate (and must not replace a working document), or None.

    A blank or heavily-gutted `report.typ` still compiles (to an empty page), and if the following
    review round then fails, that unscored version would be shipped as the final PDF.
    """
    if truncated:
        return "LLM response was truncated at max_tokens"
    if not patched.strip():
        return "empty response"
    if 'import "theme.typ"' in original and 'import "theme.typ"' not in patched:
        return "theme import was dropped"
    if len(patched) < 0.5 * len(original):
        return f"document shrank from {len(original)} to {len(patched)} characters"
    return None


def run_visual_qa_loop(
    *,
    llm: LLMClient,
    llm_config: LLMConfig,
    compiler: TypstCompiler,
    typst_code: str,
    compile_result: CompileResult,
    plan: ReportPlan,
    artifacts: BuiltArtifacts,
    max_pages: int | None,
    workdir: Path,
    rounds: int = 2,
) -> QALoopOutput:
    """Inspect rendered PNG pages via Vision LLM and iteratively polish layout & charts."""
    history: list[QARoundResult] = []
    warnings: list[str] = []

    if rounds <= 0 or not compile_result.png_pages:
        return QALoopOutput(
            typst_code=typst_code,
            compile_result=compile_result,
            best_score=None,
            history=history,
            warnings=warnings,
        )

    vision_model = llm_config.resolved_vision_model()
    source_path = workdir / "report.typ"
    pdf_path = workdir / "report.pdf"

    current_code = typst_code
    current_compile = compile_result

    best_code = current_code
    best_compile = current_compile
    best_score: float = -1.0
    last_round_compile_ok = True  # tracks whether the most recent recompile succeeded

    for round_idx in range(1, rounds + 1):
        selected = _select_pages_for_review(current_compile.png_pages, max_images=8)
        images = [
            ImageInput(data=png_bytes, media_type="image/png", label=f"Page {page_num} of {current_compile.page_count}")
            for page_num, png_bytes in selected
        ]
        chart_previews = _chart_previews(compiler, artifacts, workdir, _MAX_REVIEW_IMAGES - len(images))
        images += [
            ImageInput(data=png, label=f"Close-up of chart `{rel}` (rendered alone at high resolution)")
            for rel, png in chart_previews.items()
        ]

        budget_note = (
            f"Hard page budget: <= {max_pages} pages (currently {current_compile.page_count} pages)."
            if max_pages
            else f"Target pages: ~{plan.target_pages} pages (currently {current_compile.page_count} pages)."
        )

        review_prompt = (
            f"Review round {round_idx} of {rounds}.\n"
            f"{budget_note}\n"
            f"Report title: {plan.title}\n"
            f"Theme: {plan.chosen_theme}\n\n"
            f"Current `report.typ`:\n```typst\n{current_code}\n```\n\n"
            "Inspect all attached rendered page images carefully and return your structured VisualReview JSON."
            + (
                "\nAfter the pages come close-ups of each generated chart. Use them to check chart text "
                "for overlaps, clipping and legibility; for a chart problem set `target` to \"chart\" "
                "and `chart_svg_path` to the chart's path."
                if chart_previews
                else ""
            )
        )

        try:
            review = llm.complete_json(
                [
                    ChatMessage(role="system", text=VISUAL_REVIEWER_SYSTEM_PROMPT),
                    ChatMessage(role="user", text=review_prompt, images=images),
                ],
                VisualReview,
                model=vision_model,
                temperature=0.1,
            )
        except Exception as exc:
            warnings.append(f"Visual QA round {round_idx} skipped due to vision API error: {exc}")
            break

        if review.overall_score >= best_score:
            best_score = review.overall_score
            best_code = current_code
            best_compile = current_compile

        actionable = [iss for iss in review.issues if iss.severity in {"high", "medium"}]
        round_rec = QARoundResult(
            round_number=round_idx,
            score=review.overall_score,
            passed=review.passed,
            summary=review.summary,
            issue_count=len(review.issues),
        )

        if review.passed or not actionable or round_idx == rounds:
            history.append(round_rec)
            break

        # 1) Rebuild any flagged charts first. Chart issues that cannot be traced back to a
        #    generated script (user-supplied images, unknown paths) are handled as layout fixes.
        typst_issues = [iss for iss in actionable if iss.target == "typst"]
        rebuilt: list[str] = []
        grouped_chart_fixes: dict[str, list[str]] = {}
        for iss in actionable:
            if iss.target != "chart":
                continue
            chart_key = (
                resolve_chart_key(iss.chart_svg_path, artifacts, workdir)
                if iss.chart_svg_path
                else None
            )
            if chart_key is None:
                typst_issues.append(iss)
                continue
            grouped_chart_fixes.setdefault(chart_key, []).append(
                f"- Page {iss.page} ({iss.severity}): {iss.description} -> Fix: {iss.concrete_fix}"
            )
        for chart_rel, fix_lines in grouped_chart_fixes.items():
            try:
                ok = rebuild_chart_for_qa(
                    llm=llm,
                    llm_config=llm_config,
                    chart_rel_path=chart_rel,
                    fix_instruction="\n".join(fix_lines),
                    artifacts=artifacts,
                    workdir=workdir,
                    # Only when the main model is the one that reads images.
                    chart_png=(
                        chart_previews.get(chart_rel)
                        if llm_config.resolved_vision_model() == llm_config.model
                        else None
                    ),
                )
            except Exception as exc:  # never lose an already-valid PDF to a QA side quest
                ok = False
                warnings.append(f"QA round {round_idx}: chart rebuild error for {chart_rel}: {exc}")
            if ok:
                rebuilt.append(chart_rel)
            else:
                warnings.append(f"QA round {round_idx}: could not rebuild chart {chart_rel}")
        round_rec.rebuilt_charts = rebuilt

        # 2) Patch report.typ for Typst/layout issues (or recompile if only charts changed)
        patched_code = current_code
        if typst_issues:
            issues_text = "\n".join(
                f"- Page {iss.page} [{iss.severity.upper()}]: {iss.description}\n  Concrete fix: {iss.concrete_fix}"
                for iss in typst_issues
            )
            try:
                patch_resp = llm.complete(
                    [
                        ChatMessage(role="system", text=AUTHOR_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            text=(
                                f"Apply the following Visual QA layout fixes from review round {round_idx} "
                                f"(current page count: {current_compile.page_count}, {budget_note}):\n\n"
                                f"{issues_text}\n\n"
                                f"Current `report.typ`:\n```typst\n{current_code}\n```\n\n"
                                "Return ONLY the complete updated `report.typ` inside ```typst ... ```. "
                                "Preserve all factual content and verified CSV/chart references."
                            ),
                        ),
                    ],
                    model=llm_config.model,
                    temperature=0.15,
                )
                candidate = extract_code_block(patch_resp.text, "typst")
                rejection = _patch_rejection_reason(current_code, candidate, patch_resp.truncated)
                if rejection:
                    warnings.append(f"QA round {round_idx}: discarded Typst patch ({rejection}).")
                else:
                    patched_code = candidate
                    round_rec.applied_typst_patch = True
            except Exception as exc:
                warnings.append(f"QA round {round_idx}: Typst patch request failed: {exc}")

        history.append(round_rec)

        if not round_rec.applied_typst_patch and not rebuilt:
            # Nothing changed, so re-reviewing the identical document would only waste a round.
            break

        try:
            current_code, current_compile = compile_with_self_healing(
                typst_code=patched_code,
                source_path=source_path,
                output_pdf_path=pdf_path,
                compiler=compiler,
                llm=llm,
                llm_config=llm_config,
                workdir=workdir,
                max_retries=3,
                render_pngs=True,
                warnings=warnings,
            )
            last_round_compile_ok = True
        except Exception as exc:  # TypstCompileError or an LLM failure while self-healing
            last_round_compile_ok = False
            reason = "failed to compile" if isinstance(exc, TypstCompileError) else "errored"
            warnings.append(
                f"QA round {round_idx} patch {reason}; kept previous best PDF. ({exc})"
            )
            break

    # Final safety pass: ensure best version is written back to report.typ & report.pdf
    if best_score < 0:
        # Never completed a scoring round; keep current
        best_code = current_code
        best_compile = current_compile

    # If the last round applied fixes and recompiled successfully, use the latest version
    if (
        history
        and (history[-1].applied_typst_patch or history[-1].rebuilt_charts)
        and last_round_compile_ok
    ):
        final_code = current_code
        final_compile = current_compile
    else:
        final_code = best_code
        final_compile = best_compile

    source_path.write_text(final_code, encoding="utf-8")
    pdf_path.write_bytes(final_compile.pdf_bytes)

    return QALoopOutput(
        typst_code=final_code,
        compile_result=final_compile,
        best_score=best_score if best_score >= 0 else None,
        history=history,
        warnings=warnings,
    )
