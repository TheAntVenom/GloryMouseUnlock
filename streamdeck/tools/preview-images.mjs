// Writes build/preview.html showing every button picture, for a quick visual check without Stream Deck.
// usage: node tools/preview-images.mjs   (needs Node 22.6+ for .ts imports)
import { mkdirSync, writeFileSync } from "node:fs";
import { brightnessImage, colorImage, dpiImage, profileImage } from "../src/images.ts";

const imgs = [
	["solid green 100%", colorImage("00ff00", "solid", 100, false, true)],
	["solid red 30%", colorImage("ff0000", "solid", 30, false, false)],
	["breathe yellow", colorImage("ffff00", "breathing-single", 80, false, false)],
	["rainbow", colorImage("00ff00", "glorious", 60, true, false)],
	["off", colorImage("00ff00", "off", 0, false, false)],
	["brightness set", brightnessImage("SET 50%", "100%", 100)],
	["brightness +", brightnessImage("+10%", "30%", 30)],
	["dpi 800 active", dpiImage("DPI", "800", "#26B4FF", true)],
	["dpi 26000", dpiImage("DPI", "26000", null, false)],
	["dpi next", dpiImage("DPI ▲", "3200", "#BA01FF", false)],
	["profile 1", profileImage(1, true)],
	["profile 2", profileImage(2, false)],
];
mkdirSync("build", { recursive: true });
writeFileSync("build/preview.html", `<!DOCTYPE html><body style="background:#111;color:#aaa;font:12px sans-serif;display:flex;flex-wrap:wrap;gap:16px">` +
	imgs.map(([n, src]) => `<figure style="margin:0"><img src="${src}" width="144" height="144" style="border-radius:16px"><figcaption>${n}</figcaption></figure>`).join("") + `</body>`);
console.log("wrote build/preview.html");
