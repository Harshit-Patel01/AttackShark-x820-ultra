# HANDOFF — Harmony · configurator for the Attack Shark X820 Ultra

> **Current name: Harmony.** The Python package is still called `butler` to keep compatibility. The current launchers are `Harmony.bat` and `Harmony (sin consola).vbs`; the old ones remain as compatible shortcuts.

> **Lighting:** the local preview is approximate and covers **all** the firmware effects over the keyboard geometry, plus a segmented strip for the side light. They do not write to the keyboard on their own: every change to effect, color, brightness, speed or variant is sent instantly; a notice appears only if the write fails. Brightness goes from 0 to 4 (the firmware has no 5; the official driver clamps to 4 as well).
>
> **Dynamic effects:** Harmony only writes firmware effects; the frames of `Screen color` and `Music flow` are produced by the local `iot_manager` service of the official driver. On picking one, the UI writes the effect over HID and starts the matching feature in `iot_manager`; any other effect stops it. `Music flow` reacts to the PC audio and the **Variant** buttons choose Upright, Separate or Intersect (Intersect by default). Without the service, `Screen color` stays on a dim white frame and `Music flow` on static bars; the **Dynamic effects** card shows "Not connected" and the error.
>
> **`iot_manager`:** `butler/iot_manager.py` is a stdlib-only gRPC-Web client for the local service of the official driver (`127.0.0.1:6015`, header `Origin: https://qmk.top`). Flow: `StartClientMonitoring` (open stream) → `session_id`, `AddDeviceFilter`, `ControlFeature(MUSIC_RHYTHM=0 | SCREEN_LIGHT=1, start)` and `ControlDeviceLight(devicePath, MUSIC=0 | SCREEN=1 | OTHER=2)`. The HTTP stream must stay open for as long as the session lives. Before writing configuration over HID (brightness, speed, color, side light) Harmony pauses the stream and resumes it when done. Full detail in `docs/PROTOCOL.md` §4.13.

> **Per-key color:** the editor reads 384 bytes with `0x8C`, and only modifies visible positions; it compares the original read before writing. The official driver writes 378 bytes with `0x0C` in seven blocks (six of 56 and one of 42), not 384. Hardware verification covered the write of Esc, the read-back, the activation of `LightUserPicture` and the persistence of the map when changing effect; the full map and the previous effect were restored. After disconnecting and reconnecting USB, the 384 bytes and the lighting mode were preserved identically. A full power-off was not checked, since the device may run on battery. Close the official driver before applying.

> **Move:** the project was consolidated into this repository. The Python package keeps the name `butler` for compatibility. The current server on `127.0.0.1:8737` runs the packaged version `dist\Harmony\Harmony.exe`; to develop, close the exe and use `python run.py`.

> **Reliability update:** the matrix loads when Keys is opened, duplicate state queries were removed and the state gets the ID and USB version with a single response. The manager retries reads on HID errors, but does not repeat failed writes; these may have been applied partially. The matrix returns data without a command header; its length is checked. Tests with mocks: `python -m unittest discover -s tests -v`.

> **Interface:** the assignment panel can search functions by name or category and shows the number of results. Key reads and the main operations have loading states; stale profile/layer responses are discarded. The lighting preview includes a local speed adjustment (0.25×–4×, saved in `localStorage`) to calibrate it against the keyboard; it does not change what is sent. The value calibrated for the X820 Ultra is 2.60× and it stayed as the default.

> **Wheel:** in Keys a single wheel is drawn and its panel allows selecting left turn, press and right turn separately; each function keeps its own matrix index.

> **Interface:** `web/style.css` is the only stylesheet: cream paper `#fefceb`, ink `#1d1d1b`, green `#44ca8b` for active states, yellow `#fbeb4e` for macros and highlights, orange `#fe5a2d` for hover and red `#e94325` reserved for errors and destructive actions. `0px` corners, 1 px borders, dot grids, monospaced type for labels and a text animation that rolls letter by letter when the cursor passes over the navigation and the quick actions. The keyboard, screen and music stages stay in dark ink so the lighting reads like a photograph on paper. In Keys, presses while the window is focused are highlighted locally without being recorded or sent; text fields and combinations with modifiers are skipped and reduced motion is respected. The app font is the system font to keep it working without a network.

> **Language and themes:** the interface is English-only and has a single cream-and-ink palette; there is no language or theme picker. Dropdowns keep native controls and use custom lists when the browser supports `base-select`; in other browsers the look of the list depends on the system.

> **Music diagnostics (historical):** on the keyboard `LightMusicFollow2` was read with brightness 4 and mode byte `0x04`; it did not react to music. At that time Harmony only selected the mode and did not capture audio; the later implementation is described further down. The official driver has a `rhythm_service.exe` that exposes spectrum data for a visualization. The Dazzle read for the music modes was fixed (`0` active, `4` disabled) and tests were added.

> **Later music research:** the user confirmed that "Music Follow" does react with the official driver. This driver uses `rhythm_service.exe` for spectrum data and a lighting-sync path that produces a 21×6 RGB image and sends it with `sendSyncColor` (`0x0F`, chunks of up to 56 bytes). The real `0x8F` read of this X820 Ultra returns `byte[11] == 1`, which the driver interprets as support for USB sync. It is still not verified whether the "Music Follow" option that was tested uses exactly that path and which lighting mode it requires; at that time Harmony did not capture audio yet. The later implementation is described further down. Avoid writing test commands while the official driver is active.

> **Music (historical, removed):** `butler/audio.py` captured the Windows default output with WASAPI loopback, computed a 1024-sample FFT and sent 21×6 RGB frames with `0x0F` (7 packets of 56 bytes). Hardware verification showed that the keyboard reacts to the frames. It was removed at the user's decision: the app no longer captures audio or keeps streaming threads. The reactive "Water drop" wave (`butler/ripple.py`) met the same fate; it used `GetAsyncKeyState` and the same `0x0F`.

> **Animated GIF:** the screen accepts several frames. The browser decodes the GIF with `ImageDecoder`, composes each frame at 128×128, computes the common rectangle and sends a single `0xA5` with `frameNum = N` followed by `N` sets of `0x25` with `currentFrame`, `frameNum` and `delay` (ms). Harmony limit: 60 frames and 2 MB; the upload can take several seconds per frame. Above 1.5 MB, the UI allows uploading it in full (slower) or compressing it to 1.5 MB. Above 60 frames, it allows compressing the animation (dropping intermediate frames and adjusting the duration) or using only the first 60. **Verified on hardware: the 3-frame GIF animates on the screen.** Decoding and the strategies were tested in the browser with 3-, 90- and 60-frame GIFs.

> **Screen playback (`0x2F`):** the command the driver calls `setScreenMenu` **is not a menu**: it selects between keeping the page (`0`) and rotating pages automatically every N seconds (`1`). That automatic mode was the reason a GIF jumped back on its own to the last still image after a few seconds. Harmony now calls `set_screen_playback(False, 1)` after every upload (option "Keep this page after upload", enabled by default) and offers the playback mode on the Screen tab.

> **Removed indicators:** the battery/OpenCode Go card was removed from the UI and `/api/widgets` was removed from the server. An image already stored on the screen may still exist until another is uploaded; the playback mode `0x2F` explained why it reappeared on its own.

> **Packaging:** `dist\Harmony\Harmony.exe` is an **onedir build without a console** with PyInstaller and the build-environment Python, icon `web\logo.ico`, `web/` and `data/` included. It takes ~22 MB in total. It was tested from another working directory: it serves the UI, `/api/status` and the remaining routes. The script `tools\build_exe.ps1` creates a local `.venv-build` venv, installs `requirements-dev.txt` and rebuilds without installing anything globally. Do not move only the `.exe`: `_internal` must stay next to it. **Do not run `build\Harmony\Harmony.exe`**: it is PyInstaller's intermediate stub and fails with "Failed to load Python DLL"; the script deletes it after building. Always use `dist\Harmony\Harmony.exe`.

> **Language and themes:** the UI is English-only and uses a single cream-and-ink palette defined in `web/style.css`. There is no `i18n` or theme picker; local preferences (light presets, screen playback, reactive wave and macro names) are stored in `localStorage` with the prefix `harmony.`.

**Date:** 2026-11-17  
**Status:** v1.2.1 functional, tested against the physical keyboard.  
**For:** the next agent or collaborator who continues the project.

---

## 0. TL;DR

- Project in this repository; the Python package keeps the name `butler`.
- Local app: Python backend + static web interface. **It does not use Electron.**
- The HID protocol was reverse-engineered from the official **Attack Shark Driver v4 3.2.20** and verified against the keyboard over USB.
- Working: status, main/side lights, 128×128 screen (still image and animated GIF), clock, page playback mode, key remapping, profiles, report rate, debounce, sleep, per-key color and macros.
- Not implemented: 2.4G/Bluetooth, firmware update and any streaming from the PC.
- Current server: `http://127.0.0.1:8737/` (packaged `Harmony.exe` process; the PID changes on restart). To develop, close the exe and start `python run.py`.
- Packaged version: `dist\Harmony\Harmony.exe` (onedir, no console, ~22 MB).
- If the server does not respond, restart with the command in section 4.

---

## 1. What this project is

Harmony is a lightweight alternative to the official driver for the **Attack Shark X820 Ultra** keyboard (commercially **AK820 Ultra**). The official app is Electron, starts several services and has a heavy UI. Harmony offers only what is needed, in a local window, with no cloud and no telemetry.

The user wants a **more optimized** app to configure the keyboard. They did not explicitly ask to replace every driver feature, but they did want a faster, clearer experience.

---

## 2. Hardware and environment

- Keyboard connected over **USB** or through the **2.4G dongle**.
- USB descriptor: `X820UItra`.
- VID: `0x3151`. PIDs: `0x5056` (wired, current firmware), `0x5002` (wired, older firmware), `0x5052`/`0x5006` (2.4G receiver). Harmony opens the vendor *collection* (usage page `0xFFFF`, usage `2`) both over cable and through the dongle.
- Device ID reported by the firmware: `3461` (`0x0D85`).
- Screen: **128×128**, RGB565 mode (`mode: "16"`).
- Chip/protocol: **YC3123** family.
- Windows 10/11, Python **3.10+**; on this machine it was tested with Python **3.15.2** (`python` and `pythonw` are on the `PATH`).
- Official driver installed at:
  `C:\Users\<user>\AppData\Local\Programs\Attack Shark Driver v4\`
- Official app (processes that may be open): `Attack Shark Driver v4.exe`, `iot_manager_rs.exe`, `rhythm_service.exe`, `screen_capture_service.exe`, `keyboard_monitor_service.exe`.

### Current keyboard state

Checked with `http://127.0.0.1:8737/api/status`:

```json
{
  "connected": true,
  "product": "X820 Ultra",
  "vid": "3151",
  "pid": "5056",
  "profile": 0,
  "reportRate": 4000,
  "debounce": 1
}
```

---

## 3. Architecture

```
Browser / Edge window --app
        │  HTTP JSON (127.0.0.1:8737)
        ▼
butler/server.py  ──►  DeviceManager (lock + reconnect)
        │        │
        │        └──►  butler/iot_manager.py  ──►  gRPC-Web 127.0.0.1:6015  ──►  iot_manager (official driver)
        ▼
butler/core.py  ──►  Keyboard (YC3123 protocol)
        │
        ▼
butler/hidwin.py  ──►  HidD_SetFeature / HidD_GetFeature (ctypes)
        │
        ▼
64-byte feature report (report ID 0)  ──►  keyboard
```

There are no external dependencies. All HID access uses `ctypes` against `hid.dll` and `setupapi.dll`.

### Main files

| File | Role |
| --- | --- |
| `butler/hidwin.py` | HID enumeration, device path opening, `get_feature`/`set_feature`. |
| `butler/core.py` | Protocol: commands, checksum, lights, screen, matrix, settings. |
| `butler/server.py` | HTTP server, JSON API, static files, `open_ui()`. |
| `butler/iot_manager.py` | gRPC-Web client for the official driver's local `iot_manager` service: session, device filter and dynamic effects (`Screen color`, `Music flow`). |
| `web/index.html` | Structure of the cream-and-ink UI, in English. |
| `web/style.css` | Single stylesheet: cream-and-ink palette, text animation, `0px` corners, responsive layout. |
| `web/app.js` | UI logic, state, API calls. |
| `web/layout_ak820.json` | Physical layout + slot index + default binding (generated). |
| `web/keycodes.json` | Grouped remap targets (generated). |
| `data/keymap.json` | Keycode table extracted from the driver (generated). |
| `data/layout.json` | Geometry of the `Common80_SG9045` layout (generated). |
| `data/default_matrix.json` | Default matrix of the model (generated). |
| `docs/PROTOCOL.md` | Detailed protocol, commands and packet format. |
| `tools/` | Extraction and probing scripts; not needed to use the app. |
| `run.py` | Launcher. |
| `Harmony.bat` | Launcher with console. |
| `Harmony (sin consola).vbs` | Hidden launcher with `pythonw`. |
| `Butler.bat` | Legacy alias of the console launcher. |
| `Butler (sin consola).vbs` | Legacy alias of the hidden launcher. |

---

## 4. How to run, stop and restart

### Run in the foreground (for development)

```powershell
cd <repo-path>
python run.py
```

- Opens an Edge/Chrome window in `--app` mode (no browser bars).
- `--no-browser` avoids opening the window.
- `--port 8737` changes the port.
- `Ctrl+C` stops the server.
- On startup, if the requested port is already held by another Harmony instance (checked with `/api/ping`), it sends `POST /api/shutdown` and waits; if it does not yield, it terminates it. So a second run replaces the previous one on the same port instead of skipping to the next. If another program holds the port, then it does use the next free one.
- `/api/ping` returns `{ok, app:"Harmony", pid}` so a new instance can identify it before replacing it.

### Run hidden (as it stands now)

```powershell
Start-Process 'pythonw' -ArgumentList 'run.py' `
  -WorkingDirectory (Get-Location) -WindowStyle Hidden
```

### Stop

```powershell
$c = Get-NetTCPConnection -LocalPort 8737 -State Listen -ErrorAction SilentlyContinue
if ($c) { Stop-Process -Id $c.OwningProcess -Force }
```

### Check that it is alive

```powershell
Invoke-RestMethod http://127.0.0.1:8737/api/ping
Invoke-RestMethod http://127.0.0.1:8737/api/status
```

### Open only the window

```powershell
Start-Process 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe' `
  -ArgumentList '--app=http://127.0.0.1:8737/','--window-size=1390,900'
```

---

## 5. Current API

All routes are local and return JSON.

| Method | Route | Body / parameters | Description |
| --- | --- | --- | --- |
| GET | `/api/ping` | — | `{ok,app:"Harmony",pid}` (identifies the instance). |
| GET | `/api/status` | — | Full keyboard state. |
| GET | `/api/iot` | — | `iot_manager` diagnostics: `{available,active,error,services}` with `installed`, `manager` and each `worker` with its port and whether it is listening. |
| GET | `/api/meta` | — | Light modes, report rates, systems. |
| GET | `/api/layout` | — | Generated physical layout. |
| GET | `/api/keycodes` | — | Remap targets. |
| GET | `/api/keys?profile=0&layer=0` | — | Decoded matrix + current binding. |
| GET | `/api/keys/backup` | — | JSON backup of profiles 0/1 and base/Fn layers. |
| GET | `/api/macros?slot=0` | — | Reads a macro slot (`0x8B`). |
| POST | `/api/macros` | `{slot,macro}` | Writes a macro (`0x0B`) and verifies. |
| POST | `/api/light` | `{mode,brightness,speed,rgb,dazzle,option}` | Main light (brightness 0–4). If `mode` is `LightScreenColor` or `LightMusicFollow2`, it writes the effect and starts `iot_manager`. |
| POST | `/api/side-light` | same | Side light. |
| POST | `/api/settings` | `{profile?,reportRate?,debounce?,system?,sleep?}` | Settings. |
| POST | `/api/keys` | `{profile,layer,index,hid?/group?/reset?}` | Remap/reset/disable. |
| POST | `/api/keys/restore` | `{profiles}` | Restores full profiles/layers and verifies. |
| POST | `/api/screen/image` | `{left,top,right,bottom,frames[],delay?,pin?}` | Upload an image or GIF; `pin` pins the page. |
| POST | `/api/screen/clock` | `{}` | Sync the clock. |
| POST | `/api/screen/menu` | `{autoCycle,seconds}` | Keep the page (`false`) or rotate every N s (`true`). |
| POST | `/api/reset` | `{}` | Factory reset. **Destructive.** |
| POST | `/api/reconnect` | `{}` | Close and reopen the HID. |
| POST | `/api/shutdown` | `{}` | Stops the server and closes Harmony. |
| POST | `/api/iot/repair` | `{}` | Starts `iot_manager_rs.exe` if needed, restarts a stale one and starts the `common_hid`/`rhythm`/`screen_capture` *workers*; returns `{ok,iotManager}`. |

`/api/status` includes an `iotManager` field with `{available, active, error, services}` that mirrors the bridge state (`active` = `screen` or `music`). There are no routes of its own for capture: on picking the right effect in `/api/light`, Harmony starts or stops `iot_manager` automatically and returns the same `iotManager` field. The UI shows this state in the **iot_manager** row of Overview and with the **Repair services** button.

Examples:

```powershell
# Main light in blue, brightness 4, speed 2
Invoke-RestMethod http://127.0.0.1:8737/api/light -Method Post -ContentType 'application/json' `
  -Body '{"mode":"LightAlwaysOn","brightness":4,"speed":2,"rgb":255,"dazzle":false,"option":0}'

# Remap Esc (slot 0) to A (HID 4), profile 0, layer 0
Invoke-RestMethod http://127.0.0.1:8737/api/keys -Method Post -ContentType 'application/json' `
  -Body '{"profile":0,"layer":0,"index":0,"hid":4}'

# Reset that key
Invoke-RestMethod http://127.0.0.1:8737/api/keys -Method Post -ContentType 'application/json' `
  -Body '{"profile":0,"layer":0,"index":0,"reset":true}'
```

---

## 6. Protocol (summary)

The complete reference is in `docs/PROTOCOL.md`. The essentials:

- **65-byte** feature report (report ID `0` + 64 data).
- `HidD_SetFeature` sends; `HidD_GetFeature` reads.
- Checksum:
  - **Bit7**: `byte[7] = 255 - sum(byte[0..6])`.
  - **Bit8**: `byte[8] = 255 - sum(byte[0..7])`.
- Important commands:
  - `0x8F` ID/version, `0x84` profile, `0x83` report rate, `0x86` debounce.
  - `0x87/0x88` main/side light (Bit8).
  - `0x8A` read matrix, `0x0A` write key.
  - `0xA5` start TFT image, `0x25` 56-byte chunks.
  - `0x28` clock, `0x2F` page playback mode.
- The matrix is 512 bytes; each key takes 4 bytes.
- Basic keycodes are `[0,0,hid,0]`; vendor codes are packed big-endian (e.g. `[3,0,0xEA,0]` = `AudioVolumeDown`).
- The image is **column by column**, RGB565 big-endian:
  `v = ((r>>3)<<11) | ((g>>2)<<5) | (b>>3)`.
- The firmware only updates the rectangle with non-black pixels.

---

## 7. What has already been verified against hardware

- [x] Read ID/version (`0x8F`, `0xAD`, `0x80`).
- [x] Read profile, report rate, debounce, options, sleep.
- [x] Read main and side light.
- [x] Write main and side light; verify the change and restore.
- [x] Read the key matrix.
- [x] Remap Esc → A → Esc and verify.
- [x] Reset a key.
- [x] Upload a full 128×128 image (32 KB, ~2.8 s).
- [x] GIF decoding and animated browser preview (3-frame test).
- [x] Multi-frame `0xA5` + `0x25` packets tested with mocks.
- [x] GIF playback on the physical screen (3 frames; it animates).
- [x] Sync the clock.
- [x] Screen playback mode `0x2F` (`0` keep page, `1` automatic rotation).
- [x] Change report rate 4000 → 1000 → 4000.
- [x] Change profile 0 → 1 → 0.
- [ ] Validate the 60-frame GIF and the real firmware memory limit on hardware.
- [x] `.exe` onedir executable, no console, with `web/` and `data/`, tested from another directory.
- [x] Full UI tested in the browser (Edge/Chromium) with no console errors.
- [ ] `Music flow` driven by `iot_manager` (audio), with Intersect (`0x24`) by default.
- [ ] Validate the full `iot_manager` bridge on hardware (Screen color and Music flow) over cable and over the 2.4G dongle.

---

## 8. Limitations, risks and things you should know

1. **Official app open:** Harmony can read/write with the official app open, but they share the same feature reports. Recommendation: close it before writing configuration. If there are odd errors, close the official app and press **Reconnect**.
2. **Screen image:** during development a test image (a gradient with "BUTLER") was uploaded to the keyboard screen. If the user had an image of their own, it was lost; it can be uploaded again from the **Screen** tab.
3. **Connection:** works over **cable** (`0x5056`, or `0x5002` on older firmware) and over the **2.4G dongle** (`0x5052`/`0x5006`); **Bluetooth** is not supported. `find_keyboard()` prefers the vendor *collection* (`usage page 0xFFFF`, usage `2`) and considers all those PIDs.
4. **Macros:** the `0x0B` protocol is identified but not implemented.
5. **Per-key color:** implemented after this handoff; see the update at the top for the current evidence and limitations.
6. **GIF:** implemented in the browser with `ImageDecoder`; each frame is composed, the common rectangle is computed and `N` frames are sent with a single `0xA5`. Current limit: 60 frames and 2 MB. Above 1.5 MB, the dialog allows uploading it in full (slower) or compressing it to 1.5 MB; above 60 frames, it allows compressing the whole animation or using the first 60. The 3-frame animation is verified on the physical screen.
7. **Firmware:** there is no update (`0xAC` and the boot flow are unexplored).
8. **Python:** the source requires Python 3.10+; the packaged version in `dist\Harmony\Harmony.exe` already includes the runtime and does not need Python installed. It is an onedir build: do not move only the `.exe`, `_internal` must stay next to it. SmartScreen may ask for confirmation because it is not signed.
9. **Git:** the project was prepared for publishing on GitHub; if there is still no local repository, initialize it with the user's permission and review `.gitignore` before the first commit.
10. **Generated files:** do not hand-edit `web/layout_ak820.json`, `web/keycodes.json`, `data/*.json`. Regenerate them with `tools/`.
11. **Screen playback:** `0x2F` chooses between keeping the page (`0`) and rotating pages every N seconds (`1`). If a GIF "goes back on its own" to a still image, it is the automatic rotation, not a GIF failure. Harmony pins the page after every upload unless you disable "Keep this page after upload".
12. **Wheel:** it has two firmware modes: **screen control** (default) and **volume**. **Fn + press the wheel** toggles between them; in volume mode, turning lowers/raises and pressing mutes. The matrix mapping is correct in profiles 0/1 and layers 0/1 (slots 84, 90 and 91). In "keep page" mode, pressing the wheel changes page; Harmony does not intercept the physical wheel, it only shows and remaps its three functions.
13. **Dynamic effects:** `Screen color` and `Music flow` are firmware slots that only animate with the official `iot_manager` sending `0x0F`; without it `Screen color` stays on a dim white and `Music flow` on static bars. Harmony does not capture screen or audio: it starts and stops the service (`butler/iot_manager.py`) when the effect is picked.
14. **Fn LED:** the Fn key has a fixed factory red LED. It is the charging indicator (solid red while charging, blinks on low battery, turns off at 100 %); it is not RGB and is not controlled from Harmony or from the official driver.

---

## 9. Recommended next steps (in order)

### 9.1 Package as an `.exe` (implemented)

- Current build: `dist\Harmony\Harmony.exe` (PyInstaller, onedir, no console, icon `web\logo.ico`, `web/` and `data/` included, ~22 MB).
- Rebuild: `.\tools\build_exe.ps1` creates `.venv-build`, installs PyInstaller locally and produces the `dist` again.
- The `ROOT` path of `server.py` uses `sys._MEIPASS` when `sys.frozen` is active; that way it finds `web/` and `data/` inside the bundle.
- Tested from another working directory; `/`, `/app.js` and `/api/status` respond.
- Pending: sign the `.exe` if it is distributed and test it on a machine without Python/Edge (the browser is still needed for the UI).

### 9.2 Macros (implemented; validate on hardware)

- Command `0x0B` (set macro), 56-byte pages; read `0x8B` in four 64-byte pages.
- Header `[repeatCount_lo, repeatCount_hi]` + events; delays of 1–127 ms are packed in one byte, larger ones in two.
- Key assignment: config `[9, macroType, macroIndex, 0]`; `macroType` 0 repeat, 1 toggle, 2 hold.
- UI: sequence editor, local recording, 50 slots and names saved in `localStorage`.
- Careful: validate the maximum length (256 bytes) and do not break the Fn key.

### 9.3 Per-key color / `LightUserPicture` (medium impact)

- Read `0x8C` (6 chunks of 64 bytes), write `0x0C` (7 chunks of 56).
- The color matrix has 3 bytes per slot of the `defaultMatrix` (128 slots × 3 = 384 bytes).
- The UI can reuse `web/layout_ak820.json` to paint keys.
- Always initialize from the current read so as not to erase the user's configuration.
- Enable `LightUserPicture` mode after writing.

### 9.4 Animated GIF (implemented; validate 60 frames)

- The `0x25` protocol accepts `frame`, `numFrames`, `delay`; `0xA5` is sent once with `frameNum = N`.
- The browser decodes with `ImageDecoder`, composes each frame at 128×128 and uses the common rectangle.
- Current limit: 60 frames and 2 MB. Above 1.5 MB, the dialog offers uploading in full or compressing to 1.5 MB; above 60 frames, it offers compressing the animation (deduplicate/sample and adjust the duration) or using the first 60.
- The upload is sequential and can take several seconds per frame; the UI estimates the time.
- Verified on hardware with 3 frames. Pending: validate the speed with long GIFs and the real firmware memory limit.

### 9.5 2.4G dongle (implemented; validate on hardware)

- Harmony opens the vendor *collection* of the 2.4G receiver (`0x5052`/`0x5006`, interface `MI_02`) and now implements the `0xF6`/`0xF7`/`0xFC` *handshake* that the official driver uses (`butler/core.py`, the `_dongle_*` layer):
  - `0xF6, 10` selects the keyboard channel behind the dongle.
  - `0xF7` checks `canSend`/`canRead` before sending or reading.
  - `0xFC` warns the read so the dongle releases the keyboard response.
- Without that layer the reports reached the dongle but not the keyboard: writes were not verified and appeared to work, while `0x87`/`0x88` reads failed only over 2.4G (the origin of the `_read_after_write` in `server.py` when changing effect wirelessly). `Music flow`/`Screen color` did not react over 2.4G for the same reason.
- The layer is enabled only when the PID is a dongle one and, if the `0xF7` does not respond (a dongle without this protocol), it falls back to the direct path. `dynamic_light` waits ~0.4 s before starting `iot_manager` over 2.4G, like the official driver (which waits 1–3 s).
- `iot_manager` returns `ControlFeature` with `success=false` and "Failed to connect to Rhythm/ScreenCapture: transport error" when it cannot reach its *worker* (`rhythm_service.exe` on `:3839`, `screen_capture_service.exe` on `:3840`). The official driver ignores that value and always does `ControlDeviceLight`; Harmony used to abort. Now it does not abort either (it continues with the *attach*), but it **does show the message** in the state (`iotManager.error` and toast), because the *worker* may really be down. Quick diagnostic: the *workers* that iot_manager expects are `common_hid_rs` (`:3838`), `rhythm_service` (`:3839`), `screen_capture_service` (`:3840`), `system_info_hid_rs` (`:3850`) and `keyboard_monitor_service` (`:3834`).
- The light read can fail over 2.4G or in a sync slot; `_read_or_describe` (`server.py`) no longer aborts an applied write and returns the values that were sent (the official driver does not verify either). The strip side (`_set_side_light`) no longer re-reads when the mode is dynamic, just like the main light.
- **Service auto-start (without qmk.top or the official app):** on startup, if `iot_manager` is installed and not running, Harmony launches it (its Start-menu entry is exactly `iot_manager_rs.exe` with *workdir* `C:\Program Files\iot_manager`). On picking a dynamic effect, Harmony makes sure the needed *worker* is listening. If it is not, it starts it with the official `ControlService(service, start=true)` RPC (`iot_manager.ServiceType`: `RHYTHM=0`:3839, `SCREEN_CAPTURE=1`:3840, `SYSTEM_INFO=2`:3850, `KEYBOARD_MONITOR=3`:3834, `COMMON_HID=4`:3838). If the *worker* still does not come up, `iot_manager` is stale: `restart_manager()` kills `iot_manager_rs.exe` and its *workers* with `taskkill` and relaunches it once. The watcher (`_watch`) checks every few seconds while the effect is active and restarts the *worker* if it went down. It never starts a *worker* whose port is already listening, so processes are not duplicated.
- Diagnostic visible in the app (needed in the `.exe`, without a console): Overview shows the **iot_manager** row (`ready`/`running · music`/`starting… (worker)`/`driver not installed`/error) and the **Repair services** button (`POST /api/iot/repair`). The `iot_manager` error is shown with a *toast*. On startup the console lists what is missing; `GET /api/iot` and `status.iotManager.services` give the same detail. `port_open` caches the probe for ~2 s so as not to penalize `/api/status`.
- Verify on hardware that lights, screen, remapping and `Music flow`/`Screen color` respond the same over the dongle as over cable; note latency or PID differences.

### 9.6 UX improvements (medium impact, low risk)

- Keycode search box in the keys panel (there is already search and physical-key capture).
- Validate the 2.60× factor with other effects/speeds; today it is the calibrated default for the X820 Ultra and remains adjustable per browser (0.25×–4×).
- Disable color in modes that ignore it (`LightOff`, `LightUserPicture`, `LightScreenColor`) — they are already dimmed in the UI.
- "Send a black screen" button.
- Remember the last page/profile in `localStorage`.
- Add a button to close the server from the UI (it already exists).
- Automated API tests with `pytest` + HID mocks.

### 9.7 Tests

- `python -m compileall -q butler run.py tools`
- `node --check web/app.js`
- `Invoke-RestMethod /api/status`, `/api/keys`, `/api/meta`.
- Manual hardware tests: lights, remapping, image, clock, report rate.
- To avoid writing to the keyboard during tests, use a `Keyboard` mock or a `--dry-run` flag (not implemented).

### 9.8 Dynamic effects / `iot_manager` (implemented; validate on hardware)

- `butler/iot_manager.py` starts and stops the right feature (`SCREEN_LIGHT`/`MUSIC_RHYTHM`) of the official driver's local service; there is no audio or screen capture in Harmony.
- Validate on hardware and over the dongle: `Screen color` (desktop mirror) and `Music flow` (audio) activate when the effect is picked and stop when switching to another.
- Check the pause and resume of the stream when brightness, speed, color or side light is written.
- Without `iot_manager`, confirm that the UI shows "Not connected" and that the firmware stays on a dim white (`Screen color`) or on static bars (`Music flow`).
- The Fn key cannot be turned off: it is a charging LED, not RGB.

### 9.9 Screen and knob

- Try partial updates of a small rectangle; if they work, reduce the send time.
- Evaluate multiple pages (up to 5 still images) with the playback mode/knob.
- If the physical wheel does not respond to volume: review profiles/layers, try another USB port and, if it stays the same, rule out firmware/hardware before a reset.

---

## 10. Code conventions and pitfalls

- `Keyboard.cmd(payload, bit=7, delay=0.012, retries=2, expect=None)`:
  - Sends and reads.
  - If `expect` does not match, it retries.
  - For commands that do not expect a response (clock, playback mode, image writes), use `expect=None, retries=0` and a small `delay`.
- `Keyboard.send_image` expects `data` of exact length `(right-left)*(bottom-top)*2`.
- `set_key_group` takes 4 bytes; `set_key_simple` packs HID > 0xFF into 4 big-endian bytes.
- The `0x0F` path (21×6 frames) is not implemented in `Keyboard`: the frames are produced by the official driver's `iot_manager`. The format is documented in `docs/PROTOCOL.md` §4.13.
- `IotManager.start(mode)` / `IotManager.stop()` (`butler/iot_manager.py`): opens the `StartClientMonitoring` stream, registers `AddDeviceFilter`, starts/stops `ControlFeature` and assigns `ControlDeviceLight`. The `dynamic_light` wrapper in `server.py` pauses it during HID writes and resumes it afterwards.
- `Keyboard.send_images(frames, left, top, right, bottom, delay)` sends a single `0xA5` with `frameNum=N` and then `N` `0x25` sequences; `send_image` is the `N=1` case. The `delay` is in milliseconds (the UI clamps it to 20–255).
- `Keyboard.set_screen_playback(auto_cycle, seconds)` uses `0x2F`: `0` keeps the page and `1` rotates pages every N seconds. `_screen_image` calls it with `false` when `pin` is not disabled.
- The UI applies lighting automatically: `bindLightForm()` stores one applier per prefix (`main`/`side`) in `lightAppliers`; the sliders wait for `change`, the effect and *dazzle* write instantly and the color picker uses a 320 ms debounce. There is a toast only on error.
- `get_macro`/`set_macro` use `0x8B` (4 pages of 64 bytes) and `0x0B` (pages of 56 bytes). `encode_macro`/`decode_macro` live in `butler/core.py`.
- The Fn key is blocked in `server.py` (`_set_key`) and in the UI (`remappable=false`).
- `DeviceManager.call` retries a read once after reconnecting. Writes use `write=True` and are not repeated if communication fails; the result may be uncertain or partial.
- `renderStatus(fillForms)` in `web/app.js`: if `fillForms` is `false` it does not touch the forms; useful to avoid overwriting user edits.
- The UI state lives in the `state` object of `web/app.js`; there is no framework.
- The server uses `ThreadingHTTPServer`, but the HID is serialized by `Keyboard.lock`.
- In PowerShell, use `$env:PYTHONIOENCODING='utf-8'` to see accents correctly in Python scripts.
- `pythonw` has no `sys.stderr`: `Handler.log_message` and the `traceback.print_exc()` calls must check that the stream exists. Otherwise, `http.server` tries to log the request before responding and static files return an empty response.
- In PyInstaller mode, `server.py` resolves `ROOT` with `sys._MEIPASS` when `sys.frozen` is active. The build is onedir: `Harmony.exe` and `_internal` must stay together; do not move only the executable.
- To rebuild: `.\tools\build_exe.ps1` (local `.venv-build` venv, PyInstaller not global).
- The scripts in `tools/` assume the official driver in the `%LOCALAPPDATA%` path; if it changes, edit `extract_vendor_data.js`.
- `web/app.js` uses `container-type: inline-size` and `cqw` units; it works in modern Chromium/Edge.

---

## 11. How to verify that you did not break anything

```powershell
cd <repo-path>
python -m compileall -q butler run.py tools
node --check web\app.js
python -m unittest discover -s tests -v
.\tools\build_exe.ps1
```

Test the executable on another port/directory:

```powershell
Start-Process 'dist\Harmony\Harmony.exe' -ArgumentList '--no-browser','--port','8751'
Invoke-RestMethod http://127.0.0.1:8751/api/ping
```

```powershell
# API
Invoke-RestMethod http://127.0.0.1:8737/api/status
Invoke-RestMethod 'http://127.0.0.1:8737/api/keys?profile=0&layer=0'
```

Minimal manual test:

1. Open the UI.
2. **Lighting** tab → pick an effect (it applies on its own) → change brightness and check the keyboard read.
3. **Keys** tab → select Esc → assign A → apply → reset.
4. **Screen** tab → upload a small image → check that the bar finishes and there is no error.
5. **Settings** tab → 1000 Hz → apply → back to 4000 Hz.

---

## 12. Checklist for the next agent

- [ ] Read `HANDOFF.md`, `README.md` and `docs/PROTOCOL.md`.
- [ ] Confirm that the server responds (`/api/ping`, `/api/status`).
- [ ] Do not hand-edit generated files; use `tools/`.
- [ ] Ask before: factory reset, overwriting the screen, changing the firmware, initializing git, installing global dependencies.
- [ ] If a new feature is added, update `README.md` and `docs/PROTOCOL.md`.
- [ ] If an API route is added, document it in section 5.
- [ ] If the protocol is changed, test it first with `tools/hidctl.py` or a read script before touching the UI.
- [ ] Keep the UI in English, with the cream-and-ink palette and sharp corners.

---

## 13. User context

- Speaks Spanish.
- Has the keyboard connected over USB.
- Wants a lighter/faster app than the official driver.
- They were already warned that the test image replaced the screen one.
- They were offered packaging as an `.exe` and adding macros/per-key color as next steps.
- They care about consumption: they prefer on-demand features and want to see CPU/RAM before deciding whether to use them.

---

## 14. Sources and evidence

- Official driver: `C:\Users\Dan\AppData\Local\Programs\Attack Shark Driver v4\resources\app`.
- Renderer: `dist/js/index.9b3cb33f.js`, `dist/js/f2bae3a7.js`, `dist/js/1bcd6146.js`, `dist/js/b3c17b87.js`.
- Layout: `Common80_SG9045` (80 keys + 3 wheel segments).
- Model: `yc3123_sg_sg9045_b_3m_1k_rgb_kb`, id `3461`.
- Direct HID verification with `HidD_GetFeature`/`HidD_SetFeature`.
- The REA MCP was not used in this session; the REA approach was applied (installed artifact → static analysis → runtime verification) with the usual tools and hardware tests.

---

**If something does not add up, start with `/api/status` and `docs/PROTOCOL.md`. The app is small; 90 % of problems will be in the HID or in the UI state.**
