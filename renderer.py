"""Pygame 渲染。

所有绘制坐标使用原 Gandi 舞台的逻辑坐标：
    x ∈ [-320, 320]
    y ∈ [-180, 180]
绘制时统一乘以 scale，因此物体和窗口的比例不会随分辨率改变。
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import pygame

from game import (
    SPINNER_POINTS_PER_TURN,
    TARGET_LINGER_AFTER,
    GameState,
    HoldCircle,
    Spinner,
)
from physics import (
    TARGET_INNER_RADIUS,
    TARGET_RADIUS,
    STAGE_HALF_HEIGHT,
    STAGE_HALF_WIDTH,
    STAGE_HEIGHT,
    STAGE_WIDTH,
    SLIDER_LIMIT,
    approach_radius,
)
from settings import (
    SETTINGS_SPECS,
    Settings,
    format_setting_value,
    key_label,
)

if TYPE_CHECKING:  # 避免运行时循环导入
    from game import Game

# 颜色沿用原项目的黑/白/绿/粉配色。
INK = (0, 0, 0)
PAPER = (255, 255, 255)
PIVOT_COLOR = (191, 255, 0)
BOB_COLOR = (255, 0, 161)
PANEL_BG = (17, 17, 17)
PANEL_FG = (255, 255, 255)
PANEL_MUTED = (200, 200, 200)

# 类古早 Flash 风格的主界面配色：选关与游玩统一使用浅蓝色。
GAME_BG = (173, 216, 230)
FRAME_COLOR = (114, 170, 198)  # 比主背景略深的浅蓝色，用于界面边框/轨道
SELECT_CARD = (226, 246, 255)
SELECT_TRACK = (122, 178, 208)
SELECT_ACCENT = (0, 120, 200)
SELECT_MUTED = (42, 74, 96)

# 小车 + 支点 + 卡通杆 + 球（粗黑描边，无阴影）。
CART_COLOR = (255, 221, 64)
CART_HUB_COLOR = (245, 245, 245)
ROD_COLOR = (255, 163, 26)
BOB_HIGHLIGHT = (255, 255, 255)
# 轨道与小车的视觉纵坐标；支点仍固定在 y=0，因此看起来位于小车上方。
CART_RAIL_Y = -24.0

# 早期 osu!（押忍战斗应援团）转盘贴图。
SPINNER_IMAGE_PATH = Path(__file__).resolve().parent / "assets" / "spinner_ouendan.png"
SPINNER_IMAGE_RADIUS = 218.0

# 转盘配色。
SPINNER_LIGHT = (240, 240, 240)
SPINNER_DARK = (205, 205, 205)
SPINNER_ACCENT = (0, 120, 255)
SPINNER_CONTACT = (0, 170, 90)

# 保持圈配色。
HOLD_COLOR = (0, 150, 165)
HOLD_GREEN = (0, 195, 95)

# 失败与等待提示配色。
FAILURE_COLOR = (230, 30, 45)
FAILURE_COLOR_DARK = (120, 0, 15)
FAILURE_COLOR_LIGHT = (255, 130, 130)
WAIT_COLOR = (235, 140, 0)
WAIT_MODE_OFF_COLOR = (135, 135, 135)
FAILURE_FLASH_INTERVAL = 0.1

# 淡入淡出时长（秒）。
DOT_INTERVAL_S = 0.5
DOT_BLUE = (26, 117, 235)
TARGET_FADE_IN = 0.30
TARGET_FADE_OUT = TARGET_LINGER_AFTER
SPINNER_FADE_IN = 0.30
SPINNER_FADE_OUT = 0.25
HOLD_FADE_OUT = 0.20

# 设置界面布局（逻辑坐标）。
SETTINGS_ROW_YS = (88.0, 54.0, 20.0, -14.0, -48.0, -82.0)
SETTINGS_ROW_HALF_HEIGHT = 14.0
SETTINGS_BUTTON_HALF_HEIGHT = 12.0
SETTINGS_BUTTON_HALF_WIDTH = 13.0
SETTINGS_DECREMENT_X = 205.0
SETTINGS_INCREMENT_X = 250.0
SETTINGS_BIND_X = 228.0
SETTINGS_BIND_HALF_WIDTH = 45.0

FONT_ENV_VAR = "PENDULUM_OSU_FONT"

# 常见的中文字体文件。优先使用明确文件路径，避免 pygame 的字体匹配漏掉 TTC。
FONT_CANDIDATES = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def find_chinese_font() -> Optional[str]:
    """寻找一个能显示中文的字体文件。

    可以通过环境变量 PENDULUM_OSU_FONT 指定字体路径。
    如果找不到，返回 None，Pygame 会退回默认字体（可能无法显示中文）。
    """
    env_font = os.environ.get(FONT_ENV_VAR)
    if env_font and os.path.isfile(env_font):
        return env_font

    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            return path

    try:
        if not pygame.font.get_init():
            pygame.font.init()
        matched = pygame.font.match_font(
            "pingfangsc,hiraginosansgb,stheitimedium,arialunicodems,"
            "microsoftyahei,simhei,notosanscjksc,notosanscjk"
        )
        if matched and os.path.isfile(matched):
            return matched
    except (pygame.error, OSError):
        pass

    return None


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def shorten_text(text: str, limit: int) -> str:
    """按字符数截断过长的标题/谱面名。"""
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


class PygameRenderer:
    """把 Game 状态画到 Pygame Surface 上。"""

    def __init__(
        self,
        screen: pygame.Surface,
        width: int,
        height: int,
        font_path: Optional[str] = None,
    ) -> None:
        self.screen = screen
        self.width = width
        self.height = height
        self.scale = width / STAGE_WIDTH
        self.font_path = font_path
        self._font_cache: dict[int, pygame.font.Font] = {}
        self.object_layer = pygame.Surface((width, height), pygame.SRCALPHA)
        self.effect_layer = pygame.Surface((width, height), pygame.SRCALPHA)
        self.spinner_image = None
        if SPINNER_IMAGE_PATH.is_file():
            try:
                self.spinner_image = pygame.image.load(str(SPINNER_IMAGE_PATH)).convert_alpha()
            except pygame.error:
                self.spinner_image = None

        if abs(self.scale - height / STAGE_HEIGHT) > 1e-6:
            raise ValueError("窗口必须保持 16:9")

        if font_path is None:
            print(
                "警告：没有找到中文字体，界面中文可能显示为方块。"
                "可以设置环境变量 PENDULUM_OSU_FONT 指向一个中文 .ttf/.ttc 文件。",
                flush=True,
            )

    # ------------------------------------------------------------------
    # 坐标、颜色与字体
    # ------------------------------------------------------------------
    def _to_screen(self, x: float, y: float) -> tuple[int, int]:
        return (
            int(round((x + STAGE_HALF_WIDTH) * self.scale)),
            int(round((STAGE_HALF_HEIGHT - y) * self.scale)),
        )

    def _to_logical(self, px: float, py: float) -> tuple[float, float]:
        """把窗口像素坐标换算回 640×360 舞台逻辑坐标。"""
        return (
            px / self.scale - STAGE_HALF_WIDTH,
            STAGE_HALF_HEIGHT - py / self.scale,
        )

    def _px(self, logical_length: float) -> int:
        return max(1, int(round(logical_length * self.scale)))

    def _rgba(self, color: tuple[int, int, int], alpha: float) -> tuple[int, int, int, int]:
        return (
            color[0],
            color[1],
            color[2],
            int(round(clamp01(alpha) * 255.0)),
        )

    def _font(self, logical_pixels: float) -> pygame.font.Font:
        size = max(1, int(round(logical_pixels * self.scale)))
        if size not in self._font_cache:
            self._font_cache[size] = pygame.font.Font(self.font_path, size)
        return self._font_cache[size]

    def _arc_points(
        self,
        center: tuple[int, int],
        radius: int,
        start_deg: float,
        end_deg: float,
        segments: int,
    ) -> list[tuple[int, int]]:
        cx, cy = center
        points: list[tuple[int, int]] = []
        for i in range(segments + 1):
            angle = math.radians(start_deg + (end_deg - start_deg) * i / segments)
            points.append(
                (
                    int(round(cx + radius * math.cos(angle))),
                    int(round(cy - radius * math.sin(angle))),
                )
            )
        return points

    def _draw_arc(
        self,
        color: tuple[int, int, int],
        center: tuple[int, int],
        radius: int,
        start_deg: float,
        end_deg: float,
        width: int,
        alpha: float,
    ) -> None:
        if alpha <= 0.0 or abs(end_deg - start_deg) <= 1e-6:
            return
        segments = max(2, int(abs(end_deg - start_deg) / 5.0) + 1)
        points = self._arc_points(center, radius, start_deg, end_deg, segments)
        rgba = self._rgba(color, alpha)
        for i in range(1, len(points)):
            pygame.draw.line(
                self.object_layer,
                rgba,
                points[i - 1],
                points[i],
                width,
            )

    # ------------------------------------------------------------------
    # 淡入淡出透明度
    # ------------------------------------------------------------------
    def _target_alpha(
        self,
        target,
        now: float,
        hint_lead_s: float,
    ) -> float:
        lead = max(0.0, hint_lead_s)
        remaining = target.time_s - now
        if remaining > lead + 1e-9 or remaining < -TARGET_LINGER_AFTER:
            return 0.0
        fade_in = 1.0
        fade_in_duration = min(TARGET_FADE_IN, lead)
        if fade_in_duration > 0.0 and remaining > lead - fade_in_duration:
            fade_in = (lead - remaining) / fade_in_duration
        fade_out = 1.0
        if remaining < 0.0:
            fade_out = (
                (remaining + TARGET_LINGER_AFTER) / TARGET_FADE_OUT
                if TARGET_FADE_OUT > 0.0
                else 0.0
            )
        return clamp01(fade_in) * clamp01(fade_out)

    def _spinner_alpha(self, spinner: Spinner, now: float) -> float:
        if spinner.active:
            elapsed = now - spinner.start_time_s
            return clamp01(elapsed / SPINNER_FADE_IN) if SPINNER_FADE_IN > 0 else 1.0
        if spinner.finished and spinner.finished_at is not None:
            elapsed = now - spinner.finished_at
            return clamp01(1.0 - elapsed / SPINNER_FADE_OUT) if SPINNER_FADE_OUT > 0 else 0.0
        return 0.0

    @staticmethod
    def _hold_visual_start(hold: HoldCircle, hint_lead_s: float) -> float:
        return hold.start_time_s - max(0.0, hint_lead_s)

    def _hold_alpha(
        self,
        hold: HoldCircle,
        now: float,
        hint_lead_s: float,
    ) -> float:
        if now < self._hold_visual_start(hold, hint_lead_s):
            return 0.0
        if hold.finished and hold.finished_at is not None:
            elapsed = now - hold.finished_at
            return (
                clamp01(1.0 - elapsed / HOLD_FADE_OUT)
                if HOLD_FADE_OUT > 0
                else 0.0
            )
        return 1.0

    def _object_failed(self, game: "Game", obj) -> bool:
        return (
            game.failed_object is obj
            and game.state in (GameState.FAILING, GameState.FAILED)
        )

    def _failure_flash_on(self, game: "Game") -> bool:
        if game.failed_object is None:
            return False
        if game.state is GameState.FAILED:
            return True
        return int(game.failure_elapsed / FAILURE_FLASH_INTERVAL) % 2 == 0

    # ------------------------------------------------------------------
    # 主渲染入口
    # ------------------------------------------------------------------
    def threshold_at(self, pixel_x):
        logical_x = pixel_x / self.scale - STAGE_HALF_WIDTH
        return max(0, min(100, round((logical_x + 110) / 2.6)))

    def selection(self, rows, active, practice, waiting, chart, auto=False, notice=""):
        bg, card, accent = GAME_BG, SELECT_CARD, SELECT_ACCENT
        self.screen.fill(bg)
        self._draw_text_center(0, 146, "滑块单摆   /   选择关卡", 24, INK)
        self._draw_text_center(0, 114, shorten_text(notice or chart.description, 42), 12, SELECT_MUTED)
        for i, (name, value) in enumerate(rows):
            y = 82 - i * 32
            color = accent if i == active else INK
            self._draw_rect_logical(-250, y-15, 250, y+15, PAPER if i == active else card)
            self._draw_rect_logical(-250, y-15, 250, y+15, FRAME_COLOR, width=self._px(3.0))
            if i == active:
                self._draw_rect_logical(-250, y-15, -246, y+15, accent)
            self._draw_text_midleft(-225, y, name, 14, color)
            if i == 4:
                end = -110 + 2.6 * value
                self._draw_rect_logical(-110, y-2, 150, y+2, SELECT_TRACK)
                self._draw_rect_logical(-110, y-2, end, y+2, accent)
                knob = self._to_screen(end, y)
                pygame.draw.circle(self.screen, FRAME_COLOR, knob, self._px(7))
                pygame.draw.circle(self.screen, accent, knob, self._px(5))
                self._draw_text_center(200, y, f"{value}%", 15, color)
                continue
            self._draw_text_center(45, y, shorten_text(value, 20), 15, color)
            for x, arrow in ((-110, "＜"), (220, "＞")):
                self._draw_text_center(x, y, arrow, 14, color)
        if practice:
            hint = "单项低于失败线时重试，0% 可随意练习   ·   W 等待：" + ("开" if waiting else "关")
        else:
            hint = "自动演示 · 固定 1 倍速 · 失败线 0% · 优先使用已验证解法" if auto else "固定 1 倍速   ·   失败后从关首重试   ·   黄色虚线提示摆球距离"
            self._draw_text_center(0, -6, "按住左键牵引滑块，摆球碰圈时自动判定", 14, INK)
            self._draw_text_center(0, -32, "箭头圈需顺向穿过，虚线保持圈需持续停留", 13, SELECT_MUTED)
        self._draw_text_center(0, -75 if practice else -69, hint, 12, SELECT_MUTED)
        self._draw_rect_logical(-110, -123, 110, -91, accent)
        self._draw_rect_logical(-110, -123, 110, -91, FRAME_COLOR, width=self._px(3.0))
        self._draw_text_center(0, -107, "自动演示" if auto else ("开始练习" if practice else "开始挑战"), 16, PAPER)
        self._draw_text_center(0, -150, "↑↓ 选择   ←→ 切换   空格开始   F1 社区谱面   S 设置   Esc 退出", 12, SELECT_MUTED)

    def _waiting_ring(self, game, obj=None, alpha=1.0):
        obj = obj or game.waiting_object
        if obj is None:
            return
        distance = math.dist((obj.x, obj.y), game.get_bob_position())
        if distance <= 0 or game._wait_condition_met(obj):
            return
        radius = self._px(min(120, distance))
        center = self._to_screen(obj.x, obj.y)
        x, y = game.get_bob_position()
        bearing = math.degrees(math.atan2(y - obj.y, x - obj.x))
        for offset in range(0, 360, 15):
            angle = bearing + offset
            self._draw_arc((246, 195, 0), center, radius, angle-5, angle+5, self._px(3), alpha)

    def render(
        self,
        game: "Game",
        settings: Optional[Settings] = None,
        chart_count: int = 1,
        chart_number: int = 1,
    ) -> None:
        if settings is None:
            settings = Settings()
        self.screen.fill(GAME_BG)
        self.object_layer.fill((0, 0, 0, 0))

        # 物体整体绘制到透明层，再叠到背景上；这样淡入淡出是真正的 alpha。
        self._draw_spinners(game)
        self._draw_holds(game, settings)
        self._draw_targets(game, settings)
        self.screen.blit(self.object_layer, (0, 0))

        self._draw_frame()
        self._draw_pendulum(game)

        if game.state is GameState.PLAYING:
            self._draw_next_dots(game, settings.target_hint_lead_s, settings.hold_hint_lead_s)
            self._draw_hud(game, settings)
        elif game.state is GameState.FAILING:
            self._draw_hud(game, settings)
            self._draw_failure_flash(game)
        elif game.state is GameState.READY:
            self._draw_ready_overlay(game, settings, chart_count, chart_number)
        elif game.state is GameState.FINISHED:
            self._draw_results(game)
        elif game.state is GameState.FAILED:
            self._draw_failure_overlay(game)

    # ------------------------------------------------------------------
    # 转盘
    # ------------------------------------------------------------------
    def _draw_spinners(self, game: "Game") -> None:
        flash_on = self._failure_flash_on(game)
        for spinner in game.spinners:
            failed = self._object_failed(game, spinner)
            alpha = self._spinner_alpha(spinner, game.sim_time)
            if failed:
                alpha = 1.0
            if alpha > 0.0:
                self._draw_spinner(
                    spinner,
                    alpha,
                    failed=failed,
                    flash_on=flash_on,
                )

    def _sector_points(
        self,
        center: tuple[int, int],
        radius: int,
        start_deg: float,
        end_deg: float,
        segments: int = 6,
    ) -> list[tuple[int, int]]:
        cx, cy = center
        points: list[tuple[int, int]] = [center]
        for i in range(segments + 1):
            angle = math.radians(
                start_deg + (end_deg - start_deg) * i / segments
            )
            points.append(
                (
                    int(round(cx + radius * math.cos(angle))),
                    int(round(cy - radius * math.sin(angle))),
                )
            )
        return points

    def _draw_spinner(
        self,
        spinner: Spinner,
        alpha: float,
        failed: bool = False,
        flash_on: bool = True,
    ) -> None:
        """画转盘：优先使用早期 osu!（押忍战斗应援团）贴图。"""
        center = self._to_screen(spinner.x, spinner.y)
        radius = self._px(spinner.radius)

        if self.spinner_image is not None:
            scale = radius / SPINNER_IMAGE_RADIUS
            rotated = pygame.transform.rotozoom(
                self.spinner_image,
                spinner.orientation_deg,
                max(scale, 1e-6),
            )
            rotated.set_alpha(int(round(clamp01(alpha) * 255.0)))
            self.object_layer.blit(rotated, rotated.get_rect(center=center))
            if failed:
                tint_alpha = alpha * (0.32 if flash_on else 0.14)
                pygame.draw.circle(
                    self.object_layer,
                    self._rgba(FAILURE_COLOR, tint_alpha),
                    center,
                    radius,
                )
                ring_color = FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK
                ring_width = self._px(6.0)
            else:
                ring_color = SPINNER_CONTACT if spinner.contact else INK
                ring_width = self._px(6.0) if spinner.contact else self._px(4.0)
            pygame.draw.circle(
                self.object_layer,
                self._rgba(ring_color, alpha),
                center,
                radius,
                ring_width,
            )
            return

        if failed:
            light = FAILURE_COLOR_LIGHT if flash_on else FAILURE_COLOR
            dark = FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK
            accent = PAPER if flash_on else FAILURE_COLOR_LIGHT
        else:
            light = SPINNER_LIGHT
            dark = SPINNER_DARK
            accent = SPINNER_ACCENT

        for i in range(8):
            start = spinner.orientation_deg + i * 45.0
            color = light if i % 2 == 0 else dark
            points = self._sector_points(center, radius, start, start + 45.0)
            pygame.draw.polygon(self.object_layer, self._rgba(color, alpha), points)

        angle = math.radians(spinner.orientation_deg)
        ux, uy = math.cos(angle), math.sin(angle)
        vx, vy = -uy, ux
        arrow_end = (
            int(round(center[0] + radius * 0.84 * ux)),
            int(round(center[1] - radius * 0.84 * uy)),
        )
        pygame.draw.line(
            self.object_layer,
            self._rgba(accent, alpha),
            center,
            arrow_end,
            self._px(6.0),
        )
        tip = (
            center[0] + radius * 0.92 * ux,
            center[1] - radius * 0.92 * uy,
        )
        base = (
            center[0] + radius * 0.72 * ux,
            center[1] - radius * 0.72 * uy,
        )
        half = self._px(8.0)
        arrow_points = [
            (int(round(tip[0])), int(round(tip[1]))),
            (int(round(base[0] + half * vx)), int(round(base[1] - half * vy))),
            (int(round(base[0] - half * vx)), int(round(base[1] + half * vy))),
        ]
        pygame.draw.polygon(
            self.object_layer,
            self._rgba(accent, alpha),
            arrow_points,
        )

        if failed:
            ring_color = FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK
            ring_width = self._px(6.0)
            center_ring_color = FAILURE_COLOR_DARK if flash_on else FAILURE_COLOR
        else:
            ring_color = SPINNER_CONTACT if spinner.contact else INK
            ring_width = self._px(6.0) if spinner.contact else self._px(4.0)
            center_ring_color = INK
        pygame.draw.circle(
            self.object_layer,
            self._rgba(ring_color, alpha),
            center,
            radius,
            ring_width,
        )

        pygame.draw.circle(
            self.object_layer,
            self._rgba(center_ring_color, alpha),
            center,
            self._px(9.0),
        )
        pygame.draw.circle(
            self.object_layer,
            self._rgba(accent, alpha),
            center,
            self._px(5.0),
        )

    # ------------------------------------------------------------------
    # 保持圈
    # ------------------------------------------------------------------
    def _draw_holds(self, game: "Game", settings: Settings) -> None:
        hint_lead = max(0.0, settings.hold_hint_lead_s)
        flash_on = self._failure_flash_on(game)
        for hold in game.holds:
            failed = self._object_failed(game, hold)
            alpha = self._hold_alpha(hold, game.sim_time, hint_lead)
            if failed:
                alpha = 1.0
            if alpha > 0.0:
                if (game.wait_mode_enabled and hold.wait_mode and not hold.finished
                        and hold.entry_time_s is None):
                    self._waiting_ring(game, hold, alpha)
                self._draw_hold(
                    hold,
                    game.sim_time,
                    alpha,
                    hint_lead,
                    failed=failed,
                    flash_on=flash_on,
                )

    def _draw_hold(
        self,
        hold: HoldCircle,
        now: float,
        alpha: float,
        hint_lead_s: float,
        failed: bool = False,
        flash_on: bool = True,
    ) -> None:
        center = self._to_screen(hold.x, hold.y)
        radius = self._px(hold.radius)

        if failed:
            base_color = FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK
            progress_color = FAILURE_COLOR_LIGHT if flash_on else FAILURE_COLOR
        else:
            base_color = HOLD_COLOR
            progress_color = HOLD_GREEN

        if hold.finished:
            entrance_progress = 1.0
        else:
            duration = max(hold.entrance_duration_s, 1e-6)
            visual_start = self._hold_visual_start(hold, hint_lead_s)
            entrance_progress = clamp01((now - visual_start) / duration)

        # 入场：放射线从外向内收，同时虚线圆圈淡入。
        if entrance_progress < 1.0:
            radial_alpha = alpha * (1.0 - entrance_progress)
            if radial_alpha > 0.0:
                inner = radius + self._px(15.0 * (1.0 - entrance_progress))
                outer = radius + self._px(35.0 * (1.0 - entrance_progress))
                for i in range(24):
                    angle = math.radians(i * 15.0)
                    ux, uy = math.cos(angle), math.sin(angle)
                    start = (
                        int(round(center[0] + inner * ux)),
                        int(round(center[1] - inner * uy)),
                    )
                    end = (
                        int(round(center[0] + outer * ux)),
                        int(round(center[1] - outer * uy)),
                    )
                    pygame.draw.line(
                        self.object_layer,
                        self._rgba(base_color, radial_alpha),
                        start,
                        end,
                        self._px(4.0),
                    )

        dash_alpha = alpha * entrance_progress
        if dash_alpha > 0.0:
            for i in range(24):
                self._draw_arc(
                    base_color,
                    center,
                    radius,
                    i * 15.0,
                    i * 15.0 + 8.0,
                    self._px(5.0),
                    dash_alpha,
                )

        # 进入圈内后，从上下顶点顺时针延伸的绿色实线。
        progress = hold.progress_at(now)
        if progress > 0.0:
            arc_angle = 180.0 * progress
            self._draw_arc(
                progress_color,
                center,
                radius,
                90.0,
                90.0 - arc_angle,
                self._px(7.0),
                alpha,
            )
            self._draw_arc(
                progress_color,
                center,
                radius,
                270.0,
                270.0 - arc_angle,
                self._px(7.0),
                alpha,
            )

    # ------------------------------------------------------------------
    # 圆形目标
    # ------------------------------------------------------------------
    @staticmethod
    def _next_dots(game, lead, hold_lead=0):
        """等待与入场同帧时，保留等待前的最后一个蓝点。"""
        now = game.sim_time
        if game.waiting_object is not None:
            now -= 1e-7
        previous = None
        for obj in game.objects:
            if isinstance(obj, (Spinner, HoldCircle)):
                visible = obj.start_time_s - (hold_lead if isinstance(obj, HoldCircle) else 0)
                if now < visible - 1e-9:
                    return None
                previous = obj
                continue
            start = obj.time_s - obj.preview_duration(lead)
            if start > now + 1e-9:
                if previous is None or obj.section or obj.lead_multiplier > 1:
                    return None
                count = 2 if start - now > DOT_INTERVAL_S + 1e-9 else 1
                return obj, count
            if previous is not None and not previous.resolved and not obj.resolved:
                return None
            previous = obj
        return None

    def _draw_next_dots(self, game, lead, hold_lead=0):
        cue = self._next_dots(game, lead, hold_lead)
        if cue is None:
            return
        target, count = cue
        # 置于摆球上层，避免同位置连击时蓝点被遮挡。
        for dx in (6, -6)[:count]:
            point = self._to_screen(target.x + dx, target.y)
            pygame.draw.circle(self.screen, PAPER, point, self._px(5))
            pygame.draw.circle(self.screen, DOT_BLUE, point, self._px(4))

    def _draw_targets(self, game: "Game", settings: Settings) -> None:
        lead = max(0.0, settings.target_hint_lead_s)
        flash_on = self._failure_flash_on(game)
        for target in game.targets:
            failed = self._object_failed(game, target)
            remaining = target.time_s - game.sim_time
            duration = target.preview_duration(lead)
            alpha = self._target_alpha(target, game.sim_time, duration)
            if failed:
                alpha = 1.0
            if alpha <= 0.0:
                continue
            if (game.wait_mode_enabled and target.wait_mode and not target.judged
                    and (remaining > 0 or game.waiting_object is target)):
                self._waiting_ring(game, target, alpha)
            self._draw_target_circle(
                target,
                alpha,
                failed=failed,
                flash_on=flash_on,
            )
            if remaining > 0.0 and not target.judged and lead > 0.0:
                self._draw_approach_ring(
                    target,
                    remaining / lead,
                    alpha,
                )

    def _draw_target_circle(
        self,
        target,
        alpha: float,
        failed: bool = False,
        flash_on: bool = True,
    ) -> None:
        center = self._to_screen(target.x, target.y)
        r_outer = self._px(TARGET_RADIUS)
        r_inner = self._px(TARGET_INNER_RADIUS)

        ring_color = (
            (FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK)
            if failed
            else INK
        )
        pygame.draw.circle(
            self.object_layer,
            self._rgba(ring_color, alpha),
            center,
            r_outer,
        )
        pygame.draw.circle(self.object_layer, self._rgba(PAPER, alpha), center, r_inner)

        if target.direction_deg is not None:
            self._draw_direction_arrow(
                target,
                alpha,
                failed=failed,
                flash_on=flash_on,
            )

    def _draw_direction_arrow(
        self,
        target,
        alpha: float,
        failed: bool = False,
        flash_on: bool = True,
    ) -> None:
        angle_rad = math.radians(target.direction_deg)
        ux, uy = math.cos(angle_rad), math.sin(angle_rad)
        vx, vy = -uy, ux

        apex = (target.x + 12.0 * ux, target.y + 12.0 * uy)
        base_x = target.x - 3.0 * ux
        base_y = target.y - 3.0 * uy
        corner1 = (base_x + 15.0 * vx, base_y + 15.0 * vy)
        corner2 = (base_x - 15.0 * vx, base_y - 15.0 * vy)

        points = [
            self._to_screen(*apex),
            self._to_screen(*corner1),
            self._to_screen(*corner2),
        ]
        color = (
            (FAILURE_COLOR if flash_on else FAILURE_COLOR_DARK)
            if failed
            else INK
        )
        pygame.draw.polygon(
            self.object_layer,
            self._rgba(color, alpha),
            points,
            self._px(4.0),
        )

    def _draw_approach_ring(self, target, progress: float, alpha: float) -> None:
        # progress = 剩余时间 / 提示提前时间；对面积匀速：r² 随 progress 线性减小。
        radius = self._px(approach_radius(progress, target.lead_multiplier))
        center = self._to_screen(target.x, target.y)
        pygame.draw.circle(
            self.object_layer,
            self._rgba(INK, alpha),
            center,
            radius,
            self._px(3.0),
        )

    # ------------------------------------------------------------------
    # 边框、滑轨和单摆
    # ------------------------------------------------------------------
    def _draw_frame(self) -> None:
        left, top = self._to_screen(-STAGE_HALF_WIDTH, 170.0)
        right, bottom = self._to_screen(STAGE_HALF_WIDTH, -170.0)
        pygame.draw.rect(
            self.screen,
            FRAME_COLOR,
            pygame.Rect(left, top, right - left, bottom - top),
            self._px(5.0),
        )
        pygame.draw.line(
            self.screen,
            FRAME_COLOR,
            self._to_screen(-SLIDER_LIMIT, CART_RAIL_Y),
            self._to_screen(SLIDER_LIMIT, CART_RAIL_Y),
            self._px(5.0),
        )

    def _draw_pendulum(self, game: "Game") -> None:
        """小车 + 支点 + 卡通杆 + 球，全部带粗黑描边（无阴影）。"""
        x = game.slider_x
        pivot = self._to_screen(x, 0.0)
        bob = self._to_screen(*game.get_bob_position())

        # 卡通杆：黑色粗外框 + 暖色内芯。
        pygame.draw.line(self.screen, INK, pivot, bob, self._px(11.0))
        pygame.draw.line(self.screen, ROD_COLOR, pivot, bob, self._px(5.0))

        # 小车：两个轮子 + 圆角车身，车身位于轨道上方（整体比支点低）。
        for dx in (-14.0, 14.0):
            wheel = self._to_screen(x + dx, CART_RAIL_Y)
            pygame.draw.circle(self.screen, INK, wheel, self._px(8.0))
            pygame.draw.circle(self.screen, CART_HUB_COLOR, wheel, self._px(3.5))
        left, top = self._to_screen(x - 25.0, CART_RAIL_Y + 21.0)
        right, bottom = self._to_screen(x + 25.0, CART_RAIL_Y + 2.0)
        body = pygame.Rect(left, top, right - left, bottom - top)
        pygame.draw.rect(self.screen, CART_COLOR, body, border_radius=self._px(7.0))
        pygame.draw.rect(
            self.screen,
            INK,
            body,
            width=self._px(4.0),
            border_radius=self._px(7.0),
        )

        # 支点轴帽。
        pygame.draw.circle(self.screen, INK, pivot, self._px(8.0))
        pygame.draw.circle(self.screen, PIVOT_COLOR, pivot, self._px(4.5))

        # 摆锤球：粗黑边略微收细，并在左上角加白色高光。
        pygame.draw.circle(self.screen, INK, bob, self._px(20.0))
        pygame.draw.circle(self.screen, BOB_COLOR, bob, self._px(15.0))
        highlight = (bob[0] - self._px(5.0), bob[1] - self._px(6.0))
        pygame.draw.circle(self.screen, BOB_HIGHLIGHT, highlight, self._px(3.5))

    # ------------------------------------------------------------------
    # 文字与遮罩
    # ------------------------------------------------------------------
    def _draw_text_center(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        color: tuple[int, int, int] = PANEL_FG,
    ) -> None:
        surface = self._font(size).render(text, True, color)
        rect = surface.get_rect(center=self._to_screen(x, y))
        self.screen.blit(surface, rect)

    def _draw_text_topleft(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        color: tuple[int, int, int] = INK,
    ) -> None:
        surface = self._font(size).render(text, True, color)
        rect = surface.get_rect(topleft=self._to_screen(x, y))
        self.screen.blit(surface, rect)

    def _draw_text_midleft(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        color: tuple[int, int, int] = PANEL_FG,
    ) -> None:
        surface = self._font(size).render(text, True, color)
        rect = surface.get_rect(midleft=self._to_screen(x, y))
        self.screen.blit(surface, rect)

    def _draw_text_topright(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        color: tuple[int, int, int] = INK,
    ) -> None:
        surface = self._font(size).render(text, True, color)
        rect = surface.get_rect(topright=self._to_screen(x, y))
        self.screen.blit(surface, rect)

    def _draw_hud(self, game: "Game", settings: Settings) -> None:
        status = game.section_status(settings.target_hint_lead_s)
        if status:
            index, total, title, _, rest = status
            label = "稍作休息" if rest else shorten_text(title, 10)
            self._draw_text_topright(305, 90, f"第 {index}/{total} 段 · {label}", 13, INK)
        self._draw_text_topleft(
            -305.0,
            153.0,
            (
                f"得分 {game.score:.3f} / {game.max_score:.3f}"
                f"    得分率 {game.accuracy * 100.0:.1f}%"
                f"    已判定 {sum(o.resolved for o in game.objects)}/{len(game.objects)}"
            ),
            14.0,
            INK,
        )
        self._draw_text_topright(
            305.0,
            153.0,
            f"谱面：{shorten_text(game.chart_name, 16)}",
            13.0,
            INK,
        )
        self._draw_text_topright(
            305.0,
            132.0,
            f"练习 {settings.playback_speed:.2f}× · 失败线 {game.failure_ratio:.0%}" if getattr(game, "practice", False) else getattr(game,"auto_label","冒险 1.00×"),
            13.0,
            INK,
        )
        self._draw_text_topright(
            305.0,
            111.0,
            (
                ("等待模式：开（W）" if getattr(game, "practice", False) else "等待模式：开")
                if game.wait_mode_enabled
                else "等待模式：关（W）"
            ),
            13.0,
            INK if game.wait_mode_enabled else WAIT_MODE_OFF_COLOR,
        )

        active_spinners = [spinner for spinner in game.spinners if spinner.active]
        if active_spinners:
            spinner = active_spinners[0]
            threshold = game.failure_ratio * spinner.max_score / SPINNER_POINTS_PER_TURN
            left = max(0, spinner.start_time_s + spinner.duration_s - game.sim_time)
            status = "已达标" if spinner.turns >= threshold else f"需转 {threshold:.3f} 圈"
            self._draw_text_topleft(
                -305, 131,
                f"转盘 {spinner.turns:.2f} / {spinner.max_turns:g} 圈    {status}    剩余 {left:.1f} 秒",
                13, HOLD_GREEN if spinner.turns >= threshold else INK,
            )

        active_holds = [
            hold
            for hold in game.holds
            if game.sim_time >= hold.start_time_s and not hold.finished
        ]
        if active_holds:
            hold = active_holds[0]
            if hold.entered:
                inside = min(
                    hold.hold_duration_s,
                    game.sim_time - (hold.entry_time_s or game.sim_time),
                )
                required = hold.hold_duration_s * game.failure_ratio
                verdict = "已达标" if inside >= required else f"至少 {required:.2f} 秒"
                text = f"保持圈 {inside:.2f} / {hold.hold_duration_s:.2f} 秒    {verdict}"
            elif game.sim_time >= hold.active_start_time_s:
                text = "保持圈: 等待进入"
            else:
                text = "保持圈: 入场中"
            self._draw_text_topleft(-305.0, 109.0, text, 14.0, INK)

        if game.waiting_object is not None:
            if isinstance(game.waiting_object, HoldCircle):
                wait_text = "等待中：让摆锤进入保持圈"
            else:
                wait_text = "等待中：让摆锤碰到方向圆圈"
            self._draw_text_topleft(-305.0, 87.0, wait_text, 14.0, WAIT_COLOR)

    def _panel(self, x0: float, y0: float, x1: float, y1: float) -> None:
        left, top = self._to_screen(x0, y1)
        right, bottom = self._to_screen(x1, y0)
        pygame.draw.rect(
            self.screen,
            PANEL_BG,
            pygame.Rect(left, top, right - left, bottom - top),
        )

    def _draw_ready_overlay(
        self,
        game: "Game",
        settings: Settings,
        chart_count: int,
        chart_number: int,
    ) -> None:
        self._panel(-300.0, -120.0, 300.0, 160.0)
        self._draw_text_center(0.0, 138.0, "滑块单摆 · 拟 Osu!", 26.0)
        self._draw_text_center(
            0.0,
            110.0,
            "按住鼠标左键控制滑块，松开后惯性滑行",
            13.0,
            PANEL_MUTED,
        )

        throttle = key_label(settings.throttle_key)
        brake = key_label(settings.brake_key)
        lines = [
            f"{throttle}：提高跟随刚度（6→11）    {brake}：提高阻尼（5→15）",
            "让摆球在目标时刻到达圆圈；有箭头的圆圈还要求速度方向一致",
            "摆锤进入转盘并绕圈可旋转；5 秒或 3 圈后结算，最多 6 分",
            "保持圈：摆锤中心进入并保持；绿色实线合拢得 2 分",
            "圆环收缩到圆圈时自动结算，不需要点击圆圈",
            "Space / 左键：开始    S：设置    [ / ]：谱面    W：等待模式    Esc：选关",
        ]
        if game.chart_description and not game.spinners:
            lines[2] = shorten_text(game.chart_description, 36)
        y = 86.0
        for line in lines:
            self._draw_text_center(0.0, y, line, 14.0)
            y -= 24.0

        self._draw_text_center(
            0.0,
            -58.0,
            f"谱面：{shorten_text(game.chart_name, 20)}"
            f"（{chart_number}/{chart_count}）"
            f"    等待模式：{'开' if game.wait_mode_enabled else '关'}",
            12.0,
            PANEL_MUTED,
        )

        parts: list[str] = []
        target_times = [target.time_s for target in game.targets]
        spinner_times = [spinner.start_time_s for spinner in game.spinners]
        hold_times = [hold.start_time_s for hold in game.holds]
        if target_times:
            parts.append("圆圈 " + " / ".join(f"{t:.1f}" for t in target_times))
        if spinner_times:
            parts.append("转盘 " + " / ".join(f"{t:.1f}" for t in spinner_times))
        if hold_times:
            parts.append("保持圈 " + " / ".join(f"{t:.1f}" for t in hold_times))
        sections = [t.section for t in game.targets if t.section]
        if sections:
            self._draw_text_center(0, -82, shorten_text("  →  ".join(sections), 38), 12, PANEL_MUTED)
        elif parts:
            self._draw_text_center(
                0.0,
                -82.0,
                "    ".join(parts) + " 秒",
                12.0,
                PANEL_MUTED,
            )

    def _draw_results(self, game: "Game") -> None:
        self._panel(-300.0, -100.0, 300.0, 160.0)
        self._draw_text_center(0.0, 134.0, "演示结束" if hasattr(game,"auto_label") else "练习完成" if getattr(game, "practice", False) else "挑战成功", 26.0)
        self._draw_text_center(
            0.0,
            110.0,
            f"谱面：{shorten_text(game.chart_name, 24)}",
            12.0,
            PANEL_MUTED,
        )
        self._draw_text_center(
            0.0,
            86.0,
            f"最终得分：{game.score:.3f} / {game.max_score:.3f}",
            17.0,
        )
        self._draw_text_center(
            0.0,
            62.0,
            f"得分率：{game.accuracy * 100.0:.1f}%"
            f"    共 {len(game.objects)} 个物体",
            14.0,
            PANEL_MUTED,
        )

        y = 34.0
        for obj in game.objects[:5]:
            if isinstance(obj, Spinner):
                line = (
                    f"转盘 {obj.start_time_s:.1f}s  →  {obj.score:.2f} / "
                    f"{obj.max_score:g}（{obj.turns:.2f} 圈）"
                )
            elif isinstance(obj, HoldCircle):
                line = (
                    f"保持圈 {obj.start_time_s:.1f}s  →  {obj.score:.2f} / "
                    f"{obj.max_score:.0f}（保持 {obj.inside_time_s:.2f} 秒）"
                )
            else:
                suffix = ""
                if obj.direction_deg is not None:
                    suffix = f"  方向 {obj.direction_factor:.2f}"
                line = f"{obj.time_s:.1f}s  →  {obj.score:.3f}{suffix}"
            self._draw_text_center(0.0, y, line, 14.0)
            y -= 22.0

        self._draw_text_center(
            0.0,
            -78.0,
            "R / 空格 / 左键：重新开始    S：设置    Esc：选关",
            13.0,
            PANEL_MUTED,
        )

    # ------------------------------------------------------------------
    # 失败画面
    # ------------------------------------------------------------------
    def _object_label(self, obj) -> str:
        if isinstance(obj, Spinner):
            return f"转盘 {obj.start_time_s:.1f}s"
        if isinstance(obj, HoldCircle):
            return f"保持圈 {obj.start_time_s:.1f}s"
        return f"方向圆圈 {obj.time_s:.1f}s"

    def _draw_failure_flash(self, game: "Game") -> None:
        if game.state is not GameState.FAILING:
            return
        flash_on = self._failure_flash_on(game)
        self.effect_layer.fill((255, 0, 0, 70 if flash_on else 18))
        self.screen.blit(self.effect_layer, (0, 0))

    def _draw_failure_overlay(self, game: "Game") -> None:
        self._panel(-300.0, -110.0, 300.0, 160.0)
        self._draw_rect_logical(
            -300.0,
            -110.0,
            300.0,
            160.0,
            FAILURE_COLOR,
            width=self._px(4.0),
        )
        self._draw_rect_logical(-298.0, 112.0, 298.0, 156.0, FAILURE_COLOR)
        self._draw_text_center(0.0, 134.0, "关卡失败", 30.0, PANEL_FG)
        self._draw_text_center(
            0.0,
            98.0,
            f"谱面：{shorten_text(game.chart_name, 24)}",
            12.0,
            PANEL_MUTED,
        )

        failed = game.failed_object
        if failed is not None:
            self._draw_text_center(
                0.0,
                70.0,
                f"失败物体：{self._object_label(failed)}"
                f"    得分比例 {failed.score_ratio * 100.0:.1f}%",
                15.0,
                PANEL_FG,
            )
            self._draw_text_center(
                0.0,
                44.0,
                f"该物体得分：{failed.score:.3f} / {failed.max_score:.3f}"
                f"（低于 {game.failure_ratio * 100.0:.0f}%）",
                13.0,
                PANEL_MUTED,
            )

        self._draw_text_center(
            0.0,
            16.0,
            f"最终得分：{game.score:.3f} / {game.max_score:.3f}",
            16.0,
            PANEL_FG,
        )
        self._draw_text_center(
            0.0,
            -10.0,
            f"得分率：{game.accuracy * 100.0:.1f}%",
            13.0,
            PANEL_MUTED,
        )
        self._draw_text_center(
            0.0,
            -76.0,
            "R / 空格 / 左键：重新开始    S：设置    Esc：选关",
            13.0,
            PANEL_MUTED,
        )

    # ------------------------------------------------------------------
    # 设置界面
    # ------------------------------------------------------------------
    def _draw_rect_logical(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: tuple[int, int, int],
        width: int = 0,
    ) -> None:
        left, top = self._to_screen(x0, y1)
        right, bottom = self._to_screen(x1, y0)
        pygame.draw.rect(
            self.screen,
            color,
            pygame.Rect(left, top, right - left, bottom - top),
            width,
        )

    def _draw_button(
        self,
        x: float,
        y: float,
        half_width: float,
        text: str,
        active: bool,
    ) -> None:
        self._draw_rect_logical(
            x - half_width,
            y - SETTINGS_BUTTON_HALF_HEIGHT,
            x + half_width,
            y + SETTINGS_BUTTON_HALF_HEIGHT,
            (96, 96, 96) if active else (64, 64, 64),
        )
        self._draw_text_center(x, y, text, 14.0, PANEL_FG)

    def render_settings(
        self,
        settings: Settings,
        selected_index: int,
        chart_label: str,
        message: str = "",
        practice: bool = False,
    ) -> None:
        self.screen.fill(PAPER)
        self._panel(-305.0, -160.0, 305.0, 160.0)
        self._draw_text_center(0.0, 141.0, "设置", 24.0)
        self._draw_text_center(
            0.0,
            120.0,
            "↑/↓ 选择    ←/→ 调整    Enter/空格 改键    Esc 返回",
            11.0,
            PANEL_MUTED,
        )

        for index, spec in enumerate(SETTINGS_SPECS):
            if index >= len(SETTINGS_ROW_YS):
                break
            y = SETTINGS_ROW_YS[index]
            selected = index == selected_index
            if selected:
                self._draw_rect_logical(
                    -296.0,
                    y - SETTINGS_ROW_HALF_HEIGHT,
                    296.0,
                    y + SETTINGS_ROW_HALF_HEIGHT,
                    (42, 42, 42),
                )
            self._draw_text_midleft(
                -285.0,
                y,
                spec.label,
                14.0,
                PANEL_FG if selected else PANEL_MUTED,
            )
            if spec.attr == "playback_speed" and not practice:
                self._draw_text_center(105, y, "1.00×（仅练习可调）", 13, PANEL_MUTED)
                continue
            value_text = format_setting_value(
                settings,
                spec,
                chart_label=shorten_text(chart_label, 11),
            )
            self._draw_text_center(105.0, y, value_text, 14.0, PANEL_FG)
            if spec.kind == "key":
                self._draw_button(
                    SETTINGS_BIND_X,
                    y,
                    SETTINGS_BIND_HALF_WIDTH,
                    "改键",
                    selected,
                )
            else:
                left_text = "<" if spec.kind == "chart" else "-"
                right_text = ">" if spec.kind == "chart" else "+"
                self._draw_button(
                    SETTINGS_DECREMENT_X,
                    y,
                    SETTINGS_BUTTON_HALF_WIDTH,
                    left_text,
                    selected,
                )
                self._draw_button(
                    SETTINGS_INCREMENT_X,
                    y,
                    SETTINGS_BUTTON_HALF_WIDTH,
                    right_text,
                    selected,
                )

        self._draw_text_center(
            0.0,
            -112.0,
            message or "改动会自动保存到 settings.json",
            13.0,
            PANEL_FG if message else PANEL_MUTED,
        )
        self._draw_text_center(
            0.0,
            -137.0,
            "油门/刹车只在游玩中生效；提示提前只改变出现时机，不改变判定时间。",
            11.0,
            PANEL_MUTED,
        )

    def settings_hit_test(
        self,
        screen_x: int,
        screen_y: int,
    ) -> Optional[tuple[int, str]]:
        """返回 (行号, 动作)，动作是 select / bind / decrement / increment。"""
        x, y = self._to_logical(screen_x, screen_y)
        for index, row_y in enumerate(SETTINGS_ROW_YS):
            if index >= len(SETTINGS_SPECS):
                break
            if abs(y - row_y) > SETTINGS_ROW_HALF_HEIGHT:
                continue
            spec = SETTINGS_SPECS[index]
            inside_button_row = abs(y - row_y) <= SETTINGS_BUTTON_HALF_HEIGHT
            if spec.kind == "key":
                if (
                    inside_button_row
                    and abs(x - SETTINGS_BIND_X) <= SETTINGS_BIND_HALF_WIDTH
                ):
                    return index, "bind"
                return index, "select"
            if (
                inside_button_row
                and abs(x - SETTINGS_DECREMENT_X)
                <= SETTINGS_BUTTON_HALF_WIDTH
            ):
                return index, "decrement"
            if (
                inside_button_row
                and abs(x - SETTINGS_INCREMENT_X)
                <= SETTINGS_BUTTON_HALF_WIDTH
            ):
                return index, "increment"
            return index, "select"
        return None
