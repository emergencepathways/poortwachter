"""Play-time mode, the day's own roster over its gate (90 minutes on weekdays, 45 on Saturday and Sunday):
finishing all of it puts the minutes planned over the gate into the reserve 1 for 1 (only what was on the roster
when the day began); once the gate's worth is done, the rest can be skipped to open Steam sooner (dropped, no
carryover, the day still complete, no reserve for it)."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402


class SkipBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import actions, play, pto, reserve
        self.play, self.reserve, self.pto, self.actions = play, reserve, pto, actions
        self.today = self.roster.today()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": "2026-01-01"})

    def make_roster(self, *minutes, exercise=False):
        """Today's roster as these study tasks (and the stretch timer if exercise), planned when the day began."""
        self.today = self.roster.today()
        self.roster.ensure_roster(self.today)
        c = self.db.connect()
        c.execute("DELETE FROM tasks WHERE day = ?", (self.today,))
        ids = [self.task(m, i) for i, m in enumerate(minutes)]
        if exercise:
            self.task(10, 99, category="exercise")
        c.execute("UPDATE rosters SET planned_min = ? WHERE day = ?", (sum(minutes), self.today))
        return ids

    def task(self, minutes, pos, category="listening", source="core"):
        from poortwachter import roster
        return roster._insert_task({"day": self.today, "name": f"Task {pos}", "category": category, "kind": "honor",
                                    "params": {}, "est_min": minutes, "source": source, "position": pos})

    def done(self, *ids):
        for i in ids:
            self.roster.complete(i, {})

    def play_state(self):
        return self.roster.lock_state(self.today)["play"]

    def over_plan_credit(self):
        return sum(r["minutes"] for r in self.db.connect().execute(
            "SELECT minutes FROM reserve_ledger WHERE kind = 'over_plan'"))


class OverPlanTests(SkipBase):
    def test_120_planned_and_all_done_gives_30(self):
        ids = self.make_roster(60, 30, 30)
        self.assertEqual(self.play_state()["over"], 30)
        self.done(*ids)
        self.assertEqual(self.play_state()["phase"], "play")
        self.assertEqual(self.over_plan_credit(), 30)
        self.play_state()
        self.assertEqual(self.over_plan_credit(), 30, "once")

    def test_tasks_added_on_the_day_dont_count_1_for_1(self):
        ids = self.make_roster(60, 40)        # 100 planned when the day began
        ids.append(self.task(30, 5, source="manual"))  # added during the day
        self.done(*ids)
        self.play_state()
        self.assertEqual(self.over_plan_credit(), 10)

    def test_90_or_less_gives_nothing(self):
        self.done(*self.make_roster(60, 30))
        self.play_state()
        self.assertEqual(self.over_plan_credit(), 0)

    def test_weekend_gate_is_45(self):
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))  # a Saturday
        ids = self.make_roster(30, 30)
        self.assertEqual(self.play_state()["gate"], 45)
        self.done(*ids)
        self.play_state()
        self.assertEqual(self.over_plan_credit(), 15)

    def test_only_in_play_time_mode(self):
        self.db.set_setting("playtime", {"on": False, "was": False, "from": ""})
        self.done(*self.make_roster(60, 60))
        self.roster.lock_state(self.today)
        self.assertEqual(self.over_plan_credit(), 0)


class SkipTests(SkipBase):
    def test_skip_once_90_minutes_are_done(self):
        a, b, c = self.make_roster(60, 30, 30)
        self.done(a)
        st = self.play_state()
        self.assertFalse(st["can_skip"])
        with self.assertRaises(self.play.PlayError):
            self.play.skip_rest()
        self.done(b)
        self.assertTrue(self.play_state()["can_skip"])
        st = self.play.skip_rest()
        self.assertTrue(st["unlocked"])
        self.assertEqual((st["play"]["phase"], st["reason"]), ("play", "complete"))
        t = self.roster.task(c)
        self.assertEqual((t["status"], t["counts"]), ("skipped", 0))
        self.assertTrue(self.pto._day_complete(self.today), "the day counts as complete")
        self.assertEqual(self.over_plan_credit(), 0, "no reserve for what was skipped")

    def test_skipped_tasks_dont_carry_over_and_cant_be_done(self):
        a, b, c = self.make_roster(60, 30, 30)
        self.done(a, b)
        self.play.skip_rest()
        with self.assertRaises(self.actions.ActionError):
            self.actions.submit_honor(c, "Toch gedaan", "")
        self.set_now(dt.datetime(2026, 11, 26, 10, 0))
        tomorrow = self.roster.today()
        self.roster.ensure_roster(tomorrow)
        carried = [t for t in self.roster.tasks_for(tomorrow) if t["carried_from"] == c]
        self.assertEqual(carried, [])
        self.assertTrue(self.roster.history(3)[1]["complete"])

    def test_weekend_skip_after_45(self):
        self.set_now(dt.datetime(2026, 11, 29, 10, 0))  # a Sunday
        a, b = self.make_roster(45, 30)
        self.done(a)
        self.assertTrue(self.play_state()["can_skip"])
        self.assertEqual(self.play.skip_rest()["play"]["seconds_left"], 7200, "the weekend's first 2 hours")

    def test_exercise_is_never_skipped(self):
        a, b = self.make_roster(90, 30, exercise=True)
        self.done(a)
        st = self.play.skip_rest()
        self.assertFalse(st["unlocked"], "the stretch timer is its own lock")
        ex = [t for t in self.roster.tasks_for(self.today) if t["category"] == "exercise"][0]
        self.assertEqual((ex["status"], ex["counts"]), ("todo", 1))

    def test_not_in_normal_mode_and_not_with_nothing_left(self):
        a, b = self.make_roster(90, 30)
        self.db.set_setting("playtime", {"on": False, "was": False, "from": ""})
        self.done(a)
        with self.assertRaises(self.play.PlayError):
            self.play.skip_rest()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": "2026-01-01"})
        self.done(b)
        with self.assertRaises(self.play.PlayError):
            self.play.skip_rest()


if __name__ == "__main__":
    unittest.main()
