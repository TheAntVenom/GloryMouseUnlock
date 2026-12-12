"""Custom effects: the layer engine behind the effects creator.

An effect is a stack of up to 16 layers, the first one on top. A layer is a motion (what the light does), colours,
timing, which LEDs it uses, and how it blends with the layers below. Effects are plain settings, never code, and
everything that comes in goes through clean_effect().

creator.html draws the same maths in its preview: a change to the drawing code here needs the same change there
(tools/effects_parity.py compares the two).
"""
import functools
import json
import math
import os
import re

import o2mini as m

LEDS = m.LED_COUNT  # LED 1 (index 0) is at the back of the mouse, LED 7 at the front; both side bars show the same
MOTIONS = ("hold", "pulse", "travel", "chase", "flash", "sparkle", "flicker", "paint")
COLORING = ("one", "grad", "rnd", "cyc")
BLENDS = ("cover", "add", "tint")
DIRECTIONS = ("back", "out")
PARAMS = {  # name: (min, max, default)
    "rate": (0, 100, 45), "speed": (0, 100, 40), "steps": (0, 100, 50), "fspeed": (0, 100, 50), "low": (0, 100, 0),
    "sharp": (0, 100, 20), "ripple": (0, 100, 0), "width": (30, 300, 100), "tail": (5, 100, 45), "dots": (1, 3, 1),
    "jitter": (0, 100, 70), "fade": (0, 100, 45), "fadein": (0, 100, 0), "hits": (1, 5, 1), "spread": (10, 100, 100),
    "depth": (0, 100, 75), "indep": (0, 100, 100), "smooth": (0, 100, 0), "offset": (0, 95, 0),
    "opacity": (0, 100, 100), "cyc": (0, 100, 15)}
WHOLE = {"dots", "hits"}
MAX_LAYERS, MAX_COLORS, MAX_STEPS, MAX_SAVED = 16, 8, 16, 200  # creator.html has the same limits


# ---------------------------------------------------------------- checking settings

def _num(v, lo, hi, default):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    v = max(lo, min(hi, v))  # NaN ends up failing the next check
    return v if lo <= v <= hi else default


def _color(c):
    return c.lower() if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else None


def _name(v, length, default=""):
    v = v if isinstance(v, str) else ""
    return "".join(ch for ch in v if ch.isprintable()).strip()[:length] or default


def clean_effect(o):
    """A safe copy of an effect from outside: unknown fields dropped, every value checked and kept in range."""
    if not isinstance(o, dict) or not isinstance(o.get("layers"), list):
        raise ValueError("that isn't an effect")
    layers = []
    for n, x in enumerate(o["layers"][:MAX_LAYERS]):
        if not isinstance(x, dict):
            raise ValueError("that isn't an effect")

        def pick(key, allowed):
            return x[key] if isinstance(x.get(key), str) and x[key] in allowed else allowed[0]

        def items(key):
            return x[key] if isinstance(x.get(key), list) else []

        la = {"id": int(_num(x.get("id"), 0, 2 ** 31, -1 - n)), "name": _name(x.get("name"), 30),
              "on": x.get("on") is not False, "motion": pick("motion", MOTIONS), "cm": pick("cm", COLORING),
              "blend": pick("blend", BLENDS), "dir": pick("dir", DIRECTIONS),
              "rev": bool(x.get("rev")), "bounce": bool(x.get("bounce"))}
        where = items("where")
        la["where"] = [1 if not where or (i < len(where) and where[i]) else 0 for i in range(LEDS)]
        la["stops"] = [{"p": _num(q.get("p"), 0, 1, 0), "c": _color(q.get("c"))} for q in items("stops")[:MAX_COLORS]
                       if isinstance(q, dict) and _color(q.get("c"))] or [{"p": 0, "c": "#ff5a1f"}]
        la["grid"] = [[_color(row[i]) if isinstance(row, list) and i < len(row) else None for i in range(LEDS)]
                      for row in items("grid")[:MAX_STEPS]] or [[None] * LEDS for _ in range(8)]
        for k, (lo, hi, default) in PARAMS.items():
            v = _num(x.get(k), lo, hi, default)
            la[k] = int(v) if k in WHOLE else v
        layers.append(la)
    return {"name": _name(o.get("name"), 40, "Untitled"), "bright": _num(o.get("bright"), 0, 100, 80),
            "speed": _num(o.get("speed"), 10, 300, 100), "layers": layers}


# ---------------------------------------------------------------- saved effects

def library_path():
    return os.path.join(m.DATA_DIR, "effects.json")


def load_library():
    try:
        with open(library_path(), encoding="utf-8") as f:
            return {name: clean_effect(e) for name, e in json.load(f).items()}
    except FileNotFoundError:
        return {}


def find(name):
    for k, e in load_library().items():
        if k.lower() == name.strip().lower():
            return e
    raise SystemExit(f"no saved effect called {name!r}" if name else "which effect? give its name")


@functools.lru_cache(maxsize=MAX_SAVED)
def _picture(settings):
    e = CustomEffect(json.loads(settings))
    best = [(0, 0, 0)] * LEDS
    for _ in range(30):
        best = [max(a, b, key=sum) for a, b in zip(best, e.render(0.15))]
    return ["%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c) for c in best]


def picture(effect):
    """Seven colours that stand for an effect on a button: each LED at its brightest over a few seconds."""
    return list(_picture(json.dumps(effect, sort_keys=True)))


def _write_library(effects):
    tmp = library_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(effects, f, indent=1)
    os.replace(tmp, library_path())


def save_to_library(effect):
    effect = clean_effect(effect)
    effects = {k: e for k, e in load_library().items() if k.lower() != effect["name"].lower()}
    if len(effects) >= MAX_SAVED:
        raise ValueError(f"{MAX_SAVED} effects is the limit; delete one first")
    effects[effect["name"]] = effect
    _write_library(effects)
    return effects


def delete_from_library(name):
    effects = load_library()
    if effects.pop(name, None):
        _write_library(effects)
    return effects


# ---------------------------------------------------------------- drawing

def _hz(v):
    return 0.05 * 2 ** (v * 0.058)


def _secs(v):
    return 0.05 * 2 ** (v * 0.06)


def _frac(x):
    return x - math.floor(x)


def _unit(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


@functools.lru_cache(maxsize=8192)  # a burst or noise point is looked up again every frame while it lasts
def _rand(*n):
    """Repeatable 0-1 random number for whole numbers, the same as the creator's preview."""
    h = 2166136261
    for v in n:
        h = ((h ^ (v & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
        h ^= h >> 13
        h = (h * 1540483477) & 0xFFFFFFFF
        h ^= h >> 15
    return h / 4294967296


def _wobble(track, x):
    i = math.floor(x)
    f = x - i
    f = f * f * (3 - 2 * f)
    return _rand(track, i) * (1 - f) + _rand(track, i + 1) * f


def _along(stops, u):
    """Colour at u on a list of (position, rgb) sorted by position."""
    if u <= stops[0][0]:
        return stops[0][1]
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if u <= p1:
            return m.mix(c0, c1, (u - p0) / ((p1 - p0) or 1))
    return stops[-1][1]


def _rgb(c):
    return tuple(bytes.fromhex(c[1:])) if c else None


class Layer:
    """One layer, with everything that doesn't change per frame worked out in advance."""

    def __init__(self, d):
        self.__dict__.update(d)
        self.colors = [_rgb(s["c"]) for s in self.stops]
        self.line = sorted(((s["p"], _rgb(s["c"])) for s in self.stops), key=lambda q: q[0])
        k = (len(self.line) - 1) / len(self.line)  # the loop leaves room to blend from the last colour to the first
        loop = [(p * k, c) for p, c in self.line]
        self.loop = [(loop[-1][0] - 1, loop[-1][1]), *loop, (loop[0][0] + 1, loop[0][1])]
        self.cells = [[_rgb(c) for c in row] for row in self.grid]
        n = 6 if self.motion == "hold" else 7
        self.pos = [(6 - i) / n if self.dir == "back" else abs(i - 3) / n * 2 for i in range(LEDS)]
        if self.rev:
            self.pos = [1 - p for p in self.pos]
        self.hz = (_hz(self.steps) * 4 if self.motion == "paint" else _hz(self.fspeed) * 6 if self.motion == "flicker"
                   else _hz(self.speed if self.motion in ("travel", "chase") else self.rate))
        self.cycle_hz = _hz(self.cyc)
        self.fade_s = _secs(self.fade)
        self.fadein_s = _secs(self.fadein) if self.fadein else 0.0

    def _burst(self, ph, i, solo):
        best, u, ev = 0.0, 1.0, 0
        jitter = self.jitter / 100
        if solo:
            ph += _rand(i, 9) * jitter
        seed = i + 20 if solo else 5
        for n in range(4):
            k = math.floor(ph) - n
            age = (ph - k - _rand(k, seed) * jitter * 0.95) / self.hz
            if age < 0:
                continue
            if not solo and _rand(k, i, 3) >= self.spread / 100 and i != math.floor(_rand(k, 4) * 7):
                continue
            for h in range(1 if solo else self.hits):
                a = age - h * 0.12
                if a < 0:
                    break
                v = a / self.fadein_s if a < self.fadein_s else _unit(1 - (a - self.fadein_s) / self.fade_s) ** 1.5
                if h:
                    v *= 0.45 + 0.55 * _rand(k, h, 7)
                if v > best:
                    best, u, ev = v, _unit((a - self.fadein_s) / self.fade_s), k * 31 + (i if solo else 0)
        return best, u, ev

    def light(self, phase, cycle, i):
        """(rgb, alpha) of LED i, or None where this layer is transparent."""
        if not self.where[i]:
            return None
        level, u, ev, p = 1.0, 0.0, 0, self.pos[i]
        ph = phase - self.offset / 100
        motion, loops = self.motion, False
        if motion == "hold":
            u, ev = p, i
        elif motion == "pulse":
            x = ph - p * self.ripple / 100
            u = (0.5 - 0.5 * math.cos(2 * math.pi * x)) ** (1 + self.sharp / 100 * 7)
            level = self.low / 100 + (1 - self.low / 100) * u
            ev = math.floor(x)
        elif motion == "travel":
            u, loops = p * 100 / self.width - ph, True
            ev = math.floor(u)
            if self.cm in ("one", "cyc"):
                level = 0.5 + 0.5 * math.cos(2 * math.pi * u)
        elif motion == "chase":
            t = self.tail / 100
            if self.bounce:
                d = abs(1 - 2 * _frac(ph / 2) - p)
                level = _unit(1 - d / max(t, 0.15))
            else:
                q = 1 / self.dots
                d = _frac((ph - p) / q) * q
                level = _unit(1 - d / (t * q))
                if q - d < 0.1:
                    level = max(level, 1 - (q - d) / 0.1)
            u, ev = d / t, math.floor(ph)
        elif motion in ("flash", "sparkle"):
            level, u, ev = self._burst(ph, i, motion == "sparkle")
        elif motion == "flicker":
            k = self.indep / 100
            for track, share in ((40, 1 - k), (i, k)):
                if share:
                    u += (_wobble(track, ph) * 0.7 + _wobble(track + 60, ph * 2.7) * 0.3) * share
            u = _unit((u - 0.15) / 0.7)
            level = 1 - self.depth / 100 * (1 - u)
            ev = i + math.floor(ph / 6)
        elif motion == "paint":
            g = self.cells
            a = min(len(g) - 1, math.floor(_frac(ph / len(g)) * len(g)))
            c, d = g[a][i], g[(a + 1) % len(g)][i]
            s = self.smooth / 100
            t = _unit((_frac(ph) - 1 + s) / s) if s else 0.0
            if not c and not d:
                return None
            return m.mix(c or d, d or c, t), (1 - t if c else 0) + (t if d else 0)
        if level <= 0:
            return None
        if self.cm == "one":
            color = self.colors[0]
        elif self.cm == "grad":
            color = _along(self.loop, _frac(u)) if loops else _along(self.line, _unit(u))
        elif self.cm == "cyc":
            color = _along(self.loop, _frac(cycle))
        else:
            color = self.colors[math.floor(_rand(ev, 77) * len(self.colors))]
        return color, level


class CustomEffect:
    """Plays an effect; has the same interface as o2mini.LiveEffect, so o2mini.LiveEngine can stream it. update()
    changes it while it plays without a jump: each layer keeps its own place in its cycle."""

    name, base = "custom", b"\xff\xff\xff"

    def __init__(self, effect, calibration=None):
        self.calibration = calibration or m.DEFAULT_CALIBRATION
        self.last = None
        self.playing = ([], {})  # (layers, {layer id: [phase, colour cycle]}), swapped as one
        self.update(effect)

    def update(self, effect):
        self.settings = effect = clean_effect(effect)
        old = self.playing[1]
        layers = [Layer(d) for d in effect["layers"]]
        self.playing = (layers, {la.id: old.get(la.id, [0.0, 0.0]) for la in layers})

    @property
    def brightness(self):
        return self.settings["bright"]

    @brightness.setter
    def brightness(self, value):
        self.settings = dict(self.settings, bright=value)

    @property
    def phases(self):
        return {k: list(v) for k, v in self.playing[1].items()}

    def render(self, dt):
        """Move on by dt seconds and return the seven colours at full brightness."""
        dt *= self.settings["speed"] / 100
        out = [(0, 0, 0)] * LEDS
        layers, phases = self.playing
        for la in reversed(layers):
            ph = phases[la.id]
            ph[0] += dt * la.hz
            ph[1] += dt * la.cycle_hz
            if not la.on or not la.opacity:
                continue
            for i in range(LEDS):
                lit = la.light(ph[0], ph[1], i)
                if not lit:
                    continue
                c, a = lit
                a *= la.opacity / 100
                under = out[i]
                if la.blend == "add":
                    out[i] = tuple(min(255, v + x * a) for v, x in zip(under, c))
                elif la.blend == "tint":
                    out[i] = tuple(v * (1 - a + a * x / 255) for v, x in zip(under, c))
                else:
                    out[i] = m.mix(under, c, a)
        return out

    def frame(self, t):
        dt = 0.0 if self.last is None else max(0.0, min(0.25, t - self.last))
        self.last = t
        k = self.brightness / 100
        return [m.correct(m.scale(c, k), self.calibration) for c in self.render(dt)]
