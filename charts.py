"""谱面文件存储：从 charts/*.json 读取/保存关卡数据。

一个谱面文件是 UTF-8 JSON，结构如下::

    {
      "version": 1,
      "name": "关卡名称",
      "description": "可选说明",
      "objects": [
        {"type": "target",  "time_s": 5.0, "x": -50, "y": -100, "direction_deg": null},
        {"type": "spinner", "start_time_s": 8.0, "x": 0, "y": -88, "radius": 80},
        {"type": "hold",    "start_time_s": 13.0, "x": 80, "y": -80, "radius": 55}
      ]
    }

``type`` 为 ``target`` / ``spinner`` / ``hold``；省略的可选字段使用游戏中的默认值。
解析失败的文件会被跳过并给出警告，不会阻止游戏启动。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Union

from game import (
    HOLD_DURATION,
    HOLD_ENTRANCE_DURATION,
    HOLD_MAX_LIFETIME,
    HOLD_RADIUS,
    SPINNER_DURATION,
    SPINNER_MAX_TURNS,
    SPINNER_RADIUS,
    HitObject,
    HoldCircle,
    Spinner,
    Target,
    create_default_objects,
)

CHART_VERSION = 1
PROJECT_DIR = Path(__file__).resolve().parent
CHARTS_DIR = PROJECT_DIR / "charts"
DEFAULT_CHART_FILE = "default.json"


class ChartError(Exception):
    """谱面文件格式或读取错误。"""


@dataclass
class Chart:
    name: str
    objects: list[HitObject]
    description: str = ""
    source: Optional[Path] = None
    exercise: Optional[int] = None

    @property
    def file_name(self) -> Optional[str]:
        return self.source.name if self.source is not None else None


def default_chart() -> Chart:
    """内置默认谱面；charts/default.json 缺失时用它生成。"""
    return Chart(
        name="默认关卡",
        description="原项目的三个方向圆圈 + 转盘 + 保持圈",
        objects=create_default_objects(),
    )


def object_to_dict(obj: HitObject) -> dict[str, Any]:
    if isinstance(obj, Target):
        return {
            "type": "target",
            "time_s": obj.time_s,
            "x": obj.x,
            "y": obj.y,
            "direction_deg": obj.direction_deg,
            "lead_multiplier": obj.lead_multiplier,
            "section": obj.section,
            "wait_mode": obj.wait_mode,
        }
    if isinstance(obj, Spinner):
        return {
            "type": "spinner",
            "start_time_s": obj.start_time_s,
            "x": obj.x,
            "y": obj.y,
            "radius": obj.radius,
            "duration_s": obj.duration_s,
            "max_turns": obj.max_turns,
        }
    if isinstance(obj, HoldCircle):
        return {
            "type": "hold",
            "start_time_s": obj.start_time_s,
            "x": obj.x,
            "y": obj.y,
            "radius": obj.radius,
            "entrance_duration_s": obj.entrance_duration_s,
            "hold_duration_s": obj.hold_duration_s,
            "max_lifetime_s": obj.max_lifetime_s,
            "wait_mode": obj.wait_mode,
        }
    raise ChartError(f"不支持的物体类型：{type(obj).__name__}")


def chart_to_dict(chart: Chart) -> dict[str, Any]:
    return {
        "version": CHART_VERSION,
        "name": chart.name.strip() or "未命名谱面",
        "description": chart.description,
        "exercise": chart.exercise,
        "objects": [object_to_dict(obj) for obj in chart.objects],
    }


def _number(data: dict[str, Any], key: str, context: str) -> float:
    if key not in data:
        raise ChartError(f"{context} 缺少必填字段 {key}")
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChartError(f"{context} 的 {key} 必须是数字")
    number = float(value)
    if not math.isfinite(number):
        raise ChartError(f"{context} 的 {key} 必须是有限数字")
    return number


def _optional_number(
    data: dict[str, Any],
    key: str,
    context: str,
    default: Optional[float],
) -> Optional[float]:
    if key not in data or data[key] is None:
        return default
    return _number(data, key, context)


def _optional_bool(
    data: dict[str, Any],
    key: str,
    context: str,
    default: bool,
) -> bool:
    if key not in data or data[key] is None:
        return default
    value = data[key]
    if not isinstance(value, bool):
        raise ChartError(f"{context} 的 {key} 必须是 true 或 false")
    return value


def _parse_object(data: Any, index: int) -> HitObject:
    context = f"第 {index + 1} 个物体"
    if not isinstance(data, dict):
        raise ChartError(f"{context} 必须是 JSON 对象")

    kind = data.get("type")
    if kind == "target":
        time_s = _number(data, "time_s", context)
        x = _number(data, "x", context)
        y = _number(data, "y", context)
        direction = _optional_number(data, "direction_deg", context, None)
        wait_mode = _optional_bool(data, "wait_mode", context, False)
        lead = _optional_number(data, "lead_multiplier", context, 1.0)
        section = data.get("section", "")
        if not 1 <= lead <= 3 or not isinstance(section, str):
            raise ChartError(f"{context} 的提示倍率应在 1 至 3 之间，段名须为文本")
        if time_s < 0.0:
            raise ChartError(f"{context} 的 time_s 不能为负数")
        return Target(
            time_s=time_s,
            x=x,
            y=y,
            direction_deg=direction,
            section=section.strip(),
            lead_multiplier=lead,
            wait_mode=wait_mode,
        )

    if kind == "spinner":
        start_time_s = _number(data, "start_time_s", context)
        x = _number(data, "x", context)
        y = _number(data, "y", context)
        radius = _optional_number(data, "radius", context, SPINNER_RADIUS)
        duration_s = _optional_number(data, "duration_s", context, SPINNER_DURATION)
        max_turns = _optional_number(data, "max_turns", context, SPINNER_MAX_TURNS)
        if start_time_s < 0.0:
            raise ChartError(f"{context} 的 start_time_s 不能为负数")
        if radius is None or radius <= 0.0:
            raise ChartError(f"{context} 的 radius 必须大于 0")
        if duration_s is None or duration_s <= 0.0:
            raise ChartError(f"{context} 的 duration_s 必须大于 0")
        if max_turns is None or max_turns <= 0.0:
            raise ChartError(f"{context} 的 max_turns 必须大于 0")
        return Spinner(
            start_time_s=start_time_s,
            x=x,
            y=y,
            radius=radius,
            duration_s=duration_s,
            max_turns=max_turns,
        )

    if kind == "hold":
        start_time_s = _number(data, "start_time_s", context)
        x = _number(data, "x", context)
        y = _number(data, "y", context)
        radius = _optional_number(data, "radius", context, HOLD_RADIUS)
        entrance_duration_s = _optional_number(
            data,
            "entrance_duration_s",
            context,
            HOLD_ENTRANCE_DURATION,
        )
        hold_duration_s = _optional_number(
            data,
            "hold_duration_s",
            context,
            HOLD_DURATION,
        )
        max_lifetime_s = _optional_number(
            data,
            "max_lifetime_s",
            context,
            HOLD_MAX_LIFETIME,
        )
        wait_mode = _optional_bool(data, "wait_mode", context, False)
        if start_time_s < 0.0:
            raise ChartError(f"{context} 的 start_time_s 不能为负数")
        if radius is None or radius <= 0.0:
            raise ChartError(f"{context} 的 radius 必须大于 0")
        if entrance_duration_s is None or entrance_duration_s < 0.0:
            raise ChartError(f"{context} 的 entrance_duration_s 不能为负数")
        if hold_duration_s is None or hold_duration_s <= 0.0:
            raise ChartError(f"{context} 的 hold_duration_s 必须大于 0")
        if max_lifetime_s is None or max_lifetime_s <= 0.0:
            raise ChartError(f"{context} 的 max_lifetime_s 必须大于 0")
        return HoldCircle(
            start_time_s=start_time_s,
            x=x,
            y=y,
            radius=radius,
            entrance_duration_s=entrance_duration_s,
            hold_duration_s=hold_duration_s,
            max_lifetime_s=max_lifetime_s,
            wait_mode=wait_mode,
        )

    raise ChartError(
        f"{context} 的类型 {kind!r} 无法识别（可用：target、spinner、hold）"
    )


def chart_from_dict(
    data: Any,
    source: Optional[Union[str, Path]] = None,
    default_name: str = "",
) -> Chart:
    if not isinstance(data, dict):
        raise ChartError("谱面文件顶层必须是 JSON 对象")

    version = data.get("version", CHART_VERSION)
    if (
        isinstance(version, bool)
        or not isinstance(version, (int, float))
        or version != CHART_VERSION
    ):
        raise ChartError(
            f"不支持的谱面版本：{version!r}（当前支持 {CHART_VERSION}）"
        )

    objects_data = data.get("objects")
    if not isinstance(objects_data, list) or not objects_data:
        raise ChartError("谱面的 objects 必须是非空列表")
    objects = [_parse_object(item, index) for index, item in enumerate(objects_data)]

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = default_name or "未命名谱面"
    description = data.get("description", "")
    if not isinstance(description, str):
        description = ""

    exercise = data.get("exercise")
    if exercise is not None and (type(exercise) is not int or exercise not in range(1, 10)):
        raise ChartError("仅支持关卡配乐 1 至 9")
    return Chart(
        exercise=exercise,
        name=name.strip(),
        objects=objects,
        description=description,
        source=Path(source) if source is not None else None,
    )


def load_chart(path: Union[str, Path]) -> Chart:
    chart_path = Path(path)
    try:
        raw = chart_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ChartError(
            f"无法读取谱面文件 {chart_path.name}：{exc}"
        ) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ChartError(
            f"谱面文件 {chart_path.name} 不是有效 JSON：{exc}"
        ) from exc
    return chart_from_dict(data, source=chart_path, default_name=chart_path.stem)


def save_chart(chart: Chart, path: Union[str, Path]) -> None:
    chart_path = Path(path)
    payload = chart_to_dict(chart)
    # 写盘前先经过一次解析校验，避免把 NaN、非法类型等写进文件。
    chart_from_dict(payload, source=chart_path)
    try:
        chart_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = chart_path.with_name(chart_path.name + ".tmp")
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(chart_path)
    except (OSError, UnicodeError) as exc:
        raise ChartError(
            f"无法保存谱面文件 {chart_path.name}：{exc}"
        ) from exc
    chart.source = chart_path


def list_chart_files(
    directory: Optional[Union[str, Path]] = None,
) -> list[Path]:
    charts_dir = Path(directory) if directory is not None else CHARTS_DIR
    if not charts_dir.is_dir():
        return []
    return sorted(
        (
            path
            for path in charts_dir.iterdir()
            if path.is_file() and path.suffix.lower() == ".json"
        ),
        key=lambda path: path.name.lower(),
    )


def load_chart_catalog(
    directory: Optional[Union[str, Path]] = None,
    verbose: bool = True,
) -> list[Chart]:
    """读取目录中的全部合法谱面；损坏的文件会被跳过。"""
    charts: list[Chart] = []
    for path in list_chart_files(directory):
        try:
            charts.append(load_chart(path))
        except ChartError as exc:
            if verbose:
                print(f"警告：跳过谱面 {path.name}：{exc}", flush=True)
    return charts


def ensure_default_chart(
    directory: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Path:
    charts_dir = Path(directory) if directory is not None else CHARTS_DIR
    path = charts_dir / DEFAULT_CHART_FILE
    if overwrite or not path.exists():
        charts_dir.mkdir(parents=True, exist_ok=True)
        save_chart(default_chart(), path)
    return path


def load_chart_library(
    directory: Optional[Union[str, Path]] = None,
    verbose: bool = True,
) -> list[Chart]:
    """读取谱面库；没有任何合法谱面时生成/修复默认谱面。"""
    charts = load_chart_catalog(directory, verbose=verbose)
    if not charts:
        try:
            ensure_default_chart(directory, overwrite=True)
        except ChartError:
            pass
        charts = load_chart_catalog(directory, verbose=verbose)
    if not charts:
        # 极端情况下（例如没有写权限）仍保证游戏可以启动。
        charts = [default_chart()]
    return charts
