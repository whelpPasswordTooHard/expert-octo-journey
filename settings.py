"""用户设置：按键绑定、播放倍速与提示提前时间。

设置保存在项目目录的 settings.json 中。本模块不依赖 pygame，方便单独测试；
按键以 ``pygame.key.name()`` 返回的字符串名字保存（例如 ``x``、``left shift``）。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Union

PROJECT_DIR = Path(__file__).resolve().parent
SETTINGS_FILENAME = "settings.json"
DEFAULT_SETTINGS_PATH = PROJECT_DIR / SETTINGS_FILENAME

DEFAULT_THROTTLE_KEY = "x"
DEFAULT_BRAKE_KEY = "z"
DEFAULT_PLAYBACK_SPEED = 1.0
DEFAULT_TARGET_HINT_LEAD_S = 1.0
DEFAULT_HOLD_HINT_LEAD_S = 0.0
DEFAULT_CHART_FILE = "default.json"

PLAYBACK_SPEED_MIN = 0.25
PLAYBACK_SPEED_MAX = 2.0
PLAYBACK_SPEED_STEP = 0.05

HINT_LEAD_MIN = 0.0
HINT_LEAD_MAX = 5.0
HINT_LEAD_STEP = 0.1

# 这些键用于退出、重开、开始游戏或切换等待模式，不允许绑定为油门/刹车。
RESERVED_KEYS = ("escape", "r", "space", "w")


@dataclass(frozen=True)
class SettingSpec:
    """设置界面中的一行。"""

    attr: str
    label: str
    kind: str  # "key" | "float" | "chart"
    minimum: float = 0.0
    maximum: float = 0.0
    step: float = 0.0
    unit: str = ""


SETTINGS_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("throttle_key", "油门键（提高跟随刚度）", "key"),
    SettingSpec("brake_key", "刹车键（提高阻尼）", "key"),
    SettingSpec(
        "playback_speed",
        "播放倍速",
        "float",
        PLAYBACK_SPEED_MIN,
        PLAYBACK_SPEED_MAX,
        PLAYBACK_SPEED_STEP,
        "×",
    ),
    SettingSpec(
        "target_hint_lead_s",
        "圆圈提示提前",
        "float",
        HINT_LEAD_MIN,
        HINT_LEAD_MAX,
        HINT_LEAD_STEP,
        " 秒",
    ),
    SettingSpec(
        "hold_hint_lead_s",
        "保持圈放射线提示提前",
        "float",
        HINT_LEAD_MIN,
        HINT_LEAD_MAX,
        HINT_LEAD_STEP,
        " 秒",
    ),
    SettingSpec("chart_file", "谱面", "chart"),
)
SPEC_BY_ATTR = {spec.attr: spec for spec in SETTINGS_SPECS}

_KEY_LABELS = {
    "space": "空格",
    "return": "回车",
    "enter": "回车",
    "escape": "Esc",
    "tab": "Tab",
    "backspace": "退格",
    "delete": "Delete",
    "insert": "Insert",
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
    "left shift": "左Shift",
    "right shift": "右Shift",
    "left ctrl": "左Ctrl",
    "right ctrl": "右Ctrl",
    "left alt": "左Alt",
    "right alt": "右Alt",
    "caps lock": "CapsLock",
    "page up": "PageUp",
    "page down": "PageDown",
    "home": "Home",
    "end": "End",
}


def key_label(name: str) -> str:
    """把 pygame 的按键名转成界面显示文字。"""
    normalized = (name or "").strip().lower()
    return _KEY_LABELS.get(normalized, normalized.upper())


@dataclass
class Settings:
    throttle_key: str = DEFAULT_THROTTLE_KEY
    brake_key: str = DEFAULT_BRAKE_KEY
    playback_speed: float = DEFAULT_PLAYBACK_SPEED
    target_hint_lead_s: float = DEFAULT_TARGET_HINT_LEAD_S
    hold_hint_lead_s: float = DEFAULT_HOLD_HINT_LEAD_S
    chart_file: str = DEFAULT_CHART_FILE
    practice_threshold: int = 40


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _coerce_key(value: Any, fallback: str) -> str:
    if isinstance(value, str):
        name = value.strip().lower()
        if 0 < len(name) <= 64:
            return name
    return fallback


def _coerce_float(
    value: Any,
    fallback: float,
    minimum: float,
    maximum: float,
) -> float:
    if isinstance(value, bool):
        return fallback
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(number):
        return fallback
    return clamp(number, minimum, maximum)


def _coerce_chart_file(value: Any, fallback: str) -> str:
    if isinstance(value, str):
        name = Path(value.strip()).name
        if name and name not in (".", "..") and len(name) <= 255:
            return name
    return fallback


def sanitize_settings(settings: Settings) -> Settings:
    """修正手动编辑或旧版本设置文件中不合法的按键绑定。"""
    if settings.throttle_key in RESERVED_KEYS:
        settings.throttle_key = DEFAULT_THROTTLE_KEY
    if settings.brake_key in RESERVED_KEYS:
        settings.brake_key = DEFAULT_BRAKE_KEY
    if settings.throttle_key == settings.brake_key:
        if settings.throttle_key != DEFAULT_BRAKE_KEY:
            settings.brake_key = DEFAULT_BRAKE_KEY
        else:
            settings.brake_key = DEFAULT_THROTTLE_KEY
    if not settings.chart_file:
        settings.chart_file = DEFAULT_CHART_FILE
    return settings


def settings_from_dict(data: dict[str, Any]) -> Settings:
    settings = Settings()
    for spec in SETTINGS_SPECS:
        if spec.attr not in data:
            continue
        value = data[spec.attr]
        current = getattr(settings, spec.attr)
        if spec.kind == "key":
            setattr(settings, spec.attr, _coerce_key(value, current))
        elif spec.kind == "float":
            setattr(
                settings,
                spec.attr,
                _coerce_float(value, current, spec.minimum, spec.maximum),
            )
        else:
            setattr(settings, spec.attr, _coerce_chart_file(value, current))
    settings.practice_threshold = round(_coerce_float(
        data.get("practice_threshold"), settings.practice_threshold, 0, 100
    ))
    return sanitize_settings(settings)


def load_settings(
    path: Optional[Union[str, Path]] = None,
) -> Settings:
    """读取设置；文件缺失或损坏时退回默认设置。"""
    settings_path = Path(path) if path is not None else DEFAULT_SETTINGS_PATH
    try:
        raw = settings_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Settings()
    except (OSError, UnicodeError) as exc:
        print(
            f"警告：读取设置失败（{settings_path}）：{exc}；使用默认设置。",
            flush=True,
        )
        return Settings()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            f"警告：设置文件不是有效 JSON（{settings_path}）：{exc}；使用默认设置。",
            flush=True,
        )
        return Settings()

    if not isinstance(data, dict):
        print(
            f"警告：设置文件顶层不是 JSON 对象（{settings_path}）；使用默认设置。",
            flush=True,
        )
        return Settings()
    return settings_from_dict(data)


def save_settings(
    settings: Settings,
    path: Optional[Union[str, Path]] = None,
) -> bool:
    """保存设置；失败时打印警告但不让游戏崩溃。"""
    settings_path = Path(path) if path is not None else DEFAULT_SETTINGS_PATH
    payload = {spec.attr: getattr(settings, spec.attr) for spec in SETTINGS_SPECS}
    payload["practice_threshold"] = settings.practice_threshold
    try:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = settings_path.with_name(settings_path.name + ".tmp")
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(settings_path)
    except (OSError, UnicodeError) as exc:
        print(
            f"警告：保存设置失败（{settings_path}）：{exc}",
            flush=True,
        )
        return False
    return True


def bind_key(
    settings: Settings,
    attr: str,
    key_name: str,
) -> tuple[bool, str]:
    """把油门/刹车绑定到新按键，返回 (是否成功, 提示文字)。"""
    spec = SPEC_BY_ATTR.get(attr)
    if spec is None or spec.kind != "key":
        raise ValueError(f"不支持的按键绑定字段：{attr}")

    name = (key_name or "").strip().lower()
    if not name:
        return False, "没有识别到有效按键"
    if name in RESERVED_KEYS:
        return False, (
            f"{key_label(name)} 已被游戏功能键（退出/重开/开始/等待模式）占用，"
            "请换一个键"
        )

    other_attr = "brake_key" if attr == "throttle_key" else "throttle_key"
    if name == getattr(settings, other_attr):
        other_label = SPEC_BY_ATTR[other_attr].label
        return False, f"这个键已经绑定为{other_label}，请换一个键"

    setattr(settings, attr, name)
    return True, f"{spec.label} 已设为 {key_label(name)}"


def adjust_setting(settings: Settings, attr: str, direction: int) -> bool:
    """把数值设置调整 direction 步；到达边界时返回 False。"""
    spec = SPEC_BY_ATTR.get(attr)
    if spec is None or spec.kind != "float":
        return False
    old_value = getattr(settings, attr)
    new_value = clamp(
        old_value + direction * spec.step,
        spec.minimum,
        spec.maximum,
    )
    new_value = round(new_value, 6)
    if abs(new_value - old_value) < 1e-9:
        return False
    setattr(settings, attr, new_value)
    return True


def format_setting_value(
    settings: Settings,
    spec: SettingSpec,
    chart_label: str = "",
) -> str:
    """设置界面右侧显示的值。"""
    value = getattr(settings, spec.attr)
    if spec.kind == "key":
        return key_label(value)
    if spec.kind == "float":
        return f"{value:.2f}{spec.unit}"
    return chart_label or str(value)
