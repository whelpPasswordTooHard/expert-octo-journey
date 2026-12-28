"""滑块单摆 · 拟 Osu! —— Pygame 版。

运行：
    python3 main.py
    python3 main.py --width 1920 --height 1080
    python3 main.py --width 640            # 自动取 360 高

操作：
    按住鼠标左键：滑块跟随鼠标；松开：惯性滑行
    X / Z：提高跟随刚度 / 提高阻尼（可在设置中改键）
    Space 或左键：开始；R：重开；S：设置；W：等待模式；[ / ]：切换谱面；Esc：退出

目标：
    让摆球在目标时刻到达圆圈；带箭头的圆圈还要求摆球速度方向与箭头一致。
    命中在原项目里是在目标时刻自动结算的，不需要点击圆圈。

设置与谱面：
    settings.json 保存按键、播放倍速和提示提前时间；
    charts/*.json 是谱面文件，启动时读取，可在开始画面或设置中切换。
"""

from __future__ import annotations

import argparse
import os
from typing import Optional

try:
    import pygame
except ModuleNotFoundError as exc:  # 让缺少依赖时的提示更清楚
    raise SystemExit(
        "需要 pygame。请先运行：\n"
        "    python3 -m pip install -r requirements.txt\n"
        "也可以单独安装 pygame；如果当前 Python 版本没有官方 pygame 轮子，"
        "可以安装兼容的 pygame-ce。"
    ) from exc

from charts import Chart, load_chart_library
from game import Game, GameState
from physics import STAGE_HALF_WIDTH
from renderer import PygameRenderer, find_chinese_font
from settings import (
    SETTINGS_SPECS,
    SPEC_BY_ATTR,
    adjust_setting,
    bind_key,
    load_settings,
    save_settings,
)

SIM_DT = 1.0 / 60.0
MAX_STEPS_PER_FRAME = 20

# 可以开始新一局/打开设置/切换谱面的状态。
RESTARTABLE_STATES = (
    GameState.READY,
    GameState.FINISHED,
    GameState.FAILED,
)
# 等待模式热开关可用的状态。
WAIT_MODE_TOGGLE_STATES = (
    GameState.READY,
    GameState.PLAYING,
    GameState.FINISHED,
    GameState.FAILED,
)


class PendulumOsuApp:
    """Pygame 应用：窗口、输入、设置/谱面菜单和固定步长循环。"""

    def __init__(
        self,
        width: int,
        height: int,
        font_path: Optional[str] = None,
        settings_path: Optional[str] = None,
        charts_dir: Optional[str] = None,
    ) -> None:
        self.width = width
        self.height = height

        pygame.init()
        pygame.display.set_caption("滑块单摆 · 拟 Osu! — Pygame")
        self.screen = pygame.display.set_mode((width, height))
        self.clock = pygame.time.Clock()

        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        self.charts: list[Chart] = load_chart_library(charts_dir)
        self.chart_index = self._find_chart_index(self.settings.chart_file)
        chart = self.charts[self.chart_index]
        if chart.file_name:
            self.settings.chart_file = chart.file_name
        self.game = Game(chart.objects, chart_name=chart.name)
        self.wait_mode_enabled = True
        self.game.set_wait_mode(self.wait_mode_enabled)

        # "menu" 包含开始画面、游玩、失败画面和结算画面；"settings" 是设置界面。
        self.screen_mode = "menu"
        self.settings_selected = 0
        self.capture_key_for: Optional[str] = None
        self.settings_message = ""

        self.mouse_down = False
        self.focused = True
        self.accumulator = 0.0
        self.running = True

        found_font = font_path if font_path is not None else find_chinese_font()
        self.renderer = PygameRenderer(
            self.screen,
            width,
            height,
            font_path=found_font,
        )

    # ------------------------------------------------------------------
    # 谱面与设置
    # ------------------------------------------------------------------
    def _find_chart_index(self, file_name: str) -> int:
        target = (file_name or "").lower()
        for index, chart in enumerate(self.charts):
            if (chart.file_name or "").lower() == target:
                return index
        return 0

    def _save_settings(self) -> None:
        save_settings(self.settings, self.settings_path)

    def _chart_value_label(self) -> str:
        if not self.charts:
            return "（无谱面）"
        return self.charts[self.chart_index].name

    def _load_chart(self, index: int) -> None:
        self.chart_index = index % len(self.charts)
        chart = self.charts[self.chart_index]
        self.game = Game(chart.objects, chart_name=chart.name)
        self.game.set_wait_mode(self.wait_mode_enabled)
        if chart.file_name:
            self.settings.chart_file = chart.file_name
        self.mouse_down = False
        self.accumulator = 0.0
        self._save_settings()

    def _switch_chart(self, direction: int) -> None:
        if len(self.charts) <= 1:
            if self.screen_mode == "settings":
                self.settings_message = "charts 目录中只有一个谱面"
            return
        self._load_chart(self.chart_index + direction)
        if self.screen_mode == "settings":
            self.settings_message = (
                f"已切换谱面：{self.charts[self.chart_index].name}"
            )

    def _open_settings(self) -> None:
        self.screen_mode = "settings"
        self.settings_selected = 0
        self.capture_key_for = None
        self.settings_message = ""

    def _close_settings(self) -> None:
        self.screen_mode = "menu"
        self.capture_key_for = None
        self.settings_message = ""
        self._save_settings()

    def _toggle_wait_mode(self) -> None:
        """W 热切换等待模式；关闭时当前等待立即解除。"""
        self.wait_mode_enabled = not self.wait_mode_enabled
        self.game.set_wait_mode(self.wait_mode_enabled)

    # ------------------------------------------------------------------
    # 输入
    # ------------------------------------------------------------------
    def _begin_run(self) -> None:
        self.game.start_new_run()
        self.mouse_down = False
        self.accumulator = 0.0

    def _handle_events(self) -> None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
                return

            if event.type == pygame.WINDOWFOCUSLOST:
                self.focused = False
                self.mouse_down = False
                continue

            if event.type == pygame.WINDOWFOCUSGAINED:
                self.focused = True
                continue

            # 改键期间所有按键都交给按键捕获逻辑（Esc 只取消改键）。
            if self.capture_key_for is not None:
                if event.type == pygame.KEYDOWN:
                    self._handle_key_capture(event)
                continue

            if self.screen_mode == "settings":
                self._handle_settings_event(event)
            else:
                self._handle_menu_event(event)

    def _handle_menu_event(self, event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.running = False
            elif event.key == pygame.K_r:
                self._begin_run()
            elif event.key == pygame.K_w:
                if self.game.state in WAIT_MODE_TOGGLE_STATES:
                    self._toggle_wait_mode()
            elif event.key == pygame.K_SPACE:
                if self.game.state in RESTARTABLE_STATES:
                    self._begin_run()
            elif event.key == pygame.K_s:
                if self.game.state in RESTARTABLE_STATES:
                    self._open_settings()
            elif event.key == pygame.K_LEFTBRACKET:
                if self.game.state in RESTARTABLE_STATES:
                    self._switch_chart(-1)
            elif event.key == pygame.K_RIGHTBRACKET:
                if self.game.state in RESTARTABLE_STATES:
                    self._switch_chart(1)
            return

        if event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1:
                if self.game.state in RESTARTABLE_STATES:
                    self._begin_run()
                # 左键开始后保持按住即可直接控制滑块。
                self.mouse_down = True
            return

        if event.type == pygame.MOUSEBUTTONUP:
            if event.button == 1:
                self.mouse_down = False
            return

    def _handle_settings_event(self, event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self._close_settings()
            elif event.key == pygame.K_UP:
                self._move_settings_selection(-1)
            elif event.key == pygame.K_DOWN:
                self._move_settings_selection(1)
            elif event.key == pygame.K_LEFT:
                self._adjust_selected_setting(-1)
            elif event.key == pygame.K_RIGHT:
                self._adjust_selected_setting(1)
            elif event.key in (
                pygame.K_RETURN,
                pygame.K_KP_ENTER,
                pygame.K_SPACE,
            ):
                spec = SETTINGS_SPECS[self.settings_selected]
                if spec.kind == "key":
                    self._begin_key_capture(spec.attr)
            return

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._handle_settings_click(event.pos)
            return

        if event.type == pygame.MOUSEWHEEL and event.y:
            self._adjust_selected_setting(1 if event.y > 0 else -1)

    def _move_settings_selection(self, direction: int) -> None:
        self.settings_selected = (
            self.settings_selected + direction
        ) % len(SETTINGS_SPECS)
        self.settings_message = ""

    def _adjust_selected_setting(self, direction: int) -> None:
        spec = SETTINGS_SPECS[self.settings_selected]
        if spec.kind == "float":
            if adjust_setting(self.settings, spec.attr, direction):
                self._save_settings()
            self.settings_message = ""
        elif spec.kind == "chart":
            self._switch_chart(direction)
        else:
            self.settings_message = "按 Enter / 空格，或点击「改键」来更改按键"

    def _handle_settings_click(self, position: tuple[int, int]) -> None:
        hit = self.renderer.settings_hit_test(position[0], position[1])
        if hit is None:
            return
        index, action = hit
        self.settings_selected = index
        self.settings_message = ""
        spec = SETTINGS_SPECS[index]
        if action == "bind" and spec.kind == "key":
            self._begin_key_capture(spec.attr)
        elif action == "decrement":
            self._adjust_selected_setting(-1)
        elif action == "increment":
            self._adjust_selected_setting(1)

    def _begin_key_capture(self, attr: str) -> None:
        self.capture_key_for = attr
        label = SPEC_BY_ATTR[attr].label
        self.settings_message = f"请按下新的{label}…（Esc 取消）"

    def _handle_key_capture(self, event) -> None:
        attr = self.capture_key_for
        if attr is None:
            return
        if event.key == pygame.K_ESCAPE:
            self.capture_key_for = None
            self.settings_message = "已取消改键"
            return

        name = pygame.key.name(event.key)
        try:
            round_trip = bool(name) and pygame.key.key_code(name) == event.key
        except (ValueError, TypeError):
            round_trip = False
        if not round_trip:
            self.settings_message = "这个按键无法识别，请换一个"
            return

        ok, message = bind_key(self.settings, attr, name)
        if not ok:
            self.settings_message = message
            return

        self.capture_key_for = None
        self.settings_message = message
        self._save_settings()

    def _pointer_stage_x(self) -> float:
        """把当前鼠标位置换算成舞台 x 坐标。"""
        px, _ = pygame.mouse.get_pos()
        logical_x = px / self.renderer.scale - STAGE_HALF_WIDTH
        return max(-STAGE_HALF_WIDTH, min(STAGE_HALF_WIDTH, logical_x))

    @staticmethod
    def _key_pressed(keys, key_name: str) -> bool:
        if keys is None:
            return False
        try:
            return bool(keys[pygame.key.key_code(key_name)])
        except (ValueError, TypeError):
            return False

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------
    def run(self) -> None:
        try:
            while self.running:
                # 固定 60Hz 步长；真正的模拟时间用 accumulator 累计。
                elapsed = min(self.clock.tick(60) / 1000.0, 0.1)
                self._handle_events()

                if (
                    self.screen_mode == "menu"
                    and self.game.state is GameState.PLAYING
                ):
                    keys = pygame.key.get_pressed() if self.focused else None
                    self.game.set_inputs(
                        self._pointer_stage_x(),
                        self.mouse_down,
                        self._key_pressed(keys, self.settings.throttle_key),
                        self._key_pressed(keys, self.settings.brake_key),
                    )

                    # 播放倍速只缩放谱面时间：每秒推进更多/更少固定物理步。
                    self.accumulator += (
                        elapsed * self.settings.playback_speed
                    )
                    steps = 0
                    while (
                        self.accumulator >= SIM_DT
                        and steps < MAX_STEPS_PER_FRAME
                        and self.game.state is GameState.PLAYING
                    ):
                        self.game.advance(SIM_DT)
                        self.accumulator -= SIM_DT
                        steps += 1

                    if self.game.state is not GameState.PLAYING:
                        self.accumulator = 0.0
                elif (
                    self.screen_mode == "menu"
                    and self.game.state is GameState.FAILING
                ):
                    # 失败闪烁用真实时间推进，不随播放倍速缩放。
                    self.game.update_failure(elapsed)
                    self.accumulator = 0.0
                else:
                    self.accumulator = 0.0

                if self.screen_mode == "settings":
                    self.renderer.render_settings(
                        self.settings,
                        self.settings_selected,
                        chart_label=self._chart_value_label(),
                        message=self.settings_message,
                    )
                else:
                    self.renderer.render(
                        self.game,
                        self.settings,
                        chart_count=len(self.charts),
                        chart_number=self.chart_index + 1,
                    )
                pygame.display.flip()
        finally:
            self._save_settings()
            pygame.quit()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "滑块单摆拟 Osu!：Pygame 版。"
            "逻辑舞台固定为 640×360（x±320，y±180），分辨率必须保持 16:9。"
        )
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1280,
        help="窗口宽度（像素），默认 1280；不指定 --height 时会自动按 16:9 计算。",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=None,
        help="窗口高度（像素），必须满足 16:9；不指定则按宽度自动计算。",
    )
    return parser


def parse_resolution(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> tuple[int, int]:
    width = args.width
    height = args.height

    if width < 320:
        parser.error("--width 不能小于 320")

    if height is None:
        if width % 16 != 0:
            parser.error(
                "--width 必须是 16 的倍数，才能自动得到整数高度；"
                "或者同时指定 --width 和 --height。"
            )
        height = width * 9 // 16
    else:
        if height < 180:
            parser.error("--height 不能小于 180")

    if width * 9 != height * 16:
        parser.error(
            f"分辨率 {width}×{height} 不是 16:9；请使用例如 640×360、"
            "1280×720、1920×1080。"
        )
    return width, height


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    width, height = parse_resolution(parser, args)

    os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
    app = PendulumOsuApp(width, height)
    app.run()


if __name__ == "__main__":
    main()
