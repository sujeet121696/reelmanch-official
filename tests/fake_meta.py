"""A stand-in for Meta's servers, answering as its documentation describes.

It only shows that ReelManch follows the documentation; how Meta really behaves is another
matter. Pages, names and tokens are made up.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

PAGE, PAGE_TOKEN = "1001", "page-token"
INSTAGRAM = "2001"
# A second channel's accounts. Its token works for these only, and the first one's not for them.
OTHER_PAGE, OTHER_TOKEN, OTHER_INSTAGRAM = "1002", "other-token", "2002"
_ACCOUNTS = {PAGE_TOKEN: (PAGE, INSTAGRAM), OTHER_TOKEN: (OTHER_PAGE, OTHER_INSTAGRAM)}
THREADS, THREADS_TOKEN, THREADS_SECRET = "3001", "threads-token", "threads-secret"
SHORT_TOKEN = "short-threads-token"
APP_ID, APP_SECRET, USER_TOKEN = "123", "app-secret", "user-token"
SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "instagram_basic",
    "instagram_content_publish",
]


class FakeMeta:
    def __init__(self) -> None:
        self.reels: dict[str, dict[str, Any]] = {}
        self.containers: dict[str, dict[str, Any]] = {}
        self.media: dict[str, dict[str, Any]] = {}
        self.scopes = list(SCOPES)
        self.threads: dict[str, dict[str, Any]] = {}  # containers
        self.threads_media: dict[str, dict[str, Any]] = {}
        self.threads_scopes = ["threads_basic", "threads_content_publish"]
        self.threads_error: str | None = None  # what the next video is refused for
        self.quota_used = 0
        self.lost: list[str] = []  # do the next request to these paths, but never answer it
        self.refuse: dict[str, dict[str, Any]] = {}  # path -> the error of the next request
        self.calls: list[str] = []
        self._next = 5000
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:
                fake._handle(self, {})

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake._handle(self, body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def new_id(self) -> str:
        self._next += 1
        return str(self._next)

    def _handle(self, request: BaseHTTPRequestHandler, body: Any) -> None:
        parts = urlsplit(request.path)
        path = parts.path.removeprefix("/v27.0/").removeprefix("/v1.0/").strip("/")
        threads = parts.path.startswith(("/v1.0/", "/access_token", "/refresh_access_token"))
        self.calls.append(f"{request.command} {path}")
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if error := next((self.refuse.pop(p) for p in list(self.refuse) if p in path), None):
            self._reply(request, 400, {"error": error})
            return
        try:
            if threads:
                fields = {k: v[0] for k, v in parse_qs(body.decode()).items()} if body else params
                answer = self._answer_threads(path, fields)
            else:
                answer = self._answer(request, path, params, body)
        except KeyError:
            answer = None
        if lost := next((p for p in self.lost if p in path), None):
            self.lost.remove(lost)
            request.close_connection = True
            request.connection.close()
            return
        if answer is None:
            error = {"message": f"Unsupported request: {path}", "code": 100}
            self._reply(request, 400, {"error": error})
        else:
            self._reply(request, 200, answer)

    @staticmethod
    def _reply(request: BaseHTTPRequestHandler, status: int, answer: object) -> None:
        data = json.dumps(answer).encode()
        request.send_response(status)
        request.send_header("Content-Type", "application/json")
        request.send_header("Content-Length", str(len(data)))
        request.end_headers()
        request.wfile.write(data)

    def _answer(
        self, request: BaseHTTPRequestHandler, path: str, params: dict[str, str], body: Any
    ) -> Any:
        auth = request.headers.get("Authorization", "")
        if path.startswith(("video-upload/", "ig-api-upload/")):
            assert auth.removeprefix("OAuth ") in _ACCOUNTS
            assert int(request.headers["file_size"]) == len(body)
            target = path.rsplit("/", 1)[1]
            store = self.reels if path.startswith("video-upload") else self.containers
            store[target]["file"] = body
            return {"success": True}
        if path == "oauth/access_token":
            if params["fb_exchange_token"] != USER_TOKEN:
                return None
            return {"access_token": "long-token", "token_type": "bearer"}
        if path == "debug_token":
            assert auth == f"Bearer {APP_ID}|{APP_SECRET}"
            return {
                "data": {
                    "is_valid": True,
                    "expires_at": 0,
                    "data_access_expires_at": int(time.time()) + 90 * 86400,
                    "scopes": self.scopes,
                }
            }
        if path == APP_ID:
            return {"id": APP_ID} if auth == f"Bearer {APP_ID}|{APP_SECRET}" else None
        if path == "me/accounts":
            assert auth == "Bearer long-token"
            return {
                "data": [
                    {"id": PAGE, "name": "Kitchen Lab Page", "access_token": PAGE_TOKEN,
                     "tasks": ["CREATE_CONTENT"]},
                    {"id": OTHER_PAGE, "name": "Garden Notes Page", "access_token": OTHER_TOKEN,
                     "tasks": ["CREATE_CONTENT"]},
                ],
                "paging": {"cursors": {"before": "a", "after": "b"}},
            }
        if params.get("fields") == "instagram_business_account":
            linked = {"instagram_business_account": {"id": INSTAGRAM}} if path == PAGE else {}
            return {"id": path, **linked}
        assert auth.removeprefix("Bearer ") in _ACCOUNTS, auth
        page, instagram = _ACCOUNTS[auth.removeprefix("Bearer ")]
        fields = {k: v[0] for k, v in parse_qs(body.decode()).items()} if body else {}
        if path == instagram:
            return {"id": instagram, "username": "kitchenlab.example"}
        if path == f"{page}/video_reels":
            return self._reel(fields | {"page": page})
        if path.endswith("/collaborators"):
            reel = self.reels[path.split("/")[0]]
            assert reel["page"] == page
            reel.setdefault("invited", []).append(fields["target_id"])
            return {"success": True, "collaborator_id": fields["target_id"]}
        if path == f"{instagram}/media" and request.command == "POST":
            container = self.new_id()
            self.containers[container] = {**fields, "account": instagram, "status_code": "FINISHED"}
            return {"id": container}
        if path == f"{instagram}/media":
            return {"data": list(self.media.values())}
        if path == f"{instagram}/content_publishing_limit":
            return {"data": [{"quota_usage": self.quota_used, "config": {"quota_total": 50}}]}
        if path == f"{instagram}/media_publish":
            container = self.containers[fields["creation_id"]]
            assert container["status_code"] == "FINISHED" and container["file"]
            container["status_code"] = "PUBLISHED"
            media = self.new_id()
            link = f"https://www.instagram.com/reel/C{media}/"
            file = f"https://cdn.example.com/{media}.mp4"
            self.media[media] = {"id": media, "permalink": link, "media_url": file}
            return {"id": media}
        if path in self.containers:
            return {"id": path, "status_code": self.containers[path]["status_code"]}
        if path in self.media:
            return self.media[path]
        return {"id": path, "status": self.reels[path]["status"]}

    def _answer_threads(self, path: str, fields: dict[str, str]) -> Any:
        token = fields["access_token"]
        if path == "debug_token":
            left = 3600 if token == SHORT_TOKEN else 60 * 86400
            if token not in (SHORT_TOKEN, THREADS_TOKEN):
                return None
            return {
                "data": {
                    "is_valid": True,
                    "expires_at": int(time.time()) + left,
                    "scopes": self.threads_scopes,
                }
            }
        if path == "access_token":
            if (token, fields["client_secret"]) != (SHORT_TOKEN, THREADS_SECRET):
                return None
            return {"access_token": THREADS_TOKEN, "expires_in": 60 * 86400}
        assert token == THREADS_TOKEN, token
        if path == "refresh_access_token":
            return {"access_token": THREADS_TOKEN, "expires_in": 60 * 86400}
        if path == "me":
            return {"id": THREADS, "username": "kitchenlab.threads"}
        if path == f"{THREADS}/threads" and "media_type" in fields:
            container = self.new_id()
            status = "ERROR" if self.threads_error else "FINISHED"
            self.threads[container] = {
                **fields, "status": status, "error_message": self.threads_error
            }
            self.threads_error = None
            return {"id": container}
        if path == f"{THREADS}/threads":
            return {"data": list(self.threads_media.values())}
        if path == f"{THREADS}/threads_publishing_limit":
            return {"data": [{"quota_usage": 0, "config": {"quota_total": 250}}]}
        if path == f"{THREADS}/threads_publish":
            container = self.threads[fields["creation_id"]]
            assert container["status"] == "FINISHED"
            container["status"] = "PUBLISHED"
            media = self.new_id()
            link = f"https://www.threads.com/@kitchenlab.threads/post/T{media}"
            self.threads_media[media] = {"id": media, "permalink": link}
            return {"id": media}
        return self.threads.get(path) or self.threads_media[path]

    def _reel(self, fields: dict[str, str]) -> dict[str, Any]:
        if fields["upload_phase"] == "start":
            video = self.new_id()
            self.reels[video] = {"page": fields["page"], "status": {"video_status": "uploading"}}
            return {"video_id": video, "upload_url": f"{self.url}/video-upload/{video}"}
        reel = self.reels[fields["video_id"]]
        assert reel["file"]
        reel |= fields
        scheduled = fields["video_state"] == "SCHEDULED"
        reel["status"] = {
            "video_status": "ready",
            "publishing_phase": {
                "status": "completed",
                "publish_status": "scheduled" if scheduled else "published",
                "publish_time": int(fields.get("scheduled_publish_time") or time.time()),
            },
        }
        return {"success": True}
