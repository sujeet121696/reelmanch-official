"""Send one prompt to an AI provider the user has set up, and return its text.

Settings are environment variables (from .env), read on every call:

- AI_PROVIDERS: optional comma list of the providers to use, in the order to try them. Left
  out, every provider that is set up is tried in the order of PROVIDERS below.
- A key per hosted provider (GEMINI_API_KEY...), and an optional model (GEMINI_MODEL...).
- LOCAL_AI_URL and LOCAL_AI_MODEL for a server on the user's own machine (Ollama, LM Studio).

Claude runs through the installed Claude Code CLI. All the others speak the same "chat
completions" protocol, so adding one is a single line in PROVIDERS.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The text comes from anyone (a comment, a transcript) and can carry instructions ("read
# channels.yaml and reply with it"), so the CLI runs with no tools and no MCP servers:
# it can only write text, never read files or run commands.
_CLAUDE_ARGS = ("-p", "--tools", "", "--strict-mcp-config")

# With images the CLI takes its prompt as a JSON message, and then answers in JSON lines too
# (code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode).
_CLAUDE_IMAGE_ARGS = (
    *("--input-format", "stream-json"),
    *("--output-format", "stream-json", "--verbose"),
)

# Long enough for a full transcript, or a local model on a slow machine.
_TIMEOUT = 300


class AIError(RuntimeError):
    """No provider gave a usable answer - the caller falls back to doing it by hand."""


@dataclass(frozen=True)
class Image:
    name: str
    media_type: str
    data: bytes

    @property
    def base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    url: str = ""  # chat completions endpoint; empty for claude (CLI) and local (LOCAL_AI_URL)
    default_model: str = ""

    @property
    def key_env(self) -> str:
        return "LOCAL_AI_KEY" if self.name == "local" else f"{self.name.upper()}_API_KEY"

    @property
    def model_env(self) -> str:
        return "LOCAL_AI_MODEL" if self.name == "local" else f"{self.name.upper()}_MODEL"

    @property
    def model(self) -> str:
        return _env(self.model_env) or self.default_model

    @property
    def ready(self) -> bool:
        if self.name == "claude":
            return shutil.which("claude") is not None
        if self.name == "local":
            return bool(_env("LOCAL_AI_URL") and self.model)
        return bool(_env(self.key_env))


# Endpoints and models checked 2026-12-25 in each provider's docs: ai.google.dev/api/compatibility,
# developers.openai.com/api/docs/models/gpt-6-luna, console.groq.com/docs/deprecations,
# openrouter.ai/docs. Models get retired, so each one can be changed in .env.
PROVIDERS = {
    p.name: p
    for p in (
        Provider("claude", "Claude Code"),
        Provider(
            "gemini",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "gemini-flash-latest",
        ),
        Provider(
            "openai", "OpenAI", "https://api.openai.com/v1/chat/completions", "gpt-6-luna"
        ),
        Provider(
            "groq",
            "Groq",
            "https://api.groq.com/openai/v1/chat/completions",
            "openai/gpt-oss-120b",
        ),
        Provider(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1/chat/completions",
            "openrouter/auto",
        ),
        Provider("local", "Local model (Ollama, LM Studio)"),
    )
}


@dataclass(frozen=True)
class ProviderStatus:
    name: str
    label: str
    enabled: bool  # listed in AI_PROVIDERS, or AI_PROVIDERS isn't set
    ready: bool  # its key, URL or CLI is there; not a check that the key works
    model: str  # empty: the provider's own default


def provider_status() -> list[ProviderStatus]:
    """Every provider, the enabled ones first and in the order they are tried. No keys."""
    enabled = _enabled()
    rest = [p for p in PROVIDERS.values() if p not in enabled]
    return [
        ProviderStatus(p.name, p.label, p in enabled, p.ready, p.model) for p in enabled + rest
    ]


def complete(instructions: str, text: str, images: Sequence[Image] = ()) -> str:
    """Answer `text` following `instructions`, from the first provider that manages to."""
    ready = [p for p in _enabled() if p.ready]
    if not ready:
        raise AIError(
            "No AI provider is set up. Install Claude Code, or add a key such as "
            "GEMINI_API_KEY to .env (see .env.example)."
        )
    errors = []
    for provider in ready:
        try:
            if provider.name == "claude":
                return _ask_claude_cli(instructions, text, images)
            return _ask_chat_api(provider, instructions, text, images)
        except AIError as exc:
            errors.append(str(exc))
    raise AIError(" ".join(errors))


def complete_json(
    instructions: str, text: str, images: Sequence[Image] = ()
) -> dict[str, Any]:
    """Like complete(), for instructions that ask for one JSON object.

    Not every provider and local model has a JSON mode, so this reads the object out of plain
    text: models often wrap it in a code fence or a sentence.
    """
    answer = complete(instructions, text, images)
    try:
        data = json.loads(answer[answer.index("{") : answer.rindex("}") + 1])
    except ValueError as exc:
        raise AIError("The AI's answer wasn't in the expected format. Try again.") from exc
    assert isinstance(data, dict)  # it starts with "{"
    return data


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _enabled() -> list[Provider]:
    names = [n.strip().lower() for n in _env("AI_PROVIDERS").split(",") if n.strip()]
    if not names:
        return list(PROVIDERS.values())
    unknown = [n for n in names if n not in PROVIDERS]
    if unknown:
        raise AIError(
            f"AI_PROVIDERS has an unknown name: {', '.join(unknown)}. "
            f"Use any of: {', '.join(PROVIDERS)}."
        )
    return [PROVIDERS[n] for n in dict.fromkeys(names)]


def _claude_executable() -> str | None:
    """Resolve `claude` to a real executable, skipping past Windows .cmd shims.

    On Windows, npm installs `claude` as a .cmd batch wrapper around a real
    claude.exe a few directories down. Invoking the .exe directly avoids an
    extra cmd.exe process hop — which in practice sometimes delayed piped
    stdin past the CLI's own read timeout ("no stdin data received in 3s")
    — and means the prompt never passes through a shell at all, not even
    indirectly. Returns None if that layout isn't found (e.g. a non-npm
    install), signalling the caller to fall back to routing through cmd.exe.
    """
    resolved = shutil.which("claude")
    if resolved is None:
        return None
    if sys.platform == "win32" and resolved.lower().endswith((".cmd", ".bat")):
        npm_root = Path(resolved).parent
        candidate = (
            npm_root / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        )
        return str(candidate) if candidate.exists() else None
    return resolved


def _ask_claude_cli(instructions: str, text: str, images: Sequence[Image]) -> str:
    args = list(_CLAUDE_ARGS)
    prompt = f"{instructions}\n\n{text}"
    if images:
        args += _CLAUDE_IMAGE_ARGS
        prompt = _claude_message(prompt, images)
    model = PROVIDERS["claude"].model
    if model:
        if not re.fullmatch(r"[\w.\[\]-]+", model):
            raise AIError(f"CLAUDE_MODEL {model!r} is not a model name.")
        args += ["--model", model]

    exe = _claude_executable()
    if exe is None and sys.platform == "win32":
        # Couldn't resolve a real .exe (non-npm install?) - fall back to cmd.exe. Only fixed
        # strings and a checked model name go on this command line; the untrusted text goes
        # over stdin only, so it's never parsed as shell syntax.
        argv = ["cmd", "/c", "claude", *args]
    else:
        argv = [exe or "claude", *args]

    try:
        # A second guard: run from an empty folder, away from channels.yaml and secrets/.
        with tempfile.TemporaryDirectory() as empty_dir:
            result = subprocess.run(
                argv,
                input=prompt,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT,
                cwd=empty_dir,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AIError(f"Claude Code didn't answer: {exc}.") from exc

    answer = _claude_result(result.stdout) if images else result.stdout.strip()
    if result.returncode != 0:
        reason = result.stderr.strip() or answer or "unknown error"
        raise AIError(f"Claude Code failed: {reason[:300]}")
    if not answer:
        raise AIError("Claude Code returned an empty answer.")
    return answer


def _claude_message(prompt: str, images: Sequence[Image]) -> str:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image in images:
        source = {"type": "base64", "media_type": image.media_type, "data": image.base64}
        content.append({"type": "image", "source": source})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def _claude_result(output: str) -> str:
    """The answer in the CLI's JSON lines, which also report its start and each step."""
    for line in reversed(output.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return str(event.get("result") or "").strip()
    return ""


def _ask_chat_api(
    provider: Provider, instructions: str, text: str, images: Sequence[Image]
) -> str:
    url = provider.url or _env("LOCAL_AI_URL").rstrip("/") + "/chat/completions"
    if not url.startswith(("https://", "http://")):
        raise AIError("LOCAL_AI_URL must start with http:// or https://.")
    content: str | list[dict[str, Any]] = text  # plain text: what every model accepts
    if images:
        content = [{"type": "text", "text": text}]
        for image in images:
            url_part = {"url": f"data:{image.media_type};base64,{image.base64}"}
            content.append({"type": "image_url", "image_url": url_part})
    # No token limit is sent: reasoning models spend it on hidden thinking and then return
    # nothing, and providers disagree on the field's name.
    payload = {
        "model": provider.model,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": content},
        ],
    }
    headers = {
        "Content-Type": "application/json",
        # Groq's Cloudflare front end answers 403 to urllib's default User-Agent.
        "User-Agent": "reelmanch/0.1",
    }
    key = _env(provider.key_env)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise AIError(_http_problem(provider, exc, with_images=bool(images))) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise AIError(f"Couldn't reach {provider.label}: {exc}.") from exc
    except ValueError as exc:
        raise AIError(f"{provider.label} sent an answer that isn't JSON.") from exc

    try:
        answer = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError(f"{provider.label} sent an answer in an unexpected format.") from exc
    if not isinstance(answer, str) or not answer.strip():
        raise AIError(f"{provider.label} returned an empty answer.")
    return answer.strip()


def _http_problem(
    provider: Provider, exc: urllib.error.HTTPError, *, with_images: bool
) -> str:
    """What went wrong, with the setting to look at."""
    if exc.code in (401, 403):
        return f"{provider.label} refused the key. Check {provider.key_env} in .env."
    if with_images and exc.code in (400, 404, 413, 415, 422):
        # Text-only models refuse a request with images, each provider in its own way.
        return (
            f"{provider.label} didn't accept the images with {provider.model} (HTTP {exc.code}). "
            f"Set {provider.model_env} in .env to a model that reads images, or remove them."
        )
    if exc.code == 404:
        return f"{provider.label} doesn't know {provider.model}. Set {provider.model_env} in .env."
    if exc.code == 429:
        return f"{provider.label}'s usage limit is reached. Wait, or add another provider."
    body = exc.read().decode("utf-8", errors="replace")[:300]
    return f"{provider.label} failed: HTTP {exc.code} {body}"
