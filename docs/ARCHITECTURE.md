# ReelManch - Architecture

> How ReelManch is built. Why: [PRD.md](./PRD.md). Work items: [TASKS.md](./TASKS.md).

**Status:** agreed 2026-10-12. The queue with YouTube, Facebook, Instagram and Threads is built; parts marked
*(planned)* are not. Facebook, Instagram and Threads follow Meta's documentation and have not been tried on
a real account yet.

## 1. Shape

One Python package, two thin front ends, local storage:

```
            reelmanch CLI (click)        local web UI (React) → FastAPI (127.0.0.1)
                       \                         /
                        ▼                       ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ core     config.py (channels.yaml) · posts/ (post.yaml, slots, │
   │          ledger, queue) · edit/ (ffmpeg) · ai/                 │
   ├──────────────────────────────────────────────────────────────┤
   │ platform youtube/ · meta/ (facebook.py, instagram.py, threads):│
   │ modules   one publisher per platform, same shape               │
   └──────────────────────────────────────────────────────────────┘
        │ data dir (~/.reelmanch): reelmanch.db     │ media: the user's own folders
```

Rules that do not change: the CLI and API are dispatchers only (parse → look up → call one core
function → return). Business logic lives in core or a provider.

## 2. Concepts

| Concept | What it is | Example |
|---|---|---|
| **Account** | One connected platform identity, with its tokens | YouTube channel @mybrand; Facebook Page "My Brand"; Instagram @mybrand |
| **Profile** | A brand: a group of accounts posted to together, with a timezone and daily slots | `mybrand` = YouTube + Facebook + Instagram, slots 07:00/12:00/19:00 Europe/London |
| **Post** | One video and its texts, defined by `post.yaml` in the video's folder | `shorts/cabin-bag/post.yaml` |
| **Publication** | One post on one account: state, remote ID, publish time. The ledger. | cabin-bag → YouTube `abc123DEF45`, scheduled 13 Oct 19:00 |

**As built:** a channel in `channels.yaml` is the Profile and its YouTube Account in one
(`media_dir`, `timezone`, `slots`, credentials). Its optional `meta` block adds one Facebook Page
and the Instagram account linked to it. `ChannelConfig.platforms` says where it can post.

## 3. Storage

- **Data dir:** `REELMANCH_HOME`, default `~/.reelmanch/` (per user, outside any repo).
  A setup from when the app was called creator-ops keeps using its `~/.creator-ops/`, because an
  empty ledger could upload posts a second time.
- **`reelmanch.db` (SQLite, built):** the ledger - one row per (channel, post, platform).
  One file, no server, shared by the CLI and the web server; schema versions are applied in
  order from `posts/ledger.py` (`PRAGMA user_version`).
- **`quota.json` (built):** exhausted YouTube quota pools (`secret`, `quota`, `until`), so
  back-to-back CLI runs skip an exhausted Cloud project until midnight Pacific Time.
- **Credentials (built):** still `secrets/` + `channels.yaml` (client secret and token per
  credential profile, owner-only token files).
- *(planned)* A setup screen that stores app credentials (Google client JSON, Meta app) and
  tokens in the data dir instead, so nothing has to be saved into the repo folder by hand.
- **Meta credentials (built):** `secrets/meta_app.json` (the user's Meta app, one for all channels)
  and `secrets/meta_<channel>.json` (the Page token), owner-only like the others.
- **Media is not copied**: posts point at files in the user's own folders. The exception is the
  Upload screen and `post send`: `posts/uploads.py` keeps those as post folders in the data dir
  (key `@upload/<name>`) until no platform needs the file any more.

## 4. Posts and the queue

**`post.yaml`** (next to the video; paths relative to the folder):

```yaml
video: cabin-bag-music.mp4      # file for every platform unless `files` overrides it
files: { facebook: cabin-bag.mp4, instagram: cabin-bag.mp4 }   # e.g. without music
title: Will your cabin bag fit the airline limit? Check before you fly #Shorts
description: |
  ...
caption: ...                    # Instagram's text; default: the description, or the title
tags: [cabin bag, travel]
youtube: { category_id: "26", language: en, audio_language: en, playlist_id: null }
ai_label: false                 # every platform's AI disclosure
thumbnail: cabin-bag-thumbnail.png   # optional, set on upload
threads_text: ...               # Threads' text; default: the caption if it fits, or the title
platforms: [youtube, facebook, instagram, threads]   # default: youtube
collaborators: { instagram: [mybrand], facebook: ["1234567890"] }   # invited; default: nobody
notes: pinned comment to post by hand, etc. (ignored by the tool)
```

Validated by `posts/manifest.py` against YouTube's limits in `youtube/limits.py` (title 100 chars,
description 5000 bytes, tags 500 chars with quotes counted, no `<` `>`); every problem in a
batch is reported at once. Meta's limits on length, shape, size and format (`meta/limits.py`) are
checked by each publisher's `problems()` in the plan, so one platform can refuse a post that the
others take.

**Commands (built):** `post schedule <channel> <folders...> [--dry-run] [--start] [--yes]`,
`post status <channel>`, `post update <channel> <key>`, `post reschedule <channel> <key> <time>`,
`post adopt <channel> <folder> <video-id>`, `post forget <channel> <key>`, plus `videos update`
for direct edits by video ID; the web UI's Queue screen shows each post's title (from the
ledger, refreshed from YouTube, or read from `post.yaml` when missing) and lets you edit an
uploaded video inline. A post's key is its folder relative to the channel's `media_dir`. `post reschedule`
refuses the same times a batch would: under 15 minutes ahead, or a minute already taken in the
ledger or on the channel (the video being moved doesn't count).

**Videos already on YouTube** (`youtube/bulk.py`, the Videos screen, `videos bulk-edit`): reading
(`list_videos`), calculating (`apply_edit`) and sending (`save_change`) are separate steps, so the
user always confirms old and new values. A save sends only the changed fields together with the
values the user saw, and refuses if one of those has changed on YouTube since. Running out of
quota stops the batch (HTTP 429 in the API); any other refusal concerns one video. Publish times
come from `posts/queue.py` (`free_times`, `time_problems`), with the same rules as a new post.

**Scheduling a batch:**

1. Read each `post.yaml`; validate files exist and texts fit platform limits.
2. Skip any (post, account) pair the ledger already has, and any video file it already has
   under another folder name (compared by SHA-256). After renaming a folder, `post adopt` moves
   its ledger row to the new name.
3. Taken times = ledger + what each platform reports as scheduled. Give each post the next free
   slot in the profile's timezone, at least 15 minutes ahead.
   All platforms of a post share its slot.
4. Per platform: if it schedules natively (YouTube, Facebook) upload now with the publish time;
   if not (Instagram, Threads), or if it is too early for that (Facebook takes 29 days), record it as
   `queued` for the worker.
5. Write each result to the ledger as it happens: `uploading` before the upload starts, then
   `scheduled` with the video ID, or `failed` (nothing was created; retried next run). An
   upload that breaks off is resumed; if YouTube still doesn't confirm it, the row becomes
   `needs_check`. That row, or one left `uploading` by a crash, blocks re-upload until a human
   checks the channel and runs `post adopt` or `post forget`, or presses Resolve on the Queue
   screen.
   A failure stops the rest of that platform's posts, not the other platforms.

**One video now or later:** `queue.send()` is behind the Upload screen and `post send`. It uses the
same ledger, so a post that waits, fails or is unconfirmed shows up in Queue like any other.

**Several videos:** the Upload screen sends one request per video, one after the other, so each has its own
post folder, texts and ledger rows, and a failure leaves the others alone.

**Several channels:** `queue.send_all()` does the same for a post on each of several channels. Every
channel has its own post folder (`uploads.copy_post`, a hard link where possible) and its own ledger
rows. All of them are checked before anything is sent; after that a failure on one doesn't stop the
others. It refuses two channels that share an account (`Publisher.account`), which would get the video
twice. The playlist and the collaborators stay with the first channel.

**Worker** (`posts/worker.py`, every minute in `serve`, or `reelmanch worker --once`): sends the
`queued` posts that are due, and settles uploads that broke off by asking the platform (`look_up`).
Instagram gets its file up to 15 minutes early, so that it is processed by the set time. A failed
connection is tried again for 2 hours. A post more than a day late waits for the user. It sends a
file only if it is still the one the user approved (SHA-256). A run claims each row atomically, so
`serve` and a scheduled task can both be running.

**Copies:** Threads takes no file, only an address, so its Publisher says `copies = "instagram"`. The
queue then always sends it after the same post on Instagram, in the same round, and gives it that
post's ID. While Instagram's post waits or has failed, the Threads one waits too; without one it
fails. A post can't list Threads without Instagram.

**Windows task** (`posts/wake_task.py`, untested on a real PC): one Task Scheduler task with a
trigger at each waiting post's time and permission to wake the PC. `sync()` rewrites it whenever
the queue changes.

**Publication states:** `queued -> uploading -> scheduled -> published`, plus `uploaded` (on the
platform but not visible: a private YouTube video, or a Reel still being processed), `failed`
(nothing was created), `needs_check` (it may or may not be there) and `cancelled`. "Late" is not a
state: it is `published_at` or now compared with `publish_at`. `upload_id` is saved before a Reel is
published, so that Meta can be asked about it afterwards.

## 5. Providers

Each platform is a module with the functions of `Publisher` (`publisher.py`), so the queue never
knows platform details. `youtube/publisher.py` is the first; `posts/queue.py` lists them in
`PUBLISHERS`. Functions are added to `Publisher` when the queue needs them. The full picture,
including what Facebook and Instagram will need:

| Concern | YouTube | Facebook | Instagram |
|---|---|---|---|
| Connect | Google OAuth (installed app) | the user's Meta app + a token from Graph API Explorer -> long-lived Page token (`meta/accounts.py`) | through the Page it is linked to |
| `publish` | `videos.insert` + `publishAt` | `video_reels` start -> upload -> finish | resumable container -> poll -> `media_publish` |
| `schedules` | yes | yes (10 min - 29 days) | no: the worker |
| `reschedule` | `videos.update` (status round-trip) | only while it waits here; then in Meta Business Suite | only while it waits here |
| `traceable` | no: a person has to look | yes, by the video ID | yes, by the container, then the account's media |
| limits | quota units, 2 projects fallback | 30 Reels / 24 h | read from `content_publishing_limit` before each post |

Sources, checked 2026-12-26: Meta's [Reels publishing](https://developers.facebook.com/docs/video-api/guides/reels-publishing/)
and [Instagram content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/).
Posts of an unpublished Meta app are [only visible to people with a role on it](https://developers.facebook.com/documentation/development/build-and-test/app-modes).

**Collaborators** (checked 2026-12-26): Instagram takes up to 3 usernames in the container's
[`collaborators`](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media).
Facebook takes `POST /{video-id}/collaborators` with another Page's ID as `target_id`, up to
[10 a day](https://developers.facebook.com/docs/video-api/guides/reels-publishing); it is called after the
Reel is posted or scheduled, so a refused invitation leaves the post alone and shows as a warning.

**Threads** (`meta/threads.py`) has its own API host, app secret and token
([Threads posts](https://developers.facebook.com/docs/threads/posts),
[tokens](https://developers.facebook.com/docs/threads/get-started/long-lived-tokens), checked
2026-12-26). `publish` makes a container with Instagram's `media_url`, polls it, then
`threads_publish`; the steps shared with Instagram are in `meta/containers.py`. The token lasts 60
days and the worker renews it; the app secret is used once and not saved.

**Unchecked** until the first real test: whether collaborator invitations arrive (also from an app that
isn't published), how Instagram answers a wrong username, whether the Page ID that connecting saves is the
"delegate Page ID" Facebook wants for an invitation, whether Threads accepts Instagram's `media_url`, whether
one Meta app can hold the Threads use case next to the other two, whether Pages in a business
portfolio are only listed with `business_management`, the
`facebook.com/reel/<id>` address, and what happens to the connection when Meta's 90-day data access
ends. All calls to Meta go through `meta/client.py` and its `VERSION`.

Reference implementations to learn from (design only; Postiz is AGPL, so no code is copied):
Postiz providers for the Meta flows, Buffer/Postiz "slots + queue" for scheduling.

### AI providers

`ai/` returns text and nothing else. A feature module (`replies.py`, `details.py`, `clips.py`)
writes the instructions and checks the answer; `ai/providers.py` finds a provider that answers.

- **Settings are environment variables from `.env`**, read on every call. `AI_PROVIDERS` limits
  and orders the providers; left out, each one that is set up is tried in turn.
- **Two ways to ask:** the Claude Code CLI, and the chat completions protocol that Gemini,
  OpenAI, Groq, OpenRouter, Ollama and LM Studio all accept. A new provider of the second kind
  is one entry in `PROVIDERS`.
- **Answers are not trusted.** A model picks numbered caption lines, and the times come from the
  captions; texts are cut to YouTube's limits; unusable parts are dropped.
- **No guessing about uploaded videos.** `suggest_for_video` writes only from the video's captions
  (`youtube/captions.py`), current text, the user's notes and attached files. With under 20 words, or if the model
  says it lacks facts, it raises `NotEnoughError`. Numbers and links that the source doesn't have
  are returned as `unconfirmed`; names can't be checked that way, so a person approves each one.
- **Attached files** (`ai/attachments.py`) become plain text, and images go to the model as they
  are. An unreadable file is an error that names it. The model must say what each image shows: that
  is returned as `images` for the user to check, and without it there is no suggestion, because a
  text-only model may ignore an image. A number seen only in an image stays `unconfirmed`. Files
  attached for several videos come with an instruction to use only what is about the video at hand.

## 6. Web UI

Same React app. **Queue** (built): the channel's publications with their times and links,
as a list or a week, read from the ledger and refreshed
from the platform on request. **Add posts** schedules new post folders with the same `plan()` and
`schedule()` as the CLI, and uploads only the plan the user confirmed; **Resolve** is `adopt` and
`forget`. **Admin** (built): adds, edits,
reorders and removes channels in `channels.yaml` and signs them in to Google. `config.py` edits
the file as text, so the user's comments stay, and only replaces it once the result loads as
exactly the intended channels. *(planned)* **Setup** (guided app creation) and move/cancel from the Queue screen.
Existing screens stay. UI rules: [DESIGN.md](./DESIGN.md).

## 7. Security

Unchanged and extended: server binds `127.0.0.1` (a `--host` other than that needs an explicit
flag and a login, *later*) and answers only requests whose `Host` and `Origin` are local
(`api/main.py`); tokens owner-only in the data dir; no telemetry; scopes are the
minimum each feature uses; uploads private/scheduled by default; AI text never auto-posted.

## 8. Distribution *(planned)*

`pipx install git+https://github.com/<owner>/reelmanch` (later PyPI), needs Python 3.11+ and
ffmpeg on PATH; the built web UI ships inside the package. A Docker image is optional, later.
CI (GitHub Actions): ruff, mypy, pytest on push.
