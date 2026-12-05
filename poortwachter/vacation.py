"""Vacation mode (vakantie): days set in Settings when the owner is away from the computer.

The owner's rules (4.27):
- Nothing is required. A vacation day is paused like a free day (no missed day, no streak or ramp change, no PTO
  either way), nothing carries over into or out of it, and there's no italki homework that day (its shares are spread
  over the working days around it). Exercise tasks (Garmin, the stretch timer) aren't on its roster.
- Logging in anyway: the day's roster and gate apply as usual (it opens Steam with its earned hour, rounds as normal),
  but only the reserve from before the vacation can be added to play. What the vacation earns waits.
- Earning on vacation days goes to the vacation bank (reserve_ledger rows with held = 1), held until the vacation
  ends. Study done unprompted counts 1.5 × its normal value (STUDY_FACTOR) and has no daily limits: Boekenwurm cards
  (every 90), pages (every page beyond the day's reading tasks), a Boekenwurm diary entry (like a bonus task of its
  planned length), Anki decks finished, bonus tasks. Garmin activity pays its normal ratio, every minute, no daily
  cap. Banked rounds and planning over the gate pay as usual.
- The weekly activity goal: the vacation days' share of the week (goal × vacation days ÷ 7) is no longer required;
  the other days still owe theirs. Activity on vacation days doesn't count toward what's owed: it pays play time.
  Reaching the vacation days' share with activity on those days earns a big reward: 3 hours (WEEK_BONUS) for a whole
  week, its share for part of a week.
- When the vacation is over, the bank moves into the reserve as far as the reserve's cap (6 hours) allows; the rest
  waits in the bank and follows as soon as there's room.
- Days the computer was off: Boekenwurm's numbers come from its history (connection_history, its migration 0017,
  the last 62 days), Anki's from its review history once the phone has synced, Garmin's from Garmin.

Vacations start tomorrow at the earliest (today never weakens), last at most MAX_DAYS days, and can be ended early
(today stays a vacation day). Setting: "vacations", a list of {start, end}.
"""

import datetime as dt
import time

from . import db, roster

SETTING = "vacations"
MAX_DAYS = 60
STUDY_FACTOR = 1.5
WEEK_BONUS = 180       # minutes for a whole vacation week at the weekly goal
HISTORY_DAYS = 62      # how far back Boekenwurm shares earlier days
CATCH_UP_EVERY = 3 * 3600


class VacationError(Exception):
    pass


def _add(day, n):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def _days(start, end):
    out, d = [], start
    while d <= end:
        out.append(d)
        d = _add(d, 1)
    return out


def ranges():
    return sorted((dict(r) for r in db.get_setting(SETTING) or [] if r.get("start") and r.get("end")),
                  key=lambda r: r["start"])


def on(day):
    return any(r["start"] <= day <= r["end"] for r in ranges())


def current(day=None):
    day = day or roster.today()
    return next((r for r in ranges() if r["start"] <= day <= r["end"]), None)


def week_days_on(week):
    """The vacation days of the week starting `week` (a Monday)."""
    return [d for d in (_add(week, i) for i in range(7)) if on(d)]


def _changed():
    roster.refresh_future()
    from . import homework
    homework.sync_days()


def add(start, end):
    try:
        s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    except (TypeError, ValueError):
        raise VacationError("Pick a first and a last day.") from None
    if start <= roster.today():
        raise VacationError("A vacation starts tomorrow at the earliest: today stays as it is.")
    if e < s:
        raise VacationError("The last day comes after the first.")
    if (e - s).days + 1 > MAX_DAYS:
        raise VacationError(f"At most {MAX_DAYS} days at a time.")
    for r in ranges():
        if start <= r["end"] and r["start"] <= end:
            raise VacationError(f"That overlaps the vacation of {r['start']} to {r['end']}.")
    db.set_setting(SETTING, ranges() + [{"start": start, "end": end, "added": time.time()}])
    db.log("vacation", f"vacation planned: {start} to {end}")
    _changed()
    return view()


def remove(start):
    r = next((x for x in ranges() if x["start"] == start), None)
    if not r:
        raise VacationError("No such vacation.")
    if start <= roster.today():
        raise VacationError("This vacation has started: end it early instead.")
    db.set_setting(SETTING, [x for x in ranges() if x["start"] != start])
    db.log("vacation", f"vacation removed: {r['start']} to {r['end']}")
    _changed()
    return view()


def end_early():
    """Today is the last vacation day: from tomorrow the normal rules apply and the bank is released."""
    today = roster.today()
    cur = current(today)
    if not cur:
        raise VacationError("You're not on vacation today.")
    if cur["end"] > today:
        db.set_setting(SETTING, [dict(x, end=today) if x["start"] == cur["start"] else x for x in ranges()])
        db.log("vacation", f"vacation of {cur['start']} ended early: last day {today}")
        _changed()
    return view()


# ---------------------------------------------------------------- fitness


def _goal_minutes(week):
    from . import fitness
    g = fitness.goal_for(week, vacation=False)
    return g["minutes"] if g["on"] else fitness.DEFAULT_GOAL["minutes"]


def required(full, week):
    """What the week's non-vacation days still owe: their share of the goal, rounded up."""
    n = len(week_days_on(week))
    return -(-full * (7 - n) // 7) if n else full


def fitness_week(week, today=None):
    """The vacation part of a week: its share of the goal, the activity minutes on its days so far, and the reward."""
    from . import fitness
    today = today or roster.today()
    days = week_days_on(week)
    if not days:
        return None
    full = _goal_minutes(week)
    target = -(-full * len(days) // 7)
    minutes = sum(fitness.day_minutes(d) for d in days if d <= today)
    return {"week": week, "days": days, "target": target, "minutes": minutes, "bonus": WEEK_BONUS * len(days) // 7,
            "reached": minutes >= target, "goal": full}


def earn_week_bonus(week, today=None):
    from . import reserve
    f = fitness_week(week, today)
    if not f or not f["reached"]:
        return 0
    day = max(d for d in f["days"] if d <= (today or roster.today()))
    if reserve._has_kind(week, "vacation_week"):
        return 0
    return reserve._add(day, "vacation_week", f["bonus"], week)


# ---------------------------------------------------------------- the bank


def held():
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM reserve_ledger WHERE held = 1").fetchone()
    return max(0, int(r[0]))


def release(today=None):
    """Not on vacation: move the bank into the reserve as far as its cap allows (the rest follows when there's room)."""
    from . import reserve
    today = today or roster.today()
    if on(today):
        return 0
    n = min(held(), reserve.CAP - reserve.balance())
    if n <= 0:
        return 0
    conn = db.connect()
    conn.execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note, held) VALUES (?,?,?,?,?,0)",
                 (time.time(), today, "vacation", n, "from the vacation bank"))
    conn.execute("INSERT INTO reserve_ledger (ts, day, kind, minutes, note, held) VALUES (?,?,?,?,?,1)",
                 (time.time(), today, "released", -n, "into the reserve"))
    db.log("reserve", f"{today}: {n} min from the vacation bank into the reserve")
    return n


def _recent_days(today):
    """Vacation days up to today, no older than Boekenwurm's history reaches."""
    first = _add(today, -HISTORY_DAYS)
    return [d for r in ranges() for d in _days(max(r["start"], first), min(r["end"], today))]


def catch_up(today=None, force=False):
    """Earn what vacation days did while the computer was off (or since it last looked): Boekenwurm's history, Anki's
    review history, Garmin. Every CATCH_UP_EVERY seconds (the reserve check calls it), each source on its own."""
    from . import fitness, reserve, verify_anki, verify_boekenwurm
    today = today or roster.today()
    days = [d for d in _recent_days(today) if d < today]  # today is the reserve check's own business
    st = db.get_setting("vacation_catch_up") or {}
    if not days or (not force and time.time() - float(st.get("at") or 0) < CATCH_UP_EVERY):
        return {"days": len(days)}
    errors = {}
    try:
        if verify_boekenwurm._pair_token():
            for row in verify_boekenwurm.history(days[0], days[-1]):
                if row["day"] in days:
                    reserve.earn_boekenwurm(row["day"], row)
    except Exception as e:  # noqa: BLE001 — offline, not migrated yet: try again later
        errors["boekenwurm"] = str(e)
    try:
        for d in days:
            reserve.earn_anki(d, verify_anki.finished_decks_on(d))
    except Exception as e:  # noqa: BLE001
        errors["anki"] = str(e)
    try:
        if fitness.key_set():
            for d in days:
                reserve.earn_activity(d)
            for w in sorted({fitness.week_start(d) for d in days}):
                earn_week_bonus(w, today)
    except Exception as e:  # noqa: BLE001
        errors["garmin"] = str(e)
    db.set_setting("vacation_catch_up", {"at": time.time(), "errors": errors})
    return {"days": len(days), "errors": errors}


def sync_from(today):
    """The first day Garmin should be synced from: back to the start of the week of a recent vacation whose last
    week hasn't been synced since it ended (so its weeks can be checked), else None."""
    from . import fitness
    out = None
    for r in ranges():
        if r["start"] > today or r["end"] < _add(today, -HISTORY_DAYS):
            continue
        last_week_end = _add(fitness.week_start(min(r["end"], today)), 6)
        done = fitness.synced_after(last_week_end, roster.day_start_ts(_add(last_week_end, 1)))
        if not done:
            first = max(fitness.week_start(r["start"]), _add(today, -HISTORY_DAYS))
            out = first if out is None else min(out, first)
    return out


# ---------------------------------------------------------------- view


def _earned(start, end):
    rows = db.connect().execute(
        "SELECT kind, COALESCE(SUM(minutes), 0) AS m FROM reserve_ledger WHERE held = 1 AND day BETWEEN ? AND ? "
        "AND kind != 'released' GROUP BY kind", (start, end)).fetchall()
    return {r["kind"]: int(r["m"]) for r in rows}


def view(today=None):
    from . import fitness, reserve
    today = today or roster.today()
    cur = current(today)
    out = []
    for r in ranges():
        if r["end"] < _add(today, -HISTORY_DAYS):
            continue
        earned = _earned(r["start"], r["end"])
        weeks = []
        for w in sorted({fitness.week_start(d) for d in _days(r["start"], r["end"])}):
            f = fitness_week(w, today)
            if f:
                weeks.append({**f, "paid": reserve._has_kind(w, "vacation_week")})
        out.append({"start": r["start"], "end": r["end"], "days": len(_days(r["start"], r["end"])),
                    "status": "now" if r is cur or (cur and r["start"] == cur["start"]) else
                    "ahead" if r["start"] > today else "past",
                    "earned": earned, "earned_total": sum(earned.values()), "weeks": weeks})
    st = db.get_setting("vacation_catch_up") or {}
    return {"vacations": out, "today": bool(cur), "current": cur, "held": held(), "reserve": reserve.balance(),
            "cap": reserve.CAP, "factor": STUDY_FACTOR, "week_bonus": WEEK_BONUS, "max_days": MAX_DAYS,
            "earliest": roster.tomorrow(), "catch_up": {"at": st.get("at"), "errors": st.get("errors") or {}}}
