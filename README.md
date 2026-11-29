<p align="center">
  <img src="assets/banner.png" alt="AutoReporter — Offline-first LLM-driven PDF report generator" width="100%" />
</p>

# AutoReporter

**Offline-first, LLM-driven publication-grade PDF report generator** built for data scientists working in closed-network or enterprise environments.

Pass raw `.csv`, `.parquet`, `.xlsx`, `.md`, `.txt`, ML experiment logs, `pandas.DataFrame`s, or existing figures — AutoReporter profiles the data deterministically, plans an editorial story, computes verified summary tables and theme-matched vector SVG charts in Python, authors and compiles a Typst document with automatic compile self-healing, and optionally runs a **Vision LLM QA loop** on rendered page PNGs to catch layout or chart issues before writing the final PDF.

---

## Features

- **100% Offline-Ready:** Bundles 7 open-source OFL variable font families (`Inter`, `IBM Plex Sans`, `Source Serif 4`, `Newsreader`, `Plus Jakarta Sans`, `Space Grotesk`, `JetBrains Mono`) and self-contained Typst themes inside the wheel. Zero runtime internet fetches.
- **10 Curated Publication Themes (plus `theme="auto"`):** Every theme ships cohesive color tokens, typography, cover layout, and an automatic Matplotlib/Seaborn style bridge so charts look native to the report.
- **Dual Official SDK Support (`openai` + `anthropic`):** Easily swap `base_url`, `model`, `api_key`, `vision_model`, custom TLS `ca_bundle`, or gateway headers — works with OpenAI, Anthropic, Gemini's OpenAI-compatible API, vLLM, and corporate LiteLLM proxies.
- **Multi-Stage Self-Review Pipeline:**
  1. Deterministic Python profiling (exact stats, correlations, missingness, large-log extraction)
  2. Editorial planning (with optional `dry_run=True` plan inspection)
  3. Grounded Python chart & verified CSV table execution (with automatic error retry)
  4. Typst authoring + native `#csv(...)` table binding + compile self-healing loop
  5. Vision QA loop: renders pages to 144 PPI PNGs, sends base64 PNGs to the vision model, applies Typst/chart fixes, and guards against regressions.

---

## Installation

```bash
pip install autoreporter
# Optional Parquet & Excel support:
pip install "autoreporter[all-formats]"
```

Requires **Python 3.10+**.

---

## Quickstart (Python)

```python
from autoreporter import BrandingConfig, LLMConfig, generate_report

result = generate_report(
    inputs=["experiments.txt", "metrics.csv", "findings.md"],
    prompt="Executive summary highlighting V3 improvements over baseline and key rollout risks.",
    theme="executive_board",  # or "auto" or any of the 10 themes below
    output_dir="./reports",
    output_filename="v3_eval.pdf",
    llm=LLMConfig(
        provider="anthropic",  # "auto" | "openai" | "anthropic"
        base_url="https://internal-llm.corp",
        model="claude-opus-4-5",
        api_key="...",         # or set AUTOREPORTER_API_KEY
    ),
    audience="executive",      # "executive" | "technical" | "mixed" | "stakeholder"
    max_pages=6,
    visual_qa_rounds=2,        # 0 to skip Vision QA
    branding=BrandingConfig(
        author="Data Science Team",
        organization="Applied Research",
        classification="INTERNAL USE ONLY",
    ),
    save_intermediates=True,   # keep report.typ + chart scripts/SVGs for quick manual edits
)

print(result.pdf_path, result.page_count, result.qa_score)
```

### Using Gemini (OpenAI-Compatible Endpoint)

```python
llm = LLMConfig(
    provider="openai",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    model="gemini-2.5-flash",  # or gemini-2.5-pro
    api_key="...",             # or set GEMINI_API_KEY / AUTOREPORTER_API_KEY
)
```

### Reusable `ReportGenerator`

```python
from autoreporter import ReportGenerator

gen = ReportGenerator(
    provider="openai",
    base_url="https://internal-llm.corp/v1",
    model="gpt-5.4",
    default_theme="swiss_grid",
)
gen.generate("q4_metrics.csv", output_dir="./reports")
gen.generate(["ablation.txt", "notes.md"], theme="technical_monograph", output_dir="./reports")
```

### CLI

```bash
autoreporter themes list
autoreporter build metrics.csv notes.md --theme swiss_grid --max-pages 5 -o report.pdf
```

---

## Bundled Design Themes

| Theme ID | Name | Aesthetic |
| :--- | :--- | :--- |
| `executive_board` | Executive Boardroom | Deep navy & gold full-bleed cover, consulting KPI cards |
| `swiss_grid` | Swiss Grid | International Typographic Style, stark rules, vermilion accent |
| `technical_monograph` | Technical Monograph | Tufte-inspired serif monograph with wide right margin for `#sidenote` |
| `editorial_broadsheet` | Editorial Broadsheet | Economist/FT warm paper, double rules, burgundy & teal |
| `modern_saas` | Modern SaaS | Stripe/Linear tech annual report, indigo tinted cards |
| `scientific_journal` | Scientific Journal | Nature-style research review, forest teal, crisp figure captions |
| `warm_atelier` | Warm Atelier | Architectural annual report, ivory, terracotta & sage |
| `nordic_minimal` | Nordic Minimal | Ultra-airy Scandinavian clarity, fjord blue & stone gray |
| `bold_magazine` | Bold Magazine | Businessweek/Wired punch, dark header bands & electric amber |
| `dark_telemetry` | Dark Telemetry | Screen-first dark mode (obsidian surfaces, cyan & amber charts) |

---

## Development, Testing & Publishing to Internal PyPI

```bash
# Run offline unit + full 6-stage mocked integration tests + all 10 theme builds
pytest -m "not live"

# Run live end-to-end test against Gemini (requires GEMINI_API_KEY or .env)
pytest tests/integration/test_live_gemini.py -m live -v -s

# Build self-contained wheel & sdist (includes all bundled fonts & themes)
python -m build

# Upload to an internal PyPI index
twine upload --repository-url https://pypi.internal.corp/simple/ dist/*
```
