"""italki homework in numbers: it starts the day after it's added and is due the day before the next italki lesson
(a week without one); each day asks what's left divided by the working days left (rounded up), so doing more today
asks less later; the task needs its timer minutes and today's share ticked off; it is never carried over; after the
due day everything left is asked at once; closing applies from tomorrow; new words are one more item, done once
they're in Anki. The doc and its contents here are invented for the tests."""

import datetime as dt
import io
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402

DOC = """<html><body>
<h1>Classes</h1><p>Lees pagina 12-13</p><p><img src="a1.png"></p>
<h1>Vocabulary</h1><p>Fiets - bike</p><p>Snel / vlug - fast</p><p>Lees dit eerst</p>
<h1>Homework</h1><p><img src="h1.png"></p><p><img src="h2.png"><img src="h3.png"></p>
</body></html>"""


def opener_for(body):
    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    return lambda req, timeout=None: Resp(body.encode())


class HomeworkBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import actions, events, homework, pto
        self.hw, self.events, self.actions, self.pto = homework, events, actions, pto
        self.today = self.roster.today()  # Wednesday 25 November

    def lesson(self, day):
        self.events.create({"kind": "italki", "date": day, "time": "18:00"})

    def go(self, day):
        y, m, d = map(int, day.split("-"))
        self.set_now(dt.datetime(y, m, d, 10, 0))
        self.roster.ensure_roster(day)
        return [t for t in self.roster.tasks_for(day) if t["source"] == "homework"]


class DueTests(HomeworkBase):
    def test_due_the_day_before_the_next_lesson(self):
        self.lesson("2026-11-30")
        self.assertEqual(self.hw.default_due(), "2026-11-29")
        h = self.hw.create(6)
        self.assertEqual((h["start"], h["due"]), ("2026-11-26", "2026-11-29"))

    def test_a_week_without_a_lesson(self):
        self.assertEqual(self.hw.default_due(), "2026-12-02")

    def test_a_lesson_tomorrow_makes_it_due_tomorrow(self):
        self.lesson("2026-11-26")
        self.assertEqual(self.hw.default_due(), "2026-11-26")

    def test_starts_tomorrow_never_today(self):
        self.roster.ensure_roster(self.today)
        self.hw.create(3)
        self.assertEqual([t for t in self.roster.tasks_for(self.today) if t["source"] == "homework"], [])
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.create(3, due=self.today)
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.create(0)


class ShareTests(HomeworkBase):
    def test_spread_over_the_days_left(self):
        self.lesson("2026-11-30")
        h = self.hw.create(6)  # Thursday to Sunday
        [t] = self.go("2026-11-26")
        self.assertEqual((t["params"]["share"], t["kind"], t["est_min"]), (2, "timer", 20))
        self.assertIn("italki huiswerk: 2 items", t["name"])
        self.hw.tick(h["id"], 4)  # did four on Thursday
        [t] = self.go("2026-11-27")
        self.assertEqual(t["params"]["share"], 1, "2 left over Friday to Sunday")

    def test_minutes_follow_the_share(self):
        h = self.hw.create(12, due="2026-11-27")  # Thursday and Friday: 6 a day
        [t] = self.go("2026-11-26")
        self.assertEqual(t["est_min"], 60, "6 × 10 minutes")
        self.assertEqual(t["params"]["minutes"], 20, "the timer asks the set minutes")
        self.assertEqual(h["total"], 12)

    def test_free_days_dont_count(self):
        h = self.hw.create(4, due="2026-11-29")
        for day in ("2026-11-27", "2026-11-28"):
            self.db.connect().execute("INSERT INTO free_days (day, source, ts) VALUES (?, 'planned', 0)", (day,))
        self.assertEqual(self.hw.share(self.hw.get(h["id"]), "2026-11-26"), 2, "Thursday and Sunday only")
        self.assertEqual(self.go("2026-11-27"), [], "nothing on a free day")

    def test_after_the_due_day_everything_left_at_once(self):
        h = self.hw.create(5, due="2026-11-26")
        self.hw.tick(h["id"], 1)
        [t] = self.go("2026-11-28")
        self.assertEqual(t["params"]["share"], 4)

    def test_finished_homework_asks_nothing(self):
        h = self.hw.create(2, due="2026-11-28")
        self.hw.tick(h["id"], 2)
        self.assertEqual(self.go("2026-11-26"), [])


class TaskTests(HomeworkBase):
    def test_needs_the_timer_and_todays_share(self):
        h = self.hw.create(4, due="2026-11-27")
        [t] = self.go("2026-11-26")
        self.roster.save_progress(t["id"], {"seconds": 20 * 60})
        with self.assertRaises(self.actions.ActionError) as e:
            self.actions.finish_timer(t["id"], "")
        self.assertIn("0 of 2", str(e.exception))
        self.hw.tick(h["id"], 2)
        self.actions.finish_timer(t["id"], "")
        self.assertEqual(self.roster.task(t["id"])["status"], "done")

    def test_the_timer_still_counts_when_the_ticks_are_done(self):
        h = self.hw.create(2, due="2026-11-27")
        [t] = self.go("2026-11-26")
        self.hw.tick(h["id"], 2)
        self.roster.save_progress(t["id"], {"seconds": 5 * 60})
        with self.assertRaises(self.actions.ActionError):
            self.actions.finish_timer(t["id"], "")

    def test_never_carried_over(self):
        self.hw.create(6, due="2026-11-29")
        self.go("2026-11-26")  # Thursday's task left undone
        tasks = self.go("2026-11-27")
        self.assertEqual(len(tasks), 1, "only Friday's own share, not Thursday's on top")
        self.assertEqual(tasks[0]["params"]["share"], 2, "6 left over Friday to Sunday")

    def test_closing_applies_from_tomorrow(self):
        h = self.hw.create(6, due="2026-11-29")
        [t] = self.go("2026-11-26")
        self.hw.close(h["id"])
        self.assertIn(t["id"], [x["id"] for x in self.roster.tasks_for("2026-11-26")], "today's task stays")
        self.assertEqual(self.go("2026-11-27"), [])

    def test_two_homeworks_two_tasks(self):
        self.hw.create(2, due="2026-11-26")
        self.hw.create(3, due="2026-11-28", title="Brief")
        tasks = self.go("2026-11-26")
        self.assertEqual(sorted(t["params"]["share"] for t in tasks), [1, 2])


class VocabTests(HomeworkBase):
    def anki_notes(self, *fields):
        path = os.path.join(self.tmp, "collection.anki2")
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE IF NOT EXISTS notes (id integer primary key, flds text)")
        for f in fields:
            c.execute("INSERT INTO notes (flds) VALUES (?)", (f,))
        c.commit()
        c.close()
        self.db.set_setting("anki_collection", path)

    def test_words_are_one_more_item_done_once_in_anki(self):
        self.anki_notes("<b>de fiets</b>\x1fbike")
        h = self.hw.create(2, due="2026-11-27", vocab=["Fiets - bike", "Snel / vlug - fast"])
        self.assertEqual((h["total"], h["vocab_ok"]), (3, 0), "snel isn't in Anki yet")
        self.anki_notes("vlug\x1ffast")
        self.assertEqual(self.hw.check_anki(h["id"]), 1, "one form of each word is enough")
        self.assertEqual(self.hw.get(h["id"])["done_total"], 1)

    def test_words_alone_are_homework_too(self):
        h = self.hw.create(0, vocab=["Fiets - bike"])
        self.assertEqual(h["total"], 1)

    def test_anki_import_file(self):
        h = self.hw.create(1, vocab=[["Fiets", "bike"]])
        text = self.hw.anki_file(h["id"])
        self.assertIn("#deck:italki\n", text)
        self.assertIn("#notetype:Basic (and reversed card)\n", text)
        self.assertTrue(text.endswith("Fiets\tbike\n"))


class DocTests(HomeworkBase):
    def setUp(self):
        super().setUp()
        self.db.set_setting("italki_homework", {"doc": "https://docs.google.com/document/d/"
                                                       "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit?tab=t.0"})

    def test_reads_screenshots_under_homework_and_words_under_vocabulary(self):
        found = self.hw.parse_doc(DOC)
        self.assertEqual(found["images"], 3, "the screenshot under Classes isn't homework")
        self.assertEqual(found["vocab"], [["Fiets", "bike"], ["Snel / vlug", "fast"]])
        self.assertEqual(found["headings"], ["Classes", "Vocabulary", "Homework"])

    def test_without_a_homework_heading_every_screenshot_counts(self):
        self.assertEqual(self.hw.parse_doc('<html><p><img src="x"></p><p><img src="y"></p></html>')["images"], 2)

    def test_only_whats_new_is_suggested(self):
        s = self.hw.check_doc(opener_for(DOC))
        self.assertEqual((s["new_images"], len(s["new_vocab"])), (3, 2))
        self.hw.create(3, vocab=s["new_vocab"])
        self.hw.mark_doc_seen()
        more = DOC.replace("</body>", '<p><img src="h4.png"></p></body>').replace(
            "<p>Lees dit eerst</p>", "<p>Lees dit eerst</p><p>Trein - train</p>")
        s = self.hw.check_doc(opener_for(more))
        self.assertEqual((s["new_images"], s["new_vocab"]), (1, [["Trein", "train"]]))
        self.assertIsNotNone(self.hw.view()["suggestion"])

    def test_a_doc_that_isnt_shared(self):
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.check_doc(opener_for('<html><a href="https://accounts.google.com/signin">Sign in</a></html>'))

    def test_only_google_docs_links(self):
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.export_url("https://example.com/doc")
        self.assertEqual(self.hw.export_url("https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123/edit"),
                         "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123/export?format=html")


if __name__ == "__main__":
    unittest.main()
