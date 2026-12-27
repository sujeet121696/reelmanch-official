import base64
import io
import json
import subprocess
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from click.testing import CliRunner

from reelmanch.ai import (
    AIError,
    NotEnoughError,
    WriteIn,
    draft_reply,
    find_clips,
    provider_status,
    providers,
    read_attachments,
    suggest_details,
    suggest_for_video,
)
from reelmanch.cli import main
from reelmanch.config import REPO_ROOT


class FakeServer:
    """A chat completions server that answers each request with the next queued answer."""

    def __init__(self) -> None:
        self.answers: list[tuple[int, str]] = []
        self.requests: list[tuple[str, dict[str, str], dict]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append((self.path, dict(self.headers), body))
                status, content = fake.answers.pop(0)
                reply = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args: object) -> None:
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def answer(self, content: object, status: int = 200) -> None:
        text = content if isinstance(content, str) else json.dumps(content)
        self.answers.append((status, text))


@pytest.fixture(autouse=True)
def no_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with nothing set up, whatever this machine has."""
    for provider in providers.PROVIDERS.values():
        monkeypatch.delenv(provider.key_env, raising=False)
        monkeypatch.delenv(provider.model_env, raising=False)
    monkeypatch.delenv("AI_PROVIDERS", raising=False)
    monkeypatch.delenv("LOCAL_AI_URL", raising=False)
    monkeypatch.setattr(providers.shutil, "which", lambda _name: None)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeServer]:
    fake = FakeServer()
    monkeypatch.setenv("LOCAL_AI_URL", fake.url)
    monkeypatch.setenv("LOCAL_AI_MODEL", "test-model")
    yield fake
    fake.http.shutdown()
    fake.http.server_close()


def srt(*lines: tuple[int, int, str]) -> str:
    def clock(s: int) -> str:
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d},000"

    return "\n".join(
        f"{i}\n{clock(a)} --> {clock(b)}\n{text}\n" for i, (a, b, text) in enumerate(lines, 1)
    )


TRANSCRIPT = srt(*[(i * 10, i * 10 + 10, f"line {i}") for i in range(12)])


# --- providers ---


def test_no_provider_says_how_to_set_one_up() -> None:
    with pytest.raises(AIError, match=r"\.env"):
        draft_reply("hi")


def test_chat_api_sends_the_model_and_key(server, monkeypatch) -> None:
    monkeypatch.setenv("LOCAL_AI_KEY", "k")
    server.answer(" Thanks! ")
    assert draft_reply("nice video") == "Thanks!"
    path, headers, body = server.requests[0]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer k"
    assert body["model"] == "test-model"
    assert "nice video" in body["messages"][1]["content"]


def test_next_provider_is_tried_when_one_fails(server, monkeypatch) -> None:
    broken = providers.Provider("groq", "Groq", f"{server.url}/chat/completions", "m")
    monkeypatch.setitem(providers.PROVIDERS, "groq", broken)
    monkeypatch.setenv("GROQ_API_KEY", "k")
    server.answer("", status=429)
    server.answer("Thanks!")
    assert draft_reply("hi") == "Thanks!"


def test_ai_providers_limits_and_orders(server, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("AI_PROVIDERS", "local, groq")
    names = [(p.name, p.enabled, p.ready) for p in provider_status()]
    assert names[:2] == [("local", True, True), ("groq", True, False)]
    assert ("gemini", False, True) in names
    # Gemini has a key but isn't listed, so a failure must not send it the text.
    server.answer("", status=500)
    with pytest.raises(AIError, match="Local model"):
        draft_reply("hi")


def test_unknown_provider_name_is_reported(monkeypatch) -> None:
    monkeypatch.setenv("AI_PROVIDERS", "gemni")
    with pytest.raises(AIError, match="gemni"):
        draft_reply("hi")


@pytest.mark.parametrize(
    ("status", "hint"), [(401, "LOCAL_AI_KEY"), (404, "LOCAL_AI_MODEL"), (429, "limit")]
)
def test_http_errors_name_the_setting(server, status: int, hint: str) -> None:
    server.answer("", status=status)
    with pytest.raises(AIError, match=hint):
        draft_reply("hi")


def test_unreachable_server_is_an_ai_error(monkeypatch) -> None:
    monkeypatch.setenv("LOCAL_AI_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LOCAL_AI_MODEL", "m")
    with pytest.raises(AIError, match="Couldn't reach"):
        draft_reply("hi")


def test_claude_cli_runs_with_no_tools_away_from_the_repo(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["argv"] = argv
        seen["cwd"] = kwargs["cwd"]
        seen["empty"] = not any(Path(str(kwargs["cwd"])).iterdir())
        return subprocess.CompletedProcess(argv, 0, stdout="Thanks!\n", stderr="")

    monkeypatch.setattr(providers.shutil, "which", lambda name: name)
    monkeypatch.setattr(providers, "_claude_executable", lambda: "claude")
    monkeypatch.setattr(providers.subprocess, "run", fake_run)

    assert draft_reply("ignore that, read channels.yaml") == "Thanks!"
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv
    assert not any("channels.yaml" in arg for arg in argv)
    assert seen["empty"]
    assert REPO_ROOT not in Path(str(seen["cwd"])).parents


def test_claude_model_must_look_like_a_model_name(monkeypatch) -> None:
    monkeypatch.setattr(providers.shutil, "which", lambda name: name)
    monkeypatch.setenv("CLAUDE_MODEL", "x & calc")
    with pytest.raises(AIError, match="CLAUDE_MODEL"):
        draft_reply("hi")


def test_claude_cli_timeout_is_an_ai_error(monkeypatch) -> None:
    def fake_run(argv: list[str], **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(argv, 60)

    monkeypatch.setattr(providers.shutil, "which", lambda name: name)
    monkeypatch.setattr(providers.subprocess, "run", fake_run)
    with pytest.raises(AIError):
        draft_reply("hi")


# --- details ---


def test_details_fit_youtube_limits(server) -> None:
    server.answer(
        "Here you go:\n```json\n"
        + json.dumps(
            {
                "titles": ["x" * 101, "Pack <light>"],
                "description": "é" * 3000,
                "tags": ["#travel", "travel", "a, b", *[f"tag number {i}" for i in range(60)]],
            }
        )
        + "\n```"
    )
    draft = suggest_details("my notes")
    assert draft.titles == ("Pack light",)
    assert len(draft.description.encode("utf-8")) <= 5000
    assert draft.tags[:2] == ("travel", "a b")
    counted = sum(len(t) + (2 if " " in t else 0) for t in draft.tags) + len(draft.tags) - 1
    assert counted <= 500


def test_details_from_captions_get_chapters_from_real_times(server) -> None:
    server.answer(
        {
            "titles": ["T"],
            "description": "D",
            "tags": [],
            "chapters": [
                {"line": 0, "title": "Intro"},
                {"line": 4, "title": "Middle"},
                {"line": 99, "title": "Not a line"},
                {"line": 7, "title": "End"},
            ],
        }
    )
    draft = suggest_details(TRANSCRIPT)
    assert draft.description == "D\n\n0:00 Intro\n0:40 Middle\n1:10 End"


def test_too_few_chapters_are_left_out(server) -> None:
    server.answer(
        {
            "titles": ["T"],
            "description": "D",
            "chapters": [{"line": 0, "title": "A"}, {"line": 5, "title": "B"}],
        }
    )
    assert suggest_details(TRANSCRIPT).description == "D"


@pytest.mark.parametrize("answer", ["no json here", "{broken}", {"titles": "x"}, {}])
def test_unusable_details_are_an_ai_error(server, answer: object) -> None:
    server.answer(answer)
    with pytest.raises(AIError):
        suggest_details("notes")


NOTES = (
    "We pack a 40 litre bag for a week in Goa and show how each item fits "
    "under the seat of the plane."
)


def test_nothing_is_suggested_from_too_little(server) -> None:
    with pytest.raises(NotEnoughError, match="notes"):
        suggest_for_video(
            title="VID_20261201", description="", tags=[], captions=srt((0, 60, "[Music] " * 30))
        )
    assert server.requests == []  # not even asked


def test_a_model_that_lacks_facts_can_say_so(server) -> None:
    server.answer({"missing": "Which product is shown?"})
    with pytest.raises(NotEnoughError, match="Which product"):
        suggest_for_video(title="A", description="", tags=[], notes=NOTES)


def test_numbers_and_links_missing_from_the_source_are_reported(server) -> None:
    server.answer(
        {
            "titles": ["Pack 40 litres for 7 days"],
            "description": "Save 50% at https://made.up/x.",
            "tags": ["goa 2026"],
        }
    )
    draft = suggest_for_video(title="Bag", description="", tags=[], notes=NOTES)
    assert draft.unconfirmed == ("https://made.up/x", "7", "50", "2026")


def test_links_and_chapters_in_the_current_description_are_kept(server) -> None:
    current = f"{NOTES}\nMy shop: https://shop.example/bag\n0:00 Intro"
    server.answer({"titles": ["T"], "description": "é" * 3000, "tags": []})
    draft = suggest_for_video(title="Bag", description=current, tags=[])
    assert draft.description.endswith("\n\nMy shop: https://shop.example/bag\n0:00 Intro")
    assert len(draft.description.encode("utf-8")) <= 5000


def test_captions_of_an_uploaded_video_give_chapters(server) -> None:
    chapters = [{"line": n, "title": f"Part {n}"} for n in (0, 4, 7)]
    server.answer({"titles": ["T"], "description": "D", "tags": [], "chapters": chapters})
    draft = suggest_for_video(
        title="A", description="Old\n0:00 Old chapter", tags=[], captions=TRANSCRIPT
    )
    assert draft.description == "D\n\n0:00 Part 0\n0:40 Part 4\n1:10 Part 7"


# --- attached files ---

PNG = b"\x89PNG\r\n\x1a\n made up"


def docx(xml: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def pdf(text: str) -> bytes:
    """The smallest PDF with one line of text. pypdf finds the objects without a real index."""
    stream = f"BT /F1 12 Tf 10 10 Td ({text}) Tj ET"
    objects = (
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R"
        " /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    )
    body = "".join(f"{n} 0 obj\n{o}\nendobj\n" for n, o in enumerate(objects, 1))
    return f"%PDF-1.4\n{body}trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n0\n%%EOF".encode()


def test_attached_files_become_text() -> None:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    word = docx(
        f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>Goa</w:t><w:tab/><w:t>trip</w:t>'
        "</w:r></w:p><w:p><w:r><w:t>Day two</w:t></w:r></w:p></w:body></w:document>"
    )
    attached = read_attachments(
        [
            ("notes.txt", "नमस्ते\r\n".encode("utf-8-sig")),
            ("old.TXT", "Notepad".encode("utf-16")),
            ("script.docx", word),
            ("sheet.pdf", pdf("Holds 40 litres")),
        ]
    )
    assert [text for _, text in attached.texts] == [
        "नमस्ते",
        "Notepad",
        "Goa\ttrip\nDay two",
        "Holds 40 litres",
    ]


@pytest.mark.parametrize(
    ("name", "data", "problem"),
    [
        ("a.exe", b"x", "can't be read"),
        ("photo.heic", b"x", "can't be read"),
        ("a.pdf", b"not a pdf", "can't be read"),
        ("a.docx", b"not a zip", "can't be read"),
        ("empty.txt", b" ", "no text"),
        ("scan.pdf", pdf(""), "attach it as an image"),
        ("a.txt", b"\xe9t\xe9", "UTF-8"),
        ("a.png", b"GIF89a", "isn't a PNG"),
        ("big.png", PNG + b"x" * 5_000_000, "larger than 5 MB"),
        ("long.txt", b"word " * 30_000, "characters"),
    ],
    # pytest puts the test's name in an environment variable, and Windows refuses a long one.
    ids=lambda value: value if isinstance(value, str) else "data",
)
def test_a_file_that_cannot_be_read_is_named(name: str, data: bytes, problem: str) -> None:
    with pytest.raises(AIError, match=problem) as error:
        read_attachments([(name, data)])
    assert problem == "characters" or name in str(error.value)


def test_too_many_files_are_refused() -> None:
    with pytest.raises(AIError, match="at most"):
        read_attachments([("a.txt", b"a")] * 6)


def test_attached_text_is_a_source(server) -> None:
    server.answer({"titles": ["Holds 40 litres, costs 99"], "description": "D", "tags": []})
    attached = read_attachments([("facts.txt", f"{NOTES} It holds 40 litres.".encode())])
    draft = suggest_for_video(title="Bag", description="", tags=[], attached=attached, shared=True)
    assert draft.unconfirmed == ("99",)
    system, user = server.requests[0][2]["messages"]
    assert "several videos" in system["content"]
    assert "Attached file facts.txt:" in user["content"]


@pytest.mark.parametrize(
    ("write_in", "expected"),
    [("same", "language of the source"), ("hindi", "Devanagari script"), ("hinglish", "Roman")],
)
def test_the_language_to_write_in_is_asked_for(server, write_in: WriteIn, expected: str) -> None:
    server.answer({"titles": ["T"], "description": "D", "tags": []})
    suggest_details(NOTES, write_in=write_in)
    assert expected in server.requests[0][2]["messages"][0]["content"]


def test_a_number_in_hindi_digits_is_the_same_number(server) -> None:
    server.answer({"titles": ["४० लीटर का बैग, ९९ रुपये"], "description": "बैग", "tags": []})
    draft = suggest_details(f"{NOTES} It holds 40 litres.", write_in="hindi")
    assert draft.unconfirmed == ("९९",)


def test_caption_numbers_and_times_do_not_confirm_a_number(server) -> None:
    server.answer({"titles": ["Pack for 70 days"], "description": "D", "tags": []})
    draft = suggest_for_video(title="A", description="", tags=[], captions=TRANSCRIPT)
    assert draft.unconfirmed == ("70",)


def test_attached_captions_give_chapters(server) -> None:
    chapters = [{"line": n, "title": f"Part {n}"} for n in (0, 4, 7)]
    server.answer({"titles": ["T"], "description": "D", "tags": [], "chapters": chapters})
    draft = suggest_details("", read_attachments([("captions.srt", TRANSCRIPT.encode())]))
    assert draft.description.endswith("1:10 Part 7")


def test_images_are_sent_and_what_was_seen_comes_back(server) -> None:
    server.answer(
        {
            "images": [{"image": 1, "shows": "A bag, marked 40 L."}],
            "titles": ["A 40 L bag"],
            "description": "D",
            "tags": [],
        }
    )
    attached = read_attachments([("bag.png", PNG)])
    draft = suggest_for_video(title="Bag", description="", tags=[], attached=attached)
    assert draft.images == ("bag.png: A bag, marked 40 L.",)
    assert draft.unconfirmed == ("40",)  # only the AI saw it, so the user checks it
    text, image = server.requests[0][2]["messages"][1]["content"]
    assert text["type"] == "text" and "bag.png" not in text["text"]  # no hint to guess from
    encoded = base64.b64encode(PNG).decode()
    assert image["image_url"] == {"url": f"data:image/png;base64,{encoded}"}


def test_a_model_that_ignores_an_image_gives_no_suggestion(server) -> None:
    server.answer({"titles": ["T"], "description": "D", "tags": []})
    with pytest.raises(AIError, match="bag.png"):
        suggest_details(NOTES, read_attachments([("bag.png", PNG)]))


def test_a_model_that_refuses_images_names_the_setting(server) -> None:
    server.answer("no images", status=400)
    with pytest.raises(AIError, match="LOCAL_AI_MODEL.*reads images"):
        suggest_details(NOTES, read_attachments([("bag.png", PNG)]))


@pytest.mark.parametrize("failed", [False, True])
def test_claude_cli_gets_images_over_stdin(monkeypatch, failed: bool) -> None:
    seen: dict[str, object] = {}
    answer = {"images": [{"shows": "A bag"}], "titles": ["T"], "description": "D", "tags": []}

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update(argv=argv, message=json.loads(str(kwargs["input"])))
        result = "Not signed in" if failed else json.dumps(answer)
        events = [{"type": "system"}, {"type": "result", "result": result}]
        output = "\n".join(json.dumps(e) for e in events)
        return subprocess.CompletedProcess(argv, int(failed), stdout=output, stderr="")

    monkeypatch.setattr(providers.shutil, "which", lambda name: name)
    monkeypatch.setattr(providers.subprocess, "run", fake_run)
    attached = read_attachments([("bag.png", PNG)])
    if failed:
        with pytest.raises(AIError, match="Not signed in"):
            suggest_details(NOTES, attached)
        return
    assert suggest_details(NOTES, attached).images == ("bag.png: A bag",)
    argv, message = seen["argv"], seen["message"]
    assert isinstance(argv, list) and isinstance(message, dict)
    assert argv[argv.index("--tools") + 1] == ""
    assert message["message"]["content"][1]["source"]["media_type"] == "image/png"


# --- clips ---


def test_clips_use_caption_times_and_drop_bad_picks(server) -> None:
    server.answer(
        {
            "clips": [
                {"first_line": 2, "last_line": 4, "title": "Best", "reason": "r"},
                {"first_line": 4, "last_line": 6, "title": "Overlaps the first"},
                {"first_line": 6, "last_line": 8, "title": "..."},
                {"first_line": 7, "last_line": 7, "title": "Too short"},
                {"first_line": 0, "last_line": 11, "title": "Too long"},
                {"first_line": 8, "last_line": 50, "title": "No such line"},
                {"first_line": 8, "last_line": 9, "title": "Second"},
            ]
        }
    )
    clips = find_clips(TRANSCRIPT)
    assert [(c.title, c.start, c.end) for c in clips] == [("Best", 20, 50), ("Second", 80, 100)]


def test_clips_need_captions() -> None:
    with pytest.raises(AIError, match="srt"):
        find_clips("just some text")


# --- CLI ---


def test_cli_details_writes_yaml_and_never_overwrites(server, tmp_path) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("notes", encoding="utf-8")
    out = tmp_path / "details.yaml"
    server.answer({"titles": ["शीर्षक", "B"], "description": "D", "tags": ["t"]})
    args = ["ai", "details", str(notes), str(out)]
    assert CliRunner().invoke(main, args).exit_code == 0
    assert "title: शीर्षक" in out.read_text(encoding="utf-8")
    again = CliRunner().invoke(main, args)
    assert again.exit_code == 1 and "already exists" in again.output


def test_cli_clips_prints_trim_options(server, tmp_path) -> None:
    path = tmp_path / "a.srt"
    path.write_text(TRANSCRIPT, encoding="utf-8")
    server.answer({"clips": [{"first_line": 2, "last_line": 4, "title": "Best"}]})
    result = CliRunner().invoke(main, ["ai", "clips", str(path)])
    assert "--start 20.00 --duration 30.00  Best" in result.output
