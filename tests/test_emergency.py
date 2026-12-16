"""The emergency key (sudo poortwachter noodsleutel) opens Steam for the rest of the day, also after the roster was
done and its hour of play used up (the bug of 2026-12-13: the key was ignored once the day was complete). On a
completed day it costs nothing: no free day is spent and the day stays complete."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_play import PlayBase  # noqa: E402


class EmergencyAfterPlayTests(PlayBase):
    def key(self):
        self.db.connect().execute("INSERT OR REPLACE INTO unlocks (day, reason, ts) VALUES (?, ?, ?)",
                                  (self.today, "test", time.time()))

    def test_after_the_hour_is_used_up(self):
        self.finish_roster()
        self.assertTrue(self.lock()["unlocked"])
        self.use_hour(0)
        st = self.lock()
        self.assertFalse(st["unlocked"])
        self.assertEqual((st["reason"], st["play"]["phase"], st["play"]["round"]), ("complete", "study", 1))
        self.key()
        st = self.lock()
        self.assertTrue(st["unlocked"], "the emergency key opens the rest of the day")
        self.assertEqual(st["play"]["phase"], "bypass")

    def test_before_the_roster_is_done_as_before(self):
        self.roster.ensure_roster(self.today)
        self.assertFalse(self.lock()["unlocked"])
        self.key()
        self.assertTrue(self.lock()["unlocked"])


class VacationWeekTests(PlayBase):
    def test_a_week_wholly_on_vacation_is_never_unknown(self):
        """A week inside a vacation owes nothing, so it needn't be checked with Garmin before Steam opens."""
        from poortwachter import fitness
        g = {"on": True, "minutes": 150, "days": 3, "metric": "activities", "lock": True, "long_cap": 90}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": "2026-11-09",
                                             "v": 2})
        self.db.set_setting("vacations", [{"start": "2026-11-16", "end": "2026-11-22"}])
        self.db.set_setting("garmin_api_key", "k")
        for d in ("2026-11-09", "2026-11-15"):  # the week before: checked, kept
            self.db.connect().execute("INSERT OR REPLACE INTO fitness_sync (day, synced_at) VALUES (?, ?)",
                                      (d, self.roster.day_start_ts("2026-11-16") + 60))
        self.db.connect().execute(
            "INSERT INTO fitness_activities (id, day, start_local, type_key, parent_id, minutes, km, moderate, "
            "vigorous, fetched_at) VALUES (1, '2026-11-10', '2026-11-10 09:00:00', 'running', 1, 150, 5, 150, 0, 0)")
        self.db.connect().execute(
            "INSERT INTO fitness_activities (id, day, start_local, type_key, parent_id, minutes, km, moderate, "
            "vigorous, fetched_at) VALUES (2, '2026-11-11', '2026-11-11 09:00:00', 'running', 1, 50, 5, 50, 0, 0)")
        led = fitness.ledger(self.today)
        self.assertIsNone(led["unknown"], "Nov 16-22 never synced, but it's all vacation")


if __name__ == "__main__":
    unittest.main()
