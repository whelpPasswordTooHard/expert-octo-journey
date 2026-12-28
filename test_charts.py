"""谱面文件存储测试：序列化、校验、目录读取和默认谱面。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from charts import (
    CHART_VERSION,
    Chart,
    ChartError,
    chart_from_dict,
    chart_to_dict,
    default_chart,
    ensure_default_chart,
    load_chart,
    load_chart_catalog,
    load_chart_library,
    save_chart,
)
from game import Game, GameState, HoldCircle, Spinner, Target, create_default_objects


class ChartSerializationTests(unittest.TestCase):
    def test_default_chart_roundtrip(self):
        chart = default_chart()
        data = chart_to_dict(chart)
        self.assertEqual(data["version"], CHART_VERSION)
        self.assertEqual(len(chart.objects), 5)
        restored = chart_from_dict(data)
        self.assertEqual(restored.name, chart.name)
        self.assertEqual(chart_to_dict(restored), data)

    def test_default_chart_uses_the_builtin_objects(self):
        self.assertEqual(
            chart_to_dict(default_chart())["objects"],
            chart_to_dict(
                Chart(name="默认关卡", objects=create_default_objects())
            )["objects"],
        )

    def test_target_direction_none_and_zero_are_preserved(self):
        chart = Chart(
            name="方向",
            objects=[
                Target(time_s=1.0, x=0.0, y=0.0, direction_deg=None),
                Target(time_s=2.0, x=0.0, y=0.0, direction_deg=0.0),
            ],
        )
        data = chart_to_dict(chart)
        restored = chart_from_dict(data)
        self.assertIsNone(restored.objects[0].direction_deg)
        self.assertEqual(restored.objects[1].direction_deg, 0.0)

    def test_wait_mode_is_preserved(self):
        chart = Chart(
            name="等待",
            objects=[
                Target(1.0, 0.0, 0.0, wait_mode=True),
                HoldCircle(2.0, 0.0, 0.0, wait_mode=True),
            ],
        )
        data = chart_to_dict(chart)
        self.assertTrue(data["objects"][0]["wait_mode"])
        self.assertTrue(data["objects"][1]["wait_mode"])
        restored = chart_from_dict(data)
        self.assertTrue(restored.objects[0].wait_mode)
        self.assertTrue(restored.objects[1].wait_mode)

    def test_optional_object_fields_use_defaults(self):
        data = {
            "version": 1,
            "name": "测试",
            "objects": [
                {"type": "spinner", "start_time_s": 1.0, "x": 0.0, "y": 0.0},
                {"type": "hold", "start_time_s": 2.0, "x": 0.0, "y": 0.0},
            ],
        }
        chart = chart_from_dict(data)
        spinner = chart.objects[0]
        hold = chart.objects[1]
        self.assertIsInstance(spinner, Spinner)
        self.assertEqual(spinner.radius, 80.0)
        self.assertEqual(spinner.duration_s, 5.0)
        self.assertEqual(spinner.max_turns, 3.0)
        self.assertIsInstance(hold, HoldCircle)
        self.assertEqual(hold.radius, 55.0)
        self.assertEqual(hold.entrance_duration_s, 0.45)
        self.assertEqual(hold.hold_duration_s, 2.0)
        self.assertEqual(hold.max_lifetime_s, 4.5)
        self.assertFalse(hold.wait_mode)

    def test_invalid_charts_are_rejected(self):
        cases = [
            "not a dict",
            {
                "version": 2,
                "objects": [{"type": "target", "time_s": 1, "x": 0, "y": 0}],
            },
            {"version": 1, "objects": []},
            {"version": 1, "objects": [{"type": "nope"}]},
            {"version": 1, "objects": [{"type": "target", "x": 0, "y": 0}]},
            {
                "version": 1,
                "objects": [
                    {"type": "target", "time_s": -1, "x": 0, "y": 0}
                ],
            },
            {
                "version": 1,
                "objects": [
                    {
                        "type": "spinner",
                        "start_time_s": 1,
                        "x": 0,
                        "y": 0,
                        "radius": 0,
                    }
                ],
            },
            {
                "version": 1,
                "objects": [
                    {
                        "type": "hold",
                        "start_time_s": 1,
                        "x": 0,
                        "y": 0,
                        "entrance_duration_s": -0.1,
                    }
                ],
            },
            {
                "version": 1,
                "objects": [
                    {"type": "target", "time_s": "1", "x": 0, "y": 0}
                ],
            },
            {
                "version": 1,
                "objects": [
                    {
                        "type": "target",
                        "time_s": 1,
                        "x": 0,
                        "y": 0,
                        "wait_mode": "yes",
                    }
                ],
            },
            {
                "version": 1,
                "objects": [
                    {
                        "type": "hold",
                        "start_time_s": 1,
                        "x": 0,
                        "y": 0,
                        "wait_mode": 1,
                    }
                ],
            },
        ]
        for data in cases:
            with self.subTest(data=data):
                with self.assertRaises(ChartError):
                    chart_from_dict(data)


class ChartFileTests(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "charts" / "demo.json"
            chart = Chart(
                name="测试谱面",
                description="hello",
                objects=[
                    Target(time_s=1.0, x=0.0, y=0.0),
                    Spinner(start_time_s=2.0, x=10.0, y=-20.0, radius=60.0),
                    HoldCircle(start_time_s=3.0, x=30.0, y=-40.0, radius=50.0),
                ],
            )
            save_chart(chart, path)
            self.assertEqual(chart.source, path)
            loaded = load_chart(path)
            self.assertEqual(loaded.source, path)
            self.assertEqual(loaded.name, "测试谱面")
            self.assertEqual(loaded.description, "hello")
            self.assertEqual(chart_to_dict(loaded), chart_to_dict(chart))

    def test_load_invalid_json_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text("{ not json", encoding="utf-8")
            with self.assertRaises(ChartError):
                load_chart(path)

    def test_non_utf8_chart_is_rejected_and_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_bytes(b"\xff\xfe\x00")
            with self.assertRaises(ChartError):
                load_chart(path)
            with redirect_stdout(io.StringIO()):
                charts = load_chart_catalog(tmp, verbose=False)
            self.assertEqual(charts, [])

    def test_catalog_lists_only_valid_charts(self):
        with tempfile.TemporaryDirectory() as tmp:
            charts_dir = Path(tmp)
            save_chart(
                Chart(name="B", objects=[Target(1.0, 0.0, 0.0)]),
                charts_dir / "b.json",
            )
            save_chart(
                Chart(name="A", objects=[Target(1.0, 0.0, 0.0)]),
                charts_dir / "a.json",
            )
            (charts_dir / "bad.json").write_text("{}", encoding="utf-8")
            (charts_dir / "notes.txt").write_text("ignore me", encoding="utf-8")

            with redirect_stdout(io.StringIO()):
                charts = load_chart_catalog(charts_dir, verbose=False)
            self.assertEqual([chart.name for chart in charts], ["A", "B"])
            self.assertEqual([chart.file_name for chart in charts], ["a.json", "b.json"])

    def test_library_creates_default_when_directory_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            charts_dir = Path(tmp) / "charts"
            charts = load_chart_library(charts_dir, verbose=False)
            self.assertEqual(len(charts), 1)
            self.assertEqual(charts[0].name, "默认关卡")
            self.assertEqual(len(charts[0].objects), 5)
            self.assertTrue((charts_dir / "default.json").is_file())

    def test_ensure_default_chart_keeps_existing_file_unless_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            charts_dir = Path(tmp)
            path = charts_dir / "default.json"
            save_chart(
                Chart(name="自定义", objects=[Target(1.0, 0.0, 0.0)]),
                path,
            )
            returned = ensure_default_chart(charts_dir)
            self.assertEqual(returned, path)
            self.assertEqual(load_chart(path).name, "自定义")

            ensure_default_chart(charts_dir, overwrite=True)
            self.assertEqual(load_chart(path).name, "默认关卡")

    def test_chart_file_can_start_a_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "default.json"
            save_chart(default_chart(), path)
            chart = load_chart(path)
            game = Game(
                chart.objects,
                chart_name=chart.name,
                failure_enabled=False,
            )
            self.assertEqual(game.chart_name, "默认关卡")
            game.set_wait_mode(False)
            game.start_new_run()
            for _ in range(int(20.0 * 60)):
                game.advance(1.0 / 60.0)
            self.assertEqual(game.state, GameState.FINISHED)
            self.assertAlmostEqual(game.max_score, 11.0)


if __name__ == "__main__":
    unittest.main()
