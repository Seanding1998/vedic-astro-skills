#!/usr/bin/env python3
"""Clean-room native Vedic chart calculator for vedic-astro skill.

Powered by dashaflow (Swiss Ephemeris) + tzdata + strict 省县乡 / coordinate resolution.
Produces structured JSON compatible with scripts/chart_sanity_check.py (R1-R10),
Markdown summary (with rule sinkdowns: P1.2 lunar phase, mercury_nature, lagna_contrast),
and South / North Indian SVG charts.
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import dashaflow
from dashaflow.constants import (
    DASHA_SEQUENCE,
    NATURAL_ENEMIES,
    VIMSHOTTARI_TOTAL,
    VIMSHOTTARI_YEARS,
)
from dashaflow.dasha import SIDEREAL_YEAR_DAYS, _build_sub_periods

from location_resolver import (
    normalize_timezone_and_datetime,
    resolve_birth_instant,
    resolve_location,
)
from vedic_fixes import apply_fixes, dignity_in_sign

SIGNS = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]
SIGN_ABBR = ["Ar", "Ta", "Ge", "Cn", "Le", "Vi", "Li", "Sc", "Sg", "Cp", "Aq", "Pi"]
SIGN_ZH = ["白羊", "金牛", "双子", "巨蟹", "狮子", "处女", "天秤", "天蝎", "射手", "摩羯", "水瓶", "双鱼"]

PLANET_ORDER = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
PLANET_ZH = {
    "Lagna": "上升", "Sun": "日", "Moon": "月", "Mars": "火",
    "Mercury": "水", "Jupiter": "木", "Venus": "金", "Saturn": "土",
    "Rahu": "罗喉", "Ketu": "计都",
}
SIGN_LORDS = {
    "Aries": "Mars", "Taurus": "Venus", "Gemini": "Mercury", "Cancer": "Moon",
    "Leo": "Sun", "Virgo": "Mercury", "Libra": "Venus", "Scorpio": "Mars",
    "Sagittarius": "Jupiter", "Capricorn": "Saturn", "Aquarius": "Saturn", "Pisces": "Jupiter",
}
BAV_ROW_CONSTANTS = {"Sun": 48, "Moon": 49, "Mars": 39, "Mercury": 54, "Jupiter": 56, "Venus": 52, "Saturn": 39}
EXALTATION = {"Sun": "Aries", "Moon": "Taurus", "Mars": "Capricorn", "Mercury": "Virgo", "Jupiter": "Cancer", "Venus": "Pisces", "Saturn": "Libra"}
DEBILITATION = {"Sun": "Libra", "Moon": "Scorpio", "Mars": "Cancer", "Mercury": "Pisces", "Jupiter": "Capricorn", "Venus": "Virgo", "Saturn": "Aries"}
OWN_SIGNS = {
    "Sun": {"Leo"}, "Moon": {"Cancer"}, "Mars": {"Aries", "Scorpio"},
    "Mercury": {"Gemini", "Virgo"}, "Jupiter": {"Sagittarius", "Pisces"},
    "Venus": {"Taurus", "Libra"}, "Saturn": {"Capricorn", "Aquarius"},
}
HOUSE_DOMAINS = {
    1: "self", 2: "resources", 3: "effort", 4: "home", 5: "creativity", 6: "conflict",
    7: "relationship", 8: "transformation", 9: "fortune", 10: "career", 11: "gains", 12: "loss_release",
}
NAKSHATRAS = [
    ("Ashwini", "Ketu"), ("Bharani", "Venus"), ("Krittika", "Sun"),
    ("Rohini", "Moon"), ("Mrigashira", "Mars"), ("Ardra", "Rahu"),
    ("Punarvasu", "Jupiter"), ("Pushya", "Saturn"), ("Ashlesha", "Mercury"),
    ("Magha", "Ketu"), ("Purva Phalguni", "Venus"), ("Uttara Phalguni", "Sun"),
    ("Hasta", "Moon"), ("Chitra", "Mars"), ("Swati", "Rahu"),
    ("Vishakha", "Jupiter"), ("Anuradha", "Saturn"), ("Jyeshtha", "Mercury"),
    ("Mula", "Ketu"), ("Purva Ashadha", "Venus"), ("Uttara Ashadha", "Sun"),
    ("Shravana", "Moon"), ("Dhanishta", "Mars"), ("Shatabhisha", "Rahu"),
    ("Purva Bhadrapada", "Jupiter"), ("Uttara Bhadrapada", "Saturn"), ("Revati", "Mercury"),
]
AYANAMSHA_DISPLAY = {
    "true_citra": "TRUE_CITRA",
    "lahiri": "LAHIRI",
    "lahiri_icrc": "LAHIRI_ICRC",
    "raman": "RAMAN",
    "krishnamurti": "KRISHNAMURTI",
    "krishnamurti_vp291": "KRISHNAMURTI_VP291",
    "yukteshwar": "YUKTESHWAR",
    "fagan_bradley": "FAGAN_BRADLEY",
}


@dataclass(frozen=True)
class BirthInput:
    year: int
    month: int
    day: int
    hour: int
    minute: int
    lat: float
    lon: float
    tz: str
    place: str = "birth_place"
    second: int = 0
    time_precision: str = "exact_to_minute"
    time_source: str = "unspecified"
    gender: str = ""
    relationship: str = ""
    ayanamsha: str = "true_citra"
    query_date: str | None = None
    ephe_path: str = ""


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


def house_from_lagna(body_sign_idx: int, lagna_sign_idx: int) -> int:
    return ((body_sign_idx - lagna_sign_idx) % 12) + 1


def nakshatra_for(longitude: float) -> dict[str, Any]:
    nak_size = 360.0 / 27.0
    pada_size = nak_size / 4.0
    lon_mod = longitude % 360.0
    idx = int(lon_mod // nak_size)
    pada = int((lon_mod % nak_size) // pada_size) + 1
    name, lord = NAKSHATRAS[idx]
    return {"name": name, "pada": pada, "lord": lord}


def _dignity_in_sign(planet: str, sign: str, degree_in_sign: float = 0.0,
                     positions: dict[str, int] | None = None) -> str:
    """统一尊贵枚举（v4）。

    与主盘 `planets[*]["dignity"]` 使用同一套 Panchadha-Maitri 枚举：
    exalted / mooltrikona / own_sign / great_friend / friend / neutral /
    enemy / great_enemy / debilitated。
    旧实现返回 `ordinary` 且只认天然敌友，与主盘枚举不一致，已废弃。
    """
    return dignity_in_sign(planet, sign, degree_in_sign, positions)


def _sign_positions(planets: dict[str, dict[str, Any]], key: str = "sign_idx") -> dict[str, int]:
    out: dict[str, int] = {}
    for name, data in planets.items():
        idx = data.get(key)
        if isinstance(idx, int):
            out[name] = idx
    return out


def resolve_ephe_path(explicit: str = "") -> tuple[str, str]:
    """探测 Swiss Ephemeris ``.se1`` 目录；返回 ``(path, source)``。

    顺序：命令行 → 环境变量 ``VEDIC_EPHE_PATH`` → 仓库内 ``scripts/ephe`` / ``ephe``
    → ``%LOCALAPPDATA%\\vedic-ephe``（Windows）/ ``~/.local/share/vedic-ephe``
    → pyswisseph 自带的 ``ephe`` 目录。
    找不到任何 ``.se1`` 时返回 ``("", "moshier-fallback")``，由 dashaflow 回退到
    Moshier reduced 星历（CI 环境即走这条路径）。
    """
    if explicit:
        return str(explicit), "cli:--ephe-path"

    here = Path(__file__).resolve().parent
    candidates: list[tuple[str, str]] = []
    env_path = os.environ.get("VEDIC_EPHE_PATH", "").strip()
    if env_path:
        candidates.append((env_path, "env:VEDIC_EPHE_PATH"))
    candidates.append((str(here / "ephe"), "repo:scripts/ephe"))
    candidates.append((str(here.parent / "ephe"), "repo:ephe"))
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        candidates.append((str(Path(local_appdata) / "vedic-ephe"), "localappdata:vedic-ephe"))
    candidates.append((str(Path.home() / ".local" / "share" / "vedic-ephe"), "home:vedic-ephe"))
    try:  # pyswisseph 包内自带的 ephe 目录
        import swisseph  # type: ignore

        pkg_dir = Path(getattr(swisseph, "__file__", "")).resolve().parent
        candidates.append((str(pkg_dir / "ephe"), "pyswisseph:ephe"))
    except Exception:  # noqa: BLE001
        pass

    for path_str, source in candidates:
        path = Path(path_str)
        try:
            if path.is_dir() and any(path.glob("*.se1")):
                return str(path), source
        except OSError:
            continue
    return "", "moshier-fallback"


def _dasha_period_plan(
    moon_longitude: float, birth_dt: datetime.datetime
) -> list[tuple[str, datetime.datetime, datetime.datetime, datetime.datetime]]:
    """Vimshottari 主运计划：``[(lord, clip_start, end, full_start)]``（与 birth_dt 同帧）。"""
    nak_size = 360.0 / 27.0
    lon_mod = moon_longitude % 360.0
    nak_idx = int(lon_mod / nak_size)
    elapsed_frac = (lon_mod - nak_idx * nak_size) / nak_size
    remaining_frac = 1.0 - elapsed_frac
    first_lord = NAKSHATRAS[nak_idx][1]
    seq_start = DASHA_SEQUENCE.index(first_lord)

    full_first_days = VIMSHOTTARI_YEARS[first_lord] * SIDEREAL_YEAR_DAYS
    rem_first_days = full_first_days * remaining_frac
    first_end = birth_dt + datetime.timedelta(days=rem_first_days)
    virtual_start = first_end - datetime.timedelta(days=full_first_days)

    md_specs: list[tuple[str, datetime.datetime, datetime.datetime, datetime.datetime]] = [
        (first_lord, birth_dt, first_end, virtual_start)
    ]
    cursor = first_end
    horizon = birth_dt + datetime.timedelta(days=VIMSHOTTARI_TOTAL * SIDEREAL_YEAR_DAYS)
    idx = 1
    while cursor < horizon and idx <= 12:
        lord = DASHA_SEQUENCE[(seq_start + idx) % 9]
        span_days = VIMSHOTTARI_YEARS[lord] * SIDEREAL_YEAR_DAYS
        end = cursor + datetime.timedelta(days=span_days)
        md_specs.append((lord, cursor, end, cursor))
        cursor = end
        idx += 1
    return md_specs


def _display_date(dt: datetime.datetime, display_tz: Any = None) -> str:
    if display_tz is not None:
        try:
            dt = dt.astimezone(display_tz)
        except (ValueError, OverflowError):
            pass
    return dt.strftime("%Y-%m-%d")


def _utc_stamp(dt: datetime.datetime) -> str | None:
    """绝对时刻标签（帧不变量）。naive 锚点无绝对含义，返回 None。"""
    if dt.tzinfo is None:
        return None
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_dasha_tree(
    moon_longitude: float,
    birth_dt: datetime.datetime,
    display_tz: Any = None,
) -> list[dict[str, Any]]:
    """Build complete 9 MD -> 81 AD -> 729 PD Vimshottari tree.

    ``birth_dt`` 是锚点（v4 契约：**出生物理时刻**）。

    - 传入 aware datetime（UTC）时：所有边界按绝对时刻计算，输出日期统一转换到
      ``display_tz``（出生地时区/偏移）后取日期，因此 IANA 与等效固定偏移给同一棵树。
    - 传入 naive datetime 时：退化为按该 naive 帧计算并按该帧输出（向后兼容）。

    For the birth balance Mahadasha (#1), reconstructs the virtual pre-birth start
    so Antardasha and Pratyantardasha boundaries align with standard JHora/BPHS,
    clipping elapsed sub-periods prior to ``birth_dt``.
    """
    tree: list[dict[str, Any]] = []
    for md_lord, md_clip_start, md_end, md_full_start in _dasha_period_plan(moon_longitude, birth_dt):
        md_full_days = (md_end - md_full_start).total_seconds() / 86400.0
        raw_ads = _build_sub_periods(md_full_start, md_full_days, md_lord)
        antars: list[dict[str, Any]] = []
        for ad in raw_ads:
            ad_start_dt = ad["_start_dt"]
            ad_end_dt = ad["_end_dt"]
            if ad_end_dt <= birth_dt:
                continue
            ad_full_days = (ad_end_dt - ad_start_dt).total_seconds() / 86400.0
            raw_pds = _build_sub_periods(ad_start_dt, ad_full_days, ad["planet"])
            pds: list[dict[str, Any]] = []
            for pd in raw_pds:
                pd_start_dt = pd["_start_dt"]
                pd_end_dt = pd["_end_dt"]
                if pd_end_dt <= birth_dt:
                    continue
                eff_pd_start = max(pd_start_dt, birth_dt)
                pds.append({
                    "lord": pd["planet"],
                    "start": _display_date(eff_pd_start, display_tz),
                    "end": _display_date(pd_end_dt, display_tz),
                })
            eff_ad_start = max(ad_start_dt, birth_dt)
            antars.append({
                "lord": ad["planet"],
                "start": _display_date(eff_ad_start, display_tz),
                "end": _display_date(ad_end_dt, display_tz),
                "pratyantardasha": pds,
            })
        tree.append({
            "lord": md_lord,
            "start": _display_date(md_clip_start, display_tz),
            "full_start": _display_date(md_full_start, display_tz),
            "end": _display_date(md_end, display_tz),
            "start_utc": _utc_stamp(md_clip_start),
            "full_start_utc": _utc_stamp(md_full_start),
            "end_utc": _utc_stamp(md_end),
            "antardasha": antars,
        })
    return tree


def current_dasha_chain(
    moon_longitude: float,
    birth_dt: datetime.datetime,
    at_dt: datetime.datetime,
    display_tz: Any = None,
) -> dict[str, dict[str, Any]]:
    """在 ``at_dt`` 时刻的五级 Vimshottari 链，与 ``build_dasha_tree`` 同一参考帧。

    v4 起 `dasha.current` 由本函数给出，不再采用 dashaflow 内部值：
    引擎按传入的**墙钟**起算，固定偏移盘会把 UTC 换算后的墙钟当成出生时刻，
    与按物理时刻计算的大运树相差整个偏移量（夏令时盘 1 小时）。
    """
    plan = _dasha_period_plan(moon_longitude, birth_dt)
    target = at_dt
    picked_period = None
    for lord, clip_start, end, full_start in plan:
        if clip_start <= target < end:
            picked_period = (lord, full_start, end)
            break
    if picked_period is None:
        # 目标早于出生（查询日=出生当地日且墙钟早于出生时刻）→ 取首段；
        # 目标晚于 120 年窗口 → 取末段。
        if target < plan[0][1]:
            lord, clip_start, end, full_start = plan[0]
        else:
            lord, clip_start, end, full_start = plan[-1]
        picked_period = (lord, full_start, end)

    levels = ["maha", "antar", "pratyantar", "sukshma", "prana"]
    chain: dict[str, dict[str, Any]] = {}
    lord, start, end = picked_period
    for level in levels:
        if level != "maha":
            total_days = (end - start).total_seconds() / 86400.0
            subs = _build_sub_periods(start, total_days, lord)
            chosen = None
            for sub in subs:
                if sub["_start_dt"] <= target < sub["_end_dt"]:
                    chosen = (sub["planet"], sub["_start_dt"], sub["_end_dt"])
                    break
            if chosen is None:
                last = subs[-1]
                chosen = (last["planet"], last["_start_dt"], last["_end_dt"])
            lord, start, end = chosen
        chain[level] = {
            "planet": lord,
            "start": _display_date(start, display_tz),
            "end": _display_date(end, display_tz),
            "start_utc": _utc_stamp(start),
            "end_utc": _utc_stamp(end),
            "days": round((end - start).total_seconds() / 86400.0, 2),
        }
    return chain


def calc_rule_sinkdowns(
    lagna: dict[str, Any],
    planets: dict[str, dict[str, Any]],
    special_points: dict[str, Any],
) -> dict[str, Any]:
    """Compute P1.2 lunar phase, BPHS 3.11 mercury_nature, and 4 lagna_contrast rules."""
    sun_lon = float(planets["Sun"]["longitude"])
    moon_lon = float(planets["Moon"]["longitude"])
    diff_deg = (moon_lon - sun_lon) % 360.0
    is_waxing = 0.0 < diff_deg < 180.0
    paksha = "Shukla" if is_waxing else "Krishna"
    lunar_phase = {
        "diff_deg": round(diff_deg, 4),
        "paksha": paksha,
        "is_waxing_benefic": is_waxing,
        "label": "盈月（自然吉）" if is_waxing else "亏月（自然凶）",
    }

    # BPHS 3.11 natural benefic/malefic list
    malefics_base = ["Saturn", "Mars", "Sun", "Rahu", "Ketu"]
    if not is_waxing:
        malefics_base.append("Moon")
    malefic_set = set(malefics_base)

    mercury_sign = planets["Mercury"]["sign"]
    conjunct_all = [
        p for p in PLANET_ORDER
        if p != "Mercury" and planets[p]["sign"] == mercury_sign
    ]
    conjunct_malefics = [p for p in conjunct_all if p in malefic_set]
    mercury_is_benefic = len(conjunct_malefics) == 0
    mercury_nature = {
        "is_benefic": mercury_is_benefic,
        "status": "吉" if mercury_is_benefic else "凶",
        "mercury_sign": mercury_sign,
        "conjunct_planets": conjunct_all,
        "conjunct_malefics": conjunct_malefics,
        "rule": "BPHS 3.11: 水星与任一自然凶星(含太阳/亏月)同星座即转凶；仅受照不算",
    }

    benefics = ["Jupiter", "Venus"]
    if is_waxing:
        benefics.append("Moon")
    if mercury_is_benefic:
        benefics.append("Mercury")
    else:
        malefics_base.append("Mercury")

    natural_bm = {
        "benefics": benefics,
        "malefics": malefics_base,
        "moon": "benefic" if is_waxing else "malefic",
        "mercury": "benefic" if mercury_is_benefic else "malefic",
        "source": "P1.2 (BPHS 3.11)",
    }

    # 4 Lagna contrast rules
    signals: list[str] = []
    al = special_points.get("AL") or {}
    al_house = al.get("house")
    r1 = al_house in {6, 8, 12}
    if r1:
        signals.append(f"AL落第{al_house}宫({al.get('sign')})")

    lagna_idx = int(lagna["sign_idx"])
    moon_idx = int(planets["Moon"]["sign_idx"])
    r2 = (lagna_idx % 2) != (moon_idx % 2)
    if r2:
        l_par = "奇" if lagna_idx % 2 == 0 else "偶"
        m_par = "奇" if moon_idx % 2 == 0 else "偶"
        signals.append(f"上升({lagna['sign']}·{l_par})与月亮({planets['Moon']['sign']}·{m_par})一奇一偶")

    lagna_lord = SIGN_LORDS[lagna["sign"]]
    moon_lord = SIGN_LORDS[planets["Moon"]["sign"]]
    r3 = (
        moon_lord in NATURAL_ENEMIES.get(lagna_lord, ())
        or lagna_lord in NATURAL_ENEMIES.get(moon_lord, ())
    )
    if r3:
        signals.append(f"命主星{lagna_lord}与月座主星{moon_lord}天生相敌")

    d1_dig = str(planets[lagna_lord].get("dignity", ""))
    d9_sign = str(planets[lagna_lord].get("d9_sign", ""))
    d9_positions = {
        name: SIGNS.index(data["d9_sign"])
        for name, data in planets.items()
        if data.get("d9_sign") in SIGNS
    }
    d9_dig = (
        _dignity_in_sign(
            lagna_lord, d9_sign,
            float(planets[lagna_lord].get("degree", 0.0) or 0.0),
            d9_positions,
        )
        if d9_sign else "neutral"
    )
    strong_d1 = d1_dig in {"exalted", "mooltrikona", "own", "own_sign", "friend", "great_friend"}
    weak_d9 = d9_dig in {"debilitated", "enemy", "great_enemy"}
    r4 = strong_d1 and weak_d9
    if r4:
        signals.append(f"命主星{lagna_lord} D1偏强({d1_dig})而D9偏弱({d9_sign}·{d9_dig})")

    lagna_contrast = {
        "has_contrast": len(signals) > 0,
        "count": len(signals),
        "signals": signals,
        "checked_4_rules": {
            "al_in_6_8_12": r1,
            "lagna_moon_odd_even_mismatch": r2,
            "lagna_lord_moon_lord_natural_enemy": r3,
            "lagna_lord_strong_d1_weak_d9": r4,
        },
    }
    return {
        "lunar_phase": lunar_phase,
        "natural_benefic_malefic": natural_bm,
        "mercury_nature": mercury_nature,
        "lagna_contrast": lagna_contrast,
    }


def calc_house_lords(lagna_sign_idx: int, planets: dict[str, dict[str, Any]]) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for house in range(1, 13):
        idx = (lagna_sign_idx + house - 1) % 12
        sign = SIGNS[idx]
        lord = SIGN_LORDS[sign]
        result[house] = {
            "sign": sign, "lord": lord, "domain": HOUSE_DOMAINS[house],
            "lord_house": planets.get(lord, {}).get("house"),
        }
    return result


def calc_chara_karakas(planets: dict[str, dict[str, Any]], jaimini_raw: dict[str, Any]) -> dict[str, Any]:
    labels_7k = ["AK", "AmK", "BK", "MK", "PK", "GK", "DK"]
    labels_8k = ["AK", "AmK", "BK", "MK", "PiK", "PK", "GK", "DK"]
    seven = sorted(((name, planets[name]["degree"]) for name in PLANET_ORDER[:7]), key=lambda item: item[1], reverse=True)
    eight = sorted([*seven, ("Rahu", 30.0 - planets["Rahu"]["degree"])], key=lambda item: item[1], reverse=True)
    rows_7k = [(label, planet, round(deg, 4)) for label, (planet, deg) in zip(labels_7k, seven)]
    rows_8k = [(label, planet, round(deg, 4)) for label, (planet, deg) in zip(labels_8k, eight)]
    return {
        "7k": rows_7k,
        "8k": rows_8k,
        "dk_7k": rows_7k[-1][1],
        "dk_8k": rows_8k[-1][1],
        "jaimini_full": jaimini_raw,
    }


INDU_KALAS: dict[str, int] = {
    "Sun": 30, "Moon": 16, "Mars": 6, "Mercury": 8, "Jupiter": 10, "Venus": 12, "Saturn": 1,
}


def _navamsha_sign_idx(longitude: float) -> int:
    """Return 0-based D9 sign index for any sidereal longitude (0..360)."""
    pada_size = 30.0 / 9.0
    return int((longitude % 360.0) / pada_size) % 12


def _build_sphuta_point(longitude: float, *, favorable_polarity: str) -> dict[str, Any]:
    lon = float(longitude) % 360.0
    sign_idx = int(lon // 30.0) % 12
    d9_idx = _navamsha_sign_idx(lon)
    # Index 0 is Aries (1st sign -> odd), index 1 is Taurus (2nd sign -> even)
    sign_pol = "odd" if sign_idx % 2 == 0 else "even"
    d9_pol = "odd" if d9_idx % 2 == 0 else "even"
    return {
        "longitude": round(lon, 4),
        "sign": SIGNS[sign_idx],
        "sign_idx": sign_idx,
        "deg_str": degree_label(lon % 30.0),
        "sign_polarity": sign_pol,
        "navamsha_sign": SIGNS[d9_idx],
        "navamsha_polarity": d9_pol,
        "nakshatra": nakshatra_for(lon),
        "supportive": (sign_pol == favorable_polarity and d9_pol == favorable_polarity),
        "partial_supportive": (sign_pol == favorable_polarity or d9_pol == favorable_polarity),
    }


def calc_indu_lagna(lagna_sign_idx: int, planets: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compute Indu Lagna (Dhana Lagna) using classical Uttara Kalamrita / Phaladeepika Kalas."""
    moon = planets["Moon"]
    moon_idx = int(moon["sign_idx"])
    lagna_9_lord = SIGN_LORDS[SIGNS[(lagna_sign_idx + 8) % 12]]
    moon_9_lord = SIGN_LORDS[SIGNS[(moon_idx + 8) % 12]]
    total_kalas = INDU_KALAS[lagna_9_lord] + INDU_KALAS[moon_9_lord]
    remainder = (total_kalas % 12) or 12
    indu_idx = (moon_idx + remainder - 1) % 12

    def _planets_in(target_sign_idx: int) -> list[str]:
        return [p for p in PLANET_ORDER if int(planets[p]["sign_idx"]) == target_sign_idx]

    return {
        "sign": SIGNS[indu_idx],
        "sign_idx": indu_idx,
        "lord": SIGN_LORDS[SIGNS[indu_idx]],
        "house": house_from_lagna(indu_idx, lagna_sign_idx),
        "deg_str": moon.get("deg_str", degree_label(float(moon["degree"]))),
        "lagna_9th_lord": lagna_9_lord,
        "moon_9th_lord": moon_9_lord,
        "kalas_total": total_kalas,
        "remainder": remainder,
        "planets_in_indu": _planets_in(indu_idx),
        "planets_2nd_from_indu": _planets_in((indu_idx + 1) % 12),
        "planets_11th_from_indu": _planets_in((indu_idx + 10) % 12),
    }


def calc_sphutas(planets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Compute classical Beeja Sphuta (male) and Kshetra Sphuta (female) fertility longitudes."""
    beeja_lon = (
        float(planets["Sun"]["longitude"])
        + float(planets["Venus"]["longitude"])
        + float(planets["Jupiter"]["longitude"])
    ) % 360.0
    kshetra_lon = (
        float(planets["Mars"]["longitude"])
        + float(planets["Moon"]["longitude"])
        + float(planets["Jupiter"]["longitude"])
    ) % 360.0
    return {
        "beeja_sphuta": _build_sphuta_point(beeja_lon, favorable_polarity="odd"),
        "kshetra_sphuta": _build_sphuta_point(kshetra_lon, favorable_polarity="even"),
    }


def calc_graha_drishti(planets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    offsets = {
        "Sun": [7], "Moon": [7], "Mars": [4, 7, 8], "Mercury": [7],
        "Jupiter": [5, 7, 9], "Venus": [7], "Saturn": [3, 7, 10], "Rahu": [7], "Ketu": [7],
    }
    result: dict[str, dict[str, Any]] = {}
    for planet, entry in planets.items():
        source_house = int(entry["house"])
        houses = [((source_house + offset - 2) % 12) + 1 for offset in offsets[planet]]
        hits = [name for name, other in planets.items() if name != planet and other["house"] in houses]
        result[planet] = {
            "from_house": source_house, "aspected_houses": houses,
            "aspected_planets": hits, "amplify": planet == "Rahu",
        }
    return result


def validate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    planets = payload.get("planets", {})
    checks["planet_count"] = {"ok": all(name in planets for name in PLANET_ORDER), "count": len(planets)}
    if "Rahu" in planets and "Ketu" in planets:
        diff = abs(float(planets["Rahu"]["longitude"]) - float(planets["Ketu"]["longitude"])) % 360.0
        if diff > 180.0:
            diff = 360.0 - diff
        checks["rahu_ketu_180"] = {"ok": math.isclose(diff, 180.0, abs_tol=0.01), "diff": round(diff, 6)}
    sav = payload.get("sav") or {}
    bav = payload.get("bav") or {}
    if sav:
        total = sum(float(sav.get(sign, 0.0)) for sign in SIGNS)
        checks["sav_total"] = {"ok": math.isclose(total, 337.0, abs_tol=0.01), "total": total}
    if bav:
        rows: dict[str, Any] = {}
        for planet, expected in BAV_ROW_CONSTANTS.items():
            row = bav.get(planet, {})
            actual = sum(float(row.get(sign, 0.0)) for sign in SIGNS)
            rows[planet] = {"ok": math.isclose(actual, expected, abs_tol=0.01), "total": actual, "expected": expected}
        checks["bav_row_constants"] = rows
        if sav:
            cols: dict[str, Any] = {}
            for sign in SIGNS:
                actual = sum(float((bav.get(planet) or {}).get(sign, 0.0)) for planet in BAV_ROW_CONSTANTS)
                expected = float(sav.get(sign, 0.0))
                cols[sign] = {"ok": math.isclose(actual, expected, abs_tol=0.01), "total": actual, "expected": expected}
            checks["bav_to_sav_columns"] = cols
    return checks


def calculate_chart(birth: BirthInput, *, require_ashtakavarga: bool = False) -> dict[str, Any]:
    """Compute complete Vedic chart using dashaflow and build canonical payload."""
    dob_str = f"{birth.year:04d}-{birth.month:02d}-{birth.day:02d}"
    time_str = f"{birth.hour:02d}:{birth.minute:02d}:{birth.second:02d}"
    calc_dob, calc_time, calc_tz, tz_label = normalize_timezone_and_datetime(dob_str, time_str, birth.tz)

    # v4 Dasha 参考帧：以「出生物理时刻」为准。IANA 与等效固定偏移必须给同一棵树。
    instant = resolve_birth_instant(dob_str, time_str, birth.tz)
    birth_utc = instant["utc"]
    birth_tz = instant["local"].tzinfo
    offset_seconds = int(instant["offset_seconds"])

    ephe_path, ephe_source = resolve_ephe_path(birth.ephe_path)

    calc_errors: list[str] = []
    if instant["ambiguous"] or instant["nonexistent"]:
        calc_errors.append(
            "birth_time_dst: 墙钟落在夏令时重叠/缺口区间，已按先发生/夏令时侧解释"
        )
    raw = dashaflow.cast_chart(
        dob=calc_dob,
        time=calc_time,
        lat=birth.lat,
        lon=birth.lon,
        timezone=calc_tz,
        query_date=birth.query_date,
        ephe_path=ephe_path,
        ayanamsha=birth.ayanamsha,
    )

    try:
        sensitivity = dashaflow.get_time_sensitivity(
            dob=calc_dob,
            time=calc_time,
            lat=birth.lat,
            lon=birth.lon,
            timezone=calc_tz,
            window_minutes=4,
            query_date=birth.query_date,
            ephe_path=ephe_path,
            ayanamsha=birth.ayanamsha,
        )
    except Exception as exc:
        sensitivity = None
        calc_errors.append(f"time_sensitivity: {type(exc).__name__}: {exc}")

    # Lagna normalization
    raw_lagna = raw["lagna"]
    lagna_idx = SIGNS.index(raw_lagna["sign"])
    lagna_deg = float(raw_lagna["degree"])
    lagna_lon = lagna_idx * 30.0 + lagna_deg
    lagna_nak = nakshatra_for(lagna_lon)
    lagna: dict[str, Any] = {
        "sign": raw_lagna["sign"],
        "sign_idx": lagna_idx,
        "degree": lagna_deg,
        "deg_str": degree_label(lagna_deg),
        "longitude": lagna_lon,
        "nakshatra": lagna_nak,
        "d9_sign": raw_lagna["d9_sign"],
        "d10_sign": raw_lagna["d10_sign"],
        "d4_sign": raw_lagna["d4_sign"],
        "d7_sign": raw_lagna["d7_sign"],
        "is_vargottama": raw_lagna.get("is_vargottama", False),
    }

    # Planets normalization (ensure exact longitude, nakshatra consistency, Rahu/Ketu retrograde=True)
    planets: dict[str, dict[str, Any]] = {}
    for name in PLANET_ORDER:
        rp = raw["planets"][name]
        s_idx = SIGNS.index(rp["sign"])
        deg_precise = float(rp.get("degree_precise", rp["degree"]))
        lon = (s_idx * 30.0 + deg_precise) % 360.0
        nak = nakshatra_for(lon)
        retro = True if name in {"Rahu", "Ketu"} else bool(rp.get("is_retrograde", False))
        planets[name] = {
            "sign": rp["sign"],
            "sign_idx": s_idx,
            "degree": deg_precise,
            "deg_str": degree_label(deg_precise),
            "longitude": lon,
            "house": int(rp["house"]),
            "retrograde": retro,
            "dignity": rp.get("dignity", "neutral"),
            "is_combust": bool(rp.get("is_combust", False)),
            "has_digbala": bool(rp.get("has_digbala", False)),
            "is_vargottama": bool(rp.get("is_vargottama", False)),
            "is_yogakaraka": bool(rp.get("is_yogakaraka", False)),
            "nakshatra": nak["name"],
            "pada": nak["pada"],
            "nakshatra_lord": nak["lord"],
            "d9_sign": rp["d9_sign"],
            "navamsha_sign": rp["d9_sign"],
            "d10_sign": rp["d10_sign"],
            "d4_sign": rp["d4_sign"],
            "d7_sign": rp["d7_sign"],
            "vargas": {k: rp[k] for k in rp if k.endswith("_sign")},
        }

    house_lords = calc_house_lords(lagna_idx, planets)

    # Divisional charts dictionary (D2..D60)
    varga_keys = ["d2", "d3", "d4", "d7", "d9", "d10", "d12", "d16", "d20", "d24", "d27", "d30", "d40", "d60"]
    divisional_charts: dict[str, Any] = {}
    for vk in varga_keys:
        key_up = vk.upper()
        dchart: dict[str, Any] = {}
        lsign = raw_lagna.get(f"{vk}_sign")
        if lsign:
            dchart["Lagna"] = {"sign": lsign, "sign_idx": SIGNS.index(lsign)}
        for name in PLANET_ORDER:
            psign = raw["planets"][name].get(f"{vk}_sign")
            if psign:
                dchart[name] = {"sign": psign, "sign_idx": SIGNS.index(psign)}
        if dchart:
            divisional_charts[key_up] = dchart

    # Ashtakavarga
    av = raw.get("ashtakavarga") or {}
    sav = {s: int(v) for s, v in (av.get("sarvashtakavarga") or {}).items()}
    bav = {
        p: {s: int(v) for s, v in row.items()}
        for p, row in (av.get("bhinnashtakavarga") or {}).items()
    }
    av_ok = bool(sav) and bool(bav)
    if require_ashtakavarga and not av_ok:
        raise RuntimeError("Ashtakavarga calculation failed from dashaflow.")
    ashtakavarga_status = {"ok": av_ok, "source": "dashaflow", "error": None if av_ok else "missing SAV/BAV"}
    sav_by_house = {
        house: {
            "sign": SIGNS[(lagna_idx + house - 1) % 12],
            "value": sav.get(SIGNS[(lagna_idx + house - 1) % 12]),
        }
        for house in range(1, 13)
    }

    # Special points (AL / UL / Karakamsha / A1..A12)
    arudha_raw = raw.get("arudha_padas") or {}
    al_raw = arudha_raw.get(1) or arudha_raw.get("1") or {}
    ul_raw = raw.get("upapada") or {}
    special_points: dict[str, Any] = {}
    if al_raw.get("sign"):
        al_idx = SIGNS.index(al_raw["sign"])
        special_points["AL"] = {"sign": al_raw["sign"], "house": house_from_lagna(al_idx, lagna_idx)}
    if ul_raw.get("sign"):
        ul_idx = SIGNS.index(ul_raw["sign"])
        special_points["UL"] = {
            "sign": ul_raw["sign"],
            "house": house_from_lagna(ul_idx, lagna_idx),
            "lord": ul_raw.get("lord"),
            "second_from_ul": ul_raw.get("second_from_ul"),
        }
    special_points["arudha_padas"] = arudha_raw
    arudha_summary: dict[str, dict[str, Any]] = {}
    for bhava_num in range(1, 13):
        entry = arudha_raw.get(bhava_num) or arudha_raw.get(str(bhava_num)) or {}
        if entry.get("sign") and entry["sign"] in SIGNS:
            idx = SIGNS.index(entry["sign"])
            code = "AL" if bhava_num == 1 else ("UL" if bhava_num == 12 else f"A{bhava_num}")
            info = {
                "sign": entry["sign"],
                "sign_idx": idx,
                "house": house_from_lagna(idx, lagna_idx),
                "lord": SIGN_LORDS[entry["sign"]],
                "name": entry.get("name", code),
                "planets_in": [p for p in PLANET_ORDER if int(planets[p]["sign_idx"]) == idx],
            }
            arudha_summary[code] = info
            if code in ("A3", "A4", "A6", "A7", "A9", "A10", "A11"):
                special_points[code] = info
    special_points["arudha_summary"] = arudha_summary
    special_points["karakamsha"] = raw.get("karakamsha")
    special_points["indu_lagna"] = calc_indu_lagna(lagna_idx, planets)
    special_points.update(calc_sphutas(planets))

    # Dasha (chart_sanity_check R9 compatible + full 729 PD tree)
    # v4：锚点 = 出生物理时刻（UTC aware），输出日期统一转换到出生地时区/偏移。
    dasha_tree = build_dasha_tree(planets["Moon"]["longitude"], birth_utc, display_tz=birth_tz)
    raw_dashas = raw.get("dashas") or {}

    if birth.query_date:
        try:
            query_day = datetime.date.fromisoformat(str(birth.query_date))
        except ValueError:
            query_day = birth_utc.astimezone(birth_tz).date()
    else:
        # 未指定查询日 → 取「出生地时区的今天」（与 dashaflow 的默认口径一致）
        query_day = datetime.datetime.now(datetime.timezone.utc).astimezone(birth_tz).date()
    # 查询时刻取当地 12:00（避免边界日整天归错），用已解析的偏移量换算回 UTC。
    query_utc = datetime.datetime.combine(
        query_day, datetime.time(12, 0), tzinfo=datetime.timezone.utc
    ) - datetime.timedelta(seconds=offset_seconds)
    current_chain = current_dasha_chain(
        planets["Moon"]["longitude"], birth_utc, query_utc, display_tz=birth_tz
    )

    mahadasha_list = [
        {
            "lord": item["lord"],
            "start": item["full_start"],
            "birth_start": item["start"],
            "end": item["end"],
        }
        for item in dasha_tree
    ]
    dasha_payload = {
        "frame": {
            "epoch": "physical_utc",
            "birth_utc": instant["utc_iso"],
            "birth_local": instant["local_iso"],
            "display_tz": str(birth.tz),
            "utc_offset_at_birth": instant["offset_label"],
            "dst_active": instant["dst_active"],
            "tz_kind": instant["tz_kind"],
            "query_at_local": f"{query_day.isoformat()} 12:00",
            "source": "vedic_native_calculator.build_dasha_tree/current_dasha_chain",
        },
        "current": current_chain,
        "engine_current": {
            "maha": raw_dashas.get("maha"),
            "antar": raw_dashas.get("antar"),
            "pratyantar": raw_dashas.get("pratyantar"),
            "sukshma": raw_dashas.get("sukshma"),
            "prana": raw_dashas.get("prana"),
        },
        "engine_current_note": (
            "dashaflow 内部按传入墙钟起算；固定偏移盘会被换算成 UTC 墙钟，"
            "与物理时刻帧相差整个偏移量。仅作对照，正文一律用 current。"
        ),
        "mahadasha": mahadasha_list,
        "dasha_tree": dasha_tree,
        "yogini_dasha": raw.get("yogini_dasha"),
        "chara_dasha": raw.get("chara_dasha"),
    }

    # Rule sinkdowns (P1.2, mercury_nature, lagna_contrast)
    sinkdowns = calc_rule_sinkdowns(lagna, planets, special_points)

    # Dignity summary
    dignity = {
        p: {"basic": planets[p]["dignity"], "dispositor": SIGN_LORDS[planets[p]["sign"]]}
        for p in PLANET_ORDER[:7]
    }

    meta_raw = raw.get("metadata") or {}
    ayan_key = str(meta_raw.get("ayanamsha_variant", birth.ayanamsha))
    ayan_mode = AYANAMSHA_DISPLAY.get(ayan_key, str(meta_raw.get("ayanamsha", birth.ayanamsha)).upper())

    payload: dict[str, Any] = {
        "metadata": {
            "calculator": "vedic-astro-dashaflow-v2",
            "dashaflow_version": meta_raw.get("dashaflow_version"),
            "swe_version": meta_raw.get("swe_version"),
            "birth_date": dob_str,
            "birth_time": f"{birth.hour:02d}:{birth.minute:02d}" if birth.second == 0 else time_str,
            "place": birth.place,
            "lat": birth.lat,
            "lon": birth.lon,
            "timezone": birth.tz,
            "timezone_label": tz_label,
            "time_precision": birth.time_precision,
            "time_source": birth.time_source,
            "gender": birth.gender,
            "relationship": birth.relationship,
            "ayanamsa_mode": ayan_mode,
            "ayanamsha_mode": ayan_mode,
            "ayanamsha_key": ayan_key,
            "node_mode": "Mean Node",
            "ephemeris_accuracy": meta_raw.get("ephemeris_accuracy"),
            "ephemeris_path": ephe_path,
            "ephemeris_source": ephe_source,
            "query_date": meta_raw.get("query_date"),
            "calc_errors": calc_errors,
            "dasha_frame": "physical_utc",
            "birth_utc": instant["utc_iso"],
            "birth_local": instant["local_iso"],
            "timezone_offset": instant["offset_label"],
            "dst_active": instant["dst_active"],
        },
        "ayanamsa": float(meta_raw.get("ayanamsha_degrees", 0.0)),
        "panchang": raw.get("panchang"),
        "lagna": lagna,
        "planets": planets,
        "house_lords": house_lords,
        "karakas": calc_chara_karakas(planets, raw.get("jaimini_karakas") or {}),
        "dignity": dignity,
        "graha_drishti": calc_graha_drishti(planets),
        "special_points": special_points,
        "sav": sav,
        "sav_by_house": sav_by_house,
        "bav": bav,
        "sodhita_ashtakavarga": raw.get("sodhita_ashtakavarga"),
        "ashtakavarga_status": ashtakavarga_status,
        "shadbala": raw.get("shadbala"),
        "vimshopaka": raw.get("vimshopaka"),
        "dasha": dasha_payload,
        "divisional_charts": divisional_charts,
        "divisional_status": {"ok": bool(divisional_charts), "error": None},
        "sensitivity": sensitivity,
        "yogas": raw.get("yogas") or [],
        "kaal_sarpa": raw.get("kaal_sarpa"),
        "graha_yuddha": raw.get("graha_yuddha"),
        "gandanta": raw.get("gandanta"),
        **sinkdowns,
    }
    # v4 封装层兜底（1L Raja Yoga / Parivartana 分类 / Pushkara / sb_strict / D9 复合尊贵）
    apply_fixes(payload)
    payload["validation"] = validate_payload(payload)
    return payload


def format_south_indian_svg(chart: dict[str, Any], varga: str = "D1", title: str | None = None) -> str:
    """用原生 SVG 绘制南印度式星盘，保持与现有测试完全兼容并支持 D1/D9 等分盘。"""
    width = 760
    margin = 24
    cell = (width - margin * 2) / 4
    positions = {
        0: (1, 0), 1: (2, 0), 2: (3, 0), 3: (3, 1),
        4: (3, 2), 5: (3, 3), 6: (2, 3), 7: (1, 3),
        8: (0, 3), 9: (0, 2), 10: (0, 1), 11: (0, 0),
    }

    is_d1 = varga.upper() == "D1"
    placements: dict[int, list[str]] = {idx: [] for idx in range(12)}
    if is_d1:
        lagna_idx = int(chart["lagna"]["sign_idx"])
        placements[lagna_idx].append("上升 " + chart["lagna"]["deg_str"])
        for name in PLANET_ORDER:
            body = chart["planets"][name]
            label = f"{PLANET_ZH[name]} {body['deg_str']}"
            if body.get("retrograde") and name not in {"Rahu", "Ketu"}:
                label += " ℞"
            placements[int(body["sign_idx"])].append(label)
    else:
        dchart = (chart.get("divisional_charts") or {}).get(varga.upper(), {})
        lagna_idx = int((dchart.get("Lagna") or chart["lagna"])["sign_idx"])
        placements[lagna_idx].append("上升")
        for name in PLANET_ORDER:
            if name in dchart:
                label = PLANET_ZH[name]
                if chart["planets"][name].get("retrograde") and name not in {"Rahu", "Ketu"}:
                    label += " ℞"
                placements[int(dchart[name]["sign_idx"])].append(label)

    chart_title = title or f"南印度式 {varga.upper()} 星盘"
    center_label = "D1 Rāśi" if is_d1 else f"{varga.upper()} 分盘"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" '
        f'width="{width}" height="{width}" viewBox="0 0 {width} {width}">',
        f'<title id="title">{html.escape(chart_title)}</title>',
        '<desc id="desc">依据出生信息计算的十二星座与行星落点图</desc>',
        '<rect width="100%" height="100%" fill="#fffdf8"/>',
        '<style>text{font-family:"Noto Sans CJK SC","Microsoft YaHei",sans-serif;fill:#27231f}'
        '.sign{font-size:15px;font-weight:700}.body{font-size:14px}.center{font-size:17px;font-weight:700}'
        '.sub{font-size:12px;fill:#665e54}</style>',
    ]
    for sign_idx, (col, row) in positions.items():
        x = margin + col * cell
        y = margin + row * cell
        fill = "#f6e8cf" if sign_idx == lagna_idx else "#fffdf8"
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell:.1f}" height="{cell:.1f}" '
            f'fill="{fill}" stroke="#76644d" stroke-width="1.5"/>'
        )
        parts.append(f'<text class="sign" x="{x + 10:.1f}" y="{y + 24:.1f}">{SIGN_ZH[sign_idx]}（{sign_idx + 1}）</text>')
        for line_idx, label in enumerate(placements[sign_idx]):
            safe_label = html.escape(label, quote=True)
            parts.append(f'<text class="body" x="{x + 10:.1f}" y="{y + 49 + line_idx * 20:.1f}">{safe_label}</text>')

    center_x = margin + cell
    center_y = margin + cell
    parts.append(
        f'<rect x="{center_x:.1f}" y="{center_y:.1f}" width="{cell * 2:.1f}" height="{cell * 2:.1f}" '
        'fill="#f4f0e8" stroke="#76644d" stroke-width="1.5"/>'
    )
    parts.append(f'<text class="center" text-anchor="middle" x="{width / 2}" y="{width / 2 - 18}">{html.escape(center_label)}</text>')
    meta = chart["metadata"]
    birth_text = html.escape(f"{meta['birth_date']} {meta['birth_time']} · {meta['place']}", quote=True)
    parts.append(f'<text class="sub" text-anchor="middle" x="{width / 2}" y="{width / 2 + 10}">{birth_text}</text>')
    ayan_lbl = meta.get("ayanamsa_mode") or meta.get("ayanamsha_mode") or ""
    ayanamsa = html.escape(f"Ayanāṃśa {chart['ayanamsa']:.4f}° · {ayan_lbl}", quote=True)
    parts.append(f'<text class="sub" text-anchor="middle" x="{width / 2}" y="{width / 2 + 33}">{ayanamsa}</text>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def format_north_indian_svg(chart: dict[str, Any], varga: str = "D1", title: str | None = None) -> str:
    """用原生 SVG 绘制北印度式菱形星盘（支持 D1 与 D9 等分盘）。"""
    size = 760
    margin = 24
    w = size - margin * 2
    h = size - margin * 2
    x0, y0 = margin, margin
    x1, y1 = margin + w, margin + h
    xm, ym = margin + w / 2, margin + h / 2

    house_centers = {
        1: (0.50, 0.25), 2: (0.25, 0.11), 3: (0.11, 0.25), 4: (0.25, 0.50),
        5: (0.11, 0.75), 6: (0.25, 0.89), 7: (0.50, 0.75), 8: (0.75, 0.89),
        9: (0.89, 0.75), 10: (0.75, 0.50), 11: (0.89, 0.25), 12: (0.75, 0.11),
    }
    sign_num_pos = {
        1: (0.50, 0.42), 2: (0.25, 0.20), 3: (0.19, 0.26), 4: (0.42, 0.50),
        5: (0.19, 0.74), 6: (0.25, 0.80), 7: (0.50, 0.58), 8: (0.75, 0.80),
        9: (0.81, 0.74), 10: (0.58, 0.50), 11: (0.81, 0.26), 12: (0.75, 0.20),
    }

    is_d1 = varga.upper() == "D1"
    by_sign: dict[int, list[str]] = {idx: [] for idx in range(12)}
    if is_d1:
        lagna_idx = int(chart["lagna"]["sign_idx"])
        by_sign[lagna_idx].append("上升 " + chart["lagna"]["deg_str"])
        for name in PLANET_ORDER:
            body = chart["planets"][name]
            lbl = f"{PLANET_ZH[name]}{'℞' if body.get('retrograde') and name not in {'Rahu','Ketu'} else ''}"
            by_sign[int(body["sign_idx"])].append(lbl)
    else:
        dchart = (chart.get("divisional_charts") or {}).get(varga.upper(), {})
        lagna_idx = int((dchart.get("Lagna") or chart["lagna"])["sign_idx"])
        by_sign[lagna_idx].append("上升")
        for name in PLANET_ORDER:
            if name in dchart:
                lbl = f"{PLANET_ZH[name]}{'℞' if chart['planets'][name].get('retrograde') and name not in {'Rahu','Ketu'} else ''}"
                by_sign[int(dchart[name]["sign_idx"])].append(lbl)

    chart_title = title or f"北印度式 {varga.upper()} 菱形盘"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" width="{size}" height="{size}" viewBox="0 0 {size} {size}">',
        f'<title>{html.escape(chart_title)}</title>',
        '<rect width="100%" height="100%" fill="#fffdf8"/>',
        '<style>text{font-family:"Noto Sans CJK SC","Microsoft YaHei",sans-serif;fill:#27231f}'
        '.snum{font-size:15px;font-weight:700;fill:#8d5a2b}.body{font-size:15px;font-weight:600}'
        '.cap{font-size:13px;fill:#665e54}</style>',
        f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#fffdf8" stroke="#76644d" stroke-width="2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y1}" stroke="#76644d" stroke-width="1.4"/>',
        f'<line x1="{x1}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#76644d" stroke-width="1.4"/>',
        f'<polygon points="{xm},{y0} {x0},{ym} {xm},{y1} {x1},{ym}" fill="none" stroke="#76644d" stroke-width="1.4"/>',
    ]

    for house in range(1, 13):
        s_idx = (lagna_idx + house - 1) % 12
        sx, sy = sign_num_pos[house]
        parts.append(f'<text class="snum" text-anchor="middle" x="{x0 + sx * w:.1f}" y="{y0 + sy * h + 5:.1f}">{s_idx + 1}</text>')
        items = by_sign[s_idx]
        if not items:
            continue
        cx, cy = house_centers[house]
        rows = [" ".join(items[i : i + 2]) for i in range(0, len(items), 2)]
        top = y0 + cy * h - ((len(rows) - 1) * 18) / 2.0 + 4
        for idx, line in enumerate(rows):
            parts.append(
                f'<text class="body" text-anchor="middle" x="{x0 + cx * w:.1f}" y="{top + idx * 18:.1f}">'
                f'{html.escape(line)}</text>'
            )

    parts.append(
        f'<text class="cap" text-anchor="middle" x="{xm}" y="{size - 6}">'
        f'{html.escape(chart_title)} · 上升 {SIGN_ZH[lagna_idx]}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def markdown_table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines.extend("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows)
    return lines


def format_markdown(chart: dict[str, Any]) -> str:
    meta = chart["metadata"]
    lines: list[str] = []
    if meta.get("calc_errors"):
        lines.append("> **警告：部分计算未完成** — " + "; ".join(meta["calc_errors"]))
        lines.append("")

    lines.append("## 元信息")
    lines.append("```")
    lines.append(f"出生: {meta['birth_date']} {meta['birth_time']} {meta['timezone_label']}")
    lines.append(f"地点: {meta['place']} ({meta['lon']:.4f}, {meta['lat']:.4f})")
    lines.append(f"Ayanamsa: {chart['ayanamsa']:.6f} ({meta['ayanamsha_mode']})")
    lines.append(f"Node模式: {meta['node_mode']}")
    lines.append(f"计算器: {meta['calculator']} (dashaflow {meta.get('dashaflow_version')})")
    if meta.get("ephemeris_accuracy"):
        lines.append(f"星历精度: {meta['ephemeris_accuracy']}")
    if chart.get("sensitivity"):
        s = chart["sensitivity"]
        lines.append(f"±4分钟稳定度: {s.get('verdict')} (Lagna偏移={s.get('lagna_shift_deg')}°, MoonPada稳定={s.get('moon_pada_stable')})")
    lines.append("```")
    lines.append("")

    for key, heading in [("graphic_chart", "D1 图形盘面（南印度式）"), ("north_chart", "D1 图形盘面（北印度式）"), ("d9_chart", "D9 九分盘面（南印度式）")]:
        ginfo = chart.get(key) or {}
        if ginfo.get("output"):
            svg_name = html.escape(ginfo.get("markdown_link", Path(ginfo["output"]).name), quote=True)
            lines.append(f"## {heading}")
            lines.append(f"![{heading}]({svg_name})")
            lines.append("")

    rows = [["Lagna", chart["lagna"]["sign"], 1, chart["lagna"]["deg_str"], "-", "-", chart["lagna"]["d9_sign"], chart["lagna"]["d10_sign"]]]
    for planet in PLANET_ORDER:
        p = chart["planets"][planet]
        rows.append([
            planet, p["sign"], p["house"], p["deg_str"],
            "R" if p["retrograde"] else "D", p["dignity"], p["d9_sign"], p["d10_sign"],
        ])
    lines.append("## D1基础数据（含 D9 / D10）")
    lines.extend(markdown_table(["Body", "Sign", "House", "Degree", "Motion", "Dignity", "D9", "D10"], rows))
    lines.append("")

    # Rule sinkdowns self-check block (P1.2 / mercury_nature / lagna_contrast)
    lp = chart["lunar_phase"]
    mn = chart["mercury_nature"]
    lc = chart["lagna_contrast"]
    nbm = chart["natural_benefic_malefic"]
    lines.append("## 规则下沉自检（P1.2 / 水星吉凶 / 反差信号）")
    lines.append(f"- **P1.2 自然吉凶（含月相）**：{lp['label']}（日月距角 `{lp['diff_deg']}°`）；吉星=`{', '.join(nbm['benefics'])}`；凶星=`{', '.join(nbm['malefics'])}`")
    lines.append(f"- **7e. 水星吉凶（BPHS 3.11）**：**{mn['status']}**（落 {mn['mercury_sign']}，同宫={mn['conjunct_planets'] or '无'}，同宫凶星={mn['conjunct_malefics'] or '无'}）")
    lines.append(f"- **反差信号（4条核验）**：{' / '.join(lc['signals']) if lc['signals'] else '无'}")
    lines.append("")

    nak_rows = [["Lagna", chart["lagna"]["nakshatra"]["name"], chart["lagna"]["nakshatra"]["pada"], chart["lagna"]["nakshatra"]["lord"]]]
    for planet in PLANET_ORDER:
        p = chart["planets"][planet]
        nak_rows.append([planet, p["nakshatra"], p["pada"], p["nakshatra_lord"]])
    lines.append("## Nakshatra")
    lines.extend(markdown_table(["Body", "Nakshatra", "Pada", "Lord"], nak_rows))
    lines.append("")

    # Current 5-level Vimshottari + Mahadasha table (PD tree lives in JSON for dasha_query.py)
    cur = (chart.get("dasha") or {}).get("current") or {}
    lines.append("## Vimshottari Dasha（当前五级 + 120年主运；细查可用 scripts/dasha_query.py）")
    for lvl, lbl in [("maha", "MD 主运"), ("antar", "AD 小运"), ("pratyantar", "PD 三级"), ("sukshma", "SD 四级"), ("prana", "PrD 五级")]:
        it = cur.get(lvl)
        if it:
            lines.append(f"- **{lbl}**：{it['planet']} (`{it['start']}` → `{it['end']}`)")
    md_rows = [[m["lord"], m["start"], m["end"]] for m in (chart.get("dasha") or {}).get("mahadasha", [])]
    if md_rows:
        lines.append("")
        lines.extend(markdown_table(["Mahadasha", "Start", "End"], md_rows))
    lines.append("")

    if chart.get("shadbala"):
        lines.append("## Shadbala 六重力量")
        sb_rows = []
        for p in PLANET_ORDER[:7]:
            sb = chart["shadbala"][p]
            sb_rows.append([p, round(sb["total_shashtiamshas"], 1), round(sb["total_rupas"], 2), round(sb["strength_ratio"], 2), "PASS" if sb["is_strong"] else "LOW"])
        lines.extend(markdown_table(["Planet", "Shashtiamshas", "Rupas", "Ratio", "Status"], sb_rows))
        lines.append("")

    if chart.get("sav"):
        lines.append("## SAV")
        lines.extend(markdown_table([*SIGN_ABBR, "Total"], [[*(chart["sav"].get(sign, "") for sign in SIGNS), sum(chart["sav"].values())]]))
        lines.append("")

    if chart.get("bav"):
        lines.append("## BAV")
        bav_rows = []
        for planet in BAV_ROW_CONSTANTS:
            row = chart["bav"].get(planet, {})
            values = [row.get(sign, "") for sign in SIGNS]
            bav_rows.append([planet, *values, sum(int(v) for v in values if v != "")])
        lines.extend(markdown_table(["Planet", *SIGN_ABBR, "Row"], bav_rows))
        lines.append("")

    lines.append("## Jaimini 7K & 特殊点位")
    for role, p, deg in chart["karakas"]["7k"]:
        lines.append(f"- **{role}**: {p} ({deg:.2f}°)")
    sp = chart["special_points"]
    if "AL" in sp:
        lines.append(f"- **AL (Arudha Lagna)**: {sp['AL']['sign']} (第 {sp['AL']['house']} 宫)")
    if "UL" in sp:
        lines.append(f"- **UL (Upapada Lagna)**: {sp['UL']['sign']} (第 {sp['UL']['house']} 宫, 第2宫={sp['UL'].get('second_from_ul', '')})")
    promoted_codes = [c for c in ("A3", "A4", "A6", "A7", "A9", "A10", "A11") if c in sp]
    if promoted_codes:
        pada_parts = [f"{c}={sp[c]['sign']}(第{sp[c]['house']}宫)" for c in promoted_codes]
        lines.append(f"- **关键 Arudha Padas**: {', '.join(pada_parts)}")
    if "indu_lagna" in sp:
        indu = sp["indu_lagna"]
        lines.append(
            f"- **Indu Lagna (财富上升)**: {indu['sign']} (第 {indu['house']} 宫, 宫主 {indu['lord']}, Kala={indu['kalas_total']} mod 12={indu['remainder']})"
        )
    if "beeja_sphuta" in sp and "kshetra_sphuta" in sp:
        bs, ks = sp["beeja_sphuta"], sp["kshetra_sphuta"]
        lines.append(
            f"- **Beeja Sphuta (男方生育点)**: {bs['sign']} {bs['deg_str']} ({bs['sign_polarity']}, D9={bs['navamsha_sign']} {bs['navamsha_polarity']}, 宿={bs['nakshatra']['name']})"
        )
        lines.append(
            f"- **Kshetra Sphuta (女方生育点)**: {ks['sign']} {ks['deg_str']} ({ks['sign_polarity']}, D9={ks['navamsha_sign']} {ks['navamsha_polarity']}, 宿={ks['nakshatra']['name']})"
        )
    lines.append("")

    lines.append("## 校验结果")
    lines.append("```json")
    lines.append(json.dumps(chart["validation"], ensure_ascii=False, indent=2, sort_keys=True))
    lines.append("```")
    return "\n".join(lines) + "\n"


_BIRTH_RE = re.compile(
    r"^\s*(\d{4})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})\s*(?:日)?\s*(?:[T\s,]+)?(\d{1,2})\s*[:点时]\s*(\d{1,2})\s*(?:分)?(?:\s*[:分]?\s*(\d{1,2})\s*(?:秒)?)?\s*$"
)


def parse_birth_args(args: argparse.Namespace) -> BirthInput:
    if getattr(args, "birth", None):
        m = _BIRTH_RE.match(args.birth)
        if not m:
            raise SystemExit(f"--birth format error: {args.birth!r}")
        year, month, day, hour, minute, sec = [int(x) if x is not None else 0 for x in m.groups()]
    else:
        if not args.date or not args.time:
            raise SystemExit("Provide --birth or both --date (YYYY-MM-DD) and --time (HH:MM[:SS]).")
        try:
            year, month, day = [int(part) for part in args.date.split("-")]
            tparts = [int(part) for part in args.time.split(":")]
            hour, minute = tparts[0], tparts[1]
            sec = tparts[2] if len(tparts) > 2 else 0
        except ValueError as exc:
            raise SystemExit("--date must be YYYY-MM-DD and --time must be HH:MM[:SS]") from exc

    loc = resolve_location(
        place=args.place,
        lat=args.lat,
        lon=args.lon,
        tz=args.tz,
        offline=getattr(args, "offline", False),
    )
    return BirthInput(
        year=year, month=month, day=day, hour=hour, minute=minute, second=sec,
        lat=loc.lat, lon=loc.lon, tz=loc.timezone, place=loc.display_name,
        time_precision=args.time_precision, time_source=args.time_source,
        gender=args.gender, relationship=args.relationship,
        ayanamsha=args.ayanamsha, query_date=args.query_date, ephe_path=args.ephe_path,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Native Vedic chart calculator (dashaflow + 省县乡)")
    parser.add_argument("--birth", help="Birth datetime, e.g. '1990-05-15 14:30'")
    parser.add_argument("--date", help="Birth date, YYYY-MM-DD")
    parser.add_argument("--time", help="Birth local clock time, HH:MM[:SS]")
    parser.add_argument("--lat", type=float, help="Birth latitude")
    parser.add_argument("--lon", type=float, help="Birth longitude")
    parser.add_argument("--tz", help="IANA timezone or offset, e.g. Asia/Shanghai or +08:00")
    parser.add_argument("--place", help="省+县(区/县级市)+乡(镇/街道) or coordinates when --lat/--lon omitted")
    parser.add_argument("--ayanamsha", default="true_citra", help="Ayanamsha variant (default: true_citra; or lahiri/raman/krishnamurti)")
    parser.add_argument("--query-date", default=None, help="Target date YYYY-MM-DD for current Dasha")
    parser.add_argument("--ephe-path", default="",
                        help="Swiss Ephemeris .se1 目录；留空则按 VEDIC_EPHE_PATH 与默认候选路径探测，"
                             "全部缺失时回退 Moshier reduced")
    parser.add_argument("--gender", default="")
    parser.add_argument("--relationship", default="")
    parser.add_argument("--time-precision", default="exact_to_minute")
    parser.add_argument("--time-source", default="unspecified")
    parser.add_argument("--offline", action="store_true", help="Disable online geocoding")
    parser.add_argument("--output", default=None, help="Markdown output path（不指定则打印到 stdout）")
    parser.add_argument("--json-output", default=None, help="JSON output path（不指定则不写盘）")
    parser.add_argument("--chart-svg-output", default=None, help="South Indian D1 SVG output path (不指定则不写盘)")
    parser.add_argument("--north-svg-output", default=None, help="Optional North Indian D1 SVG output path")
    parser.add_argument("--d9-svg-output", default=None, help="Optional South Indian D9 SVG output path")
    parser.add_argument("--require-ashtakavarga", action="store_true", help="Fail if SAV/BAV cannot be calculated")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        birth = parse_birth_args(args)
        chart = calculate_chart(birth, require_ashtakavarga=args.require_ashtakavarga)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    markdown_path = Path(args.output) if args.output else None
    if markdown_path is not None:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
    link_base = (markdown_path.parent if markdown_path is not None else Path.cwd())

    svg_path = Path(args.chart_svg_output) if args.chart_svg_output else None
    if svg_path is not None:
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        chart["graphic_chart"] = {
            "style": "South Indian", "format": "SVG", "output": args.chart_svg_output,
            "markdown_link": os.path.relpath(svg_path.resolve(), link_base.resolve()).replace("\\", "/"),
        }
        svg_path.write_text(format_south_indian_svg(chart, "D1"), encoding="utf-8")

    if args.north_svg_output:
        nsvg_path = Path(args.north_svg_output)
        nsvg_path.parent.mkdir(parents=True, exist_ok=True)
        chart["north_chart"] = {
            "style": "North Indian", "format": "SVG", "output": args.north_svg_output,
            "markdown_link": os.path.relpath(nsvg_path.resolve(), link_base.resolve()).replace("\\", "/"),
        }
        nsvg_path.write_text(format_north_indian_svg(chart, "D1"), encoding="utf-8")

    if args.d9_svg_output:
        d9_path = Path(args.d9_svg_output)
        d9_path.parent.mkdir(parents=True, exist_ok=True)
        chart["d9_chart"] = {
            "style": "South Indian", "format": "SVG", "output": args.d9_svg_output,
            "markdown_link": os.path.relpath(d9_path.resolve(), link_base.resolve()).replace("\\", "/"),
        }
        d9_path.write_text(format_south_indian_svg(chart, "D9"), encoding="utf-8")

    markdown_text = format_markdown(chart)
    if markdown_path is not None:
        markdown_path.write_text(markdown_text, encoding="utf-8")
    if args.json_output:
        jpath = Path(args.json_output)
        jpath.parent.mkdir(parents=True, exist_ok=True)
        jpath.write_text(json.dumps(chart, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    if markdown_path is not None:
        print(f"Wrote {args.output}")
    else:
        print(markdown_text)
    if svg_path is not None:
        print(f"Wrote {args.chart_svg_output}")
    else:
        print("SVG 未写出（未指定 --chart-svg-output；v4 起不再默认写 CWD）")
    if args.json_output:
        print(f"Wrote {args.json_output}")
    sav_check = chart["validation"].get("sav_total")
    if sav_check:
        print(f"SAV total: {sav_check['total']} ok={sav_check['ok']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
