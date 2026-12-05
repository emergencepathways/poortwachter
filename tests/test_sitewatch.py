"""Watch timers (4.28): Learn Dutch with Kim counts by itself, only while a lesson video plays in the browser.
Each probe that finds it playing adds the time since the last one, at most 30 seconds."""

import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402

NAMES = ("(['org.freedesktop.DBus', ':1.4', 'org.mpris.MediaPlayer2.chromium.instance2814', "
         "'org.mpris.MediaPlayer2.spotify', 'org.cinnamon.ScreenSaver'],)")


def player(status, title="", url=""):
    meta = f"'mpris:trackid': <objectpath '/org/chromium/MediaPlayer2/TrackList/T1'>, 'xesam:title': <'{title}'>"
    if url:
        meta += f", 'xesam:url': <'{url}'>"
    return f"({{'CanPlay': <true>, 'PlaybackStatus': <'{status}'>, 'Metadata': <{{{meta}}}>, 'Rate': <1.0>}},)"


class FakeSession:
    def __init__(self, status="Playing", title="", url="", windows=("Les 4: De woordvolgorde | Learn Dutch with Kim",)):
        self.status, self.title, self.url, self.windows = status, title, url, list(windows)
        self.calls = []

    def __call__(self, user, args):
        self.calls.append(args)
        if "ListNames" in args[-1]:
            return NAMES
        if args[-1] == "org.mpris.MediaPlayer2.Player":
            return player(self.status, self.title, self.url)
        if args[:2] == ["xprop", "-root"]:
            ids = ", ".join(f"0x{i + 1:x}" for i in range(len(self.windows)))
            return f"_NET_CLIENT_LIST(WINDOW): window id # {ids}"
        if args[:2] == ["xprop", "-id"]:
            return f'_NET_WM_NAME(UTF8_STRING) = "{self.windows[int(args[2], 16) - 1]}"'
        return None


class WatchTests(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import actions, sitewatch
        importlib.reload(sitewatch)
        self.sw, self.actions = sitewatch, actions
        self.s = FakeSession()
        sitewatch._run = self.s
        kim = next(a for a in self.roster.activities() if a["params"].get("watch") == "learndutchwithkim")
        if not any(t["params"].get("watch") for t in self.roster.tasks_for(self.roster.today())):
            self.roster._insert_task({"day": self.roster.today(), "activity_id": kim["id"], "name": kim["name"],
                                      "category": kim["category"], "kind": "timer", "params": kim["params"],
                                      "est_min": 20, "source": "core", "counts": 1, "position": 5})
        self.tid = next(t["id"] for t in self.roster.tasks_for(self.roster.today()) if t["params"].get("watch"))

    def secs(self):
        return self.sw.status(self.actions._today_task(self.tid))["seconds"]

    def run_probes(self, start, n, gap=15):
        for i in range(n):
            self.sw.tick("lucy", now=start + i * gap)

    def test_counts_while_the_lesson_plays_15_seconds_a_probe(self):
        self.run_probes(1000, 5)  # 0, 15, 30, 45, 60
        self.assertEqual(self.secs(), 60, "from the first probe that saw it playing")
        self.assertEqual(self.actions._today_task(self.tid)["progress"]["watch"]["state"], "playing")

    def test_paused_counts_nothing(self):
        self.s.status = "Paused"
        self.run_probes(1000, 5)
        self.assertEqual(self.secs(), 0)
        self.assertEqual(self.actions._today_task(self.tid)["progress"]["watch"]["state"], "paused")

    def test_a_gap_adds_at_most_30_seconds(self):
        self.sw.tick("lucy", now=1000)
        self.sw.tick("lucy", now=1000 + 3600)  # asleep for an hour
        self.assertEqual(self.secs(), 30)

    def test_other_media_doesnt_count(self):
        self.s.url = "https://www.youtube.com/watch?v=abc"
        self.run_probes(1000, 3)
        self.assertEqual(self.secs(), 0)
        self.assertEqual(self.actions._today_task(self.tid)["progress"]["watch"]["state"], "elsewhere")

    def test_the_course_address_counts_without_looking_at_windows(self):
        self.s.url = "https://learndutchwithkim.teachable.com/courses/a2/lectures/123"
        self.s.windows = []
        self.run_probes(1000, 3)
        self.assertEqual(self.secs(), 30)
        self.assertFalse([c for c in self.s.calls if c[0] == "xprop"])

    def test_a_video_hosts_player_counts_when_the_window_shows_the_course(self):
        self.s.url = "https://player.hotmart.com/embed/xyz"
        self.run_probes(1000, 2)
        self.assertEqual(self.secs(), 15)
        self.s.windows = ["Netflix - Google Chrome"]
        self.run_probes(2000, 2)
        self.assertEqual(self.secs(), 15, "not when no window shows the course")

    def test_no_session_means_unavailable_and_the_ordinary_timer_can_take_over(self):
        self.sw._run = lambda user, args: None
        self.sw.tick("lucy", now=1000)
        self.assertEqual(self.actions._today_task(self.tid)["progress"]["watch"]["state"], "unavailable")
        with self.assertRaises(self.actions.ActionError):
            self.actions.beat(self.tid)  # no hand-run timer while it watches
        self.sw.use_manual(self.actions._today_task(self.tid))
        self.actions.beat(self.tid)
        self.assertIsNone(self.sw.tick("lucy", now=2000), "a manual task isn't probed")

    def test_finished_at_20_minutes_with_a_note(self):
        self.run_probes(1000, 81)  # 80 × 15 s = 20 minutes
        self.assertEqual(self.secs(), 1200)
        self.actions.finish_timer(self.tid, "Ik heb les vier gekeken over de woordvolgorde in een bijzin met omdat.")
        self.assertEqual(next(t for t in self.roster.tasks_for(self.roster.today()) if t["id"] == self.tid)["status"],
                         "done")

    def test_probes_at_most_every_15_seconds(self):
        self.sw.tick("lucy", now=1000)
        n = len(self.s.calls)
        self.sw.tick("lucy", now=1005)
        self.assertEqual(len(self.s.calls), n)


class PlanTests(Base):
    def test_tuesday_and_thursday_in_the_recommended_plan(self):
        kinds = lambda day: [t["params"].get("watch") for t in self.roster.generate_tasks(day) if t["source"] == "core"]  # noqa: E731
        self.assertIn("learndutchwithkim", kinds("2026-12-01"))  # Tuesday
        self.assertIn("learndutchwithkim", kinds("2026-12-03"))  # Thursday
        self.assertNotIn("learndutchwithkim", kinds("2026-12-02"))
        self.assertNotIn("learndutchwithkim", kinds("2026-12-05"))


if __name__ == "__main__":
    unittest.main()
