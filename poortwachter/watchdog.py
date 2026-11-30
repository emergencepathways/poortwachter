"""Keeps Steam closed while today's roster is unfinished.

Runs inside the root service. Every few seconds it scans /proc for Steam,
its web helper, and anything started by Steam (native or Proton games carry
SteamAppId / SteamGameId in their environment), but only for the watched
desktop user. When locked it asks them to close, then forces them."""

import os
import pwd
import signal
import subprocess
import threading
import time

from . import config, db, fitness, play, roster

# Process names (as in /proc/PID/comm, max 15 chars). Steam's helpers with
# generic names (reaper, pv-bwrap) are caught by their command line instead,
# so an unrelated program called "reaper" is left alone.
STEAM_NAMES = {"steam", "steam.sh", "steamwebhelper", "steamerrorrepor", "steam-runtime-l"}
CMDLINE_PATTERNS = (
    "/.steam/", "/.local/share/Steam/", "/steamapps/", "com.valvesoftware.Steam",
    "/usr/lib/steam/", "/usr/games/steam", "steam-runtime",
)
ENV_MARKERS = (b"SteamAppId=", b"SteamGameId=", b"STEAM_COMPAT_APP_ID=")

SCAN_EVERY = 3
NOTIFY_EVERY = 60


def _read(path, mode="rb"):
    try:
        with open(path, mode) as f:
            return f.read()
    except OSError:
        return None


def steam_pids(uid, extra_names=(), extra_patterns=()):
    me = {os.getpid(), os.getppid()}
    names = STEAM_NAMES | set(extra_names)
    patterns = CMDLINE_PATTERNS + tuple(extra_patterns)
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid in me:
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
        except OSError:
            continue
        comm = (_read(f"/proc/{pid}/comm", "r") or "").strip()
        cmd = (_read(f"/proc/{pid}/cmdline") or b"").replace(b"\0", b" ").decode(errors="replace")
        if "poortwachter" in cmd:
            continue
        hit = comm in names or any(p in cmd for p in patterns)
        if not hit:
            env = _read(f"/proc/{pid}/environ") or b""
            hit = any(m in env for m in ENV_MARKERS)
        if hit:
            found.append((pid, comm or cmd[:40]))
    return found


def kill(pids, grace=4):
    for pid, _ in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.time() + grace
    alive = list(pids)
    while alive and time.time() < deadline:
        time.sleep(0.3)
        alive = [(p, n) for p, n in alive if os.path.exists(f"/proc/{p}")]
    for pid, _ in alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _user_env(user):
    pw = pwd.getpwnam(user)
    env = {
        "HOME": pw.pw_dir, "USER": user, "LOGNAME": user,
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "DISPLAY": os.environ.get("POORTWACHTER_DISPLAY", ":0"),
        "XDG_RUNTIME_DIR": f"/run/user/{pw.pw_uid}",
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{pw.pw_uid}/bus",
    }
    xauth = os.path.join(pw.pw_dir, ".Xauthority")
    if os.path.exists(xauth):
        env["XAUTHORITY"] = xauth
    return env


def run_as_user(user, args):
    """Run a desktop command (notify-send, xdg-open) in the user's session."""
    try:
        subprocess.Popen(["runuser", "-u", user, "--", *args], env=_user_env(user),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def open_window(user):
    url = f"http://{config.HOST}:{config.PORT}/"
    run_as_user(user, ["sh", "-c", f"/usr/local/bin/poortwachter-window || xdg-open {url}"])


def notify(user, state, open_app=True):
    p = state.get("play") or {}
    if state.get("fitness"):
        body = state["fitness"]["message"]
    elif p.get("phase") == "study" and p.get("round"):
        left = p["total"] - p["done"]
        body = (f"Your hour of play is used up. {left} task{'s' if left != 1 else ''} (~{p['minutes_left']} min) "
                "earn the next hour. Eerst Nederlands, dan spelen!")
    else:
        left = state["total"] - state["done"]
        body = (f"{left} study task{'s' if left != 1 else ''} left today (~{state['minutes_left']} min). "
                "Eerst Nederlands, dan spelen!")
    run_as_user(user, ["notify-send", "-a", "Poortwachter", "-i", "dialog-information",
                       "Steam is locked", body])
    if open_app:
        open_window(user)


# Sounds from the freedesktop theme (Linux Mint has it); canberra first, then PulseAudio/PipeWire's paplay.
def _sound(user, name, times=1):
    one = (f"canberra-gtk-play -i {name} 2>/dev/null || "
           f"paplay /usr/share/sounds/freedesktop/stereo/{name}.oga 2>/dev/null")
    run_as_user(user, ["sh", "-c", f"for i in $(seq {int(times)}); do {one}; done"])


def play_alert(user, minutes):
    """Warnings before the hour of play ends: 30 and 15 minutes are a notice, 5 minutes is urgent (critical
    notification that stays on screen, an alarm sound three times, and the Poortwachter window comes up)."""
    if minutes <= 5:
        run_as_user(user, ["notify-send", "-a", "Poortwachter", "-u", "critical", "-i", "dialog-warning",
                           f"⚠ {minutes} minutes of play left!",
                           "Save your game NOW. Steam closes automatically in 5 minutes."])
        _sound(user, "alarm-clock-elapsed", 3)
        open_window(user)
    else:
        run_as_user(user, ["notify-send", "-a", "Poortwachter", "-u", "normal", "-i", "dialog-information",
                           f"{minutes} minutes of play left",
                           "Find a good moment to save. Steam closes when the hour is up."])
        _sound(user, "bell" if minutes <= 15 else "message", 1)


def play_over(user):
    run_as_user(user, ["notify-send", "-a", "Poortwachter", "-u", "critical", "-i", "dialog-warning",
                       "Speeltijd voorbij: Steam is closed",
                       "A new round of 90 minutes of study earns the next hour."])
    _sound(user, "complete", 1)
    open_window(user)


class Watchdog(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name="watchdog")
        self.stop = threading.Event()
        self.last_notify = 0
        self.last_auto = 0
        self.last_seen = None  # play-time mode: when Steam was last seen open
        self.pace_warned = None  # the day the activity pace warning was last given

    def run(self):
        conf = config.read_conf()
        user = conf.get("user")
        if not user:
            db.log("watchdog", "no user in /etc/poortwachter.conf, so the watchdog is off")
            return
        uid = pwd.getpwnam(user).pw_uid
        while not self.stop.is_set():
            try:
                self.tick(user, uid, conf)
            except Exception as e:  # noqa: BLE001 — never die
                db.log("watchdog-error", repr(e))
            self.stop.wait(SCAN_EVERY)

    def pace(self, user, day):
        """Once a day from 09:00: the activity reminder (minutes a day still needed with one rest day, whether the rest
        day is used, a warning when behind), with today's weather suggestion. Also before the goal starts."""
        if self.pace_warned == day or time.localtime().tm_hour < 9:
            return
        self.pace_warned = day
        r = fitness.reminder(day)
        if not r:
            return
        title, body = r
        try:
            from . import weather
            extra = weather.line(weather.suggest())
        except Exception:  # noqa: BLE001 — the reminder goes out without the weather
            extra = ""
        run_as_user(user, ["notify-send", "-a", "Poortwachter", "-u", "normal", "-i", "dialog-information",
                           title, (body + (" " + extra if extra else ""))[:600]])

    def tick(self, user, uid, conf):
        # Automatic checks (Anki/Boekenwurm) every 3 minutes, so finishing your
        # reviews opens Steam even if the app isn't open.
        if time.time() - self.last_auto > 180:
            self.last_auto = time.time()
            from . import actions
            actions.auto_check_all()
        state = roster.lock_state()
        self.pace(user, state["day"])
        p = state.get("play") or {}
        if state["unlocked"] and p.get("phase") != "play":
            return
        pids = steam_pids(uid, conf["extra_process_names"], conf["extra_cmdline_patterns"])
        now = time.time()
        if state["unlocked"]:
            # Play-time mode: count the time Steam is open; warn, then close it when the hour is up.
            if not pids:
                self.last_seen = None
                return
            gap = now - self.last_seen if self.last_seen else SCAN_EVERY
            self.last_seen = now
            res = play.use(state["day"], p["round"], gap)
            for minutes in res["alerts"]:
                play_alert(user, minutes)
            if not res["ended"]:
                return
            self.last_seen = None
            self.last_notify = now  # play_over is the notice for this minute
            play_over(user)
            kill(pids, grace=1)
            db.log("blocked", "play-time hour used up")
            return
        if not pids:
            return
        if now - self.last_notify > NOTIFY_EVERY:
            self.last_notify = now
            notify(user, state)
        kill(pids)
        db.log("blocked", ", ".join(sorted({n for _, n in pids}))[:200])


class Jobs(threading.Thread):
    """Background chores, whoever is logged in: calendar import (hourly), Garmin activity (every 10 minutes)."""
    daemon = True

    def __init__(self):
        super().__init__(name="jobs")
        self.stop = threading.Event()
        self.last_sync = 0

    def run(self):
        self.stop.wait(20)
        while not self.stop.is_set():
            from . import ical
            now = time.time()
            try:
                if now - self.last_sync > 3600 and db.get_setting("ical_feeds"):
                    self.last_sync = now
                    ical.sync()
            except Exception as e:  # noqa: BLE001
                db.log("calendar-error", repr(e)[:300])
            try:
                fitness.auto_sync()  # Garmin: this week and last, every 10 minutes
            except Exception as e:  # noqa: BLE001
                db.log("garmin-error", repr(e)[:300])
            self.stop.wait(60)
