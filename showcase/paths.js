"use strict";
(() => {
  const script = new URL(document.currentScript.src);
  const base = script.pathname.slice(0, -"showcase-paths.js".length).replace(/\/$/, "");
  const teamWiki = /^\/team-hub\/api\/teams\/[a-f0-9]{32}\/wiki/;
  const logical = path => {
    if (base && (path === base || path.startsWith(base + "/"))) path = path.slice(base.length) || "/";
    if (path.length > 1 && path.endsWith("/") && path !== "/team-hub/") path = path.slice(0, -1);
    return path;
  };
  const url = value => {
    if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return value;
    if (base && (value === base || value.startsWith(base + "/") || value.startsWith(base + "?") || value.startsWith(base + "#"))) return value;
    const parsed = new URL(value, location.origin);
    let path = parsed.pathname;
    if (path === "/graph" || path === "/background") path = "/graphs/personal.html";
    else if (teamWiki.test(path)) {
      path = path.replace(teamWiki, "");
      if (path === "/build/graph/graph.html") path = "/graphs/team.html";
    }
    return base + path + parsed.search + parsed.hash;
  };
  const historyProxy = {
    pushState: (state, unused, path) => history.pushState(state, unused, url(path)),
    replaceState: (state, unused, path) => history.replaceState(state, unused, url(path)),
  };
  for (const [type, property] of [[HTMLAnchorElement, "href"], [HTMLIFrameElement, "src"]]) {
    const descriptor = Object.getOwnPropertyDescriptor(type.prototype, property);
    Object.defineProperty(type.prototype, property, {
      ...descriptor, set(value) { descriptor.set.call(this, url(value)); },
    });
  }
  window.ConstellationPaths = {base, logical, url, history: historyProxy};
})();
