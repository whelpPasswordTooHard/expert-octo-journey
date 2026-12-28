"""游戏对象、事件时间推进、转盘/保持圈接触和结算测试。"""

import math
import unittest

from game import (
    BOB_RADIUS,
    FINISH_DELAY,
    Game,
    GameState,
    HoldCircle,
    Spinner,
    Target,
    create_default_objects,
)
from physics import STAGE_HALF_WIDTH


class GameTests(unittest.TestCase):
    def test_default_objects_are_one_list_of_objects(self):
        objects = create_default_objects()
        self.assertEqual(len(objects), 5)
        targets = [obj for obj in objects if isinstance(obj, Target)]
        spinners = [obj for obj in objects if isinstance(obj, Spinner)]
        holds = [obj for obj in objects if isinstance(obj, HoldCircle)]
        self.assertEqual(len(targets), 3)
        self.assertEqual(len(spinners), 1)
        self.assertEqual(len(holds), 1)
        self.assertEqual(
            [(t.time_s, t.x, t.y, t.direction_deg) for t in targets],
            [
                (5.0, -50.0, -100.0, None),
                (6.0, 0.0, -100.0, None),
                (7.0, 50.0, -100.0, 90.0),
            ],
        )
        self.assertEqual(
            (spinners[0].start_time_s, spinners[0].x, spinners[0].y,
             spinners[0].radius),
            (8.0, 0.0, -88.0, 80.0),
        )
        self.assertEqual(
            (holds[0].start_time_s, holds[0].x, holds[0].y, holds[0].radius),
            (13.0, 80.0, -80.0, 55.0),
        )
        self.assertAlmostEqual(Game().max_score, 3.0 + 6.0 + 2.0)

    def test_game_uses_the_same_object_list(self):
        objects = create_default_objects()
        game = Game(objects)
        self.assertIs(game.objects[0], objects[0])
        self.assertIs(game.objects[-1], objects[-1])

    def test_event_is_judged_exactly_at_target_time(self):
        target = Target(time_s=5.0, x=0.0, y=-100.0, direction_deg=None)
        game = Game([target], failure_enabled=False)
        game.start_new_run()

        for _ in range(299):
            game.advance(1.0 / 60.0)
        self.assertEqual(game.judged_count, 0)
        self.assertFalse(target.judged)

        game.advance(1.0 / 60.0)
        self.assertEqual(game.judged_count, 1)
        self.assertTrue(target.judged)
        self.assertAlmostEqual(game.sim_time, 5.0, places=6)
        self.assertGreaterEqual(target.score, 0.0)
        self.assertLessEqual(target.score, target.max_score)

    def test_spinner_starts_and_ends_at_its_time(self):
        spinner = Spinner(start_time_s=8.0, x=0.0, y=-88.0, radius=80.0)
        game = Game([spinner], failure_enabled=False)
        game.start_new_run()

        for _ in range(int(8.0 * 60) - 1):
            game.advance(1.0 / 60.0)
        self.assertFalse(spinner.started)

        game.advance(1.0 / 60.0)
        self.assertTrue(spinner.started)
        self.assertTrue(spinner.active)

        for _ in range(int(5.0 * 60) + 3):
            game.advance(1.0 / 60.0)
        self.assertTrue(spinner.finished)
        self.assertFalse(spinner.active)

    def test_finishes_after_all_objects_and_delay(self):
        game = Game(create_default_objects(), failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()

        # 不操作时：转盘在 13 秒到期；保持圈在 17.5 秒超时；再过 1 秒结算。
        for _ in range(int(17.4 * 60)):
            game.advance(1.0 / 60.0)
        self.assertEqual(game.state, GameState.PLAYING)
        self.assertEqual(game.judged_count, 3)
        self.assertTrue(game.spinners[0].finished)
        self.assertFalse(game.holds[0].finished)

        for _ in range(int(2.0 * 60)):
            game.advance(1.0 / 60.0)
        self.assertTrue(game.holds[0].finished)
        self.assertEqual(game.state, GameState.FINISHED)

    def test_reset_reuses_objects_and_clears_state(self):
        objects = create_default_objects()
        game = Game(objects, failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()
        for _ in range(int(20.0 * 60)):
            game.advance(1.0 / 60.0)
        self.assertEqual(game.state, GameState.FINISHED)
        self.assertGreater(game.score, 0.0)
        self.assertTrue(all(obj.resolved for obj in objects))

        game.reset()
        self.assertEqual(game.state, GameState.READY)
        self.assertEqual(game.score, 0.0)
        self.assertEqual(game.judged_count, 0)
        self.assertTrue(all(not obj.resolved for obj in objects))
        self.assertIs(game.objects[0], objects[0])

    def test_input_mouse_x_is_clamped_to_stage(self):
        game = Game()
        game.set_inputs(9999.0, False, False, False)
        self.assertAlmostEqual(game.mouse_x, STAGE_HALF_WIDTH)
        game.set_inputs(-9999.0, False, False, False)
        self.assertAlmostEqual(game.mouse_x, -STAGE_HALF_WIDTH)

    def test_free_run_finishes_without_errors(self):
        game = Game(failure_enabled=False)
        game.set_wait_mode(False)
        game.start_new_run()
        for _ in range(int(20.0 * 60)):
            game.advance(1.0 / 60.0)
        self.assertEqual(game.state, GameState.FINISHED)
        self.assertEqual(game.judged_count, 3)
        self.assertTrue(game.spinners[0].finished)
        self.assertTrue(game.holds[0].finished)
        self.assertLessEqual(game.score, game.max_score + 1e-9)


class SpinnerTests(unittest.TestCase):
    def make_spinner(self) -> Spinner:
        return Spinner(start_time_s=0.0, x=0.0, y=0.0, radius=80.0)

    def test_radial_slide_does_not_rotate(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 50.0, 0.0)
        spinner.update_contact(90.0, 0.0)
        self.assertAlmostEqual(spinner.total_rotation_deg, 0.0)

    def test_rotation_and_relative_angle(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 50.0, 0.0)
        spinner.update_contact(50.0, 0.0)
        spinner.update_contact(0.0, 50.0)
        self.assertAlmostEqual(spinner.orientation_deg, 90.0)
        self.assertAlmostEqual(spinner.total_rotation_deg, 90.0)
        self.assertAlmostEqual(spinner.turns, 0.25)

        spinner.update_contact(0.0, 90.0)
        self.assertAlmostEqual(spinner.orientation_deg, 90.0)
        self.assertAlmostEqual(spinner.total_rotation_deg, 90.0)

    def test_reverse_direction_uses_absolute_rotation(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 50.0, 0.0)
        spinner.update_contact(50.0, 0.0)
        spinner.update_contact(0.0, 50.0)
        spinner.update_contact(50.0, 0.0)
        self.assertAlmostEqual(spinner.orientation_deg, 0.0)
        self.assertAlmostEqual(spinner.total_rotation_deg, 180.0)
        self.assertAlmostEqual(spinner.turns, 0.5)

    def test_three_turns_give_six_points(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 50.0, 0.0)
        spinner.update_contact(50.0, 0.0)
        for i in range(1, 13):
            angle = math.radians(i * 90.0)
            spinner.update_contact(50.0 * math.cos(angle), 50.0 * math.sin(angle))
        self.assertAlmostEqual(spinner.turns, 3.0, places=6)
        self.assertTrue(spinner.resolve_if_done(0.1))
        self.assertTrue(spinner.finished)
        self.assertAlmostEqual(spinner.score, 6.0)

    def test_duration_gives_partial_score(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 50.0, 0.0)
        spinner.update_contact(50.0, 0.0)
        spinner.update_contact(0.0, 50.0)
        self.assertFalse(spinner.resolve_if_done(spinner.duration_s - 0.01))
        self.assertTrue(spinner.resolve_if_done(spinner.duration_s))
        self.assertTrue(spinner.finished)
        self.assertAlmostEqual(spinner.score, 0.5)

    def test_contact_radius_includes_bob_radius(self):
        spinner = self.make_spinner()
        spinner.start(0.0, spinner.radius + BOB_RADIUS, 0.0)
        self.assertTrue(spinner.contact)

        spinner = self.make_spinner()
        spinner.start(0.0, spinner.radius + BOB_RADIUS + 0.1, 0.0)
        self.assertFalse(spinner.contact)

    def test_outside_contact_does_not_rotate(self):
        spinner = self.make_spinner()
        spinner.start(0.0, 200.0, 0.0)
        spinner.update_contact(0.0, 200.0)
        self.assertEqual(spinner.total_rotation_deg, 0.0)
        self.assertFalse(spinner.contact)

    def test_max_score_follows_max_turns(self):
        spinner = Spinner(
            start_time_s=0.0,
            x=0.0,
            y=0.0,
            max_turns=1.5,
        )
        self.assertAlmostEqual(spinner.max_score, 3.0)
        spinner = Spinner(
            start_time_s=0.0,
            x=0.0,
            y=0.0,
            max_turns=5.0,
        )
        self.assertAlmostEqual(spinner.max_score, 6.0)


class HoldCircleTests(unittest.TestCase):
    def make_hold(self) -> HoldCircle:
        return HoldCircle(
            start_time_s=0.0,
            x=0.0,
            y=0.0,
            radius=50.0,
            entrance_duration_s=0.0,
            hold_duration_s=2.0,
            max_lifetime_s=5.0,
        )

    def test_entry_time_uses_linear_distance_interpolation(self):
        hold = self.make_hold()
        hold.update((100.0, 0.0), (0.0, 0.0), 0.0, 1.0)
        self.assertTrue(hold.entered)
        self.assertAlmostEqual(hold.entry_time_s, 0.5)
        self.assertFalse(hold.finished)

    def test_hold_success_gives_two_points(self):
        hold = self.make_hold()
        hold.update((100.0, 0.0), (0.0, 0.0), 0.0, 1.0)
        self.assertTrue(hold.update((0.0, 0.0), (0.0, 0.0), 1.0, 3.0))
        self.assertTrue(hold.finished)
        self.assertAlmostEqual(hold.finished_at, 2.5)
        self.assertAlmostEqual(hold.inside_time_s, 2.0)
        self.assertAlmostEqual(hold.score, 2.0)

    def test_early_exit_scores_by_inside_time(self):
        hold = self.make_hold()
        hold.update((100.0, 0.0), (0.0, 0.0), 0.0, 1.0)
        self.assertTrue(hold.update((0.0, 0.0), (100.0, 0.0), 1.0, 2.0))
        self.assertTrue(hold.finished)
        self.assertAlmostEqual(hold.entry_time_s, 0.5)
        self.assertAlmostEqual(hold.exit_time_s, 1.5)
        self.assertAlmostEqual(hold.inside_time_s, 1.0)
        self.assertAlmostEqual(hold.score, 1.0)

    def test_timeout_gives_partial_score(self):
        hold = HoldCircle(
            start_time_s=0.0,
            x=0.0,
            y=0.0,
            radius=50.0,
            entrance_duration_s=0.0,
            hold_duration_s=2.0,
            max_lifetime_s=2.0,
        )
        hold.update((100.0, 0.0), (0.0, 0.0), 0.0, 1.0)
        self.assertTrue(hold.update((0.0, 0.0), (0.0, 0.0), 1.0, 4.0))
        self.assertTrue(hold.finished)
        self.assertAlmostEqual(hold.finished_at, 2.0)
        self.assertAlmostEqual(hold.inside_time_s, 1.5)
        self.assertAlmostEqual(hold.score, 1.5)

    def test_no_entry_times_out_with_zero(self):
        hold = self.make_hold()
        self.assertTrue(hold.update((100.0, 0.0), (100.0, 0.0), 0.0, 6.0))
        self.assertTrue(hold.finished)
        self.assertAlmostEqual(hold.score, 0.0)


if __name__ == "__main__":
    unittest.main()
