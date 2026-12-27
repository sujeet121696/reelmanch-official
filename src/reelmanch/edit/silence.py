"""Automatic silence-cut using the `auto-editor` package.

Removes dead air from a clip based on audio level, before it ever reaches
`reelmanch upload`. Wraps auto-editor's own CLI rather than reimplementing
silence detection — auto-editor is a real dependency (see pyproject.toml),
and its `auto-editor` program is run from this Python's own scripts folder,
so it works whether or not that folder is on PATH. (Not `python -m
auto_editor`: newer versions are a program with no Python module.)

Same subprocess-safety rule as clips.py: list arguments, shell=False, never
a string built from filenames or other input.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

from reelmanch.edit.clips import check_paths, require_audio
from reelmanch.edit.errors import EditError


def _require_auto_editor() -> str:
    folders = [sysconfig.get_path("scripts"), str(Path(sys.executable).parent), None]
    for folder in folders:  # None: search PATH
        if exe := shutil.which("auto-editor", path=folder):
            return exe
    raise EditError("auto-editor not found. Install it with `pip install auto-editor`.")


def remove_silence(
    input_path: Path,
    output_path: Path,
    threshold: str | None = None,
    margin: str | None = None,
) -> Path:
    """Cut silent sections out of input_path, writing the result to output_path.

    threshold: how quiet counts as "silent", e.g. "4%" (auto-editor's own
    default is used if omitted).
    margin: padding kept around each non-silent section so cuts don't feel
    abrupt, e.g. "0.2s" (auto-editor's own default is used if omitted).
    """
    check_paths([input_path], output_path)
    require_audio(input_path)

    edit_expr = f"audio:threshold={threshold}" if threshold else "audio"
    argv = [
        _require_auto_editor(),
        str(input_path),
        "--edit",
        edit_expr,
        "--output",
        str(output_path),
        "--no-open",
    ]
    if margin is not None:
        argv += ["--margin", margin]

    # encoding/errors explicit, not text=True: Windows' default text-mode
    # encoding is the console's ANSI codepage (cp1252 here), which can't
    # decode auto-editor's progress-bar output (uses box-drawing/emoji
    # characters) and would crash a background reader thread instead of
    # raising a catchable error.
    result = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise EditError(f"auto-editor failed: {detail[-2000:]}")
    if not output_path.exists():
        raise EditError("auto-editor finished but no output file was produced.")
    return output_path
