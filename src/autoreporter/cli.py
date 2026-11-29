"""Command-line interface for AutoReporter."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from autoreporter import BrandingConfig, LLMConfig, ThemeRegistry, __version__, generate_report


def _cmd_themes_list(_args: argparse.Namespace) -> int:
    reg = ThemeRegistry()
    print(f"AutoReporter v{__version__} — {len(reg.list_themes())} bundled themes:\n")
    for spec in reg.list_themes():
        print(f"  {spec.id:22s}  {spec.name} ({spec.category})")
        print(f"  {'':22s}  {spec.tagline}")
        print(f"  {'':22s}  Best for: {spec.best_for}\n")
    return 0


def _positive_int(value: str) -> int:
    ivalue = int(value)
    if ivalue < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return ivalue


def _non_negative_int(value: str) -> int:
    ivalue = int(value)
    if ivalue < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {value}")
    return ivalue


def _build_llm_config(args: argparse.Namespace) -> LLMConfig:
    """Build LLMConfig passing only flags the user actually set.

    Passing ``None``/hard-coded defaults explicitly would bypass LLMConfig's env-var default
    factories, silently ignoring AUTOREPORTER_MODEL / _PROVIDER / _BASE_URL / _VISION_MODEL /
    _CA_BUNDLE.
    """
    overrides = {
        "provider": args.provider,
        "model": args.model,
        "base_url": args.base_url,
        "api_key": args.api_key,
        "vision_model": args.vision_model,
        "ca_bundle": args.ca_bundle,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
    }
    kwargs = {k: v for k, v in overrides.items() if v is not None}
    if args.insecure:
        kwargs["verify_ssl"] = False
    return LLMConfig(**kwargs)


def _cmd_build(args: argparse.Namespace) -> int:
    llm_cfg = _build_llm_config(args)
    branding = BrandingConfig(
        title=args.title,
        author=args.author,
        organization=args.org,
        logo_path=args.logo,
        classification=args.classification,
    )

    out_dir = Path(args.output_dir) if args.output_dir else None
    out_name = args.output_filename
    if args.output:
        p = Path(args.output)
        out_dir = p.parent
        out_name = p.name

    toc_val: bool | str = "auto"
    if args.toc == "true":
        toc_val = True
    elif args.toc == "false":
        toc_val = False

    def _log(msg: str) -> None:
        if not args.quiet:
            print(msg, file=sys.stderr)

    result = generate_report(
        args.inputs,
        prompt=args.prompt,
        theme=args.theme,
        output_dir=out_dir,
        output_filename=out_name,
        llm=llm_cfg,
        audience=args.audience,
        tone=args.tone,
        max_pages=args.max_pages,
        page_size=args.page_size,
        toc=toc_val,  # type: ignore[arg-type]
        include_charts=not args.no_charts,
        visual_qa_rounds=args.qa_rounds,
        branding=branding,
        save_intermediates=args.save_intermediates,
        dry_run=args.dry_run,
        progress_callback=_log,
    )

    if args.dry_run:
        import json

        print(json.dumps(result.plan, indent=2))
        return 0

    print(f"PDF written: {result.pdf_path} ({result.page_count} pages, theme={result.theme})")
    if result.qa_score is not None:
        print(f"Visual QA score: {result.qa_score:.1f}/10")
    if result.intermediates_dir:
        print(f"Intermediates saved: {result.intermediates_dir}")
    for warn in result.warnings:
        print(f"Warning: {warn}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autoreporter",
        description="Offline-first LLM-driven PDF report generator powered by Typst.",
    )
    parser.add_argument("--version", action="version", version=f"autoreporter {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # themes subcommand
    themes_p = sub.add_parser("themes", help="Inspect curated report themes")
    themes_sub = themes_p.add_subparsers(dest="themes_cmd", required=True)
    list_p = themes_sub.add_parser("list", help="List all bundled themes")
    list_p.set_defaults(func=_cmd_themes_list)

    # build subcommand
    build_p = sub.add_parser("build", help="Generate a PDF report from input files")
    build_p.add_argument("inputs", nargs="+", help="Input files or directories (.csv, .md, .txt, .parquet, .png, ...)")
    build_p.add_argument("-p", "--prompt", default=None, help="Optional editorial direction prompt")
    build_p.add_argument("-t", "--theme", default="executive_board", help="Theme ID or 'auto'")
    build_p.add_argument("-o", "--output", default=None, help="Output PDF path (overrides --output-dir/--output-filename)")
    build_p.add_argument("--output-dir", default=None, help="Output directory")
    build_p.add_argument("--output-filename", default=None, help="Output PDF filename")
    build_p.add_argument(
        "--provider",
        default=None,
        choices=["auto", "openai", "anthropic"],
        help="LLM SDK to use (default: AUTOREPORTER_PROVIDER or 'auto')",
    )
    build_p.add_argument("--model", default=None, help="LLM model name (default: AUTOREPORTER_MODEL or gpt-4o)")
    build_p.add_argument("--base-url", default=None, help="Custom LLM API base URL (or set AUTOREPORTER_BASE_URL)")
    build_p.add_argument("--api-key", default=None, help="API key (or set AUTOREPORTER_API_KEY)")
    build_p.add_argument("--vision-model", default=None, help="Optional override model for Visual QA (or AUTOREPORTER_VISION_MODEL)")
    build_p.add_argument("--ca-bundle", default=None, help="Optional corporate TLS CA bundle path (or AUTOREPORTER_CA_BUNDLE)")
    build_p.add_argument("--insecure", action="store_true", help="Disable TLS certificate verification (not recommended)")
    build_p.add_argument("--temperature", type=float, default=None, help="Sampling temperature (default 0.3)")
    build_p.add_argument("--max-tokens", type=_positive_int, default=None, help="Max output tokens per LLM call (default 8192)")
    build_p.add_argument("--audience", default="mixed", choices=["executive", "technical", "mixed", "stakeholder"])
    build_p.add_argument("--tone", default=None)
    build_p.add_argument("--max-pages", type=_positive_int, default=None)
    build_p.add_argument("--page-size", default="letter", choices=["letter", "a4", "widescreen_16_9"])
    build_p.add_argument("--toc", default="auto", choices=["auto", "true", "false"])
    build_p.add_argument("--no-charts", action="store_true", help="Disable Stage 3 chart generation")
    build_p.add_argument("--qa-rounds", type=_non_negative_int, default=2, help="Vision QA polish rounds (0 to disable)")
    build_p.add_argument("--title", default=None)
    build_p.add_argument("--author", default=None)
    build_p.add_argument("--org", default=None)
    build_p.add_argument("--logo", default=None)
    build_p.add_argument("--classification", default=None, help="Optional header/footer classification banner")
    build_p.add_argument("--save-intermediates", action="store_true", help="Keep .typ, chart scripts, SVGs, and plan.json")
    build_p.add_argument("--dry-run", action="store_true", help="Plan only; print JSON plan without compiling PDF")
    build_p.add_argument("-q", "--quiet", action="store_true")
    build_p.set_defaults(func=_cmd_build)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, KeyError, ValueError) as exc:
        # Expected user errors (missing input, unknown theme, no API key, bad config):
        # print a clean message instead of a traceback (set AUTOREPORTER_DEBUG=1 for the trace).
        if os.environ.get("AUTOREPORTER_DEBUG"):
            raise
        msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"autoreporter: error: {msg}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("autoreporter: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
