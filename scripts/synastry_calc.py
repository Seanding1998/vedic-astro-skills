#!/usr/bin/env python3
"""Bi-directional Vedic astrology synastry calculator (vedic-synastry).

Takes two verified JSON charts from vedic_native_calculator.py and computes:
1. 36-point Ashtakoota + extended kutas (Mahendra, Stree Deergha, Vedha, Rajju).
2. Kuja (Mangal) Dosha check for both charts.
3. Bi-directional whole-sign house overlays (Person A planets in Person B houses and vice versa).
4. Moon/Lagna relative distance (1-7, 2-12, 5-9, 6-8, etc.) and shared Dasha periods.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dashaflow.matchmaking import calculate_ashtakoot

from vedic_native_calculator import PLANET_ORDER, SIGNS, house_from_lagna


def _check_kuja_dosha(chart: dict[str, Any]) -> dict[str, Any]:
    mars = chart["planets"]["Mars"]
    lagna_idx = int(chart["lagna"]["sign_idx"])
    moon_idx = int(chart["planets"]["Moon"]["sign_idx"])
    venus_idx = int(chart["planets"]["Venus"]["sign_idx"])

    h_lagna = house_from_lagna(int(mars["sign_idx"]), lagna_idx)
    h_moon = house_from_lagna(int(mars["sign_idx"]), moon_idx)
    h_venus = house_from_lagna(int(mars["sign_idx"]), venus_idx)
    dosha_houses = {1, 2, 4, 7, 8, 12}

    present_from_lagna = h_lagna in dosha_houses
    present_from_moon = h_moon in dosha_houses
    present_from_venus = h_venus in dosha_houses
    cancellations: list[str] = []
    if mars["sign"] in {"Aries", "Scorpio", "Capricorn"}:
        cancellations.append(f"Mars in own/exalted sign ({mars['sign']})")
    if chart["planets"]["Jupiter"]["house"] in {1, 4, 7, 10} or mars["house"] in chart["graha_drishti"]["Jupiter"]["aspected_houses"]:
        cancellations.append("Jupiter aspect/kendra mitigation")

    return {
        "from_lagna": {"house": h_lagna, "present": present_from_lagna},
        "from_moon": {"house": h_moon, "present": present_from_moon},
        "from_venus": {"house": h_venus, "present": present_from_venus},
        "cancellations": cancellations,
    }


def _house_overlays(source_chart: dict[str, Any], target_chart: dict[str, Any]) -> dict[str, Any]:
    target_lagna_idx = int(target_chart["lagna"]["sign_idx"])
    target_moon_idx = int(target_chart["planets"]["Moon"]["sign_idx"])
    src_lagna_idx = int(source_chart["lagna"]["sign_idx"])

    lagna_house = house_from_lagna(src_lagna_idx, target_lagna_idx)
    overlays: dict[str, dict[str, Any]] = {}
    for p in PLANET_ORDER:
        p_idx = int(source_chart["planets"][p]["sign_idx"])
        overlays[p] = {
            "sign": source_chart["planets"][p]["sign"],
            "in_target_lagna_house": house_from_lagna(p_idx, target_lagna_idx),
            "in_target_moon_house": house_from_lagna(p_idx, target_moon_idx),
        }
    return {
        "source_lagna_in_target_house": lagna_house,
        "planets": overlays,
    }


def compute_synastry(chart_a: dict[str, Any], chart_b: dict[str, Any]) -> dict[str, Any]:
    moon_a = float(chart_a["planets"]["Moon"]["longitude"])
    moon_b = float(chart_b["planets"]["Moon"]["longitude"])
    ashtakoot = calculate_ashtakoot(moon_a, moon_b)

    lagna_a_idx = int(chart_a["lagna"]["sign_idx"])
    lagna_b_idx = int(chart_b["lagna"]["sign_idx"])
    moon_a_idx = int(chart_a["planets"]["Moon"]["sign_idx"])
    moon_b_idx = int(chart_b["planets"]["Moon"]["sign_idx"])

    dasha_a = (chart_a.get("dasha") or {}).get("current") or {}
    dasha_b = (chart_b.get("dasha") or {}).get("current") or {}

    return {
        "person_a": {
            "meta": chart_a["metadata"],
            "lagna": chart_a["lagna"]["sign"],
            "moon": f"{chart_a['planets']['Moon']['sign']} ({chart_a['planets']['Moon']['nakshatra']} P{chart_a['planets']['Moon']['pada']})",
            "d9_lagna": chart_a["lagna"].get("d9_sign"),
            "ul": (chart_a.get("special_points") or {}).get("UL"),
            "kuja_dosha": _check_kuja_dosha(chart_a),
            "current_dasha": dasha_a,
        },
        "person_b": {
            "meta": chart_b["metadata"],
            "lagna": chart_b["lagna"]["sign"],
            "moon": f"{chart_b['planets']['Moon']['sign']} ({chart_b['planets']['Moon']['nakshatra']} P{chart_b['planets']['Moon']['pada']})",
            "d9_lagna": chart_b["lagna"].get("d9_sign"),
            "ul": (chart_b.get("special_points") or {}).get("UL"),
            "kuja_dosha": _check_kuja_dosha(chart_b),
            "current_dasha": dasha_b,
        },
        "ashtakoot": ashtakoot,
        "axes": {
            "lagna_a_to_b_house": house_from_lagna(lagna_b_idx, lagna_a_idx),
            "lagna_b_to_a_house": house_from_lagna(lagna_a_idx, lagna_b_idx),
            "moon_a_to_b_house": house_from_lagna(moon_b_idx, moon_a_idx),
            "moon_b_to_a_house": house_from_lagna(moon_a_idx, moon_b_idx),
        },
        "overlays": {
            "a_in_b": _house_overlays(chart_a, chart_b),
            "b_in_a": _house_overlays(chart_b, chart_a),
        },
    }


def format_synastry_markdown(data: dict[str, Any]) -> str:
    a = data["person_a"]
    b = data["person_b"]
    ak = data["ashtakoot"]
    axes = data["axes"]

    lines = [
        "# 双人合盘结构化数据 (synastry_data)",
        "",
        "## 一、双方基础盘位",
        f"- **甲 (Person A)**：{a['meta']['birth_date']} {a['meta']['birth_time']} · {a['meta']['place']} | 上升 `{a['lagna']}` | 月亮 `{a['moon']}` | D9上升 `{a['d9_lagna']}`",
        f"- **乙 (Person B)**：{b['meta']['birth_date']} {b['meta']['birth_time']} · {b['meta']['place']} | 上升 `{b['lagna']}` | 月亮 `{b['moon']}` | D9上升 `{b['d9_lagna']}`",
        "",
        "## 二、轴线互落与 Ashtakoota 筛查",
        f"- **Lagna 轴线**：乙上升落甲第 `{axes['lagna_a_to_b_house']}` 宫；甲上升落乙第 `{axes['lagna_b_to_a_house']}` 宫",
        f"- **Moon 轴线**：乙月亮落甲第 `{axes['moon_a_to_b_house']}` 宫；甲月亮落乙第 `{axes['moon_b_to_a_house']}` 宫",
        f"- **Ashtakoota 36 分制总分**：`{ak['total_score']} / {ak['max_score']}`（注意：仅作月宿气质筛查参考，不替代独立承载与双向叠盘分析）",
        "",
        "| Kuta 维度 | 得分 |",
        "| --- | --- |",
    ]
    for k, v in (ak.get("scores") or {}).items():
        lines.append(f"| {k} | {v} |")

    lines.extend([
        "",
        "## 三、Kuja Dosha（火星刑克）校验",
        f"- **甲**：Lagna起={a['kuja_dosha']['from_lagna']} | Moon起={a['kuja_dosha']['from_moon']} | 缓解={a['kuja_dosha']['cancellations'] or '无'}",
        f"- **乙**：Lagna起={b['kuja_dosha']['from_lagna']} | Moon起={b['kuja_dosha']['from_moon']} | 缓解={b['kuja_dosha']['cancellations'] or '无'}",
        "",
        "## 四、双向叠盘（甲星落乙宫 / 乙星落甲宫）",
        "| 行星 | 甲星落乙Lagna宫 | 甲星落乙Moon宫 | 乙星落甲Lagna宫 | 乙星落甲Moon宫 |",
        "| --- | --- | --- | --- | --- |",
    ])
    a_in_b = data["overlays"]["a_in_b"]["planets"]
    b_in_a = data["overlays"]["b_in_a"]["planets"]
    for p in PLANET_ORDER:
        lines.append(
            f"| {p} | {a_in_b[p]['in_target_lagna_house']} ({a_in_b[p]['sign']}) | "
            f"{a_in_b[p]['in_target_moon_house']} | {b_in_a[p]['in_target_lagna_house']} ({b_in_a[p]['sign']}) | "
            f"{b_in_a[p]['in_target_moon_house']} |"
        )

    lines.extend(["", "## 五、当前大运同步对照"])
    for label, d in [("甲", a["current_dasha"]), ("乙", b["current_dasha"])]:
        m = (d.get("maha") or {}).get("planet", "-")
        an = (d.get("antar") or {}).get("planet", "-")
        lines.append(f"- **{label}**：MD `{m}` / AD `{an}`")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Bi-directional Jyotish synastry calculator")
    parser.add_argument("--person-a", required=True, help="JSON chart file for Person A")
    parser.add_argument("--person-b", required=True, help="JSON chart file for Person B")
    parser.add_argument("--output", default=None, help="Markdown output path（不指定则打印到 stdout）")
    parser.add_argument("--json-output", default=None, help="JSON output path（不指定则不写盘）")
    args = parser.parse_args(argv)

    chart_a = json.loads(Path(args.person_a).read_text(encoding="utf-8"))
    chart_b = json.loads(Path(args.person_b).read_text(encoding="utf-8"))
    synastry = compute_synastry(chart_a, chart_b)
    markdown = format_synastry_markdown(synastry)

    if args.output:
        Path(args.output).write_text(markdown, encoding="utf-8")
        print(f"Wrote {args.output} (Ashtakoota {synastry['ashtakoot']['total_score']}/{synastry['ashtakoot']['max_score']})")
    else:
        print(markdown)
    if args.json_output:
        Path(args.json_output).write_text(
            json.dumps(synastry, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
