"""The effects creator's local web server, run by the background service (open it with: gmu creator).

creator.html is only an interface: it edits an effect and asks the service to play or save it.

The server answers on 127.0.0.1 only. Everything except the page itself needs the key that comes after the # of the
address, which the page sends as a header, so other websites can't reach it.
"""
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import effects as fx
import o2mini as m

CLIENT = "Effects creator"
PORT = 47827  # tried first, so a page that's already open still works after the service restarts
PAGE = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "creator.html")
MAX_BODY = 256 * 1024
KEEP_AFTER = 1.0  # seconds without another change before an edit is remembered for the next start


class Creator:
    """mouse, engine and execute(args, client) belong to the service."""

    def __init__(self, mouse, engine, execute):
        self.mouse, self.engine, self.execute = mouse, engine, execute
        self.server = None
        self.lock = threading.Lock()
        self.timer = None
        self.key = hmac.new(m._key(create=True), b"effects creator", hashlib.sha256).hexdigest()

    def url(self):
        """The page's address; starts the server the first time."""
        with self.lock:
            if self.server is None:
                handler = type("CreatorHandler", (Handler,), {"creator": self})
                try:
                    self.server = Server(("127.0.0.1", PORT), handler)
                except OSError:  # something else uses that port: take any free one
                    self.server = Server(("127.0.0.1", 0), handler)
                threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/#{self.key}"

    def close(self):
        with self.lock:
            timer, self.timer = self.timer, None
        if timer:
            timer.cancel()
            self._keep()
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    # ---- requests --------------------------------------------------------------------------------------------
    def playing(self):
        e = self.engine.effect
        return e if self.engine.running and isinstance(e, fx.CustomEffect) else None

    def status(self, req=None):
        e = self.playing()
        out = {"running": e is not None, "phases": e.phases if e else {}, "note": None}
        if not e:
            who = ((m.load_state().get("owners") or {}).get("lighting") or {}).get("client")
            if who and who != CLIENT:
                out["note"] = f"Stopped: the lighting was last changed by {who}."
        return out

    def state(self, req=None):
        try:
            self.mouse.ensure_open()
        except SystemExit:
            pass
        e = self.playing()
        return dict(self.status(), device=m.device_info(self.mouse), effects=fx.load_library(),
                    effect=e.settings if e else None)

    def play(self, req):
        effect = fx.clean_effect(req.get("effect"))
        r = self.execute(["-q", "play", "--json", json.dumps(effect)], CLIENT)
        return dict(self.status(), error=r["error"])

    def update(self, req):
        """Change the effect that is playing. Does nothing once something else has the lighting: only play() takes it."""
        effect = fx.clean_effect(req.get("effect"))
        e = self.playing()
        if e:
            e.update(effect)
            with self.lock:
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(KEEP_AFTER, self._keep)
                self.timer.daemon = True
                self.timer.start()
        return self.status()

    def _keep(self):
        """Remember the edited effect, so it comes back as it is now after a restart."""
        with m.COMMAND_LOCK:
            e = self.playing()
            state = m.load_state()
            if not e or (state.get("live") or {}).get("name") != "custom":
                return
            state.setdefault("owners", {})["lighting"] = {"client": CLIENT, "what": f"Live: {e.settings['name']}",
                                                          "at": time.time()}
            m.set_live(state, m.custom_live(e.settings, client=CLIENT))

    def stop(self, req=None):
        r = self.execute(["-q", "live-stop"], CLIENT) if self.playing() else {"error": None}
        return dict(self.status(), error=r["error"])

    def save(self, req):
        with m.COMMAND_LOCK:
            return self._library_changed(fx.save_to_library(req.get("effect")))

    def delete(self, req):
        with m.COMMAND_LOCK:
            return self._library_changed(fx.delete_from_library(str(req.get("name"))))

    @staticmethod
    def _library_changed(effects):
        """Interfaces watch state.json, so a new time there tells them to read the list of saved effects again."""
        state = m.load_state()
        state["effects_at"] = time.time()
        m.save_state(state)
        return {"effects": effects}


class Handler(BaseHTTPRequestHandler):
    creator = None
    HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
               "X-Frame-Options": "DENY",
               "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                          "connect-src 'self'; base-uri 'none'; form-action 'none'; "
                                          "frame-ancestors 'none'"}

    def log_message(self, *a):
        pass

    def reply(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(data)), **self.HEADERS}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self, routes, read_body):
        host = f"127.0.0.1:{self.server.server_address[1]}"
        sent = self.headers.get("X-Key", "").encode("utf-8", "replace")
        if self.headers.get("Host") != host or not hmac.compare_digest(sent, self.creator.key.encode()):
            self.reply(403, {"error": "not allowed"})
            return
        try:
            req = {}
            if read_body:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= MAX_BODY:
                    raise ValueError("too much data")
                req = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("bad request")
            if self.path not in routes:
                self.reply(404, {"error": "not found"})
                return
            self.reply(200, routes[self.path](req))
        except (ValueError, RecursionError) as e:
            self.reply(400, {"error": str(e)})
        except Exception as e:
            m.log("effects creator\n" + traceback.format_exc())
            self.reply(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        if self.path == "/":
            with open(PAGE, "rb") as f:
                self.reply(200, f.read(), "text/html")
        else:
            self.handle_api({"/api/state": self.creator.state, "/api/tick": self.creator.status}, False)

    def do_POST(self):
        c = self.creator
        self.handle_api({"/api/play": c.play, "/api/update": c.update, "/api/stop": c.stop, "/api/save": c.save,
                         "/api/delete": c.delete}, True)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, reuse would let another program share the port

    def handle_error(self, request, address):
        pass  # the browser closed the connection
