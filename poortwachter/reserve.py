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

Using: when an hour of play opens, the app offers the reserve; minutes added extend that hour, 1:1 until the first
minute of the hour is played. Adding more once play has started costs double (EXTEND_COST): that's the price of not
doing another round for a free hour. Nothing can be added after the hour has ended.

Settling at the 02:00 reset (refund_unplayed): an hour is played from its own 60 minutes first, then from what was
added. Unplayed time of the hour itself is simply gone. Added time that wasn't played comes back:
- in full when less than the hour itself was played (the added time was never touched);
- otherwise minus a 5 % fee (UNUSED_FEE): added 60, played 90 in all → 30 unplayed → 28.5 back.
Only the play minutes come back, never the doubling paid for a late extension. The reserve keeps tenths of minutes.

Losing: a missed weekly fitness goal empties the reserve (fitness._penalty).

Vacation days (vacation.py) earn into the vacation bank instead (rows with held = 1): no cap, study 1.5 × with no
daily limits, released into the reserve once the vacation is over.

Everything is a row in reserve_ledger, so the balance and the day's limits are always explainable.
"""

import math
import time

from . import db, roster

CAP = 360  # minutes
CARDS_TARGET, CARDS_REWARD = 90, 45
PAGE_MIN, PAGES_MAX = 5, 30
DECK_MIN, DECKS_MAX = 15, 2
BONUS_SHARE, BONUS_MAX = 0.5, 60
BANK_MIN = 90
EXTEND_COST = 2      # reserve minutes per minute of play added after the hour has started
UNUSED_FEE = 0.05    # taken from added time that's left over once play went past the hour itself

# What vacation days earn into the vacation bank (vacation.py); spending, refunds and wipes stay in the reserve.
HELD_KINDS = {"bw_cards", "bw_pages", "bw_diary", "anki_deck", "bonus_task", "over_plan", "activity", "banked",
              "vacation_week"}

LABELS = {
    "bw_cards": "90 Boekenwurm cards", "bw_pages": "Extra pages in Boekenwurm", "anki_deck": "Anki deck finished",
    "bonus_task": "Bonus task", "over_plan": "Planned over the day's gate", "activity": "Garmin activity", "banked": "Banked play round",
    "bw_diary": "Boekenwurm diary (vacation)", "vacation_week": "Vacation week at the activity goal",
    "vacation": "From the vacation bank", "released": "Into the reserve",
    "use": "Added to play time", "refund": "Unplayed time back", "rounding": "Rounded down to whole minutes", "wiped": "Weekly fitness goal missed",
}


def balance():
    """Whole minutes, always rounded down."""
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger WHERE held = 0").fetchone()
    return max(0, math.floor(float(r[0]) + 1e-9))


def _vacation(day):
    from . import vacation
    return vacation.on(day)


def _has_kind(note, kind):
    return bool(db.connect().execute("SELECT 1 FROM reserve_ledger WHERE kind = ? AND note = ?",
                                     (kind, note)).fetchone())


def _earned_today(day, kind):
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger WHERE day = ? AND kind = ?",
                             (day, kind)).fetchone()
    return math.floor(float(r[0]) + 1e-9)


def _has(day, kind, note):
    return bool(db.connect().execute("SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = ? AND note = ?",
                                     (day, kind, note)).fetchone())


def _add(day, kind, minutes, note=""):
    """Credit up to the cap (or debit when minutes < 0), in whole minutes: a credit is always rounded down (29.7 → 29),
    a debit up. On a vacation day earnings go to the vacation bank, without a cap. Returns the minutes booked."""
    m = float(minutes)
    minutes = math.floor(m + 1e-9) if m > 0 else -math.ceil(-m - 1e-9)
    held = 1 if minutes > 0 and kind in HELD_KINDS and _vacation(day) else 0
    if minutes > 0 and not held:
        minutes = min(minutes, CAP - balance())
    if minutes == 0:
        return 0
    db.connect().execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note, held) VALUES (?,?,?,?,?,?)",
                         (time.time(), day, kind, minutes, note, held))
    db.log("reserve", f"{day}: {kind} {minutes:+g} min {note}{' (vacation bank)' if held else ''}".rstrip())
    return minutes


def _top_up(day, kind, earned_total, note=""):
    """For rewards that grow during the day (pages, activity): book what's new since the last check."""
    already = _earned_today(day, kind)
    if earned_total > already:
        return _add(day, kind, earned_total - already, note)
    return 0


# ---------------------------------------------------------------- earning


def earn_boekenwurm(day, summary):
    """summary: Boekenwurm's numbers for a day (verify_boekenwurm.summary, or .history for vacation days)."""
    if _vacation(day):
        return _earn_boekenwurm_vacation(day, summary)
    got = 0
    if int(summary.get("cards_reviewed") or 0) >= CARDS_TARGET and not _has(day, "bw_cards", "90"):
        got += _add(day, "bw_cards", CARDS_REWARD, "90")
    pages = int(summary.get("pages_at_level") if summary.get("pages_at_level") is not None
                else summary.get("pages") or 0)
    extra = max(0, pages - _pages_asked(day))
    got += _top_up(day, "bw_pages", min(PAGES_MAX, extra * PAGE_MIN))
    return got


def _earn_boekenwurm_vacation(day, summary):
    """Vacation: 1.5 × and no limits. Every 90 cards, every page beyond the day's reading tasks, a diary entry."""
    from . import vacation
    f = vacation.STUDY_FACTOR
    got = 0
    sets = int(summary.get("cards_reviewed") or 0) // CARDS_TARGET
    for i in range(1, sets + 1):
        if not _has(day, "bw_cards", str(CARDS_TARGET * i)):
            got += _add(day, "bw_cards", CARDS_REWARD * f, str(CARDS_TARGET * i))
    pages = int(summary.get("pages_at_level") if summary.get("pages_at_level") is not None
                else summary.get("pages") or 0)
    got += _top_up(day, "bw_pages", max(0, pages - _pages_asked(day)) * PAGE_MIN * f)
    if summary.get("diary_done") and not _has(day, "bw_diary", "diary"):
        got += _add(day, "bw_diary", _diary_minutes() * BONUS_SHARE * f, "diary")
    return got


def _diary_minutes():
    r = db.connect().execute("SELECT est_min FROM activities WHERE kind = 'bw_diary' ORDER BY id LIMIT 1").fetchone()
    return int(r["est_min"]) if r else 15


def _pages_asked(day):
    """Pages today's reading tasks ask for (the plan's and play rounds'): only pages beyond these earn."""
    return sum(int(t["params"].get("pages") or 0) for t in roster.tasks_for(day) if t["kind"] == "bw_reading")


def earn_anki(day, finished_decks):
    got = 0
    if _vacation(day):  # 1.5 ×, every deck
        from . import vacation
        for deck in finished_decks:
            if not _has(day, "anki_deck", deck):
                got += _add(day, "anki_deck", DECK_MIN * vacation.STUDY_FACTOR, deck)
        return got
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
    if _vacation(t["day"]):  # 1.5 ×, no daily limit
        from . import vacation
        return _add(t["day"], "bonus_task", t["est_min"] * BONUS_SHARE * vacation.STUDY_FACTOR, str(t["id"]))
    room = BONUS_MAX - _earned_today(t["day"], "bonus_task")
    minutes = min(room, int(round(t["est_min"] * BONUS_SHARE)))
    return _add(t["day"], "bonus_task", minutes, str(t["id"])) if minutes > 0 else 0


def earn_over_plan(day, minutes):
    """Play-time mode: the day's roster planned over its gate and done in full gives the extra 1 for 1 (once)."""
    if minutes <= 0 or _has(day, "over_plan", day):
        return 0
    return _add(day, "over_plan", minutes, day)


def earn_activity(day):
    """Garmin rewards. Under the long-day rules the week's total is worked out again each time and only what's new
    is booked (on today), so a moved long day never pays twice; otherwise each day pays its own minutes."""
    from . import fitness
    if _vacation(day):  # every minute at the normal ratio, no daily cap
        r = fitness.rewards_setting(day)
        return _top_up(day, "activity", fitness.day_minutes(day, "activities") * r["ratio"]) if r["on"] else 0
    total = fitness.week_reward(day)
    if total is None:
        return _top_up(day, "activity", fitness.reward_minutes(day))
    week = fitness.week_days(fitness.week_start(day))
    paid = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger WHERE kind = 'activity' "
                                "AND held = 0 AND day >= ? AND day <= ?", (week[0], day)).fetchone()[0]
    return _add(day, "activity", total - paid, "week") if total > paid else 0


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
    from . import fitness, vacation, verify_anki, verify_boekenwurm
    day = day or roster.today()
    refund_unplayed(day)
    try:
        vacation.catch_up(day)
    except Exception:  # noqa: BLE001
        pass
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
            if vacation.on(day):
                vacation.earn_week_bonus(fitness.week_start(day), day)
    except Exception:  # noqa: BLE001
        pass
    vacation.release(day)


# ---------------------------------------------------------------- using


def use(day, minutes, note=""):
    minutes = math.ceil(float(minutes) - 1e-9)
    if minutes <= 0:
        return 0
    if minutes > balance():
        raise ValueError(f"That costs {minutes:g} minutes; the reserve has {balance():g}.")
    return -_add(day, "use", -minutes, note)


def settle(used_s, extra_s, hour_s=3600):
    """What comes back from added time at the reset: (minutes back, fee minutes). The earned time (`hour_s`: 1 hour,
    2 for the first on a weekend day) is played first."""
    if extra_s <= 0:
        return 0, 0.0
    played_extra = max(0.0, used_s - hour_s)
    unplayed = max(0.0, extra_s - played_extra) / 60
    if played_extra <= 0:
        return math.floor(unplayed + 1e-9), 0.0  # the added time was never touched: all of it back (whole minutes)
    fee = round(unplayed * UNUSED_FEE, 1)
    return math.floor(unplayed - fee + 1e-9), fee  # what's left after the fee, rounded down to a whole minute


def refund_unplayed(today):
    """Reserve minutes added to an hour on an earlier day that weren't played come back (once)."""
    from . import play
    conn = db.connect()
    for r in conn.execute("SELECT day, round, used, extra FROM play_rounds WHERE day < ? AND extra > 0",
                          (today,)).fetchall():
        note = f"{r['day']}#{r['round']}"
        if db.connect().execute("SELECT 1 FROM reserve_ledger WHERE day = ? AND kind = 'refund' AND note LIKE ?",
                                (r["day"], note + "%")).fetchone():
            continue
        back, fee = settle(r["used"], r["extra"], play.earned_seconds(r["day"], r["round"]))
        unplayed = max(0.0, r["extra"] - max(0.0, r["used"] - play.earned_seconds(r["day"], r["round"]))) / 60
        full = f"{note} · {unplayed:.1f} min unplayed".replace(".0 ", " ") + (
            f", {fee:g} min fee (5 %), rounded down" if fee else ", back in whole minutes")
        if back > 0:
            _add(r["day"], "refund", back, full)
        else:
            db.connect().execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note) VALUES (?,?,?,?,?)",
                                 (time.time(), r["day"], "refund", 0, full))


def view(day=None):
    day = day or roster.today()
    rows = [dict(r) for r in db.connect().execute(
        "SELECT ts, day, kind, minutes, note, held FROM reserve_ledger WHERE minutes != 0 ORDER BY id DESC LIMIT 30")]
    for r in rows:
        r["label"] = LABELS.get(r["kind"], r["kind"])
    from . import vacation
    return {"balance": balance(), "cap": CAP, "held": vacation.held(), "vacation": vacation.on(day), "today": {
        "bw_cards": _earned_today(day, "bw_cards"), "bw_pages": _earned_today(day, "bw_pages"),
        "anki_deck": _earned_today(day, "anki_deck"), "bonus_task": _earned_today(day, "bonus_task"),
        "activity": _earned_today(day, "activity"), "banked": banked_today(day)},
        "limits": {"bw_cards": CARDS_REWARD, "bw_pages": PAGES_MAX, "anki_deck": DECK_MIN * DECKS_MAX,
                   "bonus_task": BONUS_MAX, "banked": BANK_MIN}, "ledger": rows}
