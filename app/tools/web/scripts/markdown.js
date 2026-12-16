"use strict";
// Page content is escaped before formatting; source HTML is never executed.
const WikiMarkdown = (() => {
  const escape = value => String(value).replace(/[&<>"']/g, c =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  function resolve(dir, href) {
    const url = new URL(href, "http://wiki.local/" + dir + "/");
    if (url.origin !== "http://wiki.local") return null;
    return {path: decodeURIComponent(url.pathname.slice(1)), hash: url.hash};
  }
  function render(body, {dir, hasPage, library = false}) {
    const notes = [], noteIndex = new Map(), tokens = [];
    const lines = String(body || "").replace(/<!--[\s\S]*?-->/g, "").split(/\r?\n/);
    let fence = false;
    for (let n = 0; n < lines.length; n++) {
      if (/^\s*```/.test(lines[n])) fence = !fence;
      if (fence) continue;
      const match = lines[n].match(/^\[\^([^\]]+)\]:\s*(.*)$/);
      if (match) { noteIndex.set(match[1], notes.length + 1); notes.push(match[2]); lines[n] = ""; }
    }
    function inline(text) {
      const token = html => { const key = "\u0000" + tokens.length + "\u0000"; tokens.push(html); return key; };
      let output = escape(text).replace(/`([^`]+)`/g, (_, code) => token("<code>" + code + "</code>"));
      output = output.replace(/\[\^([^\]]+)\]/g, (_, id) => {
        const index = noteIndex.get(id.replace(/&amp;/g, "&"));
        return token(index ? library
          ? `<sup class="fn"><a href="#md-note-${index}" title="${escape(notes[index - 1])}" aria-label="Citation ${index}">[${index}]</a></sup>`
          : `<sup class="fn" title="${escape(notes[index - 1])}">[${index}]</sup>` :
          '<sup class="fn" title="Citation definition missing">[?]</sup>');
      });
      output = output.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, escapedHref) => {
        const href = escapedHref.replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'");
        if (/^https?:\/\//i.test(href)) return token(`<a href="${escape(href)}" target="_blank" rel="noopener noreferrer">${label}</a>`);
        if (/^[a-z][a-z\d+.-]*:|^[/\\]{2}/i.test(href) || /[\\\x00-\x20]/.test(href)) return label;
        if (href.startsWith("#")) return token(`<a href="${escape(href)}">${label}</a>`);
        let target;
        try { target = resolve(dir, href); } catch { return label; } // Malformed source URLs stay readable text.
        if (!target) return label;
        const {path, hash} = target;
        if (path.startsWith("wiki/") && path.endsWith(".md") && hasPage(path)) {
          return token(library
            ? `<a href="/pages?page=${encodeURIComponent(path)}${escape(hash)}" data-page="${escape(path)}">${label}</a>`
            : `<a class="inlink" data-node="${escape(path.slice(5, -3))}">${label}</a>`);
        }
        if (!/^(wiki\/|evidence\/|raw\/archive\/)/.test(path)) return label;
        return token(`<a href="${library ? "/" : "../../"}${path.split("/").map(encodeURIComponent).join("/")}${escape(hash)}" target="_blank" rel="noopener noreferrer">${label}</a>`);
      });
      output = output.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[\s(])_([^_]+)_(?=[\s).,;:]|$)/g, "$1<em>$2</em>")
        .replace(/(^|[\s(])\*([^*]+)\*(?=[\s).,;:]|$)/g, "$1<em>$2</em>");
      return output.replace(/\u0000(\d+)\u0000/g, (_, index) => tokens[Number(index)]);
    }
    const cells = row => row.replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
    const isBlock = line => /^(#{1,6}\s|\||\s*[-*]\s|\s*\d+\.\s|>|\s*```|---+$)/.test(line);
    const headings = new Map();
    let html = "", index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (!line.trim()) { index++; continue; }
      if (/^\s*```/.test(line)) {
        const code = []; index++;
        while (index < lines.length && !/^\s*```/.test(lines[index])) code.push(lines[index++]);
        index++; html += "<pre><code>" + escape(code.join("\n")) + "</code></pre>"; continue;
      }
      const heading = line.match(/^(#{1,6})\s+(.*)/);
      if (heading) {
        index++;
        if (heading[1].length === 1) continue;
        const level = Math.min(heading[1].length + (library ? 0 : 1), 5);
        const slug = heading[2].toLowerCase().replace(/[`*_]/g, "").replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s+/g, "-") || "section";
        const count = headings.get(slug) || 0; headings.set(slug, count + 1);
        html += `<h${level} id="${escape(slug + (count ? "-" + count : ""))}">${inline(heading[2])}</h${level}>`; continue;
      }
      if (/^\s*---+\s*$/.test(line)) { html += "<hr>"; index++; continue; }
      if (line.trim().startsWith("|")) {
        const rows = [];
        while (index < lines.length && lines[index].trim().startsWith("|")) rows.push(lines[index++].trim());
        const data = rows.filter(row => !/^\|?[\s:|-]+\|?$/.test(row));
        if (data.length) html += '<div class="table-scroll" tabindex="0" role="region" aria-label="Scrollable table"><table><thead><tr>' +
          cells(data[0]).map(cell => `<th>${inline(cell)}</th>`).join("") + "</tr></thead><tbody>" +
          data.slice(1).map(row => "<tr>" + cells(row).map(cell => `<td>${inline(cell)}</td>`).join("") + "</tr>").join("") + "</tbody></table></div>";
        continue;
      }
      if (/^\s*[-*]\s+|^\s*\d+\.\s+/.test(line)) {
        const ordered = /^\s*\d+\./.test(line), re = ordered ? /^\s*\d+\.\s+/ : /^\s*[-*]\s+/;
        html += ordered ? "<ol>" : "<ul>";
        while (index < lines.length && re.test(lines[index])) html += "<li>" + inline(lines[index++].replace(re, "")) + "</li>";
        html += ordered ? "</ol>" : "</ul>"; continue;
      }
      if (/^>/.test(line)) {
        const quote = [];
        while (index < lines.length && /^>/.test(lines[index])) quote.push(lines[index++].replace(/^>\s?/, ""));
        html += "<blockquote>" + inline(quote.join(" ")) + "</blockquote>"; continue;
      }
      const paragraph = [lines[index++]];
      while (index < lines.length && lines[index].trim() && !isBlock(lines[index])) paragraph.push(lines[index++]);
      html += "<p>" + inline(paragraph.join(" ")) + "</p>";
    }
    if (notes.length) html += (library ? '<section class="fns" aria-label="Citations"><h3>Citations</h3><ol>' : '<ol class="fns">') +
      notes.map((note, n) => `<li id="md-note-${n + 1}">${inline(note)}</li>`).join("") + (library ? "</ol></section>" : "</ol>");
    return html;
  }
  return {render};
})();
