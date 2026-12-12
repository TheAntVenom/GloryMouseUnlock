// Button pictures, drawn as SVG so they stay sharp on every Stream Deck model.
// "active" = this button matches what the mouse is doing right now (green bar along the bottom).

const FONT = `font-family="Segoe UI, Arial, sans-serif" font-weight="700" text-anchor="middle"`;
const ACTIVE = "#1f9d4c";

function svg(body: string): string {
	const s = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">${body}</svg>`;
	return "data:image/svg+xml;charset=utf8," + encodeURIComponent(s);
}

function esc(t: string): string {
	return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function activeBar(active: boolean): string {
	return active ? `<rect x="0" y="134" width="144" height="10" fill="${ACTIVE}"/>` : "";
}

/** Colour scaled toward black by brightness, but never fully dark so the button stays readable. */
function dim(hex: string, pct: number): string {
	const k = 0.2 + 0.8 * (pct / 100);
	const ch = (i: number) => Math.round(parseInt(hex.slice(i, i + 2), 16) * k).toString(16).padStart(2, "0");
	return "#" + ch(0) + ch(2) + ch(4);
}

function textColorOn(hex: string): string {
	const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
	return 0.299 * r + 0.587 * g + 0.114 * b > 150 ? "#111111" : "#ffffff";
}

const EFFECT_LABEL: Record<string, string> = {
	solid: "", "breathing-single": "BREATHE", breathing: "BREATHE", rave: "RAVE", glorious: "RAINBOW",
	"seamless-breathing": "SEAMLESS", tail: "TAIL", wave: "WAVE", off: "OFF",
};

export function colorImage(hex: string, effect: string, brightness: number, colorless: boolean, active: boolean): string {
	const label = EFFECT_LABEL[effect] ?? effect.toUpperCase();
	let swatch: string;
	if (effect === "off") {
		swatch = `<circle cx="72" cy="62" r="40" fill="#111" stroke="#444" stroke-width="4"/>`;
	} else if (colorless) {
		const stops = ["#ff0000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#ff00ff", "#ff0000"]
			.map((c, i) => `<stop offset="${(i / 6).toFixed(2)}" stop-color="${dim(c.slice(1), brightness)}"/>`).join("");
		swatch = `<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">${stops}</linearGradient></defs>` +
			`<circle cx="72" cy="62" r="42" fill="url(#g)"/>`;
	} else {
		const c = dim(hex, brightness);
		swatch = `<circle cx="72" cy="62" r="48" fill="${c}" opacity="0.25"/><circle cx="72" cy="62" r="40" fill="${c}"/>`;
	}
	const inner = label && !colorless && effect !== "off"
		? `<text x="72" y="69" font-size="17" fill="${textColorOn(dim(hex, brightness).slice(1))}" ${FONT}>${label}</text>`
		: label ? `<text x="72" y="69" font-size="17" fill="#ffffff" ${FONT}>${label}</text>` : "";
	const pct = effect === "off" ? "" : `<text x="72" y="128" font-size="24" fill="#d8d8d8" ${FONT}>${brightness}%</text>`;
	return svg(`<rect width="144" height="144" fill="#1c1c1c"/>${swatch}${inner}${pct}${activeBar(active)}`);
}

const LIVE_LABEL: Record<string, string> = {
	fire: "FIRE", candle: "CANDLE", waterfall: "WATERFALL", ocean: "OCEAN", twinkle: "TWINKLE", heartbeat: "HEARTBEAT",
};

/** Live effect key: a little row of "LEDs" in the effect's colour, with flame/wave shading by effect. */
export function liveImage(effect: string, hex: string, brightness: number, active: boolean): string {
	const c = dim(hex, brightness);
	const hot = dim(mixHex(hex, "ffd27a", 0.55), brightness);
	const levels: Record<string, number[]> = {
		fire: [0.55, 0.9, 0.7, 1, 0.6, 0.85, 0.5],
		candle: [0.8, 0.85, 0.9, 1, 0.9, 0.85, 0.8],
		waterfall: [1, 0.75, 0.45, 0.25, 0.45, 0.75, 1],
		ocean: [0.4, 0.6, 0.85, 1, 0.85, 0.6, 0.4],
		twinkle: [0.25, 1, 0.25, 0.25, 0.8, 0.25, 0.25],
		heartbeat: [1, 1, 1, 1, 1, 1, 1],
	};
	const bars = (levels[effect] ?? levels.fire).map((v, i) => {
		const h = 14 + 52 * v;
		const fill = effect === "fire" || effect === "candle" ? (v > 0.8 ? hot : c) : c;
		return `<rect x="${14 + i * 17}" y="${82 - h}" width="13" height="${h}" rx="4" fill="${fill}" opacity="${0.45 + 0.55 * v}"/>`;
	}).join("");
	return svg(
		`<rect width="144" height="144" fill="#1c1c1c"/>${bars}` +
		`<text x="72" y="108" font-size="${effect.length > 7 ? 18 : 22}" fill="#ffffff" ${FONT}>${LIVE_LABEL[effect] ?? effect.toUpperCase()}</text>` +
		`<text x="72" y="128" font-size="15" fill="#9a9a9a" ${FONT}>${active ? "RUNNING" : "LIVE"}</text>` +
		activeBar(active),
	);
}

/** An effect saved in the effects creator: its own colours and name. */
export function savedImage(name: string, colors: string[] | null, active: boolean): string {
	const lights = Array.from({ length: 7 }, (_, i) => {
		const c = colors && /^[0-9a-f]{6}$/i.test(colors[6 - i] ?? "") ? "#" + colors[6 - i] : "#3a3a3a"; // front light first
		return `<rect x="${14 + i * 17}" y="16" width="13" height="44" rx="4" fill="${c}" stroke="#4a4a4a" stroke-width="1"/>`;
	}).join("");
	const lines = wrap(name, 12, 2);
	const size = Math.max(...lines.map((l) => l.length)) > 9 ? 18 : 22;
	const top = lines.length > 1 ? 84 : 95;
	const text = lines.map((l, i) => `<text x="72" y="${top + i * 22}" font-size="${size}" fill="#ffffff" ${FONT}>${esc(l)}</text>`).join("");
	const note = !colors ? "NOT FOUND" : active ? "RUNNING" : "LIVE";
	return svg(
		`<rect width="144" height="144" fill="#1c1c1c"/>${lights}${text}` +
		`<text x="72" y="128" font-size="15" fill="${colors ? "#9a9a9a" : "#ffb547"}" ${FONT}>${note}</text>` + activeBar(active),
	);
}

/** Splits a name over at most `max` lines of about `width` characters; what doesn't fit ends in an ellipsis. */
function wrap(text: string, width: number, max: number): string[] {
	const lines: string[] = [];
	let rest = Array.from(text.trim());
	while (rest.length && lines.length < max) {
		if (rest.length <= width) {
			lines.push(rest.join(""));
			break;
		}
		if (lines.length === max - 1) {
			lines.push(rest.slice(0, width - 1).join("").trimEnd() + "…");
			break;
		}
		const space = rest.slice(0, width + 1).lastIndexOf(" ");
		const cut = space > 0 ? space : width;
		lines.push(rest.slice(0, cut).join("").trimEnd());
		rest = Array.from(rest.slice(cut).join("").trimStart());
	}
	return lines.length ? lines : ["?"];
}

function mixHex(a: string, b: string, t: number): string {
	const ch = (i: number) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - t) + parseInt(b.slice(i, i + 2), 16) * t)
		.toString(16).padStart(2, "0");
	return ch(0) + ch(2) + ch(4);
}

export function dpiImage(top: string, main: string, color: string | null, active: boolean): string {
	const accent = color ?? "#3a3a3a";
	const size = main.length > 5 ? 34 : main.length > 4 ? 40 : 46;
	return svg(
		`<rect width="144" height="144" fill="#1c1c1c"/>` +
		`<rect x="0" y="0" width="144" height="8" fill="${accent}"/>` +
		`<text x="72" y="44" font-size="22" fill="#9a9a9a" ${FONT}>${esc(top)}</text>` +
		`<text x="72" y="${74 + size / 2.6}" font-size="${size}" fill="#ffffff" ${FONT}>${esc(main)}</text>` +
		activeBar(active),
	);
}

export function brightnessImage(top: string, main: string, level: number | null): string {
	const k = level == null ? 0.5 : level / 100;
	const fill = `rgb(${Math.round(80 + 175 * k)},${Math.round(80 + 155 * k)},${Math.round(40 + 40 * k)})`;
	const rays = Array.from({ length: 8 }, (_, i) => {
		const a = (i * Math.PI) / 4;
		const x1 = 72 + Math.cos(a) * 22, y1 = 46 + Math.sin(a) * 22, x2 = 72 + Math.cos(a) * 31, y2 = 46 + Math.sin(a) * 31;
		return `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${fill}" stroke-width="6" stroke-linecap="round"/>`;
	}).join("");
	return svg(
		`<rect width="144" height="144" fill="#1c1c1c"/>${rays}<circle cx="72" cy="46" r="15" fill="${fill}"/>` +
		`<text x="72" y="104" font-size="20" fill="#9a9a9a" ${FONT}>${esc(top)}</text>` +
		`<text x="72" y="132" font-size="26" fill="#ffffff" ${FONT}>${esc(main)}</text>`,
	);
}

export function profileImage(n: number, active: boolean): string {
	return svg(
		`<rect width="144" height="144" fill="${active ? "#1d3a28" : "#1c1c1c"}"/>` +
		`<text x="72" y="44" font-size="22" fill="#9a9a9a" ${FONT}>PROFILE</text>` +
		`<text x="72" y="108" font-size="64" fill="#ffffff" ${FONT}>${n}</text>` +
		activeBar(active),
	);
}
