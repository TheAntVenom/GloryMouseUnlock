import { build } from "esbuild";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const binDir = "com.antvenom.glorymouseunlock.sdPlugin/bin";
mkdirSync(binDir, { recursive: true });

// Release build (`node build.mjs --release`): the plugin uses the separately installed app.
// Development build: it runs o2mini.py from this source checkout (one level up) with its Python venv.
const release = process.argv.includes("--release");
const projectDir = release ? "" : resolve("..");
const APP_NAME = "GloryMouseUnlock"; // must match APP_NAME in o2mini.py

// The SDK depends on CommonJS packages (ws) that call require("events") etc. An ESM bundle has no
// `require`, so recreate it up front; without this the plugin crashes on startup.
await build({
	entryPoints: ["src/plugin.ts"],
	bundle: true,
	platform: "node",
	target: "node20",
	format: "esm",
	outfile: binDir + "/plugin.js",
	define: { __DEV_DIR__: JSON.stringify(projectDir), __APP_NAME__: JSON.stringify(APP_NAME) },
	banner: { js: 'import { createRequire as __cr } from "module"; const require = __cr(import.meta.url);' },
	logLevel: "info",
});
console.log(release ? "  release build: uses the installed app" : "  dev build, source checkout: " + projectDir);
