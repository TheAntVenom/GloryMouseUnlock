// Checks that o2mini.py's serve mode answers the way the plugin expects, and how fast.
// usage: node tools/bridge-test.mjs [command args...]   (default: just reads the state)
import { spawn } from "node:child_process";
import { join, resolve } from "node:path";

const dir = resolve(import.meta.dirname, "..", "..");
const cmds = [["state"]];
if (process.argv.length > 2) cmds.push(process.argv.slice(2), process.argv.slice(2));

const t0 = Date.now();
const p = spawn(join(dir, ".venv", "Scripts", "python.exe"), ["-I", join(dir, "o2mini.py"), "serve"], { windowsHide: true });
let buf = "", got = 0, sentAt = 0;
p.stdout.on("data", (d) => {
	buf += d;
	let i;
	while ((i = buf.indexOf("\n")) >= 0) {
		const m = JSON.parse(buf.slice(0, i));
		buf = buf.slice(i + 1);
		const lt = m.state?.profiles?.[m.state.active_profile]?.lighting;
		console.log(`#${m.id} ${cmds[m.id - 1].join(" ")}: ok=${m.ok} ${m.error ?? ""} took ${Date.now() - sentAt}ms (since start ${Date.now() - t0}ms) light=${JSON.stringify(lt)}`);
		if (++got === cmds.length) p.stdin.end();
		else next();
	}
});
p.stderr.on("data", (d) => process.stderr.write(d));
const next = () => {
	sentAt = Date.now();
	p.stdin.write(JSON.stringify({ id: got + 1, args: cmds[got] }) + "\n");
};
next();
