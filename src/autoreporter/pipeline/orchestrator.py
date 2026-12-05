"""End-to-end report generation orchestrator and public Python API."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from autoreporter.compiler.typst_runner import TypstCompiler
from autoreporter.config import BrandingConfig, LLMConfig, ReportResult
from autoreporter.ingest.profiler import ingest_inputs
from autoreporter.llm.base import LLMClient
from autoreporter.llm.factory import create_llm_client
from autoreporter.pipeline.author import author_and_compile_report
from autoreporter.pipeline.charts import build_charts_and_tables
from autoreporter.pipeline.planner import build_report_plan
from autoreporter.pipeline.reviewer import run_visual_qa_loop
from autoreporter.pipeline.schemas import ReportPlan
from autoreporter.themes.registry import ThemeRegistry


def _slugify(text: str) -> str:
    # Unicode-aware: keep letters/digits of any script so e.g. Korean or Japanese titles produce
    # meaningful, distinct filenames instead of all collapsing to "report.pdf".
    slug = re.sub(r"[\W_]+", "_", unicodedata.normalize("NFKC", text).strip().lower()).strip("_")
    return slug[:64].rstrip("_") or "report"


def _resolve_llm_config(
    llm: LLMConfig | None,
    *,
    provider: Literal["auto", "openai", "anthropic"] | None,
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    vision_model: str | None,
    temperature: float | None,
) -> LLMConfig:
    if llm is not None:
        updates: dict[str, Any] = {}
        if provider is not None:
            updates["provider"] = provider
        if base_url is not None:
            updates["base_url"] = base_url
        if model is not None:
            updates["model"] = model
        if api_key is not None:
            updates["api_key"] = api_key
        if vision_model is not None:
            updates["vision_model"] = vision_model
        if temperature is not None:
            updates["temperature"] = temperature
        return llm.model_copy(update=updates) if updates else llm

    kwargs: dict[str, Any] = {}
    if provider is not None:
        kwargs["provider"] = provider
    if base_url is not None:
        kwargs["base_url"] = base_url
    if model is not None:
        kwargs["model"] = model
    if api_key is not None:
        kwargs["api_key"] = api_key
    if vision_model is not None:
        kwargs["vision_model"] = vision_model
    if temperature is not None:
        kwargs["temperature"] = temperature
    return LLMConfig(**kwargs)


def generate_report(
    inputs: str | Path | pd.DataFrame | dict[str, Any] | Sequence[Any],
    *,
    prompt: str | None = None,
    theme: str = "executive_board",
    output_dir: str | Path | None = None,
    output_filename: str | None = None,
    # Swappable LLM configuration (either pass `llm=LLMConfig(...)` OR flat kwargs)
    llm: LLMConfig | None = None,
    provider: Literal["auto", "openai", "anthropic"] | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    vision_model: str | None = None,
    temperature: float | None = None,
    # Editorial & layout options
    audience: Literal["executive", "technical", "mixed", "stakeholder"] = "mixed",
    tone: str | None = None,
    max_pages: int | None = None,
    page_size: Literal["letter", "a4", "widescreen_16_9"] = "letter",
    toc: bool | Literal["auto"] = "auto",
    include_charts: bool = True,
    visual_qa_rounds: int = 2,
    branding: BrandingConfig | None = None,
    # Power-user & debugging controls
    save_intermediates: bool = False,
    dry_run: bool = False,
    plan_override: ReportPlan | None = None,
    progress_callback: Callable[[str], None] | None = None,
    # Dependency injection for testing/custom clients
    llm_client: LLMClient | None = None,
) -> ReportResult:
    """Generate a high-quality, theme-styled PDF report from arbitrary data science inputs.

    Args:
        inputs: File path(s), directory, pandas DataFrame, dict, or raw text.
        prompt: Optional editorial direction (e.g. "Highlight v3 gains over baseline").
        theme: One of the 10 curated theme IDs, or ``"auto"`` to let the LLM choose.
        output_dir: Directory where the final PDF (and optional intermediates) are saved.
        output_filename: Optional PDF filename (auto-generated from report title if omitted).
        llm: Optional ``LLMConfig`` object; can also pass ``base_url``, ``model``, ``api_key``,
            ``provider`` directly as top-level kwargs or configure via environment variables.
        audience: Target readership (``"executive"``, ``"technical"``, ``"mixed"``, ``"stakeholder"``).
        tone: Optional style modifier (e.g., ``"formal"``, ``"concise"``, ``"persuasive"``).
        max_pages: Optional page budget constraint.
        page_size: ``"letter"``, ``"a4"``, or ``"widescreen_16_9"``.
        toc: ``True``, ``False``, or ``"auto"`` (enabled when planned pages >= 5).
        include_charts: Whether to run Stage 3 Python chart generation.
        visual_qa_rounds: Number of Vision LLM review-and-polish passes (0 to disable).
        branding: Optional ``BrandingConfig`` (title, author, org, logo, classification banner).
        save_intermediates: Persist ``report.typ``, chart scripts/SVGs, CSV tables, and ``plan.json``.
        dry_run: Run Stages 1–2 only and return a ``ReportResult`` containing the ``plan``.
        plan_override: Optionally pass a pre-approved ``ReportPlan`` to skip Stage 2.
        progress_callback: Optional callback receiving stage status messages.
        llm_client: Optional custom ``LLMClient`` implementation (useful for testing).
    """

    def _notify(msg: str) -> None:
        if progress_callback is not None:
            progress_callback(msg)

    llm_cfg = _resolve_llm_config(
        llm,
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        vision_model=vision_model,
        temperature=temperature,
    )
    brand = branding or BrandingConfig()
    registry = ThemeRegistry()
    compiler = TypstCompiler(ignore_system_fonts=True)

    # Validate explicit theme early before calling any LLM
    if theme.strip().lower() != "auto":
        registry.get(theme)

    client = llm_client or create_llm_client(llm_cfg)
    out_dir = Path(output_dir).resolve() if output_dir else Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []

    with tempfile.TemporaryDirectory(prefix="autoreporter_") as tmp_str:
        workdir = Path(tmp_str)

        # Stage 1: Ingestion & deterministic profiling
        _notify("Stage 1/6: Ingesting and profiling inputs...")
        bundle = ingest_inputs(inputs, workdir)
        warnings.extend(bundle.warnings)

        # Stage 2: Editorial Planner
        if plan_override is not None:
            plan = plan_override.model_copy(deep=True)
            # An explicit theme argument wins; otherwise validate the plan's own choice up front.
            if theme.strip().lower() != "auto":
                plan.chosen_theme = registry.get(theme).id
            else:
                plan.chosen_theme = registry.get(plan.chosen_theme).id
        else:
            _notify("Stage 2/6: Planning report structure and visual story...")
            plan = build_report_plan(
                llm=client,
                llm_config=llm_cfg,
                bundle=bundle,
                registry=registry,
                theme=theme,
                prompt=prompt,
                audience=audience,
                tone=tone,
                max_pages=max_pages,
                include_charts=include_charts,
                branding=brand,
            )

        (workdir / "plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

        final_name = output_filename or f"{_slugify(plan.title)}.pdf"
        if not final_name.lower().endswith(".pdf"):
            final_name += ".pdf"
        final_pdf_path = out_dir / final_name

        if dry_run:
            return ReportResult(
                pdf_path=final_pdf_path,
                page_count=0,
                theme=plan.chosen_theme,
                title=plan.title,
                plan=plan.model_dump(),
                warnings=[*warnings, "Dry run completed (plan generated; PDF not compiled)."],
            )

        # Stage active theme into workspace
        theme_spec = registry.stage_into(plan.chosen_theme, workdir, page_size=page_size)

        # Stage 3: Grounded Python charts & verified CSV tables
        _notify("Stage 3/6: Computing verified tables and rendering theme-matched SVG charts...")
        artifacts = build_charts_and_tables(
            llm=client,
            llm_config=llm_cfg,
            plan=plan,
            bundle=bundle,
            theme_spec=theme_spec,
            workdir=workdir,
        )
        warnings.extend(artifacts.warnings)

        include_toc = (plan.target_pages >= 5 and not plan.use_compact_cover) if toc == "auto" else bool(toc)

        # Stages 4 & 5: Typst Authoring + Compile-Retry Loop
        _notify("Stage 4-5/6: Authoring Typst document and compiling PDF...")
        typst_code, compile_res = author_and_compile_report(
            llm=client,
            llm_config=llm_cfg,
            compiler=compiler,
            plan=plan,
            bundle=bundle,
            artifacts=artifacts,
            theme_spec=theme_spec,
            branding=brand,
            page_size=page_size,
            toc=include_toc,
            audience=audience,
            tone=tone,
            prompt=prompt,
            workdir=workdir,
            render_pngs=visual_qa_rounds > 0,
            warnings=warnings,
        )

        # Stage 6: Vision QA Review Loop
        qa_score: float | None = None
        qa_history = []
        if visual_qa_rounds > 0:
            _notify(f"Stage 6/6: Running Visual QA review ({visual_qa_rounds} max rounds)...")
            qa_out = run_visual_qa_loop(
                llm=client,
                llm_config=llm_cfg,
                compiler=compiler,
                typst_code=typst_code,
                compile_result=compile_res,
                plan=plan,
                artifacts=artifacts,
                max_pages=max_pages,
                workdir=workdir,
                rounds=visual_qa_rounds,
            )
            typst_code = qa_out.typst_code
            compile_res = qa_out.compile_result
            qa_score = qa_out.best_score
            qa_history = qa_out.history
            warnings.extend(qa_out.warnings)

        # Write final PDF (output_filename may include a sub-directory)
        final_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        final_pdf_path.write_bytes(compile_res.pdf_bytes)

        # Persist intermediates if requested
        saved_dir: Path | None = None
        saved_typ: Path | None = None
        saved_charts: list[Path] = []
        saved_tables: list[Path] = []
        if save_intermediates:
            saved_dir = out_dir / f"{final_pdf_path.stem}_artifacts"
            if saved_dir.exists():
                shutil.rmtree(saved_dir)
            shutil.copytree(workdir, saved_dir)
            saved_typ = saved_dir / "report.typ"
            saved_charts = sorted((saved_dir / "charts").glob("*.svg")) if (saved_dir / "charts").is_dir() else []
            saved_tables = sorted((saved_dir / "tables").glob("*.csv")) if (saved_dir / "tables").is_dir() else []
            if qa_history:
                (saved_dir / "qa_history.json").write_text(
                    json.dumps([r.model_dump() for r in qa_history], indent=2),
                    encoding="utf-8",
                )

        _notify(f"Done! Wrote {final_pdf_path} ({compile_res.page_count} pages).")
        return ReportResult(
            pdf_path=final_pdf_path,
            page_count=compile_res.page_count,
            theme=plan.chosen_theme,
            title=plan.title,
            typst_source_path=saved_typ,
            chart_paths=saved_charts,
            table_paths=saved_tables,
            intermediates_dir=saved_dir,
            plan=plan.model_dump(),
            qa_score=qa_score,
            qa_history=qa_history,
            warnings=warnings,
        )


class ReportGenerator:
    """Reusable generator holding shared LLM, branding, and default layout configuration."""

    def __init__(
        self,
        *,
        llm: LLMConfig | None = None,
        provider: Literal["auto", "openai", "anthropic"] | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        vision_model: str | None = None,
        branding: BrandingConfig | None = None,
        default_theme: str = "executive_board",
        default_page_size: Literal["letter", "a4", "widescreen_16_9"] = "letter",
        default_visual_qa_rounds: int = 2,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.llm = _resolve_llm_config(
            llm,
            provider=provider,
            base_url=base_url,
            model=model,
            api_key=api_key,
            vision_model=vision_model,
            temperature=None,
        )
        self.branding = branding or BrandingConfig()
        self.default_theme = default_theme
        self.default_page_size = default_page_size
        self.default_visual_qa_rounds = default_visual_qa_rounds
        self._llm_client = llm_client

    def generate(
        self,
        inputs: str | Path | pd.DataFrame | dict[str, Any] | Sequence[Any],
        *,
        prompt: str | None = None,
        theme: str | None = None,
        output_dir: str | Path | None = None,
        output_filename: str | None = None,
        audience: Literal["executive", "technical", "mixed", "stakeholder"] = "mixed",
        tone: str | None = None,
        max_pages: int | None = None,
        page_size: Literal["letter", "a4", "widescreen_16_9"] | None = None,
        toc: bool | Literal["auto"] = "auto",
        include_charts: bool = True,
        visual_qa_rounds: int | None = None,
        branding: BrandingConfig | None = None,
        save_intermediates: bool = False,
        dry_run: bool = False,
        progress_callback: Callable[[str], None] | None = None,
    ) -> ReportResult:
        """Generate a PDF report using this instance's defaults with optional per-call overrides."""
        return generate_report(
            inputs,
            prompt=prompt,
            theme=theme or self.default_theme,
            output_dir=output_dir,
            output_filename=output_filename,
            llm=self.llm,
            audience=audience,
            tone=tone,
            max_pages=max_pages,
            page_size=page_size or self.default_page_size,
            toc=toc,
            include_charts=include_charts,
            visual_qa_rounds=(
                self.default_visual_qa_rounds if visual_qa_rounds is None else visual_qa_rounds
            ),
            branding=branding or self.branding,
            save_intermediates=save_intermediates,
            dry_run=dry_run,
            progress_callback=progress_callback,
            llm_client=self._llm_client,
        )
