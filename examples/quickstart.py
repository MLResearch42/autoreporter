"""Quickstart example demonstrating AutoReporter with swappable LLM endpoints."""

from pathlib import Path

from autoreporter import BrandingConfig, LLMConfig, generate_report, list_themes


def main() -> None:
    print("Available themes:", [t.id for t in list_themes()])

    fixtures = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

    # Example configured for Gemini via OpenAI-compatible endpoint (swap base_url/model for your work gateway)
    result = generate_report(
        inputs=[fixtures / "ml_benchmarks.csv", fixtures / "experiment_notes.md"],
        prompt="Highlight why V3_Distilled is ready for staged rollout and clearly flag Cohort_B drift risks.",
        theme="executive_board",  # or "auto", "swiss_grid", "technical_monograph", "dark_telemetry", ...
        output_dir="./reports",
        output_filename="v3_benchmark_report.pdf",
        llm=LLMConfig(
            provider="openai",  # use "anthropic" for native Anthropic Messages API
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            model="gemini-2.5-flash",
            # api_key=...  # or set AUTOREPORTER_API_KEY / GEMINI_API_KEY
        ),
        audience="executive",
        max_pages=4,
        visual_qa_rounds=2,
        branding=BrandingConfig(
            author="Data Science Team",
            organization="Applied Research Lab",
            classification="INTERNAL USE ONLY",
        ),
        save_intermediates=True,
        progress_callback=print,
    )

    print(f"Generated: {result.pdf_path} ({result.page_count} pages, QA score={result.qa_score})")


if __name__ == "__main__":
    main()
