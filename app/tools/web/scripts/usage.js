"use strict";
let usageData = null, usageError = "", usageContextKey = "", usageRequest = 0;
let usageLoading = false, usageLoadedAt = 0;
const usageNames = {chat: "Copilot chat", audie: "Companion chat", ingest: "Ingestion", update: "Source updates", health: "Health checks"};
const usageNumber = value => value == null ? "\u2014" : new Intl.NumberFormat(undefined, {maximumFractionDigits: 9}).format(value);
const usageDate = value => value ? new Date(value).toLocaleString() : "Unavailable";
const usageCreditAmount = report => report.credits == null ? "Not reported" :
  usageNumber(report.credits) + (report.unreported_calls || report.incomplete ? " (cost incomplete)" : "");

function usageContext() {
  const team = teamCanvas ?? (activeWorkspaceView === "teams" ? selectedTeamId : "");
  const account = state?.connection?.account;
  return {team, key: `${team || "personal"}:${account?.host || ""}/${account?.login || ""}`,
    prefix: team ? `/team-hub/api/teams/${encodeURIComponent(team)}/wiki` : ""};
}
async function usageFetch(context, path, options = {}) {
  const response = await fetch(context.prefix + path, {...options, headers: {
    ...(context.team ? {"X-Team-CSRF": teamCsrf} : {"X-Wiki-Token": token}), ...options.headers}});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Usage request failed (${response.status}).`);
  return result;
}
function positionUsagePopover() {
  const popover = $("usage-credit-popover");
  if (!popover.matches(":popover-open")) return;
  const anchor = $("usage-beacon").getBoundingClientRect();
  popover.style.left = `${Math.max(16, Math.min(anchor.right - popover.offsetWidth, innerWidth - popover.offsetWidth - 16))}px`;
  popover.style.top = `${Math.max(16, Math.min(anchor.bottom + 12, innerHeight - popover.offsetHeight - 16))}px`;
}
function syncUsage() {
  const context = usageContext();
  if (context.key !== usageContextKey) {
    $("usage-credit-popover").hidePopover();
    usageContextKey = context.key; usageRequest++; usageLoading = false;
    usageLoadedAt = 0; usageData = null; usageError = "";
    $("usage-refresh-status").textContent = "";
    renderUsage();
  }
  $("usage-back").textContent = teamCanvas !== null ? "\u2190 Team graph" : "\u2190 Settings";
  if (!usageLoading && Date.now() - usageLoadedAt > (currentView === "usage" ? 5000 : 15000)) loadUsage();
}
async function loadUsage(force = false) {
  if (usageLoading && !force) return;
  const context = usageContext(), request = ++usageRequest;
  usageLoading = true;
  try {
    const path = "/api/usage?period=" + encodeURIComponent($("usage-period").value);
    const [data, personal] = await Promise.all([
      usageFetch(context, path),
      context.team ? usageFetch({...context, team: "", prefix: ""}, path) : Promise.resolve(null)]);
    if (request !== usageRequest || context.key !== usageContext().key) return;
    if (personal && data.preview !== true) data.account_balance = personal.account_balance;
    usageData = data; usageError = "";
  } catch (err) {
    if (request !== usageRequest || context.key !== usageContext().key) return;
    usageData = null; usageError = "Usage could not be loaded: " + err.message;
    console.warn(usageError);
  } finally {
    if (request === usageRequest) {
      usageLoading = false; usageLoadedAt = Date.now(); renderUsage();
    }
  }
}
function usageTable(container, columns, rows) {
  container.replaceChildren();
  if (!rows.length) { container.append(node("p", "No reported activity in this period.", "usage-empty")); return; }
  const wrap = node("div", undefined, "usage-table-wrap"), table = node("table");
  const head = node("thead"), heading = node("tr");
  for (const [title] of columns) { const cell = node("th", title); cell.scope = "col"; heading.append(cell); }
  head.append(heading); table.append(head);
  const body = node("tbody");
  for (const row of rows) {
    const tr = node("tr");
    for (const [, value] of columns) tr.append(node("td", value(row)));
    body.append(tr);
  }
  table.append(body); wrap.append(table); container.append(wrap);
}
function renderUsage() {
  const quota = usageData?.account_balance || {};
  const preview = usageData?.preview === true;
  const signedOut = teamCanvas === null && !!state && !workspaceSignedIn();
  const percentage = typeof quota.remaining_percentage === "number" ? quota.remaining_percentage : null;
  const available = !signedOut && quota.status === "available", limited = available && !quota.unlimited && percentage !== null;
  const balance = available && quota.unlimited ? "Unlimited" : limited ? usageNumber(percentage) + "%" : "\u2014";
  const previewBalance = preview && limited ? `${usageNumber(quota.remaining)} credits` : balance;
  const usedPercentage = limited ? Math.round((100 - percentage) * 1000) / 1000 : null;
  const exhausted = limited && percentage === 0 && !quota.stale;
  const level = signedOut ? "preview" : quota.stale || !available || (!quota.unlimited && percentage === null) ? "unknown" :
    exhausted ? "empty" : quota.unlimited || percentage > 25 ? "good" : percentage > 10 ? "low" : "critical";
  const signalColor = limited ? percentage <= 50 ?
    `color-mix(in oklab, var(--quota-red), var(--quota-yellow) ${percentage * 2}%)` :
    `color-mix(in oklab, var(--quota-yellow), var(--quota-green) ${(percentage - 50) * 2}%)` :
    available && quota.unlimited ? "var(--quota-green)" : "var(--muted)";
  const description = preview ? `Simulated preview balance: ${usageNumber(quota.remaining)} of ${usageNumber(quota.entitlement)} credits remaining. No live Copilot account is connected.` :
    signedOut ? "Log in to your GitHub account to load credits." : available ? `${quota.stale ? "Last known " : ""}account allowance: ${balance}${limited ? " remaining" : ""}. Account-wide, not just Constellation.` :
    usageError || quota.message || "Reading your provider allowance...";
  const tooltip = preview ? `Preview only: ${usageNumber(quota.remaining)} of ${usageNumber(quota.entitlement)} credits remaining (simulated)` : signedOut ? "Log in to view credits" : limited ?
    `${usageNumber(percentage)}% remaining${quota.stale ? " (last known)" : ""}` :
    available && quota.unlimited ? `Unlimited${quota.stale ? " (last known)" : ""}` :
    quota.status === "restricted" ? "Owner-only balance" : usageLoading ? "Loading..." : "Balance unavailable";
  const beacon = $("usage-beacon");
  for (const display of [beacon, $("usage-credit-popover")]) {
    display.dataset.level = level;
    display.dataset.signedOut = String(signedOut);
    display.dataset.unlimited = String(available && !!quota.unlimited);
    display.style.setProperty("--signal-color", signalColor);
    display.style.setProperty("--quota-flow-end", `${limited ? -percentage : 0}px`);
  }
  $("usage-beacon-tooltip").textContent = tooltip;
  $("usage-beacon").setAttribute("aria-label", signedOut ? "Log in to load credits" :
    preview ? "Show simulated preview credits" : "Show credit status");
  $("usage-credit-login").hidden = !signedOut;
  $("usage-credit-unit").hidden = signedOut;
  $("usage-balance-meter").closest(".usage-balance").style.setProperty("--signal-color", signalColor);
  for (const arc of document.querySelectorAll(".usage-dial-meter")) arc.setAttribute("stroke-dasharray", `${limited ? percentage : 0} 100`);
  document.querySelector(".usage-flow-limit").setAttribute("stroke-dasharray", `${limited ? percentage : 0} 100`);
  for (const needle of document.querySelectorAll(".usage-dial-needle")) needle.style.transform = `rotate(${-90 + (limited ? percentage : 0) * 1.8}deg)`;
  $("usage-error").hidden = !usageError; $("usage-error").textContent = usageError;
  $("usage-scope").textContent = usageData?.scope || "Your Constellation activity, separate from your account allowance.";
  $("usage-balance-title").previousElementSibling.textContent = preview ? "PORTFOLIO PREVIEW" : "GITHUB COPILOT";
  $("usage-balance-title").textContent = preview ? "Illustrative preview balance" : "Account allowance";
  $("usage-balance-value").textContent = signedOut ? "Log in" : preview ? previewBalance : balance;
  $("usage-balance-label").textContent = preview ? `of ${usageNumber(quota.entitlement)} credits · simulated preview` : signedOut ? description : available ? (quota.stale ? "Last known reading" : limited ? "remaining, account-wide" : quota.unlimited ? "provider entitlement" : "Percentage not reported") :
    quota.message || (usageError ? "Balance unavailable" : "Reading your provider allowance...");
  const meter = $("usage-balance-meter");
  meter.hidden = !limited; meter.firstElementChild.style.width = `${limited ? percentage : 0}%`;
  if (limited) {
    meter.setAttribute("aria-valuenow", String(percentage));
    meter.setAttribute("aria-valuetext", preview ?
      `${usageNumber(quota.used)} of ${usageNumber(quota.entitlement)} credits used, ${usageNumber(quota.remaining)} credits remaining (simulated)` :
      `${usageNumber(usedPercentage)}% used, ${usageNumber(percentage)}% remaining`);
  } else {
    meter.removeAttribute("aria-valuenow"); meter.removeAttribute("aria-valuetext");
  }
  const amounts = [["remaining", quota.remaining], ["used", quota.used], ["allowance", quota.entitlement]]
    .filter(([, value]) => value != null).map(([label, value]) => `${usageNumber(value)} ${label}`);
  $("usage-quota-detail").textContent = available && !quota.unlimited && amounts.length ?
    amounts.join(" \u00b7 ") + (quota.unit ? ` (${quota.unit})` : "") : "";
  $("usage-quota-updated").textContent = signedOut ? "" : quota.error || (quota.fetched_at ? `${quota.stale ? "Stale reading" : "Last checked"}: ${usageDate(quota.fetched_at)}` : "");
  $("usage-quota-reset").textContent = available && quota.reset_at ? "Resets: " + usageDate(quota.reset_at) : "";
  $("usage-credit-value").textContent = preview ? usageNumber(quota.remaining) : balance;
  $("usage-credit-label").textContent = limited ? "Remaining" : "Allowance";
  $("usage-credit-used").hidden = !limited;
  $("usage-credit-used-value").textContent = limited ?
    preview ? usageNumber(quota.used) : usageNumber(usedPercentage) + "%" : "";
  $("usage-credit-used-amount").textContent = limited && preview ? "credits used" :
    limited && quota.used != null ? usageNumber(quota.used) : "";
  $("usage-credit-remaining-amount").textContent = limited && preview ? `of ${usageNumber(quota.entitlement)} credits` :
    limited && quota.remaining != null ? usageNumber(quota.remaining) : "";
  $("usage-credit-detail").textContent = preview ? "" :
    signedOut ? description : !available ? usageError || quota.message || "Reading your provider allowance..." :
    quota.error || (exhausted ? "No quota left" : !limited && !quota.unlimited ? "Percentage not reported" : "");
  $("usage-credit-updated").textContent = !signedOut && quota.stale ? "Last known reading" + (quota.fetched_at ? " \u00b7 " + usageDate(quota.fetched_at) : "") : "";
  $("usage-credit-unit").textContent = preview ? "Demo balance · simulated credits, not connected to Copilot" :
    quota.unit && limited ? `${quota.unit} \u00b7 Account-wide` : "Account-wide allowance";
  positionUsagePopover();
  const canConnectHost = state?.team?.is_owner && ["disconnected", "error"].includes(state?.connection?.state);
  $("usage-refresh").disabled = !!quota.refreshing || quota.status === "restricted" || (state?.connection?.state !== "ready" && !canConnectHost);
  $("usage-refresh").hidden = preview || signedOut || quota.status === "restricted" || teamCanvas !== null;
  $("usage-connect").hidden = preview || available || quota.status === "restricted" || (teamCanvas !== null && !state?.team?.is_owner);
  $("usage-connect").textContent = signedOut ? "Log in to GitHub \u2197" : "Manage connection \u2197";
  $("usage-refresh").textContent = quota.refreshing ? "Refreshing allowance..." : "Refresh allowance \u2197";
  $("usage-tracking").textContent = usageData?.tracking_since ? "Tracking since " + usageDate(usageData.tracking_since) : "";
  const totals = usageData?.totals;
  const hasActivity = !signedOut && totals?.operations > 0;
  $("usage-activity").hidden = !hasActivity;
  $("usage-empty-state").hidden = signedOut || !totals || hasActivity;
  $("usage-period").closest("label").hidden = signedOut;
  $("usage-runs").textContent = usageNumber(totals?.operations);
  $("usage-credit-metric").hidden = totals?.credits == null;
  $("usage-credits").textContent = usageNumber(totals?.credits);
  $("usage-call-metric").hidden = !totals?.calls;
  $("usage-calls").textContent = usageNumber(totals?.calls);
  const tokenFields = [["input", totals?.input_tokens], ["output", totals?.output_tokens]].filter(([, value]) => value != null);
  $("usage-token-metric").hidden = !tokenFields.length;
  $("usage-token-label").textContent = "Reported " + tokenFields.map(([name]) => name).join(" / ") + " tokens";
  $("usage-tokens").textContent = tokenFields.map(([, value]) => usageNumber(value)).join(" / ");
  $("usage-cache").textContent = [["read", totals?.cache_read_tokens], ["write", totals?.cache_write_tokens]]
    .filter(([, value]) => value != null).map(([name, value]) => `Cache ${name}: ${usageNumber(value)}`).join(" \u00b7 ");
  $("usage-outcomes").textContent = totals ? `${totals.completed} completed \u00b7 ${totals.failed} failed/interrupted \u00b7 ${totals.running} running` : "Chat, companion & workflows";
  const missing = totals && (totals.unreported_calls || totals.unreported_operations || totals.incomplete_operations);
  const warning = [usageData?.warning, missing ? "GitHub has not reported all usage details. Credit totals include reported amounts only." : ""].filter(Boolean).join(" ");
  $("usage-coverage").hidden = !warning; $("usage-coverage").textContent = warning;
  const daily = $("usage-daily"), days = usageData?.daily || [];
  daily.closest(".usage-card").hidden = !days.length;
  daily.replaceChildren();
  if (!days.length) daily.append(node("p", "Your next AI run will start the story. No simulated usage here.", "usage-empty"));
  const max = Math.max(1, ...days.map(day => day.operations));
  for (const day of days) {
    const column = node("div", undefined, "usage-day");
    column.title = `${day.day} (UTC): ${day.operations} AI runs, ${usageNumber(day.credits)} reported AI credits`;
    const bar = node("span"); bar.style.height = `${Math.max(3, day.operations / max * 100)}%`;
    const label = node("small", day.day.slice(5));
    column.append(bar, label); daily.append(column);
  }
  const breakdown = $("usage-breakdown");
  breakdown.closest(".usage-card").hidden = !usageData?.breakdown?.length;
  breakdown.replaceChildren();
  for (const activity of usageData?.breakdown || []) {
    const row = node("div", undefined, "usage-activity");
    row.append(node("strong", usageNames[activity.operation] || activity.operation),
      node("span", `${activity.operations} runs${activity.credits == null ? "" : ` \u00b7 ${usageNumber(activity.credits)} reported AI credits`}`));
    breakdown.append(row);
  }
  if (!breakdown.childElementCount) breakdown.append(node("p", "Chat, companion, ingestion, updates and health checks appear here when used.", "usage-empty"));
  const models = usageData?.models || [], recent = usageData?.recent || [];
  $("usage-models").closest(".usage-card").hidden = !models.length;
  $("usage-recent").closest(".usage-card").hidden = !recent.length;
  const modelColumns = [["Model", row => row.model], ["Reported calls", row => usageNumber(row.calls)]];
  if (models.some(row => row.credits != null)) modelColumns.push(["Reported AI credits", usageCreditAmount]);
  usageTable($("usage-models"), modelColumns, models);
  const jobs = new Map((state?.jobs || []).filter(job => job.usage?.id).map(job => [job.usage.id, job.filename]));
  const recentColumns = [["Started", row => usageDate(row.started_at)], ["Activity", row => usageNames[row.operation] || row.operation]];
  if (recent.some(row => jobs.has(row.id))) recentColumns.push(["Document", row => jobs.get(row.id) || "\u2014"]);
  recentColumns.push(["Status", row => WikiJobStatus.label(row.status)]);
  if (recent.some(row => row.calls > 0)) recentColumns.push(["Reported calls", row => usageNumber(row.calls)]);
  if (recent.some(row => row.credits != null)) recentColumns.push(["Reported AI credits", usageCreditAmount]);
  for (const [title, key] of [["Input tokens", "input_tokens"], ["Output tokens", "output_tokens"]]) {
    if (recent.some(row => row[key] != null)) recentColumns.push([title, row => row[key] == null ? "Not reported" : usageNumber(row[key])]);
  }
  usageTable($("usage-recent"), recentColumns, recent);
}
document.addEventListener("DOMContentLoaded", () => {
  const creditGauge = document.querySelector(".usage-dial").cloneNode(true);
  creditGauge.classList.add("usage-credit-dial");
  creditGauge.setAttribute("viewBox", "0 6 40 30");
  creditGauge.querySelector("defs").remove();
  $("usage-credit-gauge").append(creditGauge);
  $("usage-credit-login").addEventListener("click", () => {
    $("usage-credit-popover").hidePopover();
    $("settings-connect").click();
  });
  $("usage-credit-popover").addEventListener("toggle", event => {
    const open = event.newState === "open";
    $("usage-beacon").setAttribute("aria-expanded", String(open));
    if (open) { positionUsagePopover(); syncUsage(); }
  });
  window.addEventListener("resize", positionUsagePopover);
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !$("usage-credit-popover").matches(":popover-open")) return;
    event.preventDefault(); event.stopPropagation();
    $("usage-credit-popover").hidePopover();
    $("usage-beacon").focus();
  }, true);
  $("usage-back").addEventListener("click", () => show(teamCanvas !== null ? "graph" : "settings"));
  $("usage-connect").addEventListener("click", () => $("settings-connect").click());
  $("usage-period").addEventListener("change", () => loadUsage(true));
  window.addEventListener("showcase:credits-changed", () => {
    if (usageData?.preview === true) loadUsage(true);
  });
  $("usage-refresh").addEventListener("click", async () => {
    const context = usageContext();
    $("usage-refresh").disabled = true;
    $("usage-refresh-status").textContent = "Requesting an allowance refresh...";
    try {
      const result = await usageFetch({...context, team: "", prefix: ""}, "/api/usage/refresh", {
        method: "POST", body: "{}", headers: {"Content-Type": "application/json"}});
      if (context.key !== usageContext().key) return;
      $("usage-refresh-status").textContent = result.message;
      await loadUsage(true);
    } catch (err) {
      if (context.key !== usageContext().key) return;
      $("usage-refresh-status").textContent = "Allowance refresh failed: " + err.message;
      usageError = err.message; renderUsage();
    } finally { if (context.key === usageContext().key) renderUsage(); }
  });
  syncUsage();
  setInterval(() => { if (!document.hidden) syncUsage(); }, 5000);
});
