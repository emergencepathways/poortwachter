"""What you can do with a task, per kind. Every rule is enforced here on the
service side, so the browser can't tick something off on its own."""

import os
import random
import shutil
import subprocess
import time

from . import config, db, diary, dutch, fitness, roster, textbook, verify_anki, verify_boekenwurm


class ActionError(Exception):
    pass


def _today_task(task_id):
    t = roster.task(task_id)
    if not t:
        raise ActionError("No such task.")
    if t["day"] != roster.today():
        raise ActionError("Only today's tasks can be worked on.")
    if t["mystery"] and not t["revealed"]:
        raise ActionError("Reveal the mystery task first.")
    if t["status"] == "done":
        raise ActionError("Already done.")
    return t


# ---------------------------------------------------------------- automatic checks


def check(task_id):
    t = _today_task(task_id)
    p = t["params"]
    if t["kind"] == "anki":
        res = verify_anki.check(p, t["day"])
    elif t["kind"] == "bw_reading" and t.get("round"):
        # A play-time round: only reading after the round started counts (what's already read today paid for
        # earlier hours). The baseline is taken when the round appears, or at the first check.
        since = t["progress"].get("since")
        if since is None:
            since = reading_baseline(task_id)
            if since is None:
                raise ActionError("Boekenwurm can't be reached right now, so this round's reading can't start yet. "
                                  "Try again in a minute, or swap it for another activity.")
            t = _today_task(task_id)
        res = verify_boekenwurm.check_reading(p, t["day"], since=since)
    elif t["kind"] == "bw_reading":
        res = verify_boekenwurm.check_reading(p, t["day"])
    elif t["kind"] == "garmin":
        since = None
        if t.get("round"):  # a play-time round: only activities recorded after it appeared
            since = t["progress"].get("since")
            if since is None:
                since = reading_baseline(task_id)
                if since is None:
                    raise ActionError("Garmin can't be reached right now, so this round's activity can't start yet. "
                                      "Try again in a minute, or swap it for another activity.")
        res = fitness.check_task(p, t["day"], since=since)
        res.pop("ids", None)
    elif t["kind"] == "bw_cards":
        res = verify_boekenwurm.check_cards(p, t["day"])
    elif t["kind"] == "bw_diary":
        res = verify_boekenwurm.check_diary(p, t["day"])
    else:
        raise ActionError("This task isn't checked automatically.")
    prog = t["progress"]
    prog.update({"last_check": time.time(), "message": res.get("message"), "value": res.get("value"),
                 "target": res.get("target")})
    res.pop("summary", None)
    roster.save_progress(task_id, prog)
    if res.get("ok"):
        roster.complete(task_id, {"checked": res.get("message")})
    return res


def reading_baseline(task_id):
    """Note how much Boekenwurm reading already counts today, for a reading task in a play-time round. Returns the
    baseline, or None when Boekenwurm can't be asked (then the first successful check sets it, which can only
    make the task stricter, never easier)."""
    t = roster.task(task_id)
    if not t or t["kind"] not in ("bw_reading", "garmin") or not t.get("round"):
        return None
    prog = t["progress"]
    if prog.get("since") is not None:
        return prog["since"]
    if t["kind"] == "garmin":  # Garmin: the activities already there don't count for the round
        res = fitness.check_task(t["params"], t["day"])
        if "ids" not in res or not fitness.synced_after(t["day"], time.time() - 120):
            return None
        prog["since"] = {"ids": res["ids"]}
        roster.save_progress(task_id, prog)
        return prog["since"]
    res = verify_boekenwurm.check_reading(t["params"], t["day"])
    if "totals" not in res:
        return None
    prog["since"] = res["totals"]
    roster.save_progress(task_id, prog)
    return prog["since"]


def auto_check_all():
    """Called by the service every few minutes so the lock opens even if the
    app isn't open."""
    day = roster.today()
    roster.ensure_roster(day)
    for t in roster.tasks_for(day):
        if t["status"] == "done" or t["kind"] not in ("anki", "bw_reading", "bw_cards", "bw_diary", "garmin"):
            continue
        if t["mystery"] and not t["revealed"]:
            continue
        try:
            check(t["id"])
        except Exception:  # noqa: BLE001 — a failing check must never stop the loop
            pass


# ---------------------------------------------------------------- timers

BEAT_GAP = 75  # seconds; browsers slow timers in background tabs to ~1/min, so allow that, but a longer gap means the panel was closed


def beat(task_id, running=True):
    """The open page sends a heartbeat every ~10 s while the timer runs. Only
    covered time counts, so closing the tab pauses the timer."""
    t = _today_task(task_id)
    if t["kind"] != "timer":
        raise ActionError("Not a timer task.")
    prog = t["progress"]
    now = time.time()
    last = prog.get("last_beat")
    secs = float(prog.get("seconds", 0))
    if running and last and now - last <= BEAT_GAP:
        secs += now - last
    prog["seconds"] = secs
    prog["last_beat"] = now if running else None
    prog["running"] = running
    roster.save_progress(task_id, prog)
    need = int(t["params"].get("minutes", 0)) * 60
    return {"seconds": int(secs), "needed": need, "timer_done": secs >= need}


SCREENSHOT_MODES = ("off", "optional", "required")
MAX_SCREENSHOT = 15 * 1024 * 1024
_IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))


def screenshot_mode(t):
    mode = (t.get("params") or {}).get("screenshot") or "off"
    return mode if mode in SCREENSHOT_MODES else "off"


def _image_ext(data):
    for magic, ext in _IMAGE_TYPES:
        if data.startswith(magic):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_screenshot(task_id, data):
    """A screenshot that proves a timer task (e.g. the results page on Oefenen.nl). Only real images (checked by
    their first bytes) are kept; a new one replaces the old one."""
    t = _today_task(task_id)
    if t["kind"] != "timer" or screenshot_mode(t) == "off":
        raise ActionError("This task doesn't take a screenshot.")
    if t["status"] == "done":
        raise ActionError("This task is already done.")
    if len(data) < 200:
        raise ActionError("The screenshot arrived empty. Try again, or save it as a file and choose that.")
    if len(data) > MAX_SCREENSHOT:
        raise ActionError("That image is over 15 MB. Crop it or save it as JPG.")
    ext = _image_ext(data)
    if not ext:
        raise ActionError("That isn't an image Poortwachter can keep (PNG, JPG, WebP or GIF).")
    config.PROOF_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{t['day']}_{task_id}_{int(time.time())}.{ext}"
    path = config.PROOF_DIR / name
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, 0o600)
    prog = t["progress"]
    old = prog.get("screenshot")
    prog["screenshot"] = name
    roster.save_progress(task_id, prog)
    if old and old != name:
        try:
            (config.PROOF_DIR / os.path.basename(old)).unlink()
        except OSError:
            pass
    return {"ok": True, "screenshot": name}


def finish_timer(task_id, note):
    t = _today_task(task_id)
    need = int(t["params"].get("minutes", 0)) * 60
    secs = float(t["progress"].get("seconds", 0))
    if secs < need:
        raise ActionError(f"The timer isn't finished: {int(secs // 60)} of {need // 60} minutes.")
    shot = t["progress"].get("screenshot")
    if screenshot_mode(t) == "required" and not shot:
        raise ActionError("Add a screenshot of your results first (this task asks for one; Settings → Study time).")
    min_words = int(t["params"].get("note_words", 0))
    if min_words:
        ok, msg = dutch.check(note, min_words)
        if not ok:
            raise ActionError(msg)
    ev = {"note": note, "seconds": int(secs)}
    if shot:
        ev["screenshot"] = shot
    return roster.complete(task_id, ev)


# ---------------------------------------------------------------- notes & honour


def submit_note(task_id, text):
    t = _today_task(task_id)
    if t["kind"] != "note":
        raise ActionError("Not a writing task.")
    ok, msg = dutch.check(text, int(t["params"].get("min_words", 30)))
    if not ok:
        raise ActionError(msg)
    ev = {"note": text}
    if t["progress"].get("prompt"):
        ev["prompt"] = t["progress"]["prompt"]
    return roster.complete(task_id, ev)


def submit_honor(task_id, note, link=""):
    t = _today_task(task_id)
    if t["kind"] != "honor":
        raise ActionError("Not an honour task.")
    need = int(t["params"].get("note_words", 0))
    if need and len(dutch.words(note)) < need:
        raise ActionError(f"Write at least {need} words about it (Dutch or English).")
    return roster.complete(task_id, {"note": note, "link": link})


# ---------------------------------------------------------------- speaking


def speaking_prompt(task_id):
    return task_prompt(task_id)["prompt"]


def task_prompt(task_id):
    """The prompt for a speaking or writing task: a fixed one from the activity, or one drawn at random (speaking
    prompts from Settings; the diary's 20 prompts, with an English line), kept for the day once drawn."""
    t = _today_task(task_id)
    prog = t["progress"]
    if t["params"].get("prompt"):
        return {"prompt": t["params"]["prompt"], "translation": "", "fixed": True}
    if not prog.get("prompt") or prog.get("reroll"):
        if t["params"].get("prompt_set") == "diary":
            nl, en = random.choice([p for p in diary.PROMPTS if p[0] != prog.get("prompt")] or diary.PROMPTS)
            prog["prompt"], prog["translation"] = nl, en
        else:
            prompts = db.get_setting("speaking_prompts") or db.SPEAKING_PROMPTS
            prog["prompt"], prog["translation"] = random.choice(prompts), ""
        prog["reroll"] = False
        roster.save_progress(task_id, prog)
    return {"prompt": prog["prompt"], "translation": prog.get("translation", ""), "fixed": False}


def new_prompt(task_id):
    t = _today_task(task_id)
    prog = t["progress"]
    prog["reroll"] = True
    roster.save_progress(task_id, prog)
    return task_prompt(task_id)


def _duration(path):
    if shutil.which("ffprobe"):
        try:
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                  "-of", "default=nw=1:nk=1", path],
                                 capture_output=True, text=True, timeout=30).stdout.strip()
            if out and out != "N/A":
                return float(out)
            # WebM from MediaRecorder often lacks a duration header; decode it.
            out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "null", "-",
                                  "-progress", "pipe:1"], capture_output=True, text=True, timeout=120).stdout
            ms = [int(line.split("=")[1]) for line in out.splitlines()
                  if line.startswith("out_time_ms=") and line.split("=")[1].isdigit()]
            if ms:
                return max(ms) / 1_000_000
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return None


def save_recording(task_id, data, client_seconds, ext="webm"):
    t = _today_task(task_id)
    if t["kind"] != "recording":
        raise ActionError("Not a speaking task.")
    if len(data) < 2000:
        raise ActionError(f"The recording arrived empty ({len(data)} bytes). Record again; if it keeps happening, open "
                          "Poortwachter in your browser (http://127.0.0.1:7623) and record there.")
    name = f"{t['day']}_{task_id}_{int(time.time())}.{ext if ext in ('webm', 'ogg', 'm4a', 'wav') else 'webm'}"
    path = config.RECORDING_DIR / name
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, 0o600)
    secs = _duration(str(path))
    if secs is None:
        # No ffprobe: trust the browser's clock, but sanity-check the size
        # (Opus speech is at least ~1.5 kB per second).
        secs = min(float(client_seconds or 0), len(data) / 1500)
    prompt = speaking_prompt(task_id)
    db.connect().execute("INSERT INTO recordings (task_id, file, seconds, prompt, ts) VALUES (?,?,?,?,?)",
                         (task_id, name, secs, prompt, time.time()))
    need = int(t["params"].get("min_seconds", 60))
    if secs < need:
        return {"ok": False, "seconds": round(secs),
                "message": f"Saved, but it's {round(secs)} s. Record at least {need} s in one go."}
    roster.complete(task_id, {"recording": name, "seconds": round(secs), "prompt": prompt})
    return {"ok": True, "seconds": round(secs), "message": "Goed gedaan! Recording saved."}


def recordings(limit=60):
    return [dict(r) for r in db.connect().execute(
        "SELECT r.*, t.name AS task_name FROM recordings r LEFT JOIN tasks t ON t.id = r.task_id "
        "ORDER BY r.ts DESC LIMIT ?", (limit,))]


# ---------------------------------------------------------------- tasks that can't be done right now


def blocked(task_id):
    """Why today's task can't be done right now (and may be replaced), or None. For now: textbook work that needs
    Claude while the key or its credit doesn't work, or a textbook with nothing left to serve."""
    from . import oefenen
    t = roster.task(task_id)
    if not t or t["kind"] != "textbook" or t["status"] == "done":
        return None
    bid = t["params"].get("textbook_id") or db.get_setting("active_textbook")
    st = textbook.claude_status()
    if bid and oefenen.has_bank(bid):
        prog = t["progress"]
        if prog.get("unit") or oefenen._next_unit(int(bid), set(prog.get("skipped", []))):
            return None
        if not st["ok"]:
            return "The exercises left in your book need Claude to check them, and Claude isn't working: " + st["reason"]
        return "There are no exercises left to do in your book."
    if not st["ok"]:
        return "Textbook grading needs Claude, and it isn't working: " + st["reason"]
    return None


def replacements(task_id):
    t = roster.task(task_id)
    if not t:
        raise ActionError("No such task.")
    on_day = {x["activity_id"] for x in roster.tasks_for(t["day"])}
    acts = [a for a in roster.activities(enabled_only=True)
            if a["kind"] != "textbook" and a["id"] not in on_day]
    close = [a for a in acts if a["est_min"] >= t["est_min"] - 5]
    return close or acts


def replace_blocked(task_id, activity_id=None):
    """Swap a task that can't be done right now for another activity (chosen, or drawn at random). The new task is
    at least as long when possible, so today doesn't get lighter."""
    t = _today_task(task_id)
    reason = blocked(task_id)
    if not reason:
        raise ActionError("This task can be done, so it can't be replaced.")
    options = replacements(task_id)
    if not options:
        raise ActionError("There's nothing to replace it with.")
    if activity_id:
        a = next((x for x in options if x["id"] == int(activity_id)), None)
        if not a:
            raise ActionError("That activity can't replace it (already on today's list, or too short).")
    else:
        a = random.choices(options, weights=[max(x["weight"], 0.1) for x in options])[0]
    import json
    db.connect().execute(
        "UPDATE tasks SET activity_id=?, name=?, category=?, kind=?, params=?, est_min=?, progress=?, mystery=0 "
        "WHERE id=?",
        (a["id"], a["name"], a["category"], a["kind"], json.dumps(a["params"]),
         max(a["est_min"], t["est_min"]) if a["kind"] != "timer" else a["est_min"],
         json.dumps({"replaced": t["name"], "reason": reason}), task_id))
    db.log("replaced", f"{t['day']}: {t['name']} → {a['name']} ({reason[:120]})")
    return roster.public_task(roster.task(task_id))


# ---------------------------------------------------------------- textbook


def textbook_target(task_id):
    """Which set this task is about: the next one in the queue, fixed once
    chosen so it doesn't move under you."""
    t = _today_task(task_id)
    prog = t["progress"]
    if prog.get("set_id"):
        return prog
    bid = t["params"].get("textbook_id") or db.get_setting("active_textbook")
    if not bid or not textbook.book(bid):
        return {"error": "Upload your textbook PDF in the Textbook tab first."}
    s = textbook.next_set(bid)
    if s:
        prog.update({"textbook_id": bid, "set_id": s["id"], "title": s["title"], "items": s["items"],
                     "est_min": s["est_min"]})
        roster.save_progress(task_id, prog)
        return prog
    return {"textbook_id": bid, "free": True,
            "message": "Your set queue is empty: choose the pages yourself."}


def submit_textbook(task_id, answers, label=None, page_from=None, page_to=None):
    t = _today_task(task_id)
    if t["kind"] != "textbook":
        raise ActionError("Not a textbook task.")
    target = textbook_target(task_id)
    if target.get("error"):
        raise ActionError(target["error"])
    bid = target["textbook_id"]
    set_id = target.get("set_id")
    if set_id:
        items, title = target["items"], target["title"]
    else:
        if not page_from:
            raise ActionError("Enter the page(s) of the exercise.")
        page_from = int(page_from)
        page_to = int(page_to or page_from)
        title = label or f"p. {page_from}"
        items = [{"label": title, "page_from": page_from, "page_to": page_to}]
        # A free-choice exercise must be substantial.
        if len(dutch.words(answers)) < 15:
            raise ActionError("Answer the whole exercise (at least 15 words) before submitting.")
    try:
        result = textbook.grade(bid, items, answers, title)
    except textbook.TextbookError as e:
        raise ActionError(str(e)) from None
    textbook.save_submission(task_id, bid, set_id, title, items[0]["page_from"], items[-1]["page_to"],
                             answers, result)
    roster.complete(task_id, {"label": title, "score": result.get("score")})
    return result


def practice_textbook(book_id, page_from, page_to, label, answers, set_id=None):
    """Extra textbook practice outside the roster (doesn't count for the lock).
    Practising a queued set does NOT tick it off the queue."""
    if set_id:
        s = textbook.get_set(int(set_id))
        if not s:
            raise ActionError("No such set.")
        items, title = s["items"], s["title"]
    else:
        if not page_from:
            raise ActionError("Enter the page(s) of the exercise.")
        items = [{"label": label or f"p. {page_from}", "page_from": int(page_from),
                  "page_to": int(page_to or page_from)}]
        title = items[0]["label"]
    try:
        result = textbook.grade(book_id, items, answers, title)
    except textbook.TextbookError as e:
        raise ActionError(str(e)) from None
    textbook.save_submission(None, book_id, None, title + " (practice)", items[0]["page_from"],
                             items[-1]["page_to"], answers, result)
    return result
