#!/usr/bin/env python3
"""Analyze repeated alphanumeric IDs (length >= 15) in an Excel column.

Usage (Windows CMD):
    python analyze_excel_guids.py "C:\\path\\to\\file.xlsx"
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter

import pandas as pd


DEFAULT_COLUMN = "Unnamed: 2"
PATTERN = re.compile(r"[A-Za-z0-9]{15,}")


def analyze_excel(file_path: str, column: str = DEFAULT_COLUMN) -> tuple[int, list[tuple[str, int]]]:
    """Return duplicate-count and first 10 duplicate (token, count) pairs."""
    df = pd.read_excel(file_path)

    if column not in df.columns:
        available = ", ".join(map(str, df.columns.tolist()))
        raise ValueError(
            f"Column '{column}' not found. Available columns: {available}"
        )

    titles = df[column].dropna().astype(str)
    matches_per_row = titles.str.findall(PATTERN)

    all_matches: list[str] = []
    for row_matches in matches_per_row:
        all_matches.extend(row_matches)

    counts = Counter(all_matches)
    duplicates = {token: count for token, count in counts.items() if count > 1}

    return len(duplicates), list(duplicates.items())[:10]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Find repeated alphanumeric tokens (length >= 15) in an Excel column "
            "and print duplicate statistics."
        )
    )
    parser.add_argument("excel_path", help="Path to .xlsx/.xls file")
    parser.add_argument(
        "--column",
        default=DEFAULT_COLUMN,
        help=f"Column name to analyze (default: {DEFAULT_COLUMN!r})",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        duplicate_len, sample = analyze_excel(args.excel_path, args.column)
    except FileNotFoundError:
        print(f"Error: file not found -> {args.excel_path}", file=sys.stderr)
        return 1
    except ValueError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001
        print(f"Unexpected error: {err}", file=sys.stderr)
        return 1

    print((duplicate_len, sample))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
