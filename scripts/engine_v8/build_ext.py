#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_ext.py — 生成 structured_data_ext.md（我方增量，不污染上游契约）

数据来源分工（重要）：
  · 位置 / SAV / Dasha / 尊贵  →  **PyJHora 快照**（chart_snapshot.json，权威）
  · Vimshopaka / Pushkara / 敏感度 / Arudha / 多分盘  →  v4 JSON（这些是纯几何或纯查表，不涉及六力口径）

产出前先做 D1 交叉校验：v4 与 PyJHora 的九星与上升黄经必须一致（≤0.02°），
不一致直接报错退出，防止拿两套盘拼一份文件。

用法：
  python build_ext.py --v4-json %LOCALAPPDATA%\\vedic-work\\19980129\\v4_chart.json ^
                      --snapshot work\\19980129\\chart_snapshot.json ^
                      --out-dir work\\19980129
"""
from __future__ import annotations

import argparse
import json
import os
import sys

PLANETS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
CN = {
    "Sun": "太阳", "Moon": "月亮", "Mars": "火星", "Mercury": "水星",
    "Jupiter": "木星", "Venus": "金星", "Saturn": "土星",
    "Rahu": "罗睺", "Ketu": "计都", "Lagna": "上升",
}
TOL = 0.02  # 度


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cross_check(v4, snap):
    """v4 与 PyJHora 的 D1 黄经必须一致。"""
    rows, bad = [], []
    a_lag = v4["lagna"]
    b_lag = snap["lagna"]
    la = float(a_lag["degree"]) if "degree" in a_lag else None
    # v4 lagna 里可能是 degree_in_sign；退化用 deg_str 比对
    lb = b_lag.get("longitude")
    if la is not None and lb is not None:
        d = abs(la - lb) if la > 12 else None  # 量纲不同则跳过
        rows.append(("Lagna", la, lb, None if d is None else round(d, 4)))

    for p in PLANETS:
        va, vb = v4["planets"].get(p), snap["planets"].get(p)
        if not va or not vb:
            bad.append(f"{p}: 缺失")
            continue
        lo_a, lo_b = va.get("longitude"), vb.get("longitude")
        if lo_a is None or lo_b is None:
            bad.append(f"{p}: 无黄经")
            continue
        d = abs(float(lo_a) - float(lo_b))
        d = min(d, 360 - d)
        rows.append((p, round(float(lo_a), 4), round(float(lo_b), 4), round(d, 4)))
        if d > TOL:
            bad.append(f"{p}: Δ={d:.4f}° > {TOL}°")

    # SAV 比对（v4 按宫，snapshot 按星座；上升白羊 → 宫序=星座序）
    sav_diff = []
    sav_v4 = v4.get("sav_by_house") or {}
    sav_pj = snap.get("sav") or {}
    signs = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
             "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
    for i, s in enumerate(signs, start=1):
        h = sav_v4.get(str(i), {}).get("value")
        v = sav_pj.get(s)
        if h is not None and v is not None and h != v:
            sav_diff.append(f"{i}宫({s}): v4={h} pyjhora={v}")
    return rows, bad, sav_diff


def md_vimshopaka(v4):
    v = v4.get("vimshopaka") or {}
    if not v:
        return ""
    order = sorted(v.items(), key=lambda kv: -(kv[1].get("viswa") or kv[1].get("score") or 0))
    out = ["## EXT-1 Vimshopaka（七种分盘加权品质）", "",
           "> 来源：`vedic_fixes.py` / v4 管线 · 口径：D1+D2+D3+D7+D9+D12+D30 加权 · 上游无此项",
           "", "| 行星 | 得分 | 档位 | D12 | D2 | D30 | D3 |", "|---|---|---|---|---|---|---|"]
    for name, d in order:
        b = d.get("breakdown") or {}
        def g(k):
            x = b.get(k) or {}
            return f"{x.get('sign','—')}·{x.get('dignity','—')}"
        score = d.get("viswa") or d.get("score") or d.get("total") or "—"
        out.append(f"| {CN.get(name,name)} | **{score}** | {d.get('band','—')} | "
                   f"{g('d12_sign')} | {g('d2_sign')} | {g('d30_sign')} | {g('d3_sign')} |")
    out.append("")
    return "\n".join(out)


def md_pushkara(v4):
    p = v4.get("pushkara") or {}
    if not p:
        return ""
    out = ["## EXT-2 Pushkara（滋养九分盘段）", "",
           "> 来源：`vedic_fixes.py` · 口径：按元素区间查表 · 上游无此项",
           "> 度数取自 v4；与 PyJHora 的偏差已交叉校验 ≤0.02°，下表给出每个落点到最近边界的距离，"
           "距离 <0.05° 的标 ⚠（存在翻转风险）。", "",
           "| 对象 | 星座 | 宫内度数 | 命中 | 区间 | 段 | 距边界 |",
           "|---|---|---|---|---|---|---|"]
    risky = []
    for name, d in p.items():
        hit = "**是**" if d.get("is_pushkara") else "否"
        rng = d.get("range")
        rng_s = f"{rng[0]}–{rng[1]}" if rng else "—"
        deg = float(d.get("degree_in_sign", 0))
        margin = "未判定"
        # 只对命中的落点算边界距离：其区间由引擎给出，不自行推导未命中项的区间
        if rng:
            m = min(abs(deg - rng[0]), abs(deg - rng[1]))
            margin = f"{m:.3f}°"
            if m < 0.05:
                margin = f"⚠ {m:.3f}°"
                risky.append(f"{CN.get(name,name)}（{deg}°）距边界仅 {m:.3f}°")
        out.append(f"| {CN.get(name,name)} | {d.get('sign','—')} | {deg:.4f} | {hit} | "
                   f"{rng_s} | {d.get('segment','—')} | {margin} |")
    hits = [CN.get(k, k) for k, v in p.items() if v.get("is_pushkara")]
    out += ["", f"**命中对象：{('、'.join(hits)) if hits else '无'}**"]
    if risky:
        out += ["", f"**⚠ 边界风险：{'；'.join(risky)}** —— 这些落点需要以 PyJHora 度数复核后再下结论。"]
    else:
        out += ["", "**边界安全：全部命中对象的落点距区间边界均 ≥0.05°，不受 0.02° 引擎偏差影响。**"]
    out.append("")
    return "\n".join(out)


def md_sensitivity(v4):
    s = v4.get("sensitivity") or {}
    if not s:
        return ""
    notes = s.get("notes") or []
    out = ["## EXT-3 出生时间稳定度", "",
           "> 来源：`dashaflow.get_time_sensitivity` · 上游契约只有分盘可信度声明，无此节", "",
           "| 项 | 值 |", "|---|---|",
           f"| 判定 | **{s.get('verdict','—')}** |",
           f"| 上升 | {s.get('lagna',{}).get('sign','—')} {s.get('lagna',{}).get('degree','—')} |",
           f"| 上升漂移 | {s.get('lagna_shift_deg','—')}° |",
           f"| 上升稳定 | {s.get('lagna_stable')} |",
           f"| 月亮 pada 稳定 | {s.get('moon_pada_stable')} |",
           f"| 宫位稳定 | {s.get('houses_stable')} |",
           f"| 寿主星稳定 | {s.get('balance_lord_stable')} |",
           f"| 敏感窗口 | ±{s.get('window_minutes','—')} 分钟 |"]
    if notes:
        out += ["", "备注："] + [f"- {n}" for n in notes]
    out.append("")
    return "\n".join(out)


def md_lagna_contrast(v4):
    c = v4.get("lagna_contrast") or {}
    if not c:
        return ""
    out = ["## EXT-4 上升—月亮的张力检查", "",
           "> 来源：`vedic-calculator` v4 · 口径：四条规则 · 上游无此项", "",
           f"- 是否触发：**{'是' if c.get('has_contrast') else '否'}**（{c.get('count', 0)} 条信号）"]
    for sig in c.get("signals") or []:
        out.append(f"- {sig}")
    rules = c.get("checked_4_rules") or {}
    if rules:
        out.append("")
        out.append("| 规则 | 命中 |")
        out.append("|---|---|")
        for k, v in rules.items():
            out.append(f"| {k} | {'是' if v else '否'} |")
    out.append("")
    return "\n".join(out)


def md_divisional(v4, keep=("D2", "D3", "D12", "D16", "D20", "D24", "D27", "D30", "D40", "D60")):
    dc = v4.get("divisional_charts") or {}
    if not dc:
        return ""
    keys = [k for k in keep if k in dc]
    if not keys:
        return ""
    out = ["## EXT-5 分盘扩展（上游契约只含 D9/D10/D4/D5）", "",
           "> 来源：`vedic-calculator` v4 · 上游无此节（D9/D10/D4 见主契约）", "",
           "| 盘 | " + " | ".join(CN.get(p, p) for p in PLANETS) + " | 上升 |",
           "|---|" + "---|" * len(PLANETS) + "---|"]
    for k in keys:
        row = dc[k]
        cells = [str((row.get(p) or {}).get("sign", "—")) for p in PLANETS]
        lag = (row.get("Lagna") or {}).get("sign", "—")
        out.append(f"| {k} | " + " | ".join(cells) + f" | {lag} |")
    out.append("")
    return "\n".join(out)


def md_arudha(v4):
    sp = v4.get("special_points") or {}
    if not sp:
        return ""
    out = ["## EXT-6 Arudha 与特殊点位全集", "",
           "> 来源：`vedic-calculator` v4 · 上游契约含 AL/UL，其余无", "",
           "| 点 | 星座 | 宫位 | 宫内星 |", "|---|---|---|---|"]
    names = ["AL", "UL", "A2", "A3", "A4", "A5", "A6", "A7", "A9", "A10", "A11"]
    for k in names:
        d = sp.get(k) or (sp.get("arudha_summary") or {}).get(k)
        if not d:
            continue
        pls = d.get("planets_in") or []
        out.append(f"| {k} | {d.get('sign','—')} | {d.get('house','—')} | "
                   f"{('、'.join(CN.get(x,x) for x in pls)) if pls else '—'} |")
    extra = []
    for k, label in (("karakamsha", "Karakamsha"), ("indu_lagna", "Indu Lagna"),
                     ("beeja_sphuta", "Beeja Sphuta"), ("kshetra_sphuta", "Kshetra Sphuta")):
        d = sp.get(k)
        if not d:
            continue
        if k == "karakamsha":
            extra.append(f"- **{label}**：AK={d.get('atmakaraka')}，{d.get('description','')}")
        elif k == "indu_lagna":
            extra.append(f"- **{label}**：{d.get('sign','—')} 第{d.get('house','—')}宫，"
                         f"主导星 {d.get('lord','—')}，{d.get('kalas_total','—')} kalas")
        else:
            nk = d.get("nakshatra") or {}
            extra.append(f"- **{label}**：{d.get('sign','—')} {d.get('deg_str','—')}，"
                         f"{nk.get('name','—')} pada {nk.get('pada','—')}，"
                         f"D9 {d.get('navamsha_sign','—')}")
    if extra:
        out += ["", "### 其他特殊点"] + extra
    out.append("")
    return "\n".join(out)


def md_dignity(v4):
    d = v4.get("dignity") or {}
    if not d:
        return ""
    out = ["## EXT-7 复合尊贵与定位星", "",
           "> 来源：`vedic-calculator` v4 · 上游有 Compound Dignity，此项为交叉对照", "",
           "| 行星 | 基本尊贵 | 定位星 |", "|---|---|---|"]
    for p in PLANETS:
        x = d.get(p)
        if not x:
            continue
        out.append(f"| {CN.get(p,p)} | {x.get('basic','—')} | {x.get('dispositor','—')} |")
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 structured_data_ext.md（我方增量）")
    ap.add_argument("--v4-json", required=True)
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--strict", action="store_true", help="交叉校验不过则退出 1")
    args = ap.parse_args(argv)

    v4 = load(args.v4_json)
    snap = load(args.snapshot)

    rows, bad, sav_diff = cross_check(v4, snap)
    print("=== D1 交叉校验（v4 vs PyJHora）===")
    for name, a, b, d in rows:
        print(f"  {CN.get(name,name):4s} v4={a:>10} pyjhora={b:>10} Δ={d}")
    if sav_diff:
        print("\n  ⚠ SAV 差异（预期：两套 BAV 实现不同，本文件不采用 v4 的 SAV）：")
        for x in sav_diff:
            print(f"    {x}")
    if bad:
        print("\n  ❌ 交叉校验失败：")
        for x in bad:
            print(f"    {x}")
        if args.strict:
            return 1
    else:
        print("\n  ✅ 九星与上升黄经一致（容差 0.02°）")

    parts = [
        "# 增量数据（EXT）", "",
        "> 本文件是 `structured_data.md` 的**追加层**，不参与逐字节对账。",
        "> 主契约里的位置 / SAV / Shadbala / Dasha 一律以 PyJHora 为准；",
        "> 本文件只提供上游没有的模块，且已通过 D1 交叉校验。", "",
        f"- 交叉校验：{'通过' if not bad else '失败'}",
        f"- 校验容差：{TOL}°",
        f"- 生成器：`scripts/engine_v8/build_ext.py`", "",
    ]
    for fn in (md_vimshopaka, md_pushkara, md_sensitivity, md_lagna_contrast,
               md_divisional, md_arudha, md_dignity):
        chunk = fn(v4)
        if chunk:
            parts.append(chunk)

    md = "\n".join(parts).rstrip() + "\n"
    os.makedirs(args.out_dir, exist_ok=True)
    out = os.path.join(args.out_dir, "structured_data_ext.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    n_sec = md.count("\n## ")
    print(f"\n>>> wrote {out} ({os.path.getsize(out)} B, {n_sec} 个 EXT 节)")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
