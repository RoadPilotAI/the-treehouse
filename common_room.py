"""Private localhost control panel for the Treehouse Common Room."""
from __future__ import annotations

import argparse
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from treehouse import AI, MAX_CONTEXT, LiveAdapter, MockAdapter, Room, RoomError
from credentials import CredentialError, credential_store

DEFAULT_DB = Path.home() / ".treehouse2" / "common-room.sqlite3"
WEB = Path(__file__).with_name("web")
DEFAULT_MODELS = {"gpt": "gpt-6.1-terra", "gem": "gemini-3.5-flash-lite"}
PROVIDERS = {"gpt": "OPENAI", "gem": "GEMINI"}
MAX_REQUEST = 64 * 1024


class CommonRoom:
    def __init__(self, path, mock_factory=MockAdapter, live_factory=LiveAdapter, store=None):
        self.path = Path(path).expanduser().resolve()
        self._lock = threading.RLock()
        self.active = None
        self.error = ""
        self.mock_factory = mock_factory
        self.live_factory = live_factory
        self.credentials = {}
        self.models = dict(DEFAULT_MODELS)
        self.store = store if store is not None else credential_store()
        self.remembered = set()
        self.vault_error = ""
        for speaker, prefix in PROVIDERS.items():
            key = os.environ.get(prefix + "_API_KEY", "").strip()
            model = os.environ.get(prefix + "_MODEL", DEFAULT_MODELS[speaker]).strip()
            try:
                saved = self.store.load(speaker)
                if saved:
                    key, model = saved
                    self.remembered.add(speaker)
            except CredentialError as exc:
                self.vault_error = str(exc)
            if key:
                try:
                    live_factory(speaker, key=key, model=model)
                    self.credentials[speaker] = key
                    self.models[speaker] = model
                except RoomError:
                    if speaker in self.remembered:
                        self.vault_error = "A saved connection is invalid; reconfigure that participant."
        Room(self.path).close()

    def state(self):
        with self._lock:
            room = Room(self.path)
            try:
                history = room.history()
                attempts = room.attempts()
                pending = any(a["state"] == "pending" for a in attempts)
                last = history[-1] if history else None
                uncertain = any(a["state"] == "uncertain" and last and a["snapshot"] == last["id"]
                                for a in attempts)
                contexts = {speaker: room.context(speaker) for speaker in AI}
                return {
                    "room": self.path.name,
                    "stopped": room.stopped(),
                    "pending": pending,
                    "uncertain": uncertain,
                    "active": {"speaker": self.active["speaker"], "mode": self.active["mode"],
                               "elapsed": int(time.monotonic()-self.active["started"])}
                              if self.active else None,
                    "error": self.error,
                    "vault_available": self.store.available,
                    "vault_error": self.vault_error,
                    "messages": [{k: row[k] for k in ("id", "speaker", "text", "source", "model", "created")}
                                 for row in history],
                    "participants": {
                        speaker: {"configured": speaker in self.credentials,
                                  "remembered": speaker in self.remembered,
                                  "model": self.models[speaker],
                                  "note": contexts[speaker].memory,
                                  "context_chars": len(contexts[speaker].payload())}
                        for speaker in AI
                    },
                    "last_attempt": {k: attempts[-1][k] for k in ("speaker", "mode", "state", "reason")}
                                    if attempts else None,
                    "max_context": MAX_CONTEXT,
                }
            finally:
                room.close()

    def _worker(self, speaker, adapter, mode):
        room = None
        failure = ""
        try:
            room = Room(self.path)
            room.turn(speaker, adapter, mode)
        except RoomError as exc:
            failure = str(exc)
        except Exception:
            # Never display stack traces or raw provider payloads in the browser.
            failure = "The turn failed locally. Inspect the room status; no automatic retry."
        finally:
            if room:
                room.close()
            with self._lock:
                self.error = failure
                self.active = None

    def action(self, payload):
        """Serialize local operator actions; never hold the lock across a provider request."""
        action = payload.get("action")
        speaker = payload.get("speaker")
        with self._lock:
            if action == "stop":
                room = Room(self.path)
                try:
                    room.stop()
                finally:
                    room.close()
                self.error = ""
                return
            if self.active:
                raise RoomError("Wait for the current turn to settle, or press Stop.")
            if action == "configure":
                if speaker not in AI:
                    raise RoomError("Unknown participant.")
                key = payload.get("key", "")
                model = payload.get("model", "")
                if not isinstance(key, str) or not isinstance(model, str) or len(key) > 2048:
                    raise RoomError("Invalid API configuration.")
                key = key.strip() or self.credentials.get(speaker, "")
                model = model.strip()
                self.live_factory(speaker, key=key, model=model)
                try:
                    if payload.get("remember") is True:
                        self.store.save(speaker, key, model)
                        self.remembered.add(speaker)
                    elif speaker in self.remembered:
                        self.store.delete(speaker)
                        self.remembered.discard(speaker)
                except CredentialError as exc:
                    raise RoomError(str(exc)) from None
                self.credentials[speaker] = key
                self.models[speaker] = model
                self.vault_error = ""
                return
            if action == "disconnect":
                if speaker not in AI:
                    raise RoomError("Unknown participant.")
                try:
                    self.store.delete(speaker)
                except CredentialError as exc:
                    raise RoomError(str(exc)) from None
                self.remembered.discard(speaker)
                self.credentials.pop(speaker, None)
                self.vault_error = ""
                return

            room = Room(self.path)
            try:
                if action == "post":
                    room.post(payload.get("text"))
                elif action == "note":
                    room.note(speaker, payload.get("text"))
                elif action == "resume":
                    room.resume()
                elif action == "abandon":
                    if payload.get("confirm") is not True:
                        raise RoomError("Confirm the prior process is no longer running.")
                    room.stop(abandon=True)
                elif action == "reply":
                    mode = payload.get("mode")
                    if speaker not in AI or mode not in ("mock", "live"):
                        raise RoomError("Unknown participant or mode.")
                    room.assert_open()
                    history = room.history()
                    if not history:
                        raise RoomError("Post an opening message first.")
                    if history[-1]["speaker"] == speaker:
                        raise RoomError("A participant cannot reply to itself.")
                    if any(a["state"] == "uncertain" and a["snapshot"] == history[-1]["id"]
                           for a in room.attempts()):
                        raise RoomError("A previous attempt is uncertain. Post a new human message.")
                    if len(room.context(speaker).payload()) > MAX_CONTEXT:
                        raise RoomError("Context exceeds the prototype limit. Start a new room with approved notes.")
                    if mode == "live":
                        if payload.get("confirm_live") is not True:
                            raise RoomError("Explicit approval is required for a live API request.")
                        if speaker not in self.credentials:
                            raise RoomError("Configure this participant's API key and model first.")
                        adapter = self.live_factory(speaker, key=self.credentials[speaker],
                                                    model=self.models[speaker])
                    else:
                        adapter = self.mock_factory()
                    self.error = ""
                    self.active = {"speaker": speaker, "mode": mode, "started": time.monotonic()}
                    try:
                        threading.Thread(target=self._worker, args=(speaker, adapter, mode),
                                         daemon=True).start()
                    except Exception:
                        self.active = None
                        raise
                else:
                    raise RoomError("Unknown operator action.")
                self.error = ""
            finally:
                room.close()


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
        if app.active:
            app.action({"action": "stop"})
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
