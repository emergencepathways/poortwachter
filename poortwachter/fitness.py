"""Activity from a Garmin watch, through Garmin's official Personal API (the owner's own key, her own data only).

What it does:
- Daily task (kind "garmin"): minutes or kilometres today, optionally of one activity type, as a total or in one
  activity. In a play-time round only activities recorded after the round appeared count (progress.since).
- Weekly goal: e.g. 150 activity minutes per calendar week (Monday to Sunday, study days). A week that falls short
  leaves the shortfall owed, and Steam stays locked until it is made up; minutes that pay it back don't count for the
  new week. Changes to the goal start the next Monday, so they never weaken the week in progress.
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
DEFAULT_GOAL = {"on": False, "minutes": 150, "metric": "activities", "lock": True}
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
                               "key in Garmin Connect and enter it in Settings → Garmin.") from None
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
        raise FitnessError("Add your Garmin personal API key in Settings → Garmin.")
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
    try:
        sync(_add(week_start(today), -7), today)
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
        return {"ok": False, "message": "Add your Garmin personal API key in Settings → Garmin first."}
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
    cur = {**DEFAULT_GOAL, **(s.get("current") or {})}
    nxt = s.get("next")
    return cur, ({**DEFAULT_GOAL, **nxt} if nxt else None), s.get("next_from") or "", s.get("since") or ""


def goal_for(week):
    cur, nxt, nxt_from, _ = _goal_setting()
    return nxt if nxt and week >= nxt_from else cur


def set_goal(new):
    """A change applies from next Monday; the week in progress keeps its goal."""
    cur, nxt, nxt_from, since = _goal_setting()
    today = roster.today()
    this_week = week_start(today)
    if nxt and this_week >= nxt_from:  # the planned change has started: it is the current goal now
        cur, nxt = nxt, None
    clean = {"on": bool(new.get("on")), "minutes": max(10, min(int(new.get("minutes") or 150), 2000)),
             "metric": new.get("metric") if new.get("metric") in METRICS else "activities",
             "lock": bool(new.get("lock", True))}
    start = _add(this_week, 7)
    if clean["on"] and not cur["on"] and not since:
        since = start
    db.set_setting("fitness_goal", {"current": cur, "next": clean, "next_from": start, "since": since or start})
    db.log("settings", f"weekly activity goal from {start}: {clean}")
    return goal_view()


def goal_view():
    today = roster.today()
    return {"this_week": goal_for(week_start(today)), "next_week": goal_for(_add(week_start(today), 7)),
            "from": _add(week_start(today), 7)}


def _week_total(start, metric):
    return sum(day_minutes(d, metric) for d in week_days(start))


def ledger(today=None):
    """Walk the weeks since the goal began. Returns what's owed now and whether last week could be checked."""
    today = today or roster.today()
    _, _, _, since = _goal_setting()
    this_week = week_start(today)
    owed, unknown, last_short = 0, None, 0
    if not since or since >= this_week:
        return {"owed": 0, "paid": 0, "left": 0, "unknown": None, "last_short": 0}
    w = week_start(since)
    while w < this_week:
        g = goal_for(w)
        end_ts = roster.day_start_ts(_add(w, 7))
        if g["on"] and not all(synced_after(d, end_ts) for d in week_days(w)[-1:]):
            # The week's last day must have been synced after the week ended, so late uploads are in.
            unknown = w
        total = _week_total(w, g["metric"])
        pay = min(total, owed)
        owed -= pay
        short = max(0, g["minutes"] - (total - pay)) if g["on"] and g["lock"] else 0
        owed += short
        last_short = short
        w = _add(w, 7)
    g = goal_for(this_week)
    paid = min(_week_total(this_week, g["metric"]), owed)
    return {"owed": owed, "paid": paid, "left": owed - paid, "unknown": unknown, "last_short": last_short}


def lock_check(day):
    """None, or why Steam stays shut: a weekly shortfall not made up yet, or a week that couldn't be checked."""
    if day != roster.today():
        return None
    led = ledger(day)
    if led["unknown"]:
        return {"reason": "unknown", "week": led["unknown"],
                "message": "Last week's activity couldn't be checked with Garmin yet. Steam opens once it is "
                           "(check Settings → Garmin)." if key_set() else
                           "The weekly activity goal needs your Garmin key (Settings → Garmin) to check last week."}
    if led["left"] > 0:
        return {"reason": "owed", "left": led["left"], "owed": led["owed"], "paid": led["paid"],
                "message": f"Weekly activity goal missed: {led['left']} more minutes of activity open Steam "
                           f"({led['paid']}/{led['owed']} made up). They don't count toward this week."}
    return None


def week_view(day=None):
    """For the Today page: this week, the last 7 days, the pace, and the minutes a day still needed."""
    day = day or roster.today()
    start = week_start(day)
    g = goal_for(start)
    metric = g["metric"]
    days = week_days(start)
    per_day = [{"day": d, "minutes": day_minutes(d, metric)} for d in days]
    led = ledger(day) if g["on"] else {"owed": 0, "paid": 0, "left": 0, "unknown": None}
    raw_total = sum(x["minutes"] for x in per_day if x["day"] <= day)
    total = raw_total - led.get("paid", 0)  # minutes making up last week don't count for this one
    idx = days.index(day)
    past = per_day[:idx]
    rest_taken = any(x["minutes"] == 0 for x in past)
    days_left = 7 - idx  # today included
    active_left = days_left - (0 if rest_taken or days_left <= 1 else 1)
    remaining = max(0, g["minutes"] - total)
    need_per_day = -(-remaining // max(active_left, 1)) if remaining else 0
    expected = g["minutes"] * min(idx, ACTIVE_DAYS) / ACTIVE_DAYS  # by the start of today
    rolling = sum(day_minutes(_add(day, -i), metric) for i in range(7))  # today and the 6 days before
    behind = g["on"] and total < expected * 0.9 and remaining > 0
    last = db.get_setting("garmin_last_sync") or {}
    return {"goal": g, "total": total, "remaining": remaining, "per_day": per_day, "need_per_day": need_per_day,
            "active_days_left": active_left, "rest_taken": rest_taken, "expected_by_today": round(expected),
            "behind": behind, "rolling_7d": rolling, "rolling_avg": round(rolling / 7, 1),
            "ledger": led, "today": day_minutes(day, metric), "key_set": key_set(),
            "last_sync": last.get("at"), "sync_error": last.get("error")}


def pace_warning(day=None):
    """A short warning for a notification, or None."""
    if not goal_for(week_start(day or roster.today()))["on"] or not key_set():
        return None
    v = week_view(day)
    if not v["behind"]:
        return None
    return (f"{v['total']} of {v['goal']['minutes']} activity minutes this week, behind the pace of "
            f"{v['expected_by_today']}. About {v['need_per_day']} min a day for the next {v['active_days_left']} days "
            "keeps it in reach.")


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
    """Extra play minutes earned by today's activity (play-time mode only)."""
    r = rewards_setting(day)
    if not r["on"] or not key_set():
        return 0
    return int(min(r["cap"], day_minutes(day, "activities") * r["ratio"]))
