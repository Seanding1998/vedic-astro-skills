# 金标准快照 · 1998-01-29 12:07

## 这是什么

上游 `CNWU16/vedic-astro-skills`（commit `8315552`）用其原生 PyJHora 引擎为这张盘产出的 `structured_data.md` 原件。

**这是 P2 对账门禁的唯一判据。** 任何改动之后，只要我方引擎产出的契约与之逐行不一致（除易变行），就禁止进入报告生成。

## 盘主

| 项 | 值 |
|---|---|
| 出生 | 1998-01-29 12:07（医院出生牌） |
| 地点 | 江西省九江市彭泽县龙城镇 |
| 经纬 | lat 29.8987346 / lon 116.5438389 |
| 时区 | Asia/Shanghai (UTC+8) |
| 性别 | 男 |

## 金标准属性

| 项 | 值 |
|---|---|
| 大小 | 70,438 B |
| 行数 | 1,368（含末尾空行） |
| 汉字 | 3,590 |
| 二级标题 | 8 |
| SAV 合计 | 337 |
| D1 上升 | Aries 25°39′ Bharani-4 |
| Ayanamsa | 23.81452537767703 |

## 首次对账结果（2026-12-02，P2 闸门）

```
=== structured_data.md 对账 ===
  ours   :    70438 B   1368 lines
  golden :    70438 B   1368 lines
  跳过易变行: 1
  差异条数  : 0

RESULT: PASS ✅ 数值层零差异
```

**唯一被跳过的易变行**：

```
> 提取时间点：2026-12-01   ← 金标准生成日
> 提取时间点：2026-12-02   ← 本次生成日
```

## 怎么用

```powershell
# 1) 产出（需先跑过 scripts\engine_v8\setup_env.py）
scripts\venv\Scripts\python.exe scripts\engine_v8\run_structured_data.py `
  --birth "1998-01-29 12:07" --lat 29.8987346 --lon 116.5438389 `
  --tz Asia/Shanghai --place "江西省九江市彭泽县龙城镇" --gender 男 `
  --out-dir work\19980129

# 2) 对账（退出码 0 = 通过）
scripts\venv\Scripts\python.exe scripts\engine_v8\reconcile.py `
  --ours work\19980129\structured_data.md `
  --golden tests\golden\1998-01-29\structured_data.md
```

## 维护规则

- **不许手改本文件。** 它是对账基准，改了等于把门禁拆了。
- 上游引擎升级后，先重新生成一份新金标准，**单独一次提交**，并在提交信息里附新旧对账差异。
- 新增金标准请另建目录（如 `tests/golden/1988-06-15/`），不要覆盖这一份。
