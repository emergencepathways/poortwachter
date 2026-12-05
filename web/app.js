/* Poortwachter study app. Plain JS, no build step, works offline. */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { state: null, activities: [], settings: null, books: null, view: 'today' };

const CAT_LABEL = {
  flashcards: 'Flashcards', reading: 'Reading', speaking: 'Speaking', textbook: 'Textbook',
  writing: 'Writing', listening: 'Listening', exercise: 'Exercise', other: 'Other', mystery: 'Mystery',
};
const CAT_ICON = {
  flashcards: '🃏', reading: '📖', speaking: '🗣️', textbook: '📘', writing: '✍️', listening: '🎧', exercise: '🏃', other: '•', mystery: '❓',
};
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const DUTCH_DAYS = ['maandag', 'dinsdag', 'woensdag', 'donderdag', 'vrijdag', 'zaterdag', 'zondag'];

// ------------------------------------------------------------------ api

async function api(path, { method = 'GET', body, raw, headers = {} } = {}) {
  const opts = { method, headers: { ...headers } };
  if (method !== 'GET') opts.headers['X-Poortwachter'] = '1';
  if (raw !== undefined) opts.body = raw;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) throw new Error((data && data.error) || `Request failed (${r.status})`);
  return data;
}
const post = (path, body) => api(path, { method: 'POST', body: body || {} });

function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (bad ? ' bad' : '');
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3500);
}

async function guard(fn, btn) {
  if (btn) btn.disabled = true;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { if (btn) btn.disabled = false; }
}

// ------------------------------------------------------------------ formatting

const fmtMin = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? (m % 60) + ' min' : ''}`.trim() : `${m} min`);
const fmtClock = (s) => { s = Math.max(0, Math.floor(s)); return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };
const dayName = (iso) => { const d = new Date(iso + 'T12:00'); return WEEKDAYS[(d.getDay() + 6) % 7]; };
const dayNl = (iso) => { const d = new Date(iso + 'T12:00'); return DUTCH_DAYS[(d.getDay() + 6) % 7]; };
const fmtDate = (iso) => new Date(iso + 'T12:00').toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });
const wordCount = (s) => (s.match(/[A-Za-zÀ-ÿ'’-]+/g) || []).length;
const catVar = (c) => `--cat: var(--c-${CAT_LABEL[c] ? c : 'other'})`;

function kindSummary(t) {
  const p = t.params || {};
  switch (t.kind) {
    case 'anki': {
      const decks = (p.decks && p.decks.length) ? p.decks : (p.deck ? [p.deck] : []);
      return `${p.reviews} reviews${decks.length ? ' in ' + (decks.length > 2 ? `${decks.length} decks` : decks.join(' + ')) : ''}${p.clear_due ? ' + clear due' : ''}`;
    }
    case 'bw_reading': {
      if (p.metric) return `${p.target} ${p.metric} in Boekenwurm`;
      const parts = [p.pages ? `${p.pages} pages` : '', p.minutes ? `${p.minutes} active min` : ''].filter(Boolean);
      return `${parts.join(' or ')} in Boekenwurm${p.at_level !== false ? ' at your level' : ''}`;
    }
    case 'bw_cards': return `${p.cards} Boekenwurm cards`;
    case 'bw_diary': return 'Diary entry in Boekenwurm';
    case 'garmin': {
      const parts = [p.minutes ? `${p.minutes} min` : '', p.km ? `${p.km} km` : ''].filter(Boolean);
      return `${parts.join(' or ')} of ${p.activity_type ? p.activity_type.replace(/_/g, ' ') : 'activity'}${p.single ? ' in one go' : ''} (Garmin)`;
    }
    case 'timer': return `${p.minutes} min timer${p.homework ? ` + ${p.share} homework item${p.share === 1 ? '' : 's'} ticked off` : ''}${p.note_words ? ` + ${p.note_words}-word note` : ''}${p.screenshot === 'required' ? ' + screenshot' : p.screenshot === 'optional' ? ' (screenshot optional)' : ''}`;
    case 'note': return `${p.min_words}+ words in Dutch${p.prompt_set === 'diary' ? ' · diary prompt' : ''}`;
    case 'recording': { const s = p.min_seconds || 60; return `Record ${s < 60 ? s + ' s' : Math.round(s / 60 * 10) / 10 + ' min'}`; }
    case 'textbook': return p.homework_review ? `${p.minutes} min of your italki homework, in order` : 'Oefenen: one question at a time';
    case 'honor': return t.source === 'event' ? `Session${p.place ? ' · ' + p.place : ''}. Tick it off afterwards` : 'Honour check-off';
    default: return '';
  }
}

// ------------------------------------------------------------------ data

async function loadState() {
  S.state = await api('/api/state');
  renderLock();
  return S.state;
}
async function loadActivities() { S.activities = await api('/api/activities'); return S.activities; }
async function loadSettings() { S.settings = await api('/api/settings'); return S.settings; }
async function loadBooks() { S.books = await api('/api/textbooks'); return S.books; }

// ------------------------------------------------------------------ lock bar

function renderLock() {
  const st = S.state; if (!st) return;
  const L = st.lock;
  const P = L.play || {};
  let pct = L.total ? Math.round((L.done / L.total) * 100) : 100;
  const reset = L.next_reset.split('T')[1];
  let icon, title, sub;
  const free = { install_day: ['🎁', 'Install day: Steam is open', `Poortwachter starts locking at ${reset} tonight. Have a look around, and plan the coming days in Plan.`],
    free_day: ['🏖️', 'Free day: Steam is open', `Paid with 24 saved hours. Geniet ervan! Back to it after ${reset}.`],
    emergency_free_day: ['🔓', 'Emergency key: paid with a free day', `Your chain is safe. Back to it after ${reset}.`] }[L.reason];
  let extra = '';
  if (L.fitness) {
    icon = '🏃'; title = L.fitness.reason === 'owed' ? `Steam is locked: ${L.fitness.left} activity minutes to make up` : 'Steam is locked: last week\'s activity isn\'t checked yet';
    sub = L.fitness.message;
    pct = L.fitness.owed ? Math.round((L.fitness.paid / L.fitness.owed) * 100) : 0;
  } else if (P.phase === 'play') {
    const m = Math.ceil(P.seconds_left / 60);
    icon = P.urgent ? '⏰' : '🎮'; title = `Speeltijd: ${m} min left${P.hour > 1 ? ` (hour ${P.hour})` : ''}`;
    sub = `Play-time mode: counted while Steam is open${P.extra ? `, including ${Math.round(P.extra / 60)} min from your reserve` : ''}. Warnings at 30, 15, 5 and 1 minutes; then Steam closes and 90 minutes of study earn the next hour.${P.earned > 3600 ? ' Weekend: the first play time today is 2 hours.' : ''}`;
    pct = Math.min(100, Math.round((P.seconds_left / ((P.earned || 3600) + (P.extra || 0))) * 100));
    if (P.urgent) extra = 'urgent';
  } else if (P.phase === 'study' && P.round) {
    icon = '🔒'; title = `Steam is locked: round ${P.round}, ${P.total - P.done} task${P.total - P.done === 1 ? '' : 's'} to go`;
    sub = `${P.done} of ${P.total} done · about ${fmtMin(P.minutes_left)} left · finishing the round earns ${playLen(P.earns)} of play · today only`;
    pct = P.total ? Math.round((P.done / P.total) * 100) : 0;
  } else if (free) {
    [icon, title, sub] = free;
    if (P.phase === 'study') sub += ' Play-time mode is on: Steam opens by the hour.';
  } else if (L.unlocked && L.reason === 'emergency') {
    icon = '🔓'; title = 'Steam unlocked with the emergency key';
    sub = `${L.done}/${L.total} done. Unfinished tasks carry over (max 2). Resets at ${reset}.`;
  } else if (L.unlocked) {
    icon = '🎮'; title = 'Steam is unlocked. Goed gedaan!';
    sub = `All ${L.total} tasks done. Veel plezier! Resets at ${reset}.`;
  } else if (L.study_done && L.exercise && L.exercise.done < L.exercise.total) {
    icon = '🏃'; title = 'Study done. Steam is locked until you\'ve moved';
    sub = `Exercise is its own lock: ${L.exercise.total - L.exercise.done} Garmin activit${L.exercise.total - L.exercise.done === 1 ? 'y' : 'ies'} to go. Sync your watch once you're done.`;
    pct = Math.round((L.exercise.done / L.exercise.total) * 100);
  } else {
    icon = '🔒'; title = `Steam is locked: ${L.total - L.done} task${L.total - L.done === 1 ? '' : 's'} to go`;
    sub = `${L.done} of ${L.total} done · about ${fmtMin(L.minutes_left)} left${L.exercise && L.exercise.total ? ` · exercise ${L.exercise.done}/${L.exercise.total} (its own lock)` : ''} · resets at ${reset}${P.phase === 'study' ? ` · then ${playLen(P.earns)} of play (play-time mode)` : ''}`;
  }
  $('#lockbar').innerHTML = `
    <div class="lockcard ${L.unlocked ? 'unlocked' : 'locked'} ${extra}">
      <div class="lockicon" aria-hidden="true">${icon}</div>
      <div>
        <div class="title">${esc(title)}</div>
        <div class="sub">${esc(sub)}</div>
        <div class="bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${pct}%"></span></div>
      </div>
      <div class="streak"><b>${st.streak}</b>day streak<br><a href="#plan" title="Free days saved" style="text-decoration:none">🏖️ ${st.pto.days} d ${st.pto.partial_hours} h</a>${st.reserve ? `<br><a href="#today" title="Play time in reserve" style="text-decoration:none">⏳ ${fmtMin(st.reserve)}</a>` : ''}</div>
    </div>`;
}

// ------------------------------------------------------------------ BEWEGING (Garmin, fitness plan, weather)

async function viewBeweging() {
  await Promise.all([loadSettings(), loadState()]);
  const s = S.settings;
  const F = S.state.fitness;
  let acts = [];
  if (s.garmin_key_set) { try { acts = (await api('/api/fitness/activities')) || []; } catch { acts = []; } }
  $('#view').innerHTML = `
    <div class="section-title"><h1>Beweging</h1><span class="muted">your activity, your fitness plan and the weather</span></div>
    ${!s.fitness_goal.set_up ? `<div class="card"><div class="row" style="justify-content:space-between"><div><h2 style="margin:0">Set up your fitness plan</h2><p class="muted" style="margin:4px 0 0">Connect your Garmin watch, pick a weekly goal and your workout days, and get a daily suggestion from the weather and surf.</p></div><button id="fit-go2">Set it up</button></div></div>` : ''}
    <div class="grid2">
      <div>
        ${F ? activityCard(F) : '<div class="card"><h2>🏃 Beweging deze week</h2><p class="muted">Add your Garmin key (on the right) to see your week here.</p><div id="wx" class="wx"><p class="hint">Looking at the weather…</p></div></div>'}
        <div class="card">
          <h2>Activities this week</h2>
          ${acts.length ? `<table class="oef-table"><thead><tr><th>Day</th><th>Activity</th><th>Min</th><th>km</th></tr></thead><tbody>${acts.map((a) => `<tr><td>${esc(dayNl(a.day))} ${esc(a.start_local.slice(11, 16))}</td><td>${esc(a.type_key.replace(/_/g, ' '))}</td><td>${Math.round(a.minutes)}</td><td>${a.km ? a.km.toFixed(1) : ''}</td></tr>`).join('')}</tbody></table>` : `<p class="muted">${s.garmin_key_set ? 'Nothing recorded this week yet. Sync your watch in the Garmin Connect app; Poortwachter checks every 10 minutes.' : 'Connect Garmin to see your activities.'}</p>`}
          ${s.garmin_key_set ? '<div class="row"><button class="ghost small" id="g-sync">Sync now</button></div>' : ''}
        </div>
      </div>
      <div>
        <div class="card">
          <h2>Garmin</h2>
          <p class="muted">Reads your activities through Garmin's official Personal API, with your own key. Only the start time, type, minutes, distance and intensity minutes of each activity are kept, on this computer. Make a key in Garmin Connect (web): <a href="https://connect.garmin.com/app/settings/personalApiToken" target="_blank" rel="noopener">Settings → Personal API key</a>.</p>
          <label for="g-key">Personal API key ${s.garmin_key_set ? '<span class="chip bonus">saved</span>' : ''}</label>
          <input type="password" id="g-key" placeholder="${s.garmin_key_set ? '•••••••• (leave empty to keep)' : 'Paste your key'}" autocomplete="off">
          ${s.garmin_key_set ? `<p class="${(s.garmin_last_sync || {}).error ? 'err' : 'hint'}">${(s.garmin_last_sync || {}).error ? '⚠ ' + esc(s.garmin_last_sync.error) : ((s.garmin_last_sync || {}).at ? 'Last synced ' + new Date(s.garmin_last_sync.at * 1000).toLocaleString() : 'Not synced yet.')}</p>` : ''}
          <div class="row"><button id="g-save">Save</button>${s.garmin_key_set ? '<button class="ghost" id="g-test">Test &amp; sync</button><button class="danger" id="g-clear">Remove key</button>' : ''}</div>
          <hr>
          <h3>Your fitness plan</h3>
          ${goalSummary(s.fitness_goal, s.fitness_rewards)}
          <div class="row"><button id="fit-setup">${s.fitness_goal.set_up ? 'Change my fitness plan' : 'Set up my fitness plan'}</button></div>
        </div>
        <div class="card">
          <h2>Weather</h2>
          <p class="muted">Suggests an activity for today from the forecast at your spot (air and water temperature, wind, rain, waves), using your preferences, top first. Forecasts from <a href="https://open-meteo.com/" target="_blank" rel="noopener">Open-Meteo.com</a> (free, no account).</p>
          <label class="inline"><input type="checkbox" id="wx-on" ${s.weather.on ? 'checked' : ''}> Show suggestions</label>
          <div class="row"><input type="text" id="wx-place" value="${esc(s.weather.place)}" style="max-width:180px" aria-label="Place"><input id="wx-lat" type="number" step="0.0001" value="${s.weather.lat}" style="max-width:120px" aria-label="Latitude"><input id="wx-lon" type="number" step="0.0001" value="${s.weather.lon}" style="max-width:120px" aria-label="Longitude"></div>
          <div id="wx-prefs"></div>
          <button class="ghost small" id="wx-add">+ Add an activity</button>
          <p class="hint">Top first: the first activity that fits for an hour or more today is suggested. Leave a box empty for "doesn't matter". Wind: calm (at or under the calm speed) is fine from anywhere; above that, only the ticked directions count, up to the top speed. For surfing at Scheveningen, offshore is north-east to south-east.</p>
          <div class="row"><button id="wx-save">Save weather</button></div>
        </div>
      </div>
    </div>`;
  if ($('#fit-go2')) $('#fit-go2').onclick = () => fitnessSetup();
  if ($('#wx')) loadWeather();
  if ($('#g-sync')) $('#g-sync').onclick = (e) => guard(async () => { await post('/api/garmin/sync'); toast('Synced.'); viewBeweging(); }, e.target);
  $('#g-save').onclick = (e) => guard(async () => { await post('/api/settings', { garmin_api_key: $('#g-key').value.trim() }); toast('Saved.'); viewBeweging(); }, e.target);
  if ($('#g-test')) $('#g-test').onclick = (e) => guard(async () => { const r = await post('/api/garmin/test'); toast(`The key works: ${r.week.total} activity minutes this week.`); viewBeweging(); }, e.target);
  if ($('#g-clear')) $('#g-clear').onclick = (e) => guard(async () => { if (!confirm('Remove the Garmin key? With a weekly goal on, last week can\'t be checked without it, and Steam stays locked.')) return; await post('/api/settings/clear_garmin_key'); viewBeweging(); }, e.target);
  $('#fit-setup').onclick = () => fitnessSetup();
  const wxPrefs = s.weather.prefs.map((p) => ({ ...p }));
  const drawPrefs = () => {
    $('#wx-prefs').innerHTML = wxPrefs.map((p, i) => prefCard(p, i, wxPrefs.length)).join('');
    $$('[data-pk]').forEach((el) => {
      el.oninput = el.onchange = () => {
        const i = +el.dataset.pi; const k = el.dataset.pk;
        if (k === 'wind_from') {
          wxPrefs[i].wind_from = $$(`[data-pi="${i}"][data-pk="wind_from"]`).filter((c) => c.checked).map((c) => c.value);
        } else wxPrefs[i][k] = el.type === 'checkbox' ? el.checked : el.value;
      };
    });
    $$('[data-pmove]').forEach((b) => { b.onclick = () => { const i = +b.dataset.pmove; [wxPrefs[i - 1], wxPrefs[i]] = [wxPrefs[i], wxPrefs[i - 1]]; drawPrefs(); }; });
    $$('[data-pdel]').forEach((b) => { b.onclick = () => { wxPrefs.splice(+b.dataset.pdel, 1); drawPrefs(); }; });
  };
  drawPrefs();
  $('#wx-add').onclick = () => { wxPrefs.push({ name: '', indoor: false }); drawPrefs(); };
  $('#wx-save').onclick = (e) => guard(async () => {
    const prefs = wxPrefs.filter((o) => (o.name || '').trim());
    await post('/api/settings', { weather: { on: $('#wx-on').checked, place: $('#wx-place').value, lat: +$('#wx-lat').value, lon: +$('#wx-lon').value, prefs } });
    toast('Saved.'); viewBeweging();
  }, e.target);
}

// ------------------------------------------------------------------ routing

const VIEWS = { today: viewToday, beweging: viewBeweging, huiswerk: viewHuiswerk, plan: () => viewPlan(), tomorrow: () => viewPlan(), textbook: viewTextbook, library: viewLibrary, history: viewHistory, settings: viewSettings };

async function route() {
  const [name, query] = (location.hash.slice(1) || 'today').split('?');
  S.view = VIEWS[name] ? name : 'today';
  document.body.dataset.view = S.view;  // lets a view use more width (the Library's weekly plan)
  $$('#nav a').forEach((a) => a.classList.toggle('active', a.dataset.view === (S.view === 'tomorrow' ? 'plan' : S.view)));
  const params = new URLSearchParams(query || '');
  if (params.get('bw')) {
    const v = params.get('bw');
    toast(v === 'ok' ? 'Boekenwurm connected.' : v, v !== 'ok');
    history.replaceState(null, '', '#' + name);
  }
  $('#view').innerHTML = '<div class="empty">Laden…</div>';
  try { await VIEWS[S.view](); }
  catch (e) { $('#view').innerHTML = `<div class="card err">${esc(e.message)}</div>`; }
}
window.addEventListener('hashchange', route);

// ------------------------------------------------------------------ task cards

function taskCard(t, { planner = false } = {}) {
  const mystery = t.kind === 'mystery';
  const prog = t.progress || {};
  let progLine = '';
  if (!mystery && t.status !== 'done') {
    if (t.kind === 'timer' && prog.seconds) progLine = `${Math.floor(prog.seconds / 60)} of ${t.params.minutes} min`;
    else if (prog.message) progLine = prog.message;
  }
  const chips = [
    `<span class="chip cat" style="${catVar(t.category)}">${CAT_ICON[t.category] || ''} ${esc(CAT_LABEL[t.category] || t.category)}</span>`,
    `<span class="chip">~${fmtMin(t.est_min)}</span>`,
  ];
  if (t.source === 'carry') chips.push('<span class="chip carry">carried over</span>');
  if (t.source === 'event') chips.push(`<span class="chip">📅 session${t.time ? ' ' + esc(t.time) : ''}</span>`);
  if (t.source === 'core') chips.push('<span class="chip">core</span>');
  if (t.source === 'homework') chips.push('<span class="chip">📝 italki homework</span>');
  if (t.status === 'skipped') chips.push('<span class="chip">skipped</span>');
  else if (t.round) chips.push(`<span class="chip">play round ${t.round}</span>`);
  else if (!t.counts) chips.push('<span class="chip bonus">bonus</span>');
  if (t.blocked) chips.push('<span class="chip carry" title="' + esc(t.blocked) + '">⚠ not possible right now</span>');
  return `
    <button class="task ${t.status === 'done' ? 'done' : ''} ${t.status === 'skipped' ? 'skipped' : ''} ${mystery ? 'mystery' : ''}" style="${catVar(t.category)}" data-task="${t.id}" ${planner || t.status === 'skipped' ? 'disabled' : ''}>
      <div class="name">${mystery ? '❓ Mystery task' : esc(t.name)}</div>
      <div class="prog">${mystery ? 'Revealed when you start it.' : esc(kindSummary(t))}</div>
      ${progLine ? `<div class="prog">${esc(progLine)}</div>` : ''}
      <div class="meta">${chips.join('')}</div>
    </button>`;
}

// ------------------------------------------------------------------ TODAY

async function viewToday() {
  await loadState();
  const D = S.state.today;
  const gating = D.tasks.filter((t) => t.counts && t.category !== 'exercise');
  const moves = D.tasks.filter((t) => t.counts && t.category === 'exercise');
  const bonus = D.tasks.filter((t) => !t.counts && !t.round && t.status !== 'skipped');
  const skipped = D.tasks.filter((t) => t.status === 'skipped');
  const P = S.state.lock.play || {};
  const rounds = {};
  D.tasks.filter((t) => t.round).forEach((t) => { (rounds[t.round] = rounds[t.round] || []).push(t); });
  const editRound = P.phase === 'study' && P.round ? P.round : 0;
  const todo = gating.filter((t) => t.status !== 'done');
  const allDone = gating.length && !todo.length && moves.every((t) => t.status === 'done');
  $('#view').innerHTML = `
    <div class="section-title">
      <h1>Vandaag, ${esc(dayNl(D.day))} <small class="muted" style="font-size:.9rem;font-weight:500">${esc(fmtDate(D.day))}</small></h1>
    </div>
    ${['install_day', 'free_day', 'emergency_free_day'].includes(S.state.lock.reason) ? `<div class="card" style="text-align:center"><div class="celebrate">${S.state.lock.reason === 'install_day' ? '🎁' : '🏖️'}</div><h2>${S.state.lock.reason === 'install_day' ? 'Welkom! Today is on the house.' : 'Vrije dag!'}</h2><p class="muted">${S.state.lock.reason === 'install_day' ? 'The lock starts at 02:00. Set things up now: Settings → Textbook → Library → Plan.' : 'Nothing is required today. Anything you do is a bonus.'}</p></div>` : ''}
    ${P.phase === 'play' && !P.asked && P.reserve >= P.extend_cost ? `<div class="card reserve-offer"><h2 style="margin:0 0 4px">⏳ Your ${P.earned > 3600 ? playLen(P.earned) + ' are' : 'hour is'} open. Add time from your reserve?</h2>
      <p class="muted">You have <b>${fmtMin(P.reserve)}</b> saved. ${P.extend_cost > 1 ? '<b>Play has started, so adding now costs double</b> (+15 min costs 30).' : 'Added now, it costs minute for minute; once you start playing, adding costs double.'} You play the ${P.earned > 3600 ? playLen(P.earned) : 'hour'} itself first. Added time you don't play comes back at 02:00: all of it if you played less than that, otherwise minus 5 %.</p>
      <div class="row">${[15, 30, 60].filter((m) => m * P.extend_cost <= P.reserve).map((m) => `<button data-extend="${m}">+${m} min${P.extend_cost > 1 ? ` (costs ${m * P.extend_cost})` : ''}</button>`).join('')}${Math.floor(P.reserve / P.extend_cost) >= 1 ? `<button data-extend="${Math.floor(P.reserve / P.extend_cost)}">All (+${fmtMin(Math.floor(P.reserve / P.extend_cost))})</button>` : ''}<button class="ghost" id="extend-no">Not now</button></div></div>` : ''}
    ${vacationBanner(S.state.vacation)}
    ${reserveCard(P)}
    ${S.state.fitness_setup && !S.state.fitness_setup.set_up && !S.state.fitness_setup.dismissed ? `<div class="card"><div class="row" style="justify-content:space-between"><div><h2 style="margin:0">🏃 Set up your fitness plan</h2><p class="muted" style="margin:4px 0 0">Connect your Garmin watch, pick a weekly goal and your workout days, and get a daily suggestion from the weather and surf.</p></div><div class="row"><button id="fit-go">Set it up</button><button class="ghost small" id="fit-later">Not now</button></div></div></div>` : ''}
    ${S.state.fitness ? activityCard(S.state.fitness) : ''}
    ${allDone && P.phase === 'play' ? `<div class="card" style="text-align:center"><div class="celebrate">🎉</div><h2>Alles af!</h2><p class="muted">Play-time mode: Steam opens an hour at a time. When an hour is used up, a fresh round of 90 minutes appears below and earns the next one.</p></div>` : ''}
    ${Object.keys(rounds).sort((a, b) => b - a).map((r) => roundSection(+r, rounds[r], +r === editRound)).join('')}
    ${allDone && !P.phase ? `<div class="card" style="text-align:center"><div class="celebrate">🎉</div><h2>Alles af! Steam is open.</h2><p class="muted">Add a bonus task below if you're on a roll. The coming days are in the Plan tab.</p></div>` : ''}
    ${homeworkLine(S.state.homework)}
    ${gateCard(P, gating)}
    <div class="section-title"><h2>Study before Steam opens</h2><span class="muted">${gating.length - todo.length}/${gating.length} done</span></div>
    ${gating.length ? `<div class="tasks">${gating.map((t) => taskCard(t)).join('')}</div>` : '<div class="empty">No study planned today.</div>'}
    ${skipped.length ? `<p class="hint" style="margin-top:10px">Skipped to open Steam sooner (they don't count and don't carry over):</p><div class="tasks">${skipped.map((t) => taskCard(t)).join('')}</div>` : ''}
    ${moves.length ? `<div class="section-title"><h2>🏃 Exercise: its own lock</h2><span class="muted">${moves.filter((t) => t.status === 'done').length}/${moves.length} done · not part of the study time</span></div>
    <div class="tasks">${moves.map((t) => taskCard(t)).join('')}</div>` : ''}
    <div class="section-title"><h2>Bonus practice</h2><span class="muted">doesn't affect Steam</span></div>
    ${bonus.length ? `<div class="tasks">${bonus.map((t) => taskCard(t)).join('')}</div>` : ''}
    <div class="card" style="margin-top:14px">
      <div class="row">
        <select id="bonus-act" style="max-width:360px" aria-label="Activity"></select>
        <button class="ghost" id="add-bonus">+ Add as bonus</button>
        <button class="ghost" id="add-today" title="Adds to today's required tasks. You can only make today harder.">+ Add as required</button>
      </div>
      <p class="hint">Today's plan is locked in. You can add tasks to it but not remove them. Changes to the coming days go in the Plan tab.</p>
    </div>`;
  await loadActivities();
  $('#bonus-act').innerHTML = S.activities.filter((a) => a.enabled).map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join('');
  $$('[data-task]').forEach((b) => b.addEventListener('click', () => openTask(+b.dataset.task)));
  if (editRound) await wireRound();
  if ($('#wx')) loadWeather();
  wireReserve();
  wireHomework();
  if ($('#skip-rest')) $('#skip-rest').onclick = (e) => guard(async () => {
    if (!confirm(`Skip the rest of today's study and open Steam now? The ${fmtMin(P.left_min || 0)} left are dropped: they don't count and don't carry over, and they earn no reserve time.`)) return;
    await post('/api/play/skip'); toast('Skipped. Steam is open.'); viewToday();
  }, e.target);
  if ($('#fit-go')) $('#fit-go').onclick = async () => { await loadSettings(); fitnessSetup(); };
  if ($('#fit-later')) $('#fit-later').onclick = (e) => guard(async () => { await post('/api/settings', { fitness_setup_dismissed: true }); viewToday(); }, e.target);
  $('#add-bonus').onclick = (e) => guard(async () => { await post(`/api/day/${D.day}/add`, { activity_id: +$('#bonus-act').value, bonus: true }); viewToday(); }, e.target);
  $('#add-today').onclick = (e) => guard(async () => {
    if (!confirm('Add this to today\'s required tasks? It will have to be done before Steam opens.')) return;
    await post(`/api/day/${D.day}/add`, { activity_id: +$('#bonus-act').value });
    viewToday();
  }, e.target);
}

// -- play-time mode: the day's roster over its gate (90 min; 45 on weekends): reserve for the extra, or skip the rest
function gateCard(P, gating) {
  if (P.phase !== 'study' || P.round !== 0 || !P.gate) return '';
  const planned = gating.reduce((n, t) => n + t.est_min, 0);
  const left = gating.filter((t) => t.status !== 'done').reduce((n, t) => n + t.est_min, 0);
  P.left_min = left;
  if (planned <= P.gate && !P.can_skip) return '';
  return `<div class="card gatecard"><h2 style="margin:0 0 4px">⏩ Today's plan: ${fmtMin(planned)} of study <span class="muted" style="font-weight:500;font-size:.9rem">(the gate is ${P.gate} min${P.gate < 90 ? ' on weekends' : ''})</span></h2>
    <p class="muted" style="margin:0">${P.over ? `Finish all of it and the <b>${fmtMin(P.over)}</b> planned over the gate go into your ${S.state.vacation && S.state.vacation.today ? 'vacation bank' : 'reserve'}, 1 for 1 (tasks added today don't count). ` : ''}Or, once ${P.gate} minutes are done, skip the rest and open Steam sooner: skipped tasks are dropped, with no reserve time for them.</p>
    <div class="row" style="margin-top:8px">${P.can_skip ? `<button class="warm" id="skip-rest">Skip the rest (${fmtMin(left)}) and open Steam</button>` : `<span class="hint">${fmtMin(P.done_min || 0)} of ${P.gate} min done so far.</span>`}</div></div>`;
}

// -- italki homework: a checklist spread over the days until the next lesson (homework.py)
function hwDue(day) { return fmtDate(day); }
function hwItem(h, { compact = false } = {}) {
  const boxes = h.unit_list ? h.unit_list.map((x) => `<label class="hwbox ${x.out ? 'muted' : ''}" title="${x.manual ? 'With your teacher: tick it yourself' : x.out ? 'Taken out (not possible)' : 'Ticks itself off when you do it in Poortwachter'}"><input type="checkbox" ${x.manual ? `data-hw-unit="${h.id}" data-unit="${esc(x.id)}"` : 'disabled'} ${x.done ? 'checked' : ''}><span>${esc(x.title)}${x.score ? ` <b class="hwscore">${esc(x.score)}</b>` : ''}</span></label>`).join('') : Array.from({ length: h.items }, (_, i) => `<label class="hwbox" title="Exercise ${i + 1}"><input type="checkbox" data-hw-tick="${h.id}" data-i="${i}" ${i < h.done ? 'checked' : ''}><span>${i + 1}</span></label>`).join('');
  const words = h.vocab.length ? `<p class="hwwords">${h.vocab_ok ? '✓' : '○'} <b>${h.vocab.length} new word${h.vocab.length === 1 ? '' : 's'}</b> ${h.vocab_ok ? 'are in Anki' : `<span class="muted">(${h.vocab.map(([d]) => esc(d)).join(', ')})</span> · <a href="/files/homework/${h.id}/anki.txt" download>Download for Anki</a> <span class="hint">(Anki → File → Import; ticked off by itself once they're in)</span>`}</p>` : '';
  const started = h.start <= S.state.today.day;
  return `<div class="hw">
    <div class="row" style="justify-content:space-between"><b>${esc(h.title || 'Homework')}${h.book_name ? ` <span class="muted" style="font-weight:400">· ${esc(h.book_name)}</span>` : ''}</b><span class="muted">${h.done_total}/${h.total} done · due ${esc(hwDue(h.due))}${started ? (h.today_task ? (h.today ? ` · <b>${h.today} more today</b>` : ' · <span class="ok">today ✓</span>') : '') : ` · starts ${esc(fmtDate(h.start))}`}</span></div>
    ${h.items ? `<div class="hwboxes">${boxes}</div>` : ''}${words}
    ${h.unit_list && !compact ? `<div class="row hwactions"><span class="muted small">${h.score && h.score.total ? `${Math.round(100 * h.score.correct / h.score.total)}% right so far (${h.score.correct} of ${h.score.total} checked answers)` : 'No exercises done yet.'}</span>
      <button class="ghost small" data-hw-answers="${h.id}">📋 My answers &amp; corrections</button>
      <a class="btn ghost small" href="/files/homework/${h.id}/teacher.html" target="_blank" rel="noopener">📄 For my teacher</a></div>` : ''}
    ${compact ? '' : `<div class="row hwactions"><label class="small muted">Due <input type="date" data-hw-due="${h.id}" value="${h.due}" min="${h.start > S.state.today.day ? h.start : S.state.today.day}"></label><button class="ghost small" data-hw-close="${h.id}" title="Done in class, or dropped: nothing more is asked from tomorrow (today's task stays)">Close from tomorrow</button></div>`}</div>`;
}
function hwRefresh() { return S.view === 'huiswerk' ? viewHuiswerk() : S.view === 'today' ? viewToday() : null; }

// Today: one line about the homework; the rest is in the Huiswerk tab.
function homeworkLine(H) {
  if (!H || (!H.homework.length && !H.suggestion)) return '';
  const open = H.homework.filter((h) => h.left > 0);
  const left = open.reduce((n, h) => n + h.left, 0);
  const next = open.map((h) => h.due).sort()[0];
  return `<div class="card hwline row" style="justify-content:space-between"><span>📝 <b>italki huiswerk</b> · ${left ? `${left} item${left === 1 ? '' : 's'} left${next ? ` · next due ${esc(fmtDate(next))}` : ''}` : 'all done'}${H.suggestion ? ' · <b>something new in the doc</b>' : ''}</span><a href="#huiswerk">Huiswerk →</a></div>`;
}

const HW_STATE = { open: ['open', ''], waiting: ['starts tomorrow', ''], late: ['past due', 'err'], finished: ['finished', 'ok'], closed: ['closed', 'muted'] };
async function viewHuiswerk() {
  await loadState();
  const [Hh] = await Promise.all([api('/api/homework/history')]);
  const card = homeworkCard(S.state.homework);
  const done = Hh.homework.filter((h) => ['finished', 'closed'].includes(h.state));
  $('#view').innerHTML = `
    <div class="section-title"><h1>Huiswerk</h1><span class="muted">your italki homework: what's assigned, when it's due, your answers</span></div>
    <div class="card ${Hh.all_done ? 'ok-card' : ''}">
      ${Hh.all_done ? `<h2 style="margin:0" lang="nl">✓ ${esc(Hh.message)}</h2><p class="muted" style="margin:4px 0 0">No exercises from a book are waiting. Homework from the doc's checklist is below.</p>`
        : `<h2 style="margin:0">Next up · ${Hh.queue} exercise${Hh.queue === 1 ? '' : 's'} left</h2>
           <ol class="hwnext">${Hh.next.map((n) => `<li>${esc(n.title)}</li>`).join('')}</ol>
           <p class="hint">Every day there's homework, the italki huiswerk task gives you ${Hh.minutes} minutes of it (plan more in Plan, up to ${Hh.max_minutes}). Finish it all early and the minutes left become reading and flashcards.</p>`}
    </div>
    ${card}
    <div class="card"><h2>All homework</h2>
      ${Hh.homework.length ? `<table class="oef-table hwtable"><thead><tr><th>Assigned</th><th>Homework</th><th>Due</th><th>Progress</th><th></th></tr></thead><tbody>
        ${Hh.homework.map((h) => `<tr><td>${esc(fmtDate(h.assigned))}</td>
          <td><b>${esc(h.title || 'Homework')}</b>${h.units && h.units.length ? '' : ' <span class="muted">(checklist)</span>'}</td>
          <td>${esc(fmtDate(h.due))}</td>
          <td>${h.done_total}/${h.total} <span class="chip ${HW_STATE[h.state][1]}">${HW_STATE[h.state][0]}</span></td>
          <td class="row" style="gap:6px;justify-content:flex-end">${h.units && h.units.length ? `<button class="ghost small" data-hw-answers="${h.id}">📋 Answers &amp; corrections</button><a class="btn ghost small" href="/files/homework/${h.id}/teacher.html" target="_blank" rel="noopener">📄 For my teacher (PDF)</a>` : ''}</td></tr>`).join('')}
      </tbody></table>` : '<p class="muted">No homework yet. Add it above, or from your teacher\'s doc.</p>'}
      ${done.length ? `<p class="hint">${done.length} finished or closed. Their answers and the teacher's copy stay here.</p>` : ''}
    </div>`;
  wireHomework();
}

function homeworkCard(H) {
  if (!H) return '';
  const sg = H.suggestion;
  const list = H.homework.length ? `<div class="hw-list">${H.homework.map((h) => hwItem(h)).join('')}</div>` : '<p class="muted" style="margin:4px 0">No homework open.</p>';
  const suggest = sg ? `<div class="card hw-sugg"><b>New in the homework doc:</b> ${sg.new_images ? `${sg.new_images} screenshot${sg.new_images === 1 ? '' : 's'}` : ''}${sg.new_images && sg.new_vocab.length ? ' and ' : ''}${sg.new_vocab.length ? `${sg.new_vocab.length} new word${sg.new_vocab.length === 1 ? '' : 's'}` : ''}${sg.has_homework_heading ? '' : ' <span class="hint">(no "homework" heading found, so every screenshot counted)</span>'}.
      <div class="row" style="margin-top:6px"><button id="hw-from-doc">Add as homework…</button><button class="ghost small" id="hw-dismiss">Not homework</button></div></div>` : '';
  return `<div class="card hwcard"><div class="row" style="justify-content:space-between"><h2 style="margin:0">📝 italki homework</h2>
      <div class="row">${H.doc ? `<a class="small" href="${esc(H.doc)}" target="_blank" rel="noopener">Open the doc ↗</a><button class="ghost small" id="hw-check">Check the doc</button>` : '<a class="small muted" href="#settings">Add the doc link in Settings</a>'}<button class="ghost small" id="hw-add">+ Add homework</button></div></div>
    ${suggest}${list}<div id="hw-form"></div></div>`;
}
function hwForm(pre = {}) {
  const H = S.state.homework;
  $('#hw-form').innerHTML = `<div class="card" style="margin-top:8px"><h3 style="margin-top:0">Add homework</h3>
    <details id="hwf-bookbox" ${pre.book ? 'open' : ''}><summary>From a textbook's exercises (checked against its key)</summary>
      <div class="row"><select id="hwf-book" style="flex:1"><option value="">Choose a textbook…</option></select></div>
      <div id="hwf-units" class="hwunits"></div>
      <p class="hint">Each exercise you tick is one item. They're served one question at a time in the homework task and tick themselves off when done (also in that book's progress). Exercises with your teacher are ticked by hand.</p></details>
    <div class="row"><label>Exercises <input type="number" id="hwf-items" min="0" max="60" value="${pre.items ?? ''}" style="max-width:90px"></label>
      <label>Due <input type="date" id="hwf-due" value="${pre.due || H.due_default}" min="${S.state.today.day}"></label>
      <label style="flex:1">Name (optional) <input type="text" id="hwf-title" placeholder="e.g. Hoofdstuk 4" value="${esc(pre.title || '')}"></label></div>
    <p class="hint">It starts tomorrow and is spread over the days until it's due${H.lesson ? `: by default the day before your next italki lesson (${esc(hwDue(H.lesson))})` : ' (no italki lesson in the calendar, so a week)'}. ${pre.fromDoc ? 'The number is the screenshots found: change it if one exercise takes two.' : ''}</p>
    <label for="hwf-vocab">New words, one per line: <code>woord - meaning</code> (optional)</label><textarea id="hwf-vocab" rows="3" lang="nl">${esc((pre.vocab || []).map(([d, e]) => `${d} - ${e}`).join('\n'))}</textarea>
    <div class="row"><button id="hwf-save">Add</button><button class="ghost" id="hwf-cancel">Cancel</button></div></div>`;
  $('#hwf-cancel').onclick = () => { $('#hw-form').innerHTML = ''; };
  const units = () => [...$$('#hwf-units input:checked')].map((c) => c.value);
  api('/api/textbooks').then((B) => {
    $('#hwf-book').innerHTML += B.books.map((b) => `<option value="${b.id}">${esc(b.name)}${b.id === B.active ? ' (daily textbook)' : ''}</option>`).join('');
    if (pre.book) { $('#hwf-book').value = pre.book; $('#hwf-book').onchange(); }
  }).catch(() => {});
  $('#hwf-book').onchange = async () => {
    const id = $('#hwf-book').value;
    if (!id) { $('#hwf-units').innerHTML = ''; return; }
    const ov = await api(`/api/oefenen/book/${id}`);
    $('#hwf-units').innerHTML = ov.units.length ? ov.units.map((u) => `<label class="inline small"><input type="checkbox" value="${esc(u.id)}" ${u.status === 'done' ? '' : ''}> H${u.chapter} · ${esc(u.section)} ${esc(u.title)} <span class="muted">p. ${esc((u.page_labels && u.page_labels[0]) || u.pages.join('–'))}${u.status !== 'open' ? ' · ' + esc(u.status) : ''}${['partner', 'website'].includes(u.mode) ? ' · with your teacher' : ''}</span></label>`).join('')
      : '<p class="muted">This textbook has no exercise bank yet: import one in the Textbook tab.</p>';
    $$('#hwf-units input').forEach((c) => (c.onchange = () => { const n = units().length; if (n) $('#hwf-items').value = n; $('#hwf-items').disabled = !!n; }));
  };
  $('#hwf-save').onclick = (e) => guard(async () => {
    const H2 = await post('/api/homework', { book: units().length ? +$('#hwf-book').value : null, units: units(), items: +$('#hwf-items').value || 0, due: $('#hwf-due').value, title: $('#hwf-title').value, vocab: $('#hwf-vocab').value, from_doc: !!pre.fromDoc });
    S.state.homework = H2; toast('Homework added: it starts tomorrow.'); hwRefresh();
  }, e.target);
}
async function hwAction(fn) {
  try { const H = await fn(); if (S.state) S.state.homework = H; $$('.hw-list').forEach((el) => { el.innerHTML = H.homework.filter((h) => !el.dataset.only || +el.dataset.only === h.id).map((h) => hwItem(h, { compact: !!el.dataset.only })).join(''); }); }
  catch (e) { toast(e.message, true); hwRefresh(); }
}
document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.matches && t.matches('input[data-hw-tick]')) hwAction(() => post(`/api/homework/${t.dataset.hwTick}/tick`, { done: t.checked ? +t.dataset.i + 1 : +t.dataset.i }));
  if (t.matches && t.matches('input[data-hw-unit]')) hwAction(() => post(`/api/homework/${t.dataset.hwUnit}/unit`, { unit: t.dataset.unit, on: t.checked }));
  if (t.matches && t.matches('input[data-hw-due]')) hwAction(() => post(`/api/homework/${t.dataset.hwDue}/due`, { due: t.value }));
});
// Every question of a homework from the book, with the answers given and their corrections (the app's view).
async function panelHwAnswers(hid) {
  const A = await api(`/api/homework/${hid}/answers`);
  const mark = (q) => (q.given == null ? '<span class="muted">—</span>' : q.correct === true ? '<span class="ok">✓</span>' : q.correct === false ? '<span class="err">✗</span>' : '<span class="muted">•</span>');
  const units = A.units.map((u) => `<div class="card"><h3 style="margin:0">${esc(u.section)} ${esc(u.title)} <span class="muted" style="font-weight:400">· p. ${esc(u.pages.join(', '))}${u.score ? ` · ${u.score.correct}/${u.score.total}` : ''}${u.status === 'busy' ? ' · busy' : ''}</span></h3>
      <p lang="nl" class="muted" style="margin:2px 0 8px">${esc(u.instruction)}</p>
      ${u.manual ? `<p>${u.status === 'done' ? '✓ Done with your teacher.' : 'With your teacher: not ticked yet.'}</p>` : ''}
      ${u.questions.map((q) => `<div class="result-item ${q.correct === false ? 'wrong' : ''}">
        <div class="q" lang="nl">${esc(q.n)}. ${esc(q.prompt)}</div>
        <div>${mark(q)} <span lang="nl">${q.given == null ? '<span class="muted">not answered yet</span>' : esc(q.given)}</span></div>
        ${q.expected && q.correct !== true && q.given != null ? `<div class="fix" lang="nl">→ ${esc(q.expected)}</div>` : ''}
        ${q.feedback ? `<dl><dd>${esc(q.feedback)}</dd></dl>` : ''}
        ${q.explain && q.given != null && q.correct !== true ? `<div class="hint" lang="nl" style="white-space:pre-line">${esc(q.explain)}</div>` : ''}
      </div>`).join('')}</div>`).join('');
  openPanel(`<p class="muted" style="margin:0">📝 italki homework${A.homework.title ? ' · ' + esc(A.homework.title) : ''} · ${esc(A.homework.book)}</p>
    <h1 id="panel-title">My answers</h1>
    <div class="card"><b>${A.homework.done} of ${A.homework.total}</b> done · ${A.answered} of ${A.questions} questions answered${A.scored ? ` · <b>${A.correct} of ${A.scored}</b> right (${Math.round(100 * A.correct / A.scored)}%)` : ''}
      <div class="row" style="margin-top:8px"><a class="btn" href="/files/homework/${hid}/teacher.html" target="_blank" rel="noopener">📄 Document for my teacher</a><span class="hint">Your answers exactly as you gave them, without the corrections.</span></div></div>
    ${units}`, { wide: true });
}
document.addEventListener('click', (e) => {
  const ans = e.target.closest && e.target.closest('[data-hw-answers]');
  if (ans) { guard(() => panelHwAnswers(+ans.dataset.hwAnswers)); return; }
  const b = e.target.closest && e.target.closest('[data-hw-close]');
  if (b && confirm('Close this homework? Nothing more is asked from tomorrow; today\'s task stays.')) hwAction(() => post(`/api/homework/${b.dataset.hwClose}/close`));
});
function wireHomework() {
  const H = S.state.homework;
  if (!H) return;
  if ($('#hw-add')) $('#hw-add').onclick = () => hwForm();
  if ($('#hw-check')) $('#hw-check').onclick = (e) => guard(async () => { S.state.homework = await post('/api/homework/check_doc'); if (!S.state.homework.suggestion) toast('Nothing new in the doc.'); hwRefresh(); }, e.target);
  if ($('#hw-dismiss')) $('#hw-dismiss').onclick = (e) => guard(async () => { S.state.homework = await post('/api/homework/dismiss'); hwRefresh(); }, e.target);
  if ($('#hw-from-doc')) $('#hw-from-doc').onclick = () => hwForm({ items: H.suggestion.new_images, vocab: H.suggestion.new_vocab, due: H.suggestion.due, fromDoc: true });
}

// -- Garmin activity this week (weekly goal, daily cap, pace, minutes a day still needed) + weather suggestion
const WDAY = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
// Our own emoji for Garmin's activity types (Garmin's logos are theirs); by family, with a generic one for the rest.
const ACT_ICONS = [
  [/surf|kite|windsurf|wingfoil|wing_foil/, '🏄'], [/stand_up_paddle|sup\b|paddl|kayak|canoe/, '🛶'], [/row/, '🚣'],
  [/run|track/, '🏃'], [/cycl|bik|ride|bmx/, '🚴'], [/swim/, '🏊'], [/hik|mountaineer|climb/, '🥾'],
  [/walk/, '🚶'], [/yoga|pilates|breath|stretch|meditat/, '🧘'],
  [/strength|fitness_equipment|hiit|cardio|elliptical|stair|crossfit|boulder/, '🏋️'],
  [/snowboard/, '🏂'], [/ski/, '⛷️'], [/skat/, '⛸️'], [/tennis|padel|squash|badminton|pickleball/, '🎾'],
  [/golf/, '⛳'], [/soccer|football/, '⚽'], [/basketball/, '🏀'], [/volley/, '🏐'], [/dance/, '💃'], [/box|martial/, '🥊'],
];
function actIcon(key) { const k = String(key || '').toLowerCase(); const hit = ACT_ICONS.find(([re]) => re.test(k)); return hit ? hit[1] : '🏅'; }
function actName(key) { return String(key || 'activity').replace(/_/g, ' '); }

function activityCard(F) {
  const g = F.goal;
  const days = ['ma', 'di', 'wo', 'do', 'vr', 'za', 'zo'];
  const max = Math.max(g.daily_cap || 30, F.need_per_day || 0, ...F.per_day.map((d) => d.minutes));
  const today = S.state.today.day;
  const pct = (m) => Math.round((m / max) * 100);
  const plan = g.on && F.remaining > 0;
  const bars = F.per_day.map((d, i) => {
    const icons = [...new Set(d.types || [])].map((t) => `<span title="${esc(actName(t))}">${actIcon(t)}</span>`).join('');
    const capTip = F.long_cap != null && g.on && !d.future ? ` · counts up to ${d.cap}${d.long ? ' (long day)' : ''}: ${d.counted} counted${d.free ? `, ${d.free} toward play` : ''}` : '';
    if (d.vacation) {
      const vt = `${d.day}: vacation${d.minutes ? ` · ${d.minutes} min → play time` : ''}`;
      return `<div class="fbar vac ${d.day === today ? 'today' : ''} ${d.future ? 'future' : ''}" title="${esc(vt)}">
      <em class="ficons">🌴${icons}</em><i style="height:${pct(d.minutes)}%"></i><span>${days[i]}</span><b>${d.minutes || (d.future ? '' : 0)}</b></div>`;
    }
    const tip = `${d.day}: ${d.minutes} min${capTip}${d.types && d.types.length ? ' (' + d.types.map(actName).join(', ') + ')' : ''}${d.paid ? `, ${d.paid} made up last week` : ''}${g.on && !d.future ? `, ${d.counted} counted` : ''}${d.projected ? ` · plan: about ${d.projected} min` : ''}${d.rest_planned ? ' · rest day planned' : ''}${plan && (d.can_rest || d.rest_planned) ? ` · click to ${d.rest_planned ? 'unplan the rest day' : 'plan a rest day'}` : ''}`;
    const click = plan && (d.can_rest || d.rest_planned) ? ` data-rest-day="${d.day}" data-rest="${d.rest_planned ? 0 : 1}" role="button" tabindex="0"` : '';
    const body = d.rest_planned ? '<i class="rest">🛌</i>'
      : d.projected && !d.minutes ? `<i class="proj" style="height:${pct(d.projected)}%"></i>`
      : `<i style="height:${pct(d.minutes)}%">${d.paid ? `<u style="height:${Math.round((d.paid / Math.max(d.minutes, 1)) * 100)}%"></u>` : ''}</i>`;
    return `<div class="fbar ${d.day === today ? 'today' : ''} ${d.future ? 'future' : ''} ${click ? 'plannable' : ''}" title="${esc(tip)}"${click}>
      <em class="ficons">${d.long ? '<span class="flong" title="Long day: counts up to ' + F.long_cap + '">⭐</span>' : ''}${icons}</em>${body}<span>${days[i]}</span><b>${d.rest_planned ? 'rest' : d.minutes ? d.minutes : d.projected ? `~${d.projected}` : d.future ? '' : 0}</b></div>`;
  }).join('');
  const dayName = (day) => WDAY[(new Date(day + 'T12:00').getDay() + 6) % 7];
  const rest = F.rest_taken ? `You've had your rest day (${dayName(F.rest_day)}).` : F.assumed_rest ? 'One of these days is still your rest day.' : 'No room left for a rest day this week.';
  const planned = (F.rest_planned || []).length ? ` Also resting: ${F.rest_planned.map(dayName).join(', ')}.` : '';
  const n = F.active_days_left;
  const V = F.vacation;
  const vline = V && g.on ? `<p class="vacline">🌴 <b>Vacation days this week: ${V.minutes} of ${V.target} minutes</b>${V.reached ? ` · reward earned: <b>${fmtMin(V.bonus)}</b> of play after the vacation` : ` · reach it for <b>${fmtMin(V.bonus)}</b> of play after the vacation`}. Nothing is required on those days, and every activity minute there pays play time (not the goal below).</p>` : '';
  let line;
  if (!g.on) line = `<p class="muted">${F.today} activity minutes today · last 7 days: ${F.rolling_7d} min (≈ ${F.rolling_avg} a day). Set a weekly goal in Beweging → Garmin.</p>`;
  else if (F.remaining <= 0) line = g.minutes === 0 ? '' : `<p class="ok">✓ ${F.preview ? 'You\'d have made it: ' : 'Weekly goal reached: '}${F.total} of ${g.minutes} minutes${g.vacation_days ? ' (the days outside the vacation)' : ''}. Goed bezig!</p>`;
  else line = `<p>${F.preview ? `<span class="chip">practice week</span> Your goal of ${g.minutes} min starts Monday. ` : ''}<b>${F.total} of ${g.minutes} minutes</b> this week${g.vacation_days ? ` <span class="muted">(the ${7 - g.vacation_days} day${7 - g.vacation_days === 1 ? '' : 's'} outside the vacation: ${g.minutes} of the ${g.full})</span>` : ''}. ${n ? `About <b>${F.need_per_day} min a day</b> for the ${n} workout day${n === 1 ? '' : 's'} left${F.today_done ? ' after today' : ''}.` : 'No workout days left in the plan.'} ${rest}${planned}</p>
    <p class="muted">At most ${g.daily_cap} minutes count per day${F.long_cap ? `, one long day up to ${F.long_cap}` : ''}, so the week takes at least ${g.days} workout days. Today counts ${F.today_counted}/${g.daily_cap}${F.today_done ? '; a second workout today simply lowers what the other days need' : ''}. Last 7 days: ${F.rolling_7d} min (≈ ${F.rolling_avg} a day; the goal needs ≈ ${Math.round(g.minutes / 7)}).</p>`;
  const warn = !F.reachable && g.on && F.remaining > 0 ? `<div class="card err" style="margin:8px 0 0">With at most ${g.daily_cap} minutes a day, ${g.minutes} is out of reach this week. Do what you can: the rest will be owed next week.</div>`
    : F.behind ? `<div class="card err" style="margin:8px 0 0">⚠ Behind the pace: ${F.total} minutes so far, ${F.expected_by_today} expected by today. Spread it out: Sunday can only count ${g.daily_cap}.</div>` : '';
  const L = S.state.lock.fitness;
  const owed = L && L.reason === 'owed' ? `<div class="card err" style="margin:8px 0 0">${esc(L.message)}</div>` : '';
  const sync = F.sync_error ? `<p class="hint err">Garmin: ${esc(F.sync_error)}</p>` : (F.last_sync ? `<p class="hint">Synced with Garmin at ${new Date(F.last_sync * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}. Sync your watch in the Garmin Connect app to update.</p>` : '');
  const ahead = F.per_day.filter((d) => d.ahead);
  const planner = plan && ahead.length ? `<div class="fplan"><h3>Plan rest days</h3>
      ${ahead.map((d) => `<label class="inline ${!d.can_rest && !d.rest_planned ? 'muted' : ''}"><input type="checkbox" data-rest-day="${d.day}" data-rest="${d.rest_planned ? 0 : 1}" ${d.rest_planned ? 'checked' : ''} ${!d.can_rest && !d.rest_planned ? 'disabled title="The days left need every one of them for the goal"' : ''}> ${d.day === today ? 'Today' : dayName(d.day)}</label>`).join('')}
      <p class="hint">For planning only: nothing locks or unlocks. ${F.rest_taken ? '' : 'These come on top of your usual rest day. '}You can rest as long as the other days can still reach ${g.minutes} (at most ${g.daily_cap} a day).</p></div>` : '';
  return `<div class="card activity">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">🏃 Beweging deze week</h2>${S.view !== 'beweging' ? '<a href="#beweging" class="muted">Beweging →</a>' : ''}${g.on ? `<span class="muted">${g.metric === 'intensity' ? 'intensity minutes' : 'activity minutes'}</span>` : ''}</div>
    ${g.on && g.minutes ? `<div class="bar" role="progressbar" aria-valuenow="${Math.min(100, Math.round(F.total / g.minutes * 100))}" aria-valuemin="0" aria-valuemax="100"><span style="width:${Math.min(100, Math.round(F.total / g.minutes * 100))}%"></span></div>` : ''}
    ${longPicker(F)}
    <div class="fchart"><div class="fbars-wrap"><div class="fbars">${bars}</div>${plan && F.need_per_day ? '<p class="hint fleg"><i class="proj"></i> about what each day ahead needs</p>' : ''}</div>${planner}</div>${vline}${line}${warn}${owed}
    <div id="wx" class="wx"><p class="hint">Looking at the weather…</p></div>${sync}</div>`;
}

// The long day (one day a week counts up to long_cap): auto = the longest workout, or a day picked here, or none.
function longPicker(F) {
  if (!F.long_cap || !F.goal.on) return '';
  const days = ['ma', 'di', 'wo', 'do', 'vr', 'za', 'zo'];
  const auto = F.long_choice === 'auto' && F.long_day ? ` (now ${WDAY[(new Date(F.long_day + 'T12:00').getDay() + 6) % 7]})` : '';
  const opts = [['auto', `Auto: the longest workout${auto}`], ['none', 'No long day this week'],
    ...F.per_day.map((d, i) => [d.day, `${WDAY[i]} ${+d.day.slice(8)}${d.minutes ? ` · ${d.minutes} min` : ''}`])];
  const earned = F.rewards_from_free && F.week_reward != null ? ` Play earned this week: <b>${F.week_reward} min</b> (from minutes that don't count toward the goal).` : '';
  return `<div class="row flongrow"><label for="long-day">⭐ Long day (up to ${F.long_cap})</label>
    <select id="long-day" data-long-day>${opts.map(([v, l]) => `<option value="${v}" ${F.long_choice === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
    <p class="hint" style="margin-top:2px">Counting more on the long day builds the goal faster; minutes past a day's cap earn play instead.${earned}</p>`;
}

// Redraw the activity card in place after a change (keeps the weather that's already loaded).
async function redrawActivity(el, call) {
  const card = el.closest('.card.activity');
  const wx = card && card.querySelector('#wx') ? card.querySelector('#wx').innerHTML : '';
  try {
    const F = await call();
    if (S.state) S.state.fitness = F;
    if (card) {
      card.outerHTML = activityCard(F);
      if ($('#wx')) $('#wx').innerHTML = wx;
    }
  } catch (e) {
    toast(e.message, true);
    if (el.type === 'checkbox') el.checked = !el.checked;
  }
}
// Planning a rest day (a bar on the chart or a box beside it): saved for the week.
function toggleRest(el) { return redrawActivity(el, () => post('/api/fitness/rest', { day: el.dataset.restDay, rest: el.dataset.rest === '1' })); }
document.addEventListener('change', (e) => { if (e.target.matches && e.target.matches('select[data-long-day]')) redrawActivity(e.target, () => post('/api/fitness/long_day', { choice: e.target.value })); });
document.addEventListener('click', (e) => {
  const el = e.target.closest && e.target.closest('[data-rest-day]');
  if (el && el.tagName !== 'INPUT') toggleRest(el);
});
document.addEventListener('change', (e) => { if (e.target.matches && e.target.matches('input[data-rest-day]')) toggleRest(e.target); });
document.addEventListener('keydown', (e) => {
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.fbar[data-rest-day]')) { e.preventDefault(); toggleRest(e.target); }
});

async function loadWeather() {
  let w;
  try { w = await api('/api/weather'); } catch (e) { $('#wx').innerHTML = `<p class="hint">Weather: ${esc(e.message)}</p>`; return; }
  if (!w || !w.place) { $('#wx').innerHTML = ''; return; }
  const b = w.best;
  const others = (w.options || []).slice(1, 4).map((o) => `${esc(o.name)}${o.indoor ? '' : ' ' + o.windows.map((x) => `${x.from}–${x.to}`).join(', ')}`).join(' · ');
  $('#wx').innerHTML = `<h3 style="margin:10px 0 4px">${b ? `Suggestion: ${esc(b.name)}${b.indoor ? '' : ` <span class="muted">${b.windows.map((x) => `${x.from}–${x.to}`).join(', ')}</span>`}` : 'No suggestion today'}</h3>
    <p class="muted" style="margin:0">${esc(w.place)}${w.day !== S.state.today.day ? ' (tomorrow)' : ''}: ${esc(b && !b.indoor ? b.why : w.now)}</p>
    ${others ? `<p class="hint" style="margin:4px 0 0">Also possible: ${others}</p>` : ''}
    <p class="hint" style="margin:4px 0 0">Weather and waves: <a href="https://open-meteo.com/" target="_blank" rel="noopener">Open-Meteo.com</a>. Your preferences are in Beweging → Weather.</p>`;
}

// -- the fitness plan: summary, and the walkthrough (first setup and any change later)
function goalSummary(G, R) {
  const t = G.this_week; const n = G.next_week;
  const desc = (g) => (g.on ? `<b>${g.minutes} min</b> over <b>${g.days} workout days</b> (at most ${g.daily_cap} a day${g.long_cap ? `, one long day up to ${g.long_cap}` : ''})` : '<b>no goal</b>');
  return `<p class="hint">This week: ${desc(t)} · from ${esc(fmtDate(G.from))}: ${desc(n)}.${n.on && n.lock ? ` A missed week starts over: ${n.minutes} minutes over at least ${n.days} days before Steam opens, whatever the study, plus ${G.penalty_tasks} extra study tasks of ${G.penalty_min} minutes the next day.` : ''} Play time for activity (into your reserve): ${R.tomorrow.on ? `${R.tomorrow.ratio} per minute${n.long_cap != null ? ' that doesn\'t count toward the goal' : ''}, up to ${R.tomorrow.cap} a day` : 'off'}.</p>`;
}

// The daily cap and the long day, as the server works them out (fitness._clean_goal).
function capText(minutes, days, longCap) {
  const d = Math.min(7, Math.max(2, +days || 3));
  const cap = Math.ceil((+minutes || 150) / d);
  const maxLong = (+minutes || 150) - (d - 2) * cap - 1;
  const lc = +longCap > cap ? Math.min(+longCap, maxLong) : 0;
  return `At most <b>${cap} minutes</b> count per day${lc > cap ? `, and on one <b>long day</b> up to <b>${lc}</b>` : ''}, so the week takes at least ${d} days. It can never be done in one day.${+longCap > maxLong && maxLong > cap ? ` (The long day can count at most ${maxLong}: more would let ${minutes} be done in fewer days.)` : ''}${+longCap && +longCap <= cap ? ` (A long day has to be more than ${cap}: none for now.)` : ''}`;
}

function fitnessSetup() {
  const g = { ...S.settings.fitness_goal.next_week };
  if (!S.settings.fitness_goal.set_up) Object.assign(g, { on: true, minutes: 150, days: 3, lock: true });
  if (g.long_cap == null) g.long_cap = 90;
  const r = { ...S.settings.fitness_rewards.tomorrow };
  const w = S.settings.weather;
  const keySet = S.settings.garmin_key_set;
  let step = keySet ? 1 : 0;
  const steps = ['Garmin', 'Weekly goal', 'Missed weeks', 'Play time', 'Weather'];
  const draw = () => {
    const cap = Math.ceil((+g.minutes || 150) / Math.max(2, +g.days || 3));
    const body = [
      `<p>Poortwachter reads your activities from Garmin with your own <b>personal API key</b>. Make one in Garmin Connect on the web: <a href="https://connect.garmin.com/app/settings/personalApiToken" target="_blank" rel="noopener">Settings → Personal API key</a>, then paste it here. Only the start time, type, minutes, distance and intensity minutes of each activity are kept, on this computer.</p>
       <label for="fs-key">Personal API key</label><input type="password" id="fs-key" autocomplete="off" placeholder="${keySet ? '•••••••• (saved; leave empty to keep)' : 'Paste your key'}">`,
      `<label class="inline"><input type="checkbox" id="fs-on" ${g.on ? 'checked' : ''}> A weekly activity goal</label>
       <label for="fs-min">Minutes a week (Monday to Sunday)</label><input type="number" id="fs-min" min="10" max="2000" step="10" value="${g.minutes}" style="max-width:120px">
       <label for="fs-days">Workout days a week</label><input type="number" id="fs-days" min="2" max="7" value="${g.days}" style="max-width:120px">
       <p class="hint" id="fs-cap">${capText(g.minutes, g.days, g.long_cap)}</p>
       <label for="fs-long">Long day: one day a week counts up to (0 = no long day)</label><input type="number" id="fs-long" min="0" max="600" step="5" value="${g.long_cap || 0}" style="max-width:120px">
       <p class="hint">The long day is your longest workout of the week by itself; in Beweging you can pick another day or none. Minutes that don't count toward the goal (past a day's cap, or once the goal is reached) are the ones that earn play time.</p>
       <label for="fs-metric">What counts</label><select id="fs-metric"><option value="activities" ${g.metric !== 'intensity' ? 'selected' : ''}>Minutes of recorded activities</option><option value="intensity" ${g.metric === 'intensity' ? 'selected' : ''}>Garmin's intensity minutes (vigorous counts double)</option></select>`,
      `<label class="inline"><input type="checkbox" id="fs-lock" ${g.lock ? 'checked' : ''}> A missed week locks Steam</label>
       <p>If a week ends under <b>${g.minutes} minutes</b>, it starts over: Steam stays locked, <b>whatever your study</b>, until you've done <b>${g.minutes} minutes over at least ${g.days} days</b> (at most ${cap} count a day${g.long_cap > cap ? `, one long day up to ${Math.min(g.long_cap, g.minutes - (g.days - 2) * cap - 1)}` : ''}). Those minutes don't count toward the new week.</p>
       <p>Your study keeps carrying over as usual, and the next day also gets <b>2 extra study tasks of 15 minutes</b>.</p>
       <p class="muted">A broken watch or a failed sync? The emergency key (<code>sudo poortwachter noodsleutel</code>) opens everything for the day.</p>`,
      `<label class="inline"><input type="checkbox" id="fs-r-on" ${r.on ? 'checked' : ''}> Activity earns play time for your reserve</label>
       <label for="fs-ratio">Play minutes per activity minute</label><input type="number" id="fs-ratio" min="0" max="2" step="0.1" value="${r.ratio}" style="max-width:120px">
       <label for="fs-rcap">At most this many play minutes a day</label><input type="number" id="fs-rcap" min="0" max="240" step="5" value="${r.cap}" style="max-width:120px">
       <p class="hint">Only minutes that don't count toward your weekly goal earn play: past a day's cap (${cap}, or the long day's), or once the goal is reached. It goes into your reserve (up to 6 hours), offered whenever an hour of play opens.</p>`,
      `<p>Each day you get a reminder with the minutes a day still needed (keeping one rest day) and a suggestion for what to do, from the weather and the surf at your spot.</p>
       <label for="fs-place">Spot</label><input type="text" id="fs-place" value="${esc(w.place)}" style="max-width:220px">
       <div class="row"><input type="number" id="fs-lat" step="0.0001" value="${w.lat}" style="max-width:130px" aria-label="Latitude"><input type="number" id="fs-lon" step="0.0001" value="${w.lon}" style="max-width:130px" aria-label="Longitude"></div>
       <p class="hint">What weather suits each sport (wind directions, swell, water temperature…) is under Beweging → Weather.</p>
       <p><b>The goal starts next Monday</b> (${esc(fmtDate(S.settings.fitness_goal.from))}); until then the reminder shows it as a practice week.</p>`,
    ][step];
    openPanel(`<p class="muted" style="margin:0">Fitness plan · step ${step + 1} of ${steps.length}: ${steps[step]}</p>
      <h1 id="panel-title">${['Connect your watch', 'Your weekly goal', 'When a week is missed', 'Play time for activity', 'Weather and reminders'][step]}</h1>
      <div class="card">${body}</div>
      <div class="row">${step ? '<button class="ghost" id="fs-back">Back</button>' : ''}<button id="fs-next">${step === steps.length - 1 ? 'Save my plan' : 'Next'}</button></div>`);
    const keep = () => {
      if ($('#fs-on')) Object.assign(g, { on: $('#fs-on').checked, minutes: +$('#fs-min').value || 150, days: Math.min(7, Math.max(2, +$('#fs-days').value || 3)), metric: $('#fs-metric').value, long_cap: Math.max(0, +$('#fs-long').value || 0) });
      if ($('#fs-lock')) g.lock = $('#fs-lock').checked;
      if ($('#fs-r-on')) Object.assign(r, { on: $('#fs-r-on').checked, ratio: +$('#fs-ratio').value || 0, cap: +$('#fs-rcap').value || 0 });
      if ($('#fs-place')) Object.assign(w, { place: $('#fs-place').value, lat: +$('#fs-lat').value, lon: +$('#fs-lon').value });
    };
    if ($('#fs-days')) $('#fs-min').oninput = $('#fs-days').oninput = $('#fs-long').oninput = () => { $('#fs-cap').innerHTML = capText(+$('#fs-min').value || 150, +$('#fs-days').value || 3, +$('#fs-long').value || 0); };
    if ($('#fs-back')) $('#fs-back').onclick = () => { keep(); step -= 1; draw(); };
    $('#fs-next').onclick = (e) => guard(async () => {
      if (step === 0 && $('#fs-key').value.trim()) {
        await post('/api/settings', { garmin_api_key: $('#fs-key').value.trim() });
        try { const t = await post('/api/garmin/test'); toast(`Connected: ${t.week.total} activity minutes this week.`); } catch (err) { toast(err.message, true); return; }
      } else if (step === 0 && !keySet) { toast('Paste your Garmin key first (or close this and come back later).', true); return; }
      keep();
      if (step < steps.length - 1) { step += 1; draw(); return; }
      await post('/api/settings', { fitness_goal: g, fitness_rewards: r, weather: { ...w, prefs: w.prefs }, fitness_setup_dismissed: true });
      toast('Saved. The goal starts next Monday, rewards tomorrow.'); closePanel(true); if (S.view === 'beweging') viewBeweging(); else if (S.view === 'settings') viewSettings(); else viewToday();
    }, e.target);
  };
  draw();
}

function prefCard(p, i, n) {
  const num = (k, label, step = 1) => `<label>${label}<input type="number" step="${step}" data-pi="${i}" data-pk="${k}" value="${p[k] ?? ''}"></label>`;
  const dirs = ['N', 'NO', 'O', 'ZO', 'Z', 'ZW', 'W', 'NW'];
  return `<fieldset class="pref"><legend>${i + 1}. <input type="text" data-pi="${i}" data-pk="name" value="${esc(p.name || '')}" placeholder="Activity" aria-label="Activity name"></legend>
    <div class="pref-grid">
      <label>Garmin type<input type="text" data-pi="${i}" data-pk="type" value="${esc(p.type || '')}" placeholder="surfing"></label>
      <label class="inline"><input type="checkbox" data-pi="${i}" data-pk="indoor" ${p.indoor ? 'checked' : ''}> Indoor (any weather)</label>
      ${num('min_temp', 'Air °C min', 0.5)}${num('max_temp', 'Air °C max', 0.5)}${num('max_rain', 'Rain max mm/h', 0.1)}
      ${num('max_wind', 'Wind max km/h')}${num('calm', 'Calm ≤ km/h (any direction)')}
      <div class="dirs"><span>Good wind from</span>${dirs.map((d) => `<label class="inline"><input type="checkbox" data-pi="${i}" data-pk="wind_from" value="${d}" ${(p.wind_from || []).includes(d) ? 'checked' : ''}>${d}</label>`).join('')}</div>
      ${num('min_wave', 'Waves min m', 0.1)}${num('max_wave', 'Waves max m', 0.1)}${num('min_swell', 'Swell min m', 0.1)}${num('min_period', 'Period min s')}${num('min_water', 'Water °C min', 0.5)}
    </div>
    <div class="row">${i ? `<button class="ghost small" type="button" data-pmove="${i}">↑ Up</button>` : ''}<button class="ghost small danger" type="button" data-pdel="${i}">Remove</button></div>
  </fieldset>`;
}

function playLen(sec) { return (sec || 3600) >= 7200 ? `${Math.round((sec || 3600) / 3600)} hours` : '1 hour'; }

// -- the reserve of play time (earned by doing more than asked; offered when an hour opens)
// Vacation mode: a banner on Today, on vacation days and the day before one starts.
function vacationBanner(V) {
  if (!V) return '';
  const cur = V.vacations.find((v) => v.status === 'now');
  if (cur) {
    return `<div class="card vacation"><h2 style="margin:0 0 4px">🌴 Vakantie <small class="muted" style="font-weight:500">until ${esc(fmtDate(cur.end))}</small></h2>
      <p style="margin:0">Nothing is required, and nothing carries over. Logged in anyway? Today's study still opens Steam as usual, but only the reserve from before the vacation (${fmtMin(V.reserve)}) can be added to play.</p>
      <p class="muted" style="margin:6px 0 0">Vacation bank: <b>${fmtMin(V.held)}</b>, released when the vacation is over. Extra study counts <b>1.5×</b> with no daily limits; every activity minute pays play time.</p></div>`;
  }
  const next = V.vacations.find((v) => v.status === 'ahead' && v.start === S.state.tomorrow.day);
  return next ? `<div class="card vacation"><p style="margin:0">🌴 Your vacation starts tomorrow and runs until ${esc(fmtDate(next.end))}. Fijne vakantie!</p></div>` : '';
}

function reserveCard(P) {
  const V = S.state.vacation || {};
  const on = S.state.playtime_on || P.phase || S.state.reserve || V.held;
  if (!on) return '';
  return `<details class="card reserve"><summary><b>⏳ Reserve: ${fmtMin(S.state.reserve || 0)}</b>${V.held ? ` <span class="chip">🌴 + ${fmtMin(V.held)} in the vacation bank</span>` : ''} <span class="muted">of 6 h · extra play time you've earned${P.phase === 'play' && P.asked && P.reserve >= P.extend_cost ? ` · <a href="#" id="extend-more">add some to this hour${P.extend_cost > 1 ? ' (costs double now)' : ''}</a>` : ''}</span></summary>
    <div id="reserve-detail"><p class="hint">Loading…</p></div></details>`;
}

async function wireReserve() {
  $$('[data-extend]').forEach((b) => { b.onclick = (e) => guard(async () => { await post('/api/play/extend', { minutes: +b.dataset.extend }); toast(`+${b.dataset.extend} min added to this session.`); viewToday(); }, e.target); });
  if ($('#extend-no')) $('#extend-no').onclick = (e) => guard(async () => { await post('/api/play/skip_reserve'); viewToday(); }, e.target);
  if ($('#extend-more')) $('#extend-more').onclick = (e) => guard(async () => {
    e.preventDefault();
    const P = S.state.lock.play || {}; const k = P.extend_cost || 1;
    const m = Math.floor(+prompt(k > 1 ? `Play has started, so each minute you add costs ${k} from the reserve (you have ${S.state.reserve}). Add how many minutes of play?` : `Add how many minutes? (you have ${S.state.reserve})`, '15'));
    if (m > 0) { await post('/api/play/extend', { minutes: m }); toast(`+${m} min added${k > 1 ? ` (${m * k} from the reserve)` : ''}.`); viewToday(); }
  });
  if ($('#bank-on')) $('#bank-on').onclick = (e) => guard(async () => { await post('/api/play/bank', { on: true }); toast('This round goes into your reserve.'); viewToday(); }, e.target);
  if ($('#bank-off')) $('#bank-off').onclick = (e) => guard(async () => { await post('/api/play/bank', { on: false }); viewToday(); }, e.target);
  const box = $('#reserve-detail');
  if (!box) return;
  const R = await api('/api/reserve');
  const t = R.today; const L = R.limits;
  const row = (label, got, max, how) => `<tr><td>${label}</td><td>${got ? `<b>+${got}</b>` : '–'} / ${max} min</td><td class="muted">${how}</td></tr>`;
  box.innerHTML = `<table class="oef-table"><tbody>
      ${row('Boekenwurm: 90 cards', t.bw_cards, L.bw_cards, 'three sets of 30 in a day')}
      ${row('Boekenwurm: extra pages', t.bw_pages, L.bw_pages, '5 min a page beyond what today asks')}
      ${row('Anki: finished decks', t.anki_deck, L.anki_deck, '15 min a deck with nothing left to review, 2 a day')}
      ${row('Bonus tasks', t.bonus_task, L.bonus_task, 'half their time, after the day\'s study')}
      ${row('Garmin activity', t.activity, '–', 'set in Beweging → fitness plan')}
      <tr><td>Banked round</td><td>${t.banked ? '<b>+90</b>' : '–'} / 90 min</td><td class="muted">once a day, in play-time mode</td></tr>
    </tbody></table>
    ${R.vacation ? '<p class="hint"><b>🌴 Vacation day:</b> today\'s earnings go to the vacation bank at 1.5× for study, with no daily limits (the limits above don\'t apply).</p>' : ''}
    ${R.held ? `<p class="hint">Vacation bank: <b>${fmtMin(R.held)}</b>. It moves into the reserve when the vacation is over, as far as the 6 hours allow; the rest follows as soon as there's room.</p>` : ''}
    <p class="hint">Up to 6 hours. When an hour opens you can add reserve time minute for minute; once you've started playing, adding costs double. You play the earned time itself first (1 hour; 2 for the first on a Saturday or Sunday); added time you don't play comes back at 02:00, all of it if you played less than that, otherwise minus 5 %. A missed weekly activity goal empties the reserve.</p>
    ${R.ledger.length ? `<details><summary>History</summary><table class="oef-table"><tbody>${R.ledger.map((l) => `<tr><td><small>${esc(l.day)}</small></td><td>${l.minutes > 0 ? '+' : ''}${l.minutes} min</td><td>${l.held && l.minutes > 0 ? '🌴 ' : ''}${esc(l.label)}${['anki_deck', 'use', 'refund'].includes(l.kind) && l.note ? ` <span class="muted">${esc(l.note.replace(/^\d{4}-\d\d-\d\d#\d+ · /, ''))}</span>` : ''}</td></tr>`).join('')}</tbody></table></details>` : ''}`;
}

// -- play-time mode: today's extra rounds (90+ minutes each, today only, editable while they wait)
function roundSection(r, tasks, editable) {
  const total = tasks.reduce((n, t) => n + t.est_min, 0);
  const done = tasks.filter((t) => t.status === 'done').length;
  return `<div class="section-title"><h2>Play round ${r}</h2><span class="muted">${done}/${tasks.length} done · ${fmtMin(total)} · ${editable ? 'earns the next hour of play' : 'done'}</span></div>
    <div class="tasks">${tasks.map((t) => `<div class="roundtask">${taskCard(t)}${editable && t.status !== 'done' ? `<div class="row small-actions">
      <select data-swap-for="${t.id}" aria-label="Swap for"><option value="">Swap for…</option></select>
      <button class="ghost small" data-round-remove="${t.id}" title="Only while the round keeps 90 minutes">Remove</button></div>` : ''}</div>`).join('')}</div>
    ${editable && (S.state.lock.play.can_bank || S.state.lock.play.banking) ? `<div class="card ${S.state.lock.play.banking ? 'ok-card' : ''}" style="margin-top:10px">
      ${S.state.lock.play.banking ? `<p style="margin:0 0 6px"><b>🏦 Banking this round.</b> When it's done, <b>${S.state.lock.play.bank_minutes} minutes</b> go into your reserve and Steam stays closed; a fresh round then opens it.</p><button class="ghost small" id="bank-off">Use this round to open Steam instead</button>`
        : `<p style="margin:0 0 6px"><b>Bank this round instead?</b> Do it now for <b>+${S.state.lock.play.bank_minutes} minutes</b> in your reserve (for a later session); Steam stays closed and a fresh round opens it. Once a day.</p><button class="ghost small" id="bank-on">🏦 Bank this round</button>`}</div>` : ''}
    ${editable ? `<div class="card" style="margin-top:10px"><div class="row">
      <select id="round-act" style="max-width:360px" aria-label="Activity"></select>
      <button class="ghost" id="round-add">+ Add to this round</button></div>
      <p class="hint">This round is for today only and doesn't carry over. Change it as you like, as long as it keeps at least 90 minutes. Boekenwurm reading counts only what you read after the round appeared (one per round); Anki and Boekenwurm cards and diary count your whole day, so they can't be part of a round.</p></div>` : ''}`;
}

async function wireRound() {
  const opts = await api('/api/play/choices');
  const html = opts.map((a) => `<option value="${a.id}">${esc(a.name)} (~${fmtMin(a.est_min)})</option>`).join('');
  $('#round-act').innerHTML = html;
  $$('[data-swap-for]').forEach((sel) => {
    sel.insertAdjacentHTML('beforeend', html);
    sel.onchange = () => guard(async () => {
      if (!sel.value) return;
      await post(`/api/play/tasks/${sel.dataset.swapFor}/swap`, { activity_id: +sel.value });
      viewToday();
    }).finally(() => { sel.value = ''; });
  });
  $$('[data-round-remove]').forEach((b) => { b.onclick = (e) => guard(async () => { await post(`/api/play/tasks/${b.dataset.roundRemove}/remove`); viewToday(); }, e.target); });
  $('#round-add').onclick = (e) => guard(async () => { await post('/api/play/add', { activity_id: +$('#round-act').value }); viewToday(); }, e.target);
}

// ------------------------------------------------------------------ task panel

let panelCleanup = null;

function openPanel(html, { wide = false } = {}) {
  closePanel(true);
  $('#panel').innerHTML = html;
  $('.panel').classList.toggle('wide', wide);
  $('#panel-wrap').hidden = false;
  $('.panel').scrollTop = 0;
}
function closePanel(silent) {
  if (panelCleanup) { const c = panelCleanup; panelCleanup = null; c(); }
  $('#panel-wrap').hidden = true;
  $('#panel').innerHTML = '';
  if (!silent && (S.view === 'today')) viewToday();
}
$('#panel-close').onclick = () => closePanel();
$('#panel-wrap').addEventListener('click', (e) => { if (e.target.id === 'panel-wrap') closePanel(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#panel-wrap').hidden) closePanel(); });

function panelHead(t) {
  return `<p class="muted" style="margin:0">${CAT_ICON[t.category] || ''} ${esc(CAT_LABEL[t.category])} · ~${fmtMin(t.est_min)}</p>
    <h1 id="panel-title">${esc(t.name)}</h1>
    ${t.description ? `<p>${esc(t.description)}</p>` : ''}`;
}

async function openTask(id) {
  let t = await api(`/api/tasks/${id}`);
  const act = S.activities.find((a) => a.id === t.activity_id);
  if (act) t.description = act.description;
  if (t.kind === 'mystery') {
    openPanel(`<div style="text-align:center;padding-top:40px">
      <div class="celebrate">❓</div><h1 id="panel-title">Mystery task</h1>
      <p class="muted">About ${fmtMin(t.est_min)}. Once you reveal it, it's yours. No swapping.</p>
      <button class="big warm" id="reveal">Reveal &amp; start</button></div>`);
    $('#reveal').onclick = (e) => guard(async () => { await post(`/api/tasks/${id}/reveal`); await loadState(); openTask(id); }, e.target);
    return;
  }
  if (t.status === 'done' && t.kind === 'textbook' && t.day === S.state?.today?.day && (t.params?.homework || await hasBank())) return panelOefenen(t);
  if (t.status === 'done') return openDone(t);
  const fn = { anki: panelCheck, bw_reading: panelCheck, bw_cards: panelCheck, bw_diary: panelCheck, garmin: panelCheck, timer: panelTimer, note: panelNote, recording: panelRecording, textbook: panelTextbook, honor: panelHonor }[t.kind];
  if (fn) fn(t);
}

function openDone(t) {
  const ev = t.evidence || {};
  let body = '';
  if (ev.note) body += `<h3>Your note</h3><div class="card" style="white-space:pre-wrap">${esc(ev.note)}</div>`;
  if (ev.checked) body += `<p class="ok">✓ ${esc(ev.checked)}</p>`;
  if (ev.recording) body += `<h3>Your recording</h3><p class="muted">${esc(ev.prompt || '')}</p><audio controls src="/files/recording/${esc(ev.recording)}" style="width:100%"></audio>`;
  if (ev.score) body += `<p class="ok">✓ ${esc(ev.label)}: ${ev.score.correct}/${ev.score.total} correct</p><p><a href="#history">See the full feedback in History</a></p>`;
  if (ev.screenshot) body += `<h3>Your screenshot</h3><img src="/files/proof/${esc(ev.screenshot)}" alt="Your screenshot" style="max-width:100%;border-radius:8px">`;
  if (ev.link) body += `<p>Lesson: <a href="${esc(ev.link)}" target="_blank" rel="noopener">${esc(ev.link)}</a></p>`;
  openPanel(`${panelHead(t)}<p class="ok" style="font-size:1.1rem">✓ Done${t.completed_at ? ' at ' + new Date(t.completed_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}</p>${body}`);
}

// -- automatic checks (Anki, Boekenwurm)
function panelCheck(t) {
  const p = t.params;
  const how = {
    anki: `Open Anki and do your reviews${p.deck ? ` in <b>${esc(p.deck)}</b>` : ''}. Target: <b>${p.reviews}</b> reviews since 02:00${p.clear_due ? ', and no due cards left' : ''}. You don't need to close Anki first.`,
    bw_reading: p.metric
      ? `Read in Boekenwurm. Target: <b>${p.target} ${esc(p.metric)}</b> today. Finish or leave the reading session so it syncs, then press Check.`
      : `Read in Boekenwurm${p.at_level !== false ? ' <b>at or above your level</b>' : ''}: <b>${[p.pages ? p.pages + ' pages' : '', p.minutes ? p.minutes + ' minutes of active reading' : ''].filter(Boolean).join('</b> or <b>')}</b>, whichever comes first${t.round ? ', <b>on top of what you had read when this play round started</b>' : ''}. Stuck on a hard page? The minutes still count. Finish or leave the session so it syncs.`,
    bw_cards: `Review your Boekenwurm flashcards. Target: <b>${p.cards}</b> cards today.`,
    garmin: `Record ${[p.minutes ? `<b>${p.minutes} minutes</b>` : '', p.km ? `<b>${p.km} km</b>` : ''].filter(Boolean).join(' or ')} of <b>${esc((p.activity_type || 'any activity').replace(/_/g, ' '))}</b>${p.single ? ' in one activity' : ' today (activities add up)'}${t.round ? ', <b>recorded after this play round started</b>' : ''} on your Garmin watch, then sync it with the Garmin Connect app.`,
    bw_diary: 'Write a diary entry in Boekenwurm (your phone is fine). Poortwachter only learns that you wrote, never what. Or do a Poortwachter diary task instead if you want grammar hints here.',
  }[t.kind];
  openPanel(`${panelHead(t)}
    <div class="card"><p>${how}</p>
      <div id="check-msg" class="muted">${esc((t.progress || {}).message || 'Not checked yet.')}</div>
      <div class="row" style="margin-top:12px"><button id="check" class="big">Check now</button>
      ${t.kind.startsWith('bw') ? '<a class="btn ghost" href="#settings" onclick="closePanel(true)">Boekenwurm settings</a>' : ''}${t.kind === 'garmin' ? '<a class="btn ghost" href="#beweging" onclick="closePanel(true)">Beweging</a>' : ''}</div>
      <p class="hint">Poortwachter also checks every few minutes in the background, so Steam opens on its own once you hit the target.</p>
    </div>`);
  const run = async (btn) => guard(async () => {
    const r = await post(`/api/tasks/${t.id}/check`);
    $('#check-msg').innerHTML = `<span class="${r.ok ? 'ok' : ''}">${r.ok ? '✓ ' : ''}${esc(r.message)}</span>`;
    if (r.ok) { toast('Klaar! Task done.'); await loadState(); setTimeout(() => closePanel(), 900); }
  }, btn);
  $('#check').onclick = (e) => run(e.target);
  run();
  const iv = setInterval(() => run(), 60000);
  panelCleanup = () => clearInterval(iv);
}

// -- timer
// A watch timer (sitewatch.py): counts by itself while a lesson video plays in the browser.
const WATCH_STATE = {
  playing: ['▶', 'Counting: a lesson is playing'],
  paused: ['⏸', 'The course is open, but no video is playing'],
  elsewhere: ['🔇', 'Something else is playing, not the course'],
  closed: ['○', 'Open a lesson and press play'],
  waiting: ['…', 'Looking (every 15 seconds)'],
  unavailable: ['⚠', 'Poortwachter can\'t see what your browser plays'],
};
function panelWatch(t) {
  const p = t.params;
  const need = p.minutes * 60;
  let iv = null;
  openPanel(`${panelHead(t)}
    <p><a class="btn" href="${esc(p.url)}" target="_blank" rel="noopener">Open ${esc(p.site)} ↗</a></p>
    <div class="card">
      <div class="clock" id="clock">${fmtClock(need)}</div>
      <div class="bar"><span id="tbar" style="width:0%"></span></div>
      <p id="wstate" class="watchstate" style="text-align:center"></p>
      <p class="hint" style="text-align:center">No start button: the timer counts by itself while a lesson video plays in your browser, and stops when you pause. This panel doesn't need to stay open.</p>
    </div>
    <div class="card" id="notebox" hidden>
      <label for="note">${esc(p.note_prompt)}</label>
      <textarea id="note" lang="nl" spellcheck="true" placeholder="Schrijf in het Nederlands…"></textarea>
      <div class="wordcount" id="wc">0 / ${p.note_words} woorden</div>${grammarBox('#note')}
      <button class="big warm" id="finish" style="margin-top:10px">Finish task</button>
    </div>
    <details class="card"><summary>Not counting while a video plays?</summary>
      <p class="muted">Poortwachter asks your desktop which browser tab is playing media (the same signal your media keys use) and checks that it's the course. Play the video in the browser window where the lesson is the open tab. If your browser doesn't announce what it plays, use the ordinary timer for today: it counts while this panel is open.</p>
      <button class="ghost small" id="manual">Use the ordinary timer today</button></details>`);
  const draw = (r) => {
    const secs = Math.min(r.seconds, need);
    $('#clock').textContent = fmtClock(Math.max(need - r.seconds, 0));
    $('#tbar').style.width = (secs / need * 100) + '%';
    const [icon, text] = WATCH_STATE[r.state] || WATCH_STATE.waiting;
    $('#wstate').innerHTML = `<b>${icon} ${esc(text)}</b>${r.title && r.state === 'playing' ? `<br><span class="muted">${esc(r.title)}</span>` : ''}${r.why ? `<br><span class="muted">${esc(r.why)}</span>` : ''}`;
    $('#wstate').dataset.state = r.state;
    if (r.seconds >= need) $('#notebox').hidden = false;
  };
  const poll = async () => { try { draw(await api(`/api/tasks/${t.id}/watch`)); } catch (e) { /* the next poll tries again */ } };
  poll(); iv = setInterval(poll, 5000);
  $('#note').oninput = (e) => { $('#wc').textContent = `${wordCount(e.target.value)} / ${p.note_words} woorden`; };
  wireGrammar();
  $('#finish').onclick = (e) => guard(async () => {
    await post(`/api/tasks/${t.id}/finish_timer`, { note: $('#note').value });
    toast('Goed gedaan!'); await loadState(); closePanel();
  }, e.target);
  $('#manual').onclick = (e) => guard(async () => {
    if (!confirm('Use the ordinary timer for today\'s task? It counts while Poortwachter\'s panel is open, like the other timers.')) return;
    await post(`/api/tasks/${t.id}/watch_manual`);
    clearInterval(iv); await loadState();
    const fresh = S.state.today.tasks.find((x) => x.id === t.id) || t;
    panelTimer(fresh);
  }, e.target);
  panelCleanup = () => clearInterval(iv);
}

function panelTimer(t) {
  if (t.params.watch && !(t.progress || {}).manual) return panelWatch(t);
  const p = t.params;
  const need = p.minutes * 60;
  let secs = (t.progress || {}).seconds || 0;
  let running = false; let lastTick = 0; let beatIv = null; let tickIv = null;
  const shotMode = ['optional', 'required'].includes(p.screenshot) ? p.screenshot : 'off';
  let shot = (t.progress || {}).screenshot || '';
  const site = p.url ? `<p><a class="btn" href="${esc(p.url)}" target="_blank" rel="noopener">Open ${esc(p.site || p.url.replace(/^https?:\/\//, ''))} ↗</a> <span class="muted">The timer keeps running while you work there, as long as this panel stays open.</span></p>` : '';
  const vids = Array.isArray(p.videos) ? p.videos : [];
  const pick = vids.length ? Math.floor(Date.parse(t.day + 'T12:00') / 86400000) % vids.length : -1;
  const videos = vids.length ? `<div class="card"><h3 style="margin-top:0">Follow along</h3>
    <ul class="vids">${vids.map((v, i) => `<li class="${i === pick ? 'pick' : ''}"><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a>${v.channel ? ` <span class="muted">· ${esc(v.channel)}</span>` : ''}${v.minutes ? ` <span class="chip">${v.minutes} min</span>` : ''}${i === pick ? ' <span class="chip bonus">today\'s pick</span>' : ''}${v.for ? `<div class="hint" style="margin:2px 0 0">${esc(v.for)}</div>` : ''}</li>`).join('')}</ul>
    <p class="hint">Free on YouTube; it opens in your browser. Start the timer here first: it keeps running while this panel stays open. Go gently, and stop if something hurts.</p></div>` : '';
  const hw = p.homework && S.state && S.state.homework ? S.state.homework.homework.find((h) => h.id === p.homework) : null;
  const hwBox = p.homework ? `<div class="card"><h3 style="margin-top:0">Today: ${p.share} item${p.share === 1 ? '' : 's'} <span class="muted" style="font-weight:500">+ ${p.minutes} minutes on the timer</span></h3>
      <div class="hw-list" data-only="${p.homework}">${hw ? hwItem(hw, { compact: true }) : '<p class="muted">This homework is closed or finished.</p>'}</div>
      <p class="hint">Tick each exercise as you finish it. Doing more than today's share means less on the coming days.</p></div>` : '';
  openPanel(`${panelHead(t)}${site}${videos}${hwBox}
    <div class="card">
      <div class="clock" id="clock">${fmtClock(Math.max(need - secs, 0))}</div>
      <div class="bar"><span id="tbar" style="width:${Math.min(100, secs / need * 100)}%"></span></div>
      <p class="hint" style="text-align:center">Counts down while this panel is open. Other windows and tabs are fine, but closing the panel pauses it.</p>
      <div class="row" style="justify-content:center"><button class="big" id="go">▶ Start</button></div>
    </div>
    <div class="card" id="notebox" ${secs >= need ? '' : 'hidden'}>
      ${p.note_words ? `<label for="note">${esc(p.note_prompt || `Write ${p.note_words} words in Dutch`)}</label>
        <textarea id="note" lang="nl" spellcheck="true" placeholder="Schrijf in het Nederlands…"></textarea>
        <div class="wordcount" id="wc">0 / ${p.note_words} woorden</div>${grammarBox('#note')}` : '<p>Time\'s up. Nice work!</p>'}
      <button class="big warm" id="finish" style="margin-top:10px">Finish task</button>
    </div>
    ${shotMode !== 'off' ? `<div class="card">
      <h3>Screenshot of your results ${shotMode === 'required' ? '<span class="chip">required</span>' : '<span class="chip">optional</span>'}</h3>
      <p class="hint">Take a screenshot of your results or progress page (Print Screen), then paste it here with Ctrl+V, or choose the file.</p>
      <div class="row"><input type="file" id="shot-file" accept="image/png,image/jpeg,image/webp,image/gif"></div>
      <div id="shot-view" style="margin-top:8px"></div>
    </div>` : ''}`);
  const drawShot = () => {
    if (!$('#shot-view')) return;
    $('#shot-view').innerHTML = shot ? `<p class="ok">✓ Screenshot saved</p><img src="/files/proof/${esc(shot)}" alt="Your screenshot" style="max-width:100%;border-radius:8px;border:1px solid var(--line, #ddd)">` : (shotMode === 'required' ? '<p class="muted">No screenshot yet: you can finish once it is added.</p>' : '');
  };
  const sendShot = async (blob) => {
    if (!blob) return;
    try {
      const r = await api(`/api/tasks/${t.id}/screenshot`, { method: 'POST', raw: blob, headers: { 'Content-Type': blob.type || 'application/octet-stream' } });
      shot = r.screenshot; drawShot(); toast('Screenshot saved.');
    } catch (e) { toast(e.message, true); }
  };
  const onPaste = (e) => {
    const item = [...((e.clipboardData && e.clipboardData.items) || [])].find((i) => i.type.startsWith('image/'));
    if (item) { e.preventDefault(); sendShot(item.getAsFile()); }
  };
  if (shotMode !== 'off') {
    drawShot();
    $('#shot-file').onchange = (e) => sendShot(e.target.files[0]);
    document.addEventListener('paste', onPaste);
  }
  const draw = () => {
    $('#clock').textContent = fmtClock(Math.max(need - secs, 0));
    $('#tbar').style.width = Math.min(100, (secs / need) * 100) + '%';
    if (secs >= need) $('#notebox').hidden = false;
  };
  const beat = async (run) => {
    try { const r = await post(`/api/tasks/${t.id}/beat`, { running: run }); secs = r.seconds; draw(); }
    catch (e) { toast(e.message, true); }
  };
  const start = async () => {
    running = true; $('#go').textContent = '⏸ Pause';
    await beat(true); lastTick = Date.now();
    beatIv = setInterval(() => beat(true), 10000);
    tickIv = setInterval(() => { const n = Date.now(); secs += (n - lastTick) / 1000; lastTick = n; draw(); }, 250);
  };
  const stop = async () => {
    running = false; $('#go') && ($('#go').textContent = '▶ Resume');
    clearInterval(beatIv); clearInterval(tickIv);
    await beat(false);
  };
  $('#go').onclick = () => (running ? stop() : start());
  if ($('#note')) $('#note').oninput = (e) => { $('#wc').textContent = `${wordCount(e.target.value)} / ${p.note_words} woorden`; };
  wireGrammar();
  $('#finish').onclick = (e) => guard(async () => {
    if (shotMode === 'required' && !shot) throw new Error('Add a screenshot of your results first.');
    if (running) await stop();
    await post(`/api/tasks/${t.id}/finish_timer`, { note: $('#note') ? $('#note').value : '' });
    toast('Goed gedaan!'); await loadState(); closePanel();
  }, e.target);
  panelCleanup = () => {
    document.removeEventListener('paste', onPaste);
    if (running) { clearInterval(beatIv); clearInterval(tickIv); post(`/api/tasks/${t.id}/beat`, { running: false }).catch(() => {}); }
  };
  window.onbeforeunload = () => (running ? true : undefined);
}

// -- grammar hints (LanguageTool), for any writing box
function grammarBox(textareaSel) {
  return `<div class="row" style="margin-top:8px"><button type="button" class="small ghost" data-grammar="${textareaSel}">🔍 Check grammar</button>
    <span class="hint">Free hints from LanguageTool (your text is sent to it to be checked).</span></div><div class="grammar" id="grammar-out"></div>`;
}
function wireGrammar() {
  $$('[data-grammar]').forEach((b) => (b.onclick = () => guard(async () => {
    const ta = $(b.dataset.grammar);
    const out = $('#grammar-out');
    out.innerHTML = '<p class="muted">Checking…</p>';
    let r;
    try { r = await post('/api/grammar', { text: ta.value }); } catch (e) { out.innerHTML = ''; throw e; }
    if (!r.count) { out.innerHTML = '<p class="ok">✓ LanguageTool found nothing to fix. Goed zo!</p>'; return; }
    out.innerHTML = `<p><b>${r.count} hint${r.count === 1 ? '' : 's'}</b> (click a suggestion to use it)</p>` + r.matches.map((m, i) => `
      <div class="ghint"><div><span class="gbad" lang="nl">${esc(m.text)}</span> <small class="muted">${esc(m.category)}</small></div>
      <div>${esc(m.message)}</div>
      ${m.replacements.length ? `<div class="row">${m.replacements.map((x) => `<button type="button" class="small" data-fix="${i}" data-val="${esc(x)}" lang="nl">${esc(x)}</button>`).join('')}</div>` : ''}</div>`).join('');
    $$('[data-fix]', out).forEach((fb) => (fb.onclick = () => {
      const m = r.matches[+fb.dataset.fix];
      if (ta.value.substr(m.offset, m.length) !== m.text) { toast('The text changed since the check: check again.', true); return; }
      ta.value = ta.value.slice(0, m.offset) + fb.dataset.val + ta.value.slice(m.offset + m.length);
      ta.dispatchEvent(new Event('input'));
      out.innerHTML = '<p class="muted">Fixed. Check again for more.</p>';
    }));
  }, b)));
}

// -- writing
async function panelNote(t) {
  const p = t.params;
  const key = `pw-draft-${t.id}`;
  const pr = p.prompt ? { prompt: p.prompt, translation: '', fixed: true } : await api(`/api/tasks/${t.id}/prompt`);
  openPanel(`${panelHead(t)}
    <div class="prompt" lang="nl" id="prompt">${esc(pr.prompt || 'Schrijf in het Nederlands.')}</div>
    <p class="muted" id="prompt-en" style="margin-top:-8px">${esc(pr.translation || '')}</p>
    ${pr.fixed ? '' : '<button class="small ghost" id="newprompt">↻ Different prompt</button>'}
    <textarea id="note" lang="nl" spellcheck="true" style="min-height:260px;margin-top:10px" placeholder="Schrijf hier…"></textarea>
    <div class="wordcount" id="wc">0 / ${p.min_words} woorden</div>
    ${grammarBox('#note')}
    <p class="hint">Your draft is saved in this browser as you type. To tick it off, Poortwachter checks the word count and that it's Dutch; the grammar hints are for you.</p>
    <button class="big warm" id="submit">Submit</button>`);
  wireGrammar();
  if ($('#newprompt')) $('#newprompt').onclick = (e) => guard(async () => { const r = await post(`/api/tasks/${t.id}/prompt`); $('#prompt').textContent = r.prompt; $('#prompt-en').textContent = r.translation || ''; }, e.target);
  const ta = $('#note');
  try { ta.value = localStorage.getItem(key) || ''; } catch { /* storage off */ }
  const upd = () => { $('#wc').textContent = `${wordCount(ta.value)} / ${p.min_words} woorden`; try { localStorage.setItem(key, ta.value); } catch { /* */ } };
  ta.oninput = upd; upd(); ta.focus();
  $('#submit').onclick = (e) => guard(async () => {
    await post(`/api/tasks/${t.id}/note`, { text: ta.value });
    try { localStorage.removeItem(key); } catch { /* */ }
    toast('Goed geschreven!'); await loadState(); closePanel();
  }, e.target);
}

// -- honour
function panelHonor(t) {
  const p = t.params;
  openPanel(`${panelHead(t)}
    ${t.source === 'event' ? `<p class="muted">📅 ${t.time ? esc(t.time) + ' · ' : ''}${fmtMin(t.est_min)}${p.place ? ' · ' + esc(p.place) : ''}. Tick it off after the session.</p>` : ''}
    <div class="card">
      ${p.link ? `<label for="link">Lesson link (optional)</label><input type="url" id="link" placeholder="https://www.italki.com/…">` : ''}
      <label for="note">${esc(p.label || 'What did you do?')}</label>
      <textarea id="note" placeholder="Dutch or English is fine here."></textarea>
      <div class="wordcount" id="wc">0 / ${p.note_words || 0} words</div>
      <button class="big warm" id="submit" style="margin-top:10px">Mark as done</button>
      <p class="hint">This one runs on trust. Be honest with yourself.</p>
    </div>`);
  $('#note').oninput = (e) => { $('#wc').textContent = `${wordCount(e.target.value)} / ${p.note_words || 0} words`; };
  $('#submit').onclick = (e) => guard(async () => {
    await post(`/api/tasks/${t.id}/honor`, { note: $('#note').value, link: $('#link') ? $('#link').value : '' });
    toast('Lekker bezig!'); await loadState(); closePanel();
  }, e.target);
}

// -- speaking / recording
/*
 * Recording: the microphone's sound is captured as plain samples and saved as a WAV file, made here in JavaScript.
 * The browser's MediaRecorder isn't used: in the app window (WebKitGTK) it depends on GStreamer encoders that many
 * systems lack, and then it hands over an empty file. WAV needs nothing but the microphone. 16 kHz mono 16-bit:
 * about 2 MB a minute, which is what speech checking (Whisper) uses anyway.
 */
const WAV_RATE = 16000;

function encodeWav(chunks, inRate) {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const ratio = inRate / WAV_RATE;
  const outLen = Math.floor(total / ratio);
  const pcm = new Int16Array(outLen);
  // Average each run of input samples into one output sample (a simple low-pass while downsampling).
  let ci = 0, off = 0, acc = 0, cnt = 0, next = ratio, pos = 0, o = 0;
  while (o < outLen && ci < chunks.length) {
    const c = chunks[ci];
    acc += c[off]; cnt += 1; pos += 1; off += 1;
    if (off >= c.length) { ci += 1; off = 0; }
    if (pos >= next) {
      const v = Math.max(-1, Math.min(1, acc / cnt));
      pcm[o++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      acc = 0; cnt = 0; next += ratio;
    }
  }
  const buf = new ArrayBuffer(44 + o * 2);
  const dv = new DataView(buf);
  const str = (at, x) => { for (let i = 0; i < x.length; i++) dv.setUint8(at + i, x.charCodeAt(i)); };
  str(0, 'RIFF'); dv.setUint32(4, 36 + o * 2, true); str(8, 'WAVE'); str(12, 'fmt ');
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, WAV_RATE, true); dv.setUint32(28, WAV_RATE * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
  str(36, 'data'); dv.setUint32(40, o * 2, true);
  new Int16Array(buf, 44, o).set(pcm.subarray(0, o));
  return new Blob([buf], { type: 'audio/wav' });
}

/** Start recording. onLevel(0..1) is called with the loudness. Returns { stop() → {blob, seconds, peak} , cancel() }. */
async function startRecording(onLevel) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('This window can\'t use the microphone. Open Poortwachter in your browser to record.');
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch { throw new Error('Microphone access was blocked. Allow it to record (and check a microphone is connected).'); }
  const AC = window.AudioContext || window.webkitAudioContext;
  const ac = new AC();
  if (ac.state === 'suspended') await ac.resume();
  const src = ac.createMediaStreamSource(stream);
  const proc = ac.createScriptProcessor(4096, 1, 1);
  const chunks = []; let peak = 0; let samples = 0;
  proc.onaudioprocess = (e) => {
    const d = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(d)); samples += d.length;
    let m = 0; for (let i = 0; i < d.length; i += 4) { const a = Math.abs(d[i]); if (a > m) m = a; }
    if (m > peak) peak = m;
    if (onLevel) onLevel(m);
  };
  src.connect(proc); proc.connect(ac.destination); // the processor only runs when connected; its output is silence
  const end = async () => {
    try { proc.disconnect(); src.disconnect(); } catch { /* */ }
    stream.getTracks().forEach((tr) => tr.stop());
    const rate = ac.sampleRate;
    await ac.close().catch(() => {});
    return rate;
  };
  return {
    async stop() {
      const rate = await end();
      return { blob: encodeWav(chunks, rate), seconds: samples / rate, peak };
    },
    cancel: () => { end(); },
  };
}

const silentMsg = 'No sound reached Poortwachter: the microphone may be muted or the wrong one is selected (check the input device in your sound settings). The level bar should move while you talk.';

async function panelRecording(t) {
  const p = t.params;
  const need = p.min_seconds || 60;
  const { prompt } = await api(`/api/tasks/${t.id}/prompt`);
  openPanel(`${panelHead(t)}
    <div class="prompt" lang="nl" id="prompt">${esc(prompt)}</div>
    ${p.prompt ? '' : '<button class="small ghost" id="newprompt">↻ Different prompt</button>'}
    <div class="card" style="margin-top:14px">
      <div class="clock" id="rclock" style="font-size:3rem">00:00</div>
      <p class="muted" style="text-align:center">Speak for at least <b>${fmtClock(need)}</b> in one recording. Pauses are fine. Keep going!</p>
      <div class="meter"><span id="lvl"></span></div>
      <div class="row" style="justify-content:center">
        <button class="big warm" id="rec">● Record</button>
        <button class="big" id="save" hidden>Save recording</button>
      </div>
      <audio id="play" controls hidden style="width:100%;margin-top:14px"></audio>
      <div id="rmsg" class="hint" style="text-align:center"></div>
    </div>`);
  if ($('#newprompt')) $('#newprompt').onclick = (e) => guard(async () => { const r = await post(`/api/tasks/${t.id}/prompt`); $('#prompt').textContent = r.prompt; }, e.target);

  let rec = null, startAt = 0, clockIv, result = null;
  panelCleanup = () => { clearInterval(clockIv); if (rec) rec.cancel(); };

  $('#rec').onclick = () => guard(async () => {
    if (rec) {
      clearInterval(clockIv);
      const r = rec; rec = null;
      result = await r.stop();
      $('#lvl').style.width = '0%';
      $('#play').src = URL.createObjectURL(result.blob); $('#play').hidden = false;
      $('#rec').textContent = '● Record again';
      if (result.peak < 0.01) { $('#save').hidden = true; $('#rmsg').innerHTML = `<span class="err">${esc(silentMsg)}</span>`; return; }
      $('#save').hidden = false;
      $('#rmsg').textContent = result.seconds < need ? `That's ${Math.round(result.seconds)} s. You need ${need} s. Record again, or save it to keep it anyway.` : 'Listen back if you like, then save.';
      return;
    }
    result = null; $('#save').hidden = true; $('#play').hidden = true; $('#rmsg').textContent = '';
    rec = await startRecording((m) => { $('#lvl').style.width = Math.min(100, m * 140) + '%'; });
    startAt = Date.now();
    $('#rec').innerHTML = '<span class="rec-dot"></span> Stop';
    clockIv = setInterval(() => {
      const sec = (Date.now() - startAt) / 1000;
      $('#rclock').textContent = fmtClock(sec);
      $('#rclock').style.color = sec >= need ? 'var(--good)' : '';
    }, 250);
  });
  $('#save').onclick = (e) => guard(async () => {
    const r = await api(`/api/tasks/${t.id}/recording`, { method: 'POST', raw: result.blob, headers: { 'Content-Type': 'audio/wav', 'X-Seconds': String(result.seconds), 'X-Ext': 'wav' } });
    if (r.ok) { toast(r.message); await loadState(); closePanel(); }
    else { $('#rmsg').innerHTML = `<span class="err">${esc(r.message)}</span>`; }
  }, e.target);
}

// -- textbook (study view)
async function hasBank() {
  try { return ((await api('/api/oefenen')).units || []).length > 0; } catch { return false; }
}
async function panelBlocked(t, reason, options) {
  openPanel(`${panelHead(t)}
    <div class="card"><p class="err"><b>Not possible right now.</b> ${esc(reason)}</p>
      ${/credit|billing/i.test(reason) ? '<p>Add credit or fix the payment method in the Claude Console (platform.claude.com → Billing), then press <b>Test the key</b> in Settings → Claude.</p>' : /key/i.test(reason) ? '<p>Check the key in Settings → Claude.</p>' : ''}
    </div>
    <div class="card"><h2>Do something else today</h2>
      <p class="muted">Swap this task for another one of about the same length. Today's list doesn't get shorter.</p>
      <label for="rep-pick">Choose</label>
      <div class="row"><select id="rep-pick" style="flex:1">${options.map((a) => `<option value="${a.id}">${esc(a.name)} · ~${fmtMin(a.est_min)}</option>`).join('')}</select><button id="rep-go">Swap</button></div>
      <button class="ghost" id="rep-rand" style="margin-top:10px">🎲 Surprise me</button>
    </div>`);
  const swap = (id) => guard(async () => { const n = await post(`/api/tasks/${t.id}/replace`, { activity_id: id }); toast(`Swapped for: ${n.name}`); await loadState(); closePanel(true); openTask(n.id); });
  $('#rep-go').onclick = () => swap(+$('#rep-pick').value);
  $('#rep-rand').onclick = () => swap(null);
}

async function panelTextbook(t) {
  const bl = await api(`/api/tasks/${t.id}/blocked`).catch(() => ({}));
  if (bl.blocked) return panelBlocked(t, bl.blocked, bl.options || []);
  if (t.params?.homework || await hasBank()) return panelOefenen(t);
  const target = await api(`/api/tasks/${t.id}/textbook`);
  if (target.error) {
    openPanel(`${panelHead(t)}<div class="card"><p class="err">${esc(target.error)}</p><a class="btn" href="#textbook" onclick="closePanel(true)">Go to Textbook</a></div>`);
    return;
  }
  await loadBooks();
  const book = S.books.books.find((b) => b.id === target.textbook_id);
  studyView({ book, task: t, target });
}


// -- textbook practice (oefenen): one question at a time, checked against the book's key
const pageSrc = (u, printed) => `/files/textbook/${u.textbook_id}/p/${printed + (u.page_offset || 0)}.png`;
const pagesLabel = (r, label) => (label ? `p. ${label}` : `p. ${r[0]}${r[1] && r[1] !== r[0] ? '–' + r[1] : ''}`);
const readLinks = (u) => u.read.map((r, i) => [r, (u.read_labels || [])[i]]);

async function panelOefenen(t) {
  let st = await api(`/api/tasks/${t.id}/oefenen`);
  let secs = st.seconds; let lastTick = Date.now(); let shownPage = null; let beatIv = null; let tickIv = null;
  let lastResult = null; let unitResult = null;
  const HW = st.homework; // an italki homework task: only the homework's exercises
  const overview = HW ? { units: [] } : await api('/api/oefenen');
  const hwRow = () => (S.state?.homework?.homework || []).find((h) => h.id === HW.id);
  const hwBox = () => {
    if (HW.review) {
      const ch = HW.choices || [];
      return `<div class="card" style="margin-top:18px"><h3 style="margin-top:0">📝 Your homework · ${HW.left} exercise${HW.left === 1 ? '' : 's'} left</h3>
        ${HW.message ? `<p class="ok" lang="nl"><b>${esc(HW.message)}</b>${HW.filled ? ' The minutes left are now reading and flashcards on today\'s list.' : ''}</p>` : ''}
        ${ch.map((x) => `<div class="row" style="justify-content:space-between"><span>${x.done ? '✓' : '○'} ${esc(x.title)}</span><button class="small ghost" data-hwgo="${esc(x.key)}">${x.done ? 'Do again' : 'Do this one'}</button></div>`).join('')}
        <p class="hint">Exercises come in order (the earliest due first) and aren't repeated; you can go back to a finished one. The teacher's copy keeps your first answers.</p>
        <a class="btn ghost small" href="#huiswerk" onclick="closePanel(true)">Huiswerk tab →</a></div>`;
    }
    const h = hwRow();
    const list = h && h.unit_list ? h.unit_list.map((x) => x.manual
      ? `<label class="inline"><input type="checkbox" data-hwu="${esc(x.id)}" ${x.done ? 'checked' : ''}> ${esc(x.title)} <span class="hint">(with your teacher: tick it yourself)</span></label>`
      : `<div class="row" style="justify-content:space-between"><span>${x.done ? '✓' : x.out ? '–' : '○'} ${esc(x.title)}${x.out ? ' <span class="hint">(taken out)</span>' : ''}</span>${!x.done && !x.out ? `<button class="small ghost" data-hwgo="${esc(x.id)}">Do this one</button>` : ''}</div>`).join('') : '';
    return `<div class="card" style="margin-top:18px"><h3 style="margin-top:0">📝 ${esc(h?.title || 'italki homework')} · due ${esc(fmtDate(HW.due))}</h3>
      <p class="muted">Today: <b>${HW.done_today} of ${HW.share}</b> · all of it: ${HW.done} of ${HW.total}</p>${list}
      <p class="hint">Each exercise is checked against the book's key and ticks itself off. Doing more than today's share means less on the coming days.</p>
      <a class="btn ghost small" href="/files/homework/${HW.id}/teacher.html" target="_blank" rel="noopener">📄 Document for my teacher</a></div>`;
  };
  openPanel(`
    <div class="study">
      <div class="pdfpane-wrap">
        <div class="pdfbar row"><button class="small ghost" id="pg-prev" aria-label="Previous page">◀</button><b id="pageno"></b><button class="small ghost" id="pg-next" aria-label="Next page">▶</button>
          <span style="flex:1"></span><span id="rules"></span></div>
        <div class="pdfpane" id="pdfpane"><img id="pdfimg" alt="Textbook page"></div>
      </div>
      <div class="side">
        <div class="spread">
          <div><p class="muted" style="margin:0">${HW ? '📝 italki huiswerk' : '📘 Textbook'} · ${Math.round(st.target / 60)} min${st.hardcore ? ' · hardcore (70%+)' : ''}</p><h1 id="panel-title" style="margin:2px 0 0">Oefenen</h1></div>
          <div style="text-align:right"><div class="clock" id="oclock" style="font-size:2rem;margin:0">00:00</div><div class="muted small" id="ostats"></div></div>
        </div>
        <div class="bar"><span id="obar"></span></div>
        <div id="obanner"></div>
        <div id="obody"></div>
        ${HW ? '<div id="ohw"></div>' : `<details style="margin-top:18px"><summary>Choose a chapter or exercise · Did it with italki</summary>
          <label for="ofocus">Work on</label>
          <div class="row"><select id="ofocus" style="flex:1">${overview.units.filter((u) => !['partner', 'website'].includes(u.mode)).map((u) => `<option value="${esc(u.id)}">${esc(`H${u.chapter} · ${u.section} ${u.title}`)}${u.status !== 'open' ? ' · ' + esc(u.status) : ''}</option>`).join('')}</select><button class="small ghost" id="ofocus-go">Go</button></div>
          <p class="hint">Your place in the book is kept: exercises you skip stay open, and the textbook tab can switch back to the full book.</p>
          <hr>
          <p><b>Did this with my italki teacher</b> (replaces today's textbook task; the book stays where it was).</p>
          <select id="oit-units" multiple size="6" style="width:100%">${overview.units.map((u) => `<option value="${esc(u.id)}">${esc(`H${u.chapter} · ${u.section} ${u.title}`)} (p. ${esc(u.pages.join('–'))})</option>`).join('')}</select>
          <div class="row"><div style="flex:1"><label for="oit-from">or pages</label><input type="number" id="oit-from" min="1"></div><div style="flex:1"><label for="oit-to">to</label><input type="number" id="oit-to" min="1"></div></div>
          <label for="oit-note">What did you do?</label><textarea id="oit-note" rows="3" placeholder="Met mijn docent heb ik … gedaan."></textarea>
          <button id="oit-go" style="margin-top:8px">Count it</button>
        </details>`}
      </div>
    </div>`, { wide: true });

  const showPage = (u, p) => {
    if (!u || !p) return;
    shownPage = p;
    $('#pdfimg').src = pageSrc(u, p);
    $('#pageno').textContent = `p. ${p}`;
    $('#pdfpane').scrollTop = 0;
  };
  const draw = () => {
    $('#oclock').textContent = fmtClock(secs);
    $('#oclock').style.color = secs >= st.target ? 'var(--good)' : '';
    $('#obar').style.width = Math.min(100, (secs / st.target) * 100) + '%';
    $('#ostats').textContent = `${st.answered} answered · ${st.correct}/${st.total} right`;
  };
  const banner = () => {
    const b = [];
    if (HW && HW.review) {
      if (st.done && HW.all_done) b.push(`<div class="card ok-card"><b lang="nl">✓ ${esc(HW.message || 'Alles klaar!')}</b> Done in ${Math.round(secs / 60)} min.</div>`);
      else if (st.done) b.push('<div class="card ok-card"><b>✓ Today\'s homework time is done.</b> Keep going if you like: the rest comes on the next days.</div>');
      else if (secs >= st.target && st.unit) b.push('<div class="card">⏱ Time\'s up: finish this exercise and the task counts.</div>');
    } else if (HW) {
      if (st.done) b.push('<div class="card ok-card"><b>✓ Today\'s homework is done.</b> Keep going if you like: every exercise you do now asks less on the coming days.</div>');
      else if (secs >= st.target && HW.check && !st.unit) b.push(`<div class="card">⏱ Time's up. ${esc(HW.check)}</div>`);
    } else if (st.done) {
      b.push(`<div class="card ok-card"><b>✓ Today's textbook task is done.</b> Keep going if you like: past ${Math.round(2 * st.target / 60)} min with at least one more exercise earns +1 hour toward a free day${st.bonus_hour ? ' (earned ✓)' : ''}.</div>`);
    } else if (secs >= st.target && st.unit) {
      b.push('<div class="card">⏱ Time\'s up: finish this exercise and the task counts.</div>');
    } else if (secs >= st.target && !st.answered) {
      b.push('<div class="card err">Nothing answered yet: if the timer reaches the target with no answers, the session starts over.</div>');
    }
    if (st.long && !st.done) b.push('<p class="hint">This one is taking long. That\'s fine; it will be marked so you can see which exercises were hard.</p>');
    $('#obanner').innerHTML = b.join('');
  };
  const beat = async (run) => {
    try {
      const r = await post(`/api/tasks/${t.id}/oefenen/beat`, { running: run });
      const wasDone = st.done;
      Object.assign(st, r); secs = r.seconds; lastTick = Date.now();
      if (r.voided_now) { toast('No answers in the whole session, so it starts over from zero.', true); render(); }
      if (!wasDone && r.done) { toast('Textbook task done! 🎉'); loadState(); }
      draw(); banner();
    } catch (e) { toast(e.message, true); }
  };
  const visible = () => document.visibilityState === 'visible';
  beatIv = setInterval(() => beat(visible()), 10000);
  tickIv = setInterval(() => { const n = Date.now(); if (visible()) secs += (n - lastTick) / 1000; lastTick = n; draw(); }, 500);
  panelCleanup = () => { clearInterval(beatIv); clearInterval(tickIv); post(`/api/tasks/${t.id}/oefenen/beat`, { running: false }).catch(() => {}); };

  const set = (r) => { Object.assign(st, r.state || r); secs = st.seconds; lastTick = Date.now(); };
  const go = async (path, body) => { const r = await post(`/api/tasks/${t.id}/oefenen/${path}`, body); set(r); unitResult = null; lastResult = null; render(); return r; };

  const unitHead = (u) => `
    <div class="card" style="margin-top:12px">
      <p class="muted" style="margin:0">Hoofdstuk ${u.chapter}${u.chapter_title ? ' · ' + esc(u.chapter_title) : ''} · ${esc(u.section)} ${esc(u.section_title || '')}</p>
      <h2 style="margin:4px 0">${esc(u.title)}</h2>
      ${u.read.length ? `<p class="small">📖 Rules and text: ${readLinks(u).map(([r, l]) => `<a href="#" data-pg="${r[0]}">${esc(pagesLabel(r, l))}</a>`).join(', ')}</p>` : ''}
      <p lang="nl"><b>${esc(u.instruction)}</b></p>
      ${u.example ? `<p lang="nl" class="muted">Voorbeeld: ${esc(u.example)}</p>` : ''}
      ${u.words.length ? `<p lang="nl" class="chips">${u.words.map((w) => `<span class="chip">${esc(w)}</span>`).join(' ')}</p>` : ''}
      ${u.context ? `<details><summary>Tekst bij de opdracht</summary><p lang="nl" style="white-space:pre-wrap">${esc(u.context)}</p></details>` : ''}
      ${u.audio ? (u.has_audio ? `<audio controls preload="auto" src="/files/audio/${encodeURIComponent(u.id)}" style="width:100%" id="oaudio"></audio><p class="hint">Replay as often as you need: the time counts.</p>`
        : `<div class="card"><p>This exercise uses the book's audio. Download the track from the book's website (www.coutinho.nl/nederlandsinactie4) and add it here:</p>
           <input type="file" id="oaud" accept="audio/*"> <button class="small" id="oaud-go">Add audio</button>
           <p class="hint">Or press “Skip for today”.</p></div>`) : ''}
    </div>`;

  const qInput = (q) => {
    if (q.type === 'choice') return `<div class="row wrap" id="ochoices">${q.options.map((o) => `<button class="ghost" data-choice="${esc(o)}">${esc(o)}</button>`).join('')}</div>`;
    if (q.type === 'speak') return `<div class="row"><button class="warm" id="orec">● Record your answer</button><span id="orecmsg" class="hint"></span></div>`;
    if (q.type === 'sentence' || q.type === 'open') return `<textarea id="oans" rows="${q.type === 'open' ? 6 : 2}" lang="nl" spellcheck="false" placeholder="Schrijf je antwoord…"></textarea><button id="osend" style="margin-top:6px">Check</button>`;
    return `<div class="row"><input type="text" id="oans" lang="nl" autocomplete="off" spellcheck="false" style="flex:1"><button id="osend">Check</button></div>`;
  };

  const explainHtml = (r) => (r && r.explain ? `<div class="hint" lang="nl" style="white-space:pre-line;margin-top:6px">${esc(r.explain)}</div>` : '');
  const verdictHtml = (r) => (r ? `<hr><p class="muted small" style="margin:0">Vraag ${esc(r.n || '')}:</p>` + verdictLine(r) + explainHtml(r) : '');
  const verdictLine = (r) => {
    const v = r.verdict;
    if (v === 'right') return '<p class="ok">✓ Goed!</p>';
    if (v === 'accent') return `<p class="ok">✓ Goed: <span lang="nl">${esc(r.expected)}</span>. ${esc(r.hint || '')}</p>`;
    if (v === 'wrong') return `<p class="err">✗ The key says: <b lang="nl">${esc(r.expected)}</b>${r.hint ? ' · ' + esc(r.hint) : ''}</p>`;
    if (v === 'review') return `<p class="muted">Not an exact match with the key (<span lang="nl">${esc(r.expected)}</span>): checked at the end of the exercise.</p>`;
    return '<p class="muted">Saved: feedback at the end of the exercise.</p>';
  };

  const unitResultHtml = (ur) => `
    <div class="card" style="margin-top:12px">
      <div class="spread"><div><div class="score">${ur.correct} / ${ur.total}</div><div class="muted">${ur.percent}% ${ur.passed ? '✓' : '(under 70%)'}${ur.status === 'retry' ? ' · comes back later (hardcore)' : ''}</div></div>
      <div style="flex:1;min-width:180px"><b>${esc(ur.title)}</b><br><span class="muted">${ur.minutes} min${ur.long ? ' · took long' : ''}</span>${ur.summary ? `<p>${esc(ur.summary)}</p>` : ''}</div></div>
      ${ur.feedback_error ? `<p class="hint">${esc(ur.feedback_error)}</p>` : ''}
    </div>
    ${ur.results.filter((r) => r.correct !== true || r.feedback).map((r) => `
      <div class="result-item ${r.correct === false ? 'wrong' : ''}">
        <div class="q" lang="nl">${esc(r.n)}. ${esc(r.prompt)}</div>
        <div>${r.correct === false ? '✗' : r.correct ? '✓' : '•'} <span lang="nl">${esc(r.given)}</span>${r.transcript ? ' <span class="muted">(heard)</span>' : ''}</div>
        ${r.expected && r.correct !== true ? `<div class="fix" lang="nl">→ ${esc(r.corrected || r.expected)}</div>` : ''}
        ${r.feedback ? `<dl><dd>${esc(r.feedback)}</dd></dl>` : ''}
        ${r.explain ? `<div class="hint" lang="nl" style="white-space:pre-line">${esc(r.explain)}</div>` : ''}
      </div>`).join('')}
    <button class="big" id="onext" style="margin-top:10px">Next exercise →</button>`;

  const drawHw = () => {
    if (!HW || !$('#ohw')) return;
    $('#ohw').innerHTML = hwBox();
    $$('[data-hwgo]').forEach((b) => (b.onclick = () => guard(async () => { const r = await post(`/api/tasks/${t.id}/oefenen/next`, { focus: b.dataset.hwgo }); set(r); unitResult = null; lastResult = null; render(); }, b)));
    $$('[data-hwu]').forEach((c) => (c.onchange = () => guard(async () => {
      S.state.homework = await post(`/api/homework/${HW.id}/unit`, { unit: c.dataset.hwu, on: c.checked });
      Object.assign(st, await api(`/api/tasks/${t.id}/oefenen`)); render();
    })));
  };
  function render() {
    const body = $('#obody');
    draw(); banner();
    if (HW) { Object.assign(HW, st.homework || {}); if (HW.review) { drawHw(); } else api('/api/homework').then((H) => { if (S.state) S.state.homework = H; drawHw(); }).catch(() => drawHw()); }
    if (st.resume_choice) {
      const rc = st.resume_choice;
      body.innerHTML = `<div class="card"><p><b>Where do you want to continue?</b></p>
        <button class="big" data-resume="italki">After your italki work: ${esc(rc.italki.title)}</button>
        <button class="big ghost" data-resume="book" style="margin-top:8px">Where you left off in the book: ${esc(rc.book.title)}</button></div>`;
      $$('[data-resume]').forEach((b) => (b.onclick = () => guard(async () => { await go('resume', { choice: b.dataset.resume }); st.resume_choice = null; render(); }, b)));
      return;
    }
    if (unitResult) {
      body.innerHTML = unitResultHtml(unitResult);
      if (HW && HW.review && HW.all_done) $('#onext').remove();
      else $('#onext').onclick = (e) => guard(() => go('next'), e.target);
      return;
    }
    if (!st.unit) {
      body.innerHTML = st.empty && HW && HW.review ? `<div class="card ok-card"><b lang="nl">${esc(HW.message || 'Alles klaar! Boek een nieuwe italki-les.')}</b></div>` : st.empty && HW ? '<div class="card">Every exercise of this homework that Poortwachter can serve is done (or skipped for today). Exercises with your teacher are ticked in the list below.</div>' : st.empty ? `<div class="card">Nothing left to serve today: the book is done, the rest is skipped for today, or the exercises left need Claude while it isn't working. Choose one below${st.done ? '' : ', or swap this task'}.${st.done ? '' : '<div><button class="big" id="oswap" style="margin-top:10px">Do something else today</button></div>'}</div>`
        : `<div class="card"><p>${st.answered ? 'Ready for the next exercise.' : 'Questions come one at a time, in the book’s order, from where you left off.'}</p><button class="big warm" id="ostart">${st.answered ? 'Next exercise →' : '▶ Start'}</button></div>`;
      if ($('#ostart')) $('#ostart').onclick = (e) => guard(() => go('next'), e.target);
      if ($('#oswap')) $('#oswap').onclick = (e) => guard(async () => { const bl = await api(`/api/tasks/${t.id}/blocked`); if (!bl.blocked) throw new Error('This task can still be done.'); panelBlocked(t, bl.blocked, bl.options); }, e.target);
      return;
    }
    const u = st.unit; const q = st.question;
    if (shownPage === null || !u.pages.includes(shownPage)) showPage(u, u.pages[0]);
    $('#rules').innerHTML = readLinks(u).map(([r, l]) => `<button class="small ghost" data-pg="${r[0]}">📖 ${esc(pagesLabel(r, l))}</button>`).join(' ');
    body.innerHTML = unitHead(u) + (q ? `
      <div class="card" style="margin-top:12px">
        <p class="muted small" style="margin:0">Vraag ${q.index + 1} van ${q.of}</p>
        <p lang="nl" style="font-size:1.25rem;margin:6px 0 12px;white-space:pre-line">${q.n ? `<b>${esc(q.n)}</b> ` : ''}${esc(q.prompt)}</p>
        ${q.note ? `<p class="hint">${esc(q.note)}</p>` : ''}
        ${qInput(q)}
        <div id="overdict">${verdictHtml(lastResult)}</div>
      </div>` : '') + `
      <div class="row wrap" style="margin-top:10px">
        <button class="small ghost" id="onotpossible" title="Takes it out of the book; it doesn't count">Not possible</button>
        <button class="small ghost" id="odidnt" title="Skip it today; it comes back another day">Didn't work · skip for today</button>
      </div>`;
    $$('[data-pg]').forEach((a) => (a.onclick = (e) => { e.preventDefault(); showPage(u, +a.dataset.pg); }));
    const send = (val) => guard(async () => {
      const r = await post(`/api/tasks/${t.id}/oefenen/answer`, { answer: val });
      lastResult = r.result; unitResult = r.unit_result || null; set(r);
      if (!st.done && r.state.done) { toast('Textbook task done! 🎉'); loadState(); }
      render();
      const inp = $('#oans'); if (inp) inp.focus();
    });
    if ($('#osend')) {
      $('#osend').onclick = () => send($('#oans').value);
      $('#oans').onkeydown = (e) => { if (e.key === 'Enter' && (e.target.tagName === 'INPUT' || e.ctrlKey)) { e.preventDefault(); send($('#oans').value); } };
      $('#oans').focus();
    }
    $$('[data-choice]').forEach((b) => (b.onclick = () => send(b.dataset.choice)));
    if ($('#orec')) wireSpeak(u);
    if ($('#oaud-go')) $('#oaud-go').onclick = (e) => guard(async () => {
      const f = $('#oaud').files[0]; if (!f) throw new Error('Choose the audio file first.');
      await api(`/api/oefenen/units/${encodeURIComponent(u.id)}/audio`, { method: 'POST', raw: f, headers: { 'X-Ext': (f.name.split('.').pop() || 'mp3') } });
      st = await api(`/api/tasks/${t.id}/oefenen`); render();
    }, e.target);
    $('#onotpossible').onclick = (e) => guard(async () => {
      if (!confirm(HW ? 'Take this exercise out of the homework (and the book)? It won\'t count, and answers in it are dropped.' : 'Take this exercise out of the book? It won\'t count, and answers in it are dropped. (You can put it back in the Textbook tab.)')) return;
      await go('notpossible');
    }, e.target);
    $('#odidnt').onclick = (e) => guard(() => go('didntwork'), e.target);
  }

  function wireSpeak(u) {
    let rec = null;
    $('#orec').onclick = () => guard(async () => {
      if (rec) {
        const r0 = rec; rec = null;
        const out = await r0.stop();
        if (out.peak < 0.01) { $('#orec').textContent = '● Record your answer'; $('#orecmsg').innerHTML = `<span class="err">${esc(silentMsg)}</span>`; return; }
        $('#orecmsg').textContent = 'Listening to it…';
        const r = await api(`/api/tasks/${t.id}/oefenen/speak`, { method: 'POST', raw: out.blob, headers: { 'Content-Type': 'audio/wav', 'X-Ext': 'wav' } });
        if (r.speech_failed) { $('#orec').textContent = '● Record again'; $('#orecmsg').innerHTML = `<span class="err">${esc(r.message)}</span> Press “Didn't work” to get a different exercise.`; return; }
        lastResult = r.result; unitResult = r.unit_result || null; set(r); render();
        return;
      }
      rec = await startRecording(null);
      $('#orec').textContent = '■ Stop'; $('#orecmsg').textContent = 'Recording…';
    });
  }


  $('#pg-prev').onclick = () => st.unit && showPage(st.unit, (shownPage || 1) - 1);
  $('#pg-next').onclick = () => st.unit && showPage(st.unit, (shownPage || 1) + 1);
  if ($('#ofocus-go')) $('#ofocus-go').onclick = (e) => guard(async () => { const r = await post(`/api/tasks/${t.id}/oefenen/next`, { focus: $('#ofocus').value }); set(r); unitResult = null; lastResult = null; render(); }, e.target);
  if ($('#oit-go')) $('#oit-go').onclick = (e) => guard(async () => {
    const units = [...$('#oit-units').selectedOptions].map((o) => o.value);
    const pages = [+$('#oit-from').value, +$('#oit-to').value || +$('#oit-from').value].filter(Boolean);
    await post(`/api/tasks/${t.id}/oefenen/italki`, { units, pages, note: $('#oit-note').value });
    toast('Counted with your italki lesson. The book stays where it was.'); await loadState(); closePanel();
  }, e.target);
  if (st.unit || st.resume_choice) render(); else render();
  beat(true);
}

function answerTemplate(items) {
  return items.map((it) => `## ${it.label}\n1. \n2. \n3. \n`).join('\n');
}

function studyView({ book, task = null, target = {}, practice = false, set = null }) {
  const items = set ? set.items : (target.items || []);
  const title = set ? set.title : target.title;
  const free = !items.length;
  const off = book.page_offset || 0;
  const startPage = items.length ? items[0].page_from : 1;
  const draftKey = task ? `pw-tb-${task.id}` : `pw-tb-practice-${book.id}-${set ? set.id : 'free'}`;
  let shown = startPage;
  const pageImg = (p) => `/files/textbook/${book.id}/p/${p + off}.png`;
  const showPage = (p) => {
    shown = Math.max(1 - off, p);
    $('#pdfimg').src = pageImg(shown);
    $('#pageno').textContent = `p. ${shown}`;
    $('#pdfpane').scrollTop = 0;
  };
  openPanel(`
    <div class="study">
      <div class="pdfpane-wrap">
        <div class="pdfbar row"><button class="small ghost" id="pg-prev" aria-label="Previous page">◀</button><b id="pageno">p. ${startPage}</b><button class="small ghost" id="pg-next" aria-label="Next page">▶</button>
          <span style="flex:1"></span><button class="small ghost" id="zoom-out" aria-label="Smaller">−</button><button class="small ghost" id="zoom-in" aria-label="Larger">+</button></div>
        <div class="pdfpane" id="pdfpane"><img id="pdfimg" alt="Textbook page" src="${pageImg(startPage)}"></div>
      </div>
      <div class="side">
        <p class="muted" style="margin:0">📘 ${esc(book.name)}${practice ? ' · practice (doesn\'t count)' : ''}</p>
        <h1 id="panel-title">${free ? 'Choose an exercise' : esc(title)}</h1>
        ${free ? `
          ${target.message ? `<p class="muted">${esc(target.message)}</p>` : ''}
          <div class="row">
            <div style="flex:2"><label for="tb-label">Exercise</label><input type="text" id="tb-label" placeholder="e.g. H7 Oefening 4"></div>
            <div style="flex:1"><label for="tb-from">Page</label><input type="number" id="tb-from" min="1" value="${startPage}"></div>
            <div style="flex:1"><label for="tb-to">to</label><input type="number" id="tb-to" min="1" placeholder="(same)"></div>
          </div>
          <button class="small ghost" id="tb-go" style="margin-top:8px">Show page</button>`
        : `<div class="tb-items">${items.map((it, i) => `
            <button class="tb-item ${i === 0 ? 'active' : ''}" data-page="${it.page_from}">
              <span>${it.review ? '🔁 ' : ''}${esc(it.label)}</span>
              <small>p. ${it.page_from}${it.page_to !== it.page_from ? '–' + it.page_to : ''} · ~${it.minutes} min</small>
              ${it.note ? `<small class="tb-note">${esc(it.note)}</small>` : ''}
            </button>`).join('')}</div>
          <p class="hint">Click an exercise to jump to its page. 🔁 = review from an earlier chapter.</p>`}
        <label for="answers">Your answers</label>
        <textarea id="answers" class="answers" lang="nl" spellcheck="false" placeholder="1. …&#10;2. …&#10;&#10;Number your answers the way the book does."></textarea>
        <div class="wordcount" id="wc"></div>
        <button class="big warm" id="grade">Submit for grading</button>
        <p class="hint">Only these pages and your answers go to Claude, using your own API key. Grading takes up to a minute.</p>
        <div id="results"></div>
      </div>
    </div>`, { wide: true });
  const ta = $('#answers');
  let draft = null;
  try { draft = localStorage.getItem(draftKey); } catch { /* */ }
  ta.value = draft || (items.length ? answerTemplate(items) : '');
  const upd = () => { $('#wc').textContent = `${wordCount(ta.value)} words`; try { localStorage.setItem(draftKey, ta.value); } catch { /* */ } };
  ta.oninput = upd; upd();
  $$('.tb-item').forEach((b) => (b.onclick = () => {
    $$('.tb-item').forEach((x) => x.classList.remove('active')); b.classList.add('active');
    showPage(+b.dataset.page);
  }));
  if ($('#tb-go')) $('#tb-go').onclick = () => showPage(+$('#tb-from').value || 1);
  let zoom = 100;
  const setZoom = (z) => { zoom = Math.max(60, Math.min(220, z)); $('#pdfimg').style.width = zoom + '%'; };
  $('#pg-prev').onclick = () => showPage(shown - 1);
  $('#pg-next').onclick = () => showPage(shown + 1);
  $('#zoom-in').onclick = () => setZoom(zoom + 20);
  $('#zoom-out').onclick = () => setZoom(zoom - 20);
  $('#pdfimg').onerror = () => { if (shown > startPage) showPage(shown - 1); };
  $('#grade').onclick = (e) => guard(async () => {
    const body = { answers: ta.value };
    if (free) {
      body.label = $('#tb-label').value; body.page_from = +$('#tb-from').value; body.page_to = +$('#tb-to').value || body.page_from;
      if (!body.page_from) throw new Error('Enter the page number of the exercise.');
    }
    if (set) body.set_id = set.id;
    $('#results').innerHTML = '<div class="card muted">Claude is grading… (this takes 15–60 seconds)</div>';
    let r;
    try {
      r = practice ? await post(`/api/textbooks/${book.id}/practice`, body) : await post(`/api/tasks/${task.id}/textbook`, body);
    } catch (err) { $('#results').innerHTML = ''; throw err; }
    try { localStorage.removeItem(draftKey); } catch { /* */ }
    $('#results').innerHTML = renderResult(r);
    $('#grade').disabled = true;
    if (!practice) { toast('Graded! Task done.'); await loadState(); }
    $('#results').scrollIntoView({ behavior: 'smooth' });
  }, e.target);
}

function renderResult(r) {
  const items = r.items || [];
  const sc = r.score || {};
  return `
    <div class="card" style="margin-top:16px">
      <div class="spread"><div><div class="score">${sc.correct ?? '?'} / ${sc.total ?? items.length}</div><div class="muted">correct</div></div>
      <div style="flex:1;min-width:200px"><p>${esc(r.summary || '')}</p>${r.summary_nl ? `<p lang="nl"><i>${esc(r.summary_nl)}</i></p>` : ''}</div></div>
      ${r.exercise_found === false ? '<p class="err">Claude couldn\'t find the exercise on those pages. Check the page offset in the Textbook tab.</p>' : ''}
      ${(r.missing || []).length ? `<p class="err">No answers found for: ${r.missing.map(esc).join(', ')}</p>` : ''}
    </div>
    ${items.map((i) => `
      <div class="result-item ${i.correct ? '' : 'wrong'}">
        <div class="q">${i.exercise ? esc(i.exercise) + ' · ' : ''}${esc(i.number)}. ${esc(i.question || '')}</div>
        <div>${i.correct ? '✓' : '✗'} <span ${i.correct ? '' : 'style="text-decoration:line-through;opacity:.75"'}>${esc(i.answer || '')}</span></div>
        ${!i.correct || (i.corrected && i.corrected !== i.answer) ? `<div class="fix" lang="nl">→ ${esc(i.corrected || '')}</div>` : ''}
        <dl>
          ${i.rule ? `<dt>Rule</dt><dd>${esc(i.rule)}</dd>` : ''}
          ${i.example ? `<dt>Example</dt><dd lang="nl">${esc(i.example)}</dd>` : ''}
          ${i.note ? `<dt>Watch out</dt><dd>${esc(i.note)}</dd>` : ''}
        </dl>
      </div>`).join('')}`;
}

// ------------------------------------------------------------------ PLAN (a week ahead)

const fmtHours = (h) => `${Math.floor(h / 24)} d ${h % 24} h`;
const shortDay = (iso) => { const d = new Date(iso + 'T12:00'); return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }); };

async function viewPlan(selected) {
  await Promise.all([loadState(), loadActivities()]);
  const week = S.state.week;
  const day = selected && week.some((w) => w.day === selected) ? selected : (S.planDay && week.some((w) => w.day === S.planDay) ? S.planDay : week[0].day);
  S.planDay = day;
  const [D, sess, oef] = await Promise.all([api(`/api/day/${day}`), api('/api/sessions'), api('/api/oefenen').catch(() => ({ units: [] }))]);
  const oefUnits = (oef.units || []).filter((u) => !['partner', 'website'].includes(u.mode));
  const P = S.state.pto;
  const over = D.planned_minutes - D.budget;
  const caps = D.caps || {};
  const capLine = Object.entries(caps).map(([c, cap]) => {
    const m = D.category_minutes[c] || 0;
    return `<span class="chip ${m >= cap ? 'carry' : ''}">${CAT_ICON[c] || ''} ${esc(CAT_LABEL[c] || c)} ${m}/${cap} min</span>`;
  }).join(' ');
  const rows = D.tasks.filter((t) => t.counts || t.source === 'event').map((t) => {
    const mystery = t.kind === 'mystery';
    const isSession = t.source === 'event';
    const p = t.params || {};
    return `<div class="plan-row" style="${catVar(t.category)}">
      <div><div class="name">${isSession ? '📅 ' : ''}${mystery ? '❓ Mystery task' : esc(t.name)}${isSession && t.time ? ` <span class="muted" style="font-weight:500">${esc(t.time)}</span>` : ''}</div>
        <div class="muted" style="font-size:.85rem">${mystery ? 'Hidden until you start it' : isSession ? `Session${p.place ? ' · ' + esc(p.place) : ''}` : esc(CAT_LABEL[t.category]) + ' · ' + esc(kindSummary(t))} · ~${fmtMin(t.est_min)}${t.source === 'core' ? ' · core' : ''}${!t.counts ? ' · not required (free day)' : ''}</div>
      ${p.homework_review && t.status !== 'done' ? `<div class="row" style="margin-top:4px"><label class="small muted" for="pm-${t.id}">Homework time</label>
        <input type="number" class="small" id="pm-${t.id}" data-hwmin="${t.id}" min="${D.day === S.state?.today?.day ? t.est_min : 20}" max="90" step="5" value="${t.est_min}" style="max-width:90px"> <span class="small muted">min (up to 90)</span></div>` : ''}
      ${t.kind === 'textbook' && !p.homework_review && oefUnits.length && D.editable ? `<div class="row" style="margin-top:4px"><label class="small muted" for="pf-${t.id}">Focus</label>
        <select class="small" id="pf-${t.id}" data-pfocus="${t.id}"><option value="">Where the book is</option>${oefUnits.map((u) => `<option value="${esc(u.id)}" ${p.focus_unit === u.id ? 'selected' : ''}>${esc(`H${u.chapter} · ${u.section} ${u.title}`)}</option>`).join('')}</select></div>` : ''}</div>
      <div class="tools">
        ${isSession ? `<button class="small ghost" data-skip="${t.event_id}" title="Not happening this time">Skip this one</button>` : `
        ${!mystery && t.source !== 'core' ? `<button class="small ghost" data-swap="${t.id}" title="Swap for another random activity">↻ Swap</button>` : ''}
        ${!mystery ? `<button class="small ghost" data-myst="${t.id}" title="Hide it until the day">❓ Hide</button>` : ''}
        <button class="small danger" data-rm="${t.id}" title="Remove">✕</button>`}
      </div></div>`;
  }).join('');
  const weekly = sess.sessions.filter((e) => e.weekday !== null);
  const oneoff = sess.sessions.filter((e) => e.date);
  $('#view').innerHTML = `
    <div class="section-title"><h1>Plan</h1><span class="muted">Today is fixed. Plan up to ${week.length} days ahead.</span></div>
    <div class="weekstrip">${week.map((w) => `
      <button class="wday ${w.day === day ? 'active' : ''} ${w.free ? 'free' : ''}" data-day="${w.day}">
        <b>${esc(dayNl(w.day))}</b><small>${esc(w.day.slice(8))}-${esc(w.day.slice(5, 7))}</small>
        <span>${w.free ? '🏖️ free' : `${w.planned_minutes}/${w.budget} min`}</span>
        ${w.sessions ? `<span class="dot">📅 ${w.sessions}</span>` : ''}
      </button>`).join('')}</div>
    <div class="grid2">
      <div>
        <div class="section-title" style="margin-top:6px"><h2>${esc(fmtDate(day))}</h2></div>
        ${D.free ? `<div class="card" style="border-left:6px solid var(--good)"><h3>🏖️ Free day</h3><p class="muted">Nothing is required, so Steam is open all day. Sessions still show up as reminders.</p>
          ${D.free === 'planned' ? '<button class="ghost small" id="cancel-free">Cancel free day (refunds 24 h)</button>' : ''}</div>` : `
        <div class="card">
          <div class="spread"><b>Planned: ${fmtMin(D.planned_minutes)}</b><span class="muted">budget ${fmtMin(D.budget)}</span></div>
          <div class="bar"><span style="width:${Math.min(100, D.planned_minutes / Math.max(D.budget, 1) * 100)}%"></span></div>
          <p class="hint">${D.sessions.reduce((a, t) => a + t.est_min, 0) >= D.budget ? `Sessions take up this day, so only the minimum task is required besides them.` : over > 0 ? `${fmtMin(over)} over budget. That's allowed.` : over < -10 ? `${fmtMin(-over)} under budget.` : 'Right on budget.'}${day === week[0].day ? ' Up to 2 unfinished tasks from today will be added at 02:00.' : ''}</p>
          <div class="row">${capLine}</div>
        </div>`}
        ${rows || '<div class="empty">Nothing planned. Steam would be open all day.</div>'}
        ${D.free ? '' : `
        <div class="card" style="margin-top:12px">
          <h3>Add to this day</h3>
          <div class="row"><select id="add-act" style="flex:1">${S.activities.filter((a) => a.enabled).map((a) => `<option value="${a.id}">${esc(a.name)} (~${a.est_min} min)</option>`).join('')}</select>
          <button id="add">Add</button></div>
          <div class="row" style="margin-top:10px"><select id="myst-cat" style="flex:1"><option value="">Any category</option>${S.state.categories.map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
          <button class="warm" id="add-myst">+ ❓ Surprise me</button></div>
          <hr>
          <div class="row"><button class="ghost" id="regen">↻ Redraw this day</button>
          <button class="ghost" id="take-free" ${P.hours < 24 ? 'disabled title="You need 24 saved hours"' : ''}>🏖️ Take this day off (−24 h)</button></div>
        </div>`}
      </div>
      <div>
        <div class="card">
          <h2>📅 Sessions</h2>
          <p class="muted">italki lessons, library group study, taalcafés. Their minutes count toward the day's budget. If a session fills the whole budget, only "${esc((S.activities.find((a) => a.id === S.state.event_minimum) || {}).name || 'the minimum task')}" is still required.</p>
          <div class="row">
            <button class="small" data-quick="italki">+ italki lesson on ${esc(dayNl(day))}</button>
            <button class="small ghost" data-newsess="1">+ Other session…</button>
          </div>
          ${weekly.length ? `<h3 style="margin-top:14px">Every week</h3>${weekly.map((e) => `<div class="plan-row" style="--cat: var(--c-${e.category})"><div><div class="name">${esc(e.name)}</div>
            <div class="muted" style="font-size:.85rem">${WEEKDAYS[e.weekday]}s${e.time ? ' ' + esc(e.time) : ''} · ${e.minutes} min${e.place ? ' · ' + esc(e.place) : ''}${e.end_date ? ' · until ' + esc(e.end_date) : ''}</div></div>
            <div class="tools"><button class="small ghost" data-editsess="${e.id}">Edit</button><button class="small danger" data-endsess="${e.id}">End</button></div></div>`).join('')}` : ''}
          ${oneoff.length ? `<h3 style="margin-top:14px">Dates</h3>${oneoff.map((e) => `<div class="plan-row" style="--cat: var(--c-${e.category})"><div><div class="name">${esc(e.name)}</div>
            <div class="muted" style="font-size:.85rem">${esc(shortDay(e.date))}${e.time ? ' ' + esc(e.time) : ''} · ${e.minutes} min${e.place ? ' · ' + esc(e.place) : ''}${e.ical_key ? ' · 📆 from your calendar' : ''}</div></div>
            <div class="tools"><button class="small ghost" data-editsess="${e.id}">Edit</button><button class="small danger" data-endsess="${e.id}">✕</button></div></div>`).join('')}` : ''}
          ${!weekly.length && !oneoff.length ? '<p class="muted" style="margin-top:10px">No sessions yet.</p>' : ''}
          <p class="hint" style="margin-top:10px">Sessions can also come straight from your calendar: <a href="#settings" onclick="setTimeout(() => document.getElementById('calendars')?.scrollIntoView(), 300)">Settings → Calendars</a>.</p>
        </div>
        <div class="card">
          <h2>🏖️ Free days</h2>
          <div class="spread"><div><div class="score">${P.days} d <span style="font-size:1.1rem">${P.partial_hours} h</span></div><div class="muted">saved · cap ${P.cap_days} days${P.at_cap ? ' (reached: nothing more accrues)' : ''}</div></div>
          <div style="flex:1;min-width:180px"><div class="bar"><span style="width:${P.partial_hours / 24 * 100}%"></span></div><p class="hint">${24 - P.partial_hours} more completed day(s) until the next free day.</p></div></div>
          <p class="muted" style="font-size:.88rem">Each completed day earns 1 hour, and 24 hours = 1 free day. A missed day wipes the hours toward the next one (banked days stay). Free days don't break the chain. The emergency key uses a banked day first.</p>
          ${P.upcoming.length ? `<p><b>Planned:</b> ${P.upcoming.map((f) => esc(shortDay(f.day))).join(', ')}</p>` : ''}
          <details><summary>History</summary><table><tbody>${P.ledger.map((l) => `<tr><td><small>${esc(l.day)}</small></td><td style="white-space:nowrap">${l.hours > 0 ? '+' : ''}${l.hours} h</td><td><small>${esc(l.reason)}</small></td></tr>`).join('') || '<tr><td class="muted">Nothing yet.</td></tr>'}</tbody></table></details>
        </div>
      </div>
    </div>`;
  const again = () => viewPlan(day);
  $$('[data-day]').forEach((b) => (b.onclick = () => viewPlan(b.dataset.day)));
  $$('[data-hwmin]').forEach((inp) => (inp.onchange = () => guard(async () => { await post(`/api/tasks/${inp.dataset.hwmin}/homework_minutes`, { minutes: +inp.value }); toast(`Homework time: ${inp.value} minutes that day.`); })));
  $$('[data-pfocus]').forEach((sel) => (sel.onchange = () => guard(async () => { await post(`/api/tasks/${sel.dataset.pfocus}/focus`, { unit_id: sel.value || null }); toast(sel.value ? 'That day starts at this exercise.' : 'That day follows the book.'); })));
  $$('[data-swap]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/tasks/${b.dataset.swap}/swap`); again(); }, b)));
  $$('[data-myst]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/tasks/${b.dataset.myst}/mystify`); again(); }, b)));
  $$('[data-rm]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/tasks/${b.dataset.rm}/remove`); again(); }, b)));
  $$('[data-skip]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/sessions/${b.dataset.skip}/skip`, { day }); again(); }, b)));
  $$('[data-endsess]').forEach((b) => (b.onclick = () => guard(async () => { if (!confirm('End this session? Weekly sessions stop from tomorrow; dates are removed.')) return; await post(`/api/sessions/${b.dataset.endsess}/end`); again(); }, b)));
  $$('[data-editsess]').forEach((b) => (b.onclick = () => editSession(sess.sessions.find((e) => e.id === +b.dataset.editsess), sess.presets, day)));
  $$('[data-newsess]').forEach((b) => (b.onclick = () => editSession(null, sess.presets, day)));
  $$('[data-quick]').forEach((b) => (b.onclick = () => editSession({ kind: 'italki', date: day, ...sess.presets.italki, weekday: null }, sess.presets, day, true)));
  if ($('#add')) $('#add').onclick = (e) => guard(async () => { await post(`/api/day/${day}/add`, { activity_id: +$('#add-act').value }); again(); }, e.target);
  if ($('#add-myst')) $('#add-myst').onclick = (e) => guard(async () => { await post(`/api/day/${day}/mystery`, { category: $('#myst-cat').value }); again(); }, e.target);
  if ($('#regen')) $('#regen').onclick = (e) => guard(async () => { if (!confirm('Redraw this day? Your edits to it will be lost (sessions stay).')) return; await post(`/api/day/${day}/regenerate`); again(); }, e.target);
  if ($('#take-free')) $('#take-free').onclick = (e) => guard(async () => { if (!confirm(`Take ${fmtDate(day)} off? This uses 24 saved hours.`)) return; await post('/api/pto/free', { day }); toast('Enjoy your free day!'); again(); }, e.target);
  if ($('#cancel-free')) $('#cancel-free').onclick = (e) => guard(async () => { await post('/api/pto/cancel', { day }); again(); }, e.target);
}

function editSession(e, presets, day, isNew = false) {
  isNew = isNew || !e || !e.id;
  e = e || { kind: 'library', ...presets.library, weekday: null, date: day, time: '', place: '' };
  const repeat = e.weekday !== null && e.weekday !== undefined ? 'weekly' : 'date';
  openPanel(`
    <h1 id="panel-title">${isNew ? 'New session' : 'Edit session'}</h1>
    <label for="s-kind">Type</label>
    <select id="s-kind">${Object.entries(presets).map(([k, v]) => `<option value="${k}" ${k === e.kind ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}</select>
    <label for="s-name">Name</label><input type="text" id="s-name" value="${esc(e.name)}">
    <div class="row">
      <div style="flex:1"><label for="s-min">Minutes</label><input type="number" id="s-min" min="5" max="600" step="5" value="${e.minutes}"></div>
      <div style="flex:1"><label for="s-time">Start time</label><input type="text" id="s-time" placeholder="19:00" value="${esc(e.time || '')}"></div>
    </div>
    <label for="s-place">Place / link (optional)</label><input type="text" id="s-place" value="${esc(e.place || '')}" placeholder="Centrale Bibliotheek, Spui 68">
    <label>Repeats</label>
    <div class="row"><label class="inline"><input type="radio" name="rep" value="date" ${repeat === 'date' ? 'checked' : ''}> On a date</label>
    <label class="inline"><input type="radio" name="rep" value="weekly" ${repeat === 'weekly' ? 'checked' : ''}> Every week</label></div>
    <div id="rep-date"><label for="s-date">Date</label><input type="date" id="s-date" value="${esc(e.date || day)}"></div>
    <div id="rep-week">
      <label for="s-wd">Weekday</label><select id="s-wd">${WEEKDAYS.map((w, i) => `<option value="${i}" ${i === e.weekday ? 'selected' : ''}>${w}</option>`).join('')}</select>
      <div class="row"><div style="flex:1"><label for="s-from">From</label><input type="date" id="s-from" value="${esc(e.start_date || '')}"></div>
      <div style="flex:1"><label for="s-to">Until (optional)</label><input type="date" id="s-to" value="${esc(e.end_date || '')}"></div></div>
    </div>
    <label class="inline" style="margin-top:14px"><input type="checkbox" id="s-link" ${e.link ? 'checked' : ''}> Ask for a link when ticking it off (italki lesson page)</label>
    <div class="row" style="margin-top:18px"><button class="big" id="s-save">Save</button></div>
    <p class="hint">Afterwards you tick it off on the day with a short note: what you practised, who you talked to. It's honour-based.</p>`);
  const showRep = () => { const w = $('input[name=rep]:checked').value === 'weekly'; $('#rep-week').hidden = !w; $('#rep-date').hidden = w; };
  $$('input[name=rep]').forEach((r) => (r.onchange = showRep)); showRep();
  $('#s-kind').onchange = () => { const p = presets[$('#s-kind').value]; $('#s-name').value = p.name; $('#s-min').value = p.minutes; $('#s-link').checked = !!p.link; };
  $('#s-save').onclick = (ev) => guard(async () => {
    const weekly = $('input[name=rep]:checked').value === 'weekly';
    const body = {
      kind: $('#s-kind').value, name: $('#s-name').value, minutes: +$('#s-min').value, time: $('#s-time').value,
      place: $('#s-place').value, link: $('#s-link').checked,
      date: weekly ? null : $('#s-date').value, weekday: weekly ? +$('#s-wd').value : null,
      start_date: weekly ? $('#s-from').value || null : null, end_date: weekly ? $('#s-to').value || null : null,
    };
    await post(isNew ? '/api/sessions' : `/api/sessions/${e.id}`, body);
    toast('Session saved.'); closePanel(true); viewPlan(day);
  }, ev.target);
}

// ------------------------------------------------------------------ LIBRARY (activities + weekly plan)

const KIND_FIELDS = {
  anki: [['decks', 'decks', 'Decks that count (none ticked = all decks; subdecks included)'], ['reviews', 'number', 'Reviews needed today, across the ticked decks'], ['clear_due', 'checkbox', 'Also require no due cards left in them']],
  bw_reading: [['pages', 'number', 'Pages (0 = don\'t count pages)'], ['minutes', 'number', 'OR active reading minutes (0 = don\'t count time)'], ['at_level', 'checkbox', 'Only reading at or above my level counts']],
  bw_diary: [],
  bw_cards: [['cards', 'number', 'Cards reviewed today']],
  garmin: [['minutes', 'number', 'Minutes (0 = don\'t count time)'], ['km', 'number', 'OR kilometres (0 = don\'t count distance)'], ['activity_type', 'text', 'Activity type (empty = any): running, cycling, walking, swimming, hiking, strength_training, yoga… A family like "running" includes treadmill and trail runs.'], ['single', 'checkbox', 'Must be one activity (not several added up)']],
  timer: [['minutes', 'number', 'Minutes'], ['note_words', 'number', 'Dutch note afterwards: minimum words (0 = none)'], ['note_prompt', 'text', 'Note prompt'], ['url', 'text', 'Website to open (optional, https://…)'], ['screenshot', 'select:off,optional,required', 'Screenshot as proof'], ['videos', 'videos', 'Videos to follow along, one per line: Title | https://link | what it\'s good for | minutes']],
  note: [['min_words', 'number', 'Minimum words'], ['prompt_set', 'select:,diary', 'Prompts: empty = the fixed prompt below; diary = one of the 20 diary prompts'], ['prompt', 'text', 'Fixed writing prompt']],
  recording: [['min_seconds', 'number', 'Minimum seconds'], ['prompt', 'text', 'Fixed prompt (empty = random from your prompt list)']],
  textbook: [['textbook_id', 'book', 'Textbook (empty = the active one)']],
  honor: [['note_words', 'number', 'Note: minimum words'], ['label', 'text', 'Question to answer'], ['link', 'checkbox', 'Ask for a link (e.g. italki lesson)']],
};
const KIND_DEFAULTS = {
  anki: { decks: [], reviews: 50, clear_due: false }, bw_reading: { pages: 5, minutes: 20, at_level: true }, bw_cards: { cards: 20 }, bw_diary: {}, garmin: { minutes: 30, km: 0, activity_type: '', single: false },
  timer: { minutes: 15, note_words: 20, note_prompt: '', url: '', screenshot: 'off' }, note: { min_words: 50, prompt_set: '', prompt: '' }, recording: { min_seconds: 120, prompt: '' },
  textbook: { mode: 'queue' }, honor: { note_words: 10, label: '', link: false },
};

async function viewLibrary() {
  await Promise.all([loadActivities(), loadSettings(), loadState()]);
  const acts = S.activities;
  const byId = Object.fromEntries(acts.map((a) => [a.id, a]));
  const byCat = {};
  acts.forEach((a) => { (byCat[a.category] = byCat[a.category] || []).push(a); });
  const cats = S.state.categories.filter(([k]) => byCat[k]);
  // The plan being edited: { "0": {budget, mystery, core: [ids]}, ... } (saved with the button)
  const week = JSON.parse(JSON.stringify(S.settings.schedule));
  let dirty = false;

  const pcard = (a, from) => `<div class="pcard ${a.enabled ? '' : 'off'}" draggable="true" data-aid="${a.id}" data-from="${from}" style="${catVar(a.category)}" title="${esc(a.name)}${from === 'palette' ? ': drag onto a day' : ''}">
      <span class="pname">${esc(a.name)}</span><span class="pmeta">${CAT_ICON[a.category] || ''} ~${fmtMin(a.est_min)}</span>
      ${from !== 'palette' ? `<button class="pdel" type="button" data-del="${a.id}" data-wd="${from}" aria-label="Remove ${esc(a.name)} from ${WEEKDAYS[+from]}">×</button>` : ''}</div>`;

  $('#view').innerHTML = `
    <div class="section-title"><h1>Library</h1><button id="new-act">+ New activity</button></div>
    <div class="card">
      <div class="spread"><h2 style="margin:0">Weekly plan</h2><div class="row"><span id="wk-dirty" class="muted"></span><button id="save-week">Save weekly plan</button></div></div>
      <p class="muted">Drag activities onto a day to make them <b>core tasks</b>, always on that day. Drag a card to another day to move it (hold <kbd>Ctrl</kbd> to copy), or back onto the activities to take it off. The rest of each day's budget is drawn from the pool, and part of it becomes ❓ mystery tasks. Changes apply from tomorrow.</p>
      <div class="planboard">
        <aside class="palette" data-drop="palette" aria-label="Activities">
          <div class="everyday" data-drop="all">⬇ Drop here for<br><b>every day</b></div>
          ${cats.map(([k, v]) => `<div class="pgroup"><h4>${CAT_ICON[k] || ''} ${esc(v)}</h4><div class="pcards">${byCat[k].filter((a) => a.enabled).map((a) => pcard(a, 'palette')).join('')}</div></div>`).join('')}
        </aside>
        <div class="weekboard" id="weekboard"></div>
      </div>
    </div>
    <div class="section-title"><h2>Activities</h2><span class="muted">click a card to edit it</span></div>
    ${cats.map(([k, v]) => `
      <h3 class="cat-head">${CAT_ICON[k] || ''} ${esc(v)}</h3>
      <div class="tasks">${byCat[k].map((a) => `<button class="task act ${a.enabled ? '' : 'off'}" style="${catVar(a.category)}" data-edit="${a.id}">
          <div class="name">${esc(a.name)}</div>
          <div class="prog">${esc(kindSummary(a))}</div>
          ${a.description ? `<div class="prog desc">${esc(a.description)}</div>` : ''}
          <div class="meta"><span class="chip">~${fmtMin(a.est_min)}</span>${a.in_pool ? `<span class="chip">pool × ${a.weight}</span>` : '<span class="chip">not in pool</span>'}${a.enabled ? '' : '<span class="chip carry">disabled</span>'}${WEEKDAYS.filter((_, i) => (week[String(i)].core || []).includes(a.id)).length ? `<span class="chip bonus">core: ${WEEKDAYS.map((d, i) => ((week[String(i)].core || []).includes(a.id) ? d.slice(0, 2) : '')).filter(Boolean).join(' ')}</span>` : ''}</div>
        </button>`).join('')}</div>`).join('')}`;

  const markDirty = () => { dirty = true; $('#wk-dirty').textContent = 'Unsaved changes'; };
  const drawWeek = () => {
    $('#weekboard').innerHTML = WEEKDAYS.map((d, i) => {
      const w = week[String(i)];
      const core = (w.core || []).map((id) => byId[id]).filter(Boolean);
      const study = core.filter((a) => a.category !== 'exercise').reduce((n, a) => n + a.est_min, 0);
      const move = core.filter((a) => a.category === 'exercise').reduce((n, a) => n + a.est_min, 0);
      const over = study > w.budget;
      return `<div class="wcol" data-wd="${i}">
        <h3>${d}</h3>
        <div class="wmeta">
          <label>Budget (min)<input type="number" min="0" max="600" step="5" class="wk-budget" data-wd="${i}" value="${w.budget}"></label>
          <label>Mystery: <span class="wk-mv">${Math.round(w.mystery * 100)}%</span><input type="range" min="0" max="100" step="5" class="wk-myst" data-wd="${i}" value="${Math.round(w.mystery * 100)}"></label>
        </div>
        <div class="wsum ${over ? 'err' : ''}">Core study ${fmtMin(study)} of ${fmtMin(w.budget)}${over ? ' (over budget)' : ''}${move ? ` · ${fmtMin(move)} exercise` : ''}</div>
        <div class="dropzone" data-drop="day" data-wd="${i}">${core.map((a) => pcard(a, String(i))).join('') || '<p class="hint">Drop activities here</p>'}</div>
        <select class="wd-add" data-wd="${i}" aria-label="Add a core task to ${d}"><option value="">+ Add…</option>${acts.filter((a) => a.enabled && !(w.core || []).includes(a.id)).map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>
      </div>`;
    }).join('');
    wireWeek();
  };
  const add = (wd, aid) => { const c = week[wd].core || (week[wd].core = []); if (!c.includes(aid)) { c.push(aid); markDirty(); } };
  const remove = (wd, aid) => { week[wd].core = (week[wd].core || []).filter((x) => x !== aid); markDirty(); };

  let drag = null;
  const wireDrag = (root) => {
    $$('.pcard', root).forEach((c) => {
      c.ondragstart = (e) => { drag = { aid: +c.dataset.aid, from: c.dataset.from }; e.dataTransfer.setData('text/plain', c.dataset.aid); e.dataTransfer.effectAllowed = 'copyMove'; c.classList.add('dragging'); document.body.classList.add('is-dragging'); };
      c.ondragend = () => { c.classList.remove('dragging'); document.body.classList.remove('is-dragging'); $$('.drop-over').forEach((z) => z.classList.remove('drop-over')); drag = null; };
    });
  };
  const wireDrops = (zones) => zones.forEach((z) => {
    z.ondragover = (e) => { if (!drag) return; e.preventDefault(); e.dataTransfer.dropEffect = drag.from === 'palette' || e.ctrlKey ? 'copy' : 'move'; z.classList.add('drop-over'); };
    z.ondragleave = (e) => { if (!z.contains(e.relatedTarget)) z.classList.remove('drop-over'); };
    z.ondrop = (e) => {
      e.preventDefault(); z.classList.remove('drop-over');
      if (!drag) return;
      const { aid, from } = drag; const kind = z.dataset.drop;
      if (kind === 'day') {
        const to = z.dataset.wd;
        if (from !== 'palette' && from !== to && !e.ctrlKey) remove(from, aid);
        add(to, aid);
      } else if (kind === 'all') {
        WEEKDAYS.forEach((_, i) => add(String(i), aid));
        toast(`${byId[aid].name}: on every day.`);
      } else if (kind === 'palette' && from !== 'palette') {
        remove(from, aid);
      }
      drawWeek();
    };
  });
  const wireWeek = () => {
    wireDrag($('#weekboard'));
    wireDrops($$('#weekboard .dropzone'));
    $$('.wk-budget').forEach((el) => { el.onchange = () => { week[el.dataset.wd].budget = Math.max(0, +el.value || 0); markDirty(); drawWeek(); }; });
    $$('.wk-myst').forEach((el) => {
      el.oninput = () => { el.parentElement.querySelector('.wk-mv').textContent = el.value + '%'; };
      el.onchange = () => { week[el.dataset.wd].mystery = +el.value / 100; markDirty(); };
    });
    $$('.pdel').forEach((b) => { b.onclick = () => { remove(b.dataset.wd, +b.dataset.del); drawWeek(); }; });
    $$('.wd-add').forEach((sel) => { sel.onchange = () => { if (sel.value) { add(sel.dataset.wd, +sel.value); drawWeek(); } }; });
  };
  wireDrag($('.palette'));
  wireDrops([$('.palette'), $('.everyday')]);
  drawWeek();

  $('#save-week').onclick = (e) => guard(async () => {
    await post('/api/settings', { schedule: week });
    dirty = false; $('#wk-dirty').textContent = '';
    toast('Weekly plan saved. The coming days have been redrawn (except days you edited by hand).');
  }, e.target);
  window.onbeforeunload = () => (dirty ? 'The weekly plan has unsaved changes.' : undefined);
  $('#new-act').onclick = () => editActivity(null);
  $$('[data-edit]').forEach((b) => (b.onclick = () => editActivity(acts.find((a) => a.id === +b.dataset.edit))));
}

async function editActivity(a) {
  const isNew = !a;
  a = a || { name: '', category: 'reading', kind: 'timer', params: { ...KIND_DEFAULTS.timer }, est_min: 15, weight: 1, in_pool: 1, enabled: 1, description: '' };
  if (!S.books) await loadBooks().catch(() => {});
  openPanel(`
    <h1 id="panel-title">${isNew ? 'New activity' : 'Edit activity'}</h1>
    <label for="f-name">Name</label><input type="text" id="f-name" value="${esc(a.name)}">
    <div class="row">
      <div style="flex:1"><label for="f-cat">Category</label><select id="f-cat">${S.state.categories.map(([k, v]) => `<option value="${k}" ${k === a.category ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
      <div style="flex:1"><label for="f-kind">How it's checked</label><select id="f-kind">${Object.entries(S.state.kinds).map(([k, v]) => `<option value="${k}" ${k === a.kind ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
    </div>
    <div id="f-params"></div>
    <div class="row">
      <div style="flex:1"><label for="f-est">Estimated minutes</label><input type="number" id="f-est" min="1" value="${a.est_min}"></div>
      <div style="flex:1"><label for="f-w">Pool weight</label><input type="number" id="f-w" min="0" max="10" step="0.1" value="${a.weight}"></div>
    </div>
    <p class="hint">Estimated minutes fill the daily budget. Higher weight = drawn more often (1 is normal, 0 = never random).</p>
    <div class="row" style="margin-top:10px">
      <label class="inline"><input type="checkbox" id="f-pool" ${a.in_pool ? 'checked' : ''}> In the random pool</label>
      <label class="inline"><input type="checkbox" id="f-on" ${a.enabled ? 'checked' : ''}> Enabled</label>
    </div>
    <label for="f-desc">Description / instructions</label><textarea id="f-desc" style="min-height:80px">${esc(a.description)}</textarea>
    <div class="row" style="margin-top:16px"><button id="f-save" class="big">Save</button>${isNew ? '' : '<button id="f-del" class="danger">Delete</button>'}</div>
    <p class="hint">Changes apply from tomorrow. Today's tasks keep the settings they started with.</p>`);
  let params = { ...a.params };
  const drawParams = () => {
    const kind = $('#f-kind').value;
    if (!KIND_FIELDS[kind]) { $('#f-params').innerHTML = ''; return; }
    if (kind !== a.kind && !drawParams.touched) params = { ...KIND_DEFAULTS[kind] };
    $('#f-params').innerHTML = KIND_FIELDS[kind].map(([key, type, label]) => {
      const v = params[key];
      if (type === 'checkbox') return `<label class="inline" style="margin-top:12px"><input type="checkbox" data-p="${key}" ${v ? 'checked' : ''}> ${esc(label)}</label>`;
      if (type.startsWith('select:')) return `<label>${esc(label)}</label><select data-p="${key}">${type.slice(7).split(',').map((o) => `<option value="${o}" ${o === (v ?? '') ? 'selected' : ''}>${o || '(none)'}</option>`).join('')}</select>`;
      if (type === 'decks') {
        const have = (Array.isArray(v) ? v : []).concat(params.deck ? [params.deck] : []);
        return `<label>${esc(label)}</label><div class="decklist" data-p="${key}" data-decks="1"><span class="muted">Loading your Anki decks…</span></div>`
          + `<input type="hidden" id="decks-initial" value="${esc(JSON.stringify(have))}">`;
      }
      if (type === 'videos') return `<label>${esc(label)}</label><textarea data-p="${key}" data-videos="1" rows="5" style="font-size:.85rem">${esc((Array.isArray(v) ? v : []).map((x) => [x.title, x.url, x.for || '', x.minutes || ''].join(' | ')).join('\n'))}</textarea>`;
      if (type === 'book') return `<label>${esc(label)}</label><select data-p="${key}" data-num="1"><option value="">Active textbook</option>${(S.books?.books || []).map((b) => `<option value="${b.id}" ${b.id === v ? 'selected' : ''}>${esc(b.name)}</option>`).join('')}</select>`;
      return `<label>${esc(label)}</label><input type="${type}" data-p="${key}" value="${esc(v ?? '')}" ${key === 'deck' ? 'list="decklist"' : ''}>`;
    }).join('') + (kind === 'anki' ? '<datalist id="decklist"></datalist>' : '');
    if (kind === 'anki') {
      const have = JSON.parse($('#decks-initial').value || '[]');
      api('/api/anki/decks').then((d) => {
        const all = [...new Set([...d, ...have])];
        $('.decklist').innerHTML = all.length ? all.map((n) => `<label class="inline"><input type="checkbox" value="${esc(n)}" ${have.includes(n) ? 'checked' : ''}> ${esc(n)}${d.includes(n) ? '' : ' <small class="err">(not in Anki)</small>'}</label>`).join('') : '<span class="muted">No decks found. Set up Anki in Settings first.</span>';
      }).catch((e) => { $('.decklist').innerHTML = `<span class="err">${esc(e.message)}</span>`; });
    }
  };
  $('#f-kind').onchange = () => { drawParams.touched = false; a.kind = null; drawParams(); };
  drawParams();
  const collect = () => {
    const p = { ...(KIND_DEFAULTS[$('#f-kind').value] || {}) };
    delete p.deck;
    $$('[data-p]').forEach((el) => {
      const k = el.dataset.p;
      if (el.dataset.decks) { p[k] = $$('input[type=checkbox]', el).filter((c) => c.checked).map((c) => c.value); return; }
      if (el.dataset.videos) {
        p[k] = el.value.split('\n').map((line) => line.split('|').map((x) => x.trim())).filter((f) => f[1])
          .map(([title, url, why, mins]) => ({ title: title || url, url, for: why || '', minutes: +mins || 0 }));
        return;
      }
      if (el.type === 'checkbox') p[k] = el.checked;
      else if (el.type === 'number' || el.dataset.num) p[k] = el.value === '' ? null : +el.value;
      else p[k] = el.value;
    });
    return p;
  };
  $('#f-save').onclick = (e) => guard(async () => {
    const body = {
      name: $('#f-name').value, category: $('#f-cat').value, kind: $('#f-kind').value, params: collect(),
      est_min: +$('#f-est').value, weight: +$('#f-w').value, in_pool: $('#f-pool').checked, enabled: $('#f-on').checked, description: $('#f-desc').value,
    };
    await post(isNew ? '/api/activities' : `/api/activities/${a.id}`, body);
    toast('Saved.'); closePanel(true); viewLibrary();
  }, e.target);
  if ($('#f-del')) $('#f-del').onclick = (e) => guard(async () => {
    if (!confirm('Delete this activity? Past tasks keep their history. To keep it but stop drawing it, untick Enabled instead.')) return;
    await post(`/api/activities/${a.id}/delete`); closePanel(true); viewLibrary();
  }, e.target);
}

// ------------------------------------------------------------------ TEXTBOOK tab

const STATUS_LABEL = { open: '', done: '✓', italki: '✓ italki', unsupported: 'not possible', retry: 'retry' };

async function oefenenCard() {
  const ov = await api('/api/oefenen');
  const box = $('#oef-card');
  if (!box) return;
  const us = ov.units || [];
  const chapters = [...new Set(us.map((u) => u.chapter))];
  const closed = (u) => ['done', 'italki', 'unsupported'].includes(u.status);
  const focus = ov.focus && ov.focus.unit_id;
  box.innerHTML = `
    <div class="card">
      <div class="spread"><h2 style="margin:0">Oefenen: the book, one question at a time</h2>
        ${us.length ? `<span class="muted">${us.filter((u) => ['done', 'italki'].includes(u.status)).length} of ${us.filter((u) => !['partner', 'website'].includes(u.mode)).length} exercises done</span>` : ''}</div>
      ${us.length ? `
        <p class="muted">Textbook tasks serve these in order${focus ? `, starting from your focus <b>${esc((us.find((u) => u.id === focus) || {}).title || focus)}</b> <button class="small ghost" id="oef-unfocus">Back to the full book</button>` : ''}. Exercises marked 👥 need a partner (use them with your italki teacher), 🌐 are on the book's website, 🎧 need the book's audio.</p>
        ${chapters.map((c) => {
          const cu = us.filter((u) => u.chapter === c);
          const done = cu.filter((u) => ['done', 'italki'].includes(u.status)).length;
          return `<details class="setrow" ${cu.some((u) => u.id === ov.next) ? 'open' : ''}>
            <summary><b>Hoofdstuk ${c}${cu[0].chapter_title ? ' · ' + esc(cu[0].chapter_title) : ''}</b> <small>${done}/${cu.filter((u) => !['partner', 'website'].includes(u.mode)).length} done</small></summary>
            <table class="oef-table">${cu.map((u) => `<tr class="${closed(u) ? 'done' : ''}${u.id === ov.next ? ' next' : ''}">
              <td>${esc(u.section)}</td><td>${u.mode === 'partner' ? '👥 ' : u.mode === 'website' ? '🌐 ' : ''}${u.audio ? '🎧 ' : ''}${esc(u.title)} <small class="muted">${u.pages.length ? 'p. ' + esc((u.page_labels && u.page_labels.length ? u.page_labels : u.pages).join('–')) : ''}${u.read.length ? ' · rules ' + esc(readLinks(u).map(([r, l]) => pagesLabel(r, l)).join(', ')) : ''}</small></td>
              <td>${u.needs_claude && ov.claude && !ov.claude.ok && u.status === 'open' ? '<span class="muted" title="Needs Claude; waits until the key works">⏸ needs Claude</span> ' : ''}${esc(STATUS_LABEL[u.status] ?? u.status)}${u.total ? ` <small>${u.correct}/${u.total}</small>` : ''}${u.seconds ? ` <small class="muted">${Math.round(u.seconds / 60)} min</small>` : ''}</td>
              <td class="row" style="justify-content:flex-end">${!['partner', 'website'].includes(u.mode) ? `<button class="small ghost" data-focus="${esc(u.id)}">Focus here</button>` : ''}
                ${u.status === 'open' || u.status === 'retry' ? `<button class="small ghost" data-unit="${esc(u.id)}" data-st="unsupported">Not possible</button>` : `<button class="small ghost" data-unit="${esc(u.id)}" data-st="open">Put back</button>`}
                ${u.audio ? `<label class="small ghost btn" title="${u.has_audio ? 'Replace' : 'Add'} the audio">${u.has_audio ? '🎧 ✓' : '+ audio'}<input type="file" accept="audio/*" data-audio="${esc(u.id)}" hidden></label>` : ''}</td></tr>`).join('')}</table>
          </details>`;
        }).join('')}` : '<p class="muted">No exercise bank yet. Import the exercise file built from your textbook to work through it one question at a time, checked against the answer key.</p>'}
      <details style="margin-top:12px" ${us.length ? '' : 'open'}><summary>Import an exercise bank</summary>
        <p class="hint">A <code>.json</code> file made from your own textbook. It stays on this computer. Progress on exercises with the same id is kept when you import a newer version.</p>
        <input type="file" accept=".json,application/json" id="oef-file"> <button class="small" id="oef-import">Import</button>
      </details>
      ${ov.speech ? `<p class="hint">Speaking exercises: ${ov.speech.installed ? 'checked on this computer with Whisper ✓' : 'install speech checking with <code>sudo poortwachter-whisper-setup</code> (about 1 GB, runs on this computer only).'}</p>` : ''}
    </div>`;
  if ($('#oef-unfocus')) $('#oef-unfocus').onclick = (e) => guard(async () => { await post('/api/oefenen/focus', { unit_id: null }); oefenenCard(); }, e.target);
  $$('[data-focus]').forEach((b) => (b.onclick = () => guard(async () => { await post('/api/oefenen/focus', { unit_id: b.dataset.focus }); toast('Textbook tasks start here now. Your place in the book is kept.'); oefenenCard(); }, b)));
  $$('[data-unit]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/oefenen/units/${encodeURIComponent(b.dataset.unit)}/status`, { status: b.dataset.st }); oefenenCard(); }, b)));
  $$('[data-audio]').forEach((inp) => (inp.onchange = () => guard(async () => {
    const f = inp.files[0]; if (!f) return;
    await api(`/api/oefenen/units/${encodeURIComponent(inp.dataset.audio)}/audio`, { method: 'POST', raw: f, headers: { 'X-Ext': f.name.split('.').pop() || 'mp3' } });
    toast('Audio added.'); oefenenCard();
  })));
  $('#oef-import').onclick = (e) => guard(async () => {
    const f = $('#oef-file').files[0]; if (!f) throw new Error('Choose the .json file first.');
    const r = await post('/api/oefenen/import', { data: await f.text() });
    toast(`Imported ${r.units} exercises (${r.questions} questions, ${r.auto} checked by the key).`); oefenenCard();
  }, e.target);
}

async function viewTextbook() {
  await loadBooks();
  const { books, active } = S.books;
  const cap = ((await loadSettings()).category_caps || {}).textbook;
  $('#view').innerHTML = `
    <div class="section-title"><h1>Textbook</h1></div>
    <div id="oef-card"></div>
    <div class="grid2">
      <div>
        ${books.map((b) => {
          const open = b.sets.filter((x) => !x.done);
          const done = b.sets.length - open.length;
          return `
          <div class="card">
            <div class="spread"><h2 style="margin:0">📘 ${esc(b.name)}</h2>${b.id === active ? '<span class="chip bonus">active</span>' : `<button class="small ghost" data-act="${b.id}">Make active</button>`}</div>
            <p class="muted">${b.pages || '?'} PDF pages · ${b.sets.length} sets, ${done} done</p>
            <label>Page offset</label>
            <div class="row"><input type="number" style="max-width:110px" value="${b.page_offset}" data-off="${b.id}"><button class="small ghost" data-saveoff="${b.id}">Save</button></div>
            <p class="hint">If printed page 1 is page 15 of the PDF, the offset is 14. Sets use printed page numbers.</p>
            <div class="row" style="margin-top:8px"><button class="small" data-practice="${b.id}">Practise any pages</button><button class="small danger" data-delbook="${b.id}">Remove PDF</button></div>
            ${b.id !== active ? `<p class="small" style="margin:8px 0 0">Exercise bank for this book (for italki homework from it): <input type="file" accept=".json,application/json" data-bankfor="${b.id}" aria-label="Import an exercise bank for ${esc(b.name)}"></p>` : ''}
            <hr>
            <div class="spread"><h3 style="margin:0">Set queue</h3>${open.length ? `<button class="small danger" data-clear="${b.id}">Clear open sets</button>` : ''}</div>
            <p class="muted">"Textbook — next exercise" tasks work through these in order, one set per day${cap ? `, max ${cap} min` : ''}.</p>
            ${b.sets.length ? `<div class="setlist">${b.sets.map((x, i) => `
              <details class="setrow ${x.done ? 'done' : ''}" ${!x.done && x === open[0] ? 'open' : ''}>
                <summary><span>${x.done ? '✓' : `#${i + 1}`}</span> <b>${esc(x.title)}</b> <small>~${x.est_min} min${cap && x.est_min > cap ? ' ⚠️ over the daily limit' : ''}</small></summary>
                <ul>${x.items.map((it) => `<li>${it.review ? '🔁 ' : ''}${esc(it.label)} <small>p. ${it.page_from}${it.page_to !== it.page_from ? '–' + it.page_to : ''} · ${it.minutes} min</small></li>`).join('')}</ul>
                <div class="row">${x.done ? `<button class="small ghost" data-setreset="${x.id}">Redo</button>` : `<button class="small ghost" data-setpractice="${x.id}" data-book="${b.id}">Practise now</button>`}<button class="small danger" data-setdel="${x.id}">Delete</button></div>
              </details>`).join('')}</div>` : '<p class="muted">Empty. Import a sets file or add lines below.</p>'}
            <hr>
            <h3>Import a sets file</h3>
            <p class="muted">A <code>.json</code> sets file (like the one Claude builds from your PDF).</p>
            <input type="file" accept=".json,application/json" data-import="${b.id}">
            <label class="inline" style="margin-top:8px"><input type="checkbox" data-replace="${b.id}" checked> Replace the open (not yet done) sets</label>
            <div><button class="small" data-doimport="${b.id}" style="margin-top:8px">Import</button></div>
            <details style="margin-top:14px"><summary>…or type sets by hand</summary>
              <p class="hint">One set per line: <code>label; pages; minutes</code>, e.g. <code>H5 Oefening 3; 84-85; 20</code></p>
              <textarea data-lines="${b.id}" style="min-height:100px" placeholder="H5 Oefening 1; 84; 15&#10;H5 Oefening 2; 84-85; 20"></textarea>
              <button class="small" data-addlines="${b.id}" style="margin-top:6px">Add to queue</button>
            </details>
          </div>`;
        }).join('') || '<div class="card empty">No textbook yet. Upload your PDF.</div>'}
      </div>
      <div>
        <div class="card">
          <h2>Upload a textbook PDF</h2>
          <p class="muted">It's stored in Poortwachter's private folder on this computer. Only the pages of a set you submit are sent to Claude for grading.</p>
          <label for="up-name">Name</label><input type="text" id="up-name" placeholder="e.g. Home in on Holland">
          <label for="up-file">PDF file</label><input type="file" id="up-file" accept="application/pdf">
          <button id="up" style="margin-top:12px">Upload</button>
          <div id="up-msg" class="hint"></div>
        </div>
        <div class="card"><h2>Recent grading</h2><div id="subs" class="muted">Laden…</div></div>
      </div>
    </div>`;
  if (active) oefenenCard();
  const findBook = (id) => books.find((x) => x.id === +id);
  $$('[data-bankfor]').forEach((inp) => (inp.onchange = () => guard(async () => {
    const f = inp.files[0]; if (!f) return;
    const r = await post('/api/oefenen/import', { textbook_id: +inp.dataset.bankfor, data: await f.text() });
    toast(`Imported ${r.units} exercises (${r.questions} questions) into this book. The active book is unchanged.`);
  })));
  $$('[data-act]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/textbooks/${b.dataset.act}/activate`); viewTextbook(); }, b)));
  $$('[data-saveoff]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/textbooks/${b.dataset.saveoff}/offset`, { offset: +$(`[data-off="${b.dataset.saveoff}"]`).value }); toast('Offset saved.'); }, b)));
  $$('[data-delbook]').forEach((b) => (b.onclick = () => guard(async () => { if (!confirm('Remove this PDF and its set queue from Poortwachter?')) return; await post(`/api/textbooks/${b.dataset.delbook}/delete`); viewTextbook(); }, b)));
  $$('[data-clear]').forEach((b) => (b.onclick = () => guard(async () => { if (!confirm('Delete all sets that aren\'t done yet?')) return; await post(`/api/textbooks/${b.dataset.clear}/sets/clear`); viewTextbook(); }, b)));
  $$('[data-setreset]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/sets/${b.dataset.setreset}/reset`); viewTextbook(); }, b)));
  $$('[data-setdel]').forEach((b) => (b.onclick = () => guard(async () => { await post(`/api/sets/${b.dataset.setdel}/delete`); viewTextbook(); }, b)));
  $$('[data-setpractice]').forEach((b) => (b.onclick = () => {
    const bk = findBook(b.dataset.book);
    studyView({ book: bk, practice: true, set: bk.sets.find((x) => x.id === +b.dataset.setpractice) });
  }));
  $$('[data-practice]').forEach((b) => (b.onclick = () => studyView({ book: findBook(b.dataset.practice), practice: true })));
  $$('[data-addlines]').forEach((b) => (b.onclick = () => guard(async () => {
    const r = await post(`/api/textbooks/${b.dataset.addlines}/sets`, { text: $(`[data-lines="${b.dataset.addlines}"]`).value });
    toast(`${r.added} added${r.bad.length ? ` · couldn't read: ${r.bad.join(' | ')}` : ''}`, r.bad.length > 0);
    viewTextbook();
  }, b)));
  $$('[data-doimport]').forEach((b) => (b.onclick = () => guard(async () => {
    const f = $(`[data-import="${b.dataset.doimport}"]`).files[0];
    if (!f) throw new Error('Choose a sets file first.');
    const r = await post(`/api/textbooks/${b.dataset.doimport}/sets/import`, { data: await f.text(), replace: $(`[data-replace="${b.dataset.doimport}"]`).checked });
    if (r.bank) toast(`That's an exercise bank: imported ${r.bank.units} exercises (${r.bank.questions} questions) into this book.`);
    else toast(`${r.added} sets imported${r.over_cap ? ` · ${r.over_cap} over the daily limit` : ''}.`, r.over_cap > 0);
    viewTextbook();
  }, b)));
  $('#up').onclick = (e) => guard(async () => {
    const f = $('#up-file').files[0];
    if (!f) throw new Error('Choose a PDF first.');
    $('#up-msg').textContent = `Uploading ${(f.size / 1048576).toFixed(1)} MB…`;
    await api('/api/textbooks', { method: 'POST', raw: f, headers: { 'Content-Type': 'application/pdf', 'X-Name': encodeURIComponent($('#up-name').value || f.name.replace(/\.pdf$/i, '')) } });
    toast('Textbook added.'); viewTextbook();
  }, e.target);
  const subs = await api('/api/submissions');
  $('#subs').innerHTML = subs.length ? subs.slice(0, 12).map((x) => `
    <details style="margin-bottom:8px"><summary>${esc(x.label)} · ${x.result.score ? `${x.result.score.correct}/${x.result.score.total}` : ''} <small>${new Date(x.ts * 1000).toLocaleDateString()}</small></summary>
    ${renderResult(x.result)}</details>`).join('') : 'Nothing graded yet.';
}

// ------------------------------------------------------------------ HISTORY

async function viewHistory() {
  await loadState();
  const [recs, subs, events] = await Promise.all([api('/api/recordings'), api('/api/submissions'), api('/api/events')]);
  const H = S.state.history;
  $('#view').innerHTML = `
    <div class="section-title"><h1>History</h1><span class="muted">Emergency keys used in the last 30 days: <b>${S.state.emergency_30d}</b></span></div>
    <div class="card"><h2>Last 3 weeks</h2>
      <div class="heat">${H.map((h) => `<div class="${h.free ? 'free' : h.complete ? 'full' : h.done ? 'part' : ''} ${h.emergency ? 'em' : ''}" title="${h.emergency ? 'emergency key used' : h.free === 'offline' ? 'computer off: paused' : h.free === 'vacation' ? 'vacation: paused' : h.free ? 'free day' : ''}">
        <b>${h.free === 'offline' ? '⏸' : h.free ? '🏖️' : `${h.done}/${h.total}`}</b>${esc(dayNl(h.day).slice(0, 2))} ${esc(h.day.slice(5))}</div>`).join('')}</div>
      <p class="hint">Green = all done · orange = partly · blue 🏖️ = free day · dashed red = emergency key.</p></div>
    <div class="grid2">
      <div class="card"><h2>🗣️ Recordings</h2>
        ${recs.length ? recs.map((r) => `<div style="margin-bottom:14px"><div class="spread"><b lang="nl" style="font-weight:600">${esc(r.prompt)}</b><small>${new Date(r.ts * 1000).toLocaleDateString()} · ${Math.round(r.seconds)} s</small></div>
          <audio controls preload="none" src="/files/recording/${esc(r.file)}" style="width:100%"></audio></div>`).join('') : '<p class="muted">No recordings yet.</p>'}
        <p class="hint">Listening back a month later is the best way to hear your progress.</p></div>
      <div class="card"><h2>📘 Graded exercises</h2>
        ${subs.length ? subs.map((s) => `<details style="margin-bottom:8px"><summary>${esc(s.label)} · ${s.result.score ? `${s.result.score.correct}/${s.result.score.total}` : ''} <small>${new Date(s.ts * 1000).toLocaleDateString()}</small></summary>
          <h3 style="margin-top:10px">Your answers</h3><pre style="white-space:pre-wrap;font-family:inherit" lang="nl">${esc(s.answers)}</pre>${renderResult(s.result)}</details>`).join('') : '<p class="muted">Nothing graded yet.</p>'}</div>
    </div>
    <div class="card"><h2>Log</h2><table><tbody>${events.filter((e) => ['emergency', 'blocked', 'unlocked', 'carryover', 'settings', 'service', 'watchdog', 'install', 'free-day', 'session'].includes(e.type)).slice(0, 60).map((e) => `
      <tr><td style="white-space:nowrap"><small>${new Date(e.ts * 1000).toLocaleString()}</small></td><td><b>${esc(e.type)}</b></td><td>${esc(e.detail)}</td></tr>`).join('')}</tbody></table></div>`;
}

// ------------------------------------------------------------------ SETTINGS

function vacationSettings(V) {
  if (!V) return '';
  const label = { bw_cards: 'Boekenwurm cards', bw_pages: 'pages', bw_diary: 'diary', anki_deck: 'Anki decks', bonus_task: 'bonus tasks', activity: 'activity', vacation_week: 'activity-week reward', banked: 'banked rounds', over_plan: 'planned over the gate' };
  const rows = V.vacations.map((v) => `<tr><td style="white-space:normal"><b>${esc(fmtDate(v.start))}</b> – <b>${esc(fmtDate(v.end))}</b> <span class="muted">· ${v.days} day${v.days === 1 ? '' : 's'}</span>
      ${v.status === 'now' ? ' <span class="chip">now</span>' : v.status === 'past' ? ' <span class="muted">· over</span>' : ''}
      ${v.earned_total ? `<br><small class="muted">Earned: ${fmtMin(v.earned_total)} (${Object.entries(v.earned).map(([k, m]) => `${label[k] || k} ${m}`).join(', ')})</small>` : ''}
      ${v.weeks.filter((w) => w.days[0] >= v.start).map((w) => `<br><small class="muted">Week of ${esc(fmtDate(w.week))}: ${w.minutes} of ${w.target} activity min on ${w.days.length} vacation day${w.days.length === 1 ? '' : 's'}${w.paid ? ` · +${fmtMin(w.bonus)} ✓` : ` · reward ${fmtMin(w.bonus)}`}</small>`).join('')}</td>
      <td style="text-align:right">${v.status === 'ahead' ? `<button class="ghost small" data-vac-remove="${v.start}">Remove</button>` : v.status === 'now' && v.end > S.state.today.day ? '<button class="ghost small" id="vac-end">End today</button>' : ''}</td></tr>`).join('');
  const err = Object.entries((V.catch_up || {}).errors || {}).map(([k, m]) => `<p class="hint err">${esc(k)}: ${esc(m)}</p>`).join('');
  return `<div class="card" id="vacation-card">
    <h2>🌴 Vacation mode</h2>
    <p class="muted">For days away from the computer. Nothing is required on them and nothing carries over; they pause your chain like a free day, at no cost. Study you do anyway (Boekenwurm reading, cards and diary, Anki decks, bonus tasks) counts <b>1.5×</b> with no daily limits, and every Garmin activity minute pays play time at your usual ratio. Keep the weekly activity goal on vacation days for a big reward: <b>${fmtMin(V.week_bonus)}</b> a week (its share for part of a week). It all waits in the <b>vacation bank</b> until the vacation is over. If you log in anyway, today's study opens Steam as usual, but only the reserve from before the vacation can be added to play.</p>
    ${rows ? `<table class="oef-table"><tbody>${rows}</tbody></table>` : ''}
    <div class="row" style="margin-top:10px"><label>First day <input type="date" id="vac-start" min="${V.earliest}" value="${V.earliest}"></label>
      <label>Last day <input type="date" id="vac-end-day" min="${V.earliest}" value="${V.earliest}"></label>
      <button id="vac-add">Plan vacation</button></div>
    <p class="hint">From tomorrow at the earliest (today never changes), up to ${V.max_days} days. The days outside the vacation still owe their share of the weekly activity goal. Days the computer stays off are counted afterwards from Boekenwurm (paired), Anki (once your phone has synced) and Garmin.${V.held ? ` Vacation bank now: <b>${fmtMin(V.held)}</b>.` : ''}</p>${err}
  </div>`;
}

function wireVacation(again) {
  if (!$('#vacation-card')) return;
  $('#vac-start').onchange = () => { if ($('#vac-end-day').value < $('#vac-start').value) $('#vac-end-day').value = $('#vac-start').value; $('#vac-end-day').min = $('#vac-start').value; };
  $('#vac-add').onclick = (e) => guard(async () => {
    const start = $('#vac-start').value; const end = $('#vac-end-day').value;
    if (!confirm(`Vacation from ${fmtDate(start)} to ${fmtDate(end)}? Nothing is required on those days; what you earn waits in the vacation bank until it's over.`)) return;
    await post('/api/vacation', { start, end }); toast('Vacation planned. Fijne vakantie!'); again();
  }, e.target);
  $$('[data-vac-remove]').forEach((b) => { b.onclick = (e) => guard(async () => { if (!confirm('Remove this vacation? Those days go back to normal.')) return; await post('/api/vacation/remove', { start: b.dataset.vacRemove }); again(); }, e.target); });
  if ($('#vac-end')) $('#vac-end').onclick = (e) => guard(async () => { if (!confirm('End the vacation today? Today stays a vacation day; from tomorrow the normal rules apply and the vacation bank moves into your reserve.')) return; await post('/api/vacation/end'); toast('Welkom terug!'); again(); }, e.target);
}

async function viewSettings() {
  await Promise.all([loadSettings(), loadActivities(), loadState()]);
  const s = S.settings;
  const caps = s.category_caps || {};
  $('#view').innerHTML = `
    <div class="section-title"><h1>Settings</h1></div>
    <div class="grid2">
      <div>
        <div class="card">
          <h2>Appearance</h2>
          <label for="theme">Theme</label>
          <select id="theme">${[['dark', 'Dark: very dark, easy on the eyes'], ['light', 'Light'], ['system', 'Follow Linux Mint (light or dark)']].map(([v, l]) => `<option value="${v}" ${s.theme === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <p class="hint">Changes straight away. The app window's own title bar follows the next time you open it.</p>
        </div>
        ${vacationSettings(S.state.vacation)}
        <div class="card">
          <h2>Study time</h2>
          <label for="tb-min">Textbook minutes per weekday</label>
          <div class="row"><input type="number" id="tb-min" min="20" max="180" step="5" value="${s.textbook_minutes}" style="max-width:110px"><span class="muted">at least 20</span></div>
          <label class="inline" style="margin-top:10px"><input type="checkbox" id="tb-hard" ${s.textbook_hardcore ? 'checked' : ''}> Hardcore: an exercise only counts at 70% or more (below that it comes back later)</label>
          <label class="inline" style="margin-top:10px"><input type="checkbox" id="ramp-on" ${(s.ramp || {}).enabled ? 'checked' : ''}> Raise weekday study time: +5 minutes for every completed weekday after 7 in a row, up to 120 minutes (weekends stay at 45)</label>
          ${(s.ramp || {}).enabled ? `<p class="hint">Now: +${(s.ramp_state || {}).bonus || 0} min on weekdays · ${(s.ramp_state || {}).streak || 0} weekdays in a row. A missed weekday restarts the count; the minutes you reached stay.</p>` : ''}
          <label for="off-days" style="margin-top:10px">A day the computer stays off</label>
          <select id="off-days"><option value="pause" ${s.offline_days !== 'missed' ? 'selected' : ''}>Pause it, like a free day (nothing earned or lost)</option><option value="missed" ${s.offline_days === 'missed' ? 'selected' : ''}>Count it as missed</option></select>
          <label for="oefnl-shot" style="margin-top:10px">Oefenen.nl: screenshot of your results</label>
          <select id="oefnl-shot">${[['off', 'Not asked'], ['optional', 'Optional: can be added'], ['required', 'Required before the task counts']].map(([v, l]) => `<option value="${v}" ${(s.oefenen_nl_screenshot || 'optional') === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <p class="hint">Oefenen.nl has no way for Poortwachter to check your work, so this is the proof. Applies from tomorrow; today's task keeps its rule.</p>
          <h3 style="margin:16px 0 4px">📝 italki homework</h3>
          <label for="hw-doc">Your teacher's homework doc (Google Docs link)</label>
          <input type="url" id="hw-doc" value="${esc((s.italki_homework || {}).doc || '')}" placeholder="https://docs.google.com/document/d/…">
          <p class="hint">It has to be shared as "Anyone with the link can view". Every 3 hours (or with "Check the doc" on Today) Poortwachter counts the screenshots under a "homework" heading and reads "woord - meaning" lines under a "vocabulary" heading. What it finds is only suggested: you confirm the number of exercises.</p>
          <div class="row"><label>Timer minutes a day <input type="number" id="hw-min" min="5" max="120" step="5" value="${(s.italki_homework || {}).minutes || 20}" style="max-width:90px"></label>
            <label>Minutes per exercise <input type="number" id="hw-per" min="2" max="60" value="${(s.italki_homework || {}).min_per_item || 10}" style="max-width:90px"></label>
            <label>Anki deck for new words <input type="text" id="hw-deck" value="${esc((s.italki_homework || {}).deck || 'italki')}" style="max-width:160px"></label></div>
          <p class="hint">Each day's homework task needs its timer minutes and that day's share of exercises ticked off. Minutes per exercise only sets how long the task is estimated to take. Changes apply from tomorrow's task.</p>
          <div class="row" style="margin-top:10px"><button id="st-save">Save</button></div>
          <hr>
          <p class="muted">Recommended plan: every weekday the textbook and Boekenwurm reading; Anki as the daily review, except a set of 30 Boekenwurm flashcards on Wednesday and Saturday; the Boekenwurm diary every other day.</p>
          <button class="ghost small" id="plan-rec">${s.plan_version === 4 ? 'Reset to the recommended plan' : 'Use the recommended plan'}</button>
        </div>
        <div class="card">
          <h2>🏃 Garmin, fitness plan &amp; weather</h2>
          <p class="muted">These are in their own tab now: <a href="#beweging">Beweging</a>.</p>
        </div>
        <div class="card">
          <h2>Play-time mode <span class="chip">experimental</span></h2>
          <p class="muted">Stricter than unlocking Steam for the whole day: finishing today's plan earns <b>1 hour</b> of play (<b>2 hours</b> on Saturdays and Sundays), counted while Steam is open. You get warnings at 30, 15, 5 and 1 minutes left, heard as well as shown, so they reach you inside a fullscreen game; then Steam closes straight away and a fresh round of <b>90 minutes</b> of study earns the next hour. Rounds are for today only: you can change them on the day, they don't carry over. A free day gives the first hour without study. The emergency key still opens the whole day.</p>
          <label class="inline"><input type="checkbox" id="pt-on" ${(s.playtime || {}).tomorrow ? 'checked' : ''}> Use play-time mode</label>
          <p class="hint">Today: <b>${(s.playtime || {}).today ? 'on' : 'off'}</b> · from tomorrow: <b>${(s.playtime || {}).tomorrow ? 'on' : 'off'}</b>. A change starts at the next 02:00 reset, so it never changes today.</p>
          <div class="row"><button id="pt-save">Save</button></div>
          <hr>
          <h3>Warnings you can hear in a game</h3>
          <p class="muted">Notifications hide behind fullscreen games, so each warning also plays a loud tone and says it out loud. Test them with a game open.</p>
          <label for="al-voice">Spoken warning</label>
          <select id="al-voice">${[['nl', 'Nederlands ("Nog vijf minuten. Sla je spel nu op.")'], ['en', 'English ("Five minutes left. Save your game now.")'], ['off', 'Off: tones only']].map(([v, l]) => `<option value="${v}" ${s.alerts.voice === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
          <label for="al-vol">Volume: <span id="al-vol-n">${s.alerts.volume}</span>%</label>
          <input type="range" id="al-vol" min="10" max="150" step="10" value="${s.alerts.volume}" style="width:100%">
          <div class="row" style="margin-top:8px">${[[30, '30 min'], [15, '15 min'], [5, '5 min (urgent)'], [1, '1 min'], [0, 'Time\'s up']].map(([m, l]) => `<button class="ghost small" data-al-test="${m}">▶ ${l}</button>`).join('')}</div>
          <p class="hint" id="al-fs">Checking whether notifications show over fullscreen games…</p>
        </div>
        <div class="card" id="wow">
          <h2>⚔️ World of Warcraft</h2>
          <p class="muted">The Poortwachter addon shows your play time inside WoW: a countdown, the same warnings at 30, 15, 5 and 1 minutes, and a <b>+ Time</b> button that asks for minutes from your reserve under the usual rules (double once play has started). WoW runs through Steam, so its time already counts and it closes with Steam.</p>
          <div id="wow-list" class="hint">Looking for WoW…</div>
          <details style="margin-top:8px"><summary>How it stays safe (no ban risk from Poortwachter)</summary>
            <p class="hint">It works like the TSM and WeakAuras companion apps: Poortwachter only writes one data file into the addon's own folder and reads the addon's saved settings. It never reads game memory, never sends keys or clicks, never plays for you. The game only reloads when you click <b>Refresh</b> (a normal /reload), and never in combat. The countdown can only show <b>less</b> time than you have, never more. Time you add here, outside the game, is said out loud; the addon picks it up at your next Refresh.</p>
          </details>
          <label for="wow-paths" style="margin-top:8px">Other WoW folders (one per line, only if yours isn't found)</label>
          <textarea id="wow-paths" style="min-height:60px" placeholder="/home/you/Games/World of Warcraft"></textarea>
          <button class="ghost small" id="wow-paths-save" style="margin-top:6px">Save folders</button>
        </div>
        <div class="card">
          <h2>Claude (textbook grading)</h2>
          <p class="muted">Uses your own Anthropic API key. It's stored in Poortwachter's root-only folder and never sent to the browser.</p>
          <label for="c-key">API key ${s.claude_key_set ? '<span class="chip bonus">saved</span>' : ''}</label>
          <input type="password" id="c-key" placeholder="${s.claude_key_set ? '•••••••• (leave empty to keep)' : 'sk-ant-…'}" autocomplete="off">
          <label for="c-model">Model</label><input type="text" id="c-model" value="${esc(s.claude_model)}">
          <p class="hint">Default <code>claude-sonnet-5-5</code>: accurate Dutch at a sensible price. <code>claude-opus-5-5</code> is stronger, <code>claude-haiku-5-5</code> cheaper.</p>
          ${s.claude_key_set ? `<p class="${s.claude_status.ok ? 'ok' : 'err'}">${s.claude_status.ok ? '✓ The key works' + (s.claude_status.at ? '' : ' (not tested yet)') : '⚠ ' + esc(s.claude_status.reason)}</p>` : ''}
          ${s.claude_key_set && !s.claude_status.ok ? '<p class="hint">Until it works, exercises that need Claude wait, and a textbook task that needs it can be swapped for another task.</p>' : ''}
          <div class="row"><button id="c-save">Save</button>${s.claude_key_set ? '<button class="ghost" id="c-test">Test the key</button><button class="danger" id="c-clear">Remove key</button>' : ''}</div>
        </div>
        <div class="card">
          <h2>Anki</h2>
          <p class="muted">Poortwachter copies your collection and reads the copy, so it never touches Anki's own files.</p>
          <label for="a-path">Collection file</label>
          <select id="a-pick"><option value="">Auto-detect (most recently used profile)</option>${s.anki_detected.map((p) => `<option ${p === s.anki_collection ? 'selected' : ''}>${esc(p)}</option>`).join('')}<option value="__custom">Custom path…</option></select>
          <input type="text" id="a-path" value="${esc(s.anki_collection)}" placeholder="/home/you/.local/share/Anki2/User 1/collection.anki2" style="margin-top:6px" ${s.anki_detected.includes(s.anki_collection) || !s.anki_collection ? 'hidden' : ''}>
          <p class="hint">In use now: ${s.anki_in_use ? `<code>${esc(s.anki_in_use)}</code>` : '<span class="err">none found</span>'}</p>
          <div class="row"><button id="a-save">Save</button><button class="ghost" id="a-test">Show decks</button></div>
          <div id="a-out" class="hint"></div>
        </div>
        <div class="card">
          <h2>Speaking prompts</h2>
          <p class="muted">One per line. "Speaking — answer a prompt" picks one at random.</p>
          <textarea id="sp" lang="nl" style="min-height:220px">${esc(s.speaking_prompts.join('\n'))}</textarea>
          <button id="sp-save" style="margin-top:8px">Save prompts</button>
        </div>
        <div class="card">
          <h2>Writing</h2>
          <label class="inline"><input type="checkbox" id="lt-on" ${s.languagetool ? 'checked' : ''}> Grammar hints from LanguageTool</label>
          <p class="hint">Adds a "Check grammar" button to writing tasks. Only when you press it, the text you wrote is sent to LanguageTool (LanguageTool GmbH, Germany, EU) to be checked. Free, no account needed. Ticking a task off never depends on it.</p>
          <button class="ghost small" id="lt-save">Save</button>
        </div>
      </div>
      <div>
        <div class="card">
          <h2>Boekenwurm</h2>
          ${s.bw.paired ? `${s.bw.approved ? `<p class="ok">✓ Connected as “${esc(s.bw.paired_name)}”</p>` : `<p><b>Almost there:</b> in Boekenwurm, <b>Allow</b> the request from “${esc(s.bw.paired_name)}” (Account → Experimental → Connected apps), then press Test below.</p>`}
            <p class="muted">Poortwachter sees today's numbers only: pages, active reading minutes, cards, whether you wrote in the diary, and which reading was at or above your level. Never your books or diary text. Unused for 90 days, the connection expires; disconnect it any time in Boekenwurm.</p>
            <div class="row"><button class="ghost" id="b-test">Test: today's numbers</button><button class="danger" id="b-unpair">Unpair</button></div>`
          : `<p>Connect once and Boekenwurm reading, flashcards and the diary check themselves. Nothing to type: your browser opens Boekenwurm, you read what will be shared and click <b>Allow</b>, and it comes back here.</p>
            <div class="row"><a class="btn" href="/boekenwurm/connect" target="_blank" rel="noopener">Connect to Boekenwurm</a></div>
            <p class="hint">Or start in Boekenwurm: <b>Account → Experimental → Connected apps → Connect Poortwachter on this computer</b>. Sign in to Boekenwurm in your browser first. Only the owner's Boekenwurm account can connect apps.</p>
            ${s.bw.signed_in ? `<p class="hint">You're also signed in the older way (${esc(s.bw.email)}). That still works, but pairing adds active reading time, levels and the diary.</p>` : ''}`}
          <div id="b-msg" class="hint"></div>
          <details style="margin-top:12px"><summary>Advanced</summary>
            <label for="b-site">Boekenwurm address</label>
            <div class="row"><input type="url" id="b-site" value="${esc(s.bw.site)}" style="flex:1"><button class="ghost small" id="b-site-save">Save</button></div>
            <p class="hint">Only change this if you use Boekenwurm at another address.</p>
            <label for="b-ppp">Older sign-in only: EPUB paragraphs per "page"</label><input type="number" id="b-ppp" min="1" max="20" value="${s.bw_paragraphs_per_page}" style="max-width:120px">
            <button class="ghost small" id="b-ppp-save">Save</button>
            ${s.bw.signed_in ? '<div style="margin-top:10px"><button class="danger small" id="b-out">Sign out of the older email sign-in</button></div>' : ''}
          </details>
        </div>
        <div class="card" id="calendars">
          <h2>Calendars</h2>
          <h3>Sessions from your calendar</h3>
          <p class="muted">Paste a calendar's private iCal address (Google Calendar → Settings → your calendar → <i>Secret address in iCal format</i>). Events in the coming week whose title contains a keyword below become sessions, with their real time and length.</p>
          <div id="feeds">${(s.ical_feeds || []).map((f, i) => `<div class="row feed" style="margin-bottom:6px"><input type="text" class="f-name" value="${esc(f.name || '')}" placeholder="Name" style="max-width:150px"><input type="url" class="f-url" value="${esc(f.url)}" style="flex:1"><button class="small danger" data-delfeed="${i}">✕</button></div>`).join('')}</div>
          <div class="row"><input type="text" id="f-newname" placeholder="Name (e.g. Google)" style="max-width:150px"><input type="url" id="f-newurl" placeholder="https://calendar.google.com/calendar/ical/…/basic.ics" style="flex:1"><button class="small" id="f-add">Add</button></div>
          <label>Keywords → session type</label>
          <div id="rules">${(s.ical_rules || []).map((r) => `<div class="row rule" style="margin-bottom:6px"><input type="text" class="r-kw" value="${esc(r.keyword)}" style="flex:1"><select class="r-kind">${['italki', 'library', 'other'].map((k) => `<option value="${k}" ${k === r.kind ? 'selected' : ''}>${k === 'library' ? 'library group' : k === 'other' ? 'other session' : 'italki lesson'}</option>`).join('')}</select><button class="small danger" data-delrule>✕</button></div>`).join('')}</div>
          <div class="row"><button class="small ghost" id="r-add">+ Keyword</button><button class="small" id="cal-save">Save &amp; sync</button><button class="small ghost" id="cal-test">Show next week's events</button></div>
          <div id="cal-msg" class="hint"></div>
          <hr>
          <h3>Your study plan as a calendar</h3>
          <div id="feed-out" class="muted">Laden…</div>
        </div>
        <div class="card">
          <h2>Daily limits &amp; planning</h2>
          <p class="muted">The most required minutes per category on one day. The random draw and the planner never go over; bonus tasks are never limited. Leave empty for no limit.</p>
          <div class="caps">${S.state.categories.filter(([k]) => k !== 'other').map(([k, v]) => `
            <label>${CAT_ICON[k]} ${esc(v)}<input type="number" min="5" max="600" step="5" data-cap="${k}" value="${caps[k] ?? ''}" placeholder="no limit"></label>`).join('')}</div>
          <label for="evmin">On a day where a session fills the whole budget, still require:</label>
          <select id="evmin"><option value="">Nothing else</option>${S.activities.filter((a) => a.enabled).map((a) => `<option value="${a.id}" ${a.id === s.event_minimum_activity ? 'selected' : ''}>${esc(a.name)} (~${a.est_min} min)</option>`).join('')}</select>
          <label for="ahead">Plan this many days ahead</label>
          <input type="number" id="ahead" min="1" max="14" value="${s.plan_days_ahead}" style="max-width:120px">
          <div style="margin-top:12px"><button id="limits-save">Save</button></div>
          <p class="hint">Changes apply from tomorrow; days you've edited by hand keep your edits.</p>
        </div>
        <div class="card">
          <h2>The lock</h2>
          <p>Watching desktop user: ${s.watched_user ? `<code>${esc(s.watched_user)}</code>` : '<span class="err">none. Run the installer.</span>'}</p>
          <p class="muted">Installed: ${esc(s.installed_day || '?')} (that day was free).</p>
          <p class="muted">The lock itself can't be switched off from this page on purpose. In a real emergency, open a terminal and run:</p>
          <p><code>sudo poortwachter noodsleutel</code></p>
          <p class="muted">You type a commitment sentence and wait 90 seconds, then Steam opens until 02:00. If you have a banked free day it uses that, so your chain stays intact; otherwise the day counts as missed. It's logged in History.</p>
          <label for="minfill">Smallest gap the random draw fills (minutes)</label>
          <div class="row"><input type="number" id="minfill" min="1" max="60" value="${s.min_fill_minutes}" style="max-width:120px"><button class="ghost small" id="minfill-save">Save</button></div>
        </div>
      </div>
    </div>`;

  const save = (body, msg = 'Saved.') => post('/api/settings', body).then(() => toast(msg));
  if ($('#c-test')) $('#c-test').onclick = (e) => guard(async () => { const r = await post('/api/claude/test'); toast(r.ok ? 'The key works.' : (r.error || r.reason), !r.ok); viewSettings(); }, e.target);
  $('#c-save').onclick = (e) => guard(async () => { await save({ claude_api_key: $('#c-key').value.trim(), claude_model: $('#c-model').value.trim() }); viewSettings(); }, e.target);
  if ($('#c-clear')) $('#c-clear').onclick = (e) => guard(async () => { await post('/api/settings/clear_claude_key'); viewSettings(); }, e.target);
  $('#a-pick').onchange = () => { const v = $('#a-pick').value; $('#a-path').hidden = v !== '__custom'; if (v !== '__custom') $('#a-path').value = v; };
  $('#a-save').onclick = (e) => guard(async () => { await save({ anki_collection: $('#a-path').value.trim() }); viewSettings(); }, e.target);
  $('#a-test').onclick = (e) => guard(async () => { const d = await api('/api/anki/decks'); $('#a-out').innerHTML = d.length ? 'Decks: ' + d.map(esc).join(' · ') : 'No decks found.'; }, e.target);
  $('#theme').onchange = (e) => guard(async () => {
    document.documentElement.dataset.theme = e.target.value;
    await post('/api/settings', { theme: e.target.value });
    toast('Theme saved.');
  });
  wireVacation(viewSettings);
  $('#st-save').onclick = (e) => guard(async () => {
    await post('/api/settings', { textbook_minutes: Math.max(20, +$('#tb-min').value || 20), textbook_hardcore: $('#tb-hard').checked, ramp: { enabled: $('#ramp-on').checked }, offline_days: $('#off-days').value, oefenen_nl_screenshot: $('#oefnl-shot').value, italki_homework: { doc: $('#hw-doc').value.trim(), minutes: +$('#hw-min').value || 20, min_per_item: +$('#hw-per').value || 10, deck: $('#hw-deck').value.trim() } });
    toast('Saved. Days from tomorrow follow it.'); viewSettings();
  }, e.target);
  const saveAlerts = () => post('/api/settings', { alerts: { voice: $('#al-voice').value, volume: +$('#al-vol').value } });
  $('#al-voice').onchange = (e) => guard(async () => { await saveAlerts(); toast('Saved.'); });
  $('#al-vol').oninput = () => { $('#al-vol-n').textContent = $('#al-vol').value; };
  $('#al-vol').onchange = () => guard(saveAlerts);
  $$('[data-al-test]').forEach((b) => { b.onclick = (e) => guard(async () => { await saveAlerts(); await post('/api/alerts/test', { minutes: +b.dataset.alTest }); toast('Playing… (in your desktop session)'); }, e.target); });
  const drawFs = (on) => {
    $('#al-fs').innerHTML = on === null || on === undefined ? 'Notifications over fullscreen games: this desktop doesn\'t say (not Cinnamon?). The sounds still work.'
      : on ? '✓ Notifications also show over fullscreen games (Cinnamon setting).'
        : 'Notifications are hidden behind fullscreen games. <button class="ghost small" id="al-fs-on">Show them over fullscreen games</button>';
    if ($('#al-fs-on')) $('#al-fs-on').onclick = (e) => guard(async () => { const r = await post('/api/alerts/fullscreen', { on: true }); drawFs(r.on); }, e.target);
  };
  api('/api/alerts/fullscreen').then((r) => drawFs(r.on)).catch(() => drawFs(null));
  const drawWow = (w) => {
    $('#wow-paths').value = (w.settings.paths || []).join('\n');
    if (!w.installs.length) {
      $('#wow-list').innerHTML = '<span class="err">No World of Warcraft install found under Steam.</span> Add its folder below (the one that holds <code>_forever_</code>).';
      return;
    }
    const shortPath = (p) => { const i = p.indexOf('World of Warcraft'); return i >= 0 ? '…/' + p.slice(i) : p; };
    $('#wow-list').innerHTML = `${w.installs.map((i) => `<div class="wow-install" style="border-top:1px solid var(--line, #333);padding:8px 0;min-width:0">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><b style="text-transform:capitalize">WoW ${esc(i.flavor)}</b>
        ${i.installed ? (i.installed === w.source_version ? `<span class="ok">✓ addon ${esc(i.installed)} installed</span>` : `<span>addon ${esc(i.installed)} <small class="muted">(updates itself to ${esc(w.source_version)})</small></span>`) : '<span class="muted">not installed yet</span>'}
        <span style="margin-left:auto">${i.installed ? `<button class="ghost small" data-wow-rm="${esc(i.path)}">Remove</button>` : `<button class="small" data-wow-add="${esc(i.path)}">Install</button>`}</span></div>
      <small class="muted" title="${esc(i.path)}" style="display:block;overflow-wrap:anywhere;word-break:break-all">${esc(shortPath(i.path))}</small></div>`).join('')}
      <p class="hint">After installing, start WoW (or type <code>/reload</code>) and tick "Poortwachter" under AddOns on the character screen if it isn't already.</p>`;
    $$('[data-wow-add]').forEach((b) => { b.onclick = (e) => guard(async () => { drawWow(await post('/api/wow/install', { path: b.dataset.wowAdd })); toast('Installed. Start WoW, or type /reload if it\'s already open.'); }, e.target); });
    $$('[data-wow-rm]').forEach((b) => { b.onclick = (e) => guard(async () => { if (!confirm('Remove the Poortwachter addon from this WoW folder?')) return; drawWow(await post('/api/wow/remove', { path: b.dataset.wowRm })); }, e.target); });
  };
  api('/api/wow').then(drawWow).catch((err) => { $('#wow-list').textContent = err.message; });
  $('#wow-paths-save').onclick = (e) => guard(async () => {
    drawWow(await post('/api/wow/settings', { paths: $('#wow-paths').value.split('\n').map((x) => x.trim()).filter(Boolean) })); toast('Saved.');
  }, e.target);
  $('#pt-save').onclick = (e) => guard(async () => {
    await post('/api/settings', { playtime: { on: $('#pt-on').checked } });
    toast('Saved. It starts at the next 02:00 reset.'); viewSettings();
  }, e.target);
  $('#plan-rec').onclick = (e) => guard(async () => {
    if (!confirm('Replace your weekly plan with the recommended one? Days from tomorrow are redrawn.')) return;
    await post('/api/plan/recommended'); toast('Recommended plan in place.'); viewSettings();
  }, e.target);
  $('#sp-save').onclick = (e) => guard(() => save({ speaking_prompts: $('#sp').value.split('\n') }), e.target);
  if ($('#b-unpair')) $('#b-unpair').onclick = (e) => guard(async () => {
    if (!confirm('Unpair Poortwachter from Boekenwurm? Boekenwurm tasks will stop being checked until you pair again. (To cut it off completely, also Disconnect it in Boekenwurm.)')) return;
    await post('/api/bw/unpair'); viewSettings();
  }, e.target);
  $('#b-site-save').onclick = (e) => guard(() => save({ bw_site: $('#b-site').value.trim() }), e.target);
  if ($('#b-out')) $('#b-out').onclick = (e) => guard(async () => { await post('/api/bw/logout'); viewSettings(); }, e.target);
  if ($('#b-test')) $('#b-test').onclick = (e) => guard(async () => {
    const r = await api('/api/bw/test');
    if (r.summary && !s.bw.approved) { viewSettings(); return; }
    const x = r.summary;
    $('#b-msg').innerHTML = x
      ? `Today: <b>${x.pages_at_level}</b> pages and <b>${x.active_minutes_at_level}</b> active min at your level (${x.pages} pages, ${x.active_minutes} min in all) · ${x.cards_reviewed} cards · diary ${x.diary_done ? '✓' : 'not yet'}`
      : `Today: ${r.reading.pages} pages · ${r.reading.minutes} min · ${r.cards} cards`;
  }, e.target);
  $('#b-ppp-save').onclick = (e) => guard(() => save({ bw_paragraphs_per_page: +$('#b-ppp').value }), e.target);
  $('#lt-save').onclick = (e) => guard(() => save({ languagetool: $('#lt-on').checked }), e.target);
  const feedsNow = () => $$('#feeds .feed').map((r) => ({ name: $('.f-name', r).value.trim(), url: $('.f-url', r).value.trim() })).filter((f) => f.url);
  const rulesNow = () => $$('#rules .rule').map((r) => ({ keyword: $('.r-kw', r).value.trim(), kind: $('.r-kind', r).value })).filter((r) => r.keyword);
  const calSave = async (feeds) => {
    await post('/api/settings', { ical_feeds: feeds, ical_rules: rulesNow() });
    const r = await post('/api/calendars/sync');
    toast(`Calendars synced: ${r.added} new, ${r.updated} changed, ${r.removed} removed sessions.`, (r.errors || []).length > 0);
    if ((r.errors || []).length) $('#cal-msg').innerHTML = `<span class="err">${r.errors.map(esc).join('<br>')}</span>`;
  };
  $('#f-add').onclick = (e) => guard(async () => {
    const url = $('#f-newurl').value.trim();
    if (!url) throw new Error('Paste the calendar address first.');
    await calSave([...feedsNow(), { name: $('#f-newname').value.trim() || 'Calendar', url }]);
    viewSettings();
  }, e.target);
  $$('[data-delfeed]').forEach((b) => (b.onclick = () => guard(async () => { b.closest('.feed').remove(); await calSave(feedsNow()); viewSettings(); }, b)));
  $$('[data-delrule]').forEach((b) => (b.onclick = () => b.closest('.rule').remove()));
  $('#r-add').onclick = () => {
    const d = document.createElement('div'); d.className = 'row rule'; d.style.marginBottom = '6px';
    d.innerHTML = `<input type="text" class="r-kw" placeholder="keyword in the event title" style="flex:1"><select class="r-kind"><option value="italki">italki lesson</option><option value="library">library group</option><option value="other" selected>other session</option></select><button class="small danger">✕</button>`;
    $('button', d).onclick = () => d.remove();
    $('#rules').appendChild(d);
  };
  $('#cal-save').onclick = (e) => guard(async () => { await calSave(feedsNow()); }, e.target);
  $('#cal-test').onclick = (e) => guard(async () => {
    const feeds = feedsNow();
    if (!feeds.length) throw new Error('Add a calendar first.');
    const out = [];
    for (const f of feeds) {
      const r = await post('/api/calendars/test', { url: f.url });
      out.push(`<b>${esc(f.name || 'Calendar')}</b>: ` + (r.events.length ? r.events.map((x) => `${x.match ? '✓' : '·'} ${esc(x.start)} ${esc(x.summary)} (${x.minutes} min)${x.match ? ` → ${esc(x.match)}` : ''}`).join('<br>') : 'no timed events in the coming week'));
    }
    $('#cal-msg').innerHTML = out.join('<br><br>') + '<br><small>✓ = matches a keyword and becomes a session.</small>';
  }, e.target);
  api('/api/calendars/feed').then((f) => {
    const st = f.status || {};
    $('#feed-out').innerHTML = (st.at ? `<p class="hint">Calendars last synced ${new Date(st.at * 1000).toLocaleString()} (${st.sessions ?? 0} sessions found).</p>` : '')
      + `<p>For a calendar app on this computer (Thunderbird, GNOME Calendar), subscribe to:</p><div class="row"><input type="text" readonly value="${esc(f.local)}" id="feed-url" style="flex:1"><button class="small" id="feed-copy">Copy</button></div>
         <p class="hint">Your plan for the coming week stays on this computer: it isn't published online, so Google Calendar on the web can't subscribe to it.</p>`;
    $('#feed-copy').onclick = () => { navigator.clipboard?.writeText($('#feed-url').value).then(() => toast('Copied.'), () => $('#feed-url').select()); };
  }).catch(() => {});
  $('#limits-save').onclick = (e) => guard(async () => {
    const category_caps = {};
    $$('[data-cap]').forEach((i) => { if (i.value) category_caps[i.dataset.cap] = +i.value; });
    await save({ category_caps, event_minimum_activity: $('#evmin').value ? +$('#evmin').value : null, plan_days_ahead: +$('#ahead').value });
  }, e.target);
  $('#minfill-save').onclick = (e) => guard(() => save({ min_fill_minutes: +$('#minfill').value }), e.target);
}

// ------------------------------------------------------------------ boot

window.closePanel = closePanel;
route();
setInterval(() => { if (S.view === 'today' && $('#panel-wrap').hidden) viewToday().catch(() => {}); else loadState().catch(() => {}); }, 60000);
// Play-time mode: keep the countdown in the lock bar fresh, and bring the new round up as soon as the hour ends.
setInterval(async () => {
  const P = S.state && S.state.lock && S.state.lock.play;
  if (!P || P.phase !== 'play') return;
  try {
    const L = await api('/api/lock');
    S.state.lock = L; renderLock();
    if (!(L.play && L.play.phase === 'play') && S.view === 'today' && $('#panel-wrap').hidden) viewToday();
  } catch { /* offline for a moment */ }
}, 15000);
