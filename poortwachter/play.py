"""Play-time mode (experimental; "hardcore"): study earns Steam by the hour instead of for the whole day.

- The day's roster earns the first hour (on a planned free day or the install day that first hour is free). On a
  Saturday or Sunday (the day as it runs from 02:00) the first play time is 2 hours instead; every later round
  earns 1 hour, as on weekdays.
- The hour is counted while Steam is open (the watchdog adds the time it sees Steam running; gaps such as a
  suspended computer count at most MAX_GAP seconds).
- Warnings at 30, 15 and 5 minutes left; the 5-minute one is the urgent one. When the hour is used up, Steam is
  closed straight away and a fresh round of at least 90 minutes of study is drawn. Finishing all of it earns the
  next hour, and so on.
- Extra rounds are for today only: their tasks don't gate the day, don't count for PTO, the streak or history, and
  never carry over. They can be edited on the day (add, remove, swap) as long as the round keeps 90 minutes.
- Activities checked against a day total (Anki, Boekenwurm cards and diary) are left out of rounds: work done
  earlier in the day would count again. Boekenwurm reading can be in a round: it counts only the reading after the
  round appeared (actions.reading_baseline), at most one reading task per round.
- The emergency key (either form) still opens Steam for the rest of the day. (The owner plans to limit how often it
  works in this mode later.)
- Switching the mode on or off applies from the next day, so nothing can weaken today.
- The reserve (reserve.py): extra play time earned by doing more than asked (and Garmin activity). When an hour
  opens the app offers it; minutes added extend that hour. Once a day a waiting round can be banked instead: doing
  it adds 90 minutes to the reserve, Steam stays shut, and a fresh round is drawn to open it.
"""

import json
import random
import time

from . import db, roster

STUDY_MIN = 90
PLAY_SECONDS = 3600
GATE_WEEKEND = 45            # the day's roster gate on Saturday and Sunday (STUDY_MIN on weekdays)
WEEKEND_FIRST_SECONDS = 7200  # Saturday and Sunday: the first play time of the day is 2 hours, then hours as usual
ALERTS = (30, 15, 5, 1)     # minutes left
MAX_GAP = 10                # seconds counted for one watchdog gap at most
DAY_TOTAL_KINDS = {"anki", "bw_cards", "bw_diary"}
NOT_STUDY = {"garmin"}  # exercise is its own lock: it never stands in for study time in a round
ONE_PER_ROUND = {"bw_reading"}  # counted from a baseline; two in one round would count the same work twice


class PlayError(Exception):
    pass


# ---------------------------------------------------------------- the setting


def setting():
    s = db.get_setting("playtime") or {}
    return {"on": bool(s.get("on")), "was": bool(s.get("was")), "from": s.get("from") or ""}


def on(day=None):
    s = setting()
    day = day or roster.today()
    return s["on"] if day >= s["from"] else s["was"]


def set_mode(enabled):
    """Takes effect at the next 02:00 reset; today keeps the mode it started with."""
    today_mode = on(roster.today())
    db.set_setting("playtime", {"on": bool(enabled), "was": today_mode, "from": roster.tomorrow()})
    db.log("settings", f"play-time mode {'on' if enabled else 'off'} from {roster.tomorrow()}")
    return view()


def view():
    return {"today": on(roster.today()), "tomorrow": on(roster.tomorrow()),
            "study_min": STUDY_MIN, "play_min": PLAY_SECONDS // 60, "weekend_first_min": WEEKEND_FIRST_SECONDS // 60}


# ---------------------------------------------------------------- rounds


def _rows(day):
    return [dict(r) for r in db.connect().execute(
        "SELECT * FROM play_rounds WHERE day = ? ORDER BY round", (day,))]


def round_tasks(day, rnd):
    return [t for t in roster.tasks_for(day) if t.get("round") == rnd]


def _round_minutes(tasks):
    return sum(t["est_min"] for t in tasks)


def _study_done(day, rnd, base_reason):
    if rnd == 0:
        return base_reason in ("complete", "free_day", "install_day")
    tasks = round_tasks(day, rnd)
    return bool(tasks) and all(t["status"] == "done" for t in tasks) and _round_minutes(tasks) >= STUDY_MIN


def gate(day):
    """The study minutes the day's roster stands for: 90 on weekdays, 45 on Saturday and Sunday."""
    import datetime as dt
    return GATE_WEEKEND if dt.date.fromisoformat(day).weekday() >= 5 else STUDY_MIN


def _roster_minutes(day):
    """(study minutes done, study minutes still to do, minutes planned when the day began, skipped?) for the day's
    own roster (round 0, exercise left out: it's its own lock)."""
    conn = db.connect()
    rows = conn.execute("SELECT status, est_min FROM tasks WHERE day = ? AND counts = 1 AND round = 0 "
                        "AND category != 'exercise'", (day,)).fetchall()
    r = conn.execute("SELECT planned_min, skipped_at FROM rosters WHERE day = ?", (day,)).fetchone()
    done = sum(x["est_min"] for x in rows if x["status"] == "done")
    left = sum(x["est_min"] for x in rows if x["status"] != "done")
    return done, left, (r["planned_min"] if r else None), bool(r and r["skipped_at"])


def over_plan(day):
    """Minutes planned before the day over its gate: they go into the reserve 1 for 1 when the whole roster is done
    (not when the rest was skipped). Tasks added on the day don't count (they earn the bonus instead)."""
    done, left, planned, skipped = _roster_minutes(day)
    if planned is None or skipped:
        return 0
    return max(0, min(planned, done + left) - gate(day))


def skip_rest():
    """Play-time mode: once the gate's worth of the day's roster is done, the rest can be dropped to open Steam
    sooner. Dropped tasks don't count and don't carry over; the day counts as complete; no reserve for the extra."""
    from . import pto
    day = roster.today()
    st = roster.lock_state(day).get("play") or {}
    if st.get("phase") != "study" or st.get("round") != 0:
        raise PlayError("Skipping is for the day's own roster, before its play time opens.")
    if pto.is_free(day):
        raise PlayError("A free day has nothing to skip.")
    done, left, _, _ = _roster_minutes(day)
    if left <= 0:
        raise PlayError("Nothing left to skip.")
    if done < gate(day):
        raise PlayError(f"Do {gate(day)} minutes of today's study first ({done} so far).")
    conn = db.connect()
    n = conn.execute("UPDATE tasks SET status = 'skipped', counts = 0 WHERE day = ? AND counts = 1 AND round = 0 "
                     "AND category != 'exercise' AND status != 'done'", (day,)).rowcount
    conn.execute("UPDATE rosters SET skipped_at = ? WHERE day = ?", (time.time(), day))
    db.log("play", f"{day}: skipped the last {n} task(s) ({left} min) after {done} min of study")
    return roster.lock_state(day)


def _grant(day, rnd):
    db.connect().execute("INSERT OR IGNORE INTO play_rounds (day, round, granted_at) VALUES (?, ?, ?)",
                         (day, rnd, time.time()))
    db.log("play", f"{day}: hour {rnd + 1} of play earned")


def _pool():
    from . import verify_boekenwurm
    bw = verify_boekenwurm.connected()
    return [a for a in (roster._with_minutes(x) for x in roster.activities(enabled_only=True))
            if a["kind"] not in DAY_TOTAL_KINDS | NOT_STUDY and a["category"] != "exercise"
            and (bw or a["kind"] != "bw_reading")]


def _start_baselines(day, rnd):
    from . import actions
    for t in round_tasks(day, rnd):
        if t["kind"] in ONE_PER_ROUND and t["status"] != "done":
            try:
                actions.reading_baseline(t["id"])
            except Exception:  # noqa: BLE001 — the first check takes it instead
                pass


def generate_round(day, rnd, rng=None):
    """Draw a fresh round of at least STUDY_MIN minutes for today."""
    rng = rng or random.Random()
    pool = [a for a in _pool() if a["in_pool"] and a["weight"] > 0]
    picked = [p["activity"] for p in roster._pick_random(
        STUDY_MIN, pool, [], set(), rng, db.get_setting("min_fill_minutes") or 8, {})]
    total = sum(a["est_min"] for a in picked)
    while total < STUDY_MIN and pool:
        # Top up (an activity may come twice): the closest fit, else the shortest.
        left = STUDY_MIN - total
        once = {a["kind"] for a in picked} & ONE_PER_ROUND
        pool = [a for a in pool if a["kind"] not in once]
        if not pool:
            break
        unused = [a for a in pool if a["id"] not in {p["id"] for p in picked}] or pool
        fits = [a for a in unused if a["est_min"] <= left + 10]
        a = rng.choices(fits, weights=[max(f["weight"], 0.1) for f in fits])[0] if fits else \
            min(unused, key=lambda x: x["est_min"])
        picked.append(a)
        total += a["est_min"]
    pos = db.connect().execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks WHERE day = ?",
                               (day,)).fetchone()[0]
    rows = []
    for i, a in enumerate(picked):
        row = roster._task_row(day, a, "round", pos + i)
        row.update(counts=0, round=rnd)
        rows.append(row)
    if total < STUDY_MIN:  # no activities to draw from at all
        rows.append({"day": day, "activity_id": None, "name": f"Study — {STUDY_MIN - total} minutes",
                     "category": "other", "kind": "timer", "est_min": STUDY_MIN - total, "source": "round",
                     "position": pos + len(picked), "counts": 0, "round": rnd,
                     "params": {"minutes": STUDY_MIN - total, "note_words": 20,
                                "note_prompt": "Wat heb je geoefend? (minimaal 20 woorden)", "screenshot": "off"}})
    for row in rows:
        roster._insert_task(row)
    _start_baselines(day, rnd)
    db.log("play", f"{day}: round {rnd} drawn ({sum(r['est_min'] for r in rows)} min)")


def state(day, base_reason):
    """Where today stands in play-time mode, or None when the mode is off. Moves on by itself: grants an hour when
    its study is done, draws the next round when an hour is used up, and books a banked round into the reserve."""
    if not on(day):
        return None
    if base_reason in ("emergency", "emergency_free_day"):
        return {"phase": "bypass"}
    rows = _rows(day)
    cur = rows[-1] if rows else None
    if cur is None:
        if not _study_done(day, 0, base_reason):
            done, left, planned, _ = _roster_minutes(day)
            return {"phase": "study", "round": 0, "earns": earned_seconds(day, 0), "gate": gate(day),
                    "done_min": done, "over": over_plan(day),
                    "can_skip": base_reason == "locked" and done >= gate(day) and left > 0}
        _grant(day, 0)
        if base_reason == "complete":
            from . import reserve
            reserve.earn_over_plan(day, over_plan(day))
        cur = _rows(day)[-1]
    if cur["used"] < _length(cur):
        return _play_view(cur)
    nxt = cur["round"] + 1
    while True:  # a banked round that's done is booked into the reserve and skipped
        if not round_tasks(day, nxt):
            generate_round(day, nxt)
        if not _study_done(day, nxt, base_reason):
            break
        if _banked_round(day) == nxt:  # banked: the time goes into the reserve, Steam stays shut
            from . import reserve
            reserve.bank_round(day, nxt)
            nxt += 1
            continue
        _grant(day, nxt)
        return _play_view(_rows(day)[-1])
    tasks = round_tasks(day, nxt)
    banked = _banked_round(day)
    return {"phase": "study", "round": nxt, "done": sum(t["status"] == "done" for t in tasks), "total": len(tasks),
            "minutes_left": _round_minutes([t for t in tasks if t["status"] != "done"]),
            "minutes": _round_minutes(tasks), "hours_played": len(rows),
            "banking": banked == nxt, "can_bank": banked is None, "bank_minutes": BANK_MINUTES,
            "earns": earned_seconds(day, nxt)}


BANK_MINUTES = 90


def _banked_round(day):
    r = db.connect().execute("SELECT round FROM play_bank WHERE day = ?", (day,)).fetchone()
    return r["round"] if r else None


def earned_seconds(day, rnd):
    """The play time a round earns: 2 hours for the first one on a Saturday or Sunday, otherwise 1 hour."""
    import datetime as dt
    if rnd == 0 and dt.date.fromisoformat(day).weekday() >= 5:
        return WEEKEND_FIRST_SECONDS
    return PLAY_SECONDS


def _length(row):
    return earned_seconds(row["day"], row["round"]) + (row["extra"] or 0)


def _play_view(row):
    from . import reserve
    left = max(0, _length(row) - row["used"])
    return {"phase": "play", "round": row["round"], "seconds_left": int(left), "used": int(row["used"]),
            "hour": row["round"] + 1, "earned": earned_seconds(row["day"], row["round"]),
            "urgent": left <= 5 * 60, "extra": int(row["extra"] or 0),
            "asked": bool(row["asked"]), "reserve": reserve.balance(),
            "extend_cost": 1 if row["used"] < 60 else reserve.EXTEND_COST}


def use(day, rnd, seconds):
    """Add time Steam was open to the current hour. Returns the warnings to give now and whether the hour ran out."""
    conn = db.connect()
    row = conn.execute("SELECT * FROM play_rounds WHERE day = ? AND round = ?", (day, rnd)).fetchone()
    if not row or row["used"] >= _length(row):
        return {"alerts": [], "ended": False, "seconds_left": 0}
    used = min(_length(row), row["used"] + max(0.0, min(float(seconds), MAX_GAP)))
    left = _length(row) - used
    # Warnings whose moment is well ahead again (reserve time was added) can come again.
    given = [m for m in json.loads(row["alerts"]) if left <= m * 60 + 30]
    new = [m for m in ALERTS if m not in given and left <= m * 60 and left > 0]
    # Only the most urgent of several thresholds crossed at once (e.g. after a long pause) is shown.
    shown = new[-1:] if new else []
    ended = left <= 0
    conn.execute("UPDATE play_rounds SET used = ?, alerts = ?, ended_at = ? WHERE day = ? AND round = ?",
                 (used, json.dumps(given + new), time.time() if ended else None, day, rnd))
    if ended:
        db.log("play", f"{day}: hour {rnd + 1} of play used up")
    return {"alerts": shown, "ended": ended, "seconds_left": int(left)}


# ---------------------------------------------------------------- the reserve: adding to an hour, banking a round


def extend(minutes):
    """Add reserve minutes to the hour that's open now (any time while it's open)."""
    from . import reserve
    day = roster.today()
    st = roster.lock_state(day).get("play") or {}
    if st.get("phase") != "play":
        raise PlayError("Reserve time can be added while an hour of play is open.")
    minutes = int(minutes)
    if minutes <= 0:
        raise PlayError("Add at least one minute.")
    cost = minutes * extend_cost(st)
    try:
        reserve.use(day, cost, f"+{minutes} min" + (" at double cost (hour already started)" if cost > minutes else ""))
    except ValueError as e:
        raise PlayError(str(e)) from None
    db.connect().execute("UPDATE play_rounds SET extra = extra + ?, asked = 1 WHERE day = ? AND round = ?",
                         (minutes * 60, day, st["round"]))
    db.log("play", f"{day}: +{minutes} min from the reserve for hour {st['round'] + 1}")
    return roster.lock_state(day)["play"]


def extend_cost(st):
    """1 reserve minute per minute of play until the hour's first minute is played; after that, double."""
    from . import reserve
    return 1 if st.get("used", 0) < 60 else reserve.EXTEND_COST


def skip_reserve():
    """The offer when an hour opens was answered "not now"."""
    day = roster.today()
    st = roster.lock_state(day).get("play") or {}
    if st.get("phase") == "play":
        db.connect().execute("UPDATE play_rounds SET asked = 1 WHERE day = ? AND round = ?", (day, st["round"]))
    return st


def set_bank(on):
    """Bank the round that's waiting (once a day): doing it adds BANK_MINUTES to the reserve instead of opening Steam,
    and a fresh round is drawn to open Steam. Can be switched back before the round is finished."""
    day = roster.today()
    st = roster.lock_state(day).get("play") or {}
    if st.get("phase") != "study" or not st.get("round"):
        raise PlayError("A round can be banked while it's waiting to be done.")
    banked = _banked_round(day)
    conn = db.connect()
    if on:
        if banked is not None and banked != st["round"]:
            raise PlayError("You've already banked a round today (once a day).")
        conn.execute("INSERT OR REPLACE INTO play_bank (day, round) VALUES (?, ?)", (day, st["round"]))
    else:
        if banked == st["round"]:
            conn.execute("DELETE FROM play_bank WHERE day = ?", (day,))
    return roster.lock_state(day)["play"]


# ---------------------------------------------------------------- editing the current round


def _current_study_round(day):
    st = roster.lock_state(day).get("play") or {}
    if st.get("phase") != "study" or not st.get("round"):
        raise PlayError("Rounds can be edited only while one is waiting to be done.")
    return st["round"]


def _activity(activity_id):
    a = roster.activity(int(activity_id))
    if not a or not a["enabled"]:
        raise PlayError("No such activity.")
    if a["kind"] in NOT_STUDY or a["category"] == "exercise":
        raise PlayError("Exercise is its own lock, separate from study time, so it can't be part of a study round.")
    if a["kind"] in DAY_TOTAL_KINDS:
        raise PlayError("Anki and Boekenwurm cards and diary count what you did all day, so they can't be part of "
                        "a round.")
    return roster._with_minutes(a)


def _once_per_round(day, rnd, a, replacing=None):
    if a["kind"] in ONE_PER_ROUND and any(
            t["kind"] == a["kind"] and t["id"] != replacing for t in round_tasks(day, rnd)):
        raise PlayError("This round already has one of these: one per round (both would count the same work).")


def add(activity_id):
    day = roster.today()
    rnd = _current_study_round(day)
    a = _activity(activity_id)
    _once_per_round(day, rnd, a)
    pos = db.connect().execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks WHERE day = ?",
                               (day,)).fetchone()[0]
    row = roster._task_row(day, a, "round", pos)
    row.update(counts=0, round=rnd)
    tid = roster._insert_task(row)
    _start_baselines(day, rnd)
    return tid


def _round_task(task_id):
    day = roster.today()
    t = roster.task(task_id)
    if not t or t["day"] != day or not t.get("round"):
        raise PlayError("That isn't a task in today's play round.")
    if t["round"] != _current_study_round(day):
        raise PlayError("That round is over.")
    if t["status"] == "done":
        raise PlayError("Done tasks stay in the round.")
    return t


def _need_enough(day, rnd, minutes_after):
    if minutes_after < STUDY_MIN:
        raise PlayError(f"A round needs at least {STUDY_MIN} minutes; this would leave {minutes_after}. "
                        "Add something first, then remove or swap this one.")


def remove(task_id):
    t = _round_task(task_id)
    _need_enough(t["day"], t["round"], _round_minutes(round_tasks(t["day"], t["round"])) - t["est_min"])
    db.connect().execute("DELETE FROM tasks WHERE id = ?", (task_id,))


def swap(task_id, activity_id):
    t = _round_task(task_id)
    a = _activity(activity_id)
    _once_per_round(t["day"], t["round"], a, replacing=t["id"])
    _need_enough(t["day"], t["round"],
                 _round_minutes(round_tasks(t["day"], t["round"])) - t["est_min"] + a["est_min"])
    db.connect().execute(
        "UPDATE tasks SET activity_id=?, name=?, category=?, kind=?, params=?, est_min=?, progress='{}', mystery=0 "
        "WHERE id=?", (a["id"], a["name"], a["category"], a["kind"], json.dumps(a["params"]), a["est_min"], task_id))
    _start_baselines(t["day"], t["round"])


def choices():
    """Activities that can go into a round."""
    return [{"id": a["id"], "name": a["name"], "est_min": a["est_min"], "category": a["category"], "kind": a["kind"]}
            for a in _pool()]
