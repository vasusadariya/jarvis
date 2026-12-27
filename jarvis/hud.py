"""Feeds Jarvis's display. A tiny web server on this Mac only, behind a secret address."""
import json
import queue
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import ROOT

PAGE = ROOT / "hud" / "index.html"
PORT = 8765


class Bus:
    """Everything the display shows goes through here. Does nothing until start()."""

    def __init__(self):
        self.url = ""
        self._viewers = []
        self._lock = threading.Lock()
        self._latest = {}  # last value of the lasting kinds, for a window that opens later
        self._shot, self._shot_at = b"", 0.0
        self._server = None

    @property
    def watched(self):
        return bool(self._viewers)

    def emit(self, kind, **data):
        if not self._server:
            return
        if kind in ("state", "stats", "agenda", "weather", "tasks"):
            self._latest[kind] = data
        line = json.dumps({"kind": kind, **data})
        with self._lock:
            for q in self._viewers:
                try:
                    q.put_nowait(line)
                except queue.Full:
                    pass  # a frozen window must never slow Jarvis down

    def level(self, source, loudness):
        """Loudness from 0 to 1, for the waveform."""
        if self._viewers:
            self.emit("level", source=source, value=round(float(min(1, loudness)), 3))

    def picture(self, jpeg):
        self._shot, self._shot_at = jpeg, time.time()
        self.emit("scan", id=secrets.token_hex(4))

    def start(self, token_file):
        """Returns True if the display is available."""
        if self._server:
            return True
        token_file.parent.mkdir(parents=True, exist_ok=True)
        if not token_file.exists():  # kept between runs, so a window left open can reconnect
            token_file.write_text(secrets.token_urlsafe(24))
            token_file.chmod(0o600)
        base = "/" + token_file.read_text().strip()
        bus = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, kind, code=200):
                self.send_response(code)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(body)))
                self.send_header("cache-control", "no-store")
                self.send_header("referrer-policy", "no-referrer")
                self.send_header("x-frame-options", "DENY")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                host = self.headers.get("host", "")
                # The secret path keeps out other programs, and the host check stops web pages from tunnelling in.
                if host.split(":")[0] != "127.0.0.1" or not path.startswith(base + "/"):
                    return self._send(b"no", "text/plain", 404)
                what = path[len(base) + 1:]
                if what == "":
                    return self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
                if what == "shot.jpg" and time.time() - bus._shot_at < 30:
                    return self._send(bus._shot, "image/jpeg")
                if what == "live":
                    return self._live()
                return self._send(b"no", "text/plain", 404)

            def _live(self):
                q = queue.Queue(300)
                with bus._lock:
                    bus._viewers.append(q)
                try:
                    self.send_response(200)
                    self.send_header("content-type", "text/event-stream")
                    self.send_header("cache-control", "no-store")
                    self.end_headers()
                    for kind, data in list(bus._latest.items()):
                        self.wfile.write(f"data: {json.dumps({'kind': kind, **data})}\n\n".encode())
                    self.wfile.flush()
                    while True:
                        try:
                            self.wfile.write(f"data: {q.get(timeout=5)}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": still here\n\n")
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    with bus._lock:
                        bus._viewers.remove(q)

        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:
            return False  # most likely a second Jarvis is running
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{PORT}{base}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return True

    def show(self):
        """Open the display in a Chrome window of its own, or in the default browser."""
        if not self.url:
            return False
        if sys.platform == "darwin":
            args = ["open", "-na", "Google Chrome", "--args", f"--app={self.url}", "--window-size=1280,800"]
            if subprocess.run(args, capture_output=True).returncode:
                subprocess.run(["open", self.url], capture_output=True)
        return True

    def stop(self):
        if self._server:
            self.emit("state", value="offline")
            time.sleep(0.3)
            self._server.shutdown()
            self._server.server_close()
            self._server, self.url, self._latest = None, "", {}


bus = Bus()


def telemetry(box, city):
    """Keep the side panels fresh. Runs in the background for as long as Jarvis does."""
    import psutil

    from . import tools
    weather_at, net = 0.0, psutil.net_io_counters()
    psutil.cpu_percent()
    while True:
        time.sleep(2)
        try:
            now = psutil.net_io_counters()
            battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            bus.emit("stats", cpu=psutil.cpu_percent(), memory=psutil.virtual_memory().percent,
                     disk=psutil.disk_usage("/").percent, down=max(0, now.bytes_recv - net.bytes_recv) / 2,
                     up=max(0, now.bytes_sent - net.bytes_sent) / 2,
                     battery=battery and round(battery.percent), charging=bool(battery and battery.power_plugged))
            net = now
            bus.emit("agenda", items=[{"text": t, "due": d.isoformat(), "repeat": r}
                                      for _, t, d, r in (box.reminders.all()[:5] if box.reminders else [])])
            if city and time.time() - weather_at > 900:
                weather_at = time.time()
                p, w = tools.fetch_weather(city)
                bus.emit("weather", place=p["name"], temp=round(w["current"]["temperature_2m"]),
                         sky=tools.WEATHER.get(w["current"]["weather_code"], ""),
                         high=round(w["daily"]["temperature_2m_max"][0]), low=round(w["daily"]["temperature_2m_min"][0]))
        except Exception:  # the display is a nicety and must never take Jarvis down
            continue
