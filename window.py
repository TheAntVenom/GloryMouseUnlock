"""What the desktop window (window/, C#) shows and sends, in words.

The window itself only draws and passes on clicks. It starts `gmu window` and exchanges one JSON message per line with
it: this module turns settings into texts and choices, and choices into commands for the background service, so every
rule and safety check stays in Python, shared with the command line and the Stream Deck plugin.

    in:  {"id": 1, "do": "run", "args": ["dpi-stage", "2"]}        any command of the service ([] just asks for the state)
    out: {"id": 1, "error": null, "view": {...}}                   "view" is everything the window shows

Other requests: hello, creator, autostart, bind, macro, count, record, log (see HANDLERS at the end).
"""
import json
import os
import re
import sys
import time

import effects
import macros
import o2mini as m

CLIENT = "GloryMouseUnlock app"  # how the window names itself to the service (see "owners" in o2mini.py)
MINE = "Mine: "  # in the mode list, before the name of an effect saved in the effects creator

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
USES_COLOR = {"solid", "breathing-single", "breathing", "rave"} | set(m.LIVE_EFFECTS)
USES_SPEED = {"breathing-single", "breathing", "seamless-breathing", "glorious", "wave", "tail", "rave"} | set(m.LIVE_EFFECTS)


# ---------------------------------------------------------------- words for button actions
BUTTON_NAMES = {"left": "Left", "right": "Right", "middle": "Wheel click", "dpi": "DPI button", "forward": "Side, front", "back": "Side, back"}
MOUSE_ACTIONS = {"Left click": "left", "Right click": "right", "Middle click": "middle", "Back": "back", "Forward": "forward",
                 "Scroll up": "scroll-up", "Scroll down": "scroll-down", "Next profile": "profile-up", "Previous profile": "profile-down"}
DPI_ACTIONS = {"Next stage (then the first again)": "cycle-up", "Previous stage (then the last again)": "cycle-down",
               "Next stage": "stage-up", "Previous stage": "stage-down", "While held, use this DPI:": "shift"}
MEDIA_ACTIONS = {"Play / pause": "PlayPause", "Next track": "NextTrack", "Previous track": "PreviousTrack", "Volume up": "VolumeUp",
                 "Volume down": "VolumeDown", "Calculator": "Calculator", "Email": "Email", "This PC": "MyComputer",
                 "Browser: home": "BrowserHome", "Browser: search": "BrowserSearch", "Browser: back": "BrowserBack",
                 "Browser: forward": "BrowserForward", "Browser: refresh": "BrowserRefresh"}
MEDIA_ACTIONS.update({re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k).capitalize(): k for k in m.MEDIA if k not in MEDIA_ACTIONS.values()})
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
VK.update({0xA0: "Shift", 0xA1: "RightShift", 0xA2: "Ctrl", 0xA3: "RightCtrl", 0xA4: "Alt", 0xA5: "RightAlt"})
VK.update({0x60 + i: f"Numpad{i}" for i in range(10)} | {0x70 + i: f"F{i + 1}" for i in range(24)})
PLACES = dict(zip(range(0x02, 0x0E), [f"Digit{d}" for d in "1234567890"] + ["Minus", "Equal"]))
PLACES.update({0x10 + i: "Key" + c for i, c in enumerate("QWERTYUIOP")} | {0x1E + i: "Key" + c for i, c in enumerate("ASDFGHJKL")}
              | {0x2C + i: "Key" + c for i, c in enumerate("ZXCVBNM")})
PLACES.update({0x1A: "BracketLeft", 0x1B: "BracketRight", 0x27: "Semicolon", 0x28: "Quote", 0x29: "Backquote", 0x2B: "Backslash",
               0x33: "Comma", 0x34: "Period", 0x35: "Slash"})


# ---------------------------------------------------------------- one button's action, as the choices in its window
KINDS = {"Mouse click": "mouse", "Keyboard key": "key", "Media and shortcuts": "media", "DPI": "dpi", "Macro": "macro",
         "Open a program or website": "open", "Nothing": "disabled"}
HOW = {"Once": "once", "Again and again while held": "hold", "Press to start, press to stop": "toggle", "This many times:": "x"}
NO_KEY = "(no other key)"


def slot_labels(saved):
    return {f"{i}: {x['name']}": int(i) for i, x in sorted(saved.items())}


def to_form(spec, saved):
    """"key:ctrl+KeyC" -> what to choose in the button window. The other kinds get a sensible first choice."""
    kind, _, arg = spec.partition(":")
    shift = "400"
    if kind == "dpi-shift":
        kind, shift, arg = "dpi", arg, "shift"
    slot, mode = m.split_macro(arg) if kind == "macro" else (0, 1)
    mods, key = m.split_keys(arg) if kind == "key" else ([], None)
    slots = slot_labels(saved)
    return {
        "kind": words(KINDS, kind, "Mouse click"), "mouse": words(MOUSE_ACTIONS, arg, "Middle click"),
        "media": words(MEDIA_ACTIONS, arg, "Play / pause"), "dpi": words(DPI_ACTIONS, arg, next(iter(DPI_ACTIONS))),
        "shift": shift, "mods": mods, "key": key_label(key) if key else NO_KEY, "target": arg if kind == "open" else "",
        "macro": words(slots, slot, next(iter(slots), "")),
        "how": words(HOW, {1: "once", 0xE0: "hold", 0xE1: "toggle"}.get(mode, "x"), "Once"),
        "times": str(mode) if 2 <= mode <= macros.REPEATS[1] else "2",
    }


def from_form(form, saved):
    """The other way round. Raises ValueError with a message for the user."""
    kind = KINDS[form["kind"]]
    if kind in ("mouse", "media"):
        return f"{kind}:" + {"mouse": MOUSE_ACTIONS, "media": MEDIA_ACTIONS}[kind][form[kind]]
    if kind == "dpi":
        action = DPI_ACTIONS[form["dpi"]]
        if action != "shift":
            return "dpi:" + action
        value = form["shift"].strip()
        if not value.isdigit() or int(value) % m.DPI_STEP:
            raise ValueError(f"DPI goes in steps of {m.DPI_STEP}")
        return f"dpi-shift:{value}"
    if kind == "key":
        parts = list(form["mods"]) + ([KEY_LABELS[form["key"]]] if form["key"] != NO_KEY else [])
        if not parts:
            raise ValueError("pick a key first")
        return "key:" + "+".join(parts)
    if kind == "macro":
        slots = slot_labels(saved)
        if form["macro"] not in slots:
            raise ValueError("make a macro first")
        how, times = HOW[form["how"]], ""
        if how == "x":
            times = form["times"].strip()
            if not times.isdigit():
                raise ValueError("how many times? Enter a number")
        return f"macro:{slots[form['macro']]}:{how}{times}"
    if kind == "open":
        return "open:" + form["target"].strip().strip('"')
    return "disabled"


# ---------------------------------------------------------------- what the window shows
def saved_effects():
    try:
        return sorted(effects.load_library(), key=str.lower)
    except (OSError, ValueError, AttributeError):  # unreadable file: the rest of the window still works
        return []


def device_words(dev):
    if not dev:
        return {"name": "No mouse found", "note": "plug it in by cable", "dot": "idle"}
    name, _, note = dev["name"].rstrip(")").partition(" (")
    if not dev["tested"]:
        note += ", untested: lighting, DPI and buttons only"
    elif not dev.get("extras"):
        note += f", firmware {dev.get('firmware')} not checked yet: no macros"
    return {"name": name, "note": note, "dot": "good" if dev["tested"] else "warn"}


def owner_words(state, live_running):
    """Who the lighting comes from."""
    own = (state.get("owners") or {}).get("lighting")
    live = state.get("live") if live_running else None
    who = (live or {}).get("client") or (own or {}).get("client")
    outside = bool(own and not live and own["client"] in ("Glorious Core", m.OUTSIDE) and time.time() - own["at"] < 600)
    if not who:
        return {"text": "", "warn": False}
    text = "Last changed on the mouse itself" if who == m.OUTSIDE else f"Last set from {'this app' if who == CLIENT else who}"
    return {"text": text, "warn": outside}


def view(reply):
    state, dev = reply.get("state") or m.load_state(), reply.get("device")
    running = bool(reply.get("live_running"))
    live_ok, extras = bool(dev and dev.get("live")), bool(dev and dev.get("extras"))
    modes = [{"label": label, "kind": kind, "name": name, "color": name in USES_COLOR, "speed": name in USES_SPEED,
              "most": m.EFFECT_COLORS.get(name, 1)} for label, kind, name in MODES if kind == "builtin" or live_ok]
    if live_ok:  # their colours and speed are set in the effects creator
        modes += [{"label": MINE + n, "kind": "custom", "name": n, "color": False, "speed": False, "most": 0} for n in saved_effects()]

    active = state.get("active_profile", 1)
    prof = state["profiles"][str(active)]
    light, perf, live = prof["lighting"], prof["performance"], state.get("live") if running else None
    colors = None
    if live and live["name"] == "custom":
        mode = MINE + live.get("title", "effect")
        if mode not in [x["label"] for x in modes]:  # playing, but not (or no longer) saved
            modes.append({"label": mode, "kind": "custom", "name": live.get("title", "effect"), "color": False, "speed": False, "most": 0})
    elif live:
        mode, colors = next(x[0] for x in MODES if x[1] == "live" and x[2] == live["name"]), [live["color"]]
    else:
        mode = next((x[0] for x in MODES if x[1] == "builtin" and x[2] == light["effect"]), MODES[0][0])
        if light.get("colors") and light["effect"] in USES_COLOR:
            colors = (list(light["colors"]) + ["0000ff"] * (light["effect"] == "rave"))[:m.EFFECT_COLORS.get(light["effect"], 1)]

    binds, saved = prof["bindings"], state.get("macros") or {}
    users = {}
    for button, spec in binds.items():
        if spec.startswith("macro:"):
            users.setdefault(m.split_macro(spec[6:])[0], []).append(BUTTON_NAMES[button])
    buttons = []
    for button, name in BUTTON_NAMES.items():
        spec = binds.get(button, m.DEFAULT_BINDINGS[button])
        buttons.append({"button": button, "name": name, "action": describe(spec, saved), "form": to_form(spec, saved)})
    off = perf.get("lights_off", 0)
    return {
        "device": device_words(dev), "found": bool(dev), "readback": bool(dev and dev.get("readback")), "extras": extras,
        "firmware": (dev or {}).get("firmware"), "dpi_max": (dev or {}).get("dpi_max", m.DPI_MAX), "core": bool(reply.get("core_running")),
        "profile": active, "modes": modes, "mode": mode, "colors": colors, "live": bool(live),
        "brightness": (live or light).get("brightness", 100), "speed": (live or light).get("speed", 50),
        "owner": owner_words(state, running),
        "stages": [{"dpi": s["dpi"], "color": s["color"].lstrip("#").lower()} for s in perf["stages"]], "stage": perf["stage"],
        "polling": str(perf["polling"]), "lift_off": words(LIFT_OFF, perf["lod"], None), "debounce": perf["debounce"],
        "motion_sync": bool(perf["motion_sync"]), "lights_off": words(LIGHTS_OFF, off, f"{off} minutes"),
        "buttons": buttons, "macro_slots": list(slot_labels(saved)),
        "macros": [{"name": x["name"], "text": macros.to_text(x["steps"]), "used": " and ".join(users.get(i, ["Not on a button"]))}
                   if (x := saved.get(str(i))) else None for i in range(1, macros.SLOTS + 1)],
    }


# ---------------------------------------------------------------- requests
def short(error):
    """An error for the one line the window has room for; the whole text is in the log."""
    lines = str(error).strip().splitlines() or ["failed"]
    if lines[-1].startswith("no supported mouse found"):
        return "No mouse found. Plug it in by cable."
    return lines[-1][:1].upper() + lines[-1][1:]


def run(args):
    """Send a command to the service -> (what the window shows now, or None, and what went wrong, or None)."""
    request = {"args": ["-q", *args] if args else [], "client": CLIENT}
    reply = m.service_call(request)
    if reply is None:
        if not m.ensure_service():
            return None, "Couldn't start the GloryMouseUnlock service"
        reply = m.service_call(request)
        if reply is None:
            return None, "The GloryMouseUnlock service isn't answering"
    return view(reply), None if reply["ok"] else short(reply["error"] or "failed")


def do_run(req):
    shown, error = run([str(x) for x in req.get("args") or []])
    return {"view": shown, "error": error}


def do_hello(req):
    """Everything that never changes, and the first look at the settings."""
    fixed = {
        "lights_off": LIGHTS_OFF, "lift_off": LIFT_OFF, "polling": [str(h) for h in sorted(m.POLLING)], "max_debounce": m.MAX_DEBOUNCE,
        "dpi_min": m.DPI_MIN, "dpi_step": m.DPI_STEP, "max_stages": m.MAX_STAGES, "stage_colors": [c.lstrip("#").lower() for c in m.STAGE_COLORS],
        "kinds": KINDS, "mouse": list(MOUSE_ACTIONS), "media": list(MEDIA_ACTIONS), "dpi": DPI_ACTIONS, "how": HOW,
        "keys": [NO_KEY, *KEY_LABELS], "key_names": {k: key_label(k) for k in macros.KEYS}, "max_steps": macros.MAX_STEPS,
        "vk": {str(k): v for k, v in VK.items()}, "places": {str(k): v for k, v in PLACES.items()},
    }
    ready = m.ensure_service()
    for _ in range(15 if ready else 0):  # the service may still be looking for the mouse
        shown, error = run([])
        if not shown or shown["found"]:
            break
        time.sleep(0.4)
    if not ready:
        shown, error = None, "Couldn't start the GloryMouseUnlock service"
    return {"fixed": fixed, "autostart": bool(m.get_autostart()), "view": shown, "error": error}


def do_autostart(req):
    error = None
    try:
        m.set_autostart(bool(req["on"]))
    except OSError as e:
        error = f"Couldn't change the start-up setting: {e}"
    return {"autostart": bool(m.get_autostart()), "error": error}


def do_bind(req):
    spec = m.normalize_binding(from_form(req["form"], m.load_state().get("macros") or {}))
    return do_run({"args": ["bind", req["button"], spec]})


def do_macro(req):
    """Save a macro, or delete it when there's no text."""
    slot = str(int(req["slot"]))
    if req.get("text") is None:
        return do_run({"args": ["macro", "delete", slot]})
    text = req["text"].strip()
    macros.parse(text)
    return do_run({"args": ["macro", "set", slot, "--", req["name"].strip() or f"Macro {slot}", text]})


def do_count(req):
    try:
        return {"count": len(macros.parse(req["text"].strip()))}
    except ValueError:
        return {"count": None}


def do_record(req):
    """Recorded [action, key, ms since the recording began] -> text."""
    events = [(action, key, float(at)) for action, key, at in req["events"]]
    last = {key: action for action, key, _ in events}
    events += [("up", key, float(req["end"])) for key, action in last.items() if action == "down"]  # still held at the end
    steps = []
    for i, (action, key, at) in enumerate(events):
        ms = round(events[i + 1][2] - at) if req["timing"] and i + 1 < len(events) else macros.TAP
        steps.append([action, key, max(1, min(macros.MAX_WAIT, ms))])
    long = f"Too long: {len(steps)} steps, and the mouse fits {macros.MAX_STEPS}" if len(steps) > macros.MAX_STEPS else None
    return {"text": macros.to_text(steps), "error": long}


def do_creator(req):
    m.open_creator()
    return do_run({})


def do_log(req):
    m.log("window: " + str(req["text"])[:4000])
    return {}


HANDLERS = {"hello": do_hello, "run": do_run, "autostart": do_autostart, "bind": do_bind, "macro": do_macro, "count": do_count,
            "record": do_record, "creator": do_creator, "log": do_log}


def serve():
    """Answer the window, one JSON line at a time, until it closes."""
    sys.stdin.reconfigure(encoding="utf-8-sig")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        if not line.strip():
            continue
        number, answer = None, {}
        try:
            req = json.loads(line)
            number = req.get("id")
            answer = HANDLERS[req["do"]](req)
        except (ValueError, SystemExit) as e:  # something the user can fix, or the service's own message
            answer = {"error": short(e)}
        except Exception as e:  # keep the window alive whatever happens
            m.log(f"window {line.strip()[:500]}: {type(e).__name__}: {e}")
            answer = {"error": f"{type(e).__name__}: {e}"}
        sys.stdout.write(json.dumps({"id": number, "error": None, **answer}) + "\n")
        sys.stdout.flush()
