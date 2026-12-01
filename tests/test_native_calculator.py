"""Regression tests for the upgraded native Vedic calculator suite."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from dasha_query import query_dasha_tree
from location_resolver import infer_timezone_from_coords, resolve_location, validate_fine_place_input
from synastry_calc import compute_synastry
from time_scan import scan_birth_window
from vedic_native_calculator import (
    BAV_ROW_CONSTANTS,
    BirthInput,
    PLANET_ORDER,
    SIGNS,
    calc_indu_lagna,
    calc_rule_sinkdowns,
    calc_sphutas,
    calculate_chart,
    format_markdown,
    format_north_indian_svg,
    format_south_indian_svg,
)


class NativeCalculatorRegressionTests(unittest.TestCase):
    BIRTH = BirthInput(
        year=2002,
        month=12,
        day=11,
        hour=20,
        minute=47,
        lat=25.4333,
        lon=119.0,
        tz="Asia/Shanghai",
        place="Quanzhou",
    )

    @classmethod
    def setUpClass(cls) -> None:
        cls.chart = calculate_chart(cls.BIRTH, require_ashtakavarga=True)

    def test_d1_contains_all_nine_grahas(self) -> None:
        self.assertEqual(set(self.chart["planets"]), set(PLANET_ORDER))
        self.assertTrue(self.chart["validation"]["planet_count"]["ok"])
        self.assertTrue(self.chart["validation"]["rahu_ketu_180"]["ok"])

    def test_ashtakavarga_is_available_and_conserves_337_points(self) -> None:
        self.assertTrue(self.chart["ashtakavarga_status"]["ok"])
        self.assertEqual(sum(self.chart["sav"].values()), 337)
        self.assertTrue(self.chart["validation"]["sav_total"]["ok"])

    def test_bav_rows_and_sav_columns_reconcile_exactly(self) -> None:
        for planet, expected in BAV_ROW_CONSTANTS.items():
            self.assertEqual(sum(self.chart["bav"][planet].values()), expected)
            self.assertTrue(self.chart["validation"]["bav_row_constants"][planet]["ok"])

        for sign in SIGNS:
            total = sum(self.chart["bav"][planet][sign] for planet in BAV_ROW_CONSTANTS)
            self.assertEqual(total, self.chart["sav"][sign])
            self.assertTrue(self.chart["validation"]["bav_to_sav_columns"][sign]["ok"])

    def test_nakshatra_and_divisional_fields_present(self) -> None:
        for planet in PLANET_ORDER:
            row = self.chart["planets"][planet]
            self.assertIsInstance(row["nakshatra"], str)
            self.assertIn(row["pada"], {1, 2, 3, 4})
            self.assertIsInstance(row["nakshatra_lord"], str)
            self.assertIn(row["d9_sign"], SIGNS)
            self.assertIn(row["d10_sign"], SIGNS)
        self.assertIn("D9", self.chart["divisional_charts"])
        self.assertIn("D10", self.chart["divisional_charts"])
        self.assertIn("Sun", self.chart["shadbala"])

    def test_dasha_tree_and_on_demand_query(self) -> None:
        tree = self.chart["dasha"]["dasha_tree"]
        self.assertGreaterEqual(len(tree), 9)
        # Full second Mahadasha must contain 9 ADs and 9 PDs per AD
        self.assertEqual(len(tree[1]["antardasha"]), 9)
        self.assertEqual(len(tree[1]["antardasha"][0]["pratyantardasha"]), 9)
        sliced = query_dasha_tree(tree, year=2026, level="pd")
        self.assertTrue(len(sliced) >= 1)
        self.assertTrue(len(sliced[0]["antardasha"]) >= 1)

    def test_rule_sinkdowns_mercury_lunar_phase_and_contrast(self) -> None:
        # Construct deterministic chart: Mercury conjunct Sun in Aries -> malefic; waxing Moon in Leo
        lagna = {"sign": "Aries", "sign_idx": 0}
        planets = {
            "Sun": {"sign": "Aries", "sign_idx": 0, "longitude": 10.0, "house": 1, "dignity": "exalted", "d9_sign": "Cancer"},
            "Moon": {"sign": "Leo", "sign_idx": 4, "longitude": 130.0, "house": 5, "dignity": "friend", "d9_sign": "Leo"},
            "Mars": {"sign": "Capricorn", "sign_idx": 9, "longitude": 280.0, "house": 10, "dignity": "exalted", "d9_sign": "Cancer"},
            "Mercury": {"sign": "Aries", "sign_idx": 0, "longitude": 15.0, "house": 1, "dignity": "neutral", "d9_sign": "Leo"},
            "Jupiter": {"sign": "Sagittarius", "sign_idx": 8, "longitude": 250.0, "house": 9, "dignity": "own", "d9_sign": "Sagittarius"},
            "Venus": {"sign": "Pisces", "sign_idx": 11, "longitude": 340.0, "house": 12, "dignity": "exalted", "d9_sign": "Pisces"},
            "Saturn": {"sign": "Libra", "sign_idx": 6, "longitude": 190.0, "house": 7, "dignity": "exalted", "d9_sign": "Libra"},
            "Rahu": {"sign": "Gemini", "sign_idx": 2, "longitude": 70.0, "house": 3, "dignity": "neutral", "d9_sign": "Aquarius"},
            "Ketu": {"sign": "Sagittarius", "sign_idx": 8, "longitude": 250.0, "house": 9, "dignity": "neutral", "d9_sign": "Leo"},
        }
        res = calc_rule_sinkdowns(lagna, planets, {"AL": {"sign": "Scorpio", "house": 8}})
        self.assertTrue(res["lunar_phase"]["is_waxing_benefic"])
        self.assertFalse(res["mercury_nature"]["is_benefic"])
        self.assertIn("Sun", res["mercury_nature"]["conjunct_malefics"])
        self.assertTrue(res["lagna_contrast"]["checked_4_rules"]["al_in_6_8_12"])
        self.assertTrue(res["lagna_contrast"]["checked_4_rules"]["lagna_lord_strong_d1_weak_d9"])

    def test_location_validator_prov_county_town(self) -> None:
        for valid in ("北京市海淀区中关村街道", "广东省深圳市南山区粤海街道", "云南省大理市喜洲镇", "四川省平武县南坝镇"):
            validate_fine_place_input(valid)
        for bad in ("四川省", "北京市海淀区", "海淀区中关村街道", "广东省深圳市粤海街道", "中关村街道"):
            with self.assertRaises(ValueError):
                resolve_location(place=bad, offline=False)
        self.assertIsNone(infer_timezone_from_coords(28.6139, 77.2090))

    def test_south_and_north_svg_rendering(self) -> None:
        chart = {
            "metadata": {
                "birth_date": "2002-12-11", "birth_time": "20:47",
                "place": "Quanzhou", "ayanamsa_mode": "TRUE_CITRA",
            },
            "ayanamsa": 23.9,
            "lagna": {"sign_idx": 0, "deg_str": "05deg12'"},
            "planets": {
                name: {"sign_idx": idx, "deg_str": "10deg20'", "retrograde": False}
                for idx, name in enumerate(PLANET_ORDER)
            },
        }
        svg = format_south_indian_svg(chart)
        self.assertEqual(svg.count('<rect x="'), 13)
        self.assertIn("南印度式 D1 星盘", svg)
        self.assertIn("白羊（1）", svg)
        for body in ("日", "月", "火", "水", "木", "金", "土", "罗喉", "计都"):
            self.assertIn(body, svg)

        nsvg = format_north_indian_svg(self.chart, "D1")
        self.assertIn("<polygon", nsvg)
        self.assertIn("北印度式 D1 菱形盘", nsvg)

    def test_time_scan_and_synastry_and_sanity_checker(self) -> None:
        with self.assertRaises(ValueError):
            scan_birth_window("1990-05-15", "14:30", 39.9, 116.4, "8")
        scan = scan_birth_window("1990-05-15", "14:30", 39.9, 116.4, "Asia/Shanghai", window_minutes=2, step_minutes=1)
        self.assertEqual(len(scan["samples"]), 5)

        chart_b = calculate_chart(
            BirthInput(year=1992, month=8, day=20, hour=9, minute=15, lat=31.2304, lon=121.4737, tz="Asia/Shanghai", place="Shanghai"),
            require_ashtakavarga=True,
        )
        syn = compute_synastry(self.chart, chart_b)
        self.assertIn("total_score", syn["ashtakoot"])
        self.assertIn("a_in_b", syn["overlays"])

        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / "chart.json"
            jpath.write_text(json.dumps(self.chart, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "chart_sanity_check.py"), str(jpath)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("fail=0", proc.stdout)

    def test_indu_lagna_arudha_promotions_and_sphutas(self) -> None:
        planets = {
            "Sun": {"sign": "Aries", "sign_idx": 0, "longitude": 10.0, "degree": 10.0, "deg_str": "10deg00'", "house": 1},
            "Moon": {"sign": "Leo", "sign_idx": 4, "longitude": 130.0, "degree": 10.0, "deg_str": "10deg00'", "house": 5},
            "Mars": {"sign": "Capricorn", "sign_idx": 9, "longitude": 280.0, "degree": 10.0, "deg_str": "10deg00'", "house": 10},
            "Mercury": {"sign": "Aries", "sign_idx": 0, "longitude": 15.0, "degree": 15.0, "deg_str": "15deg00'", "house": 1},
            "Jupiter": {"sign": "Sagittarius", "sign_idx": 8, "longitude": 250.0, "degree": 10.0, "deg_str": "10deg00'", "house": 9},
            "Venus": {"sign": "Pisces", "sign_idx": 11, "longitude": 340.0, "degree": 10.0, "deg_str": "10deg00'", "house": 12},
            "Saturn": {"sign": "Libra", "sign_idx": 6, "longitude": 190.0, "degree": 10.0, "deg_str": "10deg00'", "house": 7},
            "Rahu": {"sign": "Scorpio", "sign_idx": 7, "longitude": 220.0, "degree": 10.0, "deg_str": "10deg00'", "house": 8},
            "Ketu": {"sign": "Taurus", "sign_idx": 1, "longitude": 40.0, "degree": 10.0, "deg_str": "10deg00'", "house": 2},
        }
        indu = calc_indu_lagna(0, planets)
        self.assertEqual(indu["lagna_9th_lord"], "Jupiter")
        self.assertEqual(indu["moon_9th_lord"], "Mars")
        self.assertEqual(indu["kalas_total"], 16)
        self.assertEqual(indu["remainder"], 4)
        self.assertEqual(indu["sign"], "Scorpio")
        self.assertEqual(indu["house"], 8)
        self.assertEqual(indu["planets_in_indu"], ["Rahu"])

        sphutas = calc_sphutas(planets)
        self.assertEqual(sphutas["beeja_sphuta"]["longitude"], 240.0)
        self.assertEqual(sphutas["beeja_sphuta"]["sign"], "Sagittarius")
        self.assertEqual(sphutas["beeja_sphuta"]["navamsha_sign"], "Aries")
        self.assertTrue(sphutas["beeja_sphuta"]["supportive"])
        self.assertEqual(sphutas["kshetra_sphuta"]["longitude"], 300.0)
        self.assertEqual(sphutas["kshetra_sphuta"]["sign"], "Aquarius")
        self.assertEqual(sphutas["kshetra_sphuta"]["navamsha_sign"], "Libra")
        self.assertFalse(sphutas["kshetra_sphuta"]["supportive"])

        sp = self.chart["special_points"]
        for key in ("AL", "UL", "A3", "A4", "A6", "A7", "A9", "A10", "A11", "indu_lagna", "beeja_sphuta", "kshetra_sphuta"):
            self.assertIn(key, sp)
            self.assertIn("sign", sp[key])
        md = format_markdown(self.chart)
        self.assertIn("Indu Lagna", md)
        self.assertIn("Beeja Sphuta", md)
        self.assertIn("Kshetra Sphuta", md)
        self.assertIn("A10=", md)


if __name__ == "__main__":
    unittest.main()
