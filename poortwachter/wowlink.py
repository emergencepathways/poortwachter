"""The World of Warcraft companion: the Poortwachter addon (wow/Poortwachter) shows play time inside the game.

WoW addons can't talk to other programs, so this uses the same pattern as the TSM Desktop App and the WeakAuras
Companion, which Blizzard has allowed for years:

- Poortwachter writes one data file, Data.lua, into the addon's own folder (Interface/AddOns/Poortwachter). The game
  reads it when the UI loads (logging in, or a /reload the owner clicks). It's rewritten when something changes and
  every WRITE_EVERY seconds while an hour of play is open, so a login always gets a recent number.
- The addon keeps requests for more time in its SavedVariables (WTF/Account/<ACCOUNT>/SavedVariables/
  Poortwachter.lua), which the game writes to disk on a reload or logout. Poortwachter reads that file, adds the time
  from the reserve under the normal rules (play.extend: 1:1 before the hour's first minute is played, double after,
  nothing once it has ended) and writes the outcome back into Data.lua.

Nothing here reads game memory, sends input to the game or automates play.

The countdown in the game can only ever show less time than Poortwachter allows, never more: the data file holds
the seconds left when it was written, and the addon subtracts all the time that has passed since (Poortwachter only
counts while Steam is open). Time added outside the game shows up after the next reload; Poortwachter says it out
loud when it's added.

Files in the user's home are written by a child process running as the user (never as root), so a symlink in the
WoW folder can't make the service write anywhere else.
"""

import glob
import json
import os
import pwd
import re
import shutil
import time
from pathlib import Path

from . import __version__, db, play, reserve, roster

ADDON = "Poortwachter"
SRC = Path(__file__).resolve().parent.parent / "wow" / ADDON
DATA_FILE = "Data.lua"
FORMAT = 1
WRITE_EVERY = 30          # seconds between rewrites while an hour of play is open
RESCAN_EVERY = 600        # seconds between looks for WoW installs
REQUEST_MAX_AGE = 15 * 60  # older requests (or from another day) are never applied
REQUEST_MAX_MIN = 120
HANDLED_KEEP = 40
SV_MAX_BYTES = 512 * 1024
WOW_GLOB = ".local/share/Steam/steamapps/compatdata/*/pfx/drive_c/Program Files (x86)/World of Warcraft"
FLAVOR = re.compile(r"^_[a-z0-9_]+_$")


def _clock():
    return time.time()


class WowError(Exception):
    pass


# ---------------------------------------------------------------- finding WoW


def settings():
    s = db.get_setting("wow") or {}
    paths = [p for p in (s.get("paths") or []) if isinstance(p, str) and p.strip()]
    return {"paths": paths, "sound": bool(s.get("sound", False))}


def save_settings(new):
    paths = []
    for p in (new.get("paths") or []):
        p = str(p).strip()
        if not p:
            continue
        if not os.path.isabs(p):
            raise WowError(f"Use a full path: {p}")
        paths.append(p.rstrip("/"))
    db.set_setting("wow", {"paths": paths[:10]})
    return settings()


def _flavors_in(root):
    """`_forever_`, `_classic_era_`… under a "World of Warcraft" folder (or root itself when it's one of them)."""
    root = Path(root)
    if FLAVOR.match(root.name) and root.is_dir():
        return [root]
    try:
        return sorted(p for p in root.iterdir() if p.is_dir() and FLAVOR.match(p.name)
                      and ((p / "Interface").is_dir() or (p / "WTF").is_dir() or any(p.glob("*.exe"))))
    except OSError:
        return []


def detect(home):
    """Every WoW flavor folder in the user's Steam (Proton) prefixes, plus the paths set in Settings."""
    roots = sorted(glob.glob(os.path.join(home, WOW_GLOB)))
    roots += settings()["paths"]
    seen, out = set(), []
    for r in roots:
        for f in _flavors_in(r):
            key = os.path.realpath(f)
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out


def addon_dir(flavor):
    return Path(flavor) / "Interface" / "AddOns" / ADDON


def source_version():
    m = re.search(r"^## Version:\s*(\S+)", (SRC / f"{ADDON}.toc").read_text(), re.M)
    return m.group(1) if m else "?"


def installed_version(flavor):
    try:
        m = re.search(r"^## Version:\s*(\S+)", (addon_dir(flavor) / f"{ADDON}.toc").read_text(), re.M)
    except OSError:
        return None
    return m.group(1) if m else "?"


def _home(user):
    return pwd.getpwnam(user).pw_dir


# ---------------------------------------------------------------- writing as the user


def _as_user(user, fn):
    """Run fn() in a child process with the user's uid/gid when we're root; directly otherwise (tests)."""
    if os.geteuid() != 0:
        return fn()
    pw = pwd.getpwnam(user)
    pid = os.fork()
    if pid == 0:  # child: drop to the user, do the file work, leave without running any parent cleanup
        code = 1
        try:
            os.setgroups([])
            os.setgid(pw.pw_gid)
            os.setuid(pw.pw_uid)
            os.umask(0o022)
            fn()
            code = 0
        except BaseException:  # noqa: BLE001
            code = 1
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    if os.waitstatus_to_exitcode(status) != 0:
        raise WowError("Couldn't write into the WoW folder.")


def _atomic_write(path, text):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def install(user, flavor=None):
    """Copy the addon into one flavor (or every flavor found), with a fresh data file. Returns the folders written."""
    found = detect(_home(user))
    if flavor:
        flavors = [f for f in found if str(f) == str(flavor)]
        if not flavors:
            raise WowError("Unknown WoW folder.")
    else:
        flavors = found
    if not flavors:
        raise WowError("No World of Warcraft install found. Add its folder in Settings → World of Warcraft.")
    files = {p.name: p.read_text(encoding="utf-8") for p in SRC.iterdir() if p.suffix in (".lua", ".toc")}
    files[DATA_FILE] = render(snapshot())
    done = []
    for fl in flavors:
        dest = addon_dir(fl)

        def work(dest=dest):
            dest.mkdir(parents=True, exist_ok=True)
            for name, text in files.items():
                _atomic_write(dest / name, text)
        _as_user(user, work)
        done.append(str(dest))
        db.log("wow", f"addon {source_version()} installed in {dest}")
    LINK.last_write, LINK.scanned = 0, 0  # the watchdog picks the new folder up on its next tick
    return done


# ---------------------------------------------------------------- the data file


def snapshot(state=None):
    """What the addon gets: today's play state as numbers, and what happened to recent requests."""
    state = state or roster.lock_state()
    p = state.get("play") or {}
    now = int(_clock())
    data = {"format": FORMAT, "app": __version__, "generated": now, "day": state["day"],
            "day_ends": int(roster.next_reset().timestamp()), "alerts": list(play.ALERTS)}
    if p.get("phase") == "play":
        data.update(mode="play", seconds_left=int(p["seconds_left"]), hour=int(p["hour"]),
                    earned=int(p["earned"]), extra=int(p["extra"]), used=int(p["used"]),
                    reserve=float(p["reserve"]), extend_cost=int(p["extend_cost"]),
                    double_cost=int(reserve.EXTEND_COST))
    elif state.get("unlocked"):
        data["mode"] = "open"   # Steam open for the rest of the day (play-time mode off, free day, emergency key)
    else:
        data["mode"] = "locked"
        if p.get("phase") == "study":
            data["round"] = int(p.get("round") or 0)
    handled = db.get_setting("wow_handled") or {}
    data["handled"] = {k: {kk: v[kk] for kk in ("ok", "minutes", "cost", "msg") if kk in v}
                       for k, v in handled.items()}
    return data


def _lua(v, indent=1):
    pad = "  " * indent
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "nil"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else f"{v:.1f}"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "") + '"'
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(_lua(x, indent + 1) for x in v) + " }"
    if isinstance(v, dict):
        if not v:
            return "{}"
        lines = []
        for k, x in v.items():
            key = k if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(k)) else "[" + _lua(str(k)) + "]"
            lines.append(f"{pad}{key} = {_lua(x, indent + 1)},")
        return "{\n" + "\n".join(lines) + "\n" + "  " * (indent - 1) + "}"
    raise TypeError(type(v))


def render(data):
    return ("-- Written by Poortwachter. Don't edit: it's replaced every time your play time changes.\n"
            f"PoortwachterData = {_lua(data)}\n")


# ---------------------------------------------------------------- reading SavedVariables


class LuaParseError(ValueError):
    pass


def parse_lua_assignments(text):
    """The `Name = value` assignments of a SavedVariables file, with plain values only (tables, strings, numbers,
    booleans, nil). Anything else is an error; nothing is ever run."""
    tokens = re.compile(r"""\s+|--\[\[.*?\]\]|--[^\n]*|(?P<str>"(?:\\.|[^"\\])*")|(?P<num>-?(?:0x[0-9a-fA-F]+|\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+))
                            |(?P<name>[A-Za-z_][A-Za-z0-9_]*)|(?P<sym>[{}\[\]=,;])""", re.S | re.X)
    toks, pos = [], 0
    while pos < len(text):
        m = tokens.match(text, pos)
        if not m:
            raise LuaParseError(f"unexpected text at {pos}")
        pos = m.end()
        for kind in ("str", "num", "name", "sym"):
            if m.group(kind) is not None:
                toks.append((kind, m.group(kind)))
                break
    i = 0

    def peek():
        return toks[i] if i < len(toks) else (None, None)

    def take(expect=None):
        nonlocal i
        if i >= len(toks):
            raise LuaParseError("unexpected end")
        t = toks[i]
        if expect and t[1] != expect:
            raise LuaParseError(f"expected {expect}, got {t[1]}")
        i += 1
        return t

    def string(s):
        body = s[1:-1]
        return re.sub(r"\\(n|t|r|\\|\"|'|\d{1,3}|\n)",
                      lambda m: {"n": "\n", "t": "\t", "r": "\r", "\n": "\n"}.get(m.group(1))
                      or (chr(int(m.group(1))) if m.group(1).isdigit() else m.group(1)), body)

    def value(depth=0):
        if depth > 20:
            raise LuaParseError("too deep")
        kind, v = take()
        if kind == "str":
            return string(v)
        if kind == "num":
            n = float(int(v, 16)) if v.lower().startswith(("0x", "-0x")) else float(v)
            return int(n) if n == int(n) and abs(n) < 2 ** 53 else n
        if kind == "name" and v in ("true", "false", "nil"):
            return {"true": True, "false": False, "nil": None}[v]
        if v == "{":
            out, arr = {}, []
            while peek()[1] != "}":
                if peek()[1] == "[":
                    take("[")
                    k = value(depth + 1)
                    take("]")
                    take("=")
                    out[k] = value(depth + 1)
                elif peek()[0] == "name" and i + 1 < len(toks) and toks[i + 1][1] == "=" and \
                        peek()[1] not in ("true", "false", "nil"):
                    k = take()[1]
                    take("=")
                    out[k] = value(depth + 1)
                else:
                    arr.append(value(depth + 1))
                if peek()[1] in (",", ";"):
                    take()
            take("}")
            for n, x in enumerate(arr, 1):
                if x is not None:
                    out.setdefault(n, x)
            return out
        raise LuaParseError(f"unexpected {v}")

    result = {}
    while i < len(toks):
        kind, name = take()
        if kind != "name":
            raise LuaParseError(f"unexpected {name}")
        take("=")
        result[name] = value()
    return result


def _as_list(t):
    if isinstance(t, list):
        return t
    if isinstance(t, dict):
        return [t[k] for k in sorted(k for k in t if isinstance(k, int))]
    return []


def read_requests(sv_path):
    """The requests in one account's SavedVariables file ([] when there are none or it can't be read)."""
    try:
        fd = os.open(sv_path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            raw = f.read(SV_MAX_BYTES + 1)
    except OSError:
        return []
    if len(raw) > SV_MAX_BYTES:
        return []
    try:
        db_ = parse_lua_assignments(raw.decode("utf-8", errors="replace")).get("PoortwachterDB") or {}
    except LuaParseError:
        return []
    out = []
    for r in _as_list(db_.get("requests") if isinstance(db_, dict) else None):
        if isinstance(r, dict) and isinstance(r.get("id"), str) and len(r["id"]) <= 40:
            out.append(r)
    return out


def sv_files(flavors):
    out = []
    for fl in flavors:
        out += glob.glob(os.path.join(str(fl), "WTF", "Account", "*", "SavedVariables", f"{ADDON}.lua"))
    return sorted(out)


# ---------------------------------------------------------------- applying requests


def _remember(rid, entry):
    handled = db.get_setting("wow_handled") or {}
    entry["ts"] = _clock()
    handled[rid] = entry
    if len(handled) > HANDLED_KEEP:
        handled = dict(sorted(handled.items(), key=lambda kv: kv[1].get("ts", 0))[-HANDLED_KEEP:])
    db.set_setting("wow_handled", handled)


def apply_request(r, now=None):
    """One request from the game. Returns the outcome, or None when it was handled before."""
    now = now or _clock()
    rid = r["id"]
    if rid in (db.get_setting("wow_handled") or {}):
        return None
    try:
        minutes = int(r.get("minutes") or 0)
        created = float(r.get("created") or 0)
    except (TypeError, ValueError):
        minutes, created = 0, 0
    out = {"ok": False, "minutes": minutes, "cost": 0}
    if r.get("day") != roster.today() or not (now - REQUEST_MAX_AGE <= created <= now + 60):
        out["msg"] = "Too old: requests count only within 15 minutes, on the same day."
    elif not 1 <= minutes <= REQUEST_MAX_MIN:
        out["msg"] = f"Ask for 1 to {REQUEST_MAX_MIN} minutes."
    else:
        st = roster.lock_state().get("play") or {}
        cost = minutes * play.extend_cost(st) if st.get("phase") == "play" else 0
        try:
            play.extend(minutes)
            out.update(ok=True, cost=cost,
                       msg=f"+{minutes} min added ({cost:g} from your reserve" +
                           (", double because play had started)" if cost > minutes else ")"))
        except play.PlayError as e:
            out["msg"] = str(e)
    _remember(rid, out)
    db.log("wow", f"request {rid}: {out['msg']}")
    return out


# ---------------------------------------------------------------- the loop (from the watchdog)


class Link:
    def __init__(self):
        self.flavors = []
        self.scanned = 0
        self.last_write = 0
        self.last_sig = None
        self.sv_mtimes = {}


LINK = Link()


def tick(user, announce=None, now=None):
    """Called from the watchdog every few seconds: find installs now and then, pick up requests from the game, keep
    the data file current. `announce(minutes)` says an extension out loud."""
    now = now or _clock()
    if now - LINK.scanned > RESCAN_EVERY:
        LINK.scanned = now
        LINK.flavors = [f for f in detect(_home(user)) if addon_dir(f).is_dir()]
        for f in LINK.flavors:  # keep the addon's own files up to date with this version of Poortwachter
            if installed_version(f) != source_version():
                try:
                    install(user, f)
                except (WowError, OSError) as e:
                    db.log("wow-error", repr(e)[:300])
    if not LINK.flavors:
        return
    changed = False
    for sv in sv_files(LINK.flavors):
        try:
            m = os.stat(sv, follow_symlinks=False).st_mtime
        except OSError:
            continue
        if LINK.sv_mtimes.get(sv) == m:
            continue
        LINK.sv_mtimes[sv] = m
        for r in read_requests(sv):
            res = apply_request(r, now)
            if res is not None:
                changed = True
                if res["ok"] and announce:
                    announce(res["minutes"])
    publish(user, force=changed, now=now)


def publish(user, force=False, now=None):
    now = now or _clock()
    data = snapshot()
    sig = json.dumps({k: v for k, v in data.items() if k not in ("generated", "seconds_left", "used")},
                     sort_keys=True)
    due = now - LINK.last_write >= (WRITE_EVERY if data["mode"] == "play" else RESCAN_EVERY)
    if not (force or due or sig != LINK.last_sig):
        return False
    text = render(data)
    for fl in LINK.flavors:
        dest = addon_dir(fl)

        def work(dest=dest):
            if dest.is_dir() and not dest.is_symlink():
                _atomic_write(dest / DATA_FILE, text)
        try:
            _as_user(user, work)
        except (WowError, OSError) as e:
            db.log("wow-error", repr(e)[:300])
    LINK.last_write, LINK.last_sig = now, sig
    return True


def view(user):
    flavors = detect(_home(user))
    return {"source_version": source_version(),
            "installs": [{"path": str(f), "flavor": f.name.strip("_").replace("_", " "),
                          "installed": installed_version(f), "accounts": len(sv_files([f]))} for f in flavors],
            "settings": settings()}


def remove(user, flavor):
    """Take the addon out of one flavor folder (only one that detect() knows)."""
    flavors = {str(f): f for f in detect(_home(user))}
    if flavor not in flavors:
        raise WowError("Unknown WoW folder.")
    dest = addon_dir(flavors[flavor])
    _as_user(user, lambda: shutil.rmtree(dest) if dest.is_dir() and not dest.is_symlink() else None)
    LINK.scanned = 0
