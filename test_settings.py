"""设置模块测试：默认值、持久化、按键绑定和数值调节。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from settings import (
    DEFAULT_BRAKE_KEY,
    DEFAULT_HOLD_HINT_LEAD_S,
    DEFAULT_TARGET_HINT_LEAD_S,
    DEFAULT_THROTTLE_KEY,
    PLAYBACK_SPEED_MAX,
    PLAYBACK_SPEED_MIN,
    SPEC_BY_ATTR,
    Settings,
    adjust_setting,
    bind_key,
    format_setting_value,
    key_label,
    load_settings,
    sanitize_settings,
    save_settings,
)


class SettingsPersistenceTests(unittest.TestCase):
    def test_defaults(self):
        settings = Settings()
        self.assertEqual(settings.throttle_key, DEFAULT_THROTTLE_KEY)
        self.assertEqual(settings.brake_key, DEFAULT_BRAKE_KEY)
        self.assertEqual(settings.playback_speed, 1.0)
        self.assertEqual(settings.target_hint_lead_s, DEFAULT_TARGET_HINT_LEAD_S)
        self.assertEqual(settings.hold_hint_lead_s, DEFAULT_HOLD_HINT_LEAD_S)
        self.assertEqual(settings.chart_file, "default.json")

    def test_missing_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = load_settings(Path(tmp) / "missing.json")
        self.assertEqual(loaded, Settings())

    def test_corrupt_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text("{ not json", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                loaded = load_settings(path)
        self.assertEqual(loaded, Settings())

    def test_non_utf8_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_bytes(b"\xff\xfe\x00")
            with redirect_stdout(io.StringIO()):
                loaded = load_settings(path)
        self.assertEqual(loaded, Settings())

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            settings = Settings(
                throttle_key="q",
                brake_key="e",
                playback_speed=1.5,
                target_hint_lead_s=2.0,
                hold_hint_lead_s=0.5,
                chart_file="warmup.json",
            )
            self.assertTrue(save_settings(settings, path))
            self.assertEqual(load_settings(path), settings)

    def test_load_clamps_numbers_and_sanitizes_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "throttle_key": "space",
                        "brake_key": "r",
                        "playback_speed": 99,
                        "target_hint_lead_s": -5,
                        "hold_hint_lead_s": 99,
                        "chart_file": "charts/foo.json",
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_settings(path)
        self.assertEqual(loaded.throttle_key, DEFAULT_THROTTLE_KEY)
        self.assertEqual(loaded.brake_key, DEFAULT_BRAKE_KEY)
        self.assertEqual(loaded.playback_speed, PLAYBACK_SPEED_MAX)
        self.assertEqual(loaded.target_hint_lead_s, 0.0)
        self.assertEqual(loaded.hold_hint_lead_s, 5.0)
        self.assertEqual(loaded.chart_file, "foo.json")

    def test_invalid_types_fall_back_to_current_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "throttle_key": 5,
                        "playback_speed": "fast",
                        "target_hint_lead_s": True,
                        "hold_hint_lead_s": None,
                        "chart_file": 123,
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_settings(path)
        self.assertEqual(loaded, Settings())

    def test_duplicate_keys_are_sanitized(self):
        settings = Settings(throttle_key="q", brake_key="q")
        sanitize_settings(settings)
        self.assertEqual(settings.throttle_key, "q")
        self.assertEqual(settings.brake_key, DEFAULT_BRAKE_KEY)

        settings = Settings(throttle_key="z", brake_key="z")
        sanitize_settings(settings)
        self.assertEqual(settings.throttle_key, "z")
        self.assertEqual(settings.brake_key, DEFAULT_THROTTLE_KEY)
        self.assertNotEqual(settings.throttle_key, settings.brake_key)


class KeyBindingTests(unittest.TestCase):
    def test_rebind_and_duplicate_rejection(self):
        settings = Settings()
        ok, message = bind_key(settings, "throttle_key", "q")
        self.assertTrue(ok)
        self.assertEqual(settings.throttle_key, "q")
        self.assertIn("Q", message)

        ok, _ = bind_key(settings, "brake_key", "q")
        self.assertFalse(ok)
        self.assertEqual(settings.brake_key, DEFAULT_BRAKE_KEY)

        ok, _ = bind_key(settings, "throttle_key", "z")
        self.assertFalse(ok)
        self.assertEqual(settings.throttle_key, "q")

    def test_reserved_keys_rejected(self):
        for name in ("escape", "r", "space", "w"):
            with self.subTest(name=name):
                settings = Settings()
                ok, _ = bind_key(settings, "throttle_key", name)
                self.assertFalse(ok)
                self.assertEqual(settings.throttle_key, DEFAULT_THROTTLE_KEY)

    def test_key_name_is_normalized(self):
        settings = Settings()
        ok, _ = bind_key(settings, "brake_key", " Left Shift ")
        self.assertTrue(ok)
        self.assertEqual(settings.brake_key, "left shift")

    def test_non_key_attribute_rejected(self):
        with self.assertRaises(ValueError):
            bind_key(Settings(), "playback_speed", "q")


class AdjustTests(unittest.TestCase):
    def test_playback_speed_steps_and_clamps(self):
        settings = Settings()
        self.assertTrue(adjust_setting(settings, "playback_speed", 1))
        self.assertAlmostEqual(settings.playback_speed, 1.05)
        self.assertTrue(adjust_setting(settings, "playback_speed", -1))
        self.assertAlmostEqual(settings.playback_speed, 1.0)

        settings.playback_speed = PLAYBACK_SPEED_MAX
        self.assertFalse(adjust_setting(settings, "playback_speed", 1))
        settings.playback_speed = PLAYBACK_SPEED_MIN
        self.assertFalse(adjust_setting(settings, "playback_speed", -1))

    def test_hint_lead_steps_and_clamps(self):
        settings = Settings()
        for _ in range(100):
            adjust_setting(settings, "target_hint_lead_s", 1)
        self.assertEqual(settings.target_hint_lead_s, 5.0)

        for _ in range(100):
            adjust_setting(settings, "hold_hint_lead_s", 1)
        self.assertEqual(settings.hold_hint_lead_s, 5.0)
        for _ in range(100):
            adjust_setting(settings, "hold_hint_lead_s", -1)
        self.assertEqual(settings.hold_hint_lead_s, 0.0)

    def test_key_and_chart_are_not_float_adjusted(self):
        settings = Settings()
        self.assertFalse(adjust_setting(settings, "throttle_key", 1))
        self.assertFalse(adjust_setting(settings, "chart_file", 1))
        self.assertEqual(settings, Settings())


class FormattingTests(unittest.TestCase):
    def test_values(self):
        settings = Settings()
        self.assertEqual(
            format_setting_value(settings, SPEC_BY_ATTR["playback_speed"]),
            "1.00×",
        )
        self.assertEqual(
            format_setting_value(settings, SPEC_BY_ATTR["target_hint_lead_s"]),
            "1.00 秒",
        )
        self.assertEqual(
            format_setting_value(settings, SPEC_BY_ATTR["throttle_key"]),
            "X",
        )
        self.assertEqual(
            format_setting_value(
                settings,
                SPEC_BY_ATTR["chart_file"],
                chart_label="默认关卡",
            ),
            "默认关卡",
        )

    def test_key_labels(self):
        self.assertEqual(key_label("x"), "X")
        self.assertEqual(key_label("left shift"), "左Shift")
        self.assertEqual(key_label("up"), "↑")


if __name__ == "__main__":
    unittest.main()
