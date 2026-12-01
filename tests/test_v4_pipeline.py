"""v4 pipeline regression tests: engine fallbacks, dasha frame, precompute/render, gates.

覆盖范围（对应 v4 改造清单）：
  1. 1 宫主参与的 Raja Yoga（dashaflow yoga.py 剔除 {1} 的兜底）
  2. Pushkara Navamsha 区间判定
  3. 严格 Dig Bala（sb_strict / is_strong_strict）
  4. 1986–1991 中国夏令时出生的 Dasha 树与物理时刻帧
  5. D9 公式（星座内第 n 个九分段，不是 pada 号）
  6. precompute_and_render 的 figures / render 子命令
  7. delivery_check 的 preflight / numbers / hygiene / kpi（含 Warn-only 与 --strict-kpi）
  8. .se1 星历探测与无星历回退

Python 3.11 compatible.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from vedic_fixes import (  # noqa: E402
    aspects_sign,
    classify_parivartana,
    dignity_in_sign,
    lagna_lord_raja_yogas,
    parivartana_yogas,
    pushkara_navamsha,
    shadbala_variants,
)
from vedic_native_calculator import (  # noqa: E402
    PLANET_ORDER,
    SIGNS,
    BirthInput,
    _navamsha_sign_idx,
    build_dasha_tree,
    calculate_chart,
    current_dasha_chain,
    resolve_ephe_path,
)

DUMP_SCRIPT = """
import json, sys
sys.path.insert(0, sys.argv[1])
from vedic_native_calculator import BirthInput, calculate_chart
birth = BirthInput(year=2002, month=12, day=11, hour=20, minute=47,
                   lat=25.4333, lon=119.0, tz="Asia/Shanghai", place="Quanzhou")
chart = calculate_chart(birth, require_ashtakavarga=True)
open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(chart, ensure_ascii=False))
"""


def _synthetic_planets() -> dict:
    """Aries lagna：Mars=1L 落 Aquarius(11)，Jupiter=9L 同宫，Saturn=12L 落 Pisces。"""
    signs = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
             "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
    layout = {
        "Sun": ("Capricorn", 10, "neutral"),
        "Moon": ("Capricorn", 10, "friend"),
        "Mars": ("Aquarius", 11, "friend"),
        "Mercury": ("Sagittarius", 9, "friend"),
        "Jupiter": ("Aquarius", 11, "friend"),
        "Venus": ("Sagittarius", 9, "friend"),
        "Saturn": ("Pisces", 12, "friend"),
        "Rahu": ("Leo", 5, "neutral"),
        "Ketu": ("Aquarius", 11, "neutral"),
    }
    out = {}
    for name, (sign, house, dig) in layout.items():
        out[name] = {
            "sign": sign, "sign_idx": signs.index(sign), "house": house,
            "dignity": dig, "longitude": signs.index(sign) * 30.0 + 10.0, "degree": 10.0,
        }
    return out


class EngineFixTests(unittest.TestCase):
    """纯函数级：不依赖星历，因此在 Moshier / full 两种环境下一致。"""

    def test_lagna_lord_raja_yoga_is_restored(self) -> None:
        planets = _synthetic_planets()
        yogas = lagna_lord_raja_yogas(planets, "Aries")
        names = [y["name"] for y in yogas]
        self.assertTrue(any("1L" in n for n in names), names)
        pairs = [set(y["formed_by"]) for y in yogas]
        self.assertIn({"Mars", "Jupiter"}, pairs)  # 1L Mars + 9L Jupiter 同宫
        # 4/7/10 宫主不构成 → 不应凭空产生
        self.assertNotIn({"Mars", "Venus"}, pairs)

    def test_raja_yoga_absent_when_not_conjunct_or_aspecting(self) -> None:
        planets = _synthetic_planets()
        # Jupiter 移去巨蟹（Mars 从水瓶照不到巨蟹；Jupiter 从巨蟹也照不回水瓶）
        planets["Jupiter"] = dict(planets["Jupiter"], sign="Cancer", sign_idx=3, house=4)
        yogas = lagna_lord_raja_yogas(planets, "Aries")
        pairs = [set(y["formed_by"]) for y in yogas]
        self.assertNotIn({"Mars", "Jupiter"}, pairs)

    def test_bphs_aspect_table(self) -> None:
        # Mars 照 4/7/8；Jupiter 照 5/7/9；Saturn 照 3/7/10；其余只照 7
        self.assertTrue(aspects_sign("Mars", 0, 3))   # 4 宫
        self.assertTrue(aspects_sign("Mars", 0, 6))   # 7 宫
        self.assertTrue(aspects_sign("Mars", 0, 7))   # 8 宫
        self.assertFalse(aspects_sign("Mars", 0, 2))  # 3 宫
        self.assertTrue(aspects_sign("Jupiter", 0, 4))
        self.assertTrue(aspects_sign("Saturn", 0, 2))
        self.assertFalse(aspects_sign("Venus", 0, 3))
        self.assertTrue(aspects_sign("Venus", 0, 6))

    def test_parivartana_three_way_classification(self) -> None:
        self.assertEqual(classify_parivartana(11, 12)[0], "Dainya")  # 12 宫参与
        self.assertEqual(classify_parivartana(6, 2)[0], "Dainya")
        self.assertEqual(classify_parivartana(3, 8)[0], "Dainya")   # 6/8/12 优先于 3
        self.assertEqual(classify_parivartana(3, 5)[0], "Khala")
        self.assertEqual(classify_parivartana(5, 9)[0], "Maha")
        self.assertEqual(classify_parivartana(2, 11)[0], "Maha")

        planets = _synthetic_planets()
        found = parivartana_yogas(planets)
        # Jupiter(Aquarius, lord Saturn) <-> Saturn(Pisces, lord Jupiter)
        self.assertTrue(any(set(y["formed_by"]) == {"Jupiter", "Saturn"} for y in found))
        for item in found:
            self.assertEqual(item["name"], f"Parivartana Yoga ({item['exchange_type']})")
            self.assertTrue(item["exchange_reason"])

    def test_pushkara_navamsha_ranges(self) -> None:
        def at(sign_idx: int, deg: float) -> bool:
            return pushkara_navamsha(sign_idx * 30.0 + deg)["is_pushkara"]

        # 火象：20–23°20′ 与 26°40′–30°
        self.assertTrue(at(0, 21.0))
        self.assertTrue(at(0, 28.0))
        self.assertFalse(at(0, 10.0))
        # 土象：6°40′–10° 与 13°20′–16°40′
        self.assertTrue(at(1, 8.0))
        self.assertTrue(at(1, 15.0))
        self.assertFalse(at(1, 12.0))
        # 风象：16°40′–20° 与 23°20′–26°40′
        self.assertTrue(at(2, 18.0))
        self.assertTrue(at(2, 25.0))
        self.assertFalse(at(2, 10.0))
        # 水象：0–3°20′ 与 6°40′–10°
        self.assertTrue(at(3, 1.0))
        self.assertTrue(at(3, 8.0))
        self.assertFalse(at(3, 20.0))
        # 区段信息（0°–3°20′ 属**水象**星座的滋养段：巨蟹/天蝎/双鱼）
        item = pushkara_navamsha(3 * 30.0 + 0.5)  # Cancer 0°30′
        self.assertEqual(item["segment"], 1)
        self.assertEqual(item["element"], "water")
        self.assertTrue(item["is_pushkara"])
        self.assertEqual(item["sign"], "Cancer")

    def test_strict_dig_bala_variants(self) -> None:
        chart = {
            "planets": {
                "Sun": {"house": 10}, "Moon": {"house": 10}, "Mars": {"house": 11},
                "Mercury": {"house": 9}, "Jupiter": {"house": 11}, "Venus": {"house": 9},
                "Saturn": {"house": 12},
            },
            "shadbala": {
                "Sun": {"total_shashtiamshas": 400.0, "dig_bala": 60.0, "required_rupas": 5.0,
                        "strength_ratio": 400.0 / 60.0 / 5.0},
                "Moon": {"total_shashtiamshas": 400.0, "dig_bala": 20.0, "required_rupas": 6.0,
                         "strength_ratio": 400.0 / 60.0 / 6.0},
                "Mars": {"total_shashtiamshas": 350.0, "dig_bala": 90.0, "required_rupas": 6.0,
                         "strength_ratio": 350.0 / 60.0 / 6.0},
                "Mercury": {"total_shashtiamshas": 300.0, "dig_bala": 30.0, "required_rupas": 7.0,
                            "strength_ratio": 300.0 / 60.0 / 7.0},
                "Jupiter": {"total_shashtiamshas": 300.0, "dig_bala": 30.0, "required_rupas": 6.5,
                            "strength_ratio": 300.0 / 60.0 / 6.5},
                "Venus": {"total_shashtiamshas": 300.0, "dig_bala": 30.0, "required_rupas": 5.5,
                          "strength_ratio": 300.0 / 60.0 / 5.5},
                "Saturn": {"total_shashtiamshas": 300.0, "dig_bala": 30.0, "required_rupas": 5.0,
                           "strength_ratio": 300.0 / 60.0 / 5.0},
            },
        }
        caliber = shadbala_variants(chart)
        self.assertEqual(caliber["dig_bala"], "strict-house-only")
        sun = chart["shadbala"]["Sun"]
        self.assertTrue(sun["dig_bala_in_house"])          # 太阳在 10 宫＝方位强宫
        self.assertAlmostEqual(sun["sb_strict"], sun["sb_linear"], places=4)
        moon = chart["shadbala"]["Moon"]
        self.assertFalse(moon["dig_bala_in_house"])        # 月亮应在 4 宫
        self.assertLess(moon["sb_strict"], moon["sb_linear"])
        self.assertAlmostEqual(moon["sb_strict"], (400.0 - 20.0) / 60.0 / 6.0, places=4)
        mars = chart["shadbala"]["Mars"]
        self.assertAlmostEqual(mars["sb_strict"], (350.0 - 90.0) / 60.0 / 6.0, places=4)
        self.assertFalse(mars["is_strong_strict"])         # 0.7222 < 1.0
        self.assertIn("kala_bala", caliber)
        self.assertIn("saptavargaja_bala", caliber)

    def test_d9_uses_degree_not_pada_number(self) -> None:
        # 文档例：白羊 25°39′ → 天蝎（星座内第 8 个九分段），不是「pada 4 → 巨蟹」
        longitude = 25.0 + 39.0 / 60.0
        idx = _navamsha_sign_idx(longitude)
        self.assertEqual(idx, 7)
        self.assertEqual(
            ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
             "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"][idx],
            "Scorpio",
        )
        # 边界：每 3°20′ 进一格
        self.assertEqual(_navamsha_sign_idx(0.0), 0)
        self.assertEqual(_navamsha_sign_idx(3.0 + 20.0 / 60.0), 1)
        self.assertEqual(_navamsha_sign_idx(29.99), 8)

    def test_dignity_enum_matches_main_chart(self) -> None:
        self.assertEqual(dignity_in_sign("Mars", "Cancer"), "debilitated")
        self.assertIn(dignity_in_sign("Mars", "Aries"), {"own_sign", "mooltrikona"})
        self.assertEqual(dignity_in_sign("Sun", "Aries"), "exalted")
        self.assertEqual(dignity_in_sign("Rahu", "Leo"), "neutral")
        # 复合关系：Mercury 在 Virgo 得 Panchadha 档位，不再是旧的 ordinary/enemy 二元
        positions = {"Mercury": 5, "Venus": 5}
        compound = dignity_in_sign("Mercury", "Leo", 10.0, positions)
        self.assertIn(compound, {"great_friend", "friend", "neutral", "enemy", "great_enemy"})


class DashaFrameTests(unittest.TestCase):
    """1986–1991 中国夏令时 / 固定偏移的帧一致性。数值断言不依赖星历。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.dst = calculate_chart(BirthInput(
            year=1988, month=6, day=15, hour=12, minute=0,
            lat=29.8987, lon=116.5438, tz="Asia/Shanghai", place="Pengze",
        ))
        cls.offset = calculate_chart(BirthInput(
            year=1988, month=6, day=15, hour=12, minute=0,
            lat=29.8987, lon=116.5438, tz="+09:00", place="Pengze",
        ))
        cls.tokyo = calculate_chart(BirthInput(
            year=1988, month=6, day=15, hour=12, minute=0,
            lat=35.6762, lon=139.6503, tz="Asia/Tokyo", place="Tokyo",
        ))
        cls.tokyo_offset = calculate_chart(BirthInput(
            year=1988, month=6, day=15, hour=12, minute=0,
            lat=35.6762, lon=139.6503, tz="+09:00", place="Tokyo",
        ))

    def test_dst_birth_resolves_to_correct_instant(self) -> None:
        frame = self.dst["dasha"]["frame"]
        self.assertEqual(frame["birth_utc"], "1988-06-15T03:00:00Z")
        self.assertEqual(frame["utc_offset_at_birth"], "+09:00")
        self.assertTrue(frame["dst_active"])
        self.assertEqual(frame["epoch"], "physical_utc")
        self.assertEqual(self.dst["metadata"]["dasha_frame"], "physical_utc")

    def test_iana_and_equivalent_offset_share_utc_frame(self) -> None:
        a, b = self.dst["dasha"], self.offset["dasha"]
        self.assertEqual(a["frame"]["birth_utc"], b["frame"]["birth_utc"])
        ua = [(m["start_utc"], m["full_start_utc"], m["end_utc"]) for m in a["dasha_tree"]]
        ub = [(m["start_utc"], m["full_start_utc"], m["end_utc"]) for m in b["dasha_tree"]]
        self.assertEqual(ua, ub)  # 0 秒差
        for level in ("maha", "antar", "pratyantar", "sukshma", "prana"):
            self.assertEqual(
                a["current"][level]["start_utc"], b["current"][level]["start_utc"],
                f"{level} start_utc 不一致",
            )
            self.assertEqual(a["current"][level]["end_utc"], b["current"][level]["end_utc"])

    def test_display_dates_differ_at_most_one_day(self) -> None:
        """IANA 会按**历史偏移**渲染（1988 年 +09:00、1984 年 +08:00），
        因此固定 +09:00 与 IANA 的日期最多差一天，且差异只能出现在夏令时年份区间。"""
        import datetime as _dt

        for ma, mb in zip(self.dst["dasha"]["dasha_tree"], self.offset["dasha"]["dasha_tree"]):
            for key in ("start", "full_start", "end"):
                da = _dt.date.fromisoformat(ma[key])
                db = _dt.date.fromisoformat(mb[key])
                self.assertLessEqual(abs((da - db).days), 1, f"{ma['lord']}.{key}")

    def test_non_dst_zone_gives_identical_dates(self) -> None:
        """Asia/Tokyo 常年 +09:00，与固定 +09:00 必须逐字节一致（0 秒 / 0 日）。"""
        self.assertEqual(self.tokyo["dasha"]["dasha_tree"], self.tokyo_offset["dasha"]["dasha_tree"])
        self.assertEqual(self.tokyo["dasha"]["current"], self.tokyo_offset["dasha"]["current"])

    def test_dst_tree_is_sequence_consistent(self) -> None:
        tree = self.dst["dasha"]["dasha_tree"]
        self.assertGreaterEqual(len(tree), 9)
        self.assertEqual(len(tree[1]["antardasha"]), 9)
        self.assertEqual(len(tree[1]["antardasha"][0]["pratyantardasha"]), 9)
        # 出生时刻落在第一段大运内
        first = tree[0]
        self.assertLessEqual(first["start"], "1988-06-15")
        self.assertGreaterEqual(first["end"], "1988-06-15")

    def test_current_chain_is_inside_tree(self) -> None:
        tree = self.dst["dasha"]["dasha_tree"]
        current = self.dst["dasha"]["current"]
        maha = current["maha"]
        hit = [m for m in tree if m["start"] == maha["start"] and m["end"] == maha["end"]]
        self.assertTrue(hit, "current.maha 必须能在 dasha_tree 中找到同一区间")
        for level in ("maha", "antar", "pratyantar", "sukshma", "prana"):
            item = current[level]
            self.assertLessEqual(item["start"], item["end"])
            self.assertGreater(item["days"], 0)

    def test_build_dasha_tree_accepts_naive_anchor_backwards_compatible(self) -> None:
        import datetime as _dt

        naive = _dt.datetime(1988, 6, 15, 12, 0, 0)
        tree = build_dasha_tree(self.dst["planets"]["Moon"]["longitude"], naive)
        self.assertGreaterEqual(len(tree), 9)
        self.assertIsNone(tree[0]["start_utc"])
        chain = current_dasha_chain(
            self.dst["planets"]["Moon"]["longitude"], naive, _dt.datetime(2026, 12, 1, 4, 0, 0)
        )
        self.assertIn("maha", chain)


class EpheProbeTests(unittest.TestCase):
    def test_probe_returns_tuple_and_respects_env(self) -> None:
        path, source = resolve_ephe_path("")
        self.assertIsInstance(path, str)
        self.assertIsInstance(source, str)
        self.assertTrue(source)

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "sepl_18.se1").write_bytes(b"stub")
            old = os.environ.get("VEDIC_EPHE_PATH")
            os.environ["VEDIC_EPHE_PATH"] = tmp
            try:
                found, src = resolve_ephe_path("")
                self.assertEqual(Path(found).resolve(), Path(tmp).resolve())
                self.assertEqual(src, "env:VEDIC_EPHE_PATH")
            finally:
                if old is None:
                    os.environ.pop("VEDIC_EPHE_PATH", None)
                else:
                    os.environ["VEDIC_EPHE_PATH"] = old

    def test_empty_dir_falls_back_to_moshier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("VEDIC_EPHE_PATH")
            os.environ["VEDIC_EPHE_PATH"] = tmp  # 目录存在但没有 .se1
            try:
                path, source = resolve_ephe_path("")
                self.assertNotEqual(source, "env:VEDIC_EPHE_PATH")
                self.assertNotEqual(Path(path).resolve() if path else None, Path(tmp).resolve())
            finally:
                if old is None:
                    os.environ.pop("VEDIC_EPHE_PATH", None)
                else:
                    os.environ["VEDIC_EPHE_PATH"] = old


class PipelineTests(unittest.TestCase):
    """precompute_and_render + delivery_check 子命令（子进程级）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.work = cls.tmp / "work"
        cls.deliver = cls.tmp / "deliver"
        cls.work.mkdir()
        cls.deliver.mkdir()
        cls.chart_path = cls.work / "structured_data_native.json"
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        proc = subprocess.run(
            [sys.executable, "-c", DUMP_SCRIPT, str(SCRIPTS), str(cls.chart_path)],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        if proc.returncode != 0 or not cls.chart_path.is_file():
            raise unittest.SkipTest(f"chart dump failed: {proc.stdout}{proc.stderr}")
        cls.chart = json.loads(cls.chart_path.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        return subprocess.run(
            [sys.executable, *args], capture_output=True, text=True, encoding="utf-8", env=env,
        )

    def test_closure_block_rendering_forms(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        from precompute_and_render import CLOSURE_MARK, _closure_block

        chart = {"sensitivity": {"verdict": "fragile"}}
        figs = {"checks": {"_summary": {"passed": 11, "total": 11, "grade": "🔴极高"}},
                "meta": {"model_id": "m", "input_fingerprint": "sha256:x"}}

        # 缺省 → 空串（由 --require-closure-block 拦截）
        self.assertEqual(_closure_block({}, chart, figs, "pending_verification", []), "")

        # 字符串：补标记
        text = _closure_block({"closure_block": "闸门状态：通过"}, chart, figs, "complete", [])
        self.assertTrue(text.startswith(CLOSURE_MARK))
        self.assertIn("闸门状态：通过", text)

        # 字符串已带标记：原样保留，不重复加
        already = f"{CLOSURE_MARK}\n闸门状态：通过\n==="
        self.assertEqual(_closure_block({"closure_block": already}, chart, figs, "complete", []), already)

        # 对象：按 SKILL.md 模板填，缺省项回落到 figures / 稳定度
        block = _closure_block(
            {"closure_block": {"gate": "通过", "diagnosis": "主要是信息不足"}},
            chart, figs, "pending_verification", [2020],
        )
        self.assertIn(CLOSURE_MARK, block)
        self.assertIn("闸门状态：通过", block)
        self.assertIn("C1-C11 通过 11/11 项", block)
        self.assertIn("明显不稳", block)          # fragile → 明显不稳
        self.assertIn("🔴极高", block)
        self.assertIn("主要是信息不足", block)
        self.assertIn("请确认以上验证结果。", block)

        # 零事件时命中率类字段给「比例无定义」而不是空格
        zero = _closure_block({"closure_block": {}}, chart, figs, "pending_verification", [])
        self.assertIn("零事件输入，比例无定义", zero)

    def test_pipeline_end_to_end_and_gates(self) -> None:
        # PLAN.md 三行
        (self.work / "PLAN.md").write_text(
            "1. 最小可用交付：结构层报告\n2. 交付骨架：§2.1\n3. 本次最可能错的 3 条：A/B/C\n",
            encoding="utf-8",
        )
        proc = self._run(
            str(SCRIPTS / "precompute_and_render.py"), "figures",
            "--chart", str(self.chart_path), "--out", str(self.work), "--no-numeric",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        figs = json.loads((self.work / "figures.json").read_text(encoding="utf-8"))
        caliber = json.loads((self.work / "caliber.json").read_text(encoding="utf-8"))
        self.assertTrue(caliber["input_fingerprint"].startswith("sha256:"))
        self.assertEqual(caliber["dig_bala"], "strict-house-only")
        self.assertEqual(caliber["dasha_frame"], "physical_utc")
        for key in ("lat", "lon", "tz", "ayanamsa", "node"):
            self.assertIn(key, caliber)
        for name, block in figs["figures"].items():
            self.assertTrue({"value", "unit", "model_id", "script_sha"} <= set(block), name)
        # 按键名动态生成（不是经度反查）
        for planet in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
            self.assertIn(f"{planet.lower()}_deg", figs["figures"])
            self.assertIn(f"sb_strict_{planet.lower()}", figs["figures"])
        self.assertIn("sav_h1", figs["figures"])
        self.assertIn("eot_min", figs["figures"])
        self.assertEqual(figs["checks"]["_summary"]["total"], 11)
        self.assertTrue((self.work / "RUNLOG.md").is_file())

        # 无 slots 渲染 → sections 齐全但缺验证闭环块，--require-closure-block 必须拦
        proc = self._run(
            str(SCRIPTS / "precompute_and_render.py"), "render",
            "--chart", str(self.chart_path), "--figures", str(self.work / "figures.json"),
            "--deliver", str(self.deliver), "--report-name", "report.md",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        section_files = sorted(p.name for p in (self.deliver / "sections").iterdir())
        self.assertEqual(len(section_files), 9, section_files)
        self.assertIn("04-初步方向.md", section_files)
        self.assertIn("08-附录D原始数据.md", section_files)
        self.assertIn("09-报告状态与验证闭环.md", section_files)
        report = (self.deliver / "report.md").read_text(encoding="utf-8")
        for heading in ("一、基础盘面", "二、结构维度", "三、既往事件回看", "四、初步方向",
                        "附录 A", "附录 B", "附录 C", "附录 D"):
            self.assertIn(heading, report)
        self.assertNotIn("=== 验证闭环完成 ===", report)
        early_meta = json.loads((self.deliver / "report.meta.json").read_text(encoding="utf-8"))
        self.assertFalse(early_meta["closure_block_present"])

        missing = self._run(
            str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(self.work),
            "--require-closure-block", "--report", str(self.deliver / "report.md"),
        )
        self.assertEqual(missing.returncode, 1, missing.stdout)
        self.assertIn("验证闭环", missing.stdout)

        # 带 closure_block 的 slots → 总报告与 sections 同步出现确认块，preflight 放行
        slots_path = self.tmp / "slots-closure.json"
        slots_path.write_text(json.dumps({
            "title": "测试报告",
            "client": "匿名（测试）",
            "event_years": [],
            "closure_block": {
                "gate": "通过",
                "checks": "11/11 项",
                "stability": "稳定",
                "grade": "🔴极高",
                "diagnosis": "无硬冲突",
            },
        }, ensure_ascii=False), encoding="utf-8")
        proc = self._run(
            str(SCRIPTS / "precompute_and_render.py"), "render",
            "--chart", str(self.chart_path), "--figures", str(self.work / "figures.json"),
            "--slots", str(slots_path), "--deliver", str(self.deliver),
            "--report-name", "report.md",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = (self.deliver / "report.md").read_text(encoding="utf-8")
        last_section = (self.deliver / "sections" / "09-报告状态与验证闭环.md").read_text(encoding="utf-8")
        self.assertIn("=== 验证闭环完成 ===", report)
        self.assertIn("=== 验证闭环完成 ===", last_section)
        # 同步性：确认块必须逐字出现在 sections 末节里，而不是只存在于总报告
        block = report.split("=== 验证闭环完成 ===", 1)[1].split("请确认以上验证结果", 1)
        self.assertIn("闸门状态：通过", block[0])
        self.assertIn("闸门状态：通过", last_section)
        ok_meta = json.loads((self.deliver / "report.meta.json").read_text(encoding="utf-8"))
        self.assertTrue(ok_meta["closure_block_present"])

        closed = self._run(
            str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(self.work),
            "--require-closure-block", "--report", str(self.deliver / "report.md"),
        )
        self.assertEqual(closed.returncode, 0, closed.stdout)

        meta = json.loads((self.deliver / "report.meta.json").read_text(encoding="utf-8"))
        for key in ("lang", "client_name", "lagna", "gender", "status", "report_kind",
                    "source_system", "notes", "generated_at", "input_fingerprint"):
            self.assertIn(key, meta)
        self.assertGreater(meta["figures_count"], 50)

        # delivery_check all（带 --require-closure-block）
        proc = self._run(
            str(SCRIPTS / "delivery_check.py"), "all",
            "--work", str(self.work), "--deliver", str(self.deliver),
            "--report", str(self.deliver / "report.md"),
            "--meta", str(self.deliver / "report.meta.json"),
            "--require-closure-block",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("preflight=ok", proc.stdout)
        self.assertIn("ALL=ok", proc.stdout)

        # HTML 打包
        proc = self._run(str(SCRIPTS / "build_report_html.py"), str(self.deliver))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((self.deliver / "dist" / "report.html").is_file())

    def test_preflight_detects_parameter_drift(self) -> None:
        work = self.tmp / "drift"
        work.mkdir(exist_ok=True)
        (work / "PLAN.md").write_text(
            "1. 最小可用交付\n2. 交付骨架\n3. 最可能错\n", encoding="utf-8")
        self._run(str(SCRIPTS / "precompute_and_render.py"), "figures",
                  "--chart", str(self.chart_path), "--out", str(work), "--no-numeric")
        chart_copy = work / "structured_data_native.json"
        chart_copy.write_text(self.chart_path.read_text(encoding="utf-8"), encoding="utf-8")
        ok = self._run(str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(work))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # 漂 tz → 必须 fail
        caliber = json.loads((work / "caliber.json").read_text(encoding="utf-8"))
        caliber["tz"] = "Asia/Tokyo"
        (work / "caliber.json").write_text(json.dumps(caliber, ensure_ascii=False), encoding="utf-8")
        bad = self._run(str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(work))
        self.assertEqual(bad.returncode, 1, bad.stdout)
        self.assertIn("caliber.tz", bad.stdout)

        # 恢复 tz 但改 lat → 仍 fail
        caliber["tz"] = "Asia/Shanghai"
        caliber["lat"] = 25.5
        (work / "caliber.json").write_text(json.dumps(caliber, ensure_ascii=False), encoding="utf-8")
        bad2 = self._run(str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(work))
        self.assertEqual(bad2.returncode, 1, bad2.stdout)
        self.assertIn("caliber.lat", bad2.stdout)

        # 恢复 lat 但改指纹 → 仍 fail
        caliber["lat"] = round(float(self.chart["metadata"]["lat"]), 7)
        caliber["input_fingerprint"] = "sha256:deadbeef"
        (work / "caliber.json").write_text(json.dumps(caliber, ensure_ascii=False), encoding="utf-8")
        bad3 = self._run(str(SCRIPTS / "delivery_check.py"), "preflight", "--work", str(work))
        self.assertEqual(bad3.returncode, 1, bad3.stdout)
        self.assertIn("input_fingerprint", bad3.stdout)

    def test_kpi_is_warn_only_by_default(self) -> None:
        report = self.tmp / "kpi-report.md"
        report.write_text(
            "## 一、正文\n" + "口径" * 10 + "\n\n" + "| a | b |\n|---|---|\n| 1 | 2 |\n" * 20,
            encoding="utf-8",
        )
        warn = self._run(str(SCRIPTS / "delivery_check.py"), "kpi", "--report", str(report))
        self.assertEqual(warn.returncode, 0, warn.stdout)
        self.assertIn("kpi=warn", warn.stdout)
        self.assertIn("--strict-kpi", warn.stdout)

        strict = self._run(str(SCRIPTS / "delivery_check.py"), "kpi",
                           "--report", str(report), "--strict-kpi")
        self.assertEqual(strict.returncode, 1, strict.stdout)

    def test_kpi_counts_body_not_only_headings(self) -> None:
        report = self.tmp / "kpi-body.md"
        report.write_text("## 一、正文\n这里有口径和口径两次口径。\n", encoding="utf-8")
        proc = self._run(str(SCRIPTS / "delivery_check.py"), "kpi", "--report", str(report))
        self.assertIn("caliber=3", proc.stdout)

    def test_numbers_flags_unreferenced_value(self) -> None:
        figs = {
            "meta": {"model_id": "m"},
            "figures": {"x": {"value": 1.2345, "unit": "deg", "model_id": "m", "script_sha": "s"}},
            "transitions": [],
        }
        figures_path = self.tmp / "figs-min.json"
        figures_path.write_text(json.dumps(figs), encoding="utf-8")
        report = self.tmp / "num-report.md"
        report.write_text("## 一、正文\n可追溯项 1.2345度，另有 42 分钟无法追溯。\n", encoding="utf-8")
        proc = self._run(
            str(SCRIPTS / "delivery_check.py"), "numbers",
            "--report", str(report), "--figures", str(figures_path),
        )
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("42 分钟", proc.stdout)

    def test_numbers_allows_declared_event_years_only(self) -> None:
        figs = {
            "meta": {"model_id": "m"},
            "figures": {"x": {"value": 1.0, "unit": "deg", "model_id": "m", "script_sha": "s"}},
            "transitions": [],
            "dasha_mahadasha": [{"lord": "Saturn", "start": "2014-02-09", "end": "2033-02-09"}],
        }
        meta = {"event_years": [2008, 2014], "generated_at": "2026-12-01T00:00:00Z"}
        figures_path = self.tmp / "figs-years.json"
        figures_path.write_text(json.dumps(figs), encoding="utf-8")
        meta_path = self.tmp / "meta-years.json"
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        ok_report = self.tmp / "years-ok.md"
        ok_report.write_text("## 一、正文\n2008 年入学，2014 年入职。\n", encoding="utf-8")
        ok = self._run(str(SCRIPTS / "delivery_check.py"), "numbers", "--report", str(ok_report),
                       "--figures", str(figures_path), "--meta", str(meta_path))
        self.assertEqual(ok.returncode, 0, ok.stdout)

        bad_report = self.tmp / "years-bad.md"
        bad_report.write_text("## 一、正文\n1876 年入学。\n", encoding="utf-8")
        bad = self._run(str(SCRIPTS / "delivery_check.py"), "numbers", "--report", str(bad_report),
                        "--figures", str(figures_path), "--meta", str(meta_path))
        self.assertEqual(bad.returncode, 1, bad.stdout)
        self.assertIn("1876", bad.stdout)

    def test_closure_block_omits_interaction_lines_when_complete(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        from precompute_and_render import _closure_block

        chart = {"sensitivity": {"verdict": "robust"}}
        figs = {"checks": {"_summary": {"passed": 11, "total": 11, "grade": "🔴极高"}},
                "meta": {"model_id": "m", "input_fingerprint": "sha256:x"}}
        stage1 = _closure_block({"closure_block": {"gate": "未通过"}}, chart, figs,
                                "pending_verification", [])
        self.assertIn("请确认以上验证结果。", stage1)
        self.assertIn('回复"继续"', stage1)

        final = _closure_block({"closure_block": {"gate": "通过"}}, chart, figs, "complete", [])
        self.assertIn("=== 验证闭环完成 ===", final)
        self.assertNotIn('回复"继续"', final)

    def test_placement_table_marks_nodes_as_retrograde(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        from precompute_and_render import placement_table

        chart = {
            "lagna": {"sign": "Leo", "sign_idx": 4, "deg_str": "23deg56'",
                      "nakshatra": {"name": "Purva Phalguni", "pada": 4}, "d9_sign": "Scorpio"},
            "planets": {
                name: {"sign": "Leo", "house": 1, "deg_str": "10deg00'", "nakshatra": "Magha",
                       "pada": 1, "dignity": "neutral", "d9_sign": "Aries",
                       "retrograde": name in ("Rahu", "Ketu"), "is_combust": False}
                for name in PLANET_ORDER
            },
        }
        text = "\n".join(placement_table(chart))
        rahu = [line for line in text.splitlines() if line.startswith("| Rahu")][0]
        self.assertTrue(rahu.rstrip().endswith("| R |"), rahu)

    def test_appendix_d_carries_sodhita_ishta_and_yoga_status(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        from precompute_and_render import ishta_kashta_table, sodhita_sav_table, yoga_status_table

        chart = {
            "lagna": {"sign_idx": 4},
            "shadbala": {
                "Sun": {"ishta_phala": 21.22, "kashta_phala": 36.74, "sb_strict": 0.6855},
                "Moon": {"ishta_phala": 15.3, "kashta_phala": 39.57, "sb_strict": 0.6705},
            },
            "sodhita_ashtakavarga": {"sodhita_bhinnashtakavarga": {
                "Sun": {sign: 1 for sign in SIGNS},
                "Moon": {sign: 2 for sign in SIGNS},
            }},
            "yogas": [{"name": "Raj Yoga (1L–kendra/trikona)", "formed_by": ["Jupiter", "Sun"],
                       "description": "demo"}],
            "kaal_sarpa": {"present": True, "type": "Partial (Saturn outside)",
                           "rahu_sign": "Sagittarius", "ketu_sign": "Gemini"},
            "gandanta": [{"planet": "Venus", "sign": "Cancer", "degree": 27.32,
                          "junction": "Cancer-Leo", "position": "end_of_water_sign"}],
        }
        ishta = "\n".join(ishta_kashta_table(chart))
        self.assertIn("净损", ishta)
        sodhita = "\n".join(sodhita_sav_table(chart))
        self.assertIn("合计", sodhita)
        self.assertIn("宫号", sodhita)
        # 两星 × 每座 1 与 2 → 合计行每座之和应为 3
        total_line = [line for line in sodhita.splitlines() if line.startswith("| 合计")][0]
        self.assertEqual(total_line.count("| 3 "), 12, total_line)
        status = "\n".join(yoga_status_table(chart))
        self.assertIn("Kaal Sarpa", status)
        self.assertIn("present=True", status)
        self.assertIn("Gandanta", status)

    def test_hygiene_blocks_stray_files(self) -> None:
        deliver = self.tmp / "hyg"
        deliver.mkdir(exist_ok=True)
        (deliver / "report.md").write_text("x", encoding="utf-8")
        (deliver / "run.py").write_text("x", encoding="utf-8")
        bad = self._run(str(SCRIPTS / "delivery_check.py"), "hygiene", "--deliver", str(deliver))
        self.assertEqual(bad.returncode, 1, bad.stdout)
        (deliver / "run.py").unlink()
        (deliver / "dist").mkdir(exist_ok=True)
        (deliver / "dist" / "report.html").write_text("<html>ok</html>", encoding="utf-8")
        ok = self._run(str(SCRIPTS / "delivery_check.py"), "hygiene", "--deliver", str(deliver))
        self.assertEqual(ok.returncode, 0, ok.stdout)


if __name__ == "__main__":
    unittest.main()
