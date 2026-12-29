"""A small web server for the devices and the rides. It never uses the ANT+ stick.

The Pi is slow, so this only sends files. The browser decodes the raw messages, calculates
and draws. See static/app.js.
"""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .devices import FILE

STATIC = Path(__file__).parent / "static"
PAGES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         "/app.js": ("app.js", "text/javascript")}
RIDE = re.compile(r"/rides/([0-9-]+-ride)\.jsonl")


def ride_list(folder):
    """Return the name of each ride and the text of its summary, newest first.

    The text is not parsed here. It is None if the ride did not end normally, or did not end yet.
    """
    rides = []
    for path in sorted(Path(folder).glob("*-ride.jsonl"), reverse=True):
        try:
            summary = path.with_suffix(".json").read_text()
        except OSError:
            summary = None
        rides.append({"name": path.stem, "summary": summary})
    return json.dumps(rides).encode()


def server(folder, live=None, port=8080):
    folder = Path(folder)
    data = {"/live.json": Path(live) if live else folder / "live.json", "/devices.json": folder / FILE}

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def do_GET(self):
            path = self.path.split("?")[0]
            ride = RIDE.fullmatch(path)
            if path in PAGES:
                name, kind = PAGES[path]
                self._file(STATIC / name, kind)
            elif path in data:
                self._file(data[path], "application/json")
            elif path == "/rides.json":
                body = ride_list(folder)
                self._head(200, "application/json", len(body))
                self.wfile.write(body)
            elif ride:
                recording = folder / f"{ride[1]}.jsonl"
                # A ride with a summary has ended, so the browser can keep its copy.
                ended = recording.with_suffix(".json").exists()
                self._file(recording, "text/plain", "max-age=31536000, immutable" if ended else "no-cache")
            else:
                self._head(404, "text/plain", 0)

        def _file(self, path, kind, cache="no-cache"):
            try:
                file = path.open("rb")
            except OSError:
                return self._head(404, "text/plain", 0)
            with file:
                # The file can grow while it is sent. Send only the size that the header gives.
                size = path.stat().st_size
                self._head(200, kind, size, cache, path.stat().st_mtime)
                if size:
                    self.connection.sendfile(file, 0, size)

        def _head(self, status, kind, size, cache="no-cache", changed=None):
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", cache)
            if changed is not None:
                self.send_header("Last-Modified", self.date_time_string(changed))
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src data:; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def log_message(self, *_):
            pass  # The page asks for the live file every few seconds. Do not fill the journal.

    return ThreadingHTTPServer(("", port), Handler)


def serve(folder, live=None, port=8080):
    with server(folder, live, port) as web:
        print(f"The web page is on port {port}. Everybody in the home network can open it.")
        web.serve_forever()
