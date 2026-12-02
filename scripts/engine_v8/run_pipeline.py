#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_pipeline.py — 单一管线总入口

三个子命令，一步一段：

  prepare  出生信息 → structured_data.md（契约）+ structured_data_ext.md（增量）+ 快照
  check    13 份正文 → 字数 / 禁用措辞 / 未翻译代号 / 数字溯源 四道机检
  build    13 份正文 → report.html

中间那步「写 13 份正文」由 agent 按 templates/writer_contract.md 完成，脚本不做。

示例：
  py run_pipeline.py prepare --birth "1998-01-29 12:07" --lat 29.8987346 ^
      --lon 116.5438389 --tz Asia/Shanghai --place "江西省九江市彭泽县龙城镇" ^
      --gender 男 --out-dir work\\19980129 --v4-json path\\to\\v4_chart.json
  py run_pipeline.py check --dir work\\19980129
  py run_pipeline.py build --dir work\\19980129 --name "盘主" --lagna "白羊座"
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PY = sys.executable
REPORT_BUILDER = os.path.join(REPO, "scripts", "report_v8", "report_builder.py")


def run(cmd, title):
    print(f"\n─── {title} ───")
    print("  $ " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    r = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(f"  ❌ 退出码 {r.returncode}")
    return r.returncode


def cmd_prepare(a):
    out = os.path.abspath(a.out_dir)
    os.makedirs(out, exist_ok=True)
    rc = run([PY, os.path.join(HERE, "run_structured_data.py"),
              "--birth", a.birth, "--lat", str(a.lat), "--lon", str(a.lon),
              "--tz", a.tz, "--place", a.place, "--gender", a.gender,
              "--out-dir", out], "1/2 契约 structured_data.md")
    if rc != 0:
        return rc
    if not a.v4_json:
        print("\n  ⚠ 未给 --v4-json，跳过增量文件（报告将缺少 Vimshopaka/Pushkara/多分盘等节）")
        return 0
    if not os.path.exists(a.v4_json):
        print(f"\n  ⚠ --v4-json 不存在: {a.v4_json}，跳过增量")
        return 0
    return run([PY, os.path.join(HERE, "build_ext.py"),
                "--v4-json", a.v4_json,
                "--snapshot", os.path.join(out, "chart_snapshot.json"),
                "--out-dir", out], "2/2 增量 structured_data_ext.md")


def cmd_precheck(a):
    """验前事卡点（区块 2）：正文写作之前的阻塞环节。

    检查 precheck_answers.json 是否每条都已作答。
    未答复 → 退出码 1，禁止进入正文写作与打包。
    """
    import json
    d = os.path.abspath(a.dir)
    p = os.path.join(d, "precheck_answers.json")
    md = os.path.join(d, "precheck.md")

    print("\n─── 验前事卡点 ───")
    if not os.path.exists(p):
        print(f"  ❌ 缺少验前事答复文件：{p}")
        print("     先跑 precheck 生成题面，拿到客户答复后再继续。")
        return 1
    if not os.path.exists(md):
        print(f"  ⚠ 已有答复文件，但缺少人读版题面 {md}")

    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("items") or []
    if not items:
        print("  ❌ 答复文件里没有 items")
        return 1

    ok = {"准": 0, "不准": 0, "部分准": 0}
    blank, bad = [], []
    for it in items:
        ans = (it.get("answer") or "").strip()
        if not ans:
            blank.append(it.get("id", "?"))
        elif ans in ok:
            ok[ans] += 1
        else:
            bad.append((it.get("id", "?"), ans))

    n_event = sum(1 for it in items if it.get("type") == "事件")
    ratio = n_event / len(items) if items else 0

    print(f"  题数 {len(items)}　事件型 {n_event}（{ratio:.0%}，要求 ≥60%）")
    print(f"  已答 准 {ok['准']} / 不准 {ok['不准']} / 部分准 {ok['部分准']}")
    if blank:
        print(f"  ❌ 未作答：{'、'.join(blank)}")
    if bad:
        print(f"  ❌ 答案不合法（只能填 准 / 不准 / 部分准）：{bad}")
    if ratio < 0.6:
        print(f"  ❌ 事件型占比 {ratio:.0%} 低于 60%，题面不合格，换题")

    passed = not blank and not bad and ratio >= 0.6
    print("  RESULT:", "PASS ✅ 可进入正文写作" if passed else "FAIL ❌ 阻塞")
    return 0 if passed else 1


def cmd_check(a):
    d = os.path.abspath(a.dir)
    contracts = []
    for name in ("structured_data.md", "structured_data_ext.md"):
        p = os.path.join(d, name)
        if os.path.exists(p):
            contracts.append(p)
    if not contracts:
        print(f"  ❌ {d} 下找不到 structured_data.md")
        return 1
    cmd = [PY, os.path.join(HERE, "check_writers.py"), "--dir", d]
    for c in contracts:
        cmd += ["--contract", c]
    if a.skip_numbers:
        cmd.append("--skip-numbers")
    return run(cmd, "13 份正文机检")


def cmd_build(a):
    d = os.path.abspath(a.dir)
    if not os.path.exists(REPORT_BUILDER):
        print(f"  ❌ 找不到 {REPORT_BUILDER}")
        return 1
    if not a.force:
        print("\n─── 打包前置门禁 1/2：验前事 ───")
        rc = cmd_precheck(argparse.Namespace(dir=d))
        if rc != 0:
            print("\n  ❌ 验前事未完成，拒绝打包。要强行打包加 --force")
            return rc
        print("\n─── 打包前置门禁 2/2：正文机检 ───")
        rc = cmd_check(argparse.Namespace(
            dir=d, skip_numbers=a.skip_numbers))
        if rc != 0:
            print("\n  ❌ 机检未通过，拒绝打包。要强行打包加 --force")
            return rc
    return run([PY, REPORT_BUILDER, d,
                "--name", a.name, "--lagna", a.lagna,
                "--gender", a.gender, "--lang", a.lang], "打包 report.html")


def main(argv=None):
    ap = argparse.ArgumentParser(description="吠陀报告单一管线")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare", help="出生信息 → 契约 + 增量")
    p.add_argument("--birth", required=True)
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--tz", default="Asia/Shanghai")
    p.add_argument("--place", default="")
    p.add_argument("--gender", default="男")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--v4-json", default="", help="v4_chart.json 路径，用于生成增量文件")
    p.set_defaults(func=cmd_prepare)

    c = sub.add_parser("precheck", help="验前事卡点（正文写作前必须通过）")
    c.add_argument("--dir", required=True)
    c.set_defaults(func=cmd_precheck)

    ch = sub.add_parser("check", help="13 份正文机检")
    ch.add_argument("--dir", required=True)
    ch.add_argument("--skip-numbers", action="store_true")
    ch.set_defaults(func=cmd_check)

    b = sub.add_parser("build", help="打包 report.html")
    b.add_argument("--dir", required=True)
    b.add_argument("--name", default="盘主")
    b.add_argument("--lagna", default="")
    b.add_argument("--gender", default="男")
    b.add_argument("--lang", default="cn", choices=["cn", "en"])
    b.add_argument("--force", action="store_true", help="跳过机检强行打包（不建议）")
    b.add_argument("--skip-numbers", action="store_true")
    b.set_defaults(func=cmd_build)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
