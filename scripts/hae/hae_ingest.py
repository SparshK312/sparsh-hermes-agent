#!/usr/bin/env python3
"""
hae_ingest.py — a small listener for Health Auto Export (HAE) pushes.

The HAE phone app can POST Apple Health data to a URL on a schedule. This service checks a
bearer token and stores the raw JSON on disk. It does not interpret the payload: hae_process.py
does that later, so the mapping can change without touching an always-on service.

FILES
  $HAE_HEALTH_DIR/raw/<UTC-timestamp>.json   every accepted payload
  $HAE_HEALTH_DIR/last.json                  the most recent payload, for quick inspection

SECURITY
  - It listens on 127.0.0.1 unless HAE_INGEST_BIND says otherwise. For the phone to reach it,
    bind to a private address such as the server's Tailscale IP, or put a TLS proxy in front.
    It speaks plain HTTP and health data is sensitive, so do not expose it to the internet.
  - Every POST needs the token, as "Authorization: Bearer <token>" (or the bare token). The
    service refuses to start without HAE_INGEST_TOKEN.
  - HAE_REQUIRE_TOKEN=false also accepts requests with NO Authorization header, for clients
    that cannot send one. Use it only where the network itself decides who can connect. A
    wrong token is still rejected.

ENV
  HAE_INGEST_TOKEN   the shared secret, e.g. from `openssl rand -hex 32`. Required by default.
  HAE_INGEST_BIND    default 127.0.0.1
  HAE_INGEST_PORT    default 8789
  HAE_REQUIRE_TOKEN  default true
  HAE_HEALTH_DIR     default ~/.hermes/health/hae

ENDPOINTS
  POST <any path>    stores the body, if the token is right
  GET  /health       liveness check, no token -> {"ok": true}
"""
from __future__ import annotations

import datetime
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BIND = os.environ.get("HAE_INGEST_BIND", "").strip() or "127.0.0.1"
PORT = int(os.environ.get("HAE_INGEST_PORT", "8789"))
TOKEN = os.environ.get("HAE_INGEST_TOKEN", "").strip()
# Only an explicit "off" turns the check off; a typo leaves it on.
REQUIRE_TOKEN = os.environ.get("HAE_REQUIRE_TOKEN", "true").strip().lower() not in ("0", "false", "no", "off")
HEALTH_DIR = Path(
    os.environ.get("HAE_HEALTH_DIR", str(Path.home() / ".hermes" / "health" / "hae"))
)
RAW_DIR = HEALTH_DIR / "raw"
MAX_BODY = 25 * 1024 * 1024  # 25 MB cap — HAE payloads are small, this is a guard


def _utc_ts() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%fZ")


def _log(msg: str) -> None:
    print(
        f"[hae-ingest {datetime.datetime.now(datetime.timezone.utc).isoformat()}] {msg}",
        flush=True,
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _authed(self) -> bool:
        auth = self.headers.get("Authorization", "").strip()
        if not auth:
            return not REQUIRE_TOKEN
        if not TOKEN:
            return False
        sent = auth[len("Bearer "):].strip() if auth.lower().startswith("bearer ") else auth
        # constant-time, so a wrong guess says nothing about how much of it was right
        return hmac.compare_digest(sent.encode(), TOKEN.encode())

    def do_GET(self):  # noqa: N802 (stdlib naming)
        if self.path.rstrip("/") in ("/health", "/healthz", ""):
            return self._send(200, {"ok": True, "service": "hae-ingest"})
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):  # noqa: N802
        if not self._authed():
            # Log only whether a credential was present and the header names, never the
            # credential itself. That is enough to spot a dropped or misnamed header.
            hdr_names = ", ".join(self.headers.keys())
            _log(
                f"401 unauthorized from {self.client_address[0]} path={self.path} "
                f"| auth_header_present={bool(self.headers.get('Authorization'))} "
                f"| token_configured={bool(TOKEN)} | header_names=[{hdr_names}]"
            )
            self.close_connection = True      # its body is unread and would be parsed as a request
            return self._send(401, {"ok": False, "error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            _log(f"400 bad content-length={length} from {self.client_address[0]}")
            return self._send(400, {"ok": False, "error": "bad content-length"})

        body = self.rfile.read(length)
        try:
            json.loads(body)
            json_valid = True
        except Exception:
            json_valid = False

        ts = _utc_ts()
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        raw_path = RAW_DIR / f"{ts}.json"
        raw_path.write_bytes(body)
        (HEALTH_DIR / "last.json").write_bytes(body)

        _log(
            f"200 stored {len(body)}B json_valid={json_valid} "
            f"-> raw/{raw_path.name} path={self.path} from {self.client_address[0]}"
        )
        return self._send(
            200,
            {"ok": True, "bytes": len(body), "json_valid": json_valid, "stored": raw_path.name},
        )

    def log_message(self, *args):  # silence default stderr access log; we log explicitly
        return


def main() -> int:
    if REQUIRE_TOKEN and not TOKEN:
        _log("FATAL: HAE_INGEST_TOKEN is not set; refusing to start. Set it, or set "
             "HAE_REQUIRE_TOKEN=false if the network alone should decide who can connect.")
        return 1
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((BIND, PORT), Handler)
    auth_mode = "token-required" if REQUIRE_TOKEN else ("token-optional" if TOKEN else "no-token")
    _log(f"listening on {BIND}:{PORT}  health_dir={HEALTH_DIR}  auth={auth_mode}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _log("shutting down")
    return 0


if __name__ == "__main__":
    sys.exit(main())
