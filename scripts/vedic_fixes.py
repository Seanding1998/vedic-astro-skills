#!/usr/bin/env python3
"""vedic_fixes.py — 对 dashaflow 1.5.x 的封装级兜底修正（不改 site-packages）

本模块只做**后处理**：读 `vedic_native_calculator.calculate_chart()` 组装出来的 payload，
补齐/修正以下 5 类已知问题，并把每处修正的理由写进 `chart["fixes"]` 以便审查追溯。

1. **Raja Yoga 漏判（yoga.py:222-223）**
   dashaflow 从 kendra/trikona 集合里同时减掉 `{1}`，导致 1 宫主（lagna lord）参与的
   Raja Yoga 全部丢失。1 宫既是 kendra 又是 trikona，其宫主与 4/7/10/5/9 宫主合相或
   互视，是经典的 Raja Yoga 组合，必须补回。

2. **Parivartana 分类错（yoga.py:348-353）**
   dashaflow 用 `{h1, h2} <= DUSTHANA_HOUSES`（两星都落凶宫）才判 Dainya，
   于是"11 宫 ↔ 12 宫"这类单边涉凶宫的互溶被错标成 Khala。
   本模块按经典三分类重判：
     任一宫 ∈ {6,8,12} → Dainya；否含 3 宫 → Khala；其余 → Maha。

3. **Pushkara Navamsha 未实现**
   `core-framework.md` §Pushkara 有区间定义但引擎不算。本模块按星座元素给出
   两段滋养区间并输出逐星布尔值。

4. **Dig Bala 口径冲突（shadbala.py:205-209）**
   引擎用线性距离给 Dig Bala 分；`dignity.py:151` 与 `core-framework.md` 用"只在方位强宫
   计满额"的严格口径。本模块同时输出 `sb_linear`（引擎原值，对照用）与 `sb_strict`
   （严格口径重算），并给 `is_strong_strict`。

5. **尊贵枚举不一致 + D9 只认天然敌友（calculator._dignity_in_sign）**
   统一走 `dashaflow.dignity.get_dignity()` 的 Panchadha-Maitri 复合枚举
   （exalted/mooltrikona/own_sign/great_friend/friend/neutral/enemy/great_enemy/debilitated），
   D9 传入 D9 各星落座做复合关系，不再只算天然敌友。

明确**不做**（v4.0 范围外，仅标注口径）：
  - `_kala_bala` 的吉星集合不含月相盈亏/水星转凶
  - `_saptavargaja_bala` 对 D2–D30 只用天然敌友
  这两项通过 `chart["shadbala_caliber"]` 标注并在附录对照，不重算。
"""
from __future__ import annotations

from typing import Any

from dashaflow.constants import DIGBALA_HOUSES, SIGN_LORDS, ZODIAC_SIGNS
from dashaflow.dignity import get_dignity

SEVEN = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
KENDRA = {1, 4, 7, 10}
TRIKONA = {1, 5, 9}
DUSTHANA = {6, 8, 12}

# BPHS 特殊相位（除所有星都有的第 7 宫相位外）
_SPECIAL_ASPECTS = {
    "Mars": {4, 7, 8},
    "Jupiter": {5, 7, 9},
    "Saturn": {3, 7, 10},
}

# Pushkara Navamsha 区间（度，星座内；来源 references/core-framework.md §Pushkara）
_PUSHKARA_BY_ELEMENT = {
    "fire": ((20.0, 23.0 + 20.0 / 60.0), (26.0 + 40.0 / 60.0, 30.0)),
    "earth": ((6.0 + 40.0 / 60.0, 10.0), (13.0 + 20.0 / 60.0, 16.0 + 40.0 / 60.0)),
    "air": ((16.0 + 40.0 / 60.0, 20.0), (23.0 + 20.0 / 60.0, 26.0 + 40.0 / 60.0)),
    "water": ((0.0, 3.0 + 20.0 / 60.0), (6.0 + 40.0 / 60.0, 10.0)),
}
_ELEMENT_BY_INDEX = ("fire", "earth", "air", "water")  # 白羊/金牛/双子/巨蟹 起始，按模 4 循环


def sign_element(sign_idx: int) -> str:
    return _ELEMENT_BY_INDEX[sign_idx % 4]


def pushkara_navamsha(longitude: float) -> dict[str, Any]:
    """判断黄经是否落在 Pushkara Navamsha 滋养区段内。"""
    lon = float(longitude) % 360.0
    sign_idx = int(lon // 30.0) % 12
    deg = lon % 30.0
    element = sign_element(sign_idx)
    for seg_idx, (lo, hi) in enumerate(_PUSHKARA_BY_ELEMENT[element]):
        if lo <= deg < hi or (hi == 30.0 and deg >= lo):
            return {
                "is_pushkara": True,
                "segment": seg_idx + 1,
                "range": [round(lo, 4), round(hi, 4)],
                "element": element,
                "sign": ZODIAC_SIGNS[sign_idx],
                "degree_in_sign": round(deg, 4),
            }
    return {
        "is_pushkara": False,
        "segment": None,
        "range": None,
        "element": element,
        "sign": ZODIAC_SIGNS[sign_idx],
        "degree_in_sign": round(deg, 4),
    }


def aspects_sign(planet: str, from_idx: int, to_idx: int) -> bool:
    """BPHS 相位：所有星照第 7 宫；火照 4/7/8，木照 5/7/9，土照 3/7/10。"""
    dist = (int(to_idx) - int(from_idx)) % 12 + 1
    targets = _SPECIAL_ASPECTS.get(planet, {7})
    return dist in targets


def dignity_in_sign(
    planet: str,
    sign: str,
    degree_in_sign: float = 0.0,
    positions: dict[str, int] | None = None,
) -> str:
    """统一尊贵枚举。positions 给出时按 Panchadha-Maitri 复合关系判。"""
    if sign not in ZODIAC_SIGNS:
        return "neutral"
    return get_dignity(planet, sign, float(degree_in_sign) or 0.0, positions)


def _d9_positions(planets: dict[str, dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for name, data in planets.items():
        sign = data.get("d9_sign") or data.get("navamsha_sign")
        if sign in ZODIAC_SIGNS:
            out[name] = ZODIAC_SIGNS.index(sign)
    return out


# ---------------------------------------------------------------- Raj Yoga by 1L

def lagna_lord_raja_yogas(planets: dict[str, dict[str, Any]], lagna_sign: str) -> list[dict[str, Any]]:
    """补回 1 宫主（lagna lord）与 kendra/trikona 宫主形成的 Raja Yoga。"""
    lag_lord = SIGN_LORDS.get(lagna_sign)
    if not lag_lord or lag_lord not in planets:
        return []
    lag = planets[lag_lord]
    if "sign_idx" not in lag:
        return []

    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for other_house in sorted((KENDRA | TRIKONA) - {1}):
        sign_idx = (ZODIAC_SIGNS.index(lagna_sign) + other_house - 1) % 12
        other_lord = SIGN_LORDS[ZODIAC_SIGNS[sign_idx]]
        if other_lord == lag_lord or other_lord not in planets:
            continue
        other = planets[other_lord]
        if "sign_idx" not in other:
            continue
        pair = tuple(sorted((lag_lord, other_lord)))
        if pair in seen:
            continue
        same_sign = lag["sign"] == other["sign"]
        by_aspect = (
            aspects_sign(lag_lord, int(lag["sign_idx"]), int(other["sign_idx"]))
            or aspects_sign(other_lord, int(other["sign_idx"]), int(lag["sign_idx"]))
        )
        if not (same_sign or by_aspect):
            continue
        seen.add(pair)
        if same_sign:
            name = "Raj Yoga (1L–kendra/trikona)"
            desc = (
                f"Lagna lord {lag_lord} conjoins {other_lord} "
                f"(lord of house {other_house}) in {lag['sign']} — 1L Raja Yoga."
            )
        else:
            name = "Raj Yoga (1L by aspect)"
            desc = (
                f"Lagna lord {lag_lord} and {other_lord} "
                f"(lord of house {other_house}) are in mutual sambandha by aspect."
            )
        results.append({
            "name": name,
            "formed_by": list(pair),
            "description": desc,
            "source": "vedic_fixes.lagna_lord_raja_yogas (dashaflow yoga.py 剔除 {1} 的兜底)",
        })
    return results


# ---------------------------------------------------------------- Parivartana

def classify_parivartana(house_a: int, house_b: int) -> tuple[str, str]:
    """经典三分类：Dainya（涉 6/8/12）/ Khala（涉 3）/ Maha（其余）。"""
    houses = {int(house_a), int(house_b)}
    if houses & DUSTHANA:
        hit = "/".join(str(h) for h in sorted(houses & DUSTHANA))
        return "Dainya", f"涉凶宫 {hit}（6/8/12 任一参与即 Dainya）"
    if 3 in houses:
        return "Khala", "涉第 3 宫（努力/竞争位）"
    return "Maha", "两侧皆非 3/6/8/12，纯吉位交换"


def parivartana_yogas(planets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for name in SEVEN:
        data = planets.get(name)
        if not data:
            continue
        sign = data.get("sign")
        if sign not in ZODIAC_SIGNS:
            continue
        lord = SIGN_LORDS[sign]
        if not lord or lord == name:
            continue
        other = planets.get(lord)
        if not other or other.get("sign") not in ZODIAC_SIGNS:
            continue
        if SIGN_LORDS[other["sign"]] != name:
            continue
        pair = tuple(sorted((name, lord)))
        if pair in seen:
            continue
        seen.add(pair)
        ptype, reason = classify_parivartana(int(data["house"]), int(other["house"]))
        results.append({
            "name": f"Parivartana Yoga ({ptype})",
            "formed_by": list(pair),
            "description": (
                f"{name} in {sign} (house {data['house']}) and {lord} in {other['sign']} "
                f"(house {other['house']}) — mutual sign exchange, {ptype}. {reason}"
            ),
            "exchange_type": ptype,
            "exchange_reason": reason,
            "source": "vedic_fixes.parivartana_yogas (dashaflow <= DUSTHANA_HOUSES 口径兜底)",
        })
    return results


# ---------------------------------------------------------------- Shadbala 双口径

def shadbala_variants(chart: dict[str, Any]) -> dict[str, Any]:
    """在引擎输出的每个行星 Shadbala 块上补 sb_linear / sb_strict / is_strong_strict。"""
    sb = chart.get("shadbala") or {}
    planets = chart.get("planets") or {}
    rows: dict[str, Any] = {}
    for name in SEVEN:
        block = sb.get(name)
        if not isinstance(block, dict):
            continue
        house = planets.get(name, {}).get("house")
        ideal = DIGBALA_HOUSES.get(name)
        in_dig_house = house is not None and ideal is not None and int(house) == int(ideal)
        dig = float(block.get("dig_bala") or 0.0)
        total = float(block.get("total_shashtiamshas") or 0.0)
        required = float(block.get("required_rupas") or 1.0) or 1.0
        strict_ss = total - (0.0 if in_dig_house else dig)
        strict_ratio = (strict_ss / 60.0) / required
        block["sb_linear"] = round(float(block.get("strength_ratio") or 0.0), 4)
        block["sb_strict"] = round(strict_ratio, 4)
        block["is_strong_strict"] = bool(strict_ratio >= 1.0)
        block["dig_bala_in_house"] = bool(in_dig_house)
        block["dig_bala_ideal_house"] = int(ideal) if ideal is not None else None
        block["dig_bala_strict_ss"] = round(strict_ss, 2)
        rows[name] = {
            "sb_linear": block["sb_linear"],
            "sb_strict": block["sb_strict"],
            "is_strong_strict": block["is_strong_strict"],
            "dig_bala_in_house": block["dig_bala_in_house"],
            "dig_bala_linear_ss": round(dig, 2),
            "dig_bala_strict_ss": block["dig_bala_strict_ss"],
            "required_rupas": round(required, 4),
        }

    return {
        "dig_bala": "strict-house-only",
        "dig_bala_note": (
            "以 references/core-framework.md §Dig Bala 为准：仅当行星落在其方位强宫"
            "（日/火 10 宫、木/水 1 宫、土 7 宫、月/金 4 宫）时计满额；"
            "引擎的线性距离值只作附录 D 对照（sb_linear）。"
        ),
        "sb_strict_formula": "(total_shashtiamshas - dig_bala) / 60 / required_rupas（未落方位强宫时）",
        "is_strong_threshold": "sb_strict >= 1.0",
        "kala_bala": (
            "dashaflow 简化口径：吉凶集合固定为 Jupiter/Venus/Mercury/Moon，"
            "不含月相盈亏与水星转凶；且省略 Hora/Masa/Varsha/Yuddha 四个分量。"
            "v4.0 只标注口径，不重算。"
        ),
        "saptavargaja_bala": (
            "dashaflow 对 D1 用 Panchadha-Maitri 复合尊贵，对 D2–D30 分盘只用天然敌友。"
            "v4.0 只标注口径，不重算。"
        ),
        "rows": rows,
    }


# ---------------------------------------------------------------- 主入口

def apply_fixes(chart: dict[str, Any]) -> dict[str, Any]:
    """就地修正 payload，并在 chart['fixes'] 记录生效项。"""
    planets = chart.get("planets") or {}
    lagna = chart.get("lagna") or {}
    applied: list[str] = []

    # 1. Pushkara Navamsha
    push: dict[str, Any] = {}
    for name in SEVEN + ["Rahu", "Ketu"]:
        data = planets.get(name)
        if data and "longitude" in data:
            push[name] = pushkara_navamsha(data["longitude"])
            data["pushkara_navamsha"] = push[name]["is_pushkara"]
    if lagna.get("longitude") is not None:
        push["Lagna"] = pushkara_navamsha(lagna["longitude"])
        lagna["pushkara_navamsha"] = push["Lagna"]["is_pushkara"]
    chart["pushkara"] = push
    applied.append("pushkara_navamsha")

    # 2. Raj Yoga：补 1 宫主
    yogas = list(chart.get("yogas") or [])
    extra_raja = lagna_lord_raja_yogas(planets, lagna.get("sign", ""))
    if extra_raja:
        yogas.extend(extra_raja)
        applied.append("lagna_lord_raja_yoga")

    # 3. Parivartana：重判分类
    kept = [y for y in yogas if not str(y.get("name", "")).startswith("Parivartana Yoga")]
    reworked = parivartana_yogas(planets)
    if reworked:
        yogas = kept + reworked
        applied.append("parivartana_reclass")
    elif kept != yogas:
        yogas = kept
        applied.append("parivartana_dropped")
    chart["yogas"] = yogas

    # 4. Shadbala 双口径
    if chart.get("shadbala"):
        chart["shadbala_caliber"] = shadbala_variants(chart)
        applied.append("shadbala_dual_caliber")

    # 5. D9 复合尊贵
    d9_pos = _d9_positions(planets)
    for name, data in planets.items():
        sign = data.get("d9_sign")
        if sign in ZODIAC_SIGNS:
            deg = float(data.get("d9_degree", data.get("degree", 0.0)) or 0.0)
            data["d9_dignity"] = dignity_in_sign(name, sign, deg, d9_pos)
    applied.append("d9_compound_dignity")

    chart["fixes"] = {
        "applied": applied,
        "module": "scripts/vedic_fixes.py",
        "engine": "dashaflow (site-packages 未修改)",
        "notes": [
            "Raja Yoga：补回 1 宫主参与的 kendra/trikona 组合（yoga.py 剔除 {1} 的兜底）。",
            "Parivartana：Dainya=任一宫涉 6/8/12；Khala=涉 3 宫；Maha=其余。",
            "Pushkara Navamsha：按 core-framework §Pushkara 的星座元素区间判定。",
            "Shadbala：sb_strict 用严格方位强宫口径，sb_linear 保留引擎线性值作对照。",
            "D9 尊贵：改用 Panchadha-Maitri 复合关系，与 D1 枚举统一。",
        ],
    }
    return chart
