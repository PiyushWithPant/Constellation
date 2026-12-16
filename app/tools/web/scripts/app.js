"use strict";
const $ = id => document.getElementById(id);
window.addEventListener("wiki:theme-error", event => error(new Error(event.detail)));
window.addEventListener("wiki:spaceship-error", event => error(new Error(event.detail)));
function syncWorkspaceFullscreen() {
  const button = $("workspace-fullscreen");
  const active = !!document.fullscreenElement;
  button.disabled = !document.fullscreenEnabled;
  button.title = button.disabled ? "Fullscreen is not supported by this browser" :
    active ? "Exit fullscreen (Esc)" : "Enter fullscreen";
  button.setAttribute("aria-label", button.title);
  button.setAttribute("aria-pressed", String(active));
}
$("workspace-fullscreen").addEventListener("click", async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen({navigationUI: "hide"});
  } catch (err) {
    error(new Error("Could not change fullscreen: " + err.message));
  }
});
document.addEventListener("fullscreenchange", syncWorkspaceFullscreen);
syncWorkspaceFullscreen();
const teamCanvas = new URLSearchParams(location.search).get("team_workspace");
const teamWiki = teamCanvas === null ? "" : "/team-hub/api/teams/" + encodeURIComponent(teamCanvas) + "/wiki";
let teamCsrf = "";
document.body.classList.toggle("team-canvas", teamCanvas !== null);
let token = "", selectedFile = null, state = null, pages = [], jobSignature = "", polling = false, submitting = false;
let displayedCode = "";
let graphRevision = null, pollError = "";
let currentView = "landing", managingConnection = false, previousFocus = null;
let galaxyFlight = null;
const galaxyTravelTarget = {x: .72, y: .48, ready: false};
let activeWorkspaceView = "graph", catalogLoading = false;
let activeChatId = "", activeChat = null, chatLoading = "", chatSelection = 0, sendingChat = false;
let audieOpen = false, teamAudieOpen = false, audieChatId = "", audieChat = null;
let audieLoading = "", audieSelection = 0, sendingAudie = false, audieHistorySignature = "", audieHistoryReady = false;
let deletingChatId = "";
const audieDrafts = new Map();
let historySignature = "", renderedChatId = "", pendingDeleteId = "";
let pendingRenameId = "", renamingChat = false;
let workflowSubmitting = false, sourceLoading = false, sourceCatalogLoaded = false;
let knowledgeSubmitting = false, knowledgeSignature = "", importedSelection = "";
let readingPath = "", readingRequest = 0, readingData = null;
let reviewData = null, reviewCatalog = [], reviewLoading = false, reviewSaving = false, reviewRequest = 0;
let libraryCategory = "";
let teamEntering = false, teamAccountKey = "", teamAttemptKey = "", selectedTeamHash = "", teamWorkspaceName = "";
let lastPersonalWorkspaceView = "graph";
let selectedTeamId = "", teamCanvasView = "graph", teamCanvasReady = false;
let teamDetailsOpen = false;
let teamCanvasPath = "/dashboard", teamDetailsTab = "overview";
let pendingTeamPath = "", pendingTeamTab = "";
const teamTabs = ["overview", "people", "projects", "tasks", "manage"];
let audieTimer = 0, audieDismissTimer = 0, audieIntroduced = false, audieTipIndex = 0;
function readAudiePreference() {
  try {
    return localStorage.getItem("wikiShowAudie") !== "false";
  } catch (err) {
    console.warn("Could not read the saved Audie preference.", err);
    return true;
  }
}
let audieEnabled = readAudiePreference();
const defaultPetName = "Audie";
function normalizePetName(value) {
  if (typeof value !== "string" || /[\u0000-\u001f\u007f]/u.test(value)) {
    throw new Error("Use a pet name of up to 40 characters without control characters.");
  }
  const name = value.trim().replace(/\s+/gu, " ");
  if ([...name].length > 40) throw new Error("Use a pet name of up to 40 characters.");
  return name || defaultPetName;
}
function readPetName() {
  try {
    return normalizePetName(localStorage.getItem("wikiPetName") ?? defaultPetName);
  } catch (err) {
    console.warn("Could not read the saved pet name.", err);
    return defaultPetName;
  }
}
let petName = readPetName();
function syncPetAppearance() {
  const outfit = document.documentElement.dataset.theme === "light" ? "puppy companion in a polar suit" : "astronaut puppy";
  $("space-puppy").setAttribute("aria-label", `Chat with ${petName}, your ${outfit}`);
}
window.addEventListener("wiki:theme", syncPetAppearance);
function syncPetName() {
  for (const label of document.querySelectorAll("[data-pet-name]")) label.textContent = petName;
  if (document.activeElement !== $("pet-name")) $("pet-name").value = petName;
  syncPetAppearance();
  $("audie-new").setAttribute("aria-label", `New ${petName} conversation`);
  $("audie-close").setAttribute("aria-label", `Close ${petName} chat`);
  document.querySelector('label[for="audie-history"]').textContent = `${petName} conversations`;
  $("audie-delete").setAttribute("aria-label", `Delete this ${petName} conversation`);
  $("audie-messages").setAttribute("aria-label", `Conversation with ${petName}`);
  document.querySelector('label[for="audie-input"]').textContent = `Your question for ${petName}`;
  $("audie-input").placeholder = `Ask ${petName}...`;
  $("audie-send").setAttribute("aria-label", `Send approved Public question to ${petName}`);
  if ($("audie-message").dataset.greeting === "true") $("audie-message").textContent = `Hi, I am ${petName}.`;
  if (audieChat) renderAudieChat();
  if (state) updateAudieControls();
}
const audieTips = [
  "Sniff out a project?",
  "Let's follow the trail!",
  "Woof! Got a question?",
  "Sniff, then check sources!",
  "Sniff out knowledge gaps!",
  "Paws for a library browse!"
];
function dismissAudieMessage() {
  clearTimeout(audieDismissTimer);
  $("audie-speech").hidden = true;
}
function speakAudie() {
  audieTimer = 0;
  if ($("audie-companion").hidden || document.hidden || audieOpen || teamAudieOpen) return;
  $("audie-message").dataset.greeting = String(!audieIntroduced);
  $("audie-message").textContent = audieIntroduced ?
    audieTips[audieTipIndex++ % audieTips.length] :
    `Hi, I am ${petName}.`;
  audieIntroduced = true;
  $("audie-speech").hidden = false;
  audieDismissTimer = setTimeout(dismissAudieMessage, 8000);
  audieTimer = setTimeout(speakAudie, 30000);
}
function syncAudie() {
  const visible = audieEnabled && workspaceViews.includes(currentView) && !$("workspace").hidden;
  if (audieOpen && (!visible || activeWorkspaceView === "teams")) setAudieOpen(false, false);
  $("workspace").classList.toggle("audie-visible", visible);
  $("audie-companion").hidden = !visible || (teamCanvas !== null && parent !== window);
  $("space-puppy").disabled = activeWorkspaceView === "teams" && !!selectedTeamId && !teamCanvasReady;
  $("space-puppy").setAttribute("aria-busy", String($("space-puppy").disabled));
  $("space-puppy").title = $("space-puppy").disabled ? "Loading your team workspace..." : `${petName} - your guide to Constellation. Click to chat.`;
  $("show-audie").checked = audieEnabled;
  if ($("audie-companion").hidden || document.hidden || audieOpen || teamAudieOpen) {
    clearTimeout(audieTimer);
    audieTimer = 0;
    dismissAudieMessage();
  } else if (!audieTimer) {
    audieTimer = setTimeout(speakAudie, audieIntroduced ? 30000 : 5000);
  }
}
document.addEventListener("visibilitychange", syncAudie);
$("show-audie").addEventListener("change", () => {
  audieEnabled = $("show-audie").checked;
  try {
    localStorage.setItem("wikiShowAudie", String(audieEnabled));
  } catch (err) {
    console.error("Could not save the Audie preference.", err);
    error(new Error("Could not save the pet setting. It may reset after reloading."));
  }
  syncAudie();
});
$("pet-name-form").addEventListener("submit", event => {
  event.preventDefault();
  const status = $("pet-name-status");
  try {
    const name = normalizePetName($("pet-name").value);
    localStorage.setItem("wikiPetName", name);
    petName = name;
    $("pet-name").value = name;
    syncPetName(); syncAudie();
    status.textContent = `Pet name saved: ${name}.`;
    status.classList.remove("message-error");
  } catch (err) {
    console.error("Could not save the pet name.", err);
    status.textContent = `Could not save the pet name: ${err.message}`;
    status.classList.add("message-error");
  }
  status.hidden = false;
});
window.addEventListener("storage", event => {
  if (event.key === "wikiShowAudie" || event.key === null) {
    audieEnabled = readAudiePreference();
  }
  if (event.key === "wikiPetName" || event.key === null) {
    petName = readPetName();
    syncPetName();
  }
  if (["wikiShowAudie", "wikiPetName", null].includes(event.key)) syncAudie();
});
syncPetName();
const libraryCategories = {
  Project: ["Projects", "159, 159, 255"],
  Concept: ["Concepts", "244, 202, 112"],
  Component: ["Components", "105, 212, 184"],
  Requirement: ["Requirements", "123, 184, 245"],
  Decision: ["Decisions", "238, 171, 112"],
  Analysis: ["Analyses", "162, 162, 248"],
  Person: ["People", "245, 181, 115"],
  Organization: ["Organizations", "111, 190, 239"],
  Dataset: ["Datasets", "105, 212, 184"],
  Change: ["Changes", "176, 157, 245"],
  Issue: ["Issues", "238, 171, 112"],
  Glossary: ["Glossary", "162, 162, 248"],
  Source: ["Sources", "235, 141, 174"]
};
const categoryIllustrations = {
  Project: `<ellipse cx="60" cy="82" rx="33" ry="5" fill="#aaa0ff" opacity=".13"/>
    <g class="art-float"><g class="art-flame"><path d="M50 65Q48 84 60 94Q72 84 70 65" fill="#ff9a68"/><path d="M56 67Q54 79 60 85Q66 79 64 67" fill="#ffe59a"/></g>
    <path d="M43 48Q26 57 30 73L48 65M77 48Q94 57 90 73L72 65" fill="#a294fa"/>
    <path d="M60 10C39 27 38 47 44 66H76C82 47 81 27 60 10" fill="#e9e5ff"/>
    <path d="M60 10Q50 18 46 28H74Q70 18 60 10" fill="#b9a2ff"/>
    <circle cx="60" cy="42" r="13" fill="#a795ed"/><circle cx="60" cy="42" r="9" fill="#71dacd"/>
    <path d="M55 39L59 36" stroke="#e8fffc" stroke-width="3" stroke-linecap="round"/>
    <path d="M48 64H72" stroke="#a795ed" stroke-width="5" stroke-linecap="round"/></g>`,
  Component: `<path d="M25 51H16V67H26M95 51H104V67H94" fill="none" stroke="#69cebd" stroke-width="5" stroke-linecap="round"/>
    <g class="art-float"><path d="M60 23V13" stroke="#8fe7ce" stroke-width="4"/><circle cx="60" cy="11" r="5" fill="#ffd58d"/>
    <rect x="28" y="27" width="64" height="51" rx="17" fill="#83dfc8"/><rect x="36" y="35" width="48" height="29" rx="10" fill="#233a4b"/>
    <g class="art-eyes" fill="#a4f6df"><rect x="45" y="43" width="6" height="10" rx="3"/><rect x="69" y="43" width="6" height="10" rx="3"/></g>
    <path d="M55 56Q60 60 65 56" fill="none" stroke="#ffd58d" stroke-width="2.5" stroke-linecap="round"/>
    <circle cx="47" cy="71" r="2" fill="#2f8074"/><path d="M56 71H73" stroke="#2f8074" stroke-width="3" stroke-linecap="round"/>
    <path d="M41 79V85M79 79V85" stroke="#7ab8bb" stroke-width="6" stroke-linecap="round"/></g>`,
  Person: `<g class="art-float"><path d="M13 85V77Q13 59 32 59Q49 59 49 77V85" fill="#a598f4"/>
    <circle cx="31" cy="45" r="15" fill="#d8a588"/><path d="M16 43Q14 23 31 26Q48 24 46 43L39 35Q29 43 16 43" fill="#594970"/>
    <path d="M75 85V76Q75 59 92 59Q109 59 109 76V85" fill="#7acdbc"/>
    <circle cx="91" cy="45" r="15" fill="#f3c7a2"/><path d="M76 42Q74 25 91 26Q108 25 106 44Q98 33 91 35Q84 39 76 42" fill="#88624c"/>
    <path d="M34 88V75Q34 55 60 55Q86 55 86 75V88" fill="#f3aa87"/>
    <circle cx="60" cy="37" r="19" fill="#ffdab6"/><path d="M41 35Q38 11 61 14Q82 12 79 35L69 25Q58 35 41 35" fill="#58445e"/>
    <g class="art-eyes" fill="#58445e"><circle cx="54" cy="39" r="2"/><circle cx="67" cy="39" r="2"/></g>
    <path d="M56 47Q60 51 65 47" fill="none" stroke="#c97b70" stroke-width="2.5" stroke-linecap="round"/>
    <path d="M49 61L60 71L72 61" fill="none" stroke="#ffdab6" stroke-width="3" stroke-linecap="round"/></g>`,
  Organization: `<path d="M12 87H108" stroke="#92b9e8" stroke-width="3" stroke-linecap="round"/>
    <g class="art-float"><rect x="17" y="47" width="26" height="38" rx="4" fill="#8ad9ce"/><rect x="76" y="37" width="27" height="48" rx="4" fill="#a59ce8"/>
    <rect x="39" y="23" width="40" height="62" rx="5" fill="#91c5f6"/><path d="M53 23V15H65V23" fill="#7da6df"/>
    <g fill="#e4f2ff"><path d="M47 33H54V41H47ZM64 33H71V41H64ZM47 49H54V57H47ZM64 49H71V57H64Z"/>
    <path class="art-spark" d="M25 56H33V64H25ZM84 47H93V55H84ZM84 63H93V71H84Z" fill="#fff1b1"/></g>
    <rect x="53" y="68" width="14" height="17" rx="3" fill="#4d6b9c"/></g>`,
  Source: `<g class="art-float"><rect x="24" y="65" width="74" height="18" rx="5" fill="#e79bb5"/><path d="M34 70H92V78H34" fill="#ffe4e9"/>
    <rect x="19" y="46" width="74" height="18" rx="5" fill="#a99ce8"/><path d="M30 51H87V59H30" fill="#efebff"/>
    <g class="art-page"><path d="M22 24Q41 16 60 27Q79 16 98 24V53Q79 47 60 58Q41 47 22 53Z" fill="#fff0df"/>
    <path d="M22 24Q41 16 60 27V58Q41 47 22 53Z" fill="#ffdfc8"/><path d="M60 27V58" stroke="#d4a9b0" stroke-width="2"/>
    <path d="M30 30Q41 27 51 33M30 39Q41 36 51 42M69 33Q80 27 90 30M69 42Q80 36 90 39" fill="none" stroke="#bf8d9f" stroke-width="2.5" stroke-linecap="round"/></g></g>`,
  Concept: `<g class="art-float"><g class="art-spark" fill="#ffe7a0"><path d="M60 7V14M26 23L32 29M94 23L88 29M17 51H25M95 51H103" stroke="#ffe7a0" stroke-width="3" stroke-linecap="round"/>
    <path d="M60 22C29 22 28 52 43 65Q47 68 47 75H73Q73 68 77 65C92 52 91 22 60 22"/></g>
    <path d="M52 74L49 48L60 56L71 48L68 74" fill="none" stroke="#ca9661" stroke-width="3" stroke-linejoin="round"/>
    <rect x="46" y="74" width="28" height="8" rx="3" fill="#9ca7d1"/><path d="M49 83Q60 98 71 83" fill="#737eae"/></g>`,
  Requirement: `<g class="art-float"><rect x="29" y="18" width="62" height="70" rx="9" fill="#b5d8ff"/><rect x="36" y="28" width="48" height="52" rx="5" fill="#eaf4ff"/>
    <rect x="47" y="12" width="26" height="16" rx="5" fill="#939ce1"/><g fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="3">
    <path class="art-spark" d="M44 43L48 47L54 39M44 61L48 65L54 57" stroke="#51ae9c"/><path d="M62 43H76M62 61H76" stroke="#8fa3c6"/></g></g>`,
  Decision: `<circle cx="60" cy="51" r="34" fill="#f0be91"/><circle cx="60" cy="51" r="27" fill="#353552"/>
    <g class="art-compass"><path d="M60 24L70 51L60 78L50 51Z" fill="#91ddd1"/><path d="M60 24L70 51H50Z" fill="#f5a1b7"/><circle cx="60" cy="51" r="4" fill="#fff1dc"/></g>
    <path d="M60 12V17M60 85V90M21 51H26M94 51H99" stroke="#f0be91" stroke-width="3" stroke-linecap="round"/>`,
  Analysis: `<g class="art-float"><path d="M53 24L73 33L60 61L40 52Z" fill="#b9a7f4"/><path d="M47 19L77 32" stroke="#d7ccff" stroke-width="8" stroke-linecap="round"/>
    <path d="M60 56Q85 61 77 76H40" fill="none" stroke="#7dcfc6" stroke-width="8" stroke-linecap="round"/>
    <path d="M32 65H62M57 77V85M35 86H84" stroke="#a19cdb" stroke-width="7" stroke-linecap="round"/>
    <circle class="art-spark" cx="47" cy="61" r="4" fill="#ffe0a0"/></g>`,
  Dataset: `<rect x="23" y="19" width="76" height="65" rx="10" fill="#263e50" stroke="#8cdacb" stroke-width="3"/>
    <g class="art-bars"><rect x="35" y="48" width="12" height="24" rx="4" fill="#b4a1f2"/><rect x="55" y="30" width="12" height="42" rx="4" fill="#8cdacb"/><rect x="75" y="40" width="12" height="32" rx="4" fill="#f2bc8f"/></g>`,
  Change: `<g class="art-orbit" fill="none" stroke-width="8" stroke-linecap="round" stroke-linejoin="round">
    <path d="M32 46A29 29 0 0 1 85 34L88 40M88 25V40H73" stroke="#b6a2f5"/>
    <path d="M88 56A29 29 0 0 1 35 68L32 62M32 77V62H47" stroke="#83d8c6"/></g>`,
  Issue: `<g class="art-float"><path d="M52 20Q60 10 68 20L94 78H26Z" fill="#f6b787"/><path d="M42 43H78L85 59H35Z" fill="#fff0d4"/>
    <rect x="21" y="78" width="78" height="9" rx="4" fill="#a29cda"/><g class="art-eyes" fill="#725260"><circle cx="51" cy="68" r="2.5"/><circle cx="69" cy="68" r="2.5"/></g></g>`,
  Glossary: `<g class="art-float"><rect x="27" y="18" width="65" height="68" rx="7" fill="#b1a3ed"/><path d="M35 20V84" stroke="#887bc4" stroke-width="4"/>
    <path d="M47 61L58 35L69 61M51 52H65M75 53Q87 44 87 56V64M87 55Q74 52 75 60Q76 67 86 61" fill="none" stroke="#fff0e8" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M48 75H80" stroke="#d8cff7" stroke-width="3" stroke-linecap="round"/></g>`
};
function categoryArtwork(type) {
  const art = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  art.setAttribute("viewBox", "-18 -12 156 128");
  art.setAttribute("class", "category-art");
  art.setAttribute("aria-hidden", "true");
  art.setAttribute("focusable", "false");
  art.innerHTML = `<g class="category-world"><path d="M25 14L47 5L75 9L98 21L108 45L103 69L83 89L56 97L30 86L13 66L10 40Z" fill="#171c2a" stroke="currentColor" stroke-opacity=".3" stroke-width="1.2"/>
    <path d="M25 14L47 5L75 9L98 21L108 45L103 69L83 89L56 97L30 86L13 66L10 40Z" fill="currentColor" fill-opacity=".09"/>
    <g fill="currentColor" opacity=".12"><circle cx="29" cy="40" r="7"/><circle cx="84" cy="71" r="9"/><circle cx="39" cy="77" r="4"/><circle cx="87" cy="30" r="4"/></g>
    <ellipse cx="60" cy="51" rx="70" ry="25" transform="rotate(-24 60 51)" fill="none" stroke="currentColor" stroke-opacity=".25" stroke-width="1.2"/></g>
    <g class="art-spark" fill="currentColor"><path d="M16 20L18 25L23 27L18 29L16 34L14 29L9 27L14 25Z"/><circle cx="103" cy="17" r="2"/><circle cx="106" cy="72" r="3"/></g>` +
    (categoryIllustrations[type] || categoryIllustrations.Glossary);
  return art;
}
const chatDrafts = new Map();
const proposalPreviews = new Map();
const copilotViews = ["search", "ingest", "update", "health", "review"];
const panelViews = ["about"];
const workspaceViews = ["graph", "pages", ...copilotViews, "settings", "usage", "teams"];
const viewPaths = {landing: "/", login: "/login", graph: "/dashboard",
  ingest: "/copilot/ingest", update: "/copilot/update", health: "/copilot/health", review: "/copilot/review",
  pages: "/pages", search: "/copilot",
  settings: "/settings", usage: "/settings/usage", about: "/about", teams: "/teams"};
const viewTitles = {landing: "Knowledge, beautifully connected.", login: "Connect Copilot", graph: "Explore graph",
  ingest: "Ingest", update: "Update knowledge", health: "Health check", review: "Review & edit", pages: "Knowledge library", search: "Copilot",
  settings: "Settings", usage: "Usage & allowance", about: "About", teams: "Team workspace"};
const terminal = new Set(["completed", "partial", "duplicate", "blocked", "failed", "awaiting_merge", "discarded"]);
const connectionLabels = {disconnected: "Not connected", sign_in: "Sign-in required",
  connecting: "Connecting", signing_in: "Waiting for authorization", ready: "Connected",
  error: "Connection problem"};
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function error(err) { $("error").textContent = err.message || String(err); $("error").hidden = false; }
async function api(path, options = {}) {
  const response = await fetch(teamWiki + path, {...options, headers: {
    ...(teamCanvas !== null ? {"X-Team-CSRF": teamCsrf} : {"X-Wiki-Token": token}), ...options.headers}});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}
function workspaceUrl(path) {
  const url = new URL(path, location.origin);
  if (teamCanvas !== null) url.searchParams.set("team_workspace", teamCanvas);
  return url.pathname + url.search + url.hash;
}
function teamCanvasUrl(path, id) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin ||
      ![...workspaceViews, ...panelViews].some(view => view !== "teams" && view !== "settings" && viewPaths[view] === url.pathname)) {
    throw new Error("Unsupported Team workspace route.");
  }
  url.searchParams.set("team_workspace", id);
  return url.pathname + url.search + url.hash;
}
function teamRouteUrl({id = selectedTeamId, path = teamCanvasPath, tab = teamDetailsOpen ? teamDetailsTab : ""} = {}) {
  const url = new URL("/teams", location.origin);
  if (id) {
    url.searchParams.set("team", id);
    url.searchParams.set("view", path);
    if (tab) url.searchParams.set("tab", tab);
  }
  return url.pathname + url.search;
}
function syncTeamRoute({replace = false} = {}) {
  if (teamCanvas !== null || currentView !== "teams") return;
  const url = teamRouteUrl();
  if (location.pathname + location.search !== url) history[replace ? "replaceState" : "pushState"](null, "", url);
}
function notifyTeamView() {
  if (teamCanvas !== null) parent.postMessage({type: "wiki:team-view", team: teamCanvas,
    view: activeWorkspaceView, path: location.pathname + location.search + location.hash}, location.origin);
}
function loadTeamFrame(frame, path) {
  if (frame.hasAttribute("src")) frame.contentWindow.location.replace(path);
  else frame.src = path;
}
function navigateTeamCanvas(path) {
  teamCanvasPath = teamCanvasUrl(path, selectedTeamId);
  pendingTeamPath = teamCanvasPath;
  setTeamDetailsVisible(false);
  if (teamCanvasReady) $("team-frame").contentWindow.postMessage({type: "wiki:team-navigate", path: teamCanvasPath}, location.origin);
  else loadTeamFrame($("team-frame"), teamCanvasPath);
  syncTeamRoute();
}
function restoreTeamRoute() {
  const query = new URLSearchParams(location.search), id = query.get("team");
  if (!id) return;
  if (!/^[a-f0-9]{32}$/.test(id)) throw new Error("Invalid Team workspace link.");
  const path = teamCanvasUrl(query.get("view") || "/dashboard", id);
  const tab = teamTabs.includes(query.get("tab")) ? query.get("tab") : "";
  teamCanvasPath = path;
  if (tab || selectedTeamId !== id) teamDetailsTab = tab || "overview";
  selectedTeamHash = "#team/" + id + "/overview";
  if (selectedTeamId === id) {
    if (new URLSearchParams($("team-frame").contentWindow.location.search).get("team_workspace") !== id) teamCanvasReady = false;
    pendingTeamPath = path;
    if ($("team-frame").contentWindow.location.pathname + $("team-frame").contentWindow.location.search +
        $("team-frame").contentWindow.location.hash !== path) {
      pendingTeamPath = path;
      if (teamCanvasReady) $("team-frame").contentWindow.postMessage({type: "wiki:team-navigate", path}, location.origin);
      else loadTeamFrame($("team-frame"), path);
    } else if (teamCanvasReady) $("team-frame").contentWindow.postMessage({type: "wiki:team-navigate", path}, location.origin);
    if (tab) openTeamDetails(tab);
    else setTeamDetailsVisible(false);
  } else if (selectedTeamId) {
    clearTeamFrame();
    teamCanvasPath = path; teamDetailsTab = tab || "overview"; selectedTeamHash = "#team/" + id + "/overview";
  }
}
$("team-frame").addEventListener("load", () => {
  if (teamCanvas !== null || currentView !== "teams" || !selectedTeamId) return;
  const frame = $("team-frame"), url = frame.contentWindow.location;
  if (new URLSearchParams(url.search).get("team_workspace") !== selectedTeamId) {
    // History traversal can restore the iframe's old lobby document.
    teamCanvasReady = false;
    pendingTeamPath = teamCanvasUrl(teamCanvasPath, selectedTeamId);
    loadTeamFrame(frame, teamCanvasUrl(teamCanvasPath, selectedTeamId));
  }
});
$("team-details-frame").addEventListener("load", () => {
  if (!teamDetailsOpen || !selectedTeamId) return;
  const hash = "#team/" + selectedTeamId + "/" + teamDetailsTab;
  if ($("team-details-frame").contentWindow.location.hash !== hash) {
    loadTeamFrame($("team-details-frame"), "/team-hub/" + hash);
  }
});
function teamCan(capability) {
  return teamCanvas === null || !!state?.team?.capabilities.includes(capability);
}
function graphUrl() {
  if (activeWorkspaceView === "teams") return "/background";
  return teamWiki ? teamWiki + "/build/graph/graph.html" : "/graph";
}
function updateWorkspaceNavigation() {
  const inTeam = activeWorkspaceView === "teams", view = inTeam ? teamCanvasView : activeWorkspaceView;
  document.querySelector(".workspace-nav").hidden = inTeam && !selectedTeamId;
  document.querySelector('.workspace-nav [data-view="settings"]').hidden = inTeam;
  $("team-details-open").hidden = !inTeam || !selectedTeamId;
  if (inTeam && teamDetailsOpen) $("team-details-open").setAttribute("aria-current", "page");
  else $("team-details-open").removeAttribute("aria-current");
  $("workspace").classList.toggle("team-selected", inTeam && !!selectedTeamId);
  for (const link of document.querySelectorAll(".workspace-nav [data-view]")) {
    link.href = inTeam && selectedTeamId && link.dataset.view !== "settings" ? teamRouteUrl({path: teamCanvasUrl(viewPaths[link.dataset.view], selectedTeamId), tab: ""}) :
      workspaceUrl(viewPaths[link.dataset.view]);
    if ((!inTeam || !teamDetailsOpen) && (link.dataset.view === view || (link.dataset.view === "search" && copilotViews.includes(view)))) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  $("team-details-open").href = teamRouteUrl({tab: teamDetailsTab});
}
function mountTeamCanvas(id, name) {
  const changed = selectedTeamId !== id;
  selectedTeamId = id; teamWorkspaceName = name;
  if (changed) {
    teamCanvasReady = false;
    teamAudieOpen = false;
    $("space-puppy").setAttribute("aria-expanded", "false");
    teamCanvasView = "graph";
    teamCanvasPath = teamCanvasUrl(teamCanvasPath, id); pendingTeamPath = teamCanvasPath;
    loadTeamFrame($("team-frame"), teamCanvasPath);
    setTeamDetailsVisible(false);
    $("team-details-frame").removeAttribute("src");
    if (new URLSearchParams(location.search).has("tab")) openTeamDetails(teamDetailsTab);
  }
  $("active-kg-name").textContent = teamWorkspaceName || "Team workspace";
  syncAudie();
  updateWorkspaceNavigation();
  syncTeamRoute();
  syncUsage();
}
function setTeamDetailsVisible(visible) {
  teamDetailsOpen = visible;
  $("team-details-view").hidden = !visible;
  $("team-frame").inert = visible;
  $("workspace").classList.toggle("team-details-active", visible);
  updateWorkspaceNavigation();
}
function openTeamDetails(tab = teamDetailsTab) {
  if (!selectedTeamId) return;
  teamDetailsTab = teamTabs.includes(tab) ? tab : "overview";
  const url = "/team-hub/#team/" + selectedTeamId + "/" + teamDetailsTab;
  const frame = $("team-details-frame");
  if (!frame.hasAttribute("src")) { pendingTeamTab = teamDetailsTab; frame.src = url; }
  else if (frame.contentWindow.location.hash !== "#team/" + selectedTeamId + "/" + teamDetailsTab) {
    pendingTeamTab = teamDetailsTab;
    frame.contentWindow.postMessage({type: "wiki:team-section", team: selectedTeamId, tab: teamDetailsTab}, location.origin);
  } else pendingTeamTab = "";
  $("team-frame").contentWindow?.postMessage({type: "wiki:audie-close"}, location.origin);
  setTeamDetailsVisible(true);
  syncTeamRoute();
}
function closeWorkspaceMenu({focus = false} = {}) {
  $("workspace-menu").hidden = true; $("workspace-menu-toggle").setAttribute("aria-expanded", "false");
  if (focus) $("workspace-menu-toggle").focus();
}
$("workspace-menu-toggle").addEventListener("click", () => {
  const opening = $("workspace-menu").hidden;
  $("workspace-menu").hidden = !opening;
  $("workspace-menu-toggle").setAttribute("aria-expanded", String(opening));
  if (opening) $("workspace-menu").querySelector('[aria-checked="true"]').focus();
});
$("workspace-menu").addEventListener("click", event => {
  const choice = event.target.closest("[data-workspace]");
  if (!choice) return;
  closeWorkspaceMenu({focus: true});
  show(choice.dataset.workspace === "team" ? "teams" : lastPersonalWorkspaceView);
});
document.addEventListener("click", event => {
  if (!$("workspace-switcher").contains(event.target)) closeWorkspaceMenu();
});
$("workspace-switcher").addEventListener("keydown", event => {
  if (event.key === "Escape") { closeWorkspaceMenu({focus: true}); event.preventDefault(); }
  if (["ArrowDown", "ArrowUp"].includes(event.key)) {
    event.preventDefault();
    $("workspace-menu").hidden = false; $("workspace-menu-toggle").setAttribute("aria-expanded", "true");
    const choices = [...$("workspace-menu").querySelectorAll("[data-workspace]")];
    const index = choices.indexOf(document.activeElement);
    const next = index < 0 ? (event.key === "ArrowDown" ? 0 : choices.length - 1) :
      (index + (event.key === "ArrowDown" ? 1 : choices.length - 1)) % choices.length;
    choices[next].focus();
  }
});
$("team-details-open").addEventListener("click", event => { event.preventDefault(); openTeamDetails(); });
function accountKey(account) { return account ? account.host + "/" + account.login.toLowerCase() : ""; }
function workspaceSignedIn() { return state ? state.connection.state === "ready" && !!state.connection.account?.login : !!teamAccountKey; }
function clearTeamFrame() {
  teamAudieOpen = false;
  $("space-puppy").setAttribute("aria-expanded", String(audieOpen));
  $("team-frame").removeAttribute("src"); $("team-frame").hidden = true; $("team-entry").hidden = false;
  selectedTeamHash = ""; teamWorkspaceName = ""; teamAccountKey = "";
  selectedTeamId = ""; teamCanvasView = "graph"; teamCanvasReady = false;
  teamCanvasPath = "/dashboard"; teamDetailsTab = "overview";
  pendingTeamPath = ""; pendingTeamTab = "";
  syncUsage();
  $("team-details-frame").removeAttribute("src");
  setTeamDetailsVisible(false);
  updateWorkspaceNavigation();
}
async function enterTeamWorkspace() {
  if (teamEntering || currentView !== "teams") return;
  if (!state && teamAccountKey && $("team-frame").hasAttribute("src")) return;
  $("team-entry-connect").hidden = state?.connection.state === "ready";
  $("team-entry-retry").hidden = state?.connection.state !== "ready";
  if (state?.connection.state !== "ready") {
    $("team-frame").hidden = true; $("team-details-view").hidden = true;
    $("team-entry-message").textContent = "Connect your Copilot account to enter your team workspace. Your personal wiki stays separate.";
    return;
  }
  restoreTeamRoute();
  if (teamAccountKey === accountKey(state.connection.account) && $("team-frame").hasAttribute("src")) {
    $("team-entry").hidden = true; $("team-frame").hidden = false;
    return;
  }
  teamEntering = true; $("team-entry-retry").disabled = true;
  teamAttemptKey = accountKey(state.connection.account) || "unknown";
  $("team-entry-message").textContent = "Verifying your connected Copilot account...";
  try {
    const result = await api("/api/team-hub/enter", {method: "POST"});
    if (!workspaceSignedIn() || accountKey(result.account) !== accountKey(state?.connection.account)) return;
    const key = accountKey(result.account);
    if (teamAccountKey && key !== teamAccountKey) clearTeamFrame();
    teamAccountKey = key;
    if (!$("team-frame").hasAttribute("src")) loadTeamFrame($("team-frame"), result.url + selectedTeamHash);
    if (currentView === "teams") {
      $("team-entry").hidden = true; $("team-frame").hidden = false;
    }
  } catch (err) {
    $("team-frame").removeAttribute("src"); $("team-frame").hidden = true; $("team-entry").hidden = false;
    $("team-entry-message").textContent = err.message;
    $("team-link-note").hidden = false;
  } finally { teamEntering = false; $("team-entry-retry").disabled = false; }
}
$("team-entry-retry").addEventListener("click", enterTeamWorkspace);
window.addEventListener("message", event => {
  if (event.origin !== location.origin) return;
  if (event.source === $("team-details-frame").contentWindow && event.data?.type === "wiki:team-details-close") {
    setTeamDetailsVisible(false); syncTeamRoute(); $("team-details-open").focus(); return;
  }
  if (event.source === $("team-details-frame").contentWindow && event.data?.type === "wiki:team-knowledge") {
    if (event.data.team !== selectedTeamId || !["graph", "pages", "search", "ingest"].includes(event.data.view)) return;
    navigateTeamCanvas(viewPaths[event.data.view]);
    return;
  }
  if (event.source === $("team-frame").contentWindow && event.data?.type === "wiki:team-view") {
    if (event.data.team !== selectedTeamId) return;
    if (event.data.path !== $("team-frame").contentWindow.location.pathname +
        $("team-frame").contentWindow.location.search + $("team-frame").contentWindow.location.hash) return;
    if (pendingTeamPath && event.data.path !== pendingTeamPath) return;
    pendingTeamPath = "";
    teamCanvasPath = teamCanvasUrl(event.data.path, selectedTeamId);
    teamCanvasReady = true; syncAudie();
    if (workspaceViews.includes(event.data.view) && event.data.view !== "teams") teamCanvasView = event.data.view;
    updateWorkspaceNavigation(); syncTeamRoute(); return;
  }
  if (event.source === $("team-frame").contentWindow && event.data?.type === "wiki:audie-state") {
    if (event.data.team !== selectedTeamId) return;
    teamAudieOpen = event.data.open === true;
    if (activeWorkspaceView === "teams") {
      $("space-puppy").setAttribute("aria-expanded", String(teamAudieOpen));
      if (!teamAudieOpen && event.data.focus) $("space-puppy").focus({preventScroll: true});
      syncAudie();
    }
    return;
  }
  if (event.source === $("team-frame").contentWindow && event.data?.type === "wiki:team-details") {
    openTeamDetails("manage"); return;
  }
  if (![ $("team-frame").contentWindow, $("team-details-frame").contentWindow ].includes(event.source) ||
      event.data?.type !== "wiki:team-workspace") return;
  if (event.data.hash !== event.source.location.hash) return;
  teamWorkspaceName = typeof event.data.name === "string" ? event.data.name : "";
  const match = (event.data.hash || "").match(/^#team\/([a-f0-9]{32})\/\w+$/);
  if (match) {
    if (event.source === $("team-details-frame").contentWindow) {
      if (match[1] !== selectedTeamId || !$("team-details-frame").hasAttribute("src")) return;
      if (pendingTeamTab && event.data.hash.split("/")[2] !== pendingTeamTab) {
        event.source.postMessage({type: "wiki:team-section", team: selectedTeamId, tab: pendingTeamTab}, location.origin);
        return;
      }
      pendingTeamTab = "";
      teamDetailsTab = event.data.hash.split("/")[2];
      syncTeamRoute();
    } else { selectedTeamHash = event.data.hash; mountTeamCanvas(match[1], teamWorkspaceName); }
  }
  else if (event.data.hash === "#teams" && event.source === $("team-details-frame").contentWindow) {
    if (!teamDetailsOpen || !event.data.leaveTeam) return;
    selectedTeamId = ""; selectedTeamHash = ""; teamCanvasPath = "/dashboard"; teamDetailsTab = "overview";
    pendingTeamPath = ""; pendingTeamTab = "";
    teamCanvasReady = false;
    $("team-details-frame").removeAttribute("src");
    loadTeamFrame($("team-frame"), "/team-hub/"); setTeamDetailsVisible(false); syncTeamRoute();
  }
  if (currentView === "teams") $("active-kg-name").textContent = teamWorkspaceName || "Team workspace";
});
function syncTeamIdentity(connection) {
  if (teamCanvas !== null) return;
  const signedIn = workspaceSignedIn(), account = signedIn ? connection.account : null;
  $("workspace-switcher").hidden = !signedIn;
  $("connection-toggle").hidden = signedIn;
  if (!signedIn) closeWorkspaceMenu();
  $("teams-view").hidden = activeWorkspaceView !== "teams";
  $("workspace-account").hidden = !account;
  $("workspace-account").textContent = account ? "@" + account.login : "";
  $("workspace-account").title = account ? "Connected Copilot account on " + account.host : "";
  const key = accountKey(account);
  if (!signedIn || (teamAccountKey && key !== teamAccountKey)) {
    clearTeamFrame(); teamAttemptKey = "";
  }
  if (currentView === "teams" && !teamEntering &&
      (!$("team-frame").hasAttribute("src") && teamAttemptKey !== (key || "unknown"))) enterTeamWorkspace();
}
function updateButton() {
  const ready = !!state && state.connection.state === "ready" && (teamCanvas === null || !!state.team?.ai_enabled);
  const ingestAllowed = teamCan("ingest"), ingestReady = ready && ingestAllowed;
  const ingestRestriction = ready && !ingestAllowed ? "Team permission required" :
    teamCanvas !== null ? "Team Copilot service required" : "Sign-in required";
  $("upload-controls").disabled = !ingestReady;
  $("ingest-gate").hidden = ingestReady;
  $("ingest-lock").hidden = ingestReady;
  $("ingest-lock").setAttribute("aria-label", ingestRestriction);
  $("ingest-tab").classList.toggle("locked", !ingestReady);
  $("ingest-tab").setAttribute("aria-label", ingestReady ? "Ingest a document" : `Ingest a document (${ingestRestriction.toLowerCase()})`);
  if (teamCanvas !== null) {
    $("ingest-gate").querySelector("h2").textContent = ready && !ingestAllowed ?
      "Ingest permission required." : "Your team's Copilot service.";
    $("ingest-gate").querySelector("p").textContent = ready && !ingestAllowed ?
      "Ask the team owner to grant Ingest permission in Team details. You can still read existing team knowledge." :
      "The owner enables and connects the approved team service in Team details. Existing knowledge stays available to read.";
  }
  $("ingest").disabled = submitting || !selectedFile || !$("approved").checked || !state ||
    !ready || !teamCan("ingest") || copilotBusy();
  const chatAvailable = Array.isArray(state?.chats);
  $("send-chat").disabled = sendingChat || !ready || !teamCan("ask") || !chatAvailable || copilotBusy() ||
    !($("ask-input").value.trim()) || (!!activeChatId && !activeChat);
  $("chat-connection-note").hidden = ready;
  const teamNotice = teamCanvas !== null && state?.team ? !state.team.ai_enabled ?
    "The owner must enable the approved Copilot service in Team details." : state.connection.state !== "ready" ?
      "The owner can check the Copilot service connection in Team details." : "" : "";
  $("assistant-notice").textContent = state?.recovery_error || teamNotice || (!teamCan("ask") ?
    "Ask the team owner for Ask Copilot permission in Team details." : !chatAvailable && ready ? "Restart the local app to enable Copilot chat." :
    copilotBusy() ? "Copilot is working. You can explore your wiki while you wait." :
    "Copilot can make mistakes. Check the evidence. Chats do not change your wiki.");
  updateAudieControls();
  for (const [kind, capability, button] of [
    ["update", "source_updates", "prepare-update"], ["health", "health_checks", "run-health"]
  ]) {
    const available = !!state?.capabilities?.includes(capability);
    $(button).disabled = !ready || !teamCan(kind) || !available || workflowSubmitting || copilotBusy() ||
      !$(kind + "-approved").checked || (kind === "update" &&
        (sourceLoading || (!$("update-file").files.length && !$("update-instructions").value.trim()) ||
          ($("update-file").files.length && !$("update-source").value)));
    $(kind + "-status").textContent = state?.recovery_error || teamNotice || (!teamCan(kind) ? "Ask the team owner for permission." : !available ? "Restart the local app to enable this workflow." :
      !ready ? "Connect your work Copilot account to continue." :
      copilotBusy() ? "Another Copilot operation is running. Your selections stay here." :
      kind === "update" ? "Prepare a proposal first. Only an explicit merge changes your wiki." :
      "Read-only scan. Local findings and Copilot analysis are reported separately.");
  }
  for (const button of document.querySelectorAll("[data-merge-job]")) {
    button.disabled = !teamCan("update") || copilotBusy() || !document.querySelector(`[data-merge-consent="${button.dataset.mergeJob}"]`)?.checked;
  }
  for (const button of document.querySelectorAll("[data-discard-job]")) button.disabled = !teamCan("update") || copilotBusy();
  const transferBlocked = knowledgeSubmitting || copilotBusy() || !state?.knowledge_base ||
    ["connecting", "signing_in"].includes(state?.connection.state);
  $("knowledge-select").disabled = transferBlocked;
  $("knowledge-load").disabled = transferBlocked || !$("knowledge-select").value ||
    $("knowledge-select").value === state?.knowledge_base?.id;
  $("knowledge-import").disabled = transferBlocked || !$("knowledge-file").files.length || !$("knowledge-approved").checked;
  $("knowledge-export").disabled = transferBlocked || !$("knowledge-approved").checked;
}
function copilotBusy() {
  return knowledgeSubmitting || (!!state && (!!state.busy || !!state.recovery_error || state.jobs.some(job => !terminal.has(job.status)) ||
    (Array.isArray(state.chats) && state.chats.some(chat => chat.status === "pending"))));
}
function renderKnowledgeBases() {
  if (teamCanvas !== null) return;
  if (!state?.knowledge_base) {
    $("knowledge-status").textContent = "Restart the local app to enable knowledge-base transfer.";
    return;
  }
  $("active-kg-name").textContent = currentView === "teams" ? teamWorkspaceName || "Team workspace" : state.knowledge_base.name;
  const signature = JSON.stringify(state.knowledge_bases);
  if (signature !== knowledgeSignature) {
    knowledgeSignature = signature;
    const selected = importedSelection || $("knowledge-select").value || state.knowledge_base.id;
    $("knowledge-select").replaceChildren(...state.knowledge_bases.map(base =>
      new Option(base.name + (base.id === state.knowledge_base.id ? " (active)" : ""), base.id)));
    $("knowledge-select").value = state.knowledge_bases.some(base => base.id === selected) ? selected : state.knowledge_base.id;
    if ($("knowledge-select").value === importedSelection) importedSelection = "";
  }
  if (!knowledgeSubmitting && !$("knowledge-status").dataset.result) {
    $("knowledge-status").textContent = "Active: " + state.knowledge_base.name +
      ". Imports are saved separately; select and load one when you are ready.";
  }
}
for (const id of ["knowledge-select", "knowledge-file", "knowledge-approved", "knowledge-name"]) {
  $(id).addEventListener("change", () => {
    if (id === "knowledge-file") $("knowledge-approved").checked = false;
    updateButton();
  });
}
for (const action of ["import", "export", "load"]) {
  $("knowledge-" + action).addEventListener("click", async () => {
    knowledgeSubmitting = true; updateButton(); $("error").hidden = true;
    $("knowledge-status").textContent = action === "load" ? "Loading knowledge base..." : "Validating and transferring local knowledge...";
    try {
      if (action === "load") {
        await api("/api/knowledge-bases/switch", {method: "POST",
          headers: {"Content-Type": "application/json"}, body: JSON.stringify({id: $("knowledge-select").value})});
        location.replace("/settings");
        return;
      }
      const headers = {"X-Transfer-Approved": "local-wiki-bundle"};
      if (action === "import") {
        const file = $("knowledge-file").files[0];
        if (!file || !file.size || file.size > state.bundle_limit) throw new Error("Choose a non-empty knowledge bundle of at most 100 MiB.");
        const result = await api("/api/knowledge-bases/import", {method: "POST",
          headers: {...headers, "Content-Type": "application/octet-stream",
            "X-Knowledge-Name": encodeURIComponent($("knowledge-name").value.trim())}, body: file});
        importedSelection = result.knowledge_base.id;
        await poll();
        $("knowledge-file").value = ""; $("knowledge-name").value = "";
        $("knowledge-status").textContent = `Saved "${result.knowledge_base.name}" separately. Your active knowledge is unchanged. Select Load to open it.`;
      } else {
        const result = await api("/api/knowledge-bases/export", {method: "POST", headers});
        const link = $("knowledge-download");
        link.href = result.download_url;
        link.download = result.filename;
        link.hidden = false;
        $("knowledge-status").textContent = "Bundle ready for 10 minutes. Click Save knowledge bundle to download it. Your active knowledge is unchanged.";
      }
      $("knowledge-status").dataset.result = "true";
      $("knowledge-approved").checked = false;
    } catch (err) {
      $("knowledge-status").textContent = "Transfer failed. " + (err.message || String(err));
      $("knowledge-status").dataset.result = "true"; error(err);
    } finally { knowledgeSubmitting = false; updateButton(); }
  });
}
function selectFile(file) {
  selectedFile = file || null;
  $("filename").textContent = file ? file.name : "Choose a document or drop it here";
  $("approved").checked = false;
  updateButton();
}
$("file").addEventListener("change", e => selectFile(e.target.files[0]));
$("approved").addEventListener("change", updateButton);
for (const event of ["dragover", "dragleave", "drop"]) $("drop").addEventListener(event, e => {
  e.preventDefault();
  $("drop").classList.toggle("drag", event === "dragover");
  if (event === "drop") selectFile(e.dataTransfer.files[0]);
});
for (const [button, route] of [["connect", "/api/connect"], ["login", "/api/login"]]) {
  $(button).addEventListener("click", async () => {
    managingConnection = false;
    try { $("error").hidden = true; await api(route, {method: "POST"}); await poll(); } catch (err) { error(err); }
  });
}
$("cancel-login").addEventListener("click", async () => {
  try { $("error").hidden = true; await api("/api/cancel-login", {method: "POST"}); await poll(); }
  catch (err) { error(err); }
});
$("copy-code").addEventListener("click", async () => {
  const code = $("signin-code").textContent;
  if (!code) return;
  try {
    if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(code);
    $("copy-message").textContent = "Code copied. Paste it on the work sign-in page.";
  } catch (err) {
    const selection = window.getSelection(), range = document.createRange();
    range.selectNodeContents($("signin-code"));
    selection.removeAllRanges(); selection.addRange(range);
    $("copy-message").textContent = "Could not copy automatically. The code is selected; press Ctrl+C.";
  }
});
$("ingest").addEventListener("click", async () => {
  if (!selectedFile) return;
  submitting = true; updateButton(); $("error").hidden = true;
  try {
    if (!selectedFile.size || selectedFile.size > 25 * 1024 * 1024) throw new Error("Choose a non-empty document of at most 25 MiB.");
    await api("/api/ingest", {method: "POST", headers: {
      "X-Upload-Name": encodeURIComponent(selectedFile.name), "X-Source-Approved": "public-non-sensitive",
      "Content-Type": "application/octet-stream"
    }, body: selectedFile});
    selectFile(null); $("file").value = "";
    await poll();
  } catch (err) { error(err); }
  finally { submitting = false; updateButton(); }
});
function fileLink(path, title) {
  const a = node("a", title || path);
  a.href = teamWiki + "/" + path.split("/").map(encodeURIComponent).join("/");
  a.target = "_blank"; a.rel = "noopener noreferrer";
  return a;
}
function renderJobs(jobs) {
  const signature = JSON.stringify(jobs);
  if (signature === jobSignature) return;
  jobSignature = signature;
  const openIds = new Set([...document.querySelectorAll(".jobs details[open]")].map(d => d.dataset.id));
  const consentIds = new Set([...document.querySelectorAll(".jobs input[data-merge-consent]:checked")].map(input => input.dataset.mergeConsent));
  const focused = document.activeElement;
  const focusId = focused?.tagName === "SUMMARY" ? focused.parentElement.dataset.id : null;
  const groups = {ingest: $("jobs"), update: $("update-jobs"), health: $("health-jobs")};
  const historyStatuses = new Set(["completed", "partial", "duplicate", "discarded"]);
  const histories = {};
  for (const [kind, container] of Object.entries(groups)) {
    container.replaceChildren();
    const matching = jobs.filter(job => (job.operation || "ingest") === kind);
    const past = matching.filter(job => historyStatuses.has(job.status));
    if (!matching.some(job => !historyStatuses.has(job.status))) {
      const latest = [...past].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
      container.append(node("p", latest ?
        `${WikiJobStatus.label(latest.status)}: ${latest.filename}. Saved in history below.` :
        kind === "health" ? "No health scans yet." :
        kind === "update" ? "No proposals yet. Select a source and its new version to begin." :
        "No uploads yet. Your next document starts here.", "job-notice"));
    }
    if (past.length) {
      const history = node("details", undefined, "job-history");
      history.dataset.id = kind + "-history"; history.open = openIds.has(history.dataset.id);
      const limits = past.filter(job => job.status === "partial").length;
      history.append(node("summary", `Past activity (${past.length})${limits ? ` · ${limits} with coverage limits` : ""}`),
        node("p", "Finished work is saved here. Expand an item for its pages, report and timeline.", "hint"));
      histories[kind] = history;
    }
  }
  for (const job of [...jobs].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const kind = groups[job.operation || "ingest"] ? (job.operation || "ingest") : "ingest";
    const archived = historyStatuses.has(job.status);
    const entry = archived ? node("details", undefined, "job job-history-entry") : null;
    const card = node("article", undefined, archived ? "job-content" : "job");
    card.dataset.jobId = job.id;
    if (entry) {
      entry.dataset.id = job.id + "-entry"; entry.open = openIds.has(entry.dataset.id);
      const summary = node("summary", undefined, "job-history-row");
      summary.append(node("span", job.filename, "job-history-name"),
        node("span", WikiJobStatus.label(job.status), "badge " + job.status),
        node("span", new Date(job.created_at).toLocaleString(), "job-history-date"));
      entry.append(summary, card);
    }
    const head = node("header");
    head.append(node("h3", job.filename), node("span", WikiJobStatus.label(job.status), "badge " + job.status));
    card.append(head, node("p", `${new Date(job.created_at).toLocaleString()}${job.source_id ? " | " + job.source_id : ""}`, "meta"));
    const explanation = WikiJobStatus.description(job);
    if (explanation) card.append(node("p", explanation, "hint"));
    if (job.error) card.append(node("p", job.error, "job-error"));
    if (job.usage) {
      const cost = job.usage.credits == null ? "AI credits: not reported by GitHub" :
        `${usageNumber(job.usage.credits)} AI credits${job.usage.credits_status === "partial" ? " reported (cost incomplete)" : ""}`;
      card.append(node("p", cost, "job-credits"));
    }
    if (job.supersedes) card.append(node("p", job.has_document === false ?
      `Source focus: ${job.supersedes} (no new version)` :
      `${job.supersedes} → ${job.source_id || "new version pending"}`, "meta"));
    if (job.events.length && !explanation) {
      const latest = job.events[job.events.length - 1];
      const progress = node("p", latest.message.slice(0, 300), "hint job-latest");
      progress.append(node("span", `Latest step: ${new Date(latest.at).toLocaleTimeString()}`, "meta"));
      card.append(progress);
    }
    if (job.pages.length) {
      const links = node("div", undefined, "job-links");
      for (const path of job.pages.filter(p => p.startsWith("wiki/"))) {
        const page = node("span", undefined, "job-page"), graph = node("a", "Graph");
        graph.href = graphUrl() + "#" + encodeURIComponent(path.slice(5, -3));
        graph.setAttribute("aria-label", `Show ${path} in graph`);
        graph.addEventListener("click", e => {
          e.preventDefault(); openGraph(path);
        });
        page.append(fileLink(path), graph); links.append(page);
      }
      card.append(links);
    }
    if (job.operation === "health" && Array.isArray(job.checks)) {
      const checks = node("details"); checks.dataset.id = job.id + "-checks"; checks.open = openIds.has(checks.dataset.id);
      checks.append(node("summary", `Automated checks: ${job.checks.filter(c => c.level === "error").length} errors, ${job.checks.filter(c => c.level === "warning").length} warnings`),
        node("pre", job.checks.length ? job.checks.map(c => `${c.level.toUpperCase()} | ${c.where}\n${c.message}`).join("\n\n") :
          "No automated findings. This is not a semantic correctness guarantee."));
      card.append(checks);
      if (Array.isArray(job.consulted)) {
        const evidence = node("details"); evidence.dataset.id = job.id + "-evidence"; evidence.open = openIds.has(evidence.dataset.id);
        evidence.append(node("summary", `Copilot read ${job.consulted.filter(p => p.startsWith("wiki/")).length} Public pages; ${job.unread.length} unread`));
        for (const path of job.consulted) { const row = node("p"); row.append(fileLink(path)); evidence.append(row); }
        if (job.unread.length) evidence.append(node("pre", "Not read by Copilot:\n" + job.unread.join("\n")));
        card.append(evidence);
      }
    }
    if (job.status === "awaiting_merge") renderProposal(card, job, openIds);
    const details = node("details"); details.dataset.id = job.id; details.open = openIds.has(job.id);
    details.append(node("summary", "Report and activity"));
    if (job.instructions) details.append(node("h4", "Your update instructions"), node("p", job.instructions, "job-instructions"));
    const warnings = job.events.filter(event => event.message.startsWith("Extraction warning:"));
    if (warnings.length) {
      const list = node("ul", undefined, "job-warnings");
      for (const warning of warnings) list.append(node("li", warning.message.slice("Extraction warning:".length).trim()));
      details.append(node("h4", "Coverage & next steps"), list);
    }
    const report = node("div", undefined, "reading-prose job-report");
    report.innerHTML = WikiMarkdown.render(job.report || "No final report saved yet.", {
      dir: ".", hasPage: () => false, library: true,
    });
    if (teamWiki) for (const link of report.querySelectorAll("a[href]")) {
      if (/^\/(?:wiki\/|evidence\/|raw\/archive\/)/.test(link.getAttribute("href"))) {
        link.setAttribute("href", teamWiki + link.getAttribute("href"));
      }
    }
    details.append(node("h4", "Report"), report, node("h4", "Activity timeline"));
    const timeline = node("ol", undefined, "job-timeline");
    for (const event of job.events) {
      const row = node("li"), time = node("time", new Date(event.at).toLocaleTimeString());
      time.dateTime = event.at; time.title = new Date(event.at).toLocaleString();
      row.append(time, node("span", event.message)); timeline.append(row);
    }
    details.append(timeline);
    card.append(details);
    if (entry) histories[kind].append(entry);
    else groups[kind].append(card);
  }
  for (const [kind, history] of Object.entries(histories)) {
    groups[kind].append(history);
  }
  for (const input of document.querySelectorAll(".jobs input[data-merge-consent]")) {
    input.checked = consentIds.has(input.dataset.mergeConsent);
    if (focused?.dataset.mergeConsent === input.dataset.mergeConsent) input.focus({preventScroll: true});
  }
  if (focusId) {
    const restored = [...document.querySelectorAll(".jobs details")].find(details => details.dataset.id === focusId);
    restored?.querySelector(":scope > summary")?.focus({preventScroll: true});
  }
}
function renderProposal(card, job, openIds) {
  const preview = proposalPreviews.get(job.id);
  if (!preview) {
    const review = node("button", "Review proposed changes", "button-subtle");
    review.addEventListener("click", async () => {
      review.disabled = true;
      try {
        const result = await api(`/api/jobs/${job.id}/proposal`);
        proposalPreviews.set(job.id, result); jobSignature = ""; renderJobs(state.jobs); updateButton();
      } catch (err) { error(err); review.disabled = false; }
    });
    card.append(node("p", "The live wiki is unchanged. Review this proposal before merging.", "hint"), review);
    return;
  }
  for (const change of preview.changes) {
    const diff = node("details");
    diff.dataset.id = job.id + "-diff-" + change.path; diff.open = openIds.has(diff.dataset.id);
    diff.append(node("summary", change.path), node("pre", change.diff, "proposal-diff")); card.append(diff);
  }
  const consent = node("label", undefined, "consent"), checked = node("input");
  checked.type = "checkbox"; checked.dataset.mergeConsent = job.id;
  checked.addEventListener("change", updateButton);
  consent.append(checked, node("span", "I reviewed the proposed changes. Merge them as unreviewed drafts; keep all original source versions."));
  const actions = node("div", undefined, "proposal-actions");
  for (const [action, title] of [["merge", "Merge proposal as drafts"], ["discard", "Discard proposal"]]) {
    const button = node("button", title, action === "merge" ? "button-light" : "button-subtle");
    button.dataset[action === "merge" ? "mergeJob" : "discardJob"] = job.id;
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await api(`/api/jobs/${job.id}/${action}`, {method: "POST", headers: {
          "X-Source-Approved": "public-non-sensitive", ...(action === "merge" ? {"X-Merge-Approved": "merge-drafts"} : {})
        }});
        await poll();
      } catch (err) { error(err); }
      finally { updateButton(); }
    });
    actions.append(button);
  }
  if (job.partial) card.append(node("p", "Some content in one or both document versions was not read. Check the extraction warnings before applying this update.", "job-error"));
  card.append(consent, actions);
}
async function loadSources() {
  if (sourceLoading || !state?.capabilities?.includes("source_updates")) return;
  sourceLoading = true; updateButton();
  try {
    const result = await api("/api/sources"), selected = $("update-source").value;
    $("update-source").replaceChildren(new Option("All existing Public knowledge (instructions only)", ""));
    for (const source of result.sources) $("update-source").append(new Option(`${source.id} · ${source.name}`, source.id));
    $("update-source").value = result.sources.some(s => s.id === selected) ? selected : "";
    if ($("update-source").value !== selected) $("update-approved").checked = false;
    sourceCatalogLoaded = true;
  } catch (err) { error(err); sourceCatalogLoaded = false; }
  finally { sourceLoading = false; updateButton(); }
}
for (const id of ["update-file", "update-source", "update-approved", "health-approved"]) {
  $(id).addEventListener("change", () => {
    if (["update-file", "update-source"].includes(id)) $("update-approved").checked = false;
    updateButton();
  });
}
$("update-instructions").addEventListener("input", () => {
  $("update-approved").checked = false;
  updateButton();
});
for (const [kind, button] of [["update", "prepare-update"], ["health", "run-health"]]) {
  $(button).addEventListener("click", async () => {
    workflowSubmitting = true; updateButton(); $("error").hidden = true;
    try {
      const headers = {"X-Source-Approved": "public-non-sensitive"};
      let body;
      if (kind === "update") {
        const file = $("update-file").files[0], instructions = $("update-instructions").value.trim();
        if (!file && !instructions) throw new Error("Provide a document or update instructions, or both.");
        if (file && (!file.size || file.size > 25 * 1024 * 1024)) throw new Error("Choose a non-empty document of at most 25 MiB.");
        if (file && !$("update-source").value) throw new Error("Select the current source being replaced by the document.");
        if ($("update-instructions").value.length > 4000) throw new Error("Keep update instructions within 4000 characters.");
        body = new FormData();
        if (file) body.append("document", file);
        body.append("source_id", $("update-source").value);
        body.append("instructions", instructions);
      }
      await api("/api/" + kind, {method: "POST", headers, body});
      $(kind + "-approved").checked = false;
      if (kind === "update") { $("update-file").value = ""; $("update-instructions").value = ""; }
      await poll();
    } catch (err) { error(err); }
    finally { workflowSubmitting = false; updateButton(); }
  });
}
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const previousWorkspace = state?.workspace;
    state = await api("/api/status"); token = state.token;
    if (pollError && $("error").textContent === pollError) $("error").hidden = true;
    pollError = "";
    if (previousWorkspace && previousWorkspace !== state.workspace) {
      location.reload(); return;
    }
    if (state.recovery_error) error(new Error(state.recovery_error));
    const c = state.connection;
    syncTeamIdentity(c);
    syncUsage();
    $("login-status").textContent = connectionLabels[c.state] || "Unknown connection state";
    $("login-status").className = "badge " + c.state;
    $("connection-message").textContent = c.message;
    $("connection-message").className = "connection-message " + c.state;
    $("signin").hidden = c.state !== "signing_in";
    $("signin-code").textContent = c.code || "";
    $("copy-code").hidden = !c.code;
    if (displayedCode !== (c.code || "")) {
      displayedCode = c.code || "";
      $("copy-message").textContent = "";
    }
    $("signin-instructions").textContent = c.code
      ? "Open the authorization page and enter this one-time code:"
      : c.message;
    const url = c.url ? new URL(c.url) : null;
    $("signin-link").hidden = !url || url.protocol !== "https:";
    if (url && url.protocol === "https:") $("signin-link").href = url.href;
    const busy = ["connecting", "signing_in"].includes(c.state) || copilotBusy();
    $("connect").disabled = busy; $("login").disabled = busy || c.state === "ready";
    $("login").parentElement.hidden = c.state === "ready";
    $("continue-dashboard").hidden = c.state !== "ready";
    $("settings-connection").textContent = connectionLabels[c.state] || "Unknown connection state";
    renderJobs(state.jobs); renderHistory(); renderAudieHistory(); renderKnowledgeBases(); updateButton(); updateReviewControls();
    if (audieOpen && audieChatId) {
      const summary = state.chats?.find(chat => chat.id === audieChatId && chat.persona === "audie");
      if (summary && summary.revision !== audieChat?.revision) loadAudieChat();
      else if (Array.isArray(state.chats) && !summary && !sendingAudie && audieChatId !== deletingChatId) {
        selectAudieChat("");
        audieError(new Error(`This ${petName} conversation is no longer available. Start a new one.`));
      }
    }
    if (currentView === "update" && !sourceCatalogLoaded) loadSources();
    if (copilotViews.includes(currentView) && activeChatId) {
      const summary = state.chats?.find(chat => chat.id === activeChatId);
      if (summary && summary.revision !== activeChat?.revision) loadActiveChat();
      else if (Array.isArray(state.chats) && !summary && !sendingChat && activeChatId !== deletingChatId) {
        resetChat({replace: true});
        error(new Error("This conversation is no longer available. It may have been deleted in another tab."));
      }
    }
    if (currentView === "login" && c.state === "ready" && !managingConnection) show(activeWorkspaceView === "teams" ? "teams" : "graph", {replace: true});
    const revision = JSON.stringify(state.jobs.filter(j => terminal.has(j.status) && j.pages.length)
      .map(j => [j.id, j.status, j.updated_at]));
    if (revision !== graphRevision) {
      const hadRevision = graphRevision !== null;
      graphRevision = revision;
      if (hadRevision && $("graph").hasAttribute("src")) refreshGraph();
      if (["pages", "settings", "health"].includes(currentView)) loadPages();
      if (currentView === "update") loadSources();
    }
  } catch (err) {
    state = null;
    $("login-status").textContent = "App not reachable";
    $("login-status").className = "badge error";
    $("connection-message").textContent = "The local app is not responding. Restart it and try again.";
    $("connection-message").className = "connection-message error";
    $("settings-connection").textContent = "App not reachable";
    $("signin").hidden = true;
    updateButton();
    pollError = err.message || String(err);
    error(err);
  }
  finally { polling = false; }
}
function finishGalaxyFlight(flight) {
  if (galaxyFlight !== flight) return;
  galaxyFlight = null;
  flight.listeners.abort();
  document.documentElement.classList.remove("galaxy-flight", "landing-departure", "landing-arrival");
  for (const name of ["x", "y", "pan-x", "pan-y"]) {
    document.documentElement.style.removeProperty("--launch-" + name);
  }
  syncLandingGalaxy();
}
function cancelGalaxyFlight() {
  if (!galaxyFlight) return;
  const flight = galaxyFlight;
  flight.cancelled = true;
  flight.transition?.skipTransition();
  finishGalaxyFlight(flight);
}
function prepareGalaxyFlight() {
  for (const animation of $("landing-view").getAnimations({subtree: true})) {
    if (animation.effect?.getTiming().iterations !== Infinity) animation.finish();
  }
  const {x, y} = galaxyTravelTarget, style = document.documentElement.style;
  style.setProperty("--launch-x", `${x * 100}%`);
  style.setProperty("--launch-y", `${y * 100}%`);
  style.setProperty("--launch-pan-x", `${(0.5 - x) * 100}%`);
  style.setProperty("--launch-pan-y", `${(0.5 - y) * 100}%`);
}
async function flyToWorkspaceView(view, {replace = false} = {}) {
  cancelGalaxyFlight();
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const returning = view === "landing";
  const focusDestination = () => $(returning ? "begin" : "graph-tab").focus({preventScroll: true});
  if (motion.matches || !document.startViewTransition || !galaxyTravelTarget.ready) {
    show(view, {replace, animate: false});
    focusDestination();
    return;
  }
  const flight = {view, cancelled: false, applying: false, transition: null, listeners: new AbortController()};
  galaxyFlight = flight;
  try {
    document.documentElement.classList.add("galaxy-flight", returning ? "landing-arrival" : "landing-departure");
    if (!returning) prepareGalaxyFlight();
    flight.transition = document.startViewTransition(() => {
      if (flight.cancelled) return;
      flight.applying = true;
      try {
        show(view, {replace, animate: false});
        if (returning) prepareGalaxyFlight();
        focusDestination();
      } finally {
        flight.applying = false;
      }
    });
    motion.addEventListener("change", () => {
      if (motion.matches) flight.transition.skipTransition();
    }, {signal: flight.listeners.signal});
    flight.transition.ready.catch(err => console.warn("Galaxy navigation animation was skipped.", err));
    await flight.transition.finished;
  } finally {
    finishGalaxyFlight(flight);
  }
}
function show(view, {replace = false, animate = true} = {}) {
  if (!Object.hasOwn(viewPaths, view)) return;
  if (teamCanvas !== null) {
    if (["login", "settings", "teams"].includes(view)) {
      parent.postMessage({type: "wiki:team-details"}, location.origin); return;
    }
    if (view === "landing") view = "graph";
  }
  if (view === "login" && state?.connection.state === "ready" && !managingConnection) view = "graph";
  if (galaxyFlight && !galaxyFlight.applying) {
    if (!replace && galaxyFlight.view === view) return;
    cancelGalaxyFlight();
  }
  if (animate && view === "landing" && currentView !== "landing" && !$("workspace").hidden) {
    flyToWorkspaceView(view, {replace}).catch(error);
    return;
  }
  if (teamCanvas === null && activeWorkspaceView === "teams" && view !== "teams") {
    $("team-frame").contentWindow?.postMessage({type: "wiki:audie-close"}, location.origin);
    teamAudieOpen = false;
    $("space-puppy").setAttribute("aria-expanded", "false");
  }
  const wasPanel = panelViews.includes(currentView), isPanel = panelViews.includes(view);
  if (isPanel && !wasPanel) previousFocus = document.activeElement;
  if (workspaceViews.includes(view)) activeWorkspaceView = view;
  if (workspaceViews.includes(view) && view !== "teams") lastPersonalWorkspaceView = view;
  currentView = view;
  const inTeam = activeWorkspaceView === "teams";
  $("workspace").classList.toggle("team-mode", inTeam);
  $("workspace-current").textContent = inTeam ? "Team workspace" : "Personal workspace";
  for (const choice of $("workspace-menu").querySelectorAll("[data-workspace]")) choice.setAttribute("aria-checked", String(choice.dataset.workspace === (inTeam ? "team" : "personal")));
  $("teams-view").hidden = !inTeam;
  const url = view === "teams" ? (replace && location.pathname === "/teams" ? location.pathname + location.search :
    teamRouteUrl()) : workspaceUrl(viewPaths[view] + (view === "login" && managingConnection ? "?manage=1" :
    view === "search" && activeChatId ? "?chat=" + encodeURIComponent(activeChatId) :
    view === "pages" && readingPath ? "?page=" + encodeURIComponent(readingPath) :
    view === "pages" && libraryCategory ? "?category=" + encodeURIComponent(libraryCategory) : ""));
  if (location.pathname + location.search !== url) {
    history[replace || teamCanvas !== null ? "replaceState" : "pushState"](null, "", url);
  }
  document.title = "Constellation";
  $("landing-view").hidden = view !== "landing";
  $("login-view").hidden = view !== "login";
  $("workspace").hidden = ["landing", "login"].includes(view);
  syncAudie();
  $("panel-layer").hidden = !isPanel;
  $("workspace-shell").inert = isPanel;
  syncGraphBackdrop();
  $("workspace-content").hidden = activeWorkspaceView === "graph" || inTeam;
  document.body.style.overflow = $("workspace").hidden ? "" : "hidden";
  syncLandingGalaxy();
  for (const name of ["pages", "settings", "usage", "about"]) {
    $(name + "-view").hidden = name === "about" ? view !== name : activeWorkspaceView !== name;
  }
  const inCopilot = copilotViews.includes(activeWorkspaceView);
  $("search-view").hidden = !inCopilot;
  $("workspace-content").classList.toggle("copilot-content", inCopilot);
  $("chat-view").hidden = activeWorkspaceView !== "search";
  for (const name of ["ingest", "update", "health", "review"]) $(name + "-view").hidden = activeWorkspaceView !== name;
  $("copilot-page-title").textContent = activeWorkspaceView === "search" ?
    activeChat?.title || "Search & ask" : viewTitles[activeWorkspaceView] || "Copilot";
  $("copilot-scope").textContent = activeWorkspaceView === "search" ? "READ-ONLY WIKI CHAT" :
    activeWorkspaceView === "ingest" ? "SOURCE-GROUNDED INGESTION" : activeWorkspaceView === "review" ? "HUMAN REVIEW / NO AI" : "WORKFLOW";
  updateWorkspaceNavigation();
  for (const link of document.querySelectorAll(".copilot-nav [data-view]")) {
    if (link.dataset.view === activeWorkspaceView) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  $("new-chat").classList.toggle("is-active", activeWorkspaceView === "search" && !activeChatId);
  if (mobileSidebar.matches) setSidebar(false);
  if (!$("workspace").hidden && $("graph").getAttribute("src")?.split("?")[0] !== graphUrl()) refreshGraph();
  if (view === "teams") {
    $("active-kg-name").textContent = teamWorkspaceName || "Team workspace";
    enterTeamWorkspace();
  } else if (state?.knowledge_base) $("active-kg-name").textContent = state.knowledge_base.name;
  if (isPanel) {
    $("panel-layer").setAttribute("aria-labelledby", view + "-title");
    $(view + "-title").focus();
  } else if (wasPanel && previousFocus?.isConnected && previousFocus.getClientRects().length) {
    previousFocus.focus();
  } else if (workspaceViews.includes(view) && view !== "graph") {
    $(copilotViews.includes(view) ? "copilot-page-title" : view + "-title").focus({preventScroll: true});
  }
  if (["pages", "settings", "health"].includes(view)) loadPages();
  if (view === "update") loadSources();
  if (view === "review" && !reviewData) loadReviewCatalog();
  if (view === "search" && activeChatId && !activeChat) loadActiveChat();
  syncUsage();
  notifyTeamView();
}
function showLocation() {
  const query = new URLSearchParams(location.search);
  const legacyView = location.pathname === "/" && query.get("view");
  const view = ["pages", "about"].includes(legacyView) ? legacyView :
    location.pathname === "/overview" ? "graph" : location.pathname === "/ingest" ? "ingest" :
    location.pathname === "/search" ? "search" :
    Object.keys(viewPaths).find(name => viewPaths[name] === location.pathname);
  if (!view) return;
  if (view === "teams" && teamCanvas === null) {
    try {
      if (!query.has("team") && selectedTeamId) clearTeamFrame();
      restoreTeamRoute();
    } catch (err) { error(err); return; }
  }
  if (view === "pages") {
    readingPath = query.get("page") || "";
    libraryCategory = query.get("category") || "";
    $("search").value = "";
  }
  managingConnection = view === "login" && query.get("manage") === "1";
  if (view === "search" && (query.get("chat") || "") !== activeChatId) {
    chatDrafts.set(activeChatId, $("ask-input").value);
    activeChatId = query.get("chat") || ""; activeChat = null; chatSelection++;
    $("ask-input").value = chatDrafts.get(activeChatId) || "";
    renderChat();
  }
  show(view, {replace: true});
  if (view === "graph" && location.hash) {
    refreshGraph("wiki/" + decodeURIComponent(location.hash.slice(1)) + ".md");
  }
}
window.addEventListener("popstate", () => {
  cancelGalaxyFlight();
  showLocation();
});
function syncGraphHeader() {
  $("graph").contentDocument?.body?.style.setProperty(
    "--workspace-header-height", getComputedStyle($("workspace")).getPropertyValue("--header-height")
  );
}
const workspaceHeaderObserver = new ResizeObserver(syncGraphHeader);
workspaceHeaderObserver.observe($("workspace"));
workspaceHeaderObserver.observe(document.querySelector(".workspace-header"));
function syncGraphBackdrop() {
  syncGraphHeader();
  const graphMode = activeWorkspaceView === "graph";
  $("graph-view").inert = !graphMode;
  $("graph-view").setAttribute("aria-hidden", String(!graphMode));
  $("graph-view").classList.toggle("background-only", !graphMode);
  $("graph").tabIndex = graphMode ? 0 : -1;
  $("graph").contentDocument?.body?.classList.toggle("background-only", !graphMode);
}
$("graph").addEventListener("load", syncGraphBackdrop);
function refreshGraph(path = "") {
  const hash = path ? "#" + encodeURIComponent(path.slice(5, -3)) : currentView === "graph" ? location.hash : "";
  const url = graphUrl() + "?updated=" + Date.now() + (activeWorkspaceView === "graph" ? "" : "&background=1") + hash;
  if ($("graph").getAttribute("src")?.split("?")[0] === graphUrl()) $("graph").contentWindow.location.replace(url);
  else $("graph").src = url;
}
function openGraph(path) {
  show("graph");
  history.replaceState(null, "", workspaceUrl(viewPaths.graph + "#" + encodeURIComponent(path.slice(5, -3))));
  refreshGraph(path);
  notifyTeamView();
}
$("assistant-form").addEventListener("submit", sendQuestion);
$("ask-input").addEventListener("input", updateButton);
$("ask-input").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault(); $("assistant-form").requestSubmit();
  }
});
document.querySelectorAll("[data-prompt]").forEach(button => button.addEventListener("click", () => {
  $("ask-input").value = button.dataset.prompt; $("ask-input").focus();
  updateButton();
}));
$("close-panel").addEventListener("click", () => show(activeWorkspaceView));
$("panel-layer").addEventListener("click", e => {
  if (e.target === $("panel-layer")) show(activeWorkspaceView);
});
document.addEventListener("click", event => {
  const control = event.target.closest("[data-view]");
  if (!control || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (activeWorkspaceView === "teams" && selectedTeamId && control.closest(".workspace-nav")) {
    navigateTeamCanvas(viewPaths[control.dataset.view]);
    return;
  }
  managingConnection = false;
  if (control.dataset.view === "pages") {
    readingPath = ""; libraryCategory = ""; readingRequest++;
    $("search").value = "";
  }
  show(control.dataset.view);
});
$("begin").addEventListener("click", async () => {
  if ($("begin").disabled) return;
  $("begin").disabled = true;
  const listeners = new AbortController();
  let cancelled = false;
  window.addEventListener("popstate", () => {
    cancelled = true;
  }, {signal: listeners.signal});
  try {
    managingConnection = false;
    if (state?.connection.state !== "ready") await poll();
    if (cancelled || currentView !== "landing") return;
    listeners.abort();
    const view = state?.connection.state === "ready" ? "graph" : "login";
    show(view);
    if (view === "graph") $("graph-tab").focus({preventScroll: true});
  } catch (err) {
    error(err);
  } finally {
    listeners.abort();
    $("begin").disabled = false;
  }
});
for (const id of ["skip-login", "skip-login-top", "continue-dashboard"]) {
  $(id).addEventListener("click", () => { managingConnection = false; show("graph"); });
}
$("connection-toggle").addEventListener("click", () => {
  managingConnection = state?.connection.state === "ready";
  show("login");
});
$("settings-connect").addEventListener("click", () => {
  managingConnection = state?.connection.state === "ready"; show("login");
});
window.addEventListener("message", event => {
  if (teamCanvas !== null && event.origin === location.origin && event.source === parent) {
    if (event.data?.type === "wiki:audie-toggle") { setAudieOpen(!audieOpen); return; }
    if (event.data?.type === "wiki:audie-close") { setAudieOpen(false, false); return; }
  }
  if (teamCanvas !== null && event.origin === location.origin && event.source === parent &&
      event.data?.type === "wiki:team-navigate") {
    try {
      const path = teamCanvasUrl(event.data.path, teamCanvas);
      history.replaceState(null, "", path);
      showLocation();
    } catch (err) { error(err); }
    return;
  }
  if (event.origin !== location.origin || event.source !== $("graph").contentWindow) return;
  if (event.data?.type === "wiki:navigate" && ["landing", "pages", "about"].includes(event.data.view)) show(event.data.view);
});
document.addEventListener("keydown", event => {
  if ($("rename-chat-dialog").open) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (!renamingChat) $("rename-chat-dialog").close();
    }
    return;
  }
  if ($("delete-chat-dialog").open) {
    if (event.key === "Escape") { event.preventDefault(); $("delete-chat-dialog").close(); }
    return;
  }
  if (mobileSidebar.matches && $("search-view").classList.contains("sidebar-open")) {
    if (event.key === "Escape") { event.preventDefault(); setSidebar(false); $("sidebar-open").focus(); return; }
    if (event.key === "Tab") {
      const controls = [...$("copilot-sidebar").querySelectorAll('button:not(:disabled),a[href]')];
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  }
  if (event.key === "Escape" && panelViews.includes(currentView)) {
    event.preventDefault(); show(activeWorkspaceView); return;
  }
  if (event.key === "Tab" && panelViews.includes(currentView)) {
    const items = [...$("panel-layer").querySelectorAll('button:not(:disabled),a[href],input:not(:disabled),summary')]
      .filter(el => el.getClientRects().length && !el.closest("fieldset:disabled"));
    const first = items[0], last = items[items.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement.tabIndex === -1)) {
      event.preventDefault(); last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault(); first?.focus();
    }
  }
  if (event.key === "/" && currentView === "graph" && !["INPUT", "TEXTAREA"].includes(event.target.tagName)) {
    event.preventDefault();
    $("graph").contentDocument?.getElementById("q")?.focus();
  }
});
function renderPages() {
  $("pages").replaceChildren();
  const query = $("search").value.trim().toLowerCase();
  const activePage = pages.find(page => page.path === readingPath);
  if (activePage) libraryCategory = activePage.type || "Page";
  const category = libraryCategories[libraryCategory] || [libraryCategory, "159, 159, 255"];
  $("pages-view").style.setProperty("--library-accent", category[1]);
  $("library-browse").hidden = !!readingPath;
  $("library-reader").hidden = !readingPath;
  const crumbs = $("library-breadcrumbs");
  crumbs.replaceChildren();
  const root = node("a", "All categories"); root.href = workspaceUrl("/pages"); root.dataset.category = "";
  crumbs.append(root);
  if (libraryCategory) {
    crumbs.append(node("span", "/"));
    const link = node("a", category[0]); link.href = workspaceUrl("/pages?category=" + encodeURIComponent(libraryCategory));
    link.dataset.category = libraryCategory; crumbs.append(link);
    if (!readingPath) link.setAttribute("aria-current", "page");
  } else root.setAttribute("aria-current", "page");
  if (readingPath) {
    crumbs.append(node("span", "/"), node("span", activePage?.title || "Topic", "breadcrumb-current"));
    crumbs.lastChild.setAttribute("aria-current", "page");
  }
  const matching = pages.filter(page => (!libraryCategory || (page.type || "Page") === libraryCategory) &&
    `${page.title} ${page.description || ""} ${page.type} ${page.path}`.toLowerCase().includes(query));
  const types = Object.keys(libraryCategories);
  const groups = [...new Set(pages.map(page => page.type || "Page"))].sort((a, b) =>
    (types.includes(a) ? types.indexOf(a) : types.length) - (types.includes(b) ? types.indexOf(b) : types.length) || a.localeCompare(b));
  const topics = !!libraryCategory || !!query;
  $("pages-view").classList.toggle("category-overview", !topics && !readingPath && groups.length <= 10);
  $("pages").style.setProperty("--category-rows", Math.max(1, Math.ceil(groups.length / 3)));
  $("pages").style.setProperty("--category-compact-rows", Math.max(1, Math.ceil(groups.length / 2)));
  $("pages").setAttribute("aria-label", topics ? "Topics" : "Knowledge categories");
  $("pages").classList.toggle("category-space", !topics);
  $("search").placeholder = libraryCategory ? `Search ${category[0].toLowerCase()}...` : "Find a topic, person or source...";
  $("library-section-title").textContent = query ? "Search results" : libraryCategory ? "Topics" : "Explore by category";
  $("library-count").textContent = topics ? `${matching.length} topic${matching.length === 1 ? "" : "s"}` :
    `${groups.length} categories`;
  if (!topics) {
    for (const type of groups) {
      const info = libraryCategories[type] || [type, "159, 159, 255"];
      const link = node("a", undefined, "category-row"); link.href = workspaceUrl("/pages?category=" + encodeURIComponent(type));
      link.dataset.category = type;
      link.style.setProperty("--world-accent", info[1]);
      link.append(categoryArtwork(type), node("h3", info[0])); $("pages").append(link);
    }
  } else {
    for (const page of matching) {
      const link = node("a", undefined, "topic-row"); link.href = workspaceUrl("/pages?page=" + encodeURIComponent(page.path));
      link.dataset.page = page.path;
      const info = libraryCategories[page.type] || category;
      link.style.setProperty("--library-accent", info[1]);
      const text = node("div", undefined, "directory-text");
      text.append(node("h3", page.title));
      if (page.description) text.append(node("p", page.description));
      const meta = node("div", undefined, "topic-meta");
      const status = node("span", page.status || "Status not set", "topic-status");
      status.dataset.status = page.status || "";
      meta.append(node("span", page.type || "Page", "topic-type"));
      meta.append(status);
      text.append(meta);
      const arrow = node("span", "\u2192", "directory-arrow"); arrow.setAttribute("aria-hidden", "true");
      const open = node("span", undefined, "topic-open"); open.append(arrow);
      link.append(text, open); $("pages").append(link);
    }
  }
  if ((!topics && !groups.length) || (topics && !matching.length)) $("pages").append(node("p", pages.length ?
    "No topics found. Try another search or return to all categories." : "Your constellation starts here. Add a document to start your library.", "empty"));
}
function openLibraryCategory(category) {
  readingPath = ""; readingData = null; readingRequest++;
  libraryCategory = category; $("search").value = "";
  history[teamCanvas !== null ? "replaceState" : "pushState"](null, "", workspaceUrl("/pages" + (category ? "?category=" + encodeURIComponent(category) : "")));
  notifyTeamView();
  renderPages();
  $("library-section-title").focus({preventScroll: true});
  $("workspace-content").scrollTop = 0;
}
async function readLibraryPage(path, {focus = false, anchor = ""} = {}) {
  const request = ++readingRequest, workspace = state?.workspace;
  readingPath = path; readingData = null;
  $("reading-page").hidden = true; $("reading-message").hidden = false;
  $("reading-message").replaceChildren(node("p", path ? "Opening topic..." : "Choose a topic to read its information."));
  $("reading-toc").replaceChildren(); $("reading-mobile-toc").replaceChildren();
  $("reading-article").setAttribute("aria-busy", String(!!path));
  renderPages();
  if (!path) return;
  try {
    const result = await api("/api/page?path=" + encodeURIComponent(path));
    if (request !== readingRequest || path !== readingPath ||
        (workspace && state?.workspace && workspace !== state.workspace)) return;
    const page = pages.find(page => page.path === path);
    if (!page) throw new Error("This topic is no longer in the library. Reopen Knowledge library to refresh.");
    readingData = result.page;
    $("reading-title").textContent = page.title;
    $("reading-description").textContent = readingData.description || "";
    $("reading-description").hidden = !readingData.description;
    const review = (page.review || "not recorded").replaceAll("_", " ");
    $("reading-meta").replaceChildren(node("span", page.status || "Status not set", "reading-status"),
      node("span", `Review: ${review}`), node("span", readingData.classification || "Classification not set"));
    const words = readingData.body.trim().split(/\s+/).filter(Boolean).length;
    $("reading-meta").append(node("span", `${Math.max(1, Math.ceil(words / 220))} min read`));
    $("reading-body").innerHTML = WikiMarkdown.render(readingData.body, {
      dir: readingData.dir, library: true, hasPage: target => pages.some(page => page.path === target)
    });
    if (teamCanvas !== null) for (const link of $("reading-body").querySelectorAll("a[href]")) {
      const href = link.getAttribute("href");
      if (href.startsWith("/pages?")) link.href = workspaceUrl(href);
      else if (/^\/(?:wiki\/|evidence\/|raw\/archive\/)/.test(href)) link.href = teamWiki + href;
    }
    for (const heading of $("reading-body").querySelectorAll("h2,h3,h4,h5")) {
      if (!heading.id) heading.id = "reading-outline-" + $("reading-toc").childElementCount;
      for (const id of ["reading-toc", "reading-mobile-toc"]) {
        const link = node("a", heading.textContent);
        link.href = "#" + encodeURIComponent(heading.id);
        link.className = "outline-" + heading.tagName.toLowerCase(); $(id).append(link);
      }
    }
    $("reading-sources").replaceChildren();
    if (readingData.sources.length) {
      $("reading-sources").append(node("h3", "Original sources"));
      for (const source of readingData.sources) {
        const row = node("p");
        row.append(node("span", source.id + " "));
        row.append(source.path ? fileLink(source.path, source.title || source.id) : node("span", source.title || "Original unavailable"));
        $("reading-sources").append(row);
      }
    }
    const graph = node("button", "View in graph");
    graph.addEventListener("click", () => openGraph(path));
    $("reading-links").replaceChildren(fileLink(path, "View Markdown"), graph);
    $("reading-disclaimer").textContent = readingData.evidence === "self-reported"
      ? "Self-reported portfolio information. No original document is stored here."
      : "Knowledge aid, not engineering approval. Check the cited evidence.";
    $("reading-message").hidden = true; $("reading-page").hidden = false;
    if (focus) {
      $("reading-title").focus({preventScroll: true});
      $("library-breadcrumbs").scrollIntoView({block: "start"});
    }
    if (anchor) scrollReadingAnchor(anchor);
  } catch (err) {
    if (request !== readingRequest || path !== readingPath) return;
    const retry = node("button", "Try opening again", "button-subtle");
    retry.addEventListener("click", () => readLibraryPage(path, {focus: true}));
    $("reading-message").replaceChildren(node("h2", "This topic could not be opened."), node("p", err.message), retry);
    error(err);
  } finally { if (request === readingRequest) $("reading-article").setAttribute("aria-busy", "false"); }
}
function scrollReadingAnchor(hash) {
  let id;
  try { id = decodeURIComponent(hash.replace(/^#/, "")); } catch { return; }
  const target = [...$("reading-body").querySelectorAll("[id]")].find(element => element.id === id);
  target?.scrollIntoView({block: "start"});
}
function renderCatalogSummary() {
  const pending = pages.filter(page => page.review !== "reviewed").length;
  $("settings-review").textContent = pending;
  $("health-review").textContent = pending;
}
async function loadPages() {
  if (catalogLoading) return;
  catalogLoading = true;
  $("catalog-message").textContent = "Reading your knowledge library...";
  try {
    pages = (await api("/api/pages")).pages.sort((a, b) => a.title.localeCompare(b.title));
    renderPages(); renderCatalogSummary();
    $("catalog-message").textContent = "";
    if (currentView === "pages") {
      if (readingPath) readLibraryPage(readingPath, {anchor: location.hash});
    }
  } catch (err) {
    $("catalog-message").textContent = "Could not load page metadata. Open a workspace page again to retry.";
    $("pages").replaceChildren(node("p", "Could not load the library. Reopen Knowledge library to retry.", "empty"));
    $("library-count").textContent = "Unavailable";
    $("settings-review").textContent = "\u2014"; $("health-review").textContent = "\u2014";
    error(err);
  } finally { catalogLoading = false; }
}
$("search").addEventListener("input", renderPages);

function reviewDirty() { return !!reviewData && $("review-body").value !== reviewData.body; }
function updateReviewControls() {
  const unavailable = !state?.capabilities?.includes("page_review");
  const blocked = unavailable || !teamCan("review") || !!state?.busy || !!state?.recovery_error;
  $("review-access").textContent = unavailable ? "Restart the local app to enable page review." :
    !teamCan("review") ? "Ask the team owner for Review & edit pages permission." :
    state?.recovery_error || (state?.busy ? "Wait for the current operation to finish before publishing." : "");
  const waiting = reviewLoading || reviewSaving;
  $("review-select").disabled = waiting || reviewDirty();
  $("review-reload").disabled = waiting || reviewDirty();
  $("review-discard").hidden = !reviewDirty();
  $("review-discard").disabled = waiting;
  $("review-body").readOnly = blocked || waiting;
  $("reviewer-name").disabled = blocked || waiting;
  $("review-approved").disabled = blocked || waiting;
  $("review-publish").disabled = blocked || waiting || !reviewData ||
    !$("review-approved").checked || !$("reviewer-name").value.trim();
  $("review-publish").textContent = reviewSaving ? "Publishing reviewed page..." :
    reviewDirty() ? "Save & approve" : "Approve page";
  $("review-open-page").hidden = !reviewData;
  if (reviewData) $("review-open-page").href = workspaceUrl("/pages?page=" + encodeURIComponent(reviewData.path));
}
function previewReview() {
  $("review-preview").innerHTML = WikiMarkdown.render($("review-body").value, {
    dir: reviewData.dir, library: true, hasPage: target => reviewCatalog.some(page => page.path === target)
  });
  if (teamCanvas !== null) for (const link of $("review-preview").querySelectorAll("a[href]")) {
    const href = link.getAttribute("href");
    if (href.startsWith("/pages?")) link.href = workspaceUrl(href);
    else if (/^\/(?:wiki\/|evidence\/|raw\/archive\/)/.test(href)) link.href = teamWiki + href;
  }
}
function showReviewDocument(page) {
  reviewData = page;
  $("review-body").value = page.body;
  $("page-review-form").hidden = false;
  $("review-approved").checked = false;
  if (!$("reviewer-name").value && teamCanvas === null) $("reviewer-name").value = state?.connection.account?.login || "";
  $("review-page-meta").textContent = `${page.status || "No status"} / ${page.path}` +
    (page.review.reviewer ? ` / Reviewed by ${page.review.reviewer}` : "");
  previewReview();
}
async function loadReviewCatalog() {
  if (reviewLoading || reviewSaving || reviewDirty()) return;
  const request = ++reviewRequest;
  reviewLoading = true; updateReviewControls();
  $("review-result").textContent = "Loading wiki pages...";
  try {
    reviewCatalog = (await api("/api/pages")).pages.sort((a, b) =>
      Number(a.review === "reviewed") - Number(b.review === "reviewed") || a.title.localeCompare(b.title));
    if (request !== reviewRequest) return;
    $("review-select").replaceChildren(new Option("Select a page to review", ""),
      ...reviewCatalog.map(page => new Option(`[${page.status || "unset"}] ${page.title}`, page.path)));
    if (reviewData && reviewCatalog.some(page => page.path === reviewData.path)) {
      $("review-select").value = reviewData.path;
      const result = await api("/api/page/review?path=" + encodeURIComponent(reviewData.path));
      if (request !== reviewRequest) return;
      showReviewDocument(result.page);
    } else {
      reviewData = null; $("page-review-form").hidden = true; $("review-page-meta").textContent = "";
    }
    $("review-result").className = "hint workflow-status";
    $("review-result").textContent = reviewCatalog.length ? "Select a page. Drafts awaiting review appear first." : "No wiki pages to review yet.";
  } catch (err) {
    $("review-result").className = "hint workflow-status review-error";
    $("review-result").textContent = err.message; error(err);
  } finally { reviewLoading = false; updateReviewControls(); }
}
$("review-select").addEventListener("change", async () => {
  const path = $("review-select").value, request = ++reviewRequest;
  reviewData = null; $("page-review-form").hidden = true; $("review-page-meta").textContent = "";
  $("review-result").textContent = "";
  if (!path) { updateReviewControls(); return; }
  reviewLoading = true; updateReviewControls();
  try {
    const result = await api("/api/page/review?path=" + encodeURIComponent(path));
    if (request === reviewRequest) showReviewDocument(result.page);
  } catch (err) {
    $("review-result").className = "hint workflow-status review-error";
    $("review-result").textContent = err.message; error(err);
  } finally { reviewLoading = false; updateReviewControls(); }
});
$("review-reload").addEventListener("click", loadReviewCatalog);
$("review-discard").addEventListener("click", () => { showReviewDocument(reviewData); updateReviewControls(); });
$("review-body").addEventListener("input", () => {
  $("review-approved").checked = false; previewReview(); updateReviewControls();
});
$("review-preview").addEventListener("click", event => {
  if (reviewDirty() && event.target.closest("a")) {
    event.preventDefault();
    $("review-result").textContent = "Save or discard your edits before following a preview link.";
  }
});
for (const id of ["review-approved", "reviewer-name"]) $(id).addEventListener("input", updateReviewControls);
$("page-review-form").addEventListener("submit", async event => {
  event.preventDefault();
  if ($("review-publish").disabled || !reviewData) return;
  reviewSaving = true; updateReviewControls();
  $("review-result").className = "hint workflow-status";
  $("review-result").textContent = "Validating and publishing your reviewed page...";
  try {
    const result = await api("/api/page/review", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({path: reviewData.path, revision: reviewData.revision, body: $("review-body").value,
        reviewer: $("reviewer-name").value, approved: $("review-approved").checked})});
    showReviewDocument(result.page);
    $("review-result").className = "hint workflow-status review-success";
    $("review-result").textContent = "Published as reviewed. Your name and review date are recorded; the library and graph are updated.";
    const option = [...$("review-select").options].find(option => option.value === result.page.path);
    if (option) option.textContent = `[stable] ${result.page.title}`;
    await loadPages(); refreshGraph();
  } catch (err) {
    $("review-result").className = "hint workflow-status review-error";
    $("review-result").textContent = err.message; error(err);
  } finally { reviewSaving = false; updateReviewControls(); }
});
$("pages-view").addEventListener("click", event => {
  const link = event.target.closest("a");
  if (!link || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  if (Object.hasOwn(link.dataset, "category")) {
    event.preventDefault(); openLibraryCategory(link.dataset.category);
  } else if (link.dataset.page) {
    event.preventDefault();
    history[teamCanvas !== null ? "replaceState" : "pushState"](null, "", link.getAttribute("href"));
    notifyTeamView();
    readLibraryPage(link.dataset.page, {focus: true, anchor: new URL(link.href).hash});
  } else if (link.getAttribute("href")?.startsWith("#")) {
    event.preventDefault(); scrollReadingAnchor(link.getAttribute("href"));
  }
});

const mobileSidebar = matchMedia("(max-width:760px)");
function setSidebar(open) {
  const mobile = mobileSidebar.matches;
  $("search-view").classList.toggle("sidebar-open", open);
  $("search-view").classList.toggle("sidebar-collapsed", !open);
  $("copilot-sidebar").inert = !open;
  $("sidebar-shade").hidden = !mobile || !open;
  $("sidebar-open").hidden = !mobile && open;
  $("sidebar-open").setAttribute("aria-expanded", String(open));
  document.querySelector(".copilot-stage").inert = mobile && open;
  document.querySelector(".workspace-header").inert = mobile && open;
  if (mobile && open) {
    $("copilot-sidebar").setAttribute("role", "dialog");
    $("copilot-sidebar").setAttribute("aria-modal", "true");
  } else {
    $("copilot-sidebar").removeAttribute("role");
    $("copilot-sidebar").removeAttribute("aria-modal");
  }
}
$("sidebar-open").addEventListener("click", () => { setSidebar(true); $("sidebar-close").focus(); });
for (const id of ["sidebar-close", "sidebar-shade"]) $(id).addEventListener("click", () => {
  setSidebar(false); $("sidebar-open").focus();
});
mobileSidebar.addEventListener("change", () => setSidebar(!mobileSidebar.matches));
setSidebar(!mobileSidebar.matches);

function resetChat({replace = false} = {}) {
  chatDrafts.set(activeChatId, $("ask-input").value);
  activeChatId = ""; activeChat = null; chatSelection++;
  $("ask-input").value = chatDrafts.get("") || "";
  renderChat(); renderHistory(); show("search", {replace}); updateButton();
}
for (const id of ["new-chat", "history-new"]) $(id).addEventListener("click", () => {
  resetChat(); $("ask-input").focus();
});

function renderHistory() {
  if (!Array.isArray(state?.chats)) {
    $("chat-history").replaceChildren(node("p", "Restart the local app to load chat history.", "history-empty"));
    return;
  }
  const chats = state.chats.filter(chat => chat.persona !== "audie");
  const signature = JSON.stringify(chats.map(chat => [chat.id, chat.title, chat.status]));
  if (signature !== historySignature) {
    historySignature = signature;
    $("chat-history").replaceChildren();
    for (const chat of chats) {
      const row = node("div", undefined, "history-row");
      row.dataset.chatId = chat.id;
      const open = node("button", chat.title, "history-chat");
      open.type = "button"; open.title = chat.title;
      open.addEventListener("click", () => {
        chatDrafts.set(activeChatId, $("ask-input").value);
        activeChatId = chat.id; activeChat = null; chatSelection++;
        $("ask-input").value = chatDrafts.get(chat.id) || "";
        renderChat(); show("search"); renderHistory(); updateButton();
      });
      const rename = node("button", undefined, "history-rename");
      rename.type = "button"; rename.setAttribute("aria-label", `Rename chat: ${chat.title}`);
      rename.title = "Rename conversation";
      const pencil = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      pencil.classList.add("icon"); pencil.setAttribute("aria-hidden", "true");
      const pencilUse = document.createElementNS(pencil.namespaceURI, "use");
      pencilUse.setAttribute("href", "#icon-edit"); pencil.append(pencilUse); rename.append(pencil);
      rename.addEventListener("click", () => {
        pendingRenameId = chat.id;
        $("rename-chat-input").value = chat.title;
        $("rename-chat-error").hidden = true;
        $("rename-chat-dialog").showModal();
        $("rename-chat-input").select();
      });
      const remove = node("button", undefined, "history-delete");
      remove.type = "button"; remove.setAttribute("aria-label", `Delete chat: ${chat.title}`);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.classList.add("icon"); svg.setAttribute("aria-hidden", "true");
      const use = document.createElementNS(svg.namespaceURI, "use");
      use.setAttribute("href", "#icon-trash"); svg.append(use); remove.append(svg);
      remove.disabled = chat.status === "pending";
      remove.title = remove.disabled ? "Wait for the answer to finish" : "Delete conversation";
      remove.addEventListener("click", () => {
        pendingDeleteId = chat.id; $("delete-chat-dialog").showModal();
      });
      row.append(open, rename, remove);
      if (chat.status === "pending") row.classList.add("is-pending");
      $("chat-history").append(row);
    }
    if (!chats.length) $("chat-history").append(node("p",
      "A good question starts a conversation. Your chats will appear here.", "history-empty"));
  }
  for (const row of $("chat-history").querySelectorAll(".history-row")) {
    const active = row.dataset.chatId === activeChatId;
    row.classList.toggle("is-active", active);
    const button = row.querySelector(".history-chat");
    if (active) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

$("cancel-rename-chat").addEventListener("click", () => $("rename-chat-dialog").close());
$("rename-chat-dialog").addEventListener("cancel", event => {
  if (renamingChat) event.preventDefault();
});
$("rename-chat-dialog").addEventListener("close", () => {
  const id = pendingRenameId; pendingRenameId = "";
  $("chat-history").querySelector(`[data-chat-id="${id}"] .history-rename`)?.focus();
});
$("rename-chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (renamingChat) return;
  const id = pendingRenameId;
  renamingChat = true;
  $("confirm-rename-chat").disabled = true;
  $("cancel-rename-chat").disabled = true;
  $("rename-chat-error").hidden = true;
  try {
    const result = await api("/api/chats/" + encodeURIComponent(id) + "/rename", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({title: $("rename-chat-input").value})
    });
    const summary = state.chats.find(chat => chat.id === id);
    if (summary) Object.assign(summary, {title: result.chat.title, revision: result.chat.revision});
    if (activeChatId === id && (!activeChat || activeChat.revision <= result.chat.revision)) {
      activeChat = result.chat;
      if (currentView === "search") $("copilot-page-title").textContent = activeChat.title;
    }
    renderHistory();
    $("rename-chat-dialog").close();
    await poll();
  } catch (err) {
    $("rename-chat-error").textContent = err.message;
    $("rename-chat-error").hidden = false;
  } finally {
    renamingChat = false;
    $("confirm-rename-chat").disabled = false;
    $("cancel-rename-chat").disabled = false;
  }
});

$("confirm-delete-chat").addEventListener("click", async () => {
  const id = pendingDeleteId;
  deletingChatId = id;
  $("confirm-delete-chat").disabled = true;
  try {
    await api("/api/chats/" + encodeURIComponent(id), {method: "DELETE"});
    chatDrafts.delete(id);
    if (audieChatId === id) {
      selectAudieChat("");
      audieDrafts.delete(id);
    }
    if (activeChatId === id) {
      activeChatId = ""; activeChat = null; chatSelection++;
      $("ask-input").value = "";
      renderChat();
      if (currentView === "search") show("search", {replace: true});
    }
    $("delete-chat-dialog").close();
    await poll(); updateButton();
  } catch (err) { error(err); }
  finally { deletingChatId = ""; $("confirm-delete-chat").disabled = false; }
});

async function loadActiveChat() {
  const id = activeChatId, selection = chatSelection;
  if (!id || chatLoading === id) return;
  chatLoading = id;
  try {
    const result = await api("/api/chats/" + encodeURIComponent(id));
    if (id !== activeChatId || selection !== chatSelection) return;
    if (result.chat.persona === "audie") throw new Error(`Open ${petName} to continue this conversation.`);
    if (activeChat && activeChat.revision > result.chat.revision) return;
    activeChat = result.chat; renderChat(); updateButton();
    if (currentView === "search") $("copilot-page-title").textContent = activeChat.title;
  } catch (err) {
    if (id === activeChatId && selection === chatSelection) {
      $("chat-messages").replaceChildren(node("p", "Could not load this conversation. Select it in history to retry.", "chat-load-error"));
      error(err);
    }
  } finally { if (chatLoading === id) chatLoading = ""; }
}

function appendAnswerInline(parent, text, sources, appHelp = false) {
  const pattern = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\))/g;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(document.createTextNode(text.slice(end, match.index)));
    if (match[2]) parent.append(node("strong", match[2]));
    else if (match[3]) parent.append(node("code", match[3]));
    else {
      const path = match[5].replace(/^\/+/, "");
      const helpView = appHelp && ["ingest", "update", "health", "review", "pages", "graph", "settings"]
        .find(view => viewPaths[view] === match[5]);
      if (helpView) {
        const link = node("a", match[4]);
        link.href = workspaceUrl(viewPaths[helpView]);
        link.dataset.view = helpView;
        parent.append(link);
      } else if (sources.includes(path)) {
        const link = fileLink(path, match[4]);
        if (path.startsWith("wiki/")) link.addEventListener("click", event => {
          if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault(); openGraph(path);
        });
        parent.append(link);
      } else parent.append(document.createTextNode(match[4]));
    }
    end = match.index + match[0].length;
  }
  parent.append(document.createTextNode(text.slice(end)));
}

function answerBody(content, sources, appHelp = false) {
  const body = node("div", undefined, "message-body");
  let code = null;
  for (const line of content.split("\n")) {
    if (line.startsWith("```")) {
      if (code) code = null;
      else { code = node("code", ""); const pre = node("pre"); pre.append(code); body.append(pre); }
    } else if (code) code.textContent += line + "\n";
    else if (line.trim()) {
      const heading = line.match(/^#{1,6}\s+(.*)/), bullet = line.match(/^[-*]\s+(.*)/);
      const block = node(heading ? "h3" : "p", undefined, bullet ? "answer-bullet" : "");
      appendAnswerInline(block, heading ? heading[1] : bullet ? bullet[1] : line, sources, appHelp); body.append(block);
    }
  }
  return body;
}

function renderChat() {
  const messages = activeChat?.messages || [];
  const scroll = $("chat-scroll"), nearBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 100;
  $("chat-view").classList.toggle("has-messages", !!activeChatId);
  $("chat-welcome").hidden = !!activeChatId;
  $("chat-suggestions").hidden = !!activeChatId;
  if (renderedChatId !== activeChatId || !messages.length) $("chat-messages").replaceChildren();
  renderedChatId = activeChatId;
  if (activeChatId && !activeChat) $("chat-messages").append(node("p", "Loading conversation...", "chat-loading"));
  for (const [index, message] of messages.entries()) {
    const existing = $("chat-messages").querySelector(`[data-message-index="${index}"]`);
    const signature = JSON.stringify(message);
    if (existing?.dataset.signature === signature) continue;
    const article = chatMessage(message, messages[index - 1]?.content, "Copilot", question => {
      $("ask-input").value = question; updateButton(); $("ask-input").focus();
    });
    article.dataset.messageIndex = index; article.dataset.signature = signature;
    if (existing) existing.replaceWith(article);
    else $("chat-messages").append(article);
  }
  if (messages.length) {
    $("chat-messages").querySelector(".chat-loading")?.remove();
    $("chat-messages").querySelector(".chat-load-error")?.remove();
  }
  if (nearBottom) requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
}

function chatMessage(message, question, assistant, retryQuestion, appHelp = false) {
  const article = node("article", undefined, "chat-message " + message.role);
  const author = message.role === "user" ? "You" : assistant;
  article.setAttribute("aria-label", author);
  article.append(node("span", author, "message-author"));
  article.append(message.role === "user" ? node("p", message.content, "message-body") :
    answerBody(message.content, message.sources || [], appHelp));
  if (message.status === "pending") {
    const activity = node("p", message.activity || assistant + " is thinking...", "message-activity");
    activity.setAttribute("role", "status"); article.append(activity);
  }
  if (message.status === "failed") {
    const failure = node("p", "Could not finish: " + message.error, "message-error");
    failure.setAttribute("role", "alert"); article.append(failure);
    const retry = node("button", "Use this question again", "retry-question");
    retry.type = "button";
    retry.addEventListener("click", () => retryQuestion(question));
    article.append(retry);
  }
  if (message.sources?.length) {
    const citations = node("div", undefined, "chat-sources");
    citations.append(node("span", "Sources consulted"));
    for (const path of message.sources) citations.append(fileLink(path, path.split("/").pop()));
    article.append(citations);
  }
  return article;
}

async function sendQuestion(event) {
  event.preventDefault();
  if ($("send-chat").disabled) return;
  const message = $("ask-input").value.trim(), selection = chatSelection;
  sendingChat = true; updateButton(); $("error").hidden = true;
  try {
    const result = await api("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Source-Approved": "public-non-sensitive"},
      body: JSON.stringify({message, chat_id: activeChatId || null}),
    });
    if (selection === chatSelection) {
      chatDrafts.delete(activeChatId);
      activeChat = result.chat; activeChatId = activeChat.id;
      $("ask-input").value = "";
      renderChat(); show("search");
      requestAnimationFrame(() => { $("chat-scroll").scrollTop = $("chat-scroll").scrollHeight; });
    }
    await poll();
  } catch (err) { error(err); }
  finally { sendingChat = false; updateButton(); }
}

function audieError(err) {
  $("audie-error").textContent = err.message || String(err);
  $("audie-error").hidden = false;
}
function setAudieOpen(open, focus = true) {
  audieOpen = open && audieEnabled && !$("workspace").hidden;
  $("audie-panel").hidden = !audieOpen;
  $("space-puppy").setAttribute("aria-expanded", String(audieOpen));
  if (teamCanvas !== null && parent !== window) {
    parent.postMessage({type: "wiki:audie-state", team: teamCanvas, open: audieOpen, focus: !audieOpen && focus}, location.origin);
  }
  syncAudie();
  if (audieOpen) {
    renderAudieHistory(); renderAudieChat(); updateAudieControls();
    if (audieChatId) loadAudieChat();
    if (focus) $("audie-input").focus({preventScroll: true});
  } else if (focus && !$("audie-companion").hidden) $("space-puppy").focus({preventScroll: true});
}
$("space-puppy").addEventListener("click", () => {
  if (activeWorkspaceView === "teams") {
    if (!selectedTeamId) {
      error(new Error(`Choose a team first to chat with ${petName}.`));
      return;
    }
    if (teamDetailsOpen) { setTeamDetailsVisible(false); syncTeamRoute(); }
    $("team-frame").contentWindow.postMessage({type: "wiki:audie-toggle"}, location.origin);
  } else setAudieOpen(!audieOpen);
});
$("audie-close").addEventListener("click", () => setAudieOpen(false));
$("audie-panel").addEventListener("keydown", event => {
  if (event.key === "Escape") {
    event.preventDefault(); event.stopPropagation(); setAudieOpen(false);
  }
});
$("space-puppy").addEventListener("keydown", event => {
  if (event.key === "Escape") {
    if (activeWorkspaceView === "teams") $("team-frame").contentWindow.postMessage({type: "wiki:audie-close"}, location.origin);
    else setAudieOpen(false);
  }
});
function updateAudieControls() {
  if (audieOpen) {
    $("audie-input").style.height = "32px";
    $("audie-input").style.height = Math.min(88, $("audie-input").scrollHeight) + "px";
  }
  const supported = state?.capabilities?.includes("audie_chat") && Array.isArray(state.chats);
  const ready = state?.connection.state === "ready" && (teamCanvas === null || state?.team?.ai_enabled);
  const allowed = teamCan("ask");
  $("audie-panel").dataset.ready = String(!!ready && allowed && !!supported);
  $("audie-scope").textContent = teamCanvas === null ? "Personal / " + (state?.knowledge_base?.name || "Your wiki") :
    "Team / " + (state?.team?.name || "Selected team");
  const pending = audieChat?.messages.at(-1)?.status === "pending";
  $("audie-send").disabled = sendingAudie || pending || !supported || !ready || !allowed || copilotBusy() ||
    !$("audie-input").value.trim() || (!!audieChatId && !audieChat);
  $("audie-new").disabled = sendingAudie;
  $("audie-history").disabled = sendingAudie;
  $("audie-delete").disabled = sendingAudie || !audieChat || audieChat.messages.at(-1)?.status === "pending";
  $("audie-status").textContent = !state ? "The local app is unavailable. Reconnecting..." :
    !supported ? `Restart the local app to enable ${petName}'s chat.` :
    !allowed ? "Ask the team owner for Ask Copilot permission." :
    !ready ? teamCanvas !== null ? "The owner must connect and enable Copilot in Team details." :
      `Connect Copilot in Settings to chat with ${petName}.` :
    state.recovery_error || (pending ? `${petName} is sniffing out an answer...` :
      copilotBusy() ? "Copilot is working. Your question can wait here." :
      "");
  $("audie-status").hidden = !$("audie-status").textContent;
}
function renderAudieHistory() {
  if (!Array.isArray(state?.chats)) return;
  const chats = state.chats.filter(chat => chat.persona === "audie");
  if (!audieHistoryReady) {
    audieChatId = chats[0]?.id || "";
    audieHistoryReady = true;
  }
  const signature = JSON.stringify(chats.map(chat => [chat.id, chat.title]));
  if (signature !== audieHistorySignature) {
    audieHistorySignature = signature;
    $("audie-history").replaceChildren(new Option("New conversation", ""),
      ...chats.map(chat => new Option(chat.title, chat.id)));
  }
  $("audie-history").value = audieChatId;
}
function selectAudieChat(id) {
  audieDrafts.set(audieChatId, $("audie-input").value);
  audieChatId = id; audieChat = null; audieSelection++;
  $("audie-input").value = audieDrafts.get(id) || "";
  $("audie-error").hidden = true; $("audie-reload").hidden = true;
  $("audie-messages").replaceChildren();
  renderAudieHistory(); renderAudieChat(); updateAudieControls();
  if (id) loadAudieChat();
}
$("audie-history").addEventListener("change", () => selectAudieChat($("audie-history").value));
$("audie-new").addEventListener("click", () => { selectAudieChat(""); $("audie-input").focus(); });
$("audie-delete").addEventListener("click", () => {
  pendingDeleteId = audieChatId; $("delete-chat-dialog").showModal();
});
$("audie-reload").addEventListener("click", loadAudieChat);
$("audie-input").addEventListener("input", updateAudieControls);
$("audie-input").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault(); $("audie-form").requestSubmit();
  }
});
for (const prompt of document.querySelectorAll("[data-audie-prompt]")) {
  prompt.addEventListener("click", () => {
    $("audie-input").value = prompt.dataset.audiePrompt;
    updateAudieControls(); $("audie-input").focus();
  });
}
async function loadAudieChat() {
  const id = audieChatId, selection = audieSelection;
  if (!id || audieLoading === id) return;
  audieLoading = id;
  try {
    const result = await api("/api/chats/" + encodeURIComponent(id));
    if (id !== audieChatId || selection !== audieSelection) return;
    if (result.chat.persona !== "audie") throw new Error(`This is not a ${petName} conversation.`);
    if (audieChat && audieChat.revision > result.chat.revision) return;
    audieChat = result.chat;
    $("audie-error").hidden = true; $("audie-reload").hidden = true;
    renderAudieChat(); updateAudieControls();
  } catch (err) {
    if (id === audieChatId && selection === audieSelection) {
      audieError(err); $("audie-reload").hidden = false;
    }
  } finally { if (audieLoading === id) audieLoading = ""; }
}
function renderAudieChat() {
  const scroll = $("audie-chat-scroll"), messages = audieChat?.messages || [];
  const nearBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
  $("audie-welcome").hidden = !!audieChatId;
  $("audie-messages").setAttribute("aria-busy", String(!!audieChatId && !audieChat));
  if (audieChatId && !audieChat && !$("audie-messages").children.length) {
    $("audie-messages").append(node("p", "Following your trail...", "chat-loading"));
  }
  if (messages.length) $("audie-messages").querySelector(".chat-loading")?.remove();
  for (const [index, message] of messages.entries()) {
    const existing = $("audie-messages").querySelector(`[data-message-index="${index}"]`);
    const signature = JSON.stringify([petName, message]);
    if (existing?.dataset.signature === signature) continue;
    const article = chatMessage(message, messages[index - 1]?.content, petName, question => {
      $("audie-input").value = question; updateAudieControls(); $("audie-input").focus();
    }, true);
    article.dataset.messageIndex = index; article.dataset.signature = signature;
    if (existing) existing.replaceWith(article);
    else $("audie-messages").append(article);
  }
  if (nearBottom) requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
}
$("audie-form").addEventListener("submit", async event => {
  event.preventDefault();
  updateAudieControls();
  if ($("audie-send").disabled) return;
  const message = $("audie-input").value.trim(), selection = audieSelection;
  sendingAudie = true; updateAudieControls(); $("audie-error").hidden = true;
  try {
    const result = await api("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Source-Approved": "public-non-sensitive"},
      body: JSON.stringify({message, chat_id: audieChatId || null, persona: "audie", pet_name: petName})
    });
    if (selection === audieSelection) {
      audieDrafts.delete(audieChatId);
      audieChat = result.chat; audieChatId = result.chat.id;
      $("audie-input").value = ""; renderAudieChat();
      requestAnimationFrame(() => { $("audie-chat-scroll").scrollTop = $("audie-chat-scroll").scrollHeight; });
    }
    await poll();
  } catch (err) { audieError(err); }
  finally { sendingAudie = false; updateButton(); }
});

function initializeLandingGalaxy() {
  const landing = $("landing-view"), canvas = $("landing-galaxy");
  const context = canvas.getContext("2d");
  if (!context) {
    console.warn("The galaxy background is unavailable: 2D canvas is not supported.");
    canvas.hidden = true;
    return () => {};
  }
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const initialRotation = Math.PI / 4;
  const pointer = {active: false, x: 0, y: 0};
  const particles = [];
  let seed = 8147;
  const random = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const gaussian = () => Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(random() * Math.PI * 2);
  const colors = ["191,208,255", "225,226,245", "247,216,224", "255,237,214"];
  const lightColors = ["54,91,197", "116,86,181", "168,75,126", "39,122,157"];
  const stars = Array.from({length: 180}, () => ({
    x: random(), y: random(), radius: .3 + random() * 1.1,
    phase: random() * Math.PI * 2, color: Math.floor(random() * colors.length),
    offsetX: 0, offsetY: 0, vx: 0, vy: 0
  }));
  const constellations = [
    {position: [-.12, -.35], points: [[-3, .9], [-2, .2], [-1, .3], [0, -.8], [1.8, -1], [2, 1], [.3, 1.2]],
      links: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 3]]},
    {position: [.12, .04], points: [[-2, -1], [-1, 1], [0, -.3], [1, 1], [2, -1]],
      links: [[0, 1], [1, 2], [2, 3], [3, 4]]},
    {position: [-.06, .35], points: [[-1.4, -2], [1.4, -1.7], [-.7, 0], [0, .1], [.7, .2], [-1.2, 2], [1.4, 1.7]],
      links: [[0, 1], [1, 4], [4, 6], [6, 5], [5, 2], [2, 0], [2, 3], [3, 4]]},
    {position: [.18, -.16], points: [[0, -2.5], [0, -.5], [-2, 0], [2, -.8], [.2, 1], [.4, 2.5]],
      links: [[0, 1], [2, 1], [1, 3], [1, 4], [4, 5]]}
  ];
  let texture = null, lightTexture = null, galaxyField = null, constellationPalette = [], preparing = null;
  let travelStar = null, travelStarScore = 0;
  let sweepBand = null, sweepBrush = null, sweepMask = null;
  let failed = false, frame = 0, last = 0, angle = 0, elapsed = 0, width = 0, height = 0;
  async function makeTexture() {
    await new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)));
    let sliceStarted = performance.now();
    const yieldToPage = async () => {
      await new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)));
      sliceStarted = performance.now();
    };
    const image = document.createElement("canvas");
    image.width = image.height = 1400;
    const brush = image.getContext("2d");
    if (!brush) {
      console.warn("The galaxy background is unavailable: its star texture could not be created.");
      canvas.hidden = true;
      failed = true;
      return;
    }
    function haze(x, y, radius, color, alpha) {
      const gradient = brush.createRadialGradient(x, y, 0, x, y, radius);
      gradient.addColorStop(0, `rgba(${color},${alpha})`);
      gradient.addColorStop(.45, `rgba(${color},${alpha * .4})`);
      gradient.addColorStop(1, `rgba(${color},0)`);
      brush.fillStyle = gradient;
      brush.fillRect(x - radius, y - radius, radius * 2, radius * 2);
    }
    function star(x, y, size, color, alpha) {
      brush.fillStyle = `rgba(${color},${alpha})`;
      brush.beginPath();
      brush.arc(x, y, size, 0, Math.PI * 2);
      brush.fill();
    }
    const grid = Float32Array.from({length: 256 * 256}, random);
    function noise(x, y) {
      const ix = Math.floor(x), iy = Math.floor(y);
      let fx = x - ix, fy = y - iy;
      fx *= fx * (3 - 2 * fx); fy *= fy * (3 - 2 * fy);
      const a = grid[(iy & 255) * 256 + (ix & 255)];
      const b = grid[(iy & 255) * 256 + ((ix + 1) & 255)];
      const c = grid[((iy + 1) & 255) * 256 + (ix & 255)];
      const d = grid[((iy + 1) & 255) * 256 + ((ix + 1) & 255)];
      return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy;
    }
    function clouds(x, y) {
      let value = 0, weight = .5;
      for (let octave = 0; octave < 5; octave++) {
        value += noise(x, y) * weight;
        x = x * 2.03 + 17.1; y = y * 2.03 + 9.2; weight *= .5;
      }
      return value / .96875;
    }
    const bandCentre = y => .48 + .035 * Math.sin(y * 6) + .018 * Math.sin(y * 19);
    const fieldSize = 700, field = brush.createImageData(fieldSize, fieldSize);
    const transmission = new Float32Array(fieldSize * fieldSize);
    // Domain-warped, multiscale clouds produce dust and filaments without geometric arms.
    for (let y = 0; y < fieldSize; y++) {
      if (y % 4 === 0 && performance.now() - sliceStarted >= 6) await yieldToPage();
      const v = y / fieldSize;
      for (let x = 0; x < fieldSize; x++) {
        const u = x / fieldSize, offset = u - bandCentre(v);
        const warp = noise(u * 4 + 8, v * 5 + 13);
        const cloud = clouds(u * 9 + warp * 2, v * 11);
        const detail = clouds(u * 29 + 37, v * 32 + 51);
        const spread = .075 + noise(v * 7, 23) * .055;
        const band = Math.exp(-offset * offset / (2 * spread * spread));
        const ridge = offset + .025 * Math.sin(v * 21) + (cloud - .5) * .18;
        const lane = Math.exp(-ridge * ridge / .00065);
        const dust = Math.max(0, clouds(u * 18 + 71, v * 19 + 39) - .36) * 2.8;
        const through = Math.exp(-lane * (1.3 + detail * 3) - dust * 2.7);
        const mass = Math.pow(Math.max(0, cloud - .22) * 2, 2);
        const light = band * mass * (.5 + detail) * through * 2.6;
        const core = Math.exp(-offset * offset / .012 - (v - .65) ** 2 / .024) * mass * through;
        const pink = Math.max(0, Math.min(1, (v - .28) * 1.5));
        const filament = Math.max(0, detail - .48) ** 2 * 17 * band * through;
        const edge = Math.min(1, Math.min(x, y, fieldSize - 1 - x, fieldSize - 1 - y) / 35);
        const index = y * fieldSize + x, pixel = index * 4;
        field.data[pixel] = 3 + 252 * (1 - Math.exp(-light * (.42 + pink * .92) - core * 1.9 - filament * pink));
        field.data[pixel + 1] = 5 + 250 * (1 - Math.exp(-light * (.4 - pink * .12) - core * .85));
        field.data[pixel + 2] = 12 + 243 * (1 - Math.exp(-light * (1.1 - pink * .3) - core * 1.25));
        field.data[pixel + 3] = 255 * edge * Math.min(1, .2 + band * 1.2);
        transmission[index] = through;
      }
    }
    brush.putImageData(field, 0, 0);
    brush.imageSmoothingQuality = "high";
    brush.drawImage(image, 0, 0, fieldSize, fieldSize, 0, 0, 1400, 1400);
    for (let i = 0; i < 80000; i++) {
      if (i % 256 === 0 && performance.now() - sliceStarted >= 6) await yieldToPage();
      const y = random() * 1400;
      const x = i < 32000 ? random() * 1400 : (bandCentre(y / 1400) + gaussian() * .105) * 1400;
      const px = Math.max(0, Math.min(fieldSize - 1, Math.floor(x / 2)));
      const py = Math.min(fieldSize - 1, Math.floor(y / 2));
      const visibility = i < 6000 ? 1 : .15 + transmission[py * fieldSize + px] * .85;
      const size = .14 + Math.pow(random(), 5) * .95;
      const colorIndex = Math.floor(random() * colors.length), color = colors[colorIndex];
      const alpha = (.22 + random() * .75) * visibility;
      if (i % 8 === 0 && size >= .4 && x > size && x < 1400 - size && y > size && y < 1400 - size) {
        particles.push({x, y, size, color: `rgba(${color},${alpha})`, lightColor: `rgba(${lightColors[colorIndex]},${alpha})`, offsetX: 0, offsetY: 0, vx: 0, vy: 0});
      } else star(x, y, size, color, alpha);
    }
    for (let i = 0; i < 24; i++) {
      const x = 180 + random() * 1040, y = 100 + random() * 1200;
      const size = .8 + random() * 1.1, color = colors[i % colors.length];
      haze(x, y, 5 + size * 4, color, .2);
      const particle = {x, y, size, color: "rgba(244,245,255,.95)", lightColor: `rgba(${lightColors[i % lightColors.length]},.95)`, offsetX: 0, offsetY: 0, vx: 0, vy: 0};
      particles.push(particle);
      const score = size / (1 + Math.hypot(x - 700, y - 700) / 120);
      if (score > travelStarScore) { travelStar = particle; travelStarScore = score; }
    }
    lightTexture = document.createElement("canvas");
    lightTexture.width = image.width; lightTexture.height = image.height;
    const lightBrush = lightTexture.getContext("2d");
    if (!lightBrush) throw new Error("The light galaxy texture could not be created.");
    const daylight = brush.getImageData(0, 0, image.width, image.height);
    for (let y = 0; y < image.height; y++) {
      if (y % 16 === 0 && performance.now() - sliceStarted >= 6) await yieldToPage();
      for (let x = 0; x < image.width; x++) {
        const p = (y * image.width + x) * 4;
        const brightness = Math.max(daylight.data[p], daylight.data[p + 1], daylight.data[p + 2]) / 255;
        const warmth = daylight.data[p] / Math.max(1, daylight.data[p + 2]);
        const violet = Math.min(1, warmth);
        daylight.data[p] = 68 + 61 * violet;
        daylight.data[p + 1] = 110 - 22 * violet;
        daylight.data[p + 2] = 208;
        daylight.data[p + 3] *= Math.min(.38, Math.max(0, brightness - .08) * .7);
      }
    }
    lightBrush.putImageData(daylight, 0, 0);
    texture = image;
    galaxyField = field;
    galaxyTravelTarget.ready = true;
    sweepBand = document.createElement("canvas");
    sweepBand.width = image.width;
    sweepBand.height = Math.round(image.height * .24);
    sweepBrush = sweepBand.getContext("2d");
    if (!sweepBrush) {
      console.warn("The galaxy light sweep is unavailable: its highlight layer could not be created.");
      return;
    }
    sweepMask = sweepBrush.createLinearGradient(0, 0, 0, sweepBand.height);
    for (const [stop, alpha] of [[0, 0], [.25, .4], [.5, 1], [.75, .4], [1, 0]]) {
      sweepMask.addColorStop(stop, `rgba(255,255,255,${alpha})`);
    }
  }
  function drawLightSweep(radius, light) {
    if (motion.matches || !sweepBrush) return;
    const phase = elapsed % 8000 / 8000;
    if (phase >= .8) return;
    const strength = Math.min(1, phase / .08, (.8 - phase) / .08);
    if (strength <= 0) return;
    const top = Math.round(phase / .8 * (texture.height + sweepBand.height) - sweepBand.height);
    sweepBrush.clearRect(0, 0, sweepBand.width, sweepBand.height);
    sweepBrush.globalCompositeOperation = "source-over";
    sweepBrush.drawImage(light ? lightTexture : texture, 0, -top);
    sweepBrush.globalCompositeOperation = "destination-in";
    sweepBrush.fillStyle = sweepMask;
    sweepBrush.fillRect(0, 0, sweepBand.width, sweepBand.height);
    const scale = radius * 2 / texture.height;
    context.save();
    context.globalCompositeOperation = light ? "multiply" : "screen";
    context.globalAlpha = (light ? .14 : .3) * strength;
    context.drawImage(sweepBand, -radius, -radius + top * scale,
      radius * 2, sweepBand.height * scale);
    context.restore();
  }
  function tintConstellations(radius, light) {
    const extent = Math.min(radius, height * .75, width * .52);
    const unit = Math.max(8, Math.min(width * .012, height * .022, 16));
    const size = galaxyField.width;
    return constellations.map(pattern => {
      const position = pattern.position.map(value => value * extent);
      const points = pattern.points.map(([px, py]) => {
        const x = px * unit, y = py * unit, channels = [0, 0, 0];
        const sx = Math.round(size / 2 + (position[0] + x) * size / (radius * 2));
        const sy = Math.round(size / 2 + (position[1] + y) * size / (radius * 2));
        for (let dy = -4; dy <= 4; dy += 4) {
          for (let dx = -4; dx <= 4; dx += 4) {
            const index = (Math.max(0, Math.min(size - 1, sy + dy)) * size +
              Math.max(0, Math.min(size - 1, sx + dx))) * 4;
            for (let c = 0; c < 3; c++) channels[c] += galaxyField.data[index + c] / 9;
          }
        }
        const peak = Math.max(...channels);
        const brightness = light ? Math.min(160, Math.max(110, peak * .8)) :
          Math.min(245, Math.max(210, peak * 1.35));
        const tinted = light ? lightColors[constellations.indexOf(pattern) % lightColors.length].split(",").map(Number) :
          channels.map(value => Math.round(brightness * (.78 * value / Math.max(1, peak) + .22)));
        return {x, y, channels: tinted, color: `rgb(${tinted.join(",")})`};
      });
      const links = pattern.links.map(([from, to]) => ({
        from: points[from], to: points[to],
        color: `rgb(${points[from].channels.map((value, c) =>
          Math.round((value + points[to].channels[c]) / 2)).join(",")})`
      }));
      return {position, points, links};
    });
  }
  function drawConstellation() {
    const cycle = motion.matches ? 0 : elapsed / 3000;
    const pattern = constellationPalette[Math.floor(cycle) % constellationPalette.length];
    const phase = cycle % 1;
    const ramp = Math.min(1, phase / .18, (1 - phase) / .18);
    const glow = motion.matches ? .45 : ramp * ramp * (3 - 2 * ramp);
    context.save();
    context.translate(...pattern.position);
    const opacity = context.globalAlpha * glow;
    context.globalAlpha = opacity * .65;
    context.lineWidth = 1;
    context.shadowBlur = 5 + glow * 5;
    for (const {from, to, color} of pattern.links) {
      context.strokeStyle = context.shadowColor = color;
      context.beginPath();
      context.moveTo(from.x, from.y);
      context.lineTo(to.x, to.y);
      context.stroke();
    }
    context.globalAlpha = opacity;
    context.shadowBlur = 9 + glow * 5;
    for (const {x, y, color} of pattern.points) {
      context.fillStyle = context.shadowColor = color;
      context.beginPath();
      context.arc(x, y, 1.2 + glow * .8, 0, Math.PI * 2);
      context.fill();
    }
    context.restore();
  }
  function moveParticle(particle, x, y, cursor, reach, delta) {
    if (motion.matches) {
      particle.offsetX = particle.offsetY = particle.vx = particle.vy = 0;
      return;
    }
    if (!delta) return;
    const step = Math.min(delta / (1000 / 60), 2), damping = Math.pow(.78, step);
    if (cursor.active) {
      const dx = x + particle.offsetX - cursor.x, dy = y + particle.offsetY - cursor.y;
      const distance = Math.hypot(dx, dy);
      if (distance < reach) {
        const push = (1 - distance / reach) * reach * .025 * step;
        particle.vx += (distance > .001 ? dx / distance : 1) * push;
        particle.vy += (distance > .001 ? dy / distance : 0) * push;
      }
    }
    particle.vx = (particle.vx - particle.offsetX * .035 * step) * damping;
    particle.vy = (particle.vy - particle.offsetY * .035 * step) * damping;
    particle.offsetX += particle.vx * step;
    particle.offsetY += particle.vy * step;
    if (Math.abs(particle.offsetX) + Math.abs(particle.offsetY) + Math.abs(particle.vx) + Math.abs(particle.vy) < .02) {
      particle.offsetX = particle.offsetY = particle.vx = particle.vy = 0;
    }
  }
  function drawParticles(radius, delta, light) {
    const scale = radius * 2 / texture.width, rotation = angle + initialRotation;
    const dx = pointer.x - width * .72, dy = pointer.y - height * .48;
    const cursor = {active: pointer.active,
      x: (dx * Math.cos(rotation) + dy * Math.sin(rotation)) / scale + texture.width / 2,
      y: (-dx * Math.sin(rotation) + dy * Math.cos(rotation)) / scale + texture.height / 2};
    context.save();
    context.translate(-radius, -radius);
    context.scale(scale, scale);
    for (const particle of particles) {
      moveParticle(particle, particle.x, particle.y, cursor, 110 / scale, delta);
      context.fillStyle = light ? particle.lightColor : particle.color;
      context.beginPath();
      context.arc(particle.x + particle.offsetX, particle.y + particle.offsetY, particle.size, 0, Math.PI * 2);
      context.fill();
    }
    context.restore();
  }
  function draw(time, delta = 0) {
    context.clearRect(0, 0, width, height);
    const light = document.documentElement.dataset.theme === "light";
    for (const star of stars) {
      moveParticle(star, star.x * width, star.y * height, pointer, 110, delta);
      context.globalAlpha = .25 + .55 * (.5 + .5 * Math.sin(time * .0007 + star.phase));
      context.fillStyle = light ? `rgb(${lightColors[star.color]})` :
        `rgb(${colors[star.color]})`;
      context.beginPath();
      context.arc(star.x * width + star.offsetX, star.y * height + star.offsetY, star.radius, 0, Math.PI * 2);
      context.fill();
    }
    context.globalAlpha = light ? .9 : 1;
    context.save();
    context.translate(width * .72, height * .48);
    context.rotate(initialRotation);
    context.rotate(angle);
    const radius = Math.max(width * .53, height * .78);
    if (travelStar) {
      const scale = radius * 2 / texture.width, rotation = initialRotation + angle;
      const x = (travelStar.x + travelStar.offsetX - texture.width / 2) * scale;
      const y = (travelStar.y + travelStar.offsetY - texture.height / 2) * scale;
      galaxyTravelTarget.x = .72 + (x * Math.cos(rotation) - y * Math.sin(rotation)) / width;
      galaxyTravelTarget.y = .48 + (x * Math.sin(rotation) + y * Math.cos(rotation)) / height;
    }
    context.drawImage(light ? lightTexture : texture, -radius, -radius, radius * 2, radius * 2);
    drawLightSweep(radius, light);
    drawParticles(radius, delta, light);
    drawConstellation();
    context.restore();
    context.globalAlpha = 1;
  }
  function animate(time) {
    frame = 0;
    if (landing.hidden || document.hidden || galaxyFlight) return;
    if (!last || time - last >= 1000 / 30) {
      const delta = last ? Math.min(time - last, 100) : 0;
      angle += delta * .00004;
      elapsed += delta;
      last = time;
      draw(time, delta);
    }
    frame = requestAnimationFrame(animate);
  }
  function sync() {
    cancelAnimationFrame(frame);
    frame = 0; last = 0;
    pointer.active = false;
    if (document.documentElement.dataset.theme === "light") {
      galaxyTravelTarget.ready = false;
      return;
    }
    if (failed || document.hidden) return;
    if (!texture) {
      if (!preparing) {
        preparing = makeTexture().then(sync).catch(err => {
          failed = true;
          canvas.hidden = true;
          console.warn("The galaxy background could not be generated.", err);
        });
      }
      return;
    }
    if (landing.hidden) return;
    const bounds = landing.getBoundingClientRect(), ratio = Math.min(devicePixelRatio, 1.5);
    width = bounds.width; height = bounds.height;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    constellationPalette = tintConstellations(Math.max(width * .53, height * .78),
      document.documentElement.dataset.theme === "light");
    draw(0);
    canvas.classList.add("is-ready");
    if (!motion.matches && !galaxyFlight) frame = requestAnimationFrame(animate);
  }
  new ResizeObserver(sync).observe(landing);
  landing.addEventListener("pointermove", event => {
    if (event.pointerType === "touch" || motion.matches) return;
    const bounds = landing.getBoundingClientRect();
    pointer.x = event.clientX - bounds.left; pointer.y = event.clientY - bounds.top;
    pointer.active = true;
  }, {passive: true});
  landing.addEventListener("pointerleave", () => {pointer.active = false;}, {passive: true});
  window.addEventListener("blur", () => {pointer.active = false;});
  motion.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  window.addEventListener("wiki:theme", sync);
  return sync;
}
const syncLandingGalaxy = initializeLandingGalaxy();

async function initialize() {
  if (teamCanvas !== null) {
    try {
      const response = await fetch("/team-hub/api/me");
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Choose Team workspace again to sign in.");
      teamCsrf = result.csrf;
      $("reviewer-name").value = result.user.name;
      $("reviewer-name").readOnly = true;
      for (const link of document.querySelectorAll("a[data-view]")) link.href = workspaceUrl(link.getAttribute("href"));
      $("chat-history-location").textContent = "Private chats saved on the team host";
      $("chat-connection-note").firstChild.textContent = "The owner manages this team's Copilot service. ";
      $("chat-connection-note").querySelector("button").textContent = "Team details";
      $("ingest-gate").querySelector("button").firstChild.textContent = "Open team details ";
    } catch (err) { show("graph"); error(err); return; }
  }
  showLocation();
  await poll();
  if (teamCanvas === null && state?.connection.state === "disconnected") {
    try { await api("/api/connect", {method: "POST"}); await poll(); } catch (err) { error(err); }
  }
}
updateButton();
initialize();
setInterval(poll, 2000);
