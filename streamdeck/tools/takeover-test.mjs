// Checks that a live effect running in serve mode (as in the plugin) steps aside when the command line takes
// over the lighting. Starts an effect, runs `o2mini.py direct 00ff00` separately, then asks if the engine stopped.
import { spawn, execFileSync } from "node:child_process";
import { join, resolve } from "node:path";

const dir = resolve(import.meta.dirname, "..", "..");
const py = join(dir, ".venv", "Scripts", "python.exe");
const p = spawn(py, ["-I", join(dir, "o2mini.py"), "serve"], { windowsHide: true });
let buf = "";
const waiting = new Map();
p.stdout.on("data", (d) => {
	buf += d;
	let i;
	while ((i = buf.indexOf("\n")) >= 0) {
		const m = JSON.parse(buf.slice(0, i));
		buf = buf.slice(i + 1);
		waiting.get(m.id)?.(m);
	}
});
let id = 0;
const send = (args) => new Promise((res) => { const n = ++id; waiting.set(n, res); p.stdin.write(JSON.stringify({ id: n, args }) + "\n"); });
const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));

let m = await send(["live", "fire", "--color", "ff2200"]);
console.log("started:", m.ok, "running:", m.live_running);
await sleep(1.5);
console.log("cli:", execFileSync(py, ["-I", join(dir, "o2mini.py"), "-q", "direct", "00ff00"], { encoding: "utf8" }).trim() || "(direct sent)");
await sleep(1);
m = await send(["state"]);
console.log("after takeover -> running:", m.live_running, "live:", JSON.stringify(m.state.live));
p.stdin.end();
