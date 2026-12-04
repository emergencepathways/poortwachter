"""The reserve of play time: earned by doing more than asked, up to 6 hours; offered when an hour opens; a round
banked once a day; lost with a missed fitness week."""

import datetime as dt
import importlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402


class ReserveBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import play, reserve
        importlib.reload(play)
        self.play, self.r = play, reserve
        self.today = self.roster.today()
        self.roster.ensure_roster(self.today)

    def finish_study(self):
        for t in self.roster.tasks_for(self.today):
            if t["counts"] and t["status"] != "done":
                self.roster.complete(t["id"], {})

    def bonus(self, est=30):
        c = self.db.connect()
        aid = c.execute("INSERT INTO activities (name, category, kind, params, est_min, weight, in_pool, description,"
                        " created_at) VALUES ('Extra news', 'listening', 'honor', '{}', ?, 1, 0, '', 0)",
                        (est,)).lastrowid
        return self.roster.add_task(self.today, aid, bonus=True)


class EarningTests(ReserveBase):
    def test_90_boekenwurm_cards_earn_45_once(self):
        self.r.earn_boekenwurm(self.today, {"cards_reviewed": 60})
        self.assertEqual(self.r.balance(), 0)
        self.r.earn_boekenwurm(self.today, {"cards_reviewed": 90})
        self.r.earn_boekenwurm(self.today, {"cards_reviewed": 120})
        self.assertEqual(self.r.balance(), 45)

    def test_extra_pages_5_minutes_each_up_to_30(self):
        asked = self.r._pages_asked(self.today)
        self.r.earn_boekenwurm(self.today, {"pages_at_level": asked + 2, "pages": asked + 2})
        self.assertEqual(self.r.balance(), 10)
        self.r.earn_boekenwurm(self.today, {"pages_at_level": asked + 4, "pages": asked + 9})
        self.assertEqual(self.r.balance(), 20, "pages at your level, like the reading task; only the new ones")
        self.r.earn_boekenwurm(self.today, {"pages_at_level": asked + 50, "pages": asked + 50})
        self.assertEqual(self.r.balance(), 30)

    def test_reading_on_a_day_without_a_reading_task_counts_every_page(self):
        self.db.connect().execute("DELETE FROM tasks WHERE day = ? AND kind = 'bw_reading'", (self.today,))
        self.r.earn_boekenwurm(self.today, {"pages_at_level": 3})
        self.assertEqual(self.r.balance(), 15)

    def test_anki_15_a_deck_two_decks_a_day(self):
        self.r.earn_anki(self.today, ["Nederlands"])
        self.r.earn_anki(self.today, ["Nederlands", "Werkwoorden", "Spaans"])
        self.assertEqual(self.r.balance(), 30)

    def test_bonus_tasks_after_the_study_earn_half_up_to_60(self):
        early = self.bonus(30)
        self.roster.complete(early, {})
        self.assertEqual(self.r.balance(), 0, "not before the day's study is done")
        self.finish_study()
        for est in (40, 40, 40, 40):
            self.roster.complete(self.bonus(est), {})
        self.assertEqual(self.r.balance(), 60)

    def test_at_most_6_hours(self):
        for i in range(10):
            self.r._add(self.today, "banked", 90, str(i))
        self.assertEqual(self.r.balance(), 360)

    def test_a_missed_fitness_week_empties_it(self):
        from poortwachter import fitness
        self.r._add(self.today, "banked", 90, "1")
        self.db.set_setting("garmin_api_key", "x")
        g = {"on": True, "minutes": 150, "days": 3, "metric": "activities", "lock": True}
        self.db.set_setting("fitness_goal", {"current": g, "next": None, "next_from": "", "since": "2026-11-16"})
        last_day_ts = self.roster.day_start_ts("2026-11-23") + 60
        self.db.connect().execute("INSERT INTO fitness_sync VALUES ('2026-11-22', ?)", (last_day_ts,))
        fitness.lock_check(self.today)
        self.assertEqual(self.r.balance(), 0)
        self.assertEqual(self.r.view()["ledger"][0]["kind"], "wiped")


class AnkiDeckTests(ReserveBase):
    def test_a_deck_is_finished_when_reviewed_today_and_nothing_is_due(self):
        import sqlite3
        import tempfile
        import time
        from poortwachter import verify_anki
        col = os.path.join(tempfile.mkdtemp(), "collection.anki2")
        c = sqlite3.connect(col)
        c.executescript("""
            CREATE TABLE col (id integer primary key, crt integer);
            CREATE TABLE decks (id integer primary key, name text);
            CREATE TABLE cards (id integer primary key, did integer, queue integer, due integer);
            CREATE TABLE revlog (id integer primary key, cid integer, type integer);
        """)
        c.execute("INSERT INTO col VALUES (1, ?)", (int(time.time()) - 100 * 86400,))
        c.execute("INSERT INTO decks VALUES (1, 'Werkwoorden'), (2, 'Woordenschat'), (3, 'Woordenschat\x1fH5'),"
                  " (4, 'Frans')")
        c.execute("INSERT INTO cards VALUES (1, 1, 2, 99999)")  # Werkwoorden: reviewed, nothing due
        c.execute("INSERT INTO cards VALUES (2, 3, 2, 99999)")  # Woordenschat::H5 reviewed...
        c.execute("INSERT INTO cards VALUES (3, 2, 2, 0)")      # ...but Woordenschat still has a card due
        c.execute("INSERT INTO cards VALUES (4, 4, 0, 1)")      # Frans: only new cards, not reviewed today
        c.execute("INSERT INTO cards VALUES (5, 1, 0, 2)")      # a new card in Werkwoorden doesn't count as left
        start_ms = int(self.roster.day_start_ts(self.today) * 1000)
        c.execute("INSERT INTO revlog VALUES (?, 1, 1)", (start_ms + 1000,))
        c.execute("INSERT INTO revlog VALUES (?, 2, 1)", (start_ms + 2000,))
        c.commit()
        c.close()
        self.db.set_setting("anki_collection", col)
        self.assertEqual(verify_anki.finished_decks(self.today), ["Werkwoorden"])


class PlayTests(ReserveBase):
    def setUp(self):
        super().setUp()
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})
        self.finish_study()
        self.lock()  # opens the first hour (the roster's minutes over 90 are tested in test_skip.py)
        self.db.connect().execute("DELETE FROM reserve_ledger WHERE kind = 'over_plan'")

    def lock(self):
        return self.roster.lock_state(self.today)

    def test_offered_when_an_hour_opens_and_added_to_it(self):
        self.r._add(self.today, "bw_cards", 45, "90")
        p = self.lock()["play"]
        self.assertEqual((p["phase"], p["asked"], p["reserve"]), ("play", False, 45))
        self.play.extend(30)
        p = self.lock()["play"]
        self.assertEqual((p["seconds_left"], p["extra"], p["asked"], p["reserve"]), (5400, 1800, True, 15))
        with self.assertRaises(self.play.PlayError):
            self.play.extend(20)

    def test_not_now(self):
        self.play.skip_reserve()
        self.assertTrue(self.lock()["play"]["asked"])

    def test_unplayed_reserve_time_comes_back_the_next_day(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play.extend(60)
        for _ in range(360):  # 60 of the 120 minutes played
            self.play.use(self.today, 0, 10)
        self.set_now(self.now + dt.timedelta(days=1))
        self.r.refund_unplayed(self.roster.today())
        self.r.refund_unplayed(self.roster.today())
        self.assertEqual(self.r.balance(), 90, "the 60 unplayed minutes, once")

    def play_minutes(self, m):
        for _ in range(int(m * 6)):
            self.play.use(self.today, 0, 10)

    def next_day(self):
        self.set_now(self.now + dt.timedelta(days=1))
        self.r.refund_unplayed(self.roster.today())
        self.r.refund_unplayed(self.roster.today())  # settled once

    def test_her_example_played_90_of_120_gives_28_back(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play.extend(60)                       # 1 h + 1 h from the reserve: 30 left in it
        self.play_minutes(90)                      # the hour, then 30 of the added hour
        self.next_day()
        self.assertEqual(self.r.balance(), 30 + 28, "30 unplayed − 5 % = 28.5, rounded down to 28")
        self.assertIn("1.5 min fee", self.r.view()["ledger"][0]["note"])

    def test_less_than_the_hour_played_gives_all_added_time_back(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play.extend(60)
        self.play_minutes(30)                      # only half the hour itself
        self.next_day()
        self.assertEqual(self.r.balance(), 90, "the full 60 back; the unplayed 30 of the hour itself is just gone")

    def test_everything_played_gives_nothing_back(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play.extend(30)
        self.play_minutes(90)
        self.next_day()
        self.assertEqual(self.r.balance(), 60)

    def test_on_a_weekend_the_2_hours_are_played_first(self):
        self.assertEqual(self.r.settle(7200 + 1800, 3600, 7200), (28, 1.5))  # added 60, played 30 of it
        self.assertEqual(self.r.settle(5400, 3600, 7200), (60.0, 0.0))         # 90 of the 2 hours: all 60 back
        self.r.refund_unplayed(self.roster.today())
        self.set_now(dt.datetime(2026, 11, 28, 10, 0))  # a Saturday
        sat = self.roster.today()
        self.db.connect().execute("INSERT INTO play_rounds (day, round, granted_at, used, extra) VALUES (?, 0, 0, ?, ?)",
                                  (sat, 7200 + 1800, 3600))
        before = self.r.balance()
        self.set_now(dt.datetime(2026, 11, 29, 10, 0))
        self.r.refund_unplayed(self.roster.today())
        self.assertEqual(self.r.balance(), before + 28)

    def test_whole_minutes_always_rounded_down(self):
        self.assertEqual(self.r.settle(3600 - 600, 29.7 * 60), (29, 0.0), "29.7 unplayed, untouched: 29 back")
        before = self.r.balance()
        self.assertEqual(self.r._add(self.today, "bonus_task", 7.9), 7)
        self.assertEqual(self.r.balance(), before + 7)
        self.assertEqual(self.r._add(self.today, "bonus_task", 0.6), 0, "under a minute: nothing")
        self.assertEqual(self.r.use(self.today, 2.2), 3, "a cost is never rounded in your favour")
        self.assertIsInstance(self.r.balance(), int)

    def test_a_fraction_from_before_is_rounded_down_once(self):
        c = self.db.connect()
        c.execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note) VALUES (0, ?, 'refund', 28.5, '')",
                  (self.today,))
        before = sum(r[0] for r in c.execute("SELECT minutes FROM reserve_ledger"))
        self.db._migrate_whole_minutes(c)
        after = sum(r[0] for r in c.execute("SELECT minutes FROM reserve_ledger"))
        self.assertAlmostEqual(after, int(before))
        self.db._migrate_whole_minutes(c)
        self.assertAlmostEqual(sum(r[0] for r in c.execute("SELECT minutes FROM reserve_ledger")), after, msg="once")

    def test_the_ratio_holds_for_other_numbers(self):
        self.assertEqual(self.r.settle(3600 + 600, 2400), (28, 1.5))   # added 40, played 10 of it
        self.assertEqual(self.r.settle(3600 + 1200, 7200), (95.0, 5.0))  # added 120, played 20 of it
        self.assertEqual(self.r.settle(1800, 2700), (45.0, 0.0))         # under the hour: all 45 back
        self.assertEqual(self.r.settle(3600, 1800), (30.0, 0.0))         # exactly the hour: added time untouched

    def test_adding_after_play_has_started_costs_double(self):
        self.r._add(self.today, "banked", 90, "x")
        self.assertEqual(self.lock()["play"]["extend_cost"], 1)
        self.play.skip_reserve()
        self.play.extend(15)                       # not played yet: still 1:1
        self.assertEqual(self.r.balance(), 75)
        self.play_minutes(2)
        self.assertEqual(self.lock()["play"]["extend_cost"], 2)
        self.play.extend(15)                       # costs 30
        self.assertEqual(self.r.balance(), 45)
        self.assertEqual(self.lock()["play"]["seconds_left"], 3600 + 30 * 60 - 120)
        with self.assertRaises(self.play.PlayError) as cm:
            self.play.extend(30)                   # would cost 60, only 45 left
        self.assertIn("costs 60", str(cm.exception))

    def test_a_late_extension_gives_back_play_minutes_not_the_doubling(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play.skip_reserve()
        self.play_minutes(10)
        self.play.extend(30)                       # costs 60
        self.play_minutes(30)                      # 40 played in all: still within the hour
        self.next_day()
        self.assertEqual(self.r.balance(), 30 + 30, "the 30 unplayed play minutes come back, not 60")

    def test_no_extending_after_the_hour_ended(self):
        self.r._add(self.today, "banked", 90, "x")
        self.play_minutes(60)
        with self.assertRaises(self.play.PlayError):
            self.play.extend(10)

    def test_banking_a_round_once_a_day(self):
        for _ in range(360):
            self.play.use(self.today, 0, 10)
        p = self.lock()["play"]
        self.assertEqual((p["phase"], p["round"], p["can_bank"]), ("study", 1, True))
        self.play.set_bank(True)
        self.assertTrue(self.lock()["play"]["banking"])
        for t in self.play.round_tasks(self.today, 1):
            self.roster.complete(t["id"], {})
        st = self.lock()
        self.assertFalse(st["unlocked"], "Steam stays shut")
        self.assertEqual((st["play"]["round"], st["play"]["can_bank"]), (2, False), "a fresh round to open it")
        self.assertEqual(self.r.balance(), 90)
        with self.assertRaises(self.play.PlayError):
            self.play.set_bank(True)
        for t in self.play.round_tasks(self.today, 2):
            self.roster.complete(t["id"], {})
        self.assertTrue(self.lock()["unlocked"])
        self.assertEqual(self.r.balance(), 90, "booked once")

    def test_banking_can_be_undone_before_the_round_is_done(self):
        for _ in range(360):
            self.play.use(self.today, 0, 10)
        self.lock()
        self.play.set_bank(True)
        self.play.set_bank(False)
        for t in self.play.round_tasks(self.today, 1):
            self.roster.complete(t["id"], {})
        self.assertTrue(self.lock()["unlocked"])
        self.assertEqual(self.r.balance(), 0)


if __name__ == "__main__":
    unittest.main()
