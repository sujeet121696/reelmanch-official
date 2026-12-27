"""Read the files a user attaches as reference for a suggestion.

Text files, PDFs and Word documents become plain text. Images go to the AI as they are. A file
that can't be read is an error that names it: nothing is left out without the user knowing.
"""

from __future__ import annotations

import io
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePath
from xml.etree import ElementTree

from pypdf import PdfReader

from reelmanch.ai.providers import AIError, Image
from reelmanch.ai.transcript import has_words

MAX_FILES = 5
_MAX_FILE_BYTES = 20_000_000
_MAX_IMAGE_BYTES = 5_000_000
# About a two-hour transcript. A longer text is refused, because a cut one would go unnoticed.
_MAX_TEXT_CHARS = 100_000

_TEXT_TYPES = (".txt", ".md", ".csv", ".srt", ".vtt")
_IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")
_KINDS = "text, SRT, VTT, Markdown, CSV, PDF and Word (.docx) files, and PNG, JPEG and WebP images"

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass(frozen=True)
class Attachments:
    texts: tuple[tuple[str, str], ...] = ()  # file name, what it says
    images: tuple[Image, ...] = ()


def read_attachments(files: Sequence[tuple[str, bytes]]) -> Attachments:
    """Read (file name, content) pairs."""
    if len(files) > MAX_FILES:
        raise AIError(f"Attach at most {MAX_FILES} files.")
    texts: list[tuple[str, str]] = []
    images: list[Image] = []
    for path, data in files:
        name = PurePath(path).name
        suffix = PurePath(name).suffix.lower()
        if suffix in _IMAGE_TYPES:
            images.append(_image(name, data))
            continue
        if len(data) > _MAX_FILE_BYTES:
            raise AIError(f"{name} is larger than {_MAX_FILE_BYTES // 1_000_000} MB.")
        if suffix in _TEXT_TYPES:
            text = _plain_text(name, data)
        elif suffix == ".pdf":
            text = _pdf_text(name, data)
        elif suffix == ".docx":
            text = _docx_text(name, data)
        else:
            raise AIError(f"{name} can't be read. Attach {_KINDS}.")
        if not has_words(text):
            raise AIError(f"{name} has no text in it. If it is a scan, attach it as an image.")
        texts.append((name, text.strip()))
    if sum(len(text) for _, text in texts) > _MAX_TEXT_CHARS:
        raise AIError(
            f"The attached files hold more than {_MAX_TEXT_CHARS:,} characters of text. "
            "Attach only the parts about this video."
        )
    return Attachments(tuple(texts), tuple(images))


def _image(name: str, data: bytes) -> Image:
    # By content, because files are often saved with another format's extension.
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media_type = "image/webp"
    else:
        raise AIError(f"{name} isn't a PNG, JPEG or WebP image.")
    if len(data) > _MAX_IMAGE_BYTES:
        raise AIError(f"{name} is larger than {_MAX_IMAGE_BYTES // 1_000_000} MB. Make it smaller.")
    return Image(name, media_type, data)


def _plain_text(name: str, data: bytes) -> str:
    # Notepad's "Unicode" files are UTF-16 and start with one of these marks.
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise AIError(f"{name} isn't UTF-8 text. Save it again as UTF-8.") from exc
    return text.replace("\r\n", "\n")


def _pdf_text(name: str, data: bytes) -> str:
    try:
        return "\n\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
    except Exception as exc:  # a broken PDF fails in many ways, not only with pypdf's own errors
        raise AIError(f"{name} can't be read. It may be damaged or have a password.") from exc


def _docx_text(name: str, data: bytes) -> str:
    """The paragraphs of a Word document. A .docx is a ZIP with the text in one XML file."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo("word/document.xml").file_size > _MAX_FILE_BYTES:
                raise AIError(f"{name} is too long.")
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except AIError:
        raise
    except (zipfile.BadZipFile, zlib.error, KeyError, RuntimeError, ElementTree.ParseError) as exc:
        raise AIError(f"{name} can't be read. It may be damaged or have a password.") from exc
    marks = {f"{_WORD}tab": "\t", f"{_WORD}br": "\n"}
    return "\n".join(
        "".join(
            (node.text or "") if node.tag == f"{_WORD}t" else marks.get(node.tag, "")
            for node in paragraph.iter()
        )
        for paragraph in root.iter(f"{_WORD}p")
    )
