"""The World of Warcraft companion (wowlink.py + wow/Poortwachter): finding WoW under Steam/Proton, installing the
addon, the data file it reads, and requests for more time coming back through its SavedVariables."""

import datetime as dt
import importlib
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_reserve import ReserveBase  # noqa: E402

PREFIX = ".local/share/Steam/steamapps/compatdata/3906982917/pfx/drive_c/Program Files (x86)/World of Warcraft"

SV_SAMPLE = r'''
PoortwachterDB = {
["requests"] = {
{
["minutes"] = 15,
["day"] = "%(day)s",
["id"] = "%(id)s",
["created"] = %(created)d,
["cost"] = 30,
["sent"] = true,
}, -- [1]
},
["warned"] = {
["key"] = "2026-11-25#1",
["list"] = {
30, -- [1]
},
},
["sound"] = false,
["pos"] = {
["y"] = -120.5,
["x"] = 0,
["point"] = "TOP",
},
}
'''


class WowBase(ReserveBase):
    def setUp(self):
        super().setUp()
        from poortwachter import wowlink
        importlib.reload(wowlink)
        self.w = wowlink
        self.home = Path(self.tmp) / "home"
        self.wow = self.home / PREFIX
        for flavor in ("_forever_", "_classic_era_"):
            (self.wow / flavor / "Interface" / "AddOns").mkdir(parents=True)
            (self.wow / flavor / "WTF" / "Account" / "LUCY" / "SavedVariables").mkdir(parents=True)
        (self.wow / "Data").mkdir()
        (self.wow / "_retail_junk").mkdir()  # not a flavor folder name
        wowlink._home = lambda user: str(self.home)
        self.real_as_user = wowlink._as_user
        wowlink._as_user = lambda user, fn: fn()  # tests run as one user (see AsUserTests for the root path)
        self.forever = self.wow / "_forever_"
        self.time_now = time.mktime(self.now.timetuple())
        self.w._clock = lambda: self.time_now  # the module's clock follows the test's day

    def start_playing(self, reserve=120, played_s=0):
        self.db.set_setting("playtime", {"on": True, "was": True, "from": self.today})
        self.finish_study()
        self.roster.lock_state(self.today)
        self.db.connect().execute("DELETE FROM reserve_ledger")
        if reserve:
            self.r._add(self.today, "banked", reserve, "x")
        for _ in range(int(played_s // 10)):
            self.play.use(self.today, 0, 10)

    def write_sv(self, rid="1764060000-0042", minutes=15, created=None, day=None, flavor="_forever_"):
        path = self.wow / flavor / "WTF" / "Account" / "LUCY" / "SavedVariables" / "Poortwachter.lua"
        text = SV_SAMPLE % {"day": day or self.today, "id": rid, "created": created or self.time_now - 5}
        text = text.replace("[\"minutes\"] = 15", f"[\"minutes\"] = {minutes}")
        path.write_text(text)
        os.utime(path, (time.time() + len(rid) + minutes, time.time() + len(rid) + minutes))
        return path

    def data(self, flavor="_forever_"):
        text = (self.w.addon_dir(self.wow / flavor) / "Data.lua").read_text()
        return self.w.parse_lua_assignments(text)["PoortwachterData"]


class DetectAndInstallTests(WowBase):
    def test_finds_wow_flavors_in_the_proton_prefix(self):
        found = [f.name for f in self.w.detect(str(self.home))]
        self.assertEqual(found, ["_classic_era_", "_forever_"])

    def test_extra_paths_from_settings(self):
        other = Path(self.tmp) / "games" / "World of Warcraft" / "_classic_"
        (other / "Interface").mkdir(parents=True)
        self.w.save_settings({"paths": [str(other.parent)]})
        self.assertIn("_classic_", [f.name for f in self.w.detect(str(self.home))])
        with self.assertRaises(self.w.WowError):
            self.w.save_settings({"paths": ["relative/path"]})

    def test_install_writes_the_addon_and_a_data_file(self):
        written = self.w.install("lucy")
        self.assertEqual(len(written), 2)
        d = self.w.addon_dir(self.forever)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["Core.lua", "Data.lua", "Poortwachter.toc"])
        self.assertEqual(self.w.installed_version(self.forever), self.w.source_version())
        self.assertEqual(self.data()["mode"], "locked", "study isn't done yet")
        self.assertFalse(list(d.glob(".*.tmp")), "no temp files left behind")

    def test_install_only_into_a_folder_it_found(self):
        with self.assertRaises(self.w.WowError):
            self.w.install("lucy", str(Path(self.tmp) / "elsewhere"))
        self.assertEqual(len(self.w.install("lucy", str(self.forever))), 1)
        self.assertFalse(self.w.addon_dir(self.wow / "_classic_era_").exists())

    def test_remove(self):
        self.w.install("lucy")
        self.w.remove("lucy", str(self.forever))
        self.assertFalse(self.w.addon_dir(self.forever).exists())
        with self.assertRaises(self.w.WowError):
            self.w.remove("lucy", "/etc")

    def test_toc_lists_the_files_and_saved_variables(self):
        toc = (self.w.SRC / "Poortwachter.toc").read_text()
        self.assertIn("## SavedVariables: PoortwachterDB", toc)
        self.assertIn("16001", toc, "WoW Forever's interface number (as in Speurtocht.NL)")
        for name in ("Data.lua", "Core.lua"):
            self.assertIn(name, toc)
            self.assertTrue((self.w.SRC / name).exists())


class DataFileTests(WowBase):
    def test_play_numbers_are_poortwachters_own(self):
        self.start_playing(reserve=45, played_s=600)
        p = self.roster.lock_state(self.today)["play"]
        d = self.w.snapshot()
        self.assertEqual(d["mode"], "play")
        self.assertEqual(d["seconds_left"], p["seconds_left"])
        self.assertEqual((d["hour"], d["earned"], d["reserve"], d["extend_cost"], d["double_cost"]),
                         (1, 3600, 45, 2, 2))
        self.assertEqual(d["day_ends"], int(dt.datetime(2026, 11, 26, 2, 0).timestamp()))
        self.assertEqual(d["alerts"], [30, 15, 5, 1])

    def test_renders_as_lua_that_reads_back_the_same(self):
        self.start_playing(reserve=28.5)
        d = self.w.snapshot()
        d["handled"] = {"1764-0001": {"ok": False, "minutes": 15, "cost": 0, "msg": 'Say "nee"\nnow'}}
        back = self.w.parse_lua_assignments(self.w.render(d))["PoortwachterData"]
        self.assertEqual(back["reserve"], 28, "whole minutes, rounded down")
        self.assertEqual(back["handled"]["1764-0001"]["msg"], 'Say "nee"\nnow')
        self.assertEqual(back["alerts"], {1: 30, 2: 15, 3: 5, 4: 1})

    def test_whole_day_open_without_play_time_mode(self):
        self.finish_study()
        self.assertEqual(self.w.snapshot()["mode"], "open")

    def test_written_on_change_and_every_30_seconds_while_playing(self):
        self.start_playing()
        self.w.install("lucy", str(self.forever))
        self.w.LINK.scanned = self.time_now  # no rescan inside this test
        self.w.LINK.flavors = [self.forever]
        self.assertTrue(self.w.publish("lucy", now=self.time_now))
        self.assertFalse(self.w.publish("lucy", now=self.time_now + 10), "nothing changed, not 30 s yet")
        self.assertTrue(self.w.publish("lucy", now=self.time_now + 31))
        self.play.extend(5)
        self.assertTrue(self.w.publish("lucy", now=self.time_now + 32), "the extra time changed")


class RequestTests(WowBase):
    def setUp(self):
        super().setUp()
        self.w.install("lucy", str(self.forever))
        self.said = []

    def tick(self):
        self.w.LINK.scanned = 0
        self.w.tick("lucy", announce=self.said.append, now=self.time_now)

    def test_her_request_from_the_game_costs_double_once_play_has_started(self):
        self.start_playing(reserve=120, played_s=300)
        self.write_sv(minutes=15)
        self.tick()
        p = self.roster.lock_state(self.today)["play"]
        self.assertEqual((p["extra"], self.r.balance()), (900, 90))
        self.assertEqual(self.said, [15], "Poortwachter says it out loud")
        d = self.data()
        h = d["handled"]["1764060000-0042"]
        self.assertEqual((h["ok"], h["minutes"], h["cost"]), (True, 15, 30))
        self.assertIn("double", h["msg"])
        self.assertEqual(d["extra"], 900)

    def test_one_for_one_before_the_first_minute(self):
        self.start_playing(reserve=60, played_s=0)
        self.write_sv(minutes=30)
        self.tick()
        self.assertEqual(self.r.balance(), 30)

    def test_applied_only_once(self):
        self.start_playing(reserve=120, played_s=300)
        path = self.write_sv(minutes=15)
        self.tick()
        os.utime(path, (time.time() + 999, time.time() + 999))  # the game saved the same file again
        self.tick()
        self.assertEqual(self.r.balance(), 90)
        self.assertEqual(self.said, [15])

    def test_old_or_yesterdays_requests_are_never_applied(self):
        self.start_playing(reserve=120, played_s=300)
        self.write_sv(rid="a-1", created=self.time_now - 20 * 60)
        self.tick()
        self.write_sv(rid="b-2", day="2026-11-24")
        self.tick()
        self.assertEqual(self.r.balance(), 120)
        handled = self.data()["handled"]
        self.assertFalse(handled["a-1"]["ok"])
        self.assertFalse(handled["b-2"]["ok"])

    def test_not_enough_reserve_says_why(self):
        self.start_playing(reserve=20, played_s=300)
        self.write_sv(minutes=15)
        self.tick()
        h = self.data()["handled"]["1764060000-0042"]
        self.assertFalse(h["ok"])
        self.assertIn("reserve has 20", h["msg"])
        self.assertEqual(self.said, [])

    def test_too_many_minutes(self):
        self.start_playing(reserve=360, played_s=300)
        self.write_sv(minutes=500)
        self.tick()
        self.assertEqual(self.r.balance(), 360)

    def test_nothing_after_the_hour_has_ended(self):
        self.start_playing(reserve=120, played_s=3600)
        self.write_sv(minutes=15)
        self.tick()
        self.assertEqual(self.r.balance(), 120)

    def test_a_broken_savedvariables_file_is_ignored(self):
        self.start_playing(reserve=120, played_s=300)
        path = self.write_sv()
        path.write_text("PoortwachterDB = { os.execute('rm -rf /') }")
        self.tick()
        self.assertEqual(self.r.balance(), 120)

    @unittest.skipIf(not hasattr(os, "symlink"), "no symlinks")
    def test_a_symlinked_savedvariables_file_is_not_read(self):
        self.start_playing(reserve=120, played_s=300)
        real = Path(self.tmp) / "elsewhere.lua"
        real.write_text(SV_SAMPLE % {"day": self.today, "id": "s-1", "created": self.time_now})
        sv = self.forever / "WTF" / "Account" / "LUCY" / "SavedVariables" / "Poortwachter.lua"
        sv.symlink_to(real)
        self.tick()
        self.assertEqual(self.r.balance(), 120)


@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs root, like the service")
class AsUserTests(WowBase):
    """As root, files in the home folder are written by a child running as the desktop user, so a symlink in the
    WoW folder can't send the service's writes anywhere the user couldn't write herself."""

    def test_writes_as_the_user_and_a_symlink_to_a_root_folder_fails(self):
        import pwd
        nobody = pwd.getpwnam("nobody")
        open_dir = Path(self.tmp) / "open"
        open_dir.mkdir()
        os.chmod(self.tmp, 0o755)
        os.chmod(open_dir, 0o777)
        self.real_as_user("nobody", lambda: (open_dir / "x.lua").write_text("ok"))
        self.assertEqual((open_dir / "x.lua").stat().st_uid, nobody.pw_uid)
        root_only = Path(self.tmp) / "root_only"
        root_only.mkdir(mode=0o755)
        (open_dir / "AddOns").symlink_to(root_only)
        with self.assertRaises(self.w.WowError):
            self.real_as_user("nobody", lambda: (open_dir / "AddOns" / "Data.lua").write_text("x"))
        self.assertFalse((root_only / "Data.lua").exists())


class ParserTests(unittest.TestCase):
    def test_wow_savedvariables_format(self):
        from poortwachter import wowlink
        out = wowlink.parse_lua_assignments(
            'A = {\n["s"] = "a\\"b\\\\c\\n",\n["n"] = -1.5e2,\n["h"] = 0x10,\n["t"] = { 1, 2, nil, },\n'
            '--[[ block ]] k = true,\n} -- end\nB = nil\n')
        self.assertEqual(out["A"]["s"], 'a"b\\c\n')
        self.assertEqual((out["A"]["n"], out["A"]["h"], out["A"]["k"]), (-150, 16, True))
        self.assertEqual(out["A"]["t"], {1: 1, 2: 2})
        self.assertIsNone(out["B"])

    def test_code_is_refused(self):
        from poortwachter import wowlink
        for bad in ("A = foo()", "A = { x = y }", "A = 1 + 1", "A = function() end"):
            with self.assertRaises(wowlink.LuaParseError, msg=bad):
                wowlink.parse_lua_assignments(bad)


try:
    try:
        from lupa import lua51 as lupa_rt  # WoW runs Lua 5.1
    except ImportError:
        import lupa as lupa_rt
    HAVE_LUA = True
except ImportError:
    HAVE_LUA = False

WOW_STUBS = r'''
local now = 0
function time() return now end
function set_now(t) now = t end
function date(fmt, t) return "12:00" end
function InCombatLockdown() return combat or false end
reloads, said, notices, sounds = 0, {}, {}, 0
function ReloadUI() reloads = reloads + 1 end
DEFAULT_CHAT_FRAME = { AddMessage = function(_, m) table.insert(said, m) end }
RaidWarningFrame = {}
ChatTypeInfo = { RAID_WARNING = {} }
function RaidNotice_AddMessage(_, m) table.insert(notices, m) end
function PlaySound() sounds = sounds + 1 end
SOUNDKIT = { RAID_WARNING = 8959 }
CANCEL = "Cancel"
StaticPopupDialogs = {}
popup = nil
function StaticPopup_Show(which, text) popup = { which = which, text = text }; return popup end
local function widget()
  local w = { shown = true, enabled = true }
  return setmetatable(w, { __index = function(t, k)
    if k == "IsShown" then return function(s) return s.shown end end
    if k == "Show" then return function(s) s.shown = true end end
    if k == "Hide" then return function(s) s.shown = false end end
    if k == "Enable" then return function(s) s.enabled = true end end
    if k == "Disable" then return function(s) s.enabled = false end end
    if k == "SetText" then return function(s, x) s.text = x end end
    if k == "GetFontString" then return function() return widget() end end
    if k == "GetFont" then return function() return "f", 12 end end
    if k == "CreateFontString" then return function() return widget() end end
    if k == "SetScript" then return function(s, ev, fn) s[ev] = fn end end
    if k == "GetPoint" then return function() return "TOP", nil, "TOP", 0, -120 end end
    return function() end
  end })
end
UIParent = widget()
GameTooltip = widget()
frames = {}
function CreateFrame(kind, name, parent, template)
  local f = widget()
  table.insert(frames, f)
  if name then _G[name] = f end
  return f
end
tickers = {}
C_Timer = { NewTicker = function(_, fn) table.insert(tickers, fn) end }
SlashCmdList = {}
'''


@unittest.skipUnless(HAVE_LUA, "needs lupa (pip install lupa) to run the addon's Lua")
class AddonLuaTests(WowBase):
    """Runs the real Core.lua in Lua 5.x with small stand-ins for the WoW API."""

    def load(self, data_text, sv=None, now=None):
        lua = lupa_rt.LuaRuntime(unpack_returned_tuples=True)
        lua.execute(WOW_STUBS)
        lua.globals().set_now(int(now or self.time_now))
        if sv:
            lua.execute(sv)
        lua.execute(data_text)
        core = (self.w.SRC / "Core.lua").read_text()
        chunk = lua.globals().loadstring or lua.globals().load
        fn = chunk(core)
        self.assertTrue(fn, "Core.lua compiles")
        fn("Poortwachter")
        ev = lua.eval("frames[1]")
        ev.OnEvent(None, "ADDON_LOADED", "Poortwachter")
        ev.OnEvent(None, "PLAYER_LOGIN")
        return lua

    def frame(self, lua):
        return lua.eval("PoortwachterFrame")

    def test_counts_down_from_when_poortwachter_wrote_and_never_shows_more(self):
        self.start_playing(reserve=60, played_s=1200)  # 40 minutes left
        text = self.w.render(self.w.snapshot())
        lua = self.load(text, now=self.time_now + 300)  # the game opened 5 minutes after the file was written
        self.assertIn("35:00", self.frame(lua).time.text)
        lua.globals().set_now(int(self.time_now + 300 + 61))
        lua.eval("tickers[1]")()
        self.assertIn("33:59", self.frame(lua).time.text)

    def test_warns_at_the_same_moments(self):
        self.start_playing(reserve=0, played_s=3600 - 16 * 60)  # 16 minutes left
        lua = self.load(self.w.render(self.w.snapshot()))
        self.assertIn("16 minuten", lua.eval("notices[1]"), "logging in past the 30-minute mark says where you are")
        lua.eval("tickers[1]")()
        self.assertEqual(len(lua.eval("notices")), 1, "once")
        lua.globals().set_now(int(self.time_now + 61))
        lua.eval("tickers[1]")()
        notices = list(lua.eval("notices").values())
        self.assertEqual(len(notices), 2)
        self.assertIn("15 minuten", notices[1])
        self.assertEqual(lua.eval("sounds"), 0, "Poortwachter speaks; the addon's own sound is off by default")

    def test_asking_for_time_saves_a_request_and_reloads_on_the_click(self):
        self.start_playing(reserve=60, played_s=600)
        lua = self.load(self.w.render(self.w.snapshot()))
        self.assertEqual(lua.eval("reloads"), 0, "never reloads by itself")
        f = self.frame(lua)
        f.more.OnClick()
        lua.eval("StaticPopupDialogs.POORTWACHTER_EXTEND").OnAccept(None, 15)
        self.assertEqual(lua.eval("reloads"), 1)
        reqs = lua.eval("PoortwachterDB.requests")
        self.assertEqual(reqs[1].minutes, 15)
        self.assertEqual(reqs[1].cost, 30)
        self.assertEqual(reqs[1].day, self.today)

    def test_no_reload_in_combat(self):
        self.start_playing(reserve=60, played_s=600)
        lua = self.load(self.w.render(self.w.snapshot()))
        lua.execute("combat = true")
        lua.eval("StaticPopupDialogs.POORTWACHTER_EXTEND").OnAccept(None, 15)
        self.assertEqual(lua.eval("reloads"), 0)
        self.frame(lua).refresh.OnClick()
        self.assertEqual(lua.eval("reloads"), 0)

    def test_round_trip_through_savedvariables(self):
        self.start_playing(reserve=60, played_s=600)
        self.w.LINK.flavors = [self.forever]
        self.write_sv(minutes=15)
        self.w.install("lucy", str(self.forever))
        self.w.LINK.scanned = self.time_now
        self.w.LINK.flavors = [self.forever]
        self.w.tick("lucy", now=self.time_now)
        sv = (self.forever / "WTF" / "Account" / "LUCY" / "SavedVariables" / "Poortwachter.lua").read_text()
        lua = self.load(self.w.render(self.w.snapshot()), sv=sv)
        said = " ".join(lua.eval("said").values())
        self.assertIn("+15 min added", said)
        self.assertEqual(len(lua.eval("PoortwachterDB.requests")), 0, "settled requests are forgotten")
        self.assertIn("1:05:00", self.frame(lua).time.text)

    def test_without_data_it_says_so(self):
        lua = self.load((self.w.SRC / "Data.lua").read_text())
        self.assertIn("No data yet", self.frame(lua).sub.text)

    def test_yesterdays_file_shows_no_time(self):
        self.start_playing(reserve=0)
        lua = self.load(self.w.render(self.w.snapshot()), now=self.time_now + 86400)
        self.assertIn("earlier day", self.frame(lua).sub.text)


if __name__ == "__main__":
    unittest.main()
