<div align="center">
<img src="app/tools/web/images/favicon.svg" width="100" alt="Constellation">
<h1>CONSTELLATION</h1>
<p><strong>Knowledge, beautifully connected.</strong></p>
<p>✦ A real local app   /   A recruiter-ready showcase ✦</p>
</div>

## Choose your edition

Original application author: **[Piyush Pant](https://piyushwithpant.github.io/)**.
Contact: [piyushpant15@gmail.com](mailto:piyushpant15@gmail.com).
The local release and showcase carry [original-creator metadata](app/AUTHORS.json)
and preserve it in their manifests. This identifies the application's creator,
not the authors of imported knowledge, an AI provider or a later contributor.

|                              | What it does                                                      | Start here                             |
| ---------------------------- | ----------------------------------------------------------------- | -------------------------------------- |
| **Local app**          | Your documents, graph and own GitHub Copilot account              | [First-time guide](app/README.md)       |
| **Preview before use** | Same UI, fictional team, recorded AI examples; no sign-in/backend | Double-click [Preview.cmd](Preview.cmd) |

The personal showcase contains Piyush's self-reported portfolio and a verified
public AIR-ML reference. No résumé PDFs or résumé source documents are bundled.
The downloadable app starts without that personal portfolio. The parent
installation and its private knowledge are not used by either build.

## Build and preview

**Double-click [Preview.cmd](Preview.cmd).** Requires Python 3.11+.
It rebuilds the demo from the latest source changes and opens your browser.
Keep its window open; **Ctrl+C** stops the preview. It prefers port **8787**,
automatically choosing another localhost port if needed. Nothing is deployed,
no packages are installed, and no Copilot account or live AI is used.

Optional terminal commands, from this `personal` folder:

```powershell
python tools\serve.py --rebuild --open --auto-port
```

Use the displayed local URL. To verify the generated files separately:
`python tools\build.py --verify`.

## Use a clone on another PC

After the source has been pushed, clone the repository on a Windows PC with
Python 3.11+, then run `python tools\build.py` from the cloned folder. This
creates `site/`, the clean download in `dist/`, and missing starter settings.
Double-click `Preview.cmd` for the showcase. To use the real app, extract the
new ZIP in `dist/` and run its `Constellation.cmd`, or run
`app\Constellation.cmd` after building.

Your account, virtual environment, local knowledge, chats and generated builds
are not cloned. Installations set up their own dependencies and sign in
independently. Back up or transfer your own knowledge separately.

## Run or give someone the real app

Extract the clean ZIP from **`dist/`**, then double-click **Constellation.cmd**.
Setup installs components automatically with a themed progress bar. Choose
`github.com` for individual/organization accounts on GitHub.com, or your actual
`organization.ghe.com` Enterprise Cloud host. Sign in with your own Copilot
entitlement. Self-hosted GitHub Enterprise Server is not supported.

The source copy can also run through [app/Constellation.cmd](app/Constellation.cmd)
after building once. See [app/README.md](app/README.md).
**Send only the unused release ZIP, never a used application folder.**

## Deploy the showcase later

The generated site is configured for the GitHub Pages project URL
`https://piyushwithpant.github.io/Constellation/`. It is not configured for the
root of `piyushwithpant.github.io` or a differently named repository.

1. Review the source and public portfolio, then commit and push the source to
   the repository. Everything committed to a public repository is public, even
   if it is not included in the Pages site.
2. In repository **Settings > Pages**, select **GitHub Actions** as the source.
   The repository must be public on GitHub Free.
3. Under **Actions**, run **Deploy preview to GitHub Pages** manually on
   `main`. The workflow rebuilds and verifies the site and publishes only
   `site/`, including the clean local-app ZIP under `downloads/`. It does not
   deploy automatically when source is pushed.
4. Open the URL above and check the graph, workspace switching, library, usage,
   page reloads and local app download. To publish an update, push reviewed
   changes and run the workflow again.

GitHub Pages is static; it does not apply Cloudflare `_headers` or `_redirects`.
The generated site includes actual route files and needs no server-side rewrite.
No live AI, private application data or credentials belong in the repository.

The hosted app cannot sign in, upload documents or run live AI. Its labelled
examples and task edits stay in tab memory and reset on reload. The download
button gives visitors the real local application.

Team People shows sign-in IDs alongside account names. No real
account or credit balance is connected in the showcase. Navigation stays transparent and the
same size with spaceship mode on or off.

The local **Update knowledge** accepts instructions, a replacement document,
or both (at least one). It uses cited evidence and requires proposal review/merge.
The showcase has a labelled, fixed instruction-update example, not live AI;
its preview/merge changes fictional tab memory only.

## Change the public content

[showcase/README.md](showcase/README.md) explains the empty `portfolio.json`
and fictional team data. Add only reviewed public information, then rebuild.
Never use the original internal wiki, private contacts or employer documents.

**Keep private:** `.local/`, `.venv/`, `.env`, credentials, chats, backups and
used knowledge folders. The allowlisted builder excludes these and verifies
the ZIP/site; review public content yourself before publishing.

## License and third-party rights

The application is offered under the [MIT License](LICENSE) for material
Piyush Pant has the right to license. The license does not grant rights to
third-party trademarks, logos or material. Before publishing, confirm you have
permission to distribute any Audi branding and any material derived from the
original project.

The general [guide](app/tools/web/pages/guide.html#how-it-works) and in-app
**About** explain the architecture, supported formats and limitations.
The showcase does not claim that its fictional workspace is real experience.
No deployment or push is performed by these commands.
