"""Unit tests for input ingestion and deterministic profiling."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from autoreporter.ingest import ingest_inputs


def test_ingest_mixed_inputs_and_profile(tmp_path: Path):
    fixtures = Path(__file__).resolve().parent.parent / "fixtures"
    df = pd.DataFrame({"x": [1, 2, 3, 4, 5], "y": [2.0, 4.1, 5.9, 8.0, 10.2], "grp": ["a", "a", "b", "b", "b"]})
    workdir = tmp_path / "work"

    bundle = ingest_inputs(
        [
            fixtures / "ml_benchmarks.csv",
            fixtures / "experiment_notes.md",
            df,
            {"experiment_id": "exp-42", "best_f1": 0.914},
        ],
        workdir=workdir,
    )

    assert len(bundle.datasets) == 2
    assert len(bundle.documents) == 2
    assert (workdir / "data" / "ml_benchmarks.csv").is_file()
    assert (workdir / "data" / "experiment_notes.md").is_file()

    # Deterministic strong correlation detected on synthetic df (r ~ 1.0)
    df_profile = bundle.datasets[1]
    assert df_profile.row_count == 5
    assert df_profile.top_correlations
    assert df_profile.top_correlations[0]["r"] > 0.99

    md_ctx = bundle.to_prompt_context()
    assert "ml_benchmarks.csv" in md_ctx
    assert "experiment_notes.md" in md_ctx
    assert "exp-42" in md_ctx


def test_ingest_large_log_truncates_gracefully(tmp_path: Path):
    big_log = tmp_path / "train.log"
    lines = [f"step={i} epoch={i // 100} loss={1.0 / (i + 1):.4f} macro_f1=0.88" for i in range(2500)]
    big_log.write_text("\n".join(lines), encoding="utf-8")

    workdir = tmp_path / "work"
    bundle = ingest_inputs(big_log, workdir=workdir)
    assert len(bundle.documents) == 1
    assert bundle.documents[0].truncated is True
    assert "KEY METRIC" in bundle.documents[0].content
    # Full raw log is still staged intact for Python scripts
    assert (workdir / "data" / "train.log").read_text(encoding="utf-8").count("\n") == 2499
