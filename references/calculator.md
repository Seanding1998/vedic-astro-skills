# 原生排盘与计算入口

本文件说明 `scripts/vedic_native_calculator.py` 及配套工具链的使用规范。本脚本基于 `dashaflow`（Swiss Ephemeris）+ `tzdata` 实现，可跨平台离线算盘，并与 `jhora_markdown_bridge.py` + `chart_sanity_check.py` 共享同一套校验门。

## 已验证计算能力

| 项目 | 当前状态 | 说明 |
| --- | --- | --- |
| 地点与时区解析 | 已支持 | 支持 `--place`（严格校验 `省 + 县（区/县级市）+ 乡（镇/街道）`，由 Nominatim 精确定位）与 `--lat --lon` 直传；中国大陆默认 `Asia/Shanghai`（自动处理 1986–1991 历史夏令时） |
| D1、Lagna、九曜、宫位、Nakshatra/Pada | 已支持 | Swiss Ephemeris 恒星黄道（默认 `true_citra`，可选 `lahiri`/`raman`/`krishnamurti`）；Whole-sign 宫位；Mean Node |
| 分盘（D9 / D10 / D4 / D7 / D12 / D16 / D20 / D24 / D30 等 14 张 D2–D60） | 已支持 | 直接计算并与主盘保持同一黄经口径；R5 校验 D9 映射一致性 |
| 完整 5 级 Vimshottari Dasha（9 MD / 81 AD / 729 PD） | 已支持 | 主 JSON 保存完整 `dasha_tree`，Markdown 只打印当前 5 级与 9 段主运；细查使用 `scripts/dasha_query.py` 按需切片，防止上下文溢出 |
| Shadbala + Ishta/Kashta Phala + Vimshopaka | 已支持 | 六重力量与达标比率（Ratio） |
| SAV / BAV + Sodhita | 已支持 | `chart_sanity_check.py` 强制校验 SAV=337、7 星 BAV 行常量、BAV→SAV 列和 |
| Jaimini 核心与特殊计算点 | 已支持 | 7K 主用 Chara Karaka + 8K 参考、A1–A12 Arudha Padas（含置顶 `AL`/`UL`/`A3`/`A4`/`A6`/`A7`/`A9`/`A10`/`A11`）、`Karakamsha`、`Indu Lagna`、`Beeja Sphuta` 与 `Kshetra Sphuta` |
| 出生时间 ±4 分钟稳定度审计 | 已支持 | 自动输出 `robust` / `borderline` / `fragile` 判定 |
| 规则下沉自检字段 | 已支持 | 自动计算 P1.2 `lunar_phase`（盈亏月）、`mercury_nature`（BPHS 3.11 同宫转凶）、`lagna_contrast`（4 条反差信号） |
| 图形盘面 | 已支持 | 原生生成南印度式 D1 SVG（可选 `--north-svg-output` 生成北印菱形盘、`--d9-svg-output` 生成 D9 分盘图） |

## 依赖安装

```bash
python -m pip install -r requirements-native-calculator.txt
```

## 常用命令行

### 1. 输入生日与省县乡地址一键排盘

```bash
python "scripts/vedic_native_calculator.py" \
  --birth "1990-05-15 14:30" \
  --place "四川省平武县南坝镇" \
  --require-ashtakavarga \
  --output structured_data_native.md \
  --json-output structured_data_native.json \
  --chart-svg-output vedic_chart_d1.svg \
  --north-svg-output vedic_chart_d1_north.svg \
  --d9-svg-output vedic_chart_d9.svg
```

随后必须运行共享校验器：

```bash
python "scripts/chart_sanity_check.py" structured_data_native.json
```

### 2. 直接传经纬度与 IANA 时区（离线可用）

```bash
python "scripts/vedic_native_calculator.py" \
  --date 2002-12-11 --time 20:47 \
  --lat 25.4333 --lon 119.0 --tz "Asia/Shanghai" \
  --place "Quanzhou" --offline --require-ashtakavarga \
  --output structured_data_native.md \
  --json-output structured_data_native.json
```

### 3. 按需切片查询 AD / PD（大运/小运/三级运）

不要手工推算或脑补月/日级起止，按年份或主运筛选查询：

```bash
python "scripts/dasha_query.py" structured_data_native.json --year 2026 --level pd
python "scripts/dasha_query.py" structured_data_native.json --maha Rahu --level ad
```

## 硬约束

- 只有 `--place`（无 `--lat/--lon`）时，中文地址必须精确到 **`省 + 县（区/县级市）+ 乡（镇/街道）`**；仅输省份、地级市或区县会被拒绝。
- `--require-ashtakavarga` 与 `chart_sanity_check.py` 均需通过后，才允许在结论中引用 SAV/BAV、Dasha 与精确数值。
- 若 `metadata.calc_errors` 非空，必须向用户明示缺失项并降低对应结论置信度，禁止凭通识补造。
- 若用户已有 JHora 导出的 PDF/Markdown，仍优先保留 `jhora_markdown_bridge.py` 导入，并可与原生计算交叉核对。
