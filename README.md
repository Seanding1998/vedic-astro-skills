# Vedic Astro Skills

[![Native calculator validation](https://github.com/Seanding1998/vedic-astro-skills/actions/workflows/native-calculator.yml/badge.svg?branch=main)](https://github.com/Seanding1998/vedic-astro-skills/actions/workflows/native-calculator.yml)

面向中文吠陀占星（Jyotish）的**一键排盘、算术校验与结构化研判** Skill 套件。以根目录 `SKILL.md` 为单一智能体入口，按完整命盘、事业、婚姻、出生时间校准、双人合盘与迁移场域等问题主动路由到对应参考规则与本地脚本。

所有精确数值结论（行星落座、D9/D10 分盘、SAV/BAV、Shadbala、Vimshottari 运程、规则下沉字段）均先经过本地 Python 计算与机器守恒校验，不靠大模型心算或手工读表补造数据。

---

## 核心能力（v1.6.0）

| 能力 | 状态 | 实现与校验方式 |
| --- | --- | --- |
| **一键排盘（`省县乡` / 经纬度）** | 已支持 | `location_resolver.py` 严格校验 `省 + 县（区/县级市）+ 乡（镇/街道）` 或经纬度直传；中国大陆默认 `Asia/Shanghai` 正确处理 1986–1991 历史夏令时 |
| **全盘与分盘计算（D1–D60）** | 已支持 | `vedic_native_calculator.py` 基于 `dashaflow`（Swiss Ephemeris）+ `tzdata` 跨平台运行，产出 D1 及 14 张分盘（D2/D4/D7/D9/D10/D12/D16/D20/D24/D30 等） |
| **图形盘面绘制** | 已支持 | 原生生成南印度式 D1 SVG，可选北印度式菱形 D1 SVG 与南印度式 D9 SVG |
| **完整 5 级 Vimshottari & 按需切片** | 已支持 | JSON 保存完整 9 MD / 81 AD / 729 PD `dasha_tree`（出生首运按标准虚始对齐），配合 `dasha_query.py` 按年份或主运按需查询 |
| **Shadbala / Jaimini / 特殊计算点** | 已支持 | 输出六重力量、7K/8K Chara Karaka、全套 `AL`/`UL`/`A3`/`A4`/`A6`/`A7`/`A9`/`A10`/`A11`、`Karakamsha`、**`Indu Lagna`**、**`Beeja / Kshetra Sphuta`** 与 ±4 分钟稳定度审计 |
| **规则下沉自检** | 已支持 | 脚本直接产出 P1.2 月相盈亏自然吉凶（`lunar_phase`）、BPHS 3.11 水星同宫转凶（`mercury_nature`）与 4 条 Lagna 反差信号（`lagna_contrast`） |
| **SAV/BAV 算术校验门** | 已支持 | `chart_sanity_check.py` 执行 `R1–R10` 校验（SAV=337、7 星 BAV 行常量、BAV→SAV 列和、Rahu/Ketu 对冲、Dasha 序列等） |
| **出生时间校准（`time_scan`）** | 已支持 | `time_scan.py` 分钟级扫描候选时间窗，二分法秒级定位 D1/D9/D10 换座时刻 |
| **双人合盘（`synastry`）** | 已支持 | `synastry_calc.py` 输出 Ashtakoota 36 分明细、Kuja Dosha 校核与双向整宫叠盘 |
| **JHora Markdown / PDF 导入** | 已支持 | `jhora_markdown_bridge.py` + `chart_sanity_check.py` 支持 JHora 紧凑 `3×3` Ashtakavarga 边框表解析 |
| **独立智能体断后校验** | 已支持 | 交付个人化结论前，由新启动、无历史上下文子代理执行两阶段证据账本审查（固定 `PASS` / `REVISE` 门槛） |

---

## 两条数据入口

### 1. 输入生日与出生地点一键排盘（推荐）

安装依赖（跨平台适用 Windows / macOS / Linux）：

```bash
python -m pip install -r requirements-native-calculator.txt
```

使用 **`省 + 县（区/县级市）+ 乡（镇/街道）`** 地址直接排盘：

```bash
python scripts/vedic_native_calculator.py \
  --birth "1990-05-15 14:30" \
  --place "四川省平武县南坝镇" \
  --require-ashtakavarga \
  --output structured_data_native.md \
  --json-output structured_data_native.json \
  --chart-svg-output vedic_chart_d1.svg \
  --north-svg-output vedic_chart_d1_north.svg \
  --d9-svg-output vedic_chart_d9.svg
```

或直接传入经纬度与 IANA 时区（支持 `--offline` 纯离线运行）：

```bash
python scripts/vedic_native_calculator.py \
  --date 2002-12-11 --time 20:47 \
  --lat 25.4333 --lon 119.0 --tz Asia/Shanghai \
  --place Quanzhou --offline --require-ashtakavarga \
  --output structured_data_native.md \
  --json-output structured_data_native.json
```

随后运行共享校验器复核全部 `R1–R10` 指标，并可按需切片查询细粒度 Dasha：

```bash
python scripts/chart_sanity_check.py structured_data_native.json
python scripts/dasha_query.py structured_data_native.json --year 2026 --level pd
```

### 2. 已有 JHora 导出（Markdown / PDF 文本 / JSON）

```bash
python scripts/chart_sanity_check.py <chart-input.json-or-jhora.md>
```

---

## 专项工具脚本

### 出生时间校准扫描

```bash
python scripts/time_scan.py \
  --date 1990-05-15 --time 14:30 \
  --place "四川省平武县南坝镇" \
  --window 30 --step 1 \
  --output time_scan_result.md \
  --json-output time_scan_result.json
```

### 双人合盘双向叠盘

```bash
python scripts/synastry_calc.py \
  --person-a person_a.json \
  --person-b person_b.json \
  --output synastry_data.md \
  --json-output synastry_data.json
```

### 报告打包为单文件 HTML

```bash
python scripts/build_report_html.py <report-folder>
```

---

## 算力约定与边界

- **岁差（Ayanamsa）**：默认 `true_citra`（True Chitrapaksha），可通过 `--ayanamsha` 切换 `lahiri`、`lahiri_icrc`、`raman`、`krishnamurti`、`krishnamurti_vp291`、`yukteshwar`、`fagan_bradley`。
- **交点与宫位**：Mean Node Rahu（Ketu 固定对冲 180°）；D1 及分盘采用整宫制（Whole-Sign Houses）。
- **地点精度拦截**：当未传入 `--lat` / `--lon` 时，仅接受精确到街道/乡镇（`省 + 县/区/县级市 + 乡/镇/街道`）的中文地址或坐标字符串，拒绝仅输入省份、地级市或区县，防止上升点与分盘经度漂移。

---

## 项目结构

```text
.
├── SKILL.md                              # 智能体总入口与按需路由规则
├── README.md
├── CHANGELOG.md
├── requirements-native-calculator.txt
├── references/
│   ├── core-framework.md                 # 八镜、经典规则与高级行运/分盘口径底座
│   ├── natal-overview.md                 # 完整总盘 8 步研判与验证闸门
│   ├── career.md                         # 事业主线、D10、副业自媒体与商业合伙
│   ├── marriage.md                       # 恋爱 vs 安排婚、7L/UL、姻亲边界与领证窗口
│   ├── wealth-property.md                # 财富格局、Indu Lagna、债务与 D4 置业按揭
│   ├── travel-relocation.md              # 迁移定居收敛、留学外派、D4/D16 出行安全
│   ├── health-progeny.md                 # 健康体质、心理失眠、D30 与备孕 D7/Sphutas
│   ├── life-domains.md                   # 学业考公 D24、父母婆媳 D12、诉讼 A6、灵修 D20
│   ├── calculator.md                     # 原生计算器契约与约束
│   ├── rectification.md                  # time_scan 出生时间校准流程
│   ├── synastry.md                       # synastry 双人合盘与合伙评估流程
│   ├── review-protocol.md                # 两阶段干净上下文独立审查协议
│   ├── execution-guide.md                # 执行指南（预检/GUB/8 维度/易错点/审查契约 v4）
│   └── review-prompt.md                  # 送审 prompt 模板（L1–L5 逻辑判定 + JSON 输出）
├── scripts/
│   ├── vedic_native_calculator.py        # 原生全盘计算 + SVG + 规则/点位下沉
│   ├── location_resolver.py              # 省县乡 / 经纬度、时区与出生物理时刻解析
│   ├── vedic_fixes.py                    # 引擎兜底：1L Raja / Parivartana / Pushkara / sb_strict
│   ├── precompute_and_render.py          # v4 通用预计算（figures/caliber）与全章节渲染
│   ├── delivery_check.py                 # 交付机械闸：preflight/numbers/hygiene/kpi
│   ├── dasha_query.py                    # 5 级 Vimshottari 按需切片查询
│   ├── time_scan.py                      # 出生时间校准与二分法秒级换座
│   ├── synastry_calc.py                  # 双向叠盘与 Ashtakoota 计算
│   ├── chart_sanity_check.py             # 共享 R1–R10 校验器
│   ├── jhora_markdown_bridge.py          # JHora 导出解析桥接
│   └── build_report_html.py              # 报告 HTML 打包
└── tests/
    ├── test_native_calculator.py         # 既有回归测试（10 项）
    └── test_v4_pipeline.py               # v4 管线回归（24 项）
```

---

## v4 交付管线（推荐流程）

```bash
# 1) 排盘（不指定 --chart-svg-output 时不会向 CWD 写任何 SVG）
python scripts/vedic_native_calculator.py --date 1993-07-04 --time 06:32 \
  --lat 22.5431 --lon 114.0579 --tz Asia/Shanghai --place 深圳 \
  --output WORK/native.md --json-output WORK/structured_data_native.json

# 2) 出生时间校准（可选，但换座临界必须跑）
python scripts/time_scan.py --date 1993-07-04 --time 06:32 \
  --lat 22.5431 --lon 114.0579 --tz Asia/Shanghai --window 20 --step 2 \
  --json-output WORK/time_scan_narrow.json --output WORK/time_scan_narrow.md

# 3) 批量预计算（唯一数值来源：figures.json / caliber.json）
python scripts/precompute_and_render.py figures --chart WORK/structured_data_native.json \
  --out WORK --scan-narrow WORK/time_scan_narrow.json

# 4) 渲染报告（AI 只填 slots 里的白话，表格与 meta 由脚本直出）
#    slots.closure_block 提供「=== 验证闭环完成 ===」确认块，
#    脚本会同时写进总报告与 sections/09-报告状态与验证闭环.md
python scripts/precompute_and_render.py render --chart WORK/structured_data_native.json \
  --figures WORK/figures.json --slots slots.json --deliver DELIVER

# 5) 交付闸（kpi 默认仅提示；CI 需阻断时加 --strict-kpi）
python scripts/delivery_check.py all --work WORK --deliver DELIVER \
  --report DELIVER/命盘报告.md --meta DELIVER/report.meta.json --require-closure-block

# 6) 打包单文件 HTML
python scripts/build_report_html.py DELIVER
```

`.se1` 星历探测顺序：`--ephe-path` → `VEDIC_EPHE_PATH` → `scripts/ephe` → `ephe`
→ `%LOCALAPPDATA%\vedic-ephe` → `~/.local/share/vedic-ephe` → pyswisseph 自带 `ephe`。
全部缺失时回退 Moshier reduced，并在 `metadata.ephemeris_source` 显式记为
`moshier-fallback`（CI 环境即走这条路径，测试不依赖具体星历）。


---

## 独立智能体审查与路由纪律

本 Skill 按标准文件型 Skill Contract 编排，并强制执行质量门控：

1. **三层主动路由**：`SKILL.md` 按算盘前置门、意图-专题路由矩阵与交付前审查门按需读取纯 ASCII 英文 `references/*.md`，避免无关规则污染上下文。
2. **先验盘、后研判**：任何数值与窗口判断均须来自已校验的 `chart_sanity_check.py` / `dasha_query.py` 输出；验证闭环未通过时降级输出，不强行拆盘。
3. **两阶段独立审查**：交付个人化解读、时间窗口、报告或精确数值前，必须由新启动、不继承对话历史的干净上下文子代理先建立独立证据账本（Phase A），再对照候选答案输出 `PASS` / `REVISE`（Phase B）。详见 [references/review-protocol.md](references/review-protocol.md)。

---

## 本地开发与验证

```bash
python -m py_compile scripts/vedic_native_calculator.py scripts/location_resolver.py \
  scripts/dasha_query.py scripts/time_scan.py scripts/synastry_calc.py \
  scripts/chart_sanity_check.py scripts/jhora_markdown_bridge.py \
  scripts/vedic_fixes.py scripts/precompute_and_render.py scripts/delivery_check.py
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 注意事项

- 出生时间精度直接影响 Lagna、宫位和分盘；若来源不确定，建议先走 `time_scan.py` 校准或降低宫位级结论置信度。
- 本工具用于结构化占星研究与分析辅助，不应替代医疗、法律、投资或其他高风险专业建议。
- 历史变更见 [CHANGELOG.md](CHANGELOG.md)。
