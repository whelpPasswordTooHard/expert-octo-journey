"""等待模式与关卡失败系统测试。"""

import math
import unittest

from game import (
    FAILURE_FLASH_DURATION,
    FAILURE_SCORE_RATIO,
    TARGET_WAIT_TOUCH_RADIUS_SQ,
    Game,
    GameState,
    HoldCircle,
    Spinner,
    Target,
    create_default_objects,
)


def advance_for(game: Game, seconds: float, dt: float = 1.0 / 60.0) -> None:
    for _ in range(int(round(seconds / dt))):
        game.advance(dt)


def place_bob(game: Game, bob_x: float, bob_y: float) -> None:
    """直接把滑块/摆角摆到指定摆锤位置，方便单测触发等待条件。"""
    theta = math.degrees(math.acos(max(-1.0, min(1.0, bob_y / 150.0))))
    slider_x = bob_x - 150.0 * math.sin(math.radians(theta))
    assert -200.0 <= slider_x <= 200.0
    game.slider_x = slider_x
    game.slider_velocity = 0.0
    game.theta = theta
    game.omega = 0.0


class DefaultWaitFlagsTests(unittest.TestCase):
    def test_default_chart_marks_arrow_target_and_hold(self):
        objects = create_default_objects()
        targets = [obj for obj in objects if isinstance(obj, Target)]
        holds = [obj for obj in objects if isinstance(obj, HoldCircle)]
        self.assertFalse(targets[0].wait_mode)
        self.assertFalse(targets[1].wait_mode)
        self.assertTrue(targets[2].wait_mode)
        self.assertTrue(holds[0].wait_mode)


class WaitModeTargetTests(unittest.TestCase):
    def make_target(self) -> Target:
        return Target(
            time_s=1.0,
            x=0.0,
            y=-100.0,
            direction_deg=None,
            wait_mode=True,
        )

    def test_target_wait_pauses_until_touched(self):
        target = self.make_target()
        game = Game([target], failure_enabled=False)
        game.start_new_run()

        advance_for(game, 1.0)
        self.assertIs(game.waiting_object, target)
        self.assertFalse(target.judged)
        self.assertAlmostEqual(game.sim_time, 1.0, places=6)

        advance_for(game, 0.5)
        self.assertIs(game.waiting_object, target)
        self.assertFalse(target.judged)
        self.assertAlmostEqual(game.sim_time, 1.0, places=6)

        place_bob(game, target.x, target.y)
        game.advance(1.0 / 60.0)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(target.judged)
        self.assertAlmostEqual(game.sim_time, 1.0, places=6)
        self.assertGreater(target.score_ratio, 0.99)
        self.assertIs(game.state, GameState.PLAYING)

    def test_touch_threshold_is_r_squared_500(self):
        target = self.make_target()
        game = Game([target], failure_enabled=False)
        game.start_new_run()
        advance_for(game, 1.0)
        self.assertIs(game.waiting_object, target)

        # r² = 501：还没碰到
        distance = math.sqrt(TARGET_WAIT_TOUCH_RADIUS_SQ + 1.0)
        place_bob(game, target.x, target.y + distance)
        game.advance(1.0 / 60.0)
        self.assertIs(game.waiting_object, target)

        # r² = 499：碰到，判定并解除等待
        distance = math.sqrt(TARGET_WAIT_TOUCH_RADIUS_SQ - 1.0)
        place_bob(game, target.x, target.y + distance)
        game.advance(1.0 / 60.0)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(target.judged)

    def test_target_wait_inactive_when_mode_off(self):
        target = self.make_target()
        game = Game([target], failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()
        advance_for(game, 1.0)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(target.judged)

    def test_hot_toggle_off_releases_target_wait(self):
        target = self.make_target()
        game = Game([target], failure_enabled=False)
        game.start_new_run()
        advance_for(game, 1.0)
        self.assertIs(game.waiting_object, target)

        game.set_wait_mode(False)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(target.judged)

    def test_wait_mode_stays_off_across_reset(self):
        game = Game(failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()
        self.assertFalse(game.wait_mode_enabled)
        self.assertFalse(game.is_waiting)


class WaitModeHoldTests(unittest.TestCase):
    def make_hold(self) -> HoldCircle:
        return HoldCircle(
            start_time_s=1.0,
            x=80.0,
            y=-80.0,
            radius=55.0,
            entrance_duration_s=0.5,
            hold_duration_s=2.0,
            max_lifetime_s=5.0,
            wait_mode=True,
        )

    def test_hold_wait_triggers_at_active_start_until_entered(self):
        hold = self.make_hold()
        game = Game([hold], failure_enabled=False)
        game.start_new_run()

        advance_for(game, 1.4)
        self.assertFalse(hold.wait_triggered)
        self.assertIsNone(game.waiting_object)

        advance_for(game, 0.1)
        self.assertTrue(hold.wait_triggered)
        self.assertIs(game.waiting_object, hold)
        self.assertAlmostEqual(game.sim_time, 1.5, places=6)

        advance_for(game, 0.5)
        self.assertIs(game.waiting_object, hold)
        self.assertAlmostEqual(game.sim_time, 1.5, places=6)

        place_bob(game, hold.x, hold.y)
        game.advance(1.0 / 60.0)
        self.assertIsNone(game.waiting_object)
        self.assertAlmostEqual(game.sim_time, 1.5, places=6)

        game.advance(1.0 / 60.0)
        self.assertTrue(hold.entered)

    def test_hold_wait_skipped_when_bob_already_inside(self):
        hold = self.make_hold()
        hold.x = 0.0
        hold.y = -150.0
        game = Game([hold], failure_enabled=False)
        game.start_new_run()
        advance_for(game, 1.5)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(hold.wait_triggered)

    def test_hold_wait_inactive_when_mode_off(self):
        hold = self.make_hold()
        game = Game([hold], failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()
        advance_for(game, 1.5)
        self.assertIsNone(game.waiting_object)
        self.assertTrue(hold.wait_triggered)

    def test_hot_toggle_off_releases_hold_wait(self):
        hold = self.make_hold()
        game = Game([hold], failure_enabled=False)
        game.start_new_run()
        advance_for(game, 1.5)
        self.assertIs(game.waiting_object, hold)

        game.set_wait_mode(False)
        self.assertIsNone(game.waiting_object)
        self.assertAlmostEqual(game.sim_time, 1.5, places=6)


class SpinnerPauseTests(unittest.TestCase):
    def test_spinner_is_frozen_during_wait(self):
        target = Target(
            time_s=1.0,
            x=0.0,
            y=-100.0,
            wait_mode=True,
        )
        spinner = Spinner(
            start_time_s=0.5,
            x=0.0,
            y=-150.0,
            radius=80.0,
        )
        game = Game([target, spinner], failure_enabled=False)
        game.start_new_run()

        advance_for(game, 1.0)
        self.assertIs(game.waiting_object, target)
        self.assertTrue(spinner.active)

        advance_for(game, 5.0)
        self.assertIs(game.waiting_object, target)
        self.assertAlmostEqual(game.sim_time, 1.0, places=6)
        self.assertTrue(spinner.active)
        self.assertFalse(spinner.finished)


class FailureTests(unittest.TestCase):
    def test_low_target_score_enters_failing_then_failed(self):
        target = Target(time_s=1.0, x=0.0, y=-100.0)
        game = Game([target])
        game.start_new_run()
        advance_for(game, 1.0)

        self.assertIs(game.state, GameState.FAILING)
        self.assertIs(game.failed_object, target)
        self.assertTrue(target.judged)
        self.assertLess(target.score_ratio, FAILURE_SCORE_RATIO)
        self.assertAlmostEqual(game.failure_elapsed, 0.0, places=6)

        game.advance(1.0 / 60.0)
        self.assertAlmostEqual(game.sim_time, 1.0, places=6)
        self.assertIs(game.state, GameState.FAILING)

        game.update_failure(FAILURE_FLASH_DURATION - 0.01)
        self.assertIs(game.state, GameState.FAILING)
        game.update_failure(0.02)
        self.assertIs(game.state, GameState.FAILED)
        self.assertAlmostEqual(
            game.failure_elapsed,
            FAILURE_FLASH_DURATION,
            places=6,
        )

    def test_40_percent_exactly_does_not_fail(self):
        target = Target(
            time_s=1.0,
            x=0.0,
            y=-150.0 + math.sqrt(1500.0),
        )
        game = Game([target])
        game.start_new_run()
        advance_for(game, 1.0)

        self.assertTrue(target.judged)
        self.assertAlmostEqual(target.score_ratio, FAILURE_SCORE_RATIO, places=9)
        self.assertIs(game.state, GameState.PLAYING)
        self.assertIsNone(game.failed_object)

    def test_spinner_low_score_fails(self):
        spinner = Spinner(
            start_time_s=0.1,
            x=200.0,
            y=-150.0,
            radius=50.0,
            duration_s=1.0,
        )
        game = Game([spinner])
        game.start_new_run()
        advance_for(game, 1.3)

        self.assertIs(game.state, GameState.FAILING)
        self.assertIs(game.failed_object, spinner)
        self.assertAlmostEqual(spinner.score, 0.0)

    def test_hold_low_score_fails(self):
        hold = HoldCircle(
            start_time_s=0.5,
            x=200.0,
            y=-150.0,
            radius=50.0,
            entrance_duration_s=0.0,
            hold_duration_s=1.0,
            max_lifetime_s=1.0,
        )
        game = Game([hold])
        game.start_new_run()
        advance_for(game, 2.0)

        self.assertIs(game.state, GameState.FAILING)
        self.assertIs(game.failed_object, hold)
        self.assertAlmostEqual(hold.score, 0.0)

    def test_failure_stops_other_due_objects(self):
        first = Target(time_s=1.0, x=0.0, y=-100.0)
        second = Target(time_s=1.0, x=0.0, y=-100.0)
        game = Game([first, second])
        game.start_new_run()
        advance_for(game, 1.0)

        self.assertTrue(first.judged)
        self.assertFalse(second.judged)
        self.assertIs(game.state, GameState.FAILING)

    def test_failure_can_be_disabled_for_practice(self):
        target = Target(time_s=1.0, x=0.0, y=-100.0)
        game = Game([target], failure_enabled=False)
        game.start_new_run()
        advance_for(game, 1.0)

        self.assertTrue(target.judged)
        self.assertIs(game.state, GameState.PLAYING)
        self.assertIsNone(game.failed_object)

    def test_wait_target_release_can_still_fail(self):
        target = Target(
            time_s=1.0,
            x=0.0,
            y=-100.0,
            direction_deg=0.0,
            wait_mode=True,
        )
        game = Game([target])
        game.start_new_run()
        advance_for(game, 1.0)
        self.assertIs(game.waiting_object, target)

        place_bob(game, target.x, target.y)
        game.advance(1.0 / 60.0)

        self.assertIsNone(game.waiting_object)
        self.assertTrue(target.judged)
        self.assertIs(game.state, GameState.FAILING)
        self.assertIs(game.failed_object, target)


if __name__ == "__main__":
    unittest.main()
