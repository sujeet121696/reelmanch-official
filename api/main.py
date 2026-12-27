"""FastAPI wrapper around reelmanch — thin dispatcher only, same rule as
cli.py: parse request -> look up ChannelConfig -> call one platform function
-> return JSON. No business logic lives here.

Local-only by design: bind 127.0.0.1 (the default), never 0.0.0.0 — this
handles real OAuth tokens and shells out to the local Claude Code CLI.
Started via `reelmanch serve`, not run directly.
"""

from __future__ import annotations

import base64
import shutil
import tempfile
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, Base64Bytes, BaseModel, Field, TypeAdapter
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from reelmanch.ai import (
    AIError,
    Attachments,
    NotEnoughError,
    VideoDetailsDraft,
    WriteIn,
    draft_reply,
    find_clips,
    provider_status,
    read_attachments,
    suggest_details,
    suggest_for_video,
)
from reelmanch.config import (
    REPO_ROOT,
    ChannelConfig,
    ConfigError,
    NoChannelsError,
    add_channel,
    get_channel,
    load_channels,
    order_channels,
    remove_channel,
    update_channel,
)
from reelmanch.edit.captions import transcribe_to_srt
from reelmanch.edit.clips import add_music, burn_in_captions
from reelmanch.edit.clips import concat as concat_clips
from reelmanch.edit.clips import trim as trim_clip
from reelmanch.edit.errors import EditError
from reelmanch.edit.reels import VideoInfo
from reelmanch.edit.silence import remove_silence
from reelmanch.edit.thumbnail import extract_thumbnail, sample_frames
from reelmanch.edit.vertical import pad_to_vertical
from reelmanch.meta import accounts as meta
from reelmanch.meta import threads_account
from reelmanch.meta.limits import facebook_problems, instagram_problems, threads_problems
from reelmanch.posts import uploads, wake_task
from reelmanch.posts.ledger import Ledger
from reelmanch.posts.manifest import ManifestError
from reelmanch.posts.queue import (
    PUBLISHERS,
    PlanItem,
    QueueError,
    RepeatError,
    adopt,
    check,
    check_plan,
    folder_for,
    free_times,
    is_late,
    new_posts,
    plan,
    post_key,
    reschedule,
    retry,
    schedule,
    send_all,
    time_problems,
)
from reelmanch.posts.queue import status as queue_status
from reelmanch.publisher import PLATFORM_NAMES, PlatformError
from reelmanch.text import split_list
from reelmanch.youtube import auth
from reelmanch.youtube.analytics import get_summary
from reelmanch.youtube.bulk import (
    BulkEdit,
    VideoText,
    apply_edit,
    list_videos,
    out_of_quota,
    problem_with,
)
from reelmanch.youtube.captions import read_captions
from reelmanch.youtube.client import SignedInChannel, sign_in
from reelmanch.youtube.comments import (
    MAX_COMMENTS,
    filter_unanswered,
    list_comments,
    reply_to_comment,
    scan_unanswered,
)
from reelmanch.youtube.errors import YouTubeAPIError
from reelmanch.youtube.upload import (
    VALID_PRIVACY,
    VideoDetails,
    get_video_details,
    parse_publish_at,
    set_thumbnail,
    update_video,
)

app = FastAPI(title="ReelManch")
auth.consent_in_browser = False

# Only matters when running the Vite dev server separately (`npm run dev`,
# port 5173) during frontend development. In normal use (`reelmanch
# serve`), the built React app is served from this same origin/port, so no
# cross-origin request ever happens.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@app.middleware("http")
async def only_local_callers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Refuse requests that a web page on another site could make to this server.

    CORS alone doesn't stop them: a browser sends a form POST (like /api/upload) to
    127.0.0.1 without asking first, and DNS rebinding makes another site's page look
    same-origin. So the Host header must name this machine, and an Origin, when the
    browser sends one, must be a local page too (any port: `serve` or the Vite dev server).
    """
    origin = request.headers.get("origin")
    if request.url.hostname not in _LOCAL_HOSTS or (
        origin is not None and urlsplit(origin).hostname not in _LOCAL_HOSTS
    ):
        return JSONResponse({"detail": "Only local pages can call this server."}, 403)
    return await call_next(request)


def _upload_name(filename: str | None, default: str) -> str:
    """The bare file name of an upload, so a name like ../x or C:\\x can't leave the temp dir."""
    name = PureWindowsPath(filename or "").name  # splits on both / and \ on every OS
    return name if name not in ("", ".", "..") else default


class SignInOut(BaseModel):
    label: str
    signed_in: bool  # a sign-in is saved; it may still have expired
    missing_client_file: str | None  # where the Google OAuth client file should be, if it isn't


class MetaOut(BaseModel):
    page_id: str
    page_name: str
    instagram_name: str | None  # without the @
    has_instagram: bool


class ThreadsOut(BaseModel):
    user_id: str
    username: str | None  # without the @


class ChannelOut(BaseModel):
    key: str
    display_name: str
    signed_in: bool  # the first of `sign_ins`
    media_dir: str | None
    timezone: str
    slots: list[str]
    channel_id: str | None  # the YouTube channel its sign-ins must belong to
    sign_ins: list[SignInOut]
    platforms: list[str]  # what it can post to
    meta: MetaOut | None
    threads: ThreadsOut | None


def _threads_out(channel: ChannelConfig) -> ThreadsOut | None:
    if channel.threads is None:
        return None
    try:
        username = threads_account.saved_threads(channel).username
    except PlatformError:
        username = None  # Admin's own check says what is wrong
    return ThreadsOut(user_id=channel.threads.user_id, username=username)


def _meta_out(channel: ChannelConfig) -> MetaOut | None:
    if channel.meta is None:
        return None
    try:
        saved = meta.saved_account(channel)
        page, name = saved.page_name, saved.instagram_name
    except PlatformError:
        page, name = channel.meta.page_id, None  # Admin's own check says what is wrong
    return MetaOut(
        page_id=channel.meta.page_id,
        page_name=page,
        instagram_name=name,
        has_instagram=bool(channel.meta.instagram_id),
    )


def _channel_out(channel: ChannelConfig) -> ChannelOut:
    return ChannelOut(
        key=channel.key,
        display_name=channel.display_name,
        signed_in=channel.token_file.exists(),
        media_dir=str(channel.media_dir) if channel.media_dir else None,
        timezone=channel.timezone,
        slots=list(channel.slots),
        channel_id=channel.channel_id,
        sign_ins=[
            SignInOut(
                label=p.label,
                signed_in=p.token_file.exists(),
                missing_client_file=None if p.client_secret.exists() else str(p.client_secret),
            )
            for p in channel.credentials
        ],
        platforms=list(channel.platforms),
        meta=_meta_out(channel),
        threads=_threads_out(channel),
    )


@app.get("/api/channels")
def get_channels() -> list[ChannelOut]:
    try:
        channels = load_channels()
    except NoChannelsError:
        return []  # a new setup: the UI offers to add the first channel
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    return [_channel_out(c) for c in channels.values()]


class ChannelIn(BaseModel):
    key: str
    display_name: str
    media_dir: str | None = None
    timezone: str | None = None  # this computer's
    slots: list[str] = []


@app.post("/api/channels")
def post_channel(body: ChannelIn) -> ChannelOut:
    try:
        channel = add_channel(
            body.key,
            body.display_name,
            media_dir=body.media_dir,
            timezone=body.timezone,
            slots=body.slots,
        )
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return _channel_out(channel)


class ChannelOrderIn(BaseModel):
    keys: list[str]


@app.put("/api/channels")
def put_channel_order(body: ChannelOrderIn) -> list[ChannelOut]:
    try:
        order_channels(body.keys)
        return [_channel_out(c) for c in load_channels().values()]
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class ChannelUpdateIn(BaseModel):
    display_name: str
    media_dir: str | None
    timezone: str
    slots: list[str]
    channel_id: str | None


@app.put("/api/channels/{channel_key}")
def put_channel(channel_key: str, body: ChannelUpdateIn) -> ChannelOut:
    try:
        channel = update_channel(
            channel_key,
            display_name=body.display_name,
            media_dir=body.media_dir,
            timezone=body.timezone,
            slots=body.slots,
            channel_id=body.channel_id,
        )
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return _channel_out(channel)


@app.delete("/api/channels/{channel_key}", status_code=204)
def delete_channel(channel_key: str) -> None:
    try:
        remove_channel(channel_key)
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/channels/{channel_key}/sign-ins")
def get_sign_in_states(channel_key: str) -> dict[str, auth.SignInState]:
    """Whether each of the channel's sign-ins works, by label. Asks Google."""
    try:
        return {p.label: auth.sign_in_state(p) for p in get_channel(channel_key).credentials}
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class SignInRequest(BaseModel):
    label: str


# A plain `def`: it waits in a worker thread while the person signs in to Google.
@app.post("/api/channels/{channel_key}/sign-in")
def post_sign_in(channel_key: str, body: SignInRequest) -> SignedInChannel:
    try:
        channel = get_channel(channel_key)
        profile = next((p for p in channel.credentials if p.label == body.label), None)
        if profile is None:
            raise HTTPException(404, f"No credential profile named '{body.label}'.")
        return sign_in(channel, profile)
    except (ConfigError, YouTubeAPIError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class MetaAppOut(BaseModel):
    app_id: str | None  # the secret is never sent back


class MetaAppIn(BaseModel):
    app_id: str
    app_secret: str


@app.get("/api/meta/app")
def get_meta_app() -> MetaAppOut:
    try:
        saved = meta.load_app()
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return MetaAppOut(app_id=saved.app_id if saved else None)


@app.put("/api/meta/app")
def put_meta_app(body: MetaAppIn) -> MetaAppOut:
    """Save the user's own Meta app, once Meta has accepted its ID and secret."""
    try:
        return MetaAppOut(app_id=meta.save_app(body.app_id, body.app_secret).app_id)
    except (ConfigError, PlatformError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class MetaTokenIn(BaseModel):
    token: str


class PageOut(BaseModel):
    id: str
    name: str
    can_post: bool
    has_instagram: bool
    instagram_name: str | None


@app.post("/api/meta/pages")
def post_meta_pages(body: MetaTokenIn) -> list[PageOut]:
    """The Pages an access token can use. Saves nothing."""
    try:
        return [
            PageOut(
                id=p.id,
                name=p.name,
                can_post=p.can_post,
                has_instagram=bool(p.instagram_id),
                instagram_name=p.instagram_name,
            )
            for p in meta.find_pages(body.token)
        ]
    except (ConfigError, PlatformError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class MetaConnectIn(BaseModel):
    token: str
    page_id: str


@app.put("/api/channels/{channel_key}/meta")
def put_channel_meta(channel_key: str, body: MetaConnectIn) -> ChannelOut:
    """Let the channel post to this Page and its Instagram account. Posts nothing."""
    try:
        return _channel_out(meta.connect(get_channel(channel_key), body.token, body.page_id))
    except (ConfigError, PlatformError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/channels/{channel_key}/meta")
def delete_channel_meta(channel_key: str) -> ChannelOut:
    try:
        return _channel_out(meta.disconnect(get_channel(channel_key)))
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


class MetaStatusOut(BaseModel):
    state: str  # connected | broken | unknown
    problem: str | None
    reconnect_by: datetime | None


@app.get("/api/channels/{channel_key}/meta")
def get_channel_meta(channel_key: str) -> MetaStatusOut:
    """Whether the saved Facebook and Instagram connection works. Asks Meta."""
    return _status_out(channel_key, meta.status)


def _status_out(
    channel_key: str, ask: Callable[[ChannelConfig], meta.ConnectionStatus]
) -> MetaStatusOut:
    try:
        found = ask(get_channel(channel_key))
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    except PlatformError as exc:
        return MetaStatusOut(state="unknown", problem=str(exc), reconnect_by=None)
    return MetaStatusOut(
        state="connected" if found.works else "broken",
        problem=found.problem,
        reconnect_by=found.reconnect_by,
    )


class ThreadsConnectIn(BaseModel):
    token: str
    app_secret: str


@app.put("/api/channels/{channel_key}/threads")
def put_channel_threads(channel_key: str, body: ThreadsConnectIn) -> ChannelOut:
    """Let the channel post to the Threads account of this token. Posts nothing."""
    try:
        channel = get_channel(channel_key)
        return _channel_out(threads_account.connect(channel, body.token, body.app_secret))
    except (ConfigError, PlatformError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/channels/{channel_key}/threads")
def delete_channel_threads(channel_key: str) -> ChannelOut:
    try:
        return _channel_out(threads_account.disconnect(get_channel(channel_key)))
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/channels/{channel_key}/threads")
def get_channel_threads(channel_key: str) -> MetaStatusOut:
    """Whether the saved Threads connection works. Asks Threads."""
    return _status_out(channel_key, threads_account.status)


class WakeTaskOut(BaseModel):
    available: bool  # only Windows has it
    on: bool


class WakeTaskIn(BaseModel):
    on: bool


@app.get("/api/wake-task")
def get_wake_task() -> WakeTaskOut:
    return WakeTaskOut(available=wake_task.available, on=wake_task.is_on())


@app.put("/api/wake-task")
def put_wake_task(body: WakeTaskIn) -> WakeTaskOut:
    """Let Windows send waiting posts when the app is closed, or stop that."""
    try:
        (wake_task.turn_on if body.on else wake_task.turn_off)()
    except (wake_task.TaskError, ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return get_wake_task()


class AnalyticsSummaryOut(BaseModel):
    start_date: str
    end_date: str
    views: int
    estimated_minutes_watched: int
    subscribers_gained: int
    subscribers_lost: int
    net_subscribers: int
    likes: int
    comments: int


@app.get("/api/analytics/{channel_key}")
def get_analytics_summary(
    channel_key: str, days: int = Query(28, ge=1, le=365)
) -> AnalyticsSummaryOut:
    try:
        channel = get_channel(channel_key)
        summary = get_summary(channel, days=days)
    except (ConfigError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return AnalyticsSummaryOut(
        start_date=summary.start_date,
        end_date=summary.end_date,
        views=summary.views,
        estimated_minutes_watched=summary.estimated_minutes_watched,
        subscribers_gained=summary.subscribers_gained,
        subscribers_lost=summary.subscribers_lost,
        net_subscribers=summary.net_subscribers,
        likes=summary.likes,
        comments=summary.comments,
    )


_QUEUE_ERRORS = (ConfigError, ManifestError, QueueError, PlatformError, ValueError, OSError)


class PublicationOut(BaseModel):
    post_key: str
    platform: str
    state: str
    remote_id: str | None
    publish_at: str | None  # ISO 8601, UTC
    error: str | None
    title: str | None = None
    link: str | None = None
    published_at: str | None = None  # set when this app published it itself
    late: bool = False  # so late that it waits for the user's OK


class QueueOut(BaseModel):
    timezone: str
    uploading: bool  # this server is uploading a batch for the channel now
    publications: list[PublicationOut]


# Channels with a batch being uploaded by this server. Their rows must be left alone meanwhile.
_uploading: set[str] = set()
_uploading_lock = threading.Lock()


def _check_not_uploading(channel_key: str) -> None:
    if channel_key in _uploading:
        raise HTTPException(409, "Posts are being uploaded for this channel. Wait until it's done.")


@app.get("/api/posts/{channel_key}")
def get_post_queue(channel_key: str, refresh: bool = True) -> QueueOut:
    """The channel's ledger. With `refresh` (the default) it first asks each platform for its
    posts' state and writes the answers back to the ledger - a GET that updates local
    state, on purpose, so the CLI's `post status` and this screen always agree."""
    try:
        channel = get_channel(channel_key)
        rows = queue_status(channel, Ledger(), refresh=refresh)
    except (ConfigError, PlatformError) as exc:
        raise HTTPException(400, str(exc)) from exc
    now = datetime.now(UTC)
    return QueueOut(
        timezone=channel.timezone,
        uploading=channel.key in _uploading,
        publications=[
            PublicationOut(
                post_key=r.post_key,
                platform=r.platform,
                state=r.state,
                remote_id=r.remote_id,
                publish_at=r.publish_at.isoformat() if r.publish_at else None,
                error=r.error,
                title=r.title,
                link=r.permalink
                or (PUBLISHERS[r.platform].link(r.remote_id) if r.remote_id else None),
                published_at=r.published_at.isoformat() if r.published_at else None,
                late=is_late(r, now),
            )
            for r in rows
        ],
    )


class NewPostOut(BaseModel):
    post_key: str
    title: str | None
    problem: str | None


@app.get("/api/posts/{channel_key}/new")
def get_new_posts(channel_key: str) -> list[NewPostOut]:
    try:
        posts = new_posts(get_channel(channel_key), Ledger())
    except (ConfigError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return [NewPostOut(post_key=p.post_key, title=p.title, problem=p.problem) for p in posts]


class PlanRequest(BaseModel):
    post_keys: list[str]


class PlanItemOut(BaseModel):
    post_key: str
    platform: str
    title: str
    publish_at: datetime | None
    skip_reason: str | None
    refused: bool  # skipped because the platform wouldn't take it


def _plan(channel: ChannelConfig, keys: list[str]) -> tuple[list[Path], list[PlanItem]]:
    folders = [folder_for(channel, key) for key in keys]
    return folders, plan(channel, folders, Ledger())


@app.post("/api/posts/{channel_key}/plan")
def post_plan(channel_key: str, body: PlanRequest) -> list[PlanItemOut]:
    """What scheduling these posts would do. Uploads nothing."""
    try:
        _, items = _plan(get_channel(channel_key), body.post_keys)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc
    return [
        PlanItemOut(
            post_key=i.post_key,
            platform=i.platform,
            title=i.title,
            publish_at=i.publish_at,
            skip_reason=i.skip_reason,
            refused=i.refused,
        )
        for i in items
    ]


class ApprovedItem(BaseModel):
    post_key: str
    platform: str
    publish_at: AwareDatetime


class ScheduleRequest(BaseModel):
    post_keys: list[str]
    approved: list[ApprovedItem]  # the plan the user saw and confirmed


class ScheduleOut(BaseModel):
    scheduled: int
    problems: list[str]


# A plain `def`: the uploads run in a worker thread, and go on if the page is closed.
@app.post("/api/posts/{channel_key}/schedule")
def post_schedule(channel_key: str, body: ScheduleRequest) -> ScheduleOut:
    with _uploading_lock:
        _check_not_uploading(channel_key)
        _uploading.add(channel_key)
    try:
        channel = get_channel(channel_key)
        folders, items = _plan(channel, body.post_keys)
        check_plan(items, {(a.post_key, a.platform): a.publish_at for a in body.approved})
        outcomes = schedule(channel, folders, Ledger(), planned=items)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        _uploading.discard(channel_key)
        wake_task.sync()
    return ScheduleOut(
        scheduled=sum(1 for o in outcomes if o.remote_id or o.queued),
        problems=[
            f"{o.item.title} ({PLATFORM_NAMES[o.item.platform]}): "
            f"{o.error or o.item.skip_reason}"
            for o in outcomes
            if o.error or o.taken_by_other_run
        ],
    )


class AdoptRequest(BaseModel):
    post_key: str
    platform: str
    video_id: str


@app.post("/api/posts/{channel_key}/adopt", status_code=204)
def post_adopt(channel_key: str, body: AdoptRequest) -> None:
    """Record a video that is already on the platform as this post's upload."""
    _check_not_uploading(channel_key)
    try:
        channel = get_channel(channel_key)
        folder = folder_for(channel, body.post_key)
        adopt(channel, Ledger(), folder, body.video_id, platform=body.platform)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc


class ForgetRequest(BaseModel):
    post_key: str
    platform: str


@app.post("/api/posts/{channel_key}/forget", status_code=204)
def post_forget(channel_key: str, body: ForgetRequest) -> None:
    """Drop a post from the ledger, so that it can be uploaded again. The user's own call."""
    _check_not_uploading(channel_key)
    try:
        channel = get_channel(channel_key)
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    ledger = Ledger()
    if not ledger.forget(channel.key, body.post_key, body.platform):
        raise HTTPException(404, f"{body.post_key} is not in the queue.")
    uploads.clean_up(ledger, channel.key, body.post_key)
    wake_task.sync()


class PostIn(BaseModel):
    post_key: str
    platform: str


@app.post("/api/posts/{channel_key}/check", status_code=204)
def post_check(channel_key: str, body: PostIn) -> None:
    """Ask the platform what became of an upload that was never confirmed."""
    _check_not_uploading(channel_key)
    try:
        check(get_channel(channel_key), Ledger(), body.post_key, body.platform)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/posts/{channel_key}/retry", status_code=204)
def post_retry(channel_key: str, body: PostIn) -> None:
    """Send a post that failed, or that waits here: at its own time if it can, else now."""
    _check_not_uploading(channel_key)
    try:
        outcome = retry(get_channel(channel_key), Ledger(), body.post_key, body.platform)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        wake_task.sync()
    if outcome.error and not outcome.remote_id:
        raise HTTPException(400, outcome.error)


class PostTimeIn(PostIn):
    publish_at: AwareDatetime


@app.post("/api/posts/{channel_key}/reschedule", status_code=204)
def post_reschedule(channel_key: str, body: PostTimeIn) -> None:
    _check_not_uploading(channel_key)
    try:
        reschedule(
            get_channel(channel_key),
            Ledger(),
            body.post_key,
            body.publish_at,
            platform=body.platform,
        )
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc
    wake_task.sync()


class VideoDetailsOut(BaseModel):
    id: str
    title: str
    description: str
    tags: list[str]
    category_id: str
    privacy: str
    publish_at: str | None = None
    default_language: str | None = None
    default_audio_language: str | None = None
    has_paid_promotion: bool


def _video_out(details: VideoDetails) -> VideoDetailsOut:
    return VideoDetailsOut(
        id=details.id,
        title=details.title,
        description=details.description,
        tags=list(details.tags),
        category_id=details.category_id,
        privacy=details.privacy,
        publish_at=details.publish_at.isoformat() if details.publish_at else None,
        default_language=details.default_language,
        default_audio_language=details.default_audio_language,
        has_paid_promotion=details.has_paid_promotion,
    )


@app.get("/api/videos/{channel_key}/all")
def get_videos(channel_key: str) -> list[VideoDetailsOut]:
    """Every upload on the channel, newest first."""
    try:
        return [_video_out(v) for v in list_videos(get_channel(channel_key))]
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc


class VideoTextIn(BaseModel):
    title: str
    description: str
    tags: list[str]
    category_id: str

    def to_text(self) -> VideoText:
        return VideoText(self.title, self.description, tuple(self.tags), self.category_id)


class BulkEditIn(BaseModel):
    find: str = ""
    replace: str = ""
    add_to_description: str = ""
    add_tags: list[str] = []
    category_id: str = ""


class BulkEditRequest(BaseModel):
    videos: list[VideoTextIn]
    edit: BulkEditIn = BulkEditIn()  # empty: only check the texts


class VideoTextOut(BaseModel):
    title: str
    description: str
    tags: list[str]
    category_id: str
    problem: str | None  # why YouTube would refuse it


@app.post("/api/videos/preview")
def post_videos_preview(body: BulkEditRequest) -> list[VideoTextOut]:
    """What an edit would make of these texts, in the same order. Sends nothing to YouTube."""
    edit = BulkEdit(**{**body.edit.model_dump(), "add_tags": tuple(body.edit.add_tags)})
    texts = [apply_edit(v.to_text(), edit) for v in body.videos]
    return [
        VideoTextOut(
            title=t.title,
            description=t.description,
            tags=list(t.tags),
            category_id=t.category_id,
            problem=problem_with(t),
        )
        for t in texts
    ]


@app.get("/api/videos/{channel_key}")
def get_video(channel_key: str, video_id: str) -> VideoDetailsOut:
    try:
        channel = get_channel(channel_key)
        details = get_video_details(channel, video_id)
    except (ConfigError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return _video_out(details)


class VideoUpdateIn(BaseModel):
    channel_key: str
    video_id: str
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str | None = None
    default_language: str | None = None
    default_audio_language: str | None = None
    contains_synthetic_media: bool | None = None
    has_paid_promotion: bool | None = None
    publish_at: str | None = None
    playlist_id: str | None = None
    expected: VideoTextIn | None = None  # the values the user saw before confirming


@app.post("/api/videos/update")
def post_video_update(body: VideoUpdateIn) -> VideoDetailsOut:
    try:
        channel = get_channel(body.channel_key)
        parsed_publish_at = parse_publish_at(body.publish_at) if body.publish_at else None
        details = update_video(
            channel,
            body.video_id,
            title=body.title,
            description=body.description,
            tags=body.tags,
            category_id=body.category_id,
            default_language=body.default_language,
            default_audio_language=body.default_audio_language,
            contains_synthetic_media=body.contains_synthetic_media,
            has_paid_promotion=body.has_paid_promotion,
            publish_at=parsed_publish_at,
            playlist_id=body.playlist_id or None,
            expected=body.expected.to_text() if body.expected else None,
        )
        Ledger().update_by_remote_id(
            channel.key,
            "youtube",
            details.id,
            title=details.title,
            publish_at=details.publish_at,
        )
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        # 429: the daily quota is used up, so there is no point in trying more videos today.
        quota = isinstance(exc, YouTubeAPIError) and out_of_quota(exc)
        raise HTTPException(429 if quota else 400, str(exc)) from exc
    return _video_out(details)


@app.post("/api/videos/{channel_key}/thumbnail", status_code=204)
def post_video_thumbnail(
    channel_key: str, video_id: str = Form(...), image: UploadFile = File(...)
) -> None:
    """Replace the thumbnail of an uploaded video."""
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "thumbnail"
            with path.open("wb") as f:
                shutil.copyfileobj(image.file, f)
            set_thumbnail(get_channel(channel_key), video_id, path)
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        quota = isinstance(exc, YouTubeAPIError) and out_of_quota(exc)
        raise HTTPException(429 if quota else 400, str(exc)) from exc


class CommentOut(BaseModel):
    id: str
    author: str
    text: str


@app.get("/api/comments/{channel_key}")
def get_comments(
    channel_key: str, video_id: str, limit: int = Query(MAX_COMMENTS, ge=1, le=MAX_COMMENTS)
) -> list[CommentOut]:
    # video_id is a query param, not a path segment: it can be a full pasted
    # YouTube URL (normalize_video_id handles that) containing slashes, which
    # a path segment can't hold — a URL-encoded slash decodes before routing
    # and would silently not match a {video_id} path parameter at all.
    try:
        channel = get_channel(channel_key)
        comments = filter_unanswered(list_comments(channel, video_id, max_results=limit))
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return [CommentOut(id=c.id, author=c.author, text=c.text) for c in comments]


class ScanResultOut(BaseModel):
    video_id: str
    title: str
    unanswered_count: int


@app.get("/api/comments/{channel_key}/scan")
def get_comments_scan(channel_key: str, video_limit: int | None = None) -> list[ScanResultOut]:
    """Check every video on channel_key for unanswered comments, so the UI
    doesn't need the user to already know which video ID to look at."""
    try:
        channel = get_channel(channel_key)
        results = scan_unanswered(channel, video_limit=video_limit)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return [
        ScanResultOut(video_id=r.video.id, title=r.video.title, unanswered_count=r.unanswered_count)
        for r in results
    ]


class DraftRequest(BaseModel):
    comment_text: str


class DraftResponse(BaseModel):
    draft: str | None = None
    error: str | None = None


@app.post("/api/comments/draft")
def post_draft(body: DraftRequest) -> DraftResponse:
    try:
        return DraftResponse(draft=draft_reply(body.comment_text))
    except AIError as exc:
        # Not an HTTP error: "no AI available" is an expected, handled case —
        # the frontend shows this and lets you type a reply manually.
        return DraftResponse(error=str(exc))


class ProviderOut(BaseModel):
    name: str
    label: str
    enabled: bool
    ready: bool
    model: str


@app.get("/api/ai")
def get_ai_providers() -> list[ProviderOut]:
    try:
        providers = provider_status()
    except AIError as exc:
        raise HTTPException(400, str(exc)) from exc
    return [
        ProviderOut(name=p.name, label=p.label, enabled=p.enabled, ready=p.ready, model=p.model)
        for p in providers
    ]


class AttachedFile(BaseModel):
    name: str
    data: Base64Bytes


def _attachments(files: list[AttachedFile]) -> Attachments:
    return read_attachments([(file.name, file.data) for file in files])


class DetailsRequest(BaseModel):
    source: str  # SRT captions, or any notes
    files: list[AttachedFile] = []
    write_in: WriteIn = "same"


class DetailsOut(BaseModel):
    titles: list[str]
    description: str
    tags: list[str]
    unconfirmed: list[str]  # numbers and links that no text source has
    images: list[str]  # what the AI saw in each attached image


@app.post("/api/ai/details")
def post_ai_details(body: DetailsRequest) -> DetailsOut:
    try:
        draft = suggest_details(body.source, _attachments(body.files), body.write_in)
    except AIError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _details_out(draft)


def _details_out(draft: VideoDetailsDraft) -> DetailsOut:
    return DetailsOut(
        titles=list(draft.titles),
        description=draft.description,
        tags=list(draft.tags),
        unconfirmed=list(draft.unconfirmed),
        images=list(draft.images),
    )


class FreeTimesRequest(BaseModel):
    video_ids: list[str]
    also_taken: list[AwareDatetime] = []  # given to other videos, but not saved yet
    start: AwareDatetime | None = None


@app.post("/api/videos/{channel_key}/free-times")
def post_free_times(channel_key: str, body: FreeTimesRequest) -> list[datetime]:
    """The channel's next free posting times, one for each video. Schedules nothing."""
    try:
        channel = get_channel(channel_key)
        return free_times(
            channel, Ledger(), body.video_ids, also_taken=body.also_taken, start=body.start
        )
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc


class CheckTimesRequest(BaseModel):
    times: dict[str, AwareDatetime]  # by video ID


@app.post("/api/videos/{channel_key}/check-times")
def post_check_times(channel_key: str, body: CheckTimesRequest) -> dict[str, str]:
    """What is wrong with these publish times, by video ID. Schedules nothing."""
    try:
        return time_problems(get_channel(channel_key), Ledger(), body.times)
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc


class SuggestRequest(BaseModel):
    video_id: str
    title: str
    description: str
    tags: list[str]
    language: str | None = None  # spoken in the video, to pick the right captions
    notes: str = ""
    files: list[AttachedFile] = []
    shared_files: bool = False  # attached for several videos at once
    write_in: WriteIn = "same"


@app.post("/api/videos/{channel_key}/suggest")
def post_video_suggestion(channel_key: str, body: SuggestRequest) -> DetailsOut:
    """Suggest details for an uploaded video from its captions, its current text, notes
    and attached files. Changes nothing on YouTube."""
    try:
        attached = _attachments(body.files)  # first: a bad file shouldn't cost YouTube quota
        captions = read_captions(get_channel(channel_key), body.video_id, body.language)
        draft = suggest_for_video(
            title=body.title,
            description=body.description,
            tags=body.tags,
            captions=captions,
            notes=body.notes,
            attached=attached,
            shared=body.shared_files,
            write_in=body.write_in,
        )
    except NotEnoughError as exc:
        # About this one video, unlike the errors below: others may still work.
        raise HTTPException(422, str(exc)) from exc
    except (AIError, ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        quota = isinstance(exc, YouTubeAPIError) and out_of_quota(exc)
        raise HTTPException(429 if quota else 400, str(exc)) from exc
    return _details_out(draft)


class ClipsRequest(BaseModel):
    srt: str
    count: int = Field(5, ge=1, le=10)


class ClipOut(BaseModel):
    start: float
    end: float
    title: str
    reason: str


@app.post("/api/ai/clips")
def post_ai_clips(body: ClipsRequest) -> list[ClipOut]:
    try:
        clips = find_clips(body.srt, body.count)
    except AIError as exc:
        raise HTTPException(400, str(exc)) from exc
    return [ClipOut(start=c.start, end=c.end, title=c.title, reason=c.reason) for c in clips]


class ReplyRequest(BaseModel):
    channel_key: str
    comment_id: str
    text: str


class ReplyResponse(BaseModel):
    id: str


@app.post("/api/comments/reply")
def post_reply(body: ReplyRequest) -> ReplyResponse:
    try:
        channel = get_channel(body.channel_key)
        new_id = reply_to_comment(channel, body.comment_id, body.text)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return ReplyResponse(id=new_id)


class FileFactsIn(BaseModel):
    """What the browser knows about a picked video."""

    seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size: int | None = None


@app.post("/api/upload/check")
def post_upload_check(body: FileFactsIn) -> dict[str, list[str]]:
    """Why each platform wouldn't take such a video, as far as that can be seen in the browser.
    The upload itself checks the whole file."""
    video = VideoInfo(**body.model_dump())
    return {
        "facebook": facebook_problems(video),
        "instagram": instagram_problems(video),
        "threads": threads_problems(video),
    }


class AlsoIn(BaseModel):
    """Another channel that gets the same video."""

    channel_key: str
    platforms: list[str] = Field(min_length=1)


_ALSO = TypeAdapter(list[AlsoIn])


class UploadResultOut(BaseModel):
    channel_key: str
    channel_name: str
    platform: str
    state: str  # as in the queue
    url: str | None
    error: str | None  # with a url: it is there, but a later step failed


class UploadResponse(BaseModel):
    scheduled_for: str | None
    results: list[UploadResultOut]


def _save_file(file: UploadFile, folder: Path, name: str) -> str:
    with (folder / name).open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return name


# A plain `def`, not `async def`: it blocks until every platform has the whole file, and
# FastAPI runs plain functions in a worker thread, so the other screens keep answering.
@app.post("/api/upload")
def post_upload(
    channel_key: str = Form(...),
    title: str = Form(...),
    platforms: list[str] = Form(["youtube"]),
    description: str = Form(""),
    caption: str = Form(""),
    threads_text: str = Form(""),
    tags: str = Form(""),
    category_id: str = Form("24"),
    privacy_status: str = Form("private"),
    playlist_id: str = Form(""),
    publish_at: str = Form(""),
    contains_synthetic_media: bool = Form(False),
    has_paid_promotion: bool = Form(False),
    made_for_kids: bool = Form(False),
    default_language: str = Form(""),
    default_audio_language: str = Form(""),
    related_video_id: str = Form(""),
    instagram_collaborators: list[str] = Form([]),  # usernames, for the first channel's Reel
    facebook_collaborators: list[str] = Form([]),  # Page IDs, the same
    also: str = Form("[]"),  # JSON: AlsoIn for each other channel. None unless they are named
    again: bool = Form(False),  # even if a platform already has this video
    video: UploadFile = File(...),
    meta_video: UploadFile | None = File(None),  # instead of `video`, except on YouTube
    thumbnail: UploadFile | None = File(None),
) -> UploadResponse:
    if privacy_status not in VALID_PRIVACY:
        raise HTTPException(400, f"privacy_status must be one of {sorted(VALID_PRIVACY)}")
    try:
        channel = get_channel(channel_key)
        others = [(get_channel(a.channel_key), a.platforms) for a in _ALSO.validate_json(also)]
        at = parse_publish_at(publish_at) if publish_at else None
        folder = uploads.new_folder(title)
    except (ConfigError, ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc

    ledger = Ledger()
    targets = [(channel, folder)]
    try:
        # The prefixes keep files with the same name apart.
        fields: dict[str, object] = {
            "video": _save_file(video, folder, _upload_name(video.filename, "upload.mp4")),
            "title": title,
            "description": description,
            "caption": caption,
            "threads_text": threads_text,
            "tags": split_list(tags),
            "platforms": platforms,
            "ai_label": contains_synthetic_media,
            "collaborators": {
                k: v
                for k, v in {
                    "instagram": instagram_collaborators,
                    "facebook": facebook_collaborators,
                }.items()
                if v
            },
        }
        everywhere = {*platforms, *(p for _, theirs in others for p in theirs)}
        if meta_video is not None and meta_video.filename:
            name = "meta-" + _upload_name(meta_video.filename, "upload.mp4")
            saved = _save_file(meta_video, folder, name)
            fields["files"] = {p: saved for p in sorted(everywhere - {"youtube"})}
        if "youtube" in everywhere:
            fields["youtube"] = {
                "category_id": category_id,
                "privacy": privacy_status,
                "made_for_kids": made_for_kids,
                "paid_promotion": has_paid_promotion,
                **{
                    k: v
                    for k, v in {
                        "playlist_id": playlist_id,
                        "language": default_language,
                        "audio_language": default_audio_language,
                        "related_video_id": related_video_id,
                    }.items()
                    if v
                },
            }
            if thumbnail is not None and thumbnail.filename:
                name = "thumbnail-" + _upload_name(thumbnail.filename, "image")
                fields["thumbnail"] = _save_file(thumbnail, folder, name)
        uploads.write_post(folder, fields)
        for other, theirs in others:
            targets.append((other, uploads.copy_post(folder, title, fields, theirs)))
        sent = send_all(targets, ledger, at, again=again)
    except RepeatError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ManifestError as exc:
        raise HTTPException(400, exc.reasons) from exc
    except _QUEUE_ERRORS as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        for target, its_folder in targets:  # removes the folders if nothing was recorded
            uploads.clean_up(ledger, target.key, post_key(target, its_folder))
        wake_task.sync()

    outcomes = [(target, o) for (target, _), found in zip(targets, sent, strict=True)
                for o in found]
    rows = [ledger.get(target.key, o.item.post_key, o.item.platform) for target, o in outcomes]
    if all(r and r.state == "failed" for r in rows):
        # Nothing was created anywhere, so the form can simply be sent again.
        for target, o in outcomes:
            ledger.forget(target.key, o.item.post_key, o.item.platform)
            uploads.clean_up(ledger, target.key, o.item.post_key)
        raise HTTPException(400, " ".join(
            (f"{target.display_name}: " if others else "") + (o.error or "")
            for target, o in outcomes
        ))
    return UploadResponse(
        scheduled_for=at.isoformat() if at else None,
        results=[
            UploadResultOut(
                channel_key=target.key,
                channel_name=target.display_name,
                platform=o.item.platform,
                state=row.state if row else "failed",
                url=o.permalink,
                error=o.error,
            )
            for (target, o), row in zip(outcomes, rows, strict=True)
        ],
    )


class EditPathResponse(BaseModel):
    output_path: str


# All edit/* endpoints operate on local file paths already on this machine
# (not uploads) — this is a local desktop-style tool editing your own files
# in place, not a remote service receiving file bytes over HTTP.


class TrimRequest(BaseModel):
    input_path: str
    output_path: str
    start: str | None = None
    duration: str | None = None
    fast: bool = False


@app.post("/api/edit/trim")
def post_edit_trim(body: TrimRequest) -> EditPathResponse:
    try:
        result = trim_clip(
            Path(body.input_path),
            Path(body.output_path),
            start=body.start,
            duration=body.duration,
            fast=body.fast,
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class ConcatRequest(BaseModel):
    input_paths: list[str]
    output_path: str


@app.post("/api/edit/concat")
def post_edit_concat(body: ConcatRequest) -> EditPathResponse:
    try:
        result = concat_clips([Path(p) for p in body.input_paths], Path(body.output_path))
    except (FileNotFoundError, ValueError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class SilenceCutRequest(BaseModel):
    input_path: str
    output_path: str
    threshold: str | None = None
    margin: str | None = None


@app.post("/api/edit/silence-cut")
def post_edit_silence_cut(body: SilenceCutRequest) -> EditPathResponse:
    try:
        result = remove_silence(
            Path(body.input_path),
            Path(body.output_path),
            threshold=body.threshold,
            margin=body.margin,
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class CaptionsRequest(BaseModel):
    input_path: str
    output_path: str
    model_size: str = "small"
    language: str | None = None


@app.post("/api/edit/captions")
def post_edit_captions(body: CaptionsRequest) -> EditPathResponse:
    try:
        result = transcribe_to_srt(
            Path(body.input_path),
            Path(body.output_path),
            model_size=body.model_size,
            language=body.language,
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class BurnCaptionsRequest(BaseModel):
    video_path: str
    srt_path: str
    output_path: str


@app.post("/api/edit/burn-captions")
def post_edit_burn_captions(body: BurnCaptionsRequest) -> EditPathResponse:
    try:
        result = burn_in_captions(
            Path(body.video_path), Path(body.srt_path), Path(body.output_path)
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class AddMusicRequest(BaseModel):
    video_path: str
    music_path: str
    output_path: str
    volume: float = Field(0.25, ge=0, le=1)


@app.post("/api/edit/add-music")
def post_edit_add_music(body: AddMusicRequest) -> EditPathResponse:
    try:
        result = add_music(
            Path(body.video_path),
            Path(body.music_path),
            Path(body.output_path),
            volume=body.volume,
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class VerticalRequest(BaseModel):
    input_path: str
    output_path: str


@app.post("/api/edit/vertical")
def post_edit_vertical(body: VerticalRequest) -> EditPathResponse:
    try:
        result = pad_to_vertical(Path(body.input_path), Path(body.output_path))
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class FramesRequest(BaseModel):
    input_path: str


class FrameOut(BaseModel):
    at: str  # seconds, for ThumbnailRequest.timestamp
    image: str  # a data: URL


@app.post("/api/edit/frames")
def post_edit_frames(body: FramesRequest) -> list[FrameOut]:
    """Small pictures from a video, to choose a thumbnail from. Writes no file."""
    try:
        frames = sample_frames(Path(body.input_path))
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return [
        FrameOut(at=f.at, image=f"data:image/jpeg;base64,{base64.b64encode(f.jpeg).decode()}")
        for f in frames
    ]


class ThumbnailRequest(BaseModel):
    input_path: str
    output_path: str
    timestamp: str = "2"
    text: str | None = None


@app.post("/api/edit/thumbnail")
def post_edit_thumbnail(body: ThumbnailRequest) -> EditPathResponse:
    try:
        result = extract_thumbnail(
            Path(body.input_path),
            Path(body.output_path),
            timestamp=body.timestamp,
            overlay_text=body.text,
        )
    except (FileNotFoundError, EditError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return EditPathResponse(output_path=str(result))


class WebApp(StaticFiles):
    """The built React app. Its screens have paths of their own (/queue, /help/ai) but are all
    one page, so a path that isn't a file gets index.html, and the page shows that screen."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            url_path = scope["path"]
            is_file = "." in url_path.rsplit("/", 1)[-1]
            if exc.status_code != 404 or is_file or url_path.startswith("/api/"):
                raise
            return await super().get_response("index.html", scope)


# Serve the built React app (`npm run build` in web/, output web/dist) from
# this same FastAPI process — so `reelmanch serve` is one process, one
# port, no separate frontend server needed for normal use. Mounted last so
# it never shadows the /api/* routes above.
_WEB_DIST = REPO_ROOT / "web" / "dist"
if _WEB_DIST.exists():
    app.mount("/", WebApp(directory=str(_WEB_DIST), html=True), name="web")
