# ReelManch - Coding and workflow rules

> Rules every change follows. Why the product works this way: [PRD.md](./PRD.md).
> How it is built: [ARCHITECTURE.md](./ARCHITECTURE.md).

## Structure

- **`cli.py` stays thin.** Every command is: parse args → look up `ChannelConfig` → call one
  function in a module → print result. If a command starts accumulating logic beyond that, the
  logic belongs in the module it's dispatching to.
- **`api/main.py` follows the same thin-dispatcher rule exactly:** a route is parse request →
  `get_channel` → call one platform function → return JSON. New UI-facing capability means one
  new endpoint calling one existing (or new) platform function - never business logic inline in
  a route handler.
- **One `ChannelConfig` per channel, used by every platform module.** A channel's
  identity/credentials are defined once in `channels.yaml`; adding a new platform or capability
  means adding a new module that takes a `ChannelConfig`, not reshaping `config.py`.
- Every function that touches a channel takes a `ChannelConfig`, never a raw channel key
  string - resolve the key to a config once at the CLI boundary (`config.get_channel`), pass the
  object down.
- Raise `ConfigError` (not a bare exception) for anything wrong in `channels.yaml` - `cli.py`
  catches it and turns it into a clean `click.ClickException` instead of a stack trace.

## Safety

- Uploads default to `privacy_status="private"` - never change that default; it's a deliberate
  safety net against accidental public publishes.
- AI-drafted content (comment replies, and anything future) is ALWAYS a suggestion shown to a
  human before it goes anywhere public - `ai/` never calls a platform API itself, only returns
  text. Never wire a draft function directly into an auto-post path.
- The FastAPI server binds `127.0.0.1` only (see `reelmanch serve` in `cli.py`) - it handles
  real OAuth tokens and shells out to a local CLI; never expose it on `0.0.0.0` or a public
  interface.
- Nothing under `secrets/`, and no real `channels.yaml`, ever gets committed - both are
  gitignored. If a new module needs a new secret file, put it under `secrets/` and reference it
  from `channels.yaml`, following the existing `client_secret` / `token_file` pattern.
- No personal data in tracked files: examples and tests use made-up channels (`my-channel`,
  `mybrand`), never a real channel name, path, video ID or email. That includes `.gitignore`:
  an ignore rule that names the owner's own files or channels goes in `.git/info/exclude`
  (local, never pushed). The old git history does contain real names, so the public repo
  starts from one fresh first commit.

- Every AI call goes through `ai/providers.py` (`complete` or `complete_json`), so choosing a
  provider keeps working everywhere. Treat the answer as untrusted input: check it against the
  platform's limits, and never take a time, ID or link from it.

## Platform APIs

- A channel's `ChannelConfig.credentials` is a tuple of `CredentialProfile` (label,
  client_secret, token_file), not a single credential - a channel can list a fallback profile
  from a *second Google Cloud project* so `youtube/client.py`'s `with_fallback()` helper can
  retry with it when the primary's daily quota is exhausted (quota is per-project, not
  per-token - see `channels.example.yaml`'s fallback section). `with_fallback()` takes an
  optional `service`/`version` so it works for any Google API client, not just `youtube` v3
  (`analytics.py` passes `youtubeAnalytics`/`v2`). Every function in `upload.py`,
  `comments.py`, and `analytics.py` that calls a Google API goes through it rather than building
  its own `build(...)` client directly - keep new API-calling functions consistent with that, or
  they won't get fallback for free. Google counts uploads apart from other Data API calls, so
  `videos.insert` passes `quota="upload"`; a call with its own daily quota needs its own name.
- A YouTube `videos().update` replaces a whole part (`snippet`/`status`) with whatever is sent.
  Read the video first and send its other fields back (`upload._kept_status`);
  `containsSyntheticMedia` can't be read back, so callers must pass it.

## Posting queue

- Anything that uploads in a batch goes through `posts/queue.py` and the ledger: record the row
  before the upload starts and update it as soon as the platform answers, so a crash or retry
  can never upload a post twice. Only record `failed` when the platform certainly created
  nothing, because failed posts are uploaded again; if in doubt, raise `OutcomeUnknownError`
  (`needs_check`). Never delete or rewrite ledger rows silently; `post forget` is
  the human's call.
- Every path that sets a publish time (`plan`, `reschedule`, anything later) applies the same
  checks: at least `slots.MIN_LEAD` ahead, and no minute already taken in the ledger or on the
  channel.

- `posts/queue.py` never names a platform outside `PUBLISHERS`. Platform details go in that
  platform's `publisher.py`, which raises the errors in `reelmanch/publisher.py`.

## Editing (ffmpeg)

- `edit/` needs `ffmpeg` on PATH (external binary, not a pip package) - `edit/clips.py`'s
  `_require_ffmpeg()` gives a clean `EditError` with an install hint rather than a raw "file not
  found" if it's missing. Every new edit function should route ffmpeg calls through
  `_run_ffmpeg()` (or the same pattern) so that stays true everywhere.
- `edit/captions.py` needs the optional `captions` extra (`pip install -e ".[captions]"`) -
  faster-whisper pulls in a real ML runtime (ctranslate2), kept out of the base install. It
  fails with a clean `EditError` (not an ImportError) if that extra isn't installed.

## Windows text encoding

- **Never use `subprocess.run(..., text=True)` without also passing `encoding="utf-8",
  errors="replace"`.** Without it, Windows decodes subprocess output using the console's ANSI
  codepage (cp1252) - a real bug hit in production: it crashed on ffmpeg/auto-editor's own UTF-8
  output, and would raise `UnicodeEncodeError` writing Hindi text or emoji to a subprocess's
  stdin. Every subprocess call that touches text follows this (`ai/providers.py`, `edit/clips.py`,
  `edit/silence.py`) - keep it that way for any new one.
- **Stick to plain ASCII in `click.echo()` output** (a hyphen `-`, not an em dash) - the same
  console codepage issue mangles printed output into `?` on some terminals. Also applies to text
  that came *from the API*: `comments scan` crashed outright printing a video title containing
  emoji on a cp1252 console; strip non-ASCII from any API-sourced string before echoing it
  (`text.encode("ascii", "ignore").decode("ascii")`).

## Workflow

- Before finishing a change: `ruff check .`, `mypy src api`, `pytest` all pass; rebuild the UI
  (`cd web && npm run build`) if anything in `web/src` changed.
- The gitleaks pre-commit hook stays on (`pre-commit install`); never skip it with
  `--no-verify`. If it flags a real secret, remove it and rotate the key - deleting it in a
  later commit doesn't take it out of the history.
- Don't loosen `.claude/settings.json`'s deny rules on `secrets/` and `.env`.
- Every claim in the docs (README, SECURITY.md, docs/) must be checkable and stay true: a
  platform limit or setting links its source, and "verified" statements say how to re-check
  them. When unsure, say it is unchecked rather than guess.
- Text files use LF line endings (`.gitattributes`). On Windows, Python's `write_text()`
  writes CRLF unless you pass `newline="\n"`.
- Keep `docs/` current in the same change: a new module goes in ARCHITECTURE.md, a shipped task
  moves to Done in TASKS.md, a UI decision goes in DESIGN.md.
