"""Checks that effects.py (what the mouse shows) draws the same colours as creator.html (the preview), then times it.
Needs Node. Doesn't touch the mouse.   Run: .venv\\Scripts\\python.exe tools\\effects_parity.py
"""
import json
import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import effects as fx  # noqa: E402
import o2mini as m  # noqa: E402

DT, STEPS = 1 / 30, 150


def random_layer(rng, motion, cm):
    color = lambda: f"#{rng.randrange(1 << 24):06x}"  # noqa: E731
    la = {k: rng.randint(lo, hi) for k, (lo, hi, _) in fx.PARAMS.items()}
    la.update(motion=motion, cm=cm, blend=rng.choice(fx.BLENDS), dir=rng.choice(fx.DIRECTIONS), on=True,
              rev=rng.random() < .5, bounce=rng.random() < .5, where=[rng.random() < .85 for _ in range(7)],
              stops=[{"p": round(rng.random(), 3), "c": color()} for _ in range(rng.randint(1, 5))],
              grid=[[color() if rng.random() < .5 else None for _ in range(7)] for _ in range(rng.randint(1, 16))])
    return la


def preview(cases):
    """Run the page's own drawing code in Node."""
    html = open(os.path.join(ROOT, "creator.html"), encoding="utf-8").read()
    a, b = html.index("const clamp="), html.index("// k:[label")
    c, d = html.index("// ---- drawing the effect"), html.index("// drawing: mouse")
    js = html[a:b] + html[c:d] + """
const cases=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(cases.map(fx=>{const rt={};return Array.from({length:%d},()=>{const out=Array.from({length:7},()=>[0,0,0]),dt=%r*fx.speed/100;
for(let n=fx.layers.length-1;n>=0;n--){const l=fx.layers[n],r=rt[l.id]??={ph:0,cy:0};r.ph+=dt*rateOf(l);r.cy+=dt*hz(l.cyc);
for(let i=0;i<7;i++){const[R,G,B,A]=light(l,r,i),a=A*l.opacity/100,c=[R,G,B];
out[i]=l.blend=='add'?out[i].map((v,j)=>Math.min(255,v+c[j]*a)):l.blend=='tint'?out[i].map((v,j)=>v*(1-a+a*c[j]/255)):mix(out[i],c,a)}}return out})})))""" % (STEPS, DT)
    r = subprocess.run(["node", "-e", js], input=json.dumps(cases), capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr)
    return json.loads(r.stdout)


def main():
    rng = random.Random(7)
    cases = [fx.clean_effect({"speed": rng.randint(10, 300), "layers": [dict(random_layer(rng, mo, cm), id=1)]})
             for mo in fx.MOTIONS for cm in fx.COLORING for _ in range(4)]
    cases += [fx.clean_effect({"speed": 100, "layers": [dict(random_layer(rng, rng.choice(fx.MOTIONS), rng.choice(fx.COLORING)), id=i + 1)
                                                        for i in range(rng.randint(2, fx.MAX_LAYERS))]}) for _ in range(40)]
    worst, bad = 0.0, 0
    for case, want in zip(cases, preview(cases)):
        eff = fx.CustomEffect(case)
        for frame in want:
            for x, y in zip(eff.render(DT), frame):
                gap = max(abs(p - q) for p, q in zip(x, y))
                worst = max(worst, gap)
                bad += gap > 0.5
    print(f"{len(cases)} effects x {STEPS} frames: largest difference {worst:.6f} of 255, {bad} LEDs off by more than 0.5")

    for motion in (*fx.MOTIONS, "mixed"):
        for n in (1, fx.MAX_LAYERS) if motion != "mixed" else (1, 4, 8, fx.MAX_LAYERS):
            layers = [dict(random_layer(rng, fx.MOTIONS[(i + 1) % 8] if motion == "mixed" else motion, "grad"), id=i + 1,
                           where=[1] * 7, opacity=90) for i in range(n)]
            eff = fx.CustomEffect({"layers": layers})
            t0 = time.perf_counter()
            for k in range(3000):
                m.direct_leds_report(eff.frame(k * DT))
            each = (time.perf_counter() - t0) / 3000
            print(f"  {motion:8} {n} layer(s): {each * 1000:.3f} ms a frame = {each * 30 * 100:.2f}% of one core at 30 fps")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
