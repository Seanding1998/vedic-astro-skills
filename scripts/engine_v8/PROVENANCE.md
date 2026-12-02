# PROVENANCE · engine_v8

## 来源

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/CNWU16/vedic-astro-skills |
| commit | `8315552f6e3238fa7c2cc682632ac1a22921f293` |
| commit 时间 | 2026-12-01 18:04:55 +0900 |
| commit 说明 | `build: 收尾自查后重建锚点` |
| 原始路径 | `skills/vedic-calculator/scripts/` |
| 许可 | AGPL-3.0（见 `LICENSE-UPSTREAM-AGPL3`） |

本仓库（`Seanding1998/vedic-astro-skills`）本就是上游的 fork，许可同为 AGPL-3.0，因此整目录 vendor 合规。**未对任何脚本做逻辑改动**，仅复制。

## 文件清单

| 文件 | 作用 |
|---|---|
| `engine.py` | 编排层：`calculate_full_chart()`，调用下面各个 `*_pyjhora` 模块 |
| `shadbala_pyjhora.py` | 六力 Shadbala（`calculate_shadbala_fixed`） |
| `ashtakavarga_pyjhora.py` | SAV / BAV（`calculate_ashtakavarga_fixed`） |
| `dasha_pyjhora.py` | Vimshottari MD/AD/PD（`calculate_dasha_fixed`） |
| `divisional_pyjhora.py` | 分盘 D9/D10/D4/D5 |
| `extras_pyjhora.py` | 尊贵度等附加项 |
| `chara_dasha.py` | Chara Dasha（纯 swisseph） |
| `transit.py` | 过运（`calc_transit`） |
| `formatter.py` | **产出 `structured_data.md` 契约**（`format_structured_data`） |
| `setup_env.py` | 建 venv、按序装依赖、修 ephemeris |
| `check_env.py` | 环境自检 |
| `dasha_query.py` | 大运查询 / 连续性校验 |
| `ephe/*.se1` | 内嵌星历（离线可用） |
| `requirements-upstream.txt` | 上游依赖清单 |
| `UPSTREAM_SKILL.md` | 上游 `vedic-calculator/SKILL.md` 原文，留档备查 |

## 依赖

由 `setup_env.py` 自动安装（顺序敏感）：

```
pysweph>=2.10.3.5 → pytz>=2024.1 → numpy → geocoder → geopy
→ requests → timezonefinder → python-dateutil → PyJHora==4.8.6 → tzdata
```

venv 位置：`scripts/venv`（`setup_env.py` 默认落在脚本上一级）。

## 用法

```powershell
# 1) 建环境（一次）
python scripts\engine_v8\setup_env.py

# 2) 出契约
scripts\venv\Scripts\python.exe scripts\engine_v8\run_structured_data.py `
  --birth "1998-01-29 12:07" --lat 29.8987346 --lon 116.5438389 `
  --tz Asia/Shanghai --place "江西省九江市彭泽县龙城镇" --gender 男 `
  --out-dir work\19980129
```

## 升级方式

以下游身份跟进上游：`git fetch upstream && git log upstream/main --oneline`，确认 `skills/vedic-calculator/scripts/` 有变更后整体重新复制，并跑 `tests/golden/` 回归。

## 不许做的事

- 不许改这里的任何一行逻辑（要改就走 wrapper 或 issue 给上游）
- 不许把 dashaflow 的简化实现混进来顶替 `shadbala_pyjhora.py`
- 不许删 `ephe/*.se1`（离线能力靠它）
