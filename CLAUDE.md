# ReelManch - notes for Claude Code

People see the name **ReelManch**; the command and package are `reelmanch` (docs/DESIGN.md, "Name").

Open-source (Apache-2.0), self-hosted tool for the back half of a video pipeline:
**edit → queue → publish (YouTube, Facebook, Instagram, Threads) → replies and stats**.
Each user runs it on their own machine with their own accounts; nothing about a specific
channel is hardcoded (channels live in the gitignored `channels.yaml`). Python, deliberately:
it hands off to video render pipelines (e.g. a Remotion project) by file, not shared code.

## Read first

| Doc | What's in it |
|---|---|
| [docs/PRD.md](docs/PRD.md) | Purpose, users, use cases, requirements, out of scope |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Concepts, storage, queue, providers, security |
| [docs/RULES.md](docs/RULES.md) | **Coding rules - follow them on every change** |
| [docs/DESIGN.md](docs/DESIGN.md) | Web UI direction |
| [docs/TASKS.md](docs/TASKS.md) | Phased plan and progress |

## Code map

```
src/reelmanch/
├── cli.py        # click CLI - thin dispatcher only (incl. `serve`)
├── config.py     # channels.yaml -> ChannelConfig (credentials, media_dir, timezone, slots)
├── text.py       # ASCII for the console, comma-separated lists
├── publisher.py  # Publisher: what the queue needs from a platform, and its errors
├── ai/           # text suggestions for a human to check - never posts
│   ├── providers.py  # Claude Code CLI, Gemini, OpenAI, Groq, OpenRouter, local; settings from .env
│   ├── transcript.py # numbers SRT lines, so a model picks lines and never invents times
│   ├── attachments.py # reference files -> text and images
│   ├── replies.py    # comment replies   details.py  # titles, description, tags, chapters
│   └── clips.py      # moments for Shorts/Reels
├── posts/        # posting queue
│   ├── manifest.py   # post.yaml -> Post, validated against platform limits
│   ├── slots.py      # next free daily slots in the channel's timezone
│   ├── uploads.py    # videos from the Upload screen, kept until every platform has them
│   ├── worker.py     # sends queued posts at their time   wake_task.py # Windows task for it
│   ├── ledger.py     # SQLite ledger in ~/.reelmanch: what was posted where (no duplicates)
│   └── queue.py      # new posts / plan / schedule / send / retry / run_due / status / adopt
├── edit/         # ffmpeg-based, runs on local files
│   ├── clips.py      # trim, concat, burn-in captions, add music
│   ├── silence.py    # auto-editor silence cut
│   ├── captions.py   # faster-whisper transcription to SRT (optional extra)
│   ├── redact.py     # boxes over on-screen PII
│   ├── thumbnail.py  # frames to choose from, frame + title image    vertical.py # Prepare for Reels: any video to an upright .mp4
│   ├── reels.py      # reads a file's length, size and codecs; index first
│   └── errors.py     # EditError
├── meta/         # Facebook Page Reels, Instagram Reels and Threads, through the user's own Meta app
│   ├── client.py     # calls to the Graph API and its errors    limits.py # what Meta accepts
│   ├── accounts.py   # connect, disconnect, status, saved tokens
│   ├── threads_account.py  # the same for Threads, which has its own sign-in; renews its token
│   ├── containers.py       # what Instagram and Threads share: make a container, wait, publish
│   └── facebook.py, instagram.py, threads.py  # each a Publisher for the queue
└── youtube/
    ├── auth.py       # OAuth flow + per-profile token cache
    ├── client.py     # with_fallback(): retry on the next credential profile when quota runs out
    ├── upload.py     # upload, schedule, reschedule, AI label, thumbnail, playlist
    ├── limits.py     # what YouTube accepts in a title, description, tags and thumbnail
    ├── bulk.py       # change many uploaded videos: list, preview, save
    ├── captions.py   # read an uploaded video's captions, for suggestions
    ├── publisher.py  # YouTube as a Publisher for the queue
    ├── comments.py   # list/reply; review() is the draft-approve-post loop
    ├── analytics.py  # channel views / watch time / subscribers
    └── errors.py     # YouTubeAPIError, PartialUploadError, UploadOutcomeUnknownError
api/main.py       # FastAPI over the same functions; 127.0.0.1 only
web/              # React (Vite) UI: Upload, Queue, Videos, Comments, Edit, Analytics, Admin, Help
```

## Commands

```console
npm run local     # install packages, all CI checks except the secret scan, build the UI, start the app

ruff check .      # lint
mypy src api      # type check
pytest            # tests (includes api/ smoke tests via FastAPI's TestClient)
reelmanch --help

cd web && npm run build   # rebuild the UI after changing anything in web/src
reelmanch serve         # serve the built UI + API on http://127.0.0.1:8787
```
