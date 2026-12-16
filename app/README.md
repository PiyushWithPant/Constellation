<div align="center">
<img src="tools/web/images/favicon.svg" width="100" alt="Constellation">
<h1>CONSTELLATION</h1>
<p><strong>Knowledge, beautifully connected.</strong></p>
<p>&#10022; Your documents &nbsp; &mdash; &nbsp; Your graph &nbsp; &mdash; &nbsp; Your Copilot &#10022;</p>
</div>

[🌐 Open the online preview](https://piyushwithpant.github.io/Constellation/)

## Up and running

Original application author: **[Piyush Pant](https://piyushwithpant.github.io/)**.
Contact: [piyushpant15@gmail.com](mailto:piyushpant15@gmail.com).
See [AUTHORS.json](AUTHORS.json). Preserve original attribution when maintaining
or deriving the app. See [LICENSE](LICENSE) for the MIT License. It applies only
to material the author has the right to license and does not grant rights to
third-party trademarks, logos or material. No employer endorsement is implied.

1. Have **Windows, Python 3.11+ and your own GitHub Copilot account** ready.
2. **Extract all** files from the ZIP into a writable private folder.
3. Double-click **[Constellation.cmd](Constellation.cmd)**. Installation starts
   automatically; the themed progress bar replaces package/download details.
4. At the first account-host prompt, press Enter for **github.com**. Only use
   `organization.ghe.com` if your Enterprise Cloud account has that hostname.
5. Your browser opens. Connect and complete the official GitHub sign-in.
   Open **First-time guide** from login or Settings for a walkthrough.

Keep the launcher open; **Ctrl+C** closes the app. It prefers port **8765** and
automatically selects another available localhost port if needed. Use the
displayed URL. Opening this installation again reopens the running workspace.

GitHub Copilot is not Microsoft 365 Copilot. A personal GitHub Copilot account
can be used; an enterprise account is not required. Plan eligibility, model
availability and usage limits are determined by GitHub. Constellation uses
automatic model selection by default, including for Free and Student plans.
Requests use your account's allowance and may incur charges. If you explicitly
set `WIKI_COPILOT_MODEL`, choose a model available to your account; remove the
override to use automatic selection again. Self-hosted GitHub Enterprise Server
is not supported. No subscription or inference credits are included.

After connecting, verify your account with a short chat, then ingest a small
non-sensitive test document. Sign-in alone does not verify model access.

## Your first five minutes

1. **Copilot > Ingest:** choose a small text/PDF/Office file and confirm it is
   Public/non-sensitive. Start with invented facts if you are just exploring.
2. **Explore graph / Knowledge library:** follow the connections and citations.
3. **Copilot:** ask a question about your knowledge.
4. **Review & edit:** check drafts against the original evidence.

**Update knowledge:** write instructions, attach a replacement document, or both;
at least one is required. Select the old source for a document. With instructions
alone, that selection is optional. Example: "Check for missing project connections
using existing sources." Review differences, then merge drafts or discard.
Instructions are not evidence; unsupported requests get an explanation.

Team credit status shows your own connected account's allowance, separate from
team activity and the host-managed AI connection. Graph navigation softly blurs
objects behind it, staying transparent in empty areas in both themes. The
spaceship floats above content without growing the navbar.

Current work and requests for help stay visible. Finished work moves to
**Past activity**; expand it for pages, a readable report and a step-by-step timeline.
**Finished with limits** is finished, not stuck: PDF images/diagrams are not read.
Check coverage gaps in the report.

Scanned PDFs, images and audio/video need a supported text export/transcript.
Your data/UI are local; AI sends selected context to your Copilot service.
Only process content you are allowed to share with it.

## How it works

**Document -> located evidence -> Copilot synthesis -> cited Markdown drafts ->
validation -> graph/search.** Chat selects and reads evidence; updates propose
changes for explicit merge. Human review remains separate from AI generation.

Built with Python, Microsoft Copilot SDK, pypdf, HTML/CSS and JavaScript
(SVG/Canvas). Knowledge and evidence use local files; Team Hub also uses SQLite.
No vector database is required. AI inference is not offline.
See the [general guide](tools/web/pages/guide.html#how-it-works) or in-app **About**
for supported formats, extraction limits, storage and team behavior.

## Save, transfer and share

- **Automatic saving:** pages in `wiki/`, originals in `raw/archive/`,
  extraction in `evidence/`, records in `registry/`. `build/` is generated.
- **Private state:** `.local/` holds chats, jobs, SDK sessions, backups and teams.
  OS credentials/runtime caches can also live outside this folder.
- **Transfer knowledge:** Settings exports a `.kg.zip` including originals and
  evidence. Import creates a separate base; select/load it. No login is copied.
- **Share the app:** send only the original unused application ZIP.
  Never re-zip your used folder. See [SHARING.md](SHARING.md).
- **Backup privately:** close the app/Team Hub, then protect a full-folder copy.

Teams use a common **Team Hub host**, not automatic folder synchronization.
Team AI uses the host's permitted connection, with owner-managed permissions
and one AI/writer task per team. Shared hosting needs HTTPS and owner setup;
never expose the personal localhost app publicly.

## Need a hand?

Setup/error details are in **`.local/launcher.log`**. Check Python, downloads,
proxy/certificates and your Copilot entitlement; do not delete knowledge.
Busy ports are handled automatically.

To change account host, stop the app, edit `copilot.github_host` in
`config/wiki.yaml`, relaunch and confirm the hostname. Data is not copied
between accounts. Existing explicit AI-disabled settings remain disabled.

To check installed components/indexes without downloads or AI:
`.\.venv\Scripts\python.exe tools\launch.py --check`.

Created by [Piyush Pant](https://piyushwithpant.github.io/).
Questions: [piyushpant15@gmail.com](mailto:piyushpant15@gmail.com).
