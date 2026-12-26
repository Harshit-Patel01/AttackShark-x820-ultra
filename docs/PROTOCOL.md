# Protocol of the Attack Shark X820 Ultra (YC3123)

This document summarizes what Harmony uses to talk to the keyboard. It is split into **observed** (we saw the keyboard respond to it), **inferred** (we deduced it from the official driver's JavaScript) and **unknown**.

## 1. Target analyzed

- Official driver: `Attack Shark Driver v4` **3.2.20**.
- Path: `%LOCALAPPDATA%\Programs\Attack Shark Driver v4\resources\app`.
- The app is Electron with the renderer unpacked in `dist/js/` (there is no need to unpack an ASAR).
- The keyboard model is defined in `dist/js/index.9b3cb33f.js`:

```js
{
  id: 3461,
  vid: 0x3151,
  pid: 0x5002,
  name: "yc3123_sg_sg9045_b_3m_1k_rgb_kb",
  displayName: "X820UItra",
  company: "AttackShark",
  layer: 2,
  keyLayout: Common80_SG9045,
  other: {
    screen: { size: { w: 128, h: 128 }, mode: "16" },
    knobKeyCodes: ["AudioVolumeDown", "AudioVolumeMute", "AudioVolumeUp"]
  }
}
```

- The protocol base class is in `dist/js/f2bae3a7.js` (`CommonKb`), and the concrete model in `dist/js/1bcd6146.js` (`Yc3123_sg_sg9045_b_3m_1k_rgb_kb`).

## 2. HID interface

**Observed** with the Windows API:

| Field | Value |
| --- | --- |
| Vendor ID | `0x3151` |
| Product ID (wired) | `0x5002` |
| Product string | `X820UItra` |
| Usage page | `0xFFFF` |
| Usage | `0x0002` |
| Feature report length | `65` bytes (report ID 0 + 64 data) |
| Input report length | `0` (the vendor collection does not use input reports) |

Harmony opens the device with `CreateFileW` (read/write, shared) and uses:

- `HidD_SetFeature(handle, buffer, 65)` to send.
- `HidD_GetFeature(handle, buffer, 65)` to read.
- The first byte of the buffer is the report ID (`0`); the remaining 64 are the packet.

Reads with an unexpected response are retried and, once the attempts run out, produce an error. If a write fails, Harmony does not repeat the whole operation: it may have been applied before the failure. An operation with several settings may end up partially applied. You must reconnect and read the values before trying again.

The interface allows filtering the functions available to remap a key; the filter is local and does not change the HID protocol.

The wheel is presented as a single physical control in the interface, with three selectable functions that still use their respective positions in the matrix.

The key-press highlighting in the Keys view uses local browser events while the window has focus; it sends no events to the backend and does not change the HID protocol.

The lighting simulation and the local preset run in the browser and send no HID commands. The selectable effects are still the YC3123 firmware's own modes; the OpenKeyboard packets for other keyboards are not used.

The official driver gets to the same place through WebHID (`navigator.hid`), not through a kernel driver.

## 3. Packet format

Each command takes up to 64 bytes. The first 9 bytes are significant; the rest is padded with zeros.

```
byte 0..6   command fields
byte 7      checksum for "Bit7" commands
byte 8      checksum for "Bit8" commands (and data if the command is Bit7)
byte 9..63  data / padding
```

Checksum:

- **Bit7**: `byte[7] = 255 - (sum(byte[0..6]) & 0xFF)`.
- **Bit8**: `byte[8] = 255 - (sum(byte[0..7]) & 0xFF)`.

In commands with a payload (image, full matrix), byte 7 is the checksum and the payload starts at byte 8.

## 4. Commands

The **Status** column shows whether Harmony uses it and whether we verified it against the keyboard.

| Command | Name | Direction | Status |
| --- | --- | --- | --- |
| `0x01` | Reset | Bit7 | Verified (not used in the app except for reset) |
| `0x03` | Report rate | Bit7 | Verified |
| `0x04` | Active profile | Bit7 | Verified |
| `0x06` | Debounce | Bit7 | Verified |
| `0x07` | Main light | Bit8 | Verified |
| `0x08` | Side light | Bit8 | Verified |
| `0x09` | Keyboard options (Win/Mac, FN, RT, WASD) | Bit7 | Partially verified |
| `0x0A` | Key matrix | Bit7 | Verified |
| `0x0B` | Macro | Bit7 | Inferred |
| `0x0C` | User image (per-key) | Bit7 | Write and read-back verified on hardware for one key |
| `0x0D` | Music flow frame (42 audio bands) | Bit7 / raw | Decoded from the official stack; streamed ~30×/s (§4.13) |
| `0x0E` | Screen colour frame (one RGB) | Bit7 / raw | Decoded from the official stack; streamed ~12×/s (§4.13) |
| `0x0F` | Dynamic stream enable flag (old 21×6 sync frame) | Bit7 | Firmware returns `1` while a sync slot animates |
| `0x10` | FN layer | Bit7 | Inferred |
| `0x11` | Sleep timings | Bit7 | Verified |
| `0x12` | User GIF | Bit7 | Inferred |
| `0x22` | Screen system info (CPU/RAM/disk/network) | Bit7 | Inferred (driver; native screen) |
| `0x25` | TFT data (16-bit) | Bit7 | Verified |
| `0x28` | OLED/TFT clock | Bit7 | Verified |
| `0x29` | TFT data (24-bit) | Bit7 | Inferred (the model uses 16-bit) |
| `0x2F` | Screen playback mode | Bit7 | Verified |
| `0x80` | RF version | Bit7 | Verified (0 over cable) |
| `0x83` | Read report rate | Bit7 | Verified |
| `0x84` | Read profile | Bit7 | Verified |
| `0x86` | Read debounce | Bit7 | Verified |
| `0x87` | Read main light | Bit7 | Verified |
| `0x88` | Read side light | Bit7 | Verified |
| `0x89` | Read options | Bit7 | Verified |
| `0x8A` | Read matrix | Bit7 | Verified |
| `0x8C` | Read per-key colors | Bit7 | Read verified on hardware |
| `0x8F` | ID / USB version | Bit7 | Verified |
| `0x91` | Read sleep | Bit7 | Verified |
| `0xA5` | Start TFT upload | Bit7 | Verified |
| `0xAD` | OLED/flash version | Bit7 | Verified |
| `0xAF` | Read menu | Bit7 | Inferred |
| `0xAC` | Erase flash | Bit7 | Inferred (upgrades only) |

### 4.1 Report rate

Write (`Bit7`):

```
[0x03, 0x00, idx]
```

`idx`: `0=8000`, `1=4000`, `2=2000`, `3=1000`, `4=500`, `5=250`, `6=125`.

Read `0x83`: the index is in `resp[2]`.

### 4.2 Profile

Write (`Bit7`): `[0x04, profile]` (0–3; the X820 Ultra uses 0–1).
Read `0x84`: `resp[1]`.

### 4.3 Debounce

Write (`Bit7`): `[0x06, ms]`.
Read `0x86`: `resp[1]`.

### 4.4 Main light

Write (`Bit8`):

```
[0x07, mode, 4-speed, brightness, option<<4 | extra_mode, r, g, b]
```

- `mode`: index into `LIGHT_MODES` (0–25).
- `speed`: 0–4; it is inverted in the packet (`4 - speed`).
- `brightness`: 0–4. The firmware has no level 5: the official driver clamps every effect to `maxValue: 4` (`Math.min(bright, 4)`), so 5 produces no change.
- `extra_mode`:
  - `8` = *dazzle*.
  - `7` = normal.
  - For `LightUserPicture`: only `option<<4`.
  - For `LightMusicFollow2/3`: `option<<4 | (dazzle ? 0 : 4)`.
  - For `LightScreenColor`: `0`.
- `LightUserPicture` forces RGB `(0, 200, 200)` in the packet.
- `LightUserColor` uses the chosen RGB.

Read `0x87`:

```
resp[1] = mode
resp[2] = 4 - speed
resp[3] = brightness
resp[4] = option<<4 | extra
resp[5..7] = r, g, b
```

For the music modes, the lower nibble `0` means Dazzle active and `4` means disabled. In those modes, and in `LightScreenColor` / `LightUserPicture`, the lower nibble is a flag, not a "common colour" index: `4` happens to be the cyan index, so a parser that maps it would report Music flow as cyan instead of the stored RGB. `LightUserPicture` also stores the fixed `(0, 200, 200)` placeholder, so Harmony remembers the last real colour per light (`DeviceManager.last_colors`) and uses it when `keepColor` is sent while that mode is active. These modes are firmware effects, but the sync slots **need a frame stream** to animate (see section 4.13).

The user confirmed that "Music Follow" works with the official driver. The driver's sync path animates the two slots from a 42-band audio spectrum (`0x0D`) and the screen's average colour (`0x0E`); in Harmony both streams are produced locally (section 4.13). The USB compatibility indicator (`0x8F`, byte 11) was read as `1` on this device.

### 4.5 Side light

Write (`Bit8`):

```
[0x08, mode, speed, brightness, option<<4 | extra, r, g, b]
```

**Model-supported modes:** `0=Off`, `1=AlwaysOn`, `2=Breath`, `3=Neon`,
`4=Wave`, `5=Snake`. `Neon` forces `extra=8`. Side speed at byte 2 is
**not inverted**, unlike main lighting.

The generic driver base class also names IDs 20/21/22, but the X820 Ultra's
**model-specific** `sideLightLayout` does not offer these modes. The first 1.2.5
test build incorrectly promoted that generic table into a capability claim.
After the user reported a frozen strip, an authorized read-only status query
identified hardware **3922** (SG9045-C / RY6602), not the older 3461 (SG9045-B /
YC3123). In the live [v4 driver bundle](https://qmk.top/v4/js/index.2c52dd80.js),
ID 3922 selects side layout `ei`, and ID 3461 selects `Y`; both contain only 0..5.
Their main-light layouts offer Music flow and Screen color.

Observed over receiver PID `5052`: main raw `87 15 03 04 00 ff 44 00 00`,
side raw `88 15 02 04 00 d6 d4 8f 00`, with the main screen worker at 12 fps.
The user saw the side strip frozen. **A stored/read-back mode ID is not proof
that the strip renders that mode.**

Corrected code only exposes/writes side IDs 0..5 and rejects other modes before
any hardware or stream changes. Read `0x88` still decodes stored 20/21/22 for
diagnostics, with `sideLight.supported=false`; valid 0..5 return `true`.
`modeIndex` remains the raw firmware value. Short replies are rejected.
The UI identifies unsupported stored modes instead of silently selecting another.
Only main-key selections start/adopt dynamic capture; changing the strip to a
supported mode preserves a main-key stream.

No known verified side-stream command or LED offset was found. Software emulation
would require a safe volatile update path; do not repeatedly send potentially
persistent `0x08` configuration writes as a workaround. No automatic reset or
restoration write is performed. See [corrected research](SIDE_LIGHTING_RESEARCH.md).

### 4.6 Sleep

Write (`Bit7`), 16 bytes:

```
[0x11, 0,0,0,0,0,0,0,
 bt_lo, bt_hi,
 wired_lo, wired_hi,
 deep_bt_lo, deep_bt_hi,
 deep_wired_lo, deep_wired_hi]
```

Values in seconds. Read `0x91`: the same fields from `resp[8]`.

### 4.7 Key matrix

Read (`Bit7`), 8 packets of 64 bytes:

```
[0x8A, profile, 0xFF, chunk, layer]
```

`chunk` = 0..7, `layer` = 0/1. The response contains 64 bytes of data directly, without a `0x8A` header; 512 bytes are concatenated. This was verified when reading the physical keyboard after the move to Harmony.

Each key takes 4 bytes. For a basic key: `[0, 0, hid, 0]`. For a vendor function: the 4 bytes are packed big-endian (for example `[3, 0, 0xEA, 0]` = `0x0300EA00`, which is `AudioVolumeDown`).

Simple write (`Bit7`):

```
[0x0A, profile, slot, 0, 0, save, layer, checksum, b0, b1, b2, b3]
```

- `slot` = layout index (0–127).
- `save` = 1.
- `b0..b3` = 4-byte configuration.

Example: remap Esc (slot 0) to A: `[0x0A, 0, 0, 0, 0, 1, 0, checksum, 0, 0, 4, 0]`.

Full matrix write (`Bit7`), in 56-byte chunks:

```
[0x0A, profile, 0xFF, chunk, len, last, layer, checksum, data...]
```

### 4.8 Screen image (128×128, RGB565)

The screen is 128×128 and the model uses `mode: "16"` (RGB565).

1. **Start** (`Bit7`):

```
[0xA5, frame, numFrames, delay,
 len_lo, len_mid, len_hi,
 0,
 left_lo, top_lo, right_lo, bottom_lo,
 left_hi, top_hi, right_hi, bottom_hi,
 len_lo, len_hi, len_3, len_4,
 progress]
```

The driver only uses the first 19 bytes. `right`/`bottom` are the *exclusive* rectangle of the area with non-black pixels. The response must have `resp[0] == 0xA5` and `resp[1] == 1`; it is retried up to 10 times with 100 ms.

**Over the 2.4G receiver the acknowledgement is different** (measured on hardware, 2026-12-15). The keyboard's `A5 01` is never handed over: right after the header the receiver reports `canRead` once and the `0xFC` fetch returns an **echo of the header that was just sent** — for a full-frame 128×128 header, `A5 00 01 00 00 80 00 D9` (byte 1 is the frame index we sent, not a ready flag). Requiring `resp[1] == 1` there made every wireless upload fail, while the cable worked.

Two rules follow, both implemented in `Keyboard._screen_start`:

- **Send the header once.** `0xA5` is acted on immediately: it clears the screen and waits for pixels. Re-sending it on each retry (the old behaviour) restarts the transfer and wipes the display again, so a failed wireless upload left a blank screen.
- **On the receiver, accept the echo** (`resp[0] == 0xA5`) as the go-ahead, repeat `0xFE 0x40` before the `0xFC` fetch (without it the receiver answers with its own status frame), and keep the strict `A5 01` check on the cable. Budget: 2.5 s (`SCREEN_READY_SECONDS`).

Verified: a 128×128 still uploads correctly over the dongle through `POST /api/screen/image` (32 768 bytes, ~30 s because every `0x25` chunk still carries the full handshake).

**Do not try to speed the chunks up by dropping that handshake.** On 2026-12-15 the chunks were streamed like the sync frames (`0xFE 0x40` + raw report, ~0.4 ms each, 30 s → 1.5 s for a still). The receiver dropped reports: the still looked correct, but a GIF came out with dead/overlaid frames — one lost report loses a whole frame. Gating each chunk on `canSend` (5 ms poll, 4 tries) did not fix it either. The handshake stays; the UI warns before a wireless upload and suggests the cable (`GET /api/connection` returns `link`: `wired` / `wireless`).

2. **Data** (`Bit7`), in 56-byte chunks:

```
[0x25, frame, numFrames, delay, chunk_lo, chunk_hi, chunk_len, checksum, data(56)]
```

2 ms is expected between chunks. For a full image that is 586 chunks (32 768 bytes). In practice it takes ~2–3 s.

3. The pixel order is **column by column** (`for x: for y:`), and each pixel is 2 big-endian bytes in RGB565:

```
v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
byte0 = v >> 8
byte1 = v & 0xFF
```

The black area outside is skipped; black areas inside the rectangle are sent as black.

#### GIF animations

The same mechanism accepts several frames:

1. A single `0xA5` with `frame = 0`, `frameNum = N`, `frameDelay = delay` and the length of **one** frame (`width × height × 2`). The rectangle is the one common to all frames (union of the non-black pixels).
2. Then, `N` sets of `0x25` packets, one per frame. Each packet carries `frame = index`, `frameNum = N` and the same `delay`.
3. The screen plays the frames in a loop. A still GIF is the `N = 1` case.

`delay` is in milliseconds in the official driver (its default value is `50`; when exporting a GIF it uses `frameDelay / 10` centiseconds). Harmony uses the average of the GIF durations, clamped to 20–255 ms. The official driver computes the maximum number of frames from the screen memory (≈193 for 128×128); Harmony limits it to 60 frames and 2 MB so the upload does not block the HID for too long. If a GIF is over 1.5 MB, the UI allows uploading it in full or compressing it to 1.5 MB; if it is over 60 frames, it allows compressing the animation (dropping intermediate frames, sampling 60 and adjusting the `delay`) or using only the first 60.

### 4.9 Native system info (0x22)

The official driver updates a system page every ~3 s with `0x22` (Bit7). The packet uses bytes 8..21:

```
[0x22, 0,0,0,0,0,0,0,
 disk_free_lo, disk_free_hi,
 disk_total_lo, disk_total_hi,
 mem_used_lo, mem_used_hi,
 mem_total_lo, mem_total_hi,
 cpu_usage, cpu_temp,
 net_up_lo, net_up_hi,
 net_down_lo, net_down_hi]
```

The disk/memory/network values are rounded to GB; CPU in percent and temperature in degrees. It is a **native** firmware page: it does not allow text or arbitrary values and does not require rewriting images. The laptop battery and the OpenCode limits are not part of this command; Harmony's indicator card was removed and that dashboard is no longer sent.

The screen also has a playback mode (`0x2F`) with a configurable duration and up to five still images + GIF. The wheel has two firmware modes: **screen control** (default; it changes page when pressed) and **volume** (turning lowers/raises, pressing mutes). **Fn + press the wheel** toggles between them. Harmony does not change that mode over HID: it is a keyboard shortcut.

### 4.10 Clock

`Bit7`, 16 bytes:

```
[0x28, 0,0,0,0,0,0,0, year_hi, year_lo, month, day, hour, min, sec, 0]
```

It is sent without reading a response (the driver does `sendMsg` directly).

### 4.11 Screen playback

`Bit7`: `[0x2F, auto, seconds]`, no read.

- `auto = 0`: keeps the current page. The wheel changes page when pressed.
- `auto = 1`: rotates the pages automatically every `seconds`.

The official driver calls this command `setScreenMenu`, but its real effect is the playback mode. Harmony uses `Keyboard.set_screen_playback(auto_cycle, seconds)` and, after uploading an image/GIF, sends `auto=0` so the animation does not go back on its own to a previous page.

### 4.12 Per-key colors

Read: six requests `[0x8C, 0, 0xFF, chunk]`, `chunk` from 0 to 5. Each response contains 64 RGB bytes without a header; 384 bytes are concatenated. This read was verified against the physical X820 Ultra. The color index corresponds to the position in `default_matrix.json`, with three RGB bytes per position.

Write: the official driver sends seven packets `[0x0C, 0, 0xFF, chunk, length, last, 0, checksum, data...]`: six of 56 bytes and the last of 42, 378 bytes in total. The editor keeps the unmodified bytes, compares the original read with the current one and validates the read after the write before enabling `LightUserPicture`. A change to Esc and its read-back were verified on hardware, including persistence across an effect change; the map and the initial effect were restored and verified. After disconnecting and reconnecting the USB cable, the 384 bytes and the light mode were preserved. This does not prove persistence after a full power-off, since the keyboard may still be powered by battery. The other six bytes read are not written.

### 4.13 Dynamic effects: Music flow (`0x0D`) and Screen color (`0x0E`)

The sync slots **Music flow** (`LightMusicFollow2`/`LightMusicFollow3`) and **Screen color**
(`LightScreenColor`) are animated by streaming 64-byte feature reports to the keyboard. This was
decoded from a loopback capture of the whole official stack (the `qmk.top` page, `iot_manager` and
its worker services); the earlier "21×6 RGB frame on `0x0F`" model was wrong for this firmware.

Harmony produces both streams itself (`butler/dynamics.py` + `butler/capture.py`). The official
services were only used to *decode* the protocol; they are no longer part of the app.

#### Background recovery (host-side, no packet changes)

- Workers keep the selected stream on capture/HID errors and retry with exponential backoff
  (1–15 s). A missing device no longer ends the stream permanently. A scheduling gap over 5 s
  (such as PC sleep) triggers capture reopening and HID reconnection, using the existing
  receiver handshake, even when the old handle has not yet reported an error.
- The startup supervisor retries keyboard discovery/adoption every 5 s, including with
  `--no-browser`; capture startup failures retain the 30 s adoption cooldown. Once a static
  selection is read or a stream is healthy, it performs no periodic HID status queries.
- WASAPI packet/buffer errors are surfaced as `CaptureError`, not ignored indefinitely.
  The audio thread compares the default render endpoint ID every 2 s and requests capture
  reopening when it changes. During real silence an empty read shifts zeros into the FFT
  window instead of reusing the last audible samples forever.
- Recovery only reopens host resources, reads the saved selection when adopting, and resumes
  `0x0D`/`0x0E` frames. It never re-sends `0x07`/`0x08`, resets the keyboard, changes colours,
  or alters the keyboard's sleep timers. Selecting a static effect stops/cancels recovery.
- `/api/effects` adds `recovering`; a retrying worker retains `mode`, reports the current
  `error` and 0 fps, and clears the error after the next successful write. A successful HID
  write is not an acknowledgement of wireless delivery. Overview shows **reconnecting
  automatically** during recovery.

Covered by mocked tests with native HID access blocked. Actual hardware resume, keyboard
idle/wake and audio-output switching still need user-authorized verification.

#### Music flow — `0x0D`

The payload is **42 audio band levels**, each quantised to `0..6` (a 7-step scale), rewritten about
30 times a second. There are two on-the-wire layouts, and the official stack switches between them
depending on the transport:

Over the **cable** (`0x0D` is a Bit7 command, so the checksum sits at wire byte 8):

```
00 0D 00 00 00 00 00 00 F2 L0 L1 .. L41 00 .. 00
                              \_ 42 levels, one per byte _/
```

Behind the **2.4G dongle** the same 42 levels are packed two per byte (4 bits each) and the report
is sent **raw** (no checksum), exactly like the `0xFE` control reports:

```
00 0D B0 B1 .. B20 00 .. 00          Bk = L(2k) << 4 | L(2k+1)
```

Captured examples (verbatim):

```
# cable, t=0.010 s   (levels 0..6 + checksum F2)
00 0d 00 00 00 00 00 00 f2 01 06 06 06 06 06 06 06 06 06 06 03 01 02 03 05 06 06
06 06 04 04 01 01 00 00 01 02 03 02 02 00 00 00 00 00 00 00 00 00 03 05 00 00 00
00 00 00 00 00 00 00 00 00 00

# 2.4G dongle, t=200.018 s   (21 packed bytes; 0x43 = levels 4 and 3)
00 0d 43 65 66 66 46 55 43 66 56 55 45 11 33 32 12 13 01 00 00 20 65 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00
```

Evidence: over the cable the only payload values that ever occur are `00..06` plus the checksum
`F2` at byte 8, byte 8 is `F2` in 3942/3942 captured frames, and the highest non-zero index is 50
(so the live data is bytes 9..50 = 42 levels). Over the dongle the values are `00..66` dominated by
nibble pairs (`0x66`, `0x44`, `0x55`, `0x33`, `0x43`), and the highest non-zero index is 22 in the
busy frames (21 data bytes = 42 nibbles); frames captured during silence peak at index 1.

The 42 levels come from a spectrum analysis of the default audio output: the official
`rhythm_analysis.RhythmAnalysisService/StreamData` streams 42 little-endian `float32` values per
message at ~100 Hz, which the writer downsamples to ~30 Hz and quantises onto the 0..6 scale.
Harmony computes the same 42 log-spaced bands from a WASAPI loopback capture of the default render
endpoint (`butler/capture.py::AudioLoopback` + `Spectrum`), normalised against a slowly decaying peak.

#### Screen color — `0x0E`

One RGB triple, rewritten about 12 times a second (the value changes ~3×/s):

```
00 0E R G B 00 .. 00
```

The triple is **the integer mean of a 16×9 downsample of the screen** — the same image the official
`screen.ScreenService/StreamScreenThumbnails` sends (576 bytes = 144 RGBA pixels, `alpha` always
`255`, at ~24 fps). Comparing each captured `0x0E` frame with the mean of the thumbnail that preceded
it gives distance 0 for 25 of the 27 value changes, e.g. `0x0E = 95 1C 20` ↔ thumbnail mean
`(149, 28, 32)`. Only the dongle layout was captured; the cable layout mirrors the `0x0D` one and
places the triple after the checksum.

The order on the wire is **R, G, B**. That matters on the capture side: `GetDIBits` with a 32-bit
`BI_RGB` bitmap returns **BGRA**, so a host that reads the first three bytes in order sends
`B G R` and the keyboard shows red for blue. `butler/capture.py::_mean_rgb` takes the third byte as
red for that reason (verified on hardware after the first build showed swapped colours).

#### 2.4G channel pokes

Over the dongle **every streamed frame is preceded by a channel poke** (an all-zero `0xFE xx`
report, sent immediately before and with no `0xF7` poll, which keeps the ~30 Hz cadence):

| poke | precedes |
| --- | --- |
| `0xFE 0x40` | keyboard-report channel (the general handshake, §5) |
| `0xFE 0x16` | `0x0D` (Music flow) |
| `0xFE 0x08` | `0x0E` (Screen color) |

The pokes appear only after the writer re-detects the device: for the first 120 s of the capture the
same `0x0D` frames went out over the cable with no poke at all, then a re-detection (`0x8F` + `0x87`
reads) happened and every frame from t≈140 s onward was poked. Over the cable the reports go out bare.

#### `0x0F` is not the frame stream

On this firmware `0x0F` never appears as a write. It is only *read back* — 32-byte responses
`05 0F 01 …` and `05 0F 00 …` — at exactly the boundaries of the screen-colour phase, which looks
like an "a dynamic stream is active" flag. The `[0x0F, 1, chunk, 56, last, 0, 0, checksum, data…]`
21×6 RGB table belongs to older builds/other models.

#### Reference: the `iot_manager` gRPC-Web bridge (removed)

Harmony used to delegate the two effects to the official driver's local `iot_manager` service. That
code (`butler/iot_manager.py`, `butler/hid_service.py`) has been **removed**: the effects are now
captured and streamed natively. The bridge description is kept because it is how the `0x0D`/`0x0E`
layouts were decoded, and because it documents the official stack for future work.

**Endpoint and transport**

- Service: official driver's `iot_manager`, on `127.0.0.1:6015`.
- Method: `POST /iot_manager.IotManager/<Rpc>` with `Content-Type: application/grpc-web+proto` and framed gRPC-Web messages (1 flag byte + 4 big-endian length bytes + protobuf message).
- **`Origin: https://qmk.top` is mandatory**: the service rejects the request without that header.
- Harmony frames and parses the protobuf by hand (varint / length-delimited); it does not use `grpcio`.

**Session**

- `StartClientMonitoring` is a *server-streaming* call: the HTTP response stays open and delivers a `ClientInfo` with the `session_id` field (field 2). The session lives as long as the stream stays open; closing it makes the service release it. Harmony opens the stream when activating a dynamic effect and closes it when stopping it. If the service is running but does not grant a session (for example, with the official app or a `qmk.top` tab already connected), the error is reported.

**Device filter** (`AddDeviceFilter`)

- `field 1` = `session_id` (string).
- `field 2` = nested filter:
  - `field 1` = device type (`0` wired keyboard, `1` dongle; the dongle is detected by PID `0x5052`/`0x5006`),
  - `field 2` = VID (`0x3151`),
  - `field 3` = PID,
  - `field 4` = usage (`2`),
  - `field 5` = usage page (`0xFFFF`),
  - `field 6` = `2`.

**Features** (`ControlFeature`)

- `field 1` = `FeatureType`: `0` = `MUSIC_RHYTHM`, `1` = `SCREEN_LIGHT`.
- `field 2` = `1` start / `0` stop.
- `field 3` = `session_id`.

**Device light** (`ControlDeviceLight`)

- `field 1` = `devicePath` (HID path of the vendor *collection*).
- `field 2` = `DeviceLight`: `0` = `MUSIC`, `1` = `SCREEN`, `2` = `OTHER` (detaches the device).
- `field 4` = `session_id`.

**Call order (the one used by the `qmk.top` site)**

When activating a dynamic effect:

1. `StartClientMonitoring` → `session_id` (stream open).
2. `AddDeviceFilter` for each target device.
3. `ControlFeature(other, stop)` — stop the opposite feature.
4. (Write the matching effect to the keyboard over HID, `0x07`.)
5. `ControlFeature(wanted, start)` — start the requested feature.
6. `ControlDeviceLight(devicePath, MUSIC | SCREEN)`.

When stopping (e.g. on picking another effect or on closing):

1. `ControlFeature(MUSIC_RHYTHM, stop)`.
2. `ControlFeature(SCREEN_LIGHT, stop)`.
3. `ControlDeviceLight(devicePath, OTHER)` for each device.
4. Close the `StartClientMonitoring` stream (releases the session).

In Harmony the HID write of the effect and the start of the stream go together: picking **Screen
color** or **Music flow** writes the effect and starts the feature; picking any other effect stops
it. Before writing configuration over HID (brightness, speed, color, side light) Harmony pauses the
stream with `stop` and resumes it with `start` when done, so the frames do not interfere with the
write. The keyboard keeps the sync slot selected across a restart, so Harmony adopts it again from
the first status read (`light.mode` / `sideLight.mode` → `0x0D` or `0x0E` stream, Speed taken from
the read configuration) instead of waiting for the effect to be picked again. If neither engine is
available the firmware effect stays idle (`Screen color` shows a dim white frame; `Music flow`,
static bars) and the UI reports it in the **Dynamic effects** card.

Captured 6015 methods, for reference: `GetVersion` (reported `0.1.13` / build `4b10722` / `Web`),
`AddDeviceFilter`, `ControlFeature`, `ControlDeviceLight`, `ControlDeviceLoopCheckStatus`,
`GetItemFromDb`, `GetAllKeysFromDb`, `GetAllValuesFromDb`, `KillProcessOnPort`. The
`system_info_hid_rs` (`:3850`) and `keyboard_monitor_service` (`:3834`) workers were never contacted
in the capture; the rhythm (`:3839`) and screen (`:3840`) workers are `tonic/0.14.2` h2c gRPC
servers, not gRPC-Web.

- Support: the official driver checks `0x8F`, `byte[11] == 1`; on this keyboard it read `1`.
- The **Fn** key has a red charge indicator LED (solid red while charging, blinking on low battery, off at 100 %). It is not part of the RGB and is not controlled with `0x0D`, `0x0E` or `0x0C`.

## 5. Differences from the official driver

- The official driver uses WebHID; Harmony uses `HidD_*` with `ctypes`. The result is the same *feature report*.
- The official driver does `vendorSleep(100)` after most writes; Harmony uses 120 ms.
- The official driver can open the device in exclusive mode via HidSharp for some models; for the X820 Ultra over WebHID it is not exclusive. Even so, closing the official app is recommended.
- The official driver supports 2.4G with an extra layer on top of the dongle. Harmony **does** implement that layer now (see just below). Captured on the wire from qmk.top (IOT mode): before every keyboard report it readies the channel with `0xFE 0x40` and polls `0xF7`, then sends the report.

#### 2.4G dongle layer (`0xFE 0x40` + `0xF7`)

On the vendor *collection* of the receiver (`0x5052`/`0x5006`) the keyboard is a separate channel. Before every keyboard report this *handshake* is sent (raw reports, without the YC checksum):

- `0xFE 0x40`: readies/selects the keyboard channel behind the dongle.
- `0xF7`: status query; the response is `[canRead, battery, …, canSend, …]` (the first byte is `canRead`, byte 1 is the keyboard battery %). `canSend == 1` is expected before sending and `canRead == 1` before reading (up to 5 attempts).
- `0xF6 0x0A`: **read-side arm**, sent once after opening. Without it `canRead` never becomes 1 and no keyboard reply is ever queued.
- `0xFC`: **fetch** the queued keyboard report. Decoded from the official stack: read = command → poll `0xF7` → when `canRead == 1`, send `0xFC`, then `HidD_GetFeature` returns the reply. Without `0xFC` the receiver keeps returning its own status frame.

**Battery in Harmony:** `Keyboard.get_battery()` queries raw `0xF7` under the HID lock
(probing/arming once if necessary), without fetching a queued report or changing configuration.
It requires at least six payload bytes and boolean `canRead` / `canSend` fields at offsets
0 / 5, then accepts byte 1 in `1..100`. Zero is conservatively treated as unavailable,
since it may mean the receiver has no update; a genuine 0% cannot be distinguished.
`GET /api/status` includes `battery` as an integer percentage or `null` (including cable,
unsupported receiver or invalid reply). I/O errors leave it `null` and add a `battery: …`
entry to `errors`. Overview displays it on existing status refreshes; there is no new
polling loop or endpoint. No wired battery query or charging flag is known.
The offset is documented from the existing receiver analysis; this UI integration and
reply filtering have mocked coverage, not new hardware validation.

Bulk reads (`0x8A` matrix, `0x8B` macros, `0x8C` colour map) are **not** served over the receiver: the official stack never requests them there, and the dongle answers with the status frame. `0x80` (RF version) is also unanswered; `0xAD` (OLED/flash) is answered.

The streamed sync frames use their own channel and skip the `0xF7` poll: `0xFE 0x16` before every
`0x0D` and `0xFE 0x08` before every `0x0E` (§4.13). Harmony sends those two directly, without the
readiness handshake, which keeps the ~30 Hz cadence affordable.

Without this *handshake* the reports reach the dongle but not the keyboard: writes appeared to work (they are not verified) while `0x87`/`0x88` reads failed only over 2.4G. The vendor *collection* is interface `MI_02`, the same as in the official driver.

#### Per-key colour map order

The 384-byte colour map is **one matrix column (6 slots) ahead for the top row**: colour slot 18
lights the key reported at slot 12 (F2) and slot 78 lights F12, while the rest of the board maps 1:1.
Measured on hardware by painting single slots. Harmony translates layout slots to colour positions in
`butler/server.py` (`_colour_slot` / `_colour_map`) for both the read and the write, and verifies the
read-back in layout order. Esc and the knob were not measured.

The official page is also the reference for **timing**: it wrote the LED mode, waited ~3 s and then attached its own feature. That delay belonged to `iot_manager`; Harmony streams the frames itself and starts after a short 250 ms settle.

#### Official HID service (`hid.HidService`, `common_hid_rs` on `:3838`)

qmk.top in IOT mode does not use WebHID; it sends feature reports through this local service, which owns the device and its dongle framing. Extracted from the bundle:

- `StartDeviceMonitoring` (server stream) with `StartDeviceMonitoringRequest { filters: DeviceFilter[] }`; `DeviceFilter { vendor_id, product_id, usage_page, usage, interface_number }`. The first message is `ClientInfo { client_id, session_id }`, then `DeviceEventList { events: DeviceEvent[] }` with `DeviceEvent { event_type (UNKNOWN/CONNECT/DISCONNECT/LOCKED/UNLOCKED), device: HidDevice }` and `HidDevice { path, vendor_id, product_id, product_string, manufacturer_string, interface_number, usage_page, usage, release_number, report_infos }`.
- `SendFeatureReport` / `GetFeatureReport`: `FeatureReportRequest { path, data, exclusive, session_id }`; the get reply is `FeatureReportResponse { data }`. `data` is `report id 0` followed by the 64-byte report.
- Also `GetVersion`, `LockDevice`, `UnlockDevice`, `KillProcessOnPort`, `Shutdown`.

The monitoring session must stay open. Harmony does not use this service any more: the client was removed together with the IOT connection route.

## 6. Unknowns

- Exact macro format (`0x0B`) and its 5 chunks of 56 bytes.
- Persistence of the color map after a full keyboard power-off.
- Full GIF animations (`0x12`) and their frame/memory limits.
- Firmware update commands (`0xAC` and the boot flow).
- Bluetooth behavior (the 2.4G dongle already works through the vendor *collection*).
- Meaning of some bytes of `0x09` (RTStab, WASD swap, FN index) beyond what the driver shows.
- Exact relationship between the "Music Follow" mode of the official interface and the firmware's `Music flow`: the official driver treats them as *dynamic*; the option nibble picks the pattern (Upright/Separate/Intersect). The 42-band encoding itself is decoded (§4.13).
- The **float → level (0..6) curve** used by the official stack: the band levels are captured, but the exact quantiser is not fitted yet. Harmony uses a normalised log-band spectrum with an attack/release envelope plus the **Music level** gain control.
- Whether the colour-map row offset also applies to Esc and the knob: the rest of the board and the top row (F1–F12, Delete) were measured on hardware.
- The **cable** layout of `0x0E` is inferred from the `0x0D` one; only the 2.4G layout could be captured.
- Whether `0x0F` is a real "dynamic stream active" flag or something else; only `05 0F 01`/`05 0F 00` read-backs were seen.

Any change in the firmware can alter these commands. If something stops working, the first thing is to test the official driver and compare the version.

## 7. Verification performed

- Read of `0x8F`, `0x84`, `0x83`, `0x86`, `0x87`, `0x88`, `0x89`, `0x91`, `0xAD`.
- Write of the main light with a brightness change and restoration.
- Read and write of the matrix (Esc → A → Esc).
- Upload of a full 128×128 image.
- Clock sync and change of the page playback mode (`0x2F`).
- Change of report rate 4000 → 1000 → 4000.
- Change of profile 0 → 1 → 0.
- `0x0D` / `0x0E` frame layouts decoded from a loopback capture of the official stack (§4.13); the two effects are now streamed by Harmony itself. Hardware confirmation of the native stream is still pending.
- Check in the official driver bundle: no effect declares `maxValue: 5`; they are all clamped to 4 (hence the UI brightness limit).

Everything was done on the physical keyboard connected over USB, with the official app open (no conflicts were observed in the tests, but closing it is recommended).
