# GloryMouseUnlock: RGB and settings software for Glorious mice

Free, open-source Windows software for **Glorious gaming mice**. Change the RGB lighting, design **custom lighting
effects**, and set DPI, polling rate, buttons and profiles, from a desktop app, a **Stream Deck** or the command line.
It's an alternative to Glorious Core, which doesn't need to be installed.

Made for the **Glorious Model O2 Mini (wired)**. The wired Model O2 and Model D2 should work too, but are untested: see
[supported mice](#supported-glorious-mice).

**[Download for Windows](../../releases/latest)** · [Make your own effects](#make-your-own-rgb-effects) ·
[Install](#install) · [FAQ](#faq)

![The effects creator: a Glorious Model O2 Mini with a rainbow effect on both light bars, next to the effect's layers and settings](docs/effects-creator.png)

> Unofficial. Not affiliated with, endorsed by or supported by Glorious. "Glorious", "Glorious Core" and "Model O2" are
> trademarks of their owner and are used here only to say which hardware this works with.

## What it does

- **RGB lighting:** every built-in effect, any color, brightness and speed.
- **Live effects:** Fire, Candle, Waterfall, Ocean, Twinkle and Heartbeat, rendered on your PC and streamed to the
  mouse at 30 to 60 frames a second. They use the mouse's temporary color mode, so nothing is written to the
  mouse while they run, and there's no wear.
- **Effects creator:** build your own live effects from up to 16 layers (travel, chase, flash, sparkle, flicker, a
  step-by-step painter and more), each with its own colors, timing and blending. It opens in your browser, plays on
  the mouse as you edit, and lets you save effects or share them as text.
- **DPI:** pick a stage, edit the stage list (up to 6) and each stage's light color, change the polling rate,
  lift-off distance, debounce and motion sync.
- **Buttons:** remap any button except left click to keys, key combos, media keys, mouse functions, DPI functions or
  macros, or have it open a program or website.
- **Macros:** record or write up to 6. They're stored on the mouse, so they play without any program running.
- **Lights off when idle:** after as many minutes as you like. Glorious Core doesn't offer this one.
- **Factory reset** of all the mouse's settings.
- **Profiles:** switch between the mouse's 3 onboard profiles.
- **Reads your mouse:** on start it reads what's actually saved on the mouse, so it shows your real settings.

![The GloryMouseUnlock app: lighting, button remapping, macros, DPI and profiles for a Glorious mouse, all on one screen](docs/app-window.png)

Three ways to use it, all sharing the same settings:

| | |
|---|---|
| **Desktop app** | `GloryMouseUnlock.exe`: everything on one screen, following your Windows light or dark setting. |
| **Stream Deck plugin** | buttons and dials for color, live effects (including your own), brightness, DPI and profiles. |
| **Command line** | `gmu.exe`: for scripts, hotkeys (AutoHotkey etc.) or anything else. |

Behind all three is one small **background service** that owns the mouse and runs live effects. It starts by
itself when needed, so closing the app or Stream Deck never stops an effect. Turn on **Start with Windows** in the
app (or `gmu autostart on`) and your effect comes back by itself after a restart. `gmu service-stop` stops it and
puts the mouse's saved lighting back.

The effects creator's page is served by that service to your own PC only (`127.0.0.1`), and needs a key only the app
hands out. It runs only while the creator is in use, and stops about 15 seconds after you close the page. Shared
effects are plain settings, never code, and every value is checked when one is loaded.

## Make your own RGB effects

Click **Open the effects creator** in the app, or run `gmu creator`. The creator opens in your browser.

1. Pick a starting point from **Open an effect**, try **Surprise me**, or start from a blank effect.
2. Click **Show on mouse** to see every change on the mouse as you make it.
3. Add layers. Each one answers four questions: what the light does, what color it is, when it happens, and where
   it is. The top layer is drawn last, and can cover, brighten or tint the layers below.
4. Want the same effect in another color? Slide **Shift all colors** above the layers, then save it under a new name.
5. Name it and click **Save**. It then appears in the app's lighting menu as "Mine: …", in the Stream Deck's
   **Mouse Live Effect** settings under **My effects**, and as `gmu play "My effect"`.

| Motion | What it does |
|---|---|
| Hold | stays still |
| Pulse | fades in and out |
| Travel | rolls colors along the mouse |
| Chase | runs a dot with a tail along the lights |
| Flash | bursts and fades away, like lightning |
| Sparkle | pops single lights at random |
| Flicker | wobbles unevenly, like a flame |
| Paint | plays steps you paint light by light |

The O2 Mini has seven separate lights from back to front. Both side bars always show the same colors, so an effect
can't make the left and right sides differ. **Share** turns an effect into text that someone else can paste in.

## Supported Glorious mice

| Mouse | Status |
|---|---|
| Glorious Model O2 Mini (wired) | **Tested** with firmware 5017. Macros, the lights-off timer and factory reset only work with that version. |
| Glorious Model O2 (wired) | Should work, **untested.** Lighting, DPI and buttons only: no macros, live effects or reading settings back. |
| Glorious Model D2 (wired) | Should work, **untested.** Same as the Model O2. |
| Wireless models, Pro series, Model I / I2, O3 / D3, Model O Eternal | Not supported yet: they use different protocols. |

The two untested mice use exactly the same code in Glorious Core as the O2 Mini, so their settings commands are
identical. Live effects use commands found in the O2 Mini's own firmware, so they stay off on other mice until
someone checks those mice's firmware the same way. If you have one of these mice, reports are very welcome.

## Install

For Windows 10 and 11. There's nothing else to install.

1. Download `GloryMouseUnlock-windows.zip` (and the `.streamDeckPlugin` if you use a Stream Deck) from the
   [releases page](../../releases/latest).
2. Unzip the `GloryMouseUnlock` folder anywhere you like (for example `C:\Program Files\GloryMouseUnlock`) and run
   `GloryMouseUnlock.exe` once. Windows may warn about an unknown publisher, because the app isn't code-signed.
3. **Stream Deck (optional):** double-click `GloryMouseUnlock.streamDeckPlugin`. The plugin uses the app you
   just installed. Run the app once first so the plugin can find it.

**Updating:** quit Stream Deck, close the app and run `gmu service-stop`. Then replace the `GloryMouseUnlock` folder,
open the app, and install the new plugin if you use one. Your settings and saved effects are kept.

**Stream Deck plugin older than 1.0.0.7?** Its buttons need moving to the new plugin once, which takes a minute:
[how to move them](streamdeck/README.md#coming-from-a-version-before-1007).

Close Glorious Core while using GloryMouseUnlock, or the two will fight over the mouse. Your settings and saved
effects live in `%APPDATA%\GloryMouseUnlock`.

### Running from source

Python 3.10 or newer on Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python o2mini.py --help  # command line
```

Settings are kept next to the script when running from source.

The desktop app is built with the C# compiler that comes with Windows, and can run on top of the source:

```
powershell -ExecutionPolicy Bypass -File window\build.ps1 -Out GloryMouseUnlock-dev.exe
set GMU_PROGRAM=%CD%\.venv\Scripts\python.exe^|%CD%\o2mini.py
GloryMouseUnlock-dev.exe
```

### Building the release

```
.venv\Scripts\pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File build.ps1
```

This makes `release\` with the app, the plugin, a zip and SHA-256 checksums. The Stream Deck plugin's source is in
[streamdeck/](streamdeck/); `node build.mjs` there makes a development build that runs this source checkout
instead of the installed app.

## Project layout

| Path | What it is |
|---|---|
| `o2mini.py` | everything that talks to the mouse: protocol, safety allow-list, effects, command line, and the `serve` mode the plugin uses |
| `macros.py` | macros: how they're written, and how the mouse stores them |
| `effects.py` | the layer engine behind custom effects, and the saved-effects library |
| `creator.py`, `creator.html` | the effects creator: a small local web server, and its page |
| `window.py` | what the desktop app shows and sends, in words |
| `window/` | the desktop app's window (C# and WPF; it only draws, and talks to `gmu window`) |
| `streamdeck/` | the Stream Deck plugin (TypeScript; a thin interface over `serve`) |
| `demo.py` | a 25-second light show, for showing it off |
| `PROTOCOL.md` | the USB protocol and firmware notes |
| `tools/` | research scripts: reading Glorious Core's app package, and disassembling firmware images (you supply the files); `effects_parity.py` checks that the creator's preview matches what the mouse shows |

All the logic lives in `o2mini.py` and `effects.py`, so a new interface (a tray icon, a web page,
another macro pad) only needs to
run `gmu` commands or talk to `gmu serve` (one JSON request per line on stdin, one reply per line on stdout), which
forwards to the service.

## Command line examples

```
gmu color ff0000 --brightness 80
gmu effect wave --speed 70
gmu live fire --color ff3000         (keeps running in the background)
gmu live-stop                        (back to the saved lighting)
gmu creator                          (open the effects creator)
gmu play "My effect"                 (play an effect you saved there; gmu effects lists them)
gmu dpi 800
gmu dpi-stages 400 800 1600 3200
gmu polling 1000
gmu bind back key:ctrl+shift+F5
gmu bind forward media:PlayPause
gmu bind back open:https://example.com
gmu macro set 1 "Copy and paste" "ctrl+c 100ms ctrl+v"
gmu bind back macro:1                (also macro:1:hold, macro:1:toggle, macro:1:x5)
gmu lights-off-after 10              (minutes without moving the mouse, or never)
gmu profile 2
gmu sync                             (read the mouse's saved settings)
gmu autostart on                     (start the service with Windows)
gmu service-stop                     (stop live effects and the service)
```

`gmu --help` lists everything.

## Safety: it can't brick your mouse

Every packet passes an allow-list before it reaches USB, set per mouse model:

- **Settings commands** (profile, lighting, buttons, DPI, macros): the same ones Glorious Core sends. They store
  settings in the mouse's settings memory, never in its program memory.
- **Two more settings commands** that Core doesn't send: the lights-off timer and the mouse's own factory reset. They
  were found in the O2 Mini's firmware, write to the same settings memory, and are only sent to a mouse with the
  firmware version they were checked in.
- **Temporary color commands:** RAM only; unplugging the mouse clears them.
- **Read commands:** read only.

Firmware updates, the bootloader, program-memory writes and sensor-register writes are **never** sent, on any
mouse. The allow-list is `allowed_commands()` in `o2mini.py`.

## How it works

The protocol was worked out from Glorious Core's own behaviour and the O2 Mini's firmware, for compatibility.
No Glorious code or files are included. See [PROTOCOL.md](PROTOCOL.md) for the full packet format.

## FAQ

**Can I control a Glorious mouse without Glorious Core?**
Yes, if it's one of the [supported mice](#supported-glorious-mice). GloryMouseUnlock talks to the mouse directly. You
still need Glorious Core for firmware updates, which this app never does.

**Does it work with the original Model O, Model D or wireless models?**
No. They use different protocols. Other open-source projects cover some of them:
[gloriousctl](https://github.com/enkore/gloriousctl) (Model O and D, Linux and BSD),
[mxw](https://github.com/korkje/mxw) (Model O and D Wireless) and
[o2ctl](https://github.com/danexpo/o2ctl) (Model O2 Wireless, Linux).

**Does it work with Glorious keyboards, such as the GMMK?**
No, only mice.

**Is there a Mac or Linux version?**
No, Windows only. The [protocol notes](PROTOCOL.md) are there for anyone who wants to build one.

**Do I need a Stream Deck?**
No. The plugin is optional.

**Do effects keep playing when I close the app?**
Yes. Built-in effects run on the mouse itself, and live effects run in a small background service.

## Contributing

Bug reports, and especially reports from owners of the untested mice, are welcome in the issues. Please say which
mouse you have and what you tried.

## License

[GPL-3.0](LICENSE). You can use, change and share it freely; if you share a changed version, it has to stay
open source under the same license.
