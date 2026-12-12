// Shape of state.json as written by o2mini.py, plus small helpers to read it.

export type Lighting = { effect: string; colors: string[]; speed: number; brightness: number };
export type Stage = { dpi: number; color: string };
export type Performance = { stages: Stage[]; stage: number; polling: number; lod: number; debounce: number; motion_sync: boolean };
export type Profile = { lighting: Lighting; performance: Performance; bindings: Record<string, string> };
/** client: which interface started the effect ("Stream Deck", "GloryMouseUnlock app", ...): the "live flag". */
export type Live = { name: string; color: string; speed: number; brightness: number; fps?: number; client?: string; title?: string };
/** An effect saved in the effects creator; colors are its seven lights at their brightest, for the button picture. */
export type SavedEffect = { name: string; colors: string[] };
export type Owner = { client: string; what: string; at: number };
export type MouseState = {
	active_profile: number;
	profiles: Record<string, Profile>;
	live?: Live | null;
	/** changes whenever an effect is saved or deleted in the effects creator */
	effects_at?: number;
	owners?: Partial<Record<"lighting" | "dpi" | "profile" | "buttons", Owner>>;
};

/** How this plugin names itself to the GloryMouseUnlock service. Must match the default in o2mini.py's serve. */
export const CLIENT = "Stream Deck";

export const LIVE_EFFECTS = ["fire", "candle", "waterfall", "ocean", "twinkle", "heartbeat"] as const;

/** Brightness the mouse is showing right now: the live effect's while one runs, else the saved lighting's. */
export function currentBrightness(s: MouseState | null): number | null {
	if (s?.live) return s.live.brightness;
	return activeProfile(s)?.lighting.brightness ?? null;
}

export function activeProfile(s: MouseState | null): Profile | null {
	return s ? s.profiles[String(s.active_profile)] ?? null : null;
}

export function currentDpi(s: MouseState | null): { dpi: number; stage: number; color: string } | null {
	const p = activeProfile(s)?.performance;
	if (!p || !p.stages.length) return null;
	const st = p.stages[Math.min(p.stage, p.stages.length) - 1];
	return { dpi: st.dpi, stage: p.stage, color: st.color };
}

export const EFFECTS = ["solid", "breathing-single", "breathing", "rave", "glorious", "seamless-breathing", "tail", "wave", "off"] as const;
export const COLORLESS = new Set(["glorious", "seamless-breathing", "tail", "wave", "off"]);

export function normHex(c: string | undefined, fallback = "00ff00"): string {
	const h = (c ?? "").replace("#", "").toLowerCase();
	return /^[0-9a-f]{6}$/.test(h) ? h : fallback;
}

/** The mouse has 21 brightness levels (0-20); Core's 0-100 scale rounds down to multiples of 5. */
export function clampPct(v: unknown, fallback: number): number {
	const n = Number(v);
	if (!Number.isFinite(n)) return fallback;
	return Math.max(0, Math.min(100, Math.round(n)));
}
