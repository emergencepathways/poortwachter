"""Tests for v4: textbook practice (oefenen) one question at a time, its timer rules, italki, focus, the new default
plan and the weekday ramp. The exercise bank here is invented for the tests (the owner's textbook never enters the
repository)."""

import datetime as dt
import importlib
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base, FakeResp  # noqa: E402

BANK = {
    "format": "poortwachter-oefenen/1",
    "units": [
        {"id": "h1-o1", "chapter": 1, "section": "1.2", "title": "Opdracht 1", "pages": [10, 10], "read": [[8, 9]],
         "mode": "auto", "instruction": "Vul het juiste woord in.", "words": ["loopt", "fietst", "café"],
         "minutes": 5,
         "questions": [
             {"n": "1", "prompt": "Hij … elke dag naar zijn werk.", "type": "text", "answer": ["loopt"]},
             {"n": "2", "prompt": "Zij … naar school.", "type": "text", "answer": ["fietst / rijdt"]},
             {"n": "3", "prompt": "We drinken koffie in het …", "type": "text", "answer": ["café"]},
         ]},
        {"id": "h1-o2", "chapter": 1, "section": "1.2", "title": "Opdracht 2 | Samen", "pages": [10, 10],
         "mode": "partner", "instruction": "Interview elkaar.", "questions": []},
        {"id": "h1-o3", "chapter": 1, "section": "1.3", "title": "Opdracht 3", "pages": [11, 11], "mode": "auto",
         "instruction": "Wie zegt het?", "minutes": 4,
         "questions": [
             {"n": "1", "prompt": "Ik woon in een groot huis.", "type": "choice", "options": ["Anna", "Bram"],
              "answer": ["Anna"]},
             {"n": "2", "prompt": "Ik heb een hond.", "type": "choice", "options": ["Anna", "Bram"], "answer": ["Bram"]},
         ]},
        {"id": "h1-o4", "chapter": 1, "section": "1.4", "title": "Opdracht 4", "pages": [12, 12], "read": [[12, 12]],
         "mode": "open", "instruction": "Maak een zin met inversie.", "minutes": 6,
         "questions": [{"n": "1", "prompt": "Morgen …", "type": "sentence", "answer": ["Morgen ga ik naar huis."]}]},
        {"id": "h2-o1", "chapter": 2, "section": "2.1", "title": "Opdracht 1 | Luisteren", "pages": [20, 20],
         "mode": "listening", "audio": True, "instruction": "Luister en kies.", "minutes": 5,
         "questions": [{"n": "1", "prompt": "Waar is de man?", "type": "choice", "options": ["thuis", "op werk"],
                        "answer": ["thuis"]}]},
    ],
}


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class OefenBase(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import oefenen, pto, speech
        for m in (speech, oefenen, pto):
            importlib.reload(m)
        self.oef, self.pto = oefenen, pto
        c = self.db.connect()
        c.execute("INSERT INTO textbooks (id, name, file, pages, page_offset, created_at) VALUES (1, 'Boek', '', 40, 0, 0)")
        self.db.set_setting("active_textbook", 1)
        oefenen.import_bank(1, BANK)
        self.clock = Clock()
        self.patch = mock.patch("poortwachter.oefenen.time.time", self.clock)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def task(self):
        """Today's textbook task (a weekday has one in the plan), or another one as a bonus."""
        r = self.roster
        r.ensure_roster(r.today())
        open_ = [t for t in r.tasks_for(r.today()) if t["kind"] == "textbook" and t["status"] != "done"]
        if open_:
            return open_[0]["id"]
        return r.add_task(r.today(), next(a["id"] for a in r.activities() if a["kind"] == "textbook"), bonus=True)

    def tick(self, tid, seconds, step=10):
        """The open page's heartbeat, every `step` seconds."""
        st = None
        for _ in range(int(seconds // step)):
            self.clock.t += step
            st = self.oef.status(tid, beat=True)
        return st


class CheckTests(OefenBase):
    def test_key_checks(self):
        q = {"type": "text", "answer": ["café"], "model": ""}
        self.assertEqual(self.oef.check(q, " Café. ")["verdict"], "right")
        self.assertEqual(self.oef.check(q, "cafe")["verdict"], "accent")
        self.assertTrue(self.oef.check(q, "cafe")["correct"])
        self.assertEqual(self.oef.check(q, "kafee")["verdict"], "wrong")
        alt = {"type": "text", "answer": ["voordat / totdat"], "model": ""}
        self.assertTrue(self.oef.check(alt, "totdat")["correct"])
        self.assertTrue(self.oef.check(alt, "voordat")["correct"])
        s = {"type": "sentence", "answer": ["Morgen ga ik naar huis."], "model": ""}
        self.assertEqual(self.oef.check(s, "morgen ga ik naar huis")["verdict"], "right")
        self.assertEqual(self.oef.check(s, "Morgen ik ga naar huis.")["verdict"], "review")  # Claude decides
        self.assertEqual(self.oef.check({"type": "open", "answer": [], "model": "x"}, "iets")["verdict"], "open")

    def test_import_keeps_partner_out_and_progress(self):
        ov = self.oef.overview()
        self.assertEqual(len(ov["units"]), 5)
        self.assertEqual(ov["next"], "h1-o1")
        self.oef.set_status("h1-o1", "done")
        self.assertEqual(self.oef.overview()["next"], "h1-o3")  # h1-o2 is with a partner: never served
        self.oef.import_bank(1, BANK)  # re-import keeps progress
        self.assertEqual(self.oef.overview()["next"], "h1-o3")
        with self.assertRaises(self.oef.OefenError):
            self.oef.import_bank(1, {"units": [{"id": "x", "questions": [{"type": "nope"}]}]})


class SessionTests(OefenBase):
    def test_one_question_at_a_time_and_the_twenty_minute_rule(self):
        tid = self.task()
        st = self.oef.next_question(tid)
        self.assertEqual(st["unit"]["id"], "h1-o1")
        self.assertEqual(st["question"]["prompt"], "Hij … elke dag naar zijn werk.")
        self.assertNotIn("answer", st["question"])  # the key never goes to the browser
        self.assertEqual(st["unit"]["read"], [[8, 9]])
        r = self.oef.answer(tid, "loopt")
        self.assertTrue(r["result"]["correct"])
        self.assertEqual(r["state"]["question"]["n"], "2")
        self.oef.answer(tid, "rijdt")
        self.tick(tid, 21 * 60)  # past 20 minutes, but exercise 1 is still open
        self.assertEqual(self.roster.task(tid)["status"], "todo")
        r = self.oef.answer(tid, "cafe")
        self.assertEqual(r["unit_result"]["correct"], 3)  # the accent slip counts, with a hint
        self.assertEqual(self.roster.task(tid)["status"], "done")
        ev = self.roster.task(tid)["evidence"]
        self.assertEqual(ev["units"], ["h1-o1"])
        self.assertFalse(ev["long"])
        self.assertEqual(self.oef.overview()["units"][0]["status"], "done")

    def test_nothing_answered_cancels_the_session(self):
        tid = self.task()
        self.oef.next_question(tid)
        st = self.tick(tid, 20 * 60 + 10)
        self.assertEqual(st["voided"], 1)
        self.assertLess(st["seconds"], 60)
        self.assertEqual(self.roster.task(tid)["status"], "todo")

    def test_closing_the_page_pauses_the_timer(self):
        tid = self.task()
        self.oef.next_question(tid)
        self.tick(tid, 60)
        self.clock.t += 3600  # an hour away
        st = self.oef.status(tid, beat=True)
        self.assertLess(st["seconds"], 120)

    def test_not_possible_and_didnt_work(self):
        tid = self.task()
        self.oef.next_question(tid)
        self.oef.answer(tid, "loopt")
        st = self.oef.not_possible(tid)
        self.assertEqual(st["unit"]["id"], "h1-o3")
        self.assertEqual(st["answered"], 0)  # answers in a taken-out exercise don't count
        self.assertEqual({u["id"]: u["status"] for u in self.oef.overview()["units"]}["h1-o1"], "unsupported")
        st = self.oef.didnt_work(tid)
        self.assertEqual(st["unit"]["id"], "h1-o4")  # h1-o3 skipped today only
        self.assertEqual({u["id"]: u["status"] for u in self.oef.overview()["units"]}["h1-o3"], "open")

    def test_long_session_is_flagged_and_keeping_going_earns_a_bonus_hour(self):
        tid = self.task()
        self.oef.next_question(tid)
        for a in ("loopt", "fietst", "café"):
            self.oef.answer(tid, a)
        self.tick(tid, 20 * 60)
        self.assertEqual(self.roster.task(tid)["status"], "done")
        before = self.pto.balance()
        st = self.oef.next_question(tid)  # keep going
        self.assertEqual(st["unit"]["id"], "h1-o3")
        self.oef.answer(tid, "Anna")
        self.oef.answer(tid, "Bram")
        self.tick(tid, 21 * 60)
        self.assertEqual(self.pto.balance(), before + 1)
        self.tick(tid, 10 * 60)
        self.assertEqual(self.pto.balance(), before + 1, "once per task")

    def test_slow_session_is_marked_long(self):
        tid = self.task()
        self.oef.next_question(tid)
        self.oef.answer(tid, "loopt")
        self.oef.answer(tid, "fietst")
        self.tick(tid, 45 * 60)
        self.oef.answer(tid, "café")
        self.assertTrue(self.roster.task(tid)["evidence"]["long"])

    def test_hardcore_counts_only_seventy_percent(self):
        self.db.set_setting("textbook_hardcore", True)
        tid = self.task()
        self.oef.next_question(tid)
        for a in ("x", "y", "café"):  # 1 of 3
            self.oef.answer(tid, a)
        self.tick(tid, 21 * 60)
        self.assertEqual(self.roster.task(tid)["status"], "todo")
        self.assertEqual({u["id"]: u["status"] for u in self.oef.overview()["units"]}["h1-o1"], "retry")
        st = self.oef.next_question(tid)
        self.assertEqual(st["unit"]["id"], "h1-o3")
        self.oef.answer(tid, "Anna")
        self.oef.answer(tid, "Bram")
        self.assertEqual(self.roster.task(tid)["status"], "done")
        self.assertEqual(self.oef.overview()["next"], "h1-o1", "the failed exercise comes back")

    def test_open_answers_go_to_claude_with_the_key(self):
        self.db.set_setting("claude_api_key", "sk-test")
        self.oef.set_focus("h1-o4")
        tid = self.task()
        self.oef.next_question(tid)
        reply = {"items": [{"n": "1", "correct": False, "corrected": "Morgen ga ik naar huis.",
                            "feedback": "Inversion: the verb comes second."}], "summary": "Goed bezig."}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResp(json.dumps({"content": [{"type": "text", "text": json.dumps(reply)}]}).encode())) as up:
            r = self.oef.answer(tid, "Morgen ik ga naar huis.")
        sent = json.loads(up.call_args[0][0].data)["messages"][0]["content"]
        self.assertIn("Morgen ga ik naar huis.", sent)  # the key goes along
        self.assertEqual(r["unit_result"]["correct"], 0)
        self.assertEqual(r["unit_result"]["results"][0]["corrected"], "Morgen ga ik naar huis.")

    def test_target_never_under_twenty_minutes(self):
        self.db.set_setting("textbook_minutes", 10)
        self.assertEqual(self.oef.target_seconds(), 20 * 60)
        self.db.set_setting("textbook_minutes", 35)
        self.assertEqual(self.oef.target_seconds(), 35 * 60)


class FocusItalkiTests(OefenBase):
    def test_focus_keeps_the_book_progress(self):
        self.oef.set_focus("h1-o4")
        tid = self.task()
        self.assertEqual(self.oef.next_question(tid)["unit"]["id"], "h1-o4")
        self.oef.set_focus(None)
        self.assertEqual(self.oef.overview()["next"], "h1-o1")

    def test_planned_focus_for_a_day(self):
        r = self.roster
        tid = self.task()
        p = r.task(tid)["params"] | {"focus_unit": "h1-o3"}
        self.db.connect().execute("UPDATE tasks SET params = ? WHERE id = ?", (json.dumps(p), tid))
        self.assertEqual(self.oef.next_question(tid)["unit"]["id"], "h1-o3")

    def test_italki_replaces_the_task_and_asks_where_to_continue(self):
        tid = self.task()
        with self.assertRaises(self.oef.OefenError):
            self.oef.italki(tid, ["h1-o3"], [], "kort")
        self.oef.italki(tid, ["h1-o3"], [], "Met mijn docent heb ik opdracht drie gedaan.")
        self.assertEqual(self.roster.task(tid)["status"], "done")
        self.assertEqual({u["id"]: u["status"] for u in self.oef.overview()["units"]}["h1-o3"], "italki")
        self.assertEqual(self.oef.overview()["next"], "h1-o1", "the book stays where it was")
        tid2 = self.task()
        st = self.oef.status(tid2)
        self.assertEqual(st["resume_choice"]["italki"]["id"], "h1-o4")
        self.assertEqual(st["resume_choice"]["book"]["id"], "h1-o1")
        st = self.oef.resume(tid2, "italki")
        self.assertEqual(st["unit"]["id"], "h1-o4")

    def test_italki_by_pages(self):
        tid = self.task()
        r = self.oef.italki(tid, [], [11, 12], "We hebben pagina elf en twaalf samen gedaan.")
        self.assertEqual(r["units"], ["h1-o3", "h1-o4"])


class AudioTests(OefenBase):
    def test_listening_audio_per_exercise(self):
        self.oef.set_focus("h2-o1")
        tid = self.task()
        st = self.oef.next_question(tid)
        self.assertTrue(st["unit"]["audio"])
        self.assertFalse(st["unit"]["has_audio"])
        self.oef.save_audio("h2-o1", b"ID3" + b"\0" * 2000, "mp3")
        self.assertTrue(self.oef.status(tid)["unit"]["has_audio"])
        with self.assertRaises(self.oef.OefenError):
            self.oef.save_audio("h2-o1", b"x" * 2000, "exe")

    def test_speaking_without_whisper_offers_to_skip(self):
        tid = self.task()
        self.oef.next_question(tid)
        r = self.oef.speak(tid, b"\x1aE\xdf\xa3" + b"\0" * 4000, "webm")
        self.assertTrue(r["speech_failed"])
        self.assertIn("poortwachter-whisper-setup", r["message"])

    def test_speaking_with_whisper(self):
        from poortwachter import speech
        tid = self.task()
        self.oef.next_question(tid)
        with mock.patch.object(speech, "transcribe", return_value="loopt"):
            r = self.oef.speak(tid, b"\x1aE\xdf\xa3" + b"\0" * 4000, "webm")
        self.assertTrue(r["result"]["correct"])
        self.assertEqual(r["result"]["transcript"], "loopt")


class PlanTests(Base):
    def test_recommended_plan(self):
        r = self.roster
        kinds = lambda day: [t["kind"] for t in r.generate_tasks(day) if t["source"] == "core"]  # noqa: E731
        thu, wed, sat, sun = "2026-12-03", "2026-12-02", "2026-12-05", "2026-12-06"
        self.assertEqual(kinds(thu)[:3], ["anki", "textbook", "bw_reading"])
        self.assertIn("bw_cards", kinds(wed))
        self.assertNotIn("anki", kinds(wed))
        self.assertNotIn("textbook", kinds(sat))
        self.assertIn("bw_cards", kinds(sat))
        self.assertEqual(kinds(sun)[:2], ["anki", "bw_reading"])
        diary = [d for d in (thu, wed, sat, sun) if "bw_diary" in kinds(d)]
        self.assertEqual(len(diary), 2, "writing every other day")
        self.assertTrue(all(dt.date.fromisoformat(d).toordinal() % 2 == 0 for d in diary))
        cards = next(a for a in r.activities() if a["kind"] == "bw_cards")
        self.assertEqual(cards["params"]["cards"], 30)

    def test_changed_plans_are_left_alone(self):
        sched = self.db.get_setting("schedule")
        sched["1"]["budget"] = 70
        self.db.set_setting("schedule", sched)
        self.db.set_setting("plan_version", None)
        self.db._migrate_plan(self.db.connect())
        self.assertEqual(self.db.get_setting("schedule")["1"]["budget"], 70)
        self.assertEqual(self.db.get_setting("plan_version"), 3)


class RampTests(Base):
    def test_ramp(self):
        r = self.roster
        self.db.set_setting("ramp", {"enabled": True, "step": 5, "after": 7, "max": 120})
        days = [dt.date(2026, 12, 1) + dt.timedelta(days=i) for i in range(30)]
        weekdays = [d for d in days if d.weekday() < 5]
        for d in weekdays[:7]:
            r.settle_ramp(d.isoformat(), True)
        self.assertEqual(r.ramp_bonus(0), 0, "seven in a row: not yet")
        r.settle_ramp(weekdays[7].isoformat(), True)
        self.assertEqual(r.ramp_bonus(0), 5)
        self.assertFalse(r.settle_ramp("2026-12-12", False), "a Saturday doesn't count")
        r.settle_ramp(weekdays[8].isoformat(), True)
        self.assertEqual(r.ramp_bonus(2), 10)
        self.assertEqual(r.ramp_bonus(5), 0, "weekends stay at 45")
        r.settle_ramp(weekdays[9].isoformat(), False)
        self.assertEqual(r.ramp_bonus(0), 10, "a miss keeps the minutes reached, but restarts the count")
        for d in weekdays[10:17]:
            r.settle_ramp(d.isoformat(), True)
        self.assertEqual(r.ramp_bonus(0), 10)
        for d in weekdays[17:22]:
            r.settle_ramp(d.isoformat(), True)
        self.assertEqual(r.ramp_bonus(0), 30, "never past 120")
        self.assertEqual(sum(t["est_min"] for t in r.generate_tasks("2026-12-30")) >= 110, True)

    def test_ramp_off_changes_nothing(self):
        for i in range(12):
            self.roster.settle_ramp((dt.date(2026, 12, 1) + dt.timedelta(days=i)).isoformat(), True)
        self.assertEqual(self.roster.ramp_bonus(0), 0)


if __name__ == "__main__":
    unittest.main()


class OfflineDayTests(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import pto
        importlib.reload(pto)
        self.pto = pto

    def finish_today(self):
        r = self.roster
        r.ensure_roster(r.today())
        for t in r.tasks_for(r.today()):
            if t["counts"]:
                r.complete(t["id"], {})

    def test_a_day_with_the_computer_off_is_paused(self):
        r = self.roster
        self.pto._add("2026-11-20", 30, "test")  # 1 day 6 h banked
        self.finish_today()                       # Wednesday 25th, done
        r.ensure_roster("2026-11-26")             # planned ahead, but the computer stays off on the 26th
        self.set_now(dt.datetime(2026, 11, 27, 10, 0))
        r.ensure_roster(r.today())
        self.assertEqual(self.pto.balance(), 31, "the 25th earned an hour; the 26th neither earned nor wiped")
        self.assertEqual({t["source"] for t in r.tasks_for(r.today())} & {"carry"}, set(),
                         "nothing carries over from a day the computer was off")
        self.assertGreaterEqual(r.streak(), 1, "the streak pauses")
        self.assertEqual(next(h for h in r.history() if h["day"] == "2026-11-26")["free"], "offline")

    def test_setting_counts_it_as_missed(self):
        r = self.roster
        self.db.set_setting("offline_days", "missed")
        self.pto._add("2026-11-20", 30, "test")
        self.finish_today()
        self.set_now(dt.datetime(2026, 11, 27, 10, 0))
        r.ensure_roster(r.today())
        self.assertEqual(self.pto.balance(), 24, "the 26th was missed: the partial hours went")


class ClaudeDownTests(OefenBase):
    def http_error(self, code, message):
        import io
        import urllib.error
        body = json.dumps({"error": {"message": message}}).encode()
        return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body))

    def test_credit_error_blocks_claude_work_until_the_key_works(self):
        from poortwachter import textbook
        importlib.reload(textbook)
        self.db.set_setting("claude_api_key", "sk-test")
        self.assertTrue(textbook.claude_ok())
        with mock.patch("urllib.request.urlopen",
                        side_effect=self.http_error(400, "Your credit balance is too low to access the Anthropic API.")):
            with self.assertRaises(textbook.TextbookError):
                textbook.test_key()
        st = textbook.claude_status()
        self.assertFalse(st["ok"])
        self.assertEqual(st["kind"], "credit")
        # exercises that only Claude can check wait; the rest is still served
        self.assertTrue(self.oef.needs_claude(self.oef.unit("h1-o4")) is False)  # it has a key answer
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResp(json.dumps({"content": [{"type": "text", "text": "ok"}]}).encode())):
            textbook.test_key()
        self.assertTrue(textbook.claude_ok())

    def test_a_plain_bad_request_doesnt_block(self):
        from poortwachter import textbook
        importlib.reload(textbook)
        self.db.set_setting("claude_api_key", "sk-test")
        with mock.patch("urllib.request.urlopen", side_effect=self.http_error(400, "max_tokens: too large")):
            with self.assertRaises(textbook.TextbookError):
                textbook.test_key()
        self.assertTrue(textbook.claude_ok())

    def test_blocked_textbook_task_can_be_swapped_not_otherwise(self):
        from poortwachter import textbook
        importlib.reload(textbook)
        self.db.connect().execute("DELETE FROM bank_units")  # the old way: whole pages graded by Claude
        tid = self.task()
        self.db.set_setting("claude_api_key", "sk-test")
        with self.assertRaises(self.actions.ActionError):
            self.actions.replace_blocked(tid)  # Claude works: no swapping
        self.db.set_setting("claude_status", {"ok": False, "kind": "credit", "reason": "credit balance too low"})
        self.assertIn("credit balance", self.actions.blocked(tid))
        before = self.roster.task(tid)["est_min"]
        opts = self.actions.replacements(tid)
        self.assertTrue(opts and all(a["kind"] != "textbook" for a in opts))
        new = self.actions.replace_blocked(tid, opts[0]["id"])
        self.assertNotEqual(new["kind"], "textbook")
        self.assertGreaterEqual(new["est_min"], before - 5)
        self.assertEqual(self.roster.task(tid)["progress"]["replaced"], "Textbook — oefenen")

    def test_bank_keeps_working_while_claude_is_down(self):
        self.db.set_setting("claude_api_key", "sk-test")
        self.db.set_setting("claude_status", {"ok": False, "kind": "credit", "reason": "credit balance too low"})
        tid = self.task()
        self.assertIsNone(self.actions.blocked(tid), "exercises checked by the key can still be done")
        self.assertEqual(self.oef.next_question(tid)["unit"]["id"], "h1-o1")


class RecordingUploadTests(Base):
    """Recordings are WAV files made in the page (the app window's MediaRecorder can hand over empty files)."""

    def wav(self, seconds):
        import io
        import math
        import struct
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 10))) for i in range(16000 * seconds)))
        return buf.getvalue()

    def test_a_wav_recording_counts_by_its_length(self):
        r = self.roster
        r.ensure_roster(r.today())
        aid = next(a["id"] for a in r.activities() if a["kind"] == "recording" and a["params"].get("min_seconds") == 120)
        tid = r.add_task(r.today(), aid, bonus=True)
        short = self.actions.save_recording(tid, self.wav(5), 999, "wav")
        self.assertFalse(short["ok"])
        self.assertEqual(short["seconds"], 5, "the file's own length, not the browser's clock")
        self.assertTrue(self.actions.save_recording(tid, self.wav(121), 0, "wav")["ok"])
        with self.assertRaises(self.actions.ActionError) as cm:
            self.actions.save_recording(r.add_task(r.today(), aid, bonus=True), b"", 120, "wav")
        self.assertIn("arrived empty (0 bytes)", str(cm.exception))

    def test_chunked_upload_is_read(self):
        import http.client
        import threading
        from http.server import HTTPServer
        from poortwachter import server
        r = self.roster
        r.ensure_roster(r.today())
        aid = next(a["id"] for a in r.activities() if a["kind"] == "recording" and a["params"].get("min_seconds") == 120)
        tid = r.add_task(r.today(), aid, bonus=True)
        srv = HTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            data = self.wav(3)
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port)
            c.putrequest("POST", f"/api/tasks/{tid}/recording", skip_host=True)
            for k, v in (("Host", f"127.0.0.1:{srv.server_port}"), ("X-Poortwachter", "1"),
                         ("Transfer-Encoding", "chunked"), ("X-Ext", "wav"), ("Content-Type", "audio/wav")):
                c.putheader(k, v)
            c.endheaders()
            for i in range(0, len(data), 7000):
                part = data[i:i + 7000]
                c.send(f"{len(part):x}\r\n".encode() + part + b"\r\n")
            c.send(b"0\r\n\r\n")
            res = json.loads(c.getresponse().read())
            self.assertEqual(res["seconds"], 3, res)
        finally:
            srv.shutdown()


class ExplainLabelTests(OefenBase):
    def test_rule_shown_after_answering_and_page_labels(self):
        bank = json.loads(json.dumps(BANK))
        u = bank["units"][2]
        u["read_labels"] = ["A42"]
        u["read"] = [[42, 42]]
        u["page_labels"] = ["A43"]
        u["questions"][0]["explain"] = "Regel 4 · Inversie\nRegel: Hfst 5, p. A42"
        self.oef.import_bank(1, bank)
        self.oef.set_focus("h1-o3")
        tid = self.task()
        st = self.oef.next_question(tid)
        self.assertEqual(st["unit"]["read_labels"], ["A42"])
        self.assertNotIn("explain", st["question"], "the rule comes after answering")
        r = self.oef.answer(tid, "Bram")
        self.assertFalse(r["result"]["correct"])
        self.assertEqual(r["result"]["n"], "1")
        self.assertIn("Inversie", r["result"]["explain"])
        self.assertEqual(self.oef.overview()["units"][2]["page_labels"], ["A43"])


class BankInSetsImporterTests(OefenBase):
    def test_a_bank_in_the_sets_importer_is_imported_as_a_bank_into_that_book(self):
        from poortwachter import server

        class H:
            def json(self):
                return {"data": json.dumps(BANK)}
        self.db.connect().execute("INSERT INTO textbooks (id, name, file, pages, page_offset, created_at) "
                                  "VALUES (2, 'Tweede boek', '', 10, 0, 0)")
        import re
        out = server.api_sets_import(H(), re.match(r"(\d+)", "2"))
        self.assertEqual(out["bank"]["units"], 5)
        self.assertEqual(len(self.oef.units(2)), 5)


class OefenenNlTests(Base):
    """Oefenen.nl has no API: a timer task, with a screenshot of the results as proof (off / optional / required)."""

    PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 400

    def task(self):
        r = self.roster
        r.ensure_roster(r.today())
        aid = next(a["id"] for a in r.activities() if a["params"].get("site") == "oefenen.nl")
        return r.add_task(r.today(), aid, bonus=True)

    def run_timer(self, tid, minutes=20):
        t = next(t for t in self.roster.tasks_for(self.roster.today()) if t["id"] == tid)
        self.roster.save_progress(tid, {**t["progress"], "seconds": minutes * 60})

    NOTE = "Ik heb vandaag in de Taalklas geoefend met de woorden over werk en een gesprek bij de dokter."

    def test_the_activity_exists_with_an_optional_screenshot(self):
        a = next(a for a in self.roster.activities() if a["params"].get("site") == "oefenen.nl")
        self.assertEqual((a["kind"], a["params"]["minutes"], a["params"]["screenshot"]), ("timer", 20, "optional"))
        self.assertEqual(self.db.get_setting("oefenen_nl_screenshot"), "optional")

    def test_optional_screenshot_can_be_skipped_or_kept(self):
        tid = self.task()
        self.run_timer(tid)
        self.actions.save_screenshot(tid, self.PNG)
        self.actions.finish_timer(tid, self.NOTE)
        t = next(t for t in self.roster.tasks_for(self.roster.today()) if t["id"] == tid)
        self.assertEqual(t["status"], "done")
        self.assertTrue((self.config.PROOF_DIR / t["evidence"]["screenshot"]).exists())

    def test_required_screenshot_blocks_finishing_until_added(self):
        from poortwachter import server
        server._set_site_param("oefenen.nl", "screenshot", "required")
        tid = self.task()
        self.run_timer(tid)
        with self.assertRaises(self.actions.ActionError) as cm:
            self.actions.finish_timer(tid, self.NOTE)
        self.assertIn("screenshot", str(cm.exception))
        self.actions.save_screenshot(tid, self.PNG)
        self.actions.finish_timer(tid, self.NOTE)

    def test_only_images_are_kept(self):
        tid = self.task()
        for bad in (b"", b"%PDF-1.7" + b"\0" * 400, b"<html>" + b"\0" * 400):
            with self.assertRaises(self.actions.ActionError):
                self.actions.save_screenshot(tid, bad)
        self.assertEqual(self.actions.save_screenshot(tid, b"\xff\xd8\xff\xe0" + b"\0" * 400)["screenshot"][-4:], ".jpg")

    def test_a_timer_without_a_screenshot_rule_refuses_one(self):
        r = self.roster
        r.ensure_roster(r.today())
        aid = next(a["id"] for a in r.activities() if a["name"].startswith("Dutch news"))
        with self.assertRaises(self.actions.ActionError):
            self.actions.save_screenshot(r.add_task(r.today(), aid, bonus=True), self.PNG)

    def test_the_setting_changes_the_activity_but_not_todays_task(self):
        tid = self.task()  # made with "optional"
        from poortwachter import server
        server._set_site_param("oefenen.nl", "screenshot", "required")
        a = next(a for a in self.roster.activities() if a["params"].get("site") == "oefenen.nl")
        self.assertEqual(a["params"]["screenshot"], "required")
        self.run_timer(tid)
        self.actions.finish_timer(tid, self.NOTE)  # today keeps its rule

    def test_added_once_to_an_existing_install(self):
        c = self.db.connect()
        c.execute("DELETE FROM activities WHERE params LIKE '%oefenen.nl%'")
        self.db._migrate(c)
        self.assertFalse(any(a["params"].get("site") == "oefenen.nl" for a in self.roster.activities()),
                         "deleting it keeps it deleted")
        c.execute("DELETE FROM settings WHERE key = 'oefenen_nl_added'")
        self.db._migrate(c)
        self.assertEqual(sum(a["params"].get("site") == "oefenen.nl" for a in self.roster.activities()), 1)
