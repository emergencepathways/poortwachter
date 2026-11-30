"""Garmin activity: the daily task, the weekly goal and its lock, the pace, and play-time rewards. Garmin is faked here
(the same token exchange and the same fields as the Personal API)."""

import datetime as dt
import importlib
import json
import os
import sys
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402

TOKEN = "h." + "eyJleHAiOiA0MTAyNDQ0ODAwfQ" + ".s"  # {"exp": 4102444800}


class FakeGarmin:
    def __init__(self):
        self.activities = []
        self.calls = []
        self.down = False

    def add(self, when, minutes, km=0.0, kind="running", aid=None):
        self.activities.append({
            "activityId": aid or len(self.activities) + 1, "startTimeLocal": when,
            "activityType": {"typeKey": kind, "parentTypeId": 1},
            "duration": minutes * 60.0, "distance": km * 1000.0,
            "moderateIntensityMinutes": minutes, "vigorousIntensityMinutes": 0})

    def __call__(self, method, path, params=None, auth=None, timeout=20):
        from poortwachter import fitness
        self.calls.append((method, path, auth))
        if self.down:
            raise fitness.FitnessError("Couldn't reach Garmin: test")
        if path == fitness.TOKEN_PATH:
            assert method == "POST" and auth == "ApiKey test-key"
            return TOKEN.encode()
        assert auth == f"Bearer {TOKEN}"
        if path == fitness.ACTIVITIES_PATH:
            lo, hi = params["startDate"], params["endDate"]
            out = [a for a in self.activities if lo <= a["startTimeLocal"][:10] <= hi]
            return json.dumps(out[params["start"]:params["start"] + params["limit"]]).encode()
        if path == fitness.SUMMARIES_PATH:
            return json.dumps({"data": []}).encode()
        raise AssertionError(path)


class FitBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import fitness, play
        importlib.reload(fitness)
        importlib.reload(play)
        self.fit, self.play = fitness, play
        self.g = FakeGarmin()
        fitness._http = self.g
        self.db.set_setting("garmin_api_key", "test-key")
        self.today = self.roster.today()  # Wednesday 2026-11-25

    def task(self, **params):
        c = self.db.connect()
        cur = c.execute("INSERT INTO activities (name, category, kind, params, est_min, weight, in_pool, description,"
                        " created_at) VALUES ('Run', 'other', 'garmin', ?, 30, 1, 0, '', 0)", (json.dumps(params),))
        self.roster.ensure_roster(self.today)
        return self.roster.add_task(self.today, cur.lastrowid, bonus=True)


class SyncTests(FitBase):
    def test_token_then_activities_by_study_day(self):
        self.g.add("2026-11-25 07:00:00", 30, 5)
        self.g.add("2026-11-26 01:30:00", 20)  # before the 02:00 reset: still Wednesday's study day
        self.fit.sync("2026-11-25", "2026-11-25")
        self.assertEqual(self.g.calls[0][1], self.fit.TOKEN_PATH)
        self.assertEqual([a["minutes"] for a in self.fit.activities("2026-11-25")], [30.0, 20.0])
        self.assertEqual(self.fit.day_minutes("2026-11-25"), 50)
        self.fit.sync("2026-11-25", "2026-11-25")
        self.assertEqual(sum(1 for c in self.g.calls if c[1] == self.fit.TOKEN_PATH), 1, "the token is reused")

    def test_only_these_fields_are_kept(self):
        self.g.add("2026-11-25 07:00:00", 30, 5)
        self.g.activities[0].update(averageHR=150, startLatitude=52.0, ownerFullName="X")
        self.fit.sync("2026-11-25", "2026-11-25")
        cols = {r["name"] for r in self.db.connect().execute("PRAGMA table_info(fitness_activities)")}
        self.assertFalse(cols & {"averageHR", "hr", "latitude", "owner"})


class TaskTests(FitBase):
    def test_minutes_or_km_and_the_activity_type(self):
        tid = self.task(minutes=30, km=5, activity_type="running")
        self.g.add("2026-11-25 07:00:00", 20, 2, kind="cycling")
        self.assertFalse(self.actions.check(tid)["ok"], "cycling isn't running")
        self.g.add("2026-11-25 08:00:00", 20, 4.2, kind="treadmill_running")
        res = self.actions.check(tid)
        self.assertFalse(res["ok"])
        self.assertIn("20/30 min", res["message"])
        self.g.add("2026-11-25 18:00:00", 8, 1, kind="trail_running")
        self.assertTrue(self.actions.check(tid)["ok"], "5.2 km of running (treadmill + trail) reaches 5 km")

    def test_single_activity(self):
        tid = self.task(minutes=30, single=True)
        self.g.add("2026-11-25 07:00:00", 20, kind="walking")
        self.g.add("2026-11-25 12:00:00", 20, kind="walking")
        self.assertFalse(self.actions.check(tid)["ok"], "two of 20 isn't one of 30")
        self.g.add("2026-11-25 17:00:00", 31, kind="walking")
        self.assertTrue(self.actions.check(tid)["ok"])

    def test_garmin_unreachable_says_so(self):
        tid = self.task(minutes=10)
        self.g.down = True
        res = self.actions.check(tid)
        self.assertFalse(res["ok"])
        self.assertIn("Couldn't reach Garmin", res["message"])

    def test_in_a_play_round_only_new_activities_count(self):
        self.g.add("2026-11-25 07:00:00", 45)
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})
        self.roster.ensure_roster(self.today)
        for t in self.roster.tasks_for(self.today):
            if t["counts"]:
                self.roster.complete(t["id"], {})
        self.roster.lock_state(self.today)
        for _ in range(360):
            self.play.use(self.today, 0, 10)
        self.roster.lock_state(self.today)
        act = self.db.connect().execute(
            "INSERT INTO activities (name, category, kind, params, est_min, weight, in_pool, description, created_at)"
            " VALUES ('Run', 'other', 'garmin', '{\"minutes\": 30}', 30, 1, 0, '', 0)").lastrowid
        self.db.connect().execute("DELETE FROM tasks WHERE round = 1 AND kind = 'garmin'")
        self.play.add(act)
        t = next(x for x in self.play.round_tasks(self.today, 1) if x["kind"] == "garmin")
        self.assertFalse(self.actions.check(t["id"])["ok"], "this morning's 45 minutes paid for the first hour")
        self.g.add("2026-11-25 15:00:00", 31)
        self.assertTrue(self.actions.check(t["id"])["ok"])


class WeekTests(FitBase):
    """Week of 16-22 November ended; today is Wednesday 25 November."""

    def goal(self, minutes=150, since="2026-11-16", metric="activities"):
        g = {"on": True, "minutes": minutes, "metric": metric, "lock": True}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": since})

    def last_week(self, *minutes):
        for i, m in enumerate(minutes):
            if m:
                self.g.add(f"2026-11-{16 + i:02d} 18:00:00", m)

    def test_a_missed_week_locks_until_made_up(self):
        self.goal()
        self.last_week(30, 30, 0, 20, 20, 0, 0)  # 100 of 150
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertEqual(st["fitness"]["left"], 50)
        self.roster.ensure_roster(self.today)
        for t in self.roster.tasks_for(self.today):
            if t["counts"]:
                self.roster.complete(t["id"], {})
        self.assertFalse(self.roster.lock_state(self.today)["unlocked"], "even with the roster done")
        self.g.add("2026-11-24 18:00:00", 30)
        self.fit.sync("2026-11-16", self.today)
        self.assertEqual(self.roster.lock_state(self.today)["fitness"]["left"], 20)
        self.g.add("2026-11-25 08:00:00", 30)
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertIsNone(st["fitness"])
        self.assertTrue(st["unlocked"])
        self.assertEqual(self.fit.week_view(self.today)["total"], 10, "the 50 that made up last week don't count")

    def test_a_week_that_made_it_doesnt_lock(self):
        self.goal()
        self.last_week(30, 30, 30, 30, 30, 0, 0)
        self.fit.sync("2026-11-16", self.today)
        self.assertIsNone(self.roster.lock_state(self.today)["fitness"])

    def test_an_unchecked_week_locks_with_a_clear_message(self):
        self.goal()
        st = self.roster.lock_state(self.today)
        self.assertEqual(st["fitness"]["reason"], "unknown")
        self.assertFalse(st["unlocked"])

    def test_the_emergency_key_still_opens_the_day(self):
        self.goal()
        self.db.connect().execute("INSERT INTO unlocks (day, reason, ts) VALUES (?, 'test', 0)", (self.today,))
        st = self.roster.lock_state(self.today)
        self.assertIsNone(st["fitness"])
        self.assertTrue(st["unlocked"])

    def test_a_new_goal_starts_next_monday(self):
        self.fit.set_goal({"on": True, "minutes": 150})
        self.assertFalse(self.fit.goal_for("2026-11-23")["on"], "not this week")
        self.assertTrue(self.fit.goal_for("2026-11-30")["on"])
        self.assertIsNone(self.roster.lock_state(self.today)["fitness"])
        self.goal()
        self.fit.set_goal({"on": False})
        self.assertTrue(self.fit.goal_for("2026-11-23")["on"], "switching off can't weaken this week")

    def test_pace_and_minutes_a_day_with_one_rest_day(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)  # Monday 30, Tuesday rest
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["total"], v["remaining"]), (30, 120))
        self.assertTrue(v["rest_taken"])
        self.assertEqual((v["active_days_left"], v["need_per_day"]), (5, 24))
        self.assertTrue(v["behind"], "30 by Wednesday is behind the pace of 50")
        self.assertIn("behind the pace of 50", self.fit.pace_warning(self.today))

    def test_without_a_rest_day_yet_one_is_assumed(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)
        self.g.add("2026-11-24 18:00:00", 30)
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["remaining"], v["active_days_left"], v["need_per_day"]), (90, 4, 23))
        self.assertFalse(v["behind"])

    def test_intensity_minutes_count_vigorous_double(self):
        self.db.connect().execute("INSERT INTO fitness_days (day, moderate, vigorous) VALUES ('2026-11-24', 20, 10)")
        self.assertEqual(self.fit.day_minutes("2026-11-24", "intensity"), 40)


class RewardTests(FitBase):
    def setUp(self):
        super().setUp()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})
        self.db.set_setting("fitness_rewards", {"current": {"on": True, "ratio": 0.5, "cap": 20}})
        self.roster.ensure_roster(self.today)
        for t in self.roster.tasks_for(self.today):
            if t["counts"]:
                self.roster.complete(t["id"], {})

    def test_activity_extends_the_hour_up_to_the_cap(self):
        self.g.add("2026-11-25 07:00:00", 60)  # 60 min × 0.5 = 30, capped at 20
        self.fit.sync(self.today, self.today)
        st = self.roster.lock_state(self.today)
        self.assertEqual(st["play"]["seconds_left"], 3600 + 20 * 60)
        alerts = []
        for _ in range(360):
            alerts += self.play.use(self.today, 0, 10)["alerts"]
        st = self.roster.lock_state(self.today)
        self.assertTrue(st["unlocked"], "the bonus keeps it open after the hour")
        self.assertEqual(st["play"]["seconds_left"], 1200)
        self.assertEqual(alerts, [30], "warnings count the bonus: 30 minutes left came during the hour")
        ended = False
        for _ in range(120):
            r = self.play.use(self.today, 0, 10)
            alerts += r["alerts"]
            ended = ended or r["ended"]
        self.assertTrue(ended)
        self.assertEqual(alerts, [30, 15, 5])
        self.assertFalse(self.roster.lock_state(self.today)["unlocked"])

    def test_changes_start_tomorrow(self):
        self.fit.set_rewards({"on": True, "ratio": 2, "cap": 240})
        self.assertEqual(self.fit.rewards_setting(self.today)["cap"], 20)
        self.assertEqual(self.fit.rewards_setting(self.roster.tomorrow())["cap"], 240)


if __name__ == "__main__":
    unittest.main()
