"""游戏状态、统一物体列表、方向圆圈与转盘。

原 Gandi 项目把普通点击目标拆成了四条列表：
    clicks time(in seconds)
    clicks angle
    click x
    click y
以及为了动态步长临时维护的 events time urgent / events id urgent。

现在所有可互动物体都放在同一个列表里：
    objects: list[Target | Spinner | HoldCircle]

- Target：原来的方向圆圈；在各自时间点自动结算。
- Spinner：新增的转盘；摆锤接触期间保持相对角度，按转过的角度计分。
- HoldCircle：保持圈；摆锤中心进入并保持到绿色实线合拢，最多 2 分。
- 等待模式：带 wait_mode 的目标/保持圈会在触发时刻冻结物体时间；摆锤物理继续。
- 冒险模式失败：任一物体结算时得分比例低于 40% 就进入失败闪烁，随后显示失败界面。

事件的精确时间不再靠复制到 urgent 列表，而是在 advance() 里把一帧
拆成“到下一个目标/转盘开始时刻的一段 + 剩余的一段”，从而保持
“恰好到目标时刻结算”的行为。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Iterable, Optional, Union

from physics import (
    PENDULUM_LENGTH,
    SLIDER_LIMIT,
    advance_pendulum,
    bob_position,
    bob_velocity,
    score_hit,
    solve_slider,
    solver_settings,
)

# 目标图形消失后的停留时间；提前出现时间由 settings 控制。
TARGET_LINGER_AFTER = 0.2

# 最后一个物体结算后，等待多久再显示结算画面。
FINISH_DELAY = 1.0

# 目标圆圈的满分（位置分 1000/(1000+d²) 的最大值就是 1）。
TARGET_MAX_SCORE = 1.0

# 摆球半径；转盘接触判定使用转盘半径 + 摆球半径。
BOB_RADIUS = 20.0

# 转盘规则：最多 3 圈，每圈 2 分，满分 6 分。
SPINNER_RADIUS = 80.0
SPINNER_DURATION = 5.0
SPINNER_MAX_TURNS = 3.0
SPINNER_POINTS_PER_TURN = 2.0
SPINNER_MAX_SCORE = 6.0

# 保持圈规则。
HOLD_RADIUS = 55.0
HOLD_ENTRANCE_DURATION = 0.45   # 放射线入场动画时长
HOLD_DURATION = 2.0             # 绿色实线合拢所需保持时间
HOLD_MAX_LIFETIME = 4.5         # 从出现开始的最长存在时间
HOLD_MAX_SCORE = 2.0

# 等待模式：目标圆圈等待摆锤进入 r²<500 的范围。
TARGET_WAIT_TOUCH_RADIUS_SQ = 500.0

# 冒险模式失败：任一物体得分比例低于 40% 即失败。
FAILURE_SCORE_RATIO = 0.4
FAILURE_FLASH_DURATION = 0.8

EPS = 1e-9


class GameState(Enum):
    """游戏状态。"""

    READY = "ready"
    PLAYING = "playing"
    FAILING = "failing"   # 失败物体正在变红闪烁
    FAILED = "failed"     # 显示关卡失败界面
    FINISHED = "finished"


@dataclass
class Target:
    """原来的方向圆圈。"""

    time_s: float
    x: float
    y: float
    # None 表示没有方向要求；0.0 也可以表示真正的向右箭头。
    direction_deg: Optional[float] = None
    # 等待模式：到达 time_s 时暂停物体时间，直到摆锤进入 r²<500 才判定。
    wait_mode: bool = False

    lead_multiplier: float = 1.0
    section: str = ""
    judged: bool = False
    score: float = 0.0
    base_score: float = 0.0
    direction_factor: float = 1.0

    def preview_duration(self, lead):
        seconds = max(0.0, lead) * self.lead_multiplier
        return min(seconds, 6.0) if self.section else seconds

    @property
    def appearance_time(self) -> float:
        return self.time_s

    @property
    def max_score(self) -> float:
        return TARGET_MAX_SCORE

    @property
    def score_ratio(self) -> float:
        return self.score / self.max_score if self.max_score > 0.0 else 0.0

    @property
    def resolved(self) -> bool:
        return self.judged

    def reset(self) -> None:
        self.judged = False
        self.score = 0.0
        self.base_score = 0.0
        self.direction_factor = 1.0


@dataclass
class Spinner:
    """新增的圆形转盘。

    摆球在接触范围内时，转盘与摆球的相对角度保持不变：
    摆球可以沿半径方向内外滑移，但不能相对转盘做切向滑动。
    因此摆球绕转盘中心的极角变化，就是转盘转过的角度。

    转盘自身不反过来改变单摆的轨迹（被动转动，不模拟转动惯量）。
    """

    start_time_s: float
    x: float
    y: float
    radius: float = SPINNER_RADIUS
    duration_s: float = SPINNER_DURATION
    max_turns: float = SPINNER_MAX_TURNS

    # 运行时状态
    orientation_deg: float = 0.0
    total_rotation_deg: float = 0.0  # 累计的绝对转角，用于计分
    started: bool = False
    active: bool = False
    finished: bool = False
    score: float = 0.0

    contact: bool = False
    finished_at: Optional[float] = None
    _activated_at: Optional[float] = None
    _previous_polar_deg: Optional[float] = None

    @property
    def appearance_time(self) -> float:
        return self.start_time_s

    @property
    def max_score(self) -> float:
        # 转盘的计分上限由 max_turns 决定，同时不超过全局上限 6 分。
        return min(
            SPINNER_MAX_SCORE,
            self.max_turns * SPINNER_POINTS_PER_TURN,
        )

    @property
    def score_ratio(self) -> float:
        return self.score / self.max_score if self.max_score > 0.0 else 0.0

    @property
    def resolved(self) -> bool:
        return self.finished

    @property
    def turns(self) -> float:
        return self.total_rotation_deg / 360.0

    def reset(self) -> None:
        self.orientation_deg = 0.0
        self.total_rotation_deg = 0.0
        self.started = False
        self.active = False
        self.finished = False
        self.score = 0.0
        self.contact = False
        self.finished_at = None
        self._activated_at = None
        self._previous_polar_deg = None

    def _inside(self, bob_x: float, bob_y: float) -> bool:
        dx = bob_x - self.x
        dy = bob_y - self.y
        contact_radius = self.radius + BOB_RADIUS
        return dx * dx + dy * dy <= contact_radius * contact_radius

    def _polar_deg(self, bob_x: float, bob_y: float) -> Optional[float]:
        dx = bob_x - self.x
        dy = bob_y - self.y
        if dx * dx + dy * dy <= 1e-12:
            return None
        return math.degrees(math.atan2(dy, dx))

    def start(self, now: float, bob_x: float, bob_y: float) -> None:
        """开始存在；如果摆球已在转盘内，立即建立接触。"""
        if self.started or self.finished:
            return

        self.started = True
        self.active = True
        self._activated_at = now
        self.contact = False
        self._previous_polar_deg = None

        polar = self._polar_deg(bob_x, bob_y)
        if self._inside(bob_x, bob_y) and polar is not None:
            self.contact = True
            self._previous_polar_deg = polar

    def update_contact(self, bob_x: float, bob_y: float) -> None:
        """根据摆球当前位置累积转盘转角。

        - 接触时相对角度固定：转盘转角 += 摆球极角的变化。
        - 摆球沿半径方向移动时极角不变，因此不会让转盘转动。
        - 接触开始的那一帧只记录初始极角，不追加上一帧的跳变。
        """
        if not self.active:
            return

        if not self._inside(bob_x, bob_y):
            self.contact = False
            self._previous_polar_deg = None
            return

        polar = self._polar_deg(bob_x, bob_y)
        if polar is None:
            # 正好压在转盘中心时极角无定义；只保持接触状态。
            self.contact = True
            self._previous_polar_deg = None
            return

        if not self.contact or self._previous_polar_deg is None:
            self.contact = True
            self._previous_polar_deg = polar
            return

        # 取最短有符号角差，处理 -180/180 处的跳变。
        delta = (polar - self._previous_polar_deg + 180.0) % 360.0 - 180.0
        self.orientation_deg += delta
        self.total_rotation_deg += abs(delta)
        self._previous_polar_deg = polar

    def resolve_if_done(self, now: float) -> bool:
        """到达时间上限或 3 圈时结算，返回是否刚刚结算。"""
        if not self.active or self._activated_at is None:
            return False

        reached_turns = self.total_rotation_deg >= self.max_turns * 360.0 - EPS
        reached_duration = now - self._activated_at >= self.duration_s - EPS
        if not reached_turns and not reached_duration:
            return False

        self.active = False
        self.finished = True
        self.contact = False
        self._previous_polar_deg = None
        self.score = min(
            SPINNER_MAX_SCORE,
            self.total_rotation_deg / 360.0 * SPINNER_POINTS_PER_TURN,
        )
        self.finished_at = now
        return True


@dataclass
class HoldCircle:
    """保持圈物体。

    入场：放射线向内收，然后显示虚线圆圈。
    之后摆锤中心进入圈内，绿色实线从上下顶点开始顺时针延伸；
    保持满 hold_duration_s 后绿色实线合拢，得 2 分。

    如果摆锤提前离开，或者圈存在超过 max_lifetime_s，按摆锤在圈内的时间
    占 hold_duration_s 的比例计分。入口时间用上一帧/当前帧的距离线性插值。
    """

    start_time_s: float
    x: float
    y: float
    radius: float = HOLD_RADIUS
    entrance_duration_s: float = HOLD_ENTRANCE_DURATION
    hold_duration_s: float = HOLD_DURATION
    max_lifetime_s: float = HOLD_MAX_LIFETIME
    # 等待模式：进入可保持状态时暂停物体时间，直到摆锤进入圈内。
    wait_mode: bool = False

    entered: bool = False
    finished: bool = False
    score: float = 0.0
    entry_time_s: Optional[float] = None
    exit_time_s: Optional[float] = None
    inside_time_s: float = 0.0
    wait_triggered: bool = False
    finished_at: Optional[float] = None

    @property
    def appearance_time(self) -> float:
        return self.start_time_s

    @property
    def max_score(self) -> float:
        return HOLD_MAX_SCORE

    @property
    def score_ratio(self) -> float:
        return self.score / self.max_score if self.max_score > 0.0 else 0.0

    @property
    def resolved(self) -> bool:
        return self.finished

    @property
    def active_start_time_s(self) -> float:
        return self.start_time_s + self.entrance_duration_s

    @property
    def wait_trigger_time_s(self) -> float:
        """等待模式的触发时刻：入场动画结束、可以开始保持的时刻。"""
        return self.active_start_time_s

    @property
    def max_finish_time_s(self) -> float:
        return self.start_time_s + self.max_lifetime_s

    def reset(self) -> None:
        self.entered = False
        self.finished = False
        self.score = 0.0
        self.entry_time_s = None
        self.exit_time_s = None
        self.inside_time_s = 0.0
        self.wait_triggered = False
        self.finished_at = None

    def _signed_distance(self, bob_x: float, bob_y: float) -> float:
        return math.hypot(bob_x - self.x, bob_y - self.y) - self.radius

    def progress_at(self, now: float) -> float:
        """绿色实线进度 0~1；未进入时为 0。"""
        if self.entry_time_s is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else now
        if self.hold_duration_s <= 0.0:
            return 1.0
        return max(0.0, min(1.0, (end - self.entry_time_s) / self.hold_duration_s))

    def _finish(self, finish_time: float, inside_time: float, success: bool) -> bool:
        inside_time = max(0.0, min(self.hold_duration_s, inside_time))
        self.inside_time_s = inside_time
        self.finished = True
        self.finished_at = finish_time
        self.exit_time_s = finish_time
        if success:
            self.inside_time_s = self.hold_duration_s
            self.score = HOLD_MAX_SCORE
        else:
            ratio = inside_time / self.hold_duration_s if self.hold_duration_s > 0 else 0.0
            self.score = HOLD_MAX_SCORE * max(0.0, min(1.0, ratio))
        return True

    def update(
        self,
        prev_bob: tuple[float, float],
        current_bob: tuple[float, float],
        t0: float,
        t1: float,
    ) -> bool:
        """用上一帧/当前帧的摆球中心位置更新保持状态。

        返回 True 表示这一步刚刚结算。
        """
        if self.finished or t1 <= t0:
            return False

        active_start = self.active_start_time_s
        max_finish = self.max_finish_time_s
        if t1 < active_start - EPS:
            return False

        d_prev = self._signed_distance(*prev_bob)
        d_cur = self._signed_distance(*current_bob)

        if not self.entered:
            if t1 >= active_start - EPS and d_cur <= 0.0:
                # 距离线性插值：d(alpha) = d_prev + alpha*(d_cur-d_prev)
                if d_prev > 0.0:
                    denom = d_prev - d_cur
                    crossing = t1 if abs(denom) <= EPS else t0 + (t1 - t0) * (d_prev / denom)
                else:
                    crossing = t0
                entry = max(active_start, crossing)
                if entry > max_finish + EPS:
                    return self._finish(max_finish, 0.0, success=False)
                self.entered = True
                self.entry_time_s = entry
            else:
                if t1 >= max_finish - EPS:
                    return self._finish(max_finish, 0.0, success=False)
                return False

        if self.entry_time_s is None:
            return False

        success_time = self.entry_time_s + self.hold_duration_s

        if d_cur <= 0.0:
            # 当前仍在圈内；先看是否已经保持满时长。
            if success_time <= max_finish + EPS and t1 >= success_time - EPS:
                return self._finish(success_time, self.hold_duration_s, success=True)
            if t1 >= max_finish - EPS:
                # 存在超时：按圈内时间占比。
                if success_time <= max_finish + EPS:
                    return self._finish(success_time, self.hold_duration_s, success=True)
                inside = max(0.0, max_finish - self.entry_time_s)
                return self._finish(max_finish, inside, success=False)
            return False

        # 当前在圈外：计算离开时间。
        if d_prev <= 0.0:
            denom = d_prev - d_cur
            exit_time = t1 if abs(denom) <= EPS else t0 + (t1 - t0) * (d_prev / denom)
            exit_time = max(self.entry_time_s or t0, min(exit_time, t1))
        else:
            exit_time = t0

        end_limit = min(exit_time, max_finish)
        if success_time <= end_limit + EPS:
            return self._finish(success_time, self.hold_duration_s, success=True)
        if max_finish <= exit_time + EPS:
            inside = max(0.0, max_finish - self.entry_time_s)
            return self._finish(max_finish, inside, success=False)
        inside = max(0.0, exit_time - self.entry_time_s)
        return self._finish(exit_time, inside, success=False)


# 统一物体的类型别名。
HitObject = Union[Target, Spinner, HoldCircle]


def create_default_objects() -> list[HitObject]:
    """内置默认谱面（charts/default.json 缺失时用它生成文件）。

    原项目的三个方向圆圈 + 新增的一个转盘。

    原数据：
        t=5, x=-50, y=-100, angle=0（无方向）
        t=6, x=0,   y=-100, angle=0（无方向）
        t=7, x=50,  y=-100, angle=90（向上）

    转盘：
        t=8 秒出现，中心 (0, -88)，半径 80。

    保持圈：
        t=13 秒出现，中心 (80, -80)，半径 55；
        绿色实线保持 2 秒得 2 分，位置/半径/时间都可以直接改。
    """
    return [
        Target(time_s=5.0, x=-50.0, y=-100.0, direction_deg=None),
        Target(time_s=6.0, x=0.0, y=-100.0, direction_deg=None),
        Target(
            time_s=7.0,
            x=50.0,
            y=-100.0,
            direction_deg=90.0,
            wait_mode=True,
        ),
        Spinner(start_time_s=8.0, x=0.0, y=-88.0, radius=80.0),
        HoldCircle(
            start_time_s=13.0,
            x=80.0,
            y=-80.0,
            radius=55.0,
            wait_mode=True,
        ),
    ]


class Game:
    """滑块-单摆游戏的全部可模拟状态（不依赖 Pygame）。"""

    def __init__(
        self,
        objects: Optional[Iterable[HitObject]] = None,
        chart_name: str = "",
        failure_enabled: bool = True,
        chart_description: str = "",
        failure_ratio: float = FAILURE_SCORE_RATIO,
    ) -> None:
        using_default = objects is None
        if objects is None:
            self.objects: list[HitObject] = create_default_objects()
        else:
            self.objects = list(objects)

        self.chart_description = chart_description
        # 谱面名称只用于界面显示，默认关卡的名字与原项目保持一致。
        self.chart_name = chart_name or (
            "默认关卡" if using_default else "未命名谱面"
        )

        # 统一列表按出现时间排序；元素仍是原来的 Target / Spinner 对象。
        self.objects.sort(key=lambda obj: obj.appearance_time)

        self.state = GameState.READY
        self.sim_time = 0.0
        self.score = 0.0
        self.last_resolved_time = 0.0

        # 滑块状态：原项目的 当前x、速度（px/s）、上一步速度。
        self.slider_x = 0.0
        self.slider_velocity = 0.0
        self.previous_slider_velocity = 0.0

        # 单摆状态：原项目的 角度theta、角速度omega。
        self.theta = 180.0
        self.omega = 0.0

        # 输入快照，由界面每帧写入。
        self.mouse_x = 0.0
        self.mouse_down = False
        self.x_key = False
        self.z_key = False

        # 等待模式：只暂停方向圆圈/转盘/保持圈的物体时间，摆锤物理继续。
        self.wait_mode_enabled = True
        self.waiting_object: Optional[HitObject] = None

        # 失败系统：默认开启；测试/练习可通过构造参数关闭。
        if not 0 <= failure_ratio <= 1:
            raise ValueError("失败线须在 0 至 1 之间")
        self.failure_ratio = failure_ratio
        self.failure_enabled = bool(failure_enabled)
        self.failed_object: Optional[HitObject] = None
        self.failure_elapsed = 0.0

        self.reset()

    def reset(self) -> None:
        """回到初始画面（READY）。只重置状态，不创建新列表。"""
        self.state = GameState.READY
        self.sim_time = 0.0
        self.score = 0.0
        self.last_resolved_time = 0.0

        self.slider_x = 0.0
        self.slider_velocity = 0.0
        self.previous_slider_velocity = 0.0
        self.theta = 180.0
        self.omega = 0.0

        self.mouse_x = 0.0
        self.mouse_down = False
        self.x_key = False
        self.z_key = False

        self.waiting_object = None
        self.failed_object = None
        self.failure_elapsed = 0.0

        for obj in self.objects:
            obj.reset()

    def start_new_run(self) -> None:
        """开始/重新开始一局。"""
        self.reset()
        self.state = GameState.PLAYING

    def set_inputs(
        self,
        mouse_x: float,
        mouse_down: bool,
        x_key: bool,
        z_key: bool,
    ) -> None:
        """设置当前输入。"""
        self.mouse_x = max(-320.0, min(320.0, mouse_x))
        self.mouse_down = mouse_down
        self.x_key = x_key
        self.z_key = z_key

    def set_wait_mode(self, enabled: bool) -> None:
        """热切换等待模式；关闭时立即解除当前等待。"""
        self.wait_mode_enabled = bool(enabled)
        if not self.wait_mode_enabled and self.waiting_object is not None:
            self._release_wait()

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    @property
    def targets(self) -> list[Target]:
        return [obj for obj in self.objects if isinstance(obj, Target)]

    @property
    def spinners(self) -> list[Spinner]:
        return [obj for obj in self.objects if isinstance(obj, Spinner)]

    @property
    def holds(self) -> list[HoldCircle]:
        return [obj for obj in self.objects if isinstance(obj, HoldCircle)]

    @property
    def judged_count(self) -> int:
        return sum(1 for target in self.targets if target.judged)

    @property
    def max_score(self) -> float:
        return sum(obj.max_score for obj in self.objects)

    @property
    def accuracy(self) -> float:
        """0~1 的得分率。"""
        if self.max_score <= 0.0:
            return 0.0
        return max(0.0, min(1.0, self.score / self.max_score))

    @property
    def all_objects_resolved(self) -> bool:
        return all(obj.resolved for obj in self.objects)

    @property
    def is_waiting(self) -> bool:
        return self.waiting_object is not None

    @property
    def finish_time(self) -> float:
        """名义上的最晚结算时间（转盘提前转满 3 圈时实际会更早）。"""
        times: list[float] = []
        for obj in self.objects:
            if isinstance(obj, Target):
                times.append(obj.time_s)
            elif isinstance(obj, Spinner):
                times.append(obj.start_time_s + obj.duration_s)
            else:
                times.append(obj.max_finish_time_s)
        return max(times, default=0.0) + FINISH_DELAY

    def section_status(self, lead=2.0):
        """按段首预告时长切换段名。返回段落编号、标题、局部时间和段间休息状态。"""
        starts = [t for t in self.targets if t.section]
        for i in reversed(range(len(starts))):
            first = starts[i]
            elapsed = self.sim_time - max(0.0, first.time_s - first.preview_duration(lead))
            if elapsed >= -1e-8:
                rest = (i + 1 < len(starts) and self.waiting_object is None
                        and all(o.resolved for o in self.objects
                                if o.appearance_time < starts[i + 1].time_s))
                return i + 1, len(starts), first.section, max(0, elapsed), rest
        return None

    def get_bob_position(self) -> tuple[float, float]:
        return bob_position(self.slider_x, self.theta)

    def get_bob_velocity(self) -> tuple[float, float]:
        return bob_velocity(self.slider_velocity, self.theta, self.omega)

    # ------------------------------------------------------------------
    # 时间推进
    # ------------------------------------------------------------------
    def advance(self, dt: float) -> None:
        """推进 dt 秒；等待模式下只推进摆锤物理，物体时间保持不变。"""
        if self.state is not GameState.PLAYING or dt <= 0.0:
            return

        if self.waiting_object is not None:
            self._advance_while_waiting(dt)
            return

        end_time = self.sim_time + dt

        while self.sim_time < end_time - EPS:
            self._process_due_objects()
            if (
                self.state is not GameState.PLAYING
                or self.waiting_object is not None
            ):
                break

            next_time = self._next_event_time(end_time)

            if next_time is None:
                self._step_and_update(end_time - self.sim_time)
                self.sim_time = end_time
                break

            if next_time > self.sim_time + EPS:
                self._step_and_update(next_time - self.sim_time)
                self.sim_time = next_time

            if (
                self.state is not GameState.PLAYING
                or self.waiting_object is not None
            ):
                break

        if self.state is GameState.PLAYING and self.waiting_object is None:
            self._process_due_objects()

        # 所有物体都结算，并且最后结算后经过了展示时间，进入结算画面。
        if (
            self.state is GameState.PLAYING
            and self.waiting_object is None
            and self.all_objects_resolved
            and self.sim_time >= self.last_resolved_time + FINISH_DELAY - EPS
        ):
            self.state = GameState.FINISHED

    def _advance_while_waiting(self, dt: float) -> None:
        """等待期间物体时间冻结，但摆锤和滑块仍按输入继续物理。"""
        obj = self.waiting_object
        if obj is None:
            return
        if self._wait_condition_met(obj):
            self._release_wait()
            return
        self._step_simulation(dt)
        if self._wait_condition_met(obj):
            self._release_wait()

    def _wait_condition_met(self, obj: HitObject) -> bool:
        bob_x, bob_y = self.get_bob_position()
        if isinstance(obj, Target):
            dx = bob_x - obj.x
            dy = bob_y - obj.y
            return dx * dx + dy * dy < TARGET_WAIT_TOUCH_RADIUS_SQ
        if isinstance(obj, HoldCircle):
            return obj._signed_distance(bob_x, bob_y) <= 0.0
        return False

    def _release_wait(self) -> None:
        obj = self.waiting_object
        if obj is None:
            return
        self.waiting_object = None
        if isinstance(obj, Target):
            if not obj.judged:
                self._judge_target(obj)
        elif isinstance(obj, HoldCircle):
            obj.wait_triggered = True

    def _next_event_time(self, end_time: float) -> Optional[float]:
        """返回 (当前时间, end_time] 内最早的目标/转盘/保持圈等待触发时刻。"""
        next_time: Optional[float] = None
        for obj in self.objects:
            if isinstance(obj, Target):
                if obj.judged:
                    continue
                event_time = obj.time_s
            elif isinstance(obj, Spinner):
                if obj.started or obj.finished:
                    continue
                event_time = obj.start_time_s
            else:
                if obj.wait_triggered or not obj.wait_mode:
                    continue
                event_time = obj.wait_trigger_time_s

            if not (self.sim_time + EPS < event_time <= end_time + EPS):
                continue
            if next_time is None or event_time < next_time:
                next_time = event_time
        return next_time

    def _process_due_objects(self) -> None:
        """处理到时间的目标、转盘出现和保持圈等待触发。"""
        for obj in self.objects:
            if isinstance(obj, Target):
                if obj.judged or obj.time_s > self.sim_time + EPS:
                    continue
                if (
                    obj.wait_mode
                    and self.wait_mode_enabled
                    and not self._wait_condition_met(obj)
                ):
                    self.waiting_object = obj
                    return
                self._judge_target(obj)
                if self.state is not GameState.PLAYING:
                    return
            elif isinstance(obj, Spinner):
                if (
                    not obj.started
                    and not obj.finished
                    and obj.start_time_s <= self.sim_time + EPS
                ):
                    bob_x, bob_y = self.get_bob_position()
                    obj.start(self.sim_time, bob_x, bob_y)
            else:
                if (
                    obj.wait_mode
                    and not obj.wait_triggered
                    and obj.wait_trigger_time_s <= self.sim_time + EPS
                ):
                    obj.wait_triggered = True
                    if (
                        self.wait_mode_enabled
                        and not self._wait_condition_met(obj)
                    ):
                        self.waiting_object = obj
                        return

    def _step_and_update(self, dt: float) -> None:
        """积分滑块/单摆，并更新转盘/保持圈。"""
        if dt <= 0.0:
            return

        t0 = self.sim_time
        t1 = t0 + dt
        prev_bob = self.get_bob_position()

        self._step_simulation(dt)
        current_bob = self.get_bob_position()

        self._update_spinners(t1)
        if self.state is not GameState.PLAYING:
            return
        self._update_holds(prev_bob, current_bob, t0, t1)

    def _update_spinners(self, now: float) -> None:
        """在一步物理之后更新转盘接触关系，并处理转盘结算。"""
        bob_x, bob_y = self.get_bob_position()
        for spinner in self.spinners:
            if not spinner.active:
                continue
            spinner.update_contact(bob_x, bob_y)
            if spinner.resolve_if_done(now):
                self.score += spinner.score
                self.last_resolved_time = max(
                    self.last_resolved_time,
                    spinner.finished_at if spinner.finished_at is not None else now,
                )
                if self._check_object_failure(spinner):
                    return

    def _update_holds(
        self,
        prev_bob: tuple[float, float],
        current_bob: tuple[float, float],
        t0: float,
        t1: float,
    ) -> None:
        """在一步物理之后更新保持圈的进出和计分。"""
        for hold in self.holds:
            if hold.update(prev_bob, current_bob, t0, t1):
                self.score += hold.score
                self.last_resolved_time = max(
                    self.last_resolved_time,
                    hold.finished_at if hold.finished_at is not None else t1,
                )
                if self._check_object_failure(hold):
                    return

    def _step_simulation(self, dt: float) -> None:
        """推进一步滑块和单摆；滑块参数与接触判定保持当前输入。"""
        if dt <= 0.0:
            return

        target_x = self.mouse_x
        x0 = self.slider_x - target_x
        v0 = self.slider_velocity

        damping, follow = solver_settings(
            self.mouse_down,
            self.x_key,
            self.z_key,
        )
        solution = solve_slider(x0, v0, target_x, damping, follow)

        next_x = solution.position(dt)
        next_v = solution.velocity(dt)

        wall_hit = False
        wall_x = 0.0
        if next_x > SLIDER_LIMIT:
            wall_hit = True
            wall_x = SLIDER_LIMIT
        elif next_x < -SLIDER_LIMIT:
            wall_hit = True
            wall_x = -SLIDER_LIMIT

        if wall_hit:
            # 原项目：滑块被墙挡住时，用“上一步速度”给单摆一个角速度冲量，
            # 并且该步的滑块驱动加速度按 0 处理。
            self.omega -= math.degrees(
                (self.previous_slider_velocity / -PENDULUM_LENGTH)
                * math.cos(math.radians(self.theta))
            )
            self.slider_x = wall_x
            self.slider_velocity = 0.0

            def zero_acceleration(_t: float) -> float:
                return 0.0

            self.theta, self.omega = advance_pendulum(
                self.theta,
                self.omega,
                zero_acceleration,
                dt,
            )
        else:
            self.slider_x = next_x
            self.slider_velocity = next_v
            self.theta, self.omega = advance_pendulum(
                self.theta,
                self.omega,
                solution.acceleration,
                dt,
            )

        self.previous_slider_velocity = self.slider_velocity

    def _judge_target(self, target: Target) -> None:
        """在目标时刻结算位置与方向。"""
        bob_x, bob_y = self.get_bob_position()
        bob_vx, bob_vy = self.get_bob_velocity()

        result = score_hit(
            target.x,
            target.y,
            target.direction_deg,
            bob_x,
            bob_y,
            bob_vx,
            bob_vy,
        )
        target.base_score = result.base_score
        target.direction_factor = result.direction_factor
        target.score = result.total_score
        target.judged = True

        self.score += target.score
        self.last_resolved_time = self.sim_time
        self._check_object_failure(target)

    def _check_object_failure(self, obj: HitObject) -> bool:
        """物体结算后检查本局得分线；失败时进入闪烁状态。"""
        if not self.failure_enabled:
            return False
        threshold = obj.max_score * self.failure_ratio
        if obj.score < threshold - EPS:
            self.state = GameState.FAILING
            self.failed_object = obj
            self.failure_elapsed = 0.0
            return True
        return False

    def update_failure(self, dt: float) -> None:
        """推进失败物体的闪烁动画；结束后进入失败界面。"""
        if self.state is not GameState.FAILING or dt <= 0.0:
            return
        self.failure_elapsed = min(
            FAILURE_FLASH_DURATION,
            self.failure_elapsed + dt,
        )
        if self.failure_elapsed >= FAILURE_FLASH_DURATION - EPS:
            self.state = GameState.FAILED
