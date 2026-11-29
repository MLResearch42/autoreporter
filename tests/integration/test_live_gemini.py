"""Live end-to-end test using Gemini via Google's OpenAI-compatible API.

Run with:
    export GEMINI_API_KEY="your-key"
    pytest tests/integration/test_live_gemini.py -m live -v -s
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from autoreporter import BrandingConfig, LLMConfig, generate_report

try:  # python-dotenv is a dev-only extra; its absence must not break offline test collection
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

if load_dotenv is not None:
    load_dotenv()


@pytest.mark.live
def test_live_gemini_end_to_end_report(tmp_path: Path):
    api_key = os.environ.get("AUTOREPORTER_API_KEY") or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        pytest.skip("Set GEMINI_API_KEY or AUTOREPORTER_API_KEY (or create .env) to run live Gemini tests.")

    model = os.environ.get("AUTOREPORTER_MODEL", "gemini-2.5-flash")
    base_url = os.environ.get(
        "AUTOREPORTER_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )

    result = generate_report(
        inputs=[FIXTURES_DIR / "ml_benchmarks.csv", FIXTURES_DIR / "experiment_notes.md"],
        prompt="Create a sharp executive technical benchmark report comparing V3_Distilled against Prod_V2 and V3_Large.",
        theme="executive_board",
        output_dir=tmp_path,
        output_filename="live_gemini_report.pdf",
        llm=LLMConfig(
            provider="openai",
            base_url=base_url,
            model=model,
            api_key=api_key,
        ),
        audience="executive",
        max_pages=4,
        visual_qa_rounds=1,
        branding=BrandingConfig(
            author="Data Science Team",
            organization="Applied Research",
            classification="INTERNAL USE ONLY",
        ),
        save_intermediates=True,
        progress_callback=print,
    )

    assert result.pdf_path.is_file()
    assert result.pdf_path.read_bytes().startswith(b"%PDF")
    assert result.page_count >= 2
    print(f"\nLive Gemini PDF generated: {result.pdf_path} ({result.page_count} pages, QA score={result.qa_score})")
