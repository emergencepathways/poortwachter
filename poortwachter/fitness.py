"""Activity from a Garmin watch, through Garmin's official Personal API (the owner's own key, her own data only).

What it does:
- Daily task (kind "garmin"): minutes or kilometres today, optionally of one activity type, as a total or in one
  activity. In a play-time round only activities recorded after the round appeared count (progress.since).
- Weekly goal: e.g. 150 activity minutes per calendar week (Monday to Sunday, study days) over a number of workout
  days (default 3, at least 2): at most goal ÷ days minutes count per day, so the week always takes that many days.
  A missed week resets: the whole goal is owed again, over the same number of days (the same daily cap), and Steam
  stays locked until it's done, whatever the study. Those minutes don't count for the new week. A missed week also adds
  two extra 15-minute study tasks to the next day (PENALTY_TASKS). Changes to the goal start the next Monday, so they
  never weaken the week in progress. The emergency key opens everything (a broken watch, a failed sync).
- Exercise is its own lock: Garmin tasks are never part of the study time (budget, pool, play rounds, carryover).
- Pace: the last 7 days, how far this week is, a warning when behind (6 active days, one rest day), and the minutes a
  day still needed to make the goal.
- Rewards (play-time mode): activity minutes today earn extra play minutes (a ratio, with a daily cap); changes start
  the next day.

Only activity start time, type, duration, distance and intensity minutes are kept, in Poortwachter's database on this
computer. Nothing else is fetched (no heart rate, sleep, location or health data).

The API (developer.garmin.com, Personal tier): the key is exchanged at TOKEN_PATH for a bearer token (plain text, a
JWT valid about 24 hours); then GET /activitylist-service/activities/search/activities?startDate&endDate (local dates)
and GET /usersummary-service/v2/dailysummaries?startDate&endDate.
"""

import base64
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, config, db, roster

BASE_URL = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
ACTIVITIES_PATH = "/activitylist-service/activities/search/activities"
SUMMARIES_PATH = "/usersummary-service/v2/dailysummaries"
USER_AGENT = f"Poortwachter/{__version__} (+https://github.com/emergencepathways/poortwachter)"
ACTIVE_DAYS = 6           # one rest day a week
SYNC_EVERY = 600          # seconds between automatic syncs
DEFAULT_GOAL = {"on": False, "minutes": 150, "days": 3, "metric": "activities", "lock": True}
MIN_DAYS, MAX_DAYS = 2, 7  # a week's goal is never done in one day
LONG_DEFAULT = 90  # the long day: one day a week may count up to this (a setting; 0 = none)
PENALTY_TASKS, PENALTY_MIN = 2, 15  # a missed week: two extra 15-minute study tasks the next day
DEFAULT_REWARDS = {"on": False, "ratio": 0.5, "cap": 60}
METRICS = ("activities", "intensity")

_token = {"value": None, "exp": 0.0}


class FitnessError(Exception):
    pass


# ---------------------------------------------------------------- API


def key_set():
    return bool(db.get_setting("garmin_api_key"))


def _http(method, path, params=None, auth=None, timeout=20):
    url = (db.get_setting("garmin_base_url") or BASE_URL) + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method=method, headers={
        "Accept": "application/json, text/plain, */*", "User-Agent": USER_AGENT, "Authorization": auth or ""})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            _token.update(value=None, exp=0.0)
            raise FitnessError("Garmin refused the key (it may have expired or been deleted). Make a new personal API "
                               "key in Garmin Connect and enter it in Beweging → Garmin.") from None
        raise FitnessError(f"Garmin answered {e.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FitnessError(f"Couldn't reach Garmin: {getattr(e, 'reason', e)}") from None


def _jwt_exp(token):
    try:
        part = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"])
    except (IndexError, ValueError, KeyError, TypeError):
        return time.time() + 6 * 3600  # unknown: use it for a few hours


def _bearer():
    if _token["value"] and _token["exp"] - time.time() > 600:
        return _token["value"]
    key = db.get_setting("garmin_api_key")
    if not key:
        raise FitnessError("Add your Garmin personal API key in Beweging → Garmin.")
    tok = _http("POST", TOKEN_PATH, auth=f"ApiKey {key}").decode().strip().strip('"')
    if not tok:
        raise FitnessError("Garmin didn't return a token.")
    _token.update(value=tok, exp=_jwt_exp(tok))
    return tok


def _get(path, params):
    raw = _http("GET", path, params=params, auth=f"Bearer {_bearer()}")
    return json.loads(raw) if raw else None


def test_key():
    """Fetch the last week, for Settings: proves the key works."""
    today = roster.today()
    sync(_add(today, -7), today)
    return {"ok": True, "week": week_view(today)}


# ---------------------------------------------------------------- days and weeks


def _add(day, n):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def study_day_of(local_ts):
    """'2026-11-30 01:30:00' (local, no offset) → the study day it belongs to (the 02:00 reset)."""
    t = dt.datetime.fromisoformat(local_ts.replace("T", " ")[:19])
    return (t - dt.timedelta(hours=config.RESET_HOUR)).date().isoformat()


def week_start(day):
    d = dt.date.fromisoformat(day)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def week_days(start):
    return [_add(start, i) for i in range(7)]


# ---------------------------------------------------------------- sync and cache


def sync(first, last):
    """Fetch activities and daily intensity minutes for study days first..last and replace the cache for them."""
    acts, page = [], 0
    while True:
        batch = _get(ACTIVITIES_PATH, {"startDate": first, "endDate": _add(last, 1), "start": page * 99,
                                       "limit": 99, "sortOrder": "asc"}) or []
        acts += batch
        if len(batch) < 99 or page > 20:
            break
        page += 1
    try:
        summaries = (_get(SUMMARIES_PATH, {"startDate": first, "endDate": last}) or {}).get("data") or []
    except FitnessError:
        summaries = []  # intensity minutes are a bonus; activities are what matters
    conn = db.connect()
    now = time.time()
    days = set()
    d = first
    while d <= last:
        days.add(d)
        d = _add(d, 1)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM fitness_activities WHERE day BETWEEN ? AND ?", (first, last))
        for a in acts:
            if not a.get("startTimeLocal") or a.get("activityId") is None:
                continue
            day = study_day_of(a["startTimeLocal"])
            if day not in days:
                continue
            at = a.get("activityType") or {}
            conn.execute(
                "INSERT OR REPLACE INTO fitness_activities (id, day, start_local, type_key, parent_id, minutes, km,"
                " moderate, vigorous, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (int(a["activityId"]), day, a["startTimeLocal"], at.get("typeKey") or "", at.get("parentTypeId"),
                 round(float(a.get("duration") or 0) / 60, 1), round(float(a.get("distance") or 0) / 1000, 3),
                 int(a.get("moderateIntensityMinutes") or 0), int(a.get("vigorousIntensityMinutes") or 0), now))
        for s in summaries:
            day = s.get("calendarDate")
            if day in days:
                im = s.get("intensityMinutes") or {}
                conn.execute("INSERT OR REPLACE INTO fitness_days (day, moderate, vigorous) VALUES (?,?,?)",
                             (day, int(im.get("moderate") or 0), int(im.get("vigorous") or 0)))
        for day in days:
            conn.execute("INSERT OR REPLACE INTO fitness_sync (day, synced_at) VALUES (?, ?)", (day, now))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    db.set_setting("garmin_last_sync", {"at": now, "error": None})
    return len(acts)


def auto_sync(force=False):
    """This week and last week, every SYNC_EVERY seconds (Jobs thread). Errors are kept for Settings."""
    if not key_set():
        return
    last = (db.get_setting("garmin_last_sync") or {}).get("tried", 0)
    if not force and time.time() - last < SYNC_EVERY:
        return
    today = roster.today()
    info = db.get_setting("garmin_last_sync") or {}
    info["tried"] = time.time()
    db.set_setting("garmin_last_sync", info)
    from . import vacation
    first = _add(week_start(today), -7)
    back = vacation.sync_from(today)  # a vacation's weeks, so they can be checked once it's over
    try:
        sync(min(first, back) if back else first, today)
    except FitnessError as e:
        info["error"] = str(e)
        db.set_setting("garmin_last_sync", info)


def activities(day):
    return [dict(r) for r in db.connect().execute(
        "SELECT * FROM fitness_activities WHERE day = ? ORDER BY start_local", (day,))]


def synced_after(day, ts):
    r = db.connect().execute("SELECT synced_at FROM fitness_sync WHERE day = ?", (day,)).fetchone()
    return bool(r) and r["synced_at"] >= ts


def day_minutes(day, metric="activities"):
    if metric == "intensity":
        r = db.connect().execute("SELECT moderate, vigorous FROM fitness_days WHERE day = ?", (day,)).fetchone()
        return (r["moderate"] + 2 * r["vigorous"]) if r else 0  # Garmin counts vigorous minutes double
    r = db.connect().execute("SELECT COALESCE(SUM(minutes), 0) FROM fitness_activities WHERE day = ?",
                             (day,)).fetchone()
    return int(r[0])


# ---------------------------------------------------------------- daily task


def _matching(day, params, exclude=()):
    want = (params.get("activity_type") or "").strip().lower()
    out = []
    for a in activities(day):
        if a["id"] in exclude:
            continue
        key = a["type_key"].lower()
        if want and want != key and not key.startswith(want) and want not in _family(key):
            continue
        out.append(a)
    return out


# A few common families, so "running" also counts treadmill and trail runs, "cycling" counts indoor rides, etc.
FAMILIES = {
    "running": ("running", "treadmill_running", "trail_running", "track_running", "street_running",
                "indoor_running", "virtual_run", "ultra_run"),
    "cycling": ("cycling", "road_biking", "mountain_biking", "indoor_cycling", "gravel_cycling", "virtual_ride",
                "e_bike_fitness", "bmx", "cyclocross", "recumbent_cycling"),
    "walking": ("walking", "casual_walking", "speed_walking", "indoor_walking"),
    "swimming": ("swimming", "lap_swimming", "open_water_swimming"),
    "hiking": ("hiking",),
    "fitness_equipment": ("fitness_equipment", "strength_training", "elliptical", "indoor_rowing", "stair_climbing",
                          "hiit", "cardio_training", "yoga", "pilates", "breathwork"),
}


def _family(key):
    return {fam for fam, members in FAMILIES.items() if key in members}


def check_task(params, day, since=None):
    """minutes and/or km (either reaches it), optional type, total of the day or one activity (single).
    since = {"ids": [...]}: activities already there when a play round appeared don't count."""
    if not key_set():
        return {"ok": False, "message": "Add your Garmin personal API key in Beweging → Garmin first."}
    try:
        sync(day, day)
    except FitnessError as e:
        if not synced_after(day, time.time() - 3 * 3600):
            return {"ok": False, "message": str(e)}
    acts = _matching(day, params, exclude=set((since or {}).get("ids") or []))
    want_min, want_km = float(params.get("minutes") or 0), float(params.get("km") or 0)
    if params.get("single"):
        best_min = max((a["minutes"] for a in acts), default=0)
        best_km = max((a["km"] for a in acts), default=0)
        mins, km = best_min, best_km
    else:
        mins, km = sum(a["minutes"] for a in acts), sum(a["km"] for a in acts)
    ok = bool((want_min and mins >= want_min) or (want_km and km >= want_km))
    what = (params.get("activity_type") or "activity").replace("_", " ")
    parts = []
    if want_min:
        parts.append(f"{mins:g}/{want_min:g} min")
    if want_km:
        parts.append(f"{km:.2f}/{want_km:g} km")
    msg = " or ".join(parts) + f" of {what}" + (" in one activity" if params.get("single") else "") + \
        (" since this play round started" if since else " today")
    if not acts:
        msg += ". Nothing recorded yet: sync your watch with the Garmin Connect app"
    return {"ok": ok, "value": mins, "target": want_min, "message": msg,
            "ids": [a["id"] for a in activities(day)]}


# ---------------------------------------------------------------- weekly goal


def _goal_setting():
    s = db.get_setting("fitness_goal") or {}
    cur = _clean_goal({**DEFAULT_GOAL, **(s.get("current") or {})})
    nxt = s.get("next")
    return cur, (_clean_goal({**DEFAULT_GOAL, **nxt}) if nxt else None), s.get("next_from") or "", s.get("since") or ""


def _clean_goal(g):
    """Workout days per week (2-7, default 3) set the daily cap: goal ÷ days, rounded up. So the week's goal always
    takes at least that many days, and never one."""
    minutes = max(10, min(int(g.get("minutes") or 150), 2000))
    days = max(MIN_DAYS, min(int(g.get("days") or DEFAULT_GOAL["days"]), MAX_DAYS))
    cap = -(-minutes // days)
    # The long day (4.21): one day a week counts up to long_cap instead of the daily cap, but never so much that the
    # week could be done in fewer than `days` days. None = the rules before it (a week that started earlier);
    # 0 = no long day. With it (0 included), play rewards come only from minutes that don't count toward the goal.
    max_long = minutes - (days - 2) * cap - 1
    long_cap = g.get("long_cap")
    if long_cap is not None:
        long_cap = int(long_cap or 0)
        long_cap = min(long_cap, max_long) if long_cap > cap else 0
        long_cap = long_cap if long_cap > cap else 0
    return {"on": bool(g.get("on")), "minutes": minutes, "days": days, "daily_cap": cap, "long_cap": long_cap,
            "max_long": max_long,
            "metric": g.get("metric") if g.get("metric") in METRICS else "activities", "lock": bool(g.get("lock", True))}


def goal_for(week, vacation=True):
    """The week's goal. With vacation days in the week (vacation.py) only the other days' share is owed: `minutes` is
    that share (`full` the goal itself, `vacation_days` how many); the daily cap stays the goal's."""
    cur, nxt, nxt_from, _ = _goal_setting()
    g = nxt if nxt and week >= nxt_from else cur
    if not vacation:
        return g
    from . import vacation as vac
    n = len(vac.week_days_on(week))
    if not n:
        return g
    return {**g, "full": g["minutes"], "vacation_days": n, "minutes": vac.required(g["minutes"], week)}


def set_goal(new):
    """A change applies from next Monday; the week in progress keeps its goal."""
    cur, nxt, nxt_from, since = _goal_setting()
    today = roster.today()
    this_week = week_start(today)
    if nxt and this_week >= nxt_from:  # the planned change has started: it is the current goal now
        cur, nxt = nxt, None
    clean = _clean_goal({**new, "long_cap": new.get("long_cap", LONG_DEFAULT)})
    start = _add(this_week, 7)
    if clean["on"] and not cur["on"] and not since:
        since = start
    db.set_setting("fitness_goal", {"current": cur, "next": clean, "next_from": start, "since": since or start, "v": 2})
    db.log("settings", f"weekly activity goal from {start}: {clean}")
    return goal_view()


def goal_view():
    today = roster.today()
    s = db.get_setting("fitness_goal") or {}
    return {"this_week": goal_for(week_start(today), vacation=False),
            "next_week": goal_for(_add(week_start(today), 7), vacation=False),
            "from": _add(week_start(today), 7), "set_up": bool(s), "penalty_tasks": PENALTY_TASKS,
            "penalty_min": PENALTY_MIN}


def long_choice(week):
    """The owner's pick for a week's long day: "auto" (the longest workout so far), "none", or a day of that week."""
    c = (db.get_setting("fitness_long_day") or {}).get(week, "auto")
    return c if c in ("auto", "none") or c in week_days(week) else "auto"


def long_day(week, g, raws):
    """Which day counts up to the long cap: the pinned day, or the longest workout so far (the earliest on a tie)
    once it goes past the daily cap. None when the week has no long day."""
    if not g.get("long_cap"):
        return None
    c = long_choice(week)
    if c == "none":
        return None
    if c != "auto":
        return c
    from . import vacation
    best = None
    for d in week_days(week):
        if vacation.on(d):
            continue
        if d in raws and raws[d] > g["daily_cap"] and (best is None or raws[d] > raws[best]):
            best = d
    return best


def set_long_day(choice):
    """Pick this week's long day ("auto", "none" or a day of this week). Any day of the week can be picked, also one
    that has passed: it decides whether those minutes count toward the goal or pay play."""
    today = roster.today()
    week = week_start(today)
    if choice not in ("auto", "none") and choice not in week_days(week):
        raise FitnessError("Pick a day of this week, Auto or No long day.")
    if not goal_for(week).get("long_cap"):
        raise FitnessError("This week has no long day (it starts with the goal from next Monday).")
    s = {w: c for w, c in (db.get_setting("fitness_long_day") or {}).items() if w >= _add(week, -70)}
    s[week] = choice
    db.set_setting("fitness_long_day", s)
    db.log("fitness", f"long day for the week of {week}: {choice}")
    return week_view(today)


def _account(week, owed, g, through=None):
    """Day by day through a week: first make up what's owed, then count toward the week, each at most the day's cap
    (the long day's cap on the long day). Minutes that make up an earlier week don't count for this one. With the
    long-day rules a day stops counting once the week's goal is reached, and what doesn't count is `free` (it pays
    play rewards)."""
    from . import vacation
    v2 = g.get("long_cap") is not None
    days = week_days(week)
    raws = {d: day_minutes(d, g["metric"]) for d in days if not (through and d > through)}
    long = long_day(week, g, raws)
    debt, counted, per = owed, 0, []
    for d in days:
        cap = g["long_cap"] if d == long else g["daily_cap"]
        if d not in raws:
            per.append({"day": d, "minutes": 0, "paid": 0, "counted": 0, "future": True, "cap": cap,
                        "long": d == long, "free": 0, "vacation": vacation.on(d)})
            continue
        raw = raws[d]
        if vacation.on(d):  # vacation: its minutes pay play time (reserve.earn_activity), not the goal
            per.append({"day": d, "minutes": raw, "paid": 0, "counted": 0, "future": False, "cap": cap,
                        "long": False, "free": 0, "vacation": True})
            continue
        pay = min(raw, debt, cap)
        debt -= pay
        cnt = min(raw - pay, cap, max(0, g["minutes"] - counted)) if v2 else min(raw - pay, cap)
        counted += cnt
        per.append({"day": d, "minutes": raw, "paid": pay, "counted": cnt, "future": False, "cap": cap,
                    "long": d == long, "free": raw - pay - cnt})
    return {"debt": debt, "paid": owed - debt, "counted": counted, "per": per, "pay_cap": g["daily_cap"],
            "long_day": long}


def ledger(today=None):
    """Walk the weeks since the goal began. A missed week resets: the whole goal is owed again (not added to what's
    still owed). Returns what's owed coming into this week, what's made up, what's left, and the missed weeks."""
    today = today or roster.today()
    _, _, _, since = _goal_setting()
    this_week = week_start(today)
    none = {"owed": 0, "paid": 0, "left": 0, "unknown": None, "pay_cap": 0, "paid_today": 0, "missed": []}
    if not since or since >= this_week:
        return none
    owed, unknown, missed = 0, None, []
    w = week_start(since)
    while w < this_week:
        g = goal_for(w)
        end_ts = roster.day_start_ts(_add(w, 7))
        # (a week wholly on vacation owes nothing: no need to check it)
        if g["on"] and g["minutes"] > 0 and not synced_after(week_days(w)[-1], end_ts):
            unknown = w  # the week's last day must have been synced after the week ended, so late uploads are in
        acc = _account(w, owed, g)
        owed = acc["debt"]
        if g["on"] and g["lock"] and acc["counted"] < g["minutes"]:
            owed = max(owed, g["minutes"])
            missed.append(w)
        w = _add(w, 7)
    acc = _account(this_week, owed, goal_for(this_week), through=today)
    today_row = next(x for x in acc["per"] if x["day"] == today)
    return {"owed": owed, "paid": acc["paid"], "left": acc["debt"], "unknown": unknown, "pay_cap": acc["pay_cap"],
            "paid_today": today_row["paid"], "missed": missed}


def lock_check(day):
    """None, or why Steam stays shut: a missed week not made up yet, or a week that couldn't be checked. Also adds the
    missed week's extra study tasks (once)."""
    from . import vacation
    if day != roster.today() or vacation.on(day):
        return None  # vacation: no activity lock (what's owed waits until it's over)
    led = ledger(day)
    if led["unknown"]:
        return {"reason": "unknown", "week": led["unknown"],
                "message": "Last week's activity couldn't be checked with Garmin yet. Steam opens once it is "
                           "(check Beweging → Garmin). A broken watch? The emergency key opens everything." if key_set()
                           else "The weekly activity goal needs your Garmin key (Beweging → Garmin) to check last week."}
    if led["missed"]:
        _penalty(day, led["missed"][-1])
    if led["left"] > 0:
        g = goal_for(week_start(day))
        today_room = max(0, led["pay_cap"] - led["paid_today"])
        days_more = -(-led["left"] // max(led["pay_cap"], 1))
        when = (f"Up to {today_room} more count today; " if today_room else "Today's share is done; ") + \
            f"at least {days_more} more workout day{'s' if days_more != 1 else ''} to go (at most {led['pay_cap']} " \
            "minutes a day)."
        return {"reason": "owed", "left": led["left"], "owed": led["owed"], "paid": led["paid"],
                "today_room": today_room, "days_more": days_more, "days": g["days"],
                "message": f"Weekly activity goal missed, so it starts over: {led['owed']} minutes over at least "
                           f"{-(-led['owed'] // max(led['pay_cap'], 1))} days before Steam opens, whatever the study "
                           f"({led['paid']}/{led['owed']} done). {when} They don't count toward this week."}
    return None


def _penalty(day, week):
    """A missed week: two extra 15-minute study tasks, once, on the first day it's known (normally Monday). Leftovers
    first (unfinished study tasks from before that weren't carried over), then fresh ones."""
    done = db.get_setting("fitness_penalties") or []
    if week in done or week_start(day) != _add(week, 7):
        return
    db.set_setting("fitness_penalties", (done + [week])[-20:])
    from . import reserve
    lost = reserve.wipe(day, f"activity week of {week} missed")
    if lost:
        db.log("fitness", f"{day}: the reserve ({lost} min) is gone: activity week of {week} missed")
    conn = db.connect()
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks WHERE day = ?", (day,)).fetchone()[0]
    on_day = {r["activity_id"] for r in conn.execute("SELECT activity_id FROM tasks WHERE day = ?", (day,))}
    pool = sorted((a for a in roster.activities(enabled_only=True)
                   if a["kind"] not in ("garmin", "textbook", "anki", "bw_reading", "bw_cards", "bw_diary")
                   and a["category"] != "exercise"
                   and a["in_pool"] and 8 <= a["est_min"] <= 25),
                  key=lambda a: (a["id"] in on_day, abs(a["est_min"] - PENALTY_MIN)))
    for i in range(PENALTY_TASKS):
        if i < len(pool):
            a = pool[i]
            row = roster._task_row(day, a, "carry", pos + i)
            row["name"] = f"Extra: {a['name']}"
        else:
            row = {"day": day, "activity_id": None, "name": f"Extra: study — {PENALTY_MIN} minutes", "category": "other",
                   "kind": "timer", "est_min": PENALTY_MIN, "source": "carry", "position": pos + i,
                   "params": {"minutes": PENALTY_MIN, "note_words": 20, "screenshot": "off",
                              "note_prompt": "Wat heb je geoefend? (minimaal 20 woorden)"}}
        row["progress"] = {"penalty": f"activity week of {week} missed"}
        roster._insert_task(row)
    db.log("fitness", f"{day}: {PENALTY_TASKS} extra study tasks for the missed activity week of {week}")


def rest_plan(start):
    """The rest days planned for the week starting `start` (planning only: they never lock or unlock anything)."""
    p = db.get_setting("fitness_rest_plan") or {}
    return sorted(p.get("days") or []) if p.get("week") == start else []


def _plan(day, start, g, total, per, idx, planned, extra_rest=0):
    """The days still ahead and what they need. Today is one of them until an activity has synced for it; after that
    the projection is spread over the days after today only (a second activity today just lowers what's left).
    One rest day is assumed until one is taken; planned rest days come on top of it. The assumed one is dropped
    when the days ahead can't hold what's left without it (at most the daily cap counts a day)."""
    first = idx + 1 if per[idx]["minutes"] > 0 else idx
    ahead = [x["day"] for x in per[first:] if not x.get("vacation")]
    planned = [d for d in planned if d in ahead]
    past_rest = next((x["day"] for x in per[:idx]
                      if x["minutes"] == 0 and x["day"] not in rest_plan(start) and not x.get("vacation")), None)
    remaining = max(0, g["minutes"] - total)
    open_days = len(ahead) - len(planned) - extra_rest
    bonus = long_bonus(start, g, per, ahead)
    assumed = 1 if (not past_rest and open_days > 1
                    and remaining <= (open_days - 1) * g["daily_cap"] + bonus) else 0
    active = max(0, open_days - assumed)
    need = -(-remaining // active) if remaining and active else 0
    return {"ahead": ahead, "planned": planned, "past_rest": past_rest, "assumed_rest": bool(assumed),
            "active": active, "need": need, "fits": remaining <= active * g["daily_cap"] + (bonus if active else 0),
            "remaining": remaining}


def long_bonus(start, g, per, ahead):
    """Extra room the long day still gives the days ahead: when it isn't used up on a day that has passed (and isn't
    switched off)."""
    if not g.get("long_cap") or long_choice(start) == "none":
        return 0
    if any(x.get("long") and x["day"] not in ahead for x in per):
        return 0
    return g["long_cap"] - g["daily_cap"]


def week_view(day=None):
    """For the Today page and the reminder: this week day by day, the last 7 days, the pace, and the minutes a day
    still needed on the days ahead (see _plan). Before a goal starts, next week's goal is shown as a preview."""
    from . import vacation
    day = day or roster.today()
    start = week_start(day)
    g, preview = goal_for(start), False
    if not g["on"] and goal_for(_add(start, 7))["on"]:
        g, preview = goal_for(_add(start, 7)), True
    led = ledger(day) if not preview and g["on"] else {"owed": 0, "paid": 0, "left": 0, "unknown": None}
    acc = _account(start, led.get("owed", 0), g, through=day)
    days = week_days(start)
    idx = days.index(day)
    total = acc["counted"]
    per = acc["per"]
    p = _plan(day, start, g, total, per, idx, rest_plan(start))
    remaining = p["remaining"]
    today_counted = per[idx]["counted"]
    today_cap = per[idx].get("cap", g["daily_cap"])
    bonus = long_bonus(start, g, per, [x["day"] for x in per[idx + 1:]])
    later = sum(1 for x in per[idx + 1:] if not x.get("vacation"))
    reachable = total + (0 if per[idx].get("vacation") else today_cap - today_counted) + g["daily_cap"] * later \
        + (bonus if later else 0) >= g["minutes"]
    can_more = remaining > 0 and _plan(day, start, g, total, per, idx, p["planned"], extra_rest=1)["fits"]
    types = {}
    for a in db.connect().execute("SELECT day, type_key FROM fitness_activities WHERE day >= ? AND day <= ? "
                                  "ORDER BY start_local", (days[0], days[-1])):
        types.setdefault(a["day"], []).append(a["type_key"])
    for x in per:
        x["types"] = types.get(x["day"], [])
        x["ahead"] = x["day"] in p["ahead"]
        x["rest_planned"] = x["day"] in p["planned"]
        x["projected"] = p["need"] if x["ahead"] and not x["rest_planned"] else 0
        x["can_rest"] = x["ahead"] and not x["rest_planned"] and can_more
    expected = g["minutes"] * min(idx, ACTIVE_DAYS) / ACTIVE_DAYS  # by the start of today
    rolling = sum(day_minutes(_add(day, -i), g["metric"]) for i in range(7))  # today and the 6 days before
    behind = g["on"] and total < expected * 0.9 and remaining > 0
    last = db.get_setting("garmin_last_sync") or {}
    return {"goal": g, "preview": preview, "total": total, "remaining": remaining, "per_day": per,
            "need_per_day": p["need"], "active_days_left": p["active"], "today_done": per[idx]["minutes"] > 0,
            "rest_taken": bool(p["past_rest"]), "rest_day": p["past_rest"], "assumed_rest": p["assumed_rest"],
            "rest_planned": p["planned"], "plan_fits": p["fits"],
            "long_day": acc.get("long_day"), "long_choice": long_choice(start), "long_cap": g.get("long_cap"),
            "rewards_from_free": g.get("long_cap") is not None, "week_reward": week_reward(day),
            "expected_by_today": round(expected), "behind": behind, "reachable": reachable,
            "daily_cap": g["daily_cap"], "today_counted": today_counted, "rolling_7d": rolling,
            "rolling_avg": round(rolling / 7, 1), "ledger": led, "today": day_minutes(day, g["metric"]),
            "key_set": key_set(), "last_sync": last.get("at"), "sync_error": last.get("error"),
            "vacation": vacation.fitness_week(start, day), "vacation_today": vacation.on(day)}


def set_rest(day, rest):
    """Plan (or unplan) a rest day this week, for planning only. A rest day can be planned on a day ahead without an
    activity, as long as the days left can still hold the goal under the daily cap."""
    today = roster.today()
    start = week_start(today)
    if week_start(day) != start:
        raise FitnessError("Rest days can be planned for this week only.")
    v = week_view(today)
    row = next(x for x in v["per_day"] if x["day"] == day)
    planned = [d for d in rest_plan(start) if d != day]
    if rest:
        if not row["ahead"]:
            raise FitnessError("A rest day can be planned on today (before any activity) or a day ahead.")
        if not row["can_rest"] and not row["rest_planned"]:
            raise FitnessError(f"With at most {v['daily_cap']} minutes a day, the days left need every one of them "
                               f"for the {v['remaining']} minutes still to go.")
        planned.append(day)
    db.set_setting("fitness_rest_plan", {"week": start, "days": sorted(planned)})
    db.log("fitness", f"rest day {'planned' if rest else 'unplanned'}: {day}")
    return week_view(today)


DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def reminder(day=None):
    """The daily reminder: where the week stands, the minutes a day still needed with one rest day, and whether the
    rest day is used. Also before the goal starts. None without a goal (this week or next)."""
    day = day or roster.today()
    if not key_set():
        return None
    v = week_view(day)
    g = v["goal"]
    if not g["on"]:
        return None
    if v["vacation_today"] and v["vacation"]:
        f = v["vacation"]
        return ("Activity on vacation", f"{f['minutes']} of {f['target']} minutes on this week's vacation days"
                + (f": the {f['bonus']}-minute reward is yours. " if f["reached"] else
                   f" (reach it for {f['bonus']} minutes of play after the vacation). ")
                + "Nothing is required; every activity minute pays play time.")
    if v["remaining"] <= 0:
        return ("Activity: weekly goal reached", f"{v['total']} of {g['minutes']} minutes this week. Goed bezig!")
    rest = (f"Rest day taken ({DAY_NAMES[dt.date.fromisoformat(v['rest_day']).weekday()]})." if v["rest_taken"]
            else "Your rest day is still free." if v["assumed_rest"] else "No room left for a rest day.")
    lines = [f"{v['total']} of {g['minutes']} minutes this week"
             + (" (a practice run: the goal starts Monday)" if v["preview"] else "") + ".",
             f"≈ {v['need_per_day']} min a day for the {v['active_days_left']} workout day"
             f"{'s' if v['active_days_left'] != 1 else ''} left{' after today' if v['today_done'] else ''}"
             f"{_planned_text(v)}. {rest}",
             f"At most {g['daily_cap']} minutes count per day ({g['minutes']} over {g['days']} workout days)."]
    if not v["reachable"]:
        lines.append("At most the daily cap counts, so the goal is out of reach this week: do what you can.")
    elif v["behind"]:
        lines.append(f"Behind the pace ({v['expected_by_today']} by today): don't leave it all for Sunday.")
    title = "Activity: behind this week" if v["behind"] else "Activity today"
    return (title, " ".join(lines))


def _planned_text(v):
    names = [DAY_NAMES[dt.date.fromisoformat(d).weekday()] for d in v["rest_planned"]]
    return f" (rest planned: {', '.join(names)})" if names else ""


def pace_warning(day=None):
    r = reminder(day)
    return r[1] if r and r[0] == "Activity: behind this week" else None


# ---------------------------------------------------------------- rewards (play-time mode)


def rewards_setting(day=None):
    s = db.get_setting("fitness_rewards") or {}
    day = day or roster.today()
    use = s.get("next") if s.get("next") and day >= (s.get("from") or "") else s.get("current")
    return {**DEFAULT_REWARDS, **(use or {})}


def set_rewards(new):
    s = db.get_setting("fitness_rewards") or {}
    today = roster.today()
    cur = rewards_setting(today)
    clean = {"on": bool(new.get("on")), "ratio": max(0.0, min(float(new.get("ratio") or 0), 2.0)),
             "cap": max(0, min(int(new.get("cap") or 0), 240))}
    db.set_setting("fitness_rewards", {"current": cur, "next": clean, "from": roster.tomorrow()})
    return {"today": rewards_setting(today), "tomorrow": rewards_setting(roster.tomorrow())}


def reward_minutes(day):
    """Play minutes earned by a day's activity: all its minutes × the ratio, up to the cap (the rules before the long
    day, and whenever no weekly goal is on)."""
    r = rewards_setting(day)
    if not r["on"] or not key_set():
        return 0
    return int(min(r["cap"], day_minutes(day, "activities") * r["ratio"]))


def week_reward(day):
    """With the long-day rules: the play minutes the week has earned through `day`. Only minutes that don't count
    toward the goal (or a missed week's makeup) pay: past a day's cap (90 on the long day, 50 otherwise) or once the
    goal is reached; × the ratio, up to the reward cap a day. Worked out for the whole week each time, so moving
    the long day can't pay the same minutes twice. None under the earlier rules."""
    week = week_start(day)
    g = goal_for(week)
    if not g["on"] or g.get("long_cap") is None:
        return None
    if not key_set():
        return 0
    led = ledger(day)
    acc = _account(week, led.get("owed", 0), g, through=day)
    total = 0
    for x in acc["per"]:
        if x["future"]:
            continue
        r = rewards_setting(x["day"])
        if r["on"] and x["free"] > 0:
            total += int(min(r["cap"], x["free"] * r["ratio"]))
    return total
