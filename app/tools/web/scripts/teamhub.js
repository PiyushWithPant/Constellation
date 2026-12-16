"use strict";
const $ = id => document.getElementById(id);
window.addEventListener("wiki:theme-error", event => fail(new Error(event.detail)));
const embedded = location.pathname.startsWith("/team-hub/");
const localPath = path => (embedded ? "/team-hub" : "") + path;
document.body.classList.toggle("embedded", embedded);
let me = null, csrf = "", hubInfo = null, detail = null, wiki = null, pages = [];
let teamId = "", tab = "overview", tool = "ask", registering = false, pending = false;
let generation = 0, refreshing = false, pollTimer = null, editingTask = null, chatId = "";
let memberSignature = "", jobSignature = "", chatSignature = "", graphSignature = "", catalogSignature = "";
const terminal = new Set(["completed", "partial", "duplicate", "blocked", "failed", "awaiting_merge", "discarded"]);
const capabilities = {ask: "Ask Copilot", ingest: "Ingest", update: "Update & merge", health: "Health check", tasks: "Manage tasks", review: "Review & edit pages"};
const titles = {overview: "Team overview", graph: "Knowledge graph", library: "Knowledge library", people: "People", projects: "Projects", tasks: "Task board", copilot: "Copilot", manage: "Permissions & access"};

function el(tag, value, cls) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (cls) element.className = cls;
  return element;
}
function fail(error) {
  $("error").textContent = error.message || String(error);
  $("error").hidden = false;
}
async function api(path, options = {}) {
  const response = await fetch(localPath(path), {...options, headers: {"X-Team-CSRF": csrf, ...options.headers}});
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}
function post(path, data = {}, headers = {}) {
  return api(path, {method: "POST", headers: {"Content-Type": "application/json", ...headers}, body: JSON.stringify(data)});
}
function teamPath(suffix = "") { return `/api/teams/${teamId}${suffix}`; }
function wikiPath(path) { return teamPath("/wiki" + path); }
function can(capability) { return !!detail?.team.capabilities.includes(capability); }
function owner() { return !!detail?.team.is_owner; }
function initials(name) { return name.split(/\s+/).slice(0, 2).map(part => [...part][0]).join("").toUpperCase(); }
function timestamp(seconds) { return new Date(seconds * 1000).toLocaleString(); }
function memberName(id) { return detail?.members.find(member => member.id === id)?.name || "Unassigned"; }
function empty(container, message) { container.replaceChildren(el("p", message, "empty")); }
function setHash() {
  const hash = teamId ? `#team/${teamId}/${tab}` : "#teams";
  if (location.hash !== hash) history[embedded ? "replaceState" : "pushState"](null, "", hash);
  notifyWorkspace();
}
function notifyWorkspace(leaveTeam = false) {
  if (embedded) parent.postMessage({type: "wiki:team-workspace", name: detail?.team.name || "",
    hash: location.hash || "#teams", leaveTeam}, location.origin);
}
function stopTeam() {
  generation++;
  clearTimeout(pollTimer);
  detail = null; wiki = null; pages = []; teamId = ""; chatId = "";
  memberSignature = ""; jobSignature = ""; chatSignature = ""; graphSignature = ""; catalogSignature = "";
  $("team-graph").removeAttribute("src");
  $("chat-messages").replaceChildren();
  $("question").value = "";
  $("reader").replaceChildren();
  $("proposal-content").replaceChildren();
  $("invite-code").textContent = "";
  $("invite-result").hidden = true;
  $("team-ai-approved").checked = false;
  for (const id of ["ingest-file", "update-file"]) $(id).value = "";
  for (const id of ["ingest-approved", "update-approved", "health-approved"]) $(id).checked = false;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
}
async function lobby({keepHash = false, leaveTeam = false} = {}) {
  stopTeam();
  const current = generation;
  const result = await api("/api/me");
  if (current !== generation) return;
  me = result.user; csrf = result.csrf;
  $("auth").hidden = true; $("lobby").hidden = false; $("team-workspace").hidden = true;
  $("account-name").textContent = me.name; $("logout").hidden = false;
  $("open-create").disabled = !me.is_host_owner;
  $("open-create").title = me.is_host_owner ? "Create a separate team workspace" :
    "The host owner creates workspaces. Join your team with an invitation code.";
  $("hosting-note").textContent = hubInfo?.remote_ready
    ? `Team host: ${hubInfo.public_url}. Invite teammates to this same address.`
    : "Local host preview. To let other computers join, run this Team Hub on an approved reachable host with HTTPS. A code alone does not connect separate installations.";
  const container = $("team-list"); container.replaceChildren();
  for (const team of result.teams) {
    const card = el("button", undefined, "glass team-card");
    card.append(el("span", initials(team.name), "team-monogram"), el("h2", team.name),
      el("p", team.description || "A shared place for your team's knowledge.", "muted"),
      el("span", team.owner === me.id ? "OWNER WORKSPACE" : "TEAM WORKSPACE", "tag"));
    card.addEventListener("click", () => enterTeam(team.id).catch(fail));
    container.append(card);
  }
  if (!result.teams.length) empty(container, "Your team's story starts here. Create a team, or join with your owner's invitation code.");
  if (!keepHash) { history.replaceState(null, "", "#teams"); }
  if (!keepHash || !/^#team\/[a-f0-9]{32}\//.test(location.hash)) notifyWorkspace(leaveTeam);
}
async function enterTeam(id, requestedTab = "overview") {
  stopTeam(); teamId = id;
  const current = generation;
  const result = await api(teamPath());
  if (current !== generation) return;
  detail = result;
  $("auth").hidden = true; $("lobby").hidden = true; $("team-workspace").hidden = false;
  $("team-name").textContent = detail.team.name;
  $("team-monogram").textContent = initials(detail.team.name);
  $("team-description").textContent = detail.team.description || "A common place to understand the people, projects and decisions behind your team's work.";
  $("stage-eyebrow").textContent = detail.team.name.toUpperCase() + " / TEAM WORKSPACE";
  $("invite-result").hidden = true;
  $("team-ai-approved").checked = !!detail.team.ai_enabled;
  $("share-address").textContent = hubInfo?.remote_ready
    ? `Share ${hubInfo.public_url} with your invitation code.`
    : "This host currently accepts only this computer. See the README's Team Hub HTTPS hosting instructions before sharing with teammates.";
  renderDetail();
  selectTab(requestedTab in titles ? requestedTab : "overview");
  await refresh();
}
function selectTab(value) {
  if (!detail) return;
  if (embedded && ["graph", "library", "copilot"].includes(value)) {
    parent.postMessage({type: "wiki:team-knowledge", team: teamId,
      view: {graph: "graph", library: "pages", copilot: "search"}[value]}, location.origin);
    return;
  }
  tab = value in titles ? value : "overview";
  for (const panel of document.querySelectorAll(".tab")) panel.hidden = panel.id !== "tab-" + tab;
  for (const button of document.querySelectorAll("#team-nav [data-tab]")) {
    button.classList.toggle("active", button.dataset.tab === tab);
    if (button.dataset.tab === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  $("stage-title").textContent = titles[tab];
  $("connection").hidden = tab !== "manage";
  $("stage-title").focus({preventScroll: true});
  if (tab === "graph") loadGraph();
  setHash();
}
function selectTool(value) {
  tool = value in capabilities && value !== "tasks" ? value : "ask";
  for (const section of document.querySelectorAll(".tool")) section.hidden = section.id !== "tool-" + tool;
  for (const button of document.querySelectorAll("[data-tool]")) button.classList.toggle("active", button.dataset.tool === tool);
}
async function refresh() {
  if (!teamId) return;
  if (refreshing) { clearTimeout(pollTimer); pollTimer = setTimeout(refresh, 1000); return; }
  refreshing = true;
  const current = generation, prefix = teamPath();
  try {
    let fresh;
    try { fresh = await api(prefix); }
    catch (error) {
      if (current === generation && error.status === 403) { await lobby({leaveTeam: true}); fail(error); return; }
      throw error;
    }
    if (current !== generation) return;
    detail = fresh; renderDetail();
    const [status, catalog] = await Promise.all([api(prefix + "/wiki/api/status"), api(prefix + "/wiki/api/pages")]);
    if (current !== generation) return;
    wiki = status; pages = catalog.pages;
    renderWiki(); updateControls();
    if (chatId) await loadChat(current);
    $("workspace-status").textContent = "Shared workspace refreshed " + new Date().toLocaleTimeString() + ".";
  } catch (error) {
    if (current !== generation) return;
    wiki = null; updateControls();
    $("workspace-status").textContent = error.message + " Retrying; new Copilot operations are disabled.";
  } finally {
    refreshing = false;
    if (teamId) { clearTimeout(pollTimer); pollTimer = setTimeout(refresh, 5000); }
  }
}
function renderDetail() {
  const teamOwner = detail.members.find(member => member.is_owner);
  $("team-owner").textContent = teamOwner?.name || "Owner unavailable";
  $("permission-owner").textContent = "Owner: " + (teamOwner?.name || "unavailable");
  $("nav-people-count").textContent = detail.members.length;
  $("nav-task-count").textContent = detail.tasks.length;
  $("my-access").textContent = owner() ? "TEAM OWNER" : detail.team.capabilities.length ? "CONTRIBUTOR" : "READ ONLY";
  $("new-task").hidden = !can("tasks");
  $("create-invite").disabled = !owner() || pending;
  for (const id of ["save-ai", "connect-ai", "login-ai", "team-ai-approved"]) $(id).disabled = !owner() || pending;
  renderMembers();
  const assignee = $("task-assignee-filter"), selected = assignee.value;
  assignee.replaceChildren(new Option("All members", ""), ...detail.members.map(member => new Option(member.name, member.id)));
  assignee.value = selected;
  const activity = $("activity"); activity.replaceChildren();
  for (const entry of detail.activity.slice(0, 6)) {
    const row = el("div", undefined, "activity-item");
    row.append(el("strong", entry.name), document.createTextNode(" " + entry.action),
      el("small", timestamp(entry.at)));
    activity.append(row);
  }
  if (!detail.activity.length) empty(activity, "Team contributions will appear here.");
  renderPermissions(); renderTasks(); renderStats();
}
function renderMembers() {
  const search = $("member-search").value.trim().toLowerCase();
  const entries = detail.members.filter(member => `${member.name} ${member.username || ""} ${member.role}`.toLowerCase().includes(search))
    .sort((a, b) => Number(b.is_owner) - Number(a.is_owner) || a.name.localeCompare(b.name));
  $("member-count").textContent = `${entries.length} of ${detail.members.length} members`;
  const members = $("member-cards"); members.replaceChildren();
  for (const member of entries) {
    const card = el("article", undefined, "person-card");
    card.dataset.access = member.is_owner ? "owner" : member.capabilities.length ? "contributor" : "reader";
    card.append(el("span", initials(member.name), "team-monogram"), el("h3", member.name),
      el("p", member.username ? `${member.username}${member.account_host ? " @ " + member.account_host : ""}` : "Account ID unavailable", "muted"),
      el("p", member.role || (member.is_owner ? "Team owner" : "Work role not added yet")),
      el("span", member.is_owner ? "OWNER" : member.capabilities.length ? "CONTRIBUTOR" : "READER", "tag"));
    const tasks = detail.tasks.filter(task => task.assignee === member.id && task.status !== "done");
    card.append(el("p", tasks.length + " open assigned task" + (tasks.length === 1 ? "" : "s"), "member-workload"));
    const access = el("div", undefined, "member-capabilities");
    access.append(el("span", "Read knowledge", "capability-chip"));
    for (const capability of member.capabilities) access.append(el("span", capabilities[capability], "capability-chip"));
    card.append(access);
    members.append(card);
  }
  if (!entries.length) empty(members, "No members match this search.");
}
function renderStats() {
  if (!detail) return;
  const projects = pages.filter(page => page.type === "Project").length;
  $("nav-project-count").textContent = projects;
  const done = detail.tasks.filter(task => task.status === "done").length;
  const percent = detail.tasks.length ? Math.round(done / detail.tasks.length * 100) : 0;
  $("delivery-percent").textContent = percent + "%";
  document.querySelector(".delivery-ring").style.setProperty("--completion", percent + "%");
  const values = [[detail.members.length, "Team members"], [projects, "Documented projects"],
    [detail.tasks.filter(task => task.status !== "done").length, "Open tasks"], [done, "Completed tasks"]];
  $("stats").replaceChildren(...values.map(([value, label]) => {
    const stat = el("div", undefined, "stat"); stat.append(el("strong", value), el("span", label)); return stat;
  }));
  const upcoming = $("upcoming-tasks"); upcoming.replaceChildren();
  for (const task of detail.tasks.filter(task => task.status !== "done")
    .sort((a, b) => (a.due || "9999").localeCompare(b.due || "9999")).slice(0, 5)) {
    const row = el("button", undefined, "upcoming-task");
    row.append(el("span", task.status === "doing" ? "In progress" : "To do", "tag"),
      el("strong", task.title), el("small", memberName(task.assignee) + (task.due ? " / " + task.due : " / No due date")));
    row.addEventListener("click", () => { selectTab("tasks"); if (can("tasks")) openTask(task); });
    upcoming.append(row);
  }
  if (!upcoming.childElementCount) empty(upcoming, "Nothing outstanding. Your team is all caught up.");
}
function renderPermissions() {
  const signature = JSON.stringify([detail.members, owner()]);
  if (signature === memberSignature) return;
  memberSignature = signature;
  const container = $("permission-list");
  const opened = new Set([...container.querySelectorAll("details[open]")].map(item => item.dataset.member));
  container.replaceChildren();
  for (const member of detail.members) {
    const section = el("details", undefined, "permission-row"), heading = el("summary", undefined, "permission-head");
    section.dataset.member = member.id;
    section.dataset.search = `${member.name} ${member.username || ""} ${member.role}`.toLowerCase();
    section.open = opened.has(member.id);
    const identity = el("span", undefined, "permission-identity");
    identity.append(el("strong", member.name), el("small", member.username || "Account ID unavailable"),
      el("small", member.role || (member.is_owner ? "Team owner" : "No work role set")));
    heading.append(el("span", initials(member.name), "team-monogram"), identity,
      el("span", member.is_owner ? "OWNER / FULL CONTROL" : member.capabilities.length + " capabilities", "tag"));
    section.append(heading);
    const form = el("form");
    if (member.is_owner) {
      form.append(el("p", "Creates invitations, manages access and controls the team Copilot service.", "fine"));
    } else {
      const label = el("label", "Work role / responsibilities");
      const role = el("input"); role.type = "text"; role.maxLength = 120; role.value = member.role; role.disabled = !owner();
      label.append(role); form.append(label);
      const checks = el("div", undefined, "permission-checks");
      const inputs = new Map();
      for (const [permission, title] of Object.entries(capabilities)) {
        const check = el("label", undefined, "check"), input = el("input"); input.type = "checkbox";
        input.checked = member.capabilities.includes(permission); input.disabled = !owner();
        inputs.set(permission, input); check.append(input, document.createTextNode(title)); checks.append(check);
      }
      form.append(checks);
      if (owner()) {
        const actions = el("div", undefined, "row"), save = el("button", "Save permissions", "secondary"),
          remove = el("button", "Remove member", "quiet");
        remove.type = "button";
        remove.addEventListener("click", () => {
          if (confirm(`Remove ${member.name}'s team access and revoke outstanding invitation codes? Contributions are preserved.`)) {
            run(async () => {
              await post(teamPath("/members"), {id: member.id, remove: true});
              $("invite-result").hidden = true; $("invite-code").textContent = "";
            }).catch(fail);
          }
        });
        actions.append(save, remove); form.append(actions);
        form.addEventListener("submit", event => {
          event.preventDefault();
          run(() => post(teamPath("/members"), {id: member.id, role: role.value,
            capabilities: [...inputs].filter(([, input]) => input.checked).map(([key]) => key)})).catch(fail);
        });
      }
    }
    section.append(form); container.append(section);
  }
  filterPermissions();
}
function filterPermissions() {
  const search = $("permission-search").value.trim().toLowerCase();
  for (const item of $("permission-list").children) item.hidden = !item.dataset.search.includes(search);
  const count = [...$("permission-list").children].filter(item => !item.hidden).length;
  $("permission-count").textContent = `${count} of ${detail?.members.length || 0} members`;
}
function renderTasks() {
  const search = $("task-search").value.trim().toLowerCase(), project = $("task-project-filter").value,
    assignee = $("task-assignee-filter").value;
  const matching = detail.tasks.filter(task => (!project || task.project === project) &&
    (!assignee || task.assignee === assignee) && `${task.title} ${task.description}`.toLowerCase().includes(search));
  $("task-count").textContent = `${matching.length} of ${detail.tasks.length} tasks`;
  const board = $("task-board"); board.replaceChildren();
  for (const [status, title] of [["todo", "To do"], ["doing", "In progress"], ["done", "Done"]]) {
    const column = el("section", undefined, "task-column"), tasks = matching.filter(task => task.status === status);
    column.append(el("h3", title + " / " + tasks.length));
    for (const task of tasks) {
      const card = el(can("tasks") ? "button" : "article", undefined, "task-card");
      card.append(el("h4", task.title), el("p", memberName(task.assignee)));
      const project = pages.find(page => page.path === task.project);
      if (project) card.append(el("p", project.title));
      if (task.due) {
        const today = new Date();
        const localDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
        card.append(el("p", "Due " + task.due, status !== "done" && task.due < localDate ? "overdue" : ""));
      }
      if (task.description) card.append(el("p", task.description.slice(0, 180)));
      if (can("tasks")) card.addEventListener("click", () => openTask(task));
      column.append(card);
    }
    if (!tasks.length) column.append(el("p", "Room for what's next.", "fine"));
    board.append(column);
  }
}
function renderWiki() {
  renderStats(); renderTasks(); renderCatalog();
  if (tab === "copilot" && tool === "update") loadSources().catch(fail);
  const selectedChat = chatId;
  $("chat-history").replaceChildren(new Option("New conversation", ""),
    ...wiki.chats.map(chat => new Option(chat.title, chat.id)));
  $("chat-history").value = selectedChat;
  renderJobs();
  const connection = wiki.connection;
  $("connection").textContent = "Copilot " + (connection.state === "ready" ? "connected" : connection.state.replaceAll("_", " "));
  $("connection").classList.toggle("accent", connection.state === "ready");
  const login = $("ai-login"); login.replaceChildren();
  login.hidden = !owner() || !connection.message;
  if (owner()) {
    login.append(el("span", connection.message || ""));
    if (connection.code) login.append(el("code", connection.code));
    if (connection.url) {
      const url = new URL(connection.url);
      if (url.protocol === "https:" && url.hostname === "vwg.ghe.com") {
        const link = el("a", "Open approved work sign-in"); link.href = url.href; link.target = "_blank"; link.rel = "noopener noreferrer"; login.append(link);
      }
    }
  }
  $("cancel-ai").hidden = !owner() || connection.state !== "signing_in";
  loadGraph();
}
function renderCatalog() {
  const signature = JSON.stringify(pages);
  if (signature !== catalogSignature) {
    catalogSignature = signature;
    const selected = $("library-type").value;
    $("library-type").replaceChildren(new Option("All categories", ""),
      ...[...new Set(pages.map(page => page.type))].sort().map(type => new Option(type, type)));
    $("library-type").value = selected;
  }
  const projectFilter = $("task-project-filter"), selectedProject = projectFilter.value;
  projectFilter.replaceChildren(new Option("All projects", ""), ...pages.filter(page => page.type === "Project")
    .map(page => new Option(page.title, page.path)));
  projectFilter.value = selectedProject;
  const search = $("library-search").value.toLowerCase(), type = $("library-type").value;
  topicCards($("library-list"), pages.filter(page => (!type || page.type === type) &&
    `${page.title} ${page.description}`.toLowerCase().includes(search)), "No matching topics. Ingest a source to build your team's knowledge.");
  topicCards($("people-pages"), pages.filter(page => page.type === "Person"),
    "No documented people yet. Ingest approved team information to create cited person pages.");
  const projectSearch = $("project-search").value.trim().toLowerCase();
  topicCards($("project-pages"), pages.filter(page => page.type === "Project" &&
    `${page.title} ${page.description}`.toLowerCase().includes(projectSearch)), "No documented projects match this search.");
}
function topicCards(container, entries, message) {
  container.replaceChildren();
  if (!entries.length) { empty(container, message); return; }
  for (const page of entries) {
    const card = el(page.type === "Project" ? "article" : "button", undefined, "topic-card");
    card.append(el("span", page.type, "tag accent"), el("span", page.status || "draft", "tag"),
      el("h3", page.title), el("p", page.description || "Open the page to read its documented context."));
    if (page.type === "Project") {
      card.classList.add("project-card");
      const tasks = detail.tasks.filter(task => task.project === page.path), done = tasks.filter(task => task.status === "done").length;
      const progress = el("progress"); progress.max = tasks.length || 1; progress.value = done;
      progress.setAttribute("aria-label", `${page.title}: ${done} of ${tasks.length} tasks completed`);
      card.append(el("p", `${done} / ${tasks.length} tasks completed`, "task-count"), progress);
      const assignees = [...new Set(tasks.filter(task => task.assignee).map(task => memberName(task.assignee)))];
      card.append(el("p", assignees.length ? assignees.join(" / ") : "No tasks assigned yet", "project-contributors"));
      const actions = el("div", undefined, "row"), read = el("button", "Read project", "secondary"),
        board = el("button", "View tasks", "quiet");
      read.addEventListener("click", () => openTopic(page.path).catch(fail));
      board.addEventListener("click", () => {
        $("task-search").value = ""; $("task-assignee-filter").value = "";
        $("task-project-filter").value = page.path; selectTab("tasks"); renderTasks();
      });
      actions.append(read, board); card.append(actions);
    } else {
      card.addEventListener("click", () => openTopic(page.path).catch(fail));
    }
    container.append(card);
  }
}
function markdown(body, dir = "wiki") {
  const wrapper = el("div", undefined, "prose");
  wrapper.innerHTML = WikiMarkdown.render(body, {dir, library: true, hasPage: path => pages.some(page => page.path === path)});
  for (const link of wrapper.querySelectorAll("a[href]")) {
    if (link.dataset.page) {
      link.addEventListener("click", event => { event.preventDefault(); openTopic(link.dataset.page).catch(fail); });
    } else if (/^\/(?:wiki\/|evidence\/|raw\/archive\/)/.test(link.getAttribute("href"))) {
      link.href = localPath(wikiPath(link.getAttribute("href")));
    }
  }
  return wrapper;
}
async function openTopic(path) {
  const current = generation, result = await api(wikiPath("/api/page?path=" + encodeURIComponent(path)));
  if (current !== generation) return;
  const page = pages.find(page => page.path === path);
  const reader = $("reader"); reader.replaceChildren(el("span", (page?.type || "Wiki") + " / " + (page?.status || "draft"), "tag accent"),
    el("h1", page?.title || path), el("p", result.page.description, "muted"), markdown(result.page.body, result.page.dir));
  const sources = el("section", undefined, "sources"); sources.append(el("h2", "Original sources"));
  for (const source of result.page.sources) {
    if (!source.path) { sources.append(el("p", source.title || source.id)); continue; }
    const link = el("a", `${source.id} / ${source.title || source.path}`);
    link.href = localPath(wikiPath("/" + source.path.split("/").map(encodeURIComponent).join("/"))); link.target = "_blank"; link.rel = "noopener noreferrer"; sources.append(link);
  }
  reader.append(sources);
  if (!$("reader-dialog").open) $("reader-dialog").showModal();
  $("reader-dialog").scrollTop = 0;
}
function loadGraph() {
  if (tab !== "graph" || !wiki) return;
  const signature = JSON.stringify(wiki.jobs.map(job => [job.id, job.status]));
  if (!$("team-graph").getAttribute("src") || (signature !== graphSignature && !wiki.busy)) {
    graphSignature = signature;
    $("team-graph").src = localPath(wikiPath("/build/graph/graph.html")) + "?revision=" + Date.now();
  }
}
function updateControls() {
  const ready = !!wiki && wiki.connection.state === "ready" && !!detail?.team.ai_enabled;
  const blocked = pending || !ready || wiki?.busy;
  $("ai-notice").textContent = !detail?.team.ai_enabled
    ? "The owner must enable the approved host-managed Copilot service in Permissions & access. Your personal wiki and connection are separate."
    : !ready ? "Copilot is not connected. Ask the owner to check the host connection in Permissions & access."
      : wiki.busy ? "Copilot is working for the team. You can keep reading while you wait."
        : "Shared knowledge, separate conversations. Only permitted members can run these actions. Public/non-sensitive content only.";
  for (const kind of ["ask", "ingest", "update", "health"]) {
    $(kind + "-submit").disabled = blocked || !can(kind);
    const button = document.querySelector(`[data-tool="${kind}"]`);
    button.title = can(kind) ? capabilities[kind] : "Read-only: ask your owner for this permission.";
  }
  $("connection").textContent = wiki ? $("connection").textContent : "Copilot unavailable";
  for (const id of ["connect-ai", "login-ai"]) $(id).disabled = pending || !owner() || !detail?.team.ai_enabled || !!wiki?.busy;
  $("all-teams").disabled = pending; $("logout").disabled = pending;
}
function renderJobs() {
  const signature = JSON.stringify([wiki.jobs, can("update")]);
  if (signature === jobSignature) return;
  jobSignature = signature;
  const container = $("wiki-jobs"), opened = new Set([...container.querySelectorAll("details[open]")].map(node => node.dataset.job));
  container.replaceChildren();
  if (!wiki.jobs.length) { empty(container, "Contributions, proposals and health reports will appear here."); return; }
  for (const job of wiki.jobs) {
    const card = el("article", undefined, "job");
    card.append(el("h3", job.filename), el("span", job.operation + " / " + WikiJobStatus.label(job.status), "tag"),
      el("p", new Date(job.created_at).toLocaleString(), "fine"));
    const explanation = WikiJobStatus.description(job);
    if (explanation) card.append(el("p", explanation, "fine"));
    if (job.error) card.append(el("p", job.error, "failed"));
    if (job.usage) {
      const cost = job.usage.credits == null ? "AI credits: not reported by GitHub" :
        `${new Intl.NumberFormat(undefined, {maximumFractionDigits: 9}).format(job.usage.credits)} AI credits${job.usage.credits_status === "partial" ? " reported (cost incomplete)" : ""}`;
      card.append(el("p", cost, "fine"));
    }
    if (job.events.length && !explanation) card.append(el("p", job.events.at(-1).message.slice(0, 350)));
    const details = el("details"); details.dataset.job = job.id; details.open = opened.has(job.id);
    details.append(el("summary", "Report & activity"), el("pre", job.report || "Waiting for the report."),
      el("pre", job.events.map(entry => entry.at + " " + entry.message).join("\n")));
    if (job.checks) details.append(el("pre", JSON.stringify(job.checks, null, 2)));
    if (job.consulted) details.append(el("pre", "Consulted:\n" + job.consulted.join("\n") + "\nUnread:\n" + (job.unread || []).join("\n")));
    for (const path of job.pages.filter(path => path.startsWith("wiki/"))) {
      const link = el("button", path.replace("wiki/", ""), "quiet");
      link.addEventListener("click", () => openTopic(path).catch(fail)); details.append(link);
    }
    card.append(details);
    if (job.status === "awaiting_merge" && can("update")) {
      const review = el("button", "Review proposal", "secondary");
      review.addEventListener("click", () => reviewProposal(job.id).catch(fail)); card.append(review);
    }
    container.append(card);
  }
}
async function reviewProposal(id) {
  const current = generation, prefix = wikiPath("/api/jobs/" + id);
  const result = await api(prefix + "/proposal");
  if (current !== generation) return;
  const container = $("proposal-content"); container.replaceChildren();
  for (const change of result.changes) container.append(el("h3", change.path), el("pre", change.diff, "diff"));
  const label = el("label", undefined, "check"), consent = el("input"); consent.type = "checkbox";
  label.append(consent, document.createTextNode("I reviewed these changes and approve merging them as unreviewed drafts. Public/non-sensitive scope is approved."));
  const merge = el("button", "Merge proposal as drafts", "primary"), discard = el("button", "Discard proposal", "quiet"), actions = el("div", undefined, "row");
  merge.disabled = true;
  consent.addEventListener("change", () => { merge.disabled = !consent.checked || pending; });
  merge.addEventListener("click", () => run(async () => {
    await post(prefix + "/merge", {}, {"X-Source-Approved": "public-non-sensitive", "X-Merge-Approved": "merge-drafts"});
    $("proposal-dialog").close();
  }).catch(fail));
  discard.addEventListener("click", () => run(async () => {
    await post(prefix + "/discard", {}, {"X-Source-Approved": "public-non-sensitive"});
    $("proposal-dialog").close();
  }).catch(fail));
  actions.append(merge, discard); container.append(label, actions); $("proposal-dialog").showModal();
}
async function loadSources(selected = $("update-source").value) {
  const current = generation, result = await api(wikiPath("/api/sources"));
  if (current !== generation) return;
  $("update-source").replaceChildren(new Option("Select a current Public source", ""),
    ...result.sources.map(source => new Option(`${source.id} / ${source.name}`, source.id)));
  $("update-source").value = selected;
}
async function loadChat(current = generation) {
  const selected = chatId;
  const result = await api(wikiPath("/api/chats/" + selected));
  if (current !== generation || selected !== chatId) return;
  const signature = JSON.stringify(result.chat);
  if (signature === chatSignature) return;
  chatSignature = signature;
  const messages = $("chat-messages"); messages.replaceChildren();
  for (const message of result.chat.messages) {
    const card = el("article", undefined, "chat-message " + message.role);
    card.append(el("small", message.role === "user" ? me.name.toUpperCase() : "COPILOT"));
    if (message.role === "user") card.append(el("p", message.content));
    else {
      card.append(markdown(message.content));
      if (message.activity) card.append(el("p", message.activity, "fine"));
      if (message.error) card.append(el("p", message.error, "notice"));
      if (message.sources?.length) {
        const consulted = el("details"); consulted.append(el("summary", "Sources consulted"));
        for (const path of message.sources) {
          const link = el("a", path); link.href = localPath(wikiPath("/" + path.split("/").map(encodeURIComponent).join("/")));
          link.target = "_blank"; link.rel = "noopener noreferrer";
          const row = el("p"); row.append(link); consulted.append(row);
        }
        card.append(consulted);
      }
    }
    messages.append(card);
  }
}
async function run(action) {
  if (pending) return;
  pending = true; $("error").hidden = true; updateControls();
  const current = generation;
  try { await action(); }
  finally {
    pending = false;
    if (current === generation && teamId) { await refresh(); updateControls(); }
  }
}
function openTask(task = null) {
  editingTask = task;
  $("task-form").reset();
  $("task-dialog-title").textContent = task ? "Edit team task" : "New team task";
  $("task-project").replaceChildren(new Option("No project assigned", ""),
    ...pages.filter(page => page.type === "Project").map(page => new Option(page.title, page.path)));
  $("task-assignee").replaceChildren(new Option("Unassigned", ""), ...detail.members.map(member => new Option(member.name, member.id)));
  if (task) for (const key of ["title", "description", "project", "assignee", "due", "status"]) $("task-form").elements.namedItem(key).value = task[key] || "";
  $("task-dialog").showModal();
}

function authMode(value) {
  registering = value;
  $("name-field").hidden = !registering; $("display-name").required = registering;
  $("password-help").hidden = !registering; $("password").minLength = registering ? 12 : 1;
  $("password").autocomplete = registering ? "new-password" : "current-password";
  $("auth-title").textContent = registering ? "A place for you, too." : "Make yourself at home.";
  $("auth-description").textContent = registering ? "Create your own account on this team host." : "Sign in to your account on this Team Hub host.";
  $("auth-submit").textContent = registering ? "Create account →" : "Sign in →";
  $("auth-switch").textContent = registering ? "Already a member? Sign in" : "New here? Create an account";
}
$("auth-switch").addEventListener("click", () => authMode(!registering));
$("auth-form").addEventListener("submit", async event => {
  event.preventDefault(); $("auth-submit").disabled = true; $("error").hidden = true;
  try {
    const result = await post("/api/auth/" + (registering ? "register" : "login"),
      {username: $("username").value, password: $("password").value, name: $("display-name").value});
    me = result.user; csrf = result.csrf; $("password").value = ""; await lobby();
  } catch (error) { fail(error); }
  finally { $("auth-submit").disabled = false; }
});
$("logout").addEventListener("click", async () => {
  try {
    await post("/api/auth/logout"); stopTeam(); me = null; csrf = "";
    authMode(false); $("auth-form").reset();
    $("lobby").hidden = true; $("team-workspace").hidden = true; $("auth").hidden = false;
    $("logout").hidden = true; $("account-name").textContent = ""; history.replaceState(null, "", "/");
  } catch (error) { fail(error); }
});
$("all-teams").addEventListener("click", () => lobby({leaveTeam: true}).catch(fail));
$("open-create").addEventListener("click", () => $("create-dialog").showModal());
$("open-join").addEventListener("click", () => $("join-dialog").showModal());
for (const [kind, suffix] of [["create", ""], ["join", "/join"]]) {
  $(kind + "-form").addEventListener("submit", async event => {
    event.preventDefault();
    const button = event.target.querySelector("button.primary"); button.disabled = true;
    try {
      const result = await post("/api/teams" + suffix, Object.fromEntries(new FormData(event.target)));
      $(kind + "-dialog").close(); event.target.reset(); await enterTeam(result.team.id);
    } catch (error) { fail(error); }
    finally { button.disabled = false; }
  });
}
document.addEventListener("click", event => {
  const button = event.target.closest("[data-tab], [data-tool], [data-close]");
  if (!button) return;
  if (button.hasAttribute("data-close")) { button.closest("dialog").close(); return; }
  if (button.dataset.tab) selectTab(button.dataset.tab);
  if (button.dataset.tool) {
    selectTool(button.dataset.tool);
    if (tool === "update") loadSources().catch(fail);
  }
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    const dialogs = [...document.querySelectorAll("dialog[open]")];
    if (dialogs.length) { dialogs.at(-1).close(); event.preventDefault(); }
    else if (embedded) parent.postMessage({type: "wiki:team-details-close"}, location.origin);
  }
});
$("library-search").addEventListener("input", renderCatalog);
$("library-type").addEventListener("change", renderCatalog);
$("member-search").addEventListener("input", () => { if (detail) renderMembers(); });
$("permission-search").addEventListener("input", filterPermissions);
$("project-search").addEventListener("input", () => { if (detail) renderCatalog(); });
for (const id of ["task-search", "task-project-filter", "task-assignee-filter"]) {
  $(id).addEventListener(id === "task-search" ? "input" : "change", () => { if (detail) renderTasks(); });
}
$("open-knowledge").addEventListener("click", () => selectTab("graph"));
$("new-task").addEventListener("click", () => openTask());
$("task-form").addEventListener("submit", event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  if (editingTask) Object.assign(data, {id: editingTask.id, revision: editingTask.revision});
  run(async () => { await post(teamPath("/tasks"), data); $("task-dialog").close(); }).catch(fail);
});
$("create-invite").addEventListener("click", () => run(async () => {
  const result = await post(teamPath("/invites"));
  $("invite-code").textContent = result.code; $("invite-result").hidden = false;
}).catch(fail));
$("copy-invite").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("invite-code").textContent); $("copy-invite").textContent = "Copied"; }
  catch { fail(new Error("Clipboard is unavailable. Select the invitation code and copy it manually.")); }
});
$("save-ai").addEventListener("click", () => run(() => post(teamPath("/ai"), {approved: $("team-ai-approved").checked})).catch(fail));
for (const [id, path] of [["connect-ai", "/api/connect"], ["login-ai", "/api/login"], ["cancel-ai", "/api/cancel-login"]]) {
  $(id).addEventListener("click", () => run(() => post(wikiPath(path))).catch(fail));
}
for (const kind of ["ingest", "update", "health"]) {
  $("tool-" + kind).addEventListener("submit", event => {
    event.preventDefault();
    const route = wikiPath("/api/" + kind);
    run(async () => {
      const headers = {"X-Source-Approved": "public-non-sensitive"};
      if (kind === "health") await post(route, {}, headers);
      else {
        const file = $(kind + "-file").files[0];
        if (!file || !file.size || file.size > 25 * 1024 * 1024) throw new Error("Choose a non-empty document of at most 25 MiB.");
        if (!$(kind + "-approved").checked) throw new Error("Confirm the source's approved Public/non-sensitive scope.");
        if (kind === "update") headers["X-Previous-Source"] = $("update-source").value;
        await api(route, {method: "POST", body: file, headers: {...headers, "Content-Type": "application/octet-stream", "X-Upload-Name": encodeURIComponent(file.name)}});
        $(kind + "-file").value = ""; $(kind + "-approved").checked = false;
      }
    }).catch(fail);
  });
}
$("chat-history").addEventListener("change", () => {
  chatId = $("chat-history").value; chatSignature = ""; $("chat-messages").replaceChildren();
  if (chatId) loadChat().catch(fail);
});
$("new-chat").addEventListener("click", () => {
  chatId = ""; chatSignature = ""; $("chat-history").value = ""; $("chat-messages").replaceChildren(); $("question").focus();
});
$("ask-form").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    const result = await post(wikiPath("/api/chat"), {message: $("question").value, chat_id: chatId || null},
      {"X-Source-Approved": "public-non-sensitive"});
    chatId = result.chat.id; $("question").value = ""; chatSignature = "";
  }).catch(fail);
});
window.addEventListener("message", event => {
  if (embedded && event.origin === location.origin && event.source === parent &&
      event.data?.type === "wiki:team-section" && event.data.team === teamId) {
    selectTab(event.data.tab);
    return;
  }
  if (event.origin !== location.origin || event.source !== $("team-graph").contentWindow || event.data?.type !== "wiki:navigate") return;
  selectTab({pages: "library", search: "copilot", ingest: "copilot", settings: "manage"}[event.data.view] || "graph");
});
window.addEventListener("popstate", () => {
  const match = location.hash.match(/^#team\/([a-f0-9]{32})\/(\w+)$/);
  if (!me) return;
  if (!match) { lobby({keepHash: true}).catch(fail); }
  else if (match[1] !== teamId) enterTeam(match[1], match[2]).catch(fail);
  else selectTab(match[2]);
});
async function start() {
  $("retry-start").hidden = true;
  $("retry-start").disabled = true;
  try {
    hubInfo = await api("/api/hub/info");
    const match = location.hash.match(/^#team\/([a-f0-9]{32})\/(\w+)$/);
    await lobby({keepHash: true});
    if (match) await enterTeam(match[1], match[2]);
  } catch (error) {
    if (embedded || error.status !== 403) fail(error);
    $("retry-start").hidden = !embedded && error.status === 403;
    $("auth").hidden = embedded; $("lobby").hidden = true; $("team-workspace").hidden = true;
  } finally { $("retry-start").disabled = false; }
  selectTool("ask");
}
$("retry-start").addEventListener("click", () => { $("error").hidden = true; start(); });
start();
