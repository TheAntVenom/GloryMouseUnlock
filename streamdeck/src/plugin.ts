import streamDeck, {
	action,
	DialAction,
	DialDownEvent,
	DialRotateEvent,
	KeyAction,
	KeyDownEvent,
	SendToPluginEvent,
	SingletonAction,
	WillAppearEvent,
	type JsonObject,
	type JsonValue,
} from "@elgato/streamdeck";

import { getState, send, sendLatest, startBridge, subscribe, type Reply } from "./bridge";
import { activeProfile, clampPct, CLIENT, COLORLESS, currentBrightness, currentDpi, EFFECTS, LIVE_EFFECTS, normHex, type MouseState, type SavedEffect } from "./state";
import { brightnessImage, colorImage, dpiImage, liveImage, profileImage, savedImage } from "./images";

type AnyAction<T extends JsonObject> = DialAction<T> | KeyAction<T>;

/** Shared plumbing: redraw every visible button whenever the mouse state changes. */
abstract class MouseAction<T extends JsonObject> extends SingletonAction<T> {
	private settings = new Map<string, T>();

	constructor() {
		super();
		subscribe(() => void this.redrawAll());
	}

	protected abstract draw(a: AnyAction<T>, s: T, state: MouseState | null): Promise<void>;

	override async onWillAppear(ev: WillAppearEvent<T>): Promise<void> {
		this.settings.set(ev.action.id, ev.payload.settings);
		await this.draw(ev.action, ev.payload.settings, getState());
	}

	override async onDidReceiveSettings(ev: { action: AnyAction<T>; payload: { settings: T } }): Promise<void> {
		this.settings.set(ev.action.id, ev.payload.settings);
		await this.draw(ev.action, ev.payload.settings, getState());
	}

	protected async redrawAll(): Promise<void> {
		for (const a of this.actions) {
			const s = this.settings.get(a.id);
			if (s) await this.draw(a, s, getState());
		}
	}

	/** Runs a command and flags the button with a warning triangle if the mouse didn't take it. */
	protected async run(a: AnyAction<T>, args: (string | number)[]): Promise<Reply> {
		const r = await send(args);
		if (!r.ok) await a.showAlert();
		return r;
	}
}

// ------------------------------------------------------------------ colour

type ColorSettings = { color?: string; brightness?: number; effect?: string; speed?: number; live?: boolean };

function colorArgs(s: ColorSettings): string[] {
	const hex = normHex(s.color);
	const effect = EFFECTS.includes(s.effect as never) ? s.effect! : "solid";
	const b = String(clampPct(s.brightness, 100));
	if (effect === "solid") return ["color", hex, "--brightness", b];
	if (effect === "off") return ["off"];
	const args = ["effect", effect, "--brightness", b, "--speed", String(clampPct(s.speed, 50))];
	if (!COLORLESS.has(effect)) args.push("--colors", hex);
	return args;
}

@action({ UUID: "com.antvenom.o2mini.color" })
class ColorAction extends MouseAction<ColorSettings> {
	override async onKeyDown(ev: KeyDownEvent<ColorSettings>): Promise<void> {
		await this.run(ev.action, colorArgs(ev.payload.settings));
	}

	/** The settings panel asks to try the colour on the mouse (live preview), or to capture the mouse's colour. */
	override async onSendToPlugin(ev: SendToPluginEvent<JsonValue, ColorSettings>): Promise<void> {
		const a = ev.action as AnyAction<ColorSettings>;
		const p = ev.payload as { apply?: boolean; capture?: boolean; settings?: ColorSettings };
		if (p?.apply && p.settings) await this.run(a, colorArgs(p.settings));
		if (p?.capture) {
			const s = await captureInto(a, p.settings ?? {}, true);
			if (s) {
				await a.setSettings(s);
				await this.onDidReceiveSettings({ action: a, payload: { settings: s } });
			}
		}
	}

	protected async draw(a: AnyAction<ColorSettings>, s: ColorSettings, state: MouseState | null): Promise<void> {
		if (!a.isKey()) return;
		const hex = normHex(s.color);
		const effect = EFFECTS.includes(s.effect as never) ? s.effect! : "solid";
		const b = clampPct(s.brightness, 100);
		const light = activeProfile(state)?.lighting;
		const hw = (v: number) => (v === 0 ? 0 : v > 4 ? Math.floor(v / 5) : 1); // what the mouse actually stores
		const active = !!light && !state?.live && light.effect === effect && (effect === "off" ||
			(hw(light.brightness) === hw(b) && (COLORLESS.has(effect) || normHex(light.colors[0], "") === hex)));
		await a.setImage(colorImage(hex, effect, b, COLORLESS.has(effect), active));
	}
}

/**
 * Reads the lighting saved on the mouse itself (read only; also refreshes state.json) and merges it into a
 * button's settings. Returns null, with a warning triangle, if the mouse couldn't be read.
 */
async function captureInto<T extends ColorSettings>(a: AnyAction<T>, current: T, takeEffect: boolean): Promise<T | null> {
	const r = await send(["capture"]);
	const light = (r.result as { lighting?: { effect: string; colors: string[]; speed: number; brightness: number } } | undefined)?.lighting;
	if (!r.ok || !light) {
		await a.showAlert();
		return null;
	}
	return {
		...current,
		color: "#" + normHex(light.colors[0], "ffffff"),
		brightness: light.brightness,
		speed: light.speed,
		...(takeEffect && EFFECTS.includes(light.effect as never) ? { effect: light.effect } : {}),
	};
}

// ------------------------------------------------------------------ live effects

type LiveSettings = { effect?: string; color?: string; brightness?: number; speed?: number; live?: boolean };

function liveName(s: LiveSettings): string {
	return LIVE_EFFECTS.includes(s.effect as never) ? s.effect! : "fire";
}

/** Effects saved in the effects creator are stored in a button's settings as "mine:<name>". */
const MINE = "mine:";
function savedName(s: LiveSettings): string | null {
	return s.effect?.startsWith(MINE) ? s.effect.slice(MINE.length) : null;
}

function liveArgs(s: LiveSettings): string[] {
	const mine = savedName(s);
	if (mine !== null) return ["play", "--", mine]; // its colours, speed and brightness are set in the effects creator
	return ["live", liveName(s), "--color", normHex(s.color, "ff5a00"),
		"--speed", String(clampPct(s.speed, 50)), "--brightness", String(clampPct(s.brightness, 100))];
}

/**
 * On only while the Stream Deck holds the live flag and the mouse runs this button's effect. If the app (or anything
 * else) takes the lighting, the button shows off; pressing it then reclaims the flag and restarts the effect.
 */
function liveMatches(s: LiveSettings, state: MouseState | null): boolean {
	const l = state?.live;
	const mine = savedName(s);
	if (mine !== null) return !!l && l.client === CLIENT && l.name === "custom" && l.title === mine;
	return !!l && (l.client ?? CLIENT) === CLIENT && l.name === liveName(s) && normHex(l.color, "") === normHex(s.color, "ff5a00");
}

@action({ UUID: "com.antvenom.o2mini.live" })
class LiveAction extends MouseAction<LiveSettings> {
	/** Effects saved in the effects creator; null until the app has answered. */
	private saved: SavedEffect[] | null = null;
	private savedAt: number | undefined;

	constructor() {
		super();
		subscribe((state) => {
			if (state?.effects_at !== this.savedAt) void this.loadSaved();
		});
		void this.loadSaved();
	}

	/** Reads the list of saved effects from the app, then updates the buttons and an open settings panel. */
	private async loadSaved(): Promise<void> {
		this.savedAt = getState()?.effects_at;
		const r = await send(["effects"]);
		if (!r.ok || !Array.isArray(r.result)) return; // an app older than 1.1 doesn't have saved effects
		this.saved = r.result as SavedEffect[];
		await this.redrawAll();
		await this.tellPanel();
	}

	private async tellPanel(): Promise<void> {
		const ui = streamDeck.ui.current;
		if (ui && ui.action.manifestId === this.manifestId) {
			await ui.sendToPropertyInspector({ saved: this.saved ? this.saved.map((e) => e.name) : null });
		}
	}

	/** Press: start this effect, or stop it (back to the saved lighting) if it's the one running. */
	override async onKeyDown(ev: KeyDownEvent<LiveSettings>): Promise<void> {
		const s = ev.payload.settings;
		await this.run(ev.action, liveMatches(s, getState()) ? ["live-stop"] : liveArgs(s));
	}

	override async onSendToPlugin(ev: SendToPluginEvent<JsonValue, LiveSettings>): Promise<void> {
		const a = ev.action as AnyAction<LiveSettings>;
		const p = ev.payload as { apply?: boolean; capture?: boolean; list?: boolean; creator?: boolean; settings?: LiveSettings };
		if (p?.list) await this.loadSaved();
		if (p?.creator) await this.run(a, ["creator"]);
		if (p?.apply && p.settings) await this.run(a, liveArgs(p.settings));
		if (p?.capture) {
			const s = await captureInto(a, p.settings ?? {}, false);
			if (s) {
				await a.setSettings(s);
				await this.onDidReceiveSettings({ action: a, payload: { settings: s } });
			}
		}
	}

	protected async draw(a: AnyAction<LiveSettings>, s: LiveSettings, state: MouseState | null): Promise<void> {
		if (!a.isKey()) return;
		const mine = savedName(s);
		if (mine !== null) {
			const found = this.saved?.find((e) => e.name === mine);
			await a.setImage(savedImage(mine, found?.colors ?? (this.saved ? null : []), liveMatches(s, state)));
			return;
		}
		await a.setImage(liveImage(liveName(s), normHex(s.color, "ff5a00"), clampPct(s.brightness, 100), liveMatches(s, state)));
	}
}

// ------------------------------------------------------------------ brightness

type BrightnessSettings = { mode?: "set" | "up" | "down" | "toggle"; value?: number; step?: number };

@action({ UUID: "com.antvenom.o2mini.brightness" })
class BrightnessAction extends MouseAction<BrightnessSettings> {
	/** Last brightness above zero, so "toggle" and a dial press can turn the lights back on. */
	private lastOn = 100;
	/** Where the dial is heading; runs ahead of state.json while a turn is still being sent. */
	private target: number | null = null;
	private targetAt = 0;

	private current(): number {
		return currentBrightness(getState()) ?? 100;
	}

	private apply(a: AnyAction<BrightnessSettings>, value: number): void {
		value = clampPct(value, 100);
		if (value > 0) this.lastOn = value;
		this.target = value;
		this.targetAt = Date.now();
		sendLatest("brightness", ["brightness", value]);
		void this.drawValue(a, value);
	}

	override async onKeyDown(ev: KeyDownEvent<BrightnessSettings>): Promise<void> {
		const s = ev.payload.settings;
		const cur = this.current();
		const step = clampPct(s.step, 10) || 10;
		let next: number;
		switch (s.mode ?? "set") {
			case "up": next = cur + step; break;
			case "down": next = cur - step; break;
			case "toggle": next = cur > 0 ? 0 : this.lastOn; break;
			default: next = clampPct(s.value, 50);
		}
		if (cur > 0) this.lastOn = cur;
		const r = await send(["brightness", clampPct(next, 100)]);
		if (!r.ok) await ev.action.showAlert();
	}

	override onDialRotate(ev: DialRotateEvent<BrightnessSettings>): void {
		const base = this.target ?? this.current();
		const step = clampPct(ev.payload.settings.step, 5) || 5;
		this.apply(ev.action, base + ev.payload.ticks * step);
	}

	override onDialDown(ev: DialDownEvent<BrightnessSettings>): void {
		const cur = this.target ?? this.current();
		this.apply(ev.action, cur > 0 ? 0 : this.lastOn);
	}

	protected async redrawAll(): Promise<void> {
		if (this.target === this.current() || Date.now() - this.targetAt > 1500) this.target = null; // the mouse caught up with the dial
		await super.redrawAll();
	}

	private async drawValue(a: AnyAction<BrightnessSettings>, value: number): Promise<void> {
		if (a.isDial()) {
			await a.setFeedback({ title: "Mouse light", value: value === 0 ? "Off" : `${value}%`, indicator: { value } });
		}
	}

	protected async draw(a: AnyAction<BrightnessSettings>, s: BrightnessSettings, state: MouseState | null): Promise<void> {
		const cur = currentBrightness(state);
		if (cur && cur > 0) this.lastOn = cur;
		if (a.isDial()) {
			await this.drawValue(a, this.target ?? cur ?? 0);
			return;
		}
		const now = cur == null ? "?" : cur === 0 ? "OFF" : `${cur}%`;
		const step = clampPct(s.step, 10) || 10;
		const label = { set: `SET ${clampPct(s.value, 50)}%`, up: `+${step}%`, down: `-${step}%`, toggle: "ON/OFF" }[s.mode ?? "set"];
		await a.setImage(brightnessImage(label, now, cur));
	}
}

// ------------------------------------------------------------------ DPI

type DpiSettings = { mode?: "set" | "stage" | "next" | "prev"; value?: number; stage?: number };

@action({ UUID: "com.antvenom.o2mini.dpi" })
class DpiAction extends MouseAction<DpiSettings> {
	private targetStage: number | null = null;
	private targetAt = 0;

	override async onKeyDown(ev: KeyDownEvent<DpiSettings>): Promise<void> {
		const s = ev.payload.settings;
		const mode = s.mode ?? "set";
		const args =
			mode === "next" ? ["dpi-next"] :
			mode === "prev" ? ["dpi-prev"] :
			mode === "stage" ? ["dpi-stage", Math.max(1, Math.min(6, Number(s.stage) || 1))] :
			["dpi", dpiValue(s.value)];
		await this.run(ev.action, args);
	}

	override onDialRotate(ev: DialRotateEvent<DpiSettings>): void {
		const p = activeProfile(getState())?.performance;
		if (!p) return;
		const n = p.stages.length;
		const from = this.targetStage ?? p.stage;
		const to = Math.max(1, Math.min(n, from + ev.payload.ticks)); // no wrap-around on a dial
		this.targetStage = to;
		this.targetAt = Date.now();
		sendLatest("dpi", ["dpi-stage", to]);
		void ev.action.setFeedback({ title: `DPI  ${to}/${n}`, value: String(p.stages[to - 1].dpi), indicator: { value: n > 1 ? ((to - 1) / (n - 1)) * 100 : 100 } });
	}

	override async onDialDown(ev: DialDownEvent<DpiSettings>): Promise<void> {
		const s = ev.payload.settings;
		await this.run(ev.action, (s.mode ?? "set") === "set" ? ["dpi", dpiValue(s.value)] : ["dpi-next"]);
	}

	protected async redrawAll(): Promise<void> {
		if (this.targetStage === currentDpi(getState())?.stage || Date.now() - this.targetAt > 1500) this.targetStage = null;
		await super.redrawAll();
	}

	protected async draw(a: AnyAction<DpiSettings>, s: DpiSettings, state: MouseState | null): Promise<void> {
		const cur = currentDpi(state);
		const p = activeProfile(state)?.performance;
		if (a.isDial()) {
			const n = p?.stages.length ?? 1;
			await a.setFeedback({
				title: cur ? `DPI  ${cur.stage}/${n}` : "DPI",
				value: cur ? String(cur.dpi) : "?",
				indicator: { value: cur && n > 1 ? ((cur.stage - 1) / (n - 1)) * 100 : 100 },
			});
			return;
		}
		const mode = s.mode ?? "set";
		if (mode === "set") {
			const v = dpiValue(s.value);
			const stage = p?.stages.find((x) => x.dpi === v);
			await a.setImage(dpiImage("DPI", String(v), stage?.color ?? null, cur?.dpi === v));
		} else if (mode === "stage") {
			const n = Math.max(1, Math.min(6, Number(s.stage) || 1));
			const st = p?.stages[n - 1];
			await a.setImage(dpiImage(`STAGE ${n}`, st ? String(st.dpi) : "-", st?.color ?? null, cur?.stage === n));
		} else {
			await a.setImage(dpiImage(mode === "next" ? "DPI â–²" : "DPI â–¼", cur ? String(cur.dpi) : "?", cur?.color ?? null, false));
		}
	}
}

function dpiValue(v: unknown): number {
	const n = Number(v);
	if (!Number.isFinite(n)) return 800;
	return Math.round(Math.max(100, Math.min(26000, n)) / 50) * 50;
}

// ------------------------------------------------------------------ profile

type ProfileSettings = { profile?: number };

@action({ UUID: "com.antvenom.o2mini.profile" })
class ProfileAction extends MouseAction<ProfileSettings> {
	override async onKeyDown(ev: KeyDownEvent<ProfileSettings>): Promise<void> {
		await this.run(ev.action, ["profile", profileOf(ev.payload.settings)]);
	}

	protected async draw(a: AnyAction<ProfileSettings>, s: ProfileSettings, state: MouseState | null): Promise<void> {
		if (!a.isKey()) return;
		const n = profileOf(s);
		await a.setImage(profileImage(n, state?.active_profile === n));
	}
}

function profileOf(s: ProfileSettings): number {
	const n = Number(s.profile);
	return n === 2 || n === 3 ? n : 1;
}

// ------------------------------------------------------------------

startBridge();
streamDeck.actions.registerAction(new ColorAction());
streamDeck.actions.registerAction(new LiveAction());
streamDeck.actions.registerAction(new BrightnessAction());
streamDeck.actions.registerAction(new DpiAction());
streamDeck.actions.registerAction(new ProfileAction());
streamDeck.connect();
