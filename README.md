<p align="center">
  <img src="web/logo.png" width="112" alt="Harmony">
</p>

<h1 align="center">Harmony</h1>

<p align="center">
  <strong>A local control center for the Attack Shark X820 Ultra / AK820 Ultra</strong><br>
  No Electron · No cloud · No telemetry · Direct USB HID
</p>

<p align="center">
  <a href="https://github.com/kaiizu/openkey/releases/latest"><img alt="Release" src="https://img.shields.io/badge/release-v1.2.1-2ea44f?style=flat-square"></a>
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%2F11-0078D4?style=flat-square&logo=windows&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="UI" src="https://img.shields.io/badge/UI-vanilla%20JS-F7DF1E?style=flat-square&logo=javascript&logoColor=black">
  <img alt="License" src="https://img.shields.io/github/license/kaiizu/openkey?style=flat-square">
</p>



Harmony is a lightweight, local alternative to the official driver for the **Attack Shark X820 Ultra** (also sold as the **AK820 Ultra**). It talks to the keyboard directly over USB HID and serves the interface from your own PC at `127.0.0.1`: no account, no cloud service, no telemetry and no background workers.

> [!TIP]
> If you only want to use the app, download the latest release, extract the folder and run `Harmony.exe`. Python is not required.

## Download

<p align="center">
  <a href="https://github.com/kaiizu/openkey/releases/latest"><img alt="Download Harmony" src="https://img.shields.io/badge/Download-Harmony%20for%20Windows-2ea44f?style=for-the-badge&logo=windows&logoColor=white"></a>
</p>

- Download `Harmony-1.2.1-win64.zip` from [Releases](https://github.com/kaiizu/openkey/releases/latest).
- Extract the **whole folder**. Do not move `Harmony.exe` away from `_internal`.
- Run `Harmony.exe`. Windows SmartScreen may ask for confirmation because the binary is not signed.

> [!IMPORTANT]
> Harmony **does not update the firmware**. It only configures the keyboard through the HID commands already present in the firmware. If the official driver is open, close it before applying changes.

## Features

| Module | What it does |
| --- | --- |
| **Overview** | Model, firmware, active profile, polling rate, debounce, main/side lighting and HID path. |
| **Lighting** | All firmware effects, brightness (0–4), speed, color, *dazzle* and variant/direction. Every change is written to the keyboard immediately. |
| **Dynamic effects** | Screen color and Music flow. Harmony writes the firmware slot and starts the local `iot_manager` service of the official driver; picking another effect stops it. Without the service the slot stays idle (dim white frame or static bars). |
| **Per-key color** | Editor over the real 80-key layout, with read-before-write validation and `LightUserPicture` activation. |
| **Screen** | 128×128 images and GIFs, fit/rotation, 60 frames, shared bounding box, clock and page playback mode. |
| **Keys** | Remap a key, combo or macro per profile/layer, capture a physical key and protect the Fn key. |
| **Macros** | 50 slots of 256 bytes, recording, event editing and verified writes with `0x0B`. |
| **Backups** | JSON export/import of profiles and layers, with a verified full restore. |
| **Interface** | English-only cream-and-ink design with festival accents, rolling text hover, sharp corners and a local 2D keyboard preview. |

> [!NOTE]
> **Music flow** is audio-driven: Harmony starts the local `iot_manager` service (part of the official driver) and the keyboard reacts to the PC audio. The **Variant** buttons pick Upright, Separate or **Intersect** (left-to-right bars, the default).
>
> **Screen color** is host-driven too: with `iot_manager` running it mirrors the display; without it the firmware shows a dim white frame. Harmony does not capture the screen or the audio itself.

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
    Server -->|HID feature reports<br/>ctypes| KB["X820 Ultra keyboard"]
    Server -->|gRPC-Web<br/>127.0.0.1:6015| IOT["iot_manager<br/>official driver service"]
    IOT -->|0x0F frames| KB
```

- **Backend:** Python + `ctypes` over `hid.dll` / `setupapi.dll`. No Node, Electron or WebHID.
- **Frontend:** plain HTML, CSS and JavaScript served locally.
- **HID:** 64-byte feature reports. Commands and packet layouts are documented in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).
- **Dynamic effects:** `Screen color` and `Music flow` are fed by the local `iot_manager` service that ships with the official driver. Harmony starts and stops it over gRPC-Web and performs no screen or audio capture of its own.
- **No runtime dependencies:** everything runs on the Python standard library and the files in `web/`.

### Device

| Field | Value |
| --- | --- |
| Model | Attack Shark X820 Ultra / AK820 Ultra |
| VID / PID (wired) | `0x3151` / `0x5056` (older firmware `0x5002`) |
| VID / PID (2.4G dongle) | `0x3151` / `0x5052` |
| Device ID | `3461` (`0x0D85`) |
| Screen | 128 × 128, RGB565 |
| Reference firmware | Attack Shark Driver v4 3.2.20 |

## Install from source

Requirements: **Windows 10/11**, Python **3.10+** (tested with 3.15) and the keyboard connected over USB.

```powershell
git clone https://github.com/kaiizu/openkey.git
cd openkey
python run.py
```

You can also use the included launchers:

```text
Harmony.bat                 # with console
Harmony (sin consola).vbs   # background
```

The UI is available at `http://127.0.0.1:8737/`. If the port is busy, the next instance uses the next free port.

### Build the `.exe`

```powershell
.\tools\build_exe.ps1
```

The script creates a local `.venv-build`, installs PyInstaller from `requirements-dev.txt` and produces `dist\Harmony\Harmony.exe` as an *onedir* build without a console. Close Harmony before rebuilding.

## Quick usage

<details>
<summary><strong>Lighting</strong></summary>

The tab is split into **Keyboard effects** and **Per-key color**.

- **Effects:** choose a category or an effect chip and adjust color, brightness, speed and variant. There is no Apply button: the keyboard is updated as soon as you pick or release a control, and a popup appears only if the write fails.
- **Brightness** goes from 0 to 4. The firmware has no level 5; the official driver clamps every effect to 4 as well.
- **Variant / direction** is a row of buttons with the firmware options for the current effect (Wave → Right / Left / Down / Up, Music flow → Upright / Separate / Intersect, and so on). Music flow defaults to Intersect.
- **Side strip:** the same controls for the LED strip, with a segmented preview.
- **Dynamic effects:** picking **Screen color** or **Music flow** writes the firmware effect over HID and, at the same time, starts the matching feature in the local `iot_manager` service of the official driver. There is no Start/Stop button and no capture inside Harmony; picking any other effect stops the service. If `iot_manager` is not running, **Screen color** shows a dim white frame and **Music flow** shows static bars, and the **Dynamic effects** card reads *Not connected* with the error text.
- **Per-key color:** reads the current map, lets you paint over the layout and verifies the read-back before enabling custom mode.

</details>

<details>
<summary><strong>Screen and GIFs</strong></summary>

Drag an image or GIF. Harmony scales it to 128×128, converts it to RGB565 and sends only the rectangle containing non-black pixels.

- **Up to 60 frames and 2 MB.**
- GIFs over 1.5 MB can be compressed or uploaded in full.
- GIFs over 60 frames can be compressed (uniform sampling) or trimmed to the first 60.
- **Keep this page after upload** pins the page with `0x2F`, so the GIF does not jump back to an older image.

</details>

<details>
<summary><strong>Keys, macros and backups</strong></summary>

- Choose a profile and layer, select a key and assign a key, combo or macro.
- **Fn** is protected so the function layer keeps working.
- JSON backups include profiles 0/1 and base/Fn layers; restore writes and verifies them.
- Macros have 50 slots of 256 bytes and are stored with `0x0B`; assign them from **Keys → Macro**.

</details>

## Status and limitations

- Tested against the physical keyboard over USB and through the **2.4G dongle** (`0x3151` / `0x5052`); **Bluetooth** is not supported.
- **Screen color** and **Music flow** need the local `iot_manager` service (installed with the official driver and running). Without it the firmware slots stay idle: a dim white frame or static bars. Harmony itself performs no screen or audio capture.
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
  iot_manager.py        gRPC-Web bridge to the official driver's local service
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
