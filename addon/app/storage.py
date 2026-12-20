"""JSON persistence for Petlibro Local.

All state lives in /data/petlibro_local.json with top-level keys:
  devices  -- device config keyed by serial number
  pets     -- pet profiles keyed by pet id
  settings -- user-configured global settings
  intake   -- daily water intake per serial: {serial: {date_iso: grams}}
"""

import datetime
import json
import logging
import os
import re

_LOGGER = logging.getLogger(__name__)

DATA_FILE = "/data/petlibro_local.json"

DEFAULT_SETTINGS = {
    "language": "en",
    "mqtt_host": "localhost",
    "mqtt_port": 1883,
    "mqtt_user": "",
    "mqtt_pass": "",
    "units": "auto",
    "time_format": "auto",
    "feeder_timezone": "",
    "feeder_tz_offset": -7,
    "notify_bell_enabled": True,
    "notify_email_service": "",
    "notify_email_to": "",
    "notify_mobile_default_service": "",
    "notify_push_url": "",
    "notify_push_format": "",
    "notify_push_token": "",
    "local_audio_base_url": "",
    "clock_correction_threshold_secs": 30,
}

CLOCK_CORRECTION_THRESHOLD_RANGE = (5, 300)


def normalize_clock_correction_threshold(val):
    """Whole seconds clamped to 5..300, or None if val is not a whole number
    (bools, fractions and anything but plain ASCII digits are refused)."""
    if isinstance(val, bool):
        return None
    if isinstance(val, str):
        text = val.strip()
        if not re.fullmatch(r"-?[0-9]+", text):
            return None
        try:
            val = int(text)
        except ValueError:  # longer than int() converts
            return None
    elif isinstance(val, float):
        if not val.is_integer():  # also False for inf and NaN
            return None
        val = int(val)
    elif not isinstance(val, int):
        return None
    low, high = CLOCK_CORRECTION_THRESHOLD_RANGE
    return max(low, min(high, val))

ALLOWED_SETTINGS = set(DEFAULT_SETTINGS.keys()) | {"feeder_timezone"}

ALLOWED_DEVICE_FIELDS = {
    "name", "room", "device_type", "model", "image_url", "variant",
    "mqtt_user", "mqtt_pass", "pet_ids",
    "filter_life_days", "last_cleaned_ts", "cleaning_interval_days",
    "low_water_grams", "empty_weight_grams", "min_drink_grams", "notifications",
    "notify_bell", "notify_email", "notify_email_address",
    "notify_mobile", "notify_mobile_service", "notify_push",
    "desiccant_life_days", "last_desiccant_ts",
    "last_bowl_cleaned_ts", "bowl_cleaning_interval_days",
    "last_housing_cleaned_ts", "housing_cleaning_interval_days",
    "last_food_refill_ts", "food_refill_interval_days",
    "display_text",
    "display_icon",
    "display_icon_name",
    "min_eating_secs",
    "last_fed_ts",
    "last_eating_secs",
    "battery_low_pct",
    "light_start_time",
    "light_end_time",
    "last_drink_ts",
    "calibrated_grams_per_portion",
    "feed_unit",
    "schedules_paused",
    "display_animation_name",
    "sound_hours_mode", "sound_start_local", "sound_end_local",
    "display_hours_mode", "display_start_local", "display_end_local",
    "polar_duration_unit", "polar_serve_duration",
    "ha_feed_portions",
    "wire_model",
}

ALLOWED_PET_FIELDS = {
    "name", "breed", "weight_kg", "image_url", "device_serials", "rfid_tag",
    "notify_bell", "notify_email", "notify_mobile", "notify_push",
    "no_eat_alert_enabled", "no_eat_alert_hours",
    "notify_eating_activity",
    "eating_combine_mins",
    "no_eat_alerted_for",
}

_DEVICE_DEFAULTS = {
    "name": "",
    "room": "",
    "device_type": "",
    "model": "",
    "image_url": "",
    "variant": "b",
    "mqtt_user": "",
    "mqtt_pass": "",
    "pet_ids": [],
    "filter_life_days": 14,
    "last_cleaned_ts": None,
    "cleaning_interval_days": 14,
    "low_water_grams": 500,
    "min_drink_grams": 5,
    "desiccant_life_days": 14,
    "last_desiccant_ts": None,
    "last_bowl_cleaned_ts": None,
    "bowl_cleaning_interval_days": 7,
    "last_housing_cleaned_ts": None,
    "housing_cleaning_interval_days": 30,
    "last_food_refill_ts": None,
    "food_refill_interval_days": 14,
    "display_text": "",
    "display_icon": 0,
    "battery_low_pct": 20,
    "notifications": {
        "water_low": True,
        "filter_due": True,
        "cleaning_due": True,
        "food_low": True,
        "food_refill_due": True,
        "desiccant_due": True,
        "bowl_due": True,
        "housing_due": True,
        "power_battery": True,
        "offline": True,
        "missed_feed": True,
    },
    "notify_bell": True,
    "notify_email": True,
    "notify_email_address": "",
    "notify_mobile": False,
    "notify_mobile_service": "",
    "notify_push": True,
}


def _load() -> dict:
    if not os.path.exists(DATA_FILE):
        return {"devices": {}, "pets": {}, "settings": {}, "intake": {}}
    try:
        with open(DATA_FILE) as f:
            data = json.load(f)
        data.setdefault("devices", {})
        data.setdefault("pets", {})
        data.setdefault("settings", {})
        data.setdefault("intake", {})
        return data
    except Exception:
        _LOGGER.exception("Failed to load data file, starting fresh")
        return {"devices": {}, "pets": {}, "settings": {}, "intake": {}}


def _save(data: dict):
    tmp = DATA_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, DATA_FILE)
    except Exception:
        _LOGGER.exception("Failed to save data file")
        try:
            os.remove(tmp)
        except OSError:
            pass


# Settings a standalone Docker container (PR #21) can set from environment
# variables. A non-empty variable wins over the stored value, and the Settings
# page shows that field read-only. The add-on doesn't set these.
_ENV_SETTINGS = {
    "mqtt_host": "MQTT_HOST",
    "mqtt_port": "MQTT_PORT",
    "mqtt_user": "MQTT_USER",
    "mqtt_pass": "MQTT_PASS",
}


def env_managed_settings() -> list:
    """Keys currently set by a non-empty environment variable."""
    return [key for key, var in _ENV_SETTINGS.items() if os.environ.get(var, "").strip()]


def _env_overlay(settings: dict) -> dict:
    for key, var in _ENV_SETTINGS.items():
        val = os.environ.get(var, "").strip()
        if not val:
            continue
        if key == "mqtt_port":
            try:
                settings[key] = int(val)
            except ValueError:
                _LOGGER.warning("Ignoring invalid %s=%r (not an integer)", var, val)
            continue
        settings[key] = val
    return settings


# Push notifications (ntfy or a webhook) can be set from the Settings page or from
# environment variables. Unlike the MQTT ones above, the Settings page wins: a variable
# only fills in a setting that is blank there. get_settings(include_env_fallback=False)
# is the view the Settings page shows and saves, so a value that comes from the
# environment never gets copied into the data file.
_ENV_FALLBACK_SETTINGS = {
    "notify_push_url": "NOTIFY_PUSH_URL",
    "notify_push_format": "NOTIFY_PUSH_FORMAT",
    "notify_push_token": "NOTIFY_PUSH_TOKEN",
}


def env_fallback_settings() -> list:
    """Keys that are blank in the data file and set by an environment variable."""
    stored = _load().get("settings", {})
    return [key for key, var in _ENV_FALLBACK_SETTINGS.items()
            if not str(stored.get(key) or "").strip() and os.environ.get(var, "").strip()]


def _env_fallback(settings: dict) -> dict:
    for key, var in _ENV_FALLBACK_SETTINGS.items():
        if not str(settings.get(key) or "").strip():
            settings[key] = os.environ.get(var, "").strip()
    return settings


def _apply_clock_threshold_default(settings: dict) -> None:
    """A bad value hand-edited into the data file reads as the default."""
    key = "clock_correction_threshold_secs"
    value = normalize_clock_correction_threshold(settings[key])
    settings[key] = DEFAULT_SETTINGS[key] if value is None else value


def get_settings(include_env_fallback: bool = True) -> dict:
    stored = _load().get("settings", {})
    settings = _env_overlay({**DEFAULT_SETTINGS, **stored})
    _apply_clock_threshold_default(settings)
    return _env_fallback(settings) if include_env_fallback else settings


def save_settings(updates: dict) -> dict:
    data = _load()
    current = {**DEFAULT_SETTINGS, **data.get("settings", {})}
    for key, val in updates.items():
        if key in ALLOWED_SETTINGS:
            if key == "clock_correction_threshold_secs":
                val = normalize_clock_correction_threshold(val)
                if val is None:
                    _LOGGER.warning("Ignoring clock_correction_threshold_secs=%r: not a whole number", updates[key])
                    continue
            current[key] = val
    data["settings"] = current
    _save(data)
    _apply_clock_threshold_default(current)
    return current


def get_devices() -> dict:
    return _load().get("devices", {})


def save_device(serial: str, fields: dict) -> dict:
    data = _load()
    devices = data.setdefault("devices", {})
    if serial not in devices:
        devices[serial] = {**_DEVICE_DEFAULTS, "serial": serial}
    # Merge new notification sub-keys without clobbering the rest
    if "notifications" in fields and isinstance(fields["notifications"], dict):
        existing = devices[serial].get("notifications") or {}
        devices[serial]["notifications"] = {**existing, **fields["notifications"]}
        fields = {k: v for k, v in fields.items() if k != "notifications"}
    for key, val in fields.items():
        if key in ALLOWED_DEVICE_FIELDS:
            devices[serial][key] = val
    devices[serial]["serial"] = serial
    _save(data)
    return devices[serial]


def delete_device(serial: str):
    data = _load()
    data.get("devices", {}).pop(serial, None)
    data.get("intake", {}).pop(serial, None)
    data.get("_feeder_log", {}).pop(serial, None)
    data.get("_fountain_log", {}).pop(serial, None)
    _save(data)


def get_pets() -> dict:
    return _load().get("pets", {})


def set_last_paired_rfid_tag(serial: str, tag: str, linked: bool) -> None:
    """The last collar tag this app paired with a One RFID feeder (the feeder
    does not report the tag it holds), and whether it was linked to a pet; an
    unlinked one is not auto-assigned to the feeder's pet when it eats. Set only
    after the feeder confirmed it, so the device settings POST cannot write it."""
    data = _load()
    dev = data.get("devices", {}).get(serial)
    if dev is None:
        return
    dev["last_paired_rfid_tag"] = tag
    if linked:
        dev.pop("last_paired_rfid_unlinked", None)
    else:
        dev["last_paired_rfid_unlinked"] = True
    _save(data)


def save_pet(pet_id: str, fields: dict) -> dict:
    data = _load()
    pets = data.setdefault("pets", {})
    if pet_id not in pets:
        pets[pet_id] = {
            "id": pet_id,
            "name": "",
            "breed": "",
            "weight_kg": None,
            "image_url": "",
            "device_serials": [],
        }
    for key, val in fields.items():
        if key in ALLOWED_PET_FIELDS:
            pets[pet_id][key] = val
    pets[pet_id]["id"] = pet_id
    _save(data)
    return pets[pet_id]


def delete_pet(pet_id: str):
    data = _load()
    data.get("pets", {}).pop(pet_id, None)
    _save(data)


# ── MQTT state cache (survives restarts) ────────────────────────────────────

def save_device_mqtt_cache(serial: str, state: dict):
    data = _load()
    data.setdefault("_mqtt_cache", {})[serial] = state
    _save(data)


def get_device_mqtt_cache(serial: str) -> dict:
    return _load().get("_mqtt_cache", {}).get(serial, {})


def get_owned_logins() -> set:
    """Mosquitto logins this app created. Only these may be changed or removed
    by the app. The first time this is read, every existing device's login is
    taken as ours (they were all created by Auto Setup or Add Device)."""
    data = _load()
    if "_owned_logins" not in data:
        data["_owned_logins"] = sorted({d.get("mqtt_user") for d in data.get("devices", {}).values() if d.get("mqtt_user")})
        _save(data)
    return set(data["_owned_logins"])


def add_owned_login(username: str) -> None:
    owned = get_owned_logins()
    if username not in owned:
        data = _load()
        data["_owned_logins"] = sorted(owned | {username})
        _save(data)


def remove_owned_login(username: str) -> None:
    owned = get_owned_logins()
    if username in owned:
        data = _load()
        data["_owned_logins"] = sorted(owned - {username})
        _save(data)


def get_alerts_active(serial: str) -> list:
    """Device alerts that were active when last saved (see devices._check_and_fire_alerts)."""
    return list(_load().get("_alerts_active", {}).get(serial, []))


def save_alerts_active(serial: str, alerts) -> None:
    data = _load()
    data.setdefault("_alerts_active", {})[serial] = sorted(alerts)
    _save(data)


def get_alert_last_fired(serial: str) -> dict:
    return _load().get("_alert_last_fired", {}).get(serial, {})


def save_alert_last_fired(serial: str, alert: str, ts: float):
    data = _load()
    fired = data.setdefault("_alert_last_fired", {}).setdefault(serial, {})
    fired[alert] = ts
    _save(data)


def get_device_feeding_plans(serial: str) -> list:
    return _load().get("_feeding_plans", {}).get(serial, [])


def occurrence_skipped(plan: dict, ts_s: float) -> bool:
    """True while a plan is skipped (the Petlibro app's per-plan skipEndTime,
    epoch ms, OBSERVED): every occurrence before that moment does not run."""
    end = plan.get("skipEndTime")
    return isinstance(end, (int, float)) and ts_s * 1000 < end


def schedules_paused(serial: str) -> bool:
    return bool(get_devices().get(serial, {}).get("schedules_paused"))


def get_active_feeding_plans(serial: str) -> list:
    """Stored plans, or none at all while the device's schedules are paused.
    Everything that acts on the schedule (push to the feeder, next meal, missed
    feed alert, clock hold) uses this; the editor keeps showing stored plans."""
    return [] if schedules_paused(serial) else get_device_feeding_plans(serial)


_KEEP = object()


def save_device_feeding_plans(serial: str, plans: list, tz_basis=_KEEP):
    """Store a device's plans. tz_basis ({"tz", "offset", "at", ...}) records the
    timezone and UTC offset the plans' UTC executionTime values were computed for, so
    they can be shifted when that offset changes (daylight saving). None clears it
    (conversion basis unknown: no automatic shifting); leaving it out keeps it."""
    data = _load()
    data.setdefault("_feeding_plans", {})[serial] = plans
    if tz_basis is None:
        data.get("_feeding_plans_tz", {}).pop(serial, None)
    elif tz_basis is not _KEEP:
        data.setdefault("_feeding_plans_tz", {})[serial] = tz_basis
    _save(data)


def plan_days_migrated() -> bool:
    """True once stored plan weekdays have been converted to UTC (issue #28)."""
    return bool(_load().get("_plan_days_utc"))


def mark_plan_days_migrated():
    data = _load()
    data["_plan_days_utc"] = True
    _save(data)


def get_feeding_plans_tz_basis(serial: str) -> dict | None:
    return _load().get("_feeding_plans_tz", {}).get(serial)


def set_feeding_plans_tz_basis(serial: str, tz_basis: dict):
    data = _load()
    data.setdefault("_feeding_plans_tz", {})[serial] = tz_basis
    _save(data)


def get_ha_plan_ids(serial: str) -> list:
    """Plan ids whose Home Assistant entities were last published for a device, so a
    plan deleted while the add-on was stopped still has its entities removed."""
    return list(_load().get("_ha_plan_ids", {}).get(serial, []))


def set_ha_plan_ids(serial: str, plan_ids: list):
    data = _load()
    ids = data.setdefault("_ha_plan_ids", {})
    if plan_ids:
        ids[serial] = list(plan_ids)
    else:
        ids.pop(serial, None)
    _save(data)


# ── Feeder activity log ───────────────────────────────────────────────────────

def log_feeder_event(serial: str, event_type: str, portions: int = 0, extra: dict | None = None):
    """Append a timestamped feeder event. event_type: 'food_dispensed' | 'pet_eating'."""
    import time as _time
    now_ms = int(_time.time() * 1000)
    entry = {"ts": now_ms, "type": event_type, "portions": portions}
    if extra:
        entry.update(extra)
    data = _load()
    log = data.setdefault("_feeder_log", {}).setdefault(serial, [])
    # Deduplicate RFID-attributed eating sessions: skip if a pet_eating entry with the
    # same rfid_tag already exists within the last 120 seconds (door + RFID both fire).
    if event_type == "pet_eating" and entry.get("rfid_tag"):
        cutoff = now_ms - 120_000
        for prev in reversed(log):
            if prev.get("ts", 0) < cutoff:
                break
            if prev.get("type") == "pet_eating" and prev.get("rfid_tag") == entry["rfid_tag"]:
                return
    log.append(entry)
    if len(log) > 200:
        data["_feeder_log"][serial] = log[-200:]
    _save(data)


def get_feeder_log(serial: str, limit: int = 60) -> list:
    """Return feeder events newest-first."""
    entries = _load().get("_feeder_log", {}).get(serial, [])
    return list(reversed(entries[-limit:]))


def litter_visits_today(serial: str) -> int:
    """Litter box visits since local midnight."""
    today = datetime.date.today()
    return sum(1 for e in _load().get("_feeder_log", {}).get(serial, [])
               if e.get("type") == "litter_visit" and datetime.date.fromtimestamp(e.get("ts", 0) / 1000) == today)


def log_fountain_event(serial: str, event_type: str, grams: float = 0, extra: dict | None = None):
    """Append a timestamped fountain event. event_type: 'drink'."""
    import time as _time
    now_ms = int(_time.time() * 1000)
    entry = {"ts": now_ms, "type": event_type, "grams": round(grams, 1)}
    if extra:
        entry.update(extra)
    data = _load()
    log = data.setdefault("_fountain_log", {}).setdefault(serial, [])
    log.append(entry)
    if len(log) > 500:
        data["_fountain_log"][serial] = log[-500:]
    _save(data)


def get_fountain_log(serial: str, limit: int = 60) -> list:
    """Return fountain events newest-first."""
    entries = _load().get("_fountain_log", {}).get(serial, [])
    return list(reversed(entries[-limit:]))


# ── Intake tracking ──────────────────────────────────────────────────────────

def record_intake(serial: str, grams: float):
    """Accumulate water consumption grams for today."""
    today = datetime.date.today().isoformat()
    data = _load()
    intake = data.setdefault("intake", {})
    serial_intake = intake.setdefault(serial, {})
    serial_intake[today] = round(serial_intake.get(today, 0.0) + grams, 1)
    # Prune entries older than 30 days
    cutoff = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    intake[serial] = {d: v for d, v in serial_intake.items() if d >= cutoff}
    _save(data)


def get_intake_today(serial: str) -> float:
    today = datetime.date.today().isoformat()
    return _load().get("intake", {}).get(serial, {}).get(today, 0.0)


def get_intake_history(serial: str, days: int = 7) -> list:
    """Return list of {date, grams} for the last N days, today first."""
    data = _load()
    serial_intake = data.get("intake", {}).get(serial, {})
    result = []
    for i in range(days):
        d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        result.append({"date": d, "grams": round(serial_intake.get(d, 0.0), 1)})
    return result


def get_fountain_pet_intake_today(serial: str) -> dict:
    """Return {pet_id: {"grams": float, "visits": int, "duration_secs": int}}
    for today's RFID-confirmed drinks on this fountain (Dockstream RFID Smart
    Fountain). Uses the same local-day boundary as record_intake/get_intake_today."""
    today = datetime.date.today().isoformat()
    entries = _load().get("_fountain_log", {}).get(serial, [])
    result: dict = {}
    for e in entries:
        if e.get("type") != "drink" or not e.get("pet_id"):
            continue
        entry_date = datetime.datetime.fromtimestamp(e.get("ts", 0) / 1000).date().isoformat()
        if entry_date != today:
            continue
        agg = result.setdefault(e["pet_id"], {"grams": 0.0, "visits": 0, "duration_secs": 0})
        agg["grams"] += e.get("grams", 0)
        agg["visits"] += 1
        agg["duration_secs"] += e.get("duration_secs") or 0
    for agg in result.values():
        agg["grams"] = round(agg["grams"], 1)
    return result


# ── Per-pet activity (pet page log + Home Assistant pet devices, issue #26) ──

def pet_events(pet_id: str, data: dict | None = None) -> list:
    """Every logged feeder and fountain event that belongs to this pet, oldest
    first, each with "serial" and "device_name" added. The one place the
    matching rules live, so the pet page and Home Assistant always agree:
    - feeder entries: tagged with this pet, or with its RFID tag, or a
      pet_eating visit on a feeder that has only this pet linked;
    - fountain entries: RFID-confirmed drinks only (an untagged weight drop is
      never attributed, even with one pet), then the same three rules."""
    data = data if data is not None else _load()
    pet = data.get("pets", {}).get(pet_id, {})
    pet_rfid = str(pet.get("rfid_tag")) if pet.get("rfid_tag") else None
    events = []
    for serial, cfg in data.get("devices", {}).items():
        pet_ids = cfg.get("pet_ids", [])
        if pet_id not in pet_ids:
            continue
        sole_pet = len(pet_ids) == 1
        name = cfg.get("name") or serial[:8]
        for entry in data.get("_feeder_log", {}).get(serial, []):
            entry_rfid = str(entry.get("rfid_tag")) if entry.get("rfid_tag") else None
            if (entry.get("pet_id") == pet_id
                    or (pet_rfid and entry_rfid == pet_rfid)
                    or (sole_pet and entry.get("type") == "pet_eating")):
                events.append({**entry, "serial": serial, "device_name": name})
        if cfg.get("device_type", "").startswith("dockstream"):
            for entry in data.get("_fountain_log", {}).get(serial, []):
                entry_rfid = str(entry.get("rfid_tag")) if entry.get("rfid_tag") else None
                if not entry_rfid:
                    continue
                if (entry.get("pet_id") == pet_id
                        or (pet_rfid and entry_rfid == pet_rfid)
                        or sole_pet):
                    events.append({**entry, "serial": serial, "device_name": name})
    events.sort(key=lambda e: e.get("ts", 0))
    return events


def pet_activity_summary(pet_id: str, data: dict | None = None, today: datetime.date | None = None) -> dict:
    """Today's totals and the latest drink and meal visit for one pet, from
    pet_events(). Today is the local day, the same boundary as the fountain
    intake totals. Water is in mL (1 g of water = 1 mL)."""
    today = today or datetime.date.today()
    s = {"water_today": 0.0, "drinks_today": 0, "drinking_time_today": 0,
         "last_drink": None, "last_drink_amount": None,
         "eating_visits_today": 0, "eating_time_today": 0,
         "last_eating": None, "last_eating_duration": None}
    for e in pet_events(pet_id, data):
        ts = e.get("ts", 0)
        is_today = datetime.datetime.fromtimestamp(ts / 1000).date() == today
        secs = int(e.get("duration_secs") or 0)
        if e.get("type") == "drink":
            s["last_drink"] = ts // 1000
            s["last_drink_amount"] = round(e.get("grams", 0), 1)
            if is_today:
                s["water_today"] += e.get("grams", 0)
                s["drinks_today"] += 1
                s["drinking_time_today"] += secs
        elif e.get("type") == "pet_eating":
            s["last_eating"] = ts // 1000
            s["last_eating_duration"] = secs
            if is_today:
                s["eating_visits_today"] += 1
                s["eating_time_today"] += secs
    s["water_today"] = round(s["water_today"], 1)
    return s


# ── Custom display icons ──────────────────────────────────────────────────────

MAX_CUSTOM_ANIMATIONS = 20


def get_custom_animations() -> list:
    """Saved LED animations [{id, name, interval, frames}]; frames are lists of 7 ints."""
    return list(_load().get("_custom_animations", []))


def save_custom_animation(name: str, frames: list, interval: int, anim_id: int | None = None) -> int | None:
    """Create a saved animation, or update the one with anim_id. Returns its id,
    or None if updating an id that does not exist or the library is full."""
    data = _load()
    anims = data.setdefault("_custom_animations", [])
    entry = {"name": name[:32] or "Animation", "interval": max(1, min(10, int(interval))),
             "frames": [[int(v) for v in f] for f in frames]}
    if anim_id is not None:
        for a in anims:
            if a["id"] == anim_id:
                a.update(entry)
                _save(data)
                return anim_id
        return None
    if len(anims) >= MAX_CUSTOM_ANIMATIONS:
        return None
    new_id = max((a.get("id", 0) for a in anims), default=0) + 1
    anims.append({"id": new_id, **entry})
    _save(data)
    return new_id


def delete_custom_animation(anim_id: int) -> bool:
    data = _load()
    anims = data.get("_custom_animations", [])
    kept = [a for a in anims if a["id"] != anim_id]
    if len(kept) == len(anims):
        return False
    data["_custom_animations"] = kept
    _save(data)
    return True


def get_custom_icons() -> list:
    """Return list of saved custom icons [{id, name, rows}]."""
    return list(_load().get("_custom_icons", []))


def save_custom_icon(name: str, rows: list) -> int:
    """Create a new custom icon. Returns its new id. Max 12 icons (oldest pruned)."""
    data = _load()
    icons = data.setdefault("_custom_icons", [])
    max_id = max((ic.get("id", 99) for ic in icons), default=99)
    new_id = max_id + 1
    icons.append({"id": new_id, "name": name[:32], "rows": [int(r) for r in rows[:5]]})
    if len(icons) > 12:
        icons[:] = icons[-12:]
    _save(data)
    return new_id


def update_custom_icon(icon_id: int, name: str, rows: list) -> bool:
    """Update name and rows of an existing icon. Returns False if not found."""
    data = _load()
    for ic in data.get("_custom_icons", []):
        if ic["id"] == icon_id:
            ic["name"] = name[:32]
            ic["rows"] = [int(r) for r in rows[:5]]
            _save(data)
            return True
    return False


def delete_custom_icon(icon_id: int) -> bool:
    """Delete an icon by id. Returns False if not found."""
    data = _load()
    icons = data.get("_custom_icons", [])
    new_icons = [ic for ic in icons if ic["id"] != icon_id]
    if len(new_icons) == len(icons):
        return False
    data["_custom_icons"] = new_icons
    _save(data)
    return True
