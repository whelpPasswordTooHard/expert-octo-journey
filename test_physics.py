"""物理模块单元测试；不依赖 Tkinter。"""

import math
import unittest

from physics import (
    DampingMode,
    advance_pendulum,
    approach_radius,
    bob_position,
    bob_velocity,
    score_hit,
    solve_slider,
    solver_settings,
    wrap_angle,
)


class SliderSolutionTests(unittest.TestCase):
    def assert_initial(self, solution, x0, v0):
        self.assertAlmostEqual(
            solution.position(0.0),
            solution.target_x + x0,
            places=9,
        )
        self.assertAlmostEqual(solution.velocity(0.0), v0, places=9)

    def assert_derivatives(self, solution):
        # 数值差分检查 x' 与 x''，防止解析式符号写错。
        h = 1e-5
        for t in (0.0, 0.03, 0.12, 0.3):
            v_num = (
                solution.position(t + h) - solution.position(t - h)
            ) / (2.0 * h)
            a_num = (
                solution.velocity(t + h) - solution.velocity(t - h)
            ) / (2.0 * h)
            self.assertAlmostEqual(solution.velocity(t), v_num, places=5)
            self.assertAlmostEqual(solution.acceleration(t), a_num, places=5)

    def test_overdamped(self):
        # 原项目的 b=5, c=6 => D=1，根为 -4、-6。
        sol = solve_slider(-100.0, 0.0, 100.0, 5.0, 6.0)
        self.assertIs(sol.mode, DampingMode.OVERDAMPED)
        self.assertAlmostEqual(sol.discriminant, 1.0)
        self.assertAlmostEqual(sol.alpha, -4.0)
        self.assertAlmostEqual(sol.beta, -6.0)
        self.assertAlmostEqual(sol.A, -300.0)
        self.assertAlmostEqual(sol.B, 200.0)
        self.assert_initial(sol, -100.0, 0.0)
        self.assert_derivatives(sol)

    def test_critical(self):
        # b=5 => 临界跟随系数 c = b^2/4 = 6.25。
        sol = solve_slider(-100.0, 0.0, 100.0, 5.0, 6.25)
        self.assertIs(sol.mode, DampingMode.CRITICAL)
        self.assertAlmostEqual(sol.discriminant, 0.0, places=9)
        self.assertAlmostEqual(sol.alpha, -5.0)
        self.assertAlmostEqual(sol.A, -100.0)
        self.assertAlmostEqual(sol.B, -500.0)
        self.assert_initial(sol, -100.0, 0.0)
        self.assert_derivatives(sol)

        # 临界解：y = (-100 - 500t)e^(-5t)。
        t = 0.4
        expected = 100.0 + (-100.0 - 500.0 * t) * math.exp(-5.0 * t)
        self.assertAlmostEqual(sol.position(t), expected, places=9)

        # 临界时 a(0) = -2b*v0 - 4c*x0。
        self.assertAlmostEqual(
            sol.acceleration(0.0),
            -2.0 * 5.0 * 0.0 - 4.0 * 6.25 * -100.0,
            places=9,
        )

    def test_critical_boundary_continuity(self):
        # c 在 6.25 两侧变化时，解应连续。
        t = 0.2
        critical = solve_slider(-100.0, 0.0, 100.0, 5.0, 6.25)
        left = solve_slider(-100.0, 0.0, 100.0, 5.0, 6.25 - 1e-5)
        right = solve_slider(-100.0, 0.0, 100.0, 5.0, 6.25 + 1e-5)
        self.assertIs(left.mode, DampingMode.OVERDAMPED)
        self.assertIs(right.mode, DampingMode.UNDERDAMPED)
        self.assertAlmostEqual(critical.position(t), left.position(t), places=4)
        self.assertAlmostEqual(critical.position(t), right.position(t), places=4)
        self.assertAlmostEqual(critical.velocity(t), left.velocity(t), delta=1e-3)
        self.assertAlmostEqual(critical.velocity(t), right.velocity(t), delta=1e-3)

    def test_underdamped(self):
        # b=5, c=7 => D=-3，alpha=-5，beta=sqrt(3)。
        sol = solve_slider(-100.0, 0.0, 100.0, 5.0, 7.0)
        self.assertIs(sol.mode, DampingMode.UNDERDAMPED)
        self.assertAlmostEqual(sol.discriminant, -3.0)
        self.assertAlmostEqual(sol.alpha, -5.0)
        self.assertAlmostEqual(sol.beta, math.sqrt(3.0))
        self.assertAlmostEqual(sol.A, -100.0)
        self.assertAlmostEqual(sol.B, -500.0 / math.sqrt(3.0))
        self.assert_initial(sol, -100.0, 0.0)
        self.assert_derivatives(sol)

    def test_underdamped_b_key(self):
        # x 键：c 从 6 变 11；这是原项目的欠阻尼切换点。
        sol = solve_slider(-100.0, 0.0, 100.0, 5.0, 11.0)
        self.assertIs(sol.mode, DampingMode.UNDERDAMPED)
        self.assertAlmostEqual(sol.discriminant, -19.0)
        self.assertAlmostEqual(sol.beta, math.sqrt(19.0))

    def test_solver_settings(self):
        self.assertEqual(solver_settings(False, False, False), (5.0, 0.0))
        self.assertEqual(solver_settings(True, False, False), (5.0, 6.0))
        self.assertEqual(solver_settings(True, True, False), (5.0, 11.0))
        self.assertEqual(solver_settings(True, False, True), (15.0, 6.0))
        self.assertEqual(solver_settings(True, True, True), (15.0, 11.0))


class GeometryAndScoreTests(unittest.TestCase):
    def test_bob_position_and_velocity(self):
        x, y = bob_position(0.0, 180.0)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, -150.0)

        # theta=90° 时摆球在滑块右侧；omega=0 时只有滑块速度。
        vx, vy = bob_velocity(5.0, 90.0, 0.0)
        self.assertAlmostEqual(vx, 5.0)
        self.assertAlmostEqual(vy, 0.0)

        # theta=90°，omega=90°/s，摆球向下运动；必须包含角速度。
        vx, vy = bob_velocity(0.0, 90.0, 90.0)
        self.assertAlmostEqual(vx, 0.0, places=9)
        self.assertAlmostEqual(vy, -150.0 * math.pi / 2.0, places=9)

    def test_score_direction(self):
        # 摆球正好在圆心，向上运动，箭头向上：满方向、满分。
        result = score_hit(0.0, 0.0, 90.0, 0.0, 0.0, 0.0, 100.0)
        self.assertAlmostEqual(result.base_score, 1.0)
        self.assertAlmostEqual(result.direction_factor, 1.0)
        self.assertAlmostEqual(result.total_score, 1.0)

        # 方向相反：方向系数 0。
        result = score_hit(0.0, 0.0, 90.0, 0.0, 0.0, 0.0, -100.0)
        self.assertAlmostEqual(result.direction_factor, 0.0)

        # 垂直：0.5。
        result = score_hit(0.0, 0.0, 90.0, 0.0, 0.0, 100.0, 0.0)
        self.assertAlmostEqual(result.direction_factor, 0.5)

        # 没有方向要求：即使静止也是 1。
        result = score_hit(0.0, 0.0, None, 0.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(result.direction_factor, 1.0)

        # 0° 是真正的向右方向，而不是“无方向”。
        result = score_hit(0.0, 0.0, 0.0, 0.0, 0.0, 100.0, 0.0)
        self.assertAlmostEqual(result.direction_factor, 1.0)

        # 有方向但完全静止：方向系数 0，避免 0/0。
        result = score_hit(0.0, 0.0, 90.0, 0.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(result.direction_factor, 0.0)

    def test_distance_score(self):
        result = score_hit(30.0, 40.0, None, 0.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(result.distance, 50.0)
        self.assertAlmostEqual(result.base_score, 1000.0 / 3500.0)
        self.assertAlmostEqual(result.total_score, 1000.0 / 3500.0)

    def test_wrap_angle(self):
        self.assertAlmostEqual(wrap_angle(0.0), 0.0)
        self.assertAlmostEqual(wrap_angle(180.0), 180.0)
        self.assertAlmostEqual(wrap_angle(360.0), -360.0)
        self.assertAlmostEqual(wrap_angle(-360.0), -360.0)
        self.assertAlmostEqual(wrap_angle(450.0), -270.0)


class PendulumTests(unittest.TestCase):
    def test_free_pendulum_stays_below(self):
        theta, omega = advance_pendulum(180.0, 0.0, lambda _t: 0.0, 1.0 / 60.0)
        self.assertAlmostEqual(theta, 180.0, places=6)
        self.assertAlmostEqual(omega, 0.0, places=6)


if __name__ == "__main__":
    unittest.main()


class ApproachRingTests(unittest.TestCase):
    def test_constant_area_contract(self):
        from physics import APPROACH_START_RADIUS, TARGET_RADIUS, approach_radius

        self.assertAlmostEqual(approach_radius(1.0), APPROACH_START_RADIUS)
        self.assertAlmostEqual(approach_radius(0.0), TARGET_RADIUS)
        # area 与 remaining 成线性关系
        for remaining in (0.1, 0.4, 0.7, 0.9):
            r = approach_radius(remaining)
            expected = (
                TARGET_RADIUS ** 2
                + (APPROACH_START_RADIUS ** 2 - TARGET_RADIUS ** 2) * remaining
            )
            self.assertAlmostEqual(r * r, expected, places=9)

    def test_inward_speed_increases(self):
        # 靠近目标（remaining 小）时半径变化更快（加速内收）。
        near = approach_radius(0.05) - approach_radius(0.10)
        far = approach_radius(0.90) - approach_radius(0.95)
        self.assertGreater(abs(near), abs(far))
