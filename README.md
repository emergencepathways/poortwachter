# Poortwachter

*Eerst Nederlands, dan spelen.* Steam stays closed until the day's Dutch study roster is done. The day resets at **02:00**.

## Install (Linux Mint)

Install the latest release straight from GitHub (no login needed):

```bash
sudo apt install git
git clone --depth 1 --branch "$(git ls-remote --tags --refs https://github.com/emergencepathways/poortwachter.git 'v*' | sed 's#.*refs/tags/##' | sort -V | tail -1)" https://github.com/emergencepathways/poortwachter.git
cd poortwachter && sudo ./install.sh
```

(A release zip works too: `unzip`, `cd poortwachter`, `sudo ./install.sh`.)

## Updates

```bash
poortwachter-update            # as yourself, not sudo
poortwachter-update --check    # just check
```

It installs the newest tagged release and shows what's new first. Your data is kept.

Then open **Poortwachter** from the menu (or go to http://127.0.0.1:7623/).

- `--no-autostart` stops the app from opening at login.
- `--user NAME` watches a different account from the one that ran `sudo`.
- Running the installer again upgrades Poortwachter and keeps your data.

## First-time setup (about 10 minutes)

1. **Settings → Claude.** Paste your Anthropic API key. Textbook grading uses it.
2. **Settings → Anki.** It usually finds your collection on its own. Click **Show decks** to confirm.
3. **Settings → Boekenwurm**
   - Paste the project URL and publishable key. They're the same values as `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`.
   - In the Supabase dashboard, go to **Authentication → URL Configuration → Redirect URLs** and add `http://127.0.0.1:7623/bw/callback`.
   - Click **Email me a sign-in link**, then open that link on this computer.
4. **Textbook**
   - Upload your PDF.
   - Set the page offset. If printed page 1 is page 15 of the PDF, the offset is 14.
   - Paste your exercise list, one exercise per line: `H5 Oefening 3; 84-85`.
5. **Library → Weekly plan.** For each weekday, set the minute budget (default 90 on weekdays, 45 at weekends), the core tasks that are always on, and the mystery % (how much of the random fill stays hidden until you start it). Add italki to the core tasks on your lesson days.
6. **Library.** Edit, add or turn off activities. **Pool weight** controls how often an activity is drawn at random: 0 means never.

## How a day works

- **Each day's roster.** It has three parts:
  - your core tasks,
  - random activities that fill the rest of the time budget (varied across categories, and avoiding repeats from yesterday),
  - up to **2** unfinished tasks carried over from yesterday.
- **Tomorrow tab.** You can edit tomorrow's roster: swap, remove, add, hide tasks as ❓ mystery tasks, or add a "Surprise me" task. **Today is locked in.** You can add to it but not remove anything. Changes to the weekly plan apply from tomorrow.
- **How each task is checked:**

| Task | Done when |
|---|---|
| Anki | You've logged X reviews since 02:00 (optionally in a specific deck, optionally with no due cards left) |
| Boekenwurm reading / cards | Your account shows X pages, paragraphs or minutes, or X cards reviewed |
| Timer | The time has passed **while the task panel was open**, plus a short Dutch summary if the task asks for one |
| Writing | X words that are recognisably Dutch |
| Speaking | An in-app recording of at least X seconds (kept in History) |
| Textbook | You submitted answers and Claude graded them (corrected answer, the rule, an extra example) |
| italki / events | Honour system: a short note and an optional lesson link |

Anki and Boekenwurm are also checked automatically every 3 minutes. Steam can open on its own even when the app isn't open.

## The lock

- **Background service.** It runs as root. While the roster is unfinished, it closes Steam, its web helper and any Steam or Proton game, and shows a notification and the study app.
- **Steam menu icon.** It goes through a gate that shows what's left instead of starting Steam.
- **Status.** `poortwachter status`
- **Emergency key.** `sudo poortwachter noodsleutel`
  - You type a commitment sentence and wait 90 seconds. Steam then stays open until 02:00.
  - It's logged in History, and carryover still applies.
- **Blocking more programs.** Edit `/etc/poortwachter.conf` (root only) and run `sudo systemctl restart poortwachter`.
- **Removing it.** `sudo ./uninstall.sh`. Your history and recordings stay in `/var/lib/poortwachter` unless you add `--purge`.

You're the admin on your own machine, so this is friction, not a prison. Stopping the service needs `sudo`, and that's deliberate.

## World of Warcraft addon

WoW Forever and Classic Era run through Steam (Proton), so their time counts as Steam time and they close with Steam. The Poortwachter addon brings the play time into the game.

- **Installing it.** Settings → World of Warcraft lists the WoW folders found under Steam (for example `_forever_` and `_classic_era_`). Press **Install**, then start WoW and tick "Poortwachter" under AddOns if needed. It updates itself with Poortwachter.
- **In the game.** A small countdown window (drag it; `/pw` for options) gives the same warnings as Poortwachter at 30, 15, 5 and 1 minutes.
- **More time.** **+ Time** asks for 15, 30 or 60 minutes from your reserve, at the usual price (double once you've started playing). Confirming reloads the UI once to send the request; Poortwachter adds the time and says it out loud, and the next **Refresh** shows it.
- **Time added outside the game** (in Poortwachter's window) is said out loud; the addon shows it after your next **Refresh**. Until then it shows less time than you have, never more.
- **Ban safety.** Same pattern as the TSM and WeakAuras companion apps: Poortwachter only writes a data file into the addon's folder and reads the addon's saved settings. No memory reading, no input, no automation. The addon never reloads by itself or in combat.

## Notes

- **italki** has no public API for students, so lessons are honour-based.
- **Boekenwurm reading** only counts once a session has synced, so finish or leave the session before pressing Check. EPUBs have no printed pages: 4 paragraphs count as 1 page (you can change this in Settings).
- **Privacy.** Everything stays local in `/var/lib/poortwachter` (root-only). The only things sent out are:
  - the pages of an exercise you submit, plus your answers (to Claude),
  - read-only requests to your own Boekenwurm account.
- **Logs.** `journalctl -u poortwachter -f`
- **Tests.** `python3 -m unittest discover -s tests`

## What's new in v2

- **Install day is free.** The lock starts at the next 02:00.
- **Plan a week ahead** in the Plan tab. Today stays fixed.
- **Sessions:** italki lessons (60 min) and library group study, weekly or on a date. Their minutes count toward the day's budget. If they fill it, only the "still required" task remains (Anki by default).
- **Daily limits:** at most 45 min of textbook and 45 min of required reading per day (Settings).
- **Free days, earned like PTO:**
  - Each completed day earns +1 h, and 24 h buys 1 free day.
  - A missed day wipes the partial hours. Whole banked days are kept.
  - The cap is 15 days, rising by 1 per year to 20.
  - The emergency key spends a banked day if you have one.
- **Textbook sets:** one day's textbook work, up to 45 min, with review exercises mixed in. Import them from a sets file.

### Sets file format

```json
{"sets": [
  {"title": "Set 12 · H5 + review H2",
   "items": [
     {"label": "H5 Oefening 3", "page_from": 84, "page_to": 85, "minutes": 20},
     {"label": "H2 Oefening 6", "page_from": 31, "minutes": 10, "review": true, "note": "de/het"}
   ]}
]}
```

`est_min` is optional (default: the sum of the items' minutes). Page numbers are **printed** page numbers; the page offset converts them to PDF pages.

The full install and management guide is the "Poortwachter: install & management guide" doc.

## What's new in v4

- **Oefenen**: import an exercise bank made from your textbook (Textbook tab) and textbook tasks become one question
  at a time, in the book's order, checked against the answer key, at least 20 minutes on weekdays. See
  [docs/OEFENEN.md](docs/OEFENEN.md) for the rules (cancelled sessions, "took long", bonus hour, hardcore, italki,
  focus) and the bank format. The bank stays on your computer.
- **Speaking exercises checked on your computer**: `sudo poortwachter-whisper-setup` (about 1 GB).
- **New default plan** and an optional **weekday ramp** to 120 minutes (Settings → Study time).

## What's new in v3

- **Connect to Boekenwurm** (Settings → Boekenwurm → **Connect to Boekenwurm**, or in Boekenwurm → Account →
  Experimental → Connected apps): your browser goes to Boekenwurm, you read what is shared and click **Allow**, and
  it comes back connected. Nothing to type (3.2.0). Boekenwurm reading then counts by
  **pages or active minutes**, at or above your level, plus flashcards and the Boekenwurm diary. Only today's numbers
  are shared, never text or history; unused for 90 days, the connection expires. (Connected apps are for the owner's
  own use and will be removed from Boekenwurm before it goes public; the Boekenwurm tasks then report that and the
  other tasks keep working.)
- **Diary prompts and LanguageTool grammar hints** on writing tasks; **several Anki decks** per activity.
- **Calendars** (Settings → Calendars): calendar events become sessions by keyword; your plan is available to calendar
  apps on this computer at http://127.0.0.1:7623/calendar.ics (nothing is published online).
- **App window**: "Poortwachter" in the menu opens its own window.
