"""Vacation mode (4.27): nothing required, nothing carried over, earnings held in the vacation bank (study 1.5 ×, no
daily limits; activity at its ratio, no cap; 3 hours for a vacation week at the activity goal), released into the
reserve when the vacation is over, as far as its 6 hours allow. Today is Wednesday 2026-11-25."""

import datetime as dt
import importlib
import json
import os
import sqlite3
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402
from test_fitness import FakeGarmin  # noqa: E402


class VacBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import fitness, homework, play, pto, reserve, vacation
        for m in (fitness, play, vacation, homework):
            importlib.reload(m)
        self.fit, self.play, self.pto, self.r, self.v, self.hw = fitness, play, pto, reserve, vacation, homework
        self.g = FakeGarmin()
        fitness._http = self.g
        self.today = self.roster.today()

    def vacation(self, start, end):
        """Set directly: the rules for adding one (tomorrow at the earliest) are tested in SettingTests."""
        self.db.set_setting("vacations", [{"start": start, "end": end}])

    def goal(self):
        g = {"on": True, "minutes": 150, "days": 3, "metric": "activities", "lock": True, "long_cap": 90}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": "2026-11-23", "v": 2})
        self.db.set_setting("garmin_api_key", "test-key")
        self.db.set_setting("fitness_rewards", {"current": {"on": True, "ratio": 0.5, "cap": 60}})


class SettingTests(VacBase):
    def test_from_tomorrow_at_most_60_days_no_overlap(self):
        with self.assertRaises(self.v.VacationError):
            self.v.add("2026-11-25", "2026-11-28")  # today never changes
        with self.assertRaises(self.v.VacationError):
            self.v.add("2026-11-26", "2027-01-25")  # 61 days
        self.v.add("2026-11-26", "2026-11-29")
        with self.assertRaises(self.v.VacationError):
            self.v.add("2026-11-29", "2026-12-02")
        self.v.add("2026-11-30", "2026-12-02")  # right after it is fine
        self.assertEqual([r["start"] for r in self.v.ranges()], ["2026-11-26", "2026-11-30"])
        self.assertTrue(self.v.on("2026-11-29") and not self.v.on("2026-11-25"))

    def test_remove_one_ahead_end_the_current_one_today(self):
        self.v.add("2026-11-27", "2026-11-28")
        self.v.remove("2026-11-27")
        self.assertEqual(self.v.ranges(), [])
        self.vacation("2026-11-20", "2026-12-05")
        with self.assertRaises(self.v.VacationError):
            self.v.remove("2026-11-20")
        self.v.end_early()
        self.assertEqual(self.v.ranges()[0]["end"], "2026-11-25", "today stays a vacation day")
        self.assertFalse(self.v.on("2026-11-26"))


class EarningTests(VacBase):
    def setUp(self):
        super().setUp()
        self.vacation("2026-11-25", "2026-11-29")
        self.db.connect().execute("DELETE FROM tasks WHERE day = ?", (self.today,))  # no reading task asked today

    def test_boekenwurm_cards_pages_and_diary_1_5x_no_limits_into_the_bank(self):
        self.r.earn_boekenwurm(self.today, {"cards_reviewed": 200, "pages_at_level": 10, "diary_done": True})
        # 2 × 90 cards × 45 × 1.5 = 2 × 67; 10 pages × 5 × 1.5 = 75 (normally at most 30); diary 15 × 0.5 × 1.5 = 11
        self.assertEqual(self.v.held(), 134 + 75 + 11)
        self.assertEqual(self.r.balance(), 0, "held until the vacation is over")
        self.r.earn_boekenwurm(self.today, {"cards_reviewed": 270, "pages_at_level": 12, "diary_done": True})
        self.assertEqual(self.v.held(), 201 + 90 + 11, "only what's new")

    def test_the_same_day_off_vacation_keeps_its_limits(self):
        day = "2026-11-24"
        self.db.connect().execute("DELETE FROM tasks WHERE day = ?", (day,))
        self.r.earn_boekenwurm(day, {"cards_reviewed": 200, "pages_at_level": 10, "diary_done": True})
        self.assertEqual((self.r.balance(), self.v.held()), (45 + 30, 0))

    def test_anki_every_deck_bonus_tasks_without_the_60_cap(self):
        self.r.earn_anki(self.today, ["A", "B", "C"])
        self.assertEqual(self.v.held(), 3 * 22, "15 × 1.5 a deck, no two-a-day limit")
        t = {"id": 1, "day": self.today, "counts": 0, "round": 0, "category": "reading", "est_min": 180}
        self.r.earn_bonus_task(t)
        self.assertEqual(self.v.held(), 66 + 135, "180 × 0.5 × 1.5, no 60-minute limit")

    def test_activity_every_minute_at_the_ratio_no_cap(self):
        self.goal()
        self.g.add("2026-11-25 08:00:00", 200)
        self.fit.sync("2026-11-23", self.today)
        self.r.earn_activity(self.today)
        self.assertEqual(self.v.held(), 100, "200 × 0.5, not capped at 60")

    def test_spending_and_refunds_stay_in_the_reserve(self):
        self.r._add("2026-11-24", "bw_cards", 50, "90")
        self.r.use(self.today, 20)
        self.assertEqual((self.r.balance(), self.v.held()), (30, 0))


class FitnessTests(VacBase):
    def setUp(self):
        super().setUp()
        self.goal()

    def test_a_week_owes_only_its_days_outside_the_vacation(self):
        self.vacation("2026-11-27", "2026-11-29")  # Friday to Sunday: 3 of 7 days
        g = self.fit.goal_for("2026-11-23")
        self.assertEqual((g["minutes"], g["full"], g["vacation_days"], g["daily_cap"]), (86, 150, 3, 50))
        f = self.v.fitness_week("2026-11-23")
        self.assertEqual((f["target"], f["bonus"]), (65, 77), "150 × 3/7 rounded up; 180 × 3/7 rounded down")

    def test_vacation_minutes_pay_play_not_the_goal(self):
        self.vacation("2026-11-25", "2026-11-29")
        self.g.add("2026-11-23 08:00:00", 40)
        self.g.add("2026-11-25 08:00:00", 70)
        self.fit.sync("2026-11-16", self.today)
        v = self.fit.week_view(self.today)
        self.assertEqual(v["goal"]["minutes"], 43, "150 × 2/7 for Monday and Tuesday")
        self.assertEqual(v["total"], 40)
        self.assertTrue(v["per_day"][2]["vacation"])
        self.assertEqual(v["per_day"][2]["counted"], 0)
        self.assertEqual(v["vacation"]["minutes"], 70)

    def test_no_activity_lock_on_vacation_days(self):
        self.vacation("2026-11-25", "2026-11-29")
        self.db.set_setting("fitness_goal", {**self.db.get_setting("fitness_goal"), "since": "2026-11-09"})
        self.fit.sync("2026-11-09", self.today)  # last week: nothing done → missed
        self.assertIsNone(self.fit.lock_check(self.today))

    def test_a_whole_vacation_week_owes_nothing_and_150_there_pays_3_hours(self):
        self.vacation("2026-11-23", "2026-11-29")
        self.assertEqual(self.fit.goal_for("2026-11-23")["minutes"], 0)
        self.g.add("2026-11-23 08:00:00", 100)
        self.g.add("2026-11-25 08:00:00", 60)
        self.fit.sync("2026-11-16", self.today)
        self.assertEqual(self.v.earn_week_bonus("2026-11-23"), 180)
        self.assertEqual(self.v.earn_week_bonus("2026-11-23"), 0, "once")
        self.assertEqual(self.v.held(), 180)
        self.assertEqual(self.fit.ledger("2026-11-30")["missed"], [], "the week isn't missed")
        self.assertEqual(self.fit.ledger("2026-11-30")["owed"], 0)

    def test_below_the_vacation_share_no_reward_and_no_penalty(self):
        self.vacation("2026-11-23", "2026-11-29")
        self.g.add("2026-11-25 08:00:00", 60)
        self.fit.sync("2026-11-16", self.today)
        self.assertEqual(self.v.earn_week_bonus("2026-11-23"), 0)


class ReleaseTests(VacBase):
    def test_into_the_reserve_up_to_6_hours_the_rest_follows(self):
        self.vacation("2026-11-20", "2026-11-24")
        self.r._add("2026-11-19", "banked", 300, "x")
        self.r._add("2026-11-22", "bw_pages", 220, "")  # a vacation day: held
        self.assertEqual((self.r.balance(), self.v.held()), (300, 220))
        self.assertEqual(self.v.release(self.today), 60)
        self.assertEqual((self.r.balance(), self.v.held()), (360, 160))
        self.r.use(self.today, 100)
        self.assertEqual(self.v.release(self.today), 100)
        self.assertEqual((self.r.balance(), self.v.held()), (360, 60))

    def test_not_while_the_vacation_lasts(self):
        self.vacation("2026-11-24", "2026-11-28")
        self.r._add("2026-11-24", "bw_pages", 50, "")
        self.assertEqual(self.v.release(self.today), 0)
        self.assertEqual(self.r.balance(), 0, "logging in on vacation: only the reserve from before can be used")

    def test_earnings_found_later_for_a_past_vacation_are_released_too(self):
        self.vacation("2026-11-20", "2026-11-22")
        self.r.earn_anki("2026-11-21", ["A"])
        self.v.release(self.today)
        self.assertEqual((self.r.balance(), self.v.held()), (22, 0))


class RosterTests(VacBase):
    def test_a_vacation_day_has_no_exercise_or_homework_and_nothing_carries_over(self):
        self.vacation("2026-11-26", "2026-11-27")
        self.roster.ensure_roster(self.today)
        tasks = self.roster.generate_tasks("2026-11-26")
        self.assertFalse([t for t in tasks if t["category"] == "exercise"])
        self.set_now(dt.datetime(2026, 11, 26, 10, 0))
        self.roster.ensure_roster("2026-11-26")
        self.assertFalse([t for t in self.roster.tasks_for("2026-11-26") if t["source"] == "carry"])
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))  # back: nothing from the vacation days or before them
        self.roster.ensure_roster("2026-11-28")
        self.assertFalse([t for t in self.roster.tasks_for("2026-11-28") if t["source"] == "carry"])

    def test_paused_like_a_free_day(self):
        self.vacation("2026-11-25", "2026-11-25")
        self.roster.ensure_roster(self.today)
        self.pto._add("2026-11-20", 5, "test")
        self.set_now(dt.datetime(2026, 11, 26, 10, 0))
        self.pto.process()
        self.assertEqual(self.pto.balance(), 5, "no missed day: the hours toward a free day stay")
        h = next(x for x in self.roster.history(5) if x["day"] == "2026-11-25")
        self.assertEqual(h["free"], "vacation")

    def test_homework_is_spread_over_the_working_days_around_it(self):
        self.vacation("2026-11-26", "2026-11-27")
        h = {"left": 6, "due": "2026-11-29"}
        self.assertEqual(self.hw.share(h, self.today), 2, "6 over Wed, Sat, Sun")


class CatchUpTests(VacBase):
    def test_days_the_computer_was_off_from_boekenwurm_and_anki_history(self):
        self.vacation("2026-11-20", "2026-11-24")
        self.db.set_setting("bw_pairing", {"token": "t", "approved": True})
        asked = []

        def history(first, last):
            asked.append((first, last))
            return [{"day": "2026-11-21", "cards_reviewed": 95, "pages_at_level": 4, "diary_done": False},
                    {"day": "2026-11-26", "cards_reviewed": 900}]  # not a vacation day: ignored
        self.bw.history = history
        self.anki.finished_decks_on = lambda day: ["A"] if day == "2026-11-23" else []
        self.v.catch_up(self.today, force=True)
        self.assertEqual(asked, [("2026-11-20", "2026-11-24")])
        self.assertEqual(self.r._earned_today("2026-11-21", "bw_cards"), 67)
        self.assertEqual(self.r._earned_today("2026-11-21", "bw_pages"), 30, "4 pages × 7.5")
        self.assertEqual(self.r._earned_today("2026-11-23", "anki_deck"), 22)
        self.v.catch_up(self.today, force=True)
        self.assertEqual(self.r._earned_today("2026-11-21", "bw_cards"), 67, "once")


class AnkiHistoryTests(VacBase):
    def test_a_past_day_from_the_review_history(self):
        col = os.path.join(self.tmp, "collection.anki2")
        c = sqlite3.connect(col)
        c.executescript("""
            CREATE TABLE col (id integer primary key, crt integer);
            CREATE TABLE decks (id integer primary key, name text);
            CREATE TABLE cards (id integer primary key, did integer, queue integer, due integer);
            CREATE TABLE revlog (id integer primary key, cid integer, ivl integer, type integer);
        """)
        day = "2026-11-21"
        start = self.roster.day_start_ts(day)
        crt = int(start) - 100 * 86400
        c.execute("INSERT INTO col VALUES (1, ?)", (crt,))
        c.execute("INSERT INTO decks VALUES (1, 'Werkwoorden'), (2, 'Woordenschat'), (3, 'Frans')")
        c.executemany("INSERT INTO cards VALUES (?, ?, 2, 0)", [(1, 1), (2, 1), (3, 2), (4, 2), (5, 3)])
        ms = lambda t: int(t * 1000)  # noqa: E731
        c.execute("INSERT INTO revlog VALUES (?, 1, 4, 1)", (ms(start + 600),))         # reviewed that day
        c.execute("INSERT INTO revlog VALUES (?, 2, 30, 1)", (ms(start - 5 * 86400),))  # due in 30 days: not due
        c.execute("INSERT INTO revlog VALUES (?, 3, 5, 1)", (ms(start + 700),))         # Woordenschat reviewed...
        c.execute("INSERT INTO revlog VALUES (?, 4, 3, 1)", (ms(start - 5 * 86400) + 1,))   # ...but this one was due
        c.execute("INSERT INTO revlog VALUES (?, 5, 10, 1)", (ms(start - 2 * 86400),))  # Frans: not reviewed
        c.execute("INSERT INTO revlog VALUES (?, 1, 9, 1)", (ms(start + 2 * 86400),))   # later reviews don't matter
        c.commit()
        c.close()
        self.db.set_setting("anki_collection", col)
        self.assertEqual(self.anki.finished_decks_on(day), ["Werkwoorden"])


if __name__ == "__main__":
    unittest.main()
