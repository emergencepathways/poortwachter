"""Play-time warnings that get through a fullscreen game.

Desktop notifications are hidden behind fullscreen games (Cinnamon only shows them there when its
`fullscreen-notifications` setting is on; Settings has a button for it). So every warning is also heard: a loud
tone made here (no dependency on the desktop's sound theme) and a short spoken sentence (espeak-ng, Dutch or English,
or off), played through the user's own sound server (paplay, else pw-play, else aplay) so it mixes over the game.

The tones are generated once with the standard library into SOUND_DIR (under /run, root-only writable, readable by
the user). Spoken sentences are made with espeak-ng into the same folder and reused.
"""

import hashlib
import math
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path

from . import db

SOUND_DIR = Path(os.environ.get("POORTWACHTER_SOUNDS", "/run/poortwachter/sounds"))
RATE = 44100

# What each warning says. Minutes left → (tone, Dutch, English, notification title, notification body).
WARNINGS = {
    30: ("chime2", "Nog dertig minuten speeltijd.", "Thirty minutes of play left.",
         "30 minutes of play left", "Find a good moment to save. Steam closes when the hour is up."),
    15: ("chime3", "Nog een kwartier speeltijd. Zoek een goed moment om op te slaan.",
         "Fifteen minutes of play left. Find a good moment to save.",
         "15 minutes of play left", "Find a good moment to save. Steam closes when the hour is up."),
    5: ("alarm", "Let op! Nog vijf minuten. Sla je spel nu op.", "Warning! Five minutes left. Save your game now.",
        "⚠ 5 minutes of play left!", "Save your game NOW. Steam closes automatically in 5 minutes."),
    1: ("beeps", "Nog één minuut. Steam gaat zo dicht.", "One minute left. Steam is about to close.",
        "⚠ 1 minute left!", "Steam closes in one minute."),
    0: ("end", "Speeltijd voorbij. Eerst Nederlands, dan spelen.", "Play time is over.",
        "Speeltijd voorbij: Steam is closed", "A new round of 90 minutes of study earns the next hour."),
}
VOICES = {"nl": "nl", "en": "en"}


def setting():
    s = db.get_setting("alerts") or {}
    voice = s.get("voice") if s.get("voice") in ("nl", "en", "off") else "nl"
    try:
        volume = max(10, min(int(s.get("volume") or 100), 150))
    except (TypeError, ValueError):
        volume = 100
    return {"voice": voice, "volume": volume}


def clean(new):
    new = new or {}
    voice = new.get("voice") if new.get("voice") in ("nl", "en", "off") else "nl"
    try:
        volume = max(10, min(int(new.get("volume") or 100), 150))
    except (TypeError, ValueError):
        volume = 100
    return {"voice": voice, "volume": volume}


# ---------------------------------------------------------------- tones


def _tone(freqs, seconds, gap=0.0, amp=0.85):
    """A sequence of notes: [(Hz, seconds), ...] with short fades so they don't click."""
    out = []
    for f, dur in freqs:
        n = int(RATE * dur)
        fade = max(1, int(RATE * 0.01))
        for i in range(n):
            env = min(1.0, i / fade, (n - i) / fade)
            # a little second harmonic makes it cut through game audio
            v = math.sin(2 * math.pi * f * i / RATE) * 0.8 + math.sin(4 * math.pi * f * i / RATE) * 0.2
            out.append(amp * env * v)
        out.extend([0.0] * int(RATE * gap))
    return out


PATTERNS = {
    "chime2": lambda: _tone([(880, 0.25), (1175, 0.45)], 0, gap=0.08, amp=0.7),
    "chime3": lambda: _tone([(880, 0.2), (1175, 0.2), (1568, 0.5)], 0, gap=0.07, amp=0.8),
    "alarm": lambda: _tone([(988, 0.22), (1319, 0.22)] * 6, 0, gap=0.0, amp=0.95),
    "beeps": lambda: _tone([(1500, 0.12)] * 8, 0, gap=0.1, amp=0.95),
    "added": lambda: _tone([(784, 0.15), (988, 0.15), (1319, 0.35)], 0, gap=0.05, amp=0.75),
    "end": lambda: _tone([(1175, 0.3), (988, 0.3), (784, 0.3), (587, 0.7)], 0, gap=0.04, amp=0.85),
}


def _write_wav(path, samples):
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _ready_dir():
    SOUND_DIR.mkdir(parents=True, exist_ok=True)
    for p in (SOUND_DIR, SOUND_DIR.parent):
        try:
            os.chmod(p, 0o755)
        except OSError:
            pass


def tone_file(name):
    _ready_dir()
    path = SOUND_DIR / f"{name}.wav"
    if not path.exists():
        _write_wav(path, PATTERNS[name]())
    return path


def voice_file(text, lang):
    """The sentence spoken by espeak-ng, or None when espeak-ng isn't installed."""
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return None
    _ready_dir()
    path = SOUND_DIR / f"say-{lang}-{hashlib.sha1(text.encode()).hexdigest()[:12]}.wav"
    if not path.exists():
        tmp = path.with_suffix(".tmp.wav")
        try:
            subprocess.run([exe, "-v", VOICES[lang], "-s", "150", "-a", "200", "-w", str(tmp), text],
                           check=True, timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except (OSError, subprocess.SubprocessError):
            return None
    return path


# ---------------------------------------------------------------- playing


def play_command(files, volume):
    """One shell line that plays the files in turn with whatever the session has."""
    vol = int(65536 * volume / 100)
    quoted = " ".join(f"'{f}'" for f in files)
    return (f"for f in {quoted}; do "
            f"paplay --volume={vol} \"$f\" 2>/dev/null || pw-play --volume={volume / 100:.2f} \"$f\" 2>/dev/null "
            "|| aplay -q \"$f\" 2>/dev/null; done")


def warning_files(minutes, conf=None):
    conf = conf or setting()
    tone, nl, en, _title, _body = WARNINGS[minutes]
    files = [tone_file(tone)]
    if minutes == 5:
        files.append(tone_file(tone))  # the urgent one twice
    if conf["voice"] != "off":
        spoken = voice_file(nl if conf["voice"] == "nl" else en, conf["voice"])
        if spoken:
            files.append(spoken)
    return files


def sound(run_as_user, user, minutes):
    """Tone + spoken sentence for this warning, in the user's session."""
    conf = setting()
    try:
        files = warning_files(minutes, conf)
    except OSError:
        return
    run_as_user(user, ["sh", "-c", play_command(files, conf["volume"])])


def text(minutes):
    _tone, _nl, _en, title, body = WARNINGS[minutes]
    return title, body


def added_sentences(minutes):
    m = int(minutes)
    return (f"{m} minuten speeltijd erbij." if m != 1 else "Eén minuut speeltijd erbij.",
            f"{m} minutes of play added." if m != 1 else "One minute of play added.")


def say_added(run_as_user, user, minutes):
    """Reserve time was added to the hour that's open: a rising tone and the sentence, so it's heard in a game too
    (the WoW addon only sees it after a reload)."""
    conf = setting()
    try:
        files = [tone_file("added")]
        if conf["voice"] != "off":
            nl, en = added_sentences(minutes)
            spoken = voice_file(nl if conf["voice"] == "nl" else en, conf["voice"])
            if spoken:
                files.append(spoken)
    except OSError:
        return
    run_as_user(user, ["sh", "-c", play_command(files, conf["volume"])])
