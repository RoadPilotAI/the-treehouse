"""Private localhost control panel for the Treehouse Common Room."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from treehouse import (HUMAN, HUMAN_ALIAS, MAX_CONTEXT, MAX_LIMIT, PROVIDERS, LiveAdapter, Room, RoomError)
from coordinator import DEADLINE_SECONDS, Coordinator, SimulatedParticipant
from credentials import ORIGINAL_PAIRS, CredentialError, credential_store, slot

DEFAULT_DB = Path.home() / ".treehouse2" / "common-room.sqlite3"
WEB = Path(__file__).with_name("web")
MAX_REQUEST = 64 * 1024


class CommonRoom:
    def __init__(self, path, mock_factory=SimulatedParticipant, live_factory=LiveAdapter, store=None,
                 deadline=DEADLINE_SECONDS):
        self.path = Path(path).expanduser().resolve()
        self._lock = threading.RLock()
        self.mock_factory = mock_factory
        self.live_factory = live_factory
        self.credentials = {}
        self.models = {}
        self.store = store if store is not None else credential_store()
        self.remembered = set()
        self.vault_error = ""
        with self._room() as room:
            room.recover()
            people = room.participants()
        for person in people:
            self._load_connection(person)
        self.coordinator = Coordinator(self.path, self._lock, self._adapter, deadline)

    @contextmanager
    def _room(self):
        room = Room(self.path)
        try:
            yield room
        finally:
            room.close()

    def _load_connection(self, person):
        """Find this participant's key for its current provider (environment, then secure store)."""
        pid, provider = person["id"], person["provider"]
        info = PROVIDERS[provider]
        self.credentials.pop(pid, None)
        self.remembered.discard(pid)
        key, env_model = "", ""
        if (pid, provider) in ORIGINAL_PAIRS:
            key = os.environ.get(info["env"] + "_API_KEY", "").strip()
            env_model = os.environ.get(info["env"] + "_MODEL", "").strip()
        model = person["model"] or env_model or info["default_model"]
        try:
            saved = self.store.load(slot(pid, provider))
            if saved:
                key = saved[0]
                model = person["model"] or saved[1]
                self.remembered.add(pid)
        except CredentialError as exc:
            self.vault_error = str(exc)
        self.models[pid] = model
        if key:
            try:
                self.live_factory(pid, key=key, model=model, provider=provider)
                self.credentials[pid] = key
            except RoomError:
                if pid in self.remembered:
                    self.vault_error = "A saved connection is invalid; reconfigure that participant."

    def _adapter(self, person, mode):
        if mode != "live":
            return self.mock_factory()
        pid = person["id"]
        if pid not in self.credentials:
            raise RoomError("no API key is configured.")
        return self.live_factory(pid, key=self.credentials[pid], model=self.models[pid],
                                 provider=person["provider"])

    def state(self):
        with self._lock, self._room() as room:
            people = room.participants()
            aliases = {p["id"]: p["alias"] for p in people}
            aliases[HUMAN] = HUMAN_ALIAS
            participants = []
            for p in people:
                ctx = room.context(p["id"])
                participants.append({
                    "id": p["id"], "alias": p["alias"], "provider": p["provider"],
                    "provider_label": PROVIDERS[p["provider"]]["label"],
                    "instructions": p["instructions"], "active": bool(p["active"]),
                    "configured": p["id"] in self.credentials, "remembered": p["id"] in self.remembered,
                    "model": self.models[p["id"]], "note": ctx.memory,
                })
            status = self.coordinator.status()
            return {
                "room": self.path.name,
                "stopped": room.stopped(),
                "cycle": status,
                "limit": room.limit(),
                "max_limit": MAX_LIMIT,
                "providers": {name: info["label"] for name, info in PROVIDERS.items()},
                "vault_available": self.store.available,
                "vault_error": self.vault_error,
                "messages": [{"id": m["id"], "speaker": m["speaker"],
                              "name": aliases.get(m["speaker"], m["alias"]),
                              **{k: m[k] for k in ("text", "source", "model", "provider", "created")}}
                             for m in room.history()],
                "participants": participants,
                "max_context": MAX_CONTEXT,
            }

    def action(self, payload):
        """Serialize local operator actions; never hold the lock across a provider request."""
        action = payload.get("action")
        speaker = payload.get("speaker")
        with self._lock:
            if action == "stop":
                self.coordinator.cancel()
                with self._room() as room:
                    room.stop()
                return
            if action == "send":
                self._send(payload)
                return
            # Everything below changes settings, so it waits for a quiet room.
            if self.coordinator.running:
                raise RoomError("Wait for the conversation to settle, or press Stop.")
            with self._room() as room:
                if action == "note":
                    room.note(speaker, payload.get("text"))
                elif action == "resume":
                    room.resume()
                elif action == "limit":
                    room.set_limit(payload.get("value"))
                elif action == "add_participant":
                    pid = room.add_participant(payload.get("alias"), payload.get("provider"))
                    self._load_connection(room.participant(pid))
                elif action == "participant":
                    self._update_participant(room, speaker, payload)
                elif action == "configure":
                    self._configure(room, room.participant(speaker), payload)
                elif action == "disconnect":
                    self._forget(room.participant(speaker))
                    self.vault_error = ""
                else:
                    raise RoomError("Unknown operator action.")

    def _send(self, payload):
        mode = payload.get("mode")
        if mode not in ("mock", "live"):
            raise RoomError("Unknown conversation mode.")
        if mode == "live" and payload.get("confirm_live") is not True:
            raise RoomError("Explicit approval is required for live API requests.")
        with self._room() as room:
            _, new = room.say(payload.get("text"), payload.get("client_id", ""))
        if new:
            self.coordinator.start(mode)

    def _update_participant(self, room, speaker, payload):
        before = room.participant(speaker)
        provider = payload.get("provider")
        # Reject a bad form before touching the saved key.
        room.check_participant(speaker, payload.get("alias"), provider, payload.get("instructions"))
        if type(payload.get("active")) is not bool:
            raise RoomError("Active status must be on or off.")
        if provider != before["provider"]:
            # A key belongs to one provider. Remove it before it could be sent to another.
            self._forget(before)
        room.update_participant(speaker, alias=payload.get("alias"), provider=provider,
                                instructions=payload.get("instructions"), active=payload.get("active"))
        if provider != before["provider"]:
            self._load_connection(room.participant(speaker))

    def _forget(self, person):
        try:
            self.store.delete(slot(person["id"], person["provider"]))
        except CredentialError as exc:
            raise RoomError(str(exc)) from None
        self.remembered.discard(person["id"])
        self.credentials.pop(person["id"], None)

    def _configure(self, room, person, payload):
        pid, provider = person["id"], person["provider"]
        key, model = payload.get("key", ""), payload.get("model", "")
        if not isinstance(key, str) or not isinstance(model, str) or len(key) > 2048:
            raise RoomError("Invalid API configuration.")
        key = key.strip() or self.credentials.get(pid, "")
        model = model.strip()
        self.live_factory(pid, key=key, model=model, provider=provider)
        try:
            if payload.get("remember") is True:
                self.store.save(slot(pid, provider), key, model)
                self.remembered.add(pid)
            elif pid in self.remembered:
                self.store.delete(slot(pid, provider))
                self.remembered.discard(pid)
        except CredentialError as exc:
            raise RoomError(str(exc)) from None
        room.set_model(pid, model)
        self.credentials[pid] = key
        self.models[pid] = model
        self.vault_error = ""


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app, port=0):
        self.app = app
        self.token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.host = f"127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server_version = "Treehouse"

    def log_message(self, fmt, *args):
        pass  # Do not log requests, potentially sensitive state, or credential inputs.

    def send_bytes(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def json_response(self, status, body):
        self.send_bytes(status, json.dumps(body, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")

    def host_ok(self):
        return self.headers.get("Host") == self.server.host

    def token_ok(self):
        # The random per-launch token is available only to this localhost page.
        token = self.headers.get("X-Treehouse-Token", "")
        return hmac.compare_digest(token.encode("utf-8"), self.server.token.encode("utf-8"))

    def do_GET(self):
        if not self.host_ok():
            self.json_response(403, {"error": "Local host required."})
            return
        path = urlsplit(self.path).path
        if path == "/api/state":
            if not self.token_ok():
                self.json_response(403, {"error": "Local room token required."})
                return
            try:
                self.json_response(200, self.server.app.state())
            except Exception:
                self.json_response(500, {"error": "Could not read local room."})
            return
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8")}
        if path not in assets:
            self.json_response(404, {"error": "Not found."})
            return
        filename, media_type = assets[path]
        data = (WEB / filename).read_bytes()
        if path == "/":
            data = data.replace(b"__TREEHOUSE_TOKEN__", self.server.token.encode("ascii"))
        self.send_bytes(200, data, media_type)

    def do_POST(self):
        if not self.host_ok() or self.headers.get("Origin") != self.server.origin or not self.token_ok():
            self.json_response(403, {"error": "Local room authorization required."})
            return
        if urlsplit(self.path).path != "/api/action":
            self.json_response(404, {"error": "Not found."})
            return
        try:
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                raise RoomError("JSON request required.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_REQUEST:
                raise RoomError("Invalid request size.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise RoomError("Expected an operator action.")
            self.server.app.action(body)
            self.json_response(200, {"ok": True})
        except (ValueError, UnicodeError):
            self.json_response(400, {"error": "Invalid request."})
        except RoomError as exc:
            self.json_response(400, {"error": str(exc)})
        except Exception:
            self.json_response(500, {"error": "Local action failed; no automatic retry."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="local room database")
    parser.add_argument("--port", type=int, default=0, help="local port; default chooses a free port")
    parser.add_argument("--no-open", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Port must be 0–65535.")
    app = CommonRoom(args.db)
    server = LocalServer(app, args.port)
    print(f"Treehouse Common Room: {server.origin}", flush=True)
    print("Local only. Ctrl+C shuts down the server. Keys persist only if you opt into Windows Credential Manager.", flush=True)
    if not args.no_open:
        webbrowser.open(server.origin)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.coordinator.running:
            app.action({"action": "stop"})
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
