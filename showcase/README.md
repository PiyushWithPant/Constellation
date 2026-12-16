<div align="center">
<h1>CONSTELLATION / SHOWCASE</h1>
<p><strong>Explore the experience. Keep real data private.</strong></p>
<p>&#10022; Real UI &nbsp; / &nbsp; Fictional workspace &nbsp; / &nbsp; No live AI &#10022;</p>
</div>

## What goes here?

Original application author: **[Piyush Pant](https://piyushwithpant.github.io/)**.
Contact: [piyushpant15@gmail.com](mailto:piyushpant15@gmail.com).
The showcase uses the app's [original-creator metadata](../app/AUTHORS.json),
including its local answer to application-authorship questions. This does not
credit the application author with sample knowledge or portfolio accomplishments.

- **`portfolio.json`**: Piyush's self-reported personal portfolio graph.
  The original résumé PDFs are not stored or published as sources.
- **`workspace.json`**: fictional Northstar team, projects, people, tasks and
  cited sources. These are fictional records, not your achievements.
- **`showcase.js` / `showcase.css`**: the sample API and recorded examples.
  The rest of the interface comes from the real local app.

Example chats/task edits live in tab memory and reset on reload. Sign-in,
uploads, real AI, knowledge transfer and service administration are unavailable
here; visitors can download the real app instead.
Usage charts and patterns are fictional examples for the selected period. They
are independent of the cycling demonstration credit balance and are not
connected to a live account. The settings card summarizes the same seven-day
activity shown on the usage page.

**Update knowledge** accepts typed instructions for a clearly labelled, fixed
recorded example. It does not interpret those instructions. In the sample team,
preview and merge a pre-authored follow-up note, or discard it; reload resets it.
The real local app supports instructions, a new document version, or both.

## Edit, build, preview

For a one-click preview, double-click [Preview.cmd](../Preview.cmd).
It rebuilds the latest demo and opens it locally, without deployment or live AI.
Keep the window open; Ctrl+C stops it.

Each page needs an `id`, `type`, `title`, `description`, `body` and either a
source locator or `provenance: self_reported`. Relations reference existing
`source`/`target` IDs. The builder checks duplicate IDs, broken edges and
missing provenance. Dated current relationships can specify `valid_through`
and `past_kind`; their labels change after the stated end month.

From the `personal` folder:

```powershell
python tools\build.py
python tools\build.py --verify
python tools\serve.py
```

Review the URL printed by the preview server. The manual GitHub Actions
workflow builds and publishes only `site/`; the repository holds the source.
See the deployment instructions in the [project README](../README.md).
Do not add raw resumes, private contacts, internal documents or credentials.
The build never reads the parent wiki or imports private files.

The public build includes search metadata and a sitemap at
`https://piyushwithpant.github.io/Constellation/sitemap.xml`.
After deployment, submit it in Google Search Console for the preview URL.
Keep the Google verification HTML file in this folder so future builds retain
ownership verification.
Search engines use `robots.txt` at the domain root, not in this project folder.
