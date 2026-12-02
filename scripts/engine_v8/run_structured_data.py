#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_structured_data.py — 单一管线的第一步：出生信息 → structured_data.md

本脚本只是 engine_v8（上游 PyJHora 引擎）的薄封装，不含任何占星逻辑。
所有计算由 engine.calculate_full_chart / transit.calc_transit / formatter.format_structured_data 完成。

用法：
  python run_structured_data.py ^
    --birth "1998-01-29 12:07" --lat 29.8987346 --lon 116.5438389 ^
    --tz Asia/Shanghai --place "江西省九江市彭泽县龙城镇" --gender 男 ^
    --out-dir work\\19980129
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from engine import calculate_full_chart      # noqa: E402
from transit import calc_transit             # noqa: E402
from formatter import format_structured_data  # noqa: E402

SIGNS = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]
EXPECTED_SAV_TOTAL = 337


def parse_birth(text: str):
    """接受 "YYYY-MM-DD HH:MM" 或 "YYYY-MM-DD HH:MM:SS"。"""
    text = text.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second
        except ValueError:
            continue
    raise SystemExit(f"无法解析出生时间: {text!r}（要 YYYY-MM-DD HH:MM）")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="出生信息 → structured_data.md（上游 PyJHora 引擎薄封装）"
    )
    ap.add_argument("--birth", required=True, help='例 "1998-01-29 12:07"')
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--tz", default="Asia/Shanghai")
    ap.add_argument("--place", default="")
    ap.add_argument("--gender", default="男")
    ap.add_argument("--relationship", default="")
    ap.add_argument("--time-precision", default="精确到分钟")
    ap.add_argument("--time-source", default="出生证/医院出生牌")
    ap.add_argument("--uncertainty", type=int, default=1,
                    help="出生时间不确定度（分钟），只影响分盘边界审计，不改报时")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--expect-sav-total", type=int, default=EXPECTED_SAV_TOTAL,
                    help="SAV 合计期望值，0 表示不校验")
    args = ap.parse_args(argv)

    year, month, day, hour, minute, second = parse_birth(args.birth)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)

    print(f">>> calculate_full_chart {args.birth} lat={args.lat} lon={args.lon} tz={args.tz}",
          flush=True)
    chart = calculate_full_chart(
        year=year, month=month, day=day,
        hour=hour, minute=minute, second=second,
        lat=args.lat, lon=args.lon,
        tz_str=args.tz,
        uncertainty_minutes=args.uncertainty,
    )
    print(f">>> lagna: {chart['lagna']['sign']} {chart['lagna']['deg_str']} "
          f"| ayanamsa: {chart.get('ayanamsa')}", flush=True)

    print(">>> calc_transit", flush=True)
    transit = calc_transit(
        chart["lagna"]["sign_idx"], chart["planets"]["Moon"]["sign_idx"], args.tz
    )

    meta = {
        "dob": f"{year:04d}-{month:02d}-{day:02d}",
        "time": f"{hour:02d}:{minute:02d}",
        "place": args.place,
        "lat": args.lat,
        "lon": args.lon,
        "time_precision": args.time_precision,
        "time_source": args.time_source,
    }
    user_info = {"gender": args.gender, "relationship": args.relationship}

    print(">>> format_structured_data", flush=True)
    md = format_structured_data(chart, transit, meta, user_info)

    out_md = os.path.join(out_dir, "structured_data.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write(md)
    print(f">>> wrote {out_md} ({os.path.getsize(out_md)} B)", flush=True)

    # ── 机检 ──────────────────────────────────────────
    cjk = len(re.findall(r"[\u4e00-\u9fff]", md))
    sav_total = sum(chart["sav"].get(s, 0) for s in SIGNS)
    checks, failed = [], 0

    def check(name, ok, detail=""):
        nonlocal failed
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            failed += 1

    check("sav_total", sav_total == args.expect_sav_total or args.expect_sav_total == 0,
          f"{sav_total} (expect {args.expect_sav_total})")
    check("planet_count", len(chart["planets"]) == 9, str(len(chart["planets"])))
    check("dasha_tree", len(chart["dashas"]) > 0, f"{len(chart['dashas'])} MD")
    n_h2 = len(re.findall(r"^## ", md, flags=re.M))
    check("contract_headings", n_h2 >= 7, f"{n_h2} 个二级标题")
    check("has_shadbala", "Shadbala" in md, "")
    check("has_sav", "SAV" in md, "")
    check("has_dasha", "Vimsottari" in md or "Dasha" in md, "")
    check("has_d9", "D9" in md, "")
    check("cjk_min", cjk >= 3000, f"{cjk} 汉字")
    check("no_placeholder", not re.search(r"TODO|待补|XXX", md), "")

    summary = {
        "input": {"birth": args.birth, "lat": args.lat, "lon": args.lon,
                  "tz": args.tz, "place": args.place, "gender": args.gender},
        "engine": {"module": "engine_v8 (upstream PyJHora)",
                   "upstream_commit": "8315552f6e3238fa7c2cc682632ac1a22921f293"},
        "output": {"structured_data_md": out_md,
                   "bytes": os.path.getsize(out_md),
                   "lines": md.count("\n") + 1,
                   "cjk": cjk},
        "ayanamsa": chart.get("ayanamsa"),
        "lagna": chart["lagna"],
        "sav": chart["sav"],
        "sav_total": sav_total,
        "dasha_counts": {
            "md": len(chart["dashas"]),
            "ad": sum(len(m.get("antardashas", [])) for m in chart["dashas"]),
            "pd": sum(len(a.get("pratyantardashas", []))
                      for m in chart["dashas"] for a in m.get("antardashas", [])),
        },
        "calc_errors": chart.get("calc_errors"),
        "checks": checks,
        "failed": failed,
    }
    out_json = os.path.join(out_dir, "run_summary.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2, default=str)

    # 机器可读快照：供 build_ext 交叉校验用（不是报告输入）
    snapshot = {
        "engine": "engine_v8 (upstream PyJHora) @ 8315552",
        "ayanamsa": chart.get("ayanamsa"),
        "lagna": {k: chart["lagna"].get(k) for k in
                  ("sign", "sign_idx", "deg_str", "longitude", "nakshatra")},
        "planets": {
            name: {k: p.get(k) for k in
                   ("sign", "sign_idx", "deg_str", "longitude", "house", "retrograde")}
            for name, p in chart["planets"].items()
        },
        "sav": chart["sav"],
    }
    with open(os.path.join(out_dir, "chart_snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2, default=str)

    print("\n=== 机检 ===")
    for c in checks:
        print(f"  {'OK  ' if c['ok'] else 'FAIL'} {c['check']:18s} {c['detail']}")
    print(f"\n{'ALL PASS' if failed == 0 else f'{failed} FAILED'}  |  "
          f"SAV total {sav_total}  |  CJK {cjk}")
    if chart.get("calc_errors"):
        print(f"calc_errors: {chart['calc_errors']}")
    print(f"summary: {out_json}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
