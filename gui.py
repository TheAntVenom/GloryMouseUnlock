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
import math
import os
import queue
import struct
import sys
import threading
import time
import tkinter as tk
import types
import zlib
from tkinter import colorchooser, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import o2mini as m  # noqa: E402
import effects  # noqa: E402

THEMES = {
    "dark": dict(bg="#16171b", panel="#202228", fg="#e8e8ea", dim="#8b8d96", accent="#ff5a1f", warn="#ffb547",
                 error="#ff6b6b", button="#2c2f37", hover="#3a3e48", off="#24262c", edge="#3a3e48", track="#3a3e48", idle="#5b5f6b"),
    "light": dict(bg="#eeeff2", panel="#ffffff", fg="#1b1c20", dim="#5d606a", accent="#ff6a33", warn="#8a5200",
                  error="#c22a2a", button="#e4e6eb", hover="#d5d8df", off="#f1f2f4", edge="#b9bdc7", track="#d3d6de", idle="#b3b7c2"),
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
    ("Solid color", "builtin", "solid"),
    ("Breathing (one color)", "builtin", "breathing-single"),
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


def picture(width, height, ink, fine=4):
    """A smooth-edged image with transparency: ink(x, y) gives the "#rrggbb" at a point, or None. (Tk's own shapes have
    jagged edges.)"""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            hits = [c for c in (ink(x + (i + .5) / fine, y + (j + .5) / fine) for j in range(fine) for i in range(fine)) if c]
            rgb = [bytes.fromhex(c[1:]) for c in hits] or [b"\0\0\0"]
            rows += bytes(sum(c[k] for c in rgb) // len(rgb) for k in range(3)) + bytes([255 * len(hits) // fine ** 2])
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    return tk.PhotoImage(data=b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


def box(x, y, left, top, right, bottom, r):
    """Is the point inside this rectangle with rounded corners?"""
    if not (left <= x <= right and top <= y <= bottom):
        return False
    dx, dy = max(left + r - x, x - right + r, 0), max(top + r - y, y - bottom + r, 0)
    return dx * dx + dy * dy <= r * r


def disc(size, color, ring=None):
    c = size / 2
    return picture(size, size, lambda x, y: (color if math.hypot(x - c, y - c) <= c - (2 if ring else 0) else
                                             ring if math.hypot(x - c, y - c) <= c else None))


def tick_box(on, focus):
    """The check box picture, with some space to its right."""
    def ink(x, y):
        if not box(x, y, 0, 0, 16, 16, 4):
            return None
        if on:
            for (ax, ay), (bx, by) in (((4, 8.2), (7, 11.2)), ((7, 11.2), (12.2, 5))):  # the two strokes of the tick
                t = max(0, min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)))
                if math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)) <= 1.1:
                    return "#111111"
            return T.accent
        return T.panel if box(x, y, 1.2, 1.2, 14.8, 14.8, 3) else T.fg if focus else T.idle
    return picture(24, 16, ink)


def window_icon():
    """A small mouse with lit sides, like the lights it controls."""
    def ink(x, y):
        if box(x, y, 29.5, 13, 34.5, 25, 2.5):
            return "#ff5a1f"
        if box(x, y, 14, 4, 50, 60, 18):
            return "#ff5a1f" if 20 < y < 48 and not 19 < x < 45 else "#4a4d58"
        return "#ffffff" if box(x, y, 12, 2, 52, 62, 20) else None
    return picture(64, 64, ink, fine=3)


class Slider(tk.Canvas):
    """A 0-100 slider. Runs `done` once a change is finished: on letting go of the mouse, or on each arrow-key step."""
    HEIGHT, KNOB, LINE = 22, 16, 6

    def __init__(self, parent, var, done, dragging):
        super().__init__(parent, height=self.HEIGHT, width=10, highlightthickness=0, takefocus=True, cursor="hand2")
        self.var, self.done, self.dragging, self.enabled, self.start = var, done, dragging, True, None
        self.focused = False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<FocusIn>", lambda e: self.focus_changed(True))
        self.bind("<FocusOut>", lambda e: self.focus_changed(False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", lambda e: self.start is not None and self.move(e.x))
        self.bind("<ButtonRelease-1>", self.release)
        for key, step in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1), ("Prior", 10), ("Next", -10)):
            self.bind(f"<{key}>", lambda e, step=step: self.nudge(step))

    def paint(self):
        """Pictures in the current theme's colours."""
        self.configure(bg=T.panel)
        self.images = {"knob": disc(self.KNOB, T.accent), "focus": disc(self.KNOB, T.accent, T.fg), "idle": disc(self.KNOB, T.idle),
                       "track": disc(self.LINE, T.track), "fill": disc(self.LINE, T.accent)}
        self.draw()

    def focus_changed(self, on):
        self.focused = on
        self.draw()

    def enable(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow", takefocus=on)
        self.draw()

    def draw(self):
        if not hasattr(self, "images"):
            return
        self.delete("all")
        w, mid, half, k = self.winfo_width(), self.HEIGHT // 2, self.LINE // 2, self.KNOB // 2
        x = k + round((w - 2 * k) * self.var.get() / 100)
        lit = self.enabled
        self.create_rectangle(x, mid - half, w - half - 1, mid + half, fill=T.track, width=0)
        self.create_image(w - half - 1, mid, image=self.images["track"])
        self.create_image(half, mid, image=self.images["fill" if lit else "track"])
        self.create_rectangle(half, mid - half, x, mid + half, fill=T.accent if lit else T.track, width=0)
        if lit:
            self.create_image(x, mid, image=self.images["focus" if self.focused else "knob"])

    def move(self, x):
        k = self.KNOB // 2
        self.var.set(max(0, min(100, round((x - k) * 100 / max(1, self.winfo_width() - 2 * k)))))
        self.draw()

    def press(self, e):
        if self.enabled:
            self.start = self.var.get()
            self.dragging(True)
            self.move(e.x)

    def release(self, e):
        if self.start is None:
            return
        before, self.start = self.start, None
        self.dragging(False)
        self.draw()
        if self.var.get() != before:
            self.done()

    def nudge(self, step):
        value = max(0, min(100, self.var.get() + step))
        if self.enabled and value != self.var.get():
            self.var.set(value)
            self.draw()
            self.done()


FONT = ("Segoe UI", 10)
READY = "Ready"
READY_LIVE = "Ready. This effect keeps playing after you close the window."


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
        self.uses_color = True
        self.images = {}
        self.icon = window_icon()
        self.root.iconphoto(True, self.icon)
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
        s.configure(".", background=T.panel, foreground=T.fg, fieldbackground=T.bg, bordercolor=T.panel, font=FONT)
        s.configure("TFrame", background=T.panel)
        s.configure("Bg.TFrame", background=T.bg)
        s.configure("TLabel", background=T.panel, foreground=T.fg)
        s.configure("Dim.TLabel", foreground=T.dim)
        s.configure("Head.TLabel", background=T.bg, font=("Segoe UI Semibold", 15))
        s.configure("Sub.TLabel", background=T.bg, foreground=T.dim)
        s.configure("Section.TLabel", font=("Segoe UI Semibold", 11))
        s.configure("TButton", background=T.button, foreground=T.fg, borderwidth=0, padding=(10, 5), anchor="center")
        s.map("TButton", background=[("active", T.hover), ("disabled", T.off)], foreground=[("disabled", T.dim)])
        s.configure("Choice.TButton", padding=(4, 5))  # profiles and DPI stages; On.* is the one in use
        s.configure("On.Choice.TButton", background=T.accent, foreground="#111")
        s.map("On.Choice.TButton", background=[("active", T.accent)])
        edge = dict(bordercolor=T.edge, lightcolor=T.edge, darkcolor=T.edge)
        s.configure("TEntry", fieldbackground=T.bg, foreground=T.fg, insertcolor=T.fg, padding=5, **edge)
        s.map("TEntry", fieldbackground=[("disabled", T.panel)], foreground=[("disabled", T.dim)])
        s.configure("TCombobox", arrowcolor=T.fg, background=T.button, padding=5, **edge)
        s.map("TCombobox", background=[("pressed", T.hover), ("active", T.hover)], fieldbackground=[("readonly", T.bg)], foreground=[("readonly", T.fg)],
              selectbackground=[("readonly", T.bg)], selectforeground=[("readonly", T.fg)])
        s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"})]})])  # in long drop-down lists; no arrows
        s.configure("Vertical.TScrollbar", background=T.idle, troughcolor=T.bg, bordercolor=T.bg, lightcolor=T.idle,
                    darkcolor=T.idle, gripcount=0, arrowsize=11)
        s.map("Vertical.TScrollbar", background=[("active", T.dim)], lightcolor=[("active", T.dim)], darkcolor=[("active", T.dim)])
        s.configure("Bg.TCheckbutton", background=T.bg, foreground=T.dim)
        s.map("Bg.TCheckbutton", background=[("active", T.bg)], foreground=[("focus", T.fg)])
        ticks = {(on, focus): tick_box(on, focus) for on in (False, True) for focus in (False, True)}
        if not self.images:
            self.images = ticks
            s.element_create("Tick.indicator", "image", ticks[False, False], ("selected", "focus", ticks[True, True]),
                             ("selected", ticks[True, False]), ("focus", ticks[False, True]))
        else:
            for key, image in ticks.items():  # the style keeps using the same images: give them the new pictures
                self.images[key].configure(data=image.cget("data"))
        s.layout("Bg.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Tick.indicator", {"side": "left", "sticky": ""}), ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])

    def _paint(self):
        """Colours that ttk styles don't reach: the window itself, its title bar, the swatch and the sliders."""
        self.root.configure(bg=T.bg)
        self.swatch.configure(highlightbackground=T.edge, bg=T.panel)
        self.bright_scale.paint()
        self.speed_scale.paint()
        try:
            import ctypes
            self.root.update_idletasks()
            frame = ctypes.windll.user32.GetParent(self.root.winfo_id())
            dark = ctypes.c_int(self.theme == "dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(dark), 4)  # dark title bar
        except (OSError, AttributeError):
            pass  # older Windows: the title bar stays as it is

    def _paint_list(self, combobox):
        """Colours of a drop-down list, set just before it opens (asking for it any earlier would create it and can
        leave the keyboard focus inside a hidden list)."""
        popdown = self.root.tk.call("ttk::combobox::PopdownWindow", combobox)
        self.root.tk.call(f"{popdown}.f.l", "configure", "-background", T.bg, "-foreground", T.fg,
                          "-selectbackground", T.accent, "-selectforeground", "#111", "-borderwidth", 0, "-font", FONT)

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
        """A titled box whose rows share three columns: label, control, button."""
        outer = ttk.Frame(parent, padding=(14, 12, 14, 14))
        outer.pack(fill="x", pady=(0, 10))
        ttk.Label(outer, text=title, style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 2))
        outer.columnconfigure(0, minsize=88)
        outer.columnconfigure(1, weight=1)
        outer.columnconfigure(2, minsize=136)
        return outer

    @staticmethod
    def _row(panel, row, label, control, button=None):
        ttk.Label(panel, text=label, style="Dim.TLabel").grid(row=row, column=0, sticky="w", pady=(8, 0))
        control.grid(row=row, column=1, columnspan=1 if button else 2, sticky="ew", pady=(8, 0))
        if button:
            button.grid(row=row, column=2, sticky="ew", padx=(8, 0), pady=(8, 0))

    def _build(self):
        wrap = ttk.Frame(self.root, style="Bg.TFrame", padding=16)
        wrap.pack(fill="both")

        top = ttk.Frame(wrap, style="Bg.TFrame")
        top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text=m.APP_NAME, style="Head.TLabel").pack(side="left")
        self.profile_var = tk.IntVar(value=1)
        pf = ttk.Frame(top, style="Bg.TFrame")
        pf.pack(side="right")
        ttk.Label(pf, text="Profile", style="Sub.TLabel").pack(side="left", padx=(0, 4))
        self.profile_buttons = []
        for i in (1, 2, 3):
            b = ttk.Button(pf, text=str(i), width=4, style="Choice.TButton", command=lambda i=i: self.cmd(["profile", str(i)], "profile"))
            b.pack(side="left", padx=(4, 0))
            self.profile_buttons.append(b)
        self.device_label = ttk.Label(wrap, text="", style="Sub.TLabel")
        self.device_label.pack(anchor="w", pady=(0, 2))
        self.owner_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=400, justify="left")
        self.owner_label.pack(anchor="w", pady=(0, 10))

        # lighting
        p = self._panel(wrap, "Lighting")
        self.mode_var = tk.StringVar(value=MODES[0][0])
        self.mode_box = ttk.Combobox(p, font=FONT, height=14, textvariable=self.mode_var, values=[x[0] for x in MODES], state="readonly", width=20)
        self.mode_box.configure(postcommand=lambda: self._paint_list(self.mode_box))
        self.mode_box.bind("<<ComboboxSelected>>", lambda e: (self.root.focus_set(), self.apply_lighting()))
        self.creator_button = ttk.Button(p, text="Effects creator…", command=self.open_creator)
        self._row(p, 1, "Effect", self.mode_box, self.creator_button)

        row = ttk.Frame(p)
        self.swatch = tk.Canvas(row, width=44, height=27, highlightthickness=1, highlightbackground=T.edge, cursor="hand2")
        self.swatch.pack(side="left", padx=(0, 8))
        self.swatch.bind("<Button-1>", lambda e: self.pick_color())
        self.hex_var = tk.StringVar(value="#ff0000")
        self.hex_box = ttk.Entry(row, font=FONT, textvariable=self.hex_var, width=10)
        self.hex_box.pack(side="left", fill="x", expand=True)
        self.hex_box.bind("<Return>", lambda e: self.set_hex())
        self.hex_box.bind("<FocusOut>", lambda e: self.set_hex())
        self.dropper = ttk.Button(p, text="Read from mouse", command=self.capture)
        self._row(p, 2, "Color", row, self.dropper)

        self.bright_var = tk.IntVar(value=100)
        self.speed_var = tk.IntVar(value=50)
        self.bright_scale = self._slider(p, 3, "Brightness", self.bright_var, self.apply_brightness)
        self.speed_scale = self._slider(p, 4, "Speed", self.speed_var, self.apply_lighting)

        # DPI
        p = self._panel(wrap, "DPI")
        self.stage_row = ttk.Frame(p)
        self._row(p, 1, "Stage", self.stage_row)
        self.stages_var = tk.StringVar()
        se = ttk.Entry(p, font=FONT, textvariable=self.stages_var, width=20)
        se.bind("<Return>", lambda e: self.set_stages())
        self._row(p, 2, "All stages", se, ttk.Button(p, text="Set", command=self.set_stages))
        self.poll_var = tk.StringVar()
        self.poll_box = ttk.Combobox(p, font=FONT, textvariable=self.poll_var, values=[f"{h} Hz" for h in sorted(m.POLLING)], state="readonly", width=9)
        self.poll_box.configure(postcommand=lambda: self._paint_list(self.poll_box))
        self.poll_box.bind("<<ComboboxSelected>>", lambda e: (
            self.root.focus_set(), self.cmd(["polling", self.poll_var.get().split()[0]], "polling")))
        self._row(p, 3, "Polling rate", self.poll_box)

        self.autostart_var = tk.BooleanVar(value=bool(m.get_autostart()))
        ttk.Checkbutton(wrap, text="Start with Windows (brings live effects back after a restart)",
                        variable=self.autostart_var, command=self.toggle_autostart,
                        style="Bg.TCheckbutton").pack(anchor="w", pady=(0, 8))
        self.status_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=400, justify="left")
        self.status_label.pack(anchor="w")

    def _slider(self, panel, row, label, var, done):
        frame = ttk.Frame(panel)
        slider = Slider(frame, var, done, lambda on: setattr(self, "dragging", on))
        value = ttk.Label(frame, width=5, anchor="e")
        value.pack(side="right")
        slider.pack(side="left", fill="x", expand=True)
        slider.show = lambda *_: value.configure(text=f"{var.get()}%" if slider.enabled else "–",
                                                 foreground=T.fg if slider.enabled else T.dim)
        var.trace_add("write", slider.show)
        self._row(panel, row, label, frame)
        return slider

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
        if not self.uses_color:
            return
        rgb, hx = colorchooser.askcolor(color="#" + self.color, parent=self.root, title="Lighting color")
        if hx:
            self.color = hx.lstrip("#").lower()
            self.show_color()
            self.apply_lighting()

    def set_hex(self):
        if not self.uses_color:
            return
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
                b.configure(style="On.Choice.TButton" if i == active else "Choice.TButton")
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
            else:
                self.mode_var.set(next((x[0] for x in MODES if x[1] == "builtin" and x[2] == lt["effect"]), MODES[0][0]))
                if lt.get("colors"):
                    self.color = lt["colors"][0]
                self.bright_var.set(lt.get("brightness", 100))
                self.speed_var.set(lt.get("speed", 50))
            _, kind, name = self.mode()
            self.uses_color = kind != "custom" and name in USES_COLOR
            for slider, used in ((self.bright_scale, name != "off" or kind == "custom"),
                                 (self.speed_scale, kind != "custom" and name in USES_SPEED)):
                slider.enable(used)
                slider.show()
            self.show_color()
            if dev and (force or self.status_label.cget("text") in (READY, READY_LIVE)):
                self.status(READY_LIVE if live and self.worker.live_running else READY)

            perf = prof["performance"]
            for w in self.stage_row.winfo_children():
                w.destroy()
            for i in range(m.MAX_STAGES):
                used = i < len(perf["stages"])
                self.stage_row.columnconfigure(i, weight=1 if used else 0, uniform="stage" if used else "")
            for i, st in enumerate(perf["stages"], 1):
                ttk.Button(self.stage_row, text=str(st["dpi"]), width=5,
                           style="On.Choice.TButton" if i == perf["stage"] else "Choice.TButton",
                           command=lambda i=i: self.cmd(["dpi-stage", str(i)], "dpi")
                           ).grid(row=0, column=i - 1, sticky="ew", padx=(0 if i == 1 else 6, 0))
            self.stages_var.set(" ".join(str(s["dpi"]) for s in perf["stages"]))
            self.poll_var.set(f"{perf['polling']} Hz")
        finally:
            self.updating = False

    def show_color(self):
        """The colour, or an empty crossed-out swatch when the effect doesn't use one."""
        used = self.uses_color
        self.hex_var.set("#" + self.color if used else "")
        self.hex_box.state(["!disabled"] if used else ["disabled"])
        self.swatch.delete("all")
        self.swatch.configure(cursor="hand2" if used else "arrow")
        if used:
            self.swatch.create_rectangle(0, 0, 60, 60, fill="#" + self.color, outline="")
        else:
            self.swatch.create_line(0, 29, 46, 0, fill=T.edge, width=2)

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
