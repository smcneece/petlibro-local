"""Home Assistant MQTT Discovery integration.

Publishes discovery configs, availability, and state to HA's MQTT integration.
HA auto-creates entities that appear in automations, dashboards, and voice assistants.

Discovery docs: https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery
Naming standard: https://developers.home-assistant.io/docs/core/entity/#entity-naming
"""

import datetime
import json
import logging
import math
import time

import luma
import polar_control
import water_level

_LOGGER = logging.getLogger(__name__)

_DISCOVERY_PREFIX = "homeassistant"
_STATE_PREFIX     = "petlibro_local"
_MANUFACTURER     = "PetLibro"

_MODEL_NAMES = {
    "dockstream":           "Dockstream Smart Fountain",
    "dockstream2":          "Dockstream 2 Smart Fountain",
    "dockstream2_cordless": "Dockstream 2 Cordless Fountain",
    "dockstream_rfid":      "Dockstream RFID Smart Fountain",
    "one_rfid":             "One RFID Smart Feeder",
    "granary":              "Granary Smart Feeder",
    "polar":                "Polar Wet Food Feeder",
    "luma":                 "Luma Smart Litter Box",
}

_FOUNTAIN_TYPES = {"dockstream", "dockstream2", "dockstream2_cordless", "dockstream_rfid"}
# The 2.5 L Dockstream (PLWF105) never reports waterStopSwitch and ignores it when sent
# (issue #50, firmware 1.1.11), so it gets no pump switch.
NO_PUMP_SWITCH = {"dockstream"}

# Built-in icon names — keep in sync with display_matrix.ICON_FRAMES keys.
# "None" (id 0) means revert to text mode. -1 = custom frame (salute etc.)
_ICON_NAMES: dict[str, int] = {
    "None": 0,
    "Heart": 5,
    "Dog": 6,
    "Cat": 7,
    "Elk": 8,
    "Petlibro Salute": -1,
}
_ICON_IDS: dict[int, str] = {v: k for k, v in _ICON_NAMES.items()}

# Home Assistant's MQTT select treats a state payload of "None" as "reset to
# unknown", so an option literally named "None" can never be shown as the
# current state (the entity just reads "unknown"). These are the labels used in
# the option lists and state topics instead; the old "None" is still accepted
# as a command (anything that is not a known icon or animation means "stop").
NO_ICON_LABEL = "No icon"
NO_ANIMATION_LABEL = "No animation"

# Frames for icons with id -1 (custom frames, not stored in display_matrix)
_CUSTOM_FRAMES: dict[str, list] = {
    "Petlibro Salute": [0, 128 << 7, 128 << 7, 448 << 7, 480 << 7, 224 << 7, 0],
}

# The Icon Editor's "stock preset" quick-start frames (modal-icon-editor.js's
# ICON_PRESETS, "Heart (stock)"/"Dog (stock)"/"Cat (stock)"/"Elk (stock)")
# are send-only, never persisted as a saved custom icon, but sending one
# still writes its name into display_icon_name so this select's state topic
# reflects what's actually showing. That name has to be a registered valid
# option here too, or HA logs "Invalid option for select..." every time one
# gets sent (a real bug, caught 2026-09-11).
_STOCK_PRESET_NAMES = ["Heart (stock)", "Dog (stock)", "Cat (stock)", "Elk (stock)"]
# These are no longer offered as separate options (they duplicated Heart, Dog,
# Cat and Elk in the dropdown); a stock preset sent from the Icon Editor is
# reported as its plain built-in name instead, see publish_state.


def animation_option_names() -> list[str]:
    """"None" (stop, back to the saved text) plus the built-in animations and
    the user's saved ones, in that order, without duplicates."""
    import animations
    import storage
    names = [NO_ANIMATION_LABEL]
    for n in [p["name"] for p in animations.PRESETS] + [a["name"] for a in storage.get_custom_animations()]:
        if n not in names:
            names.append(n)
    return names


# ── Topic helpers ──────────────────────────────────────────────────────────

def avail_topic(serial: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/availability"

def state_topic(serial: str, key: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/{key}/state"

def cmd_topic(serial: str, key: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/{key}/set"

def _oid(serial: str, key: str) -> str:
    """Globally unique ID — full serial keeps it collision-free."""
    return f"petlibro_{serial}_{key}"

def _obj_id(serial: str, key: str) -> str:
    """Stable object_id — overrides HA's user entity-ID format so IDs never change
    even if the user renames the device or adjusts their naming preference. The full
    serial: two devices of one model share the first 8 characters (two WF030103...
    fountains got low_water and low_water_2)."""
    return f"petlibro_{serial.lower()}_{key}"

def _disc_topic(component: str, serial: str, key: str) -> str:
    return f"{_DISCOVERY_PREFIX}/{component}/{_oid(serial, key)}/config"


# ── Device block ───────────────────────────────────────────────────────────

def _device_block(serial: str, cfg: dict, state: dict) -> dict:
    device_type = cfg.get("device_type", "")
    block = {
        "identifiers":  [f"petlibro_local_{serial}"],
        "name":         cfg.get("name") or serial[:8],
        "manufacturer": _MANUFACTURER,
        "model":        _MODEL_NAMES.get(device_type, device_type),
    }
    if cfg.get("room"):
        block["suggested_area"] = cfg["room"]
    if state.get("softwareVersion"):
        block["sw_version"] = state["softwareVersion"]
    if state.get("hardwareVersion"):
        block["hw_version"] = state["hardwareVersion"]
    return block


# ── Entity config builder ──────────────────────────────────────────────────

def _base(serial: str, cfg: dict, state: dict) -> dict:
    return {
        "has_entity_name":       True,
        "availability_topic":    avail_topic(serial),
        "payload_available":     "online",
        "payload_not_available": "offline",
        "device":                _device_block(serial, cfg, state),
    }


FILTER_LIFE_MAX_DAYS = 365   # same limit as the Maintenance tab
# Last Feed Result states (issue #24)
FEED_RESULTS = ("OK", "Short", "Failed", "Busy")
FEED_BUSY_ERROR = 2002   # OBSERVED: a Feed Now sent while a dispense is running is refused with this


def _granary_power_confirmed(serial: str, cfg: dict) -> bool:
    from device_types.feeders import granary as _granary
    return _granary.power_confirmed({**cfg, "serial": serial})


def _granary_is_air(serial: str, cfg: dict) -> bool:
    from device_types.feeders import granary as _granary
    return _granary.is_air({**cfg, "serial": serial})


def feed_result(data: dict, now: float) -> dict:
    """Summary of a finished GRAIN_OUTPUT_EVENT (GRAIN_END) for the Last Feed Result
    entity. Busy: refused because the feeder was already dispensing (nothing lost,
    the running feed carries on). OK: everything asked for came out. Short: some.
    Failed: none, for any other reason."""
    def num(v):
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    actual, expected, err = num(data.get("actualGrainNum")), num(data.get("expectGrainNum")), num(data.get("errorCode"))
    if err == FEED_BUSY_ERROR:
        result = "Busy"
    elif actual is not None and expected is not None and actual >= expected:
        result = "OK"
    elif actual:
        result = "Short"
    else:
        result = "Failed"
    kind = data.get("type")
    return {
        "result": result,
        "portions_dispensed": actual,
        "portions_requested": expected,
        "error_code": err,
        "source": "scheduled" if kind == 1 else "manual" if kind in (2, 3) else None,   # 3: the feeder's own button
        "plan_id": data.get("planId"),
        "time": datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc).isoformat(),
    }
# Fountain useWaterType, the same choices as the Overview tab
FLOW_MODES = {0: "Continuous", 1: "Intermittent", 2: "Smart"}


def flow_mode_options(device_type: str, state: dict) -> list[str]:
    """Smart is the Cordless's radar mode, so the other fountains don't offer it
    (issue #50). One already set to it keeps it listed, so its state stays valid."""
    return [label for n, label in FLOW_MODES.items()
            if n != 2 or device_type == "dockstream2_cordless" or state.get("useWaterType") == 2]


FLOW_LIMITS = {"useWaterDuration": 60, "useWaterInterval": 120}
_HHMM = __import__("re").compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def fountain_low_water(state: dict, cfg: dict):
    """True below the fountain's low-water level (the same check the alert uses),
    None when there is no reading."""
    return water_level.is_low(state, cfg)


def cleaning_days_left(cfg: dict, now: float | None = None):
    """Days until cleaning is due, rounded up (negative once overdue), or None."""
    last = cfg.get("last_cleaned_ts")
    if not isinstance(last, (int, float)) or isinstance(last, bool):
        return None
    now = time.time() if now is None else now
    interval = cfg.get("cleaning_interval_days", 30)
    return math.ceil((last / 1000 + interval * 86400 - now) / 86400)


# Feeder maintenance jobs in Home Assistant (issue #51), the same as the record
# buttons on the Maintenance tab:
# button key, button name, saved date, days sensor key, sensor name, interval, default days, icon
FEEDER_MAINT_TYPES = ("one_rfid", "granary")
FEEDER_MAINT = (
    ("food_refilled", "Food Refilled", "last_food_refill_ts",
     "food_refill_days", "Food Refill Days Remaining", "food_refill_interval_days", 14, "mdi:silo-outline"),
    ("desiccant_replaced", "Desiccant Replaced", "last_desiccant_ts",
     "desiccant_days", "Desiccant Days Remaining", "desiccant_life_days", 14, "mdi:air-filter"),
    ("bowl_cleaned", "Bowl Cleaned", "last_bowl_cleaned_ts",
     "bowl_days", "Bowl Cleaning Days Remaining", "bowl_cleaning_interval_days", 7, "mdi:bowl-outline"),
    ("housing_cleaned", "Housing Cleaned", "last_housing_cleaned_ts",
     "housing_days", "Housing Cleaning Days Remaining", "housing_cleaning_interval_days", 30, "mdi:spray-bottle"),
)
FEEDER_MAINT_FIELDS = {row[0]: row[2] for row in FEEDER_MAINT}


def feeder_maint_days(cfg: dict, now: float | None = None) -> dict:
    """Days left per sensor key, rounded up and never below 0. A job that was never
    recorded is left out, so its sensor stays empty."""
    now = time.time() if now is None else now
    out = {}
    for _, _, field, key, _, interval_field, default, _ in FEEDER_MAINT:
        last = cfg.get(field)
        if not isinstance(last, (int, float)) or isinstance(last, bool) or not last:
            continue
        interval = cfg.get(interval_field, default)
        out[key] = max(0, math.ceil(interval - (now - last / 1000) / 86400))
    return out


# Most portions one Feed Now may ask for, by device type (the web UI uses the same:
# Granary 12, issue #14; One RFID 12 like the Petlibro app, PR #36).
MAX_FEED_PORTIONS = {"granary": 12, "one_rfid": 12}


def max_feed_portions(device_type: str) -> int:
    return MAX_FEED_PORTIONS.get(device_type, 5)


def feed_portions(cfg: dict) -> int:
    """The Feed Now portions saved for a device, clamped to its limit (default 1)."""
    try:
        n = int(cfg.get("ha_feed_portions") or 1)
    except (TypeError, ValueError):
        n = 1
    return max(1, min(max_feed_portions(cfg.get("device_type", "")), n))


# Feeder alert conditions as Home Assistant problem binary_sensors (PR #21,
# MikeFez), so automations can use them directly, the same way the fountain has
# Low Water and Cleaning Overdue. Driven by each device module's ALERT_MESSAGES,
# so a new feeder alert only needs a name and icon here.
#
# 'offline' is not exposed: every entity shares the device availability topic,
# so it would read 'unavailable' exactly when it should be on. HA already shows
# offline as the whole device going unavailable.
_ALERT_SENSOR_TYPES = ("one_rfid", "granary", "luma")
_ALERT_SENSOR_META = {
    "food_low":        ("Low Food",             "mdi:food-off-outline"),
    "food_refill_due": ("Food Refill Due",      "mdi:silo-outline"),
    "desiccant_due":   ("Desiccant Due",        "mdi:air-filter"),
    "bowl_due":        ("Bowl Cleaning Due",    "mdi:bowl-outline"),
    "housing_due":     ("Housing Cleaning Due", "mdi:spray-bottle-outline"),
    "battery_low":     ("Backup Battery Low",   "mdi:battery-alert"),
    "power_battery":   ("On Battery Power",     "mdi:power-plug-off"),
    "door_jam":        ("Food Door Jammed",     "mdi:door-closed-lock"),
    "waste_full":      ("Waste Bin Full",       "mdi:delete-alert"),
    "waste_missing":   ("Waste Bin Missing",    "mdi:delete-off"),
    "litter_low":      ("Low Litter",           "mdi:grain"),
    "litter_fault":    ("Fault",                "mdi:alert-circle-outline"),
    "filter_due":      ("Filter Due",           "mdi:air-filter"),
}


def alert_sensor_keys(serial: str, cfg: dict) -> list[str]:
    """Alert sensors this feeder gets, in a stable order: the keys its module
    defines (the Granary has no food door, so no Food Door Jammed). The camera
    Granary gets no On Battery Power, the same as On AC Power, because its power
    readings aren't confirmed."""
    device_type = cfg.get("device_type", "")
    if device_type not in _ALERT_SENSOR_TYPES:
        return []
    import device_types as _device_types
    mod = _device_types.get(device_type)
    if not mod:
        return []
    keys = [k for k in _ALERT_SENSOR_META if k in getattr(mod, "ALERT_MESSAGES", {})]
    if device_type == "granary" and not _granary_power_confirmed(serial, cfg):
        keys = [k for k in keys if k != "power_battery"]
    return keys


def _e(serial: str, key: str, b: dict, extra: dict) -> dict:
    """Merge base with stable unique_id + object_id and entity-specific fields."""
    return {**b, "unique_id": _oid(serial, key), "object_id": _obj_id(serial, key), **extra}


def _entity_configs(serial: str, cfg: dict, state: dict, extra_icon_names: list[str] | None = None) -> list[tuple[str, str, dict]]:
    """Return [(component, key, discovery_config), ...] for all entities of this device."""
    device_type = cfg.get("device_type", "")
    b = _base(serial, cfg, state)
    entities: list[tuple[str, str, dict]] = []

    # ── Shared (all device types) ─────────────────────────────────────────
    entities.append(("sensor", "rssi", _e(serial, "rssi", b, {
        "name":                "Signal Strength",
        "state_topic":         state_topic(serial, "rssi"),
        "unit_of_measurement": "dBm",
        "device_class":        "signal_strength",
        "state_class":         "measurement",
        "entity_category":     "diagnostic",
    })))

    entities.append(("sensor", "firmware", _e(serial, "firmware", b, {
        "name":            "Firmware Version",
        "state_topic":     state_topic(serial, "firmware"),
        "entity_category": "diagnostic",
    })))

    entities.append(("sensor", "hardware", _e(serial, "hardware", b, {
        "name":            "Hardware Version",
        "state_topic":     state_topic(serial, "hardware"),
        "entity_category": "diagnostic",
    })))

    # Seconds the device's own clock is behind real time (negative = ahead),
    # measured from each heartbeat's timestamp. The add-on pushes a correction
    # on its own when this exceeds ~30s, so it normally sits near zero.
    entities.append(("sensor", "clock_offset", _e(serial, "clock_offset", b, {
        "name":                "Clock Offset",
        "state_topic":         state_topic(serial, "clock_offset"),
        "unit_of_measurement": "s",
        "state_class":         "measurement",
        "entity_category":     "diagnostic",
        "icon":                "mdi:clock-alert-outline",
    })))

    # ── Fountain ──────────────────────────────────────────────────────────
    if device_type in _FOUNTAIN_TYPES:
        entities.append(("sensor", "water_level", _e(serial, "water_level", b, {
            "name":                "Water Level",
            "state_topic":         state_topic(serial, "water_level"),
            "unit_of_measurement": "mL",
            # Stored volume: Home Assistant can show it in fl. oz. (pick the unit in the
            # entity's settings) while the history stays in mL.
            "device_class":        "volume_storage",
            "state_class":         "measurement",
            "icon":                "mdi:cup-water",
        })))

        entities.append(("sensor", "last_drink", _e(serial, "last_drink", b, {
            "name":         "Last Drink",
            "state_topic":  state_topic(serial, "last_drink"),
            "device_class": "timestamp",
            "icon":         "mdi:cup-water",
        })))

        entities.append(("sensor", "filter_days", _e(serial, "filter_days", b, {
            "name":                "Filter Days Remaining",
            "state_topic":         state_topic(serial, "filter_days"),
            "unit_of_measurement": "d",
            "device_class":        "duration",
            "state_class":         "measurement",
            "entity_category":     "diagnostic",
        })))

        # waterStopSwitch=0 → pump running (ON), =1 → pump stopped (OFF)
        if device_type not in NO_PUMP_SWITCH:
            entities.append(("switch", "pump", _e(serial, "pump", b, {
                "name":          "Pump",
                "state_topic":   state_topic(serial, "pump"),
                "command_topic": cmd_topic(serial, "pump"),
                "payload_on":    "ON",
                "payload_off":   "OFF",
                "icon":          "mdi:water-pump",
            })))

        entities.append(("switch", "light", _e(serial, "light", b, {
            "name":          "Light",
            "state_topic":   state_topic(serial, "light"),
            "command_topic": cmd_topic(serial, "light"),
            "payload_on":    "ON",
            "payload_off":   "OFF",
            "icon":          "mdi:lightbulb",
        })))

        if device_type == "dockstream2_cordless":
            entities.append(("sensor", "battery", _e(serial, "battery", b, {
                "name":                "Battery",
                "state_topic":         state_topic(serial, "battery"),
                "unit_of_measurement": "%",
                "device_class":        "battery",
                "state_class":         "measurement",
            })))
            # batteryState CHARGING / CHARGED (seen in a capture); DISCHARGING
            # is the cloud integration's name for running on the battery.
            entities.append(("binary_sensor", "charging", _e(serial, "charging", b, {
                "name":         "Charging",
                "state_topic":  state_topic(serial, "charging"),
                "device_class": "battery_charging",
                "payload_on":   "ON",
                "payload_off":  "OFF",
            })))
            entities.append(("binary_sensor", "on_ac_power", _e(serial, "on_ac_power", b, {
                "name":         "On AC Power",
                "state_topic":  state_topic(serial, "on_ac_power"),
                "device_class": "plug",
                "payload_on":   "ON",
                "payload_off":  "OFF",
            })))
            entities.append(("binary_sensor", "pet_detected", _e(serial, "pet_detected", b, {
                "name":         "Pet Detected",
                "state_topic":  state_topic(serial, "pet_detected"),
                "device_class": "occupancy",
                "payload_on":   "ON",
                "payload_off":  "OFF",
                "icon":         "mdi:cat",
            })))

        # issue #22: the app's own maintenance and intake numbers, for automations
        entities.append(("binary_sensor", "low_water", _e(serial, "low_water", b, {
            "name":         "Low Water",
            "state_topic":  state_topic(serial, "low_water"),
            "device_class": "problem",
            "payload_on":   "ON",
            "payload_off":  "OFF",
            "icon":         "mdi:water-alert",
        })))
        entities.append(("sensor", "intake_today", _e(serial, "intake_today", b, {
            "name":                "Today's Water Consumption",
            "state_topic":         state_topic(serial, "intake_today"),
            "unit_of_measurement": "mL",
            "device_class":        "volume",
            "state_class":         "total",
            "icon":                "mdi:cup-water",
        })))
        entities.append(("sensor", "intake_yesterday", _e(serial, "intake_yesterday", b, {
            "name":                "Yesterday's Water Consumption",
            "state_topic":         state_topic(serial, "intake_yesterday"),
            "unit_of_measurement": "mL",
            "device_class":        "volume",
            "icon":                "mdi:cup-water",
        })))
        entities.append(("sensor", "cleaning_days", _e(serial, "cleaning_days", b, {
            "name":                "Cleaning Days Remaining",
            "state_topic":         state_topic(serial, "cleaning_days"),
            "unit_of_measurement": "d",
            "device_class":        "duration",
            "state_class":         "measurement",
            "entity_category":     "diagnostic",
        })))
        entities.append(("binary_sensor", "cleaning_due", _e(serial, "cleaning_due", b, {
            "name":         "Cleaning Overdue",
            "state_topic":  state_topic(serial, "cleaning_due"),
            "device_class": "problem",
            "payload_on":   "ON",
            "payload_off":  "OFF",
        })))
        entities.append(("button", "mark_cleaned", _e(serial, "mark_cleaned", b, {
            "name":          "Mark Cleaned",
            "command_topic": cmd_topic(serial, "mark_cleaned"),
            "payload_press": "PRESS",
            "icon":          "mdi:spray-bottle",
        })))
        entities.append(("button", "reset_filter", _e(serial, "reset_filter", b, {
            "name":          "Reset Filter",
            "command_topic": cmd_topic(serial, "reset_filter"),
            "payload_press": "PRESS",
            "icon":          "mdi:air-filter",
        })))
        entities.append(("number", "filter_life", _e(serial, "filter_life", b, {
            "name":                "Filter Life",
            "state_topic":         state_topic(serial, "filter_life"),
            "command_topic":       cmd_topic(serial, "filter_life"),
            "min":                 1,
            "max":                 FILTER_LIFE_MAX_DAYS,
            "step":                1,
            "mode":                "box",
            "unit_of_measurement": "d",
            "entity_category":     "config",
            "icon":                "mdi:air-filter",
        })))

        # issue #22 phase 2: light schedule, flow mode, last drinker
        entities.append(("switch", "light_schedule", _e(serial, "light_schedule", b, {
            "name":          "Light Schedule",
            "state_topic":   state_topic(serial, "light_schedule"),
            "command_topic": cmd_topic(serial, "light_schedule"),
            "payload_on":    "ON",
            "payload_off":   "OFF",
            "entity_category": "config",   # with the light times, under Configuration
            "icon":          "mdi:lightbulb-auto",
        })))
        for key, name in (("light_on_time", "Light On Time"), ("light_off_time", "Light Off Time")):
            # Home Assistant's MQTT integration has no time entity, so a text box
            # that only takes HH:MM (24-hour, local time)
            entities.append(("text", key, _e(serial, key, b, {
                "name":            name,
                "state_topic":     state_topic(serial, key),
                "command_topic":   cmd_topic(serial, key),
                "min":             5,
                "max":             5,
                "pattern":         "^([01][0-9]|2[0-3]):[0-5][0-9]$",
                "entity_category": "config",
                "icon":            "mdi:clock-outline",
            })))
        entities.append(("select", "flow_mode", _e(serial, "flow_mode", b, {
            "name":            "Flow Mode",
            "state_topic":     state_topic(serial, "flow_mode"),
            "command_topic":   cmd_topic(serial, "flow_mode"),
            "options":         flow_mode_options(device_type, state),
            "entity_category": "config",
            "icon":            "mdi:water-sync",
        })))
        for key, name, field, hi in (("flow_on_minutes", "Intermittent On Duration", "useWaterDuration", 60),
                                     ("flow_off_minutes", "Intermittent Off Interval", "useWaterInterval", 120)):
            entities.append(("number", key, _e(serial, key, b, {
                "name":                name,
                "state_topic":         state_topic(serial, key),
                "command_topic":       cmd_topic(serial, key),
                "min":                 1,
                "max":                 hi,
                "step":                1,
                "mode":                "box",
                "unit_of_measurement": "min",
                "entity_category":     "config",
                "icon":                "mdi:timer-outline",
            })))
        if device_type == "dockstream_rfid":
            entities.append(("sensor", "last_drinker", _e(serial, "last_drinker", b, {
                "name":  "Last Drink By",
                "state_topic": state_topic(serial, "last_drinker"),
                "icon":  "mdi:cat",
            })))

    # ── Feeder ────────────────────────────────────────────────────────────
    elif device_type == "one_rfid":
        entities.append(("sensor", "battery", _e(serial, "battery", b, {
            "name":                "Battery",
            "state_topic":         state_topic(serial, "battery"),
            "unit_of_measurement": "%",
            "device_class":        "battery",
            "state_class":         "measurement",
        })))

        entities.append(("binary_sensor", "on_ac_power", _e(serial, "on_ac_power", b, {
            "name":         "On AC Power",
            "state_topic":  state_topic(serial, "on_ac_power"),
            "device_class": "plug",
            "payload_on":   "ON",
            "payload_off":  "OFF",
        })))

        entities.append(("sensor", "last_fed", _e(serial, "last_fed", b, {
            "name":         "Last Fed",
            "state_topic":  state_topic(serial, "last_fed"),
            "device_class": "timestamp",
        })))

        entities.append(("sensor", "last_eating_duration", _e(serial, "last_eating_duration", b, {
            "name":                "Last Eating Duration",
            "state_topic":         state_topic(serial, "last_eating_duration"),
            "unit_of_measurement": "s",
            "device_class":        "duration",
            "state_class":         "measurement",
            "icon":                "mdi:timer",
        })))

        entities.append(("sensor", "next_meal", _e(serial, "next_meal", b, {
            "name":         "Next Meal",
            "state_topic":  state_topic(serial, "next_meal"),
            "device_class": "timestamp",
            "icon":         "mdi:clock-outline",
        })))

        entities.append(("binary_sensor", "door", _e(serial, "door", b, {
            "name":         "Food Door",
            "state_topic":  state_topic(serial, "door"),
            "payload_on":   "ON",
            "payload_off":  "OFF",
            "device_class": "door",
        })))

        entities.append(("button", "feed_now", _e(serial, "feed_now", b, {
            "name":           "Feed Now",
            "command_topic":  cmd_topic(serial, "feed_now"),
            "payload_press":  "PRESS",
            "icon":           "mdi:food-drumstick",
        })))

        # How many portions Home Assistant's Feed Now dispenses (issue #19), so a
        # dashboard or automation can feed more than one. Same limits as the app.
        entities.append(("number", "feed_portions", _e(serial, "feed_portions", b, {
            "name":          "Feed Now Portions",
            "state_topic":   state_topic(serial, "feed_portions"),
            "command_topic": cmd_topic(serial, "feed_portions"),
            "min":           1,
            "max":           max_feed_portions(device_type),
            "step":          1,
            "mode":          "box",
            "icon":          "mdi:numeric",
        })))

        entities.append(("button", "open_door", _e(serial, "open_door", b, {
            "name":          "Open Door",
            "command_topic": cmd_topic(serial, "open_door"),
            "payload_press": "PRESS",
            "icon":          "mdi:door-open",
        })))

        entities.append(("number", "volume", _e(serial, "volume", b, {
            "name":          "Volume",
            "state_topic":   state_topic(serial, "volume"),
            "command_topic": cmd_topic(serial, "volume"),
            "min":           0,
            "max":           100,
            "step":          1,
            "mode":          "slider",
            "icon":          "mdi:volume-high",
        })))

        entities.append(("text", "display_text", _e(serial, "display_text", b, {
            "name":          "Display Text",
            "state_topic":   state_topic(serial, "display_text"),
            "command_topic": cmd_topic(serial, "display_text"),
            "min":           0,
            "max":           20,
            "optimistic":    True,
            "icon":          "mdi:text",
        })))

        entities.append(("select", "display_icon", _e(serial, "display_icon", b, {
            "name":          "Display Icon",
            "state_topic":   state_topic(serial, "display_icon"),
            "command_topic": cmd_topic(serial, "display_icon"),
            "options":       [NO_ICON_LABEL] + [n for n in _ICON_NAMES if n != "None"] + (extra_icon_names or []),
            "optimistic":    True,
            "icon":          "mdi:emoticon-outline",
        })))

        entities.append(("switch", "display_switch", _e(serial, "display_switch", b, {
            "name":          "LED Display",
            "state_topic":   state_topic(serial, "display_switch"),
            "command_topic": cmd_topic(serial, "display_switch"),
            "payload_on":    "ON",
            "payload_off":   "OFF",
            "icon":          "mdi:led-strip-variant",
        })))

        entities.append(("select", "display_animation", _e(serial, "display_animation", b, {
            "name":          "Display Animation",
            "state_topic":   state_topic(serial, "display_animation"),
            "command_topic": cmd_topic(serial, "display_animation"),
            "options":       animation_option_names(),
            "optimistic":    True,
            "icon":          "mdi:movie-open-outline",
        })))

    # ── Granary Smart Feeder (no RFID, no lid) ───────────────────────────────
    # ── Polar Wet Food Feeder (early beta, see polar_control.py) ─────────────
    elif device_type == "polar":
        for plate in polar_control.PLATES:
            key = f"serve_plate_{plate}"
            entities.append(("button", key, _e(serial, key, b, {
                "name":          f"Serve Plate {plate}",
                "command_topic": cmd_topic(serial, key),
                "payload_press": "PRESS",
                "icon":          "mdi:food-drumstick",
            })))
        for key, name, icon in (("stop_feed", "Stop Feed", "mdi:stop-circle-outline"),
                                ("open_lid", "Open Lid", "mdi:door-open"),
                                ("close_lid", "Close Lid", "mdi:door-closed")):
            entities.append(("button", key, _e(serial, key, b, {
                "name":          name,
                "command_topic": cmd_topic(serial, key),
                "payload_press": "PRESS",
                "icon":          icon,
            })))

        entities.append(("select", "plate_position", _e(serial, "plate_position", b, {
            "name":          "Plate Position",
            "state_topic":   state_topic(serial, "plate_position"),
            "command_topic": cmd_topic(serial, "plate_position"),
            "options":       [str(p) for p in polar_control.PLATES],
            "icon":          "mdi:rotate-3d-variant",
        })))

        unit = polar_control.duration_unit(cfg)
        duration = {
            "name":            "Serve Duration" if unit else "Serve Duration (set the unit in the app)",
            "state_topic":     state_topic(serial, "serve_duration"),
            "command_topic":   cmd_topic(serial, "serve_duration"),
            "min":             1,
            "max":             polar_control.DURATION_UNITS[unit][1] if unit else 600,
            "step":            1,
            "mode":            "box",
            "entity_category": "config",
            "icon":            "mdi:timer-outline",
        }
        if unit:
            duration["unit_of_measurement"] = "s" if unit == "seconds" else "min"
        entities.append(("number", "serve_duration", _e(serial, "serve_duration", b, duration)))

        entities.append(("sensor", "feed_status", _e(serial, "feed_status", b, {
            "name":        "Feed Status",
            "state_topic": state_topic(serial, "feed_status"),
            "icon":        "mdi:food-variant",
        })))
        entities.append(("sensor", "last_fed", _e(serial, "last_fed", b, {
            "name":         "Last Fed",
            "state_topic":  state_topic(serial, "last_fed"),
            "device_class": "timestamp",
        })))
        entities.append(("sensor", "temperature", _e(serial, "temperature", b, {
            "name":                "Temperature",
            "state_topic":         state_topic(serial, "temperature"),
            "unit_of_measurement": "\u00b0C",
            "device_class":        "temperature",
            "state_class":         "measurement",
            "entity_category":     "diagnostic",
        })))
        entities.append(("sensor", "last_door_open", _e(serial, "last_door_open", b, {
            "name":                "Last Door Open Time",
            "state_topic":         state_topic(serial, "last_door_open"),
            "unit_of_measurement": "s",
            "device_class":        "duration",
            "entity_category":     "diagnostic",
        })))

    elif device_type == "granary":
        entities.append(("sensor", "battery", _e(serial, "battery", b, {
            "name":                "Battery",
            "state_topic":         state_topic(serial, "battery"),
            "unit_of_measurement": "%",
            "device_class":        "battery",
            "state_class":         "measurement",
        })))

        # issue #23: same powerType meaning as the One RFID (2 = on battery),
        # confirmed by an owner's unplug tests on the plain Granary only
        if _granary_power_confirmed(serial, cfg):
            entities.append(("binary_sensor", "on_ac_power", _e(serial, "on_ac_power", b, {
                "name":         "On AC Power",
                "state_topic":  state_topic(serial, "on_ac_power"),
                "device_class": "plug",
                "payload_on":   "ON",
                "payload_off":  "OFF",
            })))

        entities.append(("sensor", "last_fed", _e(serial, "last_fed", b, {
            "name":         "Last Fed",
            "state_topic":  state_topic(serial, "last_fed"),
            "device_class": "timestamp",
        })))

        entities.append(("sensor", "next_meal", _e(serial, "next_meal", b, {
            "name":         "Next Meal",
            "state_topic":  state_topic(serial, "next_meal"),
            "device_class": "timestamp",
            "icon":         "mdi:clock-outline",
        })))

        entities.append(("button", "feed_now", _e(serial, "feed_now", b, {
            "name":           "Feed Now",
            "command_topic":  cmd_topic(serial, "feed_now"),
            "payload_press":  "PRESS",
            "icon":           "mdi:food-drumstick",
        })))

        # How many portions Home Assistant's Feed Now dispenses (issue #19), so a
        # dashboard or automation can feed more than one. Same limits as the app.
        entities.append(("number", "feed_portions", _e(serial, "feed_portions", b, {
            "name":          "Feed Now Portions",
            "state_topic":   state_topic(serial, "feed_portions"),
            "command_topic": cmd_topic(serial, "feed_portions"),
            "min":           1,
            "max":           max_feed_portions(device_type),
            "step":          1,
            "mode":          "box",
            "icon":          "mdi:numeric",
        })))

        entities.append(("switch", "light", _e(serial, "light", b, {
            "name":          "Light",
            "state_topic":   state_topic(serial, "light"),
            "command_topic": cmd_topic(serial, "light"),
            "payload_on":    "ON",
            "payload_off":   "OFF",
            "icon":          "mdi:lightbulb",
        })))

        # The Air (PLAF108) has neither of these settings (see granary.is_air)
        if not _granary_is_air(serial, cfg):
            entities.append(("switch", "buttons_lock", _e(serial, "buttons_lock", b, {
                "name":            "Buttons Lock",
                "state_topic":     state_topic(serial, "buttons_lock"),
                "command_topic":   cmd_topic(serial, "buttons_lock"),
                "payload_on":      "ON",
                "payload_off":     "OFF",
                "icon":            "mdi:lock",
                "entity_category": "config",
            })))

            entities.append(("number", "volume", _e(serial, "volume", b, {
                "name":          "Volume",
                "state_topic":   state_topic(serial, "volume"),
                "command_topic": cmd_topic(serial, "volume"),
                "min":           0,
                "max":           100,
                "step":          1,
                "mode":          "slider",
                "icon":          "mdi:volume-high",
            })))

    # ── Luma Smart Litter Box (early beta, status only, see luma.py) ─────────
    elif device_type == "luma":
        for key, name, extra in (
            ("activity", "Activity", {"device_class": "enum", "options": list(luma.ACTIVITIES), "icon": "mdi:state-machine"}),
            ("last_visit", "Last Visit", {"device_class": "timestamp", "icon": "mdi:cat",
                                          "json_attributes_topic": state_topic(serial, "last_visit_attrs")}),
            ("last_visit_duration", "Last Visit Duration", {"device_class": "duration", "unit_of_measurement": "s"}),
            ("last_visit_weight", "Last Visit Weight", {"device_class": "weight", "unit_of_measurement": "kg",
                                                        "state_class": "measurement", "suggested_display_precision": 2}),
            ("visits_today", "Visits Today", {"state_class": "total_increasing", "icon": "mdi:counter"}),
            ("last_clean", "Last Cleaning", {"device_class": "timestamp", "icon": "mdi:broom"}),
            ("filter_days", "Filter Days Remaining", {"device_class": "duration", "unit_of_measurement": "d",
                                                      "entity_category": "diagnostic"}),
        ):
            entities.append(("sensor", key, _e(serial, key, b, {
                "name": name, "state_topic": state_topic(serial, key), **extra})))
        for key, name, extra in (
            ("cat_inside", "Cat Inside", {"device_class": "occupancy", "icon": "mdi:cat"}),
            ("cat_nearby", "Cat Nearby", {"device_class": "motion",
                                            # it flickers several times a second while a cat is near
                                            "off_delay": 5}),
            ("door", "Door", {"device_class": "door"}),
            ("auto_clean_waiting", "Auto Clean Waiting", {"icon": "mdi:timer-sand"}),
            ("cleaning_interrupted", "Cleaning Interrupted", {"device_class": "problem"}),
        ):
            entities.append(("binary_sensor", key, _e(serial, key, b, {
                "name": name, "state_topic": state_topic(serial, key),
                "payload_on": "ON", "payload_off": "OFF", **extra})))

    if device_type in _ALERT_SENSOR_TYPES:
        # Each alert condition as its own problem binary_sensor (PR #21). States
        # come from publish_alert_states.
        for akey in alert_sensor_keys(serial, cfg):
            name, icon = _ALERT_SENSOR_META[akey]
            entities.append(("binary_sensor", akey, _e(serial, akey, b, {
                "name":         name,
                "state_topic":  state_topic(serial, akey),
                "device_class": "problem",
                "payload_on":   "ON",
                "payload_off":  "OFF",
                "icon":         icon,
            })))
    if device_type in FEEDER_MAINT_TYPES:
        for button, button_name, _, days_key, days_name, _, _, icon in FEEDER_MAINT:
            entities.append(("button", button, _e(serial, button, b, {
                "name":          button_name,
                "command_topic": cmd_topic(serial, button),
                "payload_press": "PRESS",
                "icon":          icon,
            })))
            entities.append(("sensor", days_key, _e(serial, days_key, b, {
                "name":                days_name,
                "state_topic":         state_topic(serial, days_key),
                "unit_of_measurement": "d",
                "device_class":        "duration",
                "state_class":         "measurement",
                "entity_category":     "diagnostic",
            })))
        # issue #24: how the last dispense went, from the feeder's own GRAIN_END
        entities.append(("sensor", "last_feed_result", _e(serial, "last_feed_result", b, {
            "name":                  "Last Feed Result",
            "state_topic":           state_topic(serial, "last_feed_result"),
            "json_attributes_topic": state_topic(serial, "last_feed_result_attrs"),
            "device_class":          "enum",
            "options":               list(FEED_RESULTS),
            "icon":                  "mdi:food-drumstick-outline",
        })))

    return entities


# ── Publish helpers ────────────────────────────────────────────────────────

async def publish_discovery(client, serial: str, cfg: dict, state: dict, extra_icon_names: list[str] | None = None):
    """Publish retained discovery configs for all entities of a device."""
    configs = _entity_configs(serial, cfg, state, extra_icon_names=extra_icon_names)
    for component, key, config in configs:
        topic = _disc_topic(component, serial, key)
        # Home Assistant replaced object_id with default_entity_id (domain included)
        # and stopped honoring object_id, so entity IDs followed the device name
        # (issue #22). Both are sent so older versions keep working. Only a newly
        # added entity takes this ID; existing entities keep theirs.
        config = {**config, "default_entity_id": f"{component}.{_obj_id(serial, key)}"}
        await client.publish(topic, json.dumps(config), retain=True)
    _LOGGER.info("Discovery: published %d entities for %s...", len(configs), serial[:6])


async def retract_legacy_entities(client, serial: str, cfg: dict):
    """Retract HA discovery topics for entities removed in previous versions."""
    device_type = cfg.get("device_type", "")
    stale: list[tuple[str, str]] = []
    if device_type == "one_rfid":
        stale.append(("switch", "light"))
    if device_type in NO_PUMP_SWITCH:
        stale.append(("switch", "pump"))
    for component, key in stale:
        topic = _disc_topic(component, serial, key)
        await client.publish(topic, "", retain=True)
    if stale:
        _LOGGER.info("Retracted %d legacy entity/entities for %s...", len(stale), serial[:6])


async def retract_discovery(client, serial: str, cfg: dict, state: dict):
    """Retract discovery for a device by publishing empty retained payloads."""
    configs = _entity_configs(serial, cfg, state)
    for component, key, _ in configs:
        topic = _disc_topic(component, serial, key)
        await client.publish(topic, "", retain=True)
    _LOGGER.info("Discovery: retracted %d entities for %s...", len(configs), serial[:6])


# ── Pet devices (issue #26) ────────────────────────────────────────────────
# One Home Assistant device per pet, with today's totals and the latest drink
# and meal visit. Figures come from storage.pet_activity_summary, the same
# events the pet page shows. Identifiers use the pet's internal id, so renaming
# a pet or changing its tag keeps the same device.

PET_EATING_TYPES = {"one_rfid", "polar"}       # feeders that log tagged meal visits
PET_DRINKING_TYPES = {"dockstream_rfid"}       # the only fountain that reads tags

# key -> (group, discovery fields). Group decides when the sensor exists.
_PET_SENSORS = {
    "water_today":          ("drink", {"name": "Water Today", "unit_of_measurement": "mL", "suggested_display_precision": 0,
                                       "device_class": "volume", "state_class": "total_increasing",
                                       "icon": "mdi:cup-water"}),
    "drinks_today":         ("drink", {"name": "Drinks Today", "state_class": "total_increasing",
                                       "icon": "mdi:counter"}),
    "drinking_time_today":  ("drink", {"name": "Drinking Time Today", "unit_of_measurement": "s",
                                       "device_class": "duration", "suggested_display_precision": 0, "state_class": "total_increasing"}),
    "last_drink":           ("drink", {"name": "Last Drink", "device_class": "timestamp"}),
    "last_drink_amount":    ("drink", {"name": "Last Drink Amount", "unit_of_measurement": "mL", "suggested_display_precision": 0,
                                       "device_class": "volume", "icon": "mdi:water"}),
    "eating_visits_today":  ("eat",   {"name": "Feeder Visits Today", "state_class": "total_increasing",
                                       "icon": "mdi:counter"}),
    "eating_time_today":    ("eat",   {"name": "Eating Time Today", "unit_of_measurement": "s",
                                       "device_class": "duration", "suggested_display_precision": 0, "state_class": "total_increasing"}),
    "last_eating":          ("eat",   {"name": "Last Meal Visit", "device_class": "timestamp"}),
    "last_eating_duration": ("eat",   {"name": "Last Meal Visit Duration", "unit_of_measurement": "s",
                                       "device_class": "duration", "suggested_display_precision": 0}),
    "weight":               ("weight", {"name": "Weight", "unit_of_measurement": "kg",
                                        "device_class": "weight", "state_class": "measurement"}),
}


def _pet_node(pet_id: str) -> str:
    return f"pet_{pet_id}"


def pet_state_topic(pet_id: str, key: str) -> str:
    return f"{_STATE_PREFIX}/{_pet_node(pet_id)}/{key}/state"


def _pet_slug(name: str, pet_id: str) -> str:
    slug = __import__("re").sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return slug or pet_id[:8]


def pet_sensor_keys(pet: dict, devices: dict) -> list[str]:
    """Sensors this pet gets: drinking ones if it's linked to an RFID fountain,
    meal-visit ones if linked to an RFID feeder, Weight if one is set."""
    types = {cfg.get("device_type", "") for cfg in devices.values()
             if pet.get("id") in cfg.get("pet_ids", [])}
    groups = set()
    if types & PET_DRINKING_TYPES:
        groups.add("drink")
    if types & PET_EATING_TYPES:
        groups.add("eat")
    if pet.get("weight_kg") not in (None, ""):
        groups.add("weight")
    return [k for k, (g, _) in _PET_SENSORS.items() if g in groups]


def _pet_device(pet: dict) -> dict:
    return {
        "identifiers":  [f"petlibro_local_{_pet_node(pet['id'])}"],
        "name":         pet.get("name") or "Pet",
        "manufacturer": "Petlibro Local",
        "model":        "Pet",
    }


# The pet's photo, as an MQTT image entity. HA serves it to dashboards through its
# own authenticated image proxy, so a card can show it without reaching the add-on.
_PHOTO_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def pet_photo_file(pet_id: str):
    """(path, content type) of a pet's uploaded photo, or None."""
    import os
    for ext, ctype in _PHOTO_TYPES.items():
        path = f"/data/images/pet_{pet_id}.{ext}"
        if os.path.exists(path):
            return path, ctype
    return None


def pet_photo_topic(pet_id: str) -> str:
    return f"{_STATE_PREFIX}/{_pet_node(pet_id)}/photo/image"


def _pet_photo_disc_topic(pet_id: str) -> str:
    return f"{_DISCOVERY_PREFIX}/image/petlibro_{_pet_node(pet_id)}_photo/config"


def pet_photo_config(pet: dict, content_type: str) -> dict:
    pet_id = pet["id"]
    return {
        "has_entity_name":   True,
        "device":            _pet_device(pet),
        "name":              "Photo",
        "unique_id":         f"petlibro_{_pet_node(pet_id)}_photo",
        "default_entity_id": f"image.petlibro_{_pet_slug(pet.get('name') or 'Pet', pet_id)}_photo",
        "image_topic":       pet_photo_topic(pet_id),
        "content_type":      content_type,
    }


async def publish_pet_photo(client, pet: dict, published: dict):
    """Publish the photo entity and image bytes when the photo is new or changed,
    or remove the entity when the pet has no photo."""
    import os
    pet_id = pet["id"]
    disc = _pet_photo_disc_topic(pet_id)
    found = pet_photo_file(pet_id)
    if not found:
        if published.get(disc) != "":
            await client.publish(disc, "", retain=True)
            await client.publish(pet_photo_topic(pet_id), b"", retain=True)
            published[disc] = ""
        return
    path, ctype = found
    payload = json.dumps(pet_photo_config(pet, ctype))
    if published.get(disc) != payload:
        await client.publish(disc, payload, retain=True)
        published[disc] = payload
    st = os.stat(path)
    stamp = f"{path}:{st.st_mtime_ns}:{st.st_size}"
    if published.get(pet_photo_topic(pet_id)) != stamp:
        with open(path, "rb") as f:
            await client.publish(pet_photo_topic(pet_id), f.read(), retain=True)
        published[pet_photo_topic(pet_id)] = stamp


def pet_entity_configs(pet: dict, devices: dict) -> list[tuple[str, dict]]:
    pet_id = pet["id"]
    name = pet.get("name") or "Pet"
    device = _pet_device(pet)
    out = []
    for key in pet_sensor_keys(pet, devices):
        fields = _PET_SENSORS[key][1]
        out.append((key, {
            "has_entity_name": True,
            "device":          device,
            "unique_id":       f"petlibro_{_pet_node(pet_id)}_{key}",
            "default_entity_id": f"sensor.petlibro_{_pet_slug(name, pet_id)}_{key}",
            "state_topic":     pet_state_topic(pet_id, key),
            **fields,
        }))
    return out


def pet_state_values(pet: dict, summary: dict) -> dict:
    """State payloads for each sensor. Timestamps as ISO 8601 UTC; a missing
    'last' value is left out (HA keeps it unknown) rather than sent as None."""
    import datetime as _dt
    vals = {}
    for key in ("water_today", "drinks_today", "drinking_time_today",
                "eating_visits_today", "eating_time_today"):
        vals[key] = str(summary.get(key, 0))
    for key in ("last_drink", "last_eating"):
        ts = summary.get(key)
        if ts:
            vals[key] = _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).isoformat()
    if summary.get("last_drink_amount") is not None:
        vals["last_drink_amount"] = str(summary["last_drink_amount"])
    if summary.get("last_eating_duration") is not None:
        vals["last_eating_duration"] = str(summary["last_eating_duration"])
    if pet.get("weight_kg") not in (None, ""):
        try:
            vals["weight"] = str(round(float(pet["weight_kg"]), 2))
        except (TypeError, ValueError):
            pass
    return vals


async def publish_pet(client, pet: dict, devices: dict, summary: dict, published: dict):
    """Publish one pet's discovery and states. `published` maps topic -> last
    payload sent this session, so unchanged values aren't re-sent every time.
    Sensors the pet no longer has (unlinked from a fountain, weight cleared)
    are removed from Home Assistant."""
    pet_id = pet["id"]
    configs = pet_entity_configs(pet, devices)
    keys = {k for k, _ in configs}
    for key, config in configs:
        topic = f"{_DISCOVERY_PREFIX}/sensor/{config['unique_id']}/config"
        payload = json.dumps(config)
        if published.get(topic) != payload:
            await client.publish(topic, payload, retain=True)
            published[topic] = payload
    for key in _PET_SENSORS:
        if key not in keys:
            topic = f"{_DISCOVERY_PREFIX}/sensor/petlibro_{_pet_node(pet_id)}_{key}/config"
            if published.get(topic) != "":
                await client.publish(topic, "", retain=True)
                published[topic] = ""
    for key, value in pet_state_values(pet, summary).items():
        if key not in keys:
            continue
        topic = pet_state_topic(pet_id, key)
        if published.get(topic) != value:
            await client.publish(topic, value, retain=True)
            published[topic] = value
    await publish_pet_photo(client, pet, published)


async def retract_pet(client, pet_id: str, published: dict):
    """Remove a deleted pet's device from Home Assistant, and its retained states."""
    for key in _PET_SENSORS:
        await client.publish(f"{_DISCOVERY_PREFIX}/sensor/petlibro_{_pet_node(pet_id)}_{key}/config", "", retain=True)
        await client.publish(pet_state_topic(pet_id, key), "", retain=True)
    await client.publish(_pet_photo_disc_topic(pet_id), "", retain=True)
    await client.publish(pet_photo_topic(pet_id), b"", retain=True)
    for topic in [t for t in published if f"/{_pet_node(pet_id)}" in t or f"_{_pet_node(pet_id)}_" in t]:
        published.pop(topic, None)


async def publish_availability(client, serial: str, online: bool):
    """Publish online/offline to the device availability topic."""
    await client.publish(avail_topic(serial), "online" if online else "offline", retain=True)


# ── Command routing ────────────────────────────────────────────────────────

def get_command_topics(serial: str, device_type: str) -> list[str]:
    """Return all HA command topics this device should subscribe to."""
    topics: list[str] = []
    if device_type in _FOUNTAIN_TYPES:
        if device_type not in NO_PUMP_SWITCH:
            topics.append(cmd_topic(serial, "pump"))
        for key in ("mark_cleaned", "reset_filter", "filter_life", "light_schedule", "light_on_time",
                    "light_off_time", "flow_mode", "flow_on_minutes", "flow_off_minutes"):
            topics.append(cmd_topic(serial, key))
        topics.append(cmd_topic(serial, "light"))
    elif device_type == "one_rfid":
        topics.append(cmd_topic(serial, "feed_now"))
        topics.append(cmd_topic(serial, "feed_portions"))
        topics.append(cmd_topic(serial, "open_door"))
        topics.append(cmd_topic(serial, "volume"))
        topics.append(cmd_topic(serial, "display_text"))
        topics.append(cmd_topic(serial, "display_icon"))
        topics.append(cmd_topic(serial, "display_animation"))
        topics.append(cmd_topic(serial, "display_switch"))
    elif device_type == "polar":
        for key in ("serve_plate_1", "serve_plate_2", "serve_plate_3", "stop_feed", "open_lid",
                    "close_lid", "plate_position", "serve_duration"):
            topics.append(cmd_topic(serial, key))
    elif device_type == "granary":
        topics.append(cmd_topic(serial, "feed_now"))
        topics.append(cmd_topic(serial, "feed_portions"))
        topics.append(cmd_topic(serial, "volume"))
        topics.append(cmd_topic(serial, "light"))
        topics.append(cmd_topic(serial, "buttons_lock"))
    if device_type in FEEDER_MAINT_TYPES:
        topics.extend(cmd_topic(serial, key) for key in FEEDER_MAINT_FIELDS)
    return topics


def _days_remaining_ms(epoch_ms) -> int:
    """Days remaining until a millisecond-epoch deadline (clamped to 0)."""
    remaining = (int(epoch_ms) / 1000) - time.time()
    # Rounded up, like the web UI, so the count matches when early warnings start.
    return max(0, math.ceil(remaining / 86400))


def _next_meal_ts(plans: list) -> str | None:
    """Return ISO 8601 UTC timestamp of the next scheduled feeding, or None.

    Plans use executionTime='HH:MM' (UTC) and repeatDay=[1..7] (1=Mon, 7=Sun).
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    best: datetime.datetime | None = None

    for plan in plans:
        if plan.get("_enabled") is False:
            continue
        candidate = _next_occurrence(plan, now)
        if candidate is not None and (best is None or candidate < best):
            best = candidate

    return best.isoformat() if best else None


def _next_occurrence(plan: dict, now: datetime.datetime, honor_skip: bool = True) -> datetime.datetime | None:
    """The plan's next run after now (UTC), or None if it never runs. With
    honor_skip, an occurrence before the plan's skipEndTime does not count.
    Searches 8 days ahead (with a skip, up to 15) to cover every weekday."""
    exec_time = plan.get("executionTime", "")
    repeat_day = plan.get("repeatDay", [])
    if not exec_time or not repeat_day:
        return None
    try:
        h, m = map(int, exec_time.split(":"))
    except (ValueError, AttributeError):
        return None
    skip_end = plan.get("skipEndTime") if honor_skip else None
    for day_offset in range(15):
        candidate_date = now.date() + datetime.timedelta(days=day_offset)
        pl_day = candidate_date.weekday() + 1  # Python 0=Mon → PetLibro 1=Mon
        if pl_day not in repeat_day:
            continue
        candidate = datetime.datetime(
            candidate_date.year, candidate_date.month, candidate_date.day,
            h, m, tzinfo=datetime.timezone.utc,
        )
        if candidate <= now:
            continue
        if isinstance(skip_end, (int, float)) and candidate.timestamp() * 1000 < skip_end:
            continue  # this occurrence is skipped, look at the plan's next day
        return candidate
    return None


# ── Per-plan schedule entities ─────────────────────────────────────────────
# An Enabled switch and a Skip Next switch per feeding plan, the same two
# controls as each plan in the Schedule tab (its toggle, and Skip / Undo). Topics carry the plan id in their
# own level (petlibro_local/{serial}/plans/{planId}/{key}/...), so a single
# wildcard subscription covers plans added later and never overlaps the
# device's other command topics. Entity ids are keyed on planId, which stays
# the same when a plan is edited, so renaming its time keeps the entity.

SCHEDULE_FEEDER_TYPES = {"one_rfid", "granary"}
_PLAN_ID = __import__("re").compile(r"^[A-Za-z0-9_-]{1,40}$")
_DAY_ABBR = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


def plan_id_of(plan: dict) -> str | None:
    """The plan's id as used in topics and entity ids, or None if unusable."""
    pid = str(plan.get("planId", ""))
    return pid if _PLAN_ID.match(pid) else None


def plan_state_topic(serial: str, plan_id: str, key: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/plans/{plan_id}/{key}/state"


def plan_cmd_topic(serial: str, plan_id: str, key: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/plans/{plan_id}/{key}/set"


def plan_cmd_wildcard(serial: str) -> str:
    return f"{_STATE_PREFIX}/{serial}/plans/+/+/set"


def _plan_local(plan: dict, offset_min: int) -> tuple[int, list[int]] | None:
    """(local minutes after midnight, local weekdays 1=Mon..7=Sun) for a plan,
    whose executionTime and repeatDay are UTC on the wire (issue #28)."""
    try:
        h, m = map(int, plan.get("executionTime", "").split(":"))
    except (ValueError, AttributeError):
        return None
    total = h * 60 + m + offset_min
    shift = total // 1440
    days = sorted({((d - 1 + shift) % 7) + 1 for d in plan.get("repeatDay") or [] if isinstance(d, int)})
    return total % 1440, days


def plan_label(plan: dict, offset_min: int, hour12: bool = True) -> str:
    """'Schedule 7:30 AM' for a daily plan, 'Schedule 7:30 AM Mon/Wed/Fri' otherwise,
    in the feeder's local time, like the Schedule tab shows it."""
    local = _plan_local(plan, offset_min)
    if local is None:
        return f"Schedule {plan_id_of(plan) or ''}".strip()
    mins, days = local
    h, m = divmod(mins, 60)
    if hour12:
        clock = f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"
    else:
        clock = f"{h:02d}:{m:02d}"
    if not days or len(days) == 7:
        return f"Schedule {clock}"
    return f"Schedule {clock} " + "/".join(_DAY_ABBR[d] for d in days)


def plan_skip_end_ms(plan: dict, offset_min: int, now: datetime.datetime | None = None) -> int | None:
    """skipEndTime that skips the plan's next run: the end of that run's local day
    (epoch ms), the Petlibro app's rule and the Schedule tab's Skip button. None if
    the plan never runs."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    occ = _next_occurrence(plan, now, honor_skip=False)
    if occ is None:
        return None
    local_ms = int(occ.timestamp() * 1000) + offset_min * 60000
    return (local_ms // 86400000) * 86400000 + 86400000 - offset_min * 60000


def plan_skipped(plan: dict, now_ms: float | None = None) -> bool:
    end = plan.get("skipEndTime")
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    return isinstance(end, (int, float)) and end > now_ms


def plan_entity_configs(serial: str, cfg: dict, state: dict, plans: list,
                        offset_min: int, hour12: bool = True) -> list[tuple[str, str, dict]]:
    """[(component, key, discovery_config), ...] for every plan's Enabled switch and
    Skip Next switch. Empty for devices without feeding schedules."""
    if cfg.get("device_type", "") not in SCHEDULE_FEEDER_TYPES:
        return []
    b = _base(serial, cfg, state)
    out: list[tuple[str, str, dict]] = []
    for plan in plans or []:
        pid = plan_id_of(plan)
        if pid is None:
            continue
        label = plan_label(plan, offset_min, hour12)
        out.append(("switch", f"plan_{pid}_enabled", _e(serial, f"plan_{pid}_enabled", b, {
            "name":                  f"{label} Enabled",
            "state_topic":           plan_state_topic(serial, pid, "enabled"),
            "command_topic":         plan_cmd_topic(serial, pid, "enabled"),
            "json_attributes_topic": plan_state_topic(serial, pid, "attributes"),
            "payload_on":            "ON",
            "payload_off":           "OFF",
            "icon":                  "mdi:calendar-clock",
        })))
        out.append(("switch", f"plan_{pid}_skip", _e(serial, f"plan_{pid}_skip", b, {
            "name":          f"{label} Skip Next",
            "state_topic":   plan_state_topic(serial, pid, "skip"),
            "command_topic": plan_cmd_topic(serial, pid, "skip"),
            "payload_on":    "ON",
            "payload_off":   "OFF",
            "icon":          "mdi:skip-next",
        })))
    return out


async def publish_plan_discovery(client, serial: str, cfg: dict, state: dict, plans: list,
                                 offset_min: int, hour12: bool, previous_ids: list) -> list[str]:
    """Publish the plan entities and retract those of plans no longer there.
    Returns the plan ids now published, for the next call's previous_ids."""
    configs = plan_entity_configs(serial, cfg, state, plans, offset_min, hour12)
    for component, key, config in configs:
        config = {**config, "default_entity_id": f"{component}.{_obj_id(serial, key)}"}
        await client.publish(_disc_topic(component, serial, key), json.dumps(config), retain=True)
    current = [k[len("plan_"):-len("_enabled")] for c, k, _ in configs if k.endswith("_enabled")]
    for pid in previous_ids or []:
        if pid in current or not _PLAN_ID.match(str(pid)):
            continue
        await retract_plan(client, serial, pid)
    return current


async def retract_plan(client, serial: str, plan_id: str):
    """Remove one plan's entities and their retained states from Home Assistant."""
    await client.publish(_disc_topic("switch", serial, f"plan_{plan_id}_enabled"), "", retain=True)
    await client.publish(_disc_topic("switch", serial, f"plan_{plan_id}_skip"), "", retain=True)
    for key in ("enabled", "skip", "attributes"):
        await client.publish(plan_state_topic(serial, plan_id, key), "", retain=True)
    _LOGGER.info("Discovery: removed entities of deleted plan %s on %s...", plan_id, serial[:6])


async def publish_plan_states(client, serial: str, cfg: dict, plans: list, offset_min: int,
                              paused: bool = False):
    """Each plan's Enabled state and attributes (local time, days, portions, skip)."""
    if cfg.get("device_type", "") not in SCHEDULE_FEEDER_TYPES:
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    now_ms = now.timestamp() * 1000
    for plan in plans or []:
        pid = plan_id_of(plan)
        if pid is None:
            continue
        enabled = plan.get("_enabled", True) is not False
        local = _plan_local(plan, offset_min)
        skipped = plan_skipped(plan, now_ms)
        nxt = _next_occurrence(plan, now) if enabled and not paused else None
        attrs = {
            "plan_id":       plan.get("planId"),
            "time":          f"{local[0] // 60:02d}:{local[0] % 60:02d}" if local else None,
            "days":          [_DAY_ABBR[d] for d in local[1]] if local else [],
            "portions":      plan.get("grainNum"),
            "skipped":       skipped,
            "skipped_until": (datetime.datetime.fromtimestamp(plan["skipEndTime"] / 1000, datetime.timezone.utc).isoformat()
                              if skipped else None),
            "next_feeding":  nxt.isoformat() if nxt else None,
            "schedules_paused": paused,
        }
        await client.publish(plan_state_topic(serial, pid, "enabled"), "ON" if enabled else "OFF", retain=True)
        await client.publish(plan_state_topic(serial, pid, "skip"), "ON" if skipped else "OFF", retain=True)
        await client.publish(plan_state_topic(serial, pid, "attributes"), json.dumps(attrs), retain=True)


def parse_plan_command(topic: str, payload: str) -> dict | None:
    """petlibro_local/{serial}/plans/{planId}/{enabled|skip}/set -> a plan change,
    or None if unrecognised."""
    parts = topic.split("/")
    if len(parts) != 6 or parts[2] != "plans" or parts[5] != "set" or not _PLAN_ID.match(parts[3]):
        return None
    plan_id, key = parts[3], parts[4]
    if key == "enabled" and payload in ("ON", "OFF"):
        return {"plan_id": plan_id, "enabled": payload == "ON"}
    if key == "skip" and payload in ("ON", "OFF"):
        return {"plan_id": plan_id, "skip": payload == "ON"}
    return None


async def publish_state(client, serial: str, cfg: dict, state: dict, plans: list | None = None,
                        clock_offset: int | None = None):
    """Publish current sensor values to all HA state topics for this device."""
    device_type = cfg.get("device_type", "")

    # All devices
    if clock_offset is not None:
        await client.publish(state_topic(serial, "clock_offset"), str(clock_offset), retain=True)

    if "rssi" in state:
        await client.publish(state_topic(serial, "rssi"), str(state["rssi"]), retain=True)

    if "softwareVersion" in state:
        await client.publish(state_topic(serial, "firmware"), str(state["softwareVersion"]), retain=True)

    if "hardwareVersion" in state:
        await client.publish(state_topic(serial, "hardware"), str(state["hardwareVersion"]), retain=True)

    # Fountains
    if device_type in _FOUNTAIN_TYPES:
        water = water_level.water_ml(state, cfg)
        if water is not None:
            await client.publish(state_topic(serial, "water_level"), str(water), retain=True)

        if "filterNextReplacementTimestamp" in state:
            days = _days_remaining_ms(state["filterNextReplacementTimestamp"])
            await client.publish(state_topic(serial, "filter_days"), str(days), retain=True)

        if "waterStopSwitch" in state:
            val = "ON" if state["waterStopSwitch"] == 0 else "OFF"
            await client.publish(state_topic(serial, "pump"), val, retain=True)

        if "lightSwitch" in state:
            val = "ON" if state["lightSwitch"] == 1 else "OFF"
            await client.publish(state_topic(serial, "light"), val, retain=True)

        if device_type == "dockstream2_cordless" and "electricQuantity" in state:
            await client.publish(state_topic(serial, "battery"), str(state["electricQuantity"]), retain=True)
        if device_type == "dockstream2_cordless":
            bstate = str(state.get("batteryState") or "").upper()
            if bstate:
                await client.publish(state_topic(serial, "charging"), "ON" if bstate == "CHARGING" else "OFF", retain=True)
                await client.publish(state_topic(serial, "on_ac_power"),
                                     "ON" if bstate in ("CHARGING", "CHARGED") else "OFF", retain=True)
            if "_radar_recent" in state:
                await client.publish(state_topic(serial, "pet_detected"), "ON" if state["_radar_recent"] else "OFF", retain=True)

        low = fountain_low_water(state, cfg)
        if low is not None:
            await client.publish(state_topic(serial, "low_water"), "ON" if low else "OFF", retain=True)
        try:
            import storage as _storage
            hist = _storage.get_intake_history(serial, 2)
            await client.publish(state_topic(serial, "intake_today"), str(round(hist[0]["grams"])), retain=True)
            await client.publish(state_topic(serial, "intake_yesterday"), str(round(hist[1]["grams"])), retain=True)
        except Exception:
            _LOGGER.debug("Intake not published for %s...", serial[:6])
        days = cleaning_days_left(cfg)
        if days is not None:
            await client.publish(state_topic(serial, "cleaning_days"), str(max(0, days)), retain=True)
            await client.publish(state_topic(serial, "cleaning_due"), "ON" if days <= 0 else "OFF", retain=True)
        await client.publish(state_topic(serial, "filter_life"), str(cfg.get("filter_life_days", 30)), retain=True)
        if "lightAgingType" in state:
            await client.publish(state_topic(serial, "light_schedule"), "ON" if state["lightAgingType"] == 2 else "OFF", retain=True)
        # Saved times first, then what the fountain reports, then the Overview tab's
        # own defaults, so the text box never shows "unknown" (which also fails the
        # HH:MM check in Home Assistant's UI).
        for key, field, wire, default in (("light_on_time", "light_start_time", "lightingStartTime", "08:00"),
                                          ("light_off_time", "light_end_time", "lightingEndTime", "20:00")):
            value = next((v for v in (cfg.get(field), state.get(wire)) if isinstance(v, str) and _HHMM.match(v)), default)
            await client.publish(state_topic(serial, key), value, retain=True)
        if state.get("useWaterType") in FLOW_MODES:
            await client.publish(state_topic(serial, "flow_mode"), FLOW_MODES[state["useWaterType"]], retain=True)
        for key, field in (("flow_on_minutes", "useWaterDuration"), ("flow_off_minutes", "useWaterInterval")):
            if isinstance(state.get(field), (int, float)) and not isinstance(state.get(field), bool):
                await client.publish(state_topic(serial, key), str(state[field]), retain=True)
        if device_type == "dockstream_rfid" and state.get("_last_drinker"):
            await client.publish(state_topic(serial, "last_drinker"), str(state["_last_drinker"]), retain=True)

        last_drink = cfg.get("last_drink_ts")
        if last_drink:
            dt = datetime.datetime.fromtimestamp(int(last_drink), tz=datetime.timezone.utc)
            await client.publish(state_topic(serial, "last_drink"), dt.isoformat(), retain=True)

    # Feeder
    elif device_type == "one_rfid":
        if "electricQuantity" in state:
            await client.publish(state_topic(serial, "battery"), str(state["electricQuantity"]), retain=True)

        if "powerType" in state:
            # powerType: 2 = battery, 3 = AC, confirmed via a direct AC-cut
            # test. 1 has never been observed. Treat anything other than a
            # confirmed 2 as AC.
            val = "OFF" if state["powerType"] == 2 else "ON"
            await client.publish(state_topic(serial, "on_ac_power"), val, retain=True)

        last_fed = cfg.get("last_fed_ts")
        if last_fed:
            dt = datetime.datetime.fromtimestamp(int(last_fed), tz=datetime.timezone.utc)
            await client.publish(state_topic(serial, "last_fed"), dt.isoformat(), retain=True)

        last_eating = cfg.get("last_eating_secs")
        if last_eating is not None:
            await client.publish(state_topic(serial, "last_eating_duration"), str(last_eating), retain=True)

        if plans is not None:
            next_ts = _next_meal_ts(plans)
            # Empty string is not a valid state for a timestamp-class sensor --
            # HA logs "Invalid state message" for it (real, confirmed
            # 2026-09-12). Only publish when there's an actual upcoming feed,
            # same convention as last_fed/last_drink below.
            # With no upcoming feed (schedules paused, all disabled or deleted)
            # the retained old value would otherwise stay forever. Home
            # Assistant's MQTT sensor resets to unknown on the payload "None".
            await client.publish(state_topic(serial, "next_meal"), next_ts or "None", retain=True)

        if "barnDoorState" in state:
            val = "ON" if state["barnDoorState"] else "OFF"
            await client.publish(state_topic(serial, "door"), val, retain=True)

        if "volume" in state:
            await client.publish(state_topic(serial, "volume"), str(state["volume"]), retain=True)
        await client.publish(state_topic(serial, "feed_portions"), str(feed_portions(cfg)), retain=True)

        display_text = cfg.get("display_text", "")
        await client.publish(state_topic(serial, "display_text"), display_text[:20], retain=True)

        icon_name = cfg.get("display_icon_name") or _ICON_IDS.get(cfg.get("display_icon", 0), "None")
        if icon_name in _STOCK_PRESET_NAMES:
            icon_name = icon_name[:-len(" (stock)")]
        # The select only accepts its own options; the Icon Editor can send an
        # unsaved drawing under whatever name was typed, which Home Assistant
        # would show as "unknown". Report None for anything not in the list.
        import storage as _storage
        if icon_name not in _ICON_NAMES and icon_name not in {ic["name"] for ic in _storage.get_custom_icons()}:
            icon_name = "None"
        if icon_name == "None":
            icon_name = NO_ICON_LABEL
        await client.publish(state_topic(serial, "display_icon"), icon_name, retain=True)
        # The setting (screenDisplaySwitch), not enableScreenDisplay, which is
        # whether the LED is lit right now and goes false outside a custom window.
        disp = state.get("screenDisplaySwitch", state.get("enableScreenDisplay"))
        if disp is not None:
            await client.publish(state_topic(serial, "display_switch"), "ON" if disp else "OFF", retain=True)
        anim_name = cfg.get("display_animation_name") or NO_ANIMATION_LABEL
        if anim_name not in animation_option_names():
            anim_name = NO_ANIMATION_LABEL
        await client.publish(state_topic(serial, "display_animation"), anim_name, retain=True)

    elif device_type == "luma":
        doing = luma.activity(state)
        if doing:
            await client.publish(state_topic(serial, "activity"), doing, retain=True)
        for key, value in (
            ("cat_inside", state.get("weightPottyPetState")),
            ("cat_nearby", state.get("petCloseState")),
            ("door", state["doorState"] == "OPEN" if isinstance(state.get("doorState"), str) else None),
            ("auto_clean_waiting", state.get("devicePausedWorking")),
            ("cleaning_interrupted", state.get("cleaningInterrupted")),
        ):
            if isinstance(value, bool):
                await client.publish(state_topic(serial, key), "ON" if value else "OFF", retain=True)
        def _iso(ms):
            return datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc).isoformat()
        visit = state.get("luma_last_visit")
        if isinstance(visit, dict):
            await client.publish(state_topic(serial, "last_visit"), _iso(visit["ts"]), retain=True)
            await client.publish(state_topic(serial, "last_visit_duration"), str(visit["duration_secs"]), retain=True)
            await client.publish(state_topic(serial, "last_visit_attrs"), json.dumps({"findings": visit.get("findings") or []}), retain=True)
            # "None" makes Home Assistant show unknown instead of the previous cat's weight
            grams = visit.get("weight_grams")
            await client.publish(state_topic(serial, "last_visit_weight"),
                                 str(round(grams / 1000, 3)) if grams else "None", retain=True)
        import storage as _storage
        await client.publish(state_topic(serial, "visits_today"), str(_storage.litter_visits_today(serial)), retain=True)
        if state.get("luma_last_clean"):
            await client.publish(state_topic(serial, "last_clean"), _iso(state["luma_last_clean"]), retain=True)
        if state.get("filterNextReplacementTimestamp"):
            await client.publish(state_topic(serial, "filter_days"),
                                 str(_days_remaining_ms(state["filterNextReplacementTimestamp"])), retain=True)

    # Polar Wet Food Feeder (early beta, see polar_control.py)
    elif device_type == "polar":
        temp = state.get("temperature")
        if isinstance(temp, (int, float)) and not isinstance(temp, bool):
            await client.publish(state_topic(serial, "temperature"), str(temp), retain=True)

        status = "Idle"
        if state.get("polar_feed_active"):
            step = state.get("polar_feed_step")
            status = f"Feeding ({step})" if step else "Feeding"
        await client.publish(state_topic(serial, "feed_status"), status, retain=True)

        last_fed = cfg.get("last_fed_ts")
        if last_fed:
            dt = datetime.datetime.fromtimestamp(int(last_fed), tz=datetime.timezone.utc)
            await client.publish(state_topic(serial, "last_fed"), dt.isoformat(), retain=True)

        last_feed = state.get("polar_last_feed") or {}
        if last_feed.get("door_open_secs") is not None:
            await client.publish(state_topic(serial, "last_door_open"), str(last_feed["door_open_secs"]), retain=True)

        pos = state.get("platePosition")
        if isinstance(pos, int) and not isinstance(pos, bool) and pos in polar_control.PLATES:
            await client.publish(state_topic(serial, "plate_position"), str(pos), retain=True)

        if cfg.get("polar_serve_duration") is not None:
            await client.publish(state_topic(serial, "serve_duration"), str(cfg["polar_serve_duration"]), retain=True)

    # Granary Smart Feeder (no RFID, no lid, no display -- see device_types
    # module docstring for what's deliberately not implemented and why)
    elif device_type == "granary":
        if "electricQuantity" in state:
            await client.publish(state_topic(serial, "battery"), str(state["electricQuantity"]), retain=True)
        if "powerType" in state and _granary_power_confirmed(serial, cfg):
            await client.publish(state_topic(serial, "on_ac_power"), "OFF" if state["powerType"] == 2 else "ON", retain=True)

        last_fed = cfg.get("last_fed_ts")
        if last_fed:
            dt = datetime.datetime.fromtimestamp(int(last_fed), tz=datetime.timezone.utc)
            await client.publish(state_topic(serial, "last_fed"), dt.isoformat(), retain=True)

        if plans is not None:
            next_ts = _next_meal_ts(plans)
            # Empty string is not a valid state for a timestamp-class sensor --
            # HA logs "Invalid state message" for it (real, confirmed
            # 2026-09-12). Only publish when there's an actual upcoming feed,
            # same convention as last_fed/last_drink below.
            # With no upcoming feed (schedules paused, all disabled or deleted)
            # the retained old value would otherwise stay forever. Home
            # Assistant's MQTT sensor resets to unknown on the payload "None".
            await client.publish(state_topic(serial, "next_meal"), next_ts or "None", retain=True)

        if "volume" in state:
            await client.publish(state_topic(serial, "volume"), str(state["volume"]), retain=True)
        await client.publish(state_topic(serial, "feed_portions"), str(feed_portions(cfg)), retain=True)

        # lightSwitch/disableHardwareButton are real booleans on this device
        # (not the 1/0 ints the fountain uses) -- `state["lightSwitch"] == 1`
        # still works fine either way since Python treats True == 1.
        if "lightSwitch" in state:
            val = "ON" if state["lightSwitch"] == 1 else "OFF"
            await client.publish(state_topic(serial, "light"), val, retain=True)

        if "disableHardwareButton" in state:
            val = "ON" if state["disableHardwareButton"] else "OFF"
            await client.publish(state_topic(serial, "buttons_lock"), val, retain=True)

    if device_type in FEEDER_MAINT_TYPES:
        for key, days in feeder_maint_days(cfg).items():
            await client.publish(state_topic(serial, key), str(days), retain=True)

    if device_type in ("one_rfid", "granary") and isinstance(state.get("_last_feed_result"), dict):
        r = state["_last_feed_result"]
        await client.publish(state_topic(serial, "last_feed_result"), r.get("result", "OK"), retain=True)
        await client.publish(state_topic(serial, "last_feed_result_attrs"),
                             json.dumps({k: v for k, v in r.items() if k != "result"}), retain=True)


async def publish_alert_states(client, serial: str, cfg: dict, active_alerts, published: dict):
    """ON/OFF for each alert sensor. Every key is sent, so a cleared condition
    turns its sensor off instead of leaving a stale retained ON. `published`
    holds the last payload per topic, so unchanged states aren't re-sent."""
    for akey in alert_sensor_keys(serial, cfg):
        topic = state_topic(serial, akey)
        val = "ON" if akey in active_alerts else "OFF"
        if published.get(topic) != val:
            await client.publish(topic, val, retain=True)
            published[topic] = val


def parse_command(topic: str, payload: str, device_type: str = "") -> dict | None:
    """Parse an HA command topic into a device payload dict.

    Returns a payload for send_command(), or None if unrecognised.
    {'_feed_now': True} is a special signal to trigger a manual feed.
    """
    parts = topic.split("/")
    if len(parts) < 2:
        return None
    key = parts[-2]  # petlibro_local/{serial}/{key}/set

    if device_type == "polar":
        def _whole(text):
            try:
                number = float(text)
            except (ValueError, TypeError):
                return None
            return int(number) if number == int(number) else None
        if key.startswith("serve_plate_"):
            plate = _whole(key.rsplit("_", 1)[1])
            return None if plate is None else {"_polar_serve": {"plate": plate}}
        if key == "stop_feed":
            return {"_polar_stop": True}
        if key == "open_lid":
            return {"_polar_door": True}
        if key == "close_lid":
            return {"_polar_door": False}
        if key == "plate_position":
            n = _whole(payload)
            return None if n is None else {"_polar_plate_position": n}
        if key == "serve_duration":
            n = _whole(payload)
            return None if n is None else {"_polar_set_duration": n}
        return None

    if key == "pump":
        return {"waterStopSwitch": 0 if payload == "ON" else 1}
    if key == "mark_cleaned":
        return {"_mark_cleaned": True}
    if key in FEEDER_MAINT_FIELDS:
        return {"_feeder_maint": key} if device_type in FEEDER_MAINT_TYPES else None
    if key == "light_schedule":
        return {"_light_schedule_enabled": payload == "ON"}
    if key in ("light_on_time", "light_off_time"):
        text = (payload or "").strip()
        return {"_light_time": {"which": "start" if key == "light_on_time" else "end", "value": text}} if _HHMM.match(text) else None
    if key == "flow_mode":
        mode = next((n for n, label in FLOW_MODES.items() if label == payload), None)
        if mode is None or (mode == 2 and device_type != "dockstream2_cordless"):
            return None
        return {"useWaterType": mode}
    if key in ("flow_on_minutes", "flow_off_minutes"):
        field = "useWaterDuration" if key == "flow_on_minutes" else "useWaterInterval"
        try:
            n = float(payload)
        except (ValueError, TypeError):
            return None
        if n != int(n) or not 1 <= n <= FLOW_LIMITS[field]:
            return None
        return {field: int(n)}
    if key == "reset_filter":
        return {"_reset_filter": True}
    if key == "filter_life":
        try:
            n = float(payload)
        except (ValueError, TypeError):
            return None
        return {"_set_filter_life": int(n)} if n == int(n) else None
    if key == "light":
        if device_type == "one_rfid":
            return {"screenDisplaySwitch": payload == "ON"}
        if device_type == "granary":
            # Granary's own real ATTR_SET_SERVICE captures always resend its
            # full settings snapshot together (volume/audioUrl/enableAudio/
            # lightSwitch/lightAgingType/disableHardwareButton), never a lone
            # changed field alone -- flagged here so devices.py can build
            # that same bundle from currently-known state (see
            # _granary_settings_bundle in devices.py).
            return {"_granary_field": "lightSwitch", "_granary_value": payload == "ON"}
        return {"lightSwitch": 1 if payload == "ON" else 0}
    if key == "buttons_lock":
        return {"_granary_field": "disableHardwareButton", "_granary_value": payload == "ON"}
    if key == "feed_now":
        return {"_feed_now": True}
    if key == "feed_portions":
        try:
            n = float(payload)
        except (ValueError, TypeError):
            return None
        return {"_set_feed_portions": int(n)} if n == int(n) else None
    if key == "open_door":
        return {"_open_door": True}
    if key == "volume":
        try:
            vol = int(float(payload))
        except (ValueError, TypeError):
            return None
        if device_type == "granary":
            return {"_granary_field": "volume", "_granary_value": vol}
        return {"volume": vol}
    if key == "display_text":
        return {"_display_text": payload[:20]}
    if key == "display_icon":
        return {"_display_icon": payload}
    if key == "display_animation":
        return {"_display_animation_name": payload}
    if key == "display_switch":
        return {"_display_switch": payload == "ON"}
    return None
