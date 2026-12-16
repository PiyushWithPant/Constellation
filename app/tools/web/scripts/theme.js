(function () {
  "use strict";
  const key = "wikiTheme";
  const spaceshipKey = "wikiSpaceshipMode";
  const valid = value => value === "dark" || value === "light";
  let theme = "dark";
  let spaceship = false;
  try {
    const saved = localStorage.getItem(key);
    if (valid(saved)) theme = saved;
    else {
      const legacy = JSON.parse(localStorage.getItem("wikiGraphPrefs") || "{}");
      if (valid(legacy?.theme)) theme = legacy.theme;
    }
  } catch (error) {
    console.warn("Could not read the saved appearance preference.", error);
  }
  try {
    spaceship = localStorage.getItem(spaceshipKey) === "true";
  } catch (error) {
    console.warn("Could not read the saved spaceship preference.", error);
  }
  function applySpaceship(value) {
    spaceship = value;
    document.documentElement.dataset.spaceship = String(value);
    document.querySelectorAll("[data-spaceship-toggle]").forEach(input => {
      input.checked = value;
    });
  }
  function setSpaceship(value) {
    if (typeof value !== "boolean") throw new TypeError("Spaceship mode must be on or off.");
    applySpaceship(value);
    try {
      localStorage.setItem(spaceshipKey, String(value));
    } catch (error) {
      console.error("Could not save the spaceship preference.", error);
      window.dispatchEvent(new CustomEvent("wiki:spaceship-error", {detail: "Could not save spaceship mode. It may reset after reloading."}));
    }
  }
  window.WikiSpaceship = {get: () => spaceship, set: setSpaceship};
  function apply(value) {
    theme = value;
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    document.querySelectorAll("[data-theme-toggle]").forEach(button => {
      button.setAttribute("aria-label", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
      button.setAttribute("aria-pressed", String(theme === "dark"));
      button.title = button.getAttribute("aria-label");
    });
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#08090d" : "#f4f7f6";
    window.dispatchEvent(new CustomEvent("wiki:theme", {detail: theme}));
  }
  function set(value) {
    if (!valid(value)) throw new TypeError("Appearance must be dark or light.");
    apply(value);
    try {
      localStorage.setItem(key, value);
    } catch (error) {
      console.error("Could not save the appearance preference.", error);
      window.dispatchEvent(new CustomEvent("wiki:theme-error", {detail: "Could not save appearance. It may reset after reloading."}));
    }
  }
  window.WikiTheme = {get: () => theme, set, toggle: () => set(theme === "dark" ? "light" : "dark")};
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(valid(event.newValue) ? event.newValue : "dark");
    if (event.key === spaceshipKey || event.key === null) applySpaceship(event.newValue === "true");
  });
  document.addEventListener("click", event => {
    if (event.target.closest("[data-theme-toggle]")) window.WikiTheme.toggle();
  });
  document.addEventListener("change", event => {
    if (event.target.matches("[data-spaceship-toggle]")) setSpaceship(event.target.checked);
  });
  document.addEventListener("DOMContentLoaded", () => {
    apply(theme);
    applySpaceship(spaceship);
  }, {once: true});
  apply(theme);
  applySpaceship(spaceship);
})();
