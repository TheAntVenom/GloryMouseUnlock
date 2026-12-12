"""Desktop window for o2mini: lighting, live effects, DPI and profiles.

    python gui.py

A thin interface: every change is sent to the GloryMouseUnlock background service (o2mini.py), the same one the
command line and the Stream Deck plugin use, so all the logic and every safety check stay there. Live effects keep
running after this window closes. Commands run on a worker thread so the window never freezes; a slider sends one
change when you let go of it.

    GloryMouseUnlock.exe --background     just start the service, no window (used for "Start with Windows")
"""
import contextlib
import io
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import types
from tkinter import colorchooser, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import o2mini as m  # noqa: E402
import effects  # noqa: E402

THEMES = {
    "dark": dict(bg="#16171b", panel="#202228", fg="#e8e8ea", dim="#8b8d96", accent="#ff5a1f", warn="#ffb547",
                 error="#ff6b6b", button="#2c2f37", hover="#3a3e48", off="#24262c", edge="#3a3e48"),
    "light": dict(bg="#eeeff2", panel="#ffffff", fg="#1b1c20", dim="#5d606a", accent="#ff6a33", warn="#8a5200",
                  error="#c22a2a", button="#e4e6eb", hover="#d5d8df", off="#f1f2f4", edge="#b9bdc7"),
}
T = types.SimpleNamespace(**THEMES["dark"])  # the colours in use; App.follow_system() switches them


def system_theme():
    """Windows' "Choose your mode" setting for apps."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"  # what Windows itself uses when nothing is set


CLIENT = "GloryMouseUnlock app"  # how this window names itself to the service (see "owners" in o2mini.py)
MINE = "Mine: "  # in the mode list, before the name of an effect saved in the effects creator
POLL_MS = 1200  # how often the window checks for changes made elsewhere

# (label, kind, name): kind "builtin" runs on the mouse itself, "live" is streamed from this PC
MODES = [
    ("Solid colour", "builtin", "solid"),
    ("Breathing (one colour)", "builtin", "breathing-single"),
    ("Breathing", "builtin", "breathing"),
    ("Seamless breathing", "builtin", "seamless-breathing"),
    ("Glorious (rainbow)", "builtin", "glorious"),
    ("Wave", "builtin", "wave"),
    ("Tail", "builtin", "tail"),
    ("Rave", "builtin", "rave"),
    ("Off", "builtin", "off"),
    ("Live: Fire", "live", "fire"),
    ("Live: Candle", "live", "candle"),
    ("Live: Waterfall", "live", "waterfall"),
    ("Live: Ocean", "live", "ocean"),
    ("Live: Twinkle", "live", "twinkle"),
    ("Live: Heartbeat", "live", "heartbeat"),
]
USES_COLOR = {"solid", "breathing-single", "breathing", "rave"} | set(m.LIVE_EFFECTS)
USES_SPEED = {"breathing-single", "breathing", "seamless-breathing", "glorious", "wave", "tail", "rave"} | set(m.LIVE_EFFECTS)


class Worker:
    """Sends commands to the service one at a time off the UI thread. A newer job with the same key replaces an
    older one still waiting, so dragging through many values sends only the last."""

    def __init__(self, app):
        self.app = app
        self.device = None  # from the service's last reply
        self.live_running = False
        self.core_running = False
        self.q = queue.Queue()
        self.pending = {}
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, args, key=None, done=None):
        with self.lock:
            k = key or object()
            fresh = k not in self.pending
            self.pending[k] = (args, done)
        if fresh:
            self.q.put(k)

    def call(self, fn, done=None):
        self.q.put(("fn", fn, done))

    def _loop(self):
        while True:
            item = self.q.get()
            if isinstance(item, tuple) and item and item[0] == "fn":
                _, fn, done = item
                err = self._guard(fn)
            else:
                with self.lock:
                    args, done = self.pending.pop(item)
                err = self._guard(lambda: self._send(["-q", *args]))
            self.app.root.after(0, self.app.after_command, err, done)

    def _send(self, args):
        r = m.service_call({"args": args, "client": CLIENT})
        if r is None:
            if not m.ensure_service():
                raise SystemExit("couldn't start the GloryMouseUnlock service")
            r = m.service_call({"args": args, "client": CLIENT})
            if r is None:
                raise SystemExit("the GloryMouseUnlock service isn't answering")
        self.device, self.live_running = r.get("device"), r.get("live_running", False)
        self.core_running = r.get("core_running", False)
        if not r["ok"]:
            raise SystemExit(r["error"] or "failed")

    @staticmethod
    def _guard(fn):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                fn()
        except SystemExit as e:
            if e.code not in (0, None):
                return str(e.code) if not isinstance(e.code, int) else out.getvalue().strip() or "failed"
        except Exception as e:  # keep the window alive whatever happens
            m.log(f"gui: {type(e).__name__}: {e}")
            return f"{type(e).__name__}: {e}"
        return None


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(m.APP_NAME)
        self.theme = system_theme()
        T.__dict__.update(THEMES[self.theme])
        self.root.resizable(False, False)
        self.updating = False  # true while filling widgets from state, so that doesn't send commands
        self.dragging = False  # a slider is held: don't move it under the cursor
        self.seen = None  # last state shown, to redraw only when something changed
        self.color = "ff0000"
        self._style()
        self._build()
        self._paint()
        self.worker = Worker(self)
        self.status("Looking for the mouse…")
        self.worker.call(self.connect)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # ---- layout ---------------------------------------------------------------------------------------------
    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=T.panel, foreground=T.fg, fieldbackground=T.bg, bordercolor=T.panel, font=("Segoe UI", 10))
        s.configure("TFrame", background=T.panel)
        s.configure("Bg.TFrame", background=T.bg)
        s.configure("TLabel", background=T.panel, foreground=T.fg)
        s.configure("Dim.TLabel", foreground=T.dim)
        s.configure("Head.TLabel", background=T.bg, font=("Segoe UI Semibold", 15))
        s.configure("Sub.TLabel", background=T.bg, foreground=T.dim)
        s.configure("Section.TLabel", font=("Segoe UI Semibold", 11))
        s.configure("TButton", background=T.button, foreground=T.fg, borderwidth=0, padding=(10, 5))
        s.map("TButton", background=[("active", T.hover), ("disabled", T.off)], foreground=[("disabled", T.dim)])
        s.configure("Stage.TButton", padding=(8, 6), width=6)
        s.configure("On.TButton", background=T.accent, foreground="#111", padding=(8, 6), width=6)
        s.map("On.TButton", background=[("active", T.accent)])
        edge = dict(bordercolor=T.edge, lightcolor=T.edge, darkcolor=T.edge)
        s.configure("TEntry", fieldbackground=T.bg, foreground=T.fg, insertcolor=T.fg, padding=4, **edge)
        s.configure("TCombobox", arrowcolor=T.fg, background=T.button, padding=4, **edge)
        s.map("TCombobox", fieldbackground=[("readonly", T.bg)], foreground=[("readonly", T.fg)])
        s.configure("Horizontal.TScale", background=T.panel, troughcolor=T.bg)
        s.configure("Bg.TCheckbutton", background=T.bg, foreground=T.dim, indicatorbackground=T.panel, indicatorforeground=T.accent)
        s.map("Bg.TCheckbutton", background=[("active", T.bg)], indicatorbackground=[("selected", T.panel)])

    def _paint(self):
        """Colours that ttk styles don't reach: the window itself, its title bar, the swatch and open drop-down lists."""
        self.root.configure(bg=T.bg)
        self.swatch.configure(highlightbackground=T.edge, bg=T.panel)
        for box in (self.mode_box, self.poll_box):
            popdown = self.root.tk.call("ttk::combobox::PopdownWindow", box)
            self.root.tk.call(f"{popdown}.f.l", "configure", "-background", T.bg, "-foreground", T.fg,
                              "-selectbackground", T.accent, "-selectforeground", "#111")
        try:
            import ctypes
            self.root.update_idletasks()
            frame = ctypes.windll.user32.GetParent(self.root.winfo_id())
            dark = ctypes.c_int(self.theme == "dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(dark), 4)  # dark title bar
        except (OSError, AttributeError):
            pass  # older Windows: the title bar stays as it is

    def follow_system(self):
        """Switch colours when Windows switches between light and dark."""
        now = system_theme()
        if now == self.theme:
            return
        self.theme = now
        T.__dict__.update(THEMES[now])
        self._style()
        self._paint()
        self.status(self.status_label.cget("text"), self.status_error)
        self.owner_label.configure(foreground=T.dim)
        self.seen = None  # the next refresh redraws the rest, such as a warning's own colour

    def _panel(self, parent, title):
        outer = ttk.Frame(parent, padding=14)
        outer.pack(fill="x", pady=(0, 10))
        ttk.Label(outer, text=title, style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        return outer

    def _build(self):
        wrap = ttk.Frame(self.root, style="Bg.TFrame", padding=16)
        wrap.pack(fill="both")

        top = ttk.Frame(wrap, style="Bg.TFrame")
        top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text=m.APP_NAME, style="Head.TLabel").pack(side="left")
        self.profile_var = tk.IntVar(value=1)
        pf = ttk.Frame(top, style="Bg.TFrame")
        pf.pack(side="right")
        ttk.Label(pf, text="Profile", style="Sub.TLabel").pack(side="left", padx=(0, 6))
        self.profile_buttons = []
        for i in (1, 2, 3):
            b = ttk.Button(pf, text=str(i), width=3, command=lambda i=i: self.cmd(["profile", str(i)], "profile"))
            b.pack(side="left", padx=2)
            self.profile_buttons.append(b)
        self.device_label = ttk.Label(wrap, text="", style="Sub.TLabel")
        self.device_label.pack(anchor="w", pady=(0, 6))
        self.owner_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=460, justify="left")
        self.owner_label.pack(anchor="w", pady=(0, 10))

        # lighting
        p = self._panel(wrap, "Lighting")
        row = ttk.Frame(p)
        row.pack(fill="x")
        self.mode_var = tk.StringVar(value=MODES[0][0])
        self.mode_box = ttk.Combobox(row, textvariable=self.mode_var, values=[x[0] for x in MODES], state="readonly", width=24)
        self.mode_box.pack(side="left")
        self.mode_box.bind("<<ComboboxSelected>>", lambda e: self.apply_lighting())
        self.swatch = tk.Canvas(row, width=34, height=28, highlightthickness=1, highlightbackground=T.edge, cursor="hand2")
        self.swatch.pack(side="left", padx=(10, 4))
        self.swatch.bind("<Button-1>", lambda e: self.pick_color())
        self.hex_var = tk.StringVar(value="#ff0000")
        hx = ttk.Entry(row, textvariable=self.hex_var, width=9)
        hx.pack(side="left")
        hx.bind("<Return>", lambda e: self.set_hex())
        hx.bind("<FocusOut>", lambda e: self.set_hex())
        self.dropper = ttk.Button(row, text="Read from mouse", command=self.capture)
        self.dropper.pack(side="right")

        self.creator_button = ttk.Button(p, text="Effects creator…", command=self.open_creator)
        self.creator_button.pack(anchor="w", pady=(10, 0))

        self.bright_var = tk.IntVar(value=100)
        self.speed_var = tk.IntVar(value=50)
        self.bright_scale = self._slider(p, "Brightness", self.bright_var, self.apply_brightness)
        self.speed_scale = self._slider(p, "Speed", self.speed_var, self.apply_lighting)
        self.live_note = ttk.Label(p, text="", style="Dim.TLabel", wraplength=420, justify="left")
        self.live_note.pack(anchor="w", pady=(6, 0))

        # DPI
        p = self._panel(wrap, "DPI")
        self.stage_row = ttk.Frame(p)
        self.stage_row.pack(fill="x")
        er = ttk.Frame(p)
        er.pack(fill="x", pady=(10, 0))
        ttk.Label(er, text="Stages", style="Dim.TLabel").pack(side="left")
        self.stages_var = tk.StringVar()
        se = ttk.Entry(er, textvariable=self.stages_var, width=30)
        se.pack(side="left", padx=8)
        se.bind("<Return>", lambda e: self.set_stages())
        ttk.Button(er, text="Set", command=self.set_stages).pack(side="left")
        pr = ttk.Frame(p)
        pr.pack(fill="x", pady=(10, 0))
        ttk.Label(pr, text="Polling rate", style="Dim.TLabel").pack(side="left")
        self.poll_var = tk.StringVar()
        self.poll_box = ttk.Combobox(pr, textvariable=self.poll_var, values=[f"{h} Hz" for h in sorted(m.POLLING)], state="readonly", width=9)
        self.poll_box.pack(side="left", padx=8)
        self.poll_box.bind("<<ComboboxSelected>>", lambda e: self.cmd(["polling", self.poll_var.get().split()[0]], "polling"))

        self.autostart_var = tk.BooleanVar(value=bool(m.get_autostart()))
        ttk.Checkbutton(wrap, text="Start with Windows (brings live effects back after a restart)",
                        variable=self.autostart_var, command=self.toggle_autostart,
                        style="Bg.TCheckbutton").pack(anchor="w", pady=(0, 8))
        self.status_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=460, justify="left")
        self.status_label.pack(anchor="w")

    def _slider(self, parent, label, var, on_release):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text=label, width=11, style="Dim.TLabel").pack(side="left")
        sc = ttk.Scale(row, from_=0, to=100, orient="horizontal", length=300,
                       command=lambda v: var.set(round(float(v))))
        sc.pack(side="left", padx=6)
        val = ttk.Label(row, textvariable=var, width=4)
        val.pack(side="left")
        sc.bind("<ButtonPress-1>", lambda e: setattr(self, "dragging", True))
        sc.bind("<ButtonRelease-1>", lambda e: (setattr(self, "dragging", False), on_release()))
        sc.bind("<KeyRelease>", lambda e: on_release())
        sc.var = var
        return sc

    # ---- actions --------------------------------------------------------------------------------------------
    def mode(self):
        label = self.mode_var.get()
        return next((x for x in MODES if x[0] == label), (label, "custom", label.removeprefix(MINE)))

    def open_creator(self):
        self.status("Opening the effects creator in your browser…")
        self.worker.call(m.open_creator)

    @staticmethod
    def saved_effects():
        try:
            return sorted(effects.load_library(), key=str.lower)
        except (OSError, ValueError, AttributeError):  # unreadable file: the rest of the window still works
            return []

    def cmd(self, args, key=None):
        self.status("…")
        self.worker.submit(args, key)

    def apply_lighting(self):
        if self.updating:
            return
        _, kind, name = self.mode()
        c, b, sp = self.color, str(self.bright_var.get()), str(self.speed_var.get())
        if kind == "custom":
            if name in self.saved_effects():  # its colours and speed are set in the effects creator
                self.cmd(["play", "--", name], "lighting")
        elif kind == "live":
            self.cmd(["live", name, "--color", c, "--speed", sp, "--brightness", b], "lighting")
        elif name == "off":
            self.cmd(["off"], "lighting")
        elif name == "solid":
            self.cmd(["color", c, "--brightness", b], "lighting")
        else:
            args = ["effect", name, "--speed", sp, "--brightness", b]
            if name in USES_COLOR:
                args += ["--colors", c]
            self.cmd(args, "lighting")

    def apply_brightness(self):
        if self.updating:
            return
        if self.mode()[2] == "off":
            return
        self.cmd(["brightness", str(self.bright_var.get())], "lighting")

    def pick_color(self):
        rgb, hx = colorchooser.askcolor(color="#" + self.color, parent=self.root, title="Lighting colour")
        if hx:
            self.color = hx.lstrip("#").lower()
            self.show_color()
            self.apply_lighting()

    def set_hex(self):
        v = self.hex_var.get().strip().lstrip("#").lower()
        if len(v) == 6 and all(ch in "0123456789abcdef" for ch in v) and v != self.color:
            self.color = v
            self.show_color()
            self.apply_lighting()
        else:
            self.show_color()

    def capture(self):
        self.cmd(["capture"], "capture")

    def set_stages(self):
        vals = self.stages_var.get().replace(",", " ").split()
        if vals:
            self.cmd(["dpi-stages", *vals], "stages")

    # ---- state → widgets ------------------------------------------------------------------------------------
    def after_command(self, err, done=None):
        self.refresh(force=done is None)
        if err:
            self.status(err, error=True)
        if done:
            done()

    def poll(self):
        """Pick up changes made by the Stream Deck, the command line or outside GloryMouseUnlock."""
        self.follow_system()
        if self.worker.q.empty() and not self.dragging:
            self.worker.call(lambda: self.worker._send([]), lambda: None)
        self.root.after(POLL_MS, self.poll)

    def show_owner(self, state):
        own = (state.get("owners") or {}).get("lighting")
        live = state.get("live") if self.worker.live_running else None
        if live:
            who = live.get("client") or (own or {}).get("client")
            text = f"Lighting: Live {live.get('title') or live['name'].title()}, from {self.client_label(who)}"
        elif own:
            text = f"Lighting: {own['what']}, set by {self.client_label(own['client'])}"
        else:
            text = ""
        warn = False
        if self.worker.core_running:
            text += ("\n" if text else "") + "Glorious Core is open and may overwrite changes made here. Close it to avoid surprises."
            warn = True
        elif own and own["client"] in ("Glorious Core", m.OUTSIDE) and time.time() - own["at"] < 600:
            warn = True
        self.owner_label.configure(text=text, foreground=T.warn if warn else T.dim)

    @staticmethod
    def client_label(who):
        return "this window" if who == CLIENT else (who or "unknown")

    def refresh(self, force=False):
        try:
            state = m.load_state()
        except Exception as e:
            self.status(f"could not read settings: {e}", error=True)
            return
        sig = (json.dumps(state, sort_keys=True), self.worker.live_running, self.worker.core_running,
               json.dumps(self.worker.device, sort_keys=True))
        try:
            busy = isinstance(self.root.focus_get(), ttk.Entry)
        except KeyError:  # tkinter can't name an open drop-down list: one is open, so leave it alone
            busy = True
        if not force and (sig == self.seen or self.dragging or busy):
            return
        self.seen = sig
        self.show_owner(state)
        dev = self.worker.device
        self.updating = True
        try:
            if dev:
                tag = "tested" if dev["tested"] else "untested: settings, DPI and buttons only"
                self.device_label.configure(text=f"{dev['name']}  ·  {tag}")
                if force:
                    self.status("Ready")
            else:
                self.device_label.configure(text="No supported mouse found. Plug it in by cable.")
            live_ok = bool(dev and dev.get("live"))
            labels = [x[0] for x in MODES if x[1] == "builtin" or live_ok]
            if live_ok:
                labels += [MINE + n for n in self.saved_effects()]
            self.mode_box.configure(values=labels)
            self.dropper.configure(state="normal" if dev and dev.get("readback") else "disabled")

            active = state.get("active_profile", 1)
            for i, b in enumerate(self.profile_buttons, 1):
                b.configure(style="On.TButton" if i == active else "TButton", width=3)
            prof = state["profiles"][str(active)]
            live = state.get("live")
            lt = prof["lighting"]
            if live and self.worker.live_running:
                if live["name"] == "custom":
                    self.mode_var.set(MINE + live.get("title", "effect"))
                else:
                    self.mode_var.set(next(x[0] for x in MODES if x[1] == "live" and x[2] == live["name"]))
                    self.color = live["color"]
                self.bright_var.set(live["brightness"])
                self.speed_var.set(live["speed"])
                self.live_note.configure(text="Live effects run in the background, even after this window closes, "
                                              "and change nothing saved on the mouse.")
            else:
                self.mode_var.set(next((x[0] for x in MODES if x[1] == "builtin" and x[2] == lt["effect"]), MODES[0][0]))
                if lt.get("colors"):
                    self.color = lt["colors"][0]
                self.bright_var.set(lt.get("brightness", 100))
                self.speed_var.set(lt.get("speed", 50))
                self.live_note.configure(text="")
            self.bright_scale.set(self.bright_var.get())
            self.speed_scale.set(self.speed_var.get())
            name = self.mode()[2]
            self.speed_scale.state(["!disabled"] if name in USES_SPEED else ["disabled"])
            self.show_color(dim=name not in USES_COLOR)

            perf = prof["performance"]
            for w in self.stage_row.winfo_children():
                w.destroy()
            for i, st in enumerate(perf["stages"], 1):
                ttk.Button(self.stage_row, text=str(st["dpi"]),
                           style="On.TButton" if i == perf["stage"] else "Stage.TButton",
                           command=lambda i=i: self.cmd(["dpi-stage", str(i)], "dpi")).pack(side="left", padx=(0, 6))
            self.stages_var.set(" ".join(str(s["dpi"]) for s in perf["stages"]))
            self.poll_var.set(f"{perf['polling']} Hz")
        finally:
            self.updating = False

    def show_color(self, dim=False):
        self.hex_var.set("#" + self.color)
        self.swatch.delete("all")
        self.swatch.create_rectangle(0, 0, 40, 40, fill="#" + self.color, outline="")
        if dim:
            self.swatch.create_line(0, 28, 34, 0, fill="#888", width=2)

    def status(self, text, error=False):
        self.status_error = error
        self.status_label.configure(text=text, foreground=T.error if error else T.dim)

    def connect(self):
        if not m.ensure_service():
            raise SystemExit("couldn't start the GloryMouseUnlock service")
        for _ in range(15):  # the service may still be looking for the mouse
            self.worker._send([])
            if self.worker.device:
                return
            time.sleep(0.4)

    def toggle_autostart(self):
        try:
            m.set_autostart(self.autostart_var.get())
        except OSError as e:
            self.status(f"couldn't change the start-up setting: {e}", error=True)
        self.autostart_var.set(bool(m.get_autostart()))

    def close(self):
        self.root.destroy()  # the service, and any live effect, keeps running

    def run(self):
        self.refresh(force=True)
        self.root.after(POLL_MS, self.poll)
        self.root.mainloop()


def main():
    m.register_install()
    if "--background" in sys.argv[1:]:
        m.service()
        return
    App().run()


if __name__ == "__main__":
    main()
