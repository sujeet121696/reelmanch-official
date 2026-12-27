# ReelManch

Open-source tool for creators who publish video: **edit → upload and schedule → reply to
comments → check stats**, for as many YouTube channels as you run, from one CLI or a local web
UI. It also posts Reels to your Facebook Page, Instagram and Threads.

It runs on your own computer with your own accounts and your own (free) Google API project.
There is no hosted service, no sign-up and no shared key: your tokens are stored only on your
machine and sent only to the platforms' own APIs. Every
channel is configured in your own `channels.yaml` (gitignored); nothing about a specific
channel is hardcoded.

## Status

| Feature | State |
|---|---|
| Upload one or more videos to a channel (+ scheduled publish, related-video link) | ✅ built |
| Read & reply to comments (AI-drafted, you approve), channel-wide scan | ✅ built |
| Web UI (React) — upload, posting queue, videos, comments (with video preview), edit, analytics, admin, help | ✅ built |
| Trim/join clips, auto silence-cut, Whisper captions, add background music (ffmpeg) | ✅ built |
| Change uploaded videos, one or many: title, description, tags, category (by hand or AI-suggested, you approve), publish times; reschedule, AI-generated label | ✅ built |
| Analytics (views, watch time, subscribers) | ✅ built |
| Multi-credential quota fallback (separate Google Cloud project per channel) | ✅ built |
| Posting queue: daily slots, no duplicate uploads, status (CLI + web) | ✅ built |
| Facebook Page Reels, Instagram Reels and Threads, now or scheduled | 🧪 built, not yet tried on a real Meta account |

## Setup (one-time)

```console
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Build the web UI once with `npm run build` (see [web UI](#feature-web-ui)), start it with
`reelmanch serve`, and open **Admin**:

1. **Add a channel.** A name is enough. The video folder and daily posting times are only for
   the posting queue. The timezone starts as your browser's.
2. **Save your Google OAuth client file** where Admin tells you to. Create it in **Google Cloud
   Console**: enable the *YouTube Data API v3* and the *YouTube Analytics API*, then **APIs &
   Services → Credentials → Create Credentials → OAuth client ID → Desktop app**, and download
   the JSON. One client works for all your channels.
3. **Sign in with Google** and pick the account and channel. Admin shows which YouTube channel
   you got; confirm it, and the app refuses a sign-in for any other.

You can change, reorder or remove channels there later. The first channel is the default.

**Without the web UI:** copy `channels.example.yaml` to `channels.yaml`, edit it, and run
`reelmanch auth <your-channel-key>` once per channel. Both ways use the same file.
`channels.yaml` and everything under `secrets/` are gitignored: never commit them (see
[SECURITY.md](./SECURITY.md)).

**Optional — quota fallback per channel:** if a channel does a lot of
uploading and might hit YouTube's daily API quota, give it a second
credential from a *separate* Google Cloud project (its own independent
quota pool). See the commented walkthrough in `channels.example.yaml`, then:
```console
reelmanch auth <your-channel-key> --profile fallback
```
Any channel with a `credentials:` list (instead of flat
`client_secret`/`token_file`) automatically retries on the next profile
whenever one hits `quotaExceeded` — across uploads, comments, and
analytics alike. No fallback configured just means no retry, same as before.

## Feature: upload a video

```console
reelmanch upload <your-channel-key> "D:\videos\episode-01.mp4" ^
  --title "Episode 1" ^
  --description "..." ^
  --tags "comedy,shorts" ^
  --privacy unlisted ^
  --thumbnail "D:\videos\episode-01-thumb.png"
```

| Option | Default | Notes |
|---|---|---|
| `--title` | *(required)* | |
| `--description` | empty | |
| `--tags` | empty | comma-separated |
| `--category-id` | `24` (Entertainment) | see YouTube's `videoCategories.list` for others |
| `--privacy` | `private` | `private` / `unlisted` / `public` — defaults private so a scripting mistake can't go public |
| `--thumbnail` | none | path to an image file |
| `--playlist-id` | none | adds the upload to that playlist |
| `--schedule` | none | ISO 8601 datetime with timezone, e.g. `2026-09-20T18:30:00+05:30` — uploads as private and YouTube auto-publishes it at this time (overrides `--privacy`) |
| `--related-video-id` | none | link to another of your own videos (bare ID or full URL) — added as a line at the top of the description, e.g. a Short linking to its full episode. Cards/end screens aren't settable via the API at all (Studio-only), so this is the closest equivalent |
| `--paid-promotion` | off | Studio's "Paid promotion" toggle |
| `--made-for-kids` | off | Studio's "made for kids" answer |
| `--synthetic-media` | off | Studio's "Altered or synthetic content" disclosure — realistic AI content only (a real person appearing to say/do something they didn't), not stylized/cartoon content |
| `--language` | none | title/description language, BCP-47 (e.g. `hi`) |
| `--audio-language` | none | video's spoken-audio language, BCP-47 (e.g. `hi`) |

```console
reelmanch channels   # list channels configured in channels.yaml
```

**After uploading:**
```console
reelmanch videos reschedule <your-channel-key> VIDEO_ID 2026-09-21T19:00:00+05:30 --no-synthetic-media
reelmanch videos ai-label <your-channel-key> VIDEO_ID   # or --all; --off removes it
```
`reschedule` only moves videos that are still private and scheduled. It sends the video's
other status settings back unchanged, and needs `--synthetic-media`/`--no-synthetic-media`
because YouTube never returns that setting on a read.

### Change details of many videos

On the **Videos** screen, tick videos, change them together or ask AI for suggestions, compare old
and new, then save. Nothing reaches YouTube before that. The same from the command line:

```console
reelmanch videos list <your-channel-key>
reelmanch videos bulk-edit <your-channel-key> VIDEO_ID VIDEO_ID --find "Old name" --replace "New name" --dry-run
reelmanch videos bulk-edit <your-channel-key> --all --add-to-description "Shop: https://example.com" --add-tags "travel, bags"
reelmanch videos schedule <your-channel-key> VIDEO_ID VIDEO_ID --no-synthetic-media --dry-run
reelmanch videos suggest <your-channel-key> VIDEO_ID details.yaml --notes "What the video shows" --attach script.docx --attach photo.jpg
```

`bulk-edit` prints every old and new value and asks before it changes anything. `schedule` gives
private videos the channel's next free posting times (`slots`), in the order given, and asks too;
YouTube refuses it for a video that was public before. `suggest` only
writes a file. It uses the video's captions on YouTube, its current text, your notes and
attached files, and stops if they say too little.

Each save costs 52 [quota units](https://developers.google.com/youtube/v3/determine_quota_cost)
and reading captions 250, of YouTube's default 10,000 a day: about 190 saves, or 33 videos with
suggestions from captions. YouTube's API has no "draft" state
([`privacyStatus`](https://developers.google.com/youtube/v3/docs/videos#status.privacyStatus) is
public, unlisted or private), so save a Studio draft as Private there first. Whether an unfinished
draft shows up in the list is unchecked.

## Feature: posting queue

Give a channel its daily posting times in `channels.yaml`:

```yaml
  my-channel:
    display_name: "My Channel"
    media_dir: "D:/videos/my-channel"   # post keys are folders relative to this
    timezone: Europe/London             # default: this computer's
    slots: ["07:00", "12:00", "19:00"]
```

Put a `post.yaml` next to each video:

```yaml
video: my-short.mp4
title: "Will it fit? #Shorts"
description: |
  What the video shows, links, disclosures...
tags: [travel, cabin bag]
youtube: {category_id: "26", language: en, audio_language: en}
ai_label: false          # each platform's AI label; YouTube's "altered or synthetic content"
platforms: [youtube, facebook, instagram, threads]   # default: youtube
caption: Will it fit? #travel               # Instagram's text; default: the description
collaborators: {instagram: [mybrand], facebook: ["1234567890"]}  # optional, see Facebook and Instagram
files: {facebook: my-short-no-music.mp4, instagram: my-short-no-music.mp4}  # optional
```

Under `youtube` you can also set `playlist_id`, and `made_for_kids: true` or
`paid_promotion: true` where they apply.

In the web UI, open **Queue**, press **Add posts**, pick the posts and confirm the plan. Or use the
command line. Each folder gets the next free slot (after anything already scheduled on
the channel), the same on all its platforms, and nobody sees the video before that time:

```console
reelmanch post schedule my-channel "D:\videos\my-channel\shorts\a" "D:\videos\my-channel\shorts\b" --dry-run
reelmanch post schedule my-channel "D:\videos\my-channel\shorts\a" "D:\videos\my-channel\shorts\b"
reelmanch post status my-channel
```

| Command | Does |
|---|---|
| `post schedule` | Plans, asks, then uploads; `--dry-run` only shows the plan, `--start ISO8601` uses slots from that time, `--yes` skips the question |
| `post status` | Lists the channel's posts with times and IDs, refreshed from the platforms (`--no-refresh` for the ledger only) |
| `post reschedule KEY ISO8601` | Moves one scheduled post |
| `post adopt FOLDER VIDEO_ID` | Records a video you uploaded before using the queue, or tells the ledger that a post's folder was renamed |
| `post forget KEY` | Removes a ledger row (only after checking the channel) |
| `post check KEY` | Asks Facebook, Instagram or Threads what became of an unconfirmed upload |
| `post retry KEY` | Sends a failed or waiting post again |

`reschedule`, `adopt`, `forget`, `check` and `retry` take `--platform facebook`, `instagram` or `threads`.

Every upload is recorded in a ledger (`~/.reelmanch/reelmanch.db`, or `REELMANCH_HOME`),
so re-running a batch never uploads a post twice, even if you rename or copy its folder. A failure stops the rest of the batch on that
platform only; run it again after fixing the cause and finished posts are skipped. An upload that breaks off is
resumed; if YouTube still doesn't confirm it, the post becomes `needs_check` and is not uploaded
again until you check the channel and run `post adopt` or `post forget`. The web UI's **Queue** tab shows
the same status.

## Feature: read & reply to comments

Not sure which video has activity? Check every video on a channel at once:
```console
reelmanch comments scan <your-channel-key>
```
Prints only the videos that actually have unanswered comments (newest
first), skipping videos with comments disabled.

Then review and reply on a specific video:
```console
reelmanch comments review <your-channel-key> VIDEO_ID
```

Fetches unanswered comments (zero replies so far, not your own) on that video, drafts a
short suggested reply for each, and asks what to do with it:

- `a` — post the draft as-is
- `e` — type your own text instead, then decide again
- `s` — skip this comment
- `q` — stop the whole review

Nothing is ever posted without you choosing `a` on that exact text.

**Drafting a reply** needs an [AI provider](#feature-ai-suggestions). Without one,
`comments review` just asks you to type each reply yourself.

| Option | Default | Notes |
|---|---|---|
| `--limit` (review) | `100` | how many of the newest comments to look at (at most 100, as in a scan) |
| `--video-limit` (scan) | all | max videos to check |

## Feature: AI suggestions

AI drafts text for you to check. It never posts, and video files are never sent to it.

| What | Web UI | Command |
|---|---|---|
| Reply to a comment, in the comment's language | Comments > Draft with AI | `reelmanch comments review` |
| Three titles, a description and tags, plus chapters if you give captions | Upload > Suggest with AI | `reelmanch ai details captions.srt details.yaml` |
| Better details for videos already on YouTube, from their captions and text | Videos > Suggest with AI | `reelmanch videos suggest` |
| 15-60 second moments for Shorts and Reels, from captions | Edit > Find clips | `reelmanch ai clips captions.srt` |

**Pick the language.** Suggestions come in the language of the video, or in English, Hindi or
Hinglish (Hindi in Roman letters) with "Write in" or `--write-in hinglish`.

**Attach files for facts.** Suggest with AI, `ai details` and `videos suggest` (both with
`--attach`) take up to 5 files: PDF, Word (.docx), text, Markdown, CSV and captions, or PNG, JPEG
and WebP images up to 5 MB. A file that can't be read is an error, never skipped. Numbers and links
in a suggestion that no text source has are listed for you to check, and you see what the AI saw in
each image. Images need a model that reads them: Groq's default model here is text only, so set
`GROQ_MODEL` for that, and a local model needs vision support.

**Choose a provider.** With [Claude Code](https://code.claude.com/docs) installed and signed in,
there is nothing to set up. Otherwise copy `.env.example` to `.env` and fill in one of these:

| Provider | Setting |
|---|---|
| Google Gemini | `GEMINI_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Groq | `GROQ_API_KEY` |
| OpenRouter (many models, one key) | `OPENROUTER_API_KEY` |
| Your own computer (Ollama, LM Studio) | `LOCAL_AI_URL` and `LOCAL_AI_MODEL` |

If one fails, the next one that is set up is tried. `AI_PROVIDERS=gemini,groq` uses only those,
in that order. Each provider's model can be changed too, for example with `GEMINI_MODEL`. Check
your setup with `reelmanch ai status`, and check a provider's prices before you use it.

## Feature: web UI

**Check everything and start it** (from the repo folder, after the one-time setup):
```console
npm run local
```
Installs any missing Python and web packages, runs the same lint, type checks, tests and web build
as CI, then starts the app. It stops at the first failure. CI's secret scan isn't included; the
pre-commit hook does that on each commit.

To only start the app, build the UI once (rebuild whenever you change anything in `web/src`):
```console
cd web
npm install
npm run build
```

Then, any time you want the UI:
```console
reelmanch serve
```
Opens `http://127.0.0.1:8787` in your browser automatically — one command,
one process, local-only (never exposed beyond your machine). Covers upload
(including the related-video link and all compliance fields above), comment
review (with a channel-wide scan and an embedded video preview so you can
watch while replying), edit (trim/join/silence-cut/captions — operates on
local file paths, not uploads, since the files are already on this machine),
the posting queue (as a list or a week), analytics (same summary as the
CLI, with a day-range picker), and the
channels themselves (add, edit, reorder, remove, sign in), and a **Help** screen (`/help`) with
short steps for each; same underlying code as the CLI, so either one works
and both stay in sync.

**Frontend development** (editing `web/src` and wanting live-reload instead
of rebuilding each time): run `reelmanch serve` in one terminal and
`npm run dev` (inside `web/`) in another — the dev server proxies API calls
to the running backend, and opens on a different port (usually `:5173`).

## Feature: edit (trim, join, silence-cut, captions, music, Prepare for Reels, thumbnail)

Needs `ffmpeg` on PATH — on Windows: `winget install Gyan.FFmpeg` (open a new
terminal afterwards so PATH picks it up). All of these run *before*
`reelmanch upload`, on the local file.

**Trim and join clips:**
```console
reelmanch edit trim "D:\raw\clip.mp4" "D:\raw\clip-trimmed.mp4" --start 00:01:30 --duration 45
reelmanch edit concat "D:\raw\a.mp4" "D:\raw\b.mp4" --output "D:\raw\joined.mp4"
```

| Option (trim) | Default | Notes |
|---|---|---|
| `--start` | `0` | seconds or `HH:MM:SS` |
| `--duration` | to the end | seconds or `HH:MM:SS` |
| `--fast` | off | stream copy instead of re-encoding — much faster, but the cut lands on the nearest keyframe instead of exactly `--start` |

`concat` joins clips end-to-end. Clips with identical encoding (e.g. trimmed
from the same source) are joined without re-encoding; anything else is
converted to the first clip's size and frame rate, with black bars where the
shape differs.

**Automatic silence-cut** (removes dead air, via `auto-editor`):
```console
reelmanch edit silence-cut "D:\raw\clip.mp4" "D:\raw\clip-nosilence.mp4"
```

| Option | Default | Notes |
|---|---|---|
| `--threshold` | auto-editor's default | how quiet counts as silent, e.g. `4%` |
| `--margin` | auto-editor's default (`0.2s`) | padding kept around each non-silent section so cuts don't feel abrupt |

**Auto-captions** (local transcription via Whisper — needs the `captions`
extra: `pip install -e ".[captions]"`, a real ML runtime, kept out of the
base install):
```console
reelmanch edit captions "D:\raw\clip.mp4" "D:\raw\clip.srt" --language hi
reelmanch edit burn-captions "D:\raw\clip.mp4" "D:\raw\clip.srt" "D:\raw\clip-captioned.mp4"
```

| Option (captions) | Default | Notes |
|---|---|---|
| `--model` | `small` | `tiny`/`base`/`small`/`medium`/`large-v3` — bigger is slower but more accurate |
| `--language` | auto-detect | force a language code, e.g. `hi` for Hindi |

**Background music** (looped or cut to the video's length, faded in and out, mixed under any
existing audio):
```console
reelmanch edit add-music "D:\raw\clip.mp4" "D:\music\track.mp3" "D:\raw\clip-music.mp4" --volume 0.25
```

`captions` only writes an `.srt` file (a separate, toggleable subtitle
track); `burn-captions` hard-burns that SRT onto the video image itself.

**Prepare for Reels and thumbnail:**
```console
reelmanch edit vertical "D:\raw\clip.mp4" "D:\raw\clip-vertical.mp4"
reelmanch edit thumbnail "D:\raw\clip.mp4" "D:\raw\clip-thumbnail.jpg" --at 00:00:05 --text "Will it fit?"
```
`vertical` (Prepare for Reels in the web UI) makes a 1080x1920 H.264/AAC .mp4 that Shorts, Facebook
and Instagram take; a wide video goes on a blurred copy of itself and nothing is cropped. `thumbnail` saves one frame (default: 2 seconds in), with optional text on it.

## Feature: analytics

```console
reelmanch analytics summary <your-channel-key> --days 28
```

Prints channel-level totals for a rolling window ending yesterday (YouTube
Analytics data usually lags a day or two, so "today" is often incomplete):
views, watch time, subscribers gained/lost, likes, comments.

| Option | Default | Notes |
|---|---|---|
| `--days` | `28` | how many days back to look |

## Feature: Facebook and Instagram

Posts Reels to a Facebook Page and the Instagram Business or Creator account linked to it, through
[Meta's Graph API](https://developers.facebook.com/docs/video-api/guides/reels-publishing/) and a
Meta app you create yourself. **Built from Meta's documentation and tested against a stand-in, not
yet on a real account.** Publish your Meta app before you post for real: until then,
[only people with a role on the app](https://developers.facebook.com/documentation/development/build-and-test/app-modes)
can see its posts. Test with one video and open it while signed out.

1. Create an app at [developers.facebook.com](https://developers.facebook.com/apps/creation/) with
   the Page and Instagram use cases (Instagram: the setup with Facebook Login).
2. Make an access token in the [Graph API Explorer](https://developers.facebook.com/tools/explorer)
   with `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic` and
   `instagram_content_publish`. If the Page is in a business portfolio (Meta Business Suite), add
   `business_management`, `ads_management` and `ads_read`.
3. Connect the channel in **Admin > Edit**, or:

```console
reelmanch meta app
reelmanch meta connect my-channel
reelmanch post send my-channel "D:\videos\test.mp4" --to facebook --to instagram --title "Test"
```

| | Facebook | Instagram |
|---|---|---|
| Video | 3 to 90 seconds, upright 9:16, at least 540x960 | 3 seconds to 15 minutes, up to 300 MB |
| Scheduling | Facebook does it, up to 29 days ahead | ReelManch posts it at the time |
| Private option | none | none |
| Changing it later | in Meta Business Suite | in Instagram |

**Collaborators and more channels** (not yet tried on a real account): a post goes only to the channel you
name. Add `--also-on other-channel` to make a separate post there too. Add `--collaborator instagram username`
(up to [3](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media)) or
`--collaborator facebook PAGE_ID` (up to
[10 a day](https://developers.facebook.com/docs/video-api/guides/reels-publishing)) to invite an account to share
the first channel's post. It shows there once they accept. Upload has both too.

**Posts that wait here** (Instagram, Threads, and Facebook more than 28 days ahead) go out while
`reelmanch serve` runs. To send them with the app closed on Windows, turn it on in Admin or run
`reelmanch worker --install`: a scheduled task that may wake the PC from sleep, but can't start one
that is shut down. This task is untested on a real Windows PC. Elsewhere, run
`reelmanch worker --once` every few minutes with cron. A post up to a day late is still sent; after
that it waits for you in Queue.

## Feature: Threads

Threads takes no video files from an app, only
[a public address to download one from](https://developers.facebook.com/docs/threads/posts). So a
video goes to Instagram first, and Threads then gets the address of Instagram's own copy. **Not yet
tried on a real account**, including whether Threads accepts that address.

1. Connect Instagram (above). Add the use case "Access the Threads API" to the same Meta app, or to
   a second app if Meta doesn't let you combine them.
2. Under App roles, add your Threads account as a Threads Tester, and accept it in Threads under
   Settings, Account, Website permissions.
3. In the use case's settings, add `threads_basic` and `threads_content_publish`, copy the Threads
   app secret and make an access token.
4. Connect the channel in **Admin > Edit**, or:

```console
reelmanch threads connect my-channel
reelmanch post send my-channel "D:\videos\test.mp4" --to instagram --to threads --title "Test"
```

Up to 5 minutes of video and 500 characters of text (`threads_text` in `post.yaml`; default: the
caption, or the title if that is too long). Instagram
[doesn't give out](https://developers.facebook.com/documentation/instagram-platform/changelog/) a
video with copyrighted sound, or any Reel if its owner turned off downloads. So allow downloads in
Instagram, and post a video with copyrighted sound on Threads by hand. The AI label isn't sent to Threads. The
connection lasts 60 days; `reelmanch serve` and `reelmanch worker` renew it.

## Good to know

- **YouTube API quota:** by default a Cloud project gets **100 uploads a day**, plus a
  separate 10,000 units/day for most other calls (e.g. 50 to set a thumbnail, 400 to add a
  caption track), shared across every channel authorized against it
  ([Google's quota page](https://developers.google.com/youtube/v3/determine_quota_cost),
  checked 2026-12-25). Both reset at midnight Pacific Time.
  If one project's quota isn't enough, give the channel a `credentials:`
  list with a profile from a second Google Cloud project — see "quota
  fallback" under Setup above — rather than requesting a quota increase
  (Google's review process for that can take a while).
- **Refresh tokens expire in 7 days** while the OAuth consent screen is in
  "Testing" status. Add your channel accounts as test users, then click
  **Publish App** (Testing → Production) before running `reelmanch auth` —
  otherwise unattended uploads silently break every week. Staying unverified
  in Production is fine for personal use; you'll just click through Google's
  "unverified app" warning once per channel. (A fallback credential profile
  you set up for quota headroom is a separate OAuth app in Testing status by
  default, so it has its own 7-day expiry unless you publish it too.)

## Dev

```console
ruff check .
mypy src api
pytest   # edit/ tests use the real ffmpeg binary and skip automatically if it's not installed
```

## Docs

- [docs/PRD.md](docs/PRD.md) - what it's for and what it deliberately doesn't do
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - how it's built
- [docs/RULES.md](docs/RULES.md) - coding rules for contributors
- [docs/TASKS.md](docs/TASKS.md) - roadmap and progress
- [SECURITY.md](./SECURITY.md) - security model and what's on you to maintain
- [CONTRIBUTING.md](./CONTRIBUTING.md) - how to contribute

## Licence

[Apache-2.0](./LICENSE).
