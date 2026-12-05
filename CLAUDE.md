# Poortwachter: notes for Claude sessions

A personal Linux Mint app that keeps Steam closed until the owner's daily Dutch study roster is done
(02:00 reset). Owner: Emergence Pathways (`emergencepathways/poortwachter`, public).

## Layout

- `poortwachter/`: Python 3, standard library only. `roster.py` (day rules, generation, carryover, lock),
  `events.py` (sessions), `pto.py` (earned free days, ledger in whole hours), `textbook.py` (sets, grading
  via the Claude API), `actions.py` (how each task kind is completed), `verify_*.py` (Anki, Boekenwurm),
  `watchdog.py` (closes Steam; `Jobs` runs calendar import), `server.py` (local web app + JSON API
  on 127.0.0.1:7623), `__main__.py` (CLI), `ical.py` (calendar import → sessions, the plan as a local feed),
  `grammar.py` (LanguageTool hints), `play.py` (play-time mode: Steam by the hour), `alerts.py` (warnings heard over a fullscreen game), `reserve.py` (earned play time), `fitness.py` (Garmin Personal API: daily task, weekly goal, rewards), `weather.py` (Open-Meteo forecast + surf → activity suggestion), `diary.py` (Boekenwurm's 20 diary prompts), `oefenen.py` (the exercise bank,
  one question at a time, the timer rules), `speech.py` (local Whisper for speaking exercises), `homework.py` (italki homework: checklist, the
  teacher's Google Doc), `vacation.py` (vacation mode: the vacation bank), `sitewatch.py` (watch timers: a timer that counts while a
  course video plays, via MPRIS + window titles), `wowlink.py` (the WoW addon in `wow/Poortwachter`: installs it, writes its Data.lua,
  applies + time requests from its SavedVariables).
- Boekenwurm: connected through Boekenwurm's Connected apps (its `docs/CONNECTED_APPS.md`, migrations 0013-0015) by
  a browser handoff with PKCE: `/boekenwurm/connect` → `link_start()` (only the configured Boekenwurm address; the
  verifier stays in memory) → Boekenwurm, where the owner clicks Allow → `/boekenwurm/linked` → `link_finish()`
  (state must be ours; `connect.json`, then `claim_app_link(code, verifier)` → token). Then it calls
  `connection_summary(p_token, p_day, p_tz, p_start_hour=2)` for today only (`{error: pending|gone}` when not
  allowed / gone), and `connection_history(p_token, p_first, p_last, p_tz, p_start_hour)` for earlier days (vacation
  mode; its migration 0017: ≤ 31 days a call, 62 days back; card review times logged only while connected). No calendar. Boekenwurm will remove Connected apps
  before its public release (its `docs/PRELAUNCH.md`), so Boekenwurm tasks must fail with a clear message, never
  break the roster. The older email-code sign-in is a fallback only.
- `web/`: plain HTML/CSS/JS, no build step, works offline.
- `bin/`, `systemd/`, `desktop/`, `install.sh`, `uninstall.sh`: install and update. `bin/poortwachter-window` is the
  app window (GTK + WebKit2, system python3).
- `tests/`: `python3 -m unittest discover -s tests` (needs poppler-utils, qpdf, ffmpeg). CI runs them on every push.

## Rules

- The owner's choices are the spec: 02:00 reset, today fixed / plan 7 days ahead, carryover cap 2,
  textbook & reading caps 45 min, session days = sessions + one minimum task, PTO (+1 h per completed day,
  24 h per free day, missed day wipes partial hours, cap 15 → +1/yr → 20, emergency key spends a banked day),
  Boekenwurm reading = pages OR active minutes, at or above her level (any set level counts).
  Textbook (oefenen, docs/OEFENEN.md): weekdays ≥ 20 min (setting, never under 20), one question at a time in book
  order, counts at target time + ≥1 answer + open exercise finished, no answers by the target = session cancelled,
  2× target = "took long", more work after done to 2× = +1 h PTO once, hardcore = 70%, italki replaces the task and
  asks where to continue, focus never loses the book's place. Default plan: textbook + BW reading weekdays, Anki
  daily except 30 BW cards Wed + Sat, BW diary every other day. Ramp: +5 min/weekday after 7 in a row, max 120,
  weekends 45 and not counted. A past day the computer was never on (no roster, or one never frozen on the day)
  is paused like a free day; setting `offline_days` = "missed" counts it as missed. When the Claude key fails for
  good (400 credit, 401, 403; textbook.claude_call records it), Claude-only exercises wait and a textbook task that
  can't be done may be swapped (actions.replace_blocked) for another activity of about the same length, never fewer.
  Oefenen.nl (no API) = a timer task; setting `oefenen_nl_screenshot` off / optional (default) / required asks
  for a screenshot of the results, from the next day on.
  Play-time mode (play.py, experimental, setting `playtime`, from the next day): the day's roster (or a planned free
  day) earns 1 hour (2 hours on Saturday and Sunday; later rounds 1 hour as on weekdays), counted while Steam is open; warnings at 30/15/5/1 min, heard as well as shown (alerts.py: own loud
  tones + espeak-ng voice, nl default, via paplay/pw-play/aplay; notifications hide behind fullscreen games); at 0 Steam is closed at once and a fresh round of ≥ 90 min (tasks.round ≥ 1, counts 0, today only, no
  Anki / BW cards / BW diary, editable while it keeps 90 min) earns the next hour. BW reading in a round (max one)
  counts only reading on top of a baseline taken when the round appears (progress.since).
  The day's roster over its gate (play.gate: 90, 45 on Sat/Sun): done in full = the minutes planned over the gate
  when the day began (rosters.planned_min, set at freeze) into the reserve 1:1 (over_plan, once); once the gate's
  worth is done, play.skip_rest drops the rest (status skipped, counts 0: no carryover, day complete, no reserve;
  exercise never skipped).
  Reserve (reserve.py, ledger in reserve_ledger, cap 6 h, earned in any mode): 90 BW cards +45/day; BW pages beyond
  today's reading tasks +5/page max 30/day; Anki top-level deck finished today (reviewed, nothing due; new cards
  don't count) +15, 2/day; bonus tasks done after the study half their time max 60/day; Garmin activity rewards.
  Offered when an hour opens (play.extend adds play_rounds.extra): 1:1 until the hour's first minute is played,
  then 2× (EXTEND_COST); not after the hour ended. At the reset (reserve.settle) the earned time is played first; unplayed
  added time comes back in full if less than it was played, else minus 5 % (UNUSED_FEE); whole minutes only,
  every credit rounded down (reserve._add floors, debits round up; 4.26 rounded a leftover fraction down once). Bank a
  waiting round once a day (play_bank): done = +90 to the reserve, Steam stays shut, next round drawn. A missed
  fitness week empties it.
  italki homework (homework.py): starts the day after it's added, due the day before the next italki lesson (else
  a week); each day's share = ceil(left ÷ working days left), after the due day all that's left; the day's task is
  a timer (params.homework) needing the set minutes + the share ticked; never carried over; closing applies from
  tomorrow; new words = one more item, done once each is on an Anki note. The teacher's Google Doc (shared by link,
  read via its HTML export every 3 h) only suggests new homework (screenshots under a "homework" heading, "woord -
  meaning" lines under "vocabulary"); she confirms the number. Never commit the doc or its contents.
  Homework can be exercises from any textbook's bank (homework.book + units, ticked = partner units by hand). Those
  are served by one "italki huiswerk" task a day (kind textbook, params.homework_review, source homework; added by
  generate_tasks / add_today / sync_days while homework.review_queue isn't empty): 20 min (setting), plannable up
  to 90 (homework.set_minutes; today only up), the queue = earliest due first, book order, across books, no repeats
  (redo by choice); counts at timer + an answer; queue empty = done at the minutes used, the rest (5-min steps) to
  reading + Anki (homework_fill; mostly reading, all reading after an anki_deck bonus that day), "Alles klaar! Boek
  een nieuwe italki-les."; a unit done ticks itself (and the book's unit_state); unsupported units drop out; no
  italki replacement, no bonus hour, never swapped. Huiswerk tab (web/app.js viewHuiswerk, homework.history). homework.answers (latest attempt per unit, or the open
  task's results) feeds "My answers" (with corrections); /files/homework/ID/teacher.html uses the first attempt
  (answers as given, never corrections or scores).
  Garmin (fitness.py, official Personal API, her key): keep only start time, type, minutes, km, intensity minutes.
  Weekly goal per calendar week of study days (changes from next Monday): a short week leaves minutes owed and Steam
  locked until made up (they don't count for the new week); an unchecked ended week locks too; emergency key
  bypasses. Pace: 6 active days (one rest day). Minutes a day still needed (fitness._plan): over the days ahead, today
  only until an activity has synced for it; one rest day assumed until taken (dropped when the days left can't hold
  the goal under the cap without it); planned rest days (setting `fitness_rest_plan`, this week, planning only,
  allowed while the goal stays reachable) come on top. Rewards: activity minutes × ratio (cap per day) extend play in
  play-time mode, from the next day. Exercise (category exercise: Garmin tasks and the daily 10-min stretch timer `Rekken — 10 minuten`, with follow-along videos in params.videos) is a second lock, never study time:
  out of the budget, the pool, play rounds, replacements and carryover. Workout days per week (default 3, min 2) set
  daily_cap = ceil(goal ÷ days). Long day (goal.long_cap, default 90, 0 = none, None = a week from before 4.21;
  at most goal − (days − 2) × cap − 1 so the days still hold): one day a week counts up to it; auto = the longest
  workout once past the cap, or the owner's pick per week (setting `fitness_long_day`: auto / none / a day); also for
  makeup. With it, counting stops at the goal and play rewards come only from minutes that don't count (fitness.
  week_reward, booked per week by reserve.earn_activity so a moved long day never pays twice). A missed week resets: the whole goal is owed (not stacked) over ≥ the workout days,
  Steam locked whatever the study, and the next day gets 2 extra ~15-min study tasks (once per missed week). Fitness
  plan walkthrough, Garmin key and weather prefs live in the Beweging tab (web/app.js viewBeweging). Weather prefs per sport: calm speed (any direction), good wind directions (offshore),
  top speed, waves/swell/period/water. Daily reminder from 09:00, also before the goal starts. Weather (weather.py):
  Open-Meteo forecast + marine API, no key, credited in the UI; her ordered activity preferences pick the suggestion. The emergency key still opens the day (she
  may limit its uses in this mode later).
  Vacation mode (vacation.py, setting `vacations`, from tomorrow, ≤ 60 days, end early = today stays): nothing
  required, no carryover in or out, paused like a free day (no PTO, ramp, missed day), no homework (shares skip
  it), no exercise tasks, no activity lock. Earnings on vacation days → the vacation bank (reserve_ledger.held = 1,
  no cap): study 1.5 × with no daily limits (90 cards, pages, BW diary = half its time, Anki decks, bonus tasks);
  Garmin all minutes × ratio, no cap; banked/over_plan as usual. Activity goal: the week owes only its non-vacation
  share (ceil(goal × (7 − v) ÷ 7)); vacation-day minutes don't count toward it; reaching ceil(goal × v ÷ 7) on the
  vacation days = 180 × v ÷ 7 minutes (once a week). Released into the reserve once not on vacation, up to its cap,
  the rest as room opens. Login on vacation: normal roster + gate, only the pre-vacation reserve usable. Days the
  computer was off: Boekenwurm connection_history (its migration 0017, 62 days), Anki finished_decks_on (revlog
  replay), Garmin synced back (vacation.sync_from).
  Watch timers (sitewatch.py, params.watch = a SITES key; Learn Dutch with Kim, 20 min Tue + Thu): no start button;
  the watchdog probes every 15 s while one is todo today (gdbus MPRIS in her session; window titles via xprop only
  when the playing media has no address or a video host's); counts when the browser plays the site's media, each
  playing probe after a playing probe adds the gap, max 30 s; paused / other media / site closed = nothing. "Use the
  ordinary timer today" (progress.manual) = the usual panel timer. Then a 10-word Dutch note.
  Change them only when she asks, and update tests + CHANGELOG together.
- The repo is public: never commit the textbook, sets files or exercise banks built from it, its audio, recordings,
  databases or keys (see .gitignore). Tests use invented exercises (tests/test_v4.py).
- The lock must stay hard to bypass from the browser: no UI or API path that weakens today.
- WoW addon (owner's ban-safety rules, don't loosen): only the normal addon API; Poortwachter only writes Data.lua
  into the addon's own folder and reads its SavedVariables (plain-value parser, never executed); never read game
  memory, send input or automate play; the addon reloads only on her click and never in combat; it may only ever
  show less time than she has, never more (countdown from `generated`, capped at 02:00). Requests: same day,
  ≤ 15 min old, 1-120 min, each id once (setting `wow_handled`), applied through play.extend. Home-folder writes go
  through `_as_user` (forked child with her uid). Interface numbers follow Speurtocht.NL's TOC (16001 = Forever).
  `tests/test_wow.py` runs Core.lua in Lua 5.1 via lupa (CI installs it; skipped without it).

## Releasing

1. Bump `__version__` in `poortwachter/__init__.py` (semver).
2. Add a `## [x.y.z] - date` section at the top of CHANGELOG.md (a test checks they match).
3. Commit and push `main`. Then create the release tag `vX.Y.Z`: Claude sessions can push branches but
   not tags (403), so the owner publishes it under Releases → Draft a new release → new tag on `main`
   (or `git tag vX.Y.Z && git push origin vX.Y.Z` from her machine).
4. On her machine: `poortwachter-update`.
