"""Stage 3: Grounded Python chart & verified summary table builder with error-retry loop."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from autoreporter.config import LLMConfig
from autoreporter.ingest.models import DataBundle
from autoreporter.llm.base import ChatMessage, ImageInput, LLMClient, extract_code_block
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
                lines.append(f"- `{rel}`{_chart_width_note(p)}")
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


# Script filenames that would shadow the theme helper or commonly imported modules when the script
# directory (the workdir) lands on `sys.path[0]` — e.g. a script named `pandas.py` breaks
# `import pandas` for itself and every later script.
_RESERVED_SCRIPT_STEMS = {
    "ar_theme",
    "matplotlib",
    "pandas",
    "numpy",
    "seaborn",
    "scipy",
    "json",
    "csv",
    "math",
    "statistics",
    "random",
    "re",
    "os",
    "sys",
    "pathlib",
    "datetime",
    "collections",
    "typing",
    "io",
    "string",
    "types",
    "enum",
    "functools",
    "itertools",
    "copy",
    "warnings",
    "cycler",
    "PIL",
}


_ARTIFACT_ROOTS = {"charts", "tables", "data"}


def normalize_artifact_path(rel_path: str, workdir: Path) -> str | None:
    """Normalize an LLM-provided artifact path to a clean workdir-relative POSIX path.

    Accepts variants such as ``./charts/x.svg``, ``/charts/x.svg``, ``charts\\x.svg`` or an
    absolute path inside ``workdir``. Returns ``None`` for paths escaping the workdir, which Typst
    could not load anyway (its root is the workdir).
    """
    raw = (rel_path or "").strip().strip("`\"'").replace("\\", "/")
    if not raw:
        return None
    candidate = Path(raw)
    root = workdir.resolve()
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(root)
        except ValueError:
            # `/charts/x.svg` is an LLM shorthand for the workdir-relative path; any other
            # absolute path genuinely points outside the workspace and is rejected.
            stripped = Path(raw.lstrip("/"))
            if not stripped.parts or stripped.parts[0] not in _ARTIFACT_ROOTS:
                return None
            candidate = stripped
    resolved = (root / candidate).resolve()
    try:
        rel = resolved.relative_to(root)
    except ValueError:
        return None
    rel_posix = rel.as_posix()
    return None if rel_posix in ("", ".") else rel_posix


def _safe_script_name(raw_name: str, used: set[str]) -> str:
    stem = Path(Path(raw_name or "").name).stem or "build_artifacts"
    stem = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in stem) or "build_artifacts"
    if stem in _RESERVED_SCRIPT_STEMS or stem[0].isdigit():
        stem = f"ar_script_{stem}"
    name = f"{stem}.py"
    idx = 2
    while name in used:
        name = f"{stem}_{idx}.py"
        idx += 1
    used.add(name)
    return name


_SVG_SIZE_RE = re.compile(r'<svg\b[^>]*?\swidth="([\d.]+)pt"[^>]*?\sheight="([\d.]+)pt"', re.S)


def svg_size_in(svg: Path) -> tuple[float, float] | None:
    """Printed (width, height) in inches of a Matplotlib SVG, or None if it does not say."""
    try:
        m = _SVG_SIZE_RE.search(svg.read_text(encoding="utf-8", errors="replace")[:4000])
    except OSError:
        return None
    return (float(m.group(1)) / 72, float(m.group(2)) / 72) if m else None


def _chart_width_note(svg: Path) -> str:
    """Tell the author which slot a generated chart was drawn for (from save_svg's metadata)."""
    try:
        head = svg.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return ""
    if "autoreporter-width:half" in head:
        return " (half width: place inside `#two_col(...)`)"
    if "autoreporter-width:full" in head:
        return " (full width: do not place inside `#two_col(...)`)"
    return ""


def _script_env(strict_layout: bool = True) -> dict[str, str]:
    env = dict(os.environ)
    env["AR_LAYOUT_STRICT"] = "1" if strict_layout else "0"
    # Headless, deterministic, UTF-8 subprocess: never pop GUI windows from `plt.show()`, never
    # crash printing non-ASCII labels on Windows/C locales, and keep the workdir free of caches.
    env["MPLBACKEND"] = "Agg"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_python_script(
    script_path: Path, workdir: Path, timeout: int = 45, strict_layout: bool = True
) -> tuple[bool, str]:
    """Execute a generated chart/table script inside `workdir`."""
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path.name)],
            cwd=workdir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_script_env(strict_layout),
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


def normalize_csv_table(path: Path) -> bool:
    """Make a generated CSV safe for Typst's strict ``csv()`` loader. Returns True if rewritten.

    Typst rejects ragged rows ("found 2 instead of 3 fields") and keeps a UTF-8 BOM inside the
    first header cell; neither can be repaired by the Typst self-healing loop because the defect
    lives in the data file, not in ``report.typ``.
    """
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    had_bom = text.startswith("﻿")
    text = text.lstrip("﻿")
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if any(c.strip() for c in row)]
    if not rows:
        return False
    width = len(rows[0])
    ragged = any(len(r) != width for r in rows)
    if not ragged and not had_bom and "�" not in text:
        return False
    fixed = [r[:width] + [""] * (width - len(r)) for r in rows]
    buf = io.StringIO(newline="")
    csv.writer(buf, lineterminator="\n").writerows(fixed)
    path.write_text(buf.getvalue(), encoding="utf-8", newline="")
    return True


def _remove_outputs(workdir: Path, outputs: list[str]) -> None:
    """Delete stale outputs so verification only passes for files written by *this* run.

    Only generated-artifact folders are touched so a mis-declared output can never delete staged
    input data (`data/`) or theme files.
    """
    for rel in outputs:
        if not rel.startswith(("charts/", "tables/")):
            continue
        target = workdir / rel
        if target.is_file():
            target.unlink()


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
        f"```json\n{json.dumps(plan_items, indent=2)}\n```\n\n"
        f"## Available Input Files & Profiles\n"
        f"{bundle.to_prompt_context()}"
    )

    try:
        batch = llm.complete_json(
            [
                ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
                ChatMessage(role="user", text=user_prompt),
            ],
            ArtifactScriptBatch,
            model=llm_config.model,
            temperature=0.2,
        )
    except Exception as exc:
        # Charts/tables are an enhancement: degrade to a text-and-KPI report instead of failing
        # the whole run on a transient API error or unrecoverable JSON.
        result.warnings.append(f"Chart/table script generation failed; continuing without charts: {exc}")
        return result

    used_names: set[str] = set()
    for script_spec in batch.scripts:
        fname = _safe_script_name(script_spec.script_name, used_names)
        script_path = workdir / fname
        code = script_spec.python_code
        success = False
        last_error = ""

        expected: list[str] = []
        for raw in script_spec.expected_outputs:
            norm = normalize_artifact_path(raw, workdir)
            if norm is None:
                result.warnings.append(f"Ignored unsafe expected output path {raw!r} from {fname}.")
            elif norm not in expected:
                expected.append(norm)

        for attempt in range(max_script_retries + 1):
            script_path.write_text(code, encoding="utf-8")
            _remove_outputs(workdir, expected)
            # Last attempt: keep a chart with minor layout problems rather than lose it entirely.
            ok, msg = _run_python_script(
                script_path, workdir, strict_layout=attempt < max_script_retries
            )
            if ok:
                if "WARNING: Chart layout problems" in msg:
                    result.warnings.append(f"{fname}: {msg[-600:]}")
                missing = _verify_expected_outputs(workdir, expected)
                if not missing:
                    success = True
                    break
                last_error = f"Script succeeded but did not create non-empty expected outputs: {missing}"
            else:
                last_error = msg

            if attempt < max_script_retries:
                try:
                    fix_resp = llm.complete(
                        [
                            ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
                            ChatMessage(
                                role="user",
                                text=(
                                    f"Your script `{fname}` failed on attempt {attempt + 1}.\n\n"
                                    f"Error:\n```text\n{last_error[-2500:]}\n```\n\n"
                                    f"Expected outputs: {expected}\n\n"
                                    f"Current script:\n```python\n{code}\n```\n\n"
                                    "Return ONLY the fixed complete Python script in a ```python ... ``` block."
                                ),
                            ),
                        ],
                        model=llm_config.model,
                        temperature=0.1,
                    )
                except Exception as exc:
                    last_error = f"{last_error}\n(LLM repair request failed: {exc})"
                    break
                code = extract_code_block(fix_resp.text, "python")

        if success:
            for rel in expected:
                p = workdir / rel
                result.script_map[rel] = script_path
                if p.suffix.lower() == ".svg":
                    if p not in result.chart_paths:
                        result.chart_paths.append(p)
                elif p.suffix.lower() == ".csv":
                    if p not in result.table_paths:
                        result.table_paths.append(p)
        else:
            result.warnings.append(f"Failed to build {expected} via {fname}: {last_error[:300]}")

    # Also capture any valid charts/tables written even if expected_outputs had slight path variance
    for svg in sorted((workdir / "charts").glob("*.svg")):
        if svg.stat().st_size >= 10 and svg not in result.chart_paths:
            result.chart_paths.append(svg)
    for csv_file in sorted((workdir / "tables").glob("*.csv")):
        if csv_file.stat().st_size >= 5 and csv_file not in result.table_paths:
            result.table_paths.append(csv_file)

    for table in result.table_paths:
        try:
            if normalize_csv_table(table):
                result.warnings.append(
                    f"Normalized {table.name} (ragged rows / BOM / encoding) for Typst csv()."
                )
        except OSError as exc:
            result.warnings.append(f"Could not normalize {table.name}: {exc}")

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
    chart_png: bytes | None = None,
) -> bool:
    """Patch and re-run a specific chart's Python script based on Visual QA feedback.

    `chart_png`, if given, shows the fixing model the chart as it currently looks.

    On failure, the original script and every artifact it produces are restored byte-for-byte, so a
    botched rebuild can never leave a missing/broken SVG that breaks later recompiles.
    """
    resolved = resolve_chart_key(chart_rel_path, artifacts, workdir)
    if resolved is None:
        return False
    chart_rel_path = resolved
    script_path = artifacts.script_map[chart_rel_path]
    if not script_path.is_file():
        return False

    # Snapshot the script plus all outputs it owns (a shared script may emit several artifacts).
    owned_outputs = [rel for rel, sp in artifacts.script_map.items() if sp == script_path]
    original_code = script_path.read_text(encoding="utf-8")
    backups: dict[str, bytes | None] = {}
    for rel in owned_outputs:
        p = workdir / rel
        backups[rel] = p.read_bytes() if p.is_file() else None

    def _restore() -> None:
        script_path.write_text(original_code, encoding="utf-8")
        for rel, data in backups.items():
            p = workdir / rel
            if data is None:
                if p.is_file():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)

    current_code = original_code
    for attempt in range(max_retries + 1):
        try:
            resp = llm.complete(
                [
                    ChatMessage(role="system", text=CHART_BUILDER_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        text=(
                            f"Visual QA flagged an issue in `{chart_rel_path}`:\n{fix_instruction}\n\n"
                            f"Existing script (`{script_path.name}`):\n```python\n{current_code}\n```\n\n"
                            + ("The attached image is the chart as it currently looks.\n\n" if chart_png else "")
                            + "Apply the visual fix cleanly while preserving all real data values. "
                            "Return ONLY the updated complete Python script inside ```python ... ```."
                        ),
                        images=(
                            [ImageInput(data=chart_png, label=f"Current {chart_rel_path}")]
                            if chart_png
                            else []
                        ),
                    ),
                ],
                model=llm_config.model,
                temperature=0.1,
            )
        except Exception:
            break
        new_code = extract_code_block(resp.text, "python")
        script_path.write_text(new_code, encoding="utf-8")
        _remove_outputs(workdir, owned_outputs)
        ok, err = _run_python_script(script_path, workdir)
        if ok and not _verify_expected_outputs(workdir, owned_outputs):
            return True
        if ok:
            err = f"Script ran but did not produce all of its outputs: {owned_outputs}"
        current_code = new_code
        fix_instruction = f"Previous fix attempt {attempt + 1} failed with error:\n{err[-1800:]}"

    _restore()
    return False


def resolve_chart_key(chart_path: str, artifacts: BuiltArtifacts, workdir: Path) -> str | None:
    """Map a reviewer-supplied chart path onto a rebuildable `script_map` key.

    Vision models cite charts loosely (``/charts/x.svg``, ``./charts/x.svg``, ``x.svg``, absolute
    paths), so exact-match lookups would silently skip most chart fixes.
    """
    if chart_path in artifacts.script_map:
        return chart_path
    norm = normalize_artifact_path(chart_path, workdir)
    if norm is not None and norm in artifacts.script_map:
        return norm
    name = Path((chart_path or "").replace("\\", "/")).name
    if not name:
        return None
    by_name = [rel for rel in artifacts.script_map if Path(rel).name == name]
    return by_name[0] if len(by_name) == 1 else None
