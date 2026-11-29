"""End-to-end integration tests exercising all 6 pipeline stages, self-healing retries, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

from autoreporter import BrandingConfig, LLMConfig, ReportGenerator, generate_report
from autoreporter.cli import main as cli_main
from autoreporter.llm.base import ChatMessage, LLMClient, LLMResponse

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


class _EndToEndMockLLM(LLMClient):
    """Scripted mock LLM that exercises every stage including script retry, Typst compile retry, and Vision QA."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.chart_attempts = 0
        self.typst_attempts = 0
        self.qa_rounds_seen = 0
        self.saw_vision_images = False

    def complete(self, messages: list[ChatMessage], *, model=None, temperature=None, max_tokens=None, json_mode=False):
        sys_text = messages[0].text if messages else ""
        user_text = messages[-1].text if messages else ""
        has_images = any(bool(m.images) for m in messages)

        # Stage 2: Planner
        if "Editorial Director" in sys_text:
            self.calls.append("planner")
            plan = {
                "chosen_theme": "modern_saas",
                "title": "Model V3 Distillation & Calibration Report",
                "subtitle": "Accuracy, latency, and cohort stability evaluation",
                "kicker": "Q4 ML Benchmark",
                "abstract": "V3_Distilled captures 99.2% of V3_Large accuracy while cutting p95 latency by 59%.",
                "use_compact_cover": False,
                "executive_takeaway": "Approve V3_Distilled for staged rollout starting in Cohort A.",
                "executive_bullets": [
                    "Macro-F1 improved to 0.914 mean across cohorts.",
                    "p95 latency dropped to 58 ms (down 31% vs Prod_V2).",
                ],
                "sections": [
                    {
                        "kicker": "01 / BENCHMARKS",
                        "title": "Model Performance Across Cohorts",
                        "lead": "V3_Distilled leads on efficiency while matching V3_Large accuracy.",
                        "key_points": ["Best accuracy/latency Pareto frontier", "42% lower ECE"],
                        "chart_ids": ["f1_vs_latency"],
                        "table_ids": ["model_summary"],
                        "recommended_components": ["kpi_strip", "figure_block", "styled_table"],
                    }
                ],
                "charts": [
                    {
                        "id": "f1_vs_latency",
                        "output_svg": "charts/f1_vs_latency.svg",
                        "title": "Macro-F1 vs p95 Latency",
                        "chart_type": "grouped_bar",
                        "source_files": ["data/ml_benchmarks.csv"],
                        "description": "Mean macro-F1 and p95 latency per model.",
                        "aspect_ratio": "16:7",
                    }
                ],
                "tables": [
                    {
                        "id": "model_summary",
                        "output_csv": "tables/model_summary.csv",
                        "caption": "Table 1: Mean Metrics by Model",
                        "source_files": ["data/ml_benchmarks.csv"],
                        "description": "Group ml_benchmarks.csv by model and compute means.",
                    }
                ],
                "target_pages": 3,
                "editorial_notes": "Keep scannable and executive-ready.",
            }
            return LLMResponse(text=json.dumps(plan), model="mock")

        # Stage 3: Chart & Table Script Builder (intentionally fail attempt 1 to test script retry!)
        if "Data Visualization Engineer" in sys_text:
            self.chart_attempts += 1
            if self.chart_attempts == 1:
                self.calls.append("charts_initial_broken")
                batch = {
                    "scripts": [
                        {
                            "script_name": "build_all.py",
                            "expected_outputs": ["charts/f1_vs_latency.svg", "tables/model_summary.csv"],
                            "python_code": "raise RuntimeError('Simulated pandas typo')\n",
                        }
                    ]
                }
                return LLMResponse(text=json.dumps(batch), model="mock")

            self.calls.append("charts_fixed")
            fixed_script = """import ar_theme
import pandas as pd
import matplotlib.pyplot as plt

ar_theme.apply()
df = pd.read_csv("data/ml_benchmarks.csv")
summary = df.groupby("model", as_index=False)[["macro_f1", "roc_auc", "ece", "p95_latency_ms"]].mean()
summary["macro_f1"] = summary["macro_f1"].round(3)
summary["roc_auc"] = summary["roc_auc"].round(3)
summary["ece"] = summary["ece"].round(3)
summary["p95_latency_ms"] = summary["p95_latency_ms"].round(1)
summary.to_csv("tables/model_summary.csv", index=False)

fig, ax = plt.subplots(figsize=(7.0, 3.0))
ax.bar(summary["model"], summary["macro_f1"], color=ar_theme.PRIMARY, width=0.5)
ax.set_ylim(0.75, 0.96)
ax.set_title("Mean Macro-F1 by Model")
fig.tight_layout()
ar_theme.save_svg(fig, "charts/f1_vs_latency.svg")
"""
            return LLMResponse(text=f"```python\n{fixed_script}\n```", model="mock")

        # Stage 6: Vision QA Reviewer
        if "Print Art Director" in sys_text:
            self.qa_rounds_seen += 1
            if has_images:
                self.saw_vision_images = True
            if self.qa_rounds_seen == 1:
                self.calls.append("qa_round_1_needs_fix")
                review = {
                    "overall_score": 7.4,
                    "passed": False,
                    "summary": "Add a brief recommendation callout to balance page 2.",
                    "issues": [
                        {
                            "page": 2,
                            "severity": "medium",
                            "target": "typst",
                            "chart_svg_path": None,
                            "description": "Missing explicit rollout recommendation callout.",
                            "concrete_fix": "Add a #callout(kind: \"recommendation\") after Table 1.",
                        }
                    ],
                }
            else:
                self.calls.append("qa_round_2_passed")
                review = {
                    "overall_score": 9.3,
                    "passed": True,
                    "summary": "Crisp hierarchy, zero overlaps, publication-grade.",
                    "issues": [],
                }
            return LLMResponse(text=json.dumps(review), model="mock-vision")

        # Stages 4/5 & QA Patch: Typst Author
        self.typst_attempts += 1
        if self.typst_attempts == 1:
            # Intentionally emit invalid Typst to verify compile self-healing!
            self.calls.append("typst_initial_broken")
            return LLMResponse(text='```typst\n#import "theme.typ": *\n#nonexistent_fn(\n```', model="mock")

        if "Apply the following Visual QA layout fixes" in user_text:
            self.calls.append("typst_qa_patched")
            extra_callout = '\n#callout(kind: "recommendation", title: "Rollout Plan")[Deploy V3_Distilled to Cohort A next sprint with 14-day shadow scoring on Cohort B.]\n'
        else:
            self.calls.append("typst_compile_healed")
            extra_callout = ""

        valid_typst = f"""#import "theme.typ": *

#show: report_setup.with(
  title: "Model V3 Distillation & Calibration Report",
  author: "Data Science Team",
  organization: "Applied ML",
  date: "November 2026",
  classification: "INTERNAL USE ONLY",
  page_size: "letter",
)

#cover_page(
  title: "Model V3 Distillation & Calibration Report",
  subtitle: "Accuracy, latency, and cohort stability evaluation",
  kicker: "Q4 ML Benchmark",
  author: "Data Science Team",
  organization: "Applied ML",
  date: "November 2026",
  classification: "INTERNAL USE ONLY",
  abstract: "V3_Distilled captures 99.2% of V3_Large accuracy while cutting p95 latency by 59%.",
)

#executive_summary(
  (
    [Macro-F1 improved to *0.914* mean across cohorts.],
    [p95 latency dropped to *58 ms* (down 31% vs baseline).],
  ),
  highlight: "Approve V3_Distilled for staged rollout starting in Cohort A.",
)

#kpi_strip((
  (label: "Mean Macro-F1", value: "0.914", delta: "+4.8 pts", positive: true),
  (label: "p95 Latency", value: "58 ms", delta: "-31%", positive: true),
  (label: "Mean ECE", value: "0.021", delta: "-42%", positive: true),
))

#section_header(
  "Model Performance Across Cohorts",
  kicker: "01 / BENCHMARKS",
  lead: "V3_Distilled leads on efficiency while matching V3_Large accuracy.",
)

#figure_block("charts/f1_vs_latency.svg", "Figure 1: Mean Macro-F1 across candidate models.")

#styled_table(csv("tables/model_summary.csv"), caption: "Table 1: Mean Metrics by Model", highlight_col: 1)
{extra_callout}
"""
        return LLMResponse(text=f"```typst\n{valid_typst}\n```", model="mock")


def test_full_six_stage_pipeline_with_retries_and_visual_qa(tmp_path: Path):
    mock_llm = _EndToEndMockLLM()
    stages_seen: list[str] = []

    result = generate_report(
        inputs=[FIXTURES_DIR / "ml_benchmarks.csv", FIXTURES_DIR / "experiment_notes.md"],
        prompt="Create an executive technical benchmark report.",
        theme="auto",
        output_dir=tmp_path,
        output_filename="v3_eval.pdf",
        llm=LLMConfig(provider="openai", model="mock-gpt", api_key="test-key"),
        branding=BrandingConfig(author="Data Science Team", organization="Applied ML", classification="INTERNAL USE ONLY"),
        visual_qa_rounds=2,
        save_intermediates=True,
        progress_callback=stages_seen.append,
        llm_client=mock_llm,
    )

    assert result.pdf_path.is_file()
    assert result.pdf_path.read_bytes().startswith(b"%PDF")
    assert result.theme == "modern_saas"
    assert result.page_count >= 2
    assert result.qa_score == 9.3
    assert len(result.qa_history) == 2
    assert result.qa_history[0].applied_typst_patch is True
    assert result.qa_history[1].passed is True
    assert mock_llm.saw_vision_images is True

    # Verify both self-healing loops actually executed
    assert "charts_initial_broken" in mock_llm.calls
    assert "charts_fixed" in mock_llm.calls
    assert "typst_initial_broken" in mock_llm.calls
    assert "typst_compile_healed" in mock_llm.calls
    assert "typst_qa_patched" in mock_llm.calls

    # Verify intermediates persisted cleanly
    assert result.typst_source_path and result.typst_source_path.is_file()
    assert len(result.chart_paths) == 1
    assert len(result.table_paths) == 1
    assert len(stages_seen) >= 5


def test_report_generator_dry_run(tmp_path: Path):
    mock_llm = _EndToEndMockLLM()
    gen = ReportGenerator(
        provider="anthropic",
        model="claude-opus-4-5",
        api_key="test-key",
        default_theme="swiss_grid",
        llm_client=mock_llm,
    )
    res = gen.generate(
        FIXTURES_DIR / "ml_benchmarks.csv",
        output_dir=tmp_path,
        dry_run=True,
    )
    assert res.theme == "swiss_grid"
    assert res.page_count == 0
    assert res.plan is not None
    assert not res.pdf_path.exists()


def test_cli_themes_list(capsys):
    rc = cli_main(["themes", "list"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "executive_board" in out
    assert "dark_telemetry" in out
    assert "10 bundled themes" in out
