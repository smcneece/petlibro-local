"""Luma Smart Litter Box (PLLB001) -- EARLY BETA, status only. See luma.py in the app folder."""

import time as _time

import luma

DEVICE_TYPES = ["luma"]

MQTT_MODELS = {"luma": luma.MODEL}

ALERT_MESSAGES = {
    "waste_full":    "Waste bin is full.",
    "waste_missing": "Waste bin is missing.",
    "litter_low":    "Litter is low.",
    "litter_fault":  "The litter box reports a fault.",
    "filter_due":    "Filter replacement is due soon.",
}

DEFAULT_NOTIFICATIONS = {key: True for key in ALERT_MESSAGES}


def compute_alerts(state: dict, cfg: dict, online: bool) -> set:
    notif = cfg.get("notifications", {})
    due = state.get("filterNextReplacementTimestamp")
    found = {
        "waste_full":    state.get("rubbishFullState") is True,
        "waste_missing": luma.waste_bin_missing(state) is True,
        "litter_low":    state.get("luma_low_litter") is True,
        "litter_fault":  luma.fault(state) is True,
        "filter_due":    isinstance(due, (int, float)) and due > 0 and (due - _time.time() * 1000) / 86400000 <= 3,
    }
    return {key for key, on in found.items() if on and notif.get(key, True)}


def track_intake(old_state: dict, new_state: dict, min_grams: float = 5) -> float | None:
    return None
