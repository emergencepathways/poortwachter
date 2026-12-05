"""Watch timers (4.28): a timer task that counts by itself, only while a lesson video plays.

For video courses such as Learn Dutch with Kim (a Teachable school), where the work is watching. A task with
`params.watch` (a key of SITES) isn't started by hand: every PROBE_EVERY seconds, while it's on today's roster and not
done, the watchdog looks at the owner's desktop session:

- media players in the browser, through MPRIS on the session bus (`gdbus`; Chrome, Firefox and the like announce a
  playing video there, the same signal the media keys use): PlaybackStatus, and the page address (`xesam:url`) or the
  media's title when the browser gives them;
- the windows' titles (`xprop`), only when the playing media doesn't say where it's from: a browser window shows its
  open tab's title, and a Teachable lesson's title ends with the school's name.

It counts while a browser plays and that media is the site's (its address, or a title that names the school, or a
window showing the site with nothing else playing). Each probe that finds it playing adds the time since the last
probe, at most MAX_CREDIT seconds, so a sleeping computer or a stopped service never adds more. Paused, another tab
playing, or the site not open: nothing. Nothing about the probe is kept but the state and the media's title (shown on
the task, gone with the task's progress).

When detection can't work on this computer (no session bus, or the browser announces no media), the owner can switch
that day's task to the ordinary timer (`manual`), which counts while Poortwachter's panel is open, like any timer.
"""

import re
import subprocess
import time

from . import db, roster

PROBE_EVERY = 15
MAX_CREDIT = 30
BROWSERS = ("chrome", "chromium", "firefox", "brave", "vivaldi", "edge", "opera", "epiphany", "librewolf")

SITES = {
    "learndutchwithkim": {
        "name": "Learn Dutch with Kim",
        "url": "https://sso.teachable.com/secure/login",
        "hosts": ("learndutchwithkim", "teachable.com"),
        "titles": ("learn dutch with kim", "dutch with kim"),
        # the player inside a lesson may come from a video host: then the window shows whose lesson it is
        "players": ("hotmart", "wistia", "vimeo", "teachablecdn", "bunny", "vidyard"),
    },
}

_last_probe = {}  # task id → time of the last probe that ran


def _run(user, args):
    """Run a command in the owner's desktop session. Returns its output, or None if it couldn't run."""
    from .watchdog import _user_env
    try:
        r = subprocess.run(["runuser", "-u", user, "--", *args], env=_user_env(user), capture_output=True,
                           text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


_STR = r"'((?:[^'\\]|\\.)*)'"


def parse_names(out):
    """The MPRIS players of browsers from DBus ListNames' output."""
    names = re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out or "")
    return [n for n in names if n.split(".")[3].lower().startswith(BROWSERS)]


def parse_player(out):
    """PlaybackStatus, xesam:url and xesam:title from Properties.GetAll's output."""
    def get(key):
        m = re.search(rf"'{re.escape(key)}': <{_STR}>", out or "")
        return m.group(1).replace("\\'", "'") if m else ""
    st = re.search(r"'PlaybackStatus': <'(\w+)'>", out or "")
    return {"status": st.group(1) if st else "", "url": get("xesam:url"), "title": get("xesam:title")}


def parse_clients(out):
    return re.findall(r"0x[0-9a-fA-F]+", (out or "").split("#", 1)[-1])


def parse_title(out):
    m = re.search(r'=\s*"(.*)"\s*$', (out or "").strip())
    return m.group(1).replace('\\"', '"') if m else ""


def _matches(site, text):
    t = (text or "").lower()
    return any(h in t for h in site["hosts"]) or any(n in t for n in site["titles"])


def window_titles(user):
    out = _run(user, ["xprop", "-root", "_NET_CLIENT_LIST"])
    if out is None:
        return []
    titles = []
    for wid in parse_clients(out)[:80]:
        t = parse_title(_run(user, ["xprop", "-id", wid, "_NET_WM_NAME"]))
        if t:
            titles.append(t)
    return titles


def probe(user, key):
    """What the owner's browser is doing for the site: playing / paused / elsewhere / closed / unavailable."""
    site = SITES[key]
    names_out = _run(user, ["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",
                            "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames"])
    if names_out is None:
        return {"state": "unavailable", "title": "", "why": "no desktop session to look at"}
    players = []
    for n in parse_names(names_out):
        p = parse_player(_run(user, ["gdbus", "call", "--session", "--dest", n, "--object-path",
                                     "/org/mpris/MediaPlayer2", "--method", "org.freedesktop.DBus.Properties.GetAll",
                                     "org.mpris.MediaPlayer2.Player"]))
        players.append(p)
    playing = [p for p in players if p["status"] == "Playing"]
    for p in playing:
        if p["url"] and _matches(site, p["url"]) or _matches(site, p["title"]):
            return {"state": "playing", "title": p["title"]}
    titles = None
    # media that doesn't say which page it's on: no address, or a video host's
    unknown = [p for p in playing if not p["url"] or any(h in p["url"].lower() for h in site.get("players", ()))]
    if unknown or not playing:
        titles = window_titles(user)
    site_open = any(_matches(site, t) for t in titles or [])
    if unknown and site_open and len(playing) == len(unknown) == 1:
        return {"state": "playing", "title": unknown[0]["title"]}
    if playing:
        return {"state": "elsewhere", "title": ""}
    return {"state": "paused" if site_open else "closed", "title": ""}


def _watch_tasks(day):
    out = []
    for t in roster.tasks_for(day):
        if t["kind"] == "timer" and (t["params"] or {}).get("watch") in SITES and t["status"] == "todo" \
                and not (t["progress"] or {}).get("manual"):
            out.append(t)
    return out


def tick(user, now=None):
    """From the watchdog, every few seconds: probe at most every PROBE_EVERY seconds while a watch task is open."""
    now = now or time.time()
    tasks = _watch_tasks(roster.today())
    if not tasks:
        return None
    t = tasks[0]
    last = _last_probe.get(t["id"])
    if last and now - last < PROBE_EVERY:
        return None
    _last_probe[t["id"]] = now
    res = probe(user, t["params"]["watch"])
    for t in tasks:  # normally one; the same video counts once for each
        prog = t["progress"] or {}
        w = prog.get("watch") or {}
        secs = float(prog.get("seconds", 0))
        if res["state"] == "playing" and w.get("state") == "playing" and w.get("at"):
            secs += min(now - float(w["at"]), MAX_CREDIT)
        prog["seconds"] = secs
        prog["watch"] = {"state": res["state"], "at": now, "title": res.get("title", "")[:200],
                         "why": res.get("why", "")}
        roster.save_progress(t["id"], prog)
    return res


def status(task):
    prog = task["progress"] or {}
    w = prog.get("watch") or {}
    stale = not w.get("at") or time.time() - float(w["at"]) > 3 * PROBE_EVERY
    return {"seconds": int(prog.get("seconds", 0)), "needed": int(task["params"].get("minutes", 0)) * 60,
            "state": "waiting" if stale else w.get("state"), "title": w.get("title", ""), "why": w.get("why", ""),
            "manual": bool(prog.get("manual"))}


def use_manual(task):
    """Detection doesn't work here: today's task becomes an ordinary timer (counts while the panel is open)."""
    prog = task["progress"] or {}
    prog["manual"] = True
    prog.pop("last_beat", None)
    roster.save_progress(task["id"], prog)
    db.log("timer", f"task {task['id']}: watch timer switched to the ordinary timer")
    return status({**task, "progress": prog})
