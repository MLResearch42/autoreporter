"""Tests verifying that every registered theme compiles cleanly offline with Typst + Matplotlib SVGs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from autoreporter.compiler import TypstCompiler
from autoreporter.themes import ThemeRegistry

KITCHEN_SINK_TYP = """#import "theme.typ": *

#show: report_setup.with(
  title: "Model V3 Benchmark Evaluation",
  author: "Data Science Team",
  organization: "Applied Research Lab",
  date: "November 2026",
  classification: "INTERNAL USE ONLY",
  page_size: "letter",
)

#cover_page(
  title: "Model V3 Benchmark Evaluation",
  subtitle: "Comparative accuracy, calibration, and latency across production cohorts",
  kicker: "Quarterly ML Review",
  author: "Data Science Team",
  organization: "Applied Research Lab",
  date: "November 2026",
  classification: "INTERNAL USE ONLY",
  abstract: "Model V3 improves macro-F1 by +4.8 points over V2 while reducing p95 inference latency by 31%, enabling deployment on existing CPU nodes without additional hardware spend.",
)

#executive_summary(
  (
    [Macro-F1 reached *0.914* (+4.8 pts vs V2 baseline) across all 12 evaluation cohorts.],
    [p95 inference latency dropped from *84 ms* to *58 ms* after quantization-aware distillation.],
    [Calibration error (ECE) decreased by *42%*, improving downstream threshold stability.],
  ),
  highlight: "V3 is ready for staged production rollout starting in Cohort A.",
)

#kpi_strip((
  (label: "Macro F1", value: "0.914", delta: "+4.8 pts", positive: true),
  (label: "p95 Latency", value: "58 ms", delta: "-31%", positive: true),
  (label: "Expected Calib. Err.", value: "0.021", delta: "-42%", positive: true),
  (label: "Memory Footprint", value: "1.4 GB", delta: "+0.1 GB", positive: false),
))

#section_header(
  "Benchmark Performance",
  kicker: "01 / Evaluation Results",
  lead: "Consistent gains appear across every major model variant, with the largest leap on rare-class cohorts.",
)

Model V3 pairs a distilled encoder backbone with temperature-scaled calibration. #sidenote[All runs were evaluated on a frozen 48,000-row holdout split stratified by cohort and time window.] Unlike V2, performance remains stable under 15% feature drift.

#figure_block(
  "charts/benchmark.svg",
  "Figure 1: Macro-F1 and p95 latency across candidate architectures.",
  source: "Internal holdout evaluation suite (N = 48,000).",
)

#styled_table(
  csv("tables/metrics.csv"),
  caption: "Table 1: Verified Holdout Benchmark Summary",
  highlight_col: 1,
)

#two_col(
  [
    #callout(
      kind: "insight",
      title: "Why Distillation Won",
      [Retaining the teacher's soft logits on boundary examples preserved rare-class recall while shrinking parameter count by 44%.],
    )
  ],
  [
    #callout(
      kind: "warning",
      title: "Remaining Drift Risk",
      [Cohort D exhibited a 1.3 pt dip during holiday spikes; automated shadow monitoring is recommended.],
    )
  ],
)

#pull_quote(
  "Calibration gains mattered just as much as raw accuracy: downstream decision thresholds stayed valid three times longer without retuning.",
  attribution: "Applied Research Evaluation Notes",
)
"""

CHART_SCRIPT = """import ar_theme
import matplotlib.pyplot as plt
import numpy as np

ar_theme.apply()
models = ["Baseline V1", "Prod V2", "V3 Distilled", "V3 Large"]
f1 = [0.812, 0.866, 0.914, 0.921]
latency = [62, 84, 58, 142]

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.4, 2.7))
bars1 = ax1.bar(models, f1, color=[ar_theme.MUTED, ar_theme.PALETTE[2], ar_theme.PRIMARY, ar_theme.ACCENT], width=0.55)
ax1.set_ylim(0.75, 0.96)
ax1.set_title("Macro-F1 Score (Higher Better)")
ax1.tick_params(axis="x", rotation=15)
for b, val in zip(bars1, f1):
    ax1.text(b.get_x() + b.get_width()/2, val + 0.005, f"{val:.3f}", ha="center", va="bottom", fontsize=8)

bars2 = ax2.bar(models, latency, color=[ar_theme.MUTED, ar_theme.PALETTE[2], ar_theme.PRIMARY, ar_theme.DANGER], width=0.55)
ax2.set_ylim(0, 165)
ax2.set_title("p95 Latency ms (Lower Better)")
ax2.tick_params(axis="x", rotation=15)
for b, val in zip(bars2, latency):
    ax2.text(b.get_x() + b.get_width()/2, val + 4, f"{val}ms", ha="center", va="bottom", fontsize=8)

fig.tight_layout()
ar_theme.save_svg(fig, "charts/benchmark.svg")
"""

METRICS_CSV = """Model,Macro F1,ROC-AUC,ECE,p95 Latency (ms)
Baseline V1,0.812,0.891,0.049,62
Prod V2,0.866,0.934,0.036,84
V3 Distilled,0.914,0.968,0.021,58
V3 Large,0.921,0.972,0.019,142
"""


def _all_theme_ids() -> list[str]:
    return ThemeRegistry().theme_ids()


@pytest.mark.parametrize("theme_id", _all_theme_ids())
def test_theme_compiles_kitchen_sink_offline(theme_id: str, tmp_path: Path):
    registry = ThemeRegistry()
    compiler = TypstCompiler(ignore_system_fonts=True)

    workdir = tmp_path / theme_id
    registry.stage_into(theme_id, workdir)
    (workdir / "tables").mkdir(parents=True, exist_ok=True)
    (workdir / "tables" / "metrics.csv").write_text(METRICS_CSV, encoding="utf-8")
    (workdir / "make_chart.py").write_text(CHART_SCRIPT, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "make_chart.py"],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=True,
    )
    assert (workdir / "charts" / "benchmark.svg").is_file(), proc.stderr

    src = workdir / "report.typ"
    src.write_text(KITCHEN_SINK_TYP, encoding="utf-8")

    res = compiler.compile_pdf(src, output_path=workdir / "report.pdf", render_pngs=True, ppi=144.0)
    assert res.pdf_bytes.startswith(b"%PDF")
    assert res.page_count >= 2
    assert len(res.png_pages) == res.page_count
    assert all(p.startswith(b"\x89PNG") for p in res.png_pages)
