"""Play-time warnings that get through a fullscreen game: a loud tone and a spoken sentence, played through the
desktop's own sound server, as well as the notification."""

import os
import shutil
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402


class AlertTests(Base):
    def setUp(self):
        super().setUp()
        from poortwachter import alerts, watchdog
        self.alerts, self.watchdog = alerts, watchdog
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(alerts, "SOUND_DIR", self.dir / "sounds")
        p.start()
        self.addCleanup(p.stop)
        self.ran = []

    def run_as(self, user, args):
        self.ran.append(args)

    def test_tones_are_real_loud_wav_files(self):
        for name in self.alerts.PATTERNS:
            path = self.alerts.tone_file(name)
            with wave.open(str(path)) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 44100))
                self.assertGreater(w.getnframes(), 44100 * 0.5)
                frames = w.readframes(w.getnframes())
            peak = max(abs(int.from_bytes(frames[i:i + 2], "little", signed=True)) for i in range(0, len(frames), 200))
            self.assertGreater(peak, 20000, f"{name} is loud enough to hear over a game")
            self.assertEqual(oct(path.stat().st_mode & 0o777), "0o644", "the desktop session can read it")

    def test_every_warning_is_heard_and_shown(self):
        self.db.set_setting("alerts", {"voice": "off", "volume": 120})
        with mock.patch.object(self.watchdog, "run_as_user", self.run_as):
            self.watchdog.play_alert("delilah", 5)
        notify = next(a for a in self.ran if a[0] == "notify-send")
        self.assertIn("critical", notify)
        play = next(a for a in self.ran if a[0] == "sh")[2]
        self.assertIn("paplay --volume=78643", play, "120% volume")
        self.assertIn("pw-play", play)
        self.assertIn("aplay", play)
        self.assertEqual(play.count("alarm.wav"), 2, "the urgent tone twice")

    def test_a_1_minute_warning_and_time_is_up(self):
        from poortwachter import play
        self.assertEqual(play.ALERTS, (30, 15, 5, 1))
        self.db.set_setting("alerts", {"voice": "off"})
        with mock.patch.object(self.watchdog, "run_as_user", self.run_as), \
                mock.patch.object(self.watchdog, "open_window", lambda u: None):
            self.watchdog.play_over("delilah")
        self.assertTrue(any(a[0] == "sh" and "end.wav" in a[2] for a in self.ran))

    def test_spoken_in_dutch_by_default(self):
        self.assertEqual(self.alerts.setting()["voice"], "nl")
        made = []

        def fake_run(cmd, **kw):
            made.append(cmd)
            Path(cmd[cmd.index("-w") + 1]).write_bytes(b"RIFF")
        with mock.patch.object(self.alerts.shutil, "which", lambda n: "/usr/bin/espeak-ng" if n == "espeak-ng" else None), \
                mock.patch.object(self.alerts.subprocess, "run", fake_run):
            files = self.alerts.warning_files(5)
            self.alerts.warning_files(5)
        self.assertEqual(made[0][:3], ["/usr/bin/espeak-ng", "-v", "nl"])
        self.assertIn("Sla je spel nu op", made[0][-1])
        self.assertEqual(len(made), 1, "the spoken sentence is made once and reused")
        self.assertTrue(str(files[-1]).endswith(".wav"))

    def test_without_espeak_the_tones_still_play(self):
        with mock.patch.object(self.alerts.shutil, "which", lambda n: None):
            files = self.alerts.warning_files(15)
        self.assertEqual([f.name for f in files], ["chime3.wav"])

    def test_settings_are_checked(self):
        self.assertEqual(self.alerts.clean({"voice": "fr", "volume": 900}), {"voice": "nl", "volume": 150})
        self.assertEqual(self.alerts.clean({"voice": "off", "volume": 1}), {"voice": "off", "volume": 10})

    def test_cinnamon_fullscreen_notifications(self):
        calls = []

        class Done:
            stdout = "true\n"

        def fake(cmd, **kw):
            calls.append(cmd)
            return Done()
        with mock.patch.object(self.watchdog.subprocess, "run", fake), \
                mock.patch.object(self.watchdog, "_user_env", lambda u: {}):
            self.assertTrue(self.watchdog.fullscreen_notifications("delilah", on=True))
        self.assertEqual(calls[0][-4:], ["set", "org.cinnamon.desktop.notifications", "fullscreen-notifications", "true"])
        self.assertEqual(calls[0][:4], ["runuser", "-u", "delilah", "--"], "as the desktop user, not root")


if __name__ == "__main__":
    unittest.main()
