"""Luma Smart Litter Box (PLLB001) -- EARLY BETA, status only.

Tested on one real Luma by mkshb (2026-12-20). It rests on mkshb's protocol notes and captures
(firmware 1.0.21): https://github.com/mkshb/petlibro-mqtt (MIT), and follows the same
rules for operations and visits. Pure Python: messages in, state and visits out.

STATUS ONLY ON PURPOSE. A cat can be inside this device, and one owner reported a
cleaning cycle that did not stop when obstructed. allowed_outgoing() is the single list
of what may be sent to it, enforced where messages leave the app (devices._DeviceGuard).
Don't add an action or a setting there without an owner testing it.

Only the fields listed here are kept. The Luma also sends temporary cloud storage keys,
its Wi-Fi name and camera IDs, which must never reach the saved state or the web UI.
"""

from statistics import median

MODEL = "PLLB001"

KEEP = frozenset({
    "deviceExecState", "deviceAction", "devicePausedWorking", "doorState",
    "rubbishFullState", "rubbishInplaceState",
    "weightPottyPetState", "petCloseState", "aiPetState",
    "cleanModeEnable", "cleanMode", "enableSleepMode",
    "weightSensorError", "weightAbnormal", "doorMotorStuck", "cleaningInterrupted",
    "cleanPointMissing", "originPointMissing", "filterNextReplacementTimestamp",
})
FAULTS = ("weightSensorError", "doorMotorStuck", "cleanPointMissing", "originPointMissing")

FULL_PUSH_MIN_KEYS = 50        # a full snapshot has about 120 fields, a change one to five
ACTIVITIES = ("idle", "cleaning", "leveling", "emptying", "paused", "stopping", "working")
_ACTION_ACTIVITY = {"CLEAN": "cleaning", "LEVELING": "leveling", "EMPTY": "emptying"}
# It pauses itself for about 0.1 s at every start (8192) and at a motor current check (256)
_MOMENTARY_PAUSES = (8192, 256)
STOP_WINDOW_MS = 2000          # an app's stop is only known from an event just after the end

MIN_VISIT_SECS = 5             # shorter: a paw, or the drum coming back
MATCH_MS = 5000                # the Luma's own verdict belongs to a presence this close
SETTLE_MS = 30_000             # weights and findings still arrive after a visit
MIN_CAT_GRAMS = 100.0


def allowed_outgoing(channel: str, cmd) -> bool:
    """The only messages this app may send to a Luma: ask for its state, answer its time
    request, and acknowledge its start-up."""
    return (channel, cmd) in {("service", "ATTR_GET_SERVICE"), ("ntp", "NTP"), ("event", "DEVICE_START_EVENT")}


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def activity(state: dict) -> str | None:
    """What it is doing, None until it has said so."""
    mode = state.get("deviceExecState")
    if not isinstance(mode, str):
        return None
    if mode in ("NORMAL", "PAUSED", "ENDING"):
        return {"NORMAL": "idle", "PAUSED": "paused", "ENDING": "stopping"}[mode]
    return _ACTION_ACTIVITY.get(state.get("deviceAction"), "working")


def waste_bin_missing(state: dict):
    inplace = state.get("rubbishInplaceState")
    return None if not isinstance(inplace, bool) else not inplace


def waste_bin_full(state: dict):
    """The Luma reports the bin as full while it is pulled out (rubbishFullState goes true
    the moment the bin leaves, false when it is back). A missing bin is not a full one."""
    if waste_bin_missing(state) is True:
        return False
    full = state.get("rubbishFullState")
    return full if isinstance(full, bool) else None


def fault(state: dict):
    """True with any hardware fault, None before the first full state."""
    known = [state[k] for k in FAULTS if k in state]
    return any(bool(v) for v in known) if known else None


class Tracker:
    """Follows one Luma. feed() returns the visits and cleanings that are complete."""

    def __init__(self, state: dict | None = None):
        self.state = {k: v for k, v in (state or {}).items() if k in KEEP or k.startswith("luma_")}
        self._presence = None      # (start ms, was it working)
        self._visits = []          # waiting for SETTLE_MS: {"start", "end", "pet"}
        self._logged = []          # start times already reported
        self._weights = []         # (ms, grams above the tare, from the scale)
        self._findings = []        # (ms, "urination" ...)
        self._cleaned = None       # (end ms) waiting to see whether it was a stop

    def _running(self) -> bool:
        return self.state.get("deviceExecState") in ("EXEC", "PAUSED", "ENDING")

    def feed(self, cmd, data: dict) -> list[dict]:
        ts = data.get("ts") if _num(data.get("ts")) else None
        if cmd == "ATTR_PUSH_EVENT":
            self._push(data, ts)
        elif cmd == "DEVICE_EXECUTE_EVENT":
            self._execute(data, ts)
        elif cmd == "LOW_LITTER_STATE" and isinstance(data.get("currentState"), bool):
            self.state["luma_low_litter"] = data["currentState"]
        elif cmd == "AI_DETECTION_EVENTS":
            if isinstance(data.get("lowLitterStatus"), bool):
                self.state["luma_low_litter"] = data["lowLitterStatus"]
            self._detections(data, ts)
        elif cmd == "DEVICE_WEIGHT_EVENT":
            self._scale(data, ts)
        elif cmd == "PET_POTTY_EVENT":
            self._verdict(data)
        return self._complete(ts) if ts is not None else []

    # ── operations ─────────────────────────────────────────────────────────
    def _push(self, data: dict, ts):
        full = len(data) >= FULL_PUSH_MIN_KEYS
        if full and "deviceAction" not in data:
            self.state.pop("deviceAction", None)     # left out when idle
        running = self._running()
        self.state.update({k: v for k, v in data.items() if k in KEEP})
        if not full and "weightPottyPetState" in data and ts is not None:
            self._present(data["weightPottyPetState"], ts)
        # It never announces the end of its state; the clean-up point going back to 0 is the end
        if not full and data.get("cleanUpPoint") == 0 and running:
            self._finish(self.state.get("deviceAction"), ts)

    def _execute(self, data: dict, ts):
        raw = data.get("action")
        stop = isinstance(raw, str) and raw.startswith("STOP_")
        step = data.get("execStep")
        if step == "EXECUTE_END":
            self._finish(raw if stop else data.get("deviceAction") or raw, ts)
            return
        if step == "EXECUTE_SUSPEND" and data.get("errorCode") in _MOMENTARY_PAUSES:
            return
        if isinstance(data.get("deviceExecState"), str):
            self.state["deviceExecState"] = data["deviceExecState"]
        if isinstance(data.get("deviceAction"), str):
            self.state["deviceAction"] = data["deviceAction"]

    def _finish(self, action, ts):
        before = self.state.get("deviceExecState")
        self.state["deviceExecState"] = "NORMAL"
        self.state.pop("deviceAction", None)
        if isinstance(action, str) and action.startswith("STOP_"):
            if self._cleaned is not None and ts is not None and ts - self._cleaned < STOP_WINDOW_MS:
                self._cleaned = None                  # it was stopped, so it is not a cleaning
        elif action == "CLEAN" and before in ("EXEC", "PAUSED") and ts is not None:
            self._cleaned = ts

    # ── visits ─────────────────────────────────────────────────────────────
    def _present(self, present, ts):
        if present is True:
            if self._presence is None:
                self._presence = (ts, self._running())
        elif present is False and self._presence is not None:
            start, busy = self._presence
            self._presence = None
            if not busy and not self._running() and ts - start >= MIN_VISIT_SECS * 1000:
                self._add(start, ts, None)

    def _verdict(self, data: dict):
        """The Luma says which of its pets it was, around the time the cat leaves."""
        start, secs, pet = data.get("startTime"), data.get("duration"), data.get("petId")
        if _num(start) and start > 0:
            self._add(int(start), int(start + (secs if _num(secs) and secs > 0 else 0) * 1000),
                      pet if _num(pet) and pet > 0 else None, verdict=True)

    def _add(self, start: int, end: int, pet, verdict: bool = False):
        for v in self._visits:
            if start <= v["end"] + MATCH_MS and end >= v["start"] - MATCH_MS:
                if verdict:      # its own figures win over ours
                    v.update(start=start, end=end, pet=pet, verdict=True)
                return
        if any(abs(start - s) <= MATCH_MS for s in self._logged):
            return
        self._visits.append({"start": start, "end": end, "pet": pet, "verdict": verdict})

    def _scale(self, data: dict, ts):
        first, tare, rows = data.get("execTime"), data.get("tareValue"), data.get("content")
        if not (_num(first) and _num(tare) and isinstance(rows, list) and rows and ts is not None):
            return
        step = (ts - first) / len(rows)
        for i, row in enumerate(rows):
            grams = row.get("weight") if isinstance(row, dict) else None
            if _num(grams) and grams - tare >= MIN_CAT_GRAMS:
                self._weights.append((first + step * (i + 1), grams - tare, True))
        del self._weights[:-400]

    def _detections(self, data: dict, ts):
        for r in data.get("results") or []:
            if not isinstance(r, dict) or ts is None:
                continue
            if _num(r.get("obsWeight")) and r["obsWeight"] >= MIN_CAT_GRAMS:
                self._weights.append((ts, r["obsWeight"], False))
            kind = r.get("type")
            if isinstance(kind, str) and kind and kind != "cat" and len(kind) <= 40:
                self._findings.append((ts, kind))
        del self._findings[:-100]
        del self._weights[:-400]

    def _complete(self, ts) -> list[dict]:
        out = []
        if self._cleaned is not None and ts - self._cleaned >= STOP_WINDOW_MS:
            self.state["luma_last_clean"] = int(self._cleaned)
            out.append({"type": "litter_clean", "ts": int(self._cleaned)})
            self._cleaned = None
        for v in [v for v in self._visits if ts >= v["end"] + SETTLE_MS]:
            self._visits.remove(v)
            self._logged = (self._logged + [v["start"]])[-20:]
            lo, hi = v["start"], v["end"] + MATCH_MS
            near = [w for w in self._weights if lo <= w[0] <= hi]
            grams = [w[1] for w in near if w[2]] or [w[1] for w in near]   # the scale first
            found = []
            for at, kind in self._findings:
                if lo <= at <= hi and kind not in found:
                    found.append(kind)
            visit = {"type": "litter_visit", "ts": int(v["start"]),
                     "duration_secs": round((v["end"] - v["start"]) / 1000),
                     "weight_grams": round(median(grams)) if grams else None,
                     "luma_pet_id": v["pet"], "findings": found}
            self.state["luma_last_visit"] = {k: visit[k] for k in ("ts", "duration_secs", "weight_grams", "findings")}
            out.append(visit)
        return out
