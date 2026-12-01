#!/usr/bin/env python3
"""delivery_check.py — 吠陀命盘交付机械闸（v4）

子命令：

  preflight  PLAN.md 三行 + figures.json schema + caliber.json 真值比对
             + 跨轮 input_fingerprint 一致 + RUNLOG 时间戳 + （可选）验证闭环确认块
  numbers    正文数值可追溯到 figures.json（容差匹配）+ 跨文件（正文 vs report.meta.json）
  hygiene    交付根白名单 + 重复文件 + （--library 时）学习库越界
  kpi        判断性散文 / 机器 / 单节上限 / "口径"次数 / asks 计数
             **默认 Warn-only**：不达标只打印 WARN，退出码仍为 0；CI 需要卡死时加 --strict-kpi
  all        以上四项全跑

退出码：0 全过（kpi 非 strict 时恒为通过）；1 有未通过项。

设计约束（v4）：
- `kpi` 是体裁体检表，不是内容裁判。它不再阻断交付，只提示配比；
  「验证闭环」确认块属于必出内容，由 --require-closure-block 单独守。
- `preflight` 必须比对真实参数值，不能只看键名存在。
  基线为 structured_data_native.json（主盘）+ time_scan_*.json（扫描），
  caliber.json 只是被比对方，不能自证。
- 一次命盘的输入参数 SHA 必须在 caliber.json 里落盘（input_fingerprint），
  后续轮次任何 lat/lon/tz/ayanamsa/node/date/time 漂移都会立刻失败。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- helpers

NUM_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(分钟|秒|度|年|天|小时)")
DEG_MIN = re.compile(r"(\d+)\s*°\s*(\d+)\s*['′]")
HHMMSS = re.compile(r"\b(\d{1,2}:\d{2}:\d{2})\b")
DEC2 = re.compile(r"\b(\d+\.\d{1,3})\b")
ASKS = re.compile(r"请确认|请提供|请补充|回复")
CLOSURE_MARK = "=== 验证闭环完成 ==="

UNIT_TO_MIN = {"分钟": 1.0, "秒": 1 / 60, "小时": 60.0}

# preflight 真值比对字段（顺序即 fingerprint 字段顺序）
ID_FIELDS = ("date", "time", "lat", "lon", "tz", "ayanamsa", "node")
GEO_TOL = 5e-4  # 经纬度容差（约 55 米）；caliber 里的高精度坐标与主盘四舍五入值可比


def non_ws(s: str) -> int:
    return len(re.sub(r"\s", "", s))


def strip_fences(text: str) -> tuple[str, str]:
    """返回 (无代码块文本, 代码块内容拼接)"""
    out: list[str] = []
    code: list[str] = []
    inside = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            inside = not inside
            continue
        (code if inside else out).append(line)
    return "\n".join(out), "\n".join(code)


def collect_numbers(obj: Any, acc: set) -> None:
    if isinstance(obj, dict):
        for v in obj.values():
            collect_numbers(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            collect_numbers(v, acc)
    elif isinstance(obj, bool):
        return
    elif isinstance(obj, (int, float)):
        acc.add(float(obj))
    elif isinstance(obj, str):
        for m in DEC2.finditer(obj):
            acc.add(float(m.group(1)))
        for m in HHMMSS.finditer(obj):
            acc.add(m.group(1))


def near(x: float, pool: set, rel: float = 0.005, absolute: float = 0.05) -> bool:
    for v in pool:
        if isinstance(v, str):
            continue
        tol = max(abs(v) * rel, absolute)
        if abs(v - x) <= tol:
            return True
    return False


def sections_of(md: str) -> list[tuple[str, str]]:
    """按 '## ' 切节 → [(heading, body)]"""
    secs: list[tuple[str, str]] = []
    cur_h, cur = "(前言)", []
    for line in md.split("\n"):
        if line.startswith("## "):
            secs.append((cur_h, "\n".join(cur)))
            cur_h, cur = line[3:].strip(), []
        else:
            cur.append(line)
    secs.append((cur_h, "\n".join(cur)))
    return secs


def is_appendix(h: str) -> bool:
    return "附录" in h


def classify(body: str) -> tuple[int, int, int]:
    """→ (prose_chars, table_chars, code_chars)"""
    no_code, code = strip_fences(body)
    prose: list[str] = []
    table: list[str] = []
    for line in no_code.split("\n"):
        (table if line.strip().startswith("|") else prose).append(line)
    return non_ws("\n".join(prose)), non_ws("\n".join(table)), non_ws(code)


# ---------------------------------------------------------------- fingerprint

def _norm_str(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def chart_identity(chart: dict) -> dict[str, Any]:
    """从 structured_data_native.json 抽出生输入身份（不依赖 caliber.json）。"""
    md = chart.get("metadata") or {}
    return {
        "date": str(md.get("birth_date") or ""),
        "time": str(md.get("birth_time") or ""),
        "lat": round(float(md.get("lat") or 0.0), 6),
        "lon": round(float(md.get("lon") or 0.0), 6),
        "tz": _norm_str(md.get("timezone") or md.get("timezone_label")),
        "ayanamsa": _norm_str(md.get("ayanamsa_mode") or md.get("ayanamsha_mode")),
        "node": _norm_str(md.get("node_mode")),
    }


def scan_identity(scan: dict) -> dict[str, Any]:
    """time_scan_*.json 的身份（无 node 字段，比对时只用地理/时区/岁差四项）。"""
    md = scan.get("metadata") or {}
    center = str(md.get("center_local_time") or "")
    date, _, time = center.partition(" ")
    return {
        "date": date,
        "time": time,
        "lat": round(float(md.get("lat") or 0.0), 6),
        "lon": round(float(md.get("lon") or 0.0), 6),
        "tz": _norm_str(md.get("timezone")),
        "ayanamsa": _norm_str(md.get("ayanamsha")),
        "node": "",
    }


def fingerprint(ident: dict[str, Any], fields: tuple[str, ...] = ID_FIELDS) -> str:
    blob = json.dumps({k: ident.get(k) for k in fields}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def _close_enough(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= GEO_TOL
    return _norm_str(a) == _norm_str(b)


def _compare_identity(label: str, base: dict, other: dict, fields: tuple[str, ...],
                      reasons: list[str]) -> None:
    for f in fields:
        if not other.get(f):
            reasons.append(f"{label} 缺字段 {f}")
            continue
        if not _close_enough(base.get(f), other.get(f)):
            reasons.append(f"{label}.{f}={other.get(f)!r} != 主盘 {base.get(f)!r}")


# ---------------------------------------------------------------- preflight

PLAN_FIELDS = ["最小可用交付", "交付骨架", "最可能错"]
FIG_KEYS = {"value", "unit", "model_id", "script_sha"}
CALIBER_KEYS = {"lat", "lon", "tz", "ayanamsa", "node", "dig_bala"}


def _load_json(path: Path, reasons: list[str], label: str) -> dict | None:
    if not path.is_file():
        reasons.append(f"{label} 缺失")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        reasons.append(f"{label} 解析失败:{exc}")
        return None


def cmd_preflight(a) -> bool:
    work = Path(a.work)
    reasons: list[str] = []

    # 1. PLAN.md 三行
    plan = work / "PLAN.md"
    if not plan.is_file():
        reasons.append("PLAN.md 缺失")
    else:
        txt = plan.read_text(encoding="utf-8")
        miss = [f for f in PLAN_FIELDS if f not in txt]
        if miss:
            reasons.append("PLAN.md 缺字段:" + "/".join(miss))

    # 2. figures.json schema
    fig = _load_json(work / "figures.json", reasons, "figures.json")
    if fig is not None:
        figs = fig.get("figures") or {}
        if not figs:
            reasons.append("figures.json 无 figures 条目")
        bad = [k for k, v in figs.items()
               if not isinstance(v, dict) or not FIG_KEYS <= set(v)]
        if bad:
            reasons.append(f"figures 缺 value/unit/model_id/script_sha: {bad[:3]}")
        if "transitions" not in fig:
            reasons.append("figures 缺 transitions 数组")
        if not (fig.get("meta") or {}).get("model_id"):
            reasons.append("figures 缺 meta.model_id")

    # 3. 主盘基线
    chart_path = Path(a.json) if a.json else work / "structured_data_native.json"
    chart = _load_json(chart_path, reasons, chart_path.name)
    base = chart_identity(chart) if chart else {}

    # 4. caliber.json：键齐 + 真值比对 + fingerprint
    cal = _load_json(work / "caliber.json", reasons, "caliber.json")
    if cal is not None:
        miss = CALIBER_KEYS - set(cal)
        if miss:
            reasons.append("caliber 缺:" + "/".join(sorted(miss)))
        if chart:
            cal_geo = {
                "date": base.get("date"),
                "time": base.get("time"),
                "lat": round(float(cal.get("lat") or 0.0), 6),
                "lon": round(float(cal.get("lon") or 0.0), 6),
                "tz": _norm_str(cal.get("tz")),
                "ayanamsa": _norm_str(cal.get("ayanamsa")),
                "node": _norm_str(cal.get("node")),
            }
            _compare_identity("caliber", base, cal_geo, ID_FIELDS, reasons)
            expect_fp = fingerprint(base)
            got_fp = str(cal.get("input_fingerprint") or "")
            if not got_fp:
                reasons.append("caliber 缺 input_fingerprint（须由 precompute_and_render 写入）")
            elif got_fp != expect_fp:
                reasons.append(f"input_fingerprint 漂移: caliber={got_fp} 主盘={expect_fp}")
            if a.expect_fingerprint and a.expect_fingerprint != expect_fp:
                reasons.append(
                    f"input_fingerprint 与外部锁定值不符: expect={a.expect_fingerprint} now={expect_fp}"
                )
            # dasha 帧与主盘 metadata 必须一致（v4 对齐契约）
            frame = str(cal.get("dasha_frame") or "")
            meta_frame = str(((chart or {}).get("metadata") or {}).get("dasha_frame") or "")
            if frame and meta_frame and frame != meta_frame:
                reasons.append(f"dasha_frame 不一致: caliber={frame} 主盘={meta_frame}")

    # 5. time_scan_*.json：地理/时区/岁差必须与主盘同源
    scan_files = sorted(work.glob("time_scan*.json"))
    for sf in scan_files:
        scan = _load_json(sf, reasons, sf.name)
        if not scan:
            continue
        if chart:
            _compare_identity(sf.name, base, scan_identity(scan),
                              ("lat", "lon", "tz", "ayanamsa"), reasons)

    # 6. RUNLOG patch/run 顺序
    run = work / "RUNLOG.md"
    if not run.is_file():
        reasons.append("RUNLOG.md 缺失")
    else:
        txt = run.read_text(encoding="utf-8")
        patches = re.findall(r"^PATCH\s+(\S+)\s+(\S+)", txt, re.M)
        runs = re.findall(r"^RUN\s+(\S+)", txt, re.M)
        if patches:
            last_patch = max(p[1] for p in patches)
            if not [r for r in runs if r > last_patch]:
                reasons.append("无晚于最新 patch 的重跑记录")

    # 7. 验证闭环确认块（SKILL.md 强制必出内容）
    if a.require_closure_block:
        report = Path(a.report) if a.report else None
        if report and report.is_file():
            if CLOSURE_MARK not in report.read_text(encoding="utf-8"):
                reasons.append("报告缺「=== 验证闭环完成 ===」确认块")
        else:
            reasons.append("--require-closure-block 需要可读的 --report")

    ok = not reasons
    print(f"preflight={'ok' if ok else 'fail(' + '; '.join(reasons[:6]) + ')'}")
    if a.verbose and chart:
        print(f"  fingerprint={fingerprint(base)} identity={json.dumps(base, ensure_ascii=False)}")
        for sf in scan_files:
            scan = json.loads(sf.read_text(encoding="utf-8"))
            print(f"  scan {sf.name} fingerprint={fingerprint(scan_identity(scan))}")
    return ok


# ---------------------------------------------------------------- numbers

def harvest_years(obj: Any, acc: set) -> None:
    """收集可追溯的 4 位年份（大运边界、事件年表、生成时间戳）。

    年份是**日历引用**而不是测量值：只要它能在大运时间线或 `event_years` 里找到，
    正文写「2008 年」就是有出处的，不算凭空数字。
    """
    if isinstance(obj, dict):
        for v in obj.values():
            harvest_years(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            harvest_years(v, acc)
    elif isinstance(obj, bool):
        return
    elif isinstance(obj, int):
        if 1800 <= obj <= 2200:
            acc.add(obj)
    elif isinstance(obj, str):
        for m in re.finditer(r"\b(1[89]\d{2}|2[01]\d{2})\b", obj):
            acc.add(int(m.group(1)))


def cmd_numbers(a) -> bool:
    rep = Path(a.report).read_text(encoding="utf-8")
    data = json.loads(Path(a.figures).read_text(encoding="utf-8"))
    pool: set = set()
    collect_numbers(data, pool)
    year_pool: set = set()
    harvest_years(data, year_pool)
    meta_text = ""
    if a.meta and Path(a.meta).is_file():
        meta_text = Path(a.meta).read_text(encoding="utf-8")
        try:
            harvest_years(json.loads(meta_text), year_pool)
        except Exception:  # noqa: BLE001
            harvest_years(meta_text, year_pool)
    for t in data.get("transitions", []):
        if isinstance(t, dict):
            for v in t.values():
                if isinstance(v, str):
                    for m in HHMMSS.finditer(v):
                        pool.add(m.group(1))

    plain, _code = strip_fences(rep)
    unreferenced: list[str] = []

    for m in NUM_UNIT.finditer(plain):
        raw, unit = float(m.group(1)), m.group(2)
        if unit == "年" and float(raw).is_integer() and int(raw) in year_pool:
            continue
        val = raw * UNIT_TO_MIN.get(unit, 1.0) if unit in UNIT_TO_MIN else raw
        if not (near(val, pool) or near(raw, pool)):
            unreferenced.append(m.group(0))
    for m in DEG_MIN.finditer(plain):
        val = float(m.group(1)) + float(m.group(2)) / 60
        if not near(val, pool, rel=0.002, absolute=0.02):
            unreferenced.append(m.group(0))
    for m in HHMMSS.finditer(rep):
        if m.group(1) not in pool:
            unreferenced.append(m.group(1))

    unreferenced = sorted(set(unreferenced))

    mismatch: list[str] = []
    if meta_text:
        for m in HHMMSS.finditer(meta_text):
            tok = m.group(1)
            if tok not in rep and tok not in {str(p) for p in pool}:
                mismatch.append(f"meta-only:{tok}")
        for m in NUM_UNIT.finditer(meta_text):
            if m.group(0) not in rep:
                mismatch.append(f"meta-only:{m.group(0)}")
    mismatch = sorted(set(mismatch))

    ok = not unreferenced and not mismatch
    print(f"unreferenced={unreferenced if unreferenced else '[]'} "
          f"mismatch={mismatch if mismatch else '[]'}")
    return ok


# ---------------------------------------------------------------- hygiene

ALLOW_SUFFIX = {".md", ".svg", ".png"}
ALLOW_NAME = {"report.meta.json"}


def cmd_hygiene(a) -> bool:
    root = Path(a.deliver)
    extra: list[str] = []
    files: list[Path] = []
    for p in sorted(root.rglob("*")):
        if p.is_dir():
            continue
        rel = p.relative_to(root)
        files.append(p)
        if rel.parent == Path(".") and (p.suffix.lower() in ALLOW_SUFFIX or p.name in ALLOW_NAME):
            continue
        if rel.parent == Path("sections") and p.suffix.lower() == ".md":
            continue
        if rel.parts and rel.parts[0] == "dist" and p.suffix.lower() in {".html", ".css"}:
            continue
        extra.append(str(rel))

    digests: dict[str, list[str]] = {}
    for p in files:
        digests.setdefault(hashlib.md5(p.read_bytes()).hexdigest(), []).append(p.name)
    dup = sum(len(v) - 1 for v in digests.values() if len(v) > 1)

    stray = 0
    if a.library:
        lib = Path(a.library)
        if lib.is_dir():
            stray = len([x for x in lib.iterdir() if x.name.startswith("_")])

    ok = not extra and dup == 0 and stray == 0
    print(f"extra={len(extra)}{'' if not extra else ':' + ','.join(extra[:5])} dup={dup} stray={stray}")
    return ok


# ---------------------------------------------------------------- kpi

KPI_TARGETS = {
    "judgment": (">=", 0.60),
    "machine": ("<=", 0.35),
    "max_section": ("<=", 0.20),
    "caliber": ("<=", 3),
    "asks": ("<=", 3),
}


def _kpi_eval(value: float, op: str, limit: float) -> bool:
    return value >= limit if op == ">=" else value <= limit


def cmd_kpi(a) -> bool:
    md = Path(a.report).read_text(encoding="utf-8")
    secs = sections_of(md)
    rows = []
    for h, body in secs:
        p_chars, t_chars, c_chars = classify(body)
        rows.append((h, p_chars, t_chars, c_chars, p_chars + t_chars + c_chars, is_appendix(h)))

    total = sum(r[4] for r in rows) or 1
    judgment = sum(r[1] for r in rows if not r[5])
    machine = sum(r[4] for r in rows if r[5]) + sum(r[2] + r[3] for r in rows if not r[5])

    # v4 修复：正文判据必须扫「标题 + 正文」，不能只拼标题
    body_plain = "\n".join(f"{h}\n{b}" for h, b in secs if not is_appendix(h))
    body_plain, _ = strip_fences(body_plain)
    caliber = body_plain.count("口径")
    asks = len(ASKS.findall(md))

    body_rows = [r for r in rows if not r[5] and r[4] > 0]
    biggest = max(body_rows, key=lambda r: r[4]) if body_rows else ("-", 0, 0, 0, 0, False)
    share = biggest[4] / total

    jr, mr = judgment / total, machine / total
    values = {"judgment": jr, "machine": mr, "max_section": share,
              "caliber": float(caliber), "asks": float(asks)}
    fails = [f"{k}={values[k]:.3f}{op}{lim}" for k, (op, lim) in KPI_TARGETS.items()
             if not _kpi_eval(values[k], op, lim)]

    strict = bool(getattr(a, "strict_kpi", False))
    verdict = "ok" if not fails else ("fail" if strict else "warn")
    print(f"kpi={verdict} judgment={jr:.3f} machine={mr:.3f} "
          f"max_section={share:.3f}({biggest[0][:12]}) caliber={caliber} asks={asks}")
    if fails:
        print("  kpi_warn: " + ", ".join(fails) + "（默认不阻断；CI 需阻断请加 --strict-kpi）")
    return (not fails) or (not strict)


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="delivery_check")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("preflight")
    p1.add_argument("--work", required=True)
    p1.add_argument("--json", default=None, help="主盘 JSON（默认 <work>/structured_data_native.json）")
    p1.add_argument("--expect-fingerprint", default=None, help="外部锁定的 input_fingerprint")
    p1.add_argument("--require-closure-block", action="store_true")
    p1.add_argument("--report", default=None)
    p1.add_argument("--verbose", action="store_true")

    p2 = sub.add_parser("numbers")
    p2.add_argument("--report", required=True)
    p2.add_argument("--figures", required=True)
    p2.add_argument("--meta", default=None)

    p3 = sub.add_parser("hygiene")
    p3.add_argument("--deliver", required=True)
    p3.add_argument("--library", default=None)

    p4 = sub.add_parser("kpi")
    p4.add_argument("--report", required=True)
    p4.add_argument("--strict-kpi", action="store_true", help="不达标时返回退出码 1（CI 用）")

    p5 = sub.add_parser("all")
    p5.add_argument("--work", required=True)
    p5.add_argument("--deliver", required=True)
    p5.add_argument("--json", default=None)
    p5.add_argument("--library", default=None)
    p5.add_argument("--report", default=None)
    p5.add_argument("--meta", default=None)
    p5.add_argument("--expect-fingerprint", default=None)
    p5.add_argument("--require-closure-block", action="store_true")
    p5.add_argument("--strict-kpi", action="store_true")
    return ap


def _default_report(deliver: Path) -> str:
    for cand in sorted(deliver.glob("*.md")):
        if cand.name.startswith("命盘报告"):
            return str(cand)
    md_files = sorted(deliver.glob("*.md"))
    return str(md_files[0]) if md_files else str(deliver / "report.md")


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)

    if a.cmd == "preflight":
        return 0 if cmd_preflight(a) else 1
    if a.cmd == "numbers":
        return 0 if cmd_numbers(a) else 1
    if a.cmd == "hygiene":
        return 0 if cmd_hygiene(a) else 1
    if a.cmd == "kpi":
        return 0 if cmd_kpi(a) else 1

    deliver = Path(a.deliver)
    rep = a.report or _default_report(deliver)
    ns = argparse.Namespace(
        work=a.work, report=rep, figures=str(Path(a.work) / "figures.json"),
        meta=a.meta or str(deliver / "report.meta.json"), deliver=a.deliver,
        library=a.library, json=a.json,
        expect_fingerprint=a.expect_fingerprint,
        require_closure_block=a.require_closure_block,
        verbose=False, strict_kpi=a.strict_kpi,
    )
    results = [
        ("preflight", cmd_preflight(ns)),
        ("numbers", cmd_numbers(ns)),
        ("hygiene", cmd_hygiene(ns)),
        ("kpi", cmd_kpi(ns)),
    ]
    bad = [n for n, ok in results if not ok]
    print(f"ALL={'ok' if not bad else 'fail(' + ','.join(bad) + ')'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
