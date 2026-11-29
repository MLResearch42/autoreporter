"""Regression tests for reliability fixes across LLM adapters, Typst handling, charts, QA, CLI, ingest."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import openai
import pandas as pd
import pytest

from autoreporter.cli import _build_llm_config, build_parser
from autoreporter.compiler import TypstCompileError, TypstCompiler
from autoreporter.config import LLMConfig
from autoreporter.ingest.profiler import ingest_inputs
from autoreporter.llm.anthropic_client import AnthropicLLMClient
from autoreporter.llm.base import (
    ChatMessage,
    LLMClient,
    LLMResponse,
    build_httpx_verify,
    extract_code_block,
)
from autoreporter.llm.openai_client import OpenAILLMClient
from autoreporter.pipeline.charts import (
    BuiltArtifacts,
    _safe_script_name,
    build_charts_and_tables,
    normalize_artifact_path,
    normalize_csv_table,
    rebuild_chart_for_qa,
    resolve_chart_key,
)
from autoreporter.pipeline.orchestrator import _slugify
from autoreporter.pipeline.reviewer import _patch_rejection_reason, run_visual_qa_loop
from autoreporter.pipeline.schemas import ReportPlan, VisualReview
from autoreporter.themes import ThemeRegistry

MINIMAL_REPORT = """#import "theme.typ": *
#show: report_setup.with(title: "Robustness", author: "QA")

#section_header("Findings", kicker: "01 / TEST", lead: "Short lead.")

Body text for the robustness report.
"""


# ---------------------------------------------------------------------------
# Code-fence extraction
# ---------------------------------------------------------------------------
def test_extract_code_block_keeps_nested_raw_blocks():
    text = (
        "Here you go:\n```typst\n#import \"theme.typ\": *\n= Intro\n"
        "```python\nprint('hi')\n```\nAfter code.\n```\nThanks!"
    )
    code = extract_code_block(text, "typst")
    assert code.startswith('#import "theme.typ"')
    assert "print('hi')" in code
    assert code.endswith("After code.")


def test_extract_code_block_handles_truncated_response():
    text = "```typst\n#import \"theme.typ\": *\n= Intro\nUnfinished paragraph"
    assert extract_code_block(text, "typst") == '#import "theme.typ": *\n= Intro\nUnfinished paragraph'


def test_extract_code_block_language_alias_and_last_block():
    text = "```py\nx = 1\n```\nthen\n```python\nx = 2\n```"
    assert extract_code_block(text, "python") == "x = 2"
    assert extract_code_block("no fences here", "python") == "no fences here"


# ---------------------------------------------------------------------------
# Typst compiler diagnostics & component robustness
# ---------------------------------------------------------------------------
def _staged(tmp_path: Path, theme: str = "modern_saas") -> Path:
    wd = tmp_path / "wd"
    ThemeRegistry().stage_into(theme, wd)
    return wd


def test_typst_error_carries_location_and_snippet(tmp_path: Path):
    wd = _staged(tmp_path)
    src = wd / "report.typ"
    src.write_text('#import "theme.typ": *\nhello\n#foo(\n', encoding="utf-8")
    with pytest.raises(TypstCompileError) as info:
        TypstCompiler().compile_pdf(src)
    err = info.value
    assert "report.typ:3" in err.raw_error  # previously only "unclosed delimiter"
    assert err.line_number == 3
    assert ">>>    3 | #foo(" in err.format_for_llm(src.read_text())


def test_typst_component_error_maps_to_report_call_site(tmp_path: Path):
    wd = _staged(tmp_path)
    src = wd / "report.typ"
    src.write_text('#import "theme.typ": *\n#show: report_setup.with(title: "T")\n\n#kpi_strip(5)\n')
    with pytest.raises(TypstCompileError) as info:
        TypstCompiler().compile_pdf(src)
    # The error originates in base_components.typ (~line 600) but must map to report.typ line 4.
    assert info.value.line_number == 4


def test_components_accept_common_llm_argument_shapes(tmp_path: Path):
    wd = _staged(tmp_path)
    (wd / "tables").mkdir()
    ragged_csv = wd / "tables" / "ragged.csv"
    ragged_csv.write_bytes("﻿a,b,c\n1,2\n3,4,5,6\n".encode())
    # Typst's csv() rejects ragged files outright; Stage 3 normalizes them first.
    assert normalize_csv_table(ragged_csv) is True
    assert ragged_csv.read_text(encoding="utf-8") == "a,b,c\n1,2,\n3,4,5\n"
    assert normalize_csv_table(ragged_csv) is False  # idempotent
    src = wd / "report.typ"
    src.write_text(
        '#import "theme.typ": *\n#show: report_setup.with(title: "T")\n'
        "#executive_summary(([Only one bullet]))\n"
        '#kpi_strip((label: "Single", value: "1"))\n'
        '#styled_table(csv("tables/ragged.csv"), caption: "From CSV")\n'
        '#styled_table((("a", "b", "c"), ("1",), ("1", "2", "3", "4")), caption: "Inline ragged")\n',
        encoding="utf-8",
    )
    res = TypstCompiler().compile_pdf(src)
    assert res.pdf_bytes.startswith(b"%PDF")


# ---------------------------------------------------------------------------
# Schema leniency
# ---------------------------------------------------------------------------
def test_visual_review_normalizes_common_llm_variants():
    review = VisualReview.model_validate(
        {
            "overall_score": 85,
            "passed": False,
            "summary": "ok",
            "issues": [
                {"page": 0, "severity": "High", "target": "Layout", "description": "d", "concrete_fix": "f"},
                {"page": "3", "severity": "minor", "target": "Figure", "chart_svg_path": "",
                 "description": "d", "concrete_fix": "f"},
            ],
        }
    )
    assert review.overall_score == 8.5
    assert review.issues[0].page == 1
    assert review.issues[0].severity == "high"
    assert review.issues[0].target == "typst"
    assert review.issues[1].severity == "low"
    assert review.issues[1].target == "chart"
    assert review.issues[1].chart_svg_path is None


def test_report_plan_trims_excess_bullets_and_clamps_pages():
    plan = ReportPlan.model_validate(
        {
            "chosen_theme": "modern_saas",
            "title": "T",
            "subtitle": "S",
            "abstract": "A",
            "executive_takeaway": "E",
            "executive_bullets": [f"b{i}" for i in range(9)],
            "sections": [{"kicker": "K", "title": "T", "lead": "L"}],
            "target_pages": 80,
        }
    )
    assert len(plan.executive_bullets) == 6
    assert plan.target_pages == 50


# ---------------------------------------------------------------------------
# Chart artifact paths, script names, rebuild rollback
# ---------------------------------------------------------------------------
def test_normalize_artifact_path_variants(tmp_path: Path):
    assert normalize_artifact_path("./charts/a.svg", tmp_path) == "charts/a.svg"
    assert normalize_artifact_path("/charts/a.svg", tmp_path) == "charts/a.svg"
    assert normalize_artifact_path("charts\\a.svg", tmp_path) == "charts/a.svg"
    assert normalize_artifact_path(str(tmp_path / "tables" / "t.csv"), tmp_path) == "tables/t.csv"
    assert normalize_artifact_path("../../etc/passwd", tmp_path) is None
    assert normalize_artifact_path("", tmp_path) is None


def test_safe_script_name_avoids_shadowing_and_collisions():
    used: set[str] = set()
    assert _safe_script_name("ar_theme.py", used) == "ar_script_ar_theme.py"
    assert _safe_script_name("pandas", used) == "ar_script_pandas.py"
    assert _safe_script_name("build.py", used) == "build.py"
    assert _safe_script_name("build.py", used) == "build_2.py"
    assert _safe_script_name("../evil/x-y.py", used) == "x_y.py"


def test_resolve_chart_key_tolerates_loose_reviewer_paths(tmp_path: Path):
    arts = BuiltArtifacts(script_map={"charts/f1.svg": tmp_path / "chart_f1.py"})
    for loose in ("charts/f1.svg", "/charts/f1.svg", "./charts/f1.svg", "f1.svg", str(tmp_path / "charts/f1.svg")):
        assert resolve_chart_key(loose, arts, tmp_path) == "charts/f1.svg"
    assert resolve_chart_key("charts/other.svg", arts, tmp_path) is None


class _ScriptedLLM(LLMClient):
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def complete(self, messages, *, model=None, temperature=None, max_tokens=None, json_mode=False):
        self.calls += 1
        item = self.responses.pop(0) if self.responses else "```python\nraise SystemExit(1)\n```"
        if isinstance(item, Exception):
            raise item
        return LLMResponse(text=item, model="mock")


def test_rebuild_chart_restores_script_and_svg_on_failure(tmp_path: Path):
    wd = _staged(tmp_path)
    good_script = (
        "import ar_theme, matplotlib.pyplot as plt\nar_theme.apply()\n"
        "fig, ax = plt.subplots()\nax.plot([1, 2], [3, 4])\nar_theme.save_svg(fig, 'charts/c.svg')\n"
    )
    script = wd / "chart_c.py"
    script.write_text(good_script, encoding="utf-8")
    (wd / "charts").mkdir()
    original_svg = b"<svg>original-chart-bytes</svg>"
    (wd / "charts" / "c.svg").write_bytes(original_svg)
    arts = BuiltArtifacts(chart_paths=[wd / "charts/c.svg"], script_map={"charts/c.svg": script})

    llm = _ScriptedLLM(["```python\nraise RuntimeError('boom')\n```"] * 3)
    ok = rebuild_chart_for_qa(
        llm=llm,
        llm_config=LLMConfig(api_key="k"),
        chart_rel_path="/charts/c.svg",
        fix_instruction="make it nicer",
        artifacts=arts,
        workdir=wd,
    )
    assert ok is False
    assert script.read_text(encoding="utf-8") == good_script
    assert (wd / "charts" / "c.svg").read_bytes() == original_svg


def _tiny_plan() -> ReportPlan:
    return ReportPlan.model_validate(
        {
            "chosen_theme": "modern_saas",
            "title": "T",
            "subtitle": "S",
            "abstract": "A",
            "executive_takeaway": "E",
            "executive_bullets": ["a", "b"],
            "sections": [{"kicker": "K", "title": "T", "lead": "L"}],
            "charts": [
                {"id": "c", "output_svg": "charts/c.svg", "title": "C", "chart_type": "bar", "description": "d"}
            ],
            "target_pages": 2,
        }
    )


def test_chart_stage_degrades_gracefully_when_llm_fails(tmp_path: Path):
    wd = _staged(tmp_path)
    registry = ThemeRegistry()
    bundle = ingest_inputs(pd.DataFrame({"x": [1, 2, 3]}), wd)
    arts = build_charts_and_tables(
        llm=_ScriptedLLM([RuntimeError("gateway 503")] * 2),
        llm_config=LLMConfig(api_key="k"),
        plan=_tiny_plan(),
        bundle=bundle,
        theme_spec=registry.get("modern_saas"),
        workdir=wd,
    )
    assert arts.chart_paths == []
    assert any("continuing without charts" in w for w in arts.warnings)


def test_chart_stage_ignores_unsafe_output_paths(tmp_path: Path):
    wd = _staged(tmp_path)
    outside = tmp_path / "outside.svg"
    script = (
        "import ar_theme, matplotlib.pyplot as plt\nar_theme.apply()\n"
        "fig, ax = plt.subplots()\nax.plot([1, 2])\nar_theme.save_svg(fig, 'charts/c.svg')\n"
    )
    batch = {
        "scripts": [
            {
                "script_name": "ar_theme.py",  # would clobber the theme helper
                "expected_outputs": ["./charts/c.svg", str(outside)],
                "python_code": script,
            }
        ]
    }
    bundle = ingest_inputs(pd.DataFrame({"x": [1, 2, 3]}), wd)
    arts = build_charts_and_tables(
        llm=_ScriptedLLM([json.dumps(batch)]),
        llm_config=LLMConfig(api_key="k"),
        plan=_tiny_plan(),
        bundle=bundle,
        theme_spec=ThemeRegistry().get("modern_saas"),
        workdir=wd,
    )
    assert "charts/c.svg" in arts.script_map
    assert arts.script_map["charts/c.svg"].name == "ar_script_ar_theme.py"
    assert (wd / "ar_theme.py").read_text(encoding="utf-8").startswith('"""Auto-generated theme helper')
    assert any("unsafe expected output" in w for w in arts.warnings)
    # Must not raise (previously relative_to() crashed for out-of-workdir paths)
    assert "charts/c.svg" in arts.format_manifest_for_author(wd)


# ---------------------------------------------------------------------------
# Visual QA loop resilience
# ---------------------------------------------------------------------------
def test_patch_rejection_reason():
    original = '#import "theme.typ": *\n' + "Body text. " * 50
    assert _patch_rejection_reason(original, "") == "empty response"
    assert "theme import" in _patch_rejection_reason(original, "Body text. " * 60)
    assert "shrank" in _patch_rejection_reason(original, '#import "theme.typ": *\nshort')
    assert "truncated" in _patch_rejection_reason(original, original, truncated=True)
    assert _patch_rejection_reason(original, original + "\n#divider()") is None


class _QALLM(LLMClient):
    """Vision review demands a fix; the patch request then fails with an API error."""

    def __init__(self) -> None:
        self.review_calls = 0

    def complete(self, messages, *, model=None, temperature=None, max_tokens=None, json_mode=False):
        if "Print Art Director" in messages[0].text:
            self.review_calls += 1
            return LLMResponse(
                text=json.dumps(
                    {
                        "overall_score": 6.5,
                        "passed": False,
                        "summary": "needs work",
                        "issues": [
                            {"page": 1, "severity": "high", "target": "typst",
                             "description": "d", "concrete_fix": "f"}
                        ],
                    }
                ),
                model="mock",
            )
        raise openai.APIConnectionError(request=httpx.Request("POST", "http://gateway"))


def test_qa_loop_survives_patch_api_failure(tmp_path: Path):
    wd = _staged(tmp_path)
    src = wd / "report.typ"
    src.write_text(MINIMAL_REPORT, encoding="utf-8")
    compiler = TypstCompiler()
    compiled = compiler.compile_pdf(src, render_pngs=True)
    llm = _QALLM()

    out = run_visual_qa_loop(
        llm=llm,
        llm_config=LLMConfig(api_key="k"),
        compiler=compiler,
        typst_code=MINIMAL_REPORT,
        compile_result=compiled,
        plan=_tiny_plan(),
        artifacts=BuiltArtifacts(),
        max_pages=None,
        workdir=wd,
        rounds=3,
    )
    assert out.compile_result.pdf_bytes == compiled.pdf_bytes
    assert out.best_score == 6.5
    assert any("patch request failed" in w for w in out.warnings)
    assert llm.review_calls == 1  # unchanged document is not re-reviewed


# ---------------------------------------------------------------------------
# LLM adapters & config
# ---------------------------------------------------------------------------
def _bad_request(message: str, param: str | None = None) -> openai.BadRequestError:
    resp = httpx.Response(400, request=httpx.Request("POST", "https://api.example/v1/chat/completions"))
    return openai.BadRequestError(message, response=resp, body={"error": {"message": message, "param": param}})


def _fake_completion(text: str = "ok", finish_reason: str = "stop"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish_reason)],
        usage=None,
        model="o4-mini",
    )


def test_openai_adapts_to_reasoning_model_parameter_rejections():
    client = OpenAILLMClient(LLMConfig(provider="openai", model="o4-mini", api_key="k"))
    seen: list[dict] = []

    def fake_create(**kwargs):
        seen.append(dict(kwargs))
        if "max_tokens" in kwargs:
            raise _bad_request("Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.", "max_tokens")
        if "temperature" in kwargs:
            raise _bad_request("Unsupported value: 'temperature' does not support 0.3.", "temperature")
        return _fake_completion(finish_reason="length")

    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    resp = client.complete([ChatMessage(role="user", text="hi")])
    assert resp.text == "ok"
    assert resp.truncated is True
    assert "max_completion_tokens" in seen[-1] and "temperature" not in seen[-1]

    # Learned adjustments are reused: the next call succeeds on the first request.
    seen.clear()
    client.complete([ChatMessage(role="user", text="again")])
    assert len(seen) == 1


def test_openai_empty_choices_raise_clear_error():
    client = OpenAILLMClient(LLMConfig(provider="openai", model="gpt-4o", api_key="k"))
    client._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: SimpleNamespace(choices=[], usage=None, model="x")))
    )
    with pytest.raises(RuntimeError, match="no choices"):
        client.complete([ChatMessage(role="user", text="hi")])


def test_anthropic_retries_without_temperature_and_flags_truncation():
    client = AnthropicLLMClient(LLMConfig(provider="anthropic", model="claude-x", api_key="k"))
    seen: list[dict] = []

    def fake_create(**kwargs):
        seen.append(dict(kwargs))
        if "temperature" in kwargs:
            resp = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
            raise anthropic.BadRequestError("temperature is not supported for this model", response=resp, body=None)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="done")],
            usage=None,
            model="claude-x",
            stop_reason="max_tokens",
        )

    client._client = SimpleNamespace(messages=SimpleNamespace(create=fake_create))
    client._sdk_supports_temperature = True  # simulate a legacy SDK that still sends it
    resp = client.complete([ChatMessage(role="user", text="hi")])
    assert resp.text == "done"
    assert resp.truncated is True
    assert "temperature" in seen[0] and "temperature" not in seen[-1]
    seen.clear()
    client.complete([ChatMessage(role="user", text="again")])
    assert len(seen) == 1  # learned: no wasted 400 on later calls


def _sdk_transport_module(sdk_http_client):
    """Return the httpx-compatible module the SDK's client is built on (httpx or httpx2)."""
    import importlib

    root = type(sdk_http_client).__mro__[1].__module__.partition(".")[0]
    return importlib.import_module(root)


def test_real_sdk_clients_construct_and_round_trip_through_their_http_stack():
    """Regression: anthropic>=2 / openai>=3 are built on httpx2 and reject a plain httpx.Client."""
    oa = OpenAILLMClient(
        LLMConfig(provider="openai", model="gpt-4o", api_key="k", base_url="https://gw.test/v1",
                  extra_headers={"X-Team": "ds"}, max_retries=0)
    )
    an = AnthropicLLMClient(
        LLMConfig(provider="anthropic", model="claude-x", api_key="k", base_url="https://gw.test",
                  max_retries=0)
    )
    seen_headers: list[str | None] = []

    def openai_handler(request):
        seen_headers.append(request.headers.get("x-team"))
        assert request.url.path.endswith("/chat/completions")
        return hx_oa.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 0, "model": "gpt-4o",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "hello from openai"}}],
        })

    def anthropic_handler(request):
        assert request.url.path.endswith("/v1/messages")
        body = json.loads(request.content)
        assert body["system"] == "s" and body["messages"][0]["role"] == "user"
        if not an._sdk_supports_temperature:
            assert "temperature" not in body
        return hx_an.Response(200, json={
            "id": "m1", "type": "message", "role": "assistant", "model": "claude-x",
            "content": [{"type": "text", "text": "hello from claude"}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 3, "output_tokens": 4},
        })

    hx_oa = _sdk_transport_module(oa._http_client)
    hx_an = _sdk_transport_module(an._http_client)
    oa._http_client._transport = hx_oa.MockTransport(openai_handler)
    an._http_client._transport = hx_an.MockTransport(anthropic_handler)

    assert oa.complete([ChatMessage(role="user", text="hi")]).text == "hello from openai"
    assert seen_headers == ["ds"]
    resp = an.complete([ChatMessage(role="system", text="s"), ChatMessage(role="user", text="hi")])
    assert resp.text == "hello from claude"
    assert resp.usage["total_tokens"] == 7


def test_provider_auto_routes_v1_gateway_to_openai_even_for_claude_models():
    cfg = LLMConfig(provider="auto", model="claude-sonnet-4-5", base_url="https://llm.corp/v1", api_key="k")
    assert cfg.resolved_provider() == "openai"
    cfg2 = LLMConfig(provider="auto", model="claude-sonnet-4-5", base_url="https://anthropic-proxy.corp", api_key="k")
    assert cfg2.resolved_provider() == "anthropic"


def test_gemini_endpoint_prefers_gemini_key(monkeypatch):
    monkeypatch.delenv("AUTOREPORTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-key")
    cfg = LLMConfig(
        provider="openai",
        model="gemini-2.5-flash",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    assert cfg.resolved_api_key() == "gm-key"
    assert LLMConfig(provider="openai", model="gpt-4o").resolved_api_key() == "sk-openai"


def test_missing_ca_bundle_fails_fast(tmp_path: Path):
    with pytest.raises(FileNotFoundError, match="CA bundle"):
        build_httpx_verify(str(tmp_path / "nope.pem"), True)
    assert build_httpx_verify(None, False) is False
    assert build_httpx_verify(None, True) is True


def test_cli_respects_env_vars_unless_flag_given(monkeypatch):
    monkeypatch.setenv("AUTOREPORTER_MODEL", "env-model")
    monkeypatch.setenv("AUTOREPORTER_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("AUTOREPORTER_PROVIDER", "anthropic")
    parser = build_parser()

    cfg = _build_llm_config(parser.parse_args(["build", "x.csv", "--api-key", "k"]))
    assert cfg.model == "env-model"
    assert cfg.base_url == "https://env.example/v1"
    assert cfg.provider == "anthropic"
    assert cfg.temperature == 0.3

    cfg2 = _build_llm_config(parser.parse_args(["build", "x.csv", "--model", "flag-model", "--provider", "openai"]))
    assert cfg2.model == "flag-model"
    assert cfg2.provider == "openai"


def test_cli_rejects_invalid_numeric_args():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["build", "x.csv", "--max-pages", "0"])
    with pytest.raises(SystemExit):
        parser.parse_args(["build", "x.csv", "--qa-rounds", "-1"])


# ---------------------------------------------------------------------------
# Ingest & orchestrator helpers
# ---------------------------------------------------------------------------
def test_ingest_non_utf8_csv_and_text(tmp_path: Path):
    csv_path = tmp_path / "sales.csv"
    csv_path.write_bytes("city,revenue\nZürich,10\nMünchen,20\n".encode("cp1252"))
    notes = tmp_path / "notes.txt"
    notes.write_bytes("Café results improved\n".encode("cp1252"))
    bundle = ingest_inputs([csv_path, notes], tmp_path / "wd")
    assert bundle.datasets[0].row_count == 2
    assert "Zürich" in bundle.datasets[0].sample_head
    assert "Café" in bundle.documents[0].content
    # Staged copy is normalized to UTF-8 for downstream chart scripts
    staged = tmp_path / "wd" / bundle.documents[0].rel_path
    assert "Café" in staged.read_text(encoding="utf-8")


def test_ingest_mistyped_path_raises_instead_of_becoming_text(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        ingest_inputs("./experiments/results_v3", tmp_path / "wd")
    # Genuine inline prose is still accepted
    bundle = ingest_inputs("Q3 summary: revenue grew 12% quarter over quarter.", tmp_path / "wd2")
    assert bundle.documents and bundle.documents[0].kind == "text"


def test_ingest_directory_skips_binary_files(tmp_path: Path):
    src = tmp_path / "inputs"
    src.mkdir()
    (src / "model.pkl").write_bytes(b"\x80\x04\x95\x00\x00binary")
    (src / "notes.md").write_text("# Notes\nAll good.", encoding="utf-8")
    bundle = ingest_inputs(src, tmp_path / "wd")
    assert [d.name for d in bundle.documents] == ["notes.md"]
    assert any("model.pkl" in w for w in bundle.warnings)


def test_slugify_keeps_non_latin_titles():
    assert _slugify("Q4 Model Review!") == "q4_model_review"
    assert _slugify("모델 성능 보고서") == "모델_성능_보고서"
    assert _slugify("***") == "report"
