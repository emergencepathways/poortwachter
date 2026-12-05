"""italki homework: a checklist of exercises, spread over the days until the next lesson.

- Homework is added by hand or from the teacher's Google Doc (shared by link): Poortwachter reads the doc's text
  export, counts the screenshots under its homework heading and picks up "woord - word" lines under its vocabulary
  heading. What it finds is only a suggestion: the owner confirms the number of exercises (one exercise can take
  two screenshots) before anything is asked.
- It is asked from the next day on, up to the due day: by default the day before the next italki lesson in the
  calendar (a week when none is planned). Each morning today's share is worked out again: what's left divided by
  the days left (free days not counted), so ticking off more today means less later. After the due day whatever
  is left is asked at once.
- Today's task is a timer task (`params.homework`): it counts once the timer has run for the set minutes AND
  today's share of exercises is ticked off. It is never carried over: the next day gets a fresh share.
- The new words are one more item on the checklist. They're ticked off by themselves once they're in Anki (any
  deck); Poortwachter offers them as a file Anki can import.
- Closing homework (done in class, or the teacher dropped it) applies from the next day: today's task stays.
- Homework can also be exercises from a textbook's exercise bank (`book` + `units`): then each exercise is one item,
  the day's task is a textbook task that serves only those exercises (oefenen, checked against the key), and an
  exercise ticks itself off once it's done there (also in that book's own progress). Exercises that can't be served
  (with a partner or teacher) are ticked by hand; "Not possible" takes an exercise out of the homework.
"""

import datetime as dt
import html
import json
import re
import time
import urllib.error
import urllib.request

from . import db, roster

MAX_ITEMS = 60
FETCH_TIMEOUT = 20


class HomeworkError(Exception):
    pass


def settings():
    return {**db.DEFAULT_SETTINGS["italki_homework"], **(db.get_setting("italki_homework") or {})}


def _add(day, n):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def _unit_states(h):
    """For homework from a textbook's bank: (unit ids that count, ids done). Done = finished in Poortwachter (or
    ticked by hand when it can't be served); taken out ("not possible") = not counted any more."""
    from . import oefenen
    units = h["units"]
    st = {r["unit_id"]: r["status"] for r in db.connect().execute(
        "SELECT unit_id, status FROM unit_state WHERE textbook_id = ?", (h["book"],))}
    counted = [u for u in units if st.get(u) != "unsupported"]
    done = {u for u in counted if st.get(u) in ("done", "italki") or u in h["ticked"]}
    return counted, done


def _row(r):
    h = dict(r)
    h["vocab"] = json.loads(h["vocab"] or "[]")
    h["units"] = json.loads(h.get("units") or "[]")
    h["ticked"] = json.loads(h.get("ticked") or "[]")
    if h["units"]:
        counted, done = _unit_states(h)
        h["items"], h["done"] = len(counted), len(done)
        h["units_done"] = sorted(done)
    h["total"] = h["items"] + (1 if h["vocab"] else 0)
    h["done_total"] = min(h["done"], h["items"]) + (1 if h["vocab"] and h["vocab_ok"] else 0)
    h["left"] = max(0, h["total"] - h["done_total"])
    return h


def get(hid):
    r = db.connect().execute("SELECT * FROM homework WHERE id = ?", (hid,)).fetchone()
    if not r:
        raise HomeworkError("No such homework.")
    return _row(r)


def open_on(day):
    """Homework that is asked on `day`: started, not closed, with something left."""
    rows = db.connect().execute("SELECT * FROM homework WHERE start <= ? AND (closed IS NULL OR closed > ?) "
                                "ORDER BY due, id", (day, day)).fetchall()
    return [h for h in map(_row, rows) if h["left"] > 0]


def current(day=None):
    """Everything not closed and not finished (including homework that starts tomorrow), for the page."""
    day = day or roster.today()
    rows = db.connect().execute("SELECT * FROM homework WHERE closed IS NULL OR closed > ? ORDER BY due, id",
                                (day,)).fetchall()
    return [h for h in map(_row, rows) if h["left"] > 0 or h["start"] > day]


# ---------------------------------------------------------------- dates


def next_lesson(after):
    """The first day after `after` with an italki lesson in the calendar (within three weeks), or None."""
    from . import events
    for i in range(1, 22):
        d = _add(after, i)
        if any(e.get("kind") == "italki" for e in events.for_day(d)):
            return d
    return None


def default_due(today=None):
    today = today or roster.today()
    start = _add(today, 1)
    lesson = next_lesson(today)
    return max(start, _add(lesson, -1)) if lesson else _add(start, 6)


def _off(day):
    """No homework asked: a free day, or a vacation day (vacation.py: no requirement, nothing carried over)."""
    from . import pto, vacation
    return pto.is_free(day) or vacation.on(day)


def _work_days(start, end):
    days, d = [], start
    while d <= end:
        if not _off(d):
            days.append(d)
        d = _add(d, 1)
    return days


def share(h, day):
    """How many items `day` asks: what's left over the working days from `day` to the due day."""
    if h["left"] <= 0:
        return 0
    if day > h["due"]:
        return h["left"]
    days = _work_days(day, h["due"]) or [day]
    return -(-h["left"] // len(days))


# ---------------------------------------------------------------- changing it


def _vocab(pairs):
    out = []
    for p in pairs or []:
        if isinstance(p, str):
            m = re.match(r"^\s*(.+?)\s+[-–—=:]\s+(.+?)\s*$", p)
            p = [m.group(1), m.group(2)] if m else None
        if p and len(p) == 2 and str(p[0]).strip() and str(p[1]).strip():
            out.append([str(p[0]).strip()[:80], str(p[1]).strip()[:120]])
    return out[:80]


def create(items, due=None, title="", vocab=None, book=None, units=None):
    today = roster.today()
    start = _add(today, 1)
    vocab = _vocab(vocab)
    if units:
        from . import oefenen
        try:
            book = int(book)
        except (TypeError, ValueError):
            raise HomeworkError("Which textbook are the exercises from?") from None
        known = {u["id"] for u in oefenen.units(book)}
        units = list(dict.fromkeys(str(u) for u in units))
        if not units or any(u not in known for u in units):
            raise HomeworkError("Some of those exercises aren't in that textbook's exercise bank.")
        items = len(units)
    try:
        items = int(items)
    except (TypeError, ValueError):
        raise HomeworkError("How many exercises? Give a number.") from None
    if items < 0 or items > MAX_ITEMS or (items == 0 and not vocab):
        raise HomeworkError(f"Between 1 and {MAX_ITEMS} exercises (or 0 with new words).")
    due = due or default_due(today)
    try:
        dt.date.fromisoformat(due)
    except ValueError:
        raise HomeworkError("The due day isn't a date.") from None
    if due < start:
        raise HomeworkError("Homework starts tomorrow, so it can be due tomorrow at the earliest.")
    if due > _add(today, 28):
        raise HomeworkError("Due within four weeks, please.")
    cur = db.connect().execute(
        "INSERT INTO homework (created, start, due, title, items, vocab, book, units) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (time.time(), start, due, (title or "").strip()[:120], items, json.dumps(vocab, ensure_ascii=False),
         book if units else None, json.dumps(units or [])))
    db.log("homework", f"added: {items} exercises{f', {len(vocab)} words' if vocab else ''}, due {due}")
    check_anki(cur.lastrowid)
    sync_days()
    return get(cur.lastrowid)


def tick(hid, done):
    """Set how many exercises are done (ticking off or back). Anything can be ticked any day."""
    h = get(hid)
    if h["units"]:
        raise HomeworkError("These exercises tick themselves off when you do them in Poortwachter.")
    done = max(0, min(int(done), h["items"]))
    db.connect().execute("UPDATE homework SET done = ? WHERE id = ?", (done, hid))
    return get(hid)


def tick_unit(hid, unit_id, on):
    """Homework from a textbook: an exercise that can't be served here (with a partner or your teacher) is ticked by
    hand. The others are checked against the key, so they only tick themselves off."""
    from . import oefenen
    h = get(hid)
    if unit_id not in h["units"]:
        raise HomeworkError("That exercise isn't part of this homework.")
    u = oefenen.unit(unit_id, h["book"])
    if not u or u["mode"] not in oefenen.NOT_SERVED:
        raise HomeworkError("Do this exercise in Poortwachter: it's checked against the key and ticks itself off.")
    ticked = [x for x in h["ticked"] if x != unit_id] + ([unit_id] if on else [])
    db.connect().execute("UPDATE homework SET ticked = ? WHERE id = ?", (json.dumps(ticked), hid))
    return get(hid)


def open_units(h):
    """The homework's exercises still to do that Poortwachter can serve, in the book's order."""
    from . import oefenen
    st = oefenen.states(h["book"])
    want = set(h["units"])
    return [u for u in oefenen.units(h["book"]) if u["id"] in want and u["mode"] not in oefenen.NOT_SERVED
            and (st.get(u["id"]) or {}).get("status") not in oefenen.CLOSED]


def change_due(hid, due):
    h = get(hid)
    today = roster.today()
    dt.date.fromisoformat(due)
    if due < max(h["start"], today) or due > _add(today, 28):
        raise HomeworkError("Pick a day from today (or the start day) up to four weeks ahead.")
    db.connect().execute("UPDATE homework SET due = ? WHERE id = ?", (due, hid))
    return get(hid)


def close(hid):
    """Done in class or dropped: nothing more is asked from tomorrow (today's task stays, so today can't weaken)."""
    get(hid)
    tomorrow = _add(roster.today(), 1)
    db.connect().execute("UPDATE homework SET closed = ? WHERE id = ?", (tomorrow, hid))
    db.log("homework", f"#{hid} closed from {tomorrow}")
    sync_days()


# ---------------------------------------------------------------- today's task


REVIEW_MAX = 90       # a day's homework time can be planned up to this
ALL_DONE = "Alles klaar! Boek een nieuwe italki-les."


def review_queue(day=None):
    """The homework exercises still to do, as they need to be done: the earliest-due homework first, each in its
    book's order. [(book id, unit)], without exercises that are done, taken out, or done with the teacher."""
    from . import oefenen
    day = day or roster.today()
    out = []
    rows = db.connect().execute("SELECT * FROM homework WHERE units != '[]' AND start <= ? "
                                "AND (closed IS NULL OR closed > ?) ORDER BY due, id", (day, day)).fetchall()
    for h in map(_row, rows):
        st = oefenen.states(h["book"])
        want = set(h["units"])
        for u in oefenen.units(h["book"]):
            if u["id"] in want and u["mode"] not in oefenen.NOT_SERVED \
                    and (st.get(u["id"]) or {}).get("status") not in oefenen.CLOSED \
                    and not any(b == h["book"] and x["id"] == u["id"] for b, x in out):
                out.append((h["book"], u))
    return out


def has_review(day):
    """Whether `day` gets the italki homework task: homework from a book that has started by then, with exercises
    left (as things stand now). Not on free days or vacation days."""
    return not _off(day) and bool(review_queue(day))


def review_row(day, minutes=None, position=900):
    s = settings()
    m = max(int(s["minutes"]), min(int(minutes or s["minutes"]), REVIEW_MAX))
    q = review_queue(day)
    return {"day": day, "activity_id": None, "name": "italki huiswerk", "category": "writing", "kind": "textbook",
            "source": "homework", "position": position, "est_min": m,
            "params": {"homework_review": True, "minutes": m, "textbook_id": q[0][0] if q else None}}


def _review_task(day):
    return db.connect().execute("SELECT id, status, progress FROM tasks WHERE day = ? AND source = 'homework' "
                                "AND kind = 'textbook'", (day,)).fetchone()


def sync_days():
    """After homework changes: the days ahead (not started yet) get the homework task while there are exercises
    left, and lose it when there aren't. A day whose homework time was planned keeps that time."""
    conn = db.connect()
    for r in conn.execute("SELECT day FROM rosters WHERE day > ? AND frozen = 0", (roster.today(),)).fetchall():
        t = _review_task(r["day"])
        want = has_review(r["day"])
        if want and not t:
            roster._insert_task(review_row(r["day"]))
        elif not want and t and t["status"] != "done":
            conn.execute("DELETE FROM tasks WHERE id = ?", (t["id"],))


def set_minutes(task_id, minutes):
    """Plan a day's homework time: from the set minutes up to 90. Today's can only go up (today never weakens)."""
    t = roster.task(task_id)
    if not t or t["source"] != "homework" or not t["params"].get("homework_review"):
        raise HomeworkError("That isn't an italki homework task.")
    s = settings()
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        raise HomeworkError("Minutes, please.") from None
    if m < int(s["minutes"]) or m > REVIEW_MAX:
        raise HomeworkError(f"Between {s['minutes']} and {REVIEW_MAX} minutes.")
    today = roster.today()
    if t["day"] < today or t["status"] == "done":
        raise HomeworkError("That day is over.")
    if t["day"] == today and m < t["est_min"]:
        raise HomeworkError("Today's homework time can only go up.")
    p = dict(t["params"], minutes=m)
    db.connect().execute("UPDATE tasks SET est_min = ?, params = ? WHERE id = ?", (m, json.dumps(p), task_id))
    if t["day"] > today:
        roster.mark_edited(t["day"])
    return roster.task(task_id)


def add_today(day):
    """Called when today's roster is frozen. Homework from a book: one "italki huiswerk" task (20 minutes, or what
    was planned), only while exercises are left. Checklist homework (no exercises): a task per homework with today's
    share. Nothing on free days or vacation days."""
    conn = db.connect()
    t = _review_task(day)
    if _off(day) or not review_queue(day):
        if t and t["status"] != "done":
            conn.execute("DELETE FROM tasks WHERE id = ?", (t["id"],))
    elif not t:
        roster._insert_task(review_row(day))
    if _off(day):
        return []
    s = settings()
    ids = []
    for i, h in enumerate(open_on(day)):
        if h["units"]:
            continue  # served by the italki huiswerk task
        n = share(h, day)
        if n <= 0:
            continue
        label = f"{n} item{'s' if n != 1 else ''}"
        ids.append(roster._insert_task({
            "day": day, "activity_id": None, "name": f"italki huiswerk: {label}"
                                                     + (f" ({h['title']})" if h["title"] else ""),
            "category": "writing", "kind": "timer", "source": "homework", "position": 900 + i,
            "est_min": max(int(s["minutes"]), n * int(s["min_per_item"])),
            "params": {"minutes": int(s["minutes"]), "homework": h["id"], "share": n,
                       "start_done": h["done_total"], "url": s["doc"] or "", "site": "the homework doc"}}))
    return ids


def fill_after_review(t, seconds):
    """All the homework is done before the planned time: the minutes left become reading and flashcards (mostly
    reading; no flashcards once an Anki deck bonus came in today). Rounded to 5 minutes; under 5 nothing is added.
    The day's study time doesn't shrink: these are required tasks."""
    import random
    left = int(t["params"].get("minutes") or t["est_min"]) - int(seconds // 60)
    left = (left // 5) * 5
    if left < 5:
        return []
    conn = db.connect()
    deck_bonus = conn.execute("SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = 'anki_deck' LIMIT 1",
                              (t["day"],)).fetchone()
    rng = random.Random(f"{t['day']}#{t['id']}")
    reading = left if deck_bonus or left < 10 else max(5, min(left - 5, int(round(left * rng.uniform(0.6, 0.8) / 5) * 5)))
    cards = left - reading
    acts = {a["kind"]: a for a in roster.activities() if a["kind"] in ("bw_reading", "anki")}
    today_tasks = roster.tasks_for(t["day"])
    ids = []
    if reading and "bw_reading" in acts:
        a = acts["bw_reading"]
        before = sum(int(x["params"].get("minutes") or 0) for x in today_tasks
                     if x["kind"] == "bw_reading" and x["counts"])
        ids.append(roster._insert_task({
            "day": t["day"], "activity_id": a["id"], "name": f"Lezen in Boekenwurm: {reading} minuten extra",
            "category": a["category"], "kind": "bw_reading", "source": "homework_fill", "position": 950,
            "est_min": reading, "params": {"pages": 0, "minutes": before + reading, "at_level": True,
                                           "extra": reading}}))
    elif reading:
        cards += reading
    if cards and "anki" in acts:
        a = acts["anki"]
        before = sum(int(x["params"].get("reviews") or 0) for x in today_tasks if x["kind"] == "anki" and x["counts"])
        ids.append(roster._insert_task({
            "day": t["day"], "activity_id": a["id"], "name": f"Anki: {cards} minuten extra",
            "category": a["category"], "kind": "anki", "source": "homework_fill", "position": 951,
            "est_min": cards, "params": {**a["params"], "reviews": before + cards * 3, "extra": cards}}))
    if ids:
        db.log("homework", f"{t['day']}: homework done after {int(seconds // 60)} min; {left} min filled "
                           f"({reading} reading, {cards} flashcards)")
    return ids


def task_check(t):
    """Whether today's share is ticked off (for finish_timer). Returns an error message or None."""
    p = t["params"]
    try:
        h = get(p["homework"])
    except HomeworkError:
        return None
    check_anki(h["id"])
    h = get(h["id"])
    need = min(h["total"], p["start_done"] + p["share"])
    if h["done_total"] >= need:
        return None
    return (f"Tick off today's homework first: {h['done_total'] - p['start_done']} of {p['share']} "
            f"item{'s' if p['share'] != 1 else ''} done today.")


# ---------------------------------------------------------------- words into Anki


def _dutch_forms(word):
    forms = [re.sub(r"^(de|het|een)\s+", "", w.strip().lower()).strip(" .!?") for w in re.split(r"[/,;]", word)]
    return [f for f in forms if f]


def check_anki(hid):
    """The words count as done once each one (any of its forms, e.g. "koppig / eigenwijs") is in an Anki note."""
    from . import verify_anki
    h = get(hid)
    if not h["vocab"] or h["vocab_ok"]:
        return h["vocab_ok"]
    try:
        found = verify_anki.notes_with_words([f for d, _ in h["vocab"] for f in _dutch_forms(d)])
    except Exception:  # noqa: BLE001 - Anki may be missing or busy; the words simply stay to do
        return 0
    ok = all(any(f in found for f in _dutch_forms(d)) for d, _ in h["vocab"])
    if ok:
        db.connect().execute("UPDATE homework SET vocab_ok = 1 WHERE id = ?", (hid,))
    return int(ok)


def anki_file(hid):
    """A text file Anki imports as it is (File → Import): Basic (and reversed card) notes in the set deck."""
    h = get(hid)
    deck = settings()["deck"] or "italki"
    lines = ["#separator:tab", "#html:false", f"#deck:{deck}", "#notetype:Basic (and reversed card)",
             "#columns:Front\tBack"]
    lines += [f"{d}\t{e}".replace("\n", " ") for d, e in h["vocab"]]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the teacher's doc


def export_url(url):
    m = re.search(r"docs\.google\.com/document/d/([A-Za-z0-9_-]{20,})", url or "")
    if not m:
        raise HomeworkError("That isn't a Google Docs link (docs.google.com/document/d/…).")
    return f"https://docs.google.com/document/d/{m.group(1)}/export?format=html"


def fetch_doc(url, opener=None):
    req = urllib.request.Request(export_url(url), headers={"User-Agent": "Poortwachter"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=FETCH_TIMEOUT) as r:
            body = r.read(20_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise HomeworkError("Google won't show the doc without signing in. Ask the teacher to share it as "
                                "'Anyone with the link can view'.") from None
        raise HomeworkError(f"Google answered {e.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise HomeworkError(f"Couldn't reach Google Docs ({getattr(e, 'reason', e)}).") from None
    if "<html" not in body[:2000].lower() or "accounts.google.com" in body[:5000]:
        raise HomeworkError("Google asked for a sign-in. Ask the teacher to share the doc as 'Anyone with the "
                            "link can view'.")
    return body


HOMEWORK_WORDS = ("homework", "huiswerk")
VOCAB_WORDS = ("vocab", "woorden", "woordenlijst", "words")
_BLOCK = re.compile(r"<(h[1-6]|p|li|img)\b[^>]*>(.*?)(?=<(?:h[1-6]|p|li|img)\b|</body>|$)", re.S | re.I)


def parse_doc(body):
    """The doc in sections by heading: screenshots per section and "word - meaning" lines. Returns
    {"images": screenshots under a homework heading (or in the whole doc if there is none), "vocab": pairs under a
    vocabulary heading, "headings": [...]}."""
    section, sections, order = "", {}, []
    for m in _BLOCK.finditer(body):
        tag, inner = m.group(1).lower(), m.group(2)
        imgs = len(re.findall(r"<img\b", inner, re.I)) + (1 if tag == "img" else 0)
        text = html.unescape(re.sub(r"<[^>]+>", "", inner)).replace("\xa0", " ").strip()
        if tag.startswith("h") and text:
            section = text.lower()
            order.append(text)
        if not text and not imgs:
            continue
        sec = sections.setdefault(section, {"images": 0, "lines": []})
        sec["images"] += imgs
        if text and not tag.startswith("h"):
            sec["lines"].append(text)
    hw = [s for name, s in sections.items() if any(w in name for w in HOMEWORK_WORDS)]
    voc = [s for name, s in sections.items() if any(w in name for w in VOCAB_WORDS)]
    images = sum(s["images"] for s in hw) if hw else sum(s["images"] for s in sections.values())
    vocab = _vocab([line for s in voc for line in s["lines"]])
    return {"images": images, "vocab": vocab, "headings": order, "has_homework_heading": bool(hw)}


def check_doc(opener=None):
    """What's new in the teacher's doc since the last check, as a suggestion (nothing is added by itself)."""
    s = settings()
    if not s["doc"]:
        raise HomeworkError("Add the link to the homework doc in Settings → italki homework first.")
    found = parse_doc(fetch_doc(s["doc"], opener))
    seen = db.get_setting("italki_doc_seen") or {}
    before = int(seen.get("images", 0)) if seen.get("doc") == s["doc"] else 0
    known = {d.lower() for d, _ in (seen.get("vocab") or [])} if seen.get("doc") == s["doc"] else set()
    new_images = found["images"] - before if found["images"] >= before else found["images"]
    new_vocab = [p for p in found["vocab"] if p[0].lower() not in known]
    sugg = {"checked_at": time.time(), "images": found["images"], "new_images": max(0, new_images),
            "new_vocab": new_vocab, "has_homework_heading": found["has_homework_heading"],
            "due": default_due(), "lesson": next_lesson(roster.today())}
    db.set_setting("italki_doc_check", sugg)
    return sugg


def mark_doc_seen():
    """After the owner added (or dismissed) what the doc held: next time only what's new is suggested."""
    s = settings()
    last = db.get_setting("italki_doc_check") or {}
    seen = db.get_setting("italki_doc_seen") or {}
    vocab = (seen.get("vocab") or []) if seen.get("doc") == s["doc"] else []
    vocab += [p for p in last.get("new_vocab") or [] if p not in vocab]
    db.set_setting("italki_doc_seen", {"doc": s["doc"], "images": int(last.get("images", 0)), "vocab": vocab})
    db.set_setting("italki_doc_check", {})


def view(day=None):
    day = day or roster.today()
    out = []
    for h in current(day):
        check_anki(h["id"])
        h = get(h["id"])
        task = next((t for t in roster.tasks_for(day) if t["source"] == "homework"
                     and t["params"].get("homework") == h["id"]), None)
        if task:  # what's left of today's share (it was set this morning)
            p = task["params"]
            h["today"] = max(0, min(h["total"], p["start_done"] + p["share"]) - h["done_total"])
            h["today_task"] = task["id"]
        else:
            h["today"] = 0
        h["days_left"] = len(_work_days(max(day, h["start"]), h["due"])) if h["due"] >= day else 0
        if h["units"]:
            from . import oefenen
            st = oefenen.states(h["book"])
            by_id = {u["id"]: u for u in oefenen.units(h["book"])}
            book = db.connect().execute("SELECT name FROM textbooks WHERE id = ?", (h["book"],)).fetchone()
            h["book_name"] = book["name"] if book else "?"
            att = {r["unit_id"]: r for r in db.connect().execute(
                "SELECT unit_id, correct, total FROM unit_attempts a WHERE textbook_id = ? AND id = (SELECT MAX(id) "
                "FROM unit_attempts b WHERE b.textbook_id = a.textbook_id AND b.unit_id = a.unit_id)", (h["book"],))}
            h["score"] = {"correct": sum(att[u]["correct"] for u in h["units"] if u in att),
                          "total": sum(att[u]["total"] for u in h["units"] if u in att)}
            h["unit_list"] = [{"id": uid, "title": f"{by_id[uid]['section']} {by_id[uid]['title']}" if uid in by_id else uid,
                               "score": f"{att[uid]['correct']}/{att[uid]['total']}" if uid in att and att[uid]["total"] else None,
                               "manual": uid in by_id and by_id[uid]["mode"] in oefenen.NOT_SERVED,
                               "done": uid in h["units_done"],
                               "out": (st.get(uid) or {}).get("status") == "unsupported"} for uid in h["units"]]
        out.append(h)
    s = settings()
    sugg = db.get_setting("italki_doc_check") or {}
    return {"homework": out, "doc": s["doc"], "minutes": s["minutes"], "min_per_item": s["min_per_item"],
            "deck": s["deck"], "suggestion": sugg if sugg.get("new_images") or sugg.get("new_vocab") else None,
            "due_default": default_due(day), "lesson": next_lesson(day)}


# ---------------------------------------------------------------- answers: progress, corrections, the teacher's copy


def answers(hid, first=False):
    """Homework from a textbook: every exercise with every question and the answers given, in the book's order. The
    latest finished attempt of each exercise, or what's been answered so far in one that's open today. Each answer
    keeps its correction (verdict, the key's answer, Claude's feedback) for the app; teacher_html leaves them out."""
    from . import oefenen
    h = get(hid)
    if not h["units"]:
        raise HomeworkError("This homework isn't made of textbook exercises.")
    conn = db.connect()
    by_id = {u["id"]: u for u in oefenen.units(h["book"])}
    st = oefenen.states(h["book"])
    open_now = {}
    for t in conn.execute("SELECT id, progress, params FROM tasks WHERE source = 'homework' AND kind = 'textbook'"):
        params, prog = json.loads(t["params"] or "{}"), json.loads(t["progress"] or "{}")
        mine = params.get("homework") == hid or (params.get("homework_review") and prog.get("book") == h["book"])
        if mine and prog.get("unit") in h["units"] and prog.get("results"):
            open_now[prog["unit"]] = prog["results"]
    out, answered, correct, scored = [], 0, 0, 0
    for uid in [u for u in by_id if u in h["units"]]:  # the book's order
        u = by_id[uid]
        att = conn.execute("SELECT day, correct, total, results, ts FROM unit_attempts WHERE textbook_id = ? "
                           f"AND unit_id = ? ORDER BY ts {'ASC' if first else 'DESC'}, id {'ASC' if first else 'DESC'} LIMIT 1",
                           (h["book"], uid)).fetchone()
        if first and att and uid in open_now:
            open_now.pop(uid)  # redoing a finished exercise: the teacher still sees the first answers
        given = {}
        state = (st.get(uid) or {}).get("status") or "open"
        results = json.loads(att["results"]) if att else []
        if uid in open_now:
            results, state = open_now[uid], "busy"
        for r in results:
            given[str(r.get("n"))] = r
        qs = []
        for q in u["questions"]:
            r = given.get(q["n"])
            qs.append({"n": q["n"], "prompt": q["prompt"], "type": q["type"], "options": q["options"],
                       "given": r.get("given") if r else None,
                       "correct": r.get("correct") if r else None, "verdict": r.get("verdict") if r else None,
                       "expected": (r.get("corrected") or r.get("expected")) if r else None,
                       "feedback": r.get("feedback") if r else None, "explain": q.get("explain") or None})
            if r:
                answered += 1
                if r.get("correct") is not None:
                    scored += 1
                    correct += bool(r.get("correct"))
        out.append({"id": uid, "section": u["section"], "title": u["title"], "instruction": u["instruction"],
                    "example": u.get("example") or "", "pages": u.get("page_labels") or u["pages"],
                    "mode": u["mode"], "status": "done" if uid in h["ticked"] else state,
                    "manual": u["mode"] in oefenen.NOT_SERVED,
                    "score": {"correct": att["correct"], "total": att["total"]} if att and uid not in open_now else None,
                    "day": att["day"] if att else None, "questions": qs})
    book = conn.execute("SELECT name FROM textbooks WHERE id = ?", (h["book"],)).fetchone()
    total_q = sum(len(x["questions"]) for x in out)
    return {"homework": {"id": h["id"], "title": h["title"], "due": h["due"], "book": book["name"] if book else "",
                         "done": h["done_total"], "total": h["total"]},
            "units": out, "answered": answered, "questions": total_q, "correct": correct, "scored": scored}


def teacher_html(hid):
    """A clean page for the teacher: every question with the answers exactly as given, no corrections or scores.
    Printable (or save as PDF), and copyable into a Google Doc."""
    a = answers(hid, first=True)  # the first answers given, even if an exercise was redone later
    h = a["homework"]
    e = html.escape
    parts = []
    for u in a["units"]:
        pages = ", ".join(str(p) for p in u["pages"])
        parts.append(f'<section><h2>{e(u["section"])} {e(u["title"])}</h2>'
                     f'<p class="meta">p. {e(pages)}</p><p class="ins">{e(u["instruction"])}</p>')
        if u["manual"]:
            parts.append(f'<p class="ans">{"Gedaan met de docent." if u["status"] == "done" else "Nog niet gedaan."}</p>')
        for q in u["questions"]:
            given = q["given"]
            opts = f' <span class="opts">({e(" / ".join(q["options"]))})</span>' if q["options"] else ""
            ans = f'<span class="ans">{e(given)}</span>' if given not in (None, "") else '<span class="none">—</span>'
            parts.append(f'<div class="q"><span class="n">{e(q["n"])}</span> <span class="p">{e(q["prompt"])}</span>'
                         f'{opts}<div class="a">{ans}</div></div>')
        parts.append("</section>")
    title = f"Huiswerk{(' · ' + h['title']) if h['title'] else ''}"
    return f"""<!DOCTYPE html>
<html lang="nl"><head><meta charset="utf-8"><title>{e(title)}</title>
<style>
 body {{ font: 15px/1.5 Georgia, 'Times New Roman', serif; color: #111; background: #fff; max-width: 760px;
        margin: 32px auto; padding: 0 20px; }}
 h1 {{ font-size: 1.5rem; margin: 0 0 4px; }} h2 {{ font-size: 1.1rem; margin: 26px 0 2px; }}
 .meta, .sub {{ color: #555; margin: 0; font-size: .9rem; }} .ins {{ font-style: italic; margin: 4px 0 10px; }}
 .q {{ margin: 0 0 10px; break-inside: avoid; }} .n {{ font-weight: bold; }} .opts {{ color: #666; font-size: .9rem; }}
 .a {{ margin: 2px 0 0 1.4em; }} .ans {{ color: #0b3d91; }} .none {{ color: #999; }}
 .bar {{ position: sticky; top: 0; background: #f4f1ea; padding: 8px 12px; border-radius: 6px; margin-bottom: 16px;
        font: 14px system-ui, sans-serif; display: flex; gap: 8px; align-items: center; }}
 .bar button {{ font: inherit; padding: 4px 10px; }}
 @media print {{ .bar {{ display: none; }} body {{ margin: 0 auto; }} }}
</style></head><body>
<div class="bar"><b>For your teacher</b> · your answers as you gave them, without corrections
 <span style="flex:1"></span><button onclick="window.print()">Print / save as PDF</button>
 <button id="copy">Copy for Google Docs</button></div>
<div id="doc">
<h1>{e(title)}</h1>
<p class="sub">{e(h['book'])} · {a['answered']} van {a['questions']} vragen beantwoord</p>
{''.join(parts)}
</div>
<script>
document.getElementById('copy').onclick = async () => {{
  const el = document.getElementById('doc');
  try {{
    await navigator.clipboard.write([new ClipboardItem({{'text/html': new Blob([el.innerHTML], {{type: 'text/html'}}),
      'text/plain': new Blob([el.innerText], {{type: 'text/plain'}})}})]);
    document.getElementById('copy').textContent = 'Copied ✓';
  }} catch (err) {{
    const r = document.createRange(); r.selectNodeContents(el); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    document.getElementById('copy').textContent = 'Selected: press Ctrl+C';
  }}
}};
</script></body></html>"""


def history(day=None):
    """Every homework, newest first, for the Homework tab: when it was assigned, when it's due, how far along it is,
    and whether it's waiting, open, finished or closed."""
    day = day or roster.today()
    out = []
    for r in db.connect().execute("SELECT * FROM homework ORDER BY created DESC, id DESC").fetchall():
        h = _row(r)
        if h["closed"] and h["closed"] <= day:
            state = "closed"
        elif h["left"] <= 0:
            state = "finished"
        elif h["start"] > day:
            state = "waiting"
        elif h["due"] < day:
            state = "late"
        else:
            state = "open"
        h["state"] = state
        h["assigned"] = time.strftime("%Y-%m-%d", time.localtime(h["created"]))
        out.append(h)
    q = review_queue(day)
    return {"homework": out, "queue": len(q), "all_done": not q, "message": ALL_DONE if not q else None,
            "next": [{"book": b, "title": f"{u['section']} {u['title']}"} for b, u in q[:5]],
            "minutes": settings()["minutes"], "max_minutes": REVIEW_MAX}
