"""ReelManch command-line interface.

Thin dispatcher only — each command delegates to a platform module
(reelmanch.youtube.*, reelmanch.posts.*, reelmanch.edit.*).
No business logic lives here.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args
from zoneinfo import ZoneInfo

import click
import yaml
from dotenv import load_dotenv
from googleapiclient.errors import HttpError

from reelmanch.ai import (
    AIError,
    Attachments,
    VideoDetailsDraft,
    WriteIn,
    find_clips,
    provider_status,
    read_attachments,
    suggest_details,
    suggest_for_video,
)
from reelmanch.config import ChannelConfig, ConfigError, get_channel, load_channels
from reelmanch.edit.captions import transcribe_to_srt
from reelmanch.edit.clips import add_music, burn_in_captions
from reelmanch.edit.clips import concat as concat_clips
from reelmanch.edit.clips import trim as trim_clip
from reelmanch.edit.errors import EditError
from reelmanch.edit.silence import remove_silence
from reelmanch.edit.thumbnail import extract_thumbnail
from reelmanch.edit.vertical import pad_to_vertical
from reelmanch.meta import accounts as meta_accounts
from reelmanch.meta import threads_account
from reelmanch.posts import uploads, wake_task, worker
from reelmanch.posts.ledger import Ledger
from reelmanch.posts.manifest import COLLABORATIVE, PLATFORMS, ManifestError
from reelmanch.posts.queue import (
    UPLOADING_HINT,
    Outcome,
    PlanItem,
    QueueError,
    free_times,
    is_late,
    time_problems,
)
from reelmanch.posts.queue import adopt as adopt_post
from reelmanch.posts.queue import check as check_post
from reelmanch.posts.queue import plan as plan_posts
from reelmanch.posts.queue import reschedule as reschedule_post
from reelmanch.posts.queue import retry as retry_post
from reelmanch.posts.queue import schedule as schedule_posts
from reelmanch.posts.queue import send_all as send_posts
from reelmanch.posts.queue import status as queue_status
from reelmanch.posts.queue import update as update_post
from reelmanch.publisher import PLATFORM_NAMES, PlatformError
from reelmanch.text import ascii_only, split_list
from reelmanch.youtube.analytics import get_summary
from reelmanch.youtube.auth import get_credentials_for_profile
from reelmanch.youtube.bulk import (
    BulkEdit,
    Change,
    apply_edit,
    list_videos,
    problem_with,
    save_changes,
    text_of,
)
from reelmanch.youtube.captions import read_captions
from reelmanch.youtube.client import check_signed_in_channel, signed_in_channel
from reelmanch.youtube.comments import MAX_COMMENTS, scan_unanswered
from reelmanch.youtube.comments import review as review_comments
from reelmanch.youtube.errors import YouTubeAPIError, clean_message
from reelmanch.youtube.upload import (
    VideoDetails,
    parse_publish_at,
    reschedule_video,
    set_synthetic_media,
    update_video,
    upload_video,
)

_attach_option = click.option(
    "--attach",
    multiple=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="A file or image to use as reference. Repeat it for more.",
)
_write_in_option = click.option(
    "--write-in",
    type=click.Choice(get_args(WriteIn)),
    default="same",
    show_default=True,
    help="Language of the suggestions; 'same' is the language of the video.",
)
_platform_option = click.option(
    "--platform", type=click.Choice(PLATFORMS), default="youtube", show_default=True
)


@click.group()
def main() -> None:
    """Local automation for editing, uploading, and tracking channel content."""
    load_dotenv()


@main.command("channels")
def list_channels() -> None:
    """List channels configured in channels.yaml."""
    try:
        channels = load_channels()
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    for key, ch in channels.items():
        click.echo(f"{key}\t{ch.display_name}")


@main.command()
@click.argument("channel_key")
@click.option(
    "--profile",
    default=None,
    help=(
        "Which credential profile to authorize (see channels.yaml's 'credentials:' "
        "list, e.g. a fallback profile from a second Google Cloud project for when "
        "the primary's API quota is exhausted). Defaults to the primary (first) profile."
    ),
)
def auth(channel_key: str, profile: str | None) -> None:
    """Run the one-time OAuth consent flow for CHANNEL_KEY and cache its token."""
    try:
        channel = get_channel(channel_key)
        if profile is None:
            target = channel.credentials[0]
        else:
            matches = [p for p in channel.credentials if p.label == profile]
            if not matches:
                available = ", ".join(p.label for p in channel.credentials)
                raise click.ClickException(
                    f"No credential profile named '{profile}' on '{channel_key}'. "
                    f"Available: {available}"
                )
            target = matches[0]
        actual = signed_in_channel(get_credentials_for_profile(target))
        check_signed_in_channel(channel, target, actual)
    except (ConfigError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    except HttpError as exc:
        raise click.ClickException(
            f"Signed in, but YouTube refused the first request: {clean_message(exc)}"
        ) from exc
    click.echo(f"Signed in to YouTube channel '{ascii_only(actual.title)}' ({actual.id}).")
    if not channel.channel_id:
        click.echo(
            f"Not the right one? Delete {target.token_file} and run this again. If it is, add "
            f"this line to '{channel.key}' in channels.yaml, so no other channel is ever used:\n"
            f"    channel_id: {actual.id}"
        )


@main.command()
@click.argument("channel_key")
@click.argument("video_path", type=click.Path(exists=True, path_type=Path))
@click.option("--title", required=True)
@click.option("--description", default="")
@click.option("--tags", default="", help="Comma-separated tags.")
@click.option(
    "--category-id", default="24", help="YouTube category ID (default: 24, Entertainment)."
)
@click.option(
    "--privacy",
    "privacy_status",
    type=click.Choice(["private", "unlisted", "public"]),
    default="private",
    help="Defaults to private so you can review before publishing.",
)
@click.option("--thumbnail", type=click.Path(exists=True, path_type=Path), default=None)
@click.option("--playlist-id", default=None)
@click.option(
    "--schedule",
    "schedule_at",
    default=None,
    metavar="ISO8601",
    help=(
        "Schedule the publish instead of using --privacy directly - the video "
        "uploads as private and YouTube auto-publishes it at this time. "
        "Needs a timezone, e.g. 2026-09-20T18:30:00+05:30 or "
        "2026-09-20T13:00:00Z."
    ),
)
@click.option(
    "--related-video-id",
    default=None,
    help="Link to another of your own videos (bare ID or full URL) - added as a "
    "line at the top of the description, e.g. a Short linking to its full episode.",
)
@click.option(
    "--paid-promotion", is_flag=True, default=False, help="Studio's 'Paid promotion' toggle."
)
@click.option(
    "--synthetic-media",
    is_flag=True,
    default=False,
    help="Studio's 'Altered or synthetic content' disclosure - mark the video as AI-generated.",
)
@click.option(
    "--language",
    "default_language",
    default=None,
    help="Title/description language, BCP-47 (e.g. hi).",
)
@click.option(
    "--audio-language",
    "default_audio_language",
    default=None,
    help="Video language, BCP-47 (e.g. hi).",
)
@click.option(
    "--made-for-kids", is_flag=True, default=False, help="Studio's 'Made for kids' answer."
)
def upload(
    channel_key: str,
    video_path: Path,
    title: str,
    description: str,
    tags: str,
    category_id: str,
    privacy_status: str,
    thumbnail: Path | None,
    playlist_id: str | None,
    schedule_at: str | None,
    related_video_id: str | None,
    paid_promotion: bool,
    synthetic_media: bool,
    default_language: str | None,
    default_audio_language: str | None,
    made_for_kids: bool,
) -> None:
    """Upload VIDEO_PATH to CHANNEL_KEY."""
    tag_list = split_list(tags)
    try:
        publish_at = parse_publish_at(schedule_at) if schedule_at else None
        channel = get_channel(channel_key)
        upload_video(
            channel=channel,
            video_path=video_path,
            title=title,
            description=description,
            tags=tag_list,
            category_id=category_id,
            privacy_status=privacy_status,
            thumbnail_path=thumbnail,
            playlist_id=playlist_id,
            publish_at=publish_at,
            related_video_id=related_video_id,
            has_paid_promotion=paid_promotion,
            contains_synthetic_media=synthetic_media,
            default_language=default_language,
            default_audio_language=default_audio_language,
            made_for_kids=made_for_kids,
        )
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.group()
def videos() -> None:
    """Change settings on videos that are already uploaded."""


@videos.command("ai-label")
@click.argument("channel_key")
@click.argument("video_ids", nargs=-1)
@click.option("--all", "all_videos", is_flag=True, help="Every upload on the channel.")
@click.option("--off", is_flag=True, help="Remove the AI-generated label instead of setting it.")
def videos_ai_label(
    channel_key: str, video_ids: tuple[str, ...], all_videos: bool, off: bool
) -> None:
    """Mark VIDEO_IDS (or --all) on CHANNEL_KEY as AI-generated ('Altered or synthetic content')."""
    if bool(video_ids) == all_videos:
        raise click.ClickException("Pass either one or more VIDEO_IDS or --all, not both.")
    try:
        channel = get_channel(channel_key)
        updated = set_synthetic_media(channel, video_ids, value=not off)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    state = "removed from" if off else "set on"
    click.echo(f"AI-generated label {state} {len(updated)} video(s).")


@videos.command("reschedule")
@click.argument("channel_key")
@click.argument("video_id")
@click.argument("schedule_at", metavar="ISO8601")
@click.option(
    "--synthetic-media/--no-synthetic-media",
    "synthetic_media",
    required=True,
    help="The video's AI-generated label, sent again: the API can't read it back to keep it.",
)
def videos_reschedule(
    channel_key: str, video_id: str, schedule_at: str, synthetic_media: bool
) -> None:
    """Move scheduled (private) VIDEO_ID on CHANNEL_KEY to ISO8601 (with a timezone)."""
    try:
        publish_at = parse_publish_at(schedule_at)
        channel = get_channel(channel_key)
        reschedule_video(
            channel, video_id, publish_at, contains_synthetic_media=synthetic_media
        )
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc


@videos.command("update")
@click.argument("channel_key")
@click.argument("video_id")
@click.option("--title", default=None)
@click.option("--description", default=None)
@click.option("--tags", default=None, help="Comma-separated tags.")
@click.option("--category-id", default=None)
@click.option("--language", "default_language", default=None)
@click.option("--audio-language", "default_audio_language", default=None)
@click.option("--synthetic-media/--no-synthetic-media", "synthetic_media", default=None)
@click.option("--paid-promotion/--no-paid-promotion", "paid_promotion", default=None)
@click.option("--made-for-kids/--not-made-for-kids", "made_for_kids", default=None)
@click.option("--schedule", "schedule_at", default=None, metavar="ISO8601")
@click.option("--thumbnail", type=click.Path(exists=True, path_type=Path), default=None)
@click.option("--playlist-id", default=None)
def videos_update(
    channel_key: str,
    video_id: str,
    title: str | None,
    description: str | None,
    tags: str | None,
    category_id: str | None,
    default_language: str | None,
    default_audio_language: str | None,
    synthetic_media: bool | None,
    paid_promotion: bool | None,
    made_for_kids: bool | None,
    schedule_at: str | None,
    thumbnail: Path | None,
    playlist_id: str | None,
) -> None:
    """Update metadata, schedule, thumbnail, or playlist on VIDEO_ID."""
    tag_list = split_list(tags) if tags is not None else None
    try:
        publish_at = parse_publish_at(schedule_at) if schedule_at else None
        channel = get_channel(channel_key)
        details = update_video(
            channel,
            video_id,
            title=title,
            description=description,
            tags=tag_list,
            category_id=category_id,
            default_language=default_language,
            default_audio_language=default_audio_language,
            contains_synthetic_media=synthetic_media,
            has_paid_promotion=paid_promotion,
            made_for_kids=made_for_kids,
            publish_at=publish_at,
            thumbnail_path=thumbnail,
            playlist_id=playlist_id,
        )
        Ledger().update_by_remote_id(
            channel.key,
            "youtube",
            details.id,
            title=details.title,
            publish_at=details.publish_at,
        )
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Updated {details.id}: {ascii_only(details.title)}")


@videos.command("list")
@click.argument("channel_key")
@click.argument("video_ids", nargs=-1)
def videos_list(channel_key: str, video_ids: tuple[str, ...]) -> None:
    """Show ID, visibility and title of VIDEO_IDS, or of every upload on CHANNEL_KEY."""
    try:
        channel = get_channel(channel_key)
        found = list_videos(channel, video_ids)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    for video in found:
        when = f" until {_local(channel.timezone, video.publish_at)}" if video.publish_at else ""
        click.echo(f"{video.id}  {video.privacy}{when}  {ascii_only(video.title)}")


@videos.command("bulk-edit")
@click.argument("channel_key")
@click.argument("video_ids", nargs=-1)
@click.option("--all", "all_videos", is_flag=True, help="Every upload on the channel.")
@click.option("--find", default="", help="Text to replace in titles and descriptions.")
@click.option("--replace", "replacement", default="", help="What --find becomes. Default: nothing.")
@click.option("--add-to-description", default="", help="Text to add at the end.")
@click.option("--add-tags", default="", help="Comma-separated tags to add.")
@click.option("--category-id", default="")
@click.option("--dry-run", is_flag=True, help="Show the changes only.")
@click.option("--yes", is_flag=True, help="Don't ask before changing the videos.")
def videos_bulk_edit(
    channel_key: str,
    video_ids: tuple[str, ...],
    all_videos: bool,
    find: str,
    replacement: str,
    add_to_description: str,
    add_tags: str,
    category_id: str,
    dry_run: bool,
    yes: bool,
) -> None:
    """Change titles, descriptions, tags or category on VIDEO_IDS (or --all), after a preview."""
    if bool(video_ids) == all_videos:
        raise click.ClickException("Pass either one or more VIDEO_IDS or --all, not both.")
    edit = BulkEdit(
        find=find,
        replace=replacement,
        add_to_description=add_to_description,
        add_tags=tuple(split_list(add_tags)),
        category_id=category_id,
    )
    try:
        channel = get_channel(channel_key)
        found = list_videos(channel, video_ids)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    changes = [Change(v.id, text_of(v), apply_edit(text_of(v), edit)) for v in found]
    changes = [c for c in changes if c.after != c.before]
    if not changes:
        click.echo("Nothing to change.")
        return
    problems = [f"{c.video_id}: {p}" for c in changes if (p := problem_with(c.after))]
    for change in changes:
        _echo_change(change)
    if problems:
        raise click.ClickException("Nothing was changed.\n" + "\n".join(problems))
    if dry_run:
        return
    if not yes:
        click.confirm(f"Change {len(changes)} video(s) on YouTube?", abort=True)

    ledger = Ledger()
    saved: list[str] = []

    def report(change: Change, result: VideoDetails | YouTubeAPIError) -> None:
        if isinstance(result, YouTubeAPIError):
            click.echo(f"Not changed: {change.video_id}: {ascii_only(str(result))}", err=True)
            return
        saved.append(result.id)
        ledger.update_by_remote_id(channel.key, "youtube", result.id, title=result.title)
        click.echo(f"Updated {result.id}")

    try:
        save_changes(channel, changes, report)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if len(saved) < len(changes):
        raise click.ClickException(f"Changed {len(saved)} of {len(changes)} videos.")


@videos.command("schedule")
@click.argument("channel_key")
@click.argument("video_ids", nargs=-1, required=True)
@click.option("--start", "start_at", default=None, metavar="ISO8601",
              help="No publish time before this (with a timezone).")
@click.option(
    "--synthetic-media/--no-synthetic-media",
    "synthetic_media",
    required=True,
    help="The videos' AI-generated label, sent again: the API can't read it back to keep it.",
)
@click.option("--dry-run", is_flag=True, help="Show the times only.")
@click.option("--yes", is_flag=True, help="Don't ask before scheduling.")
def videos_schedule(
    channel_key: str,
    video_ids: tuple[str, ...],
    start_at: str | None,
    synthetic_media: bool,
    dry_run: bool,
    yes: bool,
) -> None:
    """Give private VIDEO_IDS the channel's next free posting times, in the order given."""
    ledger = Ledger()
    try:
        channel = get_channel(channel_key)
        start = parse_publish_at(start_at) if start_at else None
        found = list_videos(channel, video_ids)
        not_private = [v.id for v in found if v.privacy != "private"]
        if not_private:
            raise click.ClickException(f"Not private: {', '.join(not_private)}.")
        ids = [v.id for v in found]
        times = dict(zip(ids, free_times(channel, ledger, ids, start=start), strict=True))
        for video in found:
            click.echo(
                f"{_local(channel.timezone, times[video.id])}  {video.id}  "
                f"{ascii_only(video.title)}"
            )
        if dry_run:
            return
        if not yes:
            click.confirm(f"Schedule {len(ids)} video(s) on YouTube?", abort=True)
        if problems := time_problems(channel, ledger, times):
            raise click.ClickException("The times changed in the meantime. Run it again: "
                                       + "; ".join(f"{k}: {v}" for k, v in problems.items()))
        for video_id, at in times.items():
            update_video(
                channel, video_id, publish_at=at, contains_synthetic_media=synthetic_media
            )
            ledger.update_by_remote_id(channel.key, "youtube", video_id, publish_at=at)
            click.echo(f"Scheduled {video_id}")
    except (ConfigError, FileNotFoundError, ValueError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc


@videos.command("suggest")
@click.argument("channel_key")
@click.argument("video_id")
@click.argument("output_path", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--notes", default="", help="What the video shows, if its captions don't say.")
@_attach_option
@_write_in_option
def videos_suggest(
    channel_key: str,
    video_id: str,
    output_path: Path,
    notes: str,
    attach: tuple[Path, ...],
    write_in: WriteIn,
) -> None:
    """Suggest better details for VIDEO_ID from its captions, current text, --notes and files.

    Writes them to OUTPUT_PATH as YAML. Changes nothing on YouTube.
    """
    _check_new_file(output_path)
    try:
        attached = _read_attached(attach)
        channel = get_channel(channel_key)
        video = list_videos(channel, [video_id])[0]
        draft = suggest_for_video(
            title=video.title,
            description=video.description,
            tags=video.tags,
            captions=read_captions(channel, video.id, video.default_audio_language),
            notes=notes,
            attached=attached,
            write_in=write_in,
        )
    except (AIError, ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc
    _write_draft(draft, output_path)


def _echo_change(change: Change) -> None:
    before, after = change.before, change.after
    click.echo(f"{change.video_id}  {ascii_only(before.title)}")
    for name, old, new in (
        ("title", before.title, after.title),
        ("description", before.description, after.description),
        ("tags", ", ".join(before.tags), ", ".join(after.tags)),
        ("category", before.category_id, after.category_id),
    ):
        if old != new:
            click.echo(f"  {name}\n    old: {ascii_only(old)}\n    new: {ascii_only(new)}")


@main.group()
def post() -> None:
    """Posting queue: schedule post.yaml folders into a channel's daily slots."""


def _local(channel_tz: str, when: datetime | None) -> str:
    return when.astimezone(ZoneInfo(channel_tz)).strftime("%a %d %b %H:%M") if when else "-"


def _echo_plan(channel: ChannelConfig, items: list[PlanItem]) -> None:
    for item in items:
        when = _local(channel.timezone, item.publish_at)
        note = f"skip: {item.skip_reason}" if item.skip_reason else "upload"
        click.echo(f"  {when:<17} {item.platform:<9} {note:<32} {item.post_key}")


def _echo_outcome(channel: ChannelConfig, outcome: Outcome) -> None:
    item = outcome.item
    if outcome.taken_by_other_run:
        text = f"skipped, {item.skip_reason}"
    elif outcome.queued:
        text = f"waiting here for {_local(channel.timezone, item.publish_at)}"
    elif outcome.remote_id:
        text = outcome.permalink or outcome.remote_id
        if outcome.error:
            text += f" but: {outcome.error}"
    else:
        text = f"not sent: {outcome.error}"
    click.echo(f"{item.platform:<10} {item.post_key}: {ascii_only(text)}")


def _echo_waiting(outcomes: list[Outcome]) -> None:
    if any(o.queued for o in outcomes) and not wake_task.is_on():
        click.echo("Waiting posts are sent from this computer: keep `reelmanch serve` running, "
                   "or see `reelmanch worker --help`.")


@post.command("send")
@click.argument("channel_key")
@click.argument("video_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--to", "platforms", multiple=True, required=True, type=click.Choice(PLATFORMS),
              help="Where to post it. Repeat it for more.")
@click.option("--title", required=True)
@click.option("--description", default="")
@click.option("--caption", default="", help="Instagram's text. Default: the description or title.")
@click.option("--threads-text", default="",
              help="Threads' text, up to 500 characters. Default: the caption or the title.")
@click.option("--ai-label", is_flag=True, help="Tell every platform that it was made with AI.")
@click.option("--at", "schedule_at", default=None, metavar="ISO8601",
              help="Go live at this time (with a timezone). Default: now.")
@click.option("--also-on", "other_keys", multiple=True, metavar="CHANNEL_KEY",
              help="Post it on this channel too, to the same platforms. Repeat it for more.")
@click.option("--collaborator", "collaborators", multiple=True, type=(click.Choice(COLLABORATIVE),
              str), metavar="PLATFORM ACCOUNT",
              help="Invite an account to share CHANNEL_KEY's post: instagram USERNAME (up to 3) "
              "or facebook PAGE_ID. Repeat it for more.")
@click.option("--again", is_flag=True, help="Post it even if a platform already has this video.")
@click.option("--yes", is_flag=True, help="Don't ask before posting.")
def post_send(
    channel_key: str,
    video_path: Path,
    platforms: tuple[str, ...],
    title: str,
    description: str,
    caption: str,
    threads_text: str,
    ai_label: bool,
    schedule_at: str | None,
    other_keys: tuple[str, ...],
    collaborators: tuple[tuple[str, str], ...],
    again: bool,
    yes: bool,
) -> None:
    """Post one video on CHANNEL_KEY, now or at a set time.

    Without --at, everyone sees it at once, except on YouTube, which keeps it private. Threads
    gets the video from Instagram, so it needs both: --to instagram --to threads.
    """
    ledger = Ledger()
    targets: list[tuple[ChannelConfig, Path]] = []
    try:
        channel = get_channel(channel_key)
        others = [get_channel(key) for key in other_keys]
        at = parse_publish_at(schedule_at) if schedule_at else None
        public = [PLATFORM_NAMES[p] for p in platforms if at or p != "youtube"]
        if public and not yes:
            when = f"on {_local(channel.timezone, at)}" if at else "right now"
            names = ", ".join(ascii_only(c.display_name) for c in (channel, *others))
            click.confirm(
                f"Post publicly on {' and '.join(public)} {when}, for {names}?", abort=True
            )
        folder = uploads.new_folder(title)
        targets.append((channel, folder))
        shutil.copyfile(video_path, folder / video_path.name)
        fields: dict[str, object] = {
            "video": video_path.name,
            "title": title,
            "description": description,
            "caption": caption,
            "threads_text": threads_text,
            "ai_label": ai_label,
            "platforms": list(dict.fromkeys(platforms)),
            "collaborators": {
                p: accounts
                for p in COLLABORATIVE
                if (accounts := [account for where, account in collaborators if where == p])
            },
        }
        uploads.write_post(folder, fields)
        for other in others:
            copy = uploads.copy_post(folder, title, fields, list(dict.fromkeys(platforms)))
            targets.append((other, copy))
        sent = send_posts(targets, ledger, at, again=again)
    except (ConfigError, ManifestError, QueueError, ValueError, PlatformError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        for target, its_folder in targets:
            if key := uploads.key_of(its_folder):
                uploads.clean_up(ledger, target.key, key)
    wake_task.sync()
    outcomes = []
    for (target, _), found in zip(targets, sent, strict=True):
        outcomes += found
        if others:
            click.echo(f"{ascii_only(target.display_name)}:")
        for outcome in found:
            _echo_outcome(target, outcome)
    _echo_waiting(outcomes)
    if any(o.error and not o.remote_id for o in outcomes):
        raise click.ClickException("Not everything was sent. See `reelmanch post status`.")


@post.command("schedule")
@click.argument("channel_key")
@click.argument("folders", nargs=-1, required=True,
                type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, help="Show the plan only; upload nothing.")
@click.option("--start", "start_at", default=None, metavar="ISO8601",
              help="Use slots from this time on (default: the next free one).")
@click.option("--yes", is_flag=True, help="Don't ask before uploading.")
def post_schedule(
    channel_key: str, folders: tuple[Path, ...], dry_run: bool, start_at: str | None, yes: bool
) -> None:
    """Give each post in FOLDERS the next free slot on CHANNEL_KEY and upload it scheduled."""
    try:
        channel = get_channel(channel_key)
        start = parse_publish_at(start_at) if start_at else None
        ledger = Ledger()
        items = plan_posts(channel, folders, ledger, start=start)
        click.echo(f"Plan for {channel.key} ({channel.timezone}):")
        _echo_plan(channel, items)
        todo = [i for i in items if not i.skip_reason]
        if dry_run or not todo:
            click.echo("Nothing uploaded." if not todo else "Dry run - nothing uploaded.")
            return
        if not yes and not click.confirm(f"Upload {len(todo)} post(s) scheduled as above?"):
            return
        outcomes = schedule_posts(channel, folders, ledger, planned=items)
    except (ConfigError, ManifestError, QueueError, ValueError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    wake_task.sync()
    for o in outcomes:
        if o.error or o.queued or o.taken_by_other_run:
            _echo_outcome(channel, o)
    _echo_waiting(outcomes)
    failed = [o for o in outcomes if o.error and not o.remote_id]
    if failed:
        raise click.ClickException(
            f"Stopped at {failed[0].item.post_key}: {ascii_only(failed[0].error or '')}. "
            "Fix it and run the same command again; finished posts are skipped."
        )
    click.echo(f"Done: {sum(1 for o in outcomes if o.remote_id or o.queued)} scheduled.")


@post.command("status")
@click.argument("channel_key")
@click.option("--no-refresh", is_flag=True, help="Show the ledger without asking the platforms.")
def post_status(channel_key: str, no_refresh: bool) -> None:
    """Show CHANNEL_KEY's queued and published posts."""
    try:
        channel = get_channel(channel_key)
        rows = queue_status(channel, Ledger(), refresh=not no_refresh)
    except (ConfigError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not rows:
        click.echo("Nothing in the ledger for this channel yet.")
    now = datetime.now(UTC)
    for r in rows:
        when = _local(channel.timezone, r.publish_at)
        problem = f"  ! {ascii_only(r.error)}" if r.error else ""
        if r.state == "uploading":
            problem += f"  ! {UPLOADING_HINT}"
        if is_late(r, now):
            problem += "  ! over a day late: `post retry` posts it now"
        click.echo(f"{when:<17} {r.platform:<9} {r.state:<11} {r.remote_id or '-':<12} "
                   f"{r.post_key}{problem}")


@post.command("reschedule")
@click.argument("channel_key")
@click.argument("key")
@click.argument("schedule_at", metavar="ISO8601")
@_platform_option
def post_reschedule(channel_key: str, key: str, schedule_at: str, platform: str) -> None:
    """Move post KEY (as `post status` shows it) on CHANNEL_KEY to ISO8601."""
    try:
        channel = get_channel(channel_key)
        row = reschedule_post(
            channel, Ledger(), key, parse_publish_at(schedule_at), platform=platform
        )
        wake_task.sync()
    except (ConfigError, ManifestError, QueueError, ValueError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{key}: now {_local(channel.timezone, row.publish_at)}")


@post.command("update")
@click.argument("channel_key")
@click.argument("key")
@_platform_option
def post_update(channel_key: str, key: str, platform: str) -> None:
    """Push post.yaml metadata, thumbnail, and playlist to the uploaded video for KEY."""
    try:
        channel = get_channel(channel_key)
        row = update_post(channel, Ledger(), key, platform=platform)
    except (ConfigError, ManifestError, QueueError, ValueError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Updated {key} ({row.remote_id}): {ascii_only(row.title or '')}")


@post.command("adopt")
@click.argument("channel_key")
@click.argument("folder", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("video_id")
@_platform_option
def post_adopt(channel_key: str, folder: Path, video_id: str, platform: str) -> None:
    """Record VIDEO_ID, an ID or a link, as the upload of the post in FOLDER."""
    try:
        channel = get_channel(channel_key)
        row = adopt_post(channel, Ledger(), folder, video_id, platform=platform)
    except (ConfigError, ManifestError, QueueError, PlatformError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{row.post_key}: {row.state} {row.remote_id} "
               f"{_local(channel.timezone, row.publish_at)}")


@post.command("check")
@click.argument("channel_key")
@click.argument("key")
@_platform_option
def post_check(channel_key: str, key: str, platform: str) -> None:
    """Ask the platform whether KEY, whose upload was never confirmed, is posted."""
    try:
        row = check_post(get_channel(channel_key), Ledger(), key, platform)
    except (ConfigError, QueueError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{key}: {row.state}")


@post.command("retry")
@click.argument("channel_key")
@click.argument("key")
@_platform_option
def post_retry(channel_key: str, key: str, platform: str) -> None:
    """Send KEY again after a failure: at its own time if that is still ahead, else now."""
    click.confirm(
        f"Send {key} to {PLATFORM_NAMES[platform]}? If its time has passed, that is right now.",
        abort=True,
    )
    try:
        channel = get_channel(channel_key)
        outcome = retry_post(channel, Ledger(), key, platform)
    except (ConfigError, ManifestError, QueueError, ValueError, PlatformError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    wake_task.sync()
    _echo_outcome(channel, outcome)


@post.command("forget")
@click.argument("channel_key")
@click.argument("key")
@_platform_option
def post_forget(channel_key: str, key: str, platform: str) -> None:
    """Remove KEY from the ledger (only after checking the channel: it may be uploaded again)."""
    try:
        channel = get_channel(channel_key)
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    click.confirm(f"Forget {key} on {platform}? The next `post schedule` may upload it again.",
                  abort=True)
    ledger = Ledger()
    if not ledger.forget(channel.key, key, platform):
        raise click.ClickException(f"{key} is not in the ledger.")
    uploads.clean_up(ledger, channel.key, key)
    wake_task.sync()
    click.echo(f"Forgot {key}.")


@main.group()
def meta() -> None:
    """Connect Facebook Pages and Instagram accounts. Nothing here posts."""


@meta.command("app")
@click.option("--app-id", prompt="App ID")
def meta_app(app_id: str) -> None:
    """Save your own Meta app's ID and secret, once for all channels."""
    secret = click.prompt("App secret (hidden)", hide_input=True)
    try:
        meta_accounts.save_app(app_id, secret)
    except (ConfigError, PlatformError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo("Saved. Next: reelmanch meta connect <channel>")


@meta.command("connect")
@click.argument("channel_key")
def meta_connect(channel_key: str) -> None:
    """Let CHANNEL_KEY post to one of your Pages and the Instagram account linked to it."""
    try:
        channel = get_channel(channel_key)
        token = click.prompt("Access token from the Graph API Explorer (hidden)", hide_input=True)
        pages = meta_accounts.find_pages(token)
        for number, page in enumerate(pages, start=1):
            instagram = (
                f"Instagram: {page.instagram_name or page.instagram_id}"
                if page.instagram_id
                else "no Instagram account linked"
            )
            used_by = [
                key for key, c in load_channels().items()
                if key != channel_key and c.meta and c.meta.page_id == page.id
            ]
            note = f", already used by {', '.join(used_by)}" if used_by else ""
            click.echo(f"  {number}. {ascii_only(page.name)} ({instagram}{note})")
        number = click.prompt("Which Page", type=click.IntRange(1, len(pages)))
        meta_accounts.connect(channel, token, pages[number - 1].id)
    except (ConfigError, PlatformError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Connected {channel.key}. Nothing was posted.")


@meta.command("status")
@click.argument("channel_key")
def meta_status(channel_key: str) -> None:
    """Ask Meta whether CHANNEL_KEY's connection works, and until when."""
    try:
        channel = get_channel(channel_key)
        found = meta_accounts.status(channel)
    except (ConfigError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not found.works:
        raise click.ClickException(ascii_only(found.problem or "It doesn't work."))
    until = f" Reconnect by {found.reconnect_by:%d %b %Y}." if found.reconnect_by else ""
    works = [p for p in channel.platforms if p in ("facebook", "instagram")]
    click.echo(f"Works: {', '.join(works)}.{until}")


@meta.command("disconnect")
@click.argument("channel_key")
def meta_disconnect(channel_key: str) -> None:
    """Forget CHANNEL_KEY's Page and Instagram account. Posts stay online."""
    try:
        meta_accounts.disconnect(get_channel(channel_key))
    except (ConfigError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Disconnected {channel_key}.")


@main.group()
def threads() -> None:
    """Connect Threads accounts. Nothing here posts."""


@threads.command("connect")
@click.argument("channel_key")
def threads_connect(channel_key: str) -> None:
    """Let CHANNEL_KEY post to a Threads account that is a tester of your Meta app."""
    try:
        channel = get_channel(channel_key)
        secret = click.prompt("Threads app secret (hidden, not saved)", hide_input=True)
        token = click.prompt("Access token (hidden)", hide_input=True)
        channel = threads_account.connect(channel, token, secret)
        name = threads_account.saved_threads(channel).username
    except (ConfigError, PlatformError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Connected {channel.key} to @{name}. Nothing was posted.")
    if "threads" not in channel.platforms:
        click.echo("Threads gets its videos from Instagram, so run `reelmanch meta connect` too.")


@threads.command("status")
@click.argument("channel_key")
def threads_status(channel_key: str) -> None:
    """Ask Threads whether CHANNEL_KEY's connection works."""
    try:
        found = threads_account.status(get_channel(channel_key))
    except (ConfigError, PlatformError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not found.works:
        raise click.ClickException(ascii_only(found.problem or "It doesn't work."))
    until = f" until {found.reconnect_by:%d %b %Y}" if found.reconnect_by else ""
    click.echo(f"Works{until}. The app renews it by itself while it is used.")


@threads.command("disconnect")
@click.argument("channel_key")
def threads_disconnect(channel_key: str) -> None:
    """Forget CHANNEL_KEY's Threads account. Posts stay online."""
    try:
        threads_account.disconnect(get_channel(channel_key))
    except (ConfigError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Disconnected {channel_key}.")


@main.command("worker")
@click.option("--once", is_flag=True, help="Send what is due now or within minutes, then stop.")
@click.option("--install", is_flag=True, help="Windows: run it when the app is closed too.")
@click.option("--uninstall", is_flag=True, help="Windows: stop doing that.")
def run_worker(once: bool, install: bool, uninstall: bool) -> None:
    """Send the posts that wait in the queue. `reelmanch serve` does this while it runs."""
    if once + install + uninstall != 1:
        raise click.UsageError("Use one of --once, --install and --uninstall.")
    try:
        if install:
            wake_task.turn_on()
            click.echo("Windows now sends waiting posts when the app is closed.")
        elif uninstall:
            wake_task.turn_off()
            click.echo("Off. Waiting posts are only sent while `reelmanch serve` runs.")
        elif worker.run_until_done(report=_echo_outcome):
            raise click.ClickException("Not everything was sent. See `reelmanch post status`.")
    except (ConfigError, wake_task.TaskError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.group()
def comments() -> None:
    """Read and reply to YouTube comments."""


@comments.command("review")
@click.argument("channel_key")
@click.argument("video_id")
@click.option(
    "--limit",
    type=click.IntRange(1, MAX_COMMENTS),
    default=MAX_COMMENTS,
    show_default=True,
    help="How many of the newest comments to look at.",
)
def comments_review(channel_key: str, video_id: str, limit: int) -> None:
    """Interactively draft-and-post AI-suggested replies to unanswered comments on VIDEO_ID."""
    try:
        channel = get_channel(channel_key)
        review_comments(channel, video_id, max_results=limit)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc


@comments.command("scan")
@click.argument("channel_key")
@click.option(
    "--video-limit", default=None, type=int, help="Max videos to check (default: all)."
)
def comments_scan(channel_key: str, video_limit: int | None) -> None:
    """Check every video on CHANNEL_KEY for unanswered comments.

    Prints only the videos that actually have some, newest first - use this
    before `comments review` on a channel with a large back catalog instead
    of checking videos one by one.
    """
    try:
        channel = get_channel(channel_key)
        results = scan_unanswered(channel, video_limit=video_limit)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc

    if not results:
        click.echo("No unanswered comments found on any video.")
        return

    click.echo(f"{len(results)} video(s) with unanswered comments:\n")
    for r in results:
        # Video titles come from the API and can contain emoji that this
        # console's codepage can't encode (Windows cp1252) - a real crash
        # hit here, same class of issue as CLAUDE.md's analytics-output
        # note. Drop anything non-ASCII rather than let click.echo() raise.
        safe_title = ascii_only(r.video.title).strip()
        click.echo(f"  {r.unanswered_count:3d}  {r.video.id}  {safe_title}")
    click.echo(f"\nRun: reelmanch comments review {channel_key} <video-id>")


@main.group()
def ai() -> None:
    """AI suggestions for you to review. Nothing here posts or uploads."""


@ai.command("status")
def ai_status() -> None:
    """Show which AI providers are set up, in the order they are tried."""
    try:
        providers = provider_status()
    except AIError as exc:
        raise click.ClickException(str(exc)) from exc
    for p in providers:
        state = "ready" if p.ready else "not set up"
        if not p.enabled:
            state = "off (not in AI_PROVIDERS)"
        click.echo(f"  {p.name:<11} {state:<26} {p.model or '-'}")


@ai.command("details")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output_path", type=click.Path(dir_okay=False, path_type=Path))
@_attach_option
@_write_in_option
def ai_details(
    source: Path, output_path: Path, attach: tuple[Path, ...], write_in: WriteIn
) -> None:
    """Suggest titles, a description and tags from SOURCE (.srt captions or a text file).

    Writes them to OUTPUT_PATH as YAML, with the field names post.yaml uses.
    """
    _check_new_file(output_path)
    try:
        text = source.read_text(encoding="utf-8")
        draft = suggest_details(text, _read_attached(attach), write_in)
    except (AIError, UnicodeDecodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    _write_draft(draft, output_path)


def _read_attached(paths: tuple[Path, ...]) -> Attachments:
    return read_attachments([(path.name, path.read_bytes()) for path in paths])


def _check_new_file(path: Path) -> None:
    if path.exists():
        raise click.ClickException(f"{path} already exists. Choose a new file name.")


def _write_draft(draft: VideoDetailsDraft, output_path: Path) -> None:
    fields = {
        "title": draft.titles[0],
        "other_titles": list(draft.titles[1:]),
        "description": draft.description,
        "tags": list(draft.tags),
    }
    output_path.write_text(
        yaml.safe_dump(fields, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    click.echo(f"Wrote {output_path}. Check it before you use it.")
    if draft.unconfirmed:
        click.echo(f"Not found in the source text: {ascii_only(', '.join(draft.unconfirmed))}")
    for seen in draft.images:
        click.echo(f"What the AI saw in {ascii_only(seen)}")


@ai.command("clips")
@click.argument("srt_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--count", default=5, show_default=True, type=click.IntRange(1, 10))
def ai_clips(srt_path: Path, count: int) -> None:
    """Find moments in SRT_PATH that would work as Shorts or Reels."""
    try:
        clips = find_clips(srt_path.read_text(encoding="utf-8"), count)
    except (AIError, UnicodeDecodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    for clip in clips:
        title = ascii_only(clip.title).strip() or "[non-ASCII title - view in web UI]"
        click.echo(f"  --start {clip.start:.2f} --duration {clip.end - clip.start:.2f}  {title}")
    click.echo("\nCut one: reelmanch edit trim VIDEO OUTPUT --start ... --duration ...")


@main.group()
def edit() -> None:
    """Edit local video files, before uploading."""


@edit.command("trim")
@click.argument("input_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
@click.option("--start", default=None, help="Start time: seconds or HH:MM:SS. Omit to start at 0.")
@click.option(
    "--duration", default=None, help="Length to keep: seconds or HH:MM:SS. Omit to go to the end."
)
@click.option(
    "--fast",
    is_flag=True,
    help=(
        "Stream copy instead of re-encoding - much faster, but the cut lands on "
        "the nearest keyframe rather than exactly --start."
    ),
)
def edit_trim(
    input_path: Path, output_path: Path, start: str | None, duration: str | None, fast: bool
) -> None:
    """Cut a clip from INPUT_PATH into OUTPUT_PATH."""
    try:
        trim_clip(input_path, output_path, start=start, duration=duration, fast=fast)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Trimmed: {output_path}")


@edit.command("concat")
@click.argument(
    "input_paths", type=click.Path(exists=True, path_type=Path), nargs=-1, required=True
)
@click.option("--output", "output_path", type=click.Path(path_type=Path), required=True)
def edit_concat(input_paths: tuple[Path, ...], output_path: Path) -> None:
    """Join INPUT_PATHS end-to-end into --output.

    Clips that differ in size or format are converted to match the first one.
    """
    try:
        concat_clips(list(input_paths), output_path)
    except (FileNotFoundError, ValueError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Joined {len(input_paths)} clips into {output_path}")


@edit.command("silence-cut")
@click.argument("input_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
@click.option(
    "--threshold",
    default=None,
    help='How quiet counts as silent, e.g. "4%%". auto-editor\'s default if omitted.',
)
@click.option(
    "--margin",
    default=None,
    help='Padding kept around each non-silent section, e.g. "0.2s". Default if omitted.',
)
def edit_silence_cut(
    input_path: Path, output_path: Path, threshold: str | None, margin: str | None
) -> None:
    """Automatically cut silent sections out of INPUT_PATH into OUTPUT_PATH."""
    try:
        remove_silence(input_path, output_path, threshold=threshold, margin=margin)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Silence-cut: {output_path}")


@edit.command("captions")
@click.argument("input_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
@click.option(
    "--model",
    "model_size",
    default="small",
    help="Whisper model size: tiny/base/small/medium/large-v3. Bigger = slower but more accurate.",
)
@click.option(
    "--language",
    default=None,
    help='Force a language code, e.g. "hi" for Hindi. Auto-detects if omitted.',
)
def edit_captions(
    input_path: Path, output_path: Path, model_size: str, language: str | None
) -> None:
    """Transcribe INPUT_PATH locally with Whisper, writing an SRT to OUTPUT_PATH.

    Needs the captions extra: pip install -e ".[captions]"
    """
    try:
        transcribe_to_srt(input_path, output_path, model_size=model_size, language=language)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Captions written: {output_path}")


@edit.command("burn-captions")
@click.argument("video_path", type=click.Path(exists=True, path_type=Path))
@click.argument("srt_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
def edit_burn_captions(video_path: Path, srt_path: Path, output_path: Path) -> None:
    """Hard-burn SRT_PATH onto VIDEO_PATH, writing OUTPUT_PATH."""
    try:
        burn_in_captions(video_path, srt_path, output_path)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Captions burned in: {output_path}")


@edit.command("add-music")
@click.argument("video_path", type=click.Path(exists=True, path_type=Path))
@click.argument("music_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
@click.option(
    "--volume",
    default=0.25,
    show_default=True,
    help="Music level, 0-1. ~0.25 under speech, ~0.6 for a video with no other sound.",
)
@click.option("--fade-out", default=1.5, show_default=True, help="Seconds of fade at the end.")
def edit_add_music(
    video_path: Path, music_path: Path, output_path: Path, volume: float, fade_out: float
) -> None:
    """Lay MUSIC_PATH under VIDEO_PATH (looped/cut to fit), writing OUTPUT_PATH."""
    try:
        add_music(video_path, music_path, output_path, volume=volume, fade_out=fade_out)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Music added: {output_path}")


@edit.command("vertical")
@click.argument("input_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
def edit_vertical(input_path: Path, output_path: Path) -> None:
    """Make a 1080x1920 MP4 of INPUT_PATH that fits Shorts and Facebook and Instagram Reels.

    A video of another shape goes on a blurred copy of itself.
    """
    try:
        pad_to_vertical(input_path, output_path)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Vertical video: {output_path}")


@edit.command("thumbnail")
@click.argument("input_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output_path", type=click.Path(path_type=Path))
@click.option(
    "--at", "timestamp", default="2", show_default=True, help="Frame time: seconds or HH:MM:SS."
)
@click.option("--text", default=None, help="Short title to draw on it (no emoji).")
def edit_thumbnail(input_path: Path, output_path: Path, timestamp: str, text: str | None) -> None:
    """Save one frame of INPUT_PATH as an image (.jpg or .png) at OUTPUT_PATH."""
    try:
        extract_thumbnail(input_path, output_path, timestamp=timestamp, overlay_text=text)
    except (FileNotFoundError, EditError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Thumbnail: {output_path}")


@main.group()
def analytics() -> None:
    """View channel analytics."""


@analytics.command("summary")
@click.argument("channel_key")
@click.option(
    "--days",
    type=click.IntRange(1, 365),
    default=28,
    show_default=True,
    help="Look back this many days.",
)
def analytics_summary(channel_key: str, days: int) -> None:
    """Print a channel analytics summary for CHANNEL_KEY."""
    try:
        channel = get_channel(channel_key)
        summary = get_summary(channel, days=days)
    except (ConfigError, FileNotFoundError, YouTubeAPIError) as exc:
        raise click.ClickException(str(exc)) from exc

    # Plain hyphen, not an em dash: Windows consoles vary in codepage and can
    # mangle non-ASCII output (the same class of issue fixed for subprocess
    # output — see the encoding note in SECURITY.md).
    click.echo(f"{channel.display_name} - {summary.start_date} to {summary.end_date}")
    click.echo(f"Views:              {summary.views:,}")
    click.echo(f"Watch time (hrs):   {summary.estimated_minutes_watched / 60:,.1f}")
    click.echo(f"Subscribers gained: +{summary.subscribers_gained:,}")
    click.echo(f"Subscribers lost:   -{summary.subscribers_lost:,}")
    click.echo(f"Net subscribers:    {summary.net_subscribers:+,}")
    click.echo(f"Likes:              {summary.likes:,}")
    click.echo(f"Comments:           {summary.comments:,}")


@main.command()
@click.option("--host", default="127.0.0.1", help="Bind address - leave as-is, this is local-only.")
@click.option("--port", default=8787)
@click.option("--no-browser", is_flag=True, help="Don't open a browser automatically.")
def serve(host: str, port: int, no_browser: bool) -> None:
    """Start the local web UI. Build it first with `npm run build` in web/."""
    import socket
    import sys
    import webbrowser

    import uvicorn

    from reelmanch.config import REPO_ROOT

    web_dist = REPO_ROOT / "web" / "dist"
    if not web_dist.exists():
        raise click.ClickException(
            f"{web_dist} not found - build the frontend first: "
            "cd web && npm install && npm run build"
        )

    # Otherwise the browser would open whatever is already there, such as an older ReelManch
    # that doesn't match the pages just built.
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex((host, port)) == 0:
            raise click.ClickException(
                f"Port {port} is already in use, probably by a ReelManch that is still running. "
                "Stop it with Ctrl+C in its terminal, or use another --port."
            )

    # api/ lives at the repo root, alongside src/, not inside the installed
    # reelmanch package — add it to sys.path so this import works when
    # running from an editable install of this repo (the only supported case).
    sys.path.insert(0, str(REPO_ROOT))
    from api.main import app

    worker.start_in_background()
    wake_task.sync()
    url = f"http://{host}:{port}"
    click.echo(f"Serving ReelManch UI at {url} (Ctrl+C to stop)")
    if not no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
