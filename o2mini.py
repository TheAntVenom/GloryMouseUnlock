"""GloryMouseUnlock command line: open control for Glorious mice. Tested on the Model O2 Mini (wired, USB
320F:827A); the Model O2 and D2 (wired) are supported untested. See DEVICES.

Protocol recovered from Glorious Core's own source; see PROTOCOL.md.

The tool keeps the settings in state.json (next to this script); the first run imports them from Glorious
Core's saved data. Every command sends the complete packet for what it changes, built from that state.
'capture' / 'sync' refresh state.json from what's actually saved on the mouse.

Safety: only the commands in ALLOWED_COMMANDS can ever be sent (see there). Nothing here can reach the
mouse's bootloader or program flash.

lighting
  color ff0000 [--brightness 100]      solid colour
  effect NAME [--colors ..] [--speed N] [--brightness N]
  brightness N                          0-100, keeps the current effect
  off

DPI / performance
  dpi 800                select the stage with 800 DPI, or set the current stage to 800
  dpi-stage 3            select stage 3
  dpi-next / dpi-prev    step through stages
  dpi-stages 400 800 1600 3200      replace the stage list (1-6 stages; 800:26b4ff also sets its colour)
  polling 1000           125 / 250 / 500 / 1000 Hz
  dpi-color 3 00ff00     colour of the DPI light for stage 3
  lod 1|2                lift-off distance
  debounce N             button debounce, 0-16 ms
  motion-sync on|off
  lights-off-after 10    turn the lights off when the mouse hasn't moved for 10 minutes (1-254, or never)

buttons  (left right middle back forward dpi)
  bind back key:PageDown
  bind forward key:ctrl+shift+F5
  bind dpi dpi:cycle-up
  bind back media:PlayPause
  bind forward mouse:middle
  bind dpi dpi-shift:400
  bind back key:ctrl                    (just the modifier, held while you hold the button)
  bind back media:Calculator            (see MEDIA for all of them)
  bind forward macro:1                  (also macro:1:hold, macro:1:toggle, macro:1:x5)
  bind back open:https://example.com    (or a program; the background service opens it)
  bind back disabled
  unbind back            restore the factory function
  bindings               list current bindings

macros  (6, stored on the mouse and shared by its profiles; see macros.py for how to write one)
  macro                  list them
  macro set 1 NAME "ctrl+c 100ms ctrl+v"
  macro delete 1

live effects (streamed to the mouse's RAM only: nothing is saved, no wear)
  live fire --color ff4400 [--speed N] [--brightness N] [--fps 30]   (Ctrl+C stops)
       effects: fire candle waterfall ocean twinkle heartbeat
  creator                open the effects creator in your browser (build effects from layers, live on the mouse)
  effects                list the effects saved in the creator
  play NAME              play a saved effect
  direct 0000ff          all LEDs to one colour, temporarily (until replug or a colour change)
  led-test               light LEDs 1-7 one by one, then restore
  calibrate [print|show|set|reset]   LED colour correction for live effects, e.g.
       calibrate show ff0000 ff4000 --raw      calibrate set --gain 1 0.6 0.7 --gamma 2.2

reading the mouse (read only)
  capture                read the active profile's saved lighting into state.json
  sync                   read lighting + DPI for all profiles into state.json
  read lighting|performance|status

other
  profile 2              switch active onboard profile (1-3)
  status                 print the saved settings
  apply                  re-send everything for the profile
  factory-reset --yes    the mouse's own reset of all 3 profiles (macros stay)
  import-core            (re)import settings from Glorious Core
  list                   show the mouse's HID interfaces
  serve                  JSON-lines bridge on stdin/stdout to the service (used by the Stream Deck plugin)
  service                run the background service (normally started automatically)
  service-stop           stop it: ends any live effect and restores the saved lighting
  autostart on|off       start the service when you log in to Windows

--profile N picks which onboard profile a command edits (default: the active one).
"""
import argparse
import colorsys
import copy
import json
import os
import math
import random
import sys
import threading
import time
import traceback

import hid

# effects.py and creator.py import this file as "o2mini": give them this copy even when it was started as a script.
sys.modules.setdefault("o2mini", sys.modules[__name__])
if not getattr(sys, "frozen", False) and os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the service runs with -I, which leaves it out

import macros  # noqa: E402
from macros import KEYS, key_code  # noqa: E402

APP_NAME = "GloryMouseUnlock"  # also the settings folder name (%APPDATA%\\GloryMouseUnlock): changing it orphans settings
FROZEN = getattr(sys, "frozen", False)  # running as the packaged .exe
HERE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))


def data_dir():
    """Where settings and the log live, shared by the command line, the desktop app and the Stream Deck plugin.
    The packaged .exe files use %APPDATA%\\<APP_NAME>, so every copy of them shares one set of settings; running
    from source keeps them next to the script. O2MINI_HOME overrides both."""
    d = os.environ.get("O2MINI_HOME")
    if not d:
        if not FROZEN:
            return HERE
        d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


DATA_DIR = data_dir()


def register_install():
    """The packaged app records where it's installed, so other interfaces (the Stream Deck plugin) can find
    gmu.exe without being bundled with it. Written each time the packaged app runs; a moved app re-registers."""
    if not FROZEN:
        return
    cli = os.path.join(HERE, "gmu.exe")
    if not os.path.exists(cli):
        return
    path = os.path.join(DATA_DIR, "install.json")
    try:
        with open(path, encoding="utf-8") as f:
            if json.load(f).get("cli") == cli:
                return
    except (OSError, ValueError):
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"cli": cli, "folder": HERE}, f, indent=2)
STATE_PATH = os.path.join(DATA_DIR, "state.json")
LOG_PATH = os.path.join(DATA_DIR, "o2mini.log")
CORE_DATASTORE = os.path.join(os.environ.get("APPDATA", ""), "Glorious Core", "datastore")

WRITE_USAGE_PAGE, WRITE_USAGE = 0xFF01, 0x01
REPORT_ID = 0x07
REPORT_LEN = 64

CMD_SET_PROFILE = 0x01
CMD_SET_LIGHTING = 0x02
CMD_SET_BINDINGS = 0x03
CMD_SET_PERFORMANCE = 0x04
CMD_SET_MACRO = 0x05
CMD_SET_LIGHTS_OFF = 0x06
MACRO_REPORT_LEN = 8 + macros.SLOT_BYTES
FACTORY_RESET = 0xFF  # as the "profile" of CMD_SET_PROFILE

# ---------------------------------------------------------------- lighting

# name -> (HidEffectID, colour slot). Colours start at byte 16 + slot*3; 255 = no colours.
EFFECTS = {
    "off": (0, 255),
    "glorious": (1, 255),
    "seamless-breathing": (2, 255),
    "breathing": (3, 0),
    "solid": (4, 6),
    "breathing-single": (5, 7),
    "tail": (6, 255),
    "rave": (7, 8),
    "wave": (8, 255),
}
EFFECT_COLORS = {"breathing": 6, "rave": 2, "solid": 1, "breathing-single": 1}  # how many colours each can use
CORE_EFFECT_NAMES = {
    "LEDOFF": "off", "GloriousMode": "glorious", "SeamlessBreathing": "seamless-breathing",
    "Breathing": "breathing", "NormallyOn": "solid", "BreathingSingleColor": "breathing-single",
    "Tail": "tail", "Rave": "rave", "Wave": "wave",
}

# ---------------------------------------------------------------- performance

POLLING = {125: 1, 250: 2, 500: 3, 1000: 4}
DPI_MIN, DPI_MAX, DPI_STEP = 100, 26000, 50
MAX_STAGES = 6
MAX_DEBOUNCE = 16  # the firmware turns anything higher into 10
MAX_LIGHTS_OFF = 254  # minutes
STAGE_COLORS = ["#FFA40D", "#26B4FF", "#FF2626", "#18B30A", "#BA01FF", "#00FFFF"]

# ---------------------------------------------------------------- bindings

BUTTONS = {"left": 0, "right": 1, "middle": 2, "back": 3, "forward": 4, "dpi": 5}
SCROLL_SLOTS = {6: (1, 160), 7: (1, 161)}  # wheel up/down, always factory
DEFAULT_BINDINGS = {
    "left": "mouse:left", "right": "mouse:right", "middle": "mouse:middle",
    "back": "mouse:back", "forward": "mouse:forward", "dpi": "dpi:cycle-up",
}
MOUSE_FUNCS = {
    "left": 1, "right": 2, "middle": 3, "back": 4, "forward": 5,
    "scroll-up": 160, "scroll-down": 161, "profile-up": 176, "profile-down": 177,
}
DPI_FUNCS = {"stage-up": 1, "stage-down": 2, "cycle-up": 3, "cycle-down": 4}
MEDIA = {  # consumer-control usage IDs
    "OpenMediaPlayer": 0x0183, "PlayPause": 0x00CD, "Stop": 0x00B7, "Mute": 0x00E2,
    "VolumeUp": 0x00E9, "VolumeDown": 0x00EA, "NextTrack": 0x00B5, "PreviousTrack": 0x00B6,
    "Calculator": 0x0192, "Email": 0x018A, "MyComputer": 0x0194, "BrowserHome": 0x0223, "BrowserSearch": 0x0221,
    "BrowserBack": 0x0224, "BrowserForward": 0x0225, "BrowserRefresh": 0x0227,
}
MODIFIERS = {"ctrl": 1, "control": 1, "shift": 2, "alt": 4, "win": 8, "meta": 8, "gui": 8}
MACRO_MODES = {"once": 1, "hold": 0xE0, "toggle": 0xE1}  # or 2-223: play that many times


def split_keys(arg):
    """"ctrl+shift+A" -> (["ctrl", "shift"], "A"); "ctrl" -> (["ctrl"], None): a modifier by itself."""
    *mods, key = arg.split("+")
    if key.lower() in MODIFIERS:
        mods, key = [*mods, key], None
    mods = [x.lower() for x in mods]
    for x in mods:
        if x not in MODIFIERS:
            raise ValueError(f"{x!r} isn't ctrl, shift, alt or win")
    return mods, key


def split_macro(arg):
    """"1", "1:hold", "1:toggle" or "1:x5" -> (slot, the firmware's mode byte)."""
    slot, _, mode = arg.lower().partition(":")
    slot = int(slot)
    if not 1 <= slot <= macros.SLOTS:
        raise ValueError(f"there are macros 1-{macros.SLOTS}")
    if mode.startswith("x"):
        n = int(mode[1:])
        if not macros.REPEATS[0] <= n <= macros.REPEATS[1]:
            raise ValueError(f"a macro can repeat {macros.REPEATS[0]}-{macros.REPEATS[1]} times")
        return slot, n
    if (mode or "once") not in MACRO_MODES:
        raise ValueError("a macro plays once, hold, toggle or x2-x223")
    return slot, MACRO_MODES[mode or "once"]


def macro_spec(slot, mode):
    name = next((k for k, v in MACRO_MODES.items() if v == mode), f"x{mode}")
    return f"macro:{slot}" + ("" if name == "once" else ":" + name)


def encode_binding(spec):
    """binding spec string -> 4 device bytes"""
    kind, _, arg = spec.partition(":")
    kind = kind.lower()
    if kind == "disabled":
        return [0, 0, 0, 0]
    if kind == "mouse":
        return [1, MOUSE_FUNCS[arg.lower()], 0, 0]
    if kind == "dpi":
        return [0x66, DPI_FUNCS[arg.lower()], 0, 0]
    if kind == "dpi-shift":
        v = int(arg) // DPI_STEP
        return [0x66, 5, v & 0xFF, v >> 8]
    if kind == "key":
        mods, key = split_keys(arg)
        m = 0
        for mod in mods:
            m |= MODIFIERS[mod]
        return [2, m, key_code(key)[1] if key else 0, 0]
    if kind == "macro":
        slot, mode = split_macro(arg)
        return [0x1F + slot, mode, 0, 0]
    if kind == "open":
        if not arg.strip():
            raise ValueError("what should it open?")
        return [4, 1, 0, 0]  # the mouse only reports the press; the background service opens it
    if kind == "media":
        name = next(k for k in MEDIA if k.lower() == arg.lower())
        u = MEDIA[name]
        return [3, u & 0xFF, u >> 8, 0]
    if kind == "raw":
        # A binding read back from the mouse that this tool doesn't name (e.g. a macro set by Glorious Core):
        # kept byte for byte so re-sending the button table doesn't change it.
        b = bytes.fromhex(arg)
        if len(b) != 4:
            raise ValueError("raw binding needs 4 bytes")
        if b[0] >= 0x20 + macros.SLOTS and b[0] != 0x66:
            raise ValueError("that isn't a button action this mouse has")
        return list(b)
    raise ValueError(f"unknown binding {spec!r}")


def decode_binding(b):
    """4 device bytes -> binding spec string (inverse of encode_binding)."""
    t, a, c, d = b
    if t == 0 and a == 0:
        return "disabled"
    if t == 1:
        name = next((k for k, v in MOUSE_FUNCS.items() if v == a), None)
        if name:
            return "mouse:" + name
    if t == 0x66:
        if a == 5:
            return f"dpi-shift:{(c | d << 8) * DPI_STEP}"
        name = next((k for k, v in DPI_FUNCS.items() if v == a), None)
        if name:
            return "dpi:" + name
    if t == 2:
        key = next((k for k, v in KEYS.items() if v == c), None)
        mods = [m for m, bit in (("ctrl", 1), ("shift", 2), ("alt", 4), ("win", 8)) if a & bit]
        if not c and mods:
            return "key:" + "+".join(mods)
        if key:
            return "key:" + "+".join(mods + [key])
    if t == 3:
        u = a | c << 8
        name = next((k for k, v in MEDIA.items() if v == u), None)
        if name:
            return "media:" + name
    if 0x20 <= t < 0x20 + macros.SLOTS and (a in MACRO_MODES.values() or macros.REPEATS[0] <= a <= macros.REPEATS[1]):
        return macro_spec(t - 0x1F, a)
    return "raw:" + bytes(b).hex()


def normalize_binding(spec):
    """Validate and canonicalise a spec; raises on anything unknown."""
    encode_binding(spec)
    kind, _, arg = spec.partition(":")
    kind = kind.lower()
    if kind == "key":
        mods, key = split_keys(arg)
        return "key:" + "+".join(mods + ([key_code(key)[0]] if key else []))
    if kind == "macro":
        return macro_spec(*split_macro(arg))
    if kind == "open":
        return "open:" + arg.strip()
    if kind == "media":
        return "media:" + next(k for k in MEDIA if k.lower() == arg.lower())
    if kind in ("mouse", "dpi", "raw"):
        return f"{kind}:{arg.lower()}"
    return spec if kind != "disabled" else "disabled"


# ---------------------------------------------------------------- state

def default_profile():
    return {
        "lighting": {"effect": "solid", "colors": ["ff0000"], "speed": 50, "brightness": 100},
        "performance": {
            "stages": [{"dpi": d, "color": c} for d, c in zip([400, 800, 1600, 3200], STAGE_COLORS)],
            "stage": 3, "polling": 1000, "lod": 1, "debounce": 2, "motion_sync": False, "lights_off": 0,
        },
        "bindings": dict(DEFAULT_BINDINGS),
    }


def core_binding_to_spec(target):
    t = target.get("bindingType")
    if t == "Keystroke":
        mod = target.get("modifier", "None")
        prefix = "" if mod in (None, "None") else {"Ctrl": "ctrl", "Shift": "shift", "Alt": "alt", "Meta": "win"}[mod] + "+"
        return f"key:{prefix}{target['keyIdentifier']}"
    if t == "MouseFunction":
        f = target.get("functionIdentifier")
        mouse = {"LeftClick": "left", "RightClick": "right", "MiddleClick": "middle", "Forward": "forward",
                 "Back": "back", "ScrollUp": "scroll-up", "ScrollDown": "scroll-down",
                 "ProfileCycleUp": "profile-up", "ProfileCycleDown": "profile-down"}
        dpi = {"DPIStageUp": "stage-up", "DPIStageDown": "stage-down", "DPICycleUp": "cycle-up", "DPICycleDown": "cycle-down"}
        if f in mouse:
            return "mouse:" + mouse[f]
        if f in dpi:
            return "dpi:" + dpi[f]
        if f == "DPIShift":
            return f"dpi-shift:{target.get('dpiShiftValue', 100)}"
    if t == "Multimedia" and target.get("optionType") in MEDIA:
        return "media:" + target["optionType"]
    if t in ("Disable", "None"):
        return "disabled"
    return None


def import_core():
    """Build a state dict from Glorious Core's saved settings, or None if unavailable."""
    try:
        with open(os.path.join(CORE_DATASTORE, "Devices.json"), encoding="utf-8") as f:
            devices = json.load(f)["deviceInstances"]
        with open(os.path.join(CORE_DATASTORE, "DeviceProfiles.json"), encoding="utf-8") as f:
            profiles = {p["id"]: p for p in json.load(f)["profiles"]}
    except (OSError, KeyError, ValueError):
        return None
    dev = next((d for d in devices if d.get("productId") in {x["core_id"] for x in DEVICES}), None)
    if dev is None:
        return None
    state = {"active_profile": 1, "profiles": {}}
    skipped = []
    for idx, pid in enumerate(dev["iterableProfileIds"][:3], start=1):
        p, out = profiles.get(pid), default_profile()
        if pid == dev.get("currentDeviceProfileId"):
            state["active_profile"] = idx
        if p is None:
            state["profiles"][str(idx)] = out
            continue
        lr = p.get("presetLightingRecord") or {}
        if lr:
            out["lighting"] = {
                "effect": CORE_EFFECT_NAMES.get(lr.get("effectIdentifier"), "solid"),
                "colors": ["%02x%02x%02x" % tuple(c[:3]) for c in lr.get("colors", [])],
                "speed": lr.get("speed", 50), "brightness": lr.get("brightness", 100),
            }
        mp = p.get("mousePerformanceRecord") or {}
        if mp.get("DpiStage"):
            out["performance"] = {
                "stages": [{"dpi": s["value"], "color": s["color"]} for s in mp["DpiStage"]],
                "stage": mp.get("dpiSelectIndex", 0) + 1, "polling": mp.get("pollingrate", 1000),
                "lod": mp.get("LodValue", 1), "debounce": mp.get("DebounceValue", 2),
                "motion_sync": bool(mp.get("MotionSyncFlag")),
            }
        layer = (p.get("layers") or {}).get(str(p.get("activeLayerIndex", 0))) or {}
        for bk in ((layer.get("keybindingData") or {}).get("boundKeys") or []):
            button = {"LeftButton": "left", "RightButton": "right", "MiddleButton": "middle",
                      "BackButton": "back", "ForwardButton": "forward", "DPICycleButton": "dpi"}.get(bk["componentIdentifier"])
            spec = core_binding_to_spec(bk.get("target", {}))
            if button and spec:
                out["bindings"][button] = normalize_binding(spec)
            elif button:
                skipped.append(f"profile {idx} {button}: {bk.get('target', {}).get('bindingType')}")
        state["profiles"][str(idx)] = out
    if skipped:
        print("not imported (unsupported in this tool yet, left at factory):", *skipped, sep="\n  ")
    return state


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    state = import_core()
    if state:
        print("first run: imported settings from Glorious Core")
    else:
        state = {"active_profile": 1, "profiles": {str(i): default_profile() for i in (1, 2, 3)}}
    state["needs_sync"] = True  # nothing read from the mouse yet; the app / plugin syncs on start
    save_state(state)
    return state


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_PATH)


# ---------------------------------------------------------------- packets

def ui_to_hw(value):
    """Core's 0-100 slider -> device scale 0-20, the same way Core does it."""
    if value == 0:
        return 0
    return int(value * 20 / 100) if value > 4 else 1


def new_report(cmd, profile):
    buf = bytearray(REPORT_LEN)
    buf[0], buf[1], buf[2] = REPORT_ID, cmd, profile
    return buf


def lighting_report(profile, light):
    hid_id, slot = EFFECTS[light["effect"]]
    colors = [bytes.fromhex(c) for c in light["colors"]][:EFFECT_COLORS.get(light["effect"], 1)]
    buf = new_report(CMD_SET_LIGHTING, profile)
    buf[3] = hid_id
    buf[4] = max(1, ui_to_hw(light["speed"]))
    buf[5] = ui_to_hw(light["brightness"])
    if light["effect"] == "breathing":
        buf[6] = max(len(colors) - 1, 0)
    if slot != 255:
        off = 16 + slot * 3
        for c in colors:
            if off + 3 > REPORT_LEN:
                break
            buf[off:off + 3] = c
            off += 3
    return buf


def performance_report(profile, perf):
    buf = new_report(CMD_SET_PERFORMANCE, profile)
    buf[3] = perf["stage"]
    buf[4] = len(perf["stages"])
    buf[5] = perf["lod"]
    buf[6] = min(MAX_DEBOUNCE, perf["debounce"])
    buf[7] = POLLING[perf["polling"]]
    buf[8] = 1 if perf["motion_sync"] else 0
    buf[9] = perf.get("lights_off") or 0xFF  # the mouse replaces this with the value from CMD_SET_LIGHTS_OFF
    for i, s in enumerate(perf["stages"]):
        off = 16 + 8 * i
        v = round(s["dpi"] / DPI_STEP)
        buf[off], buf[off + 1] = v >> 8, v & 0xFF
        buf[off + 2:off + 5] = bytes.fromhex(s["color"].lstrip("#"))
    return buf


def bindings_report(profile, bindings):
    buf = new_report(CMD_SET_BINDINGS, profile)
    for name, slot in BUTTONS.items():
        buf[8 + slot * 4: 12 + slot * 4] = bytes(encode_binding(bindings.get(name, DEFAULT_BINDINGS[name])))
    for slot, (a, b) in SCROLL_SLOTS.items():
        buf[8 + slot * 4], buf[9 + slot * 4] = a, b
    return buf


def macro_reports(saved):
    """All six macros (state.json's "macros"). Always all of them, with the same step count: see macros.py."""
    count = max([1] + [len(x["steps"]) for x in saved.values()])
    out = []
    for i in range(macros.SLOTS):
        buf = bytearray(MACRO_REPORT_LEN)
        buf[0], buf[1], buf[2] = REPORT_ID, CMD_SET_MACRO, i
        buf[8:] = macros.encode((saved.get(str(i + 1)) or {}).get("steps"), count)
        out.append(buf)
    return out


def lights_off_report(minutes):
    return new_report(CMD_SET_LIGHTS_OFF, minutes or 0xFF)


def direct_all_report(rgb):
    buf = new_report(CMD_DIRECT_ALL, 0)
    buf[3:6] = rgb
    return buf


def direct_leds_report(colors):
    """colors: LED_COUNT (r, g, b) tuples for LEDs 1..7."""
    buf = new_report(CMD_DIRECT_LEDS, 0)
    for i, (r, g, b) in enumerate(colors[:LED_COUNT], start=1):
        off = 8 + 3 * i
        buf[off:off + 3] = bytes(max(0, min(255, round(v))) for v in (r, g, b))
    return buf


def parse_lighting(block):
    """A saved lighting block (07 82 reply) -> the same shape as state.json's lighting."""
    names = {v[0]: k for k, v in EFFECTS.items()}
    effect = names.get(block[3], "solid")
    slot = EFFECTS[effect][1]
    count = {"breathing": block[6] + 1, "rave": 2}.get(effect, 1)
    colors = []
    if slot != 255:
        for i in range(count):
            off = 16 + (slot + i) * 3
            colors.append(block[off:off + 3].hex())
    return {"effect": effect, "colors": colors or ["ffffff"], "speed": block[4] * 5, "brightness": block[5] * 5}


def parse_performance(block, old):
    count = max(1, min(MAX_STAGES, block[4]))
    stages = []
    for i in range(count):
        off = 16 + 8 * i
        stages.append({"dpi": ((block[off] << 8) | block[off + 1]) * DPI_STEP,
                       "color": "#" + block[off + 2:off + 5].hex().upper()})
    polling = {v: k for k, v in POLLING.items()}.get(block[7], old.get("polling", 1000))
    return {"stages": stages, "stage": max(1, min(count, block[3])), "polling": polling,
            "lod": block[5], "debounce": block[6], "motion_sync": bool(block[8]),
            "lights_off": 0 if block[9] == 0xFF else block[9]}


# ---------------------------------------------------------------- live effects
# Rendered on the PC and streamed with the RAM-only direct command (07 07): nothing is stored on the mouse,
# so running an effect all day causes no wear. The mouse's own brightness setting doesn't apply in direct
# mode (the firmware skips its effect renderer), so brightness is applied here.

LIVE_EFFECTS = ("fire", "candle", "waterfall", "ocean", "twinkle", "heartbeat")


class Noise:
    """Smooth 1-D value noise, one independent track per LED."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.points = {}

    def __call__(self, track, x):
        i = math.floor(x)
        f = x - i
        f = f * f * (3 - 2 * f)
        a = self._pt(track, i)
        b = self._pt(track, i + 1)
        return a + (b - a) * f

    def _pt(self, track, i):
        key = (track, i)
        if key not in self.points:
            if len(self.points) > 4000:
                self.points.clear()
            self.points[key] = self.rng.random()
        return self.points[key]


def mix(c1, c2, t):
    return tuple(a + (b - a) * t for a, b in zip(c1, c2))


def scale(c, k):
    return tuple(max(0, min(255, round(v * k))) for v in c)


def to_hsv(c):
    return colorsys.rgb_to_hsv(*(v / 255 for v in c))


def from_hsv(h, s, v):
    return tuple(max(0, min(255, round(x * 255))) for x in colorsys.hsv_to_rgb(h % 1.0, s, max(0.0, min(1.0, v))))


def toward_warm(h, amount):
    """Nudge a red/orange/yellow hue toward yellow (fire, candle). Other hues are left alone so a blue or green
    flame stays blue or green."""
    if h < 1 / 6:
        return h + min(amount, 1 / 6 - h)
    if h > 0.9:
        return h + amount
    return h


# ---- colour correction ---------------------------------------------------------------------------------
# The mouse's LEDs don't show RGB values the way a monitor does: their green and blue are relatively strong,
# so bright reds drift toward pink/white. Live effects pass through this correction (per-channel gain, then a
# gamma curve) before they're sent. It lives in state.json ("calibration") and only affects what this tool
# draws; the mouse's built-in effects use its own colour handling.

DEFAULT_CALIBRATION = {"gain": [1.0, 1.0, 1.0], "gamma": 1.0}


def correct(c, cal):
    g = cal.get("gamma", 1.0)
    gains = cal.get("gain", [1.0, 1.0, 1.0])
    return tuple(max(0, min(255, round(255 * ((v / 255) ** g) * k))) for v, k in zip(c, gains))


class LiveEffect:
    """Effects keep the chosen hue: bright moments are brighter versions of the same colour (fire and candle
    only lean slightly toward yellow at their peaks), never blends toward white."""

    def __init__(self, name, color, speed, brightness, calibration=None):
        self.name, self.speed, self.brightness = name, speed, brightness
        self.base = tuple(bytes.fromhex(color))
        self.h, self.s, self.v = to_hsv(self.base)
        self.rate = 0.25 + speed / 50  # 0.25x .. 2.25x
        self.noise = Noise(name)
        self.sparks = [0.0] * LED_COUNT
        self.calibration = calibration or DEFAULT_CALIBRATION

    def frame(self, t):
        f = getattr(self, "_" + self.name)
        k = self.brightness / 100
        return [correct(scale(c, k), self.calibration) for c in f(t * self.rate)]

    def lit(self, level, hue_shift=0.0, sat=1.0):
        """The base colour at `level` (0-1) of its own brightness, optionally warmed / desaturated a little."""
        return from_hsv(self.h + hue_shift, self.s * sat, self.v * level)

    def _fire(self, t):
        out = []
        for i in range(LED_COUNT):
            n = self.noise(i, t * 3.2) * 0.7 + self.noise(i + 50, t * 9) * 0.3
            out.append(self.lit(0.22 + 0.78 * n ** 1.3, hue_shift=toward_warm(self.h, 0.045 * n ** 2) - self.h))
        return out

    def _candle(self, t):
        slow = self.noise(100, t * 1.1)
        fast = self.noise(101, t * 7)
        gust = max(0.0, self.noise(102, t * 0.35) - 0.72) * 2.4  # occasional dips
        level = max(0.15, 0.62 + 0.25 * slow + 0.13 * fast - gust)
        shift = toward_warm(self.h, 0.02 * fast) - self.h
        return [self.lit(level * (0.93 + 0.07 * self.noise(i, t * 2)), hue_shift=shift) for i in range(LED_COUNT)]

    def _waterfall(self, t):
        out = []
        for i in range(LED_COUNT):
            phase = i / LED_COUNT - t * 0.7
            v = 0.5 + 0.5 * math.sin(2 * math.pi * phase * 1.3)
            self.sparks[i] *= 0.82
            if random.random() < 0.012 * self.rate:
                self.sparks[i] = 1.0  # set after the decay so a spark's first frame is full brightness
            level = 0.15 + 0.6 * v ** 2
            out.append(self.lit(level + (1 - level) * self.sparks[i]))  # sparkle = full brightness, same hue
        return out

    def _ocean(self, t):
        out = []
        for i in range(LED_COUNT):
            w = 0.5 + 0.25 * math.sin(t * 1.3 + i * 0.9) + 0.25 * math.sin(t * 0.7 - i * 0.5)
            out.append(self.lit(0.3 + 0.7 * w ** 1.5, sat=1.0 - 0.15 * w ** 3))  # crests a touch paler, like foam
        return out

    def _twinkle(self, t):
        out = []
        for i in range(LED_COUNT):
            self.sparks[i] *= 0.9
            if random.random() < 0.02 * self.rate:
                self.sparks[i] = 1.0
            out.append(self.lit(0.15 + 0.85 * self.sparks[i]))
        return out

    def _heartbeat(self, t):
        p = t % 1.2
        beat = math.exp(-((p - 0.1) / 0.05) ** 2) + 0.6 * math.exp(-((p - 0.33) / 0.06) ** 2)
        return [self.lit(0.12 + 0.88 * min(1.0, beat))] * LED_COUNT


def make_effect(live, calibration=None):
    """The effect that a state.json "live" entry describes."""
    if live["name"] == "custom":
        import effects
        return effects.CustomEffect(live["effect"], calibration)
    return LiveEffect(live["name"], live["color"], live["speed"], live["brightness"], calibration)


class LiveEngine:
    """Background thread that streams an effect to the mouse."""

    def __init__(self, mouse, fps=30, watch=False):
        self.mouse, self.fps, self.watch = mouse, fps, watch
        self.effect = None
        self.thread = None
        self.stop_event = threading.Event()
        self.held = False  # Windows is shutting down: nothing may light the mouse up again

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, effect):
        self.stop(restore=False)
        if self.held:
            return
        self.effect = effect
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self, restore=True):
        was = self.running
        if was:
            self.stop_event.set()
            self.thread.join(timeout=2)
        self.thread = None
        self.effect = None
        if was and restore:
            restore_saved_lighting(self.mouse)
        return was

    def _taken_over(self):
        """True if another copy of the tool (e.g. the command line) took over the lighting: it clears or changes
        "live" in state.json, and this engine then steps aside instead of painting over it."""
        try:
            m = os.path.getmtime(STATE_PATH)
            if m == self._mtime:
                return False
            self._mtime = m
            with open(STATE_PATH, encoding="utf-8") as f:
                live = json.load(f).get("live")
        except (OSError, ValueError):
            return False
        e = self.effect
        return (not live or live.get("owner", OWNER) != OWNER
                or live.get("name") != e.name or live.get("color") != bytes(e.base).hex())

    def _run(self):
        t0 = time.perf_counter()
        period = 1 / self.fps
        nxt = t0
        self._mtime = None
        checked = t0
        shown, sent_at = None, 0.0
        while not self.stop_event.is_set():
            if self.watch and time.perf_counter() - checked > 0.5:
                checked = time.perf_counter()
                if self._taken_over():
                    break
            frame = self.effect.frame(time.perf_counter() - t0)
            # An unchanged picture is repeated only once a second: the mouse keeps it, the repeat covers a replug.
            if frame != shown or time.perf_counter() - sent_at > 1.0:
                if not self.mouse.send_raw(direct_leds_report(frame)):
                    shown = None
                    self.stop_event.wait(1.0)  # unplugged: try again in a second
                    nxt = time.perf_counter()
                    continue
                shown, sent_at = frame, time.perf_counter()
            nxt += period
            delay = nxt - time.perf_counter()
            if delay < -0.25:  # fell far behind (system sleep etc.): resync instead of bursting
                nxt = time.perf_counter()
            self.stop_event.wait(max(0.0, delay))


def restore_saved_lighting(mouse):
    """Put the mouse back on its saved lighting after direct mode. There is no non-writing way to leave direct
    mode, so this re-sends the saved lighting block as it is: one settings-EEPROM write, same as a colour change."""
    status = mouse.read(CMD_READ_STATUS)
    profile = status[2] if status[2] in (1, 2, 3) else 1
    block = mouse.read(CMD_READ_LIGHTING, profile)
    if block[3] > 8 or not 0 < block[4] <= 20 or block[5] > 20:
        raise SystemExit(f"saved lighting looks wrong, not re-sending it: {block[:8].hex(' ')}")
    buf = new_report(CMD_SET_LIGHTING, profile)
    buf[3:46] = block[3:46]
    mouse.send(buf, delay=0.03)


# ---------------------------------------------------------------- device

# Safety: the ONLY commands this tool will ever send, per mouse. Everything else is refused before it reaches USB.
#   01-04  the settings commands Glorious Core itself sends to these mice (profile, lighting, buttons,
#          performance); they store settings in the mouse's settings EEPROM, never in its program flash
#   07, 23 direct LED colours: RAM only, nothing stored anywhere          } found by disassembling the O2 Mini's
#   81-85  read saved settings back: read only                            } firmware; only enabled where checked
#   05     macros, and 06 the lights-off time: settings EEPROM. 01 FF: the mouse's own factory reset of its settings.
#          Core sends 05 too; 06 and 01 FF were found in the firmware. Only for the firmware version they were
#          checked in ("extras"), and only with values the firmware has room for (see check_packet).
# Never allowed on any mouse: 30 (reboots into the firmware-update bootloader), 26 (writes the MCU's program
# flash), 25 / 88 (write sensor registers), and anything not decoded.
CORE_COMMANDS = {0x01, 0x02, 0x03, 0x04}
DIRECT_COMMANDS = {0x07, 0x23}
READ_COMMANDS = {0x81, 0x82, 0x83, 0x84}
EXTRA_COMMANDS = {0x05, 0x06, 0x85}

# Supported mice. All three use the same handler in Glorious Core (MouseV2WiredDeviceHandler), so the settings
# commands are identical. Live effects and reading settings back depend on firmware details checked only on the
# O2 Mini, so they stay off for the others until their firmware is checked the same way.
DEVICES = [
    {"key": "o2-mini-wired", "core_id": "ModelO2MiniWired", "name": "Model O2 Mini (wired)", "vid": 0x320F, "pid": 0x827A,
     "tested": True, "direct": True, "readback": True, "checked_firmware": 0x5017, "dpi_max": 26000},
    {"key": "o2-wired", "core_id": "ModelO2Wired", "name": "Model O2 (wired)", "vid": 0x320F, "pid": 0x823A,
     "tested": False, "direct": False, "readback": False, "dpi_max": 26000},
    {"key": "d2-wired", "core_id": "ModelD2Wired", "name": "Model D2 (wired)", "vid": 0x320F, "pid": 0x825A,
     "tested": False, "direct": False, "readback": False, "dpi_max": 19000},
]


def allowed_commands(device):
    cmds = set(CORE_COMMANDS)
    if device.get("direct"):
        cmds |= DIRECT_COMMANDS
    if device.get("readback"):
        cmds |= READ_COMMANDS
    if device.get("extras"):
        cmds |= EXTRA_COMMANDS
    return cmds


CMD_DIRECT_LEDS = 0x07
CMD_DIRECT_ALL = 0x23
CMD_READ_STATUS = 0x81
CMD_READ_LIGHTING = 0x82
CMD_READ_PERFORMANCE = 0x84
CMD_READ_BINDINGS = 0x83
CMD_READ_MACRO = 0x85
READ_LEN = 520  # feature report 7 is 520 bytes when read back
LED_COUNT = 7   # direct mode addresses LEDs 1-7


def check_packet(buf, device=DEVICES[0]):
    if len(buf) < 3 or buf[0] != REPORT_ID or len(buf) != (MACRO_REPORT_LEN if buf[1] == CMD_SET_MACRO else REPORT_LEN):
        raise SystemExit(f"refusing malformed packet: {bytes(buf[:4]).hex(' ')}")
    cmd, arg = buf[1], buf[2]
    if cmd not in allowed_commands(device):
        raise SystemExit(f"refusing command {cmd:#04x}: not on the safe list for the {device['name']}")
    ok = True
    if cmd == CMD_SET_PROFILE:
        ok = arg in (1, 2, 3) or (arg == FACTORY_RESET and device.get("extras"))
    elif cmd in (CMD_SET_LIGHTING, CMD_SET_BINDINGS, CMD_SET_PERFORMANCE, CMD_READ_LIGHTING, CMD_READ_BINDINGS, CMD_READ_PERFORMANCE):
        ok = arg in (1, 2, 3)
    elif cmd in (CMD_SET_MACRO, CMD_READ_MACRO):
        ok = arg < macros.SLOTS and (cmd == CMD_READ_MACRO or 0 < buf[8] <= macros.MAX_STEPS)
    if not ok:
        raise SystemExit(f"refusing command {cmd:#04x} with {arg:#04x}: outside what the mouse has room for")


def find_listener():
    """Where the mouse reports presses of buttons set to open something."""
    for dev in DEVICES:
        for d in hid.enumerate(dev["vid"], dev["pid"]):
            if d["usage_page"] == 0xFF00 and d["usage"] == 0xFF00:
                return d["path"]
    return None


def find_devices():
    """(device, hid path) for every supported mouse plugged in, tested models first."""
    found = []
    for dev in DEVICES:
        for d in hid.enumerate(dev["vid"], dev["pid"]):
            if d["usage_page"] == WRITE_USAGE_PAGE and d["usage"] == WRITE_USAGE:
                firmware = d.get("release_number") or 0
                found.append((dict(dev, firmware=f"{firmware:04x}",
                                   extras=bool(firmware) and firmware == dev.get("checked_firmware")), d["path"]))
    return found


class Mouse:
    """Opens the first supported mouse on first use and reopens it once if a send fails (e.g. after a replug).
    Every packet passes check_packet() for that model first, so nothing off its safe list can be sent."""

    def __init__(self):
        self.dev = None
        self.device = None  # entry from DEVICES, known once opened
        self.verbose = True
        self.lock = threading.RLock()  # the live-effect thread and commands share the device

    def ensure_open(self):
        with self.lock:
            if self.dev is None:
                self._open()
        return self.device

    def _check(self, buf):
        # Before the mouse is known, only the commands every supported model shares are allowed.
        check_packet(buf, self.device or {"name": "mouse"})

    def send_raw(self, buf):
        """One packet, no logging or pacing; returns False instead of raising if the mouse is gone."""
        with self.lock:
            try:
                if self.dev is None:
                    self._open()
            except (OSError, ValueError, SystemExit):
                return False
            self._check(buf)  # a refused packet raises; it never counts as "mouse gone"
            try:
                if self.dev.send_feature_report(bytes(buf)) >= 0:
                    return True
            except (OSError, ValueError):
                pass
            self.close()
            return False

    def read(self, cmd, arg=0):
        """Ask the mouse for a saved block (07 8x arg) and return the 520-byte reply."""
        buf = new_report(cmd, arg)
        with self.lock:
            for i in range(30):
                if i % 10 == 0:  # ask again now and then, in case another program's question replaced ours
                    self.send(buf, delay=0.1 if cmd == CMD_READ_MACRO else 0.03)
                try:
                    data = bytes(self.dev.get_feature_report(REPORT_ID, READ_LEN))
                except (OSError, ValueError) as e:
                    self.close()
                    raise SystemExit(f"read failed: {e}")
                # The mouse prepares the reply in the background, and until it's done hands out the previous one or
                # one that's still empty. A macro's step count is normally never 0 (never written: 255), so 0 means
                # not done, unless it stays that way.
                if len(data) > 8 and data[1] == cmd and (cmd == CMD_READ_STATUS or data[2] == arg) and (
                        cmd != CMD_READ_MACRO or data[8] or i >= 9):
                    return data
                time.sleep(0.03)
        raise SystemExit(f"unexpected reply to {cmd:#04x}: {data[:9].hex(' ')}")

    def _open(self):
        found = find_devices()
        if not found:
            names = ", ".join(d["name"] for d in DEVICES)
            raise SystemExit(f"no supported mouse found ({names}). Is it plugged in by cable?")
        device, path = found[0]
        dev = hid.device()
        dev.open_path(path)
        self.dev, self.device = dev, device

    def send(self, buf, delay=0.05):
        if self.verbose:
            print("->", bytes(buf).hex(" "))
        with self.lock:
            for attempt in (1, 2):
                if self.dev is None:
                    self._open()
                self._check(buf)
                try:
                    if self.dev.send_feature_report(bytes(buf)) >= 0:
                        break
                    err = self.dev.error()
                except (OSError, ValueError) as e:
                    err = str(e)
                self.close()
                if attempt == 2:
                    raise SystemExit(f"send failed: {err}")
            time.sleep(delay)  # Core waits 30-150 ms between packets; the EEPROM needs ~5 ms per write

    def close(self):
        with self.lock:
            if self.dev is not None:
                try:
                    self.dev.close()
                finally:
                    self.dev = None


# ---------------------------------------------------------------- commands

def hex_color(c):
    c = c.lstrip("#").lower()
    bytes.fromhex(c)
    if len(c) != 6:
        raise argparse.ArgumentTypeError(f"bad colour {c!r}, expected RRGGBB")
    return c


def pct(v):
    v = int(v)
    if not 0 <= v <= 100:
        raise argparse.ArgumentTypeError("must be 0-100")
    return v


def dpi_value(v):
    v = int(v)
    if not DPI_MIN <= v <= DPI_MAX:
        raise argparse.ArgumentTypeError(f"DPI must be {DPI_MIN}-{DPI_MAX}")
    return round(v / DPI_STEP) * DPI_STEP


def stage_value(v):
    """800 or 800:26b4ff -> (dpi, colour or None)"""
    dpi, _, color = v.partition(":")
    return dpi_value(dpi), hex_color(color) if color else None


def lights_off_value(v):
    if v.lower() in ("never", "off", "0"):
        return 0
    v = int(v)
    if not 1 <= v <= MAX_LIGHTS_OFF:
        raise argparse.ArgumentTypeError(f"must be 1-{MAX_LIGHTS_OFF} minutes, or never")
    return v


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", type=int, choices=(1, 2, 3), help="onboard profile to edit (default: active)")
    ap.add_argument("-q", "--quiet", action="store_true", help="don't print packets")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser

    s("list"); s("status"); s("apply"); s("import-core"); s("off"); s("bindings")
    s("dpi-next"); s("dpi-prev")
    p = s("color"); p.add_argument("rgb", type=hex_color); p.add_argument("--brightness", type=pct)
    p = s("effect"); p.add_argument("name", choices=EFFECTS)
    p.add_argument("--colors", nargs="*", type=hex_color); p.add_argument("--speed", type=pct); p.add_argument("--brightness", type=pct)
    p = s("brightness"); p.add_argument("value", type=pct)
    p = s("profile"); p.add_argument("index", type=int, choices=(1, 2, 3))
    p = s("dpi"); p.add_argument("value", type=dpi_value)
    p = s("dpi-stage"); p.add_argument("index", type=int, choices=range(1, MAX_STAGES + 1))
    p = s("dpi-stages"); p.add_argument("values", type=stage_value, nargs="+", metavar="DPI[:RRGGBB]")
    p.add_argument("--stage", type=int, choices=range(1, MAX_STAGES + 1), help="the stage to use")
    p = s("polling"); p.add_argument("hz", type=int, choices=sorted(POLLING))
    p = s("lod"); p.add_argument("value", type=int, choices=(1, 2))
    p = s("debounce"); p.add_argument("value", type=int, choices=range(0, MAX_DEBOUNCE + 1), metavar=f"0-{MAX_DEBOUNCE}")
    p = s("motion-sync"); p.add_argument("value", choices=("on", "off"))
    p = s("dpi-color"); p.add_argument("index", type=int, choices=range(1, MAX_STAGES + 1)); p.add_argument("rgb", type=hex_color)
    p = s("lights-off-after"); p.add_argument("minutes", type=lights_off_value, metavar=f"1-{MAX_LIGHTS_OFF}|never")
    p = s("macro"); p.add_argument("action", nargs="?", default="list", choices=("list", "set", "delete"))
    p.add_argument("slot", nargs="?", type=int, choices=range(1, macros.SLOTS + 1)); p.add_argument("name", nargs="?")
    p.add_argument("steps", nargs="?")
    p = s("factory-reset"); p.add_argument("--yes", action="store_true")
    s("capture"); s("sync"); s("live-stop")
    p = s("read"); p.add_argument("what", choices=("lighting", "performance", "status"))
    p = s("direct"); p.add_argument("rgb", type=hex_color)
    p = s("live"); p.add_argument("name", choices=LIVE_EFFECTS); p.add_argument("--color", type=hex_color, default="ff5a00")
    p.add_argument("--speed", type=pct, default=50); p.add_argument("--brightness", type=pct, default=100)
    p.add_argument("--fps", type=int, default=30, choices=range(5, 61), metavar="5-60")
    p.add_argument("--seconds", type=float, help="command line only: stop after this long")
    s("effects", help="list the effects saved in the effects creator")
    p = s("play", help="play an effect from the effects creator")
    p.add_argument("name", nargs="?", default="")
    p.add_argument("--json", help="play these effect settings instead of a saved effect")
    p = s("led-test"); p.add_argument("--seconds", type=float, default=1.5)
    p = s("calibrate", help="LED colour correction for live effects")
    p.add_argument("action", nargs="?", default="print", choices=("print", "show", "set", "reset"))
    p.add_argument("colors", nargs="*", type=hex_color, help="for 'show': colours to show one at a time")
    p.add_argument("--gain", nargs=3, type=float, metavar=("R", "G", "B"), help="for 'set': per-channel gain 0-1")
    p.add_argument("--gamma", type=float, help="for 'set': gamma curve (1 = none, 2.2 = typical)")
    p.add_argument("--hold", type=float, default=4.0, help="for 'show': seconds per colour")
    p.add_argument("--loops", type=int, default=2, help="for 'show': times through the list")
    p.add_argument("--raw", action="store_true", help="for 'show': skip the correction")
    p = s("bind"); p.add_argument("button", choices=BUTTONS); p.add_argument("action")
    p.add_argument("--force", action="store_true", help="allow changing the left button")
    p = s("unbind"); p.add_argument("button", choices=BUTTONS)
    return ap


def parse_bindings(block, old):
    """Saved button table (07 83 reply) -> bindings dict; buttons whose bytes look wrong keep their old value."""
    out = dict(old)
    for name, slot in BUTTONS.items():
        b = block[8 + slot * 4: 12 + slot * 4]
        if b[0] == 4 and str(old.get(name, "")).startswith("open:"):
            continue  # the mouse only knows that it opens something; what is in state.json
        if b[0] in (0, 1, 2, 3, 4, 0x66) or 0x20 <= b[0] < 0x20 + macros.SLOTS:
            out[name] = decode_binding(b)
    return out


def sync_from_mouse(state, mouse, full=True, profile=None):
    """Read what's saved on the mouse into state.json (read only). full=False reads just one profile's lighting.
    Returns the profile that was read (the active one unless `profile` is given)."""
    if not mouse.device.get("readback"):
        raise SystemExit(f"reading settings back isn't enabled for the {mouse.device['name']} (untested)")
    status = mouse.read(CMD_READ_STATUS)
    if status[2] in (1, 2, 3):
        state["active_profile"] = status[2]
    profiles = (1, 2, 3) if full else (profile or state["active_profile"],)
    for p in profiles:
        prof = state["profiles"][str(p)]
        lb = mouse.read(CMD_READ_LIGHTING, p)
        if lb[3] <= 8:
            prof["lighting"] = parse_lighting(lb)
        if full:
            pb = mouse.read(CMD_READ_PERFORMANCE, p)
            if 1 <= pb[4] <= MAX_STAGES and pb[7] in POLLING.values():
                prof["performance"] = parse_performance(pb, prof["performance"])
            bb = mouse.read(CMD_READ_BINDINGS, p)
            prof["bindings"] = parse_bindings(bb, prof["bindings"])
    if full and mouse.device.get("extras"):
        saved = {}
        for i in range(macros.SLOTS):
            steps = macros.decode(mouse.read(CMD_READ_MACRO, i)[8:8 + 248])
            old = (state.get("macros") or {}).get(str(i + 1))
            if steps:
                saved[str(i + 1)] = old if old and old["steps"] == steps else {"name": f"Macro {i + 1}", "steps": steps}
        state["macros"] = saved
    state.pop("needs_sync", None)
    save_state(state)
    return profiles[0]


def write_macros(state, mouse):
    """Store state.json's macros on the mouse, then read them back to be sure."""
    reports = macro_reports(state.get("macros") or {})
    with mouse.lock:  # a live effect's frames arriving halfway through would end up in the macro
        for attempt in range(3):
            for buf in reports:
                mouse.send(buf, delay=0.25)
            reports = [buf for buf in reports if bytes(mouse.read(CMD_READ_MACRO, buf[2])[8:8 + 247]) != bytes(buf[8:8 + 247])]
            if not reports:
                return
    raise SystemExit(f"macro {reports[0][2] + 1} didn't arrive on the mouse correctly; try again")


def macro_users(state, slot):
    """Buttons that play this macro, in words."""
    return [f"{b} (profile {p})" for p, prof in state["profiles"].items() for b, spec in prof["bindings"].items()
            if spec.startswith("macro:") and split_macro(spec[6:])[0] == slot]


LIGHTING_COMMANDS = {"color", "effect", "off", "apply", "profile", "direct", "led-test"}


NEEDS_DIRECT = {"direct", "live", "play", "led-test"}
NEEDS_READBACK = {"read", "capture", "sync"}


def require(mouse, feature, what):
    dev = mouse.ensure_open()
    if not dev.get(feature):
        raise SystemExit(f"{what} isn't enabled for the {dev['name']} yet: it's only been checked on the "
                         "Model O2 Mini. Settings, DPI and buttons work.")


def extras(mouse, what):
    dev = mouse.ensure_open()
    if not dev.get("extras"):
        raise SystemExit(f"{what}: only for the Model O2 Mini with firmware 5017, where it's been checked. "
                         f"This is a {dev['name']} with firmware {dev.get('firmware', '?')}.")


def run_mouse_reads(a, state, mouse, engine):
    """Commands that read from the mouse or drive direct / live mode. Returns (handled, result)."""
    if a.cmd in NEEDS_DIRECT or (a.cmd == "calibrate" and a.action == "show"):
        require(mouse, "direct", "Live lighting")
        require(mouse, "readback", "Live lighting")  # stopping an effect reads the saved lighting back
    if a.cmd in NEEDS_READBACK:
        require(mouse, "readback", "Reading settings from the mouse")
    takes_lighting = a.cmd in LIGHTING_COMMANDS or a.cmd in ("live", "play") or (a.cmd == "calibrate" and a.action == "show")
    ours = engine is not None and engine.running and (state.get("live") or {}).get("owner") == OWNER
    if takes_lighting and state.get("live") and not ours:
        # A live effect is running in another copy (the Stream Deck plugin, the desktop app or the command line):
        # tell it to step aside, and give it a moment to notice before we draw.
        set_live(state, None)
        time.sleep(0.8)
    if a.cmd == "read":
        cmd = {"lighting": CMD_READ_LIGHTING, "performance": CMD_READ_PERFORMANCE, "status": CMD_READ_STATUS}[a.what]
        block = mouse.read(cmd, a.profile or state["active_profile"])
        print(block[:72].hex(" "))
        if a.what == "lighting":
            print(json.dumps(parse_lighting(block)))
        return True, {"raw": block[:72].hex()}

    if a.cmd in ("capture", "sync"):
        p = sync_from_mouse(state, mouse, full=a.cmd == "sync", profile=a.profile)
        result = {"profile": p, "lighting": state["profiles"][str(p)]["lighting"]}
        print(json.dumps(result))
        return True, result

    if a.cmd == "direct":
        if engine:
            engine.stop(restore=False)
            set_live(state, None)
        mouse.send(direct_all_report(bytes.fromhex(a.rgb)), delay=0.01)
        return True, None

    if a.cmd == "led-test":
        # Lights LEDs 1-7 one at a time in direct mode, so you can see where each one is.
        if engine:
            engine.stop(restore=False)
            set_live(state, None)
        for i in range(LED_COUNT):
            frame = [(0, 0, 0)] * LED_COUNT
            frame[i] = (255, 255, 255)
            print(f"LED {i + 1}")
            mouse.send(direct_leds_report(frame), delay=a.seconds)
        restore_saved_lighting(mouse)
        return True, None

    if a.cmd == "calibrate":
        cal = dict(DEFAULT_CALIBRATION, **(state.get("calibration") or {}))
        if a.action == "reset":
            cal = dict(DEFAULT_CALIBRATION)
        if a.action == "set":
            if a.gain:
                if not all(0 < g <= 1 for g in a.gain):
                    raise SystemExit("gains must be between 0 and 1")
                cal["gain"] = list(a.gain)
            if a.gamma:
                if not 0.5 <= a.gamma <= 3.5:
                    raise SystemExit("gamma must be 0.5-3.5")
                cal["gamma"] = a.gamma
        if a.action in ("set", "reset"):
            state["calibration"] = cal
            save_state(state)
            if engine and engine.running:
                engine.effect.calibration = cal
        if a.action == "show":
            # Shows each colour in temporary (RAM-only) direct mode, then puts the saved lighting back.
            if not a.colors:
                raise SystemExit("give the colours to show, e.g. calibrate show ff0000 ff4000")
            if engine:
                engine.stop(restore=False)
                set_live(state, None)
            for loop in range(a.loops):
                for n, c in enumerate(a.colors, 1):
                    rgb = bytes.fromhex(c)
                    shown = rgb if a.raw else bytes(correct(rgb, cal))
                    print(f"{n}: {c} (sent {shown.hex()})")
                    mouse.send(direct_all_report(shown), delay=a.hold)
            restore_saved_lighting(mouse)
        print(json.dumps(cal))
        return True, cal

    if a.cmd == "live":
        eff = LiveEffect(a.name, a.color, a.speed, a.brightness, state.get("calibration"))
        if engine is None:  # command line: run in the foreground
            engine = LiveEngine(mouse, a.fps)
            engine.start(eff)
            print(f"live {a.name} running; Ctrl+C to stop")
            try:
                end = time.time() + a.seconds if a.seconds else None
                while end is None or time.time() < end:
                    time.sleep(0.2)
            except KeyboardInterrupt:
                pass
            engine.stop(restore=True)
            return True, None
        engine.fps = a.fps
        play_live(state, engine, {"name": a.name, "color": a.color, "speed": a.speed, "brightness": a.brightness,
                                  "fps": a.fps, "owner": OWNER}, eff)
        return True, None

    if a.cmd == "play":
        import effects
        if engine is None:
            raise SystemExit("custom effects play through the GloryMouseUnlock service")
        try:
            effect = effects.clean_effect(json.loads(a.json)) if a.json else effects.find(a.name)
        except ValueError as e:
            raise SystemExit(f"can't play that effect: {e}")
        engine.fps = 30
        play_live(state, engine, custom_live(effect), effects.CustomEffect(effect, state.get("calibration")))
        return True, None

    if a.cmd == "live-stop":
        if engine:
            engine.stop(restore=True)
        set_live(state, None)
        return True, None

    if a.cmd == "brightness" and engine and engine.running:
        # While a live effect runs, the brightness control dims the effect itself (nothing is stored).
        engine.effect.brightness = a.value
        live = dict(state.get("live") or {})
        live["brightness"] = a.value
        if live.get("effect"):
            live["effect"] = dict(live["effect"], bright=a.value)
        set_live(state, live)
        return True, None

    if engine and engine.running and a.cmd in LIGHTING_COMMANDS:
        engine.stop(restore=False)  # the new lighting replaces the effect
        set_live(state, None)
    return False, None


OWNER = str(os.getpid())  # tags the live effect this copy is streaming, so other copies know to step aside


def custom_live(effect, **extra):
    """state.json "live" entry for an effect from the effects creator. The colour is a fixed placeholder, so editing
    the effect never looks like another copy taking over."""
    return {"name": "custom", "title": effect["name"], "color": "ffffff", "speed": 50, "brightness": effect["bright"],
            "fps": 30, "owner": OWNER, "effect": effect, **extra}


def set_live(state, live):
    state["live"] = live
    save_state(state)


def play_live(state, engine, live, effect):
    """Play a live effect. One that's already playing with the same settings carries on instead of starting over."""
    was = state.get("live") or {}
    same = engine.running and all(was.get(k) == v for k, v in live.items())
    set_live(state, live)
    if not same:
        engine.start(effect)  # after set_live, so its takeover check sees its own entry


def run(a, mouse=None, engine=None):
    if a.cmd == "list":
        any_found = False
        for dev in DEVICES:
            for d in hid.enumerate(dev["vid"], dev["pid"]):
                any_found = True
                status = "tested" if dev["tested"] else "UNTESTED"
                print(f"{dev['name']} [{status}] iface {d['interface_number']} usage {d['usage_page']:#06x}/{d['usage']:#06x}")
        if not any_found:
            print("no supported mouse found")
        return

    if a.cmd == "effects":
        import effects
        saved = effects.load_library()
        names = sorted(saved, key=str.lower)
        print("\n".join(names) if names else "no saved effects yet (make one with: creator)")
        return [{"name": n, "colors": effects.picture(saved[n])} for n in names]

    if a.cmd == "import-core":
        state = import_core()
        if not state:
            raise SystemExit("no Model O2 Mini (wired) settings found in Glorious Core's datastore")
        save_state(state)
        print("imported; run 'apply' to send them to the mouse")
        return

    state = load_state()
    pnum = a.profile or state["active_profile"]
    prof = state["profiles"][str(pnum)]
    light, perf, binds = prof["lighting"], prof["performance"], prof["bindings"]

    if a.cmd == "macro" and a.action == "list":
        saved = state.get("macros") or {}
        for i in range(1, macros.SLOTS + 1):
            x = saved.get(str(i))
            print(f"{i}  {x['name']}: {macros.to_text(x['steps'])}" if x else f"{i}  (empty)")
        return
    if a.cmd == "status":
        print(json.dumps({"active_profile": state["active_profile"], "editing": pnum, **prof}, indent=2))
        return
    if a.cmd == "bindings":
        for b in BUTTONS:
            print(f"{b:8} {binds.get(b, DEFAULT_BINDINGS[b])}")
        return

    own = mouse is None
    if own:
        mouse = Mouse()
    mouse.verbose = not a.quiet
    try:
        handled, result = run_mouse_reads(a, state, mouse, engine)
    except BaseException:
        if own:
            mouse.close()
        raise
    if handled:
        if own:
            mouse.close()
        return result

    before = copy.deepcopy(state)
    send = []  # packets to send

    if a.cmd == "color":
        light.update(effect="solid", colors=[a.rgb])
        if a.brightness is not None:
            light["brightness"] = a.brightness
        send.append(lighting_report(pnum, light))
    elif a.cmd == "effect":
        light["effect"] = a.name
        most = EFFECT_COLORS.get(a.name, 0)
        if a.colors and len(a.colors) > most:
            raise SystemExit(f"{a.name} uses {f'at most {most}' if most else 'no'} color{'s' * (most != 1)}")
        if a.colors:
            light["colors"] = a.colors
        if a.speed is not None:
            light["speed"] = a.speed
        if a.brightness is not None:
            light["brightness"] = a.brightness
        send.append(lighting_report(pnum, light))
    elif a.cmd == "brightness":
        light["brightness"] = a.value
        send.append(lighting_report(pnum, light))
    elif a.cmd == "off":
        light["effect"] = "off"
        send.append(lighting_report(pnum, light))

    elif a.cmd in ("dpi", "dpi-stage", "dpi-next", "dpi-prev", "dpi-stages", "dpi-color", "polling", "lod", "debounce", "motion-sync"):
        stages = perf["stages"]
        if a.cmd == "dpi":
            match = next((i for i, s in enumerate(stages) if s["dpi"] == a.value), None)
            if match is not None:
                perf["stage"] = match + 1
            else:
                stages[perf["stage"] - 1]["dpi"] = a.value
        elif a.cmd == "dpi-stage":
            if a.index > len(stages):
                raise SystemExit(f"only {len(stages)} stages defined")
            perf["stage"] = a.index
        elif a.cmd == "dpi-next":
            perf["stage"] = perf["stage"] % len(stages) + 1
        elif a.cmd == "dpi-prev":
            perf["stage"] = (perf["stage"] - 2) % len(stages) + 1
        elif a.cmd == "dpi-stages":
            if len(a.values) > MAX_STAGES:
                raise SystemExit(f"at most {MAX_STAGES} stages")
            old_colors = [s["color"] for s in stages] + STAGE_COLORS[len(stages):]
            perf["stages"] = [{"dpi": v, "color": f"#{c.upper()}" if c else old_colors[i]} for i, (v, c) in enumerate(a.values)]
            perf["stage"] = min(a.stage or perf["stage"], len(a.values))
        elif a.cmd == "dpi-color":
            if a.index > len(stages):
                raise SystemExit(f"only {len(stages)} stages defined")
            stages[a.index - 1]["color"] = "#" + a.rgb.upper()
        elif a.cmd == "polling":
            perf["polling"] = a.hz
        elif a.cmd == "lod":
            perf["lod"] = a.value
        elif a.cmd == "debounce":
            perf["debounce"] = a.value
        elif a.cmd == "motion-sync":
            perf["motion_sync"] = a.value == "on"
        dpi_max = mouse.ensure_open().get("dpi_max", DPI_MAX)
        too_high = [s["dpi"] for s in perf["stages"] if s["dpi"] > dpi_max]
        if too_high:
            raise SystemExit(f"the {mouse.device['name']} goes up to {dpi_max} DPI (asked for {too_high[0]})")
        send.append(performance_report(pnum, perf))
        print(f"profile {pnum}: stage {perf['stage']}/{len(perf['stages'])} = "
              f"{perf['stages'][perf['stage'] - 1]['dpi']} DPI")

    elif a.cmd == "bind":
        if a.button == "left" and not a.force:
            raise SystemExit("refusing to rebind the left button without --force (you could lose clicking)")
        try:
            spec = normalize_binding(a.action)
        except (ValueError, KeyError, StopIteration) as e:
            raise SystemExit(f"bad binding {a.action!r}: {e}")
        if spec.startswith("macro:"):
            extras(mouse, "Macros")
            if str(split_macro(spec[6:])[0]) not in (state.get("macros") or {}):
                raise SystemExit(f"macro {spec[6:7]} is empty; make it first")
            if len({mouse.read(CMD_READ_MACRO, i)[8] for i in range(macros.SLOTS)}) > 1:
                write_macros(state, mouse)  # made by Core: give them all the same step count (see macros.py)
        dpi_max = mouse.ensure_open().get("dpi_max", DPI_MAX)
        if spec.startswith("dpi-shift:") and not DPI_MIN <= int(spec[10:]) <= dpi_max:
            raise SystemExit(f"DPI must be {DPI_MIN}-{dpi_max}")
        binds[a.button] = spec
        send.append(bindings_report(pnum, binds))
        print(f"profile {pnum}: {a.button} -> {binds[a.button]}")
    elif a.cmd == "unbind":
        binds[a.button] = DEFAULT_BINDINGS[a.button]
        send.append(bindings_report(pnum, binds))

    elif a.cmd == "lights-off-after":
        extras(mouse, "The lights-off time")
        active = str(state["active_profile"])
        for prof in state["profiles"].values():
            prof["performance"]["lights_off"] = a.minutes
        # The mouse saves it with the active profile only; re-sending a profile's DPI settings saves it there too.
        send.append(lights_off_report(a.minutes))
        send += [performance_report(int(p), state["profiles"][p]["performance"]) for p in sorted(state["profiles"]) if p != active]
        send.append(performance_report(int(active), state["profiles"][active]["performance"]))
        print("lights off " + (f"after {a.minutes} min without moving the mouse" if a.minutes else "never"))

    elif a.cmd == "macro":
        extras(mouse, "Macros")
        if a.slot is None:
            raise SystemExit(f"which macro? 1-{macros.SLOTS}")
        saved = state.setdefault("macros", {})
        if a.action == "set":
            if not a.name or a.steps is None:
                raise SystemExit('usage: macro set 1 NAME "ctrl+c 100ms ctrl+v"')
            try:
                saved[str(a.slot)] = {"name": " ".join(a.name.split())[:40] or f"Macro {a.slot}", "steps": macros.parse(a.steps)}
            except ValueError as e:
                raise SystemExit(f"that macro won't work: {e}")
        else:
            used = macro_users(state, a.slot)
            if used:
                raise SystemExit(f"macro {a.slot} is used by {', '.join(used)}; change that first")
            saved.pop(str(a.slot), None)
        write_macros(state, mouse)

    elif a.cmd == "factory-reset":
        extras(mouse, "The factory reset")
        if not a.yes:
            raise SystemExit("this resets lighting, DPI and buttons on all 3 profiles; add --yes if you're sure")
        if engine:
            engine.stop(restore=False)
        state["live"] = None
        mouse.send(new_report(CMD_SET_PROFILE, FACTORY_RESET), delay=1.5)  # it rewrites every profile
        mouse.send(new_report(CMD_SET_PROFILE, 1), delay=0.2)
        for prof in state["profiles"].values():
            prof["bindings"] = dict(DEFAULT_BINDINGS)
        sync_from_mouse(state, mouse, full=True)
        before = copy.deepcopy(state)

    elif a.cmd == "profile":
        state["active_profile"] = a.index
        send.append(new_report(CMD_SET_PROFILE, a.index))
    elif a.cmd == "apply":
        send += [lighting_report(pnum, light), performance_report(pnum, perf), bindings_report(pnum, binds)]

    if send and pnum != state["active_profile"] and a.cmd != "profile":
        # The mouse starts using whatever it's sent, whichever profile that's for: load the active one again.
        send.append(new_report(CMD_SET_PROFILE, state["active_profile"]))

    try:
        for buf in send:
            mouse.send(buf, delay=0.15 if len(send) > 1 else 0.03)
    finally:
        if own:
            mouse.close()
    if state != before:
        save_state(state)


def device_info(mouse):
    d = mouse.device
    if not d:
        return None
    return {"name": d["name"], "tested": d["tested"], "live": bool(d.get("direct") and d.get("readback")),
            "readback": bool(d.get("readback")), "dpi_max": d.get("dpi_max", DPI_MAX),
            "firmware": d.get("firmware"), "extras": bool(d.get("extras"))}


COMMAND_LOCK = threading.RLock()  # one command at a time per process (serve loop, start-up retry, desktop app)
STARTUP_RETRY = 2.0  # seconds between looks for a mouse that isn't there yet


DARK_PATH = os.path.join(DATA_DIR, "lights-out")  # there while the lights are off for a shutdown


def watch_for_shutdown(going, staying):
    """Windows shutting down or signing out: going() runs as soon as Windows says so, and staying() if it's then
    cancelled. Windows tells programs in groups; this one asks to be in the first group ordinary programs can be in,
    so the lights go off before Windows gets round to ending programs. That needs no admin rights and delays nothing.
    The messages only go to windows, so this makes one that's never shown."""
    import ctypes
    from ctypes import wintypes as W
    kernel, user = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
    if not kernel.SetProcessShutdownParameters(0x3FE, 0):
        log("couldn't ask to hear about shutdowns early")
    LRESULT = ctypes.c_ssize_t
    PROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    user.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    user.DefWindowProcW.restype = LRESULT
    user.CreateWindowExW.restype = W.HWND
    user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", W.UINT), ("proc", PROC), ("extra", ctypes.c_int), ("extra2", ctypes.c_int),
                    ("instance", W.HINSTANCE), ("icon", W.HICON), ("cursor", W.HANDLE), ("brush", W.HBRUSH),
                    ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]

    def proc(window, message, wparam, lparam):
        if message in (0x11, 0x16):  # WM_QUERYENDSESSION, WM_ENDSESSION (wparam 0: the shutdown was cancelled)
            try:
                (going if message == 0x11 else staying if not wparam else (lambda: None))()
            except Exception:
                log(traceback.format_exc())
            return 1 if message == 0x11 else 0  # 1: fine to shut down, nothing here holds it up
        return user.DefWindowProcW(window, message, wparam, lparam)

    def run():
        handler = PROC(proc)  # kept alive for as long as the window
        kind = WNDCLASS(proc=handler, instance=kernel.GetModuleHandleW(None), name="GloryMouseUnlock service")
        user.RegisterClassW(ctypes.byref(kind))
        if not user.CreateWindowExW(0, kind.name, kind.name, 0, 0, 0, 0, 0, None, None, kind.instance, None):
            log("couldn't watch for shutdowns")
            return
        message = W.MSG()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user.TranslateMessage(ctypes.byref(message))
            user.DispatchMessageW(ctypes.byref(message))

    threading.Thread(target=run, daemon=True, name="shutdown").start()


def startup(mouse, engine, resume=True, wait=False):
    """Shared start-up for the plugin server and the desktop app: find the mouse, read its saved settings into
    state.json where that's supported (read only), and resume a live effect that was running before.

    wait=True: if the mouse isn't there yet (at boot Stream Deck can start before Windows has set the mouse up, or
    it's simply unplugged), keep looking in the background and finish start-up as soon as it appears."""
    try:
        mouse.ensure_open()
    except SystemExit:
        if wait:
            threading.Thread(target=_startup_when_found, args=(mouse, engine, resume), daemon=True).start()
        return
    with COMMAND_LOCK:
        _startup_found(mouse, engine, resume)


def _startup_when_found(mouse, engine, resume):
    while True:
        time.sleep(STARTUP_RETRY)
        with COMMAND_LOCK:
            if mouse.device is None:  # a command may have opened it meanwhile
                try:
                    mouse.ensure_open()
                except SystemExit:
                    continue
            log(f"start-up: found the {mouse.device['name']}")
            _startup_found(mouse, engine, resume)
            return


def _startup_found(mouse, engine, resume):
    dev = mouse.device
    state = load_state()
    if dev.get("readback"):
        try:
            sync_from_mouse(state, mouse, full=True)
        except Exception:
            log("start-up sync failed\n" + traceback.format_exc())
    live = state.get("live")  # re-read: a command while we waited may have stopped or replaced the effect
    if resume and live and dev.get("direct") and not engine.running:
        try:
            set_live(state, dict(live, owner=OWNER))
            engine.fps = live.get("fps", 30)
            engine.start(make_effect(live, state.get("calibration")))
        except Exception:
            log("could not resume live effect\n" + traceback.format_exc())
    if os.path.exists(DARK_PATH):  # the lights were turned off for a shutdown, and the mouse may have stayed on since
        try:
            if not engine.running and dev.get("readback"):
                restore_saved_lighting(mouse)
            os.remove(DARK_PATH)
        except (OSError, SystemExit):
            log("could not put the lighting back after a shutdown\n" + traceback.format_exc())


# ---------------------------------------------------------------- who controls what ("owners")
#
# Every interface names itself ("Stream Deck", "GloryMouseUnlock app", "command line", or any name another project
# sends). Whoever last changed something holds that area: state.json "owners" says who, what and when, and a
# running live effect records its client in state.json "live". Interfaces use this to show who has the lighting and
# to drop their own "on" look when someone else takes over.

DPI_COMMANDS = {"dpi", "dpi-stage", "dpi-next", "dpi-prev", "dpi-stages", "dpi-color", "polling", "lod", "debounce",
                "motion-sync"}
OUTSIDE = "outside GloryMouseUnlock"


def _what(a, state):
    if a.cmd == "live":
        return f"Live: {a.name.title()}"
    if a.cmd == "play":
        return f"Live: {(state.get('live') or {}).get('title', 'custom effect')}"
    if a.cmd == "color":
        return f"Color #{a.rgb}"
    if a.cmd == "effect":
        return f"Effect: {a.name}"
    if a.cmd == "off":
        return "Lights off"
    if a.cmd == "live-stop":
        return "Saved lighting"
    if a.cmd == "direct":
        return f"Temporary color #{a.rgb}"
    if a.cmd == "brightness":
        return f"Brightness {a.value}%"
    if a.cmd == "profile":
        return f"Profile {a.index}"
    if a.cmd == "factory-reset":
        return "Factory settings"
    if a.cmd in DPI_COMMANDS:
        perf = state["profiles"][str(state["active_profile"])]["performance"]
        return f"{perf['stages'][perf['stage'] - 1]['dpi']} DPI" if a.cmd.startswith("dpi") else a.cmd.replace("-", " ").title()
    return a.cmd


def record_owner(a, client, effect_was_running):
    """After a successful command: note who now holds the areas it changed."""
    areas = []
    if a.cmd in LIGHTING_COMMANDS or a.cmd in ("live", "play", "live-stop") or (a.cmd == "calibrate" and a.action == "show"):
        areas.append("lighting")
    if a.cmd == "brightness" and not effect_was_running:  # dimming a running effect leaves it with its owner
        areas.append("lighting")
    if a.cmd in DPI_COMMANDS:
        areas.append("dpi")
    if a.cmd == "profile":
        areas.append("profile")
    if a.cmd in ("bind", "unbind") or (a.cmd == "macro" and a.action != "list"):
        areas.append("buttons")
    if a.cmd == "factory-reset":
        areas += ["lighting", "dpi", "profile", "buttons"]
    if not areas:
        return
    state = load_state()
    owners = state.setdefault("owners", {})
    for area in areas:
        owners[area] = {"client": client, "what": _what(a, state), "at": time.time()}
    if a.cmd in ("live", "play") and state.get("live"):
        state["live"]["client"] = client
    save_state(state)


_core = {"at": 0.0, "running": False}


def core_running():
    """Is Glorious Core open? It can overwrite settings, so interfaces warn about it. Checked at most every 5 s."""
    if time.time() - _core["at"] > 5:
        import subprocess
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Glorious Core.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=5, creationflags=0x08000000).stdout
            _core["running"] = "Glorious Core.exe" in out
        except (OSError, subprocess.SubprocessError):
            pass
        _core["at"] = time.time()
    return _core["running"]


# ---------------------------------------------------------------- background service
#
# One background process (the "service") owns the mouse and runs live effects. Every interface (the command line,
# the desktop app, the Stream Deck plugin) sends it commands over a local named pipe, so closing an interface never
# stops an effect, and two interfaces never fight over the mouse. The service starts on demand, or with Windows if
# the user turns that on.

APP_VERSION = "1.3.2"
# Clients restart a service that runs different code: the version for the packaged app, the file time from source.
CODE_STAMP = APP_VERSION if FROZEN else "src-%.0f" % max(
    os.path.getmtime(os.path.join(os.path.dirname(os.path.abspath(__file__)), f)) for f in ("o2mini.py", "effects.py", "creator.py", "macros.py"))
KEY_PATH = os.path.join(DATA_DIR, "service.key")  # shared secret: only this user's copies can connect


def _pipe_name():
    # hash() is randomised per process for str; use a stable digest so every process agrees on the name.
    import hashlib
    return r"\\.\pipe\GloryMouseUnlock-" + hashlib.sha1(os.path.normcase(DATA_DIR).encode()).hexdigest()[:12]


PIPE = _pipe_name()


def _key(create=False):
    try:
        with open(KEY_PATH, "rb") as f:
            k = f.read()
        if len(k) >= 16:
            return k
    except OSError:
        pass
    if not create:
        return None
    import secrets
    k = secrets.token_bytes(32)
    with open(KEY_PATH, "wb") as f:
        f.write(k)
    return k


def service_call(req, timeout=None):
    """Send one request to the service and return its reply; None if the service isn't running."""
    from multiprocessing.connection import Client
    key = _key()
    if key is None:
        return None
    try:
        conn = Client(PIPE, family="AF_PIPE", authkey=key)
    except (OSError, EOFError):
        return None
    try:
        conn.send(req)
        if timeout is not None and not conn.poll(timeout):
            return None
        return conn.recv()
    except (OSError, EOFError):
        return None
    finally:
        conn.close()


def service_command():
    """How to start the service without any window."""
    if FROZEN:
        gmu = os.path.join(HERE, "gmu.exe")
        return [gmu, "service"] if os.path.exists(gmu) else [sys.executable, "--background"]
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [pyw if os.path.exists(pyw) else sys.executable, "-I", os.path.abspath(__file__), "service"]


def ensure_service(wait=10.0):
    """Make sure the right version of the service is running; start it if not. Returns True when it answers."""
    import subprocess
    r = service_call({"ping": True}, timeout=3)
    if r and r.get("stamp") == CODE_STAMP:
        return True
    if r:  # an older copy: ask it to step down (it restores the lighting; the new one resumes the effect)
        service_call({"quit": True}, timeout=5)
        for _ in range(50):
            if service_call({"ping": True}, timeout=1) is None:
                break
            time.sleep(0.1)
    env = dict(os.environ)
    if FROZEN:  # the service unpacks its own copy instead of sharing this short-lived process's temp folder
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = 0x00000200 | 0x08000000  # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    for extra in (0x01000000, 0):  # CREATE_BREAKAWAY_FROM_JOB, so it outlives the app that started it
        try:
            subprocess.Popen(service_command(), creationflags=flags | extra, close_fds=True, cwd=HERE, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            break
        except OSError:
            continue
    end = time.time() + wait
    while time.time() < end:
        r = service_call({"ping": True}, timeout=1)
        if r and r.get("stamp") == CODE_STAMP:
            return True
        time.sleep(0.2)
    return False


def open_creator():
    """Open the effects creator (a page served by the service on this PC only) in the default browser."""
    import webbrowser
    if not ensure_service():
        raise SystemExit("couldn't start the GloryMouseUnlock service")
    r = service_call({"creator": True}, timeout=10)
    if not r or not r.get("url"):
        raise SystemExit((r or {}).get("error") or "the effects creator didn't start")
    webbrowser.open(r["url"])


def listen_for_buttons(stopping):
    """Buttons set to "open:" something: the mouse only reports the press, and this opens it. Listening is read only,
    and only happens while the active profile has such a button."""
    def targets():
        try:
            state = load_state()
            binds = state["profiles"][str(state["active_profile"])]["bindings"]
            return {slot: binds[b][5:] for b, slot in BUTTONS.items() if binds.get(b, "").startswith("open:")}
        except Exception:  # state.json being replaced, or unreadable
            return {}

    dev = None
    while not stopping.is_set():
        try:
            if dev is None:
                path = find_listener() if targets() else None
                if path is None:
                    stopping.wait(2.0)
                    continue
                dev = hid.device()
                dev.open_path(path)
            data = dev.read(64, 2000)
            if not data:
                if not targets():
                    dev.close()
                    dev = None
                continue
            if len(data) >= 4 and data[0] == 4 and data[1] == 0xF7 and data[2] & 0x80:
                target = targets().get((data[2] & 0x0F) << 4 | data[3])
                if target:
                    log(f"button opens {target}")
                    open_target(target)
        except Exception as e:  # unplugged, or the target can't be opened
            log(f"button listener: {type(e).__name__}: {e}")
            if dev is not None:
                try:
                    dev.close()
                except Exception:
                    pass
            dev = None
            stopping.wait(2.0)


def open_target(target):
    os.startfile(target)


def service():
    """The background service: owns the mouse, runs live effects, answers requests on the named pipe."""
    import contextlib
    import io
    from multiprocessing.connection import Listener

    try:
        listener = Listener(PIPE, family="AF_PIPE", authkey=_key(create=True))
    except OSError:
        return  # already running
    log(f"service started ({CODE_STAMP})")
    parser = build_parser()
    mouse = Mouse()
    mouse.verbose = False
    engine = LiveEngine(mouse, watch=True)  # still steps aside for direct-mode tools such as demo.py
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        startup(mouse, engine, wait=True)
    stopping = threading.Event()
    watch = {"baseline": None}

    def lights_out():
        """Shutting down: turn the lights off first, before anything else. It's the temporary colour mode, so nothing
        is saved on the mouse; the next start-up puts the lighting back."""
        engine.held = True
        engine.stop(restore=False)
        dev = mouse.device
        if dev and dev.get("direct"):
            mouse.send_raw(direct_all_report(b"\0\0\0"))
            open(DARK_PATH, "w").close()
        log("Windows is shutting down: lights off")

    def lights_on():
        engine.held = False
        log("the shutdown was cancelled")
        with COMMAND_LOCK:
            _startup_found(mouse, engine, True)

    watch_for_shutdown(lights_out, lights_on)

    def execute(args, client):
        ok, err, result = True, None, None
        captured = io.StringIO()
        try:
            if args and engine.held:
                ok, err = False, "Windows is shutting down"
            elif args:
                with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                    try:
                        with COMMAND_LOCK:
                            a = parser.parse_args(args)
                            was_running = engine.running
                            result = run(a, mouse, engine)
                            record_owner(a, client, was_running)
                            watch["baseline"] = None  # our own change: don't report it as an outside one
                    except SystemExit as e:
                        if e.code not in (0, None):
                            ok, err = False, str(e.code) if not isinstance(e.code, int) else captured.getvalue().strip()
        except Exception as e:
            ok, err = False, f"{type(e).__name__}: {e}"
            log(traceback.format_exc())
        if not ok:
            log(f"service {' '.join(args)}\n{err}")
        try:
            state = load_state()
        except Exception:
            state = None
        return {"ok": ok, "error": err, "result": result, "output": captured.getvalue(), "live_running": engine.running,
                "device": device_info(mouse), "core_running": core_running(), "state": state}

    def watch_mouse():
        """Notice changes made outside GloryMouseUnlock (Glorious Core, the mouse's own DPI button) by reading the
        mouse's saved settings every few seconds (read only), and record them as an outside owner."""
        while not stopping.wait(3.0):
            dev = mouse.device
            if not dev or not dev.get("readback") or engine.held or not COMMAND_LOCK.acquire(blocking=False):
                continue
            try:
                prof = mouse.read(CMD_READ_STATUS)[2]
                if prof not in (1, 2, 3):
                    continue
                seen = (prof, bytes(mouse.read(CMD_READ_LIGHTING, prof)[3:46]),
                        bytes(mouse.read(CMD_READ_PERFORMANCE, prof)[3:72]))
                old, watch["baseline"] = watch["baseline"], seen
                if old is None or old == seen:
                    continue
                state = load_state()
                sync_from_mouse(state, mouse, full=True)
                who = "Glorious Core" if core_running() else OUTSIDE
                changed = [area for area, i in (("profile", 0), ("lighting", 1), ("dpi", 2)) if old[i] != seen[i]]
                state = load_state()
                owners = state.setdefault("owners", {})
                where = "in Glorious Core" if who == "Glorious Core" else "on the mouse or by another program"
                for area in changed:
                    owners[area] = {"client": who, "what": "changed " + where, "at": time.time()}
                save_state(state)
                log(f"outside change: {', '.join(changed)} ({who})")
            except (SystemExit, Exception):
                pass  # unplugged mid-read and the like: try again next time
            finally:
                COMMAND_LOCK.release()

    threading.Thread(target=watch_mouse, daemon=True).start()
    threading.Thread(target=listen_for_buttons, args=(stopping,), daemon=True).start()

    from creator import Creator
    creator = Creator(mouse, engine, execute)

    def handle(conn):
        try:
            while True:
                req = conn.recv()
                if req.get("ping"):
                    conn.send({"ok": True, "stamp": CODE_STAMP, "pid": os.getpid()})
                elif req.get("creator"):
                    try:
                        conn.send({"ok": True, "url": creator.url()})
                    except OSError as e:
                        conn.send({"ok": False, "error": f"couldn't start the effects creator: {e}"})
                elif req.get("quit"):
                    conn.send({"ok": True})
                    stopping.set()
                    service_call({"ping": True}, timeout=1)  # wakes accept() below
                    return
                else:
                    conn.send(execute([str(x) for x in req.get("args", [])], str(req.get("client") or "unknown")))
        except (EOFError, OSError):
            pass
        finally:
            conn.close()

    while not stopping.is_set():
        try:
            conn = listener.accept()
        except Exception:  # a client with the wrong key, or a broken connection
            continue
        if stopping.is_set():
            conn.close()
            break
        threading.Thread(target=handle, args=(conn,), daemon=True).start()
    listener.close()
    creator.close()
    with COMMAND_LOCK:
        try:
            engine.stop(restore=True)  # "live" stays in state.json, so the next service resumes the effect
        except BaseException:
            pass
        mouse.close()
    log("service stopped")


def serve():
    """Line-based JSON bridge for the Stream Deck plugin, forwarding to the background service.

    in:  {"id": 1, "args": ["dpi", "800"]}     ("args": ["state"] just returns the state, ["creator"] opens the
                                                effects creator, ["effects"] lists the saved effects as the result)
    out: {"id": 1, "ok": true, "error": null, "result": ..., "live_running": ..., "device": ..., "state": {...}}

    When Stream Deck closes, only this bridge ends: the service, and any live effect, keeps running.
    """
    # Always UTF-8 on the pipes (the packaged .exe would otherwise use the Windows code page); -sig drops a BOM.
    sys.stdin.reconfigure(encoding="utf-8-sig")
    sys.stdout.reconfigure(encoding="utf-8")
    if not ensure_service():
        log("serve: could not start the service")
    for line in sys.stdin:
        line = line.strip().lstrip("\ufeff")
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id, args = req.get("id"), [str(x) for x in req.get("args", [])]
            if args == ["creator"]:
                try:
                    open_creator()
                except SystemExit as e:
                    raise RuntimeError(e.code)
            args = [] if args in (["state"], ["creator"]) else ["-q", *args]
            client = str(req.get("client") or "Stream Deck")
            reply = service_call({"args": args, "client": client})
            if reply is None and ensure_service():  # the service was stopped or restarted: try once more
                reply = service_call({"args": args, "client": client})
            if reply is None:
                reply = {"ok": False, "error": "the GloryMouseUnlock service isn't running", "state": None}
        except Exception as e:
            reply = {"ok": False, "error": f"{type(e).__name__}: {e}", "state": None}
            log(traceback.format_exc())
        reply.pop("output", None)
        sys.stdout.write(json.dumps({"id": req_id, **reply}) + "\n")
        sys.stdout.flush()


# ---------------------------------------------------------------- start with Windows (opt-in)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command():
    if FROZEN:
        app = os.path.join(HERE, APP_NAME + ".exe")
        exe = app if os.path.exists(app) else sys.executable
        return f'"{exe}" --background' if exe == app else f'"{exe}" service'
    return " ".join(f'"{x}"' if " " in x or "\\" in x else x for x in service_command())


def get_autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, APP_NAME)[0]
    except OSError:
        return None


def set_autostart(on):
    """Start the service when you log in to Windows, so live effects come back without opening anything."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError:
                pass


def main():
    register_install()
    cmd = sys.argv[1:2]
    if cmd == ["serve"]:
        serve()
        return
    if cmd == ["window"]:  # the desktop window's other half: see window.py
        import window
        window.serve()
        return
    if cmd == ["service"]:
        service()
        return
    if cmd == ["service-stop"]:
        print("stopped" if service_call({"quit": True}, timeout=5) else "not running")
        return
    if cmd == ["creator"]:
        open_creator()
        print("the effects creator is open in your browser")
        return
    if cmd == ["autostart"]:
        if sys.argv[2:3] in (["on"], ["off"]):
            set_autostart(sys.argv[2] == "on")
        print("start with Windows:", "on" if get_autostart() else "off")
        return
    a = build_parser().parse_args()  # parse here first, for local error messages and --help
    try:
        if a.cmd not in ("list", "effects") and not (a.cmd == "live" and a.seconds):
            # Through the service when it's running; a live effect starts it, so the effect outlives this command.
            running = service_call({"ping": True}, timeout=3) is not None
            if running or a.cmd in ("live", "play"):
                if not ensure_service():
                    raise SystemExit("could not start the GloryMouseUnlock service")
                r = service_call({"args": sys.argv[1:], "client": "command line"})
                if r is None:
                    raise SystemExit("the GloryMouseUnlock service stopped")
                if r.get("output"):
                    print(r["output"], end="")
                if not r["ok"]:
                    raise SystemExit(r["error"])
                return
        run(a)
        record_owner(a, "command line", False)
    except SystemExit as e:
        if e.code not in (0, None) and not isinstance(e.code, int):
            log(str(e.code))
        raise
    except Exception:
        log(traceback.format_exc())
        raise


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(sys.argv[1:]) + "\n" + msg + "\n")
    except OSError:
        pass


if __name__ == "__main__":
    main()
