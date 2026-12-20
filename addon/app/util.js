const BASE = window.__BASE__;
const VERSION = window.__VERSION__;

// Delays calling fn until ms have passed since the last call. Used for
// auto-save fields where rapid repeated changes (e.g. clicking a number
// input's spinner arrows) would otherwise send one command per click.
function _debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

// ── i18n ──────────────────────────────────────────────────────────────────
let _t = {};

// English underneath, so a translation that lacks newer keys shows English text
// for them instead of the raw key.
async function loadLocale(lang) {
  const fetchJson = async code => {
    try {
      const r = await fetch(`${BASE}/locales/${code}.json`);
      return r.ok ? await r.json() : {};
    } catch { return {}; }
  };
  const en = await fetchJson("en");
  const own = lang === "en" ? {} : await fetchJson(lang);
  if (Object.keys(en).length || Object.keys(own).length) _t = {...en, ...own};
}

function t(key, vars = {}) {
  const s = _t[key] || key;
  return s.replace(/\{(\w+)\}/g, (m, k) => (Object.prototype.hasOwnProperty.call(vars, k) ? String(vars[k]) : m));
}

function applyI18n() {
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const key = el.dataset.i18n;
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => { el.placeholder = t(el.dataset.i18nPh); });
}

// ── Toast ─────────────────────────────────────────────────────────────────
function showToast(msg, durationMs = 2500) {
  const el = document.createElement("div");
  el.textContent = msg;
  el.style.cssText = "position:fixed;bottom:80px;left:50%;transform:translateX(-50%);background:var(--pl-surface-2,#2a2a3a);border:1px solid var(--pl-border,#333);border-radius:8px;padding:10px 18px;font-size:13px;z-index:9999;max-width:90vw;text-align:center;pointer-events:none";
  document.body.appendChild(el);
  setTimeout(() => el.remove(), durationMs);
}

// ── Confirm dialog ────────────────────────────────────────────────────────
// Our own replacement for the browser's confirm(): resolves true when the confirm
// button is pressed, false for the cancel button, Escape or a click outside the box.
// `focus` says which button has keyboard focus when it opens ("cancel" by default),
// so a stray Enter or Space picks the safe choice.
function plConfirm({ title = "", message = "", confirmText = "OK", cancelText = "Cancel", danger = false, focus = "cancel" } = {}) {
  return new Promise(resolve => {
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay active pl-confirm";
    const box = document.createElement("div");
    box.className = "modal";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    if (title) {
      const h = document.createElement("div");
      h.className = "modal-title";
      h.textContent = title;
      box.appendChild(h);
    }
    const msg = document.createElement("div");
    msg.className = "pl-confirm-msg";
    msg.textContent = message;
    box.appendChild(msg);
    const row = document.createElement("div");
    row.className = "pl-confirm-actions";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn-secondary";
    cancelBtn.textContent = cancelText;
    const okBtn = document.createElement("button");
    okBtn.type = "button";
    okBtn.className = danger ? "btn-danger" : "btn-primary";
    okBtn.textContent = confirmText;
    row.append(cancelBtn, okBtn);
    box.appendChild(row);
    overlay.appendChild(box);

    const previouslyFocused = document.activeElement;
    const close = result => {
      document.removeEventListener("keydown", onKey, true);
      overlay.remove();
      if (previouslyFocused && previouslyFocused.focus) previouslyFocused.focus();
      resolve(result);
    };
    const onKey = e => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(false); }
      else if (e.key === "Tab") {
        // keep Tab inside the dialog
        e.preventDefault();
        (document.activeElement === cancelBtn ? okBtn : cancelBtn).focus();
      }
    };
    cancelBtn.addEventListener("click", () => close(false));
    okBtn.addEventListener("click", () => close(true));
    overlay.addEventListener("mousedown", e => { if (e.target === overlay) close(false); });
    document.addEventListener("keydown", onKey, true);
    document.body.appendChild(overlay);
    (focus === "confirm" ? okBtn : cancelBtn).focus();
  });
}

// ── State ─────────────────────────────────────────────────────────────────
let _devices = [];
let _pets = [];
let _settings = {};
let _notifyServices = [];
let _currentDevice = null;
let _currentDeviceTab = "overview";
let _editPetId = null;
let _wizardStep = 0;
let _capturePolling = null;
let _lastDeviceRenderKey = "";
let _lastPetRenderKey = "";
let _deviceSort = localStorage.getItem("pl_device_sort") || "name";

const DEVICE_ICONS = {
  dockstream: "💧",
  dockstream2: "💧",
  dockstream2_cordless: "💧",
  dockstream_rfid: "💧",
  one_rfid: "🐾",
  granary: "🥣",
  polar: "🍲",
  luma: "🐈",
};

const DEVICE_REQUIRES_PET = {
  one_rfid: true,
};

function deviceIcon(d) {
  return DEVICE_ICONS[d.device_type] || "🥣";
}

// ── Unit conversion ───────────────────────────────────────────────────────
function useImperial() {
  const u = _settings.units || "auto";
  if (u === "imperial") return true;
  if (u === "metric") return false;
  // auto: en-US → imperial, everything else → metric
  const lang = (navigator.languages?.[0] || navigator.language || "en").toLowerCase();
  return lang === "en-us" || lang.startsWith("en-us");
}

function gramsToDisplay(grams) {
  if (grams == null) return null;
  if (useImperial()) {
    return { value: (grams * 0.033814).toFixed(2), unit: "fl oz" };
  }
  return { value: Math.round(grams).toString(), unit: "ml" };
}

// 1 portion (grainNum) = 10g, confirmed from a community PetLibro HA
// integration's own conversion constants (2026-09-11), and directly confirmed
// against the real OEM app (2026-09-13, minimum feed amount shown as 0.35oz,
// an exact match for 10g). This app's protocol only ever sends/receives the
// plain integer portion count, grams/oz are display-only, computed here.
// Was cup fractions (1/12 cup per portion) until 2026-09-13, switched to oz
// to match the OEM app's own display, which shows oz rather than cups now.
// Units for a feeder's food amount, matching the Petlibro app's per-device
// Food Amount picker. One portion is a fixed scoop of 1/12 US legal cup = 20 ml
// (as the Petlibro app labels it), so cup and ml are exact multiples of the
// portion count. Grams and ounces depend on the food: 10 g per portion is only
// the default, a calibrated device uses its own measured grams.
const FEED_ML_PER_PORTION = 20;
const _CUP_FRACTIONS = {1: "1/12", 2: "1/6", 3: "1/4", 4: "1/3", 5: "5/12", 6: "1/2",
                        7: "7/12", 8: "2/3", 9: "3/4", 10: "5/6", 11: "11/12"};

function fmtCups(n) {
  const whole = Math.floor(n / 12);
  const rem = Math.round(n - whole * 12);
  const frac = rem ? _CUP_FRACTIONS[rem] : "";
  const amount = [whole || "", frac].filter(Boolean).join(" ") || "0";
  return `${amount} ${n > 12 ? "cups" : "cup"}`;
}

// Portions offered for Feed Now and schedules: 12 on the Granary (issue #14, a dual-bowl
// feeder splits each meal in two) and the One RFID (PR #36, like the Petlibro app).
function _portionRange(device) {
  const max = ["granary", "one_rfid"].includes(device?.device_type) ? 12 : 5;
  return Array.from({ length: max }, (_, i) => i + 1);
}

// Air Smart Feeder (PLAF108, serial AF04), handled as a Granary. Its only setting is the
// light: no volume and no Buttons Lock (mirrors granary.is_air in device_types).
function isAirFeeder(device) {
  return (device?.serial || "").toUpperCase().startsWith("AF04") || device?.wire_model === "PLAF108";
}

function fmtPortions(n, gramsPerPortion, unit) {
  if (unit === "cup") return fmtCups(n);
  if (unit === "ml") return `${Math.round(n * FEED_ML_PER_PORTION * 10) / 10} ml`;
  const g = gramsPerPortion || 10;
  const grams = Math.round(n * g * 10) / 10;
  if (unit === "oz" || (unit !== "g" && useImperial())) {
    return `${(grams / 28.349523125).toFixed(2)}oz`;
  }
  return `${grams}g`;
}

const _DISPLAY_ICONS = { 5: "❤ Heart", 6: "🐕 Dog", 7: "🐱 Cat", 8: "🦌 Elk" };
const _DISPLAY_ICON_EMOJIS = { 5: "❤️", 6: "🐕", 7: "🐱", 8: "🦌" };
function _fmtDisplayLabel(d) {
  if (d.display_icon_name) return d.display_icon_name;
  if (d.display_text) return d.display_text;
  if (d.display_icon) return _DISPLAY_ICON_EMOJIS[d.display_icon] || "Icon " + d.display_icon;
  return "";
}

function fmtWater(grams) {
  if (grams == null) return "—";
  const d = gramsToDisplay(grams);
  return `${d.value} ${d.unit}`;
}

function fmtDays(days) {
  if (days == null) return "—";
  return t("unit.days", {n: days});
}

function fmtDuration(secs) {
  const m = Math.floor(secs / 60), s = secs % 60;
  return m > 0 ? `${m}m${String(s).padStart(2, "0")}s` : `${s}s`;
}

// 12 or 24-hour times (issue #33): the Time Format chosen in Settings, or on Auto the one
// in the user's Home Assistant profile, with the same rule HA uses for its automatic
// choices. Like theme.js, this reads HA's page (ingress is on the same origin). In Docker,
// or anywhere outside HA, Auto goes by the browser's own locale.
let _use24Cache = {};
function use24Hour() {
  const chosen = _settings?.time_format;
  if (chosen === "24" || chosen === "12") return chosen === "24";
  let format = "system", language;
  try {
    const locale = window.parent !== window && window.parent.document.querySelector("home-assistant")?.hass?.locale;
    if (locale) { format = locale.time_format; language = locale.language; }
  } catch {}   // not inside HA
  if (format === "24") return true;
  if (format === "12") return false;
  const lang = format === "language" ? language : undefined;
  const key = lang || "";
  if (!(key in _use24Cache)) {
    let sample;
    try { sample = new Date(2023, 0, 1, 22, 0).toLocaleTimeString(lang); }
    catch { sample = new Date(2023, 0, 1, 22, 0).toLocaleTimeString(); }
    _use24Cache[key] = !sample.includes("10");
  }
  return _use24Cache[key];
}

function fmtTime(ts) {
  return new Date(ts).toLocaleTimeString(undefined,
    { hour: "2-digit", minute: "2-digit", hourCycle: use24Hour() ? "h23" : "h12" });
}

function fmtDate(ts) {
  const d = new Date(ts);
  const today = new Date();
  const yesterday = new Date(Date.now() - 86400000);
  if (d.toDateString() === today.toDateString()) return t("time.today");
  if (d.toDateString() === yesterday.toDateString()) return t("time.yesterday");
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function fmtClockTime(hhmm) {
  if (!hhmm) return "--";
  const [h, m] = hhmm.split(":").map(Number);
  return _fmtClock(h, m);
}

// The feeder's FEEDING_PLAN_SERVICE executionTime field is always UTC,
// regardless of the NTP timezone sent to the feeder. The PetLibro app
// silently converts local time to UTC before sending plans. We do the
// same here: display and time-picker use local time; stored value is UTC.
function _tzOffsetHours(tz) {
  // Returns current UTC offset in hours for an IANA timezone name.
  // Uses Intl to format the same moment in both zones, then diffs the strings.
  if (!tz) return -7;
  try {
    const now = new Date();
    const fmt = (zone) => new Intl.DateTimeFormat("sv-SE", {
      timeZone: zone,
      year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit"
    }).format(now).replace(" ", "T") + "Z";
    return (new Date(fmt(tz)) - new Date(fmt("UTC"))) / 3600000;
  } catch(e) {
    return _settings.feeder_tz_offset ?? -7;
  }
}
function _schedTzOffset() {
  const tz = _settings.feeder_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  return _tzOffsetHours(tz);
}
function _utcToLocal(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const mins = ((h * 60 + m + _schedTzOffset() * 60) % 1440 + 1440) % 1440;
  return `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
}
function _localToUtc(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const mins = ((h * 60 + m - _schedTzOffset() * 60) % 1440 + 1440) % 1440;
  return `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
}

// Plan weekdays (repeatDay, 1=Mon..7=Sun) are UTC weekdays on the wire, the same
// as executionTime is a UTC time: confirmed on a One RFID (2026-11-22), a Monday
// 03:48 UTC plan fed on Sunday 8:48 PM Mountain and a Sunday 03:45 UTC plan did
// not. When a local time and its UTC time fall on different dates, the days move
// by one (issue #28). The editor shows and takes local days.
function _shiftDays(days, shift) {
  if (!days || !shift || days.length >= 7) return days ? [...days] : [];
  return [...new Set(days.map(d => ((d - 1 + shift) % 7 + 7) % 7 + 1))].sort((a, b) => a - b);
}
function _planLocalDays(plan) {
  const [h, m] = (plan.executionTime || "00:00").split(":").map(Number);
  const shift = Math.floor((h * 60 + m + Math.round(_schedTzOffset() * 60)) / 1440);
  return _shiftDays(plan.repeatDay || [], shift);
}
function _localDaysToUtc(days, localHHMM) {
  const [h, m] = localHHMM.split(":").map(Number);
  const shift = Math.floor((h * 60 + m - Math.round(_schedTzOffset() * 60)) / 1440);
  return _shiftDays(days, shift);
}

// Rounded, not floored: a value just saved as "N days" is always read back a
// few milliseconds later, so flooring would show N-1 essentially every time
// (20.99999 days floors to 20 even though nothing meaningfully elapsed).
// Days remaining are rounded up everywhere (here and in the Home Assistant sensors),
// so "3 days" shows exactly when a 3-day early warning starts.
// Feeder maintenance early warnings, same numbers as device_types/feeders/maintenance.py
// (issue #17): desiccant and housing 3 days, bowl 1 day, capped at half the interval.
const MAINT_LEAD_DAYS = { desiccant_due: 3, housing_due: 3, bowl_due: 1 };
function maintDueSoon(alert, daysLeft, intervalDays) {
  if (daysLeft == null) return false;
  return daysLeft <= Math.min(MAINT_LEAD_DAYS[alert] || 0, Math.floor(intervalDays / 2));
}

function filterDaysRemaining(d) {
  const ts = d.filterNextReplacementTimestamp;
  if (ts == null) return null;
  return Math.max(0, Math.ceil((ts - Date.now()) / 86400000));
}

function cleaningDaysRemaining(d) {
  const ts = d.last_cleaned_ts;
  const interval = d.cleaning_interval_days ?? 30;
  if (ts == null) return null;
  const due = ts + interval * 86400000;
  return Math.ceil((due - Date.now()) / 86400000);
}

function desiccantDaysRemaining(d) {
  const ts = d.last_desiccant_ts;
  const interval = d.desiccant_life_days ?? 14;
  if (ts == null) return null;
  const due = ts + interval * 86400000;
  return Math.ceil((due - Date.now()) / 86400000);
}
function foodRefillDaysRemaining(d) {
  const ts = d.last_food_refill_ts;
  const interval = d.food_refill_interval_days ?? 14;
  if (ts == null) return null;
  return Math.ceil((ts + interval * 86400000 - Date.now()) / 86400000);
}
function bowlDaysRemaining(d) {
  const ts = d.last_bowl_cleaned_ts;
  const interval = d.bowl_cleaning_interval_days ?? 7;
  if (ts == null) return null;
  return Math.ceil((ts + interval * 86400000 - Date.now()) / 86400000);
}
function housingDaysRemaining(d) {
  const ts = d.last_housing_cleaned_ts;
  const interval = d.housing_cleaning_interval_days ?? 30;
  if (ts == null) return null;
  return Math.ceil((ts + interval * 86400000 - Date.now()) / 86400000);
}
function _fmtClock(h, m) {
  if (use24Hour()) return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  const ampm = h >= 12 ? t("time.pm") : t("time.am");
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${ampm}`;
}
const _WDAY_KEYS = ["time.wday_sun","time.wday_mon","time.wday_tue","time.wday_wed","time.wday_thu","time.wday_fri","time.wday_sat"];
function nextMealLabel(plans) {
  if (!plans || !plans.length) return null;
  const enabled = plans.filter(p => p._enabled !== false);
  if (!enabled.length) return null;
  const now = new Date();
  const nowMin = now.getHours() * 60 + now.getMinutes();
  for (let off = 0; off < 8; off++) {
    const day = new Date(now); day.setDate(day.getDate() + off);
    const plDay = day.getDay() === 0 ? 7 : day.getDay(); // PetLibro: 1=Mon…7=Sun
    const candidates = enabled
      .filter(p => _planLocalDays(p).includes(plDay))
      .map(p => ({ ...p, localTime: _utcToLocal(p.executionTime) }))
      .sort((a, b) => a.localTime.localeCompare(b.localTime));
    for (const plan of candidates) {
      const [h, m] = plan.localTime.split(":").map(Number);
      if (off === 0 && h * 60 + m <= nowMin) continue;
      const at = new Date(day); at.setHours(h, m, 0, 0);
      if (typeof plan.skipEndTime === "number" && at.getTime() < plan.skipEndTime) continue;
      return _fmtClock(h, m);
    }
  }
  return null;
}

function rssiClass(rssi) {
  if (rssi == null) return "rssi-na";
  if (rssi >= -65) return "rssi-good";
  if (rssi >= -80) return "rssi-ok";
  return "rssi-poor";
}

function rssiLabel(rssi) {
  if (rssi == null) return t("signal.none");
  if (rssi >= -65) return `${rssi} dBm — ${t("signal.good")}`;
  if (rssi >= -80) return `${rssi} dBm — ${t("signal.fair")}`;
  return `${rssi} dBm — ${t("signal.poor")}`;
}
