"""Macros: key names, the text form people write, and the form the mouse stores.

A macro is a list of steps [action, key, wait]: action is "down" or "up", and wait is the time in ms before the next
step. The mouse keeps 6 macros, shared by its 3 profiles, and plays them by itself: no program has to run.

As text, steps are separated by spaces:

    A  Enter  F5  left-click  wheel-up      press and let go
    ctrl+shift+Escape                       the same for a combination
    +W  -W                                  hold down, let go
    250ms                                   wait this long
    "Hello!"                                type this (US keyboard layout)

What the mouse stores (checked in its firmware, v5017): byte 0 is the number of steps, then 3 bytes per step: wait
(15 bits, high byte first; the top bit means "down") and a code. Codes up to B6 and E0-E7 are keyboard keys, B7-BB
mouse buttons, C0/C1 the wheel.

The firmware remembers only one step count, that of the macro it loaded last, and uses it for all six. So all six are
always written with the same count, the shorter ones filled up with steps that do nothing.
"""
import re

SLOTS = 6  # the firmware has memory for exactly this many; a higher number would overwrite other memory
SLOT_BYTES = 256
MAX_STEPS = 82  # as many as can also be read back from the mouse
MAX_WAIT = 32767  # ms, per step
TAP = 10  # ms a key is held, and the gap after it, unless the text says otherwise
REPEATS = (2, 223)

# USB HID keyboard usage IDs, named like browser KeyboardEvent.code (Core uses the same names)
KEYS = {f"Key{c}": 4 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
KEYS.update({f"Digit{d}": 29 + d for d in range(1, 10)} | {"Digit0": 39})
KEYS.update({f"F{n}": 57 + n for n in range(1, 13)})
KEYS.update({f"F{n}": 0x68 + n - 13 for n in range(13, 25)})
KEYS.update({f"Numpad{n}": 88 + n for n in range(1, 10)} | {"Numpad0": 98})
KEYS.update({
    "Enter": 40, "Escape": 41, "Backspace": 42, "Tab": 43, "Space": 44, "Minus": 45, "Equal": 46,
    "BracketLeft": 47, "BracketRight": 48, "Backslash": 49, "Semicolon": 51, "Quote": 52,
    "Backquote": 53, "Comma": 54, "Period": 55, "Slash": 56, "CapsLock": 57, "PrintScreen": 70,
    "ScrollLock": 71, "Pause": 72, "Insert": 73, "Home": 74, "PageUp": 75, "Delete": 76, "End": 77,
    "PageDown": 78, "ArrowRight": 79, "ArrowLeft": 80, "ArrowDown": 81, "ArrowUp": 82,
    "NumLock": 83, "NumpadDivide": 84, "NumpadMultiply": 85, "NumpadSubtract": 86, "NumpadAdd": 87,
    "NumpadEnter": 88, "NumpadDecimal": 99, "ContextMenu": 101,
})
KEY_ALIASES = {
    "esc": "Escape", "return": "Enter", "del": "Delete", "ins": "Insert", "pgup": "PageUp",
    "pgdn": "PageDown", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft",
    "right": "ArrowRight", "prtsc": "PrintScreen", "menu": "ContextMenu", "-": "Minus", "=": "Equal",
    "[": "BracketLeft", "]": "BracketRight", "\\": "Backslash", ";": "Semicolon", "'": "Quote", "`": "Backquote",
    ",": "Comma", ".": "Period", "/": "Slash",
}
MODIFIER_KEYS = {"Ctrl": 0xE0, "Shift": 0xE1, "Alt": 0xE2, "Win": 0xE3,
                 "RightCtrl": 0xE4, "RightShift": 0xE5, "RightAlt": 0xE6, "RightWin": 0xE7}
MOUSE_KEYS = {"left-click": 0xB7, "right-click": 0xB8, "middle-click": 0xB9, "back-click": 0xBA, "forward-click": 0xBB,
              "wheel-up": 0xC0, "wheel-down": 0xC1}
CODES = KEYS | MODIFIER_KEYS | MOUSE_KEYS
NAMES = {v: k for k, v in CODES.items()}
MACRO_ALIASES = {"control": "Ctrl", "meta": "Win", "gui": "Win", "click": "left-click"}

# characters on a US keyboard: what's typed without and with Shift
_PLAIN = {" ": "Space", "\n": "Enter", "\t": "Tab", "-": "Minus", "=": "Equal", "[": "BracketLeft", "]": "BracketRight",
          "\\": "Backslash", ";": "Semicolon", "'": "Quote", "`": "Backquote", ",": "Comma", ".": "Period", "/": "Slash"}
_SHIFTED = dict(zip("!@#$%^&*()", [f"Digit{d}" for d in "1234567890"])) | {
    "_": "Minus", "+": "Equal", "{": "BracketLeft", "}": "BracketRight", "|": "Backslash", ":": "Semicolon",
    '"': "Quote", "~": "Backquote", "<": "Comma", ">": "Period", "?": "Slash"}


def key_code(name):
    """A keyboard key by any of its names -> (proper name, HID usage)."""
    if len(name) == 1 and name.isascii() and name.isalpha():
        name = "Key" + name.upper()
    elif len(name) == 1 and name.isascii() and name.isdigit():
        name = "Digit" + name
    name = KEY_ALIASES.get(name.lower(), name)
    for k, v in KEYS.items():
        if k.lower() == name.lower():
            return k, v
    raise ValueError(f"unknown key {name!r}")


def macro_key(name):
    """Any key, mouse button or wheel step a macro can use -> its proper name."""
    low = name.lower()
    low = MACRO_ALIASES.get(low, low).lower()
    for k in (*MODIFIER_KEYS, *MOUSE_KEYS):
        if k.lower() == low:
            return k
    return key_code(name)[0]


def _character(ch):
    if ch.isascii() and ch.isalpha():
        return "Key" + ch.upper(), ch.isupper()
    if ch.isascii() and ch.isdigit():
        return "Digit" + ch, False
    if ch in _PLAIN:
        return _PLAIN[ch], False
    if ch in _SHIFTED:
        return _SHIFTED[ch], True
    raise ValueError(f"can't type {ch!r} in a macro: only characters on a US keyboard")


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def parse(text):
    """Text -> steps. Raises ValueError with a message for the user."""
    steps = []

    def wait(ms):
        while ms > MAX_WAIT:  # longer than one step can wait: continue in steps that do nothing
            steps[-1][2] = MAX_WAIT
            steps.append(["up", None, 1])
            ms -= MAX_WAIT
        steps[-1][2] = max(1, ms)

    def tap(keys):
        for k in keys:
            steps.append(["down", k, TAP])
        for k in reversed(keys):
            steps.append(["up", k, TAP])

    for match in _TOKEN.finditer(text):
        quoted, token = match.groups()
        if quoted is not None:
            for ch in re.sub(r"\\(.)", r"\1", quoted):
                key, shift = _character(ch)
                tap(["Shift", key] if shift else [key])
        elif re.fullmatch(r"\d+ms", token.lower()):
            ms = int(token[:-2])
            if ms > 600_000:
                raise ValueError("a wait can be at most 600000ms (10 minutes)")
            if not steps:
                steps.append(["up", None, 1])
            wait(ms)
        elif '"' in token:
            raise ValueError('text to type needs a " at both ends')
        elif len(token) > 1 and token[0] in "+-":
            steps.append(["down" if token[0] == "+" else "up", macro_key(token[1:]), TAP])
        else:
            tap([macro_key(k) for k in token.split("+")] if len(token) > 1 else [macro_key(token)])
    return check(steps)


def check(steps):
    """Steps from anywhere -> clean steps. Every key that goes down must come up again, or it would stay stuck."""
    if not isinstance(steps, (list, tuple)):
        raise ValueError("a macro is a list of steps")
    out, held = [], []
    for s in steps:
        action, key, ms = s
        if action not in ("down", "up") or isinstance(ms, bool) or not isinstance(ms, int):
            raise ValueError(f"bad macro step {s!r}")
        if key is not None:
            key = macro_key(str(key))
            if action == "down":
                if key in held:
                    raise ValueError(f"{key} is pressed twice without letting go")
                held.append(key)
            elif key in held:
                held.remove(key)
            else:
                raise ValueError(f"{key} is let go before it's pressed")
        out.append([action, key, max(1, min(MAX_WAIT, ms))])
    if held:
        raise ValueError(f"{' and '.join(held)} {'is' if len(held) == 1 else 'are'} never let go: add -{held[0]}")
    if not any(key for _, key, _ in out):
        raise ValueError("a macro needs at least one key")
    if len(out) > MAX_STEPS:
        raise ValueError(f"too long: {len(out)} steps, and the mouse has room for {MAX_STEPS} "
                         "(a key press is 2 steps, a capital letter 4)")
    return out


def short(name):
    return name[3:] if re.fullmatch(r"Key[A-Z]", name) else name[5:] if re.fullmatch(r"Digit\d", name) else name


def to_text(steps):
    """Steps -> text that parse() turns back into the same steps."""
    words, i = [], 0

    def put(word, ms):
        words.append(word)
        if ms != TAP:
            words.append(f"{ms}ms")

    while i < len(steps):
        action, key, ms = steps[i]
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        if key is None:
            # part of a long wait: add it to the one before
            if words and re.fullmatch(r"\d+ms", words[-1]):
                words[-1] = f"{int(words[-1][:-2]) + ms}ms"
            else:
                words.append(f"{ms}ms")
        elif action == "down" and ms == TAP and nxt and nxt[:2] == ["up", key]:
            put(short(key), nxt[2])
            i += 1
        else:
            put(("+" if action == "down" else "-") + short(key), ms)
        i += 1
    return " ".join(words)


def encode(steps, count):
    """One macro as the mouse stores it, filled up to `count` steps. None = an empty one."""
    steps = steps or []
    if not len(steps) <= count <= MAX_STEPS:
        raise ValueError("macro too long")
    out = bytearray([count])
    for action, key, ms in steps:
        out += bytes([(0x80 if action == "down" else 0) | ms >> 8, ms & 0xFF, CODES[key] if key else 0])
    out += bytes([0, 1, 0]) * (count - len(steps))  # "let go of no key"
    return bytes(out.ljust(SLOT_BYTES, b"\0"))


def decode(data):
    """What the mouse stores -> steps, or None if there's nothing usable there (never written, or too long)."""
    count = data[0]
    if not 0 < count <= MAX_STEPS or len(data) < 1 + count * 3:
        return None
    steps = []
    for i in range(count):
        hi, lo, code = data[1 + i * 3:4 + i * 3]
        if code and code not in NAMES:
            return None
        steps.append(["down" if hi & 0x80 else "up", NAMES[code] if code else None, (hi & 0x7F) << 8 | lo])
    while steps and steps[-1][1] is None and steps[-1][2] <= 1:
        steps.pop()
    try:
        return check(steps)
    except ValueError:
        return None
