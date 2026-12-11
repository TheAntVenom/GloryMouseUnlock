"""25-second light show for the O2 Mini, made for a short video.

    python demo.py

One continuous show at 60 frames per second: scenes crossfade into each other with no pauses. Everything runs
in the mouse's temporary (RAM-only) direct mode through o2mini's Mouse class, so only commands on its safe list
can be sent. At the end the saved lighting is put back (one normal settings write). Ctrl+C stops it early and
still restores the lighting.

Heads-up for posting: the storm, police and strobe scenes flash several times a second.
"""
import colorsys
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import o2mini as m  # noqa: E402

N = m.LED_COUNT
FPS = 60
FADE = 0.25  # seconds of crossfade between scenes
BLACK = (0, 0, 0)


def hsv(h, s=1.0, v=1.0):
    return tuple(x * 255 for x in colorsys.hsv_to_rgb(h % 1.0, s, max(0.0, min(1.0, v))))


def blend(a, b, t):
    return [m.mix(x, y, t) for x, y in zip(a, b)]


def solid(c):
    return [c] * N


# ---- scenes: each is (seconds, label, make) where make() returns render(t) -> N colours -----------------------

def ignition():
    """A white spark streaks across the LEDs and bursts into colour."""
    def f(t):
        d = 1.4
        if t < d:
            pos = (t / d) ** 1.6 * (N + 2) - 1
            return [m.scale((255, 240, 220), max(0.0, 1 - abs(i - pos) / (1.0 + 2.5 * max(0, pos - i) / N)) ** 2)
                    for i in range(N)]
        k = max(0.0, 1 - (t - d) / 0.6)
        return [m.mix(hsv(i / N, 1, 1), (255, 255, 255), k) for i in range(N)]
    return f


def rainbow_accelerating(dur):
    def f(t):
        phase = 0.4 * t + (3.2 / (2 * dur)) * t * t  # 0.4 -> 3.6 turns per second
        return [hsv(phase + i / N) for i in range(N)]
    return f


def fire_morph():
    """Fire that cools from orange through green to a blue flame."""
    eff = m.LiveEffect("fire", "ff3000", 70, 100)

    def f(t):
        eff.h = (0.03 + 0.62 * min(1.0, max(0.0, (t - 1.0) / 2.0) ** 1.3)) % 1.0
        return eff.frame(t)
    return f


def waterfall_to_ocean():
    wf = m.LiveEffect("waterfall", "0060ff", 85, 100)
    oc = m.LiveEffect("ocean", "00d0b0", 80, 100)

    def f(t):
        k = min(1.0, max(0.0, (t - 1.0) / 0.8))
        return blend(wf.frame(t), oc.frame(t), k)
    return f


def storm():
    s = {"flash": 0.0, "next": 0.15}

    def f(t):
        if t >= s["next"]:
            s["flash"] = 1.0
            s["next"] = t + random.uniform(0.12, 0.45)
        s["flash"] *= 0.7
        return [m.mix((6, 8, 40), (210, 220, 255), s["flash"] * random.uniform(0.55, 1.0)) for _ in range(N)]
    return f


def police():
    def f(t):
        phase = int(t * 10) % 8
        half = N // 2
        red, blue = (255, 0, 0), (0, 40, 255)
        if phase in (0, 2):
            return [red] * half + [BLACK] * (N - half)
        if phase in (4, 6):
            return [BLACK] * half + [blue] * (N - half)
        return solid(BLACK)
    return f


def twinkle_red():
    eff = m.LiveEffect("twinkle", "ff0000", 100, 100)
    return eff.frame


def beat_snaps():
    """Colour snaps on a 150 bpm beat, each LED offset round the palette."""
    pal = [(255, 0, 0), (255, 110, 0), (255, 230, 0), (0, 255, 40), (0, 190, 255), (20, 0, 255), (190, 0, 255)]

    def f(t):
        beat = t * 150 / 60
        k = int(beat)
        punch = 1 - (beat - k) * 0.6
        return [m.scale(pal[(k * 2 + i) % len(pal)], punch) for i in range(N)]
    return f


def strobe_build(dur):
    def f(t):
        hz = 4 + 14 * (t / dur) ** 1.5
        cycles = 4 * t + 14 * dur / 2.5 * (t / dur) ** 2.5  # integral of hz, so the flashes speed up smoothly
        on = (cycles % 1.0) < 0.45
        return solid(hsv(int(cycles) * 0.137) if on else BLACK)
    return f


def heartbeat():
    def f(t):
        rate = 1.0 + 0.6 * t  # beats speed up
        p = (t * rate) % 1.0
        beat = math.exp(-((p - 0.1) / 0.06) ** 2) + 0.65 * math.exp(-((p - 0.32) / 0.07) ** 2)
        return solid(m.scale((255, 0, 40), 0.08 + 0.92 * min(1.0, beat)))
    return f


def finale():
    """Everything goes white, then fades to black."""
    def f(t):
        if t < 0.15:
            return solid((255, 255, 255))
        return solid(m.scale((255, 255, 255), max(0.0, 1 - (t - 0.15) / 1.4) ** 2.2))
    return f


SCENES = [
    (2.0, "ignition", ignition),
    (3.0, "rainbow, accelerating", lambda: rainbow_accelerating(3.0)),
    (3.2, "fire: orange -> blue flame", fire_morph),
    (2.2, "waterfall -> ocean", waterfall_to_ocean),
    (1.8, "lightning storm", storm),
    (1.6, "police", police),
    (1.8, "twinkle, pure red", twinkle_red),
    (2.4, "beat drop", beat_snaps),
    (2.2, "strobe build", lambda: strobe_build(2.2)),
    (2.0, "heartbeat", heartbeat),
    (1.6, "finale", finale),
]


def main():
    state = m.load_state()
    if state.get("live"):  # a Stream Deck effect is running: ask it to step aside
        m.set_live(state, None)
        time.sleep(0.8)

    mouse = m.Mouse()
    mouse.verbose = False
    scenes = [(d, label, make()) for d, label, make in SCENES]
    starts, total = [], 0.0
    for d, _, _ in scenes:
        starts.append(total)
        total += d

    print(f"O2 Mini light show: {total:.0f} s", flush=True)
    try:
        t0 = time.perf_counter()
        nxt = t0
        shown = -1
        while True:
            t = time.perf_counter() - t0
            if t >= total:
                break
            i = max(k for k, s in enumerate(starts) if s <= t)
            if i != shown:
                print(f"  {starts[i]:5.1f}s  {scenes[i][1]}", flush=True)
                shown = i
            d, _, render = scenes[i]
            frame = render(t - starts[i])
            # crossfade from the previous scene over its last FADE seconds
            if i > 0 and t - starts[i] < FADE:
                pd, _, prender = scenes[i - 1]
                frame = blend(prender(t - starts[i - 1]), frame, (t - starts[i]) / FADE)
            mouse.send_raw(m.direct_leds_report(frame))
            nxt += 1 / FPS
            time.sleep(max(0.0, nxt - time.perf_counter()))
        mouse.send_raw(m.direct_leds_report(solid(BLACK)))
        time.sleep(0.4)
    except KeyboardInterrupt:
        print("stopped")
    finally:
        try:
            m.restore_saved_lighting(mouse)
        finally:
            mouse.close()
    print("done: saved lighting restored", flush=True)


if __name__ == "__main__":
    main()
