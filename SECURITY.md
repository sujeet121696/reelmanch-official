# Security model

This is a personal automation tool holding OAuth credentials for real channels.
This file states the guarantees in place and the ones that are your responsibility.

## What's enforced by the code/repo

- **Secrets never enter git.** `secrets/` (client secrets, cached tokens),
  `channels.yaml` (real paths/channel keys), and `.env` (AI provider keys, if you
  use any) are gitignored, plus a defense-in-depth rule matching
  credential-shaped filenames anywhere in the tree, in case a future module
  writes one outside `secrets/` by mistake. Check it on your own clone with
  `git status --ignored`: they should be listed as ignored, never as
  untracked or staged.
- **Commits are scanned for secrets.** A gitleaks pre-commit hook
  (`.pre-commit-config.yaml`, enabled with `pre-commit install`) blocks a
  commit that contains a key or token, and CI scans the full history on
  every push and pull request.
- **Claude Code can't open `secrets/` or `.env`** in this repo:
  `.claude/settings.json` denies reading or editing them. It is a guard rail
  against accidents, not a lock - the files are still plain files on disk.
- **Dependabot** (`.github/dependabot.yml`) opens weekly update pull requests
  for pip, npm and GitHub Actions dependencies.
- **AI-drafted content is never auto-posted.** `ai/` only returns suggested
  text — it has no access to any platform API, and only uses
  the Claude Code CLI if it is installed, and providers you set up in `.env`. `comments
  review` always shows you the exact text before anything is posted, and only
  posts on an explicit accept.
- **Token files are written owner-only (`chmod 600`)** immediately after
  caching, best-effort (no-op on filesystems without POSIX permission bits).
- **YAML is parsed with `yaml.safe_load`**, never `yaml.load` — a malformed or
  hostile `channels.yaml` can't execute arbitrary Python via YAML tags.
- **No secret ever reaches stdout, logs, or an exception message.** Errors
  report file *paths*, never file contents.
- **Uploads default to `--privacy private`** — a scripting mistake can't make
  a video public by accident.
- **OAuth scopes are exactly what this tool's features need**
  (`youtube.upload` for uploading, `youtube` for thumbnail/playlist
  management, `youtube.force-ssl` for reading/replying to comments,
  `yt-analytics.readonly` for the analytics summary) — not broader
  account-management scopes than the code actually exercises.
- **The web UI's server binds `127.0.0.1` only** (`reelmanch serve`) — never
  reachable from another device or the internet. CORS is only opened for
  `localhost:5173` (Vite's dev server), and only matters during frontend
  development; the production path (built UI served from the same FastAPI
  process) makes no cross-origin request at all.
- **Other websites can't use that server.** Binding to `127.0.0.1` doesn't stop
  a page open in your browser from sending it requests: a form post needs no
  CORS permission, and DNS rebinding can make another site look local. So
  `api/main.py` refuses any request whose `Host` isn't `127.0.0.1` or
  `localhost`, or whose `Origin` (when the browser sends one) isn't a local
  page. Uploaded file names are cut to their last part, so a name like
  `../x` can't write outside the upload's temp folder. Re-check:
  `pytest tests/test_api.py`.
- **The server never opens a Google sign-in page.** If a token is missing or
  revoked, a request answers with "run `reelmanch auth ...`" instead of
  starting the browser consent flow mid-request.
- **Untrusted text never reaches a shell.** A YouTube comment is
  attacker-controlled input — `ai/providers.py` sends it to the Claude Code CLI via
  **stdin**, never as a command-line argument, so it can't be interpreted as
  shell syntax. On Windows, it also resolves past the `claude.cmd` npm
  shim to the real `claude.exe` underneath and calls that directly — no
  `cmd.exe` in the picture at all in the common case (falls back to routing
  through `cmd.exe`, with only fixed strings on that command line, if the
  real exe can't be found). Follow this precedent for any future subprocess
  call that includes user- or internet-sourced text.
- **A comment can't make Claude Code read or run anything.** A comment can
  still carry instructions, so `ai/providers.py` runs `claude -p --tools ""
  --strict-mcp-config` (no built-in tools, no MCP servers) from an empty
  temp folder: it can only write the draft, and you approve every draft
  before it posts. Re-check: `pytest tests/test_ai.py`.
- **`edit/`'s subprocess calls follow the same rule** (`clips.py`'s ffmpeg,
  `silence.py`'s auto-editor): always a list of arguments, `shell=False` (the
  default) — filenames and time strings are never concatenated into a shell
  command string.
- **Subprocess text output always specifies `encoding="utf-8",
  errors="replace"`**, never bare `text=True`. Windows' default text-mode
  encoding is the console's ANSI codepage, which can't represent Hindi
  script or emoji — the actual content this tool handles — and crashes
  instead of raising a catchable error. Applies to `ai/providers.py`, `edit/clips.py`,
  `edit/silence.py`.
- **Uploaded files are kept in the data dir (`uploads/`) only until every platform has them**
  (`posts/uploads.py`). A scheduled Instagram post keeps its file until it is sent or removed
  from the queue.
- **Meta tokens go in the `Authorization` header, never in a URL**, except where Meta's token
  exchange only takes parameters, and error messages never contain one (`meta/client.py`).

## Your data

- **Kept on your machine:** `channels.yaml` and `secrets/` (in your clone), the
  ledger `~/.reelmanch/reelmanch.db` (or `REELMANCH_HOME`), and the web
  UI's own choices, such as the theme, in the browser's `localStorage`.
- **Sent elsewhere:** YouTube Data and Analytics API calls, and calls to Meta's Graph API for
  channels you connect to Facebook, with your own credentials; and, only when you ask for a suggestion, the comment, captions,
  notes or files you attached (on the Videos screen also the video's captions and current text) to your AI
  provider (Claude Code, or one set in `.env`). If it fails, the next
  provider you set up gets the same; `AI_PROVIDERS` limits which ones. With
  `AI_PROVIDERS=local` the text only goes to `LOCAL_AI_URL`. The Comments
  screen's video preview is a YouTube embed, so it loads from youtube.com,
  and the Videos screen loads thumbnails from i.ytimg.com.
- **To remove it all:** delete those files and folders, then remove the app's
  access to your Google Account
  ([Google's steps](https://support.google.com/accounts/answer/13533235)).

## Your responsibility

- **Keep your own `channels.yaml`, `secrets/` and video folders out of any
  repo or fork.** They're gitignored here; keep it that way in your copy.
- **Check your git identity before committing** (`git config user.name` /
  `user.email`), e.g. GitHub's noreply address if you don't want your email
  in public commit history.
- **Don't move `client_secret.json` or token files out of `secrets/`** — that's
  the one directory every ignore rule and the owner-only permission fix
  assumes they live in.
- **Treat a token file like a password.** Anyone who copies
  `secrets/token_<channel>.json` can act as that channel until you revoke
  the app's access in your Google Account's third-party connections
  ([Google's steps](https://support.google.com/accounts/answer/13533235)) or
  delete the file and re-authorize.
- **The same goes for `secrets/meta_app.json` and `secrets/meta_<channel>.json`** (your Meta app's
  secret and a Page token). To revoke them, disconnect in Admin and remove the app under Business
  Integrations in your Facebook settings.
