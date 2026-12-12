# Glorious Model O2 Mini — USB protocol notes

Source: static reading of Glorious Core's Electron main process
(`resources/app.asar` → `out/main/index.js`, extracted to `extracted/` with `tools/asar.py`).
Relevant code: `MouseV2WiredDeviceHandler`, `PreparePresetEffectBuffer`,
`PreparePerformanceBuffer`, `PrepareKeybindingBuffer$1`, `PrepareProfileUpdateBuffer`,
`LEDEffectBufferData`.

## Device IDs

| Mode | VID:PID | Write (feature reports) | Read (input events) |
|---|---|---|---|
| Wired | 320F:827A | usage page FF01 / usage 01 (interface 2) | FF00 / FF00 (interface 1, Col01) |
| Wireless, USB cable | 093A:826A | FF00 / 01 | FF00 / FF00 |
| Wireless dongle | 093A:826D | FF00 / 01 | FF00 / FF00 |
| Bluetooth | 093A:826B | FF00 / 01 | FF00 / FF00 |

The wireless variant uses a different packet layout (report ID 3, or 5 for Bluetooth, and lighting split across several packets). Everything below is for the **wired** model.

## Wired transport

64-byte HID **feature report**, report ID `0x07` (byte 0). Byte 1 is the command, byte 2 is
usually the onboard profile (1–3).

| Cmd | Meaning | Layout |
|---|---|---|
| `07 01 PP` | Activate profile PP | rest zero |
| `07 02 PP ...` | Lighting | see below |
| `07 03 PP ...` | Button bindings | 36 bytes at offset 8, 4 bytes per button (button id × 4) |
| `07 04 PP ...` | Performance | offset 3: dpiIndex+1, stageCount, LOD, debounce, polling(1=125,2=250,3=500,4=1000), motionSync; DPI stages at offset 16 + 8·i: DPI/50 (u16 BE), R, G, B |
| `07 05 NN ...` | Macro NN (0–5) | 264-byte report; see [Macros](#macros-07-05) |
| `07 06 NN` | Lights off after NN minutes without use | 1–254; FF = never. Core never sends it. See below |
| `07 01 FF` | Factory reset | the mouse rewrites lighting, performance and bindings of all 3 profiles; macros stay |

### Lighting (`07 02`)

| Byte | Value |
|---|---|
| 3 | Effect ID |
| 4 | Speed, 1–20 (Core's 0–100 slider × 0.2) |
| 5 | Brightness, 0–20 |
| 6 | Breathing only: colour count − 1 |
| 16+ | Colour table: RGB triplets. Each effect reads its colours starting at its own slot |

| Effect | ID | Colour slot (byte offset) |
|---|---|---|
| Off | 0 | – |
| Glorious (rainbow) | 1 | – |
| Seamless breathing | 2 | – |
| Breathing | 3 | slot 0 (16), up to 6 colours |
| Solid ("Normally on") | 4 | slot 6 (34) |
| Breathing, single colour | 5 | slot 7 (37) |
| Tail | 6 | – |
| Rave | 7 | slot 8 (40), 2 colours |
| Wave | 8 | – |

Example, solid red at full brightness on profile 1:
`07 02 01 04 0a 14 00 … (byte 34) ff 00 00 …`

### Events from the mouse (read interface)

Input reports starting with `04`:
- `04 F1 PP`: profile changed on the mouse (PP = 1–3)
- `04 F1 A0`: reset to defaults
- `04 F7 ≥80 BB`: a button bound to "shortcut" was pressed (BB = button id)

### Button bindings (`07 03`), 4 bytes per button at offset 8 + id×4

Button ids: left 0, right 1, middle 2, back 3, forward 4, DPI 5, wheel up 6, wheel down 7.

| Bytes | Meaning |
|---|---|
| `00 00 00 00` | Disabled |
| `01 FF 00 00` | Mouse function: 1 left, 2 right, 3 middle, 4 back, 5 forward, A0 wheel up, A1 wheel down, B0/B1 profile up/down |
| `66 FF lo hi` | DPI function: 1 stage up, 2 stage down, 3 cycle up, 4 cycle down, 5 DPI shift (lo/hi = DPI/50, little-endian) |
| `02 MM KK 00` | Keystroke: MM modifier bits (1 Ctrl, 2 Shift, 4 Alt, 8 Win), KK = HID key usage |
| `03 lo hi 00` | Consumer/media usage (e.g. CD = play/pause) |
| `20+n MM` | Macro n, counted from 0 (mode 01 once, 02–DF that many times, E0 repeat while held, E1 toggle) |
| `04 01` | "Tell the host": the mouse only reports `04 F7 80+(id>>4) id&0F` on press and `04 F7 00 …` on release. Core uses it to launch programs, and so do our `open:` buttons |

### Macros (`07 05`)

From offset 8: the number of steps, then 3 bytes per step: `delayHi delayLo key`. The delay (15 bits, taken to be ms)
comes *after* the step, and the top bit of `delayHi` means "press" (clear = release). Keys: HID usages below B7,
E0–E7 modifiers, B7–BB left/right/middle/back/forward, C0/C1 wheel up/down. About 84 steps fit.

Two things in the firmware to be careful with:

- **Only 0–5 are valid for NN.** There's RAM for six macros and no bounds check: 6 or more would overwrite other
  memory. The same goes for macro bindings above 25.
- **One step count is shared by all six.** It's set whenever a macro is loaded, not when one is played, so after a
  restart all macros use the count of the last one. The tool therefore always writes all six with the same count and
  fills the shorter ones up with steps that do nothing.

### Lights off when idle (`07 06`)

NN × 60,000 ms. It's kept with the performance settings of the active profile and can be read back at offset 9 of
`07 84 PP`. `07 04` ignores its own byte 9 and stores the value in use.

### Getting settings back (found in the firmware; Core never uses it for this mouse)

Send `07 8x PP`, then GET_FEATURE report 7 with a **520-byte** buffer. The mouse copies the saved block from its
EEPROM into the reply. Bytes 0–2 are `07 8x PP`, and the rest has the same layout as the matching set command:

| Read | Returns |
|---|---|
| `07 82 PP` | saved lighting (46 bytes, layout of `07 02`) |
| `07 83 PP` | saved bindings (92 bytes) |
| `07 84 PP` | saved performance (69 bytes) |
| `07 85 NN` | macro NN (from offset 8) |
| `07 86 xx` | performance block plus VID/PID/firmware version |
| `07 81` | clears the reply buffer and reports the active profile in byte 2 |

The mouse fills the reply in the background: until it's done, GET_FEATURE returns the previous reply or an empty one.
A macro takes longer than the 30 ms that's enough for the others, so check byte 2 and, for macros, that the step count
isn't 0.

Verified on the mouse: `07 82 01` returned the saved profile 1 lighting.

## Firmware findings (v5017, `firmware/`)

Image: `firmware.bin` from Glorious's updater package. It's plain Cortex-M Thumb code (not encrypted) at
0x08007000, with a bootloader below that. Disassembled with capstone (`tools/firmware/`); nothing was ever
sent to the bootloader, and the updater was never run.

- A SET_FEATURE on interface 2 with byte 0 = `07` is copied to a buffer. The main loop handles it in
  `0x08007494`, switching on byte 1 (the command).
- **Settings storage is an external I2C EEPROM** (device address 0xA0, 16-bit addressing). Per profile PP:
  performance at `PP000+0x100`, bindings at `+0x200`, lighting at `+0x300`, macros at `0x4000+NN*0x100`.
- **`07 02` (lighting), `07 03`, `07 04` and `07 05` each write their block to the EEPROM immediately.** The
  main loop waits about 4 ms and then blocks on the I2C transfer. So every lighting change costs one EEPROM page
  write (endurance typically 100k–1M writes per page) plus a few milliseconds of stalled main loop.
- **Direct LED mode exists and is RAM-only:**
  - `07 23 xx RR GG BB`: every LED to one colour. Sets the effect to 9 (a "no animation" slot in the renderer)
    and writes the LED colour buffer. Nothing is saved. Verified on the mouse: it turned blue, and the
    EEPROM lighting read back identical before and after.
  - `07 07 ...`: per-LED colours. LED i (1–7) takes RGB from bytes `8+3i … 10+3i`. Also RAM-only.
    On the O2 Mini, LED 1 is at the back and LED 7 at the front. The light bars on both sides show the same seven
    colours (mirrored), and the scroll wheel has no light.
  - The saved effect comes back on replug, or on any `07 02` or profile load.
- **Commands to never send:** `07 30` (reboots into the firmware-update bootloader), `07 26` (writes the MCU's
  internal flash at 0x08006100), `07 25` (writes sensor registers), `07 88` (special sensor path in the USB
  interrupt).
- Other commands seen: `07 11` (next lighting effect, like the mouse's own button combination), `07 09 V` (internal
  timing, not a setting), `07 24 V` (stores a byte nothing reads), `07 27` (reads the internal-flash block),
  `07 28` (does nothing).

## Status

- [x] Lighting: confirmed on the mouse (red → green).
- [x] DPI: confirmed on the mouse (stage 1 = 400 DPI, then back to stage 5).
- [x] Bindings: confirmed (re-sent PgDn/PgUp/F3 bindings still work after the packet).
- [x] Macros (`07 05`): confirmed, including timing and all play modes.
- [ ] Lights-off time (`07 06`), factory reset (`07 01 FF`) and `04 01` buttons: implemented from the firmware, tested with
  a simulated mouse only so far.
