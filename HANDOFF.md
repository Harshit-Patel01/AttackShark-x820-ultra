# HANDOFF — Harmony · configurator for the Attack Shark X820 Ultra

> **Current name: Harmony.** The Python package is still called `butler` to keep compatibility. The current launchers are `Harmony.bat` and `Harmony (sin consola).vbs`; the old ones remain as compatible shortcuts.

> **Lighting:** the local preview is approximate and covers **all** the firmware effects over the keyboard geometry, plus a segmented strip for the side light. They do not write to the keyboard on their own: every change to effect, color, brightness, speed or variant is sent instantly; a notice appears only if the write fails. Brightness goes from 0 to 4 (the firmware has no 5; the official driver clamps to 4 as well).
>
> **Dynamic effects:** `Screen color` and `Music flow` are animated by **Harmony itself**: `butler/capture.py` grabs the screen (GDI) or the system audio (WASAPI loopback) and `butler/dynamics.py` streams the frames decoded from the official driver's stack - 42 audio bands with `0x0D` at ~30 fps, the screen's mean RGB with `0x0E` at ~12 fps (over the 2.4G dongle each frame is preceded by a channel poke `0xFE 0x16` / `0xFE 0x08`). Picking one of the two writes the effect over HID and starts the stream; any other effect stops it. **A restart brings it back on its own:** the keyboard keeps the sync slot selected, so the first status read after launch adopts it (`_adopt_dynamic_effect`) with the Speed stored on the keyboard, even with `--no-browser`; a capture failure is retried after 30 s instead of on every read. The **Variant** buttons choose Upright, Separate or Intersect (Intersect by default). **Speed** on the light sets how fast the bands react; **Music level** (Lighting → Advanced) scales how hard they push, 25-200 %, saved in `localStorage`. If a capture source cannot be opened the slot stays idle (`Screen color` on a dim white frame, `Music flow` on static bars) and the **Dynamic effects** row reports the reason. There is no service in the path: the official driver does not need to be installed or running.

> **Per-key color:** the editor reads 384 bytes with `0x8C`, and only modifies visible positions; it compares the original read before writing. The official driver writes 378 bytes with `0x0C` in seven blocks (six of 56 and one of 42), not 384. Hardware verification covered the write of Esc, the read-back, the activation of `LightUserPicture` and the persistence of the map when changing effect; the full map and the previous effect were restored. After disconnecting and reconnecting USB, the 384 bytes and the lighting mode were preserved identically. A full power-off was not checked, since the device may run on battery. Close the official driver before applying.

> **Move:** the project was consolidated into this repository. The Python package keeps the name `butler` for compatibility. The current server on `127.0.0.1:8737` runs the packaged version `dist\Harmony\Harmony.exe`; to develop, close the exe and use `python run.py`.

> **Reliability update:** the matrix loads when Keys is opened, duplicate state queries were removed and the state gets the ID and USB version with a single response. The manager retries reads on HID errors, but does not repeat failed writes; these may have been applied partially. The matrix returns data without a command header; its length is checked. Tests with mocks: `python -m unittest discover -s tests -v`.

> **Interface:** the assignment panel can search functions by name or category and shows the number of results. Key reads and the main operations have loading states; stale profile/layer responses are discarded. Lighting → Advanced has **Music level** (how hard the bands push, 25–200 %) instead of the old preview-speed calibration; the preview animation uses a fixed calibrated scale. The URL keeps the current section (`#lighting/perkey`, `#keys`…) and a reload restores it; the restore runs at the end of the boot, so a bad section can never leave the page half-initialised. The Overview polls `/api/effects` every 2 s while it is visible (no HID traffic) to keep the **Dynamic effects** row current.

> **Wheel:** in Keys a single wheel is drawn and its panel allows selecting left turn, press and right turn separately; each function keeps its own matrix index.

> **Interface:** `web/style.css` is the only stylesheet: cream paper `#fefceb`, ink `#1d1d1b`, green `#44ca8b` for active states, yellow `#fbeb4e` for macros and highlights, orange `#fe5a2d` for hover and red `#e94325` reserved for errors and destructive actions. `0px` corners, 1 px borders, dot grids, monospaced type for labels and a text animation that rolls letter by letter when the cursor passes over the navigation and the quick actions. The keyboard, screen and music stages stay in dark ink so the lighting reads like a photograph on paper. In Keys, presses while the window is focused are highlighted locally without being recorded or sent; text fields and combinations with modifiers are skipped and reduced motion is respected. The app font is the system font to keep it working without a network.

> **Language and themes:** the interface is English-only and has a single cream-and-ink palette; there is no language or theme picker. Dropdowns keep native controls and use custom lists when the browser supports `base-select`; in other browsers the look of the list depends on the system.

> **Music diagnostics (historical):** on the keyboard `LightMusicFollow2` was read with brightness 4 and mode byte `0x04`; it did not react to music. At that time Harmony only selected the mode and did not capture audio; the later implementation is described further down. The official driver has a `rhythm_service.exe` that exposes spectrum data for a visualization. The Dazzle read for the music modes was fixed (`0` active, `4` disabled) and tests were added.

> **Music research (resolved):** the user confirmed that "Music Follow" reacts with the official driver. A loopback capture of the whole official stack (page + driver services) showed that the sync slots are **not** the old `0x0F` 21×6 RGB image: they are 64-byte feature reports — `0x0D` carries the **42 audio band levels (0..6)** and `0x0E` the **mean RGB of a 16×9 screen downsample**. `butler/dynamics.py` produces both locally. The real `0x8F` read returns `byte[11] == 1`, which the driver interprets as USB sync support.

> **Music (older experiments):** an early `butler/audio.py` captured the default output with WASAPI loopback and sent 21×6 RGB frames with `0x0F`; it was removed once the protocol was decoded. `butler/ripple.py` (`GetAsyncKeyState` + `0x0F`) went the same way. `0x0F` never appears as a write in the current firmware's dynamic path; see `docs/PROTOCOL.md` §4.13.

> **Animated GIF:** the screen accepts several frames. The browser decodes the GIF with `ImageDecoder`, composes each frame at 128×128, computes the common rectangle and sends a single `0xA5` with `frameNum = N` followed by `N` sets of `0x25` with `currentFrame`, `frameNum` and `delay` (ms). Harmony limit: 60 frames and 2 MB; the upload can take several seconds per frame. Above 1.5 MB, the UI allows uploading it in full (slower) or compressing it to 1.5 MB. Above 60 frames, it allows compressing the animation (dropping intermediate frames and adjusting the duration) or using only the first 60. **Verified on hardware: the 3-frame GIF animates on the screen.** Decoding and the strategies were tested in the browser with 3-, 90- and 60-frame GIFs.

> **Screen playback (`0x2F`):** the command the driver calls `setScreenMenu` **is not a menu**: it selects between keeping the page (`0`) and rotating pages automatically every N seconds (`1`). That automatic mode was the reason a GIF jumped back on its own to the last still image after a few seconds. Harmony now calls `set_screen_playback(False, 1)` after every upload (option "Keep this page after upload", enabled by default) and offers the playback mode on the Screen tab.

> **Removed indicators:** the battery/OpenCode Go card was removed from the UI and `/api/widgets` was removed from the server. An image already stored on the screen may still exist until another is uploaded; the playback mode `0x2F` explained why it reappeared on its own.

> **Packaging:** `dist\Harmony\Harmony.exe` is an **onedir build without a console** with PyInstaller and the build-environment Python, icon `web\logo.ico`, `web/` and `data/` included. It takes ~22 MB in total. It was tested from another working directory: it serves the UI, `/api/status` and the remaining routes. The script `tools\build_exe.ps1` creates a local `.venv-build` venv, installs `requirements-dev.txt` and rebuilds without installing anything globally. Do not move only the `.exe`: `_internal` must stay next to it. **Do not run `build\Harmony\Harmony.exe`**: it is PyInstaller's intermediate stub and fails with "Failed to load Python DLL"; the script deletes it after building. Always use `dist\Harmony\Harmony.exe`.

> **Language and themes:** the UI is English-only and uses a single cream-and-ink palette defined in `web/style.css`. There is no `i18n` or theme picker; local preferences (light presets, screen playback, reactive wave and macro names) are stored in `localStorage` with the prefix `harmony.`.

> **Screen upload over 2.4G (fixed 2026-12-15):** the receiver never hands over the `A5 01` ready reply the cable returns. Right after the header it reports `canRead` once and the `0xFC` fetch gives back an **echo of the header we sent** (`A5 00 01 00 00 80 00 D9`), so the old check `resp[1] == 1` failed and every wireless upload ended in *"Could not confirm the write … The screen did not confirm the image"* while the cable worked. `Keyboard._screen_start` now sends the header **once** (`0xA5` clears the screen on arrival — re-sending it on each retry wiped the display) and, on the receiver, accepts the echo, repeating `0xFE 0x40` before the `0xFC` fetch. Verified with a real 128×128 image over the dongle. Wireless uploads stay slow (~30 s per frame — the per-chunk handshake cannot be dropped without losing frames), so the Screen tab warns before a wireless upload and points to the cable. Details: `docs/PROTOCOL.md` §4.8.

> **Version and startup (1.2.4):** the running version is served by `/api/meta` and `/api/ping`, shown in the sidebar footer and in Settings → Information. Settings → Startup is a **toggle button** (`aria-pressed`, green when on) that writes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Harmony` = `"<exe>" --no-browser`, so the entry appears in Windows Task Manager → Startup apps; turning it off deletes the value, which removes the entry from that list completely. The command starts Harmony hidden (the server keeps the dynamic effects streaming) and launching Harmony again only brings the window back. When the stored command points at another copy, the state text says so (`stale`) and toggling it rewrites the entry.

> **Dynamic recovery (local build updated, not released; 2026-12-19):** workers retain the selected stream across capture/HID failures and retry with 1–15 s backoff rather than exiting after a missing device. A scheduling gap over 5 s reopens capture and HID. WASAPI HRESULT failures now reach the worker, and the default output ID is checked every 2 s so Music flow follows an output change; no packets means silence, not a permanently reused FFT window. `_recover_effects` retries startup every 5 s without a browser (capture adoption attempts retain the 30 s cooldown), and can adopt a stream again after an unexpected worker exit. It makes no periodic HID queries while a stream is healthy or a static effect is selected. Recovery only reads the saved mode and resumes frames; it never writes lighting configuration or sleep settings. `/api/effects` includes `recovering`, reports 0 fps during recovery/pause, and Overview says **reconnecting automatically**. Reconnect avoids the engine/device lock inversion, cleanup belongs to the worker, and lighting changes are serialized with adoption. **135 tests pass with native HID access blocked.** With the user's permission, the running app was closed and `dist\Harmony\Harmony.exe` rebuilt locally; its embedded recovery modules and bundled UI were verified offline. The previous folder was backed up to `C:\Users\Harsh\AppData\Local\Temp\opencode\Harmony-before-recovery-20261219-121859`. The new app was left stopped; no keyboard commands, app launch or sleep/wake validation were performed. Version remains 1.2.4; no GitHub push or release. Ask before interacting with the user's keyboard or restarting the running app.

**Date:** 2026-12-17  

> **Keyboard battery (2026-12-26):** Overview now shows `status.battery` from a locked
> raw receiver `0xF7` query, byte 1, on existing status refreshes. Cable/unsupported
> receivers, malformed replies and zero return `null` and show `—`; zero is treated
> conservatively as unavailable, not confirmed to mean 0%. Reply checks require six
> bytes and boolean readiness flags at offsets 0 and 5. I/O failures are reported in
> status errors without losing the other settings. No charging state, wired query,
> extra polling loop or keyboard configuration writes were added. Protocol basis:
> existing §5 receiver analysis, not a new hardware capture. Hardware accuracy remains
> unverified. Keep the pre-existing recovery changes intact.
> Validation: 141 Python tests, `node tests/test_battery_ui.js`, Python compilation,
> JavaScript syntax and `git diff --check` passed. With user approval, Harmony was
> shut down through `/api/shutdown` and `tools/build_exe.ps1` rebuilt
> `dist\Harmony\Harmony.exe`. Embedded battery methods and matching bundled UI were
> verified offline. The app is left stopped; no hardware test commands were sent.
> Previous build backup:
> `C:\Users\Harsh\AppData\Local\Temp\opencode\Harmony-before-battery-20261226-121732`.

> **Side-strip sync (2026-12-27, pending hardware validation):** research of the
> live `qmk.top/js/index.BF4OrFlC.js` traced the exact YC3123 SG9045-B class to
> its inherited `SIDE_LIGUT_LIST`: Music flow is **22**, Screen color **21**
> (legacy Music 3 **20**, hidden in UI). Harmony's former list index **6** was
> wrong. `SIDE_LIGHT_IDS` now separates sparse wire IDs from UI order; reads and
> synthetic API responses use the wire IDs, Screen color clears flags, and side
> speed remains uninverted. Side mode now offers Screen color and the notes no
> longer claim music runs without Harmony. Both zones share the existing stream,
> with vendor music-before-screen priority across changes and restart adoption;
> matching sources use main speed, otherwise the selected zone's speed. Lighting
> handlers serialize selection/write/cache updates. No new LED offset, capture
> worker, firmware operation or internet dependency was introduced. Evidence and
> user test checklist: `docs/SIDE_LIGHTING_RESEARCH.md`. Commit draft:
> `docs/COMMIT_PLAN.md`. Do not commit until the user confirms hardware testing.
> **1.2.5 build:** with explicit user permission, the running 1.2.4 app (PID
> 12804) was shut down through `/api/shutdown` and the normal
> `dist\Harmony\Harmony.exe` rebuilt using `tools/build_exe.ps1`. Backup:
> `C:\Users\Harsh\AppData\Local\Temp\opencode\Harmony-before-1.2.5-20261227-042040`.
> All **154 Python tests pass with HID construction/read/write/enumeration blocked**;
> battery/side UI tests, JS syntax, compilation and diff checks pass.
> Offline archive checks confirmed version 1.2.5, the sparse mode map, shared-source
> resolver and matching bundled UI. No Harmony process remains running.
> Version now comes from `butler.__version__` in both API/UI routes. User will launch
> and hardware-test the new build. No commit, push, tag or GitHub release was made.
> **IMPORTANT correction after failed user test (2026-12-27):** the side-sync
> inference above is disproved for the user's hardware. With permission, GET
> `/api/status` read PID 5052, **deviceId 3922**, usbVersion 264, main/side mode 21,
> main screen stream 12 fps; the user saw the strip frozen. The v4 driver at
> `https://qmk.top/v4/js/index.2c52dd80.js` maps 3922 to
> `ry6602_sg_sg9045_c_3m_1k_rgb_kb`, main layout `Qi`, side layout `ei`.
> Older 3461 uses side layout `Y`. **Both side layouts only offer 0..5.**
> Generic inherited IDs 20..22 are not supported-feature evidence. Corrected source
> removes them from selectable/writable side modes, rejects them before HID calls,
> labels stored unsupported modes (`sideLight.supported=false`), and uses only main
> selections for capture/adoption. No high-rate configuration-write emulation,
> resets or automatic restoration. Ask user to choose a supported Side mode to
> restore the strip. The running 1.2.5 build has NOT been replaced after this
> correction; only read-only diagnostics were authorized. No commit or push.
> Corrective-source validation: all 154 Python tests pass with native HID access
> blocked, both JS renderer suites pass, and syntax/compilation/diff checks pass.
> These tests verify capability restrictions and honest UI/API behavior, **not**
> newly working side-strip music/screen animation.
> **Corrective rebuild completed (2026-12-27):** user approved stopping/rebuilding.
> Harmony PID 15000 was closed through `/api/shutdown`; `tools/build_exe.ps1`
> rebuilt `dist\Harmony\Harmony.exe`. Offline archive checks verified version
> 1.2.5, side modes 0..5, the unsupported-write guard and matching bundled UI.
> The app is left stopped (zero Harmony processes). No lighting settings changed.
> Backup:
> `C:\Users\Harsh\AppData\Local\Temp\opencode\Harmony-before-side-correction-20261227-043257`.
> Commit messages updated but no staging, commit, push or release performed.
> **Release authorization (2026-12-27):** the user explicitly requested commit,
> push and a new GitHub release. Implementation commits: recovery `1b5c876`,
> battery `98dc5fb`, supported side-strip capabilities `e9d489e`; release preparation
> is a separate commit. Tag/release: `v1.2.5`, asset `Harmony.zip`. Release notes
> must retain the side-strip limitation and mocked-vs-hardware validation boundary.
> No generated data, vendor bundle, build venv or executable is committed.
**Status:** v1.2.5 approved for publication; native side sync is not supported.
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
- Official app (processes that may be open, not needed by Harmony): `Attack Shark Driver v4.exe`, `iot_manager_rs.exe`, `rhythm_service.exe`, `screen_capture_service.exe`, `keyboard_monitor_service.exe`.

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
        │        └──►  butler/dynamics.py  ──►  butler/capture.py (GDI screen / WASAPI loopback)
        ▼
butler/core.py  ──►  Keyboard (YC3123 protocol)
        │
        ▼
butler/hidwin.py  ──►  HidD_SetFeature / HidD_GetFeature (ctypes)
        │
        ▼
64-byte feature report (report ID 0)  ──►  keyboard (USB cable or 2.4G dongle)
```

Nothing else sits between Harmony and the keyboard: connection, configuration and the
two dynamic effects all use the same HID handle.

There are no external dependencies. All HID access uses `ctypes` against `hid.dll` and `setupapi.dll`; the screen and audio capture use `ctypes` against `gdi32`/`user32` and WASAPI over `ole32`.

### Main files

| File | Role |
| --- | --- |
| `butler/hidwin.py` | HID enumeration, device path opening, `get_feature`/`set_feature`. |
| `butler/core.py` | Protocol: commands, checksum, lights, screen, matrix, settings, dynamic frame encoders (`0x0D`/`0x0E`). |
| `butler/server.py` | HTTP server, JSON API, static files, `open_ui()`. |
| `butler/dynamics.py` | `Screen color` / `Music flow` frame streams (`0x0D` / `0x0E`), one effect at a time. |
| `butler/capture.py` | Screen capture (GDI, 16×9 downsample) and audio capture (WASAPI loopback) + the 42-band spectrum. |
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
| GET | `/api/ping` | - | `{ok,app:"Harmony",version,pid}` (identifies the instance). |
| GET | `/api/status` | — | Full keyboard state. |
| GET | `/api/effects` | — | Dynamic effect state: `{enabled, available, mode, active, suspended, recovering, frames, fps, speed, level, bands/rgb, error?}`. `mode`/`active` = `screen`, `music` or `null`; a recovering worker retains its mode, reports 0 fps, and retries automatically. |
| POST | `/api/effects` | `{level?, speed?}` | Music sensitivity (`level` 0.25–2.0, default 1.0) and response speed (0–4). Returns the same state; no HID traffic. |
| GET | `/api/connection` | - | Connection settings: `{mode, route, link}` (`mode` = `auto`/`direct`, `route` = always `direct`, `link` = `wired`/`wireless`/`unknown`). |
| POST | `/api/connection` | `{mode}` | Switch between rescan and fail-fast, then reconnect; returns `{ok, mode, route, link, status}`. |
| GET | `/api/startup` | - | `{enabled, command, current, stale, error?}` for the per-user Run entry. |
| POST | `/api/startup` | `{enabled}` | Add (`true`) or delete (`false`) the startup entry; returns the same state. |
| GET | `/api/meta` | - | Version, light modes, report rates, systems. |
| GET | `/api/layout` | — | Generated physical layout. |
| GET | `/api/keycodes` | — | Remap targets. |
| GET | `/api/keys?profile=0&layer=0` | — | Decoded matrix + current binding. |
| GET | `/api/keys/backup` | — | JSON backup of profiles 0/1 and base/Fn layers. |
| GET | `/api/macros?slot=0` | — | Reads a macro slot (`0x8B`). |
| POST | `/api/macros` | `{slot,macro}` | Writes a macro (`0x0B`) and verifies. |
| POST | `/api/light` | `{mode,brightness,speed,rgb,dazzle,option}` | Main light (brightness 0–4). If `mode` is `LightScreenColor` or `LightMusicFollow2`, it writes the effect and starts the frame stream. |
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

`/api/status` includes an `effects` field with the dynamic-effect state, and `POST /api/light` / `POST /api/side-light` return it too. There is no separate route for capture: picking the right effect starts or stops the stream automatically. The UI shows this state in the **Dynamic effects** row of Overview.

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
- [x] Upload a full 128×128 image (32 KB, ~2.8 s over the cable).
- [x] Image upload over the 2.4G dongle (128×128 still, verified 2026-12-15; the receiver confirms with an echo of the header, ~30 s per frame).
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
- [x] `0x0D` / `0x0E` frame layouts decoded from a loopback capture of the official stack; encoders covered by tests.
- [x] Native capture smoke-tested on this machine (screen mean, WASAPI loopback, 42-band spectrum, ~2.2 ms per frame).
- [ ] `Music flow` with the stream on hardware (audio), with Intersect (`0x24`) by default.
- [ ] `Screen color` on hardware, over cable and over the 2.4G dongle (including the `0xFE 0x08` / `0xFE 0x16` pokes).
- [x] Direct HID connects over the 2.4G dongle with no service in the path (`find_keyboard()` → vendor `MI_02`).

---

## 8. Limitations, risks and things you should know

1. **Official app open:** Harmony can read/write with the official app open, but they share the same feature reports. Recommendation: close it before writing configuration. If there are odd errors, close the official app and press **Reconnect**.
2. **Screen image:** during development a test image (a gradient with "BUTLER") was uploaded to the keyboard screen. If the user had an image of their own, it was lost; it can be uploaded again from the **Screen** tab.
3. **Connection:** always **direct HID**, over **cable** (`0x5056`, or `0x5002` on older firmware) and over the **2.4G dongle** (`0x5052`/`0x5006`); **Bluetooth** is not supported. `find_keyboard()` prefers the vendor *collection* (`usage page 0xFFFF`, usage `2`, interface `MI_02`) and considers all those PIDs. With `auto` the manager rescans for ~4 s before reporting "Keyboard not found over USB or the 2.4G dongle", which covers a dongle that enumerates a few seconds after launch; `direct` fails on the first pass. The UI also keeps polling `/api/status` while disconnected. No service, no device path and no instance id are involved: paths always come from `enumerate_hid()`.
4. **Macros:** the `0x0B` protocol is identified but not implemented.
5. **Per-key color:** implemented after this handoff; see the update at the top for the current evidence and limitations.
6. **GIF:** implemented in the browser with `ImageDecoder`; each frame is composed, the common rectangle is computed and `N` frames are sent with a single `0xA5`. Current limit: 60 frames and 2 MB. Above 1.5 MB, the dialog allows uploading it in full (slower) or compressing it to 1.5 MB; above 60 frames, it allows compressing the whole animation or using the first 60. The 3-frame animation is verified on the physical screen.
7. **Firmware:** there is no update (`0xAC` and the boot flow are unexplored).
8. **Python:** the source requires Python 3.10+; the packaged version in `dist\Harmony\Harmony.exe` already includes the runtime and does not need Python installed. It is an onedir build: do not move only the `.exe`, `_internal` must stay next to it. SmartScreen may ask for confirmation because it is not signed.
9. **Git:** the project was prepared for publishing on GitHub; if there is still no local repository, initialize it with the user's permission and review `.gitignore` before the first commit.
10. **Generated files:** do not hand-edit `web/layout_ak820.json`, `web/keycodes.json`, `data/*.json`. Regenerate them with `tools/`.
11. **Screen playback:** `0x2F` chooses between keeping the page (`0`) and rotating pages every N seconds (`1`). If a GIF "goes back on its own" to a still image, it is the automatic rotation, not a GIF failure. Harmony pins the page after every upload unless you disable "Keep this page after upload".
12. **Wheel:** it has two firmware modes: **screen control** (default) and **volume**. **Fn + press the wheel** toggles between them; in volume mode, turning lowers/raises and pressing mutes. The matrix mapping is correct in profiles 0/1 and layers 0/1 (slots 84, 90 and 91). In "keep page" mode, pressing the wheel changes page; Harmony does not intercept the physical wheel, it only shows and remaps its three functions.
13. **Dynamic effects:** `Screen color` and `Music flow` are firmware slots that only animate while frames are being streamed to the keyboard. Harmony streams them itself (`butler/dynamics.py`): `0x0D` with 42 audio bands from a WASAPI loopback of the default output, `0x0E` with the mean RGB of a 16×9 screen downsample. The `0x0F` 21×6 path is not used by the current firmware. Without a stream the slots stay on a dim white (`Screen color`) or static bars (`Music flow`), and the reason appears in the **Dynamic effects** row.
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

- Harmony opens the vendor *collection* of the 2.4G receiver (`0x5052`/`0x5006`, interface `MI_02`) and implements the *handshake* captured from qmk.top (`butler/core.py`, the `_dongle_*` layer):
  - `0xFE 0x40` readies/selects the keyboard channel behind the dongle (the current page does not use the older `0xF6`/`0xFC` for writes; `0xF6 0x0A` is the read-side arm, see below).
  - `0xF7` checks `canSend`/`canRead` before sending or reading.
- Without that layer the reports reached the dongle but not the keyboard: writes were not verified and appeared to work, while `0x87`/`0x88` reads failed only over 2.4G (the origin of the `_read_after_write` in `server.py` when changing effect wirelessly). `Music flow`/`Screen color` did not react over 2.4G for the same reason.
- The layer is enabled only when the PID is a dongle one and, if the `0xF7` does not respond (a dongle without this protocol), it falls back to the direct path.
- **Reads over the receiver work, and need two extra reports.** Decoded from the loopback capture of the official stack (`hid.HidService`, `PID_5052`): after opening the dongle, send `0xF6 0x0A` once (without it `canRead` stays `0` forever), then for every read send the command, poll `0xF7`, and once it reports a queued report send **`0xFC`** and read the reply. Without `0xFC` the receiver keeps answering with its own status frame (`00 53 00 00 01 …`), which is why reads looked impossible. Implemented as `_dongle_probe` / `_read_reply` in `butler/core.py`.
- **Bulk reads are cable-only.** `0x8C` (colour map), `0x8A` (key matrix) and `0x8B` (macro pages) are never requested over the receiver in the official stack either; the dongle answers them with its status frame. `Keyboard.get_key_colors/get_matrix/get_macro` detect that and raise a message telling the user to connect the cable. `0x80` (RF version) is likewise unanswered; `0xAD` (OLED/flash) is answered (zeros while the keyboard sleeps, values once it wakes).
- **The screen upload confirms differently on each link.** The cable returns `A5 01`; the receiver returns an echo of the header we sent. `_screen_start` sends the header once (it clears the screen as soon as it arrives) and accepts the echo only when the transport is the dongle. A wireless 128×128 still takes ~30 s because every `0x25` chunk keeps the `0xFE 0x40` + `0xF7` handshake. **Do not remove that handshake:** it was tried on 2026-12-15 (poke + raw report, ~0.4 ms per chunk, 30 s → 1.5 s) and the receiver dropped reports — a still looked fine, but a GIF came out with dead/overlaid frames, since one lost report loses a whole frame. Pacing it with `canSend` was not enough either. Harmony therefore warns in the UI before a wireless upload (`/api/connection` → `link`) and suggests the cable.
- **Timing captured from qmk.top:** after writing the LED mode it waited **~3 s** before attaching its dynamic feature. That delay was an artefact of `iot_manager`; Harmony streams the frames itself and starts immediately.
- The light read can fail over 2.4G or in a sync slot; `_read_or_describe` (`server.py`) no longer aborts an applied write and returns the values that were sent (the official driver does not verify either). The strip side (`_set_side_light`) no longer re-reads when the mode is dynamic, just like the main light.
- Diagnostic visible in the app (needed in the `.exe`, without a console): Overview shows the **Dynamic effects** row (`ready`/`screen · streaming · 12.0 fps`/`music · paused`/error) and the reason with a *toast* when a capture source cannot be opened. `GET /api/effects` and `status.effects` give the same detail.
- **No service route any more:** the IOT connection (`hid.HidService` / `common_hid_rs` on `:3838`) and the `iot_manager` bridge were removed together with `butler/hid_service.py` and `butler/iot_manager.py`. `Keyboard` opens the device directly, so the same protocol runs over cable and dongle with no service in the path.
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

### 9.8 Dynamic effects (native; validate on hardware)

- `butler/dynamics.py` + `butler/capture.py` stream `0x0D`/`0x0E` themselves; there is no fallback service.
- Validate on hardware and over the dongle: `Screen color` (screen mean) and `Music flow` (audio) animate when the effect is picked and stop when switching to another.
- Check the channel pokes over the dongle (`0xFE 0x08` before `0x0E`, `0xFE 0x16` before `0x0D`) and that the cable path sends the frames bare.
- Check the pause and resume of the stream when brightness, speed, color or side light is written.
- With a capture source unavailable, confirm that the UI reports it and that the firmware stays on a dim white (`Screen color`) or on static bars (`Music flow`).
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
- The `0x0D` / `0x0E` frame layout is implemented in `Keyboard`: `send_effect_frame(payload, channel)` pokes the 2.4G channel (`0xFE 0x16` for music, `0xFE 0x08` for screen) and writes the raw report. The frames themselves are built by `encode_music_flow()` / `encode_screen_color()` in `core.py` and streamed by `butler/dynamics.py`. Documented in `docs/PROTOCOL.md` §4.13.
- `EffectsEngine.start(mode)` / `stop()` / `suspend()` (`butler/dynamics.py`): captures the screen or the audio and writes frames. `dynamic_light` in `server.py` pauses the active engine during HID writes and resumes it afterwards.
- `Keyboard.send_images(frames, left, top, right, bottom, delay)` sends a single `0xA5` with `frameNum=N` and then `N` `0x25` sequences; `send_image` is the `N=1` case. The `delay` is in milliseconds (the UI clamps it to 20–255).
- `Keyboard.set_screen_playback(auto_cycle, seconds)` uses `0x2F`: `0` keeps the page and `1` rotates pages every N seconds. `_screen_image` calls it with `false` when `pin` is not disabled.
- `POST /api/light` / `POST /api/side-light` accept `keepColor`: the server reads the current light inside the same paused session and reuses its `rgb`, so picking an effect (or moving brightness/speed, toggling dazzle or a variant) never repaints the keyboard with whatever the colour picker shows — the picker can be stale after the colour was changed on the keyboard itself. The UI sends it for the effect chips, the effect selector, variants, dazzle and the sliders, and omits it for an explicit colour change. The read-back then mirrors the real colour into the form. The 0x87 parser no longer treats the low nibble as a common-colour index for the music modes / Screen color / User picture (low `4` was read as cyan, which is why Music flow showed cyan and the next effect got cyan); `DeviceManager.last_colors` remembers the last real colour so leaving `LightUserPicture` (whose packet always stores `(0, 200, 200)`) keeps it too.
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
