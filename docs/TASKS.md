# ReelManch - Tasks & Progress

> A running backlog that tracks status only.
> Why: [PRD.md](./PRD.md). How: [ARCHITECTURE.md](./ARCHITECTURE.md). UI: [DESIGN.md](./DESIGN.md).

**Last updated:** 2026-12-27

## How to use this file

- One line per task: a checkbox, a **short title**, then a one-line detail.
- Move a task between sections as its status changes. Don't duplicate it.
- When a task ships, tick it and move it to **Done**. Delete stale ideas.
- Each phase is finished and checked (tests, a real run) before the next starts.

---

## 1. In progress

- [ ] **First real test of Threads** (owner): one video to Instagram and Threads, to see whether Threads accepts Instagram's address
- [ ] **First real test of Facebook and Instagram** (owner): connect, `post send` one video, and open both posts while signed out

## 2. Next up (open-source redesign, in order)

### Phase 0 - make it a public project
- [x] **Licence file**: Apache-2.0 (official text, `LICENSE`; declared in `pyproject.toml`)
- [x] **Personal-data audit** of tracked files (history: publish as one fresh first commit, owner's step)
- [x] **CLAUDE.md as a short entry point** linking `docs/`; coding rules moved to `docs/RULES.md`
- [x] **README for outsiders**: open-source intro, status, add-music / reschedule / AI label, docs + licence
- [x] **CONTRIBUTING.md + CI** (`.github/workflows/ci.yml`: ruff, mypy, pytest on 3.11-3.13 with ffmpeg; web lint + build)
- [x] **Secure-by-default repo** (2026-10-13): gitleaks pre-commit hook + CI job (history scanned clean), Dependabot, Claude Code deny rules for `secrets/` and `.env`
- [ ] **Publish** (owner): new public repo from one fresh first commit; check CI goes green there
- [ ] **After publishing** (owner): check GitHub secret scanning + push protection are on; protect `main` (pull request + green CI to merge)

### Phase 1 - store + posting queue (YouTube)
- [x] **Channel slots/timezone/media_dir** in `channels.yaml` (step 1, done 2026-10-12)
- [x] **SQLite ledger** in the data dir (`posts/ledger.py`, versioned schema); channel settings stay in `channels.yaml`
- [x] **`post.yaml` loader + validation** against YouTube's documented limits (`posts/manifest.py`)
- [x] **Slots: next free time** (channel timezone, ledger + channel's scheduled times, 15-min lead)
- [x] **`post schedule` (dry run, confirm) / `status` / `reschedule` / `adopt` / `forget`**
- [x] **Adopted existing uploads** into the ledger (checked on a real channel: re-run skips them)
- [x] **Queue screen** in the web UI (read-only list, refreshed from YouTube)
- [x] **Review fixes (2026-10-12)**: upload exactly the confirmed plan; atomic ledger claim (no double upload from two runs); `adopt` never marks a private unscheduled video published; `status` flags videos unscheduled in Studio; `platforms: youtube` without brackets
- [x] **Review fixes (2026-10-13)**: `post reschedule` checks lead time and slot clashes; stuck `uploading` rows show what to do; `.gitattributes` keeps LF
- [x] **Review fixes (2026-12-25)**: local server refuses other sites (Host + Origin check) and keeps uploads in their temp dir; Claude CLI drafts with no tools; exhausted quota project retried after an hour; apostrophes in ffmpeg filter paths; server asks for `reelmanch auth` instead of opening a browser
- [x] **Safe posting base (2026-12-25)**: interrupted uploads resume; an unconfirmed one becomes `needs_check` instead of being uploaded again; quota tracked separately for uploads, other calls and Analytics until midnight Pacific; the queue reaches platforms through `publisher.py`
- [x] **Renamed folders (2026-12-25)**: the ledger keeps each video file's hash, so a renamed or copied folder is not uploaded twice
- [ ] **Cancel a scheduled post** (back to private, no publish time)

### Phase 2 and 3 - Facebook Page Reels, Instagram Reels, worker
- [ ] **Owner setup**: Facebook Page, Instagram Business/Creator linked to it, Meta developer app - user action
- [ ] **Try the Windows task on a real PC**, including waking it from sleep
- [ ] **cron / launchd install helper** for `worker --once`

### Phase 4 - packaging
- [ ] **pipx install from GitHub** with the built web UI inside the package
- [ ] **Setup screen**: guided Google project + Meta app creation for new users

## 3. Blocked

_None._ (Facebook was blocked on App Review; for a user's own Page, Standard Access is enough,
per Meta's Instagram platform overview and app-modes docs, checked 2026-10-12.)

## 4. Ideas / later

- [ ] **Hosted multi-user version** - out of scope for now (PRD §6).

---

## 5. Done

### YouTube
- [x] **Upload**: resumable upload, thumbnail, playlist, scheduling, private by default
- [x] **Auth**: per-channel OAuth token cache
- [x] **Right channel check**: `reelmanch auth` shows which YouTube channel a sign-in is for; an optional `channel_id` refuses any other
- [x] **Quota fallback**: switches to a second credential profile when the daily quota runs out (`with_fallback()`)
- [x] **Comments**: list, per-channel unanswered scan, AI-drafted replies with human approval, then post
- [x] **Analytics**: channel-level views, watch time and subscribers

### Facebook and Instagram (built 2026-12-26 from Meta's documentation, not yet tried on a real account)
- [x] **Connect** a Page and its Instagram account with the user's own Meta app, in Admin and with `meta app` / `connect` / `status` / `disconnect`
- [x] **Facebook Reels**: now or scheduled by Facebook; checked for length, shape and size first
- [x] **Instagram Reels**: posted at their time by the worker, in `serve` or a Windows task that can wake the PC
- [x] **One post, several platforms**: same time, its own state per platform, a failure on one leaves the others alone
- [x] **Upload, Queue, Add posts and Admin** show every platform; Upload keeps its posts in the queue
- [x] **Threads** (2026-12-26): connect, renew, and post right after Instagram with Instagram's copy of the video
- [x] **Several channels** (2026-12-26): one upload to more of the user's channels, only the ones ticked
- [x] **Several videos in one upload** (2026-12-26): each its own post, with its own texts, time and result
- [x] **Collaborators** (2026-12-26): invite accounts to share an Instagram or Facebook Reel; not yet tried on a real account
- [x] **One Page per channel** (2026-12-26): Admin never picks a Page by itself, and warns when two channels share one
- [x] **Prepare for Reels** in Edit (was Make vertical): upright .mp4 in a format Meta takes

### Edit
- [x] **Clips**: trim, concat and burned-in captions (ffmpeg)
- [x] **Silence cut**: auto-editor wrapper
- [x] **Edit fixes (2026-12-25)**: silence-cut and captions work with the package versions a fresh install gets; joining converts clips that differ; portrait phone videos can be captioned; an edit never writes onto its own input
- [x] **Music, vertical and thumbnail**: in the CLI and on the Edit screen
- [x] **Captions**: local transcription to SRT (faster-whisper, optional extra)

### AI suggestions
- [x] **Choice of provider**: Claude Code, Gemini, OpenAI, Groq, OpenRouter or a local model, set in `.env` (2026-12-25)
- [x] **Video details**: titles, description, tags and chapters from captions or notes, in CLI and Upload screen
- [x] **Language of suggestions** (2026-12-25): English, Hindi, Hinglish or the same as the video
- [x] **Reference files** (2026-12-25): attach PDF, Word, text, captions or images to Suggest with AI, one video or many; the user sees what the AI saw in each image
- [x] **Find clips**: 15-60 second moments for Shorts from captions, cut from the Edit screen

### Interfaces
- [x] **Skeletons while loading** (2026-12-27) on every screen that reads data, in the shape of what is coming, so nothing jumps
- [x] **Long lists load as you scroll** on Videos, its review and Queue, and the bar for picked videos stays in view (2026-12-25)
- [x] **Rows open on click** on Videos, Queue and Admin, and **Copy links** for the ticked videos (2026-12-25)
- [x] **Choosing a thumbnail** (2026-12-25): on Videos, an image or a frame of the video file, with old and new in the review; on Edit, click one of 12 frames
- [x] **App redesign** (2026-12-25): menu in the order of the work, screen buttons in one place, a bar that keeps the last step to YouTube in view, Upload in numbered steps, four screens and More on phones
- [x] **Clearer Videos screen** (2026-12-25): bulk actions on top of the list, a progress bar while AI writes or changes are saved
- [x] **Icons for common actions** (2026-12-25), with the name on hover; explanations moved behind info icons
- [x] **Search and filters** (2026-12-25) on Videos (visibility, missing details) and Queue (status)
- [x] **Videos screen** (2026-12-25): change title, description, tags and category of any uploaded video, one or many, by hand or AI-suggested from its captions, with an old/new review before saving; schedule private videos into the channel's free posting times; `videos list`, `bulk-edit`, `schedule` and `suggest` in the CLI
- [x] **Queue from the web UI** (2026-12-25): pick post folders, confirm the plan, upload; link or drop a post whose upload was never confirmed
- [x] **Simpler screens** (2026-12-25): Admin is one line per channel with details under Edit; Help shows one topic at a time; Upload remembers details per channel; Analytics opens with 28 days
- [x] **Shown name is ReelManch** (2026-12-25), set in one place
- [x] **Labels on the field border** (2026-12-25): every input shows its label on the top line of its box and explains itself behind an info icon
- [x] **Screen addresses** without `#` (`/admin`, `/help/ai`); old ones still open the right screen
- [x] **Sign-in status** in Admin, checked with Google
- [x] **Help screen** (`/help`): short steps for each screen; Upload and Queue share one set of video fields, with YouTube categories and more languages
- [x] **Admin screen**: add, edit, reorder, remove and sign in channels from the web UI; first is the default
- [x] **Nothing personal built in**: a new setup starts from Admin with no file to edit, and the default timezone is the computer's
- [x] **Clear message for an old copy still running** (2026-12-25): `serve` stops if its port is taken, and a crash in one screen no longer blanks the whole app
- [x] **Web UI redesign**: sidebar with one channel picker, upload summary and preview, queue week view, phone layout; replies pinned to their channel, uploads no longer block other screens
- [x] **Theme switch**: System / Light / Dark in the web UI header, dark tokens AA-checked
- [x] **CLI**: `reelmanch` click commands
- [x] **Web UI**: React/Vite with Upload, Queue, Videos, Comments, Edit, Analytics, Admin and Help screens
- [x] **Server**: `reelmanch serve` serves the API and UI on `127.0.0.1:8787`
- [x] **`npm run local`**: package install, CI's lint, type checks, tests and web build in one command, then starts the app
- [x] **`publish-video` skill**: takes a raw video to a scheduled upload in one pass
