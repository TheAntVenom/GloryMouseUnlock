// Talks to the mouse through the app's command-line program running in "serve" mode: one long-lived process
// that keeps the mouse open, so a button press costs a few milliseconds instead of starting a program every time.
// The plugin is only an interface: the app (installed separately) is the single source of truth for the protocol
// and for state.json, which its desktop window and command line share; their changes show up on the buttons too.
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { existsSync, readFileSync, unwatchFile, watchFile } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import streamDeck from "@elgato/streamdeck";

import type { MouseState } from "./state";

declare const __DEV_DIR__: string; // filled in by build.mjs: a source checkout for development builds, "" for release
declare const __APP_NAME__: string;

type Helper = { cmd: string; args: string[]; cwd: string; stateFile: string };

/**
 * Where the app is. The packaged app writes %APPDATA%\<app>\install.json each time it runs, so installing it
 * anywhere and opening it once is enough. A development build runs the source checkout it was built from.
 */
function locate(): Helper | null {
	if (__DEV_DIR__) {
		const py = join(__DEV_DIR__, ".venv", "Scripts", "python.exe");
		if (existsSync(py)) {
			return { cmd: py, args: ["-I", join(__DEV_DIR__, "o2mini.py"), "serve"], cwd: __DEV_DIR__, stateFile: join(__DEV_DIR__, "state.json") };
		}
	}
	const data = join(process.env.APPDATA ?? "", __APP_NAME__);
	try {
		const info = JSON.parse(readFileSync(join(data, "install.json"), "utf8")) as { cli?: string; folder?: string };
		if (info.cli && existsSync(info.cli)) {
			return { cmd: info.cli, args: ["serve"], cwd: info.folder ?? data, stateFile: join(data, "state.json") };
		}
	} catch {
		// not installed, or never opened
	}
	return null;
}

export const NOT_INSTALLED = `${__APP_NAME__} isn't installed. Install it and open it once, then press again.`;
let helper: Helper | null = locate();

export type Reply = { ok: boolean; error: string | null; result?: unknown; state: MouseState | null };

type Pending = { resolve: (r: Reply) => void };
let child: ChildProcessWithoutNullStreams | null = null;
let nextId = 1;
const pending = new Map<number, Pending>();

let current: MouseState | null = readStateFile();
const listeners = new Set<(s: MouseState | null) => void>();

function readStateFile(): MouseState | null {
	if (!helper) return null;
	try {
		return JSON.parse(readFileSync(helper.stateFile, "utf8")) as MouseState;
	} catch {
		return null;
	}
}

function publish(state: MouseState | null): void {
	if (!state) return;
	const changed = JSON.stringify(state) !== JSON.stringify(current);
	current = state;
	if (changed) for (const l of listeners) l(state);
}

export function getState(): MouseState | null {
	return current;
}

export function subscribe(listener: (s: MouseState | null) => void): () => void {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

function start(): ChildProcessWithoutNullStreams | null {
	const found = locate();
	if (!found) {
		streamDeck.logger.error(NOT_INSTALLED);
		return null;
	}
	if (helper?.stateFile !== found.stateFile) watchState(found.stateFile, helper?.stateFile);
	helper = found;
	const proc = spawn(found.cmd, found.args, { cwd: found.cwd, windowsHide: true });
	createInterface({ input: proc.stdout }).on("line", (line) => {
		let msg: Reply & { id: number };
		try {
			msg = JSON.parse(line);
		} catch {
			streamDeck.logger.warn(`o2mini: unexpected output: ${line}`);
			return;
		}
		publish(msg.state);
		const p = pending.get(msg.id);
		if (p) {
			pending.delete(msg.id);
			p.resolve(msg);
		}
	});
	proc.stderr.on("data", (d) => streamDeck.logger.warn(`o2mini stderr: ${d}`));
	const fail = (why: string) => {
		if (child === proc) child = null;
		for (const [id, p] of pending) {
			pending.delete(id);
			p.resolve({ ok: false, error: why, state: null });
		}
	};
	proc.on("error", (e) => {
		streamDeck.logger.error(`o2mini: could not start ${found.cmd}: ${e.message}`);
		fail(e.message);
	});
	proc.on("exit", (code) => {
		streamDeck.logger.warn(`o2mini: helper exited (${code})`);
		fail(`helper exited (${code})`);
	});
	return proc;
}

/** Run one o2mini.py command, e.g. send(["dpi", "800"]). Commands run in order, one at a time. */
export function send(args: (string | number)[]): Promise<Reply> {
	if (!child) child = start();
	if (!child) return Promise.resolve({ ok: false, error: NOT_INSTALLED, state: null });
	const id = nextId++;
	return new Promise<Reply>((resolve) => {
		pending.set(id, { resolve });
		child!.stdin.write(JSON.stringify({ id, args: args.map(String) }) + "\n");
	}).then((r) => {
		if (!r.ok) streamDeck.logger.error(`o2mini ${args.join(" ")}: ${r.error}`);
		return r;
	});
}

/**
 * For fast repeated input (dial turns): only the newest command per channel is sent, and at most one per channel
 * is in flight, so spinning a dial never builds up a backlog.
 */
const channels = new Map<string, { busy: boolean; next: (string | number)[] | null }>();
export function sendLatest(channel: string, args: (string | number)[]): void {
	let c = channels.get(channel);
	if (!c) channels.set(channel, (c = { busy: false, next: null }));
	c.next = args;
	if (c.busy) return;
	const pump = async () => {
		c!.busy = true;
		while (c!.next) {
			const a = c!.next;
			c!.next = null;
			await send(a);
		}
		c!.busy = false;
	};
	void pump();
}

// Pick up changes made by the desktop window, the command line or another copy of this plugin.
function watchState(file: string, old?: string): void {
	if (old) unwatchFile(old);
	watchFile(file, { interval: 700 }, () => publish(readStateFile()));
}

export function startBridge(): void {
	if (helper) watchState(helper.stateFile);
	child = start();
}
