"""Typst compiler wrapper with offline bundled fonts and native PNG page rasterization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import typst


def get_bundled_fonts_dir() -> Path:
    """Return the path to the OFL font directory bundled inside the autoreporter package."""
    return (Path(__file__).resolve().parent.parent / "fonts").resolve()


class TypstCompileError(RuntimeError):
    """Raised when Typst compilation fails, carrying parsed error details for LLM self-healing."""

    def __init__(self, message: str, raw_error: str, line_number: int | None = None) -> None:
        super().__init__(message)
        self.raw_error = raw_error
        self.line_number = line_number

    def format_for_llm(self, source_text: str, context_lines: int = 8) -> str:
        """Build a concise, line-numbered diagnostic block for the LLM retry prompt."""
        lines = source_text.splitlines()
        parts = [f"Typst compilation error:\n{self.raw_error}"]
        if self.line_number is not None and 1 <= self.line_number <= len(lines):
            start = max(1, self.line_number - context_lines)
            end = min(len(lines), self.line_number + context_lines)
            snippet = []
            for idx in range(start, end + 1):
                marker = ">>>" if idx == self.line_number else "   "
                snippet.append(f"{marker} {idx:4d} | {lines[idx - 1]}")
            parts.append("Surrounding lines from report.typ:\n" + "\n".join(snippet))
        return "\n\n".join(parts)


def parse_typst_error_line(raw_error: str) -> int | None:
    """Extract the first referenced line number from a Typst compiler error message."""
    # Common Typst formats: "file.typ:42:10" or "┌─ file.typ:42:10" or "line 42"
    m = re.search(r"\.typ:(\d+):\d+", raw_error)
    if m:
        return int(m.group(1))
    m = re.search(r"line\s+(\d+)", raw_error, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))
    return None


@dataclass
class CompileResult:
    """Output of compiling a Typst document to PDF (and optionally PNG pages)."""

    pdf_bytes: bytes
    page_count: int
    png_pages: list[bytes]


class TypstCompiler:
    """Compiles `.typ` documents offline using bundled OFL fonts."""

    def __init__(
        self,
        extra_font_paths: list[str | Path] | None = None,
        ignore_system_fonts: bool = True,
    ) -> None:
        font_paths = [str(get_bundled_fonts_dir())]
        if extra_font_paths:
            font_paths.extend(str(Path(p).resolve()) for p in extra_font_paths)
        self.font_paths = font_paths
        self.ignore_system_fonts = ignore_system_fonts

    def compile_pdf(
        self,
        source_path: str | Path,
        output_path: str | Path | None = None,
        root: str | Path | None = None,
        render_pngs: bool = False,
        ppi: float = 144.0,
    ) -> CompileResult:
        """Compile a Typst file to PDF bytes (and optionally page PNGs for Visual QA)."""
        src = Path(source_path).resolve()
        root_dir = str(Path(root).resolve()) if root else str(src.parent)

        try:
            pdf_raw = typst.compile(
                str(src),
                root=root_dir,
                font_paths=self.font_paths,
                ignore_system_fonts=self.ignore_system_fonts,
            )
        except Exception as exc:
            raw_msg = str(exc)
            raise TypstCompileError(
                f"Typst compilation failed for {src.name}: {raw_msg}",
                raw_error=raw_msg,
                line_number=parse_typst_error_line(raw_msg),
            ) from exc

        if not isinstance(pdf_raw, (bytes, bytearray)):
            raise TypstCompileError(
                "Unexpected non-bytes PDF result from typst.compile",
                raw_error=repr(type(pdf_raw)),
            )
        pdf_bytes = bytes(pdf_raw)

        if output_path is not None:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(pdf_bytes)

        png_pages: list[bytes] = []
        if render_pngs:
            png_pages = self.render_pages_png(src, root=root_dir, ppi=ppi)
            page_count = len(png_pages)
        else:
            page_count = self._count_pdf_pages(pdf_bytes)

        return CompileResult(pdf_bytes=pdf_bytes, page_count=page_count, png_pages=png_pages)

    def render_pages_png(
        self,
        source_path: str | Path,
        root: str | Path | None = None,
        ppi: float = 144.0,
    ) -> list[bytes]:
        """Render every page of a Typst file directly to PNG bytes."""
        src = Path(source_path).resolve()
        root_dir = str(Path(root).resolve()) if root else str(src.parent)
        try:
            raw = typst.compile(
                str(src),
                root=root_dir,
                font_paths=self.font_paths,
                ignore_system_fonts=self.ignore_system_fonts,
                format="png",
                ppi=ppi,
            )
        except Exception as exc:
            raw_msg = str(exc)
            raise TypstCompileError(
                f"Typst PNG rendering failed for {src.name}: {raw_msg}",
                raw_error=raw_msg,
                line_number=parse_typst_error_line(raw_msg),
            ) from exc

        if isinstance(raw, (bytes, bytearray)):
            return [bytes(raw)]
        return [bytes(page) for page in raw]

    @staticmethod
    def _count_pdf_pages(pdf_bytes: bytes) -> int:
        """Fast lightweight page counter for Typst-generated PDFs."""
        # Typst emits standard `/Type /Page` objects (not `/Type /Pages`)
        matches = re.findall(rb"/Type\s*/Page\b", pdf_bytes)
        return max(1, len(matches))
