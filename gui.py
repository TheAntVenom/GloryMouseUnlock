"""Desktop window for o2mini: lighting, live effects, DPI, buttons, macros and profiles.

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
import re
import struct
import sys
import threading
import time
import tkinter as tk
import types
import zlib
from tkinter import colorchooser, filedialog, messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import o2mini as m  # noqa: E402
import effects  # noqa: E402
import macros  # noqa: E402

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
LIGHTS_OFF = {"Never": 0, "1 minute": 1, "2 minutes": 2, "5 minutes": 5, "10 minutes": 10, "15 minutes": 15,
              "30 minutes": 30, "1 hour": 60, "2 hours": 120}
LIFT_OFF = {"Low": 1, "High": 2}
TABS = ("Lighting", "DPI", "Buttons", "Macros", "Settings")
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


class Chips(tk.Canvas):
    """A row of colours to click. One of them can be marked as the chosen one."""
    HEIGHT, GAP = 28, 6

    def __init__(self, parent, clicked):
        super().__init__(parent, height=self.HEIGHT, width=10, highlightthickness=0)
        self.clicked, self.colors, self.chosen = clicked, [], None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", self.press)

    def show(self, colors, chosen=None):
        """No colours at all shows an empty, crossed-out box."""
        self.colors, self.chosen = list(colors), chosen
        self.configure(cursor="hand2" if colors else "arrow")
        self.draw()

    def _left(self, i):
        return round(i * (self.winfo_width() + self.GAP) / max(1, len(self.colors)))

    def draw(self):
        self.delete("all")
        self.configure(bg=T.panel)
        h = self.HEIGHT - 1
        if not self.colors:
            w = self.winfo_width() - 1
            self.create_rectangle(0, 0, w, h, outline=T.edge)
            self.create_line(0, h, w, 0, fill=T.edge)
        for i, color in enumerate(self.colors):
            x, end = self._left(i), self._left(i + 1) - self.GAP - 1
            self.create_rectangle(x, 0, end, h, outline=T.edge, fill="#" + color.lstrip("#"))
            if i == self.chosen and len(self.colors) > 1:
                for inset, edge in ((0, T.fg), (1, T.fg), (2, T.panel)):
                    self.create_rectangle(x + inset, inset, end - inset, h - inset, outline=edge)

    def press(self, e):
        for i in range(len(self.colors)):
            if self._left(i) <= e.x <= self._left(i + 1) - self.GAP:
                self.clicked(i)
                return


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
WRAP = 430  # width of running text
READY = "Ready"
READY_LIVE = "Ready. This effect keeps playing after you close the window."


# ---------------------------------------------------------------- words for button actions

BUTTON_NAMES = {"left": "Left", "right": "Right", "middle": "Wheel click", "forward": "Side, front", "back": "Side, back", "dpi": "DPI button"}
MOUSE_ACTIONS = {"Left click": "left", "Right click": "right", "Middle click": "middle", "Back": "back", "Forward": "forward",
                 "Scroll up": "scroll-up", "Scroll down": "scroll-down", "Next profile": "profile-up", "Previous profile": "profile-down"}
DPI_ACTIONS = {"Next stage (then the first again)": "cycle-up", "Previous stage (then the last again)": "cycle-down",
               "Next stage": "stage-up", "Previous stage": "stage-down", "While held, use this DPI:": "shift"}
MEDIA_ACTIONS = {"Play / pause": "PlayPause", "Next track": "NextTrack", "Previous track": "PreviousTrack", "Volume up": "VolumeUp",
                 "Volume down": "VolumeDown", "Calculator": "Calculator", "Email": "Email", "This PC": "MyComputer",
                 "Browser: home": "BrowserHome", "Browser: search": "BrowserSearch", "Browser: back": "BrowserBack",
                 "Browser: forward": "BrowserForward", "Browser: refresh": "BrowserRefresh"}
MEDIA_ACTIONS.update({re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k).capitalize(): k for k in m.MEDIA if k not in MEDIA_ACTIONS.values()})
MODS = ("ctrl", "shift", "alt", "win")
KEY_WORDS = {"Escape": "Esc", "BracketLeft": "[", "BracketRight": "]", "Backslash": "\\", "Semicolon": ";", "Quote": "'",
             "Backquote": "`", "Comma": ",", "Period": ".", "Slash": "/", "Minus": "-", "Equal": "=", "ContextMenu": "Menu"}


def key_label(key):
    """A key's name for people: KeyA -> A, PageDown -> Page Down, Numpad5 -> Numpad 5."""
    name = macros.short(key)
    return KEY_WORDS.get(name) or (name if len(name) <= 3 else re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", name))


KEY_LABELS = {key_label(k): k for k in macros.KEYS}


def words(choices, value, default):
    return next((k for k, v in choices.items() if v == value), default)


def describe(spec, saved):
    """A button's action (such as "key:ctrl+KeyC") in words."""
    kind, _, arg = spec.partition(":")
    if kind == "disabled":
        return "Nothing"
    if kind == "mouse":
        return words(MOUSE_ACTIONS, arg, arg)
    if kind == "dpi":
        return "DPI: " + words(DPI_ACTIONS, arg, arg).split(" (")[0].lower()
    if kind == "dpi-shift":
        return f"DPI {arg} while held"
    if kind == "media":
        return words(MEDIA_ACTIONS, arg, arg)
    if kind == "key":
        mods, key = m.split_keys(arg)
        return " + ".join([x.title() for x in mods] + ([key_label(key)] if key else []))
    if kind == "macro":
        slot, mode = m.split_macro(arg)
        name = (saved.get(str(slot)) or {}).get("name", f"Macro {slot}")
        return name + {1: "", 0xE0: " (while held)", 0xE1: " (on / off)"}.get(mode, f" ({mode} times)")
    if kind == "open":
        return "Open " + (os.path.basename(arg) if os.path.isabs(arg) else re.sub(r"^https?://(www\.)?", "", arg))
    return "Set by another program"


# Windows key codes -> our names. Keys whose meaning depends on the keyboard layout go by their place on the keyboard
# (the mouse sends places too), so recording works on any layout.
VK = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "CapsLock", 0x1B: "Escape", 0x20: "Space",
      0x21: "PageUp", 0x22: "PageDown", 0x23: "End", 0x24: "Home", 0x25: "ArrowLeft", 0x26: "ArrowUp", 0x27: "ArrowRight",
      0x28: "ArrowDown", 0x2C: "PrintScreen", 0x2D: "Insert", 0x2E: "Delete", 0x5B: "Win", 0x5C: "RightWin", 0x5D: "ContextMenu",
      0x6A: "NumpadMultiply", 0x6B: "NumpadAdd", 0x6D: "NumpadSubtract", 0x6E: "NumpadDecimal", 0x6F: "NumpadDivide",
      0x90: "NumLock", 0x91: "ScrollLock"}
VK.update({0x60 + i: f"Numpad{i}" for i in range(10)} | {0x70 + i: f"F{i + 1}" for i in range(24)})
PLACES = dict(zip(range(0x02, 0x0E), [f"Digit{d}" for d in "1234567890"] + ["Minus", "Equal"]))
PLACES.update({0x10 + i: "Key" + c for i, c in enumerate("QWERTYUIOP")} | {0x1E + i: "Key" + c for i, c in enumerate("ASDFGHJKL")}
              | {0x2C + i: "Key" + c for i, c in enumerate("ZXCVBNM")})
PLACES.update({0x1A: "BracketLeft", 0x1B: "BracketRight", 0x27: "Semicolon", 0x28: "Quote", 0x29: "Backquote", 0x2B: "Backslash",
               0x33: "Comma", 0x34: "Period", 0x35: "Slash"})


def pressed_key(event):
    """The key of a tkinter key event by our names, or None for one the mouse can't send."""
    if event.keycode in (0x10, 0x11, 0x12):
        right = "Right" if event.keysym.endswith("_R") else ""
        return right + {0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt"}[event.keycode]
    if event.keycode in VK:
        return VK[event.keycode]
    import ctypes
    return PLACES.get(ctypes.windll.user32.MapVirtualKeyW(event.keycode, 0))


class Dialog(tk.Toplevel):
    """A small window on top of the main one, with Save and Cancel."""

    def __init__(self, app, title):
        super().__init__(app.root, bg=T.panel)
        self.withdraw()
        self.app = app
        app.dialog = self
        self.title(title)
        self.resizable(False, False)
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.body = ttk.Frame(self, padding=(16, 14, 16, 4))
        self.body.pack(fill="both")
        self.foot = ttk.Frame(self, padding=(16, 8, 16, 16))
        self.foot.pack(fill="x")
        ttk.Button(self.foot, text="Cancel", command=self.close).pack(side="right", padx=(8, 0))
        self.save_button = ttk.Button(self.foot, text="Save", style="On.Choice.TButton", width=8, command=self.save)
        self.save_button.pack(side="right", padx=(8, 0))
        self.message = ttk.Label(self.foot, style="Dim.TLabel", wraplength=210, justify="left")
        self.message.pack(side="left", fill="x", expand=True)

    def open(self):
        self.update_idletasks()
        root = self.app.root
        x = root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + max(0, (root.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{x}+{y}")
        self.app.title_bar(self)
        self.deiconify()
        self.grab_set()
        self.focus_set()
        self.bind("<Escape>", self.escape)

    def escape(self, event):
        self.close()

    def say(self, text, error=False):
        self.message.configure(text=text[:1].upper() + text[1:], foreground=T.error if error else T.dim)

    def send(self, args):
        """Send the command; close when it worked, or show what's wrong and stay open."""
        self.say("Saving…")
        self.save_button.state(["disabled"])
        self.app.worker.submit(args, done=self.sent)

    def sent(self, error):
        if not self.winfo_exists():
            if error:
                self.app.status(error, error=True)
            return
        self.save_button.state(["!disabled"])
        if error:
            self.say(error.strip().splitlines()[-1], error=True)
        else:
            self.close()
            self.app.refresh(force=True)
            self.app.status("Saved to the mouse")

    def close(self):
        self.app.dialog = None
        self.destroy()


class ButtonDialog(Dialog):
    """What one mouse button does."""
    KINDS = {"Mouse click": "mouse", "Keyboard key": "key", "Media and shortcuts": "media", "DPI": "dpi", "Macro": "macro",
             "Open a program or website": "open", "Nothing": "disabled"}
    HOW = {"Once": "once", "Again and again while held": "hold", "Press to start, press to stop": "toggle", "This many times:": "x"}
    NO_KEY = "(no other key)"

    def __init__(self, app, button):
        title = BUTTON_NAMES[button]
        super().__init__(app, title if "button" in title else title + " button")
        self.button = button
        kind, _, arg = app.bindings.get(button, m.DEFAULT_BINDINGS[button]).partition(":")
        shift = "400"
        if kind == "dpi-shift":
            kind, shift, arg = "dpi", arg, "shift"
        slot, mode = m.split_macro(arg) if kind == "macro" else (0, 1)
        mods, key = m.split_keys(arg) if kind == "key" else ([], None)
        self.slots = {f"{i}: {x['name']}": int(i) for i, x in sorted(app.macros.items())}

        def var(value):
            return tk.StringVar(self, value)
        self.kind = var(words(self.KINDS, kind, "Mouse click"))
        self.mouse = var(words(MOUSE_ACTIONS, arg, "Middle click"))
        self.media = var(words(MEDIA_ACTIONS, arg, "Play / pause"))
        self.dpi = var(words(DPI_ACTIONS, arg, next(iter(DPI_ACTIONS))))
        self.shift = var(shift)
        self.mods = {x: tk.BooleanVar(self, x in mods) for x in MODS}
        self.key = var(key_label(key) if key else self.NO_KEY)
        self.target = var(arg if kind == "open" else "")
        self.macro = var(words(self.slots, slot, next(iter(self.slots), "")))
        self.how = var(words(self.HOW, {1: "once", 0xE0: "hold", 0xE1: "toggle"}.get(mode, "x"), "Once"))
        self.times = var(str(mode) if 2 <= mode <= macros.REPEATS[1] else "2")
        self.recording, self.held = False, set()

        self.body.columnconfigure(0, minsize=370)
        app._choice(self.body, self.kind, list(self.KINDS), self.fill).grid(row=0, column=0, sticky="ew")
        self.area = ttk.Frame(self.body)
        self.area.grid(row=1, column=0, sticky="new", pady=(12, 0))
        self.area.columnconfigure(0, weight=1)
        self.body.rowconfigure(1, minsize=116)
        self.bind("<KeyPress>", self.key_down)
        self.bind("<KeyRelease>", self.key_up)
        self.fill()
        self.open()

    def fill(self):
        """Show the controls that go with the kind of action."""
        self.stop_recording()
        self.say("")
        for w in self.area.winfo_children():
            w.destroy()
        a, kind = self.area, self.KINDS[self.kind.get()]

        def choice(var, values, row=0, done=self.fill, span=1):
            self.app._choice(a, var, list(values), done).grid(row=row, column=0, columnspan=span, sticky="ew", pady=(10 * (row > 0), 0))

        def beside(widget, row=0):
            widget.grid(row=row, column=1, sticky="ns", padx=(8, 0), pady=(10 * (row > 0), 0))

        def note(row, text):
            ttk.Label(a, text=text, style="Dim.TLabel", wraplength=370, justify="left").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(10 * (row > 0), 0))

        if kind == "mouse":
            choice(self.mouse, MOUSE_ACTIONS)
        elif kind == "media":
            choice(self.media, MEDIA_ACTIONS)
        elif kind == "dpi":
            choice(self.dpi, DPI_ACTIONS)
            if DPI_ACTIONS[self.dpi.get()] == "shift":
                beside(ttk.Entry(a, font=FONT, textvariable=self.shift, width=8))
        elif kind == "key":
            row = ttk.Frame(a)
            row.grid(row=0, column=0, columnspan=2, sticky="w")
            for x in MODS:
                ttk.Checkbutton(row, text=x.title(), variable=self.mods[x]).pack(side="left", padx=(0, 14))
            choice(self.key, [self.NO_KEY, *KEY_LABELS], row=1, done=lambda: None)
            self.record_button = ttk.Button(a, text="Press it…", width=10, command=self.record)
            beside(self.record_button, 1)
            note(2, "Held down for as long as you hold the mouse button.")
        elif kind == "macro" and not self.slots:
            note(0, "There are no macros yet. Make one on the Macros tab first.")
        elif kind == "macro":
            choice(self.macro, self.slots, span=2)
            choice(self.how, self.HOW, row=1)
            if self.HOW[self.how.get()] == "x":
                beside(ttk.Entry(a, font=FONT, textvariable=self.times, width=8), 1)
        elif kind == "open":
            ttk.Entry(a, font=FONT, textvariable=self.target, width=24).grid(row=0, column=0, sticky="ew")
            beside(ttk.Button(a, text="Browse…", command=self.browse))
            note(1, "A program, file, folder or web address. This needs GloryMouseUnlock running in the background: "
                    "turn on Start with Windows on the Settings tab.")

    def browse(self):
        path = filedialog.askopenfilename(parent=self, title="What should the button open?")
        if path:
            self.target.set(os.path.normpath(path))

    def record(self):
        self.recording = True
        self.held.clear()
        self.record_button.configure(text="Waiting…")
        self.say("Press the key or combination now")
        self.focus_set()

    def stop_recording(self):
        if self.recording:
            self.recording = False
            self.say("")
            if self.record_button.winfo_exists():
                self.record_button.configure(text="Press it…")

    def key_down(self, event):
        if not self.recording:
            return None
        key = pressed_key(event)
        if not key:
            self.say("The mouse can't send that key", error=True)
            return "break"
        if not self.held:
            for x in self.mods.values():
                x.set(False)
            self.key.set(self.NO_KEY)
        mod = key.removeprefix("Right").lower()
        if mod in self.mods:
            self.held.add(mod)
            self.mods[mod].set(True)
        else:
            self.key.set(key_label(key))
            self.stop_recording()
        return "break"

    def key_up(self, event):
        if self.recording and self.held:  # a modifier by itself
            self.stop_recording()

    def escape(self, event):
        if self.recording:
            return self.key_down(event)
        self.close()

    def spec(self):
        kind = self.KINDS[self.kind.get()]
        if kind == "mouse":
            return "mouse:" + MOUSE_ACTIONS[self.mouse.get()]
        if kind == "media":
            return "media:" + MEDIA_ACTIONS[self.media.get()]
        if kind == "dpi":
            action = DPI_ACTIONS[self.dpi.get()]
            if action != "shift":
                return "dpi:" + action
            value = self.shift.get().strip()
            if not value.isdigit() or int(value) % m.DPI_STEP:
                raise ValueError(f"DPI goes in steps of {m.DPI_STEP}")
            return f"dpi-shift:{value}"
        if kind == "key":
            parts = [x for x, on in self.mods.items() if on.get()]
            if self.key.get() != self.NO_KEY:
                parts.append(KEY_LABELS[self.key.get()])
            if not parts:
                raise ValueError("pick a key first")
            return "key:" + "+".join(parts)
        if kind == "macro":
            if not self.slots:
                raise ValueError("make a macro first")
            how, times = self.HOW[self.how.get()], ""
            if how == "x":
                times = self.times.get().strip()
                if not times.isdigit():
                    raise ValueError("how many times? Enter a number")
            return f"macro:{self.slots[self.macro.get()]}:{how}{times}"
        if kind == "open":
            return "open:" + self.target.get().strip().strip('"')
        return "disabled"

    def save(self):
        self.stop_recording()
        try:
            spec = m.normalize_binding(self.spec())
        except ValueError as e:
            return self.say(str(e), error=True)
        self.send(["bind", self.button, spec])


class MacroDialog(Dialog):
    """Record or write one macro."""
    HELP = (("A   F5   Enter   left-click   wheel-up", "press and let go"), ("ctrl+shift+Escape", "a combination"),
            ("+W   -W", "hold down, let go"), ("250ms", "wait"), ('"Hello!"', "type this (US keyboard)"))

    def __init__(self, app, slot):
        super().__init__(app, f"Macro {slot}")
        self.slot, self.events, self.recording = slot, [], False
        old = app.macros.get(str(slot))
        self.body.columnconfigure(0, weight=1)
        self.name = tk.StringVar(self, old["name"] if old else f"Macro {slot}")
        top = ttk.Frame(self.body)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Name", style="Dim.TLabel").pack(side="left", padx=(0, 10))
        ttk.Entry(top, font=FONT, textvariable=self.name).pack(side="left", fill="x", expand=True)
        self.text = tk.Text(self.body, width=52, height=6, wrap="word", font=FONT, bg=T.bg, fg=T.fg, insertbackground=T.fg, relief="flat",
                            highlightthickness=1, highlightbackground=T.edge, highlightcolor=T.accent, padx=8, pady=6,
                            selectbackground=T.accent, selectforeground="#111")
        self.text.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        if old:
            self.text.insert("1.0", macros.to_text(old["steps"]))
        row = ttk.Frame(self.body)
        row.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.record_button = ttk.Button(row, text="Record", width=12, command=self.toggle, takefocus=False)
        self.record_button.pack(side="left")
        self.timing = tk.BooleanVar(self, True)
        ttk.Checkbutton(row, text="Keep my timing", variable=self.timing, takefocus=False).pack(side="left", padx=(12, 0))
        self.count = ttk.Label(row, style="Dim.TLabel")
        self.count.pack(side="right")
        table = ttk.Frame(self.body)
        table.grid(row=3, column=0, sticky="w", pady=(14, 0))
        ttk.Label(table, text="You can also write it yourself:", style="Dim.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))
        for i, (example, meaning) in enumerate(self.HELP, 1):
            ttk.Label(table, text=example).grid(row=i, column=0, sticky="w")
            ttk.Label(table, text=meaning, style="Dim.TLabel").grid(row=i, column=1, sticky="w", padx=(18, 0))
        if old:
            ttk.Button(self.foot, text="Delete", command=lambda: self.send(["macro", "delete", str(slot)])).pack(side="right")
        self.text.bind("<KeyPress>", lambda e: self.key(e, "down"))
        self.text.bind("<KeyRelease>", lambda e: self.key(e, "up"))
        for n, name in ((1, "left-click"), (2, "middle-click"), (3, "right-click")):
            self.text.bind(f"<ButtonRelease-{n}>", lambda e, name=name: self.mouse(name, "up"))
            for often in ("", "Double-", "Triple-", "Quadruple-"):
                self.text.bind(f"<{often}ButtonPress-{n}>", lambda e, name=name: self.mouse(name, "down"))
        self.text.bind("<MouseWheel>", self.wheel)
        self.text.bind("<FocusOut>", lambda e: self.recording and self.toggle())
        self.text.bind("<<Modified>>", lambda e: self.recount())
        self.recount()
        self.open()

    def recount(self):
        self.text.edit_modified(False)
        try:
            n = len(macros.parse(self.text.get("1.0", "end").strip()))
            self.count.configure(text=f"{n} of {macros.MAX_STEPS} steps")
        except ValueError:
            self.count.configure(text="")

    def toggle(self):
        self.recording = not self.recording
        self.record_button.configure(text="Stop" if self.recording else "Record")
        if self.recording:
            self.events = []
            self.say("Recording: press keys, or click and scroll in the box")
            self.text.delete("1.0", "end")
            self.text.focus_set()
            return
        self.say("")
        now = time.perf_counter()
        last = {key: action for action, key, _ in self.events}
        self.events += [("up", key, now) for key, action in last.items() if action == "down"]  # still held at the end
        steps = []
        for i, (action, key, at) in enumerate(self.events):
            ms = macros.TAP
            if self.timing.get() and i + 1 < len(self.events):
                ms = round((self.events[i + 1][2] - at) * 1000)
            steps.append([action, key, max(1, min(macros.MAX_WAIT, ms))])
        self.text.insert("1.0", macros.to_text(steps))
        if len(steps) > macros.MAX_STEPS:
            self.say(f"Too long: {len(steps)} steps, and the mouse fits {macros.MAX_STEPS}", error=True)

    def add(self, action, key):
        last = next((a for a, k, _ in reversed(self.events) if k == key), "up")
        if last != action:  # the same again: a held key repeating, or one that went down before recording started
            self.events.append((action, key, time.perf_counter()))

    def key(self, event, action):
        if not self.recording:
            return None
        key = pressed_key(event)
        if key:
            self.add(action, key)
        elif action == "down":
            self.say("The mouse can't send that key, so it's left out", error=True)
        return "break"

    def mouse(self, name, action):
        if not self.recording:
            return None
        self.add(action, name)
        return "break"

    def wheel(self, event):
        if not self.recording:
            return None
        name = "wheel-up" if event.delta > 0 else "wheel-down"
        self.add("down", name)
        self.add("up", name)
        return "break"

    def save(self):
        if self.recording:
            self.toggle()
        text = self.text.get("1.0", "end").strip()
        try:
            macros.parse(text)
        except ValueError as e:
            return self.say(str(e), error=True)
        self.send(["macro", "set", str(self.slot), "--", self.name.get().strip() or f"Macro {self.slot}", text])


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
        self.colors = ["ff0000"]  # of the effect shown; self.picked is the one the colour box edits
        self.picked = 0
        self.palettes = {}  # the last colours seen for effects that use several
        self.tab = TABS[0]
        self.macros, self.bindings = {}, {}
        self.dialog = None  # the button or macro window, while one is open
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

    @property
    def color(self):
        return self.colors[min(self.picked, len(self.colors) - 1)]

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
        s.configure("TCheckbutton", background=T.panel, foreground=T.fg)
        s.map("TCheckbutton", background=[("active", T.panel)])
        ticks = {(on, focus): tick_box(on, focus) for on in (False, True) for focus in (False, True)}
        if not self.images:
            self.images = ticks
            s.element_create("Tick.indicator", "image", ticks[False, False], ("selected", "focus", ticks[True, True]),
                             ("selected", ticks[True, False]), ("focus", ticks[False, True]))
        else:
            for key, image in ticks.items():  # the style keeps using the same images: give them the new pictures
                self.images[key].configure(data=image.cget("data"))
        s.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Tick.indicator", {"side": "left", "sticky": ""}), ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])

    def _paint(self):
        """Colours that ttk styles don't reach: the window itself, its title bar, the swatch and the sliders."""
        self.root.configure(bg=T.bg)
        self.swatch.draw()
        self.stage_colors.draw()
        self.bright_scale.paint()
        self.speed_scale.paint()
        self.title_bar(self.root)

    def title_bar(self, window):
        try:
            import ctypes
            window.update_idletasks()
            frame = ctypes.windll.user32.GetParent(window.winfo_id())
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
        self.owner_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=WRAP, justify="left")
        self.owner_label.pack(anchor="w", pady=(0, 10))

        bar = ttk.Frame(wrap, style="Bg.TFrame")
        bar.pack(fill="x", pady=(0, 10))
        self.tab_buttons = {}
        for i, name in enumerate(TABS):
            bar.columnconfigure(i, weight=1, uniform="tab")
            b = ttk.Button(bar, text=name, style="Choice.TButton", command=lambda name=name: self.show_tab(name))
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 4, 0))
            self.tab_buttons[name] = b
        holder = ttk.Frame(wrap, style="Bg.TFrame")
        holder.pack(fill="x")
        holder.columnconfigure(0, weight=1)
        self.pages = {}
        for name in TABS:
            self.pages[name] = ttk.Frame(holder, style="Bg.TFrame")
            self.pages[name].grid(row=0, column=0, sticky="new")

        # lighting
        p = self._panel(self.pages["Lighting"], "Lighting")
        self.mode_var = tk.StringVar(value=MODES[0][0])
        self.mode_box = self._choice(p, self.mode_var, [x[0] for x in MODES], self.change_mode)
        self.creator_button = ttk.Button(p, text="Effects creator…", command=self.open_creator)
        self._row(p, 1, "Effect", self.mode_box, self.creator_button)

        row = ttk.Frame(p)
        self.swatch = Chips(row, self.pick_color)
        self.swatch.pack(side="left", fill="x", expand=True)
        self.fewer = ttk.Button(row, text="−", width=3, style="Choice.TButton", command=lambda: self.change_count(-1))
        self.more = ttk.Button(row, text="+", width=3, style="Choice.TButton", command=lambda: self.change_count(1))
        self._row(p, 2, "Color", row)
        self.hex_var = tk.StringVar(value="#ff0000")
        self.hex_box = ttk.Entry(p, font=FONT, textvariable=self.hex_var, width=10)
        self.hex_box.bind("<Return>", lambda e: self.set_hex())
        self.hex_box.bind("<FocusOut>", lambda e: self.set_hex())
        self.dropper = ttk.Button(p, text="Read from mouse", command=self.capture)
        self._row(p, 3, "", self.hex_box, self.dropper)

        self.bright_var = tk.IntVar(value=100)
        self.speed_var = tk.IntVar(value=50)
        self.bright_scale = self._slider(p, 4, "Brightness", self.bright_var, self.apply_brightness)
        self.speed_scale = self._slider(p, 5, "Speed", self.speed_var, self.apply_lighting)

        self.idle_var = tk.StringVar()
        self.idle_box = self._choice(p, self.idle_var, list(LIGHTS_OFF), lambda: self.cmd(
            ["lights-off-after", str(LIGHTS_OFF.get(self.idle_var.get(), 0))], "idle"))
        self._row(p, 6, "Turn off after", self.idle_box, ttk.Label(p, text="without moving", style="Dim.TLabel"))

        # DPI
        p = self._panel(self.pages["DPI"], "DPI")
        self.stage_row = ttk.Frame(p)
        self._row(p, 1, "Stage", self.stage_row)
        ttk.Button(self.stage_row, style="Choice.TButton").grid()  # gives the row its height until the stages are known
        self.stages_var = tk.StringVar()
        se = ttk.Entry(p, font=FONT, textvariable=self.stages_var, width=20)
        se.bind("<Return>", lambda e: self.set_stages())
        self.stage_colors = Chips(p, self.pick_stage_color)
        self._row(p, 2, "Light color", self.stage_colors)
        self._row(p, 3, "All stages", se, ttk.Button(p, text="Set", command=self.set_stages))

        p = self._panel(self.pages["DPI"], "Sensor and clicks")
        self.poll_var = tk.StringVar()
        self._row(p, 1, "Polling rate", self._choice(p, self.poll_var, [f"{h} Hz" for h in sorted(m.POLLING)], lambda: self.cmd(
            ["polling", self.poll_var.get().split()[0]], "polling")))
        self.lod_var = tk.StringVar()
        self._row(p, 2, "Lift-off", self._choice(p, self.lod_var, list(LIFT_OFF), lambda: self.cmd(
            ["lod", str(LIFT_OFF[self.lod_var.get()])], "lod")))
        self.debounce_var = tk.StringVar()
        self._row(p, 3, "Debounce", self._choice(p, self.debounce_var, [f"{n} ms" for n in range(m.MAX_DEBOUNCE + 1)], lambda: self.cmd(
            ["debounce", self.debounce_var.get().split()[0]], "debounce")))
        self.sync_var = tk.BooleanVar()
        self._row(p, 4, "Motion sync", ttk.Checkbutton(
            p, text="Line up sensor readings with polling", variable=self.sync_var,
            command=lambda: self.cmd(["motion-sync", "on" if self.sync_var.get() else "off"], "motion")))
        self._note(p, 5, "Lift-off is how high the mouse still tracks when you pick it up. Debounce is how long it ignores a "
                         "button's bouncing: lower is faster, but too low can double-click.")

        # buttons
        p = self._panel(self.pages["Buttons"], "Buttons")
        self.action_labels, self.action_buttons = {}, {}
        for i, (button, label) in enumerate(BUTTON_NAMES.items(), 1):
            text = self.action_labels[button] = ttk.Label(p, width=1)  # as wide as its column
            b = self.action_buttons[button] = ttk.Button(p, text="Change…", command=lambda button=button: self.edit_button(button))
            self._row(p, i, label, text, b)
        self.action_buttons["left"].state(["disabled"])
        self._note(p, 7, "Saved on the mouse, separately for each profile. The left button always stays a left click, so you "
                         "can't lose it by accident.")

        # macros
        p = self._panel(self.pages["Macros"], "Macros")
        self.macro_labels, self.macro_buttons = [], []
        for i in range(macros.SLOTS):
            text = ttk.Label(p, width=1)
            b = ttk.Button(p, text="Create…", command=lambda i=i: self.edit_macro(i + 1))
            self.macro_labels.append(text)
            self.macro_buttons.append(b)
            self._row(p, i + 1, f"Macro {i + 1}", text, b)
        self._note(p, 7, "Stored on the mouse and shared by its profiles; they play even with this program closed. Give a "
                         "macro to a button on the Buttons tab.")

        # settings
        p = self._panel(self.pages["Settings"], "This PC")
        self.autostart_var = tk.BooleanVar(value=bool(m.get_autostart()))
        ttk.Checkbutton(p, text="Start with Windows", variable=self.autostart_var, command=self.toggle_autostart
                        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._note(p, 2, "Brings live effects back after a restart, and keeps buttons that open a program or website working.")
        p = self._panel(self.pages["Settings"], "Mouse")
        self.sync_button = ttk.Button(p, text="Read again", command=lambda: self.cmd(["sync"], "sync"))
        self._row(p, 1, "Settings", ttk.Label(p, text="Saved on the mouse"), self.sync_button)
        self.reset_button = ttk.Button(p, text="Reset…", command=self.factory_reset)
        self._row(p, 2, "Factory reset", ttk.Label(p, text="All 3 profiles; macros stay"), self.reset_button)
        self.version_label = ttk.Label(p, style="Dim.TLabel")
        self.version_label.grid(row=3, column=0, columnspan=3, sticky="w", pady=(12, 0))

        self.root.update_idletasks()  # every tab gets the height of the tallest, so the window doesn't jump
        holder.rowconfigure(0, minsize=max(page.winfo_reqheight() for page in self.pages.values()))
        self.show_tab(self.tab)
        self.status_label = ttk.Label(wrap, text="", style="Sub.TLabel", wraplength=WRAP, justify="left")
        self.status_label.pack(anchor="w")

    @staticmethod
    def _note(panel, row, text):
        ttk.Label(panel, text=text, style="Dim.TLabel", wraplength=WRAP, justify="left"
                  ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(10, 0))

    def _choice(self, parent, var, values, chosen):
        """A drop-down list that runs `chosen` when something is picked."""
        box = ttk.Combobox(parent, font=FONT, textvariable=var, values=values, state="readonly", width=20, height=14)
        box.configure(postcommand=lambda: self._paint_list(box))
        box.bind("<<ComboboxSelected>>", lambda e: (box.winfo_toplevel().focus_set(), chosen()))
        return box

    def show_tab(self, name):
        self.root.focus_set()
        self.tab = name
        for key, page in self.pages.items():
            page.grid() if key == name else page.grid_remove()
            self.tab_buttons[key].configure(style="On.Choice.TButton" if key == name else "Choice.TButton")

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

    def change_mode(self):
        """Another effect was picked: give it as many colours as it uses."""
        _, kind, name = self.mode()
        if kind != "custom" and name in USES_COLOR:
            if name in self.palettes:
                self.colors = list(self.palettes[name])
            else:
                self.colors = [self.color] + (["0000ff" if self.color != "0000ff" else "ff0000"] if name == "rave" else [])
            self.picked = 0
        self.apply_lighting()

    def change_count(self, step):
        if step > 0:
            self.colors.append(self.color)
            self.picked = len(self.colors) - 1
        else:
            self.colors.pop(self.picked)
            self.picked = min(self.picked, len(self.colors) - 1)
        self.show_color()
        self.apply_lighting()

    def set_color(self, hx):
        self.colors[min(self.picked, len(self.colors) - 1)] = hx.lstrip("#").lower()
        self.show_color()
        self.apply_lighting()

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
                args += ["--colors", *self.colors[:m.EFFECT_COLORS.get(name, 1)]]
            self.cmd(args, "lighting")

    def apply_brightness(self):
        if self.updating:
            return
        if self.mode()[2] == "off":
            return
        self.cmd(["brightness", str(self.bright_var.get())], "lighting")

    def pick_color(self, i):
        self.picked = i
        self.show_color()
        rgb, hx = colorchooser.askcolor(color="#" + self.color, parent=self.root, title="Lighting color")
        if hx:
            self.set_color(hx)

    def pick_stage_color(self, i):
        rgb, hx = colorchooser.askcolor(color=self.stage_colors.colors[i], parent=self.root, title=f"Light color of DPI stage {i + 1}")
        if hx:
            self.cmd(["dpi-color", str(i + 1), hx.lstrip("#")], "dpi-color")

    def set_hex(self):
        if not self.uses_color:
            return
        v = self.hex_var.get().strip().lstrip("#").lower()
        if len(v) == 6 and all(ch in "0123456789abcdef" for ch in v) and v != self.color:
            self.set_color(v)
        else:
            self.show_color()

    def edit_button(self, button):
        if self.dialog is None:
            ButtonDialog(self, button)

    def edit_macro(self, slot):
        if self.dialog is None:
            MacroDialog(self, slot)

    def factory_reset(self):
        if messagebox.askokcancel("Factory reset", "This puts lighting, DPI and buttons back to how the mouse came, on all 3 "
                                  "profiles. Your macros and saved effects stay.\n\nThis can't be undone.",
                                  icon="warning", default="cancel", parent=self.root):
            self.cmd(["factory-reset", "--yes"])

    def capture(self):
        self.cmd(["capture"], "capture")

    def set_stages(self):
        vals = self.stages_var.get().replace(",", " ").split()
        if vals:
            self.cmd(["dpi-stages", *vals], "stages")

    # ---- state → widgets ------------------------------------------------------------------------------------
    def after_command(self, err, done=None):
        self.refresh(force=done is None)
        if done:
            done(err)
        elif err:
            self.status(err, error=True)

    def poll(self):
        """Pick up changes made by the Stream Deck, the command line or outside GloryMouseUnlock."""
        self.follow_system()
        if self.worker.q.empty() and not self.dragging:
            self.worker.call(lambda: self.worker._send([]), lambda err: err and self.status(err, error=True))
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
                if dev["tested"] and not dev.get("extras"):
                    tag = f"firmware {dev.get('firmware')} not checked yet: no macros"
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
                    self.colors, self.picked = [live["color"]], 0
                self.bright_var.set(live["brightness"])
                self.speed_var.set(live["speed"])
            else:
                self.mode_var.set(next((x[0] for x in MODES if x[1] == "builtin" and x[2] == lt["effect"]), MODES[0][0]))
                if lt.get("colors") and lt["effect"] in USES_COLOR:
                    n = m.EFFECT_COLORS.get(lt["effect"], 1)
                    self.colors = (list(lt["colors"]) + ["0000ff"] * (lt["effect"] == "rave"))[:n]
                    self.picked = min(self.picked, len(self.colors) - 1)
                    if n > 1:
                        self.palettes[lt["effect"]] = list(self.colors)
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
            self.stage_colors.show(s["color"] for s in perf["stages"])
            self.poll_var.set(f"{perf['polling']} Hz")
            self.lod_var.set(words(LIFT_OFF, perf["lod"], ""))
            self.debounce_var.set(f"{perf['debounce']} ms")
            self.sync_var.set(perf["motion_sync"])

            extra = bool(dev and dev.get("extras"))
            off = perf.get("lights_off", 0)
            self.idle_var.set(words(LIGHTS_OFF, off, f"{off} minutes"))
            self.idle_box.configure(state="readonly" if extra else "disabled")
            self.reset_button.state(["!disabled" if extra else "disabled"])
            self.sync_button.state(["!disabled" if dev and dev.get("readback") else "disabled"])
            self.bindings, self.macros = prof["bindings"], state.get("macros") or {}
            for button, label in self.action_labels.items():
                label.configure(text=describe(self.bindings.get(button, m.DEFAULT_BINDINGS[button]), self.macros))
            for i, label in enumerate(self.macro_labels):
                x = self.macros.get(str(i + 1))
                label.configure(text=x["name"] if x else "Empty", foreground=T.fg if x else T.dim)
                self.macro_buttons[i].configure(text="Edit…" if x else "Create…", state="normal" if extra else "disabled")
            self.version_label.configure(text=f"{m.APP_NAME} {m.APP_VERSION}" + (
                f"  ·  mouse firmware {dev['firmware']}" if dev and dev.get("firmware") else ""))
        finally:
            self.updating = False

    def show_color(self):
        """The colours, or an empty crossed-out box when the effect doesn't use any."""
        used = self.uses_color
        self.hex_var.set("#" + self.color if used else "")
        self.hex_box.state(["!disabled"] if used else ["disabled"])
        self.swatch.show(self.colors if used else [], self.picked)
        most = m.EFFECT_COLORS["breathing"]
        if used and self.mode()[1:] == ("builtin", "breathing"):  # the one effect that can have more or fewer colours
            self.more.pack(side="right", padx=(4, 0), before=self.swatch)
            self.fewer.pack(side="right", padx=(8, 0), before=self.swatch)
            self.more.state(["!disabled" if len(self.colors) < most else "disabled"])
            self.fewer.state(["!disabled" if len(self.colors) > 1 else "disabled"])
        else:
            self.more.pack_forget()
            self.fewer.pack_forget()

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
