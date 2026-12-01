#!/usr/bin/env python3
"""On-demand Vimshottari MD/AD/PD dasha slice query tool.

Prevents dumping all 729 Pratyantardasha rows into LLM context at once while
allowing exact, un-truncated lookup for any Mahadasha, year, or date window.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def query_dasha_tree(
    dasha_tree: list[dict[str, Any]],
    *,
    maha: str | None = None,
    year: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    level: str = "pd",
) -> list[dict[str, Any]]:
    """Filter MD/AD/PD nodes from ``dasha_tree`` by lord, year, or date range."""
    if year is not None:
        date_from = f"{year:04d}-01-01"
        date_to = f"{year:04d}-12-31"

    def overlaps(start: str, end: str) -> bool:
        if date_from and end < date_from:
            return False
        if date_to and start > date_to:
            return False
        return True

    results: list[dict[str, Any]] = []
    maha_filter = maha.strip().lower() if maha else None
    for md in dasha_tree:
        if maha_filter and md["lord"].lower() != maha_filter:
            continue
        if not overlaps(md["start"], md["end"]):
            continue
        md_item = {
            "lord": md["lord"],
            "start": md["start"],
            "end": md["end"],
        }
        if level == "md":
            results.append(md_item)
            continue

        antars = []
        for ad in md.get("antardasha", []):
            if not overlaps(ad["start"], ad["end"]):
                continue
            ad_item = {
                "lord": ad["lord"],
                "start": ad["start"],
                "end": ad["end"],
            }
            if level == "pd":
                ad_item["pratyantardasha"] = [
                    {"lord": pd["lord"], "start": pd["start"], "end": pd["end"]}
                    for pd in ad.get("pratyantardasha", [])
                    if overlaps(pd["start"], pd["end"])
                ]
            antars.append(ad_item)
        md_item["antardasha"] = antars
        results.append(md_item)
    return results


def format_markdown_slice(nodes: list[dict[str, Any]], level: str) -> str:
    if not nodes:
        return "未匹配到指定区间的大运数据。"
    lines: list[str] = []
    for md in nodes:
        lines.append(f"### MD {md['lord']} (`{md['start']}` → `{md['end']}`)")
        if level == "md":
            continue
        for ad in md.get("antardasha", []):
            lines.append(f"- **AD {md['lord']}-{ad['lord']}** (`{ad['start']}` → `{ad['end']}`)")
            if level == "pd":
                for pd in ad.get("pratyantardasha", []):
                    lines.append(
                        f"  - PD {md['lord']}-{ad['lord']}-{pd['lord']} (`{pd['start']}` → `{pd['end']}`)"
                    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="On-demand Vimshottari MD/AD/PD query tool")
    parser.add_argument("json_file", help="Path to structured_data_native.json")
    parser.add_argument("--maha", help="Filter by Mahadasha lord (e.g. Rahu)")
    parser.add_argument("--year", type=int, help="Filter periods overlapping calendar year (e.g. 2026)")
    parser.add_argument("--from", dest="date_from", help="Start date YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", help="End date YYYY-MM-DD")
    parser.add_argument("--level", choices=("md", "ad", "pd"), default="pd", help="Output granularity")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.json_file).read_text(encoding="utf-8"))
    tree = payload.get("dasha", {}).get("dasha_tree")
    if not isinstance(tree, list) or not tree:
        print("ERROR: payload.dasha.dasha_tree missing or empty", file=sys.stderr)
        return 1

    sliced = query_dasha_tree(
        tree,
        maha=args.maha,
        year=args.year,
        date_from=args.date_from,
        date_to=args.date_to,
        level=args.level,
    )
    if args.format == "json":
        print(json.dumps(sliced, ensure_ascii=False, indent=2))
    else:
        print(format_markdown_slice(sliced, args.level))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
