# ReelManch - Product requirements

> What ReelManch is for, who it serves, and what it deliberately does not do.
> How it is built: [ARCHITECTURE.md](./ARCHITECTURE.md). Work items: [TASKS.md](./TASKS.md).

**Status:** draft for review, 2026-10-12.

## 1. What it is

An **open-source, self-hosted** tool for creators who publish short and long videos to several
platforms. Each person installs it on their own computer (or their own server later), connects
**their own** YouTube, Facebook, Instagram and Threads accounts, and runs everything from one place:

```
edit the video  →  write the texts once  →  queue it  →  it publishes on schedule, everywhere  →  replies & stats
```

It is the back half of a video pipeline. Making the video itself (recording, animation, AI
generation) happens elsewhere; ReelManch starts from a finished file on disk.

## 2. Who it is for

| User | Has | Needs |
|---|---|---|
| **Solo creator** | 1-5 channels/pages, a PC, videos on disk | Post on a steady schedule without opening three apps |
| **Small brand / side project** | A website + YouTube, Facebook Page, Instagram | Same reel to all three, links and disclosures right every time |
| **Developer-creator** | Scripts that render videos (e.g. Remotion, screen recordings) | A CLI to hand a rendered file to, and get post IDs back |

## 3. Core use cases (in priority order)

1. **Queue a batch.** Point it at video folders; each one gets the next free posting slot
   (e.g. 07:00 / 12:00 / 19:00) on every platform it is meant for. A dry run shows the plan first.
2. **Never post twice.** Every publication is recorded; re-running a batch skips what is already
   posted or scheduled, and a half-finished upload is remembered, not repeated.
3. **One video, three platforms.** Per-platform text (YouTube title/description/tags, Instagram
   and Facebook caption) and per-platform file (e.g. a music copy for YouTube, a silent copy for
   Meta) from one post definition.
4. **See and change the schedule.** One view of what goes out when, read back from the
   platforms; move or cancel an item.
5. **Edit before posting.** Trim, join, cut silence, captions, add music, 9:16 versions (exists).
6. **Replies and stats.** Unanswered comments with AI-drafted replies a human approves; basic
   channel stats (exists, YouTube).

## 4. Requirements

| # | Requirement |
|---|---|
| R1 | Runs locally with one command; works on Windows, macOS, Linux. |
| R2 | Each user connects their own accounts with their own API apps (Google project, Meta app). No shared keys, no central server. |
| R3 | A setup screen walks a new user through creating those apps and connecting accounts. |
| R4 | Everything the web UI does, the CLI can do (scripts and automation). |
| R5 | Nothing is published without the user having queued it; uploads are private/scheduled by default. AI text is always a suggestion a human approves. |
| R6 | Secrets and tokens stay on the user's machine, never in git, never in logs. |
| R7 | Respects each platform's limits (YouTube quota, Instagram's daily post limit, Facebook Reels 30/24 h) and says so clearly when one is hit. |
| R8 | A missed post (machine was off) is published late on the next run and reported, never silently dropped. |
| R9 | New platforms are added as a provider module, without changing the core. |

## 5. Platforms

| Platform | Publish | Native scheduling | Notes |
|---|---|---|---|
| YouTube (videos + Shorts) | Built | Yes (`publishAt`) | Sensitive scope (per Google's docs; exact class not confirmed); in Testing mode a user re-authorises every 7 days |
| Facebook Page Reels | Built, not yet tried on a real account | Yes, 10 min - 29 days ahead | Upload straight from disk; 30 API posts / 24 h |
| Instagram Reels | Built, not yet tried on a real account | **No** - the app must publish at the time | Business/Creator account linked to a Page; container expires after 24 h |
| Threads | Built, not yet tried on a real account | **No** - the app must publish at the time | The same video on Instagram first: Threads takes only a public address |
| Others (TikTok, X, LinkedIn) | Later | - | Only as providers, once the core is stable |

## 6. Out of scope

- A hosted, multi-tenant service where people sign up on one shared site. (Would need Google's
  sensitive-scope verification, a YouTube quota audit, Meta App Review + Business Verification.
  The design keeps it possible later; it is not planned.)
- Engagement automation of any kind: auto-like, auto-follow, auto-comment, auto-DM.
- Auto-posting AI-generated text without human approval.
- Making the videos (recording, animation, AI generation).
- Paid-ads management.

## 7. Open decisions

| Decision | Options | Default until decided |
|---|---|---|
| Licence | decided 2026-10-12 | **Apache-2.0** |
| Name | decided 2026-12-25 | **ReelManch** |
| Music on Meta platforms | silent copy, or tracks cleared for all platforms | silent copy |
