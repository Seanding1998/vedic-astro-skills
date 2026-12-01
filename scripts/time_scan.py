#!/usr/bin/env python3
"""Birth-time rectification scanner (D1/D9/D10 Lagna + Moon Pada + transition timestamps).

Aligns with IANA timezones (handling historical DST transitions properly) and
uses binary search down to 1-second resolution on D1/D9/D10 sign boundaries.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Any

import dashaflow
import pytz

from location_resolver import resolve_location
from vedic_native_calculator import SIGNS, degree_label, nakshatra_for

_NUM_TZ_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def _cast_at_local_dt(
    local_naive: datetime,
    tz_obj: pytz.BaseTzInfo,
    lat: float,
    lon: float,
    ayanamsha: str,
    ephe_path: str = "",
) -> dict[str, Any]:
    aware = tz_obj.localize(local_naive, is_dst=None)
    utc_dt = aware.astimezone(dt_timezone.utc)
    chart = dashaflow.cast_chart(
        dob=utc_dt.strftime("%Y-%m-%d"),
        time=utc_dt.strftime("%H:%M:%S"),
        lat=lat,
        lon=lon,
        timezone="UTC",
        ephe_path=ephe_path,
        ayanamsha=ayanamsha,
    )
    lagna = chart["lagna"]
    moon = chart["planets"]["Moon"]
    d1_idx = SIGNS.index(lagna["sign"])
    moon_lon = SIGNS.index(moon["sign"]) * 30.0 + float(moon.get("degree_precise", moon["degree"]))
    nak = nakshatra_for(moon_lon)
    maha = (chart.get("dashas") or {}).get("maha") or {}
    return {
        "local_time": local_naive.strftime("%Y-%m-%d %H:%M:%S"),
        "utc_offset": aware.strftime("%z"),
        "is_dst": bool(aware.dst() and aware.dst().total_seconds()),
        "d1": lagna["sign"],
        "d1_deg": round(float(lagna["degree"]), 4),
        "d1_deg_str": degree_label(float(lagna["degree"])),
        "d9": lagna["d9_sign"],
        "d10": lagna["d10_sign"],
        "d4": lagna["d4_sign"],
        "moon_nak": f"{nak['name']} P{nak['pada']}",
        "maha_now": maha.get("planet"),
        "_d1_idx": d1_idx,
    }


def _find_exact_transition(
    t_lo: datetime,
    t_hi: datetime,
    field: str,
    tz_obj: pytz.BaseTzInfo,
    lat: float,
    lon: float,
    ayanamsha: str,
    ephe_path: str,
) -> str:
    """Binary search down to 1 second for sign change of ``field`` ('d1'|'d9'|'d10')."""
    val_lo = _cast_at_local_dt(t_lo, tz_obj, lat, lon, ayanamsha, ephe_path)[field]
    while (t_hi - t_lo).total_seconds() > 1.0:
        mid = t_lo + timedelta(seconds=(t_hi - t_lo).total_seconds() / 2.0)
        mid = mid.replace(microsecond=0)
        if mid <= t_lo:
            break
        val_mid = _cast_at_local_dt(mid, tz_obj, lat, lon, ayanamsha, ephe_path)[field]
        if val_mid == val_lo:
            t_lo = mid
        else:
            t_hi = mid
    return t_hi.strftime("%Y-%m-%d %H:%M:%S")


def scan_birth_window(
    dob: str,
    center_time: str,
    lat: float,
    lon: float,
    tz_name: str,
    *,
    window_minutes: int = 30,
    step_minutes: int = 1,
    ayanamsha: str = "true_citra",
    ephe_path: str = "",
) -> dict[str, Any]:
    if _NUM_TZ_RE.match(tz_name.strip()):
        raise ValueError(
            f"time_scan 不接受纯数字偏移 '{tz_name}'，请传入标准 IANA 时区名（如 Asia/Shanghai）或 Etc/GMT-8。"
        )
    tz_obj = pytz.timezone(tz_name.strip())
    hms = center_time if len(center_time) == 8 else f"{center_time}:00"
    center_dt = datetime.strptime(f"{dob} {hms}", "%Y-%m-%d %H:%M:%S")
    center_aware = tz_obj.localize(center_dt, is_dst=None)

    rows: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    prev_dt: datetime | None = None
    prev_row: dict[str, Any] | None = None

    for offset_min in range(-window_minutes, window_minutes + 1, step_minutes):
        cur_dt = center_dt + timedelta(minutes=offset_min)
        try:
            row = _cast_at_local_dt(cur_dt, tz_obj, lat, lon, ayanamsha, ephe_path)
        except (pytz.NonExistentTimeError, pytz.AmbiguousTimeError) as exc:
            rows.append({
                "offset_min": offset_min,
                "local_time": cur_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "error": f"{type(exc).__name__}: {exc}",
            })
            prev_dt = None
            prev_row = None
            continue

        row["offset_min"] = offset_min
        rows.append({k: v for k, v in row.items() if not k.startswith("_")})

        if prev_row is not None and prev_dt is not None:
            for field in ("d1", "d9", "d10"):
                if row[field] != prev_row[field]:
                    try:
                        exact_ts = _find_exact_transition(
                            prev_dt, cur_dt, field, tz_obj, lat, lon, ayanamsha, ephe_path
                        )
                    except Exception:
                        exact_ts = row["local_time"]
                    transitions.append({
                        "varga": field.upper(),
                        "from": prev_row[field],
                        "to": row[field],
                        "exact_local_time": exact_ts,
                    })
        prev_dt = cur_dt
        prev_row = row

    return {
        "metadata": {
            "center_local_time": center_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": tz_name,
            "center_utc_offset": center_aware.strftime("%z"),
            "center_is_dst": bool(center_aware.dst() and center_aware.dst().total_seconds()),
            "lat": lat,
            "lon": lon,
            "window_minutes": window_minutes,
            "step_minutes": step_minutes,
            "ayanamsha": ayanamsha,
        },
        "transitions": transitions,
        "samples": rows,
    }


def format_scan_markdown(scan: dict[str, Any]) -> str:
    meta = scan["metadata"]
    lines = [
        "# 出生时间校准扫描结果 (time_scan)",
        "",
        f"- **基准**：`{meta['center_local_time']}` (`{meta['timezone']}`, `UTC{meta['center_utc_offset']}`, DST=`{meta['center_is_dst']}`)",
        f"- **坐标与岁差**：`({meta['lat']:.4f}, {meta['lon']:.4f})` · `{meta['ayanamsha']}` · ±{meta['window_minutes']} 分钟（步长 {meta['step_minutes']}m）",
        "",
        "## 分盘换座临界时刻（二分法秒级定位）",
    ]
    if scan["transitions"]:
        lines.extend(["| 盘别 | 原星座 | 新星座 | 精确换座时刻（当地时间） |", "| --- | --- | --- | --- |"])
        for t in scan["transitions"]:
            lines.append(f"| {t['varga']} | {t['from']} | {t['to']} | `{t['exact_local_time']}` |")
    else:
        lines.append("- 扫描区间内 D1 / D9 / D10 均未发生换座。")

    lines.extend([
        "",
        "## 候选时间采样表",
        "| 偏移(m) | 当地时间 | D1 上升 | 度数 | D9 | D10 | 月亮星宿 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for r in scan["samples"]:
        if "error" in r:
            lines.append(f"| {r['offset_min']:+d} | `{r['local_time']}` | ERROR | - | - | - | {r['error']} |")
        else:
            lines.append(
                f"| {r['offset_min']:+d} | `{r['local_time']}` | {r['d1']} | {r['d1_deg_str']} | "
                f"{r['d9']} | {r['d10']} | {r['moon_nak']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Birth-time rectification scanner (D1/D9/D10)")
    parser.add_argument("--date", required=True, help="Birth date YYYY-MM-DD")
    parser.add_argument("--time", required=True, help="Center local time HH:MM[:SS]")
    parser.add_argument("--place", help="省+县(区/县级市)+乡(镇/街道) or coordinates")
    parser.add_argument("--lat", type=float)
    parser.add_argument("--lon", type=float)
    parser.add_argument("--tz", help="IANA timezone name (e.g. Asia/Shanghai)")
    parser.add_argument("--window", type=int, default=30, help="Scan ±minutes (default 30)")
    parser.add_argument("--step", type=int, default=1, help="Step in minutes (default 1)")
    parser.add_argument("--ayanamsha", default="true_citra")
    parser.add_argument("--ephe-path", default="")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--output", help="Optional Markdown output file")
    parser.add_argument("--json-output", help="Optional JSON output file")
    args = parser.parse_args(argv)

    try:
        loc = resolve_location(
            place=args.place, lat=args.lat, lon=args.lon, tz=args.tz, offline=args.offline
        )
        scan = scan_birth_window(
            dob=args.date,
            center_time=args.time,
            lat=loc.lat,
            lon=loc.lon,
            tz_name=args.tz or loc.timezone,
            window_minutes=args.window,
            step_minutes=args.step,
            ayanamsha=args.ayanamsha,
            ephe_path=args.ephe_path,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    md = format_scan_markdown(scan)
    if args.output:
        Path(args.output).write_text(md, encoding="utf-8")
    if args.json_output:
        Path(args.json_output).write_text(json.dumps(scan, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.output and not args.json_output:
        print(md)
    else:
        print(f"Scanned {len(scan['samples'])} points; found {len(scan['transitions'])} D1/D9/D10 transitions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
