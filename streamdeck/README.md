# GloryMouseUnlock: Stream Deck plugin

Stream Deck buttons and dials for GloryMouseUnlock, with no Glorious Core needed. The plugin is only an interface:
it needs the GloryMouseUnlock app installed (see the [main README](../README.md)), and does all its work through
the app's `gmu.exe`.

| Action | Button | Dial (Stream Deck +) |
|---|---|---|
| **Mouse Color** | Applies a colour/effect at a brightness set by a slider in its settings; the dropper next to the colour reads the colour saved on the mouse | – |
| **Mouse Live Effect** | Fire, candlelight, waterfall, ocean, twinkle or heartbeat in any colour, or an effect you saved in the effects creator. Pressing again keeps it playing | – |
| **Mouse Brightness** | Set to a value, brighter, dimmer, or lights on/off | Turn to adjust, press for on/off |
| **Mouse DPI** | Set a DPI, go to a stage, or next/previous stage | Turn to change stage, press to set DPI |
| **Mouse Profile** | Switch to onboard profile 1–3 | – |

Buttons show a green bar while they match what the mouse is doing, and a warning triangle if the mouse didn't
take a command (e.g. it's unplugged).

Brightness uses the mouse's own brightness setting (0–20 on the device, shown as 0–100% in steps of 5). The
colour therefore stays exact at every level, the same way Glorious Core does it.

Live effects are drawn on the PC at 30 frames per second and sent with the mouse's RAM-only direct colour
command, so they never write to the mouse and cause no wear. While one runs, the Brightness action dims the
effect. Pressing its button again keeps it playing; a colour button, another effect or the app replaces it, and the button
then shows as off. Effects run in the app's background service, so they keep going when Stream Deck closes.

## How it works
- `src/bridge.ts` starts `gmu.exe serve` and keeps it running. It finds the app through
  `%APPDATA%\GloryMouseUnlock\install.json`, which the app writes each time it runs. It sends one JSON line per
  command, which takes about 30 ms per press. The app does all the USB work and owns `state.json`, so the desktop
  app, the command line and the buttons always agree.
- `src/plugin.ts` holds the five actions, `src/images.ts` draws the buttons, and `com.antvenom.glorymouseunlock.sdPlugin/ui/`
  holds the settings panels.
- A development build (`npm run build`) runs `../o2mini.py` from this source checkout with `../.venv` instead,
  and uses `../state.json`. The release build (`node build.mjs --release`, used by `../build.ps1`) uses the installed app.

## Build and install
```
npm install
npm run build      # -> com.antvenom.glorymouseunlock.sdPlugin/bin/plugin.js
npm run pack       # -> dist/GloryMouseUnlock.streamDeckPlugin
```
Double-click the `.streamDeckPlugin` file in `dist/` to install or update it in the Stream Deck app.

`node tools/bridge-test.mjs brightness 100` checks the Python side without Stream Deck.

## Coming from a version before 1.0.0.7
The plugin's ID used to be `com.antvenom.o2mini`. Stream Deck treats the new ID as a different plugin, so buttons made
with the old one have to be moved over:

1. Install the new plugin. Don't uninstall the old one yourself, or Stream Deck may remove its buttons.
2. Quit Stream Deck (right-click its tray icon, then **Quit**).
3. Download [Move-Old-Buttons.cmd](https://github.com/TheAntVenom/GloryMouseUnlock/releases/download/v1.1.3/Move-Old-Buttons.cmd) and double-click it, then open Stream Deck again.

It keeps every button's settings, backs up your profiles first and removes the old plugin. Windows may warn about an
unknown publisher; it's a readable script, and its source is [here](tools/Move-Old-Buttons.cmd).

## Notes
- Glorious Core can overwrite these settings if it re-sends its own (on start-up or when you change something in
  it). Close Core, or press the button again.
- Errors go to `o2mini.log` in the app's settings folder and to the plugin log in Stream Deck's plugin folder.
