"""Read-only, loopback-only control center. No JavaScript or external assets."""
from __future__ import annotations

import base64
import hashlib
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any
from urllib.parse import urlsplit

from .storage import SqliteStore
from .workflow import Stage, WorkflowError
from .workspace import valid_id

CSS = """
:root{color-scheme:dark;--bg:#10141d;--panel:#171e2b;--border:#293348;--text:#e7edf7;
--muted:#91a0b8;--accent:#85adff;--green:#60d9b0;--warn:#efbc72;font-family:system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);line-height:1.55}
header{border-bottom:1px solid var(--border);padding:18px max(24px,calc((100% - 1080px)/2));display:flex;
justify-content:space-between;gap:16px;align-items:center}a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}.brand{font-weight:750;letter-spacing:.06em;color:var(--text)}
small,.muted{color:var(--muted)}main{max-width:1128px;padding:28px 24px 60px;margin:auto}
h1{font-size:30px;margin:0 0 6px}h2{font-size:17px;margin:0 0 14px}p{margin:8px 0}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:22px 0}
.metric,.panel{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:18px}
.metric strong{font-size:27px;display:block;font-variant-numeric:tabular-nums}.panel{margin:16px 0}
.scroller{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}
th{color:var(--muted);font-weight:500}td,th{padding:11px 8px;border-bottom:1px solid var(--border)}
tr:last-child td{border:0}.stage{border-radius:6px;padding:3px 8px;background:#25344d;color:var(--accent);
white-space:nowrap}.approved{color:var(--green);background:#163b35}.failed,.rejected,.exhausted{color:var(--warn);
background:#392c22}.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px}
.step{border:1px solid var(--border);border-radius:9px;padding:12px;color:var(--muted)}
.current{border-color:var(--accent);color:var(--text);background:#243553}
pre,code{font-family:ui-monospace,monospace;overflow-wrap:anywhere}pre{white-space:pre-wrap;color:#c4d2e7}
.empty{padding:20px 0;color:var(--muted)}.hash{font-size:12px;overflow-wrap:anywhere}
@media(max-width:600px){main{padding:20px 14px}header{padding:14px}h1{font-size:24px}}
"""
STYLE_HASH = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
CSP = f"default-src 'none'; style-src 'sha256-{STYLE_HASH}'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def esc(value: Any) -> str:
    return escape(str(value), quote=True)


def badge(stage: str) -> str:
    return f'<span class="stage {esc(stage)}">{esc(stage.replace("_", " "))}</span>'


def layout(title: str, body: str) -> bytes:
    # All interpolated user data is escaped before entering this template.
    return (f'<!doctype html><html lang="en"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{esc(title)} · Agentnos</title><style>{CSS}</style>'
            '<header><a class="brand" href="/">AGENTNOS / CONTROL CENTER</a>'
            '<small>LOCAL · READ ONLY</small></header><main>' + body + '</main></html>').encode()


def home(store: SqliteStore) -> bytes:
    runs = store.summaries()
    approved = sum(r["stage"] == Stage.APPROVED for r in runs)
    waiting = sum(r["stage"] == Stage.AWAIT_APPROVAL for r in runs)
    failed = sum(r["stage"] in {Stage.FAILED, Stage.EXHAUSTED, Stage.REJECTED} for r in runs)
    cards = "".join(f'<div class="metric"><small>{label}</small><strong>{value}</strong></div>'
                    for label, value in (("Recent runs", len(runs)), ("Approved", approved),
                                         ("Awaiting approval", waiting), ("Unsuccessful", failed)))
    rows = ""
    for r in runs:
        rid = valid_id(r["run_id"])
        status = "interrupted / in-flight" if r["interrupted"] else "paused" if r["paused"] else r["stage"]
        rows += (f'<tr><td><a href="/run/{esc(rid)}"><code>{esc(rid[:12])}</code></a></td>'
                 f'<td>{badge(status)}</td><td>{esc(r["attempt"])}</td><td>{esc(r["calls"])}</td></tr>')
    content = ('<h1>Run history</h1><p class="muted">Latest 100 local workflows. '
               'Use the CLI to execute or approve a candidate.</p>'
               f'<div class="metrics">{cards}</div><section class="panel"><h2>Workflows</h2>')
    content += ('<div class="scroller"><table><tr><th>Run</th><th>State</th><th>Attempt</th><th>Calls</th></tr>'
                + rows + '</table></div>' if rows else '<p class="empty">No workflows yet.</p>')
    return layout("Run history", content + '</section>')


def detail(store: SqliteStore, run_id: str) -> bytes:
    revision, state = store.load(valid_id(run_id))
    stage = Stage(state["stage"])
    steps = "".join(f'<div class="step{" current" if s == stage else ""}">{esc(s.value.replace("_"," "))}</div>'
                    for s in (Stage.PLAN, Stage.IMPLEMENT, Stage.VERIFY, Stage.REVIEW, Stage.AWAIT_APPROVAL))
    rows = "".join(f'<tr><td>{esc(e["sequence"])}</td><td>{esc(e["stage"])}</td>'
                   f'<td>{esc(e["kind"])}</td><td>{esc(e.get("duration_seconds","—"))}</td></tr>'
                   for e in state["events"])
    files = "".join(f'<tr><td><code>{esc(c["path"])}</code></td><td>{esc(c["kind"])}</td></tr>'
                    for c in state["changes"])
    verification = state["verification"]
    checks = "Not run" if verification is None else (
        f'{esc(verification["kind"])} · {"passed" if verification["passed"] else "failed"}')
    metrics = [e["metrics"] for e in state["events"] if e["kind"] == "provider_usage"]
    metric_data = esc(json.dumps(metrics, indent=2))
    return layout("Run detail",
                  f'<p><a href="/">← All workflows</a></p><h1>{esc(state["task"]["objective"])}</h1>'
                  f'<p class="muted hash">{esc(run_id)} · revision {revision}</p>{badge(stage.value)}'
                  f'<div class="metrics"><div class="metric"><small>Attempt</small><strong>{esc(state["attempt"])}</strong></div>'
                  f'<div class="metric"><small>Agent calls</small><strong>{esc(state["calls"])}/{esc(state["max_calls"])}</strong></div>'
                  f'<div class="metric"><small>Changed files</small><strong>{len(state["changes"])}</strong></div></div>'
                  f'<div class="panel"><h2>Workflow</h2><div class="flow">{steps}</div></div>'
                  f'<div class="panel"><h2>Verification</h2><p>{checks}</p>'
                  f'<p class="hash">Candidate SHA-256: <code>{esc(state["candidate"]["digest"])}</code></p>'
                  f'<p class="muted">Operator approval: {esc(state["approval"]["decision"] if state["approval"] else "not recorded")}</p></div>'
                  '<div class="panel"><h2>Changed files</h2>' +
                  ('<div class="scroller"><table><tr><th>Path</th><th>Change</th></tr>' + files + '</table></div>'
                   if files else '<p class="empty">No changed files.</p>') +
                  f'</div><div class="panel"><h2>Provider usage (reported)</h2><pre>{metric_data}</pre></div>'
                  '<div class="panel"><h2>Event history</h2><div class="scroller"><table>'
                  f'<tr><th>#</th><th>Stage</th><th>Event</th><th>Seconds</th></tr>{rows}</table></div></div>')


def make_server(store: SqliteStore, port: int = 8765) -> ThreadingHTTPServer:
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("Invalid dashboard port")

    class Handler(BaseHTTPRequestHandler):
        server_version = "Agentnos"
        sys_version = ""

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, format, *args):
            # Do not log sensitive run IDs or URLs.
            return

        def _send(self, code: int, body: bytes):
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            if (self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"] or
                    self.headers.get("Origin") is not None):
                self._send(403, layout("Forbidden", "<h1>Forbidden</h1>"))
                return
            try:
                url = urlsplit(self.path)
                if url.query or url.scheme or url.netloc or url.fragment:
                    raise ValueError("Unsupported URL")
                if url.path == "/":
                    self._send(200, home(store))
                elif url.path.startswith("/run/"):
                    self._send(200, detail(store, url.path.removeprefix("/run/")))
                else:
                    raise ValueError("Unknown route")
            except (WorkflowError, ValueError):
                self._send(404, layout("Not found", "<h1>Not found</h1>"))
            except Exception:
                self._send(500, layout("Unavailable", "<h1>Unable to load private workflow</h1>"))

        do_HEAD = do_GET

        def do_POST(self):
            self._send(405, layout("Read only", "<h1>Read only</h1>"))

        do_PUT = do_POST
        do_DELETE = do_POST
        do_PATCH = do_POST
        do_OPTIONS = do_POST

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
