"""滑块-单摆物理模型。

原 Gandi 项目里的滑块方程实际是：

    x'' + 2*b*x' + 4*c*(x - target) = 0

本模块保留原项目的 b、c 定义，以保持原有手感：
    b -> damping：阻力系数
    c -> follow：跟随刚度

令 y = x - target，则：
    y'' + 2*b*y' + 4*c*y = 0
特征方程：
    r^2 + 2*b*r + 4*c = 0
判别式（本文件沿用原项目的简写）：
    D = b^2 - 4*c

D > 0：两个实根 -b ± sqrt(D)（过阻尼）
D = 0：重根 -b（临界阻尼，原项目缺少这一段）
D < 0：复根 -b ± i*sqrt(-D)（欠阻尼）
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

# Gandi 舞台的逻辑坐标：x 从 -320 到 320，y 从 -180 到 180。
STAGE_HALF_WIDTH = 320.0
STAGE_HALF_HEIGHT = 180.0
STAGE_WIDTH = STAGE_HALF_WIDTH * 2.0
STAGE_HEIGHT = STAGE_HALF_HEIGHT * 2.0

# 滑块的左右边界和摆长。左右边界已修改。
SLIDER_LIMIT = 200.0
PENDULUM_LENGTH = 150.0

# 原项目绿旗脚本中输入的参数。已修改。
GRAVITY = 100.0
PENDULUM_DAMPING = 0.4

# 点击圈的尺寸。
TARGET_RADIUS = 20.0
TARGET_INNER_RADIUS = 18.0
APPROACH_START_RADIUS = 40.0

# 原项目：b = 5 + 10*z，c = mouse_down * (6 + 5*x)。
DEFAULT_DAMPING = 5.0
DEFAULT_FOLLOW = 6.0
FOLLOW_PER_X_KEY = 5.0
DAMPING_PER_Z_KEY = 10.0


class DampingMode(Enum):
    """判别式的三种情况。"""

    OVERDAMPED = "overdamped"
    CRITICAL = "critical"
    UNDERDAMPED = "underdamped"


@dataclass
class SliderSolution:
    """滑块在“目标固定、b/c 固定”的一步内的解析解。

    本类的 t 是相对当前积分步起点的时间，不是全局时间。
    """

    target_x: float
    damping: float
    follow: float
    discriminant: float
    mode: DampingMode
    alpha: float
    beta: float
    A: float
    B: float
    x0: float
    v0: float

    def position(self, t: float) -> float:
        """x(t)，单位与舞台相同。"""
        if self.mode is DampingMode.OVERDAMPED:
            return (
                self.target_x
                + self.A * math.exp(self.alpha * t)
                + self.B * math.exp(self.beta * t)
            )
        if self.mode is DampingMode.CRITICAL:
            e = math.exp(self.alpha * t)
            return self.target_x + e * (self.A + self.B * t)
        e = math.exp(self.alpha * t)
        return self.target_x + e * (
            self.A * math.cos(self.beta * t)
            + self.B * math.sin(self.beta * t)
        )

    def velocity(self, t: float) -> float:
        """v(t) = dx/dt，单位 px/s。"""
        if self.mode is DampingMode.OVERDAMPED:
            return (
                self.A * self.alpha * math.exp(self.alpha * t)
                + self.B * self.beta * math.exp(self.beta * t)
            )
        e = math.exp(self.alpha * t)
        if self.mode is DampingMode.CRITICAL:
            return e * ((self.alpha * self.A + self.B) + self.alpha * self.B * t)
        c = math.cos(self.beta * t)
        s = math.sin(self.beta * t)
        return e * (
            (self.alpha * self.A + self.beta * self.B) * c
            + (self.alpha * self.B - self.beta * self.A) * s
        )

    def acceleration(self, t: float) -> float:
        """a(t) = x''(t)，单位 px/s²。

        这个值会输入给单摆，作为滑块对摆球的水平驱动加速度。
        """
        if self.mode is DampingMode.OVERDAMPED:
            return (
                self.A * self.alpha * self.alpha * math.exp(self.alpha * t)
                + self.B * self.beta * self.beta * math.exp(self.beta * t)
            )
        e = math.exp(self.alpha * t)
        if self.mode is DampingMode.CRITICAL:
            return e * (
                (self.alpha * self.alpha * self.A + 2.0 * self.alpha * self.B)
                + self.alpha * self.alpha * self.B * t
            )
        c = math.cos(self.beta * t)
        s = math.sin(self.beta * t)
        return e * (
            (self.alpha * self.alpha - self.beta * self.beta)
            * (self.A * c + self.B * s)
            + 2.0 * self.alpha * self.beta * (self.B * c - self.A * s)
        )


def solver_settings(mouse_down: bool, x_key: bool, z_key: bool) -> tuple[float, float]:
    """根据原项目的按键规则返回 (damping, follow)。"""
    damping = DEFAULT_DAMPING + (DAMPING_PER_Z_KEY if z_key else 0.0)
    follow = 0.0
    if mouse_down:
        follow = DEFAULT_FOLLOW + (FOLLOW_PER_X_KEY if x_key else 0.0)
    return damping, follow


def solve_slider(
    x0: float,
    v0: float,
    target_x: float,
    damping: float,
    follow: float,
) -> SliderSolution:
    """求出滑块从 (x0, v0) 到目标 target_x 的一步解析解。

    注意：这里的 x0、v0 是“相对目标”的初始位移和滑块速度，
    即 x0 = 当前x - target，v0 = 当前滑块速度。
    """
    discriminant = damping * damping - 4.0 * follow

    # 用一个小容差判断临界；原项目中 b、c 为整数/半整数，
    # 但为了支持调节系数，这里不能只比较 == 0。
    if abs(discriminant) <= 1e-9:
        alpha = -damping
        A = x0
        B = v0 + damping * x0
        return SliderSolution(
            target_x=target_x,
            damping=damping,
            follow=follow,
            discriminant=discriminant,
            mode=DampingMode.CRITICAL,
            alpha=alpha,
            beta=0.0,
            A=A,
            B=B,
            x0=x0,
            v0=v0,
        )

    if discriminant > 0.0:
        root = math.sqrt(discriminant)
        alpha = -damping + root
        beta = -damping - root
        A = (v0 - x0 * beta) / (alpha - beta)
        B = (v0 - x0 * alpha) / (beta - alpha)
        return SliderSolution(
            target_x=target_x,
            damping=damping,
            follow=follow,
            discriminant=discriminant,
            mode=DampingMode.OVERDAMPED,
            alpha=alpha,
            beta=beta,
            A=A,
            B=B,
            x0=x0,
            v0=v0,
        )

    # 欠阻尼：alpha = -b，beta = sqrt(-D)。
    alpha = -damping
    beta = math.sqrt(-discriminant)
    A = x0
    B = (v0 + damping * x0) / beta
    return SliderSolution(
        target_x=target_x,
        damping=damping,
        follow=follow,
        discriminant=discriminant,
        mode=DampingMode.UNDERDAMPED,
        alpha=alpha,
        beta=beta,
        A=A,
        B=B,
        x0=x0,
        v0=v0,
    )


def bob_position(slider_x: float, theta_deg: float) -> tuple[float, float]:
    """摆球中心位置。theta=180° 时在滑块正下方。"""
    theta_rad = math.radians(theta_deg)
    return (
        slider_x + PENDULUM_LENGTH * math.sin(theta_rad),
        PENDULUM_LENGTH * math.cos(theta_rad),
    )


def bob_velocity(
    slider_velocity: float,
    theta_deg: float,
    omega_deg: float,
) -> tuple[float, float]:
    """摆球绝对速度，单位 px/s。

    原 Gandi 代码漏掉了角速度 omega 的符号/大小，
    这里补上：
        x_b = slider_x + L*sin(theta)
        y_b = L*cos(theta)
        vx = slider_v + L*cos(theta)*omega_rad
        vy = -L*sin(theta)*omega_rad
    """
    theta_rad = math.radians(theta_deg)
    omega_rad = math.radians(omega_deg)
    return (
        slider_velocity + PENDULUM_LENGTH * math.cos(theta_rad) * omega_rad,
        -PENDULUM_LENGTH * math.sin(theta_rad) * omega_rad,
    )


def pendulum_acceleration(
    theta_deg: float,
    omega_deg: float,
    slider_acceleration: float,
) -> float:
    """摆球角加速度（deg/s²）。

    坐标：theta=0 向上，theta=180° 向下；y = L*cos(theta)。
    运动方程：
        theta'' = (gravity/L)*sin(theta) - (slider_acceleration/L)*cos(theta)
    再乘 180/pi 转成度；阻尼项沿用原项目的 -0.2*omega。
    """
    theta_rad = math.radians(theta_deg)
    in_radiance = (
        (GRAVITY / PENDULUM_LENGTH) * math.sin(theta_rad)
        - (slider_acceleration / PENDULUM_LENGTH) * math.cos(theta_rad)
    )
    return -PENDULUM_DAMPING * omega_deg + math.degrees(in_radiance)


def advance_pendulum(
    theta_deg: float,
    omega_deg: float,
    slider_acceleration: Callable[[float], float],
    dt: float,
) -> tuple[float, float]:
    """用四阶 Runge-Kutta 推进一步单摆。

    slider_acceleration(t) 返回滑块在本步内相对时间 t 的加速度。
    滑块撞墙时调用方传入恒 0 的函数。
    """
    theta = theta_deg
    omega = omega_deg
    half = 0.5 * dt

    o1 = omega
    f1 = pendulum_acceleration(theta, omega, slider_acceleration(0.0))

    o2 = omega + half * f1
    f2 = pendulum_acceleration(
        theta + half * o1,
        o2,
        slider_acceleration(half),
    )

    o3 = omega + half * f2
    f3 = pendulum_acceleration(
        theta + half * o2,
        o3,
        slider_acceleration(half),
    )

    o4 = omega + dt * f3
    f4 = pendulum_acceleration(
        theta + dt * o3,
        o4,
        slider_acceleration(dt),
    )

    theta_new = theta + (dt / 6.0) * (o1 + 2.0 * o2 + 2.0 * o3 + o4)
    omega_new = omega + (dt / 6.0) * (f1 + 2.0 * f2 + 2.0 * f3 + f4)
    return wrap_angle(theta_new), omega_new


def wrap_angle(theta_deg: float) -> float:
    """把角度限制到 [-360, 360)，避免数值无限增长。"""
    return (theta_deg + 360.0) % 720.0 - 360.0


def approach_radius(remaining: float, lead_multiplier: float = 1.0) -> float:
    """点击圈外圈（approach ring）的半径。

    当前采用“对面积匀速”的方案：
        r² = R² + (R0² - R²) * remaining
    其中 R=20 是点击圈半径，R0=40 是刚出现时的外圈半径。
    remaining=1 时 r=40，remaining=0 时 r=20。

    与原来的线性半径相比：
        原线性: dr/dt = -20 px/s，全程匀速；
        本方案: |dr/dt| 从远处的约 15 px/s 增加到靠近时的约 30 px/s，
                越接近目标越向内加速。
    """
    t = max(0.0, min(lead_multiplier, remaining))
    r_squared = TARGET_RADIUS * TARGET_RADIUS + (
        APPROACH_START_RADIUS * APPROACH_START_RADIUS
        - TARGET_RADIUS * TARGET_RADIUS
    ) * t
    return math.sqrt(r_squared)


@dataclass(frozen=True)
class HitScore:
    """一个目标在结算时的得分明细。"""

    distance: float
    base_score: float
    direction_factor: float
    total_score: float


def score_hit(
    target_x: float,
    target_y: float,
    target_direction_deg: Optional[float],
    bob_x: float,
    bob_y: float,
    bob_vx: float,
    bob_vy: float,
) -> HitScore:
    """计算一次命中得分。

    位置部分：1000 / (1000 + 距离²)
    方向部分（有箭头时）：max(0, cos(速度方向, 箭头方向))
    没有箭头（direction 为 None）时方向系数恒为 1。
    """
    dx = target_x - bob_x
    dy = target_y - bob_y
    distance = math.hypot(dx, dy)
    base_score = 1000.0 / (1000.0 + dx * dx + dy * dy)

    direction_factor = 1.0
    if target_direction_deg is not None:
        speed = math.hypot(bob_vx, bob_vy)
        if speed <= 1e-12:
            # 原项目没有处理 0/0；这里约定速度为零时方向项为 0。
            direction_factor = 0.0
        else:
            angle_rad = math.radians(target_direction_deg)
            alignment = (
                bob_vx * math.cos(angle_rad) + bob_vy * math.sin(angle_rad)
            ) / speed
            alignment = max(-1.0, min(1.0, alignment))
            direction_factor = max(0.0, alignment) if alignment > 1e-15 else 0.0

    return HitScore(
        distance=distance,
        base_score=base_score,
        direction_factor=direction_factor,
        total_score=base_score * direction_factor,
    )
