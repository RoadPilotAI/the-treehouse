"""Local, manual ChatGPT-tab workspace. No provider calls or browser automation."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("browser-room.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/browser-room.css": ("browser-room.css", "text/css"),
    "/browser-room.mjs": ("browser-room.mjs", "text/javascript"),
    "/browser-state.mjs": ("browser-state.mjs", "text/javascript"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        if self.path not in ASSETS:
            self.send_error(404)
            return
        name, media = ASSETS[self.path]
        data = (WEB / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'none'; frame-src 'none'; form-action 'none'; "
                         "base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766,
                        help="Use the same port each time to retain browser-local history")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Treehouse Browser Room: {url}\nNo API requests; Ctrl+C stops the local server.", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
