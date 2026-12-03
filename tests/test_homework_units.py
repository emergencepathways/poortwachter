"""italki homework made of exercises from a textbook's exercise bank (a second book, not the active one): each exercise
is an item; the day's task is a textbook task serving only those exercises, with the homework's own minutes, and
counts once its timer has run and today's share is done; doing an exercise ticks it off (and in the book's own
progress); partner exercises are ticked by hand; "Not possible" takes one out. The book here is invented."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_v4 import OefenBase  # noqa: E402

BOOK2 = {
    "format": "poortwachter-oefenen/1", "page_offset": -1,
    "units": [
        {"id": "b-o1", "chapter": 1, "section": "1.2", "title": "Opdracht 1", "pages": [26], "mode": "auto",
         "minutes": 5, "instruction": "Wie zegt het?",
         "questions": [{"n": "1", "prompt": "Ik heb een kat.", "type": "choice", "options": ["Sanne", "Tom"],
                        "answer": ["Sanne"]}]},
        {"id": "b-o2", "chapter": 1, "section": "1.2", "title": "Opdracht 2 | Samen", "pages": [26],
         "mode": "partner", "instruction": "Interview elkaar.", "questions": []},
        {"id": "b-o3", "chapter": 1, "section": "1.6", "title": "Opdracht 3", "pages": [34], "mode": "auto",
         "minutes": 6, "instruction": "Kies de conjunctie.",
         "questions": [{"n": "1", "prompt": "Ik blijf thuis, … het regent.", "type": "choice",
                        "options": ["omdat", "want"], "answer": ["want"]}]},
        {"id": "b-o4", "chapter": 1, "section": "1.7", "title": "Opdracht 4", "pages": [39], "mode": "auto",
         "minutes": 4, "instruction": "Kies het woord.",
         "questions": [{"n": "1", "prompt": "In de winter drink ik graag warme …", "type": "choice",
                        "options": ["thee", "tafel"], "answer": ["thee"]}]},
    ],
}


class UnitHomeworkTests(OefenBase):
    def setUp(self):
        super().setUp()
        from poortwachter import homework
        self.hw = homework
        self.db.connect().execute(
            "INSERT INTO textbooks (id, name, file, pages, page_offset, created_at) VALUES (2, 'Boek 2', '', 300, 0, 0)")
        self.oef.import_bank(2, BOOK2)
        # Wednesday 25 Nov: homework of three exercises (one with a partner), due Friday
        self.h = self.hw.create(None, due="2026-11-27", book=2, units=["b-o1", "b-o2", "b-o3"])

    def go(self, day):
        y, m, d = map(int, day.split("-"))
        self.set_now(dt.datetime(y, m, d, 10, 0))
        self.roster.ensure_roster(day)
        return [t for t in self.roster.tasks_for(day) if t["source"] == "homework"]

    def fills(self, day):
        return [t for t in self.roster.tasks_for(day) if t["source"] == "homework_fill"]

    def test_the_exercises_are_the_items(self):
        self.assertEqual((self.h["items"], self.h["total"], self.h["done"]), (3, 3, 0))
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.create(None, book=2, units=["b-o1", "nope"])

    def test_twenty_minutes_a_day_from_the_day_after(self):
        self.assertEqual(self.go("2026-11-25"), [], "it starts tomorrow")
        [t] = self.go("2026-11-26")
        self.assertEqual((t["name"], t["kind"], t["est_min"], t["params"]["minutes"]), ("italki huiswerk", "textbook", 20, 20))
        st = self.oef.next_question(t["id"])
        self.assertEqual((st["unit"]["id"], st["target"]), ("b-o1", 20 * 60))
        self.assertIsNone(st["resume_choice"])
        self.oef.answer(t["id"], "Sanne")
        self.assertEqual(self.oef.next_question(t["id"])["unit"]["id"], "b-o3", "in order; the partner exercise isn't served")

    def test_counts_at_the_timer_and_an_answer(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")
        self.tick(t["id"], 19 * 60)
        self.assertEqual(self.roster.task(t["id"])["status"], "todo")
        self.oef.next_question(t["id"])  # b-o3 open: finish it first
        self.tick(t["id"], 2 * 60)
        self.assertEqual(self.roster.task(t["id"])["status"], "todo", "an exercise is half done")
        self.oef.answer(t["id"], "want")
        self.assertEqual(self.roster.task(t["id"])["status"], "done")
        self.assertEqual(self.oef.overview(2)["units"][0]["status"], "done", "the book's own progress too")

    def test_the_earliest_due_homework_comes_first_across_books(self):
        self.hw.create(None, due="2026-11-26", book=1, units=["h1-o3"])  # from the other book, due sooner
        [t] = self.go("2026-11-26")
        st = self.oef.next_question(t["id"])
        self.assertEqual((st["unit"]["id"], st["unit"]["textbook_id"]), ("h1-o3", 1))
        self.oef.answer(t["id"], "Anna")
        self.oef.answer(t["id"], "Bram")
        st = self.oef.next_question(t["id"])
        self.assertEqual((st["unit"]["id"], st["unit"]["textbook_id"]), ("b-o1", 2))

    def test_all_done_early_fills_the_rest_with_reading_and_flashcards(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")
        self.tick(t["id"], 4 * 60)
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "want")  # nothing left after about 4 minutes
        self.assertEqual(self.roster.task(t["id"])["status"], "done")
        f = self.fills("2026-11-26")
        self.assertEqual(sum(x["est_min"] for x in f), 15, "20 planned − 4 used, down to 5s")
        kinds = {x["kind"]: x["est_min"] for x in f}
        self.assertGreater(kinds.get("bw_reading", 0), kinds.get("anki", 0), "mostly reading")
        self.assertTrue(all(x["counts"] for x in f))
        st = self.oef.status(t["id"])
        self.assertEqual(st["homework"]["message"], "Alles klaar! Boek een nieuwe italki-les.")

    def test_no_flashcards_after_an_anki_deck_bonus(self):
        self.db.connect().execute("INSERT INTO reserve_ledger (day, kind, minutes, note, ts) "
                                  "VALUES ('2026-11-26', 'anki_deck', 15, 'Deck', 0)")
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "want")
        self.assertEqual([(x["kind"], x["est_min"]) for x in self.fills("2026-11-26")], [("bw_reading", 20)])

    def test_nothing_left_means_no_task(self):
        self.hw.close(self.h["id"])
        self.assertEqual(self.go("2026-11-26"), [])

    def test_plan_the_homework_time_up_to_90(self):
        self.set_now(dt.datetime(2026, 11, 25, 10, 0))
        self.roster.ensure_roster("2026-11-27")
        [t] = [x for x in self.roster.tasks_for("2026-11-27") if x["source"] == "homework"]
        self.assertEqual(self.hw.set_minutes(t["id"], 60)["est_min"], 60)
        for bad in (10, 95):
            with self.assertRaises(self.hw.HomeworkError):
                self.hw.set_minutes(t["id"], bad)
        [today] = self.go("2026-11-26")
        self.assertEqual(self.hw.set_minutes(today["id"], 30)["params"]["minutes"], 30, "today: up is fine")
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.set_minutes(today["id"], 20)

    def test_days_ahead_follow_the_homework(self):
        self.set_now(dt.datetime(2026, 11, 25, 10, 0))
        self.roster.ensure_roster("2026-11-28")
        self.assertEqual(len([x for x in self.roster.tasks_for("2026-11-28") if x["source"] == "homework"]), 1)
        self.hw.close(self.h["id"])
        self.assertEqual([x for x in self.roster.tasks_for("2026-11-28") if x["source"] == "homework"], [])

    def test_go_back_to_a_finished_exercise(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Tom")  # wrong, then done
        st = self.oef.next_question(t["id"], focus_unit="2|b-o1")
        self.assertEqual(st["unit"]["id"], "b-o1", "redo is allowed")
        self.oef.answer(t["id"], "Sanne")
        self.assertEqual(self.oef.next_question(t["id"])["unit"]["id"], "b-o3", "never served again by itself")
        page = self.hw.teacher_html(self.h["id"])
        self.assertIn('<span class="ans">Tom</span>', page, "the teacher sees the first answers")
        self.assertEqual(self.hw.answers(self.h["id"])["units"][0]["questions"][0]["given"], "Sanne", "the app: latest")
        with self.assertRaises(self.oef.OefenError):
            self.oef.next_question(t["id"], focus_unit="2|b-o4")

    def test_only_partner_exercises_are_ticked_by_hand(self):
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.tick_unit(self.h["id"], "b-o1", True)
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.tick(self.h["id"], 3)
        h = self.hw.tick_unit(self.h["id"], "b-o2", True)
        self.assertEqual(h["done"], 1)
        self.assertEqual(self.hw.tick_unit(self.h["id"], "b-o2", False)["done"], 0)

    def test_not_possible_takes_an_exercise_out(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.not_possible(t["id"])
        h = self.hw.get(self.h["id"])
        self.assertEqual((h["items"], h["done"]), (2, 0))

    def test_not_replaced_by_italki_and_no_swap(self):
        [t] = self.go("2026-11-26")
        with self.assertRaises(self.oef.OefenError):
            self.oef.italki(t["id"], ["b-o1"], None, "Met mijn docent heb ik dit samen gedaan.")
        from poortwachter import actions
        self.assertIsNone(actions.blocked(t["id"]))

    def test_the_card_lists_the_exercises(self):
        v = self.hw.view("2026-11-25")["homework"][0]
        self.assertEqual(v["book_name"], "Boek 2")
        self.assertEqual([(u["id"], u["manual"]) for u in v["unit_list"]],
                         [("b-o1", False), ("b-o2", True), ("b-o3", False)])

    def test_answers_with_corrections_for_the_app(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Tom")  # wrong: the key says Sanne
        self.oef.next_question(t["id"])
        a = self.hw.answers(self.h["id"])
        o1 = a["units"][0]
        q = o1["questions"][0]
        self.assertEqual((q["given"], q["correct"], q["expected"]), ("Tom", False, "Sanne"))
        self.assertEqual(o1["score"], {"correct": 0, "total": 1})
        self.assertEqual((a["answered"], a["questions"], a["correct"], a["scored"]), (1, 2, 0, 1))
        self.assertIsNone(a["units"][2]["questions"][0]["given"], "not answered yet")
        self.assertEqual([u["id"] for u in a["units"]], ["b-o1", "b-o2", "b-o3"], "the book's order")

    def test_an_open_exercise_shows_what_is_answered_so_far(self):
        self.oef.import_bank(2, {**BOOK2, "units": [BOOK2["units"][0] | {"questions": BOOK2["units"][0]["questions"] + [
            {"n": "2", "prompt": "Ik heb een hond.", "type": "choice", "options": ["Sanne", "Tom"], "answer": ["Tom"]}]},
            *BOOK2["units"][1:]]})
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")  # question 1 of 2: the exercise is still open
        u = self.hw.answers(self.h["id"])["units"][0]
        self.assertEqual((u["status"], u["questions"][0]["given"], u["questions"][1]["given"]), ("busy", "Sanne", None))

    def test_the_teachers_copy_has_the_answers_as_given_and_no_corrections(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Tom")
        self.hw.tick_unit(self.h["id"], "b-o2", True)
        page = self.hw.teacher_html(self.h["id"])
        self.assertIn("Ik heb een kat.", page)
        self.assertIn('<span class="ans">Tom</span>', page)
        self.assertNotIn("Sanne</span>", page.split("<div id=\"doc\">")[1].replace("(Sanne / Tom)", ""),
                         "the key's answer isn't shown as an answer")
        doc = page.split("<div id=\"doc\">")[1].split("<script>")[0]
        for word in ("✓", "✗", "Sleutel", "Juist", "right"):
            self.assertNotIn(word, doc)
        self.assertIn("Gedaan met de docent.", page)
        self.assertIn("1 van 2 vragen beantwoord", page)

    def test_only_for_homework_from_a_book(self):
        h = self.hw.create(3, due="2026-11-27")
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.teacher_html(h["id"])



if __name__ == "__main__":
    unittest.main()
