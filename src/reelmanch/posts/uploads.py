"""Videos sent from the Upload screen or `reelmanch post send`, kept as ordinary post folders.

They live in the data dir, so the queue can treat them like any other post: record them, post to
Instagram later, and try again after a failure. The video is deleted once no platform needs it.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

import yaml

from reelmanch.posts.ledger import Ledger, data_dir
from reelmanch.posts.manifest import MANIFEST_NAME

# In a post_key, instead of the folder's full path. No folder name in a video folder has it.
KEY_PREFIX = "@upload/"
# Rows in these states are finished with the file.
_DONE = ("scheduled", "uploaded", "published", "cancelled")


def uploads_dir() -> Path:
    return data_dir() / "uploads"


def new_folder(name: str) -> Path:
    """An empty folder for one video, named after the time and its title."""
    short = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    stem = f"{datetime.now():%Y%m%d-%H%M%S}" + (f"-{short}" if short else "")
    for number in range(1, 100):
        folder = uploads_dir() / (stem if number == 1 else f"{stem}-{number}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue
    raise FileExistsError(f"Too many uploads named {stem}.")


def write_post(folder: Path, fields: Mapping[str, object]) -> None:
    kept = {k: v for k, v in fields.items() if v not in (None, "", [], {})}
    (folder / MANIFEST_NAME).write_text(
        yaml.safe_dump(kept, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n"
    )


def copy_post(
    folder: Path, name: str, fields: Mapping[str, object], platforms: Sequence[str]
) -> Path:
    """A second folder with the same video and texts, for posting it on another channel too.

    Without what belongs to the first channel only: its playlist, and the collaborators of its
    post. Each channel needs a folder of its own, because its files go once that channel is done.
    """
    kept = {k: v for k, v in fields.items() if k != "collaborators"} | {"platforms": platforms}
    if isinstance(youtube := kept.get("youtube"), dict):
        kept["youtube"] = {k: v for k, v in youtube.items() if k != "playlist_id"}
    copy = new_folder(name)
    try:
        for path in folder.iterdir():
            if path.name == MANIFEST_NAME:
                continue
            try:
                os.link(path, copy / path.name)  # takes no space, and is done at once
            except OSError:
                shutil.copyfile(path, copy / path.name)
        write_post(copy, kept)
    except BaseException:
        shutil.rmtree(copy, ignore_errors=True)
        raise
    return copy


def key_of(folder: Path) -> str | None:
    folder = folder.resolve()
    return KEY_PREFIX + folder.name if folder.parent == uploads_dir().resolve() else None


def folder_of(key: str) -> Path | None:
    if not key.startswith(KEY_PREFIX):
        return None
    name = key.removeprefix(KEY_PREFIX)
    if not re.fullmatch(r"[\w-]+", name):
        raise ValueError(f"{key!r} isn't an upload.")
    return uploads_dir() / name


def clean_up(ledger: Ledger, channel_key: str, key: str) -> None:
    """Delete an upload's files once every platform has them, and its folder once no row is left."""
    folder = folder_of(key)
    if folder is None or not folder.is_dir():
        return
    rows = [r for r in ledger.list(channel_key) if r.post_key == key]
    if not rows:
        shutil.rmtree(folder, ignore_errors=True)
    elif all(r.state in _DONE for r in rows):
        for path in folder.iterdir():
            if path.name != MANIFEST_NAME:  # the texts are still used to update the post
                path.unlink(missing_ok=True)
