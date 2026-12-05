"""Read Anki Desktop's collection to count today's reviews.

Anki keeps the collection open (and locked) while it runs, so we copy the
database (plus its WAL file) to a private temp dir and read the copy. Nothing
in the Anki folder is ever written.
"""

import glob
import os
import pwd
import shutil
import sqlite3
import tempfile
import time

from . import config, db, roster


def _home():
    user = config.read_conf().get("user")
    if user:
        try:
            return pwd.getpwnam(user).pw_dir
        except KeyError:
            pass
    return os.path.expanduser("~")


def find_collections():
    home = _home()
    patterns = [
        os.path.join(home, ".local/share/Anki2/*/collection.anki2"),
        os.path.join(home, ".var/app/net.ankiweb.Anki/data/Anki2/*/collection.anki2"),
        os.path.join(home, "snap/anki-woodrow/common/*/collection.anki2"),
    ]
    found = []
    for p in patterns:
        found.extend(sorted(glob.glob(p)))
    return found


def collection_path():
    p = db.get_setting("anki_collection")
    if p and os.path.exists(p):
        return p
    found = find_collections()
    # Pick the most recently modified profile.
    found.sort(key=lambda f: os.path.getmtime(f), reverse=True)
    return found[0] if found else None


class _Snapshot:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="pw-anki-")
        dst = os.path.join(self.dir, "c.anki2")
        shutil.copy2(self.path, dst)
        for suffix in ("-wal",):
            if os.path.exists(self.path + suffix):
                shutil.copy2(self.path + suffix, dst + suffix)
        self.conn = sqlite3.connect(dst)
        self.conn.row_factory = sqlite3.Row
        return self.conn

    def __exit__(self, *exc):
        self.conn.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def _deck_ids(conn, deck_name):
    """Deck ids for a deck and its subdecks. Supports new (decks table) and
    old (JSON in col.decks) schemas."""
    if not deck_name:
        return None
    want = deck_name.strip().lower()
    names = {}
    try:
        for r in conn.execute("SELECT id, name FROM decks"):
            names[r["id"]] = r["name"].replace("\x1f", "::")
    except sqlite3.OperationalError:
        import json
        row = conn.execute("SELECT decks FROM col").fetchone()
        for did, d in json.loads(row["decks"]).items():
            names[int(did)] = d["name"]
    ids = [i for i, n in names.items() if n.lower() == want or n.lower().startswith(want + "::")]
    return ids


def list_decks():
    path = collection_path()
    if not path:
        return []
    with _Snapshot(path) as conn:
        try:
            return sorted(r["name"].replace("\x1f", "::") for r in conn.execute("SELECT name FROM decks"))
        except sqlite3.OperationalError:
            import json
            row = conn.execute("SELECT decks FROM col").fetchone()
            return sorted(d["name"] for d in json.loads(row["decks"]).values())


def deck_list(params):
    """The decks an activity counts: several ({"decks": [...]}) or, in older activities, one ({"deck": "..."})."""
    decks = params.get("decks")
    if isinstance(decks, str):
        decks = [d.strip() for d in decks.split(",")]
    if not decks and params.get("deck"):
        decks = [params["deck"]]
    return [d for d in (decks or []) if d and d.strip()]


def check(params, day):
    path = collection_path()
    if not path:
        return {"ok": False, "message": "No Anki collection found. Set its path in Settings."}
    target = int(params.get("reviews", 0) or 0)
    since_ms = int(roster.day_start_ts(day) * 1000)
    names = deck_list(params)
    with _Snapshot(path) as conn:
        dids = None
        if names:
            dids, missing = [], []
            for n in names:
                ids = _deck_ids(conn, n)
                (dids.extend(ids) if ids else missing.append(n))
            dids = sorted(set(dids))
            if missing:
                return {"ok": False, "message": "Not found in Anki: " + ", ".join(f"“{n}”" for n in missing)
                                                + ". Check the decks in Library → Edit."}
        q = ("SELECT COUNT(*) FROM revlog r JOIN cards c ON c.id = r.cid "
             "WHERE r.id >= ? AND r.type IN (0, 1, 2, 3)")
        args = [since_ms]
        if dids:
            q += f" AND c.did IN ({','.join('?' * len(dids))})"
            args += dids
        reviews = conn.execute(q, args).fetchone()[0]

        due_left = None
        if params.get("clear_due"):
            crt = conn.execute("SELECT crt FROM col").fetchone()[0]
            today_n = int((time.time() - crt) // 86400)
            dq = ("SELECT COUNT(*) FROM cards WHERE "
                  "((queue IN (2, 3) AND due <= ?) OR (queue = 1 AND due <= ?))")
            dargs = [today_n, int(time.time())]
            if dids:
                dq += f" AND did IN ({','.join('?' * len(dids))})"
                dargs += dids
            due_left = conn.execute(dq, dargs).fetchone()[0]

    ok = reviews >= target and (due_left is None or due_left == 0)
    msg = f"{reviews} / {target} reviews today" + (f" in {len(names)} decks" if len(names) > 1 else "")
    if due_left is not None:
        msg += f" · {due_left} due cards left"
    return {"ok": ok, "message": msg, "value": reviews, "target": target, "due_left": due_left}


def finished_decks(day):
    """Top-level decks (with their subdecks) reviewed in today with nothing due any more: learning cards due now and
    review cards due today. New cards don't count as left. For the reserve (reserve.earn_anki)."""
    path = collection_path()
    if not path:
        return []
    since_ms = int(roster.day_start_ts(day) * 1000)
    out = []
    with _Snapshot(path) as conn:
        crt = conn.execute("SELECT crt FROM col").fetchone()[0]
        today_n = int((time.time() - crt) // 86400)
        try:
            names = {r["id"]: r["name"].replace("\x1f", "::") for r in conn.execute("SELECT id, name FROM decks")}
        except sqlite3.OperationalError:
            import json
            names = {int(k): d["name"] for k, d in json.loads(conn.execute("SELECT decks FROM col").fetchone()[0]).items()}
        for top in sorted({n.split("::")[0] for n in names.values()}):
            dids = [i for i, n in names.items() if n == top or n.startswith(top + "::")]
            marks = ",".join("?" * len(dids))
            reviewed = conn.execute(
                f"SELECT COUNT(*) FROM revlog r JOIN cards c ON c.id = r.cid WHERE r.id >= ? AND c.did IN ({marks})",
                [since_ms, *dids]).fetchone()[0]
            if not reviewed:
                continue
            due = conn.execute(
                f"SELECT COUNT(*) FROM cards WHERE did IN ({marks}) AND "
                "((queue IN (2, 3) AND due <= ?) OR (queue = 1 AND due <= ?))",
                [*dids, today_n, int(time.time())]).fetchone()[0]
            if due == 0:
                out.append(top)
    return out


def finished_decks_on(day):
    """finished_decks() for a day that has passed (vacation mode: the computer may have been off). Worked out from the
    review history once the phone has synced: each card's last review before the day ended says when it was due next
    (`ivl` days, or seconds while learning). A deck counts when it had reviews that day and no reviewed card was left
    due at its end. New cards (never reviewed), suspended and buried cards don't count, as for today."""
    path = collection_path()
    if not path:
        return []
    start = roster.day_start_ts(day)
    end = start + 86400
    with _Snapshot(path) as conn:
        crt = conn.execute("SELECT crt FROM col").fetchone()[0]
        end_n = int((end - 1 - crt) // 86400)
        try:
            names = {r["id"]: r["name"].replace("\x1f", "::") for r in conn.execute("SELECT id, name FROM decks")}
        except sqlite3.OperationalError:
            import json
            names = {int(k): d["name"] for k, d in json.loads(conn.execute("SELECT decks FROM col").fetchone()[0]).items()}
        reviewed, left = set(), set()
        for r in conn.execute(
                "SELECT c.did, r.id AS rid, r.ivl, r.type FROM revlog r "
                "JOIN (SELECT cid, MAX(id) AS mid FROM revlog WHERE id < ? GROUP BY cid) m ON m.cid = r.cid AND m.mid = r.id "
                "JOIN cards c ON c.id = r.cid WHERE c.queue >= 0", [int(end * 1000)]):
            top = names.get(r["did"], "").split("::")[0]
            if not top or r["type"] == 4:  # a manual reschedule says nothing about being due
                continue
            at = r["rid"] / 1000
            if at >= start:
                reviewed.add(top)
            if r["ivl"] < 0:
                due = at - r["ivl"] < end
            else:
                due = int((at - crt) // 86400) + r["ivl"] <= end_n
            if due:
                left.add(top)
        # `left` also holds cards due from before that weren't touched that day, so those decks don't count
        return sorted(t for t in reviewed if t not in left)


def notes_with_words(words):
    """Which of these words (lower case) appear as a whole field of some note, ignoring HTML and case (for italki
    homework vocabulary: a word counts once it's on a card, whatever the deck)."""
    import html as _html
    import re as _re
    path = collection_path()
    if not path or not words:
        return set()
    want = {w.strip().lower() for w in words if w.strip()}
    found = set()
    with _Snapshot(path) as conn:
        for (flds,) in conn.execute("SELECT flds FROM notes"):
            for f in flds.split("\x1f"):
                text = _html.unescape(_re.sub(r"<[^>]+>", " ", f)).replace("\xa0", " ")
                text = _re.sub(r"\s+", " ", text).strip().lower()
                for part in [text, *_re.split(r"\s*[/,;]\s*", text)]:
                    part = _re.sub(r"^(de|het|een)\s+", "", part.strip(" .!?"))
                    if part in want:
                        found.add(part)
                    elif part.strip(" .!?") in want:
                        found.add(part.strip(" .!?"))
    return found
