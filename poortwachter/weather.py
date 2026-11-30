"""Weather and surf for picking today's activity: Open-Meteo's free forecast and marine APIs (no key; non-commercial
use, data credited in the app). Default spot: Scheveningen.

The owner keeps a list of activities with the conditions she likes (air temperature, rain, wind: a top speed, the
directions that are good (offshore for surfing) and a "calm" speed below which any direction is fine; and for surfing
wave and swell height, wave period and water temperature). For today's remaining daylight hours (08:00-21:00) each activity gets the
time windows that fit; the first activity in her list with a window of an hour or more is the suggestion, an indoor
one as the fallback. Forecasts are cached for an hour.
"""

import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, db

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
USER_AGENT = f"Poortwachter/{__version__} (+https://github.com/emergencepathways/poortwachter)"
CACHE_SECONDS = 3600
FIRST_HOUR, LAST_HOUR = 8, 21

DEFAULT = {
    "on": True, "place": "Scheveningen", "lat": 52.1046, "lon": 4.2719,
    "prefs": [
        # Scheveningen faces west-northwest: offshore wind comes from the north-east to south-east.
        {"name": "Surfen", "type": "surfing", "min_wave": 0.8, "max_wave": 2.5, "min_period": 6, "min_water": 6,
         "max_wind": 35, "wind_from": ["NO", "O", "ZO"], "calm": 8, "max_rain": 1.0, "min_temp": -5, "max_temp": 40,
         "indoor": False},
        {"name": "Hardlopen", "type": "running", "min_temp": 0, "max_temp": 25, "max_wind": 40, "max_rain": 0.3,
         "indoor": False},
        {"name": "Fietsen", "type": "cycling", "min_temp": 3, "max_temp": 30, "max_wind": 30, "max_rain": 0.2,
         "indoor": False},
        {"name": "Wandelen", "type": "walking", "min_temp": -5, "max_temp": 30, "max_wind": 50, "max_rain": 0.5,
         "indoor": False},
        {"name": "Binnen trainen", "type": "strength_training", "indoor": True},
    ],
}
NUMBERS = ("min_temp", "max_temp", "max_wind", "calm", "max_rain", "min_wave", "max_wave", "min_swell", "min_period",
           "min_water")
COMPASS = ["N", "NO", "O", "ZO", "Z", "ZW", "W", "NW"]
ALIASES = {"NE": "NO", "E": "O", "SE": "ZO", "S": "Z", "SW": "ZW"}


def directions(value):
    """'NO, O, ZO' / ['NE', 'E'] → ['NO', 'O'] (Dutch compass points, English accepted)."""
    items = value if isinstance(value, list) else str(value or "").replace(";", ",").replace(" ", ",").split(",")
    out = []
    for x in items:
        x = ALIASES.get(str(x).strip().upper(), str(x).strip().upper())
        if x in COMPASS and x not in out:
            out.append(x)
    return out


class WeatherError(Exception):
    pass


def setting():
    s = db.get_setting("weather") or {}
    out = {**DEFAULT, **s}
    out["prefs"] = s.get("prefs") or DEFAULT["prefs"]
    return out


def clean(new):
    """Settings from the browser: a place, coordinates and up to 12 activities with numeric limits."""
    try:
        lat, lon = float(new.get("lat")), float(new.get("lon"))
    except (TypeError, ValueError):
        raise WeatherError("Give the place as latitude and longitude, e.g. 52.1046 and 4.2719.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise WeatherError("Those coordinates aren't on the map.")
    prefs = []
    for p in (new.get("prefs") or [])[:12]:
        name = str(p.get("name") or "").strip()[:40]
        if not name:
            continue
        c = {"name": name, "type": str(p.get("type") or "").strip().lower()[:40], "indoor": bool(p.get("indoor"))}
        if directions(p.get("wind_from")):
            c["wind_from"] = directions(p.get("wind_from"))
        for k in NUMBERS:
            v = p.get(k)
            if v not in (None, ""):
                try:
                    c[k] = float(v)
                except (TypeError, ValueError):
                    pass
        prefs.append(c)
    return {"on": bool(new.get("on", True)), "place": str(new.get("place") or "")[:60] or "My spot",
            "lat": round(lat, 4), "lon": round(lon, 4), "prefs": prefs or DEFAULT["prefs"]}


def _get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise WeatherError(f"Couldn't get the forecast: {getattr(e, 'reason', e)}") from None


def fetch(force=False):
    """Hourly forecast for today and tomorrow at the spot: air and sea, merged by local hour."""
    s = setting()
    cache = db.get_setting("weather_cache") or {}
    key = f"{s['lat']},{s['lon']}"
    if not force and cache.get("key") == key and time.time() - cache.get("at", 0) < CACHE_SECONDS:
        return cache["hours"]
    base = {"latitude": s["lat"], "longitude": s["lon"], "timezone": "Europe/Amsterdam", "forecast_days": 2}
    air = _get(FORECAST_URL, {**base, "hourly": "temperature_2m,precipitation,precipitation_probability,"
                                                "wind_speed_10m,wind_direction_10m,wind_gusts_10m,weather_code"})
    try:
        sea = _get(MARINE_URL, {**base, "hourly": "wave_height,wave_period,wave_direction,swell_wave_height,"
                                                  "swell_wave_period,sea_surface_temperature"})
    except WeatherError:
        sea = {}  # inland spots, or the marine API is down: the rest still works
    a, m = air.get("hourly") or {}, sea.get("hourly") or {}
    sea_at = {t: i for i, t in enumerate(m.get("time") or [])}
    hours = []
    for i, t in enumerate(a.get("time") or []):
        j = sea_at.get(t)

        def mv(k, j=j):
            return (m.get(k) or [None] * (j + 1))[j] if j is not None else None
        hours.append({
            "time": t, "temp": (a.get("temperature_2m") or [None])[i], "rain": (a.get("precipitation") or [None])[i],
            "rain_chance": (a.get("precipitation_probability") or [None])[i],
            "wind": (a.get("wind_speed_10m") or [None])[i], "wind_dir": (a.get("wind_direction_10m") or [None])[i],
            "gusts": (a.get("wind_gusts_10m") or [None])[i], "code": (a.get("weather_code") or [None])[i],
            "wave": mv("wave_height"), "period": mv("wave_period"), "wave_dir": mv("wave_direction"),
            "swell": mv("swell_wave_height"), "swell_period": mv("swell_wave_period"),
            "water": mv("sea_surface_temperature")})
    db.set_setting("weather_cache", {"key": key, "at": time.time(), "hours": hours})
    return hours


def compass(deg):
    if deg is None:
        return ""
    return COMPASS[int((deg % 360) / 45 + 0.5) % 8]


def wind_ok(p, h):
    """Calm (at or under the activity's calm speed) is fine from anywhere; otherwise the wind must come from one of its
    good directions (if it has any, e.g. offshore for surfing) and stay under its top speed."""
    if h["wind"] is None:
        return p.get("max_wind") is None and p.get("calm") is None and not p.get("wind_from")
    if p.get("calm") is not None and h["wind"] <= p["calm"]:
        return True
    if p.get("wind_from") and compass(h["wind_dir"]) not in p["wind_from"]:
        return False
    if p.get("max_wind") is not None and h["wind"] > p["max_wind"]:
        return False
    return p.get("calm") is None or bool(p.get("wind_from")) or p.get("max_wind") is not None


def fits(p, h):
    """Does this hour suit this activity? Missing data never counts as a fit for a limit that needs it."""
    if p.get("indoor"):
        return True

    def ok(val, lo=None, hi=None):
        if lo is None and hi is None:
            return True
        if val is None:
            return False
        return (lo is None or val >= lo) and (hi is None or val <= hi)
    return (ok(h["temp"], p.get("min_temp"), p.get("max_temp")) and wind_ok(p, h)
            and ok(h["rain"], None, p.get("max_rain")) and ok(h["wave"], p.get("min_wave"), p.get("max_wave"))
            and ok(h.get("swell"), p.get("min_swell")) and ok(h["period"], p.get("min_period"))
            and ok(h["water"], p.get("min_water")))


def _windows(hours):
    """Consecutive hours → [(start 'HH:00', end 'HH:00', n)]."""
    out, run = [], []
    for h in hours:
        hr = int(h["time"][11:13])
        if run and hr == int(run[-1]["time"][11:13]) + 1:
            run.append(h)
        else:
            if run:
                out.append(run)
            run = [h]
    if run:
        out.append(run)
    return [(r[0]["time"][11:16], f"{int(r[-1]['time'][11:13]) + 1:02d}:00", len(r)) for r in out]


def suggest(now=None):
    """Today's best activity by the owner's preferences, with time windows and the conditions."""
    s = setting()
    if not s["on"]:
        return None
    now = now or dt.datetime.now()
    hours = fetch()
    today = now.date().isoformat()
    ahead = [h for h in hours if h["time"][:10] == today and FIRST_HOUR <= int(h["time"][11:13]) < LAST_HOUR
             and int(h["time"][11:13]) >= now.hour]
    if not ahead:  # evening: look at tomorrow
        tomorrow = (now.date() + dt.timedelta(days=1)).isoformat()
        ahead = [h for h in hours if h["time"][:10] == tomorrow and FIRST_HOUR <= int(h["time"][11:13]) < LAST_HOUR]
    if not ahead:
        return None
    options = []
    for p in s["prefs"]:
        wins = [w for w in _windows([h for h in ahead if fits(p, h)]) if w[2] >= 1]
        if wins:
            best = max(wins, key=lambda w: w[2])
            sample = next(h for h in ahead if h["time"][11:16] == best[0])
            surf = any(p.get(k) is not None for k in ("min_wave", "min_swell", "min_period", "min_water"))
            options.append({"name": p["name"], "type": p.get("type"), "indoor": p.get("indoor", False),
                            "windows": [{"from": a, "to": b, "hours": n} for a, b, n in wins],
                            "why": describe(sample, surf=surf, good_from=p.get("wind_from"), calm=p.get("calm"))})
    first = ahead[0]
    return {"place": s["place"], "day": ahead[0]["time"][:10], "now": describe(first, surf=True),
            "hours": ahead, "best": options[0] if options else None, "options": options}


def describe(h, surf=False, good_from=None, calm=None):
    parts = []
    if h["temp"] is not None:
        parts.append(f"{h['temp']:.0f} °C")
    if h["wind"] is not None:
        w = f"wind {h['wind']:.0f} km/h {compass(h['wind_dir'])}".rstrip()
        if calm is not None and h["wind"] <= calm:
            w += " (calm)"
        elif good_from and compass(h["wind_dir"]) in good_from:
            w += " (offshore)" if surf else " (good direction)"
        parts.append(w)
    if h["rain"] is not None:
        parts.append("dry" if h["rain"] < 0.1 else f"{h['rain']:.1f} mm rain")
    if surf and h["wave"] is not None:
        parts.append(f"waves {h['wave']:.1f} m @ {h['period'] or 0:.0f} s")
    if surf and h.get("swell") is not None:
        parts.append(f"swell {h['swell']:.1f} m")
    if surf and h["water"] is not None:
        parts.append(f"water {h['water']:.0f} °C")
    return ", ".join(parts)


def line(sug):
    """One line for the daily reminder."""
    if not sug or not sug["best"]:
        return ""
    b = sug["best"]
    w = b["windows"][0] if b["indoor"] else max(b["windows"], key=lambda x: x["hours"])
    when = "" if b["indoor"] else f" {w['from']}–{w['to']}"
    return f"Suggestion: {b['name']}{when} ({b['why'] or sug['now']})."
