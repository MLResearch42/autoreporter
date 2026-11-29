"""Theme registry and Matplotlib styling bridge."""

from autoreporter.themes.mpl_bridge import apply_matplotlib_theme, register_bundled_fonts_matplotlib
from autoreporter.themes.registry import (
    ThemeColors,
    ThemeFonts,
    ThemeLayout,
    ThemeRegistry,
    ThemeSpec,
)

__all__ = [
    "ThemeColors",
    "ThemeFonts",
    "ThemeLayout",
    "ThemeRegistry",
    "ThemeSpec",
    "apply_matplotlib_theme",
    "register_bundled_fonts_matplotlib",
]
