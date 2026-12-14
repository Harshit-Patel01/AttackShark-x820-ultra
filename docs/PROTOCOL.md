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
| `0x0F` | 21×6 sync frame | Bit7 | Verified; produced by `iot_manager` (§4.13) |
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

For the music modes, the lower nibble `0` means Dazzle active and `4` means disabled; it also applies to the side light. These modes are firmware effects, but they **need a `0x0F` stream** to animate (see section 4.13).

The user confirmed that "Music Follow" works with the official driver. The driver's sync path generates a 21×6-pixel RGB matrix (`sendSyncColor`, `0x0F`); in Harmony those frames are produced by the local `iot_manager` service (section 4.13). The USB compatibility indicator (`0x8F`, byte 11) was read as `1` on this device.

### 4.5 Side light

Write (`Bit8`):

```
[0x08, mode, speed, brightness, option<<4 | extra, r, g, b]
```

Modes: `0=Off`, `1=AlwaysOn`, `2=Breath`, `3=Neon`, `4=Wave`, `5=Snake`, `6=MusicFollow2`.

`Neon` forces `extra=8`; `MusicFollow2` uses `option<<4 | (dazzle ? 0 : 4)`.

Read `0x88`: same format as the write (the speed is not inverted).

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

### 4.13 Dynamic effects: gRPC-Web bridge with `iot_manager` (0x0F)

The sync slots **Screen color** (`LightScreenColor`) and **Music flow** (`LightMusicFollow2`) are animated with the `0x0F` path (21×6 RGB frames), but **the frames are no longer produced by Harmony**: they are produced by the official driver's local `iot_manager` service (the one that captures the screen or the system audio). `butler/iot_manager.py` talks to that service over gRPC-Web using only the standard library; Harmony captures neither pixels nor audio.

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

In Harmony the HID write of the effect and the start of the stream go together: picking **Screen color** or **Music flow** writes the effect and starts the feature; picking any other effect stops it. Before writing configuration over HID (brightness, speed, color, side light) Harmony pauses the stream with `stop` and resumes it with `start` when done, so the frames do not interfere with the write. If `iot_manager` is unavailable or does not grant a session, the firmware effect stays idle (`Screen color` shows a dim white frame; `Music flow`, static bars) and the UI reports it in the **Dynamic effects** card.

The frames are still 21 columns × 6 rows × 3 RGB bytes = 378 bytes, in 7 `0x0F` packets of up to 56 bytes (the same format as the `0x0F` table: `[0x0F, 1, chunk, 56, last, 0, 0, checksum, data...]`), but now they are emitted by `iot_manager`, not Harmony.

- Support: the official driver checks `0x8F`, `byte[11] == 1`; on this keyboard it read `1`.
- The **Fn** key has a red charge indicator LED (solid red while charging, blinking on low battery, off at 100 %). It is not part of the RGB and is not controlled with `0x0F` or `0x0C`.

## 5. Differences from the official driver

- The official driver uses WebHID; Harmony uses `HidD_*` with `ctypes`. The result is the same *feature report*.
- The official driver does `vendorSleep(100)` after most writes; Harmony uses 120 ms.
- The official driver can open the device in exclusive mode via HidSharp for some models; for the X820 Ultra over WebHID it is not exclusive. Even so, closing the official app is recommended.
- The official driver supports 2.4G with an extra layer on top of the dongle. Harmony **does** implement that layer now (see just below): the official driver does not send reports to the dongle directly; instead, for every command in `CONNECT === "24g"` it selects the keyboard channel, waits for the dongle to be ready and, before reading, warns it so it releases the response.

#### 2.4G dongle layer (`0xF6`/`0xF7`/`0xFC`)

On the vendor *collection* of the receiver (`0x5052`/`0x5006`) the keyboard is a separate channel. Before every keyboard report this *handshake* is sent (raw reports, without the YC checksum):

- `0xF6` + channel: selects the device behind the dongle (`10` = keyboard, `5` = mouse).
- `0xF7`: status query; the response is `[canRead, keyboardBattery, mouseBattery, keyboardOnline, mouseOnline, canSend, …]`. `canSend == 1` is expected before sending and `canRead == 1` before reading (up to 5 attempts).
- `0xFC`: warning before a read; the dongle then delivers the keyboard response it had in the buffer.

Without this *handshake* the reports reach the dongle but not the keyboard: writes appeared to work (they are not verified) while `0x87`/`0x88` reads failed only over 2.4G. Harmony detects the dongle by PID and, if the `0xF7` does not respond, falls back to the direct path (dongles without this protocol). The vendor *collection* is interface `MI_02`, the same as in the official driver.

## 6. Unknowns

- Exact macro format (`0x0B`) and its 5 chunks of 56 bytes.
- Persistence of the color map after a full keyboard power-off.
- Full GIF animations (`0x12`) and their frame/memory limits.
- Firmware update commands (`0xAC` and the boot flow).
- Bluetooth behavior (the 2.4G dongle already works through the vendor *collection*).
- Meaning of some bytes of `0x09` (RTStab, WASD swap, FN index) beyond what the driver shows.
- Exact relationship between the "Music Follow" mode of the official interface and the firmware's `Music flow`: the official driver treats them as *dynamic* and activates `iot_manager` (`MUSIC_RHYTHM`/`SCREEN_LIGHT`), which is the path Harmony uses; the option nibble picks the pattern (Upright/Separate/Intersect).

Any change in the firmware can alter these commands. If something stops working, the first thing is to test the official driver and compare the version.

## 7. Verification performed

- Read of `0x8F`, `0x84`, `0x83`, `0x86`, `0x87`, `0x88`, `0x89`, `0x91`, `0xAD`.
- Write of the main light with a brightness change and restoration.
- Read and write of the matrix (Esc → A → Esc).
- Upload of a full 128×128 image.
- Clock sync and change of the page playback mode (`0x2F`).
- Change of report rate 4000 → 1000 → 4000.
- Change of profile 0 → 1 → 0.
- `0x0F` 21×6 path verified on hardware (the keyboard reacts to the frames); in Harmony it is produced by the `iot_manager` service, not by the app.
- Check in the official driver bundle: no effect declares `maxValue: 5`; they are all clamped to 4 (hence the UI brightness limit).

Everything was done on the physical keyboard connected over USB, with the official app open (no conflicts were observed in the tests, but closing it is recommended).
