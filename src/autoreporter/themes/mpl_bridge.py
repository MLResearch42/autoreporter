"""Matplotlib / Seaborn theme bridge ensuring charts match the active Typst theme."""

from __future__ import annotations

import json

from autoreporter.compiler.typst_runner import get_bundled_fonts_dir
from autoreporter.themes.registry import ThemeSpec

_FONTS_REGISTERED = False


def register_bundled_fonts_matplotlib() -> None:
    """Register all bundled OFL TTF fonts with Matplotlib once per process."""
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    from matplotlib import font_manager

    fonts_dir = get_bundled_fonts_dir()
    for font_file in sorted(fonts_dir.glob("*.ttf")):
        font_manager.fontManager.addfont(str(font_file))
    _FONTS_REGISTERED = True


def apply_matplotlib_theme(spec: ThemeSpec) -> None:
    """Apply a ThemeSpec's colors, typography, and grid aesthetics to Matplotlib."""
    import matplotlib.pyplot as plt
    from cycler import cycler

    register_bundled_fonts_matplotlib()
    c = spec.colors
    f = spec.fonts

    bg = c.bg
    ink = c.ink
    muted = c.ink_muted
    border = c.border

    plt.rcParams.update(
        {
            "figure.facecolor": bg,
            "axes.facecolor": bg,
            "savefig.facecolor": bg,
            "savefig.edgecolor": bg,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.14,
            "svg.fonttype": "path",
            "font.family": "sans-serif",
            "font.sans-serif": [f.body, f.heading, "Inter", "DejaVu Sans"],
            "font.size": 9.5,
            "axes.titlesize": 11.5,
            "axes.titleweight": "normal",
            "axes.titlepad": 10,
            "axes.titlelocation": "left",
            "axes.labelsize": 9.5,
            "axes.labelcolor": ink,
            "axes.labelpad": 6,
            "text.color": ink,
            "xtick.color": muted,
            "ytick.color": muted,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 8.5,
            "axes.edgecolor": border,
            "axes.linewidth": 0.8,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "grid.color": border,
            "grid.linestyle": "-",
            "grid.linewidth": 0.6,
            "grid.alpha": 0.65,
            "legend.frameon": True,
            "legend.facecolor": c.surface,
            "legend.edgecolor": border,
            "legend.fontsize": 8.5,
            "axes.prop_cycle": cycler(color=c.chart_palette),
        }
    )


# Mirrors the page sizes in base_components.typ and the figure_block / two_col spacing.
_PAGE_WIDTH_IN = {"letter": 8.5, "a4": 210 / 25.4, "widescreen_16_9": 11.0}
_FIGURE_INSET_IN = 16 / 72  # figure_block box inset: 8pt each side
_TWO_COL_GUTTER_IN = 16 / 72  # two_col default gutter


def _to_inches(length: str) -> float:
    value = length.strip()
    for unit, factor in (("in", 1.0), ("pt", 1 / 72), ("mm", 1 / 25.4), ("cm", 1 / 2.54)):
        if value.endswith(unit):
            return float(value[: -len(unit)]) * factor
    raise ValueError(f"Unsupported length {length!r} (use in, pt, mm or cm)")


def chart_widths_in(spec: ThemeSpec, page_size: str = "letter") -> tuple[float, float]:
    """(full, half) printed chart widths in inches: the space inside a figure_block on this page."""
    left = _to_inches(spec.layout.page_margin_x)
    right = _to_inches(spec.layout.page_margin_right or spec.layout.page_margin_x)
    text_width = _PAGE_WIDTH_IN[page_size] - left - right
    full = text_width - _FIGURE_INSET_IN
    half = (text_width - _TWO_COL_GUTTER_IN) / 2 - _FIGURE_INSET_IN
    return round(full, 3), round(half, 3)


def render_chart_helper_module(spec: ThemeSpec, page_size: str = "letter") -> str:
    """Generate a self-contained `ar_theme.py` module placed inside the chart execution dir."""
    fonts_dir = str(get_bundled_fonts_dir())
    tokens_json = json.dumps(spec.model_dump())
    full_w, half_w = chart_widths_in(spec, page_size)
    return f'''"""Auto-generated theme helper for AutoReporter chart scripts."""
from __future__ import annotations
import itertools
import json
import math
import os
import pathlib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.text import Text
from cycler import cycler

TOKENS = json.loads({tokens_json!r})
COLORS = TOKENS["colors"]
PALETTE = COLORS["chart_palette"]
PRIMARY = COLORS["primary"]
ACCENT = COLORS["accent"]
INK = COLORS["ink"]
MUTED = COLORS["ink_muted"]
BG = COLORS["bg"]
SURFACE = COLORS["surface"]
BORDER = COLORS["border"]
SUCCESS = COLORS["success"]
WARNING = COLORS["warning"]
DANGER = COLORS["danger"]

# Exact printed widths (inches) of a chart slot in this report: full page width, or one column
# of #two_col. save_svg() resizes every figure to one of these, so font sizes print as written.
FULL_WIDTH_IN = {full_w!r}
HALF_WIDTH_IN = {half_w!r}
MIN_FONT_PT = 7.0

_FONTS_DIR = pathlib.Path({fonts_dir!r})
# The pipeline sets this to "0" on a script's last attempt so a chart with minor layout
# problems is still kept (with a warning) instead of being dropped from the report.
_STRICT = os.environ.get("AR_LAYOUT_STRICT", "1") != "0"


class ChartLayoutError(RuntimeError):
    """Raised by save_svg when chart text overlaps, is cut off, or is too small to read."""


def apply() -> None:
    """Register bundled fonts and configure Matplotlib to match the active report theme."""
    if _FONTS_DIR.is_dir():
        for fp in sorted(_FONTS_DIR.glob("*.ttf")):
            font_manager.fontManager.addfont(str(fp))
    f = TOKENS["fonts"]
    plt.rcParams.update({{
        "figure.figsize": (FULL_WIDTH_IN, round(FULL_WIDTH_IN * 0.45, 2)),
        "figure.constrained_layout.use": True,
        "figure.facecolor": BG,
        "axes.facecolor": BG,
        "savefig.facecolor": BG,
        "savefig.edgecolor": BG,
        "svg.fonttype": "path",
        "font.family": "sans-serif",
        "font.sans-serif": [f["body"], f["heading"], "Inter", "DejaVu Sans"],
        "font.size": 9.5,
        "axes.titlesize": 11.5,
        "axes.titleweight": "normal",
        "axes.titlepad": 10,
        "axes.titlelocation": "left",
        "axes.labelsize": 9.5,
        "axes.labelcolor": INK,
        "axes.labelpad": 6,
        "text.color": INK,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "axes.edgecolor": BORDER,
        "axes.linewidth": 0.8,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": BORDER,
        "grid.linestyle": "-",
        "grid.linewidth": 0.6,
        "grid.alpha": 0.65,
        "legend.frameon": True,
        "legend.facecolor": SURFACE,
        "legend.edgecolor": BORDER,
        "legend.fontsize": 8.5,
        "axes.prop_cycle": cycler(color=PALETTE),
    }})


def _iter_axes(fig) -> list:
    """Return (ax, effectively_visible) for every axes in `fig`, including child axes."""
    seen: set[int] = set()
    out = []
    queue = [(ax, ax.get_visible()) for ax in fig.axes]
    while queue:
        ax, vis = queue.pop(0)
        if id(ax) in seen:
            continue
        seen.add(id(ax))
        out.append((ax, vis))
        for child in getattr(ax, "child_axes", ()):
            queue.append((child, vis and child.get_visible()))
    return out


def _tick_labels(axis) -> list:
    """Visible tick labels that are actually drawn (ticks inside the axis view limits)."""
    lo, hi = sorted(axis.get_view_interval())
    tol = (hi - lo) * 1e-6 + 1e-12
    labels = []
    for tick in axis.get_major_ticks() + axis.get_minor_ticks():
        if not tick.get_visible():
            continue
        loc = tick.get_loc()
        if loc is None or not (lo - tol <= loc <= hi + tol):
            continue
        labels.extend(t for t in (tick.label1, tick.label2) if t.get_visible() and t.get_text().strip())
    return labels


def _short(text: Text) -> str:
    s = " ".join(text.get_text().split())
    return repr(s if len(s) <= 30 else s[:27] + "...")


def check_layout(fig) -> list[str]:
    """Return readable descriptions of text that overlaps, is cut off, or is too small."""
    fig.canvas.draw()
    px_per_pt = fig.dpi / 72.0
    tol = 0.75 * px_per_pt
    problems: list[str] = []

    tick_ids = set()
    hidden_ids = set()
    rotated_x_groups = []
    groups = []
    for ax, ax_vis in _iter_axes(fig):
        for axis, name in ((ax.xaxis, "x"), (ax.yaxis, "y")):
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                tick_ids.update((id(tick.label1), id(tick.label2)))
            if not ax_vis or not axis.get_visible():
                hidden_ids.update(id(t) for t in axis.findobj(Text))
                continue
            labels = _tick_labels(axis)
            if name == "x" and any(t.get_rotation() % 90 for t in labels):
                rotated_x_groups.append(labels)
            else:
                groups.append(labels)
        if not ax_vis:
            hidden_ids.update(id(t) for t in ax.findobj(Text))
            continue
        leg = ax.get_legend()
        if leg is not None and not leg.get_visible():
            hidden_ids.update(id(t) for t in leg.findobj(Text))

    for leg in fig.legends:
        if not leg.get_visible():
            hidden_ids.update(id(t) for t in leg.findobj(Text))

    texts = [
        t for t in fig.findobj(Text)
        if id(t) not in tick_ids and id(t) not in hidden_ids and t.get_visible() and t.get_text().strip()
    ]
    texts += [t for g in groups for t in g]

    small = []
    for t in texts + [t for g in rotated_x_groups for t in g]:
        if t.get_fontsize() < MIN_FONT_PT - 0.05:
            small.append(t)
        bb = t.get_window_extent()
        if (bb.x0 < -tol or bb.y0 < -tol or bb.x1 > fig.bbox.x1 + tol or bb.y1 > fig.bbox.y1 + tol):
            problems.append(f"text {{_short(t)}} is cut off at the edge of the figure")

    if small:
        smallest = min(t.get_fontsize() for t in small)
        problems.append(
            f"{{len(small)}} text items (e.g. {{_short(small[0])}}) are as small as {{smallest:.1f}}pt; "
            f"the printed minimum is {{MIN_FONT_PT}}pt"
        )

    # Rotated labels have loose axis-aligned boxes, so check the gap between tick anchors instead.
    for labels in rotated_x_groups:
        rotated = [t for t in labels if t.get_rotation() % 90]
        if len(rotated) < 2:
            continue
        anchors = sorted(t.get_transform().transform(t.get_position())[0] for t in rotated)
        sin_angle = min(abs(math.sin(math.radians(t.get_rotation()))) for t in rotated)
        gap = min(b - a for a, b in zip(anchors, anchors[1:])) * sin_angle
        need = max(t.get_fontsize() for t in rotated) * px_per_pt * 1.05
        if gap < need:
            problems.append(
                "rotated x tick labels overlap each other; use horizontal bars (barh) for long "
                "category names, or show fewer/shorter labels"
            )

    upright = [t for t in texts if t.get_rotation() % 90 == 0]
    for a, b in itertools.combinations(upright, 2):
        ba, bb = a.get_window_extent(), b.get_window_extent()
        overlap_w = min(ba.x1, bb.x1) - max(ba.x0, bb.x0)
        overlap_h = min(ba.y1, bb.y1) - max(ba.y0, bb.y0)
        if overlap_w > tol and overlap_h > tol:
            problems.append(f"text {{_short(a)}} overlaps text {{_short(b)}}")

    return list(dict.fromkeys(problems))


def save_svg(fig, path: str, width: str = "full") -> None:
    """Save the figure as a vector SVG at its exact printed width, after checking text layout.

    width="full" spans the page; width="half" fits one column of #two_col. The figure keeps
    its aspect ratio, so font sizes set in points are the sizes printed in the PDF.
    """
    if width not in ("full", "half"):
        raise ValueError('save_svg width must be "full" or "half"')
    target_w = HALF_WIDTH_IN if width == "half" else FULL_WIDTH_IN
    w, h = fig.get_size_inches()
    fig.set_size_inches(target_w, min(max(h * target_w / w, 1.8), 8.0))
    prev_engine = fig.get_layout_engine()
    if type(prev_engine).__name__ != "ConstrainedLayoutEngine":
        try:
            fig.set_layout_engine("constrained")
            fig.canvas.draw()
        except Exception:
            fig.set_layout_engine(prev_engine)
            if prev_engine is None:
                try:
                    fig.tight_layout()
                except Exception:
                    pass
    problems = check_layout(fig)
    if problems:
        msg = f"Chart layout problems in {{path}}:\\n- " + "\\n- ".join(problems[:10])
        if _STRICT:
            plt.close(fig)
            raise ChartLayoutError(msg)
        print("WARNING: " + msg)
    out = pathlib.Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        str(out), format="svg", facecolor=BG,
        metadata={{"Description": f"autoreporter-width:{{width}}"}},
    )
    plt.close(fig)
'''
