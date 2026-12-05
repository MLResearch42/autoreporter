"""Charts drawn at their printed size, the save_svg layout check, and high-resolution review images."""

from __future__ import annotations

import base64
import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from autoreporter.compiler import TypstCompiler
from autoreporter.llm.base import MAX_IMAGE_TOKENS, ImageInput, fit_ppi, image_tokens
from autoreporter.pipeline.author import REVIEW_PAGE_PPI
from autoreporter.pipeline.charts import BuiltArtifacts, _chart_width_note, svg_size_in
from autoreporter.pipeline.reviewer import _chart_previews
from autoreporter.themes import ThemeRegistry
from autoreporter.themes.mpl_bridge import chart_widths_in

CATS = "['North America', 'South America', 'Western Europe', 'Eastern Europe', 'Asia Pacific', 'Middle East']"
MANY = "['North America', 'South America', 'Western Europe', 'Eastern Europe', 'Asia Pacific', 'Middle East', 'Sub-Saharan Africa', 'Oceania']"


def _run_chart(wd: Path, body: str, strict: bool = True) -> subprocess.CompletedProcess:
    script = wd / "chart_test.py"
    script.write_text(
        "import ar_theme, matplotlib.pyplot as plt\nar_theme.apply()\n" + body, encoding="utf-8"
    )
    env = {"AR_LAYOUT_STRICT": "1" if strict else "0", "MPLBACKEND": "Agg", "PYTHONUTF8": "1"}
    return subprocess.run(
        [sys.executable, script.name], cwd=wd, capture_output=True, text=True,
        env={**__import__("os").environ, **env},
    )


@pytest.fixture()
def wd(tmp_path: Path) -> Path:
    out = tmp_path / "wd"
    ThemeRegistry().stage_into("executive_board", out, page_size="letter")
    return out


def test_chart_widths_follow_page_and_theme_margins():
    registry = ThemeRegistry()
    full, half = chart_widths_in(registry.get("executive_board"), "letter")
    assert full == pytest.approx(8.5 - 2 * 0.78 - 16 / 72, abs=0.002)
    assert half == pytest.approx((8.5 - 2 * 0.78 - 16 / 72) / 2 - 16 / 72, abs=0.002)
    mono_full, _ = chart_widths_in(registry.get("technical_monograph"), "letter")
    assert mono_full == pytest.approx(8.5 - 0.80 - 2.35 - 16 / 72, abs=0.002)


def test_save_svg_draws_at_printed_width_and_records_slot(wd: Path):
    res = _run_chart(
        wd,
        f"fig, ax = plt.subplots(figsize=(16, 7))\nax.barh({CATS}, range(6))\n"
        "ar_theme.save_svg(fig, 'charts/a.svg')\n"
        f"fig, ax = plt.subplots(figsize=(4, 3))\nax.barh({CATS}[:3], range(3))\n"
        "ar_theme.save_svg(fig, 'charts/b.svg', width='half')\n",
    )
    assert res.returncode == 0, res.stderr
    full, half = chart_widths_in(ThemeRegistry().get("executive_board"), "letter")
    w, h = svg_size_in(wd / "charts/a.svg")
    assert w == pytest.approx(full, abs=0.01)
    assert h == pytest.approx(full * 7 / 16, abs=0.01)  # aspect ratio kept
    assert svg_size_in(wd / "charts/b.svg")[0] == pytest.approx(half, abs=0.01)
    assert "full width" in _chart_width_note(wd / "charts/a.svg")
    assert "half width" in _chart_width_note(wd / "charts/b.svg")


def test_save_svg_rejects_overlapping_and_tiny_text(wd: Path):
    crowded = f"fig, ax = plt.subplots()\nax.bar({MANY}, range(8))\nar_theme.save_svg(fig, 'charts/c.svg')\n"
    res = _run_chart(wd, crowded)
    assert res.returncode != 0
    assert "ChartLayoutError" in res.stderr and "overlaps" in res.stderr
    assert not (wd / "charts/c.svg").exists()

    tiny = "fig, ax = plt.subplots()\nax.plot([1, 2])\nax.tick_params(labelsize=5)\nar_theme.save_svg(fig, 'charts/t.svg')\n"
    res = _run_chart(wd, tiny)
    assert res.returncode != 0 and "minimum is 7.0pt" in res.stderr

    # Last attempt (non-strict): keep the chart and warn instead of losing it.
    res = _run_chart(wd, crowded, strict=False)
    assert res.returncode == 0 and "WARNING: Chart layout problems" in res.stdout
    assert (wd / "charts/c.svg").exists()


def test_clean_charts_pass_the_check(wd: Path):
    res = _run_chart(
        wd,
        f"fig, ax = plt.subplots()\nb = ax.barh({CATS}, [3.2, 4.1, 2.2, 5.0, 6.3, 1.1])\n"
        "ax.bar_label(b, fmt='%.1f', padding=3)\nax.set_xlabel('Revenue ($M)')\nax.set_title('By region')\n"
        "ar_theme.save_svg(fig, 'charts/ok.svg')\n"
        "fig, ax = plt.subplots()\nax.bar(['Q1', 'Q2', 'Q3', 'Q4'], [1, 2, 3, 4])\n"
        "ax.tick_params(axis='x', rotation=30)\nar_theme.save_svg(fig, 'charts/rot.svg')\n",
    )
    assert res.returncode == 0, res.stderr


def test_figure_block_embeds_chart_at_natural_size(wd: Path):
    res = _run_chart(
        wd, f"fig, ax = plt.subplots()\nax.barh({CATS}, range(6))\nar_theme.save_svg(fig, 'charts/a.svg')\n"
    )
    assert res.returncode == 0, res.stderr
    src = wd / "report.typ"
    src.write_text(
        '#import "theme.typ": *\n#show: report_setup.with(title: "T")\n'
        '#figure_block("charts/a.svg", "Figure 1: Caption.")\n'
        '#two_col([#figure_block("charts/a.svg", "Shrunk to fit.")], [Text.])\n',
        encoding="utf-8",
    )
    result = TypstCompiler().compile_pdf(src, root=wd)
    assert result.page_count >= 1


def test_page_review_resolution_fits_vision_limits_natively():
    for w_in, h_in in [(8.5, 11.0), (210 / 25.4, 297 / 25.4), (11.0, 6.1875)]:
        w_px, h_px = round(w_in * REVIEW_PAGE_PPI), round(h_in * REVIEW_PAGE_PPI)
        assert image_tokens(w_px, h_px) <= MAX_IMAGE_TOKENS
        assert max(w_px, h_px) <= 2576


def test_to_base64_caps_visual_tokens():
    buf = io.BytesIO()
    Image.new("RGB", (2400, 2400), (0, 0, 0)).save(buf, format="PNG")
    b64, _ = ImageInput(data=buf.getvalue()).to_base64()
    out = Image.open(io.BytesIO(base64.b64decode(b64)))
    assert image_tokens(*out.size) <= MAX_IMAGE_TOKENS
    assert out.size[0] > 1568  # no longer capped at the old standard-tier limit


def test_chart_previews_render_each_chart_sharply(wd: Path):
    res = _run_chart(
        wd, f"fig, ax = plt.subplots()\nax.barh({CATS}, range(6))\nar_theme.save_svg(fig, 'charts/a.svg')\n"
    )
    assert res.returncode == 0, res.stderr
    arts = BuiltArtifacts(chart_paths=[wd / "charts/a.svg", wd / "charts/missing.svg"])
    previews = _chart_previews(TypstCompiler(), arts, wd, limit=12)
    assert list(previews) == ["charts/a.svg"]  # a broken chart is skipped, not fatal
    img = Image.open(io.BytesIO(previews["charts/a.svg"]))
    assert image_tokens(*img.size) <= MAX_IMAGE_TOKENS
    w_in, h_in = svg_size_in(wd / "charts/a.svg")
    assert img.size[0] == pytest.approx(w_in * fit_ppi(w_in, h_in), abs=2)
    assert not (wd / "_ar_image_preview.typ").exists()
