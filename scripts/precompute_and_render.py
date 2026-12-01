#!/usr/bin/env python3
"""precompute_and_render.py — v4 通用预计算与报告渲染（零单盘硬编码）

取代 v3 的 `build_figures.py`（经度字典反查 + 约 40 个硬编码派生常数）与
`make_deliverable.py`（删空 meta 数值躲 mismatch、切节漏「五、初步方向」与「附录 D」）。

两条子命令：

  figures  --chart JSON --out WORK [--scan-narrow JSON] [--scan-wide JSON]
            [--no-numeric] [--query-date D]
      按 `planets[name]` 键名动态计算，输出：
        - figures.json：每个数值带 value/unit/model_id/script_sha，另有
          transitions（换座刻）+ samples（宽窗采样）+ checks（C1–C11 机检）
        - caliber.json：口径声明 + input_fingerprint（输入参数 SHA）
        - RUNLOG.md：不存在时写入首条 RUN 记录
      全部派生量都是**公式生成**：燃烧阈值查 dashaflow.constants.COMBUSTION_ORBS、
      Dasha 漂移率与月亮燃烧余量用 ±1 分钟数值微分、均时差 EoT 由 Swiss Ephemeris
      的太阳赤经现算、四支时标各自重新排盘取上升。

  render   --chart JSON --figures JSON --slots SLOTS.json --deliver DIR
            [--report-name NAME] [--status STATUS]
      脚本直接渲染全部数据表（基础落点表、C1–C11、附录 A–D），AI 只提供白话槽位；
      自动拼装完整报告并**完整切分全部章节**（含「四、初步方向」与「附录 D」）到
      sections/*.md，同时写出含真实数值与时间戳的 report.meta.json。
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from dashaflow.constants import (  # noqa: E402
    COMBUSTION_ORBS,
    DASHA_SEQUENCE,
    DIGBALA_HOUSES,
    SIGN_LORDS,
    ZODIAC_SIGNS,
)

from vedic_native_calculator import (  # noqa: E402
    SIGNS,
    PLANET_ORDER,
    nakshatra_for,
    _navamsha_sign_idx,
)

SEVEN = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
SIGN_ABBR = ["Ar", "Ta", "Ge", "Cn", "Le", "Vi", "Li", "Sc", "Sg", "Cp", "Aq", "Pi"]
SIGN_ZH = ["白羊", "金牛", "双子", "巨蟹", "狮子", "处女", "天秤", "天蝎", "射手", "摩羯", "水瓶", "双鱼"]
PLANET_ZH = {
    "Lagna": "上升", "Sun": "日", "Moon": "月", "Mars": "火", "Mercury": "水",
    "Jupiter": "木", "Venus": "金", "Saturn": "土", "Rahu": "罗喉", "Ketu": "计都",
}
COMBUSTIBLE = ["Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]

# 分盘边界公式常量（由公式给出，不是单盘常数）
SEG_3D20 = 30.0 / 9.0
DIV_2333 = 23 + 20 / 60
DIV_2640 = 26 + 40 / 60


# ---------------------------------------------------------------- helpers

def sha16(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return "n/a"


def script_shas() -> dict[str, str]:
    names = ["vedic_native_calculator.py", "time_scan.py", "dasha_query.py",
             "vedic_fixes.py", "delivery_check.py", "precompute_and_render.py",
             "chart_sanity_check.py", "location_resolver.py"]
    return {name.replace(".py", ""): sha16(SCRIPTS / name) for name in names}


def model_id(chart: dict[str, Any]) -> str:
    md = chart.get("metadata") or {}
    parts = [
        f"dashaflow-{md.get('dashaflow_version') or 'unknown'}",
        str(md.get("ayanamsa_mode") or md.get("ayanamsha_mode") or "unknown"),
        str(md.get("node_mode") or "unknown").replace(" ", ""),
        str(md.get("ephemeris_accuracy") or "unknown").replace(" ", "-"),
    ]
    return "|".join(parts)


def collect_identity(chart: dict[str, Any]) -> dict[str, Any]:
    md = chart.get("metadata") or {}
    return {
        "date": str(md.get("birth_date") or ""),
        "time": str(md.get("birth_time") or ""),
        "lat": round(float(md.get("lat") or 0.0), 6),
        "lon": round(float(md.get("lon") or 0.0), 6),
        "tz": str(md.get("timezone") or md.get("timezone_label") or "").upper().replace(" ", ""),
        "ayanamsa": str(md.get("ayanamsa_mode") or md.get("ayanamsha_mode") or "").upper().replace(" ", ""),
        "node": str(md.get("node_mode") or "").upper().replace(" ", ""),
    }


def input_fingerprint(identity: dict[str, Any]) -> str:
    blob = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def angular_distance(a: float, b: float) -> float:
    d = abs((float(a) - float(b)) % 360.0)
    return 360.0 - d if d > 180.0 else d


def degree_label(degree: float) -> str:
    deg_mod = float(degree) % 30.0
    whole = int(deg_mod)
    minutes = int(round((deg_mod - whole) * 60.0))
    if minutes == 60:
        if whole >= 29:
            minutes = 59
        else:
            whole += 1
            minutes = 0
    return f"{whole:02d}deg{minutes:02d}'"


def md_table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out.extend("| " + " | ".join("" if cell is None else str(cell) for cell in row) + " |" for row in rows)
    return out


# ---------------------------------------------------------------- EoT & 四支时标

def equation_of_time_minutes(epoch_utc: datetime.datetime, ephe_path: str = "") -> tuple[float, str]:
    """均时差（分钟）= 4 × (太阳平黄经 − 太阳视赤经)。用 Ephemeris 现算，失败退回 NOAA 近似。"""
    try:
        import swisseph as swe  # type: ignore

        if ephe_path:
            swe.set_ephe_path(str(ephe_path))
        hour = epoch_utc.hour + epoch_utc.minute / 60.0 + epoch_utc.second / 3600.0
        jd = swe.julday(epoch_utc.year, epoch_utc.month, epoch_utc.day, hour)
        flag = getattr(swe, "FLG_SWIEPH", 2) | getattr(swe, "FLG_EQUATORIAL", 2048)
        try:
            values = swe.calc_ut(jd, swe.SUN, flag)[0]
            ra = float(values[0])
        except Exception:  # noqa: BLE001
            values = swe.calc_ut(jd, swe.SUN, getattr(swe, "FLG_MOSEPH", 4) | 2048)[0]
            ra = float(values[0])
        t = (jd - 2451545.0) / 36525.0
        mean_lon = 280.46646 + 36000.76983 * t + 0.0003032 * t * t
        diff = (mean_lon - ra + 180.0) % 360.0 - 180.0
        return round(4.0 * diff, 3), "swisseph"
    except Exception:  # noqa: BLE001
        n = epoch_utc.timetuple().tm_yday
        b = 2.0 * math.pi * (n - 81) / 364.0
        eot = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
        return round(eot, 3), "noaa-approx"


def cast_lagna_longitude(
    epoch_utc: datetime.datetime,
    lat: float,
    lon: float,
    ayanamsha: str,
    ephe_path: str,
) -> float | None:
    try:
        import dashaflow

        chart = dashaflow.cast_chart(
            dob=epoch_utc.strftime("%Y-%m-%d"),
            time=epoch_utc.strftime("%H:%M:%S"),
            lat=lat,
            lon=lon,
            timezone="UTC",
            ephe_path=ephe_path,
            ayanamsha=ayanamsha,
        )
        lagna = chart["lagna"]
        return round(ZODIAC_SIGNS.index(lagna["sign"]) * 30.0 + float(lagna["degree"]), 4)
    except Exception:  # noqa: BLE001
        return None


def numeric_derivatives(
    chart: dict[str, Any], minutes: float = 1.0
) -> dict[str, Any]:
    """±1 分钟数值微分：给出 Dasha 漂移率（天/分）与月亮燃烧余量（分钟）。

    不使用任何平均速度常数——直接用星历在同一张盘的两个邻点上重算。
    """
    md = chart.get("metadata") or {}
    frame = (chart.get("dasha") or {}).get("frame") or {}
    out: dict[str, Any] = {}
    try:
        birth_utc = datetime.datetime.strptime(frame["birth_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc
        )
    except Exception:  # noqa: BLE001
        return out

    import dashaflow

    from vedic_native_calculator import build_dasha_tree

    lat = float(md.get("lat") or 0.0)
    lon = float(md.get("lon") or 0.0)
    ayan = str(md.get("ayanamsha_key") or "true_citra")
    ephe = str(md.get("ephemeris_path") or "")
    delta = datetime.timedelta(minutes=minutes)

    samples: dict[str, dict[str, Any]] = {}
    for tag, shift in (("minus", -delta), ("plus", delta)):
        try:
            raw = dashaflow.cast_chart(
                dob=(birth_utc + shift).strftime("%Y-%m-%d"),
                time=(birth_utc + shift).strftime("%H:%M:%S"),
                lat=lat, lon=lon, timezone="UTC", ephe_path=ephe, ayanamsha=ayan,
            )
            moon = raw["planets"]["Moon"]
            moon_lon = ZODIAC_SIGNS.index(moon["sign"]) * 30.0 + float(
                moon.get("degree_precise", moon["degree"])
            )
            sun = raw["planets"]["Sun"]
            sun_lon = ZODIAC_SIGNS.index(sun["sign"]) * 30.0 + float(
                sun.get("degree_precise", sun["degree"])
            )
            tree = build_dasha_tree(moon_lon, birth_utc + shift)
            samples[tag] = {
                "moon_lon": moon_lon,
                "sep": angular_distance(moon_lon, sun_lon),
                "first_md_end": tree[0]["end_utc"],
            }
        except Exception:  # noqa: BLE001
            return out

    def _dt(stamp: str) -> datetime.datetime:
        return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")

    span_days = (_dt(samples["plus"]["first_md_end"]) - _dt(samples["minus"]["first_md_end"])).total_seconds() / 86400.0
    drift_per_min = span_days / (2.0 * minutes)
    out["dasha_drift_per_min"] = round(abs(drift_per_min), 4)
    out["dasha_drift_10min"] = round(abs(drift_per_min) * 10.0, 4)
    out["dasha_drift_direction"] = "later_birth_time_extends_balance" if drift_per_min > 0 else "shortens_balance"

    moon_speed = (samples["plus"]["moon_lon"] - samples["minus"]["moon_lon"]) / (2.0 * minutes)
    out["moon_speed_deg_per_min"] = round(moon_speed, 6)

    sep_plus, sep_minus = samples["plus"]["sep"], samples["minus"]["sep"]
    sep_now = angular_distance(
        float(chart["planets"]["Moon"]["longitude"]), float(chart["planets"]["Sun"]["longitude"])
    )
    threshold = _combustion_threshold("Moon", bool(chart["planets"]["Moon"].get("retrograde")))
    gap = threshold - sep_now
    d_sep = (sep_plus - sep_minus) / (2.0 * minutes)
    out["moon_sep_deg"] = round(sep_now, 4)
    out["moon_sep_rate_deg_per_min"] = round(d_sep, 6)
    if d_sep < 0 and gap > 0:
        out["moon_combust_lead_min"] = round(gap / abs(d_sep), 2)
        out["moon_combust_lead_note"] = "按当前分离角速度线性外推；跨星座边界需改用 time_scan"
    elif sep_now <= threshold:
        out["moon_combust_lead_min"] = 0.0
        out["moon_combust_lead_note"] = "已处于燃烧阈值内"
    else:
        out["moon_combust_lead_min"] = None
        out["moon_combust_lead_note"] = "分离角正在增大（不会在短期进入燃烧）"
    return out


def _combustion_threshold(planet: str, retrograde: bool) -> float:
    orb = COMBUSTION_ORBS.get(planet)
    if orb is None:
        return 0.0
    if isinstance(orb, dict):
        return float(orb["retrograde"] if retrograde else orb["direct"])
    return float(orb)


# ---------------------------------------------------------------- checks C1-C11

def build_checks(chart: dict[str, Any]) -> dict[str, Any]:
    planets = chart.get("planets") or {}
    lagna = chart.get("lagna") or {}
    val = chart.get("validation") or {}
    checks: dict[str, Any] = {}

    def put(code: str, name: str, ok: bool | None, note: str) -> None:
        checks[code] = {"name": name, "ok": ok, "note": note}

    # C1 行星完整性
    c1 = val.get("planet_count") or {}
    ok1 = bool(c1.get("ok", len(planets) == 9))
    put("C1", "行星完整性", ok1, f"9 星齐备={ok1}，实得 {len(planets)} 颗")

    # C2 Nakshatra 映射
    bad2 = []
    for name in PLANET_ORDER:
        data = planets.get(name) or {}
        if "longitude" not in data:
            continue
        nak = nakshatra_for(float(data["longitude"]))
        if nak["name"] != data.get("nakshatra") or nak["pada"] != data.get("pada"):
            bad2.append(name)
    put("C2", "Nakshatra 映射", not bad2, "全部一致" if not bad2 else f"不一致：{', '.join(bad2)}")

    # C3 D9 映射（星座内第 n 个九分段公式，不用 pada 号）
    bad3 = []
    for name in PLANET_ORDER:
        data = planets.get(name) or {}
        if "longitude" not in data:
            continue
        d9 = SIGNS[_navamsha_sign_idx(float(data["longitude"]))]
        if d9 != data.get("d9_sign"):
            bad3.append(f"{name}:{data.get('d9_sign')}≠{d9}")
    put("C3", "D9 映射", not bad3, "全部一致" if not bad3 else f"不一致：{', '.join(bad3)}")

    # C4 / C5 日水、日金距角
    sun_lon = float(planets.get("Sun", {}).get("longitude", 0.0))
    for code, target, limit, label in (
        ("C4", "Mercury", 28.0, "日水距角"),
        ("C5", "Venus", 48.0, "日金距角"),
    ):
        sep = angular_distance(float(planets.get(target, {}).get("longitude", 0.0)), sun_lon)
        put(code, label, sep <= limit, f"{sep:.2f}°（上限 {limit:.0f}°）")

    # C6 罗计对冲
    c6 = val.get("rahu_ketu_180") or {}
    sep6 = c6.get("diff")
    if sep6 is None and "Rahu" in planets and "Ketu" in planets:
        sep6 = angular_distance(planets["Rahu"]["longitude"], planets["Ketu"]["longitude"])
    put("C6", "罗计对冲", bool(c6.get("ok", True)), f"差值 {float(sep6 or 0.0):.2f}°（应为 180°）")

    # C7 逆行合法性
    bad7 = []
    for name in ("Sun", "Moon"):
        if planets.get(name, {}).get("retrograde"):
            bad7.append(f"{name}逆行")
    for name in ("Rahu", "Ketu"):
        if name in planets and not planets[name].get("retrograde"):
            bad7.append(f"{name}非逆行")
    put("C7", "逆行合法性", not bad7, "太阳/月亮顺行、罗计逆行" if not bad7 else "; ".join(bad7))

    # C8 Dasha 序列
    tree = (chart.get("dasha") or {}).get("dasha_tree") or []
    bad8 = []
    for idx in range(len(tree) - 1):
        cur, nxt = tree[idx]["lord"], tree[idx + 1]["lord"]
        expect = DASHA_SEQUENCE[(DASHA_SEQUENCE.index(cur) + 1) % 9]
        if nxt != expect:
            bad8.append(f"{cur}->{nxt}≠{expect}")
    put("C8", "Dasha 序列", not bad8, f"{max(len(tree) - 1, 0)} 段全部按标准序列" if not bad8 else "; ".join(bad8))

    # C9 SAV 总和
    c9 = val.get("sav_total") or {}
    put("C9", "SAV 总和=337", bool(c9.get("ok")) if c9 else None,
        f"实得 {c9.get('total', 'n/a')}" if c9 else "SAV 缺失，跳过")

    # C10 / C11 BAV 行常量与列交叉
    rows10 = val.get("bav_row_constants") or {}
    if rows10:
        ok_n = sum(1 for v in rows10.values() if v.get("ok"))
        put("C10", "BAV 行常量", ok_n == len(rows10), f"{ok_n}/{len(rows10)} 行匹配")
    else:
        put("C10", "BAV 行常量", None, "BAV 缺失，跳过")
    cols11 = val.get("bav_to_sav_columns") or {}
    if cols11:
        ok_n = sum(1 for v in cols11.values() if v.get("ok"))
        put("C11", "BAV 列→SAV", ok_n == len(cols11), f"{ok_n}/{len(cols11)} 宫匹配")
    else:
        put("C11", "BAV 列→SAV", None, "SAV/BAV 缺失，跳过")

    passed = sum(1 for v in checks.values() if v["ok"] is True)
    total = len(checks)
    grade = "🔴极高" if passed == total else ("🟡高" if all(checks[c]["ok"] is not False for c in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8")) else "🟠中")
    checks["_summary"] = {"passed": passed, "total": total, "grade": grade}
    return checks


# ---------------------------------------------------------------- figures

def load_scan(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def build_figures(chart: dict[str, Any], scans: list[dict[str, Any]], *,
                  numeric: bool = True) -> dict[str, Any]:
    shas = script_shas()
    model = model_id(chart)
    md = chart.get("metadata") or {}
    figs: dict[str, dict[str, Any]] = {}
    transitions: list[dict[str, Any]] = []
    samples: dict[str, list[dict[str, Any]]] = {}

    def put(key: str, value: Any, unit: str, src: str = "vedic_native_calculator") -> None:
        if value is None:
            return
        try:
            numeric_value = round(float(value), 4)
        except (TypeError, ValueError):
            return
        figs[key] = {
            "value": numeric_value,
            "unit": unit,
            "model_id": model,
            "script_sha": shas.get(src, "n/a"),
            "source": src,
        }

    # ---- 上升与九星（按键名，不做经度反查）
    lagna = chart.get("lagna") or {}
    put("lagna_deg", lagna.get("degree"), "deg")
    put("lagna_lon", lagna.get("longitude"), "deg")
    for name in PLANET_ORDER:
        data = chart["planets"].get(name) or {}
        put(f"{name.lower()}_deg", data.get("degree"), "deg")
        put(f"{name.lower()}_lon", data.get("longitude"), "deg")
        put(f"{name.lower()}_house", data.get("house"), "house")

    # ---- SAV
    sav_by_house = chart.get("sav_by_house") or {}
    sav_values: list[tuple[int, float]] = []
    for house in range(1, 13):
        entry = sav_by_house.get(house) or sav_by_house.get(str(house)) or {}
        if entry.get("value") is None:
            continue
        put(f"sav_h{house}", entry["value"], "bindu")
        sav_values.append((house, float(entry["value"])))
    if sav_values:
        vals = [v for _, v in sav_values]
        put("sav_total", sum(vals), "bindu")
        put("sav_max", max(vals), "bindu")
        put("sav_min", min(vals), "bindu")
        put("sav_house_max", max(sav_values, key=lambda x: x[1])[0], "house")
        put("sav_house_min", min(sav_values, key=lambda x: x[1])[0], "house")

    # ---- Shadbala 双口径
    sb = chart.get("shadbala") or {}
    for name in SEVEN:
        block = sb.get(name) or {}
        put(f"sb_strict_{name.lower()}", block.get("sb_strict"), "ratio")
        put(f"sb_linear_{name.lower()}", block.get("sb_linear", block.get("strength_ratio")), "ratio")
        put(f"dig_{name.lower()}", block.get("dig_bala"), "shashtiamsha")
        put(f"req_{name.lower()}", block.get("required_rupas"), "rupa")
        put(f"sb_total_{name.lower()}", block.get("total_shashtiamshas"), "shashtiamsha")

    # ---- Vimshopaka
    for name, block in (chart.get("vimshopaka") or {}).items():
        if isinstance(block, dict) and block.get("total_20") is not None:
            put(f"vim_{name.lower()}", block["total_20"], "point")

    # ---- 燃烧阈值与余量（阈值查 ephemeris 常数表，余量用实际距角算）
    sun_lon = float(chart["planets"]["Sun"]["longitude"])
    for name in COMBUSTIBLE:
        data = chart["planets"].get(name) or {}
        if "longitude" not in data:
            continue
        retro = bool(data.get("retrograde"))
        thr = _combustion_threshold(name, retro)
        sep = angular_distance(float(data["longitude"]), sun_lon)
        put(f"combust_thr_{name.lower()}", thr, "deg")
        put(f"combust_sep_{name.lower()}", sep, "deg")
        put(f"combust_margin_{name.lower()}", thr - sep, "deg")
        put(f"combust_margin_arcmin_{name.lower()}", (thr - sep) * 60.0, "arcmin")
        figs[f"combust_is_{name.lower()}"] = {
            "value": 1.0 if sep <= thr else 0.0,
            "unit": "bool",
            "model_id": model,
            "script_sha": shas.get("vedic_native_calculator", "n/a"),
            "source": "vedic_native_calculator",
            "label": f"{name} 处于燃烧阈值内" if sep <= thr else f"{name} 未燃烧",
        }

    # ---- 稳定度（±N 分钟窗口与上升偏移）
    sens = chart.get("sensitivity") or {}
    put("stability_window_min", sens.get("window_minutes"), "min", "vedic_native_calculator")
    put("lagna_shift_deg", sens.get("lagna_shift_deg"), "deg", "vedic_native_calculator")

    # ---- 分盘边界公式常量
    put("seg_3d20", SEG_3D20, "deg")
    put("div_2333", DIV_2333, "deg")
    put("div_2400", 24.0, "deg")
    put("div_2640", DIV_2640, "deg")
    put("div_2700", 27.0, "deg")

    # ---- 四支时标（各自重新排盘取上升）
    frame = (chart.get("dasha") or {}).get("frame") or {}
    birth_utc_str = frame.get("birth_utc") or md.get("birth_utc")
    lat = float(md.get("lat") or 0.0)
    lon = float(md.get("lon") or 0.0)
    ayan = str(md.get("ayanamsha_key") or "true_citra")
    ephe = str(md.get("ephemeris_path") or "")
    if birth_utc_str:
        try:
            birth_utc = datetime.datetime.strptime(birth_utc_str, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc
            )
            eot_min, eot_src = equation_of_time_minutes(birth_utc, ephe)
            put("eot_min", eot_min, "min", "precompute_and_render")
            figs["eot_min"]["source_detail"] = eot_src

            offset_seconds = 0
            try:
                offset_seconds = int(
                    datetime.datetime.strptime(frame.get("birth_local") or "", "%Y-%m-%dT%H:%M:%S").replace(
                        tzinfo=datetime.timezone.utc
                    ).timestamp()
                    - birth_utc.timestamp()
                )
            except Exception:  # noqa: BLE001
                offset_seconds = 0
            std_meridian = offset_seconds / 3600.0 * 15.0
            lon_corr = (lon - std_meridian) * 4.0
            put("lon_correction_min", lon_corr, "min", "precompute_and_render")
            put("std_meridian_deg", std_meridian, "deg", "precompute_and_render")

            wall = birth_utc + datetime.timedelta(seconds=offset_seconds)
            put("scale_offset_standard_min", offset_seconds / 60.0, "min", "precompute_and_render")
            lmt_offset = lon / 15.0 * 3600.0
            tst_offset = lmt_offset + eot_min * 60.0
            put("scale_offset_lmt_min", lmt_offset / 60.0, "min", "precompute_and_render")
            put("scale_offset_tst_min", tst_offset / 60.0, "min", "precompute_and_render")

            put("lagna_std_deg", lagna.get("longitude"), "deg")
            for tag, shift_seconds in (("lmt", lmt_offset), ("tst", tst_offset)):
                instant = wall - datetime.timedelta(seconds=shift_seconds)
                value = cast_lagna_longitude(instant, lat, lon, ayan, ephe)
                if value is not None:
                    put(f"lagna_{tag}_deg", value, "deg", "precompute_and_render")
                    figs[f"lagna_{tag}_deg"]["instant_utc"] = instant.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:  # noqa: BLE001
            pass

    # ---- 数值微分（Dasha 漂移 / 月亮燃烧余量）
    if numeric:
        for key, value in numeric_derivatives(chart).items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                unit = "day" if key.startswith("dasha_drift") else (
                    "min" if key.endswith("_min") else ("deg" if "deg" in key else "num"))
                put(key, value, unit, "precompute_and_render")
            else:
                figs[key] = {
                    "value": value, "unit": "note", "model_id": model,
                    "script_sha": shas.get("precompute_and_render", "n/a"),
                    "source": "precompute_and_render",
                }

    # ---- time_scan 换座临界与宽窗采样
    seen_transitions: dict[tuple, dict[str, Any]] = {}
    for scan in scans:
        meta = scan.get("metadata") or {}
        center = str(meta.get("center_local_time") or "")
        window = meta.get("window_minutes")
        step = meta.get("step_minutes")
        tag = f"w{window}" if window else "scan"
        put(f"scan_window_{tag}", window, "min", "time_scan")
        put(f"scan_step_{tag}", step, "min", "time_scan")
        try:
            center_dt = datetime.datetime.strptime(center, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            center_dt = None
        for tr in scan.get("transitions") or []:
            at = str(tr.get("exact_local_time") or "")
            offset_min = None
            if center_dt:
                try:
                    at_dt = datetime.datetime.strptime(at, "%Y-%m-%d %H:%M:%S")
                    offset_min = round((at_dt - center_dt).total_seconds() / 60.0, 2)
                except ValueError:
                    offset_min = None
            key = (tr.get("varga"), tr.get("from"), tr.get("to"), at)
            if key in seen_transitions:
                seen_transitions[key]["windows"].append(window)
                continue
            item = {
                "panel": tr.get("varga"),
                "from": tr.get("from"),
                "to": tr.get("to"),
                "at": at,
                "offset_min": offset_min,
                "window": window,
                "windows": [window],
                "source": tag,
            }
            seen_transitions[key] = item
            transitions.append(item)
            if offset_min is not None:
                put(f"t_{tag}_{tr.get('varga')}_{tr.get('to')}", abs(offset_min), "min", "time_scan")
        for row in scan.get("samples") or []:
            if "error" in row:
                continue
            key = f"{int(row['offset_min']):+d}"
            samples.setdefault(key, []).append({
                "window": window,
                "at": row.get("local_time"),
                "d1": row.get("d1"),
                "d1_deg": row.get("d1_deg"),
                "d9": row.get("d9"),
                "d10": row.get("d10"),
                "moon_nak": row.get("moon_nak"),
            })
            put(f"s{key}_{tag}_d1deg", row.get("d1_deg"), "deg", "time_scan")

    return {
        "meta": {
            "model_id": model,
            "script_sha": shas,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "identity": collect_identity(chart),
            "input_fingerprint": input_fingerprint(collect_identity(chart)),
            "scans_used": [str((s.get("metadata") or {}).get("window_minutes")) for s in scans],
        },
        "figures": figs,
        "transitions": transitions,
        "samples": samples,
        "checks": build_checks(chart),
        "dasha_mahadasha": (chart.get("dasha") or {}).get("mahadasha") or [],
        "dasha_current": (chart.get("dasha") or {}).get("current") or {},
    }


# ---------------------------------------------------------------- caliber & RUNLOG

def build_caliber(chart: dict[str, Any], figs: dict[str, Any]) -> dict[str, Any]:
    md = chart.get("metadata") or {}
    identity = collect_identity(chart)
    frame = (chart.get("dasha") or {}).get("frame") or {}
    return {
        "lat": round(float(md.get("lat") or 0.0), 7),
        "lon": round(float(md.get("lon") or 0.0), 7),
        "tz": str(md.get("timezone") or md.get("timezone_label") or ""),
        "ayanamsa": str(md.get("ayanamsa_mode") or md.get("ayanamsha_mode") or ""),
        "node": str(md.get("node_mode") or ""),
        "dig_bala": "strict-house-only",
        "dig_bala_note": (
            "以 references/core-framework.md §Dig Bala 为准：仅当行星落在方位强宫"
            "（日/火 10 宫、木/水 1 宫、土 7 宫、月/金 4 宫）时计满额；"
            "引擎线性值只作附录 D 对照（sb_linear）。"
        ),
        "ephemeris": str(md.get("ephemeris_accuracy") or "unknown"),
        "ephemeris_path": str(md.get("ephemeris_path") or ""),
        "ephemeris_source": str(md.get("ephemeris_source") or ""),
        "dasha_frame": str(md.get("dasha_frame") or frame.get("epoch") or "physical_utc"),
        "dasha_frame_detail": {
            "birth_utc": frame.get("birth_utc"),
            "birth_local": frame.get("birth_local"),
            "utc_offset_at_birth": frame.get("utc_offset_at_birth"),
            "dst_active": frame.get("dst_active"),
            "display_tz": frame.get("display_tz"),
            "note": (
                "大运锚点=出生物理时刻；日期按出生地时区在该边界时刻的实际偏移渲染，"
                "IANA 与等效固定偏移给出同一组 UTC 边界。"
            ),
        },
        "time_caliber": (
            "记录值为出生地标准时；地方平时与真太阳时四支对照见 figures.lagna_*_deg 与 eot_min"
        ),
        "input_fingerprint": figs["meta"]["input_fingerprint"],
        "identity": identity,
        "scripts": {
            name: figs["meta"]["script_sha"].get(name, "n/a")
            for name in ("vedic_native_calculator", "time_scan", "dasha_query", "vedic_fixes")
        },
    }


def write_runlog(work: Path, calculator_sha: str, label: str = "precompute") -> None:
    path = work / "RUNLOG.md"
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"RUN {calculator_sha} {stamp} {label}\n"
    if not path.is_file():
        path.write_text(
            "# RUNLOG\n\n格式：`RUN <sha> <iso8601> <label>`；`PATCH <file> <sha>` 表示正文补丁。\n\n" + line,
            encoding="utf-8",
        )
    else:
        existing = path.read_text(encoding="utf-8")
        if line.strip() not in existing:
            path.write_text(existing.rstrip("\n") + "\n" + line, encoding="utf-8")


# ---------------------------------------------------------------- render

def _fmt_deg(value: Any) -> str:
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return "—"


def placement_table(chart: dict[str, Any]) -> list[str]:
    lagna = chart["lagna"]
    rows: list[list[Any]] = [[
        "Lagna", f"{lagna['sign']}（{SIGN_ZH[SIGN_ABBR.index(SIGN_ABBR[lagna['sign_idx']])]}）",
        1, lagna["deg_str"], lagna["nakshatra"]["name"], lagna["nakshatra"]["pada"],
        "—", lagna["d9_sign"], lagna.get("d9_dignity", "—"), "—",
    ]]
    for name in PLANET_ORDER:
        data = chart["planets"][name]
        motion = []
        if data.get("retrograde"):
            motion.append("R")
        if data.get("is_combust"):
            motion.append("燃烧")
        rows.append([
            f"{name}（{PLANET_ZH[name]}）", data["sign"], data["house"], data["deg_str"],
            data["nakshatra"], data["pada"], data["dignity"], data["d9_sign"],
            data.get("d9_dignity", "—"), "+".join(motion) if motion else "D",
        ])
    return md_table(
        ["体", "星座", "宫", "度数", "宿", "Pada", "D1 尊贵", "D9", "D9 尊贵", "状态"], rows
    )


def checks_table(figs: dict[str, Any]) -> list[str]:
    checks = figs.get("checks") or {}
    rows: list[list[Any]] = []
    for code in [f"C{i}" for i in range(1, 12)]:
        item = checks.get(code)
        if not item:
            continue
        mark = "✅" if item["ok"] is True else ("⏭️" if item["ok"] is None else "❌")
        rows.append([code, item["name"], mark, item["note"]])
    summary = checks.get("_summary") or {}
    out = md_table(["编号", "项目", "结果", "说明"], rows)
    if summary:
        out.append("")
        out.append(
            f"**校验等级**：{summary.get('grade', '—')}"
            f"（{summary.get('passed', 0)}/{summary.get('total', 0)} 项通过）"
        )
    return out


def shadbala_table(chart: dict[str, Any]) -> list[str]:
    rows: list[list[Any]] = []
    for name in SEVEN:
        block = (chart.get("shadbala") or {}).get(name) or {}
        rows.append([
            name,
            _fmt_deg(block.get("total_shashtiamshas")),
            _fmt_deg(block.get("required_rupas")),
            _fmt_deg(block.get("sb_linear", block.get("strength_ratio"))),
            _fmt_deg(block.get("sb_strict")),
            "达标" if block.get("is_strong_strict") else "未达标",
            f"{block.get('dig_bala_ideal_house')}",
            "是" if block.get("dig_bala_in_house") else "否",
        ])
    return md_table(
        ["行星", "Shashtiamsha", "所需 Rupa", "sb_linear", "sb_strict", "严格判定", "方位强宫", "落在强宫"],
        rows,
    )


def sav_table(chart: dict[str, Any]) -> list[str]:
    sav = chart.get("sav") or {}
    if not sav:
        return ["（SAV 不可用）"]
    lagna_idx = int((chart.get("lagna") or {}).get("sign_idx", 0))
    header = ["宫号", *SIGN_ABBR, "合计"]
    house_row = [str((idx - lagna_idx) % 12 + 1) for idx in range(12)]
    row = [int(sav.get(sign, 0)) for sign in SIGNS]
    return md_table(header, [house_row, [*row, sum(row)]])


def sodhita_sav_table(chart: dict[str, Any]) -> list[str]:
    """净化 SAV（Sodhita）：逐星座合计 7 星的 BAV 净化分。"""
    block = (chart.get("sodhita_ashtakavarga") or {}).get("sodhita_bhinnashtakavarga") or {}
    if not block:
        return ["（净化 SAV 不可用）"]
    rows: list[list[Any]] = []
    totals = {sign: 0 for sign in SIGNS}
    for name in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]:
        row = block.get(name) or {}
        values = [int(row.get(sign, 0)) for sign in SIGNS]
        for sign, value in zip(SIGNS, values):
            totals[sign] += value
        rows.append([name, *values, sum(values)])
    lagna_idx = int((chart.get("lagna") or {}).get("sign_idx", 0))
    rows.append(["宫号", *[(idx - lagna_idx) % 12 + 1 for idx in range(12)], ""])
    rows.append(["合计", *[totals[sign] for sign in SIGNS], sum(totals.values())])
    return md_table(["行星", *SIGN_ABBR, "行合计"], rows)


def ishta_kashta_table(chart: dict[str, Any]) -> list[str]:
    """Ishta / Kashta：得失轴，与 Shadbala 强弱轴不同源。"""
    sb = chart.get("shadbala") or {}
    rows: list[list[Any]] = []
    for name in SEVEN:
        block = sb.get(name) or {}
        ishta = block.get("ishta_phala")
        kashta = block.get("kashta_phala")
        if ishta is None and kashta is None:
            continue
        net = (float(ishta or 0.0) - float(kashta or 0.0))
        rows.append([name, _fmt_deg(ishta), _fmt_deg(kashta), f"{net:+.2f}",
                     "净得" if net > 0 else ("净损" if net < 0 else "持平"),
                     _fmt_deg(block.get("sb_strict"))])
    if not rows:
        return ["（Ishta/Kashta 不可用）"]
    return md_table(["行星", "Ishta", "Kashta", "净值", "方向", "sb_strict（强弱轴，对照）"], rows)


def yoga_status_table(chart: dict[str, Any]) -> list[str]:
    """已成立格局与特殊状态（含被否证项），避免选择性摘取。"""
    rows: list[list[Any]] = []
    for yoga in chart.get("yogas") or []:
        rows.append(["格局", yoga.get("name"), ", ".join(yoga.get("formed_by") or []),
                     str(yoga.get("description") or "")[:60]])
    sarpa = chart.get("kaal_sarpa") or {}
    if sarpa:
        rows.append(["特殊状态", "Kaal Sarpa", f"{sarpa.get('rahu_sign')}–{sarpa.get('ketu_sign')}",
                     f"present={sarpa.get('present')}｜{sarpa.get('type')}"])
    yuddha = chart.get("graha_yuddha")
    if yuddha:
        rows.append(["特殊状态", "Graha Yuddha", "—", str(yuddha)[:60]])
    for g in chart.get("gandanta") or []:
        rows.append(["特殊状态", f"Gandanta（{g.get('planet')}）",
                     f"{g.get('sign')} {g.get('degree')}°",
                     f"{g.get('junction')}｜{g.get('position')}"])
    if not rows:
        return ["（无已成立格局）"]
    return md_table(["类别", "名称", "涉及", "说明"], rows)


def bav_table(chart: dict[str, Any]) -> list[str]:
    bav = chart.get("bav") or {}
    if not bav:
        return ["（BAV 不可用）"]
    rows: list[list[Any]] = []
    for name in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]:
        row = bav.get(name) or {}
        values = [int(row.get(sign, 0)) for sign in SIGNS]
        rows.append([name, *values, sum(values)])
    return md_table(["行星", *SIGN_ABBR, "行合计"], rows)


def pushkara_table(chart: dict[str, Any]) -> list[str]:
    push = chart.get("pushkara") or {}
    if not push:
        return ["（Pushkara 不可用）"]
    rows: list[list[Any]] = []
    for name in ["Lagna", *PLANET_ORDER]:
        item = push.get(name)
        if not item:
            continue
        rows.append([
            name, item.get("sign"), _fmt_deg(item.get("degree_in_sign")), item.get("element"),
            "✅" if item.get("is_pushkara") else "—",
            item.get("segment") or "—",
        ])
    return md_table(["体", "星座", "星座内度数", "元素", "Pushkara Navamsha", "区段"], rows)


def combustion_table(figs: dict[str, Any]) -> list[str]:
    figs_map = figs.get("figures") or {}
    rows: list[list[Any]] = []
    for name in COMBUSTIBLE:
        key = name.lower()
        thr = figs_map.get(f"combust_thr_{key}", {}).get("value")
        sep = figs_map.get(f"combust_sep_{key}", {}).get("value")
        margin = figs_map.get(f"combust_margin_{key}", {}).get("value")
        arcmin = figs_map.get(f"combust_margin_arcmin_{key}", {}).get("value")
        if sep is None:
            continue
        state = "燃烧" if (thr is not None and sep <= thr) else "未燃烧"
        rows.append([name, _fmt_deg(sep), _fmt_deg(thr), _fmt_deg(margin), _fmt_deg(arcmin), state])
    if not rows:
        return ["（燃烧数据不可用）"]
    return md_table(["行星", "与日距角", "阈值", "余量(度)", "余量(角分)", "状态"], rows)


def transitions_table(figs: dict[str, Any], only_min_window: bool = False) -> list[str]:
    transitions = figs.get("transitions") or []
    if not transitions:
        return ["扫描区间内未发生换座。"]
    if only_min_window and any(t.get("windows") for t in transitions):
        smallest = min(min(t.get("windows") or [999]) for t in transitions)
        transitions = [t for t in transitions if smallest in (t.get("windows") or [])]
    rows = [
        [t.get("panel"), t.get("from"), t.get("to"), f"`{t.get('at')}`",
         f"{t.get('offset_min'):+.2f}" if t.get("offset_min") is not None else "—",
         ",".join(str(w) for w in (t.get("windows") or [t.get("window")]))]
        for t in transitions
    ]
    return md_table(["盘别", "原星座", "新星座", "精确换座时刻", "相对偏差(分)", "扫描窗(±分)"], rows)


def dasha_table(chart: dict[str, Any]) -> list[str]:
    rows: list[list[Any]] = []
    for item in (chart.get("dasha") or {}).get("mahadasha") or []:
        rows.append([item["lord"], item["start"], item["end"]])
    if not rows:
        return ["（Dasha 不可用）"]
    return md_table(["大运主星", "起", "止"], rows)


def current_chain_lines(chart: dict[str, Any]) -> list[str]:
    cur = (chart.get("dasha") or {}).get("current") or {}
    labels = [("maha", "MD 主运"), ("antar", "AD 小运"), ("pratyantar", "PD 三级"),
              ("sukshma", "SD 四级"), ("prana", "PrD 五级")]
    lines = []
    for key, label in labels:
        item = cur.get(key) or {}
        if not item:
            continue
        lines.append(f"- **{label}**：{item.get('planet')}（`{item.get('start')}` → `{item.get('end')}`）")
    frame = (chart.get("dasha") or {}).get("frame") or {}
    if frame:
        lines.append(
            f"- **参考帧**：`{frame.get('epoch')}`（出生 `{frame.get('birth_utc')}`，"
            f"偏移 `{frame.get('utc_offset_at_birth')}`，查询 `{frame.get('query_at_local')}`）"
        )
    return lines


def windows_table(chart: dict[str, Any], years: list[int]) -> list[str]:
    tree = (chart.get("dasha") or {}).get("dasha_tree") or []
    rows: list[list[Any]] = []
    for year in years:
        start, end = f"{year}-01-01", f"{year}-12-31"
        for md in tree:
            if md["end"] < start or md["start"] > end:
                continue
            for ad in md.get("antardasha") or []:
                if ad["end"] < start or ad["start"] > end:
                    continue
                rows.append([year, f"{md['lord']}-{ad['lord']}", ad["start"], ad["end"]])
    if not rows:
        return ["（该区间无匹配大运窗口）"]
    return md_table(["年份", "MD-AD", "起", "止"], rows)


def _prose_lines(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    out: list[str] = []
    for item in value:
        out.append(str(item))
    return out


CLOSURE_MARK = "=== 验证闭环完成 ==="

_STABILITY_ZH = {"robust": "稳定", "moderate": "中等", "fragile": "明显不稳"}


def _closure_block(slots: dict[str, Any], chart: dict[str, Any], figs: dict[str, Any],
                   status: str, event_years: list[int]) -> str:
    """构建「验证闭环」确认块。

    - `slots["closure_block"]` 为字符串 → 原样使用（必须自带 `=== 验证闭环完成 ===` 标记）。
    - 为对象 → 按 SKILL.md 的固定格式渲染，缺省项由 figures/稳定度自动填。
    - 缺省 → 返回空串（此时 `delivery_check preflight --require-closure-block` 会拦截）。

    该块同时写入总报告与 `sections/09-报告状态与验证闭环.md`，避免两者不同步。
    """
    raw = slots.get("closure_block")
    if raw is None:
        return ""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ""
        return text if CLOSURE_MARK in text else f"{CLOSURE_MARK}\n{text}\n==="

    if not isinstance(raw, dict):
        return ""

    def pick(*keys: str, default: str = "") -> str:
        for key in keys:
            value = raw.get(key)
            if value not in (None, ""):
                return str(value)
        return default

    summary = (figs.get("checks") or {}).get("_summary") or {}
    passed, total = summary.get("passed", "?"), summary.get("total", "?")
    grade = pick("grade", "校验等级", default=str(summary.get("grade") or "待评估"))
    stability_raw = str((chart.get("sensitivity") or {}).get("verdict") or "")
    stability = pick(
        "stability", "出生时间稳定度",
        default=_STABILITY_ZH.get(stability_raw, stability_raw or "待评估"),
    )
    gate = pick("gate", "闸门状态", default="未评估")
    empty_note = "零事件输入，比例无定义" if not event_years else "待填"

    lines = [
        CLOSURE_MARK,
        f"闸门状态：{gate}",
        f"- 一致性检查：C1-C11 通过 {pick('checks', '一致性检查', default=f'{passed}/{total} 项')}",
        "- 既往事件回看：",
        f"  信号命中率：{pick('signals', '信号命中率', default=empty_note)}",
        f"  推断合理性：{pick('reasonableness', '推断合理性', default=empty_note)}",
        f"  信息完备度：{pick('completeness', '信息完备度', default=empty_note)}",
        f"- 诊断汇总：{pick('diagnosis', '诊断汇总', default='待填')}",
        f"- 出生时间稳定度：{stability}",
        f"- 校验等级：{grade}",
    ]
    if status != "complete":
        lines.extend([
            "",
            "请确认以上验证结果。",
            '回复"继续"→ 进入完整拆盘（第二阶段）',
            "回复具体疑问 → 针对性补充",
        ])
    lines.append("===")
    if status:
        lines.append("")
        lines.append(f"> 报告状态：`{status}`")
    return "\n".join(lines)


def render_report(chart: dict[str, Any], figs: dict[str, Any], slots: dict[str, Any]) -> dict[str, Any]:
    """返回 {report_markdown, sections: {filename: body}, meta: {...}}"""
    md = chart.get("metadata") or {}
    frame = (chart.get("dasha") or {}).get("frame") or {}
    identity = figs["meta"]["identity"]
    generated_at = figs["meta"]["generated_at"]
    client = slots.get("client") or f"{md.get('place', 'birth_place')}（{md.get('gender') or '未注明'}）"
    report_kind = slots.get("report_kind") or "结构层调研（零事件条件化交付）"
    status = slots.get("status") or "pending_verification"
    lagna = chart["lagna"]
    lagna_label = (
        f"{lagna['sign']} {lagna['deg_str'].replace('deg', '°').replace(chr(39), chr(0x2032))}"
        f"（{lagna['nakshatra']['name']} pada {lagna['nakshatra']['pada']}）"
    )
    sections_slots = slots.get("sections") or {}

    def slot_heading(name: str, default: str) -> tuple[str, dict[str, Any]]:
        for key, value in sections_slots.items():
            if key.startswith(name):
                return key, value or {}
        return default, {}

    h1, s1 = slot_heading("一、", "一、基础盘面")
    h2, s2 = slot_heading("二、", "二、结构维度")
    h3, s3 = slot_heading("三、", "三、既往事件回看")
    h4, s4 = slot_heading("四、", "四、初步方向")
    appendix_slots = slots.get("appendices") or {}

    event_years = sorted({
        int(str(y)) for y in (list(slots.get("event_years") or []) + list(s3.get("years") or []))
        if str(y).isdigit()
    })

    sections: dict[str, str] = {}
    full: list[str] = []
    full.append(f"# {slots.get('title') or '吠陀命盘报告'}")
    full.append("")
    full.append(
        f"> 生成时间 `{generated_at}`｜输入指纹 `{identity['date']} {identity['time']} "
        f"{identity['tz']}`｜模型 `{figs['meta']['model_id']}`"
    )
    full.append("")

    # ---- 一、基础盘面
    body1 = [f"## {h1}", ""]
    body1.extend(_prose_lines(s1.get("prose")))
    body1.append("")
    body1.append("**基础落点表**（脚本直出，未经人工转录）")
    body1.append("")
    body1.extend(placement_table(chart))
    sections["01-基础盘面.md"] = "\n".join(body1).strip() + "\n"
    full.extend(body1)
    full.append("")

    # ---- 二、结构维度
    body2 = [f"## {h2}", ""]
    body2.extend(_prose_lines(s2.get("prose")))
    for sub in s2.get("subsections") or []:
        body2.append("")
        body2.append(f"### {sub.get('heading', '')}".strip())
        body2.append("")
        body2.extend(_prose_lines(sub.get("prose")))
    sections["02-结构维度.md"] = "\n".join(body2).strip() + "\n"
    full.extend(body2)
    full.append("")

    # ---- 三、既往事件回看
    body3 = [f"## {h3}", ""]
    body3.extend(_prose_lines(s3.get("prose")))
    if event_years:
        body3.append("")
        body3.append("**事件年份对应的 MD-AD 窗口**（脚本直出）")
        body3.append("")
        body3.extend(windows_table(chart, event_years))
    sections["03-既往事件回看.md"] = "\n".join(body3).strip() + "\n"
    full.extend(body3)
    full.append("")

    # ---- 四、初步方向
    body4 = [f"## {h4}", ""]
    body4.extend(_prose_lines(s4.get("prose")))
    body4.append("")
    body4.append("**大运主轴**（脚本直出）")
    body4.append("")
    body4.extend(current_chain_lines(chart))
    body4.append("")
    body4.extend(dasha_table(chart))
    sections["04-初步方向.md"] = "\n".join(body4).strip() + "\n"
    full.extend(body4)
    full.append("")

    # ---- 附录 A 一致性与校验
    bodyA = ["## 附录 A 一致性与校验", ""]
    bodyA.extend(checks_table(figs))
    bodyA.append("")
    bodyA.append(f"- 输入指纹：`{figs['meta']['input_fingerprint']}`")
    bodyA.append(f"- 生成时间：`{generated_at}`")
    bodyA.append(f"- 星历：`{md.get('ephemeris_accuracy')}`（来源 `{md.get('ephemeris_source')}`）")
    if frame:
        bodyA.append(
            f"- Dasha 帧：`{frame.get('epoch')}`｜出生 UTC `{frame.get('birth_utc')}`"
            f"｜出生地偏移 `{frame.get('utc_offset_at_birth')}`｜DST `{frame.get('dst_active')}`"
        )
    sections["05-附录A一致性与校验.md"] = "\n".join(bodyA).strip() + "\n"
    full.extend(bodyA)
    full.append("")

    # ---- 附录 B 口径差异表（AI 可覆写，默认由 caliber 生成，≤6 行）
    bodyB = ["## 附录 B 口径差异表", ""]
    rows_b = appendix_slots.get("B") or appendix_slots.get("附录 B") or []
    if rows_b:
        bodyB.extend(md_table(["项目", "本报告口径", "差异/替代口径"], [list(r) for r in rows_b]))
    else:
        caliber = build_caliber(chart, figs)
        rows_default = [
            ["时标", "记录值＝出生地标准时", "地方平时 / 真太阳时见附录 D 四支对照"],
            ["Dig Bala", "strict-house-only（仅方位强宫计满额）", f"引擎线性值 sb_linear 见附录 D"],
            ["Shadbala 时令/七分力", (chart.get("shadbala_caliber") or {}).get("kala_bala", "引擎简化口径"),
             (chart.get("shadbala_caliber") or {}).get("saptavargaja_bala", "")],
            ["Dasha 锚点", str(caliber.get("dasha_frame")), "引擎内部墙钟锚点仅作对照（dasha.engine_current）"],
            ["分盘结论", "D9/D10 宫位结论按中等置信度处理", "须附差异版本"],
        ]
        bodyB.extend(md_table(["项目", "本报告口径", "差异/替代口径"], rows_default[:6]))
    sections["06-附录B口径差异.md"] = "\n".join(bodyB).strip() + "\n"
    full.extend(bodyB)
    full.append("")

    # ---- 附录 C 稳定度与校正收口
    bodyC = ["## 附录 C 稳定度与校正收口", ""]
    bodyC.extend(_prose_lines(appendix_slots.get("C") or appendix_slots.get("附录 C")))
    bodyC.append("")
    sens = chart.get("sensitivity") or {}
    if sens:
        bodyC.append(
            f"- 承重（D1 宫位/上升）：`{sens.get('verdict')}`，上升偏移 `{sens.get('lagna_shift_deg')}°`，"
            f"月宿 pada 稳定 `{sens.get('moon_pada_stable')}`，宫位稳定 `{sens.get('houses_stable')}`"
        )
    if figs.get("transitions"):
        bodyC.append(
            "- 锐边在分盘：下列换座临界中，距出生时刻最近的一条决定 D9/D10 的命宫归属；"
            "分盘结论只能用到「星座」级，不得以分盘宫位编号为骨架。"
        )
    drift = (figs.get("figures") or {}).get("dasha_drift_per_min", {}).get("value")
    if drift is not None:
        bodyC.append(f"- Dasha 漂移：出生时刻每偏 1 分钟，运限边界平移 `{drift}` 天")
    bodyC.append("")
    bodyC.append("**换座临界（time_scan 二分法秒级定位，取最窄扫描窗）**")
    bodyC.append("")
    bodyC.extend(transitions_table(figs, only_min_window=True))
    sections["07-附录C稳定度.md"] = "\n".join(bodyC).strip() + "\n"
    full.extend(bodyC)
    full.append("")

    # ---- 附录 D 强弱原始数据
    bodyD = ["## 附录 D 强弱原始数据", ""]
    bodyD.append("**Shadbala（线性 vs 严格口径）**")
    bodyD.append("")
    bodyD.extend(shadbala_table(chart))
    bodyD.append("")
    bodyD.append("**Ishta / Kashta（得失轴——与上表强弱轴不同源，不可互相替代）**")
    bodyD.append("")
    bodyD.extend(ishta_kashta_table(chart))
    bodyD.append("")
    bodyD.append("**SAV（Sarvashtakavarga，原始口径；下方附宫号行）**")
    bodyD.append("")
    bodyD.extend(sav_table(chart))
    bodyD.append("")
    bodyD.append("**净化 SAV（Sodhita Sarvashtakavarga，与原始 SAV 可能不同向）**")
    bodyD.append("")
    bodyD.extend(sodhita_sav_table(chart))
    bodyD.append("")
    bodyD.append("**已成立格局与特殊状态（含需降权项）**")
    bodyD.append("")
    bodyD.extend(yoga_status_table(chart))
    bodyD.append("")
    bodyD.append("**BAV（Bhinnashtakavarga）**")
    bodyD.append("")
    bodyD.extend(bav_table(chart))
    bodyD.append("")
    bodyD.append("**燃烧余量**")
    bodyD.append("")
    bodyD.extend(combustion_table(figs))
    bodyD.append("")
    bodyD.append("**Pushkara Navamsha**")
    bodyD.append("")
    bodyD.extend(pushkara_table(chart))
    bodyD.append("")
    bodyD.append("**Vimshopaka（20 分制）**")
    bodyD.append("")
    vim_rows = [
        [name, (block or {}).get("total_20"), (block or {}).get("band", "")]
        for name, block in (chart.get("vimshopaka") or {}).items()
        if isinstance(block, dict) and block.get("total_20") is not None
    ]
    bodyD.extend(md_table(["行星", "Vimshopaka", "档位"], vim_rows) if vim_rows else ["（不可用）"])
    bodyD.append("")
    bodyD.append("**四支时标对照（记录值 / 地方平时 / 真太阳时）**")
    bodyD.append("")
    figs_map = figs.get("figures") or {}
    scale_rows = [
        ["标准时（记录值）", _fmt_deg(figs_map.get("scale_offset_standard_min", {}).get("value")),
         _fmt_deg(figs_map.get("lagna_std_deg", {}).get("value"))],
        ["地方平时 LMT", _fmt_deg(figs_map.get("scale_offset_lmt_min", {}).get("value")),
         _fmt_deg(figs_map.get("lagna_lmt_deg", {}).get("value"))],
        ["真太阳时 TST", _fmt_deg(figs_map.get("scale_offset_tst_min", {}).get("value")),
         _fmt_deg(figs_map.get("lagna_tst_deg", {}).get("value"))],
    ]
    bodyD.extend(md_table(["时标", "相对 UT 偏移(分)", "该时标下的上升黄经(°)",
                           ], scale_rows))
    bodyD.append("")
    bodyD.append(
        f"均时差 EoT `{_fmt_deg(figs_map.get('eot_min', {}).get('value'))}` 分；"
        f"经度改正 `{_fmt_deg(figs_map.get('lon_correction_min', {}).get('value'))}` 分"
        f"（相对该时区标准子午线 `{_fmt_deg(figs_map.get('std_meridian_deg', {}).get('value'))}°`）"
    )
    bodyD.append("")
    bodyD.append("**全部换座临界（含宽窗）**")
    bodyD.append("")
    bodyD.extend(transitions_table(figs))
    sections["08-附录D原始数据.md"] = "\n".join(bodyD).strip() + "\n"
    full.extend(bodyD)
    full.append("")

    # ---- 报告状态与验证闭环（总报告与 sections 必须同源）
    closure = _closure_block(slots, chart, figs, status, event_years)
    body9 = ["## 报告状态与验证闭环", ""]
    body9.append(
        f"> 报告状态：`{status}`｜模型 `{figs['meta']['model_id']}`｜生成 `{generated_at}`"
        f"｜输入指纹 `{figs['meta']['input_fingerprint']}`"
    )
    body9.append("")
    if closure:
        body9.append(closure)
        body9.append("")
    else:
        body9.append(
            "（本稿尚未写入验证闭环确认块；交付前须由 AI 按 SKILL.md 模板填入 "
            "`slots.closure_block` 后重跑 render，确认块会同时进入总报告与本末节。）"
        )
        body9.append("")
    sections["09-报告状态与验证闭环.md"] = "\n".join(body9).strip() + "\n"
    full.extend(body9)
    full.append("")

    meta = {
        "lang": slots.get("lang") or "cn",
        "client_name": client,
        "lagna": lagna_label,
        "gender": slots.get("gender") or md.get("gender") or "未注明",
        "status": status,
        "report_kind": report_kind,
        "source_system": (
            f"vedic_native_calculator.py / dashaflow {md.get('dashaflow_version')} / "
            f"{md.get('ayanamsa_mode')} / {md.get('node_mode')} / {md.get('ephemeris_accuracy')}"
        ),
        "notes": [str(n) for n in (slots.get("notes") or [])],
        "event_years": event_years,
        "closure_block_present": bool(closure and CLOSURE_MARK in closure),
        "generated_at": generated_at,
        "input_fingerprint": figs["meta"]["input_fingerprint"],
        "figures_count": len(figs.get("figures") or {}),
        "dasha_frame": {
            "epoch": frame.get("epoch"),
            "birth_utc": frame.get("birth_utc"),
            "utc_offset_at_birth": frame.get("utc_offset_at_birth"),
            "dst_active": frame.get("dst_active"),
            "query_at_local": frame.get("query_at_local"),
        },
        "ayanamsa_deg": chart.get("ayanamsa"),
        "ephemeris_accuracy": md.get("ephemeris_accuracy"),
        "ephemeris_source": md.get("ephemeris_source"),
        "checks": {
            code: item.get("ok")
            for code, item in (figs.get("checks") or {}).items()
            if code.startswith("C")
        },
        "checks_summary": (figs.get("checks") or {}).get("_summary"),
    }
    return {"markdown": "\n".join(full).rstrip() + "\n", "sections": sections, "meta": meta}


# ---------------------------------------------------------------- 子命令

def cmd_figures(a: argparse.Namespace) -> int:
    work = Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    chart = json.loads(Path(a.chart).read_text(encoding="utf-8"))
    scans = [s for s in (load_scan(a.scan_narrow), load_scan(a.scan_wide)) if s]
    figs = build_figures(chart, scans, numeric=not a.no_numeric)
    (work / "figures.json").write_text(
        json.dumps(figs, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    caliber = build_caliber(chart, figs)
    (work / "caliber.json").write_text(
        json.dumps(caliber, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_runlog(work, figs["meta"]["script_sha"].get("vedic_native_calculator", "n/a"), "figures")
    print(
        f"figures={len(figs['figures'])} transitions={len(figs['transitions'])} "
        f"scans={len(scans)} fingerprint={figs['meta']['input_fingerprint']}"
    )
    return 0


def cmd_render(a: argparse.Namespace) -> int:
    chart = json.loads(Path(a.chart).read_text(encoding="utf-8"))
    figs = json.loads(Path(a.figures).read_text(encoding="utf-8"))
    slots: dict[str, Any] = {}
    if a.slots:
        slots = json.loads(Path(a.slots).read_text(encoding="utf-8"))
    deliver = Path(a.deliver)
    sections_dir = deliver / "sections"
    sections_dir.mkdir(parents=True, exist_ok=True)

    rendered = render_report(chart, figs, slots)
    report_name = a.report_name or "命盘报告.md"
    (deliver / report_name).write_text(rendered["markdown"], encoding="utf-8")
    for filename, body in rendered["sections"].items():
        (sections_dir / filename).write_text(body, encoding="utf-8")
    (deliver / "report.meta.json").write_text(
        json.dumps(rendered["meta"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"report={report_name} sections={len(rendered['sections'])} "
        f"meta=report.meta.json checks={(rendered['meta']['checks_summary'] or {}).get('passed')}"
        f"/{(rendered['meta']['checks_summary'] or {}).get('total')}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="precompute_and_render")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pf = sub.add_parser("figures", help="生成 figures.json + caliber.json + RUNLOG")
    pf.add_argument("--chart", required=True)
    pf.add_argument("--out", required=True)
    pf.add_argument("--scan-narrow", default=None)
    pf.add_argument("--scan-wide", default=None)
    pf.add_argument("--no-numeric", action="store_true", help="跳过 ±1 分钟数值微分")

    pr = sub.add_parser("render", help="渲染完整报告与 sections/")
    pr.add_argument("--chart", required=True)
    pr.add_argument("--figures", required=True)
    pr.add_argument("--slots", default=None)
    pr.add_argument("--deliver", required=True)
    pr.add_argument("--report-name", default=None)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd == "figures":
        return cmd_figures(args)
    return cmd_render(args)


if __name__ == "__main__":
    raise SystemExit(main())
