"""Play-time mode (hardcore): study earns Steam by the hour. The rules in numbers: the day's roster earns hour 1,
every next hour costs a fresh round of at least 90 minutes, the hour counts while Steam is open, warnings at 30/15/5
minutes left, rounds are today only, the emergency key still opens the day, switching applies from the next day."""

import datetime as dt
import importlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402


class PlayBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import play, watchdog
        importlib.reload(play)
        importlib.reload(watchdog)
        self.play, self.watchdog = play, watchdog
        self.today = self.roster.today()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})

    def lock(self):
        return self.roster.lock_state(self.today)

    def finish_roster(self):
        self.roster.ensure_roster(self.today)
        for t in self.roster.tasks_for(self.today):
            if t["counts"] and t["status"] != "done":
                self.roster.complete(t["id"], {})

    def finish_round(self, rnd):
        for t in self.play.round_tasks(self.today, rnd):
            if t["status"] != "done":
                self.roster.complete(t["id"], {})

    def use_hour(self, rnd=0, seconds=3600):
        res = {"alerts": []}
        alerts = []
        for _ in range(int(seconds // 10)):
            res = self.play.use(self.today, rnd, 10)
            alerts += res["alerts"]
        res["all_alerts"] = alerts
        return res


class ModeTests(PlayBase):
    def test_off_by_default_changes_nothing(self):
        self.db.set_setting("playtime", {"on": False, "was": False, "from": ""})
        self.finish_roster()
        st = self.lock()
        self.assertTrue(st["unlocked"])
        self.assertIsNone(st["play"])

    def test_switching_applies_from_the_next_day(self):
        self.db.set_setting("playtime", {"on": False, "was": False, "from": ""})
        self.play.set_mode(True)
        self.assertFalse(self.play.on(self.today), "switching on doesn't change today")
        self.assertTrue(self.play.on(self.roster.tomorrow()))
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})
        self.play.set_mode(False)
        self.assertTrue(self.play.on(self.today), "switching off can't weaken today")
        self.assertFalse(self.play.on(self.roster.tomorrow()))
        self.play.set_mode(True)
        self.play.set_mode(False)
        self.assertTrue(self.play.on(self.today), "switching twice still keeps today's mode")


class RoundTests(PlayBase):
    def test_the_roster_earns_the_first_hour(self):
        st = self.lock()
        self.assertFalse(st["unlocked"])
        self.assertEqual((st["play"]["phase"], st["play"]["round"], st["play"]["earns"]), ("study", 0, 3600))
        self.finish_roster()
        st = self.lock()
        self.assertTrue(st["unlocked"])
        self.assertEqual((st["play"]["phase"], st["play"]["hour"], st["play"]["seconds_left"]), ("play", 1, 3600))
        self.assertEqual(st["reason"], "complete", "the day itself still counts as complete")

    def test_used_hour_locks_and_draws_a_fresh_90_minute_round(self):
        self.finish_roster()
        self.lock()
        res = self.use_hour()
        self.assertTrue(res["ended"])
        st = self.lock()
        self.assertFalse(st["unlocked"])
        self.assertEqual((st["play"]["phase"], st["play"]["round"]), ("study", 1))
        tasks = self.play.round_tasks(self.today, 1)
        self.assertGreaterEqual(sum(t["est_min"] for t in tasks), 90)
        self.assertTrue(all(t["counts"] == 0 for t in tasks), "rounds never gate the day itself")
        self.assertFalse({t["kind"] for t in tasks} & {"anki", "bw_cards", "bw_diary"})
        self.assertLessEqual(sum(t["kind"] == "bw_reading" for t in tasks), 1)
        self.lock()
        self.assertEqual(len(self.play.round_tasks(self.today, 1)), len(tasks), "drawn once")
        self.finish_round(1)
        st = self.lock()
        self.assertTrue(st["unlocked"])
        self.assertEqual((st["play"]["hour"], st["play"]["seconds_left"]), (2, 3600))
        self.use_hour(1)
        self.assertEqual(self.lock()["play"]["round"], 2, "and so on")

    def go_to_saturday(self):
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))  # a Saturday
        self.today = self.roster.today()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})

    def test_weekend_first_play_time_is_2_hours_then_hours_as_on_weekdays(self):
        self.go_to_saturday()
        self.assertEqual(self.lock()["play"]["earns"], 7200)
        self.finish_roster()
        st = self.lock()
        self.assertEqual((st["play"]["hour"], st["play"]["seconds_left"], st["play"]["earned"]), (1, 7200, 7200))
        res = self.use_hour(seconds=3600)
        self.assertFalse(res["ended"], "one hour in, the second hour is still open")
        self.assertEqual(res["all_alerts"], [], "no warnings in the first hour of two")
        res = self.use_hour(seconds=3600)
        self.assertTrue(res["ended"])
        self.assertEqual(res["all_alerts"], [30, 15, 5, 1])
        st = self.lock()
        self.assertEqual((st["play"]["phase"], st["play"]["round"], st["play"]["earns"]), ("study", 1, 3600))
        self.assertGreaterEqual(sum(t["est_min"] for t in self.play.round_tasks(self.today, 1)), 90)
        self.finish_round(1)
        self.assertEqual(self.lock()["play"]["seconds_left"], 3600, "the next rounds earn 1 hour, as on weekdays")

    def test_sunday_counts_from_02_00_and_saturday_night_is_still_saturday(self):
        self.set_now(dt.datetime(2026, 11, 29, 1, 30))  # Sunday 01:30 is still Saturday's day
        self.assertEqual(self.play.earned_seconds(self.roster.today(), 0), 7200)
        self.set_now(dt.datetime(2026, 11, 30, 1, 30))  # Monday 01:30 is still Sunday's day
        self.assertEqual(self.play.earned_seconds(self.roster.today(), 0), 7200)
        self.set_now(dt.datetime(2026, 11, 30, 2, 0))   # Monday from 02:00
        self.assertEqual(self.play.earned_seconds(self.roster.today(), 0), 3600)
        self.assertEqual(self.play.earned_seconds("2026-11-28", 1), 3600)

    def test_a_weekend_free_day_gives_2_hours_first(self):
        self.go_to_saturday()
        self.db.connect().execute("INSERT INTO free_days (day, source, ts) VALUES (?, 'planned', 0)", (self.today,))
        self.assertEqual(self.lock()["play"]["seconds_left"], 7200)

    def test_warnings_at_30_15_5_and_1_minutes(self):
        self.finish_roster()
        self.lock()
        res = self.use_hour()
        self.assertEqual(res["all_alerts"], [30, 15, 5, 1])

    def test_after_a_long_gap_only_the_most_urgent_warning(self):
        self.finish_roster()
        self.lock()
        self.play.use(self.today, 0, 10)
        self.db.connect().execute("UPDATE play_rounds SET used = 3290")  # suddenly under 5 minutes left
        self.assertEqual(self.play.use(self.today, 0, 10)["alerts"], [5])

    def test_one_watchdog_gap_counts_at_most_10_seconds(self):
        self.finish_roster()
        self.lock()
        self.play.use(self.today, 0, 3 * 3600)  # e.g. the computer slept with Steam open
        self.assertEqual(self.lock()["play"]["seconds_left"], 3590)

    def test_a_free_day_gives_the_first_hour_then_rounds(self):
        self.db.connect().execute("INSERT INTO free_days (day, source, ts) VALUES (?, 'planned', 0)", (self.today,))
        st = self.lock()
        self.assertEqual((st["unlocked"], st["play"]["phase"]), (True, "play"))
        self.use_hour()
        self.assertFalse(self.lock()["unlocked"])

    def test_the_emergency_key_still_opens_the_day(self):
        self.finish_roster()
        self.lock()
        self.use_hour()
        self.db.connect().execute("INSERT INTO unlocks (day, reason, ts) VALUES (?, 'test', 0)", (self.today,))
        # the day is complete, so its reason stays "complete": the key works on an unfinished day
        self.db.connect().execute("UPDATE tasks SET status = 'todo' WHERE day = ? AND counts = 1", (self.today,))
        st = self.lock()
        self.assertEqual((st["unlocked"], st["play"]), (True, {"phase": "bypass"}))

    def test_rounds_dont_carry_over_or_count_for_history(self):
        self.finish_roster()
        self.lock()
        self.use_hour()
        self.lock()  # round 1 drawn, left unfinished
        h = next(x for x in self.roster.history(3) if x["day"] == self.today)
        self.assertTrue(h["complete"])
        self.set_now(self.now + dt.timedelta(days=1))
        tomorrow = self.roster.today()
        self.roster.ensure_roster(tomorrow)
        self.assertFalse([t for t in self.roster.tasks_for(tomorrow) if t.get("round") or t["carried_from"]])


class EditTests(PlayBase):
    def setUp(self):
        super().setUp()
        self.finish_roster()
        self.lock()
        self.use_hour()
        self.lock()
        self.tasks = self.play.round_tasks(self.today, 1)

    def total(self):
        return sum(t["est_min"] for t in self.play.round_tasks(self.today, 1))

    def test_remove_only_while_90_minutes_stay(self):
        t = self.tasks[0]
        if self.total() - t["est_min"] < 90:
            with self.assertRaises(self.play.PlayError):
                self.play.remove(t["id"])
            with self.assertRaises(self.roster.EditError):  # the general remove path enforces it too
                self.roster.remove_task(t["id"])
        big = max(self.play.choices(), key=lambda a: a["est_min"])
        while self.total() - t["est_min"] < 90:
            self.play.add(big["id"])
        self.play.remove(t["id"])
        self.assertGreaterEqual(self.total(), 90)

    def test_swap_keeps_90_minutes(self):
        short = min(self.play.choices(), key=lambda a: a["est_min"])
        t = max(self.tasks, key=lambda x: x["est_min"])
        if self.total() - t["est_min"] + short["est_min"] < 90:
            with self.assertRaises(self.play.PlayError):
                self.play.swap(t["id"], short["id"])
        self.play.add(short["id"])
        self.assertTrue(any(x["activity_id"] == short["id"] for x in self.play.round_tasks(self.today, 1)))

    def test_day_total_activities_cant_join_a_round(self):
        anki = next(a for a in self.roster.activities() if a["kind"] == "anki")
        with self.assertRaises(self.play.PlayError):
            self.play.add(anki["id"])

    def test_done_tasks_stay(self):
        t = self.tasks[0]
        self.roster.complete(t["id"], {})
        with self.assertRaises(self.play.PlayError):
            self.play.remove(t["id"])

    def test_no_editing_while_playing(self):
        self.finish_round(1)
        self.lock()
        with self.assertRaises(self.play.PlayError):
            self.play.add(self.play.choices()[0]["id"])


class ReadingRoundTests(PlayBase):
    """Boekenwurm reading in a round counts only the reading after the round appeared."""

    def setUp(self):
        super().setUp()
        self.read = {"pages_at_level": 6, "active_minutes_at_level": 25, "pages": 6, "active_minutes": 25}
        for target, value in (("_pair_token", lambda: "tok"), ("summary", lambda day: dict(self.read))):
            p = mock.patch.object(self.bw, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.finish_roster()
        self.lock()
        self.use_hour()
        self.lock()
        self.reading = next(a for a in self.roster.activities() if a["kind"] == "bw_reading")

    def reading_task(self):
        ts = [t for t in self.play.round_tasks(self.today, 1) if t["kind"] == "bw_reading"]
        if not ts:
            self.play.add(self.reading["id"])
            ts = [t for t in self.play.round_tasks(self.today, 1) if t["kind"] == "bw_reading"]
        return ts[0]

    def test_morning_reading_doesnt_count_again(self):
        t = self.reading_task()
        self.assertEqual(t["progress"]["since"], {"pages": 6, "minutes": 25.0})
        res = self.actions.check(t["id"])
        self.assertFalse(res["ok"], "6 pages read this morning paid for the first hour")
        self.assertIn("0/5 pages", res["message"])
        self.read.update(pages_at_level=10, pages=10)
        self.assertFalse(self.actions.check(t["id"])["ok"], "4 more pages isn't 5")
        self.read.update(pages_at_level=11, pages=11)
        self.assertTrue(self.actions.check(t["id"])["ok"])

    def test_extra_pages_in_one_round_dont_carry_into_the_next(self):
        t = self.reading_task()                      # round 1 starts at 6 pages
        self.read.update(pages_at_level=13, pages=13)  # 7 read, 5 needed
        self.assertTrue(self.actions.check(t["id"])["ok"])
        self.finish_round(1)
        self.lock()
        self.use_hour(1)
        self.lock()                                  # round 2 appears
        self.db.connect().execute("DELETE FROM tasks WHERE round = 2 AND kind = 'bw_reading'")
        self.play.add(self.reading["id"])
        t2 = next(x for x in self.play.round_tasks(self.today, 2) if x["kind"] == "bw_reading")
        self.assertEqual(t2["progress"]["since"]["pages"], 13)
        res = self.actions.check(t2["id"])
        self.assertFalse(res["ok"])
        self.assertIn("0/5 pages", res["message"], "the 2 extra pages stayed in round 1")
        self.read.update(pages_at_level=18, pages=18)
        self.assertTrue(self.actions.check(t2["id"])["ok"])

    def test_or_20_more_active_minutes(self):
        t = self.reading_task()
        self.read.update(active_minutes_at_level=45)
        self.assertTrue(self.actions.check(t["id"])["ok"])

    def test_one_reading_task_per_round(self):
        self.reading_task()
        with self.assertRaises(self.play.PlayError):
            self.play.add(self.reading["id"])

    def test_without_boekenwurm_reading_stays_out_of_drawn_rounds(self):
        with mock.patch.object(self.bw, "_pair_token", lambda: None):
            self.assertFalse(any(a["kind"] == "bw_reading" for a in self.play.choices()))

    def test_unreachable_at_the_start_takes_the_baseline_at_the_first_check(self):
        self.db.connect().execute("DELETE FROM tasks WHERE round = 1 AND kind = 'bw_reading'")
        with mock.patch.object(self.bw, "summary", mock.Mock(side_effect=self.bw.BWError("offline"))):
            t = self.reading_task()
        self.assertNotIn("since", t["progress"])
        self.read.update(pages_at_level=8, pages=8)
        self.assertFalse(self.actions.check(t["id"])["ok"], "stricter, never easier: counts from now")
        self.read.update(pages_at_level=13, pages=13)
        self.assertTrue(self.actions.check(t["id"])["ok"])


class WatchdogTests(PlayBase):
    def test_counts_while_steam_is_open_and_closes_it_at_the_end(self):
        self.finish_roster()
        self.lock()
        wd = self.watchdog.Watchdog()
        wd.last_auto = 10 ** 12  # skip the automatic checks
        clock = [1_000_000.0]
        killed, alerts, over = [], [], []
        conf = {"extra_process_names": [], "extra_cmdline_patterns": []}
        steam = [[(123, "steam")]]
        with mock.patch.object(self.watchdog, "steam_pids", lambda *a: steam[0]), \
                mock.patch.object(self.watchdog, "kill", lambda pids, grace=4: killed.append(pids)), \
                mock.patch.object(self.watchdog, "play_alert", lambda u, m: alerts.append(m)), \
                mock.patch.object(self.watchdog, "play_over", lambda u: over.append(1)), \
                mock.patch.object(self.watchdog, "notify", lambda *a, **k: None), \
                mock.patch.object(self.watchdog.time, "time", lambda: clock[0]):
            steam[0] = []
            for _ in range(100):  # Steam closed: nothing is used
                wd.tick("me", 1000, conf)
                clock[0] += 3
            self.assertEqual(self.lock()["play"]["seconds_left"], 3600)
            steam[0] = [(123, "steam")]
            while not over:
                wd.tick("me", 1000, conf)
                clock[0] += 3
            self.assertEqual(alerts, [30, 15, 5, 1])
            self.assertEqual(len(killed), 1, "closed straight away")
            self.assertFalse(self.lock()["unlocked"])
            wd.tick("me", 1000, conf)
            self.assertEqual(len(killed), 2, "and kept closed")


if __name__ == "__main__":
    unittest.main()
