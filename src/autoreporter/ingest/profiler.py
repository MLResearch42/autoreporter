"""Input loader and deterministic profiler for tabular, narrative, log, and image inputs."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from PIL import Image

from autoreporter.ingest.models import DataBundle, DatasetProfile, ImageAsset, TextDocument

TABULAR_EXTS = {".csv", ".tsv", ".parquet", ".xlsx", ".xls"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg"}
TEXT_EXTS = {".md", ".markdown", ".txt", ".log", ".json", ".jsonl", ".yaml", ".yml", ".rst"}

MAX_INLINE_TEXT_CHARS = 42_000


def _fmt_num(val: Any) -> str:
    if pd.isna(val):
        return "NaN"
    fval = float(val)
    if abs(fval) >= 1000 or (0 < abs(fval) < 0.001):
        return f"{fval:.4g}"
    return f"{fval:.4f}".rstrip("0").rstrip(".")


def profile_dataframe(df: pd.DataFrame, name: str, rel_path: str) -> DatasetProfile:
    """Compute exact deterministic summary statistics for a DataFrame."""
    n_rows, n_cols = df.shape
    col_summaries: list[dict[str, Any]] = []

    for col_name in df.columns[:60]:
        series = df[col_name]
        missing_pct = float(series.isna().mean() * 100.0) if n_rows > 0 else 0.0
        entry: dict[str, Any] = {
            "name": str(col_name),
            "dtype": str(series.dtype),
            "missing_pct": missing_pct,
        }
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            clean = series.dropna()
            if len(clean) > 0:
                q25, q50, q75 = np.percentile(clean.to_numpy(dtype=float), [25, 50, 75])
                entry.update(
                    {
                        "min": _fmt_num(clean.min()),
                        "p25": _fmt_num(q25),
                        "median": _fmt_num(q50),
                        "mean": _fmt_num(clean.mean()),
                        "p75": _fmt_num(q75),
                        "max": _fmt_num(clean.max()),
                        "std": _fmt_num(clean.std(ddof=1)) if len(clean) > 1 else "0",
                    }
                )
        else:
            clean = series.dropna().astype(str)
            entry["nunique"] = int(clean.nunique())
            top = clean.value_counts().head(5)
            entry["top_values"] = [(str(k)[:48], int(v)) for k, v in top.items()]
        col_summaries.append(entry)

    # Pairwise correlations among numeric columns
    top_corrs: list[dict[str, Any]] = []
    num_df = df.select_dtypes(include=[np.number])
    if num_df.shape[1] >= 2 and n_rows >= 3:
        corr = num_df.iloc[:, :20].corr(numeric_only=True)
        pairs: list[tuple[float, str, str, float]] = []
        cols = list(corr.columns)
        for i in range(len(cols)):
            for j in range(i + 1, len(cols)):
                r = corr.iloc[i, j]
                if not pd.isna(r) and abs(float(r)) >= 0.35:
                    pairs.append((abs(float(r)), str(cols[i]), str(cols[j]), float(r)))
        pairs.sort(reverse=True)
        top_corrs = [
            {"col_a": a, "col_b": b, "r": r} for _, a, b, r in pairs[:8]
        ]

    sample_head = df.head(6).to_csv(index=False) if n_rows > 0 else ""
    sample_tail = df.tail(3).to_csv(index=False) if n_rows > 9 else ""

    return DatasetProfile(
        name=name,
        rel_path=rel_path,
        row_count=int(n_rows),
        col_count=int(n_cols),
        columns=col_summaries,
        top_correlations=top_corrs,
        sample_head=sample_head,
        sample_tail=sample_tail,
    )


def _summarize_large_text(text: str, max_chars: int = MAX_INLINE_TEXT_CHARS) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    lines = text.splitlines()
    head = "\n".join(lines[:120])
    tail = "\n".join(lines[-80:])
    # Extract lines that look like metrics, headings, or summary findings
    metric_pattern = re.compile(
        r"(^#+\s|f1|auc|rmse|mae|loss|acc|accuracy|precision|recall|latency|p95|p99|epoch|best|summary|total|delta|score)",
        flags=re.IGNORECASE,
    )
    mid_lines = [ln for ln in lines[120:-80] if metric_pattern.search(ln)][:160]
    mid_block = "\n".join(mid_lines)
    combined = (
        f"[HEAD — first 120 lines]\n{head}\n\n"
        f"[KEY METRIC / HEADING LINES EXTRACTED FROM MIDDLE ({len(mid_lines)} lines)]\n{mid_block}\n\n"
        f"[TAIL — last 80 lines]\n{tail}"
    )
    return combined[:max_chars], True


def _unique_dest(data_dir: Path, filename: str) -> Path:
    base = Path(filename).stem
    suffix = Path(filename).suffix
    candidate = data_dir / f"{base}{suffix}"
    idx = 2
    while candidate.exists():
        candidate = data_dir / f"{base}_{idx}{suffix}"
        idx += 1
    return candidate


def _looks_binary(path: Path, probe_bytes: int = 8192) -> bool:
    """Heuristic: NUL bytes in the first block mean the file is not human-readable text."""
    try:
        with path.open("rb") as fh:
            return b"\x00" in fh.read(probe_bytes)
    except OSError:
        return False


def _detect_text_encoding(path: Path) -> str:
    """Best-effort encoding detection for CSV/TSV/text exports that are not UTF-8.

    Spreadsheet exports are frequently CP949 / Shift-JIS / Windows-1252; decoding them as UTF-8
    either crashes (pandas) or silently injects U+FFFD into the LLM context.
    """
    raw = path.read_bytes()
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(raw[:200_000]).best()
        if best is not None and best.encoding:
            return best.encoding
    except Exception:
        pass
    return "latin-1"  # never fails; preserves bytes 1:1


def _read_text_file(path: Path) -> str:
    return path.read_text(encoding=_detect_text_encoding(path), errors="replace")


def _load_tabular_file(path: Path) -> pd.DataFrame:
    ext = path.suffix.lower()
    if ext in {".csv", ".tsv"}:
        sep = "\t" if ext == ".tsv" else ","
        encoding = _detect_text_encoding(path)
        try:
            # utf-8-sig transparently strips an Excel BOM from the first header.
            return pd.read_csv(path, sep=sep, encoding="utf-8-sig" if encoding == "utf-8" else encoding)
        except pd.errors.EmptyDataError:
            return pd.DataFrame()
    if ext == ".parquet":
        return pd.read_parquet(path)
    if ext in {".xlsx", ".xls"}:
        return pd.read_excel(path)
    raise ValueError(f"Unsupported tabular extension: {ext}")


def ingest_inputs(
    inputs: str | Path | pd.DataFrame | dict[str, Any] | Sequence[Any],
    workdir: Path,
) -> DataBundle:
    """Normalize, profile, and stage all inputs into `<workdir>/data/`."""
    data_dir = workdir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    bundle = DataBundle(workdir=workdir)

    if isinstance(inputs, (str, Path, pd.DataFrame, dict)):
        raw_items: list[Any] = [inputs]
    else:
        raw_items = list(inputs)

    expanded_items: list[Any] = []
    for item in raw_items:
        if isinstance(item, (str, Path)):
            p = Path(item)
            if p.is_dir():
                for child in sorted(p.iterdir()):
                    if not child.is_file() or child.name.startswith("."):
                        continue
                    ext = child.suffix.lower()
                    if ext not in TABULAR_EXTS | IMAGE_EXTS | TEXT_EXTS and _looks_binary(child):
                        bundle.warnings.append(f"Skipped unsupported binary file in directory: {child.name}")
                        continue
                    expanded_items.append(child)
            else:
                expanded_items.append(item)
        else:
            expanded_items.append(item)

    inline_counter = 1
    for item in expanded_items:
        if isinstance(item, pd.DataFrame):
            dest = _unique_dest(data_dir, f"dataframe_{inline_counter}.csv")
            inline_counter += 1
            item.to_csv(dest, index=False)
            rel = dest.relative_to(workdir).as_posix()
            bundle.datasets.append(profile_dataframe(item, dest.name, rel))
            continue

        if isinstance(item, dict):
            dest = _unique_dest(data_dir, f"input_{inline_counter}.json")
            inline_counter += 1
            text = json.dumps(item, indent=2, default=str)
            dest.write_text(text, encoding="utf-8")
            content, trunc = _summarize_large_text(text)
            bundle.documents.append(
                TextDocument(
                    name=dest.name,
                    rel_path=dest.relative_to(workdir).as_posix(),
                    kind="json",
                    char_count=len(text),
                    line_count=text.count("\n") + 1,
                    content=content,
                    truncated=trunc,
                )
            )
            continue

        if isinstance(item, (str, Path)):
            p = Path(item)
            if not p.exists():
                # Treat non-existent multi-word or raw string as inline text input — but a single
                # path-like token (e.g. a mistyped "./results" directory) must fail loudly instead
                # of silently becoming the report's only "data".
                looks_like_path = (
                    isinstance(item, Path)
                    or (not any(ch.isspace() for ch in item) and ("/" in item or "\\" in item))
                )
                if (
                    isinstance(item, str)
                    and not looks_like_path
                    and ("\n" in item or len(item) > 80 or not p.suffix)
                ):
                    dest = _unique_dest(data_dir, f"inline_notes_{inline_counter}.txt")
                    inline_counter += 1
                    dest.write_text(item, encoding="utf-8")
                    content, trunc = _summarize_large_text(item)
                    bundle.documents.append(
                        TextDocument(
                            name=dest.name,
                            rel_path=dest.relative_to(workdir).as_posix(),
                            kind="text",
                            char_count=len(item),
                            line_count=item.count("\n") + 1,
                            content=content,
                            truncated=trunc,
                        )
                    )
                    continue
                raise FileNotFoundError(f"Input file not found: {p}")

            ext = p.suffix.lower()
            if ext in TABULAR_EXTS:
                df = _load_tabular_file(p)
                dest = _unique_dest(data_dir, f"{p.stem}.csv")
                # Always stage a normalized CSV copy so Python scripts & Typst can read cleanly
                df.to_csv(dest, index=False)
                rel = dest.relative_to(workdir).as_posix()
                bundle.datasets.append(profile_dataframe(df, p.name, rel))
            elif ext in IMAGE_EXTS:
                dest = _unique_dest(data_dir, p.name)
                shutil.copy2(p, dest)
                w = h = None
                if ext != ".svg":
                    try:
                        with Image.open(dest) as img:
                            w, h = img.size
                    except Exception:
                        pass
                bundle.images.append(
                    ImageAsset(
                        name=p.name,
                        rel_path=dest.relative_to(workdir).as_posix(),
                        width=w,
                        height=h,
                    )
                )
            else:
                if ext not in TEXT_EXTS and _looks_binary(p):
                    raise ValueError(
                        f"Unsupported binary input file: {p.name}. Supported: tabular "
                        f"{sorted(TABULAR_EXTS)}, images {sorted(IMAGE_EXTS)}, text {sorted(TEXT_EXTS)}."
                    )
                dest = _unique_dest(data_dir, p.name)
                raw_text = _read_text_file(p)
                # Stage a normalized UTF-8 copy so generated chart scripts can parse it reliably.
                dest.write_text(raw_text, encoding="utf-8")
                content, trunc = _summarize_large_text(raw_text)
                kind = ext.lstrip(".") or "text"
                bundle.documents.append(
                    TextDocument(
                        name=p.name,
                        rel_path=dest.relative_to(workdir).as_posix(),
                        kind=kind,
                        char_count=len(raw_text),
                        line_count=raw_text.count("\n") + 1,
                        content=content,
                        truncated=trunc,
                    )
                )
            continue

        raise TypeError(f"Unsupported input type: {type(item).__name__}")

    return bundle
