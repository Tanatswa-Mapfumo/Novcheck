"""Actual local HTTP boundaries only; no external requests or novelty claims."""

import http.client
import importlib.util
import json
import threading
from datetime import UTC, datetime

import pytest


@pytest.fixture
def browser(tmp_path):
    assert importlib.util.find_spec("novelty_harness.web.server") is not None, (
        "The approved private browser server is not implemented"
    )
    from pytest_socket import disable_socket, enable_socket, socket_allow_hosts

    from novelty_harness.web.config import AlphaSettings
    from novelty_harness.web.jobs import JobStore
    from novelty_harness.web.server import create_server

    # Narrow local transport permission: Internet sockets stay blocked.
    enable_socket()
    socket_allow_hosts(["127.0.0.1"])
    settings = AlphaSettings(
        DEEPSEEK_API_KEY="server-key", password="owner-test-password", data_dir=tmp_path
    )
    jobs = JobStore(tmp_path / "jobs", launcher=lambda directory, fd: 1)
    server = create_server(settings, jobs, address=("127.0.0.1", 0))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class Browser:
        cookie = None
        csrf = None
        port = server.server_port

        def request(self, method, path, body=None, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
            h = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
            if self.cookie:
                h["Cookie"] = self.cookie
            if self.csrf:
                h["X-CSRF-Token"] = self.csrf
            h.update(headers or {})
            c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
            r = c.getresponse()
            value = r.read()
            result = (r.status, dict(r.getheaders()), value)
            c.close()
            return result

        def login(self):
            code, headers, raw = self.request(
                "POST", "/api/session", {"password": "owner-test-password"}
            )
            assert code == 200
            self.cookie = headers["Set-Cookie"].split(";", 1)[0]
            self.csrf = json.loads(raw)["csrf"]
            return headers

        def restart(self):
            nonlocal server, thread
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            server = create_server(
                settings,
                JobStore(jobs.root, launcher=lambda directory, fd: 1),
                address=("127.0.0.1", self.port),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.server = server

    try:
        instance = Browser()
        instance.server = server
        yield instance, jobs
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        disable_socket(allow_unix_socket=True)


def test_login_is_required_and_never_exposes_server_credentials(browser):
    b, _ = browser
    code, headers, html = b.request("GET", "/")
    assert code == 200 and b"Novcheck" in html
    assert b"server-key" not in html and b"owner-test-password" not in html
    assert b.request("GET", "/api/jobs/" + "a" * 32)[0] == 401
    assert b.request("POST", "/api/session", {"password": "wrong"})[0] == 401
    headers = b.login()
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    assert "Content-Security-Policy" in headers


def test_original_browser_recovers_job_after_server_session_restart(browser):
    b, jobs = browser
    b.login()
    code, _, raw = b.request(
        "POST", "/api/jobs", {"idea": "restart boundary idea", "consent": True}
    )
    assert code == 202
    submitted = json.loads(raw)
    assert "recovery_token" in submitted, "durable browser ownership recovery missing"
    job_id = submitted["job_id"]
    outputs = {}
    for kind in ("md", "json", "yaml"):
        path = jobs.directory(job_id) / ("report." + kind)
        path.write_text("Boundary-only file; no scientific assessment")
        outputs[kind] = path
    jobs.complete(job_id, outputs, assessment_id="boundary-a", report_id="boundary-r")
    b.restart()
    browser_server = b.server
    b.cookie = b.csrf = None
    b.login()
    assert b.request("GET", f"/api/jobs/{job_id}")[0] == 404
    assert (
        b.request("POST", f"/api/jobs/{job_id}/recover", {"recovery_token": "wrong-proof"})[0]
        == 404
    )
    code, _, raw = b.request(
        "POST", f"/api/jobs/{job_id}/recover", {"recovery_token": submitted["recovery_token"]}
    )
    assert code == 200 and json.loads(raw)["state"] == "succeeded"
    assert b.request("GET", f"/api/jobs/{job_id}/report.md")[0] == 200
    assert (
        submitted["recovery_token"]
        not in (browser_server.settings.data_dir / "job-ownership.json").read_text()
    )
    # Another authenticated browser with only the job ID still has no grant.
    b.cookie = b.csrf = None
    b.login()
    assert b.request("GET", f"/api/jobs/{job_id}")[0] == 404
    assert b.request("GET", f"/api/jobs/{job_id}/report.md")[0] == 404


def test_cross_origin_host_and_missing_csrf_are_rejected(browser):
    b, _ = browser
    assert (
        b.request(
            "POST",
            "/api/session",
            {"password": "owner-test-password"},
            {"Origin": "https://attacker.invalid"},
        )[0]
        == 403
    )
    assert b.request("GET", "/", headers={"Host": "attacker.invalid"})[0] == 403
    b.login()
    b.csrf = None
    assert b.request("POST", "/api/jobs", {"idea": "idea", "consent": True})[0] == 403


def test_real_routes_preserve_input_and_download_only_registered_files(browser):
    b, jobs = browser
    b.login()
    idea = "Unicode idea: café — <script>not executable</script>"
    code, _, raw = b.request("POST", "/api/jobs", {"idea": idea, "consent": True})
    assert code == 202
    job = json.loads(raw)
    job_id = job["job_id"]
    assert jobs.get(job_id)["state"] == "queued"
    assert json.loads((jobs.directory(job_id) / "request.json").read_text())["idea"] == idea
    assert b.request("GET", f"/api/jobs/{job_id}/report.md")[0] == 404
    report = jobs.directory(job_id) / "report.md"
    report.write_text("# Boundary file only\n<script>inert downloadable text</script>")
    outputs = {"md": report}
    for kind in ("json", "yaml"):
        path = jobs.directory(job_id) / ("report." + kind)
        path.write_text("boundary bytes only")
        outputs[kind] = path
    jobs.complete(job_id, outputs, assessment_id="asmt_boundary", report_id="report_boundary")
    code, headers, content = b.request("GET", f"/api/jobs/{job_id}/report.md")
    assert code == 200 and content == report.read_bytes()
    assert "attachment" in headers["Content-Disposition"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert b.request("GET", "/api/jobs/../../etc/passwd")[0] == 404
    assert b.request("POST", "/api/jobs", {"idea": "x", "consent": False})[0] == 400


def test_login_throttling_and_invalid_body(browser):
    b, _ = browser
    for _ in range(5):
        assert b.request("POST", "/api/session", {"password": "wrong"})[0] == 401
    assert b.request("POST", "/api/session", {"password": "wrong"})[0] == 429


def test_another_authenticated_session_cannot_read_a_job(browser):
    b, _ = browser
    b.login()
    first_cookie = b.cookie
    code, _, raw = b.request("POST", "/api/jobs", {"idea": "session-scoped idea", "consent": True})
    assert code == 202
    job_id = json.loads(raw)["job_id"]
    b.login()
    assert b.cookie != first_cookie
    assert b.request("GET", f"/api/jobs/{job_id}")[0] == 404
    assert b.request("GET", f"/api/jobs/{job_id}/report.md")[0] == 404
    b.cookie = first_cookie
    assert b.request("GET", f"/api/jobs/{job_id}")[0] == 200


def test_unexpected_job_parameters_never_reach_launcher(browser):
    b, jobs = browser
    b.login()
    code, _, _ = b.request(
        "POST",
        "/api/jobs",
        {
            "idea": "idea",
            "consent": True,
            "as_of": str(datetime.now(UTC).date()),
            "command": "never execute",
            "model_key": "never accept browser credentials",
        },
    )
    assert code == 400
    assert not list(jobs.root.glob("*/request.json"))


def test_browser_fixture_does_not_allow_internet_connections(browser):
    import socket

    from pytest_socket import SocketConnectBlockedError

    with socket.socket() as connection:
        with pytest.raises(SocketConnectBlockedError):
            connection.connect(("192.0.2.1", 443))
