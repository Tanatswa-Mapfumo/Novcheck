"""Authenticated loopback HTTP boundary for an owner-operated alpha."""

import hashlib
import hmac
import json
import re
import secrets
import stat
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from pydantic import JsonValue, TypeAdapter

from novelty_harness.web.config import AlphaSettings
from novelty_harness.web.jobs import AlphaSubmission, JobStore, atomic_json


class Sessions:
    def __init__(self, password: str, *, recovery_path: Path | None = None) -> None:
        self._digest = hashlib.sha256(password.encode()).digest()
        self._sessions: dict[str, tuple[str, float]] = {}
        self._jobs: dict[str, set[str]] = {}
        self._failures: deque[float] = deque()
        self._lock = threading.Lock()
        self._recovery_path = recovery_path
        self._recovery: dict[str, str] = {}
        if recovery_path is not None and recovery_path.exists():
            info = recovery_path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError("job ownership must be a protected regular file")
            self._recovery = TypeAdapter(dict[str, str]).validate_json(
                recovery_path.read_bytes(), strict=True
            )
            if any(
                re.fullmatch(r"[0-9a-f]{32}", job) is None
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                for job, digest in self._recovery.items()
            ):
                raise ValueError("invalid protected job ownership")

    def login(self, password: str) -> tuple[str, str]:
        with self._lock:
            now = time.monotonic()
            while self._failures and self._failures[0] < now - 60:
                self._failures.popleft()
            if len(self._failures) >= 5:
                raise BlockingIOError("login temporarily throttled")
            if not hmac.compare_digest(self._digest, hashlib.sha256(password.encode()).digest()):
                self._failures.append(now)
                raise PermissionError("login failed")
            self._failures.clear()
            self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}
            active = {v[0] for v in self._sessions.values()}
            self._jobs = {k: v for k, v in self._jobs.items() if k in active}
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self._sessions[token] = (csrf, now + 24 * 3600)
            self._jobs[csrf] = set()
            return token, csrf

    def grant_job(self, csrf: str, job_id: str) -> str:
        with self._lock:
            proof = secrets.token_urlsafe(32)
            self._recovery[job_id] = hashlib.sha256(proof.encode()).hexdigest()
            if self._recovery_path is not None:
                atomic_json(
                    self._recovery_path, {job: digest for job, digest in self._recovery.items()}
                )
            self._jobs[csrf].add(job_id)
            return proof

    def recover_job(self, csrf: str, job_id: str, proof: str) -> None:
        with self._lock:
            expected = self._recovery.get(job_id, "")
            digest = hashlib.sha256(proof.encode()).hexdigest()
            if not expected or not hmac.compare_digest(expected, digest):
                raise FileNotFoundError("unknown job ownership")
            self._jobs[csrf].add(job_id)

    def owns_job(self, csrf: str, job_id: str) -> bool:
        with self._lock:
            return job_id in self._jobs.get(csrf, set())

    def csrf(self, cookie: str) -> str | None:
        parsed = SimpleCookie()
        try:
            parsed.load(cookie)
        except CookieError:
            return None
        item = parsed.get("novcheck_session")
        if item is None:
            return None
        with self._lock:
            value = self._sessions.get(item.value)
            return value[0] if value and value[1] > time.monotonic() else None


class AlphaServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, settings: AlphaSettings, jobs: JobStore, address: tuple[str, int]) -> None:
        self.settings = settings
        self.jobs = jobs
        self.sessions = Sessions(
            settings.password.get_secret_value(),
            recovery_path=settings.data_dir / "job-ownership.json",
        )
        super().__init__(address, _handler(self))


def _pairs(values: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in values:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _handler(app: AlphaServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            # Credentials and input bodies never enter HTTP access/error logs.
            pass

        def _headers(
            self,
            code: int,
            size: int,
            content_type: str = "application/json",
            *,
            cookie: str | None = None,
            download: str | None = None,
        ) -> None:
            self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            if cookie:
                self.send_header("Set-Cookie", cookie)
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{download}"')
            self.end_headers()

        def _reply(
            self,
            code: int,
            body: bytes,
            content_type: str = "application/json",
            *,
            cookie: str | None = None,
            download: str | None = None,
        ) -> None:
            self._headers(code, len(body), content_type, cookie=cookie, download=download)
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # Browser disconnect does not cancel an owned assessment.

        def _download(self, path: Path, mime: str, kind: str) -> None:
            with path.open("rb") as stream:
                self._headers(200, path.stat().st_size, mime, download="novcheck-report." + kind)
                try:
                    for block in iter(lambda: stream.read(128 * 1024), b""):
                        self.wfile.write(block)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _json(self, code: int, value: JsonValue, *, cookie: str | None = None) -> None:
            self._reply(
                code, json.dumps(value, ensure_ascii=False, allow_nan=False).encode(), cookie=cookie
            )

        def _host(self) -> bool:
            return self.headers.get("Host") in {
                f"127.0.0.1:{app.server_port}",
                f"localhost:{app.server_port}",
            }

        def _origin(self) -> bool:
            host = self.headers.get("Host", "")
            return self._host() and self.headers.get("Origin") == "http://" + host

        def _session(self) -> str | None:
            return app.sessions.csrf(self.headers.get("Cookie", ""))

        def do_GET(self) -> None:
            if not self._host():
                self._json(403, {"error": "HOST_NOT_ALLOWED"})
                return
            path = urlsplit(self.path).path
            assets = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            }
            if path in assets:
                name, mime = assets[path]
                asset = files("novelty_harness.web").joinpath("static", name)
                self._reply(200, asset.read_bytes(), mime)
                return
            csrf = self._session()
            if csrf is None:
                self._json(401, {"error": "LOGIN_REQUIRED"})
                return
            if path == "/api/session":
                self._json(200, {"csrf": csrf, "model": app.settings.model})
                return
            parts = path.strip("/").split("/")
            if len(parts) not in {3, 4} or parts[:2] != ["api", "jobs"]:
                self._json(404, {"error": "NOT_FOUND"})
                return
            try:
                if not app.sessions.owns_job(csrf, parts[2]):
                    raise FileNotFoundError
                if len(parts) == 3:
                    self._json(200, app.jobs.get(parts[2]))
                    return
                kind = parts[3].removeprefix("report.")
                if parts[3] != "report." + kind:
                    raise FileNotFoundError
                artifact = app.jobs.artifact(parts[2], kind)
                mime = {
                    "md": "text/plain; charset=utf-8",
                    "json": "application/json",
                    "yaml": "text/plain; charset=utf-8",
                    "summary.md": "text/plain; charset=utf-8",
                    "evidence.md": "text/plain; charset=utf-8",
                    "search-plan-review-failure.json": "application/json",
                }[kind]
                self._download(artifact, mime, kind)
            except (FileNotFoundError, KeyError, ValueError):
                self._json(404, {"error": "REPORT_NOT_AVAILABLE"})

        def do_POST(self) -> None:
            if not self._origin():
                self._json(403, {"error": "ORIGIN_NOT_ALLOWED"})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                    raise ValueError("one content length required")
                size = int(lengths[0])
                if not 0 < size <= 65536:
                    self._json(413, {"error": "REQUEST_TOO_LARGE"})
                    return
                if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                    self._json(415, {"error": "JSON_REQUIRED"})
                    return
                self.connection.settimeout(5)
                body: object = json.loads(self.rfile.read(size), object_pairs_hook=_pairs)
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                data = cast(dict[str, object], body)
                path = urlsplit(self.path).path
                if path == "/api/session":
                    if set(data) != {"password"} or not isinstance(data["password"], str):
                        raise ValueError("password required")
                    token, csrf = app.sessions.login(data["password"])
                    self._json(
                        200,
                        {"csrf": csrf},
                        cookie="novcheck_session=" + token + "; Path=/; HttpOnly; SameSite=Strict",
                    )
                    return
                csrf = self._session()
                if csrf is None:
                    self._json(401, {"error": "LOGIN_REQUIRED"})
                    return
                supplied = self.headers.get("X-CSRF-Token", "")
                if not hmac.compare_digest(csrf.encode(), supplied.encode()):
                    self._json(403, {"error": "CSRF_REQUIRED"})
                    return
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "recover":
                    if set(data) != {"recovery_token"} or not isinstance(
                        data["recovery_token"], str
                    ):
                        raise ValueError("job ownership proof required")
                    app.sessions.recover_job(csrf, parts[2], data["recovery_token"])
                    self._json(200, app.jobs.get(parts[2]))
                    return
                if path != "/api/jobs":
                    self._json(404, {"error": "NOT_FOUND"})
                    return
                request = AlphaSubmission.model_validate(data)
                result = app.jobs.submit(request)
                job_id = result["job_id"]
                if not isinstance(job_id, str):
                    raise RuntimeError("job identity missing")
                result["recovery_token"] = app.sessions.grant_job(csrf, job_id)
                self._json(202, result)
            except PermissionError:
                self._json(401, {"error": "LOGIN_FAILED"})
            except BlockingIOError:
                self._json(429, {"error": "BUSY_OR_THROTTLED"})
            except FileNotFoundError:
                self._json(404, {"error": "REPORT_NOT_AVAILABLE"})
            except (ValueError, TypeError, UnicodeError):
                self._json(400, {"error": "INVALID_REQUEST"})
            except (OSError, RuntimeError):
                self._json(503, {"error": "SERVICE_UNAVAILABLE"})

    return Handler


def create_server(
    settings: AlphaSettings,
    jobs: JobStore,
    *,
    address: tuple[str, int] | None = None,
) -> AlphaServer:
    address = address or (settings.host, settings.port)
    if address[0] != "127.0.0.1":
        raise ValueError("private alpha must bind only to IPv4 loopback")
    return AlphaServer(settings, jobs, address)
