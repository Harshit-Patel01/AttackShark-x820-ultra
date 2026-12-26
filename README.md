<p align="center">
  <img src="web/logo.png" width="112" alt="Harmony">
</p>

<h1 align="center">Harmony</h1>

<p align="center">
  <strong>A local control center for the Attack Shark X820 Ultra / AK820 Ultra</strong><br>
  No Electron · No cloud · No telemetry · Direct USB HID
</p>

<p align="center">
  <a href="https://github.com/Harshit-Patel01/AttackShark-x820-ultra/releases/latest"><img alt="Release" src="https://img.shields.io/badge/release-v1.2.5-2ea44f?style=flat-square"></a>
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%2F11-0078D4?style=flat-square&logo=windows&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="UI" src="https://img.shields.io/badge/UI-vanilla%20JS-F7DF1E?style=flat-square&logo=javascript&logoColor=black">
  <img alt="License" src="https://img.shields.io/github/license/kaiizu/openkey?style=flat-square">
</p>



Harmony is a lightweight, local alternative to the official driver for the **Attack Shark X820 Ultra** (also sold as the **AK820 Ultra**). It talks to the keyboard directly over USB HID — wired or through the **2.4G dongle** — and serves the interface from your own PC at `127.0.0.1`: no account, no cloud service, no telemetry and no vendor services.

> [!TIP]
> If you only want to use the app, download the latest release, extract the folder and run `Harmony.exe`. Python is not required.

## Download

**Harmony 1.2.5.** See [release notes](CHANGELOG.md) for changes and validation limits.

<p align="center">
  <a href="https://github.com/Harshit-Patel01/AttackShark-x820-ultra/releases/latest/download/Harmony.zip"><img alt="Download Harmony" src="https://img.shields.io/badge/Download-Harmony%20for%20Windows-2ea44f?style=for-the-badge&logo=windows&logoColor=white"></a>
</p>

- Download `Harmony.zip` from [Releases](https://github.com/Harshit-Patel01/AttackShark-x820-ultra/releases/latest). The link always points at the newest release, and the asset name never changes, so it keeps working after every version.
- Extract the **whole folder**. Do not move `Harmony.exe` away from `_internal`.
- Run `Harmony.exe`. Windows SmartScreen may ask for confirmation because the binary is not signed.

> [!IMPORTANT]
> Harmony **does not update the firmware**. It only configures the keyboard through the HID commands already present in the firmware. If the official driver is open, close it before applying changes.

## Features

| Module | What it does |
| --- | --- |
| **Overview** | Model, firmware, active profile, polling rate, debounce, main/side lighting, HID path, connection mode and keyboard battery percentage (2.4G only). |
| **Lighting** | All firmware effects, brightness (0–4), speed, color, *dazzle* and variant/direction. Every change is written to the keyboard immediately. |
| **Dynamic effects** | Screen color and Music flow, animated by Harmony itself: it captures the screen and the system audio and streams the frames to the keyboard. No service in between, and the effect you left on resumes when Harmony starts again. |
| **Side strip** | Off, Always on, Breath, Neon, Wave and Snake. This model's side strip does not expose native Music flow or Screen color support. |
| **Per-key color** | Editor over the real 80-key layout; Harmony reads the current map, verifies the write and enables the custom colour mode. |
| **Screen** | 128×128 images and GIFs, fit/rotation, 60 frames, shared bounding box, clock and page playback mode. |
| **Keys** | Remap a key, combo or macro per profile/layer, capture a physical key and protect the Fn key. |
| **Macros** | 50 slots of 256 bytes, recording, event editing and verified writes. |
| **Backups** | JSON export/import of profiles and layers, with a verified full restore. |
| **Startup** | One toggle button to start Harmony with Windows (a per-user entry, so it appears in Task Manager → Startup apps) and to remove it again. Harmony starts in the background so the dynamic effects keep running. |
| **Interface** | English-only cream-and-ink design with festival accents, rolling text hover, sharp corners and a local 2D keyboard preview. The running version is shown in the sidebar and in Settings → Information. |

> [!NOTE]
> **Music flow** is audio-driven by Harmony: it captures this PC's system audio (WASAPI loopback) and turns it into the bars the keyboard shows. The **Variant** buttons pick Upright, Separate or **Intersect** (left-to-right bars, the default), and **Speed** sets how quickly the response moves.
>
> **Screen color** mirrors the display: Harmony averages what is on screen and shows that colour on the keyboard.
>
> Both streams are Harmony's own and go straight to the keyboard over HID: there is no service in between, so the official driver does not need to be installed or running.
>
> The keyboard keeps the effect selected, so Harmony picks it up again on the next start (even when it starts without a browser window) and the bars or the colour start moving without clicking anything.
>
> Dynamic streams now retry capture/connection failures in the background, reopen capture and HID after a long scheduling gap such as sleep, and follow changes to the default audio output. Startup retries if the keyboard or audio device is not ready at logon. Overview shows **reconnecting automatically** while recovering. Recovery does not reapply colours, brightness, sleep timers or other keyboard settings. These recovery paths have mocked test coverage; hardware sleep/wake validation is still pending.

## Screenshots

| Lighting | Screen |
| :---: | :---: |
| ![Lighting](docs/screenshots/en/lighting.jpeg) | ![Screen](docs/screenshots/en/screen.jpeg) |

| Keys | Macros |
| :---: | :---: |
| ![Keys](docs/screenshots/en/keys.jpeg) | ![Macros](docs/screenshots/en/macros.jpeg) |

| Settings |
| :---: |
| ![Settings](docs/screenshots/en/settings.jpeg) |

## How it works

```mermaid
flowchart LR
    UI["Web interface<br/>HTML + CSS + JS"] -->|HTTP JSON<br/>127.0.0.1| Server["Python server<br/>butler/server.py"]
    Server -->|HID feature reports<br/>ctypes| KB["X820 Ultra keyboard<br/>USB cable or 2.4G dongle"]
    Server -->|GDI screen + WASAPI audio<br/>dynamic frames| KB
```

- **Backend:** Python + `ctypes` over `hid.dll` / `setupapi.dll`. No Node, Electron or WebHID.
- **Frontend:** plain HTML, CSS and JavaScript served locally.
- **HID:** 64-byte feature reports. Commands and packet layouts are documented in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).
- **Connection:** always direct HID. The same code path serves the USB cable and the **2.4G dongle**: Harmony handles the receiver's handshake itself, with no service in between. **Auto** rescans for a few seconds when the device is absent, **Direct HID** fails immediately. `POST /api/connection` switches between them.
- **Dynamic effects:** `Screen color` and `Music flow` are captured and streamed by Harmony itself. Nothing is delegated to the official driver.
- **No runtime dependencies:** everything runs on the Python standard library and the files in `web/`.

### Device

| Field | Value |
| --- | --- |
| Model | Attack Shark X820 Ultra / AK820 Ultra |
| VID / PID (wired) | `0x3151` / `0x5056` (older firmware `0x5002`) |
| VID / PID (2.4G dongle) | `0x3151` / `0x5052` (or `0x5006`) |
| Device ID | `3461` (`0x0D85`) |
| Screen | 128 × 128, RGB565 |
| Reference firmware | Attack Shark Driver v4 3.2.20 |

## Install from source

Requirements: **Windows 10/11**, Python **3.10+** (tested with 3.15) and the keyboard connected over USB or its 2.4G dongle.

```powershell
git clone https://github.com/Harshit-Patel01/attackShark-x820-ultra
cd openkey
python run.py
```

You can also use the included launchers:

```text
Harmony.bat                 # with console
Harmony (sin consola).vbs   # background
```

The UI is available at `http://127.0.0.1:8737/`. Starting Harmony again while it is running only reopens the window: the instance that is already animating the effects is left alone. Use **Quit Harmony** in the app (or `--replace` on the command line) to restart it.

### Build the `.exe`

```powershell
.\tools\build_exe.ps1
```

The script creates a local `.venv-build`, installs PyInstaller from `requirements-dev.txt` and produces `dist\Harmony\Harmony.exe` as an *onedir* build without a console. Close Harmony before rebuilding.

## Quick usage

<details>
<summary><strong>Lighting</strong></summary>

The tab is split into **Keyboard effects** and **Per-key color**.

- **Effects:** choose a category or an effect chip and adjust color, brightness, speed and variant. There is no Apply button: the keyboard is updated as soon as you pick or release a control, and a popup appears only if the write fails. Picking an effect, moving brightness/speed or toggling *dazzle* keeps the colour the keyboard already has — the colour shown in the form is read back from the keyboard, and only changing the colour itself sends a new one.
- **Brightness** goes from 0 to 4. The firmware has no level 5; the official driver clamps every effect to 4 as well.
- **Variant / direction** is a row of buttons with the firmware options for the current effect (Wave → Right / Left / Down / Up, Music flow → Upright / Separate / Intersect, and so on). Music flow defaults to Intersect.
- **Side strip:** the same controls for the LED strip, with a segmented preview.
- **Side-strip limitation:** the vendor's model-specific layouts for device IDs **3461** and **3922** expose only the six effects above. Music flow and Screen color work on the keys, not the side strip. The first 1.2.5 test build incorrectly exposed generic sync modes; these could read back as selected while the strip stayed frozen. Corrected source rejects those writes and marks stored unsupported modes clearly. Choose a supported Side mode to restore normal strip lighting; Harmony does not automatically overwrite your settings.
- **Dynamic effects:** picking **Screen color** or **Music flow** writes the firmware effect over HID and starts Harmony's own frame stream. There is no Start/Stop button and no external service: Harmony captures the screen or the audio and writes the frames. Picking any other effect stops the stream. If a capture source cannot be opened, the **Dynamic effects** row on Overview shows the reason and the slot stays idle (dim white frame or static bars).
- **Per-key color:** reads the current map, lets you paint over the layout and verifies the read-back before enabling custom mode.

</details>

<details>
<summary><strong>Screen and GIFs</strong></summary>

Drag an image or GIF. Harmony scales it to 128×128, converts it to RGB565 and sends only the rectangle containing non-black pixels.

- **Up to 60 frames and 2 MB.**
- GIFs over 1.5 MB can be compressed or uploaded in full.
- GIFs over 60 frames can be compressed (uniform sampling) or trimmed to the first 60.
- **Keep this page after upload** pins the current page, so the GIF does not jump back to an older image.

</details>

<details>
<summary><strong>Keys, macros and backups</strong></summary>

- Choose a profile and layer, select a key and assign a key, combo or macro.
- **Fn** is protected so the function layer keeps working.
- JSON backups include profiles 0/1 and base/Fn layers; restore writes and verifies them.
- Macros have 50 slots of 256 bytes; record and edit them in **Macros** and assign them from **Keys → Macro**.

</details>

## Status and limitations

- **Battery:** Overview shows the keyboard percentage reported by the 2.4G receiver (`0xF7`, byte 1), refreshed with the existing status reads / Refresh button. Wired mode has no known battery query. Missing, zero or invalid readings show `—`, not a guessed percentage; zero is conservatively treated as unavailable. Battery accuracy and zero-value semantics still need hardware validation.

- Tested against the physical keyboard over USB and through the **2.4G dongle**; **Bluetooth** is not supported.
- Harmony reads the current configuration over both links (profile, report rate, debounce, main and side lighting, key options and sleep timers); over the wireless receiver the only value not reported is the **RF version**.
- **Images and GIFs upload over both links.** The 2.4G receiver confirms the upload differently from the cable (it echoes the start header instead of answering `A5 01`), and Harmony handles both. Wireless uploads are much slower — about 30 seconds per frame, because every data packet keeps the receiver's per-packet handshake — so Harmony warns before starting one and points to the cable, which uploads the same image in a few seconds.
- **Screen color** and **Music flow** are captured and streamed by Harmony itself, so they work without the official driver installed. If a capture source cannot be opened (for example no active audio output for the loopback) the slot stays idle: a dim white frame or static bars, and Overview reports the reason.
- No firmware update or USB recovery path is implemented.
- The **Fn** key has a fixed red charging LED; it is not RGB and cannot be controlled by software.
- The executable is unsigned; SmartScreen may ask for confirmation.

> [!WARNING]
> Do not flash firmware from other keyboards, including the AJAZZ AK820 Pro: it uses a different MCU, bootloader and update format. Harmony does not modify firmware.

## Development

```powershell
# Quick checks
python -m compileall -q butler run.py tools
node --check web\app.js
node tests/test_battery_ui.js
node tests/test_side_lighting_ui.js
python -m unittest discover -s tests -v

# Development server
python run.py --no-browser

# Executable
.\tools\build_exe.ps1
```

### Interface and generated data

- **One stylesheet:** `web/style.css` holds the whole design — cream paper `#fefceb`, ink type `#1d1d1b`, green for active states, yellow for macros, orange for hover, `0px` corners and no gradients. Danger keeps its own red.
- **English only:** all copy lives directly in `web/index.html`, `web/app.js` and the Python backend; there is no i18n layer or theme picker.
- **Generated data:** do not edit `web/layout_ak820.json`, `web/keycodes.json` or `data/*.json` by hand; regenerate them with `tools/`.

### Repository layout

```text
butler/                 Python backend
  core.py               YC3123 protocol, lights, screen, matrix and macros
  capture.py            screen (GDI) and audio (WASAPI loopback) capture
  dynamics.py           Screen color / Music flow frame streams
  hidwin.py             HID through ctypes
  server.py             local HTTP server and JSON API
web/                    interface
  index.html
  style.css
  app.js
  brand/                Harmony logos
  logo.png / logo.ico
data/                   data extracted from the official driver
docs/                   protocol, screenshots and prototypes
tests/                  HID-mocked tests
tools/                  extraction, probing and build scripts
dist/Harmony/           packaged executable (not versioned)
```

The full protocol, checksums and command reference are in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).

## Security

- Everything runs on `127.0.0.1`; nothing is sent to the Internet.
- Harmony does not install drivers or modify the registry.
- HID writes are not automatically retried after a communication failure: reconnect and read the state before trying again.
- The official driver and Harmony share the same feature reports; close the official driver before applying changes.

## License

MIT. See [`LICENSE`](LICENSE).

## Credits

Unofficial personal project. «Attack Shark», «X820 Ultra» and «AK820 Ultra» are trademarks of their respective owners. The protocol was obtained by statically analyzing the installed official app and verifying the keyboard responses; no proprietary driver code is distributed. The preview and local preset were inspired by [OpenKeyboard](https://openkeyboard.abhicracker.com/), which uses different protocols.

Use Harmony at your own risk and keep a backup of your configuration.
