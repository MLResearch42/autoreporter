"""Stage 6: Vision-based Visual & Editorial Self-Review Loop."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from autoreporter.compiler.typst_runner import CompileResult, TypstCompileError, TypstCompiler
from autoreporter.config import LLMConfig, QARoundResult
from autoreporter.llm.base import ChatMessage, ImageInput, LLMClient, extract_code_block
from autoreporter.pipeline.author import compile_with_self_healing
from autoreporter.pipeline.charts import BuiltArtifacts, rebuild_chart_for_qa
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
            indices.add(2 + max(1, round(step * k)))
    return [(idx + 1, png_pages[idx]) for idx in sorted(indices)]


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

    for round_idx in range(1, rounds + 1):
        selected = _select_pages_for_review(current_compile.png_pages, max_images=8)
        images = [
            ImageInput(data=png_bytes, media_type="image/png", label=f"Page {page_num} of {current_compile.page_count}")
            for page_num, png_bytes in selected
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

        # 1) Rebuild any flagged charts first
        chart_issues = [iss for iss in actionable if iss.target == "chart" and iss.chart_svg_path]
        rebuilt: list[str] = []
        grouped_chart_fixes: dict[str, list[str]] = {}
        for iss in chart_issues:
            assert iss.chart_svg_path is not None
            grouped_chart_fixes.setdefault(iss.chart_svg_path, []).append(
                f"- Page {iss.page} ({iss.severity}): {iss.description} -> Fix: {iss.concrete_fix}"
            )
        for chart_rel, fix_lines in grouped_chart_fixes.items():
            ok = rebuild_chart_for_qa(
                llm=llm,
                llm_config=llm_config,
                chart_rel_path=chart_rel,
                fix_instruction="\n".join(fix_lines),
                artifacts=artifacts,
                workdir=workdir,
            )
            if ok:
                rebuilt.append(chart_rel)
            else:
                warnings.append(f"QA round {round_idx}: could not rebuild chart {chart_rel}")
        round_rec.rebuilt_charts = rebuilt

        # 2) Patch report.typ for Typst/layout issues (or recompile if only charts changed)
        typst_issues = [iss for iss in actionable if iss.target == "typst"]
        patched_code = current_code
        if typst_issues:
            issues_text = "\n".join(
                f"- Page {iss.page} [{iss.severity.upper()}]: {iss.description}\n  Concrete fix: {iss.concrete_fix}"
                for iss in typst_issues
            )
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
            patched_code = extract_code_block(patch_resp.text, "typst")
            round_rec.applied_typst_patch = True

        history.append(round_rec)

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
            )
        except TypstCompileError as exc:
            warnings.append(
                f"QA round {round_idx} patch failed to compile; kept previous best PDF. ({exc})"
            )
            break

    # Final safety pass: ensure best version is written back to report.typ & report.pdf
    if best_score < 0:
        # Never completed a scoring round; keep current
        best_code = current_code
        best_compile = current_compile
    elif current_compile is not best_compile:
        # If the final patched compile wasn't scored yet (last round broke early), prefer latest valid compile
        # only when it succeeded after fixes on the last round; otherwise keep best_compile.
        pass

    # If the last round applied fixes and recompiled cleanly, check whether we should keep it
    if history and (history[-1].applied_typst_patch or history[-1].rebuilt_charts):
        # We recompiled after the final fix round, so current_compile incorporates the fixes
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
