// ── Luma Smart Litter Box (PLLB001), EARLY BETA, status only ───────────────
// Everything for the Luma in the web UI lives here; the other files only call
// buildLumaOverview, lumaCardStats, lumaLogLine and lumaAlerts. There are no
// controls on purpose, see luma.py.

function _lumaWhen(ms) {
  return ms ? `${fmtDate(ms)} ${fmtTime(ms)}` : "—";
}

function _lumaActivity(d) {
  return d.luma_activity ? t(`luma.activity_${d.luma_activity}`) : "—";
}

function _lumaWeight(grams) {
  if (!grams) return "";
  return useImperial() ? `${(grams / 453.592).toFixed(1)} lb` : `${(grams / 1000).toFixed(2)} kg`;
}

function _lumaFindings(list) {
  return (list || []).map(f => {
    const s = t(`luma.finding_${f}`);
    return s !== `luma.finding_${f}` ? s : String(f).replace(/_/g, " ");
  }).join(", ");
}

// Duration, weight and findings of one visit, as plain text
function _lumaVisitText(v) {
  return [fmtDuration(v.duration_secs || 0), _lumaWeight(v.weight_grams), _lumaFindings(v.findings)].filter(Boolean).join(", ");
}

function _lumaBin(d) {
  if (d.rubbishInplaceState === false) return [t("luma.bin_missing"), true];
  if (d.rubbishFullState === true) return [t("luma.bin_full"), true];
  return [d.rubbishFullState === false ? t("luma.ok") : "—", false];
}

function _lumaLitter(d) {
  if (d.luma_low_litter === true) return [t("luma.low"), true];
  return [d.luma_low_litter === false ? t("luma.ok") : "—", false];
}

function lumaAlerts(d, notif) {
  const days = filterDaysRemaining(d);
  return [
    ["waste_full", d.rubbishFullState === true && d.rubbishInplaceState !== false],
    ["waste_missing", d.rubbishInplaceState === false],
    ["litter_low", d.luma_low_litter === true],
    ["litter_fault", d.luma_fault === true],
    ["filter_due", days != null && days <= 3],
  ].filter(([key, on]) => on && notif[key] !== false).map(([key]) => key);
}

function buildLumaOverview(d) {
  const [bin, binBad] = _lumaBin(d);
  const [litter, litterBad] = _lumaLitter(d);
  const days = filterDaysRemaining(d);
  const cat = d.weightPottyPetState === true || d.aiPetState === true ? t("luma.cat_inside")
    : d.petCloseState === true ? t("luma.cat_nearby") : t("luma.cat_none");
  const last = d.luma_last_visit;
  const stat = (label, value, cls = "") => `<div class="detail-stat">
      <div class="detail-stat-label">${label}</div>
      <div class="detail-stat-value ${cls}">${escHtml(value)}</div>
    </div>`;
  return `
  <div style="background:rgba(224,168,85,.12);border:1px solid rgba(224,168,85,.5);color:var(--pl-warning);border-radius:var(--pl-radius-sm);padding:10px 12px;font-size:13px;line-height:1.5;margin-bottom:14px">
    ${t("luma.beta_notice")}
  </div>
  <div class="detail-stats">
    ${stat(t("luma.activity"), _lumaActivity(d), "accent")}
    ${stat(t("luma.cat"), cat)}
    ${stat(t("luma.litter"), litter, litterBad ? "danger" : "")}
    ${stat(t("luma.bin"), bin, binBad ? "danger" : "")}
    ${stat(t("luma.visits_today"), String(d.luma_visits_today ?? 0))}
    ${stat(t("overview.filter_due"), fmtDays(days), days != null && days <= 3 ? "danger" : "")}
  </div>
  ${d.luma_fault === true ? `<p style="color:var(--pl-danger);margin-top:10px">${t("luma.fault")}</p>` : ""}
  <div class="form-hint" style="margin-top:8px">${t("luma.last_visit")}: ${last ? `${escHtml(_lumaWhen(last.ts))} (${escHtml(_lumaVisitText(last))})` : t("luma.none_yet")}</div>
  <div class="form-hint">${t("luma.last_clean")}: ${d.luma_last_clean ? escHtml(_lumaWhen(d.luma_last_clean)) : t("luma.none_yet")}</div>`;
}

function lumaCardStats(d) {
  const [bin, binBad] = _lumaBin(d);
  const [litter, litterBad] = _lumaLitter(d);
  const stat = (label, value, bad, cls = "") => `<div class="card-stat">
      <div class="stat-label">${label}</div>
      <div class="stat-value${bad ? " danger" : cls}">${escHtml(value)}</div>
    </div>`;
  return stat(t("luma.activity"), _lumaActivity(d), false, " accent") + stat(t("luma.litter"), litter, litterBad) +
    stat(t("luma.bin"), bin, binBad) + stat(t("luma.visits"), String(d.luma_visits_today ?? 0), false);
}

function lumaLogLine(e, petName) {
  const time = `<span style="color:var(--pl-subtext)">${escHtml(fmtTime(e.ts))}</span>`;
  if (e.type === "litter_clean") return `${time} ${t("luma.log_clean")}`;
  return `${time} ${t("luma.log_visit", { name: escHtml(petName || t("luma.a_cat")), details: escHtml(_lumaVisitText(e)) })}`;
}
