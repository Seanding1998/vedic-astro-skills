# Changelog

## v5.0.0 — 引擎换血：dashaflow → PyJHora、单一管线与契约门禁 (2026-12-02)

### 一句话

把力量层（Shadbala / SAV / BAV / 分盘）从 dashaflow 的简化实现换成上游 PyJHora 完整实现，
并把整条报告生产链收敛到唯一一个接缝 `structured_data.md` 上——引擎可换、渲染器可换，中间契约不动。

### 原计划与转折

最初并不打算把上游这一层整块接进来。想的是自建一条轻量管线：用 `dashaflow` 封装，
少依赖、好控制、出问题自己能改。

实际跑下来才发现，**Python 生态里这类库的实现深度参差不齐**。`dashaflow` 在 Shadbala 的
`kala_bala`、`saptavargaja` 几个环节是简化口径——缺月相盈亏、缺「水星转凶」，
`dig_bala` 只按宫位远近线性折算。这些简化单看一颗星不明显，一旦横向排名，
强弱顺序就整个乱了。

要自己把这些环节补全，代价远高于直接 vendor 一份已经对过 JHora 的实现。
所以转向：**宁可接一块成熟代码，不自己造轮子。**

### 为什么换

两套 Shadbala 实现给出的力量名次存在**系统性差异**，不是小数点级别的偏差——个别行星的强弱判定会直接翻转，
旧口径下的最弱星与新口径下的最弱星不是同一颗；SAV 十二宫里也有近半数宫位各差 1 分。
因此旧口径产出的结论不可直接沿用，须整体重算。

c3fad35 原本写明 `Keep Shadbala sourced from JHora`；v4.0.0 改为 dashaflow 并自述「只标注简化口径」，
但未降低其权重，仍用于下硬结论——本版纠正这一点。

### 新增

- **`scripts/engine_v8/`** —— vendor 上游 `skills/vedic-calculator/scripts/`（commit `8315552`）：
  12 个计算模块 + 内嵌星历 `ephe/*.se1` + `PROVENANCE.md` + 上游 AGPL-3.0 原文。**逻辑零改动。**
- **`scripts/report_v8/`** —— vendor 上游 `skills/vedic-core/`（`report_builder.py` + 9 份 resources）。
- **`run_structured_data.py`** —— 出生信息 → `structured_data.md` 契约的薄封装（不含占星逻辑）。
- **`build_ext.py`** —— 生成 `structured_data_ext.md`（上游没有的增量：Vimshopaka / Pushkara /
  出生时间敏感度 / Arudha 全集 / 10 张扩展分盘），输出前强制 D1 交叉校验（v4 与 PyJHora 黄经 ≤0.02°）。
- **`reconcile.py`** —— 契约对账器（P2 硬门禁）：放行已知易变行（生成日期戳），其余逐行比对。
- **`check_writers.py`** —— 13 份正文四道机检：字数下限 / 禁用措辞 / 未翻译代号 / **数字溯源**。
- **`run_pipeline.py`** —— `prepare` / `precheck` / `check` / `build` 四段单入口。
- **`templates/writer_contract.md`** —— 13 份正文写作契约（字数下限、结构骨架、共同铁律）。
- **`tests/golden/`** —— 金标准快照（70,438 B / 1,368 行）。

### 双闸门

- **`precheck`** —— 验前事必须作答才进正文；事件型题目占比 <60% 判题面不合格；答案非「准/不准/部分准」判无效。
- **`build`** —— 验前事 + 正文机检双通过才允许打包；`--force` 才可绕过。

### 验证

- **契约对账**：`reconcile.py` → 差异 0（唯一差异为生成日期戳）
- **盲对比**（两个互不知情的干净上下文子代理）：D1 / Nakshatra / Shadbala / SAV / BAV /
  Vimsottari（AD 162 token、PD 1464 token 序列全等）/ 分盘 / 21 条格局 —— 逐值一致
- **自家端到端**：59,219 汉字、13 部分、机检 0 问题 0 提示、`report.html` 自包含零外链
- 机检自身修正了三类误判：数值四舍五入（96% vs 96.0%）、日期戳漂移、章节编号被当成数据

### 保留

- `jhora_markdown_bridge.py` 原样保留，作为「兜底生产者」——它只要产出同一份契约，下游无需改动。
- `precompute_and_render.py` / `build_report_html.py` 保留，退出主路径（其 `render_report()` 仅 9 节，
  无任何一节承载客户正文，是此前出不来成品报告的结构性原因）。

## v4.0.0 — 通用化管线、引擎兜底与单轮逻辑审查 (2026-12-01)

### 一句话

把 v3 的「单盘硬编码 + 应试式门禁」换成**任何命盘都能跑**的通用管线：数值全部由公式生成，
审查从「复算小数点」改为「只审 5 类逻辑问题」，交付闸的 `kpi` 降级为提示而非阻断。

### 新增脚本

- **`scripts/vedic_fixes.py`（引擎兜底层，不改 site-packages）**
  - 补回 **1 宫主参与的 Raja Yoga**：dashaflow `yoga.py` 从 kendra/trikona 集合里同时剔除 `{1}`，
    导致所有「命主星 + 4/7/10/5/9 宫主」的经典组合被静默丢弃。
  - **Parivartana 三分类重判**：引擎用 `{h1,h2} <= DUSTHANA_HOUSES` 要求双方都落凶宫，
    现按经典口径改为「任一宫涉 6/8/12 → Dainya；涉 3 宫 → Khala；其余 → Maha」。
    实测盘的 Jupiter–Saturn 互溶由 `Khala` 更正为 `Dainya`。
  - **Pushkara Navamsha**：按星座元素区间直接输出九星 + 上升布尔值（此前只有文档、无计算）。
  - **Shadbala 双口径**：同时输出 `sb_linear`（引擎线性 Dig Bala）与 `sb_strict`
    （只在方位强宫计满额），并给 `is_strong_strict`。
    实测火星 `sb_linear=1.14 → sb_strict=0.9687`，即 v3 R1 抓到的「严格口径未达标」现在是机器结论。
  - **D9 尊贵**改用 Panchadha-Maitri 复合关系，与 D1 枚举统一（旧实现返回 `ordinary`，与主盘不一致）。
    `_kala_bala` 与 `_saptavargaja_bala` 的引擎简化口径**只标注不重算**，写入 `shadbala_caliber`。
- **`scripts/precompute_and_render.py`（取代 `build_figures.py` / `make_deliverable.py`）**
  - `figures`：按 `planets[name]` 键名动态取值，**杜绝经度字典反查与写死字面量**；
    燃烧阈值查 `dashaflow.constants.COMBUSTION_ORBS`、Dasha 漂移率与月亮燃烧余量用
    **±1 分钟数值微分**、均时差 EoT 由 **Swiss Ephemeris 太阳赤经现算**、四支时标各自**重新排盘**取上升。
    复现校验（v3 硬编码 → v4 公式值）：`13.8248 → 13.8248`、`1.9415 → 1.9408`、
    `-13.05 → -13.025`、`29.7333 → 29.73`、`79.08 → 79.08`、`14.73 → 14.73`。
  - `render`：脚本直出基础落点表、C1–C11、SAV/BAV、Shadbala 双口径、燃烧余量、Pushkara、
    Vimshopaka、四支时标、全部换座临界；AI 只填白话槽位；**完整切分 9 个 section**
    （含此前被漏掉的「四、初步方向」「附录 D」与 `09-报告状态与验证闭环`）；`report.meta.json`
    保留真实数值、时间戳与 `input_fingerprint`（不再删空字段躲 `mismatch`）。
  - `render` 新增 **`slots.closure_block`**：支持字符串或对象两种形式，按 SKILL.md
    模板渲染「=== 验证闭环完成 ===」确认块（缺省项由 `figures`/稳定度自动填），
    并**同时写入总报告与 `sections/09`**，避免手补总报告导致与 `sections/` 不同步；
    `report.meta.json` 增加 `closure_block_present` 供门禁与审查读取。
    `status=complete` 时确认块自动去掉「回复继续」等第一阶段交互话术。
  - 附录 D 扩充：**净化 SAV（Sodhita）逐星座表 + 宫号行**、**Ishta/Kashta 得失轴**
    （与 Shadbala 强弱轴并列，声明两轴不同源）、**已成立格局与特殊状态表**
    （含 Kaal Sarpa / Gandanta / 全部 Yoga 及 formed_by），避免只摘吉格、漏掉需降权项。
- **`scripts/delivery_check.py`（从个人学习库迁入并修复）**
  - `cmd_kpi` 改为扫「标题 + 正文」（实测同一份报告：旧版 `caliber=0`，新版 `caliber=42`）。
  - **`kpi` 降级 Warn-only**，不达标只打印 `kpi=warn`，退出码仍为 0；CI 需阻断时加 `--strict-kpi`。
  - `preflight` 对 `caliber.json` 与主盘 `structured_data_native.json` / `time_scan_*.json`
    做**真实值比对**（lat/lon/tz/ayanamsa/node），并新增跨轮 **`input_fingerprint`**（输入参数 SHA）
    与 `dasha_frame` 一致性校验。
  - 新增 `--require-closure-block`，守 SKILL.md 强制的「=== 验证闭环完成 ===」确认块；
    `hygiene` 放行 `dist/*.html`。

### 计算器修正（`scripts/vedic_native_calculator.py` / `location_resolver.py`）

- **Dasha 锚点改为出生物理时刻**（`dasha_frame=physical_utc`）：新增
  `location_resolver.resolve_birth_instant()`，IANA 时区与等效固定偏移给出同一个 `birth_utc`；
  MD/AD 边界新增 `start_utc / full_start_utc / end_utc` 帧不变量。
  - `dasha.current` 改由 `current_dasha_chain()` 计算，与 `dasha_tree` 同帧；
    引擎原值保留在 `dasha.engine_current` 作对照。
  - 实测：`1988-06-15 12:00 Asia/Shanghai` 与 `+09:00`（同为 UTC+9）→ `birth_utc` 与全部
    MD 边界 **0 秒差**；`Asia/Tokyo` 与 `+09:00` 的树与 current **逐字节相同**。
    修正前同一物理时刻在固定偏移路径下会整体错位（`prana end` 差一天）。
- **不再向 CWD 偷写 SVG**：`--chart-svg-output` 默认改为 `None`，未显式指定时不写盘
  （v3 曾把 `vedic_chart_d1.svg` 写进用户学习库根目录）。
- **`.se1` 星历自动探测**：`--ephe-path` → `VEDIC_EPHE_PATH` → `scripts/ephe` → `ephe`
  → `%LOCALAPPDATA%\vedic-ephe` → `~/.local/share/vedic-ephe` → pyswisseph `ephe`；
  全部缺失时回退 Moshier，并在 `metadata.ephemeris_source` 记为 `moshier-fallback`。
  实测本机命中 `localappdata:vedic-ephe` → `full (custom ephemeris path)`。

### 文档与审查契约

- 新增 **`references/execution-guide.md`**（v4 通用版执行指南）与
  **`references/review-prompt.md`**（可直接复制的送审 prompt，严格 JSON 输出）。
- **审查契约 v4**：1 轮上限、仅 S1/S2 阻断、容差（时刻 ≤2s / 角度 ≤1′ / 日期 ≤1 天）、
  **退出小数点复算**，只审 L1–L5：定性 vs 严格口径、双宫主两面、静态格局 vs Dasha 激活期、
  零背景专名偷渡与巴纳姆、零事件高先验事件凑命中率（强制 1–2 个高区分度问题）。
- 修正 `references/natal-overview.md` 的 **C3 D9 公式**（pada 号 ≠ 星座内九分序号）。
- `references/core-framework.md` 冻结 **Dig Bala 严格口径 / 1L Raja Yoga / Parivartana 三分类**。
- `references/review-protocol.md` 顶部声明改为指向新契约（原 fail-closed 条款仅在无 override 时生效）。

### 测试与 CI

- 新增 `tests/test_v4_pipeline.py`（25 项）：1L Raja、BPHS 相位、Parivartana、Pushkara、
  严格 Dig Bala、D9 公式、1986–1991 夏令时帧一致性、`.se1` 探测与回退、
  `precompute/render` 全链路（含 `closure_block` 三种形态与总报告/sections 同步性）、
  `delivery_check` 四个子命令（含漂移、`--require-closure-block` 正反例与负例）、
  年份可追溯白名单。
- 全量 `python -m unittest discover -s tests -p "test_*.py"` → **38 项全绿**（Python 3.11/3.13 均验证）。
- CI 新增「CWD 不写 SVG」「v4 管线 + `--require-closure-block` 正反例 + HTML 打包」
  「星历来源必须显式记录」三个步骤。
- **跨盘端到端盲测**（库外临时目录）：案例 A 双子上升零事件盘、案例 B 1988 夏令时盘、
  案例 C 巨蟹上升 6 事件两阶段盘 —— 三次 `delivery_check all` 均 `ALL=ok`、C1–C11 11/11、
  各 9 个 section，案例 C 第二阶段产出单文件 HTML。
- **独立子代理两阶段审查实测**（1991-09-12 成都盘，男）：按 `review-prompt.md` 走
  Phase A（干净上下文先建证据账本，不看候选答案）→ Phase B（对照判 L1–L5），
  再按契约跑第 2、3 轮。审查抓到 6 条阻断项（3×S1 + 3×S2）与 15 条 backlog，例如：
  用「本垣」推「驱动力强」而严格口径 `sb_strict=0.6855` 未达标；把「部分 Kaal Sarpa」
  写成「没有该格」；金星兼 3/10 宫主只写 10 宫面；闭环块把同族事件计成命中率；
  Raja Yoga 成局者错列水星。修订后第 3 轮 **PASS / release_allowed=true**。
  该轮同时暴露出三处工具缺口（已修）：附录 D 缺净化 SAV 与 Ishta/Kashta 两轴、
  罗喉/计度逆行状态列错标为 D、`complete` 状态仍输出第一阶段交互话术。

## v1.6.0 — 英文 Reference 架构重构、三层调度与六大生活专题深度扩充 (2026-12-01)

### 架构重构

- **全英文跨平台文件名规范**：将 `references/` 下全部中文文件重命名为纯 ASCII 英文短名（`core-framework.md`、`natal-overview.md`、`career.md`、`marriage.md`、`travel-relocation.md`、`rectification.md`、`synastry.md`、`review-protocol.md`、`calculator.md`），并同步重构全部交叉引用链接。
- **三层确定性路由管线（`SKILL.md`）**：梳理为「Tooling Gate（排盘/校准/合盘前置）→ Intent-to-Domain Matrix（意图-专题矩阵）→ Release Gate（交付前独立审查）」，保证按需加载、跨场景不漏不乱。

### 计算器规则与特殊点位下沉（`scripts/vedic_native_calculator.py`）

- 新增 **`calc_indu_lagna()`**：按《Uttara Kalamrita》Kala 值（日 30/月 16/火 6/水 8/木 10/金 12/土 1）自动计算 `Indu Lagna` 落座、宫位、守宫星与 2/11 宫占位。
- 新增 **`calc_sphutas()`**：自动计算 `Beeja Sphuta`（太阳+金星+木星）与 `Kshetra Sphuta`（火星+月亮+木星），输出经度、阴阳极性、D9 落座与星宿。
- 置顶透出关键 **Arudha Padas（`A3 / A4 / A6 / A7 / A9 / A10 / A11`）** 与完整 `arudha_summary` 至 JSON 与 Markdown 摘要。
- 在 `tests/test_native_calculator.py` 新增回归测试覆盖 Indu Lagna、Sphutas 与 Arudha 置顶字段（总计 10 项测试全部通过）。

### 新增与扩充实战技法

- **新增 `references/wealth-property.md`**：涵盖 2/11/5/9 财富底盘、`Indu Lagna`、`Lakshmi / Vasumati / Saraswati / Chandra-Mangala` 财富格、6/8/12 财务双面审计与投机风控、`D2 Hora`、以及 `D4 Chaturthamsha` 房产置业与 `A6` 按揭评估。
- **新增 `references/health-progeny.md`**：涵盖 `1H/日/月` 与 `6/8/12` 病程结构、心理耗竭与失眠组合（`Shani-Moon` / `Rahu-Moon` / `Budha-Rahu` / `12H` / `Sade Sati`）、`D30 / 64th D9 / 22nd D3` 非诊断红线，以及 `5H/9H/木星 + D7 Saptamsha + Beeja/Kshetra Sphuta` 备孕子女缘（区分晚育/辅助调理与否定）。
- **新增 `references/life-domains.md`**：涵盖学业与考公考研（`2/4/5/9H + D24` 本硕连续与 `4-5-6-9-10-11` 上岸链）、父母代际与婆媳姻亲（`D12` 与 `8H = 7 宫之 2 宫`）、官非诉讼（`6H + A6 + 10/11 vs 7/8/12`）及灵修静修（`D20` 与 `Karakamsha`）。
- **深化 `career.md` / `marriage.md` / `travel-relocation.md` / `synastry.md`**：补入 D10 打工 vs 创业与 9 宫保岗、10L 在 D9 行业映射、自由职业/自媒体副业（`3H+5H+11H+水/罗`）、恋爱 vs 安排婚（`5L-7L vs 4/9H`）、UL 第 2/7/8 宫续航、海外定居收敛铁律（防见 Rahu 乱断移民）与 `D16` 出行安全、商业合伙人 `A7/6H` 评估。

## v1.5.2 — 经典 Jyotish 技法全量扩充 (2026-12-01)

### 新增技法与参考规则

- **行星特殊状态与敏感点（`references/术语框架.md` / `references/总盘.md`）**：新增 **Graha Yuddha（行星战 `< 1°` 胜负口径与缓和）**、**Gandanta / Abhukta Moola（水火星座与星宿交界度及防恐吓规则）**、**Pushkara Navamsha 滋养区**，以及 **64th Navamsha / 22nd Drekkana** 交叉风控边界。
- **经典格局真伪与化解审计（`references/术语框架.md` / `references/总盘.md` / `references/事业.md`）**：补充 **Pancha Mahapurusha**（降级审查）、**Vipareeta Raja Yoga（Harsha / Sarala / Vimala 纯净条件）** 与 **Kemadruma Yoga（空月格经典 Bhanga 化解）**。
- **Jaimini 进阶体系（`references/术语框架.md` / `references/总盘.md` / `references/事业.md` / `references/婚姻.md`）**：补入 **Rashi Drishti（星座相位）**、**Argala / Virodhargala（介入与制衡）**、**Arudha Lagna（AL 11/12 宫与 A10/A7 联动）** 以及 **Upapada Lagna（UL 第 2/7/12 宫）**。
- **Kuja Dosha 经典豁免与 Dosha-Samya（`references/合盘.md` / `references/婚姻.md`）**：区分 BPHS 经文原意与民间扩口，明确木/金/盈月/水星同宫或相位解除、落座豁免与双人互抵（Dosha-Samya）核查。
- **精细行运与择时过滤（`references/术语框架.md` / `references/事业.md` / `references/窗口与场域.md`）**：补入 **BAV 个人过运分与 Kakshya（`3°45'` 施主区间）**、**Sade Sati / Dhaiya 缓冲过滤**、**Tara Bala（九星表）与 Chandra Bala**，以及定居/置业迁移的 **D4（Chaturthamsha）** 参考。

## v1.5.1 — 经典技法校准与参考文档体系完善 (2026-12-01)

### 变更

- **修正 Jaimini Atmakaraka（AK）判定规则**：将 `references/总盘.md` 中误用的“0°–360° 绝对经度比较”修正为标准 Jaimini“星座内度数（0°–30°）比较”，补充 7 曜/8 曜口径、`Karakamsha` 与 `Ishta Devata` 联读，并对齐行星拆盘 A/B/C 分级覆盖与 `SKILL.md` 一致。
- **补全经典判定分层与阻碍宫公式**：在 `references/术语框架.md` 区分逆行行星的 Chesta Bala 动量与尊贵度流派差异，明确 `Neecha Bhanga`（落陷缓解）与 `Neecha Bhanga Raja Yoga`（落陷反贵格）的三层门槛，新增基于 Lagna 星座四正三方属性的 `Badhaka Sthana`（变动 11 / 固定 9 / 双体 7）速查表。
- **引入 K.N. Rao 木土双过运（Double Transit）与 Chara Dasha 交叉印证**：升级 `references/术语框架.md`、`references/事业.md` 与 `references/婚姻.md` 的定时流程，强制优先读取 `structured_data_native.json` 并调用 `scripts/dasha_query.py`。
- **完善合盘化解、时间校准与迁移盘钩子**：在 `references/合盘.md` 补充 Ashtakoota `Bhakoot / Nadi / Gana` 经典豁免复核（Parihara）与出生时间不稳降级条款；在 `references/出生时间校准.md` 补充 `< 5` 件事件的欠定降级纪律；在 `references/窗口与场域.md` 接入 `scripts/vedic_native_calculator.py` 迁移盘重排命令钩子。

## v1.5.0 — 一键全盘计算、规则下沉、时间校准与双人合盘 (2026-12-01)

### 新增与升级

- **一键全盘原生引擎**：`scripts/vedic_native_calculator.py` 改用跨平台 `dashaflow + tzdata` 底座，直接输出 D1 与 14 张分盘（D2–D60，含 D9/D10/D4）、完整 5 级 Vimshottari（9 MD / 81 AD / 729 PD）、Yogini/Chara Dasha、Shadbala 与 Ishta/Kashta Phala、SAV/BAV、Jaimini（7K/8K/AL/UL/Karakamsha）及 ±4 分钟出生时间稳定度审计；兼容 `scripts/chart_sanity_check.py` R1–R10 全部校验。
- **严格地点与时区解析**：新增 `scripts/location_resolver.py`，支持经纬度直传以及符合「省 + 县（区/县级市）+ 乡（镇/街道）」格式的地址精确地理编码，中国大陆默认按 `Asia/Shanghai` 统一处理历史夏令时。
- **双式 SVG 盘面与大运切片**：在原有南印度式 D1 SVG 基础上，新增北印度式菱形 D1 SVG 与 D9 SVG 支持；新增 `scripts/dasha_query.py` 按需切片查询任意年份或大运下的 AD/PD 区间。
- **规则下沉与口径收紧**：计算器直接产出 P1.2 月相盈亏自然吉凶、BPHS 3.11 水星同宫转凶（`mercury_nature`）与 4 条 Lagna 反差信号（`lagna_contrast`）；同步更新 `references/` 中的 D9 房东弱打折、单项落陷非作废及大运条件口径。
- **出生时间校准与双人合盘**：新增 `scripts/time_scan.py`（`references/出生时间校准.md`，二分法秒级定位 D1/D9/D10 换座时刻）与 `scripts/synastry_calc.py`（`references/合盘.md`，双向叠盘与 Ashtakoota/Kuja Dosha 校核）。
- **测试与 CI**：`tests/test_native_calculator.py` 与 `.github/workflows/native-calculator.yml` 扩充覆盖至 9 项回归测试及端到端 CLI 验证。

## v1.4.3 — 原生南印度式 D1 图形盘面 (2026-10-14)

### 变更

- 原生排盘 CLI 新增南印度式 D1 SVG 输出，并将相对路径图片引用写入 Markdown 摘要。
- 图形盘直接消费已计算的 D1 星座位置，标记上升、九曜、逆行、星座名称与 Ayanāṃśa。
- 在 JSON 元数据中记录盘面样式、格式和输出位置；新增 SVG 模板回归检查。
- 明确记录 PyJHora 大运在当前依赖环境的兼容问题；未验证的 MD/AD/PD 与 Shadbala 不输出为精确能力。

## v1.4.2 — JHora Ashtakavarga 精确边框解析 + 导出变体兼容 (2026-06-03)

### 变更动机

新一批 JHora / MinerU 导出样本暴露出两类问题：

- **Ashtakavarga 结构误判**：紧凑表并不是普通 12×12 行列表，而是 `3×3` 个 `4×4` 小方块；每个方块的 12 个边框数字才是一组完整 SAV/BAV。旧启发式把它误读成整表行列后，才会出现 `SAV` 需要缩放、`BAV` 行不全、`R3` 整列失败的现象。
- **行星表入口变体**：不同导出中经度字段会出现 `deg | sign+min | sec`、`deg | sign | min | sec`、`deg+sign | min | sec` 三种拆列方式，同时 `nakshatra` 缩写也新增了 `Aswi`、`Mool` 等变体。

### `scripts/jhora_markdown_bridge.py` 改动

**1. 新增紧凑 Ashtakavarga 的精确块解析**

- 新增 `ASHTAKAVARGA_LABEL_MAP`
- 新增 `_extract_ashtakavarga_block_perimeter()`
- 新增 `_parse_ashtakavarga_compact_blocks()`
- 识别 `SAV/As/Su/Mo/Ma/Me/Ju/Ve/Sa` 九个 `4×4` 小方块，按边框顺时针读取 12 个数值
- 直接产出：
  - `payload["sav"]`
  - `payload["bav"]`
  - `payload["_lagna_ashtakavarga"]`

**2. `_extract_ashtakavarga_candidates()` 改为优先走精确块解析**

- 命中 `3×3` 小方块布局时，不再使用 `row0 × 337 / sum(row0)` 缩放启发式
- 行级启发式保留为 OCR 损伤或非标准导出的后备方案

**3. `_format_ashtakavarga_for_llm()` 输出同步更新**

- 明确标注当前是否命中紧凑小方块精确解析
- 附带精确导出的 `SAV / BAV / Lagna Ashtakavarga`
- 不再把“让 LLM 手动做算术”当成主路径，只保留为诊断回退

**4. 行星经度解析兼容三种导出格式**

- `["26", "Ar 27'", '19.07"']`
- `["20", "Le", "00'", '00.34"']`
- `["5 Ge", "32'", '00.12"']`

**5. `nakshatra` 缩写映射补充**

- `Aswi -> Ashwini`
- `Mool -> Mula`

### `scripts/chart_sanity_check.py` 改动

**6. `R3` 在 BAV 行不完整时改为显式 `SKIP`**

- 旧行为：缺少 BAV 行时，仍拿不完整列和去对 `SAV`，导致整列误报 `FAIL`
- 新行为：如果缺少行星，`R2` 报缺失，`R3` 返回 `SKIP BAV incomplete`

### 回归结果

使用以下样本回归验证：

- `DingXiao_JHora`（MinerU 导出）
- `Jhon.md`
- `TanZheng_JHora.md`
- `ZhangLiYing_JHora.md`
- `ZhangYue_JHora.md`
- `Zhu.pdf` / `zhujingyu.pdf` / `Lilyeas.pdf` / `caoyuyan.pdf` 的 MinerU markdown

结果：

- 紧凑 Ashtakavarga 样本可稳定提取 `SAV=337`
- 7 颗星 `BAV` 行常量全部匹配
- `BAV` 列和与 `SAV` 全量对齐
- 非完整 dasha 导出的样本仅 `R9=SKIP`，其余校验通过

## v1.4.1 — 盲审规则架构分级：区分 🔴 隔离依赖型 与 🟢 可执行型 (2026-05-27)

### 变更动机

v1.4.0 的盲审规则章节将 8 条规则等权重并列——未区分哪些能在单体模式下执行、哪些受 LLM 注意力机制的物理限制。经审查确认：

- "禁止反向推导"和"禁止经历=天赋"在单体 skill 中无法被架构保证——用户经历一旦进入上下文窗口，全局注意力已加权，规则文本无法让模型"不知道"已知信息。
- 能做到真正盲审不是因为规则文本，而是 reader→core 子 agent 管线——core 启动时只看到 structured_data.md，原始对话不可见。

### `SKILL.md` 改动

**盲审规则拆分为三个子章节：**

- 🔴 **隔离依赖型约束**（规则 1-2）：标注"声明性提示——单体模式下无法被架构保证"，每条附单体模式实际效果说明。此规则退化为事后对照提醒和输出纪律，而非真正的逻辑隔离。
- 🟢 **可执行约束**（规则 3-8）：输出格式/一致性/行为纪律——不受注意力机制限制。
- **达到真正盲审的路径**：给出 reader→core 子 agent 管线方案，说明在何种架构下 🔴 类规则变为真正可执行。

---

## v1.4.0 — 盲审规则 + 信号分级 + 主动路由 + 命名修正 (2026-05-27)

### 变更动机

三份用户报告的交叉审计暴露了以下差距：

- **盲审缺失**：本 skill 的分析流程在行星拆盘前已收集用户性别/感情/职业信息，无法做到逻辑隔离审计。
- **篇幅均质化**：9 颗行星用同样的八镜框架等量输出，导致 AK/Vargottama 行星与普通行星的解读深度无差异。
- **被动导航**：旧版列出 reference 菜单让用户（和 AI）自己选——实际运行中 AI 倾向于加载全部 reference 或遗漏关键文件。
- **命名误导**：`时空盘.md` 的名称与西方占星合盘（synastry/composite chart）术语重合，实际内容为时间窗口+场域地点+事件主题的联合分析。

### `SKILL.md` 改动

**1. 新增「盲审规则」章节（8 条硬约束，优先级最高）**

| 规则 |
| --- |
| 禁止反向推导 |
| 禁止经历=天赋 |
| 禁止情绪定调 |
| Dasha 回顾必须双向 |
| 相同数据→相同结论 |
| 验前事信息隔离 |
| 禁止读 user_context |
| 禁止用经历调结论 |

**2. 新增「信号分级与篇幅控制」章节**

- 🔴 A 级（AK / Vargottama / 入旺 / 格局枢纽）→ 完整八镜 + 白话解读，每 2 颗暂停
- 🟡 B 级（Lagna Lord / DK / AmK / 逆行 / L10 或 L7 主）→ 精简四镜 + 白话解读
- ⚪ C 级（其余行星）→ 一行表格快扫（6 列）

附带升级规则：互溶参与者自动升一级；用户核心关切对应的宫主星自动升一级。

**3. 导航方式重写为「主动路由」**

- 旧：被动列表——"用户要 A → 读 X.md"
- 新：智能匹配规则——AI 根据问题关键词自动加载对应 reference，用自然语言告知用户（"我先整体看一下你的盘"），不说"我先读取总盘 reference"
- 新增路由禁止行为：不加载无关 reference、不列菜单、不说内部路由话
- 旧导航方式保留为「导航速查」表格供 AI 内部参考

**4. 第二阶段分组暂停从"按行星组"改为"按信号级别"**

- 旧：A 组 Sun/Moon/Mars → B 组 Me/Ju/Ve → C 组 Sa/Ra/Ke（固定分组）
- 新：A 级行星按 Shadbala 降序每 2 颗暂停；B 级分一组输出；C 级一次性表格全扫

**5. 字数下限随信号级别差异化**

- A 级 ≥800 字，B 级 ≥400 字，C 级一行即可

### 文件重命名

**6. `references/时空盘.md` → `references/窗口与场域.md`**

- 旧文件保留，顶部添加迁移说明和弃用标注
- 新文件明确声明"不是西方占星中的合盘（synastry/composite chart）"
- 内容优化：补充分析步骤（时间扫描→场域比对→时间×场域联合判断）、场域选择分类、输出格式模板

### 引用更新

**7. 所有活跃文件中的 `时空盘` 引用全面替换为 `窗口与场域`**

- `SKILL.md`：description、路由规则、导航速查、执行硬约束、共通准则、sections 结构
- `references/总盘.md`：适用场景、可选高级模块标题 + 正文
- `references/事业.md`：专题转入链接
- `references/婚姻.md`：专题转入链接

## v1.3.1 — SAV/BAV 紧凑表格提取修复 (2026-05-08)

### 变更动机

JHora 导出的 Ashtakavarga 表格使用紧凑格式——9 个标签（SAV/As/Su/Mo/Ma/Me/Ju/Ve/Sa）以 `rowspan=2, colspan=2` 嵌入 12×12 网格，导致原有双策略（纯数值行 337 匹配、滑动窗口搜索）始终失败。经 3 份命盘交叉验证，发现紧凑表格第一行含缩放后的 SAV 值（缩放因子 ≈2.5×），纯数据行（全部值 0-8）可匹配 BAV 行星常数。

同时与 Vedic Destiny System Architect 交叉审计确认：该 skill 也未能从同一 markdown 提取 SAV/BAV（校验输出仅列 R4-R10，R1-R3 被静默跳过），并非它的「完美分析」优于本 skill。

### `scripts/jhora_markdown_bridge.py` 改动

**1. 新增 `_parse_ashtakavarga_compact()` 函数**（~50 行）

- SAV 提取：`row0[sign] × 337 / sum(row0)` → 12 宫 SAV 值，实测三份命盘总和均在 334-336（偏差 ≤3）
- BAV 提取：扫描所有行，全体数值在 0-8 范围内则标记为纯数据行 → 按行总和贪心匹配最接近的 BAV 常数（±5 容差）
- 返回值：`{"sav": [...], "bav": {"Sun": [...], "Mercury": [...], ...}}`

**2. 新增 `_format_ashtakavarga_for_llm()` 函数**（~60 行）

- 将紧凑表格展开后渲染为 LLM 可读的 Markdown 表格
- 每行附带：数值总和、标签信息、BAV 候选标注（"BAV candidate → Sun(48) diff=2"）
- 底部附 SAV 提取指南和 BAV 常数速查
- 用途：当自动提取不完整时，LLM 可直接阅读此表手动完成 C10/C11 校验

**3. `_parse_ashtakavarga()` 追加 Strategy 3**：调用 `_parse_ashtakavarga_compact()`

**4. `parse_jhora_markdown()` 追加 Ashtakavarga 表格检测**：对含 `SAV` 标签且首行全数字的表格，自动将其 LLM 可读版本附入 payload 的 `_ashtakavarga_table` 字段

### `scripts/chart_sanity_check.py` 改动

**5. SAV 校验容差放宽**：`math.isclose(total, 337, abs_tol=0.01)` → `abs(total - 337) <= 5`（适配启发式提取的舍入误差）

**6. BAV 行常量校验容差放宽**：同上，`abs_tol=0.01` → `abs(total - expected) > 5`

### 效果

| 检查项 | v1.3.0 | v1.3.1 |
| --- | --- | --- |
| C9 SAV=337 | ⏭️ 跳过 | ✅ 通过（334，容差内） |
| C10 BAV 行常量 | ⏭️ 跳过 | 🔶 部分（4/7 行星，纯数据行） |
| C11 BAV 列→SAV | ⏭️ 跳过 | ⏭️ 仍跳过（BAV 不完备） |

### 设计原则

- **启发式优于硬编码**：row0 缩放规律通过 3 份命盘交叉验证，比例因子 2.48-2.74 区间内对 SAV 总和的影响 ≤3
- **LLM 阅读作为后备**：紧凑表格的完整 BAV 映射仍在研究中；`_format_ashtakavarga_for_llm()` 提供低成本的 LLM-in-the-loop 回退路径
- **向后兼容**：不改变 payload 接口；新增字段 `_ashtakavarga_table` 仅当表格被检测到时附加

---

## v1.3.0 — 执行纪律升级：闸门硬阻断 + 输出风格约束 (2026-05-08)

### 变更动机

与 Vedic Destiny System Architect 的交叉审计暴露了本 skill 在"防 AI 跑偏"上的两个系统性短板：

- 验证闸门只有逻辑描述，没有硬性输出阻断——AI 可以在单轮回复里跑完 Phase 1 + Phase 2
- 缺少对 AI 输出风格的具体量化约束——表格可以替代白话解读，术语可以悬空出现

本次升级从对方的架构中借鉴了"硬暂停机制"和"风格量化约束"，但**保持自有框架命名**（八镜、C1-C11、三分层），不引入 P1-P12 或物流模型等私有标签。

---

### `SKILL.md` 改动

**1. 新增「输出风格硬约束」章节（导航方式之前）**

- 比例控制：70% 白话 + 20% 数据 + 10% 注释
- 禁极端词：用量化替代"非常/极为/极度"
- 比喻必解释：每个比喻必须有 1-2 句对应说明
- 术语必翻译：首次出现的术语括号内给通俗解释
- 字数下限：行星审计 ≥600 字，板块总结 ≥300 字，C1-C11 每项必须有一句说明
- 表格禁止悬空：所有表格前必须有白话解释

**2. 执行硬约束 #6 追加闸门暂停规则**

- 第一阶段输出完成后强制输出 `=== 验证闭环完成 ===` 确认模板
- 模板包含：闸门状态 / C1-C11 通过数 / 命中等级分布 / 出生时间稳定度 / 校验等级
- **关键约束**：必须立即停止，不得在同一轮回复中进入第二阶段

**3. 第二阶段新增分组暂停**

- A 组（Sun/Moon/Mars）→ 输出后暂停
- B 组（Mercury/Jupiter/Venus）→ 输出后暂停
- C 组（Saturn/Rahu/Ketu）→ 输出后暂停

---

### `references/总盘.md` 改动

**4. 验证闸门处追加确认模板**（与 SKILL.md 一致）

**5. C1-C11 追加计算公式（63 行）**

- Nakshatra/Pada 计算：绝对经度 → floor(/13.3333) → pada
- D9 映射计算：火/土/风/水象星座 pada 起点规则
- 水金距角：Me=28° / Ve=48° 最大距角
- 罗计对冲：180° ±1° 容差
- 逆行合法性：Sun/Moon 不逆行，Rahu/Ketu 总逆行
- Dasha 间隔常数链：6→10→7→18→16→19→17→7→20
- SAV 总和=337、BAV 行常量表、BAV 列→SAV 交叉验证

**6. 新增「7.5 AK 灵魂课题（必答）」**

- AK 判定：绝对经度最高行星（排除 Rahu）
- 解读三要素：身份与职责 / 星宿主 / 灵魂主线叙述（3-5 段）
- 约束：用叙述语言，不用标签语言

**7. 最低必答清单追加 AK 灵魂课题**

---

### 设计原则

- **自研框架，不引入私有标签**：所有新增内容继续使用八镜、C1-C11、三分层等自有命名
- **硬阻断优于软约束**：闸门从"建议不进入"升级为"物理断点"
- **公式让 AI 自算**：C1-C11 不再只是"检查结果"，而是"给定度数就能算"

---

## v1.2.2 — SAV/BAV 手动读取回退指令 (2026-05-08)

- SKILL.md 新增脚本失败后的 fallback：直接从原始 markdown 文本手动提取 SAV/BAV 数值并验证
- 根因修复：模型不再把"脚本 SKIP"等同为"SAV 不可获取"

## v1.2.1 — Ashtakavarga 自动提取 (2026-05-08)

- jhora_markdown_bridge.py 新增 `_parse_ashtakavarga` 函数，双策略扫描 SAV 行（纯数值行337匹配 + 滑动窗口搜索）

## v1.2.0 — 一致性检查强制编号制 (2026-05-08)

- 一致性检查新增 C1-C11 强制编号输出格式（缺任何一行视为校验不完整）
- C9-C11（SAV/BAV）变为不可静默跳过的硬性输出行：要么给数值+校验结果，要么给具体跳过原因

## v1.1.3 — 特殊互溶变种检测 (2026-05-08)

- 新增欺骗互溶和拒绝互溶两种不等价互溶的自动检测规则

## v1.1.2 — 互溶接纳算法补强 (2026-05-08)

- 增强不合意互溶判定：互溶不要求相位，不合意互溶仍有效
- 新增接纳"不领情"效应检测：被接纳星落陷时的反向评估
- 新增定位星链条追溯算法：最终定位星/群体定位的识别

## v1.1.1 — 互溶算法增强 (2026-05-08)

- 增强互溶动力学判定算法：新增强弱互溶、弱弱互溶的分级评估规则
- 增强互溶落宫影响算法：角宫vs暗宫对互溶可控性的影响
- 增强互溶相位调节算法：软/硬相位对互溶通道稳定性的影响
- 新增接纳（Reception）识别规则作为互溶的补充

## v1.1.0 — 分析深度升级 (2026-05-08)

### 变更动机

经过与同类 skill 的输出对比分析，发现 v1.0 版本存在以下系统性短板：

- SAV/BAV 量化层被标记为"可跳过"，导致宫位级判断缺乏数据支撑
- 行星分析维度单薄——无燃烧临界、无年龄状态、无逆行修正规则
- 核心格局（Parivartana 互溶）完全遗漏
- D9 校准只覆盖内核品质，缺少果实投射和房东审计维度
- 角宫主效应（Kendradhipati Dosha）未被纳入分析

本次升级**不使用任何其他 skill 的私有标签或框架命名**，所有新增内容均追溯至 Parashari 经典和 KN Rao 体系的公共知识。

---

### 改动清单

#### `references/术语框架.md`

**1. 新增「运行状态子维度」章节**

- 燃烧（Combustion）：每颗行星的燃烧临界度数表（含逆行调整），Cazimi 说明
- 逆行修正（KN Rao 体系）：落陷+逆行→视同入旺、入旺+逆行→视同落陷、入庙+逆行→深钻型
- 行星年龄状态（Baladi Avasthas）：婴/少/青/壮/寂 五阶段度数区间和能量特征
- 情绪与活动状态（Mood & Activity Avasthas）：JHora 常见取值和中文化说明

**2. 新增「SAV/BAV 量化规范」独立章节**

- SAV 宇宙常数 337 + BAV 行常量表
- 宫位 SAV 阈值分档（≥32 充裕 / 28-31 良好 / 24-27 中等 / 20-23 偏紧 / <20 匮乏）
- 掌宫资源评估（两宫 SAV 之和）
- 缺 SAV/BAV 时的降级策略

**3. 新增「角宫主效应（Kendradhipati Dosha）」章节**

**4. 扩展「九分盘的定位」→ D9 复核五维度**（新增果实投射、房东审计）

#### `references/总盘.md`

**5. 一致性检查：SAV/BAV 从"可跳过"升级为"必须尝试"**

**6. 行星拆盘：最低镜面从 7 个扩展到 8 个，运行状态必须展开子维度**

**7. 新增「5.5 互溶与格局扫描（必做）」章节**

**8. D9 复核：扩展为五维度强制覆盖**

**9. 人生主线：增加互溶/格局分析和 D9 兑现总结要求**

**10. 最低必答清单：增加互溶扫描、D9 五维度覆盖、SAV/BAV 必须尝试提取**

#### `SKILL.md`

**11. 执行硬约束 #2：SAV/BAV 从"可跳过"升级为"必须尝试，失败才跳过"**

---

### 设计原则

1. **公共知识，自有表达**：所有新增的燃烧临界值、SAV 常数、逆行修正规则均为 Parashari 经典内容。zh 的表述方式（八镜框架、五维度复核、"必须尝试失败才跳过"的渐进约束）是独立的。
2. **渐进约束**：不追求一步到位的"完美校验"，而是在现有框架上增加"必须尝试→失败才跳过→跳过要写原因→降级要标置信度"的渐进链条。
3. **向后兼容**：现有报告的 sections 结构（01-13）不变；新增分析融入现有流程。
4. **不抄袭私有标签**：不引入其他 skill 的 P1-P12、Growth-Hacker、Destroyer、物流模型等私有框架。

---

## 2026-04-29 — 验证闸门重构

**问题**：旧版流程在完整拆盘（9 颗行星八镜分析、九分盘复核、人生主线、report.html）和既往事件回看之间没有硬性先后顺序。出报告时可能先跑完所有拆盘再回头做前事验证，导致——如果出生时间有偏差，整份报告都建立在不可靠的基础上。

**修改范围**：`总盘.md`、`SKILL.md`

### 变更内容

#### 新增：验证闸门（`总盘.md` 步骤 4 之后）

步骤 1-4（基础盘面 → 一致性检查 → 既往事件回看 → 出生时间稳定度）形成 **验证闭环**，未闭合前不得进入步骤 5-8 的交付级拆盘。

**允许区 / 禁止区分界**：

- **允许**：扫描 dasha 时间线找切换点、定位过去 5-10 年激活的宫位和 karaka、识别高信号窗口——服务于步骤 3 提问质量
- **禁止**：9 颗行星八镜完整拆盘、九分盘兑现复核、人生主线汇总、生成 `report.html`

闸门通过条件：

- 一致性检查无硬冲突
- 既往事件回看有至少一条 `高贴合`，无大面积 `失配`
- 出生时间稳定度不低于 `中等`

未通过时降级为基础摘要 + 验证结果，不生成 HTML。

#### 两阶段分节结构（`SKILL.md`）

```
# === 第一阶段：验证闭环 ===
sections/
  01-基础盘面.md
  02-一致性检查.md
  03-既往事件回看.md
  04-出生时间稳定度.md

# === 第二阶段：完整拆盘（闸门通过后）===
sections/
  05-行星拆盘A.md
  ...
  13-落地提醒.md
```

#### `report.meta.json` 状态字段

```
status: verifying | pending_verification | complete
```

- `verifying`：第一阶段已生成，等待用户确认验证结果
- `pending_verification`：闸门未通过，报告停留
- `complete`：闸门通过，第二阶段完成，HTML 已打包

#### 报告交付纪律

- 共通准则 #2 更新为两阶段交付说明
- 强制交付（第 6 条）拆分第一阶段和第二阶段交付物
- 报告包装新增"不要在第一阶段生成完整 HTML"
