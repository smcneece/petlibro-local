// ── Device detail modal ────────────────────────────────────────────────────
function openDeviceModal(device) {
  _currentDevice = device;
  _currentDeviceTab = "overview";

  const imgEl = document.getElementById("detail-img");
  const imgUrl = cardImageUrl(device);
  imgEl.innerHTML = imgUrl
    ? `<img src="${escHtml(imgUrl)}" alt="">`
    : `<span>${deviceIcon(device)}</span>`;

  document.getElementById("detail-name").textContent = device.name || device.device_type || device.serial;
  document.getElementById("detail-room").textContent = device.room || "";

  const badge = document.getElementById("detail-status-badge");
  badge.textContent = device.online ? t("device.online") : t("device.offline");
  badge.className = `status-badge ${device.online ? "online" : "offline"}`;

  const rssiEl = document.getElementById("detail-rssi");
  rssiEl.className = `rssi-badge ${rssiClass(device.rssi)}`;
  rssiEl.textContent = rssiLabel(device.rssi);
  const fwEl = document.getElementById("detail-fw");
  if (device.softwareVersion) {
    fwEl.textContent = `fw: ${device.softwareVersion}`;
    fwEl.style.display = "";
  } else {
    fwEl.style.display = "none";
  }

  const hwEl = document.getElementById("detail-hw");
  if (device.hardwareVersion) {
    hwEl.textContent = `hw: ${device.hardwareVersion}`;
    hwEl.style.display = "";
  } else {
    hwEl.style.display = "none";
  }

  const powerEl = document.getElementById("detail-power");
  if (device.device_type === "one_rfid" && device.electricQuantity != null && device.electricQuantity > 0) {
    const onAC = device.powerType !== 2;
    powerEl.textContent = onAC ? `🔌 ${t("power.ac")}` : `🔋 ${device.electricQuantity}%`;
    powerEl.style.display = "";
  } else {
    powerEl.style.display = "none";
  }

  // Device clock vs real time, from heartbeats. Positive = device is slow.
  // Uses the same Clock Correction Threshold as the correction itself, so this
  // normally reads "in sync".
  const clockEl = document.getElementById("detail-clock");
  const off = device.clock_offset_secs;
  if (device.online && off != null) {
    const mag = Math.abs(off) >= 120 ? `${Math.round(Math.abs(off) / 60)}m` : `${Math.abs(off)}s`;
    clockEl.textContent = Math.abs(off) <= (_settings.clock_correction_threshold_secs ?? 30) ? `🕒 ${t("clock.synced")}`
      : off > 0 ? `🕒 ${t("clock.slow", { n: mag })}` : `🕒 ${t("clock.fast", { n: mag })}`;
    clockEl.style.display = "";
  } else {
    clockEl.style.display = "none";
  }

  const isFeeder = device.device_type === "one_rfid" || device.device_type === "granary";
  const isFountain = device.device_type?.startsWith("dockstream");
  document.querySelectorAll(".dtab").forEach(b => {
    b.classList.toggle("active", b.dataset.dtab === "overview");
    if (b.dataset.dtab === "log") b.style.display = "";
    if (b.dataset.dtab === "schedule") b.style.display = isFeeder ? "" : "none";
    if (b.dataset.dtab === "led") b.style.display = device.device_type === "one_rfid" ? "" : "none";
    if (b.dataset.dtab === "controls") b.style.display = isFountain ? "" : "none";
    if (b.dataset.dtab === "maintenance") b.style.display = device.device_type === "polar" || device.device_type === "luma" ? "none" : "";
  });

  renderDeviceTab("overview");

  document.getElementById("btn-detail-delete").onclick = () => deleteDevice(device.serial);
  document.getElementById("btn-detail-edit").onclick = openEditDevice;
  document.getElementById("modal-device").classList.add("open");
}

function renderDeviceTab(tabName) {
  _currentDeviceTab = tabName;
  const content = document.getElementById("dtab-content");
  if (tabName === "overview") content.innerHTML = buildOverviewTab(_currentDevice);
  else if (tabName === "controls") content.innerHTML = buildControlsTab(_currentDevice);
  else if (tabName === "led") content.innerHTML = buildLedTab(_currentDevice);
  else if (tabName === "maintenance") content.innerHTML = buildMaintenanceTab(_currentDevice);
  else if (tabName === "log") {
    content.innerHTML = `<p style="color:var(--pl-subtext);padding:16px 0;text-align:center">Loading...</p>`;
    if (_currentDevice.device_type === "one_rfid" || _currentDevice.device_type === "granary" || _currentDevice.device_type === "polar" || _currentDevice.device_type === "luma") {
      api("GET", `/api/devices/${_currentDevice.serial}/feeder-log`)
        .then(log => { content.innerHTML = buildFeederLogTab(_currentDevice, log); })
        .catch(() => { content.innerHTML = `<p style="color:var(--pl-danger);padding:16px 0">${t("device_modal.load_failed_log")}</p>`; });
    } else if (_currentDevice.device_type?.startsWith("dockstream")) {
      api("GET", `/api/devices/${_currentDevice.serial}/fountain-log`)
        .then(log => { content.innerHTML = buildFountainLogTab(_currentDevice, log); })
        .catch(() => { content.innerHTML = `<p style="color:var(--pl-danger);padding:16px 0">${t("device_modal.load_failed_log")}</p>`; });
    } else {
      api("GET", `/api/devices/${_currentDevice.serial}/intake?days=7`)
        .then(history => { content.innerHTML = buildLogTab(_currentDevice, history); })
        .catch(() => { content.innerHTML = `<p style="color:var(--pl-danger);padding:16px 0">${t("device_modal.load_failed_intake")}</p>`; });
    }
    return;
  }
  else if (tabName === "schedule") {
    content.innerHTML = `<p style="color:var(--pl-subtext);padding:16px 0;text-align:center">Loading...</p>`;
    _loadSchedule()
      .then(plans => {
        _schedPlans = plans;
        content.innerHTML = buildScheduleTab(plans);
        wireScheduleTabHandlers();
      })
      .catch(() => { content.innerHTML = `<p style="color:var(--pl-danger);padding:16px 0">${t("device_modal.load_failed_schedule")}</p>`; });
    return;
  }
  else if (tabName === "notifications") content.innerHTML = buildNotificationsTab(_currentDevice);
  wireDeviceTabHandlers(tabName);
}

// ── Overview tab ──────────────────────────────────────────────────────────
function buildOverviewTab(device) {
  if (device.device_type === "polar") return buildPolarOverview(device);
  if (device.device_type === "luma") return buildLumaOverview(device);
  const filterDays = filterDaysRemaining(device);
  const filterClass = filterDays != null && filterDays <= 3 ? "danger" : "accent";
  const cleanDays = cleaningDaysRemaining(device);
  const cleanClass = cleanDays != null && cleanDays < 1 ? "danger" : "";
  const intakeHtml = device.intake_today_grams > 0
    ? `<div class="detail-stat">
        <div class="detail-stat-label">${t("overview.intake_today")}</div>
        <div class="detail-stat-value accent">${escHtml(fmtWater(device.intake_today_grams))}</div>
      </div>`
    : "";
  const cleanHtml = cleanDays != null
    ? `<div class="detail-stat">
        <div class="detail-stat-label">${t("overview.next_clean")}</div>
        <div class="detail-stat-value ${cleanClass}">${escHtml(fmtDays(Math.max(0, cleanDays)))}</div>
      </div>`
    : "";

  let petIntakeHtml = "";
  if (device.device_type === "dockstream_rfid") {
    const pets = device.pets || [];
    if (pets.length) {
      const rows = pets.map(p => `
      <div class="intake-row">
        <div class="intake-avatar">${p.image_url ? `<img src="${escHtml(p.image_url)}" alt="${escHtml(p.name)}">` : "🐾"}</div>
        <div class="intake-info">
          <div class="intake-name">${escHtml(p.name || t("pet.unnamed"))}</div>
          <div class="intake-stats">${p.visits ? t("overview.pet_intake_stats", {duration: fmtDuration(p.duration_secs || 0), n: p.visits}) : t("overview.pet_intake_none")}</div>
        </div>
        <div class="intake-value">${escHtml(fmtWater(p.grams || 0))}</div>
      </div>`).join("");
      petIntakeHtml = `
  <div class="tab-section-heading" style="margin-top:18px">${t("overview.pet_activity")}</div>
  <div class="intake-list">${rows}</div>`;
    }
  }

  if (device.device_type === "one_rfid") {
    const foodOk     = device.surplusGrain;
    const foodClass  = foodOk === false ? "danger" : "accent";
    const powerIsAC  = device.powerType !== 2;
    const hasBattery = device.electricQuantity != null && device.electricQuantity > 0;
    const lowPct     = device.battery_low_pct ?? 20;
    const battClass  = hasBattery && device.electricQuantity <= lowPct ? "danger" : "";
    const closeSpeed = device.coverCloseSpeed ?? "FAST";
    const openMode   = device.coverOpenMode   ?? "CUSTOM";
    const closeSec   = device.closeDoorTimeSec ?? 10;
    const childLock  = device.childLockSwitch  ?? false;
    const soundOn    = device.soundSwitch !== false;
    const volume     = device.volume ?? 50;
    const foodLabel = foodOk === false ? t("food.low") : foodOk === true ? t("food.ok") : "—";
    const battPct  = hasBattery
      ? `${device.electricQuantity}% (${powerIsAC ? t("power.ac") : t("power.battery")})`
      : (powerIsAC ? t("power.ac") : "—");
    return `<div class="detail-stats">
      <div class="detail-stat" style="padding:8px 14px">
        <div class="detail-stat-label">${t("overview.food_level")}</div>
        <div class="detail-stat-value ${foodClass}">${foodLabel}</div>
      </div>
      <div class="detail-stat" style="padding:8px 14px">
        <div class="detail-stat-label">${t("overview.battery")}</div>
        <div class="detail-stat-value ${battClass}">${battPct}</div>
      </div>
    </div>
    <div style="margin-top:16px">
      <div class="tab-section-heading">${t("overview.controls")}</div>
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">
        <label style="white-space:nowrap;font-size:13px;color:var(--pl-subtext)">${t("overview.portions")}</label>
        <select class="form-input" id="feeder-portions" style="width:110px">
          ${_portionRange(device).map(n => `<option value="${n}"${n === 1 ? " selected" : ""}>${fmtPortions(n, device.calibrated_grams_per_portion, device.feed_unit)}</option>`).join("")}
        </select>
        <button class="btn-primary" id="btn-feed-now" style="flex:1">${t("overview.feed_now")}</button>
      </div>
      <div style="display:flex;gap:8px;margin-top:8px">
        <button class="btn-secondary" id="btn-open-lid" style="flex:1">${t("overview.open_lid")}</button>
        <button class="btn-secondary" id="btn-close-lid" style="flex:1">${t("overview.close_lid")}</button>
      </div>
    </div>
    <div style="margin-top:16px">
      <div class="form-row">
        <label class="form-label">${t("overview.lid_mode")}</label>
        <select class="form-input" id="feeder-cover-open-mode">
          <option value="KEEP_CLOSE" ${openMode === "KEEP_CLOSE" ? "selected" : ""}>${t("overview.lid_always_closed")}</option>
          <option value="CUSTOM"     ${openMode === "CUSTOM"     ? "selected" : ""}>${t("overview.lid_auto_close")}</option>
          <option value="KEEP_OPEN"  ${openMode === "KEEP_OPEN"  ? "selected" : ""}>${t("overview.lid_stay_open")}</option>
        </select>
      </div>
      <div style="display:flex;gap:8px">
        <div style="flex:1">
          <label class="form-label">${t("overview.close_speed")}</label>
          <select class="form-input" id="feeder-cover-close-speed">
            <option value="FAST" ${closeSpeed === "FAST" ? "selected" : ""}>${t("overview.close_speed_fast")}</option>
            <option value="SLOW" ${closeSpeed === "SLOW" ? "selected" : ""}>${t("overview.close_speed_slow")}</option>
          </select>
        </div>
        <div style="flex:1">
          <label class="form-label">${t("overview.auto_close_sec")}</label>
          <input class="form-input" id="feeder-close-door-sec" type="number" min="1" max="10" value="${closeSec}">
        </div>
      </div>
      <div class="form-row" style="align-items:center;gap:16px;flex-wrap:wrap;margin-top:8px">
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer">
          <input type="checkbox" id="feeder-sound-switch" ${soundOn ? "checked" : ""}> ${t("overview.sound")}
          <input class="form-input" id="feeder-volume" type="number" min="0" max="100" value="${volume}" style="width:72px;margin-left:4px">
        </label>
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer">
          <input type="checkbox" id="feeder-child-lock" ${childLock ? "checked" : ""}> ${t("overview.child_lock")}
        </label>
      </div>
      ${_hoursBlock("hrs-sound", t("hours.sound_heading"),
          device.sound_hours_mode || (device.soundAgingType === 2 ? "custom" : "all"),
          device.sound_start_local || (device.soundStartTimeUtc ? _utcToLocal(device.soundStartTimeUtc) : ""), device.sound_end_local || (device.soundEndTimeUtc ? _utcToLocal(device.soundEndTimeUtc) : ""),
          t("hours.sound_hint"))}
    </div>
    ${(!device.pets?.length) ? `
    <div style="background:rgba(224,168,85,.12);border:1px solid rgba(224,168,85,.5);color:var(--pl-warning);border-radius:var(--pl-radius-sm);padding:10px 12px;font-size:13px;margin-top:14px;line-height:1.5">
      ${t("overview.no_pets")}
    </div>` : ""}`;
  }

  if (device.device_type === "granary") {
    // No RFID, no lid on this model (issue #8) -- see device_types/feeders/
    // granary.py for what's confirmed vs deliberately not built yet.
    const foodOk     = device.surplusGrain;
    const foodClass  = foodOk === false ? "danger" : "accent";
    const foodLabel  = foodOk === false ? t("food.low") : foodOk === true ? t("food.ok") : "—";
    const hasBattery = device.electricQuantity != null && device.electricQuantity > 0;
    const lowPct     = device.battery_low_pct ?? 20;
    const battClass  = hasBattery && device.electricQuantity <= lowPct ? "danger" : "";
    const battLabel  = hasBattery ? `${device.electricQuantity}%` : "—";
    const lightOn    = !!device.lightSwitch;
    const lockOn     = !!device.disableHardwareButton;
    const volume     = device.volume ?? 50;
    const air        = isAirFeeder(device);
    return `<div class="detail-stats">
      <div class="detail-stat" style="padding:8px 14px">
        <div class="detail-stat-label">${t("overview.food_level")}</div>
        <div class="detail-stat-value ${foodClass}">${foodLabel}</div>
      </div>
      <div class="detail-stat" style="padding:8px 14px">
        <div class="detail-stat-label">${t("overview.battery")}</div>
        <div class="detail-stat-value ${battClass}">${battLabel}</div>
      </div>
    </div>
    <div style="margin-top:16px">
      <div class="tab-section-heading">${t("overview.controls")}</div>
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">
        <label style="white-space:nowrap;font-size:13px;color:var(--pl-subtext)">${t("overview.portions")}</label>
        <select class="form-input" id="feeder-portions" style="width:110px">
          ${_portionRange(device).map(n => `<option value="${n}"${n === 1 ? " selected" : ""}>${fmtPortions(n, device.calibrated_grams_per_portion, device.feed_unit)}</option>`).join("")}
        </select>
        <button class="btn-primary" id="btn-feed-now" style="flex:1">${t("overview.feed_now")}</button>
      </div>
    </div>
    <div class="toggle-list" style="margin-top:16px">
      <div class="toggle-row">
        <span class="toggle-label">${t("overview.light")}</span>
        <button class="toggle-switch ${lightOn ? "sw-on" : "sw-off"}" id="ctrl-granary-light"></button>
      </div>
      ${air ? "" : `<div class="toggle-row">
        <span class="toggle-label">${t("overview.buttons_lock")}</span>
        <button class="toggle-switch ${lockOn ? "sw-on" : "sw-off"}" id="ctrl-granary-lock"></button>
      </div>`}
    </div>
    ${air ? "" : `<div class="form-row" style="margin-top:8px">
      <label class="form-label">${t("overview.volume")}</label>
      <input class="form-input" id="feeder-granary-volume" type="number" min="0" max="100" value="${volume}">
    </div>`}`;
  }

  return `<div class="detail-stats">
    <div class="detail-stat">
      <div class="detail-stat-label">${t("overview.water_level")}</div>
      <div class="detail-stat-value accent">${escHtml(fmtWater(device.water_ml ?? null))}</div>
    </div>
    <div class="detail-stat">
      <div class="detail-stat-label">${t("overview.filter_due")}</div>
      <div class="detail-stat-value ${filterClass}">${escHtml(fmtDays(filterDays))}</div>
    </div>
    ${intakeHtml}
    ${cleanHtml}
  </div>${petIntakeHtml}`;
}

// Polls /api/devices for a scale-calibration ack newer than sentAt, up to
// ~6s. Returns "container" (code 3007 -- water container still on the
// scale), "ok" (a response carrying the "zero_standar" baseline msg), or
// "unknown" if nothing definitive showed up in the window.
async function _pollCalibrationResult(serial, sentAt) {
  for (let i = 0; i < 6; i++) {
    await new Promise(r => setTimeout(r, 1000));
    try {
      const list = await api("GET", "/api/devices");
      const dev = list.find(x => x.serial === serial);
      const cal = dev && dev._scale_calibration;
      if (cal && cal.ts >= sentAt - 2000) {
        if (cal.code === 3007) return "container";
        if ((cal.msg || "").includes("zero_standar")) return "ok";
      }
    } catch(e) {}
  }
  return "unknown";
}

// ── Controls tab (fountains) ──────────────────────────────────────────────
function buildControlsTab(device) {
  const pumpOn = !device.waterStopSwitch;
  const lightOn = !!device.lightSwitch;
  const filterLedOn = !!device.filterLedSwitch;
  const waterType = device.useWaterType ?? 0;
  const waterInterval = device.useWaterInterval ?? 15;
  const waterDuration = device.useWaterDuration ?? 15;
  const lightStart = device.light_start_time || "08:00";
  const lightEnd = device.light_end_time || "20:00";
  // lightAgingType 1=static/manual, 2=scheduled. Confirmed working on real
  // hardware, both directions -- see toggles.js's toggleLightScheduleEnabled
  // for the history of what it took to get here.
  const scheduleEnabled = device.lightAgingType === 2;
  return `
  <div class="toggle-list">
    ${device.device_type === "dockstream" ? "" : `<div class="toggle-row">
      <span class="toggle-label">${t("overview.pump")}</span>
      <button class="toggle-switch ${pumpOn ? "sw-on" : "sw-off"}" id="ctrl-pump"></button>
    </div>`}
    <div class="toggle-row">
      <span class="toggle-label">${t("overview.light")}</span>
      <button class="toggle-switch ${lightOn ? "sw-on" : "sw-off"}" id="ctrl-light"></button>
    </div>
    <div class="toggle-row">
      <span class="toggle-label">${t("overview.filter_indicator")}</span>
      <button class="toggle-switch ${filterLedOn ? "sw-on" : "sw-off"}" id="ctrl-filter-led"></button>
    </div>
  </div>
  <p class="form-hint">${t("overview.filter_indicator_hint")}</p>
  <div class="form-row">
    <label class="form-label">${t("overview.flow_mode")}</label>
    <select class="form-select" id="ctrl-water-type">
      <option value="0" ${waterType === 0 ? "selected" : ""}>${t("overview.flow_continuous")}</option>
      <option value="1" ${waterType === 1 ? "selected" : ""}>${t("overview.flow_intermittent")}</option>
      ${device.device_type === "dockstream2_cordless" || waterType === 2 ? `<option value="2" ${waterType === 2 ? "selected" : ""}>${t("overview.flow_smart")}</option>` : ""}
    </select>
  </div>
  <div id="intermittent-settings" style="${waterType === 1 ? "" : "display:none"}">
    <div class="form-row">
      <label class="form-label">${t("overview.on_duration")}</label>
      <input class="form-input" id="ctrl-water-duration" type="number" min="1" max="60" value="${waterDuration}">
    </div>
    <div class="form-row">
      <label class="form-label">${t("overview.off_interval")}</label>
      <input class="form-input" id="ctrl-water-interval" type="number" min="1" max="120" value="${waterInterval}">
    </div>
    <button class="btn-primary" id="btn-apply-schedule">${t("overview.apply_schedule")}</button>
  </div>
  <div class="tab-section-heading" style="margin-top:18px">${t("overview.light_schedule")}</div>
  <div class="toggle-row">
    <span class="toggle-label">${t("overview.light_schedule_enabled")}</span>
    <button class="toggle-switch ${scheduleEnabled ? "sw-on" : "sw-off"}" id="ctrl-light-schedule-enabled"></button>
  </div>
  <div class="form-row">
    <label class="form-label">${t("overview.light_start")}</label>
    <input class="form-input" id="ctrl-light-start" type="time" value="${lightStart}">
  </div>
  <div class="form-row">
    <label class="form-label">${t("overview.light_end")}</label>
    <input class="form-input" id="ctrl-light-end" type="time" value="${lightEnd}">
  </div>
  <button class="btn-primary" id="btn-apply-light-schedule">${t("overview.apply_light_schedule")}</button>
  <p class="form-hint">${t("overview.light_schedule_enabled_hint")}</p>

  <div class="tab-section-heading" style="margin-top:18px">${t("overview.calibrate_scale")}</div>
  <button class="btn-secondary" id="btn-calibrate-scale">${t("overview.calibrate_scale")}</button>
  <p class="form-hint">${t("overview.calibrate_scale_hint")}</p>`;
}

// LED tab (One RFID): display on/off and hours, scrolling text, icon editor,
// animations and the animation editor. Moved out of Overview.
function buildLedTab(device) {
  return `    <div style="margin-top:16px">
      <div class="tab-section-heading">${t("overview.led_display")}</div>
      <div class="toggle-row">
        <span class="toggle-label">${t("hours.display_show")}</span>
        <button class="toggle-switch ${(device.screenDisplaySwitch ?? device.enableScreenDisplay ?? true) ? "sw-on" : "sw-off"}" id="hrs-display-switch"></button>
      </div>
      ${_hoursBlock("hrs-display", t("hours.display_heading"),
          device.display_hours_mode || (device.screenDisplayAgingType === 2 ? "custom" : "all"),
          device.display_start_local || (device.screenDisplayStartTimeUtc ? _utcToLocal(device.screenDisplayStartTimeUtc) : ""), device.display_end_local || (device.screenDisplayEndTimeUtc ? _utcToLocal(device.screenDisplayEndTimeUtc) : ""),
          t("hours.display_hint"))}
      <div class="form-row" style="margin-top:14px">
        <label class="form-label">${t("overview.scrolling_text")}</label>
        <div style="display:flex;gap:8px">
          <input class="form-input" id="feeder-display-text" type="text" maxlength="20" placeholder="e.g. MOCHI" value="${escHtml(device.display_text || "")}" oninput="this.value=this.value.toUpperCase()">
          <button class="btn-secondary" id="btn-send-display-text" style="flex-shrink:0">Send</button>
        </div>
        <p class="form-hint">${t("overview.display_text_hint")}</p>
      </div>
      <button class="btn-secondary" id="btn-open-icon-editor" style="width:100%;margin-top:4px">${t("overview.icon_editor_btn")}</button>
      <div class="form-row" style="margin-top:14px">
        <label class="form-label">${t("anim.heading")}</label>
        <select class="form-input" id="anim-select"><option>${t("anim.loading")}</option></select>
        <canvas id="anim-preview" width="260" height="70" style="width:100%;max-width:260px;margin-top:8px;border-radius:6px;background:#10101a;display:block"></canvas>
        <div style="display:flex;gap:8px;align-items:center;margin-top:8px">
          <label style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("anim.speed")}</label>
          <input type="range" id="anim-speed" min="2" max="8" value="4" style="flex:1">
          <button class="btn-secondary" id="anim-send" style="flex-shrink:0">${t("anim.send")}</button>
        </div>
        <p class="form-hint">${t("anim.hint")}</p>
        <button class="btn-secondary" id="btn-open-anim-editor" style="width:100%">${t("animed.open")}</button>
      </div>
      <div class="form-row" style="margin-top:14px">
        <label class="form-label">${t("petname.heading")}</label>
        <div style="display:flex;gap:8px;align-items:center">
          <span style="flex:1;font-size:14px">${device.pets && device.pets.length && device.pets[0].name ? escHtml(device.pets[0].name) : `<span style="color:var(--pl-subtext)">${t("petname.none")}</span>`}</span>
          <button class="btn-secondary" id="btn-send-pet-name" style="flex-shrink:0"${device.pets && device.pets.length && device.pets[0].name ? "" : " disabled"}>${t("petname.send")}</button>
        </div>
        <p class="form-hint">${t("petname.hint")}</p>
      </div>
    </div>`;
}

// ── Collar pairing (One RFID, maintenance tab) ───────────────────────────
// The server pairs in the background; this section polls its status, so it
// survives tab switches and a reopened modal.
function _collarStatus(device) {
  const tag = device.last_paired_rfid_tag;
  if (!tag) return t("collar.unknown");
  const pet = _pets.find(p => String(p.rfid_tag ?? "") === String(tag));
  return t("collar.last_paired", {tag: escHtml(tag)}) + (pet ? ` · ${escHtml(pet.name || "")}` : "");
}

function _collarSection(device) {
  const preselect = device.pets?.[0]?.id;
  const options = [`<option value="">${t("collar.no_pet")}</option>`].concat(_pets.map(p =>
    `<option value="${escHtml(p.id)}" ${p.id === preselect ? "selected" : ""}>${escHtml(p.name || p.id)}</option>`));
  return `
  <div id="collar-section" style="margin-bottom:18px">
    <div class="tab-section-heading">${t("collar.heading")}</div>
    <p class="form-hint" data-collar="status">${_collarStatus(device)}</p>
    <div class="form-row">
      <label class="form-label">${t("collar.pet")}</label>
      <select class="form-select" data-collar="pet">${options.join("")}</select>
    </div>
    <p class="form-hint">${t("collar.replaces")}</p>
    <button class="btn-secondary" data-collar="pair" style="width:100%">${t("collar.pair")}</button>
    <p class="form-hint" data-collar="msg" style="margin-top:10px"></p>
    <button class="btn-secondary" data-collar="cancel" style="display:none">${t("collar.cancel")}</button>
  </div>`;
}

// serial -> attempt this browser started but has not shown the result of yet,
// so a pairing that ends while the modal is closed is still reported.
const _collarUnseenAttempt = {};

const _COLLAR_DONE_KEYS = {
  pet_removed: "collar.done_pet_removed",
  tag_taken: "collar.done_tag_taken",
  save_failed: "collar.done_save_failed",
};

const _collarRunning = state => state === "waiting" || state === "pairing";

function _wireCollarPairing(d) {
  const sec = document.getElementById("collar-section");
  if (!sec) return;
  const [status, petSelect, pairButton, message, cancelButton] =
    ["status", "pet", "pair", "msg", "cancel"].map(name => sec.querySelector(`[data-collar="${name}"]`));
  const base = `/api/devices/${d.serial}/rfid`;
  const httpStatus = e => parseInt(String(e.message), 10);        // api() errors start with it
  const errText = e => String(e.message || e).replace(/^\d+\s*/, "");
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  let attempt = null;     // the pairing this section is showing
  let polling = false;

  const show = (text, color = "") => {
    message.textContent = text || "";
    message.style.color = color;
  };
  // idle | submitting | waiting | pairing
  const setControls = phase => {
    const active = _collarRunning(phase);
    pairButton.disabled = petSelect.disabled = active || phase === "submitting";
    cancelButton.style.display = active ? "" : "none";
    cancelButton.disabled = phase !== "waiting";
  };
  const finish = () => {
    attempt = null;
    delete _collarUnseenAttempt[d.serial];
  };
  const render = s => {
    if (s.pet_id !== undefined) petSelect.value = s.pet_id || "";
    if (_collarRunning(s.state)) {
      setControls(s.state);
      show(t(s.state === "waiting" ? "collar.hold" : "collar.pairing"));
      return;
    }
    finish();
    setControls("idle");
    if (s.state === "done") {
      _patchDevice(d.serial, {last_paired_rfid_tag: s.tag});
      const pet = s.pet_linked && _pets.find(p => p.id === s.pet_id);
      if (pet) pet.rfid_tag = s.tag;
      status.innerHTML = _collarStatus({...d, last_paired_rfid_tag: s.tag});
      show(t(_COLLAR_DONE_KEYS[s.pet_note] || "collar.done", {tag: s.tag}),
           s.pet_note ? "var(--pl-danger)" : "var(--pl-accent)");
    } else {
      show(s.message || "", s.state === "cancelled" ? "" : "var(--pl-danger)");
    }
  };
  const follow = s => {
    attempt = s.attempt;
    render(s);
    poll();
  };
  const poll = async () => {
    if (polling) return;
    polling = true;
    try {
      while (sec.isConnected && attempt) {
        await sleep(1500);
        if (!sec.isConnected || !attempt) return;
        let s;
        try { s = await api("GET", `${base}/pair`); } catch { continue; }
        if (!sec.isConnected || !attempt) return;
        if (s.attempt === attempt) { render(s); continue; }
        // Ours is gone (app restarted) or another browser started a new one.
        finish();
        setControls("idle");
        if (_collarRunning(s.state)) { attempt = s.attempt; render(s); }
        else show(s.state === "none" ? t("collar.lost") : "");
      }
    } finally {
      polling = false;
    }
  };

  // Pick up a pairing that is still running, or show how ours ended meanwhile.
  api("GET", `${base}/pair`).then(s => {
    if (!sec.isConnected || attempt) return;
    const unseen = _collarUnseenAttempt[d.serial];
    if (_collarRunning(s.state)) return follow(s);
    if (s.attempt && s.attempt === unseen) return render(s);
    if (unseen && s.state === "none") show(t("collar.lost"));
    delete _collarUnseenAttempt[d.serial];
  }).catch(() => {});

  pairButton.onclick = async () => {
    setControls("submitting");
    show(t("collar.hold"));
    try {
      const s = await api("POST", `${base}/pair`, {pet_id: petSelect.value || null});
      _collarUnseenAttempt[d.serial] = s.attempt;
      if (sec.isConnected) follow(s);
    } catch (e) {
      if (!sec.isConnected) return;
      setControls("idle");
      show(errText(e), "var(--pl-danger)");
    }
  };

  cancelButton.onclick = async () => {
    const a = attempt;
    if (!a) return;
    cancelButton.disabled = true;
    try {
      await api("POST", `${base}/cancel`, {attempt: a});   // the result arrives by polling
    } catch (e) {
      if (!sec.isConnected || attempt !== a) return;
      const code = httpStatus(e);
      if (code === 409) show(t("collar.too_late"));
      else if (code !== 404) { show(errText(e), "var(--pl-danger)"); cancelButton.disabled = false; }
    }
  };
}

// ── Maintenance tab ───────────────────────────────────────────────────────

function buildMaintenanceTab(device) {
  if (device.device_type === "one_rfid" || device.device_type === "granary") {
    const foodDays = foodRefillDaysRemaining(device);
    const dDays    = desiccantDaysRemaining(device);
    const bowlDays = bowlDaysRemaining(device);
    const housDays = housingDaysRemaining(device);
    const fdCol = foodDays != null && foodDays <= 0 ? "var(--pl-danger)" : "var(--pl-accent)";
    // red from the same moment the early-warning alert starts (issue #17)
    const dCol  = maintDueSoon("desiccant_due", dDays, device.desiccant_life_days ?? 14) ? "var(--pl-danger)" : "var(--pl-accent)";
    const bCol  = maintDueSoon("bowl_due", bowlDays, device.bowl_cleaning_interval_days ?? 7) ? "var(--pl-danger)" : "var(--pl-accent)";
    const hCol  = maintDueSoon("housing_due", housDays, device.housing_cleaning_interval_days ?? 30) ? "var(--pl-danger)" : "var(--pl-accent)";
    return `${device.device_type === "one_rfid" ? _collarSection(device) : ""}
    <div class="tab-section-heading">${t("maint.food_tank")}</div>
    <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
      <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.next_refill_in")}</span>
      <input class="form-input" id="maint-food-refill-days" type="number" min="0" max="365"
        value="${foodDays != null ? Math.max(0, Math.round(foodDays)) : ""}"
        placeholder="${foodDays != null ? "" : t("maint.bowl_not_set")}"
        style="max-width:90px;color:${fdCol}">
    </div>
    <label class="form-label">${t("maint.refill_every")}</label>
    <div style="display:flex;gap:8px;margin-bottom:18px">
      <input class="form-input" id="maint-food-refill-interval" type="number" min="1" max="365" value="${device.food_refill_interval_days ?? 14}" style="flex:1">
      <button class="btn-secondary" id="btn-record-food-refill" style="flex-shrink:0">${t("maint.record_food_refill")}</button>
    </div>

    <div class="tab-section-heading">${t("maint.desiccant")}</div>
    <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
      <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.days_remaining")}</span>
      <input class="form-input" id="maint-desiccant-days" type="number" min="0" max="730"
        value="${dDays != null ? Math.max(0, Math.round(dDays)) : ""}"
        placeholder="${dDays != null ? "" : t("maint.desiccant_not_set")}"
        style="max-width:90px;color:${dCol}">
    </div>
    <label class="form-label">${t("maint.desiccant_replace_every")}</label>
    <div style="display:flex;gap:8px;margin-bottom:18px">
      <input class="form-input" id="maint-desiccant-life" type="number" min="1" max="365" value="${device.desiccant_life_days ?? 14}" style="flex:1">
      <button class="btn-secondary" id="btn-reset-desiccant" style="flex-shrink:0">${t("maint.reset_desiccant")}</button>
    </div>

    <div class="tab-section-heading">${t("maint.bowl")}</div>
    <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
      <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.next_clean_in")}</span>
      <input class="form-input" id="maint-bowl-days" type="number" min="0" max="365"
        value="${bowlDays != null ? Math.max(0, Math.round(bowlDays)) : ""}"
        placeholder="${bowlDays != null ? "" : t("maint.bowl_not_set")}"
        style="max-width:90px;color:${bCol}">
    </div>
    <label class="form-label">${t("maint.bowl_clean_every")}</label>
    <div style="display:flex;gap:8px;margin-bottom:18px">
      <input class="form-input" id="maint-bowl-interval" type="number" min="1" max="90" value="${device.bowl_cleaning_interval_days ?? 7}" style="flex:1">
      <button class="btn-secondary" id="btn-record-bowl" style="flex-shrink:0">${t("maint.record_bowl")}</button>
    </div>

    <div class="tab-section-heading">${t("maint.housing")}</div>
    <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
      <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.next_clean_in")}</span>
      <input class="form-input" id="maint-housing-days" type="number" min="0" max="365"
        value="${housDays != null ? Math.max(0, Math.round(housDays)) : ""}"
        placeholder="${housDays != null ? "" : t("maint.bowl_not_set")}"
        style="max-width:90px;color:${hCol}">
    </div>
    <label class="form-label">${t("maint.bowl_clean_every")}</label>
    <div style="display:flex;gap:8px;margin-bottom:18px">
      <input class="form-input" id="maint-housing-interval" type="number" min="1" max="365" value="${device.housing_cleaning_interval_days ?? 30}" style="flex:1">
      <button class="btn-secondary" id="btn-record-housing" style="flex-shrink:0">${t("maint.record_housing")}</button>
    </div>

    <div class="tab-section-heading">${t("maint.feed_sounds")}</div>
    <p class="form-hint">${t("maint.feed_sounds_hint")}</p>
    <div class="form-row">
      <label class="form-label">${t("maint.feed_sound_select")}</label>
      <select class="form-select" id="maint-audio-select">
        <option value="" data-i18n="maint.feed_sound_loading">${t("maint.feed_sound_loading")}</option>
      </select>
    </div>
    <button class="btn-secondary" id="btn-push-audio" style="width:100%">${t("maint.push_sound")}</button>
    <p class="form-hint" id="maint-audio-status"></p>`;
  }

  const filterDays = filterDaysRemaining(device);
  const filterLifeDays = device.filter_life_days ?? 30;
  const cleanDays = cleaningDaysRemaining(device);
  const cleanInterval = device.cleaning_interval_days ?? 30;
  const imperial = useImperial();
  const lowWaterGrams = device.low_water_ml ?? 500;
  const lowWaterDisplay = imperial ? (lowWaterGrams * 0.033814).toFixed(1) : lowWaterGrams;
  const lowWaterUnit = imperial ? "fl oz" : "ml";

  const filterClass = filterDays != null && filterDays <= 3 ? "danger" : "accent";
  const cleanClass = cleanDays != null && cleanDays < 1 ? "danger" : "";

  const fCol = filterDays != null && filterDays <= 3 ? "var(--pl-danger)" : "var(--pl-accent)";
  const cCol = cleanDays  != null && cleanDays  <  1 ? "var(--pl-danger)" : "";
  return `
  <div class="tab-section-heading">${t("maint.filter")}</div>
  <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
    <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.days_remaining")}</span>
    <input class="form-input" id="maint-filter-days" type="number" min="0" max="730"
      value="${filterDays != null ? Math.max(0, Math.round(filterDays)) : ""}"
      style="max-width:90px;${fCol ? `color:${fCol}` : ""}">
  </div>
  <label class="form-label">${t("maint.filter_life")}</label>
  <div style="display:flex;gap:8px;margin-bottom:18px">
    <input class="form-input" id="maint-filter-life" type="number" min="1" max="365" value="${filterLifeDays}" style="flex:1">
    <button class="btn-secondary" id="btn-reset-filter" style="flex-shrink:0">${t("maint.reset_filter")}</button>
  </div>

  <div class="tab-section-heading">${t("maint.cleaning")}</div>
  <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
    <span style="font-size:13px;color:var(--pl-subtext);white-space:nowrap">${t("maint.next_cleanup_in")}</span>
    <input class="form-input" id="maint-clean-days" type="number" min="0" max="365"
      value="${cleanDays != null ? Math.max(0, Math.round(cleanDays)) : ""}"
      style="max-width:90px;${cCol ? `color:${cCol}` : ""}">
  </div>
  <label class="form-label">${t("maint.cleanup_interval")}</label>
  <div style="display:flex;gap:8px;margin-bottom:18px">
    <input class="form-input" id="maint-clean-interval" type="number" min="1" max="90" value="${cleanInterval}" style="flex:1">
    <button class="btn-secondary" id="btn-record-clean" style="flex-shrink:0">${t("maint.record_cleaning")}</button>
  </div>

  <div class="tab-section-heading">${t("maint.low_water")}</div>
  <div class="form-row">
    <label class="form-label">${t("maint.low_water_threshold", {unit: escHtml(lowWaterUnit)})}</label>
    <input class="form-input" id="maint-low-water" type="number" min="0" value="${lowWaterDisplay}">
  </div>
${["dockstream", "dockstream2", "dockstream_rfid"].includes(device.device_type) ? `
  <div class="tab-section-heading">${t("maint.empty_weight")}</div>
  <label class="form-label">${t("maint.empty_weight_label")}</label>
  <div style="display:flex;gap:8px;margin-bottom:8px">
    <input class="form-input" id="maint-empty-weight" type="number" min="0" max="1500" value="${Math.round(device.empty_weight ?? 600)}" style="flex:1">
    <button class="btn-secondary" id="btn-set-empty-weight" style="flex-shrink:0">${t("maint.set_empty_weight")}</button>
  </div>
  <p class="form-hint">${t("maint.empty_weight_hint")}</p>` : ""}

  <div class="tab-section-heading">${t("maint.drink_detection")}</div>
  <div class="form-row">
    <label class="form-label">${t("maint.min_drink_label")}</label>
    <input class="form-input" id="maint-min-drink" type="number" min="1" max="200" value="${device.min_drink_grams ?? 5}">
  </div>
  <p class="form-hint">${t("maint.min_drink_hint")}</p>`;
}

// ── Custom feed sounds (feeder maintenance tab) ────────────────────────────
async function _wireFeedSoundControls(device, selectEl) {
  const statusEl = document.getElementById("maint-audio-status");
  const pushBtn  = document.getElementById("btn-push-audio");

  async function refreshList() {
    try {
      const names = await api("GET", "/api/audio");
      selectEl.innerHTML = names.length
        ? names.map(n => `<option value="${escHtml(n)}">${escHtml(n)}</option>`).join("")
        : `<option value="">${t("maint.feed_sound_none")}</option>`;
    } catch {
      selectEl.innerHTML = `<option value="">${t("maint.feed_sound_none")}</option>`;
    }
  }
  await refreshList();

  if (pushBtn) {
    pushBtn.onclick = async () => {
      const name = selectEl.value;
      if (!name) { statusEl.textContent = t("maint.feed_sound_select_first"); return; }
      pushBtn.disabled = true;
      statusEl.textContent = t("maint.pushing");
      try {
        await api("POST", `/api/devices/${device.serial}/push-audio`, { name });
        statusEl.textContent = t("maint.push_success");
      } catch(e) {
        statusEl.textContent = t("maint.push_failed", {error: e.message});
      } finally {
        pushBtn.disabled = false;
      }
    };
  }
}

// ── Log tab ───────────────────────────────────────────────────────────────
function buildLogTab(device, history) {
  const hasData = history && history.some(d => d.grams > 0);
  if (!hasData) {
    return `<div style="text-align:center;padding:32px 0">
      <div style="font-size:40px;margin-bottom:8px">💧</div>
      <p class="form-hint">${t("log.no_intake")}</p>
    </div>`;
  }
  const maxGrams = Math.max(...history.map(d => d.grams), 1);
  const today = new Date().toISOString().split("T")[0];
  const yesterday = new Date(Date.now() - 86400000).toISOString().split("T")[0];

  return `<div class="tab-section-heading">${t("log.water_heading")}</div>
  <div class="intake-log">
    ${history.map(d => {
      let label;
      if (d.date === today) label = t("time.today");
      else if (d.date === yesterday) label = t("time.yesterday");
      else label = new Date(d.date + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
      const pct = d.grams > 0 ? Math.max(4, Math.round(d.grams / maxGrams * 100)) : 0;
      const val = d.grams > 0 ? fmtWater(d.grams) : "—";
      return `<div class="intake-row">
        <div class="intake-label">${escHtml(label)}</div>
        <div class="intake-bar-wrap"><div class="intake-bar" style="width:${pct}%"></div></div>
        <div class="intake-value">${escHtml(val)}</div>
      </div>`;
    }).join("")}
  </div>`;
}

// ── Feeder log tab ────────────────────────────────────────────────────────
function buildFeederLogTab(device, entries) {
  if (!entries || !entries.length) {
    return `<div style="text-align:center;padding:32px 0">
      <div style="font-size:40px;margin-bottom:8px">🐾</div>
      <p class="form-hint">${t("log.no_activity")}</p>
    </div>`;
  }
  const petName = (device.pets && device.pets.length === 1) ? device.pets[0].name : null;

  let lastDate = null;
  const rows = entries.map(e => {
    const dateLabel = fmtDate(e.ts);
    const dateHeader = dateLabel !== lastDate
      ? `<div class="tab-section-heading" style="margin-top:${lastDate ? "16px" : "0"}">${escHtml(dateLabel)}</div>`
      : "";
    lastDate = dateLabel;

    let line;
    if (e.type === "food_dispensed") {
      const portions = fmtPortions(e.portions, device.calibrated_grams_per_portion, device.feed_unit);
      const key = e.source === "manual" ? "log.food_dispensed_manual"
        : e.source === "scheduled" ? "log.food_dispensed_scheduled"
        : "log.food_dispensed"; // older entries logged before this distinction existed
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${t(key, {portions: escHtml(portions)})}`;
    } else if (e.type === "pet_eating") {
      const who = petName ? escHtml(petName) : t("pet.unnamed");
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${t("log.pet_ate", {name: who, duration: escHtml(fmtDuration(e.duration_secs))})}`;
    } else if (e.type === "polar_feed") {
      line = polarLogLine(e);
    } else if (e.type === "litter_visit" || e.type === "litter_clean") {
      line = lumaLogLine(e, petName);
    } else if (e.type === "door_open") {
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${t("log.door_open", {duration: escHtml(fmtDuration(e.duration_secs))})}`;
    } else {
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${escHtml(e.type)}`;
    }
    return `${dateHeader}<div style="padding:6px 0;border-bottom:1px solid var(--pl-border);font-size:0.9rem">${line}</div>`;
  }).join("");

  return `<div class="tab-section-heading">${t("log.activity_heading")}</div>${rows}`;
}

// ── Fountain log tab ──────────────────────────────────────────────────────
function buildFountainLogTab(device, entries) {
  if (!entries || !entries.length) {
    return `<div style="text-align:center;padding:32px 0">
      <div style="font-size:40px;margin-bottom:8px">💧</div>
      <p class="form-hint">${t("log.no_activity")}</p>
    </div>`;
  }

  const solePetName = (device.pets && device.pets.length === 1) ? device.pets[0].name : null;

  let lastDate = null;
  const rows = entries.map(e => {
    const dateLabel = fmtDate(e.ts);
    const dateHeader = dateLabel !== lastDate
      ? `<div class="tab-section-heading" style="margin-top:${lastDate ? "16px" : "0"}">${escHtml(dateLabel)}</div>`
      : "";
    lastDate = dateLabel;

    let line;
    if (e.type === "drink" && e.rfid_tag) {
      const matched = (device.pets || []).find(p => p.id === e.pet_id);
      const who = matched ? matched.name : (solePetName || t("pet.unnamed"));
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${t("log.pet_drank", {name: escHtml(who), volume: escHtml(fmtWater(e.grams))})}`;
    } else if (e.type === "drink") {
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${t("log.drink", {volume: escHtml(fmtWater(e.grams))})}`;
    } else {
      line = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span> ${escHtml(e.type)}`;
    }
    return `${dateHeader}<div style="padding:6px 0;border-bottom:1px solid var(--pl-border);font-size:0.9rem">${line}</div>`;
  }).join("");

  return `<div class="tab-section-heading">${t("log.activity_heading")}</div>${rows}`;
}

// ── Schedule tab ──────────────────────────────────────────────────────────
const _DAY_KEYS = ["time.day_mon","time.day_tue","time.day_wed","time.day_thu","time.day_fri","time.day_sat","time.day_sun"];
function _DAYS() { return _DAY_KEYS.map(k => t(k)); }
// repeatDay uses 1=Mon...6=Sat,7=Sun
const _RDAY = [1,2,3,4,5,6,7];

function _schedDayLabel(repeatDay) {
  if (!repeatDay || repeatDay.length === 0) return t("schedule.no_days");
  if (repeatDay.length === 7) return t("schedule.daily");
  const sorted = [...repeatDay].sort((a,b)=>a-b);
  if (sorted.join(",") === "1,2,3,4,5") return t("schedule.weekdays");
  if (sorted.join(",") === "6,7") return t("schedule.weekends");
  const days = _DAYS();
  return sorted.map(d => days[d===7?6:d-1]).join(", ");
}

// Device Sound hours / LED Display hours (One RFID). Same fields the vendor
// app's two screens send: All day, or a Custom time window (local HH:MM).
function _hoursBlock(id, heading, mode, start, end, hint) {
  const custom = mode === "custom";
  return `<div class="form-row" style="margin-top:8px">
    <label class="form-label">${heading}</label>
    <select class="form-input" id="${id}-mode">
      <option value="all" ${custom ? "" : "selected"}>${t("hours.all_day")}</option>
      <option value="custom" ${custom ? "selected" : ""}>${t("hours.custom")}</option>
    </select>
  </div>
  <div id="${id}-times" style="${custom ? "" : "display:none"}">
    <div style="display:flex;gap:8px">
      <div style="flex:1"><label class="form-label">${t("hours.from")}</label>
        <input class="form-input" id="${id}-start" type="time" value="${start || "08:00"}"></div>
      <div style="flex:1"><label class="form-label">${t("hours.until")}</label>
        <input class="form-input" id="${id}-end" type="time" value="${end || "20:00"}"></div>
    </div>
  </div>
  <button class="btn-secondary" id="${id}-apply" style="width:100%;margin-top:8px">${t("hours.apply")}</button>
  <p class="form-hint">${hint}</p>`;
}

// Skip today: the Petlibro app's per-plan skipEndTime (epoch ms, OBSERVED as
// the end of the day, local midnight). A plan with a skipEndTime in the future
// does not run until then.
function _feederNowParts() {
  const off = _schedTzOffset();
  const localMs = Date.now() + off * 3600000;
  const d = new Date(localMs);
  return {
    min: d.getUTCHours() * 60 + d.getUTCMinutes(),
    wday: d.getUTCDay() === 0 ? 7 : d.getUTCDay(),
    midnightEndMs: Math.floor(localMs / 86400000) * 86400000 + 86400000 - off * 3600000,
  };
}
function _planSkipped(plan) {
  return typeof plan.skipEndTime === "number" && plan.skipEndTime > Date.now();
}
// How many days ahead the plan's next occurrence is (0 = later today), or null
// if it never runs. Skipping it sets skipEndTime to the end of that local day,
// the same rule the Petlibro app uses for a same-day skip.
function _nextOccurrenceDayOffset(plan) {
  const days = _planLocalDays(plan);
  if (!days.length) return null;
  const now = _feederNowParts();
  const [h, m] = _utcToLocal(plan.executionTime || "00:00").split(":").map(Number);
  for (let off = 0; off < 8; off++) {
    const wday = ((now.wday - 1 + off) % 7) + 1;
    if (!days.includes(wday)) continue;
    if (off === 0 && h * 60 + m <= now.min) continue;
    return off;
  }
  return null;
}
function _skipLabelKey(plan) {
  const midnight = _feederNowParts().midnightEndMs;
  if (plan.skipEndTime <= midnight) return "schedule.skipped";
  if (plan.skipEndTime <= midnight + 86400000) return "schedule.skipped_tomorrow";
  return "schedule.skipped_later";
}

// LED animations: built-in presets (animations.py), previewed here and sent to
// the feeder as a multi-frame DISPLAY_MATRIX_SERVICE.
let _animPresets = null;
let _animTimer = null;
function _drawAnimFrame(canvas, frame) {
  const ctx = canvas.getContext("2d");
  const cell = canvas.width / 26;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let r = 0; r < 7; r++) {
    for (let c = 0; c < 26; c++) {
      const on = (frame[r] >> (25 - c)) & 1;
      ctx.fillStyle = on ? "#fff0c8" : "#262636";
      ctx.beginPath();
      ctx.arc(c * cell + cell / 2, r * cell + cell / 2 + 3, cell * 0.38, 0, Math.PI * 2);
      ctx.fill();
    }
  }
}
async function _wireAnimations(d) {
  const sel = document.getElementById("anim-select");
  const canvas = document.getElementById("anim-preview");
  const speed = document.getElementById("anim-speed");
  const sendBtn = document.getElementById("anim-send");
  if (!sel || !canvas) return;
  if (!_animPresets) {
    try { _animPresets = await api("GET", "/api/animations"); } catch { _animPresets = []; }
  }
  if (!document.getElementById("anim-select")) return;   // tab changed while loading
  sel.innerHTML = _animPresets.map((a, i) => `<option value="${i}">${a.custom ? "\u2605 " : ""}${escHtml(a.name)} (${a.count})</option>`).join("");
  const current = () => _animPresets[+sel.value];
  const play = () => {
    if (_animTimer) clearInterval(_animTimer);
    const a = current();
    if (!a) return;
    let i = 0;
    _animTimer = setInterval(() => {
      if (!canvas.isConnected) { clearInterval(_animTimer); _animTimer = null; return; }
      _drawAnimFrame(canvas, a.frames[i++ % a.frames.length]);
    }, Math.max(1, +speed.value) * 25);
  };
  speed.value = _animPresets[0]?.interval || 4;
  sel.onchange = () => { speed.value = current().interval; play(); };
  speed.oninput = play;
  play();
  sendBtn.onclick = async () => {
    const a = current();
    if (!a) return;
    const orig = sendBtn.textContent;
    sendBtn.textContent = t("overview.sending");
    sendBtn.disabled = true;
    try {
      await api("POST", `/api/devices/${d.serial}/command`, { _display_animation: { frames: a.frames, interval: +speed.value, loop: true, name: a.name } });
      sendBtn.textContent = t("overview.sent");
    } catch(e) {
      sendBtn.textContent = t("overview.failed");
      alert(t("overview.cmd_failed", {error: e.message}));
    }
    setTimeout(() => { sendBtn.textContent = orig; sendBtn.disabled = false; }, 2000);
  };
}

function buildScheduleTab(plans) {
  // Display in chronological (local time) order for readability, but keep
  // data-idx pointing at each plan's real position in the underlying array --
  // that's what edit/delete/toggle and the push-to-feeder order are keyed on,
  // and nothing about storage or the feeder protocol requires sorted order.
  const order = plans.map((_, i) => i).sort((a, b) =>
    _utcToLocal(plans[a].executionTime || "00:00").localeCompare(_utcToLocal(plans[b].executionTime || "00:00"))
  );
  const rows = order.map(i => {
    const plan = plans[i];
    const enabled = plan._enabled !== false;
    const skipped = _planSkipped(plan);
    const dayLabel = _schedDayLabel(_planLocalDays(plan));
    const portions = plan.grainNum || 1;
    const sound = plan.enableAudio ? ` · ${t("schedule.sound_times", {n: plan.audioTimes||1})}` : "";
    return `<div class="sched-row${enabled?"":' disabled'}" data-idx="${i}">
      <div class="sched-time">${escHtml(fmtClockTime(_utcToLocal(plan.executionTime||"00:00")))}</div>
      <div class="sched-meta">${escHtml(dayLabel)} · ${escHtml(fmtPortions(portions, _currentDevice?.calibrated_grams_per_portion, _currentDevice?.feed_unit))}${escHtml(sound)}${skipped ? ` · <span style="color:var(--pl-warning)">${t(_skipLabelKey(plan))}</span>` : ""}</div>
      <div class="sched-actions">
        ${skipped || _nextOccurrenceDayOffset(plan) !== null ? `<button class="sched-skip-btn" data-idx="${i}" title="${t(skipped ? "schedule.undo_skip" : "schedule.skip_today")}" style="background:none;border:1px solid ${skipped ? "var(--pl-warning)" : "var(--pl-border)"};border-radius:6px;cursor:pointer;padding:3px 8px;font-size:12px;line-height:1.2;color:${skipped ? "var(--pl-warning)" : "var(--pl-text)"}">${t(skipped ? "schedule.undo_btn" : "schedule.skip_btn")}</button>` : ""}
        <button class="sched-toggle${enabled?" on":""}" data-idx="${i}" title="${enabled?"Disable":"Enable"}"></button>
        <button class="sched-edit-btn" data-idx="${i}" title="Edit">✏️</button>
        <button class="sched-del-btn" data-idx="${i}" title="Delete" style="background:none;border:none;cursor:pointer;padding:4px;color:var(--pl-danger,#e05252);font-size:16px;line-height:1;opacity:0.8">&#x2715;</button>
      </div>
    </div>`;
  }).join("");

  const days = _DAYS();
  const form = `<div class="sched-form" id="sched-form">
    <div class="form-row">
      <label>${t("schedule.time")} <span id="sf-tz-hint" style="font-weight:400;color:var(--pl-subtext)"></span></label>
      <input type="time" class="form-input" id="sf-time" value="08:00">
    </div>
    <div class="form-row">
      <label>${t("schedule.days")}</label>
      <div class="day-chips" id="sf-days">
        ${days.map((d,i)=>`<div class="day-chip on" data-rday="${_RDAY[i]}">${d}</div>`).join("")}
      </div>
    </div>
    <div class="form-row">
      <label>${t("schedule.portions")}</label>
      <div class="portion-chips" id="sf-portions">
        ${_portionRange(_currentDevice).map(n=>`<div class="portion-chip${n===1?" on":""}" data-n="${n}">${escHtml(fmtPortions(n, _currentDevice?.calibrated_grams_per_portion, _currentDevice?.feed_unit))}</div>`).join("")}
      </div>
    </div>
    <div class="form-row" style="display:flex;align-items:center;gap:10px">
      <input type="checkbox" id="sf-sound" style="width:16px;height:16px;accent-color:var(--pl-accent);flex-shrink:0">
      <label for="sf-sound" style="margin:0;flex-shrink:0">${t("schedule.sound")}</label>
      <span id="sf-sound-times-wrap" style="display:flex;align-items:center;gap:6px;margin-left:6px">
        <label style="margin:0;flex-shrink:0;font-size:12px;color:var(--pl-subtext)">×</label>
        <input type="number" class="form-input" id="sf-sound-times" value="1" min="1" max="5" style="width:52px;padding:4px 8px">
      </span>
    </div>
    <div style="display:flex;gap:8px;margin-top:12px">
      <button class="btn-primary" id="sf-save" style="flex:1">${t("schedule.save")}</button>
      <button class="btn-secondary" id="sf-cancel" style="flex:1">${t("schedule.cancel")}</button>
    </div>
    <input type="hidden" id="sf-edit-idx" value="">
  </div>`;

  const addBtn = `<button class="btn-secondary" id="sched-add-btn" style="width:100%;margin-bottom:10px">${t("schedule.add")}</button>`;

  const _fu = _currentDevice?.feed_unit || "auto";
  const unitOpt = (v, key) => `<option value="${v}"${_fu === v ? " selected" : ""}>${t(key)}</option>`;
  const calSection = (_currentDevice?.device_type === "one_rfid" || _currentDevice?.device_type === "granary") ? `
    <div class="tab-section-heading" style="margin-top:18px">${t("feed_unit.heading")}</div>
    <select class="form-select" id="feed-unit-select">
      ${unitOpt("auto", "feed_unit.auto")}${unitOpt("cup", "feed_unit.cup")}${unitOpt("oz", "feed_unit.oz")}${unitOpt("g", "feed_unit.g")}${unitOpt("ml", "feed_unit.ml")}
    </select>
    <p class="form-hint" style="margin-top:6px">${t("feed_unit.hint")}</p>
    <div class="tab-section-heading" style="margin-top:18px">${t("maint.feed_calibration")}</div>
    <p class="form-hint">${_currentDevice.calibrated_grams_per_portion
      ? t("maint.feed_calibration_set", {grams: _currentDevice.calibrated_grams_per_portion})
      : t("maint.feed_calibration_unset")}</p>
    <div style="display:flex;gap:8px">
      <button class="btn-secondary" id="btn-calibrate-feed" style="flex:1">${t("maint.calibrate_feed")}</button>
      ${_currentDevice.calibrated_grams_per_portion ? `<button class="btn-secondary" id="btn-reset-feed-calibration" style="flex-shrink:0;color:var(--pl-danger)">${t("maint.reset_calibration")}</button>` : ""}
    </div>
    <div style="display:flex;align-items:center;gap:8px;margin-top:8px;flex-wrap:wrap">
      <span style="font-size:13px;color:var(--pl-subtext)">${t("maint.grams_direct")}</span>
      <input class="form-input" id="feed-grams-direct" type="number" min="0.1" max="${CAL_MAX_GRAMS}" step="0.1"
        value="${_currentDevice.calibrated_grams_per_portion ?? ""}" placeholder="10" style="width:90px">
      <span style="font-size:13px;color:var(--pl-subtext)">g</span>
      <button class="btn-secondary" id="btn-feed-grams-save" style="flex-shrink:0">${t("maint.grams_save")}</button>
    </div>` : "";

  const _paused = !!_currentDevice?.schedules_paused;
  const pauseRow = `<div class="toggle-row">
      <span class="toggle-label">${t("schedule.run_all")}</span>
      <button class="toggle-switch ${_paused ? "sw-off" : "sw-on"}" id="sched-run-all"></button>
    </div>
    <p class="form-hint" style="margin-bottom:12px;${_paused ? "color:var(--pl-danger)" : ""}">${t(_paused ? "schedule.paused_note" : "schedule.run_all_hint")}</p>`;

  return `<div class="tab-section-heading">${t("schedule.heading")}</div>
    ${pauseRow}
    ${addBtn}
    ${form}
    <div class="sched-list" id="sched-list">${rows || `<p style="color:var(--pl-subtext);text-align:center;padding:12px 0">${t("schedule.no_plans")}</p>`}</div>
    <p style="font-size:11px;color:var(--pl-subtext);margin-top:4px">${t("schedule.sync_note")}</p>
    ${calSection}`;
}

// Highest grams per portion accepted (wizard or typed); the server checks the same
const CAL_MAX_GRAMS = 200;

// In-memory plans for schedule tab editing
let _schedPlans = [];
let _schedRevision = null;   // revision of the plans in _schedPlans (X-Plan-Revision)

// Loads the plans together with their revision; the two always travel as a pair.
async function _loadSchedule() {
  const r = await fetch(`${BASE}/api/devices/${_currentDevice.serial}/feeding-plans`);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  const plans = await r.json();
  _schedRevision = r.headers.get("X-Plan-Revision");   // only together with the plans
  return plans;
}

async function _saveSchedule() {
  // The server refuses (409) if the plans changed since they were loaded (e.g. a
  // daylight saving shift); then reload instead of overwriting that change.
  const rev = _schedRevision ? `?revision=${encodeURIComponent(_schedRevision)}` : "";
  const ok = await api("POST", `/api/devices/${_currentDevice.serial}/feeding-plans${rev}`, _schedPlans).catch(e => {
    if (String(e.message).startsWith("409")) {
      showToast(String(e.message).slice(4).trim() || t("device_modal.schedule_reload_changed"), 8000);
      renderDeviceTab("schedule");
    }
    return null;
  });
  // The server may adjust what was saved: continue from its list and revision.
  // An edit form opened meanwhile points at a row index of the old list, so
  // close it rather than let it write onto whatever is at that index now.
  if (ok) {
    _schedPlans = await _loadSchedule().catch(() => _schedPlans);
    const form = document.getElementById("sched-form");
    if (form) form.classList.remove("open");
    const idx = document.getElementById("sf-edit-idx");
    if (idx) idx.value = "";
  }
  return ok;
}

function wireScheduleTabHandlers() {
  const list = document.getElementById("sched-list");
  const form = document.getElementById("sched-form");
  if (!list || !form) return;

  const runAll = document.getElementById("sched-run-all");
  if (runAll) {
    runAll.onclick = async () => {
      const pause = !_currentDevice.schedules_paused;
      try {
        await api("POST", `/api/devices/${_currentDevice.serial}/schedules-paused`, { paused: pause });
        _patchDevice(_currentDevice.serial, { schedules_paused: pause });
        renderDeviceTab("schedule");
      } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
    };
  }

  const unitSel = document.getElementById("feed-unit-select");
  if (unitSel) {
    unitSel.onchange = async () => {
      const v = unitSel.value;
      await api("POST", `/api/devices/${_currentDevice.serial}`, { feed_unit: v === "auto" ? null : v });
      _patchDevice(_currentDevice.serial, { feed_unit: v === "auto" ? null : v });
      renderDeviceTab("schedule");
    };
  }
  const calibrateBtn = document.getElementById("btn-calibrate-feed");
  if (calibrateBtn) calibrateBtn.onclick = () => openFeedCalibration(_currentDevice);
  // issue #25: type a grams-per-portion you already measured, instead of the wizard
  const gramsSave = document.getElementById("btn-feed-grams-save");
  if (gramsSave) {
    gramsSave.onclick = async () => {
      const v = Math.round(parseFloat(document.getElementById("feed-grams-direct").value) * 10) / 10;
      if (!(v >= 0.1 && v <= CAL_MAX_GRAMS)) { showToast(t("maint.grams_invalid", { max: CAL_MAX_GRAMS }), 5000); return; }
      try {
        await api("POST", `/api/devices/${_currentDevice.serial}`, { calibrated_grams_per_portion: v });
        _patchDevice(_currentDevice.serial, { calibrated_grams_per_portion: v });
        renderDeviceTab("schedule");
      } catch (e) { showToast(String(e.message || e).replace(/^\d+\s*/, ""), 5000); }
    };
  }
  const resetCalBtn = document.getElementById("btn-reset-feed-calibration");
  if (resetCalBtn) {
    resetCalBtn.onclick = async () => {
      await api("POST", `/api/devices/${_currentDevice.serial}`, { calibrated_grams_per_portion: null });
      _patchDevice(_currentDevice.serial, { calibrated_grams_per_portion: null });
      renderDeviceTab("schedule");
    };
  }

  function openForm(idx) {
    const plan = idx >= 0 ? _schedPlans[idx] : null;
    document.getElementById("sf-time").value = plan ? _utcToLocal(plan.executionTime || "08:00") : "08:00";
    document.getElementById("sf-edit-idx").value = idx >= 0 ? idx : "";
    // Days
    const rdays = new Set(plan ? _planLocalDays(plan) : _RDAY);
    document.querySelectorAll(".day-chip").forEach(c => c.classList.toggle("on", rdays.has(+c.dataset.rday)));
    // Portions
    const portions = plan?.grainNum || 1;
    document.querySelectorAll(".portion-chip").forEach(c => c.classList.toggle("on", +c.dataset.n === portions));
    // Sound — new plans default to on (matches feeder factory default)
    const soundOn = plan ? (plan.enableAudio ?? true) : true;
    const soundCheck = document.getElementById("sf-sound");
    soundCheck.checked = soundOn;
    document.getElementById("sf-sound-times").value = plan?.audioTimes ?? 1;
    document.getElementById("sf-sound-times-wrap").style.display = soundOn ? "flex" : "none";
    // Timezone hint
    const tzHint = document.getElementById("sf-tz-hint");
    if (tzHint) {
      const off = _schedTzOffset();
      const label = _settings.feeder_timezone || `UTC${off >= 0 ? "+" : ""}${off}`;
      tzHint.textContent = `(${label}, UTC${off >= 0 ? "+" : ""}${Math.round(off)})`;
    }
    form.classList.add("open");
    document.getElementById("sf-time").focus();
  }

  function closeForm() { form.classList.remove("open"); }

  function rerender() {
    const tmp = document.createElement("div");
    tmp.innerHTML = buildScheduleTab(_schedPlans);
    const newList = tmp.querySelector("#sched-list");
    if (newList) list.innerHTML = newList.innerHTML;
    wireListHandlers();
  }

  function wireListHandlers() {
    list.querySelectorAll(".sched-toggle").forEach(btn => {
      btn.onclick = async () => {
        const idx = +btn.dataset.idx;
        _schedPlans[idx]._enabled = !(_schedPlans[idx]._enabled !== false);
        await _saveSchedule();
        rerender();
      };
    });
    list.querySelectorAll(".sched-skip-btn").forEach(btn => {
      btn.onclick = async () => {
        const plan = _schedPlans[+btn.dataset.idx];
        if (_planSkipped(plan)) delete plan.skipEndTime;
        else plan.skipEndTime = _feederNowParts().midnightEndMs + _nextOccurrenceDayOffset(plan) * 86400000;
        await _saveSchedule();
        rerender();
      };
    });
    list.querySelectorAll(".sched-edit-btn").forEach(btn => {
      btn.onclick = () => openForm(+btn.dataset.idx);
    });
    list.querySelectorAll(".sched-del-btn").forEach(btn => {
      btn.onclick = async () => {
        const idx = +btn.dataset.idx;
        const plan = _schedPlans[idx];
        if (!await plConfirm({message: t("schedule.delete_confirm", {time: plan.executionTime}), confirmText: t("common.delete"), cancelText: t("common.cancel"), danger: true})) return;
        _schedPlans.splice(idx, 1);
        await _saveSchedule();
        rerender();
      };
    });
  }

  // Sound checkbox toggles the ×N input
  document.getElementById("sf-sound").addEventListener("change", e => {
    document.getElementById("sf-sound-times-wrap").style.display = e.target.checked ? "flex" : "none";
  });

  // Day chip toggle
  form.querySelectorAll(".day-chip").forEach(c => {
    c.onclick = () => c.classList.toggle("on");
  });
  // Portion chip select
  form.querySelectorAll(".portion-chip").forEach(c => {
    c.onclick = () => {
      form.querySelectorAll(".portion-chip").forEach(x => x.classList.remove("on"));
      c.classList.add("on");
    };
  });

  document.getElementById("sched-add-btn").onclick = () => openForm(-1);
  document.getElementById("sf-cancel").onclick = closeForm;

  document.getElementById("sf-save").onclick = async () => {
    const time = document.getElementById("sf-time").value;
    if (!time) { alert(t("schedule.err_no_time")); return; }
    const repeatDay = Array.from(form.querySelectorAll(".day-chip.on")).map(c => +c.dataset.rday);
    if (repeatDay.length === 0) { alert(t("schedule.err_no_days")); return; }
    const grainNum = +form.querySelector(".portion-chip.on")?.dataset.n || 1;
    const enableAudio = document.getElementById("sf-sound").checked;
    const audioTimes = +document.getElementById("sf-sound-times").value || 1;
    const editIdx = document.getElementById("sf-edit-idx").value;
    const planData = {
      planId: editIdx !== "" ? _schedPlans[+editIdx].planId : (5000000 + Math.floor(Math.random() * 1000000)),
      executionTime: _localToUtc(time),
      repeatDay: _localDaysToUtc(repeatDay, time),   // UTC weekdays, issue #28
      enableAudio,
      audioTimes,
      grainNum,
      syncTime: Date.now(),
      _enabled: editIdx !== "" ? (_schedPlans[+editIdx]._enabled !== false) : true,
    };
    if (editIdx !== "" && _schedPlans[+editIdx].skipEndTime) planData.skipEndTime = _schedPlans[+editIdx].skipEndTime;
    if (editIdx !== "") {
      _schedPlans[+editIdx] = planData;
    } else {
      _schedPlans.push(planData);
    }
    const result = await _saveSchedule();
    closeForm();
    rerender();
    if (result?.mqtt === false) {
      // Non-blocking toast
      const msg = document.createElement("div");
      msg.textContent = t("schedule.offline_toast");
      msg.style.cssText = "position:fixed;bottom:80px;left:50%;transform:translateX(-50%);background:var(--pl-surface2);border:1px solid var(--pl-border);border-radius:8px;padding:10px 16px;font-size:12px;z-index:9999;max-width:90vw;text-align:center";
      document.body.appendChild(msg);
      setTimeout(() => msg.remove(), 3500);
    }
  };

  wireListHandlers();
}

// ── Notifications tab ─────────────────────────────────────────────────────
function buildNotificationsTab(device) {
  const notif = device.notifications || {};
  const isFeeder = device.device_type === "one_rfid" || device.device_type === "granary";
  const checks = device.device_type === "one_rfid" ? [
    { key: "food_low",        label: t("notif.food_low") },
    { key: "food_refill_due", label: t("notif.food_refill_due") },
    { key: "desiccant_due",   label: t("notif.desiccant_due") },
    { key: "bowl_due",      label: t("notif.bowl_due") },
    { key: "housing_due",   label: t("notif.housing_due") },
    { key: "power_battery", label: t("notif.power_battery") },
    { key: "door_jam",      label: t("notif.door_jam") },
    { key: "missed_feed",   label: t("notif.missed_feed") },
    { key: "food_dispensed", label: t("notif.food_dispensed"), defaultOn: false },
    { key: "offline",       label: t("notif.offline") },
  ] : device.device_type === "granary" ? [
    // No door_jam (no lid on this model)
    { key: "food_low",        label: t("notif.food_low") },
    { key: "food_refill_due", label: t("notif.food_refill_due") },
    { key: "desiccant_due",   label: t("notif.desiccant_due") },
    { key: "bowl_due",        label: t("notif.bowl_due") },
    { key: "housing_due",     label: t("notif.housing_due") },
    { key: "power_battery",   label: t("notif.power_battery") },
    { key: "missed_feed",     label: t("notif.missed_feed") },
    { key: "food_dispensed",  label: t("notif.food_dispensed"), defaultOn: false },
    { key: "offline",         label: t("notif.offline") },
  ] : device.device_type === "luma" ? [
    { key: "waste_full",    label: t("alert.waste_full") },
    { key: "waste_missing", label: t("alert.waste_missing") },
    { key: "litter_low",    label: t("alert.litter_low") },
    { key: "litter_fault",  label: t("alert.litter_fault") },
    { key: "filter_due",    label: t("notif.filter_due") },
    { key: "offline",       label: t("notif.offline") },
  ] : device.device_type === "polar" ? [
    { key: "offline",      label: t("notif.offline") },
  ] : [
    { key: "water_low",    label: t("notif.water_low") },
    { key: "filter_due",   label: t("notif.filter_due") },
    { key: "cleaning_due", label: t("notif.cleaning_due") },
    { key: "offline",      label: t("notif.offline") },
  ];
  const devMobileOptions = `<option value="">-- Default from Settings --</option>` +
    _mobileTargets.map(t =>
      `<option value="${escHtml(t.service)}"${device.notify_mobile_service === t.service ? " selected" : ""}>${escHtml(t.label)}</option>`
    ).join("") +
    (device.notify_mobile_service && !_mobileTargets.find(t => t.service === device.notify_mobile_service)
      ? `<option value="${escHtml(device.notify_mobile_service)}" selected>${escHtml(device.notify_mobile_service)}</option>` : "");

  const batteryLowRow = isFeeder ? `
    <div class="toggle-row">
      <span class="toggle-label">${t("notif.battery_low")}</span>
      <input class="form-input" id="notif-battery-low-pct" type="number" min="0" max="99" value="${device.battery_low_pct ?? 20}" style="width:70px;text-align:center">
    </div>` : "";

  return `
  <div class="tab-section-heading">${t("notif.alert_conditions")}</div>
  <div class="toggle-list">
    ${checks.map(c => `<div class="toggle-row">
      <span class="toggle-label">${c.label}</span>
      <input type="checkbox" class="notif-check" data-key="${c.key}" ${(c.defaultOn === false ? notif[c.key] === true : notif[c.key] !== false) ? "checked" : ""}>
    </div>`).join("")}${batteryLowRow}
  </div>
  ${isFeeder ? `<p class="form-hint">${t("notif.battery_low_hint")}</p>` : ""}

  <div class="tab-section-heading" style="margin-top:18px">${t("notif.channels")}</div>
  <div class="toggle-list" style="margin-bottom:14px">
    <div class="toggle-row">
      <span class="toggle-label">${t("notif.ha_bell")}</span>
      <input type="checkbox" class="notif-check" id="nchan-bell" ${device.notify_bell !== false ? "checked" : ""}>
    </div>
    <div class="toggle-row">
      <span class="toggle-label">${t("notif.email")}</span>
      <input type="checkbox" class="notif-check" id="nchan-email" ${device.notify_email !== false ? "checked" : ""}>
    </div>
    <div class="toggle-row">
      <span class="toggle-label">${t("notif.mobile")}</span>
      <input type="checkbox" class="notif-check" id="nchan-mobile" ${device.notify_mobile ? "checked" : ""}>
    </div>
    <div class="toggle-row">
      <span class="toggle-label">${t("notif.push")}</span>
      <input type="checkbox" class="notif-check" id="nchan-push" ${device.notify_push !== false ? "checked" : ""}>
    </div>
  </div>
  <div id="nchan-email-section" style="${device.notify_email !== false ? "" : "display:none"}">
    <div class="form-row">
      <label class="form-label">${t("notif.email_override")}</label>
      <input class="form-input" id="nchan-email-addr" type="email" placeholder="${t("notif.email_placeholder")}" value="${escHtml(device.notify_email_address || "")}">
    </div>
  </div>
  <div id="nchan-mobile-section" style="${device.notify_mobile ? "" : "display:none"}">
    <div class="form-row">
      <label class="form-label">${t("notif.mobile_service")}</label>
      <select class="form-select" id="nchan-mobile-svc">${devMobileOptions}</select>
    </div>
  </div>

  <button class="btn-primary" id="btn-save-device-notifications">${t("notif.save")}</button>`;
}

// ── Wire device tab handlers ──────────────────────────────────────────────
function _wireHours(d, id, cmdKey, fields) {
  const modeEl = document.getElementById(`${id}-mode`);
  const applyEl = document.getElementById(`${id}-apply`);
  if (!modeEl || !applyEl) return;
  modeEl.onchange = () => {
    document.getElementById(`${id}-times`).style.display = modeEl.value === "custom" ? "" : "none";
  };
  applyEl.onclick = async () => {
    const mode = modeEl.value;
    const start = document.getElementById(`${id}-start`).value;
    const end = document.getElementById(`${id}-end`).value;
    if (mode === "custom" && (!start || !end || start === end)) { alert(t("hours.err_times")); return; }
    // Visible feedback so a click that did register is distinguishable
    // from one that did nothing (the device gives no reply to show).
    const orig = applyEl.textContent;
    applyEl.textContent = t("overview.sending");
    applyEl.disabled = true;
    try {
      // Same timezone the schedule editor converts with (the setting, else this browser's).
      const tz = _settings.feeder_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone;
      await api("POST", `/api/devices/${d.serial}/command`, { [cmdKey]: { mode, start, end, tz } });
      _patchDevice(d.serial, { [fields[0]]: mode, [fields[1]]: start, [fields[2]]: end });
      applyEl.textContent = t("overview.sent");
    } catch(e) {
      applyEl.textContent = t("overview.failed");
      alert(t("overview.cmd_failed", {error: e.message}));
    }
    setTimeout(() => { applyEl.textContent = orig; applyEl.disabled = false; }, 2000);
  };
}

function wireDeviceTabHandlers(tabName) {
  const d = _currentDevice;
  if (tabName === "controls") {
    const pump = document.getElementById("ctrl-pump");
    const light = document.getElementById("ctrl-light");
    const filterLed = document.getElementById("ctrl-filter-led");
    const waterType = document.getElementById("ctrl-water-type");
    const intermittent = document.getElementById("intermittent-settings");
    const applySchedule = document.getElementById("btn-apply-schedule");
    const applyLightSchedule = document.getElementById("btn-apply-light-schedule");
    const lightScheduleEnabled = document.getElementById("ctrl-light-schedule-enabled");
    const calibrateScale = document.getElementById("btn-calibrate-scale");

    if (pump) pump.onclick = () => togglePump(d);
    if (light) light.onclick = () => toggleLight(d);
    if (filterLed) filterLed.onclick = () => toggleFilterLed(d);
    if (lightScheduleEnabled) lightScheduleEnabled.onclick = () => toggleLightScheduleEnabled(d);
    if (waterType) {
      waterType.onchange = async () => {
        const val = parseInt(waterType.value);
        if (intermittent) intermittent.style.display = val === 1 ? "" : "none";
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { useWaterType: val });
          _patchDevice(d.serial, { useWaterType: val });
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    }
    if (applySchedule) {
      applySchedule.onclick = async () => {
        const duration = parseInt(document.getElementById("ctrl-water-duration").value) || 15;
        const interval = parseInt(document.getElementById("ctrl-water-interval").value) || 15;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, {
            useWaterDuration: duration,
            useWaterInterval: interval,
          });
          _patchDevice(d.serial, { useWaterDuration: duration, useWaterInterval: interval });
          applySchedule.textContent = t("overview.applied");
          setTimeout(() => { applySchedule.textContent = t("overview.apply_schedule"); }, 1500);
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    }
    if (applyLightSchedule) {
      applyLightSchedule.onclick = async () => {
        const start = document.getElementById("ctrl-light-start").value || "08:00";
        const end = document.getElementById("ctrl-light-end").value || "20:00";
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _light_schedule: { start, end } });
          // Not patching lightAgingType here -- applying new times no longer
          // forces schedule mode on, it preserves whatever the device
          // already had (see devices.py's _light_schedule handler), so the
          // toggle's on-screen state shouldn't change just from this.
          _patchDevice(d.serial, { light_start_time: start, light_end_time: end });
          applyLightSchedule.textContent = t("overview.applied");
          setTimeout(() => { applyLightSchedule.textContent = t("overview.apply_light_schedule"); }, 1500);
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    }
    if (calibrateScale) {
      calibrateScale.onclick = async () => {
        const orig = calibrateScale.textContent;
        calibrateScale.textContent = t("overview.calibrating");
        calibrateScale.disabled = true;
        const sentAt = Date.now();
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { cmd: "WEIGHT_CLR_SERVICE", threshold: 550 });
          const result = await _pollCalibrationResult(d.serial, sentAt);
          calibrateScale.textContent =
            result === "container" ? t("overview.calibrate_scale_container") :
            result === "ok"        ? t("overview.calibrate_scale_done") :
                                      t("overview.sent");
        } catch(e) {
          calibrateScale.textContent = t("overview.failed");
        }
        setTimeout(() => { calibrateScale.textContent = orig; calibrateScale.disabled = false; }, 3500);
      };
    }
  }
  else if (tabName === "overview") {
    if (d.device_type === "polar") { wirePolarOverview(d); return; }
    if (d.device_type === "luma") return;   // status only
    // Feeder controls
    const feedNow = document.getElementById("btn-feed-now");
    const openLid = document.getElementById("btn-open-lid");
    const closeLid = document.getElementById("btn-close-lid");

    if (feedNow) {
      feedNow.onclick = async () => {
        const portions = parseInt(document.getElementById("feeder-portions").value) || 1;
        feedNow.textContent = t("overview.feeding");
        feedNow.disabled = true;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, {
            cmd: "MANUAL_FEEDING_SERVICE",
            grainNum: portions,
          });
          feedNow.textContent = t("overview.sent");
        } catch(e) {
          feedNow.textContent = t("overview.failed");
        }
        setTimeout(() => { feedNow.textContent = t("overview.feed_now"); feedNow.disabled = false; }, 2000);
      };
    }
    if (openLid) {
      openLid.onclick = async () => {
        const orig = openLid.textContent;
        openLid.textContent = t("overview.opening");
        openLid.disabled = true;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, {
            cmd: "SWITCH_DOOR_SERVICE",
            barnDoorState: true,
          });
          openLid.textContent = t("overview.sent");
        } catch(e) {
          openLid.textContent = t("overview.failed");
          alert(t("overview.cmd_failed", {error: e.message}));
        }
        setTimeout(() => { openLid.textContent = orig; openLid.disabled = false; }, 2000);
      };
    }
    if (closeLid) {
      closeLid.onclick = async () => {
        const orig = closeLid.textContent;
        closeLid.textContent = t("overview.closing");
        closeLid.disabled = true;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, {
            cmd: "SWITCH_DOOR_SERVICE",
            barnDoorState: false,
          });
          closeLid.textContent = t("overview.sent");
        } catch(e) {
          closeLid.textContent = t("overview.failed");
          alert(t("overview.cmd_failed", {error: e.message}));
        }
        setTimeout(() => { closeLid.textContent = orig; closeLid.disabled = false; }, 2000);
      };
    }
    // Each feeder setting auto-saves independently on its own change, rather
    // than one bundled "Save Settings" button that resent every field
    // together -- that meant toggling Child Lock also re-sent Sound/Volume
    // every time, which made the feeder audibly announce "sound setting
    // saved" for a setting that hadn't actually changed.
    const feederAutoSave = (elId, getPayload, debounceMs) => {
      const el = document.getElementById(elId);
      if (!el) return;
      const send = async () => {
        const payload = getPayload(el);
        try {
          await api("POST", `/api/devices/${d.serial}/command`, payload);
          _patchDevice(d.serial, payload);
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
      // Debounced fields: a number input's spinner arrows fire onchange on
      // every single click, so rapid clicking would otherwise send one
      // command per click -- for volume specifically, that made the feeder
      // repeatedly announce "sound settings changed" out loud.
      el.onchange = debounceMs ? _debounce(send, debounceMs) : send;
    };
    feederAutoSave("feeder-cover-open-mode",  el => ({ coverOpenMode: el.value }));
    feederAutoSave("feeder-cover-close-speed", el => ({ coverCloseSpeed: el.value }));
    feederAutoSave("feeder-close-door-sec",   el => ({ closeDoorTimeSec: Math.min(10, Math.max(1, parseInt(el.value) || 10)) }), 2000);
    feederAutoSave("feeder-sound-switch",     el => ({ soundSwitch: el.checked }));
    feederAutoSave("feeder-volume",           el => ({ volume: parseInt(el.value) || 50 }), 2000);
    feederAutoSave("feeder-child-lock",       el => ({ childLockSwitch: el.checked }));

    _wireHours(d, "hrs-sound", "_sound_hours", ["sound_hours_mode", "sound_start_local", "sound_end_local"]);

    // Granary Smart Feeder controls -- unlike the RFID feeder above, this
    // device's real captures showed the vendor app always resending its
    // full settings bundle together, never a lone changed field (see
    // _granary_settings_bundle in devices.py), so these go through the
    // _granary_field/_granary_value flag instead of feederAutoSave's bare
    // single-field payloads.
    const granaryToggle = (elId, field) => {
      const el = document.getElementById(elId);
      if (!el) return;
      el.onclick = async () => {
        const newVal = !el.classList.contains("sw-on");
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _granary_field: field, _granary_value: newVal });
          _patchDevice(d.serial, { [field]: newVal });
          renderDeviceTab("overview");
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    };
    granaryToggle("ctrl-granary-light", "lightSwitch");
    granaryToggle("ctrl-granary-lock", "disableHardwareButton");
    const granaryVolume = document.getElementById("feeder-granary-volume");
    if (granaryVolume) {
      granaryVolume.onchange = _debounce(async () => {
        const vol = parseInt(granaryVolume.value) || 50;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _granary_field: "volume", _granary_value: vol });
          _patchDevice(d.serial, { volume: vol });
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      }, 2000);
    }

  }
  else if (tabName === "led") {
    _wireHours(d, "hrs-display", "_display_hours", ["display_hours_mode", "display_start_local", "display_end_local"]);
    _wireAnimations(d);
    const dispSw = document.getElementById("hrs-display-switch");
    if (dispSw) {
      dispSw.onclick = async () => {
        const on = !dispSw.classList.contains("sw-on");
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _display_switch: on });
          _patchDevice(d.serial, { screenDisplaySwitch: on, enableScreenDisplay: on });
          renderDeviceTab("led");
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    }

    const sendDisplayText = document.getElementById("btn-send-display-text");
    if (sendDisplayText) {
      sendDisplayText.onclick = async () => {
        const text = (document.getElementById("feeder-display-text").value || "").trim().toUpperCase();
        if (!text) return;
        const orig = sendDisplayText.textContent;
        sendDisplayText.textContent = "Sending...";
        sendDisplayText.disabled = true;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _display_text: text });
          _patchDevice(d.serial, { display_text: text, display_icon: 0, display_icon_name: null });
          renderDevices();
          sendDisplayText.textContent = "Sent!";
        } catch(e) {
          sendDisplayText.textContent = "Failed";
        }
        setTimeout(() => { sendDisplayText.textContent = orig; sendDisplayText.disabled = false; }, 2000);
      };
    }

    const petNameBtn = document.getElementById("btn-send-pet-name");
    if (petNameBtn) {
      petNameBtn.onclick = async () => {
        const orig = petNameBtn.textContent;
        petNameBtn.textContent = t("overview.sending");
        petNameBtn.disabled = true;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { _send_pet_name: true });
          petNameBtn.textContent = t("overview.sent");
        } catch(e) {
          petNameBtn.textContent = t("overview.failed");
          alert(t("overview.cmd_failed", {error: e.message}));
        }
        setTimeout(() => { petNameBtn.textContent = orig; petNameBtn.disabled = false; }, 2000);
      };
    }
    const openAnimEditorBtn = document.getElementById("btn-open-anim-editor");
    if (openAnimEditorBtn) openAnimEditorBtn.onclick = () => openAnimEditor(d.serial);
    const openIconEditorBtn = document.getElementById("btn-open-icon-editor");
    if (openIconEditorBtn) {
      openIconEditorBtn.onclick = () => openIconEditor(d.serial);
    }
  }
  else if (tabName === "maintenance") {
    if (d.device_type === "one_rfid") _wireCollarPairing(d);
    // Helper: back-calculate a last_ts from (days remaining, interval)
    function _lastTsFromDays(daysRemaining, intervalDays) {
      const elapsed = Math.max(0, intervalDays - daysRemaining);
      return Date.now() - elapsed * 86400000;
    }

    // Feeder: editable days-remaining inputs auto-save on change
    const foodRefillDaysEl = document.getElementById("maint-food-refill-days");
    if (foodRefillDaysEl) {
      foodRefillDaysEl.onchange = async () => {
        const days = parseInt(foodRefillDaysEl.value);
        if (isNaN(days)) return;
        const interval = parseInt(document.getElementById("maint-food-refill-interval").value) || 14;
        const last_ts = _lastTsFromDays(days, interval);
        await api("POST", `/api/devices/${d.serial}`, { last_food_refill_ts: last_ts, food_refill_interval_days: interval });
        _patchDevice(d.serial, { last_food_refill_ts: last_ts, food_refill_interval_days: interval });
      };
    }
    const desiccantDaysEl = document.getElementById("maint-desiccant-days");
    if (desiccantDaysEl) {
      desiccantDaysEl.onchange = async () => {
        const days = parseInt(desiccantDaysEl.value);
        if (isNaN(days)) return;
        const life = parseInt(document.getElementById("maint-desiccant-life").value) || 14;
        const last_ts = _lastTsFromDays(days, life);
        await api("POST", `/api/devices/${d.serial}`, { last_desiccant_ts: last_ts, desiccant_life_days: life });
        _patchDevice(d.serial, { last_desiccant_ts: last_ts, desiccant_life_days: life });
      };
    }
    const bowlDaysEl = document.getElementById("maint-bowl-days");
    if (bowlDaysEl) {
      bowlDaysEl.onchange = async () => {
        const days = parseInt(bowlDaysEl.value);
        if (isNaN(days)) return;
        const interval = parseInt(document.getElementById("maint-bowl-interval").value) || 7;
        const last_ts = _lastTsFromDays(days, interval);
        await api("POST", `/api/devices/${d.serial}`, { last_bowl_cleaned_ts: last_ts, bowl_cleaning_interval_days: interval });
        _patchDevice(d.serial, { last_bowl_cleaned_ts: last_ts, bowl_cleaning_interval_days: interval });
      };
    }
    const housingDaysEl = document.getElementById("maint-housing-days");
    if (housingDaysEl) {
      housingDaysEl.onchange = async () => {
        const days = parseInt(housingDaysEl.value);
        if (isNaN(days)) return;
        const interval = parseInt(document.getElementById("maint-housing-interval").value) || 30;
        const last_ts = _lastTsFromDays(days, interval);
        await api("POST", `/api/devices/${d.serial}`, { last_housing_cleaned_ts: last_ts, housing_cleaning_interval_days: interval });
        _patchDevice(d.serial, { last_housing_cleaned_ts: last_ts, housing_cleaning_interval_days: interval });
      };
    }
    // Fountain: editable days-remaining inputs auto-save on change
    const filterDaysEl = document.getElementById("maint-filter-days");
    if (filterDaysEl) {
      filterDaysEl.onchange = async () => {
        const days = parseInt(filterDaysEl.value);
        if (isNaN(days)) return;
        const newTs = Date.now() + days * 86400000;
        await api("POST", `/api/devices/${d.serial}/command`, { filterNextReplacementTimestamp: newTs });
        _patchDevice(d.serial, { filterNextReplacementTimestamp: newTs });
      };
    }
    const cleanDaysEl = document.getElementById("maint-clean-days");
    if (cleanDaysEl) {
      cleanDaysEl.onchange = async () => {
        const days = parseInt(cleanDaysEl.value);
        if (isNaN(days)) return;
        const interval = parseInt(document.getElementById("maint-clean-interval").value) || 30;
        const last_ts = _lastTsFromDays(days, interval);
        await api("POST", `/api/devices/${d.serial}`, { last_cleaned_ts: last_ts, cleaning_interval_days: interval });
        _patchDevice(d.serial, { last_cleaned_ts: last_ts, cleaning_interval_days: interval });
      };
    }

    const recordFoodRefill = document.getElementById("btn-record-food-refill");
    if (recordFoodRefill) {
      recordFoodRefill.onclick = async () => {
        const interval = parseInt(document.getElementById("maint-food-refill-interval").value) || 14;
        const now = Date.now();
        await api("POST", `/api/devices/${d.serial}`, { last_food_refill_ts: now, food_refill_interval_days: interval });
        _patchDevice(d.serial, { last_food_refill_ts: now, food_refill_interval_days: interval });
        recordFoodRefill.textContent = t("maint.recorded");
        setTimeout(() => { recordFoodRefill.textContent = t("maint.record_food_refill"); renderDeviceTab("maintenance"); }, 1200);
      };
    }
    const resetDesiccant = document.getElementById("btn-reset-desiccant");
    if (resetDesiccant) {
      resetDesiccant.onclick = async () => {
        const lifeDays = parseInt(document.getElementById("maint-desiccant-life").value) || 14;
        const now = Date.now();
        await api("POST", `/api/devices/${d.serial}`, { last_desiccant_ts: now, desiccant_life_days: lifeDays });
        _patchDevice(d.serial, { last_desiccant_ts: now, desiccant_life_days: lifeDays });
        resetDesiccant.textContent = t("maint.reset");
        setTimeout(() => { resetDesiccant.textContent = t("maint.reset_desiccant"); renderDeviceTab("maintenance"); }, 1200);
      };
    }
    const recordBowl = document.getElementById("btn-record-bowl");
    if (recordBowl) {
      recordBowl.onclick = async () => {
        const interval = parseInt(document.getElementById("maint-bowl-interval").value) || 7;
        const now = Date.now();
        await api("POST", `/api/devices/${d.serial}`, { last_bowl_cleaned_ts: now, bowl_cleaning_interval_days: interval });
        _patchDevice(d.serial, { last_bowl_cleaned_ts: now, bowl_cleaning_interval_days: interval });
        recordBowl.textContent = t("maint.recorded");
        setTimeout(() => { recordBowl.textContent = t("maint.record_bowl"); renderDeviceTab("maintenance"); }, 1200);
      };
    }
    const recordHousing = document.getElementById("btn-record-housing");
    if (recordHousing) {
      recordHousing.onclick = async () => {
        const interval = parseInt(document.getElementById("maint-housing-interval").value) || 30;
        const now = Date.now();
        await api("POST", `/api/devices/${d.serial}`, { last_housing_cleaned_ts: now, housing_cleaning_interval_days: interval });
        _patchDevice(d.serial, { last_housing_cleaned_ts: now, housing_cleaning_interval_days: interval });
        recordHousing.textContent = t("maint.recorded");
        setTimeout(() => { recordHousing.textContent = t("maint.record_housing"); renderDeviceTab("maintenance"); }, 1200);
      };
    }

    const audioSelect = document.getElementById("maint-audio-select");
    if (audioSelect) _wireFeedSoundControls(d, audioSelect);

    // Interval/life-days fields auto-save independently of the action
    // buttons below, so you can update just the interval without it also
    // claiming the maintenance task was just performed.
    const filterLifeEl = document.getElementById("maint-filter-life");
    if (filterLifeEl) {
      filterLifeEl.onchange = async () => {
        const lifeDays = parseInt(filterLifeEl.value) || 30;
        await api("POST", `/api/devices/${d.serial}`, { filter_life_days: lifeDays });
        _patchDevice(d.serial, { filter_life_days: lifeDays });
        renderDeviceTab("maintenance");
      };
    }
    const cleanIntervalEl = document.getElementById("maint-clean-interval");
    if (cleanIntervalEl) {
      cleanIntervalEl.onchange = async () => {
        const interval = parseInt(cleanIntervalEl.value) || 30;
        await api("POST", `/api/devices/${d.serial}`, { cleaning_interval_days: interval });
        _patchDevice(d.serial, { cleaning_interval_days: interval });
        renderDeviceTab("maintenance");
      };
    }
    const foodRefillIntervalEl = document.getElementById("maint-food-refill-interval");
    if (foodRefillIntervalEl) {
      foodRefillIntervalEl.onchange = async () => {
        const interval = parseInt(foodRefillIntervalEl.value) || 14;
        await api("POST", `/api/devices/${d.serial}`, { food_refill_interval_days: interval });
        _patchDevice(d.serial, { food_refill_interval_days: interval });
        renderDeviceTab("maintenance");
      };
    }
    const bowlIntervalEl = document.getElementById("maint-bowl-interval");
    if (bowlIntervalEl) {
      bowlIntervalEl.onchange = async () => {
        const interval = parseInt(bowlIntervalEl.value) || 7;
        await api("POST", `/api/devices/${d.serial}`, { bowl_cleaning_interval_days: interval });
        _patchDevice(d.serial, { bowl_cleaning_interval_days: interval });
        renderDeviceTab("maintenance");
      };
    }
    const housingIntervalEl = document.getElementById("maint-housing-interval");
    if (housingIntervalEl) {
      housingIntervalEl.onchange = async () => {
        const interval = parseInt(housingIntervalEl.value) || 30;
        await api("POST", `/api/devices/${d.serial}`, { housing_cleaning_interval_days: interval });
        _patchDevice(d.serial, { housing_cleaning_interval_days: interval });
        renderDeviceTab("maintenance");
      };
    }
    const desiccantLifeEl = document.getElementById("maint-desiccant-life");
    if (desiccantLifeEl) {
      desiccantLifeEl.onchange = async () => {
        const lifeDays = parseInt(desiccantLifeEl.value) || 14;
        await api("POST", `/api/devices/${d.serial}`, { desiccant_life_days: lifeDays });
        _patchDevice(d.serial, { desiccant_life_days: lifeDays });
        renderDeviceTab("maintenance");
      };
    }

    const resetFilter = document.getElementById("btn-reset-filter");
    const recordClean = document.getElementById("btn-record-clean");

    if (resetFilter) {
      resetFilter.onclick = async () => {
        const lifeDays = parseInt(document.getElementById("maint-filter-life").value) || 30;
        await api("POST", `/api/devices/${d.serial}`, { filter_life_days: lifeDays });
        const newTs = Date.now() + lifeDays * 86400000;
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { filterNextReplacementTimestamp: newTs });
          _patchDevice(d.serial, { filterNextReplacementTimestamp: newTs, filter_life_days: lifeDays });
          resetFilter.textContent = t("maint.reset");
          setTimeout(() => {
            resetFilter.textContent = t("maint.reset_filter");
            renderDeviceTab("maintenance");
          }, 1200);
        } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
      };
    }
    if (recordClean) {
      recordClean.onclick = async () => {
        const cleanInterval = parseInt(document.getElementById("maint-clean-interval").value) || 30;
        const now = Date.now();
        await api("POST", `/api/devices/${d.serial}`, { last_cleaned_ts: now, cleaning_interval_days: cleanInterval });
        _patchDevice(d.serial, { last_cleaned_ts: now, cleaning_interval_days: cleanInterval });
        recordClean.textContent = t("maint.recorded");
        setTimeout(() => {
          recordClean.textContent = t("maint.record_cleaning");
          renderDeviceTab("maintenance");
        }, 1200);
      };
    }
    const lowWaterEl = document.getElementById("maint-low-water");
    if (lowWaterEl) {
      lowWaterEl.onchange = async () => {
        const inputVal = parseFloat(lowWaterEl.value) || 0;
        const grams = useImperial() ? Math.round(inputVal / 0.033814) : Math.round(inputVal);
        // The field is ml of water; the fountain's own figure can include the container
        const level = Math.round(grams + (d.low_water_offset || 0));
        await api("POST", `/api/devices/${d.serial}`, { low_water_grams: level });
        try {
          await api("POST", `/api/devices/${d.serial}/command`, { lowWater: level });
        } catch {}
        _patchDevice(d.serial, { low_water_grams: level, lowWater: level, low_water_ml: grams });
      };
    }
    const emptyWeightEl = document.getElementById("maint-empty-weight");
    const setEmptyWeight = document.getElementById("btn-set-empty-weight");
    // Saves the weight, then takes the recalculated figures from the server
    const saveEmptyWeight = async (grams) => {
      try {
        await api("POST", `/api/devices/${d.serial}`, { empty_weight_grams: grams });
        const fresh = (await api("GET", "/api/devices")).find(x => x.serial === d.serial);
        if (fresh) _patchDevice(d.serial, {
          empty_weight_grams: fresh.empty_weight_grams, empty_weight: fresh.empty_weight, water_ml: fresh.water_ml,
          low_water_ml: fresh.low_water_ml, low_water_offset: fresh.low_water_offset,
        });
        showToast(t("maint.empty_weight_saved", {grams: Math.round(grams)}));
        renderDeviceTab("maintenance");
      } catch(e) { alert(t("overview.cmd_failed", {error: e.message})); }
    };
    if (emptyWeightEl) {
      emptyWeightEl.onchange = () => {
        const val = parseFloat(emptyWeightEl.value);
        if (!(val >= 0 && val <= 1500)) { alert(t("maint.empty_weight_range")); return; }
        saveEmptyWeight(Math.round(val));
      };
    }
    if (setEmptyWeight) {
      setEmptyWeight.onclick = async () => {
        let now = null;
        try { now = (await api("GET", "/api/devices")).find(x => x.serial === d.serial); } catch {}
        const reading = now?.online ? now.currentWeight : null;
        // The measured containers weigh 600 to 711 g; anything far off is a lifted or filled one
        if (!(reading >= 400 && reading <= 900)) {
          alert(t("maint.empty_weight_unlikely", {grams: reading ?? "-"}));
          return;
        }
        if (!await plConfirm({message: t("maint.empty_weight_confirm", {grams: Math.round(reading)}), confirmText: t("maint.set_empty_weight"), cancelText: t("common.cancel")})) return;
        saveEmptyWeight(reading);
      };
    }
    const minDrinkEl = document.getElementById("maint-min-drink");
    if (minDrinkEl) {
      minDrinkEl.onchange = async () => {
        const val = Math.max(1, parseInt(minDrinkEl.value) || 5);
        await api("POST", `/api/devices/${d.serial}`, { min_drink_grams: val });
        _patchDevice(d.serial, { min_drink_grams: val });
      };
    }
  }
  else if (tabName === "notifications") {
    // Wire show/hide for email address and mobile service sections
    const emailCb = document.getElementById("nchan-email");
    const mobileCb = document.getElementById("nchan-mobile");
    const emailSec = document.getElementById("nchan-email-section");
    const mobileSec = document.getElementById("nchan-mobile-section");
    if (emailCb && emailSec) emailCb.onchange = () => { emailSec.style.display = emailCb.checked ? "" : "none"; };
    if (mobileCb && mobileSec) mobileCb.onchange = () => { mobileSec.style.display = mobileCb.checked ? "" : "none"; };

    const saveBtn = document.getElementById("btn-save-device-notifications");
    if (saveBtn) {
      saveBtn.onclick = async () => {
        const notif = {};
        document.querySelectorAll(".notif-check[data-key]").forEach(cb => {
          notif[cb.dataset.key] = cb.checked;
        });
        const battLowEl = document.getElementById("notif-battery-low-pct");
        const payload = {
          notifications: notif,
          notify_bell: document.getElementById("nchan-bell")?.checked !== false,
          notify_email: document.getElementById("nchan-email")?.checked !== false,
          notify_email_address: (document.getElementById("nchan-email-addr")?.value || "").trim(),
          notify_mobile: !!document.getElementById("nchan-mobile")?.checked,
          notify_push: document.getElementById("nchan-push")?.checked !== false,
          notify_mobile_service: document.getElementById("nchan-mobile-svc")?.value || "",
          ...(battLowEl ? { battery_low_pct: Math.max(0, Math.min(99, parseInt(battLowEl.value) || 0)) } : {}),
        };
        await api("POST", `/api/devices/${d.serial}`, payload);
        _patchDevice(d.serial, { ...payload });
        saveBtn.textContent = t("notif.saved");
        setTimeout(() => { saveBtn.textContent = t("notif.save"); }, 1500);
      };
    }
  }
}

function _patchDevice(serial, patch) {
  const d = _devices.find(d => d.serial === serial);
  if (d) Object.assign(d, patch);
  if (_currentDevice && _currentDevice.serial === serial) Object.assign(_currentDevice, patch);
}
