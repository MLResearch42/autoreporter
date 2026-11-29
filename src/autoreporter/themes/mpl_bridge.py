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


def render_chart_helper_module(spec: ThemeSpec) -> str:
    """Generate a self-contained `ar_theme.py` module placed inside the chart execution dir."""
    fonts_dir = str(get_bundled_fonts_dir())
    tokens_json = json.dumps(spec.model_dump())
    return f'''"""Auto-generated theme helper for AutoReporter chart scripts."""
from __future__ import annotations
import json
import pathlib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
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

_FONTS_DIR = pathlib.Path({fonts_dir!r})

def apply() -> None:
    """Register bundled fonts and configure Matplotlib to match the active report theme."""
    if _FONTS_DIR.is_dir():
        for fp in sorted(_FONTS_DIR.glob("*.ttf")):
            font_manager.fontManager.addfont(str(fp))
    f = TOKENS["fonts"]
    plt.rcParams.update({{
        "figure.facecolor": BG,
        "axes.facecolor": BG,
        "savefig.facecolor": BG,
        "savefig.edgecolor": BG,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.14,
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

def save_svg(fig, path: str) -> None:
    """Save figure as a clean vector SVG matched to the report theme."""
    out = pathlib.Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out), format="svg", facecolor=BG, bbox_inches="tight", pad_inches=0.14)
    plt.close(fig)
'''
