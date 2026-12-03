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

    def test_exercise_is_never_part_of_a_study_round(self):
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
            " VALUES ('Run', 'exercise', 'garmin', '{\"minutes\": 30}', 30, 1, 1, '', 0)").lastrowid
        self.assertFalse(any(t["kind"] == "garmin" for t in self.play.round_tasks(self.today, 1)))
        with self.assertRaises(self.play.PlayError):
            self.play.add(act)


class SeparateLockTests(FitBase):
    """Exercise is a second lock on Steam, not a second key: never part of the study time."""

    def run_activity(self, core=True):
        c = self.db.connect()
        aid = c.execute("INSERT INTO activities (name, category, kind, params, est_min, weight, in_pool, description,"
                        " created_at) VALUES ('Run', 'exercise', 'garmin', '{\"minutes\": 30}', 45, 5, 1, '', 0)"
                        ).lastrowid
        if core:
            sched = self.db.get_setting("schedule")
            for wd in sched:
                sched[wd]["core"] = sched[wd]["core"] + [aid]
            self.db.set_setting("schedule", sched)
        return aid

    def test_a_planned_run_doesnt_take_study_time(self):
        aid = self.run_activity()
        day = self.roster.tomorrow()
        tasks = self.roster.generate_tasks(day)
        study = sum(t["est_min"] for t in tasks if t["kind"] != "garmin" and t.get("counts", 1))
        budget = self.db.get_setting("schedule")[str(dt.date.fromisoformat(day).weekday())]["budget"]
        self.assertTrue(any(t["activity_id"] == aid for t in tasks))
        self.assertGreaterEqual(study, budget - 10, "the study time is still filled")

    def test_never_drawn_at_random_as_study(self):
        aid = self.run_activity(core=False)
        for _ in range(20):
            self.assertFalse(any(t["activity_id"] == aid for t in self.roster.generate_tasks(self.roster.tomorrow())))

    def test_both_locks_must_open(self):
        aid = self.run_activity(core=False)
        self.roster.ensure_roster(self.today)
        tid = self.roster.add_task(self.today, aid)
        for t in self.roster.tasks_for(self.today):
            if t["counts"] and t["category"] != "exercise":
                self.roster.complete(t["id"], {})
        st = self.roster.lock_state(self.today)
        self.assertTrue(st["study_done"])
        self.assertEqual(st["exercise"], {"total": 2, "done": 0}, "the run and the daily stretching")
        stretch = next(t for t in self.roster.tasks_for(self.today) if t["name"] == "Rekken — 10 minuten")
        self.roster.complete(stretch["id"], {})
        self.assertFalse(st["unlocked"], "study alone doesn't open Steam")
        self.g.add("2026-11-25 07:00:00", 31)
        self.assertTrue(self.actions.check(tid)["ok"])
        self.assertTrue(self.roster.lock_state(self.today)["unlocked"])

    def test_a_missed_run_isnt_carried_over(self):
        aid = self.run_activity(core=False)
        self.roster.ensure_roster(self.today)
        self.roster.add_task(self.today, aid)
        self.set_now(self.now + dt.timedelta(days=1))
        tomorrow = self.roster.today()
        self.roster.ensure_roster(tomorrow)
        self.assertFalse([t for t in self.roster.tasks_for(tomorrow) if t["carried_from"] and t["kind"] == "garmin"])


class StretchTests(FitBase):
    """A daily 10-minute stretch: a timer on every day, exercise (its own lock), with follow-along videos."""

    def stretch(self):
        return next(a for a in self.roster.activities() if a["name"] == "Rekken — 10 minuten")

    def test_on_every_day_of_the_plan(self):
        a = self.stretch()
        self.assertEqual((a["kind"], a["category"], a["params"]["minutes"]), ("timer", "exercise", 10))
        sched = self.db.get_setting("schedule")
        self.assertTrue(all(a["id"] in sched[str(wd)]["core"] for wd in range(7)))

    def test_outside_the_study_time_and_the_activity_minutes(self):
        from poortwachter import server
        day = self.roster.tomorrow()
        self.roster.ensure_roster(day)
        v = server.day_view(day)
        self.assertTrue(any(t["name"] == "Rekken — 10 minuten" for t in v["tasks"]))
        study = sum(t["est_min"] for t in v["tasks"] if t["counts"] and t["category"] != "exercise")
        self.assertEqual(v["planned_minutes"], study, "not part of the study time")
        self.assertEqual(self.fit.day_minutes(day), 0, "not Garmin activity minutes")

    def test_videos_come_with_it(self):
        vids = self.stretch()["params"]["videos"]
        self.assertGreaterEqual(len(vids), 4)
        self.assertTrue(all(v["url"].startswith("https://") for v in vids))
        self.assertIn("https://youtu.be/a-sZbOfau6c", [v["url"] for v in vids])

    def test_deleting_it_keeps_it_deleted(self):
        c = self.db.connect()
        c.execute("DELETE FROM activities WHERE name = 'Rekken — 10 minuten'")
        self.db._migrate(c)
        self.assertFalse(any(a["name"] == "Rekken — 10 minuten" for a in self.roster.activities()))

    def test_video_links_are_cleaned(self):
        from poortwachter import server
        out = server._clean_activity({"name": "Stretch", "category": "exercise", "kind": "timer", "params": {
            "minutes": 10, "videos": [{"title": "ok", "url": "https://youtu.be/x"},
                                      {"title": "bad", "url": "javascript:alert(1)"}]}})
        self.assertEqual([v["title"] for v in json.loads(out[3])["videos"]], ["ok"])


class WeekTests(FitBase):
    """Week of 16-22 November ended; today is Wednesday 25 November."""

    def goal(self, minutes=150, since="2026-11-16", metric="activities"):
        g = {"on": True, "minutes": minutes, "metric": metric, "lock": True}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": since})

    def last_week(self, *minutes):
        for i, m in enumerate(minutes):
            if m:
                self.g.add(f"2026-11-{16 + i:02d} 18:00:00", m)

    def test_a_missed_week_starts_over(self):
        self.goal()  # 150 over 3 days: at most 50 a day
        self.last_week(30, 30, 0, 20, 20, 0, 0)  # 100 of 150
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertEqual((st["fitness"]["owed"], st["fitness"]["left"]), (150, 150), "the whole goal, not the 50 short")
        self.roster.ensure_roster(self.today)
        for t in self.roster.tasks_for(self.today):
            if t["counts"] and t["kind"] != "garmin":
                self.roster.complete(t["id"], {})
        self.assertFalse(self.roster.lock_state(self.today)["unlocked"], "whatever the study")
        self.g.add("2026-11-23 18:00:00", 60)  # Monday: 50 make up, 10 count for this week
        self.g.add("2026-11-24 18:00:00", 50)
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertEqual((st["fitness"]["left"], st["fitness"]["days_more"]), (50, 1))
        self.g.add("2026-11-25 08:00:00", 50)
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertIsNone(st["fitness"])
        self.assertTrue(st["unlocked"])
        self.assertEqual(self.fit.week_view(self.today)["total"], 10, "the 150 that made up last week don't count")

    def test_making_up_takes_the_target_days(self):
        self.goal()
        self.last_week(140)
        self.g.add("2026-11-25 08:00:00", 200)  # one huge Wednesday
        self.fit.sync("2026-11-16", self.today)
        st = self.roster.lock_state(self.today)
        self.assertEqual((st["fitness"]["left"], st["fitness"]["today_room"], st["fitness"]["days_more"]), (100, 0, 2))
        self.assertIn("at least 2 more workout days", st["fitness"]["message"])

    def test_missed_weeks_dont_pile_up(self):
        self.goal(since="2026-11-09")
        self.fit.sync("2026-11-09", self.today)
        self.assertEqual(self.roster.lock_state(self.today)["fitness"]["owed"], 150, "two missed weeks: still 150")

    def test_a_missed_week_adds_two_15_minute_study_tasks_once(self):
        self.goal()
        self.fit.sync("2026-11-16", self.today)
        self.roster.lock_state(self.today)
        self.roster.lock_state(self.today)
        extra = [t for t in self.roster.tasks_for(self.today) if t["name"].startswith("Extra")]
        self.assertEqual(len(extra), 2)
        self.assertTrue(all(t["counts"] == 1 and t["kind"] != "garmin" and 8 <= t["est_min"] <= 25 for t in extra))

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
        self.assertIn("Behind the pace (50 by today)", self.fit.pace_warning(self.today))

    def test_without_a_rest_day_yet_one_is_assumed(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)
        self.g.add("2026-11-24 18:00:00", 30)
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["remaining"], v["active_days_left"], v["need_per_day"]), (90, 4, 23))
        self.assertFalse(v["behind"])

    def test_at_most_the_daily_cap_counts_per_day(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 150)  # all of it on Monday
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["total"], v["remaining"]), (50, 100), "150 over 3 days: only 50 of Monday's 150 count")

    def test_at_least_two_workout_days(self):
        self.assertEqual(self.fit._clean_goal({"minutes": 150, "days": 1})["days"], 2)
        self.assertEqual(self.fit._clean_goal({"minutes": 150, "days": 1})["daily_cap"], 75)
        self.assertEqual(self.fit._clean_goal({"minutes": 150, "days": 9})["daily_cap"], 22)
        self.assertEqual(self.fit._clean_goal({"minutes": 150})["days"], 3, "three by default")

    def test_the_reminder_counts_the_rest_day(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)  # Monday; Tuesday rest
        self.fit.sync("2026-11-23", self.today)
        title, body = self.fit.reminder(self.today)
        self.assertIn("≈ 24 min a day for the 5 workout days left.", body)
        self.assertIn("Rest day taken (Tuesday)", body)
        self.assertIn("At most 50 minutes count per day (150 over 3 workout days)", body)

    # Her example: Wednesday, Monday was the rest day, 88 minutes done including today's workout.
    def her_week(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-24 18:00:00", 48)  # Tuesday (Monday: rest)
        self.g.add("2026-11-25 08:00:00", 40)  # Wednesday, today: done and synced
        self.fit.sync("2026-11-23", self.today)
        return self.fit.week_view(self.today)

    def test_once_today_has_synced_only_the_days_after_it_count(self):
        v = self.her_week()
        self.assertEqual((v["total"], v["remaining"]), (88, 62))
        self.assertEqual((v["active_days_left"], v["need_per_day"], v["today_done"]), (4, 16, True),
                         "Thursday to Sunday: 62 over 4 days, not over 5")
        self.assertEqual(v["rest_day"], "2026-11-23")
        future = [x["day"] for x in v["per_day"] if x["projected"]]
        self.assertEqual(future, ["2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29"])
        self.assertEqual({x["projected"] for x in v["per_day"] if x["projected"]}, {16})
        _, body = self.fit.reminder(self.today)
        self.assertIn("≈ 16 min a day for the 4 workout days left after today.", body)

    def test_before_todays_workout_syncs_today_is_one_of_the_days(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-24 18:00:00", 48)
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["active_days_left"], v["need_per_day"], v["today_done"]), (5, 21, False), "102 over 5")

    def test_a_second_workout_today_just_lowers_whats_left(self):
        self.her_week()
        self.g.add("2026-11-25 19:00:00", 10)  # optional: a second activity today
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["total"], v["active_days_left"], v["need_per_day"]), (98, 4, 13), "52 over the same 4 days")

    def test_planned_rest_days_come_on_top_of_the_assumed_one(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)
        self.g.add("2026-11-24 18:00:00", 30)
        self.g.add("2026-11-25 08:00:00", 30)  # no rest day yet; today done
        self.fit.sync("2026-11-23", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual((v["active_days_left"], v["need_per_day"], v["assumed_rest"]), (3, 20, True),
                         "60 over Thu-Sun minus the assumed rest day")
        v = self.fit.set_rest("2026-11-28", True)  # plan Saturday off as well
        self.assertEqual((v["active_days_left"], v["need_per_day"], v["rest_planned"]), (2, 30, ["2026-11-28"]))
        self.assertEqual([x["projected"] for x in v["per_day"]][3:], [30, 30, 0, 30])
        self.assertEqual(self.fit.week_view(self.today)["rest_planned"], ["2026-11-28"], "saved")
        v = self.fit.set_rest("2026-11-28", False)
        self.assertEqual(v["active_days_left"], 3)

    def test_rest_days_only_while_the_goal_stays_reachable(self):
        self.goal(since="2026-11-23")  # at most 50 count a day
        self.g.add("2026-11-23 18:00:00", 30)
        self.g.add("2026-11-25 08:00:00", 20)  # Tuesday rest; 100 to go over Thu-Sun
        self.fit.sync("2026-11-23", self.today)
        self.fit.set_rest("2026-11-26", True)
        v = self.fit.set_rest("2026-11-27", True)  # 100 over Sat + Sun: 50 each, exactly the cap
        self.assertEqual((v["active_days_left"], v["need_per_day"]), (2, 50))
        self.assertFalse(any(x["can_rest"] for x in v["per_day"]))
        with self.assertRaises(self.fit.FitnessError):
            self.fit.set_rest("2026-11-28", True)

    def test_the_assumed_rest_day_goes_when_theres_no_room_for_it(self):
        self.goal(since="2026-11-23")
        for d in range(23, 27):
            self.g.add(f"2026-11-{d} 18:00:00", 20)
        self.g.add("2026-11-27 08:00:00", 10)  # Friday, done: 60 to go over Sat + Sun, at most 50 a day
        self.set_now(dt.datetime(2026, 11, 27, 10, 0))
        today = self.roster.today()
        self.fit.sync("2026-11-23", today)
        v = self.fit.week_view(today)
        self.assertEqual((v["active_days_left"], v["need_per_day"], v["assumed_rest"]), (2, 30, False))
        self.assertIn("No room left for a rest day", self.fit.reminder(today)[1])

    def test_no_rest_on_a_past_day_or_one_with_an_activity(self):
        v = self.her_week()
        for day in ("2026-11-24", "2026-11-25", "2026-11-16"):
            with self.assertRaises(self.fit.FitnessError):
                self.fit.set_rest(day, True)
        self.fit.set_rest("2026-11-27", True)
        self.g.add("2026-11-27 18:00:00", 30)  # she worked out on the planned day after all
        self.fit.sync("2026-11-23", "2026-11-27")
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))
        v = self.fit.week_view(self.roster.today())
        self.assertEqual(v["rest_planned"], [], "an activity on the day wins")

    def test_a_planned_rest_day_that_passed_doesnt_use_up_the_assumed_one(self):
        self.goal(since="2026-11-23")
        self.g.add("2026-11-23 18:00:00", 30)
        self.g.add("2026-11-24 18:00:00", 30)
        self.g.add("2026-11-25 08:00:00", 30)
        self.fit.sync("2026-11-23", self.today)
        self.fit.set_rest("2026-11-26", True)  # Thursday off, planned on top
        self.set_now(dt.datetime(2026, 11, 27, 10, 0))  # Friday
        v = self.fit.week_view(self.roster.today())
        self.assertFalse(v["rest_taken"])
        self.assertTrue(v["assumed_rest"], "the usual rest day is still assumed")

    def test_the_plan_is_for_this_week_only(self):
        v = self.her_week()
        self.fit.set_rest("2026-11-29", True)
        with self.assertRaises(self.fit.FitnessError):
            self.fit.set_rest("2026-12-01", True)
        self.set_now(dt.datetime(2026, 11, 30, 10, 0))
        self.assertEqual(self.fit.week_view(self.roster.today())["rest_planned"], [])

    def test_activity_types_by_day(self):
        v = self.her_week()
        self.assertEqual(v["per_day"][1]["types"], ["running"])

    def test_the_reminder_starts_before_the_goal_does(self):
        self.fit.set_goal({"on": True, "minutes": 150, "days": 3})
        self.g.add("2026-11-23 18:00:00", 10)
        self.g.add("2026-11-24 18:00:00", 10)
        self.fit.sync("2026-11-23", self.today)
        title, body = self.fit.reminder(self.today)
        self.assertIn("practice run: the goal starts Monday", body)
        self.assertIn("Your rest day is still free", body)
        self.assertIsNone(self.roster.lock_state(self.today)["fitness"], "but nothing locks yet")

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
        self.roster.lock_state(self.today)  # opens the first hour (minutes planned over 90 are tested elsewhere)
        self.db.connect().execute("DELETE FROM reserve_ledger WHERE kind = 'over_plan'")

    def test_activity_goes_into_the_reserve_up_to_the_cap(self):
        from poortwachter import reserve
        self.g.add("2026-11-25 07:00:00", 60)  # 60 min × 0.5 = 30, capped at 20
        self.fit.sync(self.today, self.today)
        reserve.check(self.today)
        self.assertEqual(reserve.balance(), 20)
        reserve.check(self.today)
        self.assertEqual(reserve.balance(), 20, "booked once")
        st = self.roster.lock_state(self.today)
        self.assertEqual(st["play"]["seconds_left"], 3600, "the hour itself isn't stretched by itself")
        self.play.extend(20)
        self.assertEqual(self.roster.lock_state(self.today)["play"]["seconds_left"], 3600 + 20 * 60)
        alerts = []
        ended = False
        for _ in range(480):
            r = self.play.use(self.today, 0, 10)
            alerts += r["alerts"]
            ended = ended or r["ended"]
        self.assertTrue(ended)
        self.assertEqual(alerts, [30, 15, 5, 1], "warnings count the added time")

    def test_changes_start_tomorrow(self):
        self.fit.set_rewards({"on": True, "ratio": 2, "cap": 240})
        self.assertEqual(self.fit.rewards_setting(self.today)["cap"], 20)
        self.assertEqual(self.fit.rewards_setting(self.roster.tomorrow())["cap"], 240)


class LongDayBase(FitBase):
    """From the week after 4.21: one long day counts up to 90 (a setting), the other days up to 50, so 150 still
    takes 3 days; play rewards come only from minutes that don't count toward the goal."""

    def setUp(self):
        super().setUp()
        self.goal()

    def goal(self, long_cap=90, since="2026-11-23", days=3):
        g = {"on": True, "minutes": 150, "days": days, "metric": "activities", "lock": True, "long_cap": long_cap}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": since, "v": 2})

    def week(self, *minutes):  # Monday 23 November onward
        for i, m in enumerate(minutes):
            if m:
                self.g.add(f"2026-11-{23 + i:02d} 08:00:00", m)
        self.fit.sync("2026-11-16", self.today)
        return self.fit.week_view(self.today)

    def counted(self, v):
        return [x["counted"] for x in v["per_day"][:3]]


class LongDayTests(LongDayBase):
    def test_the_longest_workout_counts_up_to_90(self):
        v = self.week(70, 100)
        self.assertEqual(v["long_day"], "2026-11-24")
        self.assertEqual(self.counted(v), [50, 90, 0])
        self.assertEqual(v["total"], 140, "still a third day to go")

    def test_auto_moves_to_a_longer_workout(self):
        v = self.week(70)
        self.assertEqual((v["long_day"], self.counted(v)[0]), ("2026-11-23", 70))
        v = self.week(0, 100)
        self.assertEqual((v["long_day"], self.counted(v)), ("2026-11-24", [50, 90, 0]))

    def test_no_long_day_until_a_workout_passes_50(self):
        self.assertIsNone(self.week(40, 50)["long_day"])

    def test_pick_a_day_or_none(self):
        self.week(70, 100)
        v = self.fit.set_long_day("2026-11-23")
        self.assertEqual((v["long_choice"], self.counted(v)), ("2026-11-23", [70, 50, 0]))
        v = self.fit.set_long_day("none")
        self.assertEqual((v["long_day"], self.counted(v)), (None, [50, 50, 0]))
        v = self.fit.set_long_day("auto")
        self.assertEqual(v["long_day"], "2026-11-24")
        for bad in ("2026-11-30", "someday"):
            with self.assertRaises(self.fit.FitnessError):
                self.fit.set_long_day(bad)

    def test_the_long_cap_never_lets_150_be_done_in_two_days(self):
        self.goal(long_cap=120)
        g = self.fit.goal_for("2026-11-23")
        self.assertEqual((g["long_cap"], g["max_long"]), (99, 99), "99 + 50 < 150")
        self.goal(long_cap=40)
        self.assertEqual(self.fit.goal_for("2026-11-23")["long_cap"], 0, "not above the daily cap: no long day")

    def test_counting_stops_at_the_goal_and_the_rest_is_free(self):
        v = self.week(50, 90, 50)
        self.assertEqual(self.counted(v), [50, 90, 10])
        self.assertEqual(v["per_day"][2]["free"], 40)
        self.assertEqual((v["total"], v["remaining"]), (150, 0))

    def test_a_missed_week_is_made_up_with_the_long_day_too(self):
        self.goal(since="2026-11-16")
        self.g.add("2026-11-17 08:00:00", 30)  # last week: 30 of 150, missed
        v = self.week(100)
        self.assertEqual(v["ledger"]["owed"], 150)
        self.assertEqual(v["per_day"][0]["paid"], 90, "the long day makes up 90")

    def test_the_long_day_still_leaves_room_ahead(self):
        self.week(10, 10, 10)
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))  # Saturday, nothing yet today: 120 to go over Sat + Sun
        v = self.fit.week_view(self.roster.today())
        self.assertTrue(v["reachable"], "50 + 90")
        self.assertTrue(v["plan_fits"])
        self.fit.set_long_day("none")
        self.assertFalse(self.fit.week_view(self.roster.today())["reachable"], "50 + 50 isn't enough")

    def test_the_week_in_progress_keeps_the_old_rules(self):
        self.goal(long_cap=None)
        v = self.week(70, 100)
        self.assertEqual((v["long_day"], self.counted(v)), (None, [50, 50, 0]))
        with self.assertRaises(self.fit.FitnessError):
            self.fit.set_long_day("2026-11-24")


class LongDayRewardTests(LongDayBase):
    def setUp(self):
        super().setUp()
        from poortwachter import reserve
        self.reserve = reserve
        self.db.set_setting("fitness_rewards", {"current": {"on": True, "ratio": 0.5, "cap": 60}})

    def paid(self):
        return sum(r["minutes"] for r in self.db.connect().execute(
            "SELECT minutes FROM reserve_ledger WHERE kind = 'activity'"))

    def test_only_minutes_that_dont_count_pay_play(self):
        self.week(70, 100)  # Monday 20 over 50, Tuesday 10 over 90
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 15)

    def test_moving_the_long_day_never_pays_twice(self):
        self.week(70, 100)
        self.reserve.earn_activity(self.today)
        self.fit.set_long_day("2026-11-23")  # Monday counts 70, Tuesday pays 50 over its 50
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 25)
        self.fit.set_long_day("auto")
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 25, "back to 15 owed: nothing more, nothing taken back")
        self.fit.set_long_day("2026-11-23")
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 25, "the same 25 again: not paid twice")

    def test_after_the_goal_everything_pays(self):
        self.week(50, 90, 50)
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 20, "40 free minutes on Wednesday")

    def test_the_reward_cap_is_per_day(self):
        self.goal()
        self.week(0, 0, 300)  # 90 count, 210 free: 105 → capped at 60
        self.reserve.earn_activity(self.today)
        self.assertEqual(self.paid(), 60)


class MigrationTests(FitBase):
    def test_the_long_day_starts_next_monday(self):
        g = {"on": True, "minutes": 150, "days": 3, "metric": "activities", "lock": True}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": "2026-11-16"})
        conn = self.db.connect()
        self.db._migrate_long_day(conn)
        s = self.db.get_setting("fitness_goal")
        monday = s["next_from"]
        self.assertEqual(dt.date.fromisoformat(monday).weekday(), 0)
        self.assertGreater(monday, (dt.datetime.now() - dt.timedelta(hours=2)).date().isoformat())
        self.assertIsNone(s["current"]["long_cap"])
        self.assertEqual((s["next"]["long_cap"], s["next"]["minutes"], s["v"]), (90, 150, 2))
        self.db._migrate_long_day(conn)
        self.assertEqual(self.db.get_setting("fitness_goal"), s, "only once")


class WeatherTests(FitBase):
    def setUp(self):
        super().setUp()
        from poortwachter import weather
        importlib.reload(weather)
        self.w = weather
        self.calls = []
        self.wave = 1.2
        self.wind, self.wind_dir = 20, 90  # 20 km/h from the east: offshore at Scheveningen

        def fake(url, params):
            self.calls.append(url)
            hours = [f"2026-11-25T{h:02d}:00" for h in range(24)]
            if url == weather.MARINE_URL:
                return {"hourly": {"time": hours,
                                   "wave_height": [self.wave if 10 <= int(t[11:13]) < 14 else 0.3 for t in hours],
                                   "wave_period": [7] * 24, "wave_direction": [270] * 24,
                                   "sea_surface_temperature": [10] * 24}}
            return {"hourly": {"time": hours, "temperature_2m": [9] * 24,
                               "precipitation": [0 if int(t[11:13]) < 16 else 2.0 for t in hours],
                               "precipitation_probability": [10] * 24, "wind_speed_10m": [self.wind] * 24,
                               "wind_direction_10m": [self.wind_dir] * 24, "wind_gusts_10m": [30] * 24,
                               "weather_code": [3] * 24}}
        weather._get = fake

    def test_surf_when_the_waves_are_there(self):
        sug = self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))
        self.assertEqual(sug["best"]["name"], "Surfen")
        self.assertEqual(sug["best"]["windows"], [{"from": "10:00", "to": "14:00", "hours": 4}])
        self.assertIn("water 10 °C", sug["best"]["why"])
        self.assertIn("wind 20 km/h O (offshore)", sug["best"]["why"])
        self.assertIn("Surfen 10:00–14:00", self.w.line(sug))

    def test_onshore_wind_spoils_the_surf_but_calm_is_fine(self):
        self.wind_dir = 250  # from the west-southwest: onshore
        self.assertEqual(self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))["best"]["name"], "Hardlopen")
        self.wind = 6
        self.db.set_setting("weather_cache", {})
        sug = self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))
        self.assertEqual(sug["best"]["name"], "Surfen")
        self.assertIn("(calm)", sug["best"]["why"])

    def test_a_swell_minimum(self):
        p = {"name": "Surf", "min_swell": 0.5}
        h = {"temp": 9, "wind": 5, "wind_dir": 90, "rain": 0, "wave": 1.0, "period": 7, "water": 10, "swell": 0.3}
        self.assertFalse(self.w.fits(p, h))
        h["swell"] = 0.6
        self.assertTrue(self.w.fits(p, h))

    def test_otherwise_the_next_preference(self):
        self.wave = 0.4
        sug = self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))
        self.assertEqual(sug["best"]["name"], "Hardlopen")
        self.assertEqual(sug["best"]["windows"][0], {"from": "09:00", "to": "16:00", "hours": 7}, "dry until 16:00")

    def test_cached_for_an_hour(self):
        self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))
        n = len(self.calls)
        self.w.suggest(dt.datetime(2026, 11, 25, 9, 0))
        self.assertEqual(len(self.calls), n)

    def test_settings_are_cleaned(self):
        c = self.w.clean({"place": "Kijkduin", "lat": "52.06", "lon": "4.22",
                          "prefs": [{"name": "Surf", "min_wave": "1", "max_wind": "", "indoor": False}, {"name": ""}]})
        self.assertEqual(c["prefs"], [{"name": "Surf", "type": "", "indoor": False, "min_wave": 1.0}])
        c = self.w.clean({"lat": "52", "lon": "4", "prefs": [{"name": "Surf", "wind_from": ["E", "SE", "x", "O"]}]})
        self.assertEqual(c["prefs"][0]["wind_from"], ["O", "ZO"], "English points accepted, kept once")
        with self.assertRaises(self.w.WeatherError):
            self.w.clean({"lat": "200", "lon": "4"})


if __name__ == "__main__":
    unittest.main()
