#!/usr/bin/env python3
"""Cross-platform birth location and timezone resolution for vedic-astro.

Rules:
1. When ``--lat`` and ``--lon`` (or coordinate string in ``--place``) are provided,
   accepts them directly and resolves IANA timezone conservatively (or via ``--tz``).
2. When only a Chinese text address is provided in ``--place``, strictly enforces
   ``省 + 县（区/县级市）+ 乡（镇/街道）`` hierarchy (rejecting province-only,
   city-only, or district-only inputs), then geocodes via OpenStreetMap Nominatim
   and verifies the returned granularity is finer than city/district.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone


@dataclass(frozen=True)
class ResolvedLocation:
    """Normalized geographic coordinates and IANA/UTC timezone."""

    display_name: str
    lat: float
    lon: float
    timezone: str
    source: str


_COORD_RE = re.compile(
    r"^\s*([+-]?\d+(?:\.\d+)?)\s*[°]?\s*([NnSs])?\s*[,;\s]\s*([+-]?\d+(?:\.\d+)?)\s*[°]?\s*([EeWw])?\s*$"
)
_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)

_CN_PROV_PREFIXES = (
    "黑龙江省", "黑龙江",
    "内蒙古自治区", "内蒙古",
    "新疆维吾尔自治区", "新疆",
    "广西壮族自治区", "广西",
    "宁夏回族自治区", "宁夏",
    "西藏自治区", "西藏",
    "香港特别行政区", "香港",
    "澳门特别行政区", "澳门",
    "北京市", "北京", "上海市", "上海", "天津市", "天津", "重庆市", "重庆",
    "河北省", "河北", "山西省", "山西", "辽宁省", "辽宁",
    "吉林省", "吉林", "江苏省", "江苏", "浙江省", "浙江",
    "安徽省", "安徽", "福建省", "福建", "江西省", "江西",
    "山东省", "山东", "河南省", "河南", "湖北省", "湖北",
    "湖南省", "湖南", "广东省", "广东", "海南省", "海南",
    "四川省", "四川", "贵州省", "贵州", "云南省", "云南",
    "陕西省", "陕西", "甘肃省", "甘肃", "青海省", "青海",
    "台湾省", "台湾",
)

_PREFECTURE_ONLY_CITIES = frozenset({
    "石家庄市", "太原市", "呼和浩特市", "沈阳市", "大连市", "长春市", "吉林市", "哈尔滨市",
    "南京市", "无锡市", "徐州市", "常州市", "苏州市", "南通市", "扬州市",
    "杭州市", "宁波市", "温州市", "绍兴市", "合肥市", "福州市", "厦门市", "泉州市",
    "南昌市", "济南市", "青岛市", "烟台市", "郑州市", "洛阳市", "武汉市", "长沙市",
    "广州市", "深圳市", "珠海市", "佛山市", "南宁市", "海口市", "成都市", "绵阳市",
    "贵阳市", "昆明市", "拉萨市", "西安市", "兰州市", "西宁市", "银川市", "乌鲁木齐市",
})

_CN_ADMIN_HIERARCHY_RE = re.compile(
    r"^(?:(?P<pref>.+?(?:自治州|地区|盟|市)))?"
    r"(?P<county>.+?(?:自治县|自治旗|区|县|旗|林区|特区|市))"
    r"(?P<town>.+?(?:街道办事处|街道办|街道|镇|乡|苏木))"
    r"(?P<tail>.*)$"
)

_FINE_ADDR_KEYS = frozenset({
    "suburb", "quarter", "neighbourhood", "neighborhood", "town", "village",
    "hamlet", "isolated_dwelling", "road", "pedestrian", "footway", "house_number",
    "building", "amenity", "hospital", "office", "subdistrict", "borough", "city_district",
})

_COARSE_ADDR_TYPES = frozenset({
    "country", "state", "region", "province", "state_district", "county", "city", "municipality",
})


def parse_coord_pair(place: str) -> tuple[float, float] | None:
    """Parse ``"39.9767, 116.3123"`` or ``"39.98N, 116.31E"`` into ``(lat, lon)``."""
    m = _COORD_RE.match(place)
    if not m:
        return None
    lat = float(m.group(1))
    ns = (m.group(2) or "").upper()
    lon = float(m.group(3))
    ew = (m.group(4) or "").upper()
    if ns == "S":
        lat = -abs(lat)
    if ew == "W":
        lon = -abs(lon)
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"经纬度超出范围: lat={lat}, lon={lon}")
    return lat, lon


def validate_fine_place_input(place: str) -> None:
    """Enforce ``省 + 县（区/县级市）+ 乡（镇/街道）`` for Chinese text inputs."""
    cleaned = re.sub(r"\s+", " ", place.strip())
    if not cleaned:
        raise ValueError("出生地点不能为空。")

    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in cleaned)
    if has_cjk:
        compact = re.sub(r"[\s,，、/]+", "", cleaned)
        if compact.startswith("吉林市"):
            raise ValueError(
                f"地点格式不完整：'{place}' 缺少省级前缀。"
                "请按「省 + 县(区/县级市) + 乡(镇/街道)」格式输入（例如 '吉林省吉林市船营区...'）。"
            )
        matched_prov = next((p for p in _CN_PROV_PREFIXES if compact.startswith(p)), None)
        if not matched_prov:
            raise ValueError(
                f"地点格式不符合要求：'{place}' 必须以省/直辖市/自治区开头，"
                "输入格式为「省 + 县（区/县级市）+ 乡（镇/街道）」，"
                "例如 '四川省平武县南坝镇'、'北京市海淀区中关村街道'、'云南省大理市喜洲镇'（或直接传经纬度）。"
            )
        rest = compact[len(matched_prov) :]
        m = _CN_ADMIN_HIERARCHY_RE.match(rest) if rest else None
        if not m:
            raise ValueError(
                f"地点精度不足：'{place}' 不符合「省 + 县（区/县级市）+ 乡（镇/街道）」格式。"
                "例如 '北京市海淀区中关村街道'、'广东省深圳市南山区粤海街道'、'四川省平武县南坝镇'、'云南省大理市喜洲镇'。"
            )
        if not m.group("pref") and m.group("county") in _PREFECTURE_ONLY_CITIES:
            raise ValueError(
                f"地点缺少区/县层级：'{place}' 中的 '{m.group('county')}' 为地级市，请补充下辖的区/县"
                "（如 '广东省深圳市南山区粤海街道'）。"
            )
    else:
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        has_street_hint = bool(
            re.search(
                r"\d|\b(st|street|rd|road|ave|avenue|blvd|lane|ln|dr|drive|way|town|village|ward|ku|district)\b",
                cleaned,
                re.I,
            )
        )
        if len(parts) < 3 and not has_street_hint:
            raise ValueError(
                f"地点精度不足：'{place}' 过粗。英文地址请提供街道/社区级明细（如 'Jingumae, Shibuya-ku, Tokyo'），或直接传入经纬度。"
            )


def infer_timezone_from_coords(lat: float, lon: float) -> str | None:
    """Conservative offline IANA timezone inference avoiding cross-border overlaps."""
    if 21.8 <= lat <= 25.4 and 119.3 <= lon <= 122.1:
        return "Asia/Taipei"
    if 22.1 <= lat <= 22.6 and 113.4 <= lon <= 114.5:
        return "Asia/Hong_Kong"
    if (
        (23.0 <= lat <= 42.0 and 98.0 <= lon <= 123.5)
        or (35.0 <= lat <= 50.0 and 75.0 <= lon <= 123.5)
        or (43.2 <= lat <= 53.6 and 120.0 <= lon <= 135.1)
    ):
        return "Asia/Shanghai"
    if 8.0 <= lat <= 26.5 and 72.5 <= lon <= 86.0:
        return "Asia/Kolkata"
    if 31.0 <= lat <= 45.5 and 130.0 <= lon <= 146.0:
        return "Asia/Tokyo"
    return None


def _lookup_timezone_online(lat: float, lon: float, timeout: float = 8.0) -> str | None:
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat:.6f}&longitude={lon:.6f}"
        "&timezone=auto&forecast_days=1"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "vedic-astro/1.5"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        tz = payload.get("timezone")
        return str(tz) if tz else None
    except Exception:
        return None


def _is_fine_nominatim_result(item: dict) -> bool:
    addresstype = str(item.get("addresstype") or "").lower()
    addr = item.get("address") or {}
    addr_keys = {str(k).lower() for k in addr.keys()}
    if addr_keys & _FINE_ADDR_KEYS:
        return True
    if addresstype and addresstype not in _COARSE_ADDR_TYPES:
        return True
    return False


def _geocode_street_online(place: str, timeout: float = 10.0) -> ResolvedLocation:
    encoded = urllib.parse.quote(place.strip())
    url = (
        f"https://nominatim.openstreetmap.org/search?q={encoded}"
        "&format=jsonv2&addressdetails=1&limit=5&accept-language=zh-CN"
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "vedic-astro/1.5 (jyotish-cli)", "Connection": "close"},
    )
    results = None
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                results = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.8)
    if results is None:
        raise ValueError(
            f"街道/乡镇地理编码请求失败（{last_exc}）。如处于离线环境，请直接传入经纬度坐标。"
        ) from last_exc

    if not results:
        raise ValueError(
            f"未检索到细粒度地址 '{place}'。请检查省县（区/县级市）乡（镇/街道）名称是否完整，或直接传入经纬度。"
        )

    fine_matches = [r for r in results if _is_fine_nominatim_result(r)]
    if not fine_matches:
        top = results[0]
        raise ValueError(
            f"地址 '{place}' 仅匹配到粗粒度行政区（addresstype={top.get('addresstype')}: "
            f"{top.get('display_name')}），未精确到街道/乡镇级别，拒绝出盘。"
        )

    best = fine_matches[0]
    lat = float(best["lat"])
    lon = float(best["lon"])
    addr = best.get("address") or {}
    cc = str(addr.get("country_code") or "").lower()

    if cc == "cn":
        tz = "Asia/Shanghai"
    elif cc == "tw":
        tz = "Asia/Taipei"
    elif cc == "hk":
        tz = "Asia/Hong_Kong"
    elif cc == "mo":
        tz = "Asia/Macau"
    else:
        tz = infer_timezone_from_coords(lat, lon) or _lookup_timezone_online(lat, lon)

    if not tz:
        raise ValueError(
            f"已定位到 '{best.get('display_name')}' ({lat:.4f}, {lon:.4f})，但无法自动确定 IANA 时区，请显式传入 --tz。"
        )

    return ResolvedLocation(
        display_name=str(best.get("display_name") or place),
        lat=lat,
        lon=lon,
        timezone=tz,
        source="nominatim-street-online",
    )


def normalize_timezone_and_datetime(
    dob: str, time_str: str, tz_input: str
) -> tuple[str, str, str, str]:
    """Normalize IANA timezone or fixed offset into ``(dob, time_hms, iana_tz, tz_label)``."""
    import pytz

    tz_clean = tz_input.strip()
    m = _OFFSET_RE.match(tz_clean)
    if not m:
        pytz.timezone(tz_clean)
        hms = time_str if len(time_str) == 8 else f"{time_str}:00"
        return dob, hms, tz_clean, tz_clean

    sign = 1 if m.group(1) == "+" else -1
    hours = int(m.group(2))
    minutes = int(m.group(3) or 0)
    offset = dt_timezone(timedelta(minutes=sign * (hours * 60 + minutes)))
    hms = time_str if len(time_str) == 8 else f"{time_str}:00"
    local_dt = datetime.strptime(f"{dob} {hms}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=offset)
    utc_dt = local_dt.astimezone(dt_timezone.utc)
    label = f"UTC{m.group(1)}{hours:02d}:{minutes:02d}"
    return utc_dt.strftime("%Y-%m-%d"), utc_dt.strftime("%H:%M:%S"), "UTC", label


def resolve_tzinfo(tz_input: str):
    """把 IANA 时区名或固定偏移解析成 tzinfo。

    Returns ``(tzinfo, kind)``，``kind`` ∈ ``{"iana", "offset"}``。
    """
    tz_clean = (tz_input or "").strip()
    if not tz_clean:
        raise ValueError("时区不能为空：请提供 IANA 时区名（如 Asia/Shanghai）或固定偏移（如 +08:00）。")
    m = _OFFSET_RE.match(tz_clean)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        minutes = int(m.group(3) or 0)
        return dt_timezone(timedelta(minutes=sign * (hours * 60 + minutes))), "offset"
    import pytz

    return pytz.timezone(tz_clean), "iana"


def resolve_birth_instant(dob: str, time_hms: str, tz_input: str) -> dict:
    """把「记录墙钟 + 时区」解析成**绝对时刻**（v4 Dasha 参考帧）。

    IANA 时区与等效固定偏移必须给出同一个 ``utc`` 时刻；
    夏令时重叠（重复的钟点）取先发生的一次，缺口（不存在的钟点）按夏令时侧解释，
    两种异常都通过 ``ambiguous`` / ``nonexistent`` 显式上报。
    """
    tz, kind = resolve_tzinfo(tz_input)
    hms = time_hms if len(time_hms) == 8 else f"{time_hms}:00"
    naive = datetime.strptime(f"{dob} {hms}", "%Y-%m-%d %H:%M:%S")
    ambiguous = False
    nonexistent = False
    if kind == "iana":
        import pytz

        try:
            local = tz.localize(naive, is_dst=None)
        except pytz.AmbiguousTimeError:
            ambiguous = True
            local = tz.localize(naive, is_dst=True)
        except pytz.NonExistentTimeError:
            nonexistent = True
            local = tz.localize(naive, is_dst=True)
    else:
        local = naive.replace(tzinfo=tz)

    utc = local.astimezone(dt_timezone.utc)
    offset = local.utcoffset() or timedelta(0)
    total_min = int(offset.total_seconds() // 60)
    sign = "+" if total_min >= 0 else "-"
    total_min = abs(total_min)
    dst = local.dst() or timedelta(0)
    return {
        "utc": utc,
        "local": local,
        "tz_kind": kind,
        "offset_label": f"{sign}{total_min // 60:02d}:{total_min % 60:02d}",
        "utc_iso": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "local_iso": local.strftime("%Y-%m-%dT%H:%M:%S"),
        "offset_seconds": int(offset.total_seconds()),
        "dst_active": bool(dst and dst.total_seconds()),
        "ambiguous": ambiguous,
        "nonexistent": nonexistent,
    }


def resolve_location(
    place: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    tz: str | None = None,
    offline: bool = False,
) -> ResolvedLocation:
    """Resolve location from explicit coordinates or ``省县乡`` street/township address."""
    if lat is not None or lon is not None:
        if lat is None or lon is None:
            raise ValueError("必须同时提供纬度 (--lat) 和经度 (--lon)。")
        resolved_tz = tz or infer_timezone_from_coords(lat, lon)
        if not resolved_tz and not offline:
            resolved_tz = _lookup_timezone_online(lat, lon)
        if not resolved_tz:
            raise ValueError(
                f"无法从坐标 ({lat}, {lon}) 自动推断 IANA 时区，请显式传入 --tz（例如 Asia/Shanghai 或 +08:00）。"
            )
        return ResolvedLocation(
            display_name=place or f"{lat:.4f}, {lon:.4f}",
            lat=float(lat),
            lon=float(lon),
            timezone=resolved_tz,
            source="explicit-coords",
        )

    if not place or not place.strip():
        raise ValueError("请提供符合「省+县(区/县级市)+乡(镇/街道)」的出生地点，或直接提供 --lat / --lon。")

    raw = place.strip()
    coords = parse_coord_pair(raw)
    if coords is not None:
        c_lat, c_lon = coords
        resolved_tz = tz or infer_timezone_from_coords(c_lat, c_lon)
        if not resolved_tz and not offline:
            resolved_tz = _lookup_timezone_online(c_lat, c_lon)
        if not resolved_tz:
            raise ValueError(
                f"无法从坐标 ({c_lat}, {c_lon}) 自动推断时区，请同时传入 --tz（例如 Asia/Shanghai）。"
            )
        return ResolvedLocation(
            display_name=f"{c_lat:.4f}, {c_lon:.4f}",
            lat=c_lat,
            lon=c_lon,
            timezone=resolved_tz,
            source="parsed-coords",
        )

    validate_fine_place_input(raw)

    if offline:
        raise ValueError(
            f"当前为 --offline 模式，街道/乡镇地名 '{raw}' 无法离线精确解析；请取消 --offline 或直接传入经纬度。"
        )

    loc = _geocode_street_online(raw)
    if tz:
        return ResolvedLocation(
            display_name=loc.display_name,
            lat=loc.lat,
            lon=loc.lon,
            timezone=tz,
            source=loc.source,
        )
    return loc
