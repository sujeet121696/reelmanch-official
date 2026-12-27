"""Shared error type for edit/* modules."""

from __future__ import annotations


class EditError(RuntimeError):
    """Raised when a local edit operation (ffmpeg, etc.) fails."""
