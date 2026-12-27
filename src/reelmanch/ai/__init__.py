"""AI help for creators: text suggestions only, always shown to a human first.

Nothing in this package calls a platform API or posts anything. Each feature module builds a
prompt, asks whichever provider the user has set up (providers.py), and checks the answer.
"""

from reelmanch.ai.attachments import Attachments, read_attachments
from reelmanch.ai.clips import ClipIdea, find_clips
from reelmanch.ai.details import (
    NotEnoughError,
    VideoDetailsDraft,
    WriteIn,
    suggest_details,
    suggest_for_video,
)
from reelmanch.ai.providers import AIError, ProviderStatus, provider_status
from reelmanch.ai.replies import draft_reply

__all__ = [
    "AIError",
    "Attachments",
    "ClipIdea",
    "NotEnoughError",
    "ProviderStatus",
    "VideoDetailsDraft",
    "WriteIn",
    "draft_reply",
    "find_clips",
    "provider_status",
    "read_attachments",
    "suggest_details",
    "suggest_for_video",
]
