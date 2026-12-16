"use strict";
(() => {
  const nativeFetch = window.fetch.bind(window);
  const clone = value => structuredClone(value);
  const teamId = "a".repeat(32);
  const teamPrefix = "/team-hub/api/teams/" + teamId + "/wiki";
  const creditLevels = [90, 55, 30, 8, 30, 55];
  const creditLimit = 18000;
  let creditIndex = 0;
  setInterval(() => {
    creditIndex = (creditIndex + 1) % creditLevels.length;
    window.dispatchEvent(new Event("showcase:credits-changed"));
  }, 10000);
  const localOnly = "Available in the downloadable local application. This showcase does not sign in, upload files or modify real knowledge.";
  const now = () => new Date().toISOString();
  const id = () => crypto.randomUUID().replaceAll("-", "");
  const dataReady = window.parent !== window && window.parent.ConstellationShowcase
    ? Promise.resolve(window.parent.ConstellationShowcase)
    : Promise.all(["portfolio.json", "workspace.json", "AUTHORS.json"].map(name =>
      nativeFetch("/" + name).then(response => {
        if (!response.ok) throw new Error("Showcase content could not be loaded: " + name);
        return response.json();
      }))).then(([personal, team, authorship]) => ({personal, team, authorship, chats: {personal: [], team: []},
      jobs: {personal: [], team: []}, sequence: 0}));
  const ready = dataReady.then(data => {
    window.ConstellationShowcase = data;
    return data;
  });
  let noticeTimer;
  function notice(message) {
    let box = document.getElementById("showcase-notice");
    if (!box) {
      box = document.createElement("div"); box.id = "showcase-notice";
      box.className = "showcase-notice";
      const text = document.createElement("span");
      text.setAttribute("role", "status");
      const close = document.createElement("button");
      close.type = "button"; close.setAttribute("aria-label", "Dismiss notice");
      close.textContent = "×";
      close.addEventListener("click", () => { box.hidden = true; clearTimeout(noticeTimer); });
      box.append(text, close);
      document.body.append(box);
    }
    box.querySelector('[role="status"]').textContent = message; box.hidden = false;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { box.hidden = true; }, 6000);
  }
  const response = (data, status = 200) => new Response(JSON.stringify(data), {
    status, headers: {"Content-Type": "application/json"},
  });
  const summary = page => ({path: "wiki/" + page.id + ".md", title: page.title, type: page.type,
    description: page.description, status: "draft", review: "pending"});
  const detail = (page, workspace) => {
    const source = workspace.sources.find(source => source.id === page.source);
    return {...page, classification: "Public", evidence: source ? "supported" : "self-reported",
      review: {state: "pending"}, dir: "wiki/" + page.id.split("/").slice(0, -1).join("/"),
      sources: source ? [{id: source.id, title: source.title, path: "raw/archive/" + source.id + "/brief.md"}] : [],
      body: source ? page.body + "\n\n[^" + source.id + "]: " + source.title + ", " + page.locator + ".\n" : page.body};
  };
  function snapshot(data, key) {
    const workspace = key === "team" ? data.team : data.personal;
    const chats = data.chats[key];
    return {connection: {state: "ready", message: "Showcase mode: no real account, sign-in or AI service is connected.",
      account: {host: "github.com", login: "showcase-visitor"}}, token: "showcase-only",
      jobs: data.jobs[key], chats: chats.map(chat => ({id: chat.id, title: chat.title,
        updated_at: chat.updated_at, revision: chat.revision, status: "completed", persona: chat.persona})),
      workspace: "showcase-" + key, capabilities: ["source_updates", "health_checks", "page_review", "audie_chat"],
      busy: false, recovery_error: null, max_upload: 0, app_home: "Static showcase",
      knowledge_base: {id: "home", name: workspace.name},
      knowledge_bases: [{id: "home", name: workspace.name}],
      ...(key === "team" ? {team: {id: teamId, name: data.team.name, ai_enabled: true,
        is_owner: true, capabilities: ["ask", "ingest", "update", "health", "tasks", "review"]}} : {})};
  }
  function teamDetail(data) {
    return {team: {id: teamId, name: data.team.name, description: data.team.description,
      owner: "alex", is_owner: true, ai_enabled: true,
      capabilities: ["ask", "ingest", "update", "health", "tasks", "review"]},
      members: data.team.members, tasks: data.team.tasks,
      activity: [{name: "Maya Chen", action: "completed the sample coverage checklist", at: Date.UTC(2026, 11, 14, 13) / 1000},
        {name: "Daniel Weber", action: "started the fictional unit-normalization review", at: Date.UTC(2026, 11, 14, 10) / 1000}]};
  }
  function recordedAnswer(question, key) {
    const subject = "(?:constellation(?: app| application)?|(?:this|the) (?:app|application))";
    const authorshipQuestion = new RegExp("^(?:who (?:originally )?(?:created|built|made|developed|authored) " + subject +
      "|who is (?:the )?(?:original )?(?:creator|author|developer) (?:of|behind) " + subject + ")$");
    if (authorshipQuestion.test(question.trim().toLowerCase().replace(/[?.!]+$/u, "").trim())) {
      const {application, original_author: author} = window.ConstellationShowcase.authorship;
      return {content: "**Application metadata - no live AI.**\n\n" + application +
        " was originally created by " + author.name + ". [Website](" + author.website +
        ") | Contact: " + author.email + ".", sources: []};
    }
    if (/how (?:does )?(?:constellation|this app(?:lication)?) work|how it works|(?:what|which) (?:tech|technologies|stack)/i.test(question)) {
      return {content: "**Application guide - no live AI.**\n\n" +
        "In the downloadable app: upload a document, extract text with exact locators, let Copilot synthesize cited Markdown drafts, " +
        "then validate and explore their connections. Chat reads evidence; updates need a reviewed proposal and explicit merge. " +
        "The stack is Python, Microsoft Copilot SDK, pypdf, HTML/CSS and JavaScript with SVG/Canvas. " +
        "Markdown and files hold knowledge locally; Team Hub also uses SQLite. This hosted demo uses static data and recorded examples, not live inference.\n\n" +
        "See [How it works](/guide.html#how-it-works).", sources: []};
    }
    const prefix = "**Recorded example — no live AI.**\n\n";
    if (key === "personal") return {content: prefix +
      "Explore Piyush Pant's profile, research, projects and education in the personal graph and knowledge library. " +
      "This is a fixed example response, not an answer generated from your question. Download the local app to ask questions over your own documents.",
      sources: ["wiki/people/piyush-pant.md"]};
    if (/\bbeacon\b|gateway|telemetry|units/i.test(question)) return {content: prefix +
      "In the fictional Beacon project, the **Signal Gateway** normalizes measurements, then **Schema Validation** checks units and record structure. " +
      "Daniel Weber develops the gateway. This example does not establish real production performance or candidate experience.\n\n" +
      "See [Beacon](wiki/projects/beacon.md) and [Signal Gateway](wiki/components/gateway.md).",
      sources: ["wiki/projects/beacon.md", "wiki/components/gateway.md", "raw/archive/src-team/brief.md"]};
    if (/atlas|evidence|review|retriev|source|catalog|how|team|who|project/i.test(question)) return {content: prefix +
      "**Atlas** connects a document extraction pipeline, an evidence catalog and human-reviewed wiki pages. " +
      "The catalog helps select pages; bounded reads retrieve actual context. Original documents stay unchanged, and AI-authored knowledge remains draft until a human checks it.\n\n" +
      "In this fictional team, Alex Morgan leads delivery, Maya Chen owns evaluation, Daniel Weber develops the gateway and Sofia Rossi designs the library/review journey.\n\n" +
      "See [Atlas](wiki/projects/atlas.md) and [Human Review](wiki/concepts/review.md).",
      sources: ["wiki/projects/atlas.md", "wiki/concepts/review.md", "raw/archive/src-team/brief.md"]};
    return {content: prefix + "This static showcase has curated answers, not a live model. Try “What does Beacon depend on?” or " +
      "“How does Atlas retrieve evidence?” Download the local app to ask real questions over your own documents.", sources: []};
  }
  window.fetch = async (input, options = {}) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.origin);
    const isApi = url.origin === location.origin && (url.pathname.startsWith("/api/") || url.pathname.startsWith("/team-hub/api/"));
    if (!isApi) return nativeFetch(input, options);
    const data = await ready;
    const method = (options.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
    const isTeam = url.pathname.startsWith(teamPrefix);
    const key = isTeam ? "team" : "personal";
    const workspace = isTeam ? data.team : data.personal;
    const path = isTeam ? url.pathname.slice(teamPrefix.length) : url.pathname;
    if (method === "GET") {
      if (path === "/api/status") return response(snapshot(data, key));
      if (path === "/api/pages") return response({pages: workspace.pages.map(summary)});
      if (path === "/api/page") {
        const page = workspace.pages.find(page => "wiki/" + page.id + ".md" === url.searchParams.get("path"));
        return page ? response({page: detail(page, workspace)}) : response({error: "No such page in this showcase workspace."}, 404);
      }
      if (path === "/api/sources") return response({sources: workspace.sources.map(source => ({
        id: source.id, name: source.title, title: source.title, filename: "brief.md", classification: "Public", status: "complete",
      }))});
      if (/^\/api\/jobs\/[^/]+\/proposal$/.test(path)) {
        const job = data.jobs[key].find(job => job.id === path.split("/")[3]);
        return job?.preview ? response({changes: job.preview}) : response({error: "No recorded proposal found."}, 404);
      }
      if (path === "/api/usage") {
        const percentage = creditLevels[creditIndex];
        const remaining = Math.round(percentage * creditLimit / 100);
        return response({scope: "Illustrative data. No live account is connected.",
        preview: true,
        account_balance: {status: "available", remaining_percentage: percentage,
          remaining, used: creditLimit - remaining, entitlement: creditLimit, unit: "credits"},
        totals: {operations: 0, completed: 0, failed: 0, running: 0, credits: null, calls: 0},
        daily: [], breakdown: [], models: [], recent: []});
      }
      if (path.startsWith("/api/chats/")) {
        const chat = data.chats[key].find(chat => chat.id === path.split("/")[3]);
        return chat ? response({chat}) : response({error: "Example conversation not found."}, 404);
      }
      if (path === "/team-hub/api/hub/info") return response({remote_ready: false, public_url: "", showcase: true});
      if (path === "/team-hub/api/me") return response({user: {id: "alex", name: "Alex Morgan", username: "showcase-visitor", is_host_owner: true},
        csrf: "showcase-only", teams: [{...teamDetail(data).team, owner: "alex"}]});
      if (path === "/team-hub/api/teams/" + teamId) return response(teamDetail(data));
    }
    if (method === "POST") {
      if (path === "/api/team-hub/enter") return response({url: "/team-hub/", account: {host: "github.com", login: "showcase-visitor"}});
      if (path === "/api/update") {
        const form = options.body;
        const instructions = form instanceof FormData ? String(form.get("instructions") || "").trim() : "";
        if (!instructions || instructions.length > 4000) return response({error: "Enter up to 4000 characters for this recorded example."}, 400);
        const page = workspace.pages.find(page => page.id === "concepts/review");
        const job = {id: id(), operation: "update", filename: "Recorded instruction update", has_document: false,
          instructions, status: page ? "awaiting_merge" : "completed", created_at: now(), updated_at: now(),
          events: [{at: now(), message: "Recorded example only. Instructions were not interpreted by AI."}],
          pages: [], error: null, report: "**Recorded example - no live AI.**\n\nThis fixed example does not interpret your request. " +
            (page ? "Review a pre-authored follow-up note on the fictional Human Review page. Merge changes tab memory only." :
              "The preview does not modify the personal portfolio. Download the local app to update your own knowledge.")};
        if (page) {
          job.recorded_page = page.id;
          job.recorded_body = page.body + "\n\n## Follow-up\n\n**Open:** Check cited evidence before adding further connections.\n";
          job.preview = [{path: "wiki/" + page.id + ".md", diff: "--- current/" + page.id +
            "\n+++ recorded/" + page.id + "\n+## Follow-up\n+**Open:** Check cited evidence before adding further connections."}];
        }
        data.jobs[key].unshift(job);
        notice("Recorded update example. No AI, source upload or real knowledge change.");
        return response({job: clone(job)}, 202);
      }
      if (/^\/api\/jobs\/[^/]+\/(?:merge|discard)$/.test(path)) {
        const job = data.jobs[key].find(job => job.id === path.split("/")[3]);
        if (!job || job.status !== "awaiting_merge") return response({error: "Choose a ready recorded proposal."}, 400);
        if (path.endsWith("/merge")) {
          if (new Headers(options.headers).get("X-Merge-Approved") !== "merge-drafts") {
            return response({error: "Review and confirm the recorded changes first."}, 400);
          }
          workspace.pages.find(page => page.id === job.recorded_page).body = job.recorded_body;
          job.pages = ["wiki/" + job.recorded_page + ".md"]; job.status = "completed";
        } else job.status = "discarded";
        job.events.push({at: now(), message: "Recorded proposal " + job.status + "; reload resets this fictional workspace."});
        notice("Recorded result only; changes reset on reload.");
        return response({job: clone(job)}, 202);
      }
      if (path === "/api/chat") {
        const body = typeof options.body === "string" ? JSON.parse(options.body) : {};
        if (typeof body.message !== "string" || !body.message.trim()) return response({error: "Enter an example question."}, 400);
        let chat = body.chat_id ? data.chats[key].find(chat => chat.id === body.chat_id) : null;
        if (body.chat_id && !chat) return response({error: "Example conversation not found."}, 404);
        if (!chat) {
          chat = {id: id(), title: body.message.slice(0, 60), persona: body.persona || "copilot",
            revision: 0, created_at: now(), updated_at: now(), messages: []};
          data.chats[key].unshift(chat);
        }
        chat.messages.push({role: "user", content: body.message.slice(0, 4000), status: "completed", at: now()},
          {role: "assistant", ...recordedAnswer(body.message, key), status: "completed", at: now()});
        chat.revision++; chat.updated_at = now();
        return response({chat: clone(chat)});
      }
      if (path === "/team-hub/api/teams/" + teamId + "/tasks") {
        const body = JSON.parse(options.body || "{}");
        if (typeof body.title !== "string" || !body.title.trim() || !["todo", "doing", "done"].includes(body.status)) {
          return response({error: "Choose a title and a valid sample task status."}, 400);
        }
        const existing = body.id ? data.team.tasks.find(task => task.id === body.id) : null;
        if (body.id && (!existing || existing.revision !== Number(body.revision))) return response({error: "This sample task changed; reopen it."}, 409);
        if (body.assignee && !data.team.members.some(member => member.id === body.assignee)) return response({error: "Choose a sample team member."}, 400);
        if (body.project && !data.team.pages.some(page => page.type === "Project" && "wiki/" + page.id + ".md" === body.project)) return response({error: "Choose a sample project."}, 400);
        const task = {id: existing?.id || id(), title: body.title.slice(0, 160),
          description: String(body.description || "").slice(0, 2000), status: body.status,
          assignee: body.assignee || "", project: body.project || "", due: String(body.due || ""),
          revision: (existing?.revision || 0) + 1};
        if (existing) Object.assign(existing, task); else data.team.tasks.push(task);
        notice("Sample task updated in this tab only. Reload resets the fictional workspace.");
        return response({task});
      }
      if (/^\/api\/chats\/[^/]+\/rename$/.test(path)) {
        const chat = data.chats[key].find(chat => chat.id === path.split("/")[3]);
        const body = JSON.parse(options.body || "{}");
        if (!chat || typeof body.title !== "string" || !body.title.trim()) return response({error: "Choose an existing example chat and a title."}, 400);
        chat.title = body.title.slice(0, 100); chat.revision++; return response({chat});
      }
    }
    if (method === "DELETE" && path.startsWith("/api/chats/")) {
      const index = data.chats[key].findIndex(chat => chat.id === path.split("/")[3]);
      if (index < 0) return response({error: "Example conversation not found."}, 404);
      data.chats[key].splice(index, 1); return response({deleted: true});
    }
    notice(localOnly);
    return response({error: localOnly}, 403);
  };
  function link(label, href, css = "") {
    const element = document.createElement("a"); element.textContent = label;
    element.href = href; element.className = css; return element;
  }
  function setupUsagePreview() {
    const balance = document.querySelector("#usage-view .usage-balance");
    const period = document.getElementById("usage-period");
    if (!balance || !period) return;
    period.querySelector('option[value="all"]').textContent = "Last 90 days";
    const dashboard = document.createElement("div");
    dashboard.className = "demo-usage";
    balance.insertAdjacentElement("afterend", dashboard);
    const heading = period.closest(".page-heading");
    heading.insertBefore(balance, period.closest("label"));
    balance.removeAttribute("aria-labelledby");
    balance.setAttribute("aria-label", "Credits remaining");
    const balanceTitle = document.createElement("span");
    balanceTitle.className = "demo-balance-heading";
    balanceTitle.textContent = "Credits remaining";
    const balanceNumber = balance.querySelector(".usage-balance-number");
    balanceNumber.before(balanceTitle);
    const balanceLimit = document.createElement("span");
    balanceLimit.className = "demo-balance-limit";
    balanceLimit.textContent = `of ${new Intl.NumberFormat().format(creditLimit)}`;
    balanceNumber.append(balanceLimit);

    const categories = [
      {label: "Copilot chat", color: "var(--demo-mint)", cost: 3},
      {label: "Document ingestion", color: "var(--demo-blue)", cost: 12},
      {label: "Knowledge updates", color: "var(--demo-violet)", cost: 8},
      {label: "Health checks", color: "var(--demo-amber)", cost: 6},
    ];
    const entry = document.querySelector("#settings-view .settings-usage-entry");
    const entryButton = entry?.querySelector('[data-view="usage"]');
    if (entryButton) {
      entryButton.className = "demo-settings-usage";
      entry.replaceChildren(entryButton);
    }
    const number = value => new Intl.NumberFormat().format(value);
    const dateLabel = (day, options) => new Intl.DateTimeFormat(undefined, {...options, timeZone: "UTC"}).format(day.date);
    function render() {
      const today = Math.floor(Date.now() / 86400000);
      const days = Array.from({length: 90}, (_, i) => {
        const stamp = today - 89 + i, date = new Date(stamp * 86400000), weekday = date.getUTCDay();
        const seed = Math.imul(stamp ^ 0x46c9, 2654435761) >>> 0;
        const counts = [3 + seed % 9, 1 + (seed >>> 4) % 4, (seed >>> 8) % 5, (seed >>> 12) % 3];
        if (weekday === 0 || weekday === 6) counts[0] = Math.max(1, counts[0] - 3);
        const runs = counts.reduce((sum, count) => sum + count, 0);
        const credits = counts.reduce((sum, count, index) => sum + count * categories[index].cost, 0);
        return {date, weekday, counts, runs, credits};
      });
      if (entryButton) {
        const week = days.slice(-7), maxRuns = Math.max(...week.map(day => day.runs));
        entryButton.innerHTML = `<span class="demo-settings-copy">
          <span class="demo-settings-kicker">ACTIVITY OVERVIEW</span>
          <span class="demo-settings-title">Usage &amp; credits</span>
          <span class="demo-settings-description">Explore your credit balance and activity patterns.</span>
          <span class="demo-settings-action">View usage <span aria-hidden="true">↗</span></span>
          <span class="demo-settings-note">Illustrative data</span>
        </span>
        <span class="demo-settings-chart" aria-hidden="true">
          <span class="demo-settings-chart-label">AI RUNS · LAST 7 DAYS</span>
          <span class="demo-settings-chart-total">${number(week.reduce((sum, day) => sum + day.runs, 0))} <small>runs</small></span>
          <span class="demo-settings-bars">${week.map(day => `<span style="height:${day.runs / maxRuns * 100}%"></span>`).join("")}</span>
        </span>`;
      }
      const selected = period.value === "7d" ? days.slice(-7) : period.value === "30d" ? days.slice(-30) :
        period.value === "month" ? days.filter(day => day.date.getUTCMonth() === days[89].date.getUTCMonth() &&
          day.date.getUTCFullYear() === days[89].date.getUTCFullYear()) : days;
      const runs = selected.reduce((sum, day) => sum + day.runs, 0);
      const credits = selected.reduce((sum, day) => sum + day.credits, 0);
      const peak = selected.reduce((best, day) => day.runs > best.runs ? day : best);
      const sums = categories.map((category, i) => selected.reduce((sum, day) => sum + day.counts[i], 0));
      const creditSums = sums.map((sum, i) => sum * categories[i].cost);
      const average = (runs / selected.length).toFixed(1);
      const range = `${dateLabel(selected[0], {month: "short", day: "numeric"})} – ${dateLabel(selected[selected.length - 1], {month: "short", day: "numeric", year: "numeric"})} UTC`;
      const max = Math.max(5, Math.ceil(Math.max(...selected.map(day => day.runs)) / 5) * 5);
      const x = i => 42 + (selected.length === 1 ? 0 : i * 690 / (selected.length - 1));
      const y = value => 190 - value * 150 / max;
      const points = selected.map((day, i) => `${x(i).toFixed(1)},${y(day.runs).toFixed(1)}`).join(" ");
      const grid = [0, 0.25, 0.5, 0.75, 1].map(fraction =>
        `<line x1="42" x2="732" y1="${y(max * fraction)}" y2="${y(max * fraction)}" class="demo-grid-line"/><text x="30" y="${y(max * fraction) + 4}" text-anchor="end">${Math.round(max * fraction)}</text>`).join("");
      const ticks = [...new Set([0, .25, .5, .75, 1].map(fraction => Math.round((selected.length - 1) * fraction)))];
      const labels = ticks.map(i => `<text x="${x(i)}" y="221" text-anchor="${i === 0 ? "start" : i === selected.length - 1 ? "end" : "middle"}">${dateLabel(selected[i], {month: "short", day: "numeric"})}</text>`).join("");
      const dots = selected.map((day, i) => `<circle cx="${x(i)}" cy="${y(day.runs)}" r="${selected.length > 31 ? 2 : 3.5}"><title>${dateLabel(day, {month: "short", day: "numeric"})}: ${day.runs} runs</title></circle>`).join("");
      const breakdown = categories.map((category, i) => `<div class="demo-breakdown-row">
        <div><span class="demo-dot" style="--demo-color:${category.color}"></span><strong>${category.label}</strong><span>${number(sums[i])} runs</span></div>
        <div class="demo-track"><span style="width:${runs ? sums[i] / runs * 100 : 0}%;--demo-color:${category.color}"></span></div>
        <small>${number(creditSums[i])} credits · ${Math.round(sums[i] / runs * 100)}% of runs</small></div>`).join("");
      const weekdays = [1, 2, 3, 4, 5, 6, 0].map(weekday => {
        const entries = selected.filter(day => day.weekday === weekday);
        return {label: new Intl.DateTimeFormat(undefined, {weekday: "short", timeZone: "UTC"}).format(new Date(Date.UTC(2024, 0, 7 + weekday))),
          value: entries.length ? entries.reduce((sum, day) => sum + day.runs, 0) / entries.length : null};
      });
      const weeklyMax = Math.max(1, ...weekdays.map(day => day.value || 0));
      const week = weekdays.map(day => `<div class="demo-week-day"><strong>${day.value == null ? "—" : day.value.toFixed(1)}</strong><div><span style="height:${day.value == null ? 0 : day.value / weeklyMax * 100}%"></span></div><small>${day.label}</small></div>`).join("");
      const top = categories[sums.indexOf(Math.max(...sums))].label;
      dashboard.innerHTML = `<div class="demo-section-head"><div><span class="demo-kicker">ACTIVITY OVERVIEW</span><h2>Usage at a glance</h2><p>${range}</p></div></div>
        <div class="demo-metrics">
          <article><span>AI runs</span><strong>${number(runs)}</strong><small>Across all activities</small></article>
          <article><span>Credits used</span><strong>${number(credits)}</strong><small>During this period</small></article>
          <article><span>Daily average</span><strong>${average}</strong><small>Runs per day</small></article>
          <article><span>Peak activity</span><strong>${number(peak.runs)}</strong><small>${dateLabel(peak, {month: "short", day: "numeric"})} · runs</small></article>
        </div>
        <div class="demo-insight-grid">
          <section class="demo-card demo-trend"><header><div><span class="demo-kicker">ACTIVITY OVER TIME</span><h3>Daily AI runs</h3><p>A closer look at your activity.</p></div><span class="demo-chart-unit">RUNS / DAY</span></header>
            <svg viewBox="0 0 760 235" role="img" aria-label="Daily AI runs from ${range}. ${number(runs)} total runs; peak ${peak.runs} runs.">
              <defs><linearGradient id="demo-chart-fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="var(--demo-mint)" stop-opacity=".25"/><stop offset="1" stop-color="var(--demo-mint)" stop-opacity="0"/></linearGradient></defs>
              ${grid}<polygon points="42,190 ${points} ${x(selected.length - 1)},190" fill="url(#demo-chart-fill)"/><polyline points="${points}" class="demo-trend-line"/><g class="demo-trend-dots">${dots}</g>${labels}
            </svg></section>
          <section class="demo-card"><header><div><span class="demo-kicker">WHERE IT GOES</span><h3>Activity breakdown</h3><p>Runs and credit costs.</p></div></header>${breakdown}</section>
        </div>
        <div class="demo-detail-grid"><section class="demo-card"><header><div><span class="demo-kicker">USAGE PATTERN</span><h3>Weekly rhythm</h3><p>Average runs by day of week · UTC</p></div></header><div class="demo-week" role="img" aria-label="Average runs by weekday: ${weekdays.map(day => `${day.label} ${day.value == null ? "no data" : day.value.toFixed(1)}`).join(", ")}">${week}</div></section>
          <section class="demo-card demo-insight-card"><span class="demo-kicker">PATTERN SPOTLIGHT</span><h3>Make sense of the activity.</h3><div class="demo-insight-item"><span>01</span><p><strong>${top}</strong> is the most-used activity in this period.</p></div><div class="demo-insight-item"><span>02</span><p>The busiest day had <strong>${peak.runs} runs</strong> on ${dateLabel(peak, {month: "long", day: "numeric"})}.</p></div><p class="demo-disclaimer">The balance cycles independently of activity.</p></section></div>`;
    }
    period.addEventListener("change", render);
    render();
  }
  document.addEventListener("DOMContentLoaded", () => {
    setupUsagePreview();
    const errorToast = document.getElementById("error");
    if (errorToast) new MutationObserver(() => {
      if (!errorToast.hidden && errorToast.textContent === localOnly) errorToast.hidden = true;
    }).observe(errorToast, {attributes: true, attributeFilter: ["hidden"], childList: true, subtree: true});
    const blocked = new Set(["connect", "login", "cancel-login", "connect-ai", "login-ai", "cancel-ai", "logout",
      "open-create", "open-join", "create-invite", "save-ai", "review-publish", "knowledge-import", "knowledge-export", "knowledge-load"]);
    for (const input of document.querySelectorAll('input[type="file"],input[type="password"]')) {
      input.disabled = true; input.title = localOnly;
    }
    document.addEventListener("click", event => {
      const target = event.target instanceof Element ? event.target.closest("button,input,a") : null;
      if (target && (blocked.has(target.id) || target.matches('input[type="file"],input[type="password"]'))) {
        event.preventDefault(); event.stopImmediatePropagation(); notice(localOnly);
      }
    }, true);
    document.addEventListener("drop", event => { event.preventDefault(); event.stopImmediatePropagation(); notice(localOnly); }, true);
    for (const input of document.querySelectorAll('input[type="password"]')) input.removeAttribute("name");
    if (window !== window.top) return;
    const authorCredit = document.querySelector(".landing-signature .author-credit");
    if (authorCredit) {
      const note = document.createElement("small");
      note.textContent = "This is only a preview of the project I built at Audi.";
      authorCredit.append(note);
    }
    const footerTagline = document.querySelector(".landing-signature > span:last-child");
    if (footerTagline) {
      footerTagline.append("  /  ", link("Download local app", "/downloads/__LOCAL_DOWNLOAD__", "showcase-download-link"));
    }
    ready.catch(error => notice(error.message));
  });
})();
