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

    def test_the_exercises_are_the_items(self):
        self.assertEqual((self.h["items"], self.h["total"], self.h["done"]), (3, 3, 0))
        with self.assertRaises(self.hw.HomeworkError):
            self.hw.create(None, book=2, units=["b-o1", "nope"])

    def test_the_task_serves_only_the_homework_with_its_own_minutes(self):
        [t] = self.go("2026-11-26")
        self.assertEqual((t["kind"], t["params"]["textbook_id"], t["params"]["share"]), ("textbook", 2, 2))
        st = self.oef.next_question(t["id"])
        self.assertEqual(st["unit"]["id"], "b-o1", "the homework's book, not the active one")
        self.assertEqual(st["target"], 20 * 60, "the homework's timer minutes")
        self.assertIsNone(st["resume_choice"])
        self.oef.answer(t["id"], "Sanne")
        st = self.oef.next_question(t["id"])
        self.assertEqual(st["unit"]["id"], "b-o3", "the partner exercise is skipped, b-o4 isn't homework")

    def test_counts_at_the_timer_and_todays_share(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")  # 1 of today's 2
        self.tick(t["id"], 21 * 60)
        self.assertEqual(self.roster.task(t["id"])["status"], "todo", "share not done yet")
        self.assertIn("1 of 2", self.oef.status(t["id"])["homework"]["check"])
        self.hw.tick_unit(self.h["id"], "b-o2", True)  # the interview, done with the teacher
        self.tick(t["id"], 10)
        self.assertEqual(self.roster.task(t["id"])["status"], "done")
        self.assertEqual(self.oef.overview(2)["units"][0]["status"], "done", "the book's own progress too")
        self.assertEqual(self.hw.get(self.h["id"])["done"], 2)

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

    def test_choose_which_homework_exercise(self):
        [t] = self.go("2026-11-26")
        st = self.oef.next_question(t["id"], focus_unit="b-o3")
        self.assertEqual(st["unit"]["id"], "b-o3")
        with self.assertRaises(self.oef.OefenError):
            self.oef.next_question(t["id"], focus_unit="b-o4")

    def test_not_replaced_by_italki_and_no_bonus_hour(self):
        [t] = self.go("2026-11-26")
        with self.assertRaises(self.oef.OefenError):
            self.oef.italki(t["id"], ["b-o1"], None, "Met mijn docent heb ik dit samen gedaan.")

    def test_next_day_asks_whats_left(self):
        [t] = self.go("2026-11-26")
        self.oef.next_question(t["id"])
        self.oef.answer(t["id"], "Sanne")
        [t2] = self.go("2026-11-27")
        self.assertEqual(t2["params"]["share"], 2, "two left on the due day")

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
