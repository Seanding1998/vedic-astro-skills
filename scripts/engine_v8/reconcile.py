#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
reconcile.py — structured_data.md 对账器（P2 硬门禁）

用途：把我们引擎产出的 structured_data.md 与金标准逐行比对，
      只放行已知易变行（生成日期戳等），其余任何差异一律 FAIL。

用法：
  python reconcile.py --ours work\\...\\structured_data.md `
                      --golden tests\\golden\\1998-01-29\\structured_data.md

退出码：0 = 一致；1 = 有差异（打印差异明细）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

# 已知易变行：只放行这些模式命中的整行
VOLATILE_PATTERNS = [
    r"^>\s*提取时间点[：:]",        # 生成日期戳
    r"^>\s*生成时间[：:]",
]


def is_volatile(line: str) -> bool:
    return any(re.search(p, line) for p in VOLATILE_PATTERNS)


def load(path: str):
    with open(path, "r", encoding="utf-8") as f:
        # 统一换行，避免 CRLF/LF 造成假差异
        return f.read().replace("\r\n", "\n").replace("\r", "\n").split("\n")


def compare(ours_path: str, golden_path: str, max_report: int = 30):
    ours = load(ours_path)
    golden = load(golden_path)

    result = {
        "ours": {"path": os.path.abspath(ours_path),
                 "bytes": os.path.getsize(ours_path),
                 "lines": len(ours)},
        "golden": {"path": os.path.abspath(golden_path),
                   "bytes": os.path.getsize(golden_path),
                   "lines": len(golden)},
        "line_count_match": len(ours) == len(golden),
        "diffs": [],
        "volatile_skipped": 0,
        "pass": False,
    }

    n = min(len(ours), len(golden))
    for i in range(n):
        a, b = ours[i].rstrip(), golden[i].rstrip()
        if a == b:
            continue
        if is_volatile(a) and is_volatile(b):
            result["volatile_skipped"] += 1
            continue
        if len(result["diffs"]) < max_report:
            result["diffs"].append({
                "line": i + 1,
                "ours": a[:400],
                "golden": b[:400],
            })

    # 行数不等时，把多出来的尾巴也算差异
    if len(ours) != len(golden):
        longer, shorter, tag = (ours, golden, "ours") if len(ours) > len(golden) else (golden, ours, "golden")
        for i in range(len(shorter), min(len(longer), len(shorter) + max_report)):
            result["diffs"].append({
                "line": i + 1,
                "ours": longer[i][:400] if tag == "ours" else "",
                "golden": longer[i][:400] if tag == "golden" else "",
                "note": f"仅在 {tag} 中存在的行",
            })

    result["diff_count"] = len(result["diffs"])
    result["pass"] = (result["diff_count"] == 0 and result["line_count_match"])
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="structured_data.md 对账（P2 硬门禁）")
    ap.add_argument("--ours", required=True)
    ap.add_argument("--golden", required=True)
    ap.add_argument("--max-report", type=int, default=30)
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    r = compare(args.ours, args.golden, args.max_report)

    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["pass"] else 1

    print("=== structured_data.md 对账 ===")
    print(f"  ours   : {r['ours']['bytes']:>8} B  {r['ours']['lines']:>5} lines")
    print(f"  golden : {r['golden']['bytes']:>8} B  {r['golden']['lines']:>5} lines")
    print(f"  跳过易变行: {r['volatile_skipped']}")
    print(f"  差异条数  : {r['diff_count']}")
    if r["diffs"]:
        print("\n--- 差异明细 ---")
        for d in r["diffs"]:
            print(f"  L{d['line']}{(' ' + d['note']) if d.get('note') else ''}")
            print(f"    ours  : {d['ours']}")
            print(f"    golden: {d['golden']}")
    print()
    print("RESULT:", "PASS ✅ 数值层零差异" if r["pass"] else "FAIL ❌ 存在差异，禁止进入下一步")
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
