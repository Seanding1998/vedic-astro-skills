#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_writers.py — 13 份正文的交付前机检（P4 门禁）

四类检查：
  A 存在性 + 字数下限
  B 禁用措辞（对冲、免责、概率化）
  C 未翻译代号（L10 / H12 之类）
  D **数字溯源**：百分比与日期必须能在 structured_data.md / ext 里找到；
    裸小数不强制，但会列出疑似自造项

用法：
  python check_writers.py --dir work\\19980129 ^
      --contract work\\19980129\\structured_data.md ^
      --contract work\\19980129\\structured_data_ext.md
"""
from __future__ import annotations

import argparse
import os
import re
import sys

# 文件名 → 汉字下限（来自上游 SKILL.md 与本次任务书）
MIN_CJK = {
    "p1_overview.md": 1200,
    "p2a_planets.md": 1800,
    "p2b_planets.md": 1800,
    "p2c_planets.md": 1800,
    "p2d_planets.md": 1600,
    "p3a_d9.md": 1500,
    "p3b_divisional.md": 1200,
    "p3c_yogas.md": 1200,
    "p4a_houses.md": 2000,
    "p4b_houses.md": 2000,
    "p5a_life.md": 1600,
    "p5b_life.md": 1600,
    "appendix.md": 1200,
}

FORBIDDEN = [
    (r"有可能.{0,6}也可能", "对冲式结论"),
    (r"仅供参考", "免责套话"),
    (r"建议谨慎", "免责套话"),
    (r"结合(个人|实际).{0,6}(判断|观察)", "免责套话"),
    (r"需要结合实际", "免责套话"),
    (r"因人而异", "免责套话"),
    (r"不构成.{0,4}建议", "免责套话"),
]

UNTRANSLATED = [
    (r"(?<![A-Za-z])L\d{1,2}(?![\dA-Za-z])", "未翻译的宫主代号（应写「第 N 宫主」）"),
    (r"(?<![A-Za-z])H\d{1,2}(?![\dA-Za-z])", "未翻译的宫位代号（应写「第 N 宫」）"),
]

PLACEHOLDER = re.compile(r"TODO|待补|待填|XXX|\[\[\s*\]\]")
RE_PCT = re.compile(r"\d+(?:\.\d+)?%")
RE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RE_DEC = re.compile(r"(?<![\d.])\d+\.\d{2,}(?![\d])")
# 数据源侧用更宽的正则抽数值（含 1 位小数），避免「14.9 / 14.90」这类格式差被误判
RE_DEC_ANY = re.compile(r"(?<![\d.])\d+\.\d+(?![\d])")


def cjk_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def numeric_values(text: str):
    """抽出文本里的全部数值（百分比 + 小数），用于容差比对。

    数据源侧用 RE_DEC_ANY（含 1 位小数），正文侧用 RE_DEC（2 位以上），
    这样「14.90」能对上数据里的「14.9」。
    """
    vals = []
    for m in RE_PCT.finditer(text):
        try:
            vals.append(float(m.group(0).rstrip("%")))
        except ValueError:
            pass
    for m in RE_DEC_ANY.finditer(text):
        try:
            vals.append(float(m.group(0)))
        except ValueError:
            pass
    return vals


def traceable(token: str, corpus_vals) -> bool:
    """数值是否可溯源。

    容差规则（防止把「四舍五入」误判成「编造」）：
      · 写成整数       → 允许 ±0.5（例：137% 对应数据里的 137.2%）
      · 写 1~2 位小数  → 允许 ±0.05
      · 3 位以上小数   → 要求精确
    """
    try:
        t = float(token)
    except ValueError:
        return False
    dec = len(token.split(".")[1]) if "." in token else 0
    tol = 0.5 if dec == 0 else (0.05 if dec <= 2 else 1e-9)
    return any(abs(v - t) <= tol for v in corpus_vals)


def contract_dates(corpus: str):
    """数据源里出现的所有日期，转成 date 列表，用于 ±1 天容差。"""
    import datetime as _dt
    out = []
    for m in RE_DATE.finditer(corpus):
        try:
            out.append(_dt.date.fromisoformat(m.group(0)))
        except ValueError:
            pass
    return out


def date_traceable(tok: str, cd) -> bool:
    """日期可溯源：精确命中，或与数据源里任一日期相差 ≤1 天（生成日期戳漂移）。"""
    import datetime as _dt
    if tok in {d.isoformat() for d in cd}:
        return True
    try:
        t = _dt.date.fromisoformat(tok)
    except ValueError:
        return False
    return any(abs((t - d).days) <= 1 for d in cd)


def heading_spans(text: str):
    """返回每一行的 (起始偏移, 是否标题行) 列表，用于跳过标题里的编号。"""
    spans, pos = [], 0
    for line in text.split("\n"):
        spans.append((pos, line.lstrip().startswith("#")))
        pos += len(line) + 1
    return spans


def in_heading(spans, pos: int) -> bool:
    """pos 是否落在标题行内。"""
    lo, hi = 0, len(spans) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if spans[mid][0] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return spans[lo][1] if spans else False


def main(argv=None):
    ap = argparse.ArgumentParser(description="13 份正文交付前机检")
    ap.add_argument("--dir", required=True, help="13 份 md 所在目录")
    ap.add_argument("--contract", action="append", default=[],
                    help="数据源文件（可多次），用于数字溯源")
    ap.add_argument("--skip-numbers", action="store_true")
    ap.add_argument("--max-report", type=int, default=25)
    args = ap.parse_args(argv)

    corpus = ""
    for c in args.contract:
        if os.path.exists(c):
            corpus += read(c)
        else:
            print(f"  ⚠ 数据源不存在，跳过: {c}")
    if not args.skip_numbers and not corpus:
        print("  ❌ 未提供任何有效 --contract，数字溯源无法进行")
        return 1

    problems, warnings = [], []
    total_cjk = 0
    present = 0

    print("=== A 存在性与字数 ===")
    for fn, floor in MIN_CJK.items():
        p = os.path.join(args.dir, fn)
        if not os.path.exists(p):
            problems.append(f"{fn}: 缺失")
            print(f"  FAIL {fn:20s} 缺失")
            continue
        present += 1
        text = read(p)
        n = cjk_count(text)
        total_cjk += n
        ok = n >= floor
        print(f"  {'OK  ' if ok else 'FAIL'} {fn:20s} {n:>6} 汉字 (下限 {floor})")
        if not ok:
            problems.append(f"{fn}: 汉字 {n} < 下限 {floor}")
        if PLACEHOLDER.search(text):
            problems.append(f"{fn}: 含占位符")
            print(f"        ↳ 含 TODO/待补 之类占位符")

    print("\n=== B 禁用措辞 ===")
    hits_b = 0
    for fn in MIN_CJK:
        p = os.path.join(args.dir, fn)
        if not os.path.exists(p):
            continue
        text = read(p)
        for pat, label in FORBIDDEN:
            for m in re.finditer(pat, text):
                hits_b += 1
                line = text[:m.start()].count("\n") + 1
                if len(problems) < 200:
                    problems.append(f"{fn}:{line} {label}：{m.group(0)}")
                if hits_b <= args.max_report:
                    print(f"  FAIL {fn}:{line} {label} → {m.group(0)}")
    print(f"  小计：{hits_b} 处")

    print("\n=== C 未翻译代号 ===")
    hits_c = 0
    for fn in MIN_CJK:
        p = os.path.join(args.dir, fn)
        if not os.path.exists(p):
            continue
        text = read(p)
        for pat, label in UNTRANSLATED:
            for m in re.finditer(pat, text):
                hits_c += 1
                line = text[:m.start()].count("\n") + 1
                problems.append(f"{fn}:{line} {label}：{m.group(0)}")
                if hits_c <= args.max_report:
                    print(f"  FAIL {fn}:{line} {label} → {m.group(0)}")
    print(f"  小计：{hits_c} 处")

    if not args.skip_numbers:
        print("\n=== D 数字溯源 ===")
        corpus_vals = numeric_values(corpus)
        corp_dates = contract_dates(corpus)
        print(f"  数据源数值池：{len(corpus_vals)} 个  日期：{len(corp_dates)} 个")
        hard_miss, soft_miss = [], []
        for fn in MIN_CJK:
            p = os.path.join(args.dir, fn)
            if not os.path.exists(p):
                continue
            text = read(p)
            spans = heading_spans(text)
            for m in RE_PCT.finditer(text):
                tok = m.group(0)
                if in_heading(spans, m.start()):
                    continue
                if tok in corpus or traceable(tok.rstrip("%"), corpus_vals):
                    continue
                line = text[:m.start()].count("\n") + 1
                hard_miss.append((f"{fn}:{line}", tok, "百分比"))
            for m in RE_DATE.finditer(text):
                tok = m.group(0)
                if in_heading(spans, m.start()):
                    continue
                if tok in corpus or date_traceable(tok, corp_dates):
                    continue
                line = text[:m.start()].count("\n") + 1
                hard_miss.append((f"{fn}:{line}", tok, "日期"))
            for m in RE_DEC.finditer(text):
                tok = m.group(0)
                if in_heading(spans, m.start()):
                    continue
                if tok in corpus or traceable(tok, corpus_vals):
                    continue
                line = text[:m.start()].count("\n") + 1
                soft_miss.append((f"{fn}:{line}", tok, "小数"))
        print(f"  百分比/日期未溯源：{len(hard_miss)} 处（硬失败）")
        for loc, tok, kind in hard_miss[:args.max_report]:
            print(f"    FAIL {loc:26s} {kind} {tok}  ← 数据源里找不到")
        print(f"  裸小数未溯源：{len(soft_miss)} 处（提示，需人工复核）")
        for loc, tok, kind in soft_miss[:args.max_report]:
            print(f"    WARN {loc:26s} {tok}")
        for loc, tok, kind in hard_miss:
            problems.append(f"{loc}: 未溯源的{kind} {tok}")
        for loc, tok, kind in soft_miss:
            warnings.append(f"{loc}: 未溯源的小数 {tok}")

    print("\n" + "=" * 56)
    print(f"文件 {present}/{len(MIN_CJK)}   汉字合计 {total_cjk}   "
          f"问题 {len(problems)}   提示 {len(warnings)}")
    ok = (present == len(MIN_CJK) and not problems)
    print("RESULT:", "PASS ✅ 可进入打包" if ok else "FAIL ❌ 先修再打包")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
