"""The reserve: extra play time earned by doing more than the day asks, for play-time mode.

Earning (each once a day unless said otherwise, whatever mode is on; the reserve holds at most CAP minutes):
- Boekenwurm flashcards: 90 cards reviewed today (three sets of 30) → +45 min.
- Boekenwurm reading: every page beyond what today's reading tasks ask (or every page on a day without a reading
  task) → +5 min a page, at most +30 a day. Pages count like the reading task (at or above your level when paired).
- Anki: a deck finished for today (reviewed in today, nothing due any more; new cards don't count) → +15 min, for
  up to two top-level decks a day.
- Bonus tasks (Today → Bonus practice) done after the day's study is complete → half their estimated time, at most
  +60 a day. Exercise doesn't count here (it has its own rewards).
- Garmin activity: today's activity minutes × the ratio set in the fitness plan, up to its daily cap.
- A banked play round (play.py): +90 min, once a day.

Using: when an hour of play opens, the app offers the reserve; minutes added extend that hour. Minutes added but
not played by the end of the day come back.

Losing: a missed weekly fitness goal empties the reserve (fitness._penalty).

Everything is a row in reserve_ledger, so the balance and the day's limits are always explainable.
"""

import time

from . import db, roster

CAP = 360  # minutes
CARDS_TARGET, CARDS_REWARD = 90, 45
PAGE_MIN, PAGES_MAX = 5, 30
DECK_MIN, DECKS_MAX = 15, 2
BONUS_SHARE, BONUS_MAX = 0.5, 60
BANK_MIN = 90

LABELS = {
    "bw_cards": "90 Boekenwurm cards", "bw_pages": "Extra pages in Boekenwurm", "anki_deck": "Anki deck finished",
    "bonus_task": "Bonus task", "activity": "Garmin activity", "banked": "Banked play round",
    "use": "Added to play time", "refund": "Unplayed time back", "wiped": "Weekly fitness goal missed",
}


def balance():
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger").fetchone()
    return max(0, int(r[0]))


def _earned_today(day, kind):
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger WHERE day = ? AND kind = ?",
                             (day, kind)).fetchone()
    return int(r[0])


def _has(day, kind, note):
    return bool(db.connect().execute("SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = ? AND note = ?",
                                     (day, kind, note)).fetchone())


def _add(day, kind, minutes, note=""):
    """Credit up to the cap (or debit when minutes < 0). Returns the minutes actually booked."""
    minutes = int(minutes)
    if minutes > 0:
        minutes = min(minutes, CAP - balance())
    if minutes == 0:
        return 0
    db.connect().execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note) VALUES (?,?,?,?,?)",
                         (time.time(), day, kind, minutes, note))
    db.log("reserve", f"{day}: {kind} {minutes:+d} min {note}".rstrip())
    return minutes


def _top_up(day, kind, earned_total, note=""):
    """For rewards that grow during the day (pages, activity): book what's new since the last check."""
    already = _earned_today(day, kind)
    if earned_total > already:
        return _add(day, kind, earned_total - already, note)
    return 0


# ---------------------------------------------------------------- earning


def earn_boekenwurm(day, summary):
    """summary: Boekenwurm's numbers for today (verify_boekenwurm.summary)."""
    got = 0
    if int(summary.get("cards_reviewed") or 0) >= CARDS_TARGET and not _has(day, "bw_cards", "90"):
        got += _add(day, "bw_cards", CARDS_REWARD, "90")
    pages = int(summary.get("pages_at_level") if summary.get("pages_at_level") is not None
                else summary.get("pages") or 0)
    extra = max(0, pages - _pages_asked(day))
    got += _top_up(day, "bw_pages", min(PAGES_MAX, extra * PAGE_MIN))
    return got


def _pages_asked(day):
    """Pages today's reading tasks ask for (the plan's and play rounds'): only pages beyond these earn."""
    return sum(int(t["params"].get("pages") or 0) for t in roster.tasks_for(day) if t["kind"] == "bw_reading")


def earn_anki(day, finished_decks):
    got = 0
    for deck in finished_decks:
        if len([1 for _ in db.connect().execute(
                "SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = 'anki_deck'", (day,))]) >= DECKS_MAX:
            break
        if not _has(day, "anki_deck", deck):
            got += _add(day, "anki_deck", DECK_MIN, deck)
    return got


def earn_bonus_task(t):
    """A bonus task finished after the day's study was done: half its time, up to BONUS_MAX a day."""
    if t["counts"] or t.get("round") or t["category"] == "exercise":
        return 0
    if _has(t["day"], "bonus_task", str(t["id"])):
        return 0
    room = BONUS_MAX - _earned_today(t["day"], "bonus_task")
    minutes = min(room, int(round(t["est_min"] * BONUS_SHARE)))
    return _add(t["day"], "bonus_task", minutes, str(t["id"])) if minutes > 0 else 0


def earn_activity(day):
    from . import fitness
    return _top_up(day, "activity", fitness.reward_minutes(day))


def bank_round(day, rnd):
    if _has(day, "banked", str(rnd)):
        return 0
    return _add(day, "banked", BANK_MIN, str(rnd))


def banked_today(day):
    return bool(db.connect().execute("SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = 'banked'",
                                     (day,)).fetchone())


def wipe(day, why):
    b = balance()
    if b:
        _add(day, "wiped", -b, why)
    return b


def check(day=None):
    """Look for new earnings (the watchdog calls this every few minutes). Each source fails on its own."""
    from . import fitness, verify_anki, verify_boekenwurm
    day = day or roster.today()
    refund_unplayed(day)
    try:
        if verify_boekenwurm.connected():
            earn_boekenwurm(day, verify_boekenwurm.summary(day) if verify_boekenwurm._pair_token()
                            else {"cards_reviewed": verify_boekenwurm.cards_today(day)})
    except Exception:  # noqa: BLE001 — offline, not paired: try again next time
        pass
    try:
        earn_anki(day, verify_anki.finished_decks(day))
    except Exception:  # noqa: BLE001
        pass
    try:
        if fitness.key_set():
            earn_activity(day)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- using


def use(day, minutes):
    minutes = int(minutes)
    if minutes <= 0:
        return 0
    if minutes > balance():
        raise ValueError(f"The reserve has {balance()} minutes.")
    return -_add(day, "use", -minutes)


def refund_unplayed(today):
    """Reserve minutes added to an hour on an earlier day that weren't played come back (once)."""
    from . import play
    conn = db.connect()
    for r in conn.execute("SELECT day, round, used, extra FROM play_rounds WHERE day < ? AND extra > 0",
                          (today,)).fetchall():
        note = f"{r['day']}#{r['round']}"
        if _has(r["day"], "refund", note):
            continue
        unplayed = int(min(r["extra"], play.PLAY_SECONDS + r["extra"] - r["used"]) // 60)
        if unplayed > 0:
            _add(r["day"], "refund", unplayed, note)
        else:
            db.connect().execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note) VALUES (?,?,?,?,?)",
                                 (time.time(), r["day"], "refund", 0, note))


def view(day=None):
    day = day or roster.today()
    rows = [dict(r) for r in db.connect().execute(
        "SELECT ts, day, kind, minutes, note FROM reserve_ledger WHERE minutes != 0 ORDER BY id DESC LIMIT 30")]
    for r in rows:
        r["label"] = LABELS.get(r["kind"], r["kind"])
    return {"balance": balance(), "cap": CAP, "today": {
        "bw_cards": _earned_today(day, "bw_cards"), "bw_pages": _earned_today(day, "bw_pages"),
        "anki_deck": _earned_today(day, "anki_deck"), "bonus_task": _earned_today(day, "bonus_task"),
        "activity": _earned_today(day, "activity"), "banked": banked_today(day)},
        "limits": {"bw_cards": CARDS_REWARD, "bw_pages": PAGES_MAX, "anki_deck": DECK_MIN * DECKS_MAX,
                   "bonus_task": BONUS_MAX, "banked": BANK_MIN}, "ledger": rows}
