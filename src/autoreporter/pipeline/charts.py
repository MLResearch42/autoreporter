"""Stage 3: Grounded Python chart & verified summary table builder with error-retry loop."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from autoreporter.config import LLMConfig
from autoreporter.ingest.models import DataBundle
from autoreporter.llm.base import ChatMessage, LLMClient, extract_code_block
from autoreporter.pipeline.prompts import CHART_BUILDER_SYSTEM_PROMPT
from autoreporter.pipeline.schemas import ArtifactScriptBatch, ReportPlan
from autoreporter.themes.registry import ThemeSpec


@dataclass
class BuiltArtifacts:
    """Artifacts successfully produced by Stage 3 Python scripts."""

    chart_paths: list[Path] = field(default_factory=list)
    table_paths: list[Path] = field(default_factory=list)
    script_map: dict[str, Path] = field(default_factory=dict)  # output rel_path -> script Path
    warnings: list[str] = field(default_factory=list)

    def format_manifest_for_author(self, workdir: Path) -> str:
        lines: list[str] = []
        if self.chart_paths:
            lines.append("### Generated Vector Charts (ready for `#figure_block`)")
            for p in self.chart_paths:
                rel = p.relative_to(workdir).as_posix()
                lines.append(f"- `{rel}`")
        else:
            lines.append("### Generated Vector Charts\n(None)")

        if self.table_paths:
            lines.append("\n### Verified Summary CSV Tables (ready for `#styled_table(csv(\"...\"))`)")
            for p in self.table_paths:
                rel = p.relative_to(workdir).as_posix()
                preview_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[:8]
                preview = "\n".join(preview_lines)
                lines.append(f"- `{rel}`:\n```csv\n{preview}\n```")
        else:
            lines.append("\n### Verified Summary CSV Tables\n(None)")

        return "\n".join(lines)


def _run_python_script(script_path: Path, workdir: Path, timeout: int = 45) -> tuple[bool, str]:
    """Execute a generated chart/table script inside `workdir`."""
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path.name)],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"Script {script_path.name} timed out after {timeout}s."
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"Exited with code {proc.returncode}").strip()
        return False, err
    return True, proc.stdout.strip()


def _verify_expected_outputs(workdir: Path, expected_outputs: list[str]) -> list[str]:
    missing: list[str] = []
    for rel in expected_outputs:
        target = workdir / rel
        if not target.is_file() or target.stat().st_size < 10:
            missing.append(rel)
    return missing


def build_charts_and_tables(
    *,
    llm: LLMClient,
    llm_config: LLMConfig,
    plan: ReportPlan,
    bundle: DataBundle,
    theme_spec: ThemeSpec,
    workdir: Path,
    max_script_retries: int = 3,
) -> BuiltArtifacts:
    """Generate and execute Python scripts for all planned charts and summary CSV tables."""
    result = BuiltArtifacts()
    if not plan.charts and not plan.tables:
        return result

    (workdir / "charts").mkdir(parents=True, exist_ok=True)
    (workdir / "tables").mkdir(parents=True, exist_ok=True)

    plan_items = {
        "charts": [c.model_dump() for c in plan.charts],
        "tables": [t.model_dump() for t in plan.tables],
    }

    user_prompt = (
        f"## Active Theme Palette ({theme_spec.name})\n"
        f"- Primary: `{theme_spec.colors.primary}`, Accent: `{theme_spec.colors.accent}`\n"
        f"- Chart Palette: `{theme_spec.colors.chart_palette}`\n"
        f"- Dark body: `{theme_spec.layout.dark_body}`\n\n"
        f"## Planned Charts & Summary Tables\n"
        f"Produce 1 clean Python script per chart (or group all tables in `build_tables.py` and each chart in its own `chart_<id>.py` script so individual charts can be rebuilt cleanly if needed).\n"
        f"```json\n{plan_items}\n```\n\n"
        f"## Available Input Files & Profiles\n"
        f"{bundle.to_prompt_context()}"
    )

    batch = llm.complete_json(
        [
            ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
            ChatMessage(role="user", text=user_prompt),
        ],
        ArtifactScriptBatch,
        model=llm_config.model,
        temperature=0.2,
    )

    for script_spec in batch.scripts:
        fname = Path(script_spec.script_name).name
        if not fname.endswith(".py"):
            fname += ".py"
        script_path = workdir / fname
        code = script_spec.python_code
        success = False
        last_error = ""

        for attempt in range(max_script_retries + 1):
            script_path.write_text(code, encoding="utf-8")
            ok, msg = _run_python_script(script_path, workdir)
            if ok:
                missing = _verify_expected_outputs(workdir, script_spec.expected_outputs)
                if not missing:
                    success = True
                    break
                last_error = f"Script succeeded but did not create non-empty expected outputs: {missing}"
            else:
                last_error = msg

            if attempt < max_script_retries:
                fix_resp = llm.complete(
                    [
                        ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            text=(
                                f"Your script `{fname}` failed on attempt {attempt + 1}.\n\n"
                                f"Error:\n```text\n{last_error[-2500:]}\n```\n\n"
                                f"Expected outputs: {script_spec.expected_outputs}\n\n"
                                f"Current script:\n```python\n{code}\n```\n\n"
                                "Return ONLY the fixed complete Python script in a ```python ... ``` block."
                            ),
                        ),
                    ],
                    model=llm_config.model,
                    temperature=0.1,
                )
                code = extract_code_block(fix_resp.text, "python")

        if success:
            for rel in script_spec.expected_outputs:
                p = workdir / rel
                result.script_map[rel] = script_path
                if p.suffix.lower() == ".svg":
                    if p not in result.chart_paths:
                        result.chart_paths.append(p)
                elif p.suffix.lower() == ".csv":
                    if p not in result.table_paths:
                        result.table_paths.append(p)
        else:
            result.warnings.append(
                f"Failed to build {script_spec.expected_outputs} via {fname}: {last_error[:300]}"
            )

    # Also capture any valid charts/tables written even if expected_outputs had slight path variance
    for svg in sorted((workdir / "charts").glob("*.svg")):
        if svg.stat().st_size >= 10 and svg not in result.chart_paths:
            result.chart_paths.append(svg)
    for csv_file in sorted((workdir / "tables").glob("*.csv")):
        if csv_file.stat().st_size >= 5 and csv_file not in result.table_paths:
            result.table_paths.append(csv_file)

    return result


def rebuild_chart_for_qa(
    *,
    llm: LLMClient,
    llm_config: LLMConfig,
    chart_rel_path: str,
    fix_instruction: str,
    artifacts: BuiltArtifacts,
    workdir: Path,
    max_retries: int = 2,
) -> bool:
    """Patch and re-run a specific chart's Python script based on Visual QA feedback."""
    script_path = artifacts.script_map.get(chart_rel_path)
    if script_path is None or not script_path.is_file():
        return False

    current_code = script_path.read_text(encoding="utf-8")
    for attempt in range(max_retries + 1):
        resp = llm.complete(
            [
                ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
                ChatMessage(
                    role="user",
                    text=(
                        f"Visual QA flagged an issue in `{chart_rel_path}`:\n{fix_instruction}\n\n"
                        f"Existing script (`{script_path.name}`):\n```python\n{current_code}\n```\n\n"
                        "Apply the visual fix cleanly while preserving all real data values. "
                        "Return ONLY the updated complete Python script inside ```python ... ```."
                    ),
                ),
            ],
            model=llm_config.model,
            temperature=0.1,
        )
        new_code = extract_code_block(resp.text, "python")
        script_path.write_text(new_code, encoding="utf-8")
        ok, err = _run_python_script(script_path, workdir)
        target = workdir / chart_rel_path
        if ok and target.is_file() and target.stat().st_size >= 10:
            return True
        current_code = new_code
        fix_instruction = f"Previous fix attempt {attempt + 1} failed with error:\n{err[-1800:]}"

    return False
