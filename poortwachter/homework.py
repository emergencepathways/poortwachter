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


def _work_days(start, end):
    from . import pto
    days, d = [], start
    while d <= end:
        if not pto.is_free(d):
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


# ---------------------------------------------------------------- today's task


def add_today(day):
    """Called when today's roster is frozen: one task per open homework, with today's share."""
    from . import pto
    if pto.is_free(day):
        return []
    s = settings()
    ids = []
    for i, h in enumerate(open_on(day)):
        n = share(h, day)
        if n <= 0:
            continue
        label = f"{n} item{'s' if n != 1 else ''}"
        if h["units"]:
            todo = open_units(h)
            est = sum(u["minutes"] for u in todo[:n]) or n * int(s["min_per_item"])
            ids.append(roster._insert_task({
                "day": day, "activity_id": None, "name": f"italki huiswerk: {n} oefening{'en' if n != 1 else ''}"
                                                         + (f" ({h['title']})" if h["title"] else ""),
                "category": "writing", "kind": "textbook", "source": "homework", "position": 900 + i,
                "est_min": max(int(s["minutes"]), est),
                "params": {"textbook_id": h["book"], "minutes": int(s["minutes"]), "homework": h["id"], "share": n,
                           "start_done": h["done_total"]}}))
            continue
        ids.append(roster._insert_task({
            "day": day, "activity_id": None, "name": f"italki huiswerk: {label}"
                                                     + (f" ({h['title']})" if h["title"] else ""),
            "category": "writing", "kind": "timer", "source": "homework", "position": 900 + i,
            "est_min": max(int(s["minutes"]), n * int(s["min_per_item"])),
            "params": {"minutes": int(s["minutes"]), "homework": h["id"], "share": n,
                       "start_done": h["done_total"], "url": s["doc"] or "", "site": "the homework doc"}}))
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
            h["unit_list"] = [{"id": uid, "title": f"{by_id[uid]['section']} {by_id[uid]['title']}" if uid in by_id else uid,
                               "manual": uid in by_id and by_id[uid]["mode"] in oefenen.NOT_SERVED,
                               "done": uid in h["units_done"],
                               "out": (st.get(uid) or {}).get("status") == "unsupported"} for uid in h["units"]]
        out.append(h)
    s = settings()
    sugg = db.get_setting("italki_doc_check") or {}
    return {"homework": out, "doc": s["doc"], "minutes": s["minutes"], "min_per_item": s["min_per_item"],
            "deck": s["deck"], "suggestion": sugg if sugg.get("new_images") or sugg.get("new_vocab") else None,
            "due_default": default_due(day), "lesson": next_lesson(day)}
