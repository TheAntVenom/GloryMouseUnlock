// Runs a scripted sequence of commands through o2mini.py's serve mode, like the plugin does.
// usage: node tools/serve-sequence.mjs "capture" "wait 2" "live candle --color ff8800" "wait 3" "brightness 40" "wait 2" "live-stop"
import { spawn } from "node:child_process";
import { join, resolve } from "node:path";

const dir = resolve(import.meta.dirname, "..", "..");
const p = spawn(join(dir, ".venv", "Scripts", "python.exe"), ["-I", join(dir, "o2mini.py"), "serve"], { windowsHide: true });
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
p.stderr.on("data", (d) => process.stderr.write(d));

let id = 0;
const send = (args) => new Promise((res) => {
	const n = ++id;
	const t = Date.now();
	waiting.set(n, (m) => res({ ...m, ms: Date.now() - t }));
	p.stdin.write(JSON.stringify({ id: n, args }) + "\n");
});

for (const step of process.argv.slice(2)) {
	const parts = step.split(" ");
	if (parts[0] === "wait") {
		await new Promise((r) => setTimeout(r, Number(parts[1]) * 1000));
		continue;
	}
	const m = await send(parts);
	console.log(`${step}: ok=${m.ok} ${m.error ?? ""} ${m.ms}ms result=${JSON.stringify(m.result)} live=${JSON.stringify(m.state?.live)}`);
}
p.stdin.end();
