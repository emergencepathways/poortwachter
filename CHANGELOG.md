# Changelog

Releases are git tags (`v2.0.0`). `poortwachter-update` installs the newest one.

## [4.28.3] - 2026-12-18

### Changed
- Web UI atmosphere: Multiplane Cel Animation Dawn. Warm pre-dawn palette in light mode
  (background `#f4ede3`, surface `#fdfaf5`). Deep violet-indigo sky in dark mode (background
  `#110e22`, surface `#1a1535`, indigo-tinted separators and violet-shifted shadows). Signature
  move: the sticky header is the dawn horizon plane — a gradient from deep sky tone at the top
  to the page surface below, with `backdrop-filter` blur so content layers through it as it
  scrolls. Four new tokens per theme: `--dawn-sky`, `--dawn-horizon`, `--dawn-header-top`,
  `--dawn-header-line`.

## [4.28.2] - 2026-12-17

### Changed
- Web UI: clean/minimal design pass. All Dutch UI chrome (nav labels, page headings, toast messages, lock
  state messages, celebration text) replaced with English. The app's tag line changes from "Eerst
  Nederlands, dan spelen" to "Study first, then play". Nav tabs "Beweging" and "Huiswerk" are now
  "Exercise" and "Homework".
- Design system: added `--teal`, `--teal-soft`, and `--amber` colour tokens; replaced all hardcoded
  vacation-teal and amber values. Normalised non-standard font-weights (550→500, 650→600, 750→700).
  Sharpened type scale (h1 1.75rem, h2 1.3rem, h3 1.1rem). Unified focus-visible ring across all
  interactive elements. Progress bar locked state is now a single colour. Brand name is bolder and
  slightly larger.
- Task cards: category icon removed from the chip (the left border already shows it). "core",
  "play round N", and "skipped" chips removed from the card meta row.
- Reserve card: summary line shows only the amount and vacation-bank chip; the description and
  extend-more link moved inside the details body.
- Panel close button: fixed positioning (absolute, top-right corner instead of float/sticky).
- Week strip: taller cells, slightly larger text. Lock-bar streak: tighter proportions.

## [4.28.1] - 2026-12-16

### Fixed
- The emergency key did nothing once the day's roster was done in play-time mode: after the hour of play (and any
  reserve) was used up, Steam stayed shut however often the key was used (13 December). The key now opens the rest
  of the day in that case too, also past the weekly activity lock. On a completed day it costs nothing: no banked
  free day is spent and the day stays complete, and the key says why Steam was shut.
- A week wholly inside a vacation owes no activity minutes, but Steam still waited for Garmin to check it after
  the vacation. Such a week is no longer checked.
- Steam's menu icon said "0 study tasks to go" when something else kept Steam shut. It now says why: the hour of
  play used up, the weekly activity goal, or an open exercise task.

## [4.28.0] - 2026-12-05

### Added
- Learn Dutch with Kim: a 20-minute study task on Tuesday and Thursday (editable in Plan). Its timer has no start
  button: it counts by itself while a lesson video plays in your browser and stops when you pause, another tab
  plays something else, or the course isn't open. Poortwachter checks every 15 seconds what the browser reports
  playing (the same signal as your media keys) and that it's the course: its address, or a title with "Learn Dutch
  with Kim". The panel shows what it sees and doesn't need to stay open. Then a short note in Dutch on what you
  watched. If your browser doesn't report what it plays, "Use the ordinary timer today" switches that day's task
  to the usual timer.
- The installer adds `libglib2.0-bin` and `x11-utils` (gdbus, xprop) when they're missing.

## [4.27.0] - 2026-12-05

### Added
- Vacation mode (Settings → Vacation mode): plan days away from the computer, from tomorrow on, up to 60 days at a
  time. Nothing is required on them and nothing carries over into or out of them; they pause the chain like a free
  day, at no cost (no missed day, no PTO, no ramp change). No italki homework is asked on them: each day's share is
  spread over the working days around the vacation. Exercise tasks aren't on their rosters.
- Study done anyway counts 1.5 × with no daily limits: every 90 Boekenwurm cards 67 minutes, every page beyond the
  day's reading 7.5 (no 30-minute limit), a Boekenwurm diary entry 11, every Anki deck finished 22 (no two-a-day
  limit), bonus tasks 1.5 × half their time (no 60-minute limit). Garmin activity pays every minute at your ratio,
  with no daily cap.
- The weekly activity goal: the vacation days' share of the week (150 × days ÷ 7) is no longer owed, and activity on
  those days pays play time instead of counting toward the rest. Reaching that share on the vacation days earns
  3 hours for a whole week (its share for part of a week, e.g. 77 minutes for 3 days). Below it: no penalty. The
  days outside the vacation still owe their share (86 of 150 with 3 vacation days).
- Everything a vacation earns waits in the vacation bank (shown with the reserve) until it's over, then moves into
  the reserve as far as its 6 hours allow; the rest follows as soon as there's room. Logging in on a vacation day:
  today's study opens Steam as usual (its hour, rounds as normal), but only the reserve from before the vacation can
  be added to play.
- Days the computer stays off are counted afterwards: Boekenwurm's numbers from its history of the last 62 days
  (needs Boekenwurm's migration 0017), Anki decks from its review history once your phone has synced, Garmin from
  Garmin (the vacation's weeks are synced back once it's over). End a vacation early with "End today".

## [4.26.0] - 2026-12-04

### Changed
- The reserve of play time is kept in whole minutes. Everything that goes in is rounded down to a whole minute:
  unplayed time coming back at 02:00 (30 minutes back minus the 5 % fee is 28, not 28.5), rewards and bonuses
  (29.7 becomes 29; under a minute adds nothing). Costs are whole minutes and are never rounded in your favour.
  A fraction left in the reserve from before is rounded down once ("Rounded down to whole minutes").

## [4.25.0] - 2026-12-03

### Changed
- italki homework from a book is now one study task, "italki huiswerk": 20 minutes on every day there's homework
  (plan a day's time in Plan, up to 90; today's can only go up). It works through the assigned exercises in order,
  the earliest-due homework first and each in its book's order, across books, including your own sentences
  (checked by Claude). Finished exercises aren't served again; you can choose one to do again. It replaces the
  daily share task for homework from a book (checklist homework from the doc works as before).
- Done with all of it before the time is up: the task counts, the timer stops at the minutes it took, and the
  minutes left (rounded down to 5) become reading in Boekenwurm and Anki, mostly reading, and only reading once an
  Anki deck bonus came in that day. With nothing left it says: "Alles klaar! Boek een nieuwe italki-les."
- The teacher's copy uses the first answers to each exercise, so redoing one after seeing the corrections doesn't
  change what the teacher sees. "My answers" shows the latest.

### Added
- Huiswerk tab: what's next, every homework with the day it was assigned, its due date and progress, its answers
  and corrections, and the clean copy for the teacher (print or save as PDF). Today shows a one-line summary.

## [4.24.0] - 2026-12-03

### Added
- Progress through homework from a textbook: each exercise shows its score on the homework card, with the share of
  checked answers that were right so far.
- "My answers & corrections": every question of the homework with the answer given, ✓ or ✗, the key's answer (or
  Claude's correction) and the explanation. An exercise that's half done shows what's answered so far.
- "For my teacher": a clean document of every question with the answers exactly as given, without corrections or
  scores (unanswered questions show a dash). Print it, save it as PDF, or copy it into a Google Doc.

## [4.23.0] - 2026-12-03

### Added
- italki homework from a textbook: when adding homework, tick exercises from any textbook's exercise bank (not only
  the active book). Each exercise is one item. The day's homework task then serves only those exercises, one
  question at a time, checked against that book's key, with the homework's own timer minutes; it counts once the
  timer has run and the day's share of exercises is done. An exercise ticks itself off when it's done, also in that
  book's own progress, so it won't come up again when the book is worked through later. Exercises with a partner
  or teacher are ticked by hand; "Not possible" takes an exercise out of the homework. The homework task can't be
  replaced by "Did this with my italki teacher" and doesn't earn the textbook's bonus hour.
- Textbook tab: an exercise bank can be imported into any book, not only the active one.

## [4.22.0] - 2026-12-03

### Changed (from the Monday after updating, 7 December if updated before then; the week in progress keeps its rules)
- The long day: one day a week counts up to 90 minutes toward the weekly goal (a setting in the fitness plan;
  0 = none), the other days up to the daily cap (goal ÷ workout days: 50). The long day can never be set so high
  that the goal could be done in fewer than the workout days (with 150 over 3 days: at most 99). By itself the
  long day is the week's longest workout (moving if a later one is longer, once one goes past 50); in Beweging the
  owner can pick another day of the week, or no long day. The same rules apply when making up a missed week.
- Play rewards for activity come only from minutes that don't count toward the goal: past a day's cap (the long
  day's on the long day) or once the week's goal is reached; × the ratio, up to the reward cap a day. They're
  worked out for the whole week each time, so moving the long day can't pay the same minutes twice (and nothing
  already in the reserve is taken back).
- Counting toward the goal stops at the goal: the rest of the week's minutes earn play.

## [4.21.1] - 2026-12-03

### Fixed
- Settings → World of Warcraft: the long WoW folder path pushed the Install button off the card, under the next
  column, so clicking it did nothing. Each install is now its own row with the button beside its name and a short
  path underneath (the full path shows on hover).

## [4.21.0] - 2026-12-02

### Added
- World of Warcraft companion: the Poortwachter addon (`wow/Poortwachter`, for WoW Forever and Classic Era) shows
  play time inside the game. Settings → World of Warcraft finds WoW in Steam's Proton prefixes (or a folder you add)
  and installs the addon; it updates itself with Poortwachter.
  - A countdown window (drag to move, `/pw` for options) with the same warnings as Poortwachter at 30, 15, 5 and 1
    minutes, shown as a raid warning (Poortwachter still says them out loud; the addon's own sound is off by
    default, `/pw sound`).
  - **+ Time** asks for 15, 30 or 60 minutes from the reserve under the usual rules: 1 for 1 before the hour's first
    minute is played, double after, nothing once the hour has ended. The request is saved by a reload you click
    (never in combat, never by itself); Poortwachter adds the time, says it out loud, and the next Refresh shows the
    outcome. Requests count only on the same day and within 15 minutes, and each only once.
  - The countdown can only show less time than Poortwachter allows, never more: it counts down from when the data
    file was written (every 30 seconds while an hour is open, and whenever something changes) and stops at 02:00.
  - Ban-safe by design, the pattern of the TSM and WeakAuras companions: Poortwachter only writes a data file into
    the addon's own folder and reads its SavedVariables (with a parser that accepts plain values only). It never
    reads game memory, sends input or automates play. Files in the home folder are written by a child process
    running as the desktop user, never as root.
- Reserve time added in Poortwachter's window is now said out loud ("15 minuten speeltijd erbij"), so it's heard in a
  fullscreen game.

## [4.20.0] - 2026-12-02

### Added
- italki homework (homework.py): a checklist of exercises, spread over the days until it's due (by default the day
  before the next italki lesson in the calendar; a week when there is none). It starts the day after it's added.
  Each morning the day's share is what's left divided by the working days left, rounded up (free days don't count),
  so doing more today asks less later; after the due day everything left is asked at once. The day's task is a
  timer: it counts once the set minutes have run and the day's share is ticked off. It's never carried over (the
  next day gets a fresh share). Closing homework (done in class, or dropped) applies from tomorrow.
- The teacher's Google Doc (Settings → italki homework; shared by link): every 3 hours, or with "Check the doc",
  Poortwachter reads its text export, counts the screenshots under a "homework" heading and the "woord - meaning"
  lines under a "vocabulary" heading, and suggests what's new. Nothing is added until the owner confirms the number
  of exercises.
- New words are one more item on the checklist: offered as a file Anki imports (Basic and reversed, in the set
  deck), and ticked off by themselves once each word is on a note in Anki.
- Play-time mode, the day's roster over its gate (90 minutes; 45 on Saturday and Sunday): finishing all of it puts
  the minutes planned over the gate into the reserve, 1 for 1. Only what was on the roster when the day began
  counts (tasks added on the day earn the bonus as before). Once the gate's worth is done, the rest can be skipped
  to open Steam sooner: skipped tasks are dropped (they don't count and don't carry over), the day still counts as
  complete, and no reserve time is earned for them. Exercise is never skipped (it's its own lock).

## [4.19.0] - 2026-12-02

### Fixed
- Activity: the minutes a day still needed counted today as a day to work out even after today's workout had
  synced (Wednesday with the rest day taken said "for the next 5 days" instead of 4). Once an activity has synced
  for today, what's left is spread over the days after today only. A second workout on the same day isn't expected;
  if one syncs it simply lowers what the other days need.

### Added
- The activity chart shows an icon for each activity's type (our own emoji; Garmin's logos are theirs) and, on the
  days ahead, a dashed bar with about how many minutes each day needs.
- Planning rest days: next to the chart (or by clicking a day ahead) a rest day can be planned on any day ahead
  without an activity. Planned rest days come on top of the usual weekly rest day and change the minutes a day; one
  can be added as long as the days left can still reach the goal with at most the daily cap a day. They're saved
  for the week and used by the daily reminder too. They're for planning only: nothing locks or unlocks. An activity
  on a planned day wins over the plan, and a planned rest day that has passed doesn't use up the usual one.
- When the days left can't hold the goal with the usual rest day as well, it's no longer assumed ("No room left
  for a rest day").

## [4.18.0] - 2026-12-02

### Changed
- Play-time mode: on Saturdays and Sundays (the day as it runs from 02:00) finishing the day's roster earns 2 hours of
  play instead of 1. Every later round is the same as on weekdays: 90 minutes of study for 1 hour. A planned free day
  on a weekend also starts with 2 hours. Warnings come at 30, 15, 5 and 1 minutes before the end of the 2 hours.
- Reserve time added to the weekend's first play time is settled after those 2 hours: all of it back if you played
  less than the 2 hours, otherwise the unplayed part minus 5 %.

## [4.17.0] - 2026-12-02

### Changed
- **Settling reserve time at the 02:00 reset.** An hour is played from its own 60 minutes first, then from the time
  added from the reserve. Unplayed time of the hour itself is gone with the day, as before. Added time you didn't
  play comes back:
  - all of it, when you played less than the hour itself (the added time was never touched);
  - otherwise minus a 5 % fee: added 60 minutes, played 90 in all → 30 unplayed → 28.5 back.
  The reserve keeps tenths of minutes, and the history shows what was unplayed and the fee.
- **Adding reserve time after play has started costs double** (15 minutes of play cost 30): minute for minute only
  until the hour's first minute is played. Nothing can be added once the hour has ended. Only the play minutes you
  got come back at the reset, never the doubling.

## [4.16.0] - 2026-12-02

### Changed
- **The Library's weekly plan is a drag-and-drop board.** Activities are cards (grouped by category, coloured like
  the tasks on Today) above the seven days. Drag a card onto a day to make it a core task, drag it between days to
  move it (hold Ctrl to copy), drop it on "every day" to put it on all seven, and drag it back (or press ×) to take it
  off. Each day shows its budget, mystery share and how much core study it holds (red when over budget). A small
  "+ Add…" menu per day does the same without dragging. Nothing is saved until "Save weekly plan".
- The activities below are cards too (click one to edit it), showing which days they're core on.
- The Library page uses more of a wide screen.

## [4.15.0] - 2026-12-02

### Added
- **A reserve of play time** (up to 6 hours), earned by doing more than the day asks, whether or not play-time mode
  is on:
  - 90 Boekenwurm cards in a day (three sets of 30): +45 min, once a day.
  - Extra Boekenwurm pages beyond what today's reading asks (every page on a day without a reading task): +5 min a
    page, up to +30 a day.
  - An Anki deck finished for today (reviewed in today, nothing due any more): +15 min, up to two decks a day.
  - Bonus tasks done after the day's study: half their estimated time, up to +60 a day.
  - Garmin activity: the fitness plan's "play time for activity" now goes into the reserve.
- **Use it when an hour opens:** play-time mode offers the reserve (+15, +30, +60 or all) and the minutes make that
  session longer; warnings count them. Reserve time you added but didn't play comes back the next day.
- **Bank a round, once a day:** when a round is waiting, you can bank it: doing it adds 90 minutes to the reserve,
  Steam stays closed, and a fresh round opens it. You can switch back until the round is done.
- **A missed weekly activity goal empties the reserve**, on top of the lock.
- The Today page shows the reserve, today's earnings per source and a history; the lock bar shows the balance.

## [4.14.0] - 2026-12-02

### Changed
- **Play-time warnings you hear inside a fullscreen game.** Notifications hide behind fullscreen games, so the end of
  an hour came as a surprise. Every warning now also plays a loud tone made by Poortwachter itself and says it out
  loud ("Let op! Nog vijf minuten. Sla je spel nu op."), through your own sound server so it mixes over the game.
  Spoken in Dutch by default, or English, or tones only; volume up to 150%.
- **A 1-minute warning** before Steam closes (now 30, 15, 5 and 1 minutes), and a spoken "Speeltijd voorbij" when it
  does.

### Added
- Settings → Play-time mode: test buttons for each warning (try them with a game open), the voice and the volume,
  and a button that turns on Cinnamon's "show notifications over fullscreen windows".
- The installer adds `espeak-ng` (the voice) and `pulseaudio-utils` (the player); without them the tones still play.

## [4.13.0] - 2026-11-30

### Added
- **Dark mode, on by default.** A very dark theme (near-black background, soft white text, dimmed colours) for less
  glare. Settings → Appearance switches between Dark, Light and Follow Linux Mint. The server writes the theme into
  the page, so it never flashes light first; the app window opens dark too, title bar included, and textbook pages are
  dimmed a little in dark mode.

## [4.12.0] - 2026-11-30

### Added
- **Rekken — 10 minuten**: a daily 10-minute stretching timer, on every day of the plan from tomorrow. It's
  exercise, so its own lock: not part of the study time, and separate from the Garmin activity minutes. It comes with
  free follow-along videos on YouTube for the knees and for long sitting (Yoga With Adriene, Tim Senesi, Sean Vigue,
  Yoga With Bird), with a different "today's pick" each day. Edit the list in the Library (one video per line).

### Changed
- Everything in the Exercise category is its own lock (it was only Garmin tasks): outside the study budget, the
  random pool, play-time rounds, replacements and carryover.

## [4.11.0] - 2026-11-30

### Added
- **A Beweging tab** for everything about exercise: this week's activity and the pace, your Garmin activities this
  week (with Sync now), the Garmin key, your fitness plan (Set up / Change my fitness plan) and the weather and surf
  preferences. Settings points there; the Today page keeps the short weekly card with a link.

## [4.10.0] - 2026-11-30

### Changed
- **Workout days set the daily cap.** The weekly goal now has a number of workout days (default 3, at least 2): at
  most goal ÷ days minutes count per day (150 over 3 days = 50 a day), so the week can never be done in one day.
- **A missed week starts over.** Steam stays locked, whatever the study, until the whole goal is done again over at
  least the workout days (150 minutes over 3 days); those minutes don't count toward the new week. Missed weeks don't
  pile up: the most owed is one week's goal. The next day also gets 2 extra study tasks of about 15 minutes (study
  still carries over as usual). The emergency key opens everything, for a broken watch or a failed sync.
- **Weather: wind direction and calm, per sport.** Each activity has its own good weather: air temperature, rain, a
  top wind speed, good wind directions (offshore for surfing: north-east to south-east at Scheveningen) and a calm
  speed below which any direction is fine, plus wave height, swell height, wave period and water temperature. The
  suggestion shows wind speed and direction, and whether it's offshore or calm. Activities are edited as cards and can
  be reordered.

### Added
- **A walkthrough for the fitness plan** (Settings → Garmin → Set up / Change my fitness plan, and a prompt on the
  Today page until it's done): the Garmin key, the weekly goal and workout days, what a missed week means, play time
  for activity, and the weather spot.

## [4.9.0] - 2026-11-30

### Changed
- **Exercise is its own lock.** Garmin tasks are a separate category ("Exercise"): they never take study time from
  the day's budget, are never drawn at random as study, can't be part of play-time rounds and aren't carried over.
  Steam opens when the study is done *and* the exercise is done; the lock bar and the Today page show them apart.
- **Weekly goal: at most so many minutes count per day** (Settings → Garmin, default 30), so the goal takes several
  active days. It can never fit in one day (at most the goal minus 5). A missed week can't be made up in one day
  either: one day makes up all but the last 5 minutes (or half of a small shortfall), and any activity on a later day
  clears what's left. The lock message says how much more counts today and what waits for tomorrow.

### Added
- **A daily activity reminder** (from 09:00): minutes this week, about how many a day are still needed with one rest
  day, whether the rest day is used, and a warning when behind. It starts as soon as a goal is set, as a practice run
  until the goal begins on Monday.
- **Weather and surf suggestions** (Settings → Weather): the forecast at your spot (Scheveningen by default) from
  Open-Meteo, free and without an account: air and water temperature, wind, rain, wave height and period. Your list
  of activities with the conditions you like picks today's suggestion and its best hours, shown on the Today page and
  in the reminder.

## [4.8.0] - 2026-11-30

### Added
- **Garmin activity**, through Garmin's official Personal API with your own key (Settings → Garmin). Poortwachter
  keeps only each activity's start time, type, minutes, distance and intensity minutes, on this computer, and syncs
  this week and last week every 10 minutes.
- **Daily Garmin task** (Library → new activity → Garmin activity): minutes or kilometres, of any activity or one
  type (a family like "running" includes treadmill and trail runs), added up over the day or in one activity. It's
  checked automatically. In a play-time round only activities recorded after the round appeared count.
- **Weekly activity goal**, e.g. 150 minutes Monday to Sunday (recorded activities, or Garmin's intensity minutes).
  A week that falls short locks Steam until the missing minutes are made up; those minutes don't count toward the new
  week. If last week can't be checked with Garmin, Steam stays locked with a clear message. Changes start next
  Monday. The emergency key still opens the day.
- **Pace** on the Today page: the week day by day, the last 7 days, a warning when you're behind (an afternoon
  notification too), and the minutes a day still needed, keeping one rest day.
- **Play time for activity** (play-time mode): activity minutes earn extra play minutes once the hour runs out, at a
  set ratio up to a daily cap. Changes start the next day.

## [4.7.0] - 2026-11-29

### Added
- **Boekenwurm reading in play-time rounds.** A round can now hold one Boekenwurm reading task. It counts only the
  reading after the round appeared: Poortwachter notes how much already counts today (pages and active minutes, at
  your level) and asks for 5 more pages or 20 more minutes on top. Nothing changes in Boekenwurm. If Boekenwurm
  can't be reached when the round appears, the first check sets the starting point, which can only make the task
  stricter. Without a Boekenwurm connection, reading isn't drawn into rounds.

## [4.6.0] - 2026-11-29

### Added
- **Play-time mode** (experimental; Settings → Play-time mode). Instead of opening Steam for the rest of the day,
  finishing the day's plan earns **one hour** of play, counted while Steam is open. Warnings come at 30, 15 and 5
  minutes left; the 5-minute one is urgent (a notification that stays on screen, an alarm and the Poortwachter
  window). When the hour is used up Steam is closed straight away and a fresh round of at least **90 minutes** of
  study is drawn; finishing it earns the next hour, as often as you like.
  - Rounds are for today only: they don't gate the day, don't count for free-day hours, the streak or history, and
    never carry over. They can be changed on the day (add, remove, swap) as long as a round keeps 90 minutes.
    Anki and Boekenwurm count the whole day, so they aren't part of rounds.
  - A planned free day gives the first hour without study; after that it's rounds too. The emergency key (with or
    without a banked day) still opens Steam for the rest of the day, for now.
  - Switching the mode on or off starts at the next 02:00 reset, so it never changes today.
  - `poortwachter status` shows the hour or the round.

## [4.5.0] - 2026-11-29

### Added
- **Oefenen.nl** as an activity: a 20-minute timer with a button that opens the site and a short note on what you
  practised. Oefenen.nl has no API for learners, so a screenshot of your results can serve as proof.
- Settings → Study time → **Oefenen.nl: screenshot of your results**: not asked, optional (the default for now) or
  required before the task counts. Changes apply from the next day; today's task keeps its rule.
- Any timer activity can now open a website and ask for a screenshot (Library → the activity's settings). Paste a
  screenshot with Ctrl+V or choose the file; only PNG, JPG, WebP and GIF images up to 15 MB are kept, in
  Poortwachter's own folder.

## [4.4.1] - 2026-11-29

- An exercise bank chosen in a book's **Import a sets file** box is now imported as an exercise bank into that book, instead of failing with "No sets found in that file".

## [4.4.0] - 2026-11-29

- Exercise banks can carry an **explanation per question** (the rule, and where it is in the book). It's shown right after you answer, right or wrong, and with every mistake in the exercise's results.
- Books whose pages are printed as **A42, C193** (Home in on Holland) show those labels for the exercise page and the rule pages.
- After answering, the card says which question the verdict belongs to.

## [4.3.0] - 2026-11-29

- **Fix: recordings saved as "empty".** In the app window, the browser's recorder (MediaRecorder) needs GStreamer encoders that many Linux systems don't have, and then it hands over an empty file. Poortwachter now records the microphone itself and saves a WAV file (16 kHz mono, about 2 MB a minute), in the app window and in the browser, for speaking tasks and speaking exercises alike.
- If no sound reaches Poortwachter at all (muted or wrong microphone), it says so before saving, instead of saving silence.
- Uploads sent in chunks (without a length) are read correctly; an empty upload says how many bytes arrived.

## [4.2.1] - 2026-11-27

- Clearer Boekenwurm reading messages: why pages don't count (below your level, a book without a level, or read before Poortwachter was connected), and a reminder to finish or leave the reading session when nothing has synced yet.
- Pages read in Boekenwurm counted 0: that was a bug in Boekenwurm (its migration 0016 fixes it), not in Poortwachter.

## [4.2.0] - 2026-11-27

- **When Claude isn't working** (no credit, a wrong key, no permission), Poortwachter notices and says so in Settings → Claude, with a **Test the key** button. Until it works again:
  - exercises that only Claude can check wait (shown as "⏸ needs Claude"); everything the answer key can check still works;
  - a textbook task that needs Claude shows **⚠ not possible right now**, and you can swap it for another task of about the same length, chosen or 🎲 at random. Swapping is only possible while the task really can't be done, so today never gets lighter.
- Rate limits and outages don't count as "not working"; saving a new key tries again.

## [4.1.0] - 2026-11-27

- **A day the computer stays off is paused**, like a free day: no hour earned, the hours toward your next free day aren't wiped, the streak and the weekday ramp pause, and nothing carries over from it. History shows it as ⏸. Settings → Study time → "A day the computer stays off" can count it as missed instead.

## [4.0.0] - 2026-11-26

**Oefenen: your textbook, one question at a time** (docs/OEFENEN.md).

- Import an **exercise bank** made from your own textbook (it stays on this computer). Textbook tasks then serve its exercises one question at a time, in the book's order, with the page, the word list and links to the rules pages.
- Answers are checked **against the answer key** right away (accents get a hint); open answers go to Claude with the key's model answer. After each exercise: score, percentage (70% passes) and every mistake.
- **At least 20 minutes on weekdays** (Settings → Study time, never less). It counts once the time is reached, something was answered and the open exercise is finished. Twenty minutes with no answers cancels the session. Keep going as long as you like: twice the time is marked "took long", and doing another exercise after the task was done to twice the time earns **+1 hour** toward a free day.
- **Hardcore mode**: only exercises at 70% or more count.
- **Not possible** takes an exercise out; **Didn't work** skips it for today.
- **italki** can replace the day's textbook task (choose the exercises or pages); the book stays where it was and the next session asks where to continue.
- **Focus** on any chapter or exercise (Textbook tab, in the task, or for a coming day in Plan) without losing your place.
- **Listening** exercises play the book's tracks (add them per exercise); **speaking** exercises are checked on this computer with Whisper (`sudo poortwachter-whisper-setup`).
- **New default plan** (applied if you still had the old default; otherwise Settings → Study time → Use the recommended plan): weekdays the textbook and Boekenwurm reading; Anki as the daily review except a set of **30 Boekenwurm flashcards** on Wednesday and Saturday; the Boekenwurm diary every other day.
- **Raise weekday study time** (Settings → Study time): +5 minutes for every completed weekday after 7 in a row, up to 120. Weekends stay at 45 and don't count.

## [3.2.1] - 2026-11-26

- Fix: connecting to Boekenwurm failed with "connect.json answered 403". Cloudflare, which hosts Boekenwurm, refuses Python's default user agent; Poortwachter now names itself.

## [3.2.0] - 2026-11-26

Needs Boekenwurm with migration 0015.

- **Connect to Boekenwurm in one click, nothing to type**: Settings → Boekenwurm → **Connect to Boekenwurm**, or in Boekenwurm → Account → Experimental → Connected apps → **Connect Poortwachter on this computer**. Your browser goes to Boekenwurm, you read what will be shared and click **Allow**, and it comes back to Poortwachter, connected. No code, no database address or key.
- How it stays safe (PKCE, the way desktop apps sign in): Poortwachter keeps a one-time secret and sends Boekenwurm only its fingerprint; the code that comes back only works together with that secret, and only for a request this computer started, and only for the Boekenwurm address set in Settings.
- Typing a pairing code is gone. A connection made the old way keeps working.

## [3.1.0] - 2026-11-26

Follows Boekenwurm's privacy hardening of Connected apps (migration 0014). Needs that migration.

- **Allow step**: after you type the code, Boekenwurm asks you to **Allow** Poortwachter; Settings shows "Almost there" until you do, and Boekenwurm tasks say they're waiting.
- **Today only**: Poortwachter asks Boekenwurm for one study day (today, or yesterday before 02:00) with your time zone and the 02:00 reset, never a time range or history. Paragraph targets are gone (pages or active minutes).
- Clear messages for a mistyped or expired code and for too many tries (wait 10 minutes). A connection that was disconnected or unused for 90 days unpairs Poortwachter with a message.
- **No more Google Calendar feed through Boekenwurm**: Boekenwurm no longer stores anything for apps. Your plan is still at http://127.0.0.1:7623/calendar.ics for calendar apps on this computer, and calendar import into sessions is unchanged.

## [3.0.0] - 2026-11-26

- **Pair with Boekenwurm**: a code from Boekenwurm → Account → Settings → Connected apps. Poortwachter then gets Boekenwurm's daily numbers (never text): pages, active reading minutes, cards reviewed, diary written, and which reading was at or above your level. Needs Boekenwurm with the Connected apps update (migration 0013).
- Boekenwurm reading counts **pages OR active minutes**, whichever comes first, and by default only reading at or above your level. Older activities are converted (their page target, or 20 minutes).
- New task: **Boekenwurm diary entry** (write on your phone; only the fact that you wrote is shared).
- **Diary in Poortwachter** with Boekenwurm's 20 prompts (and an English line), and **grammar hints from LanguageTool** on every writing task (Settings → Writing).
- **Anki: several decks** per activity, ticked from your deck list.
- **Calendars**: events from your calendar's private iCal address become sessions by keyword (italki, taalgroep…), following moves and cancellations; your plan is published through Boekenwurm at a secret address Google Calendar can subscribe to (and locally at /calendar.ics).
- **Its own window**: Poortwachter opens as an app (GTK/WebKit) with a menu and dock icon; outside links open in your browser.
- Textbook pages are shown as images, with page buttons and zoom, so the study view works everywhere.

## [2.1.0] - 2026-11-25

- Boekenwurm sign-in with the 6-digit code from the sign-in email, so no Supabase redirect-URL setup is needed. (The link still works if the redirect URL is added.)
- Clearer messages for a wrong email address, an expired code, and Supabase's email rate limit.

## [2.0.0] - 2026-11-25

- Install day is free: the lock starts at the next 02:00.
- Plan up to a week ahead in the new Plan tab (today stays fixed).
- Sessions: italki lessons and library group study, weekly or on a date. Their minutes count toward the day's budget; if they fill it, only one minimum task stays required.
- Daily limits per category: at most 45 min textbook and 45 min required reading by default.
- Free days earned like PTO: +1 h per completed day, 24 h = 1 day, a missed day wipes partial hours, cap 15 days rising 1 a year to 20. The emergency key spends a banked day first.
- Textbook sets: one day's work of several exercises (max 45 min), imported from a sets file; graded together.
- `poortwachter-update` installs new releases from GitHub.

## [1.0.0] - 2026-11-25

- First version: Steam watchdog, daily roster with 02:00 reset, weekly template with core tasks, random pool and mystery tasks, carryover (max 2).
- Checks: Anki reviews, Boekenwurm reading and flashcards, timers, Dutch writing, voice recordings, Claude-graded textbook exercises, honour tasks.
- Emergency key (`sudo poortwachter noodsleutel`).
