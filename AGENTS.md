# AGENTS.md — Harmony (Attack Shark X820 Ultra)

Read **`HANDOFF.md`** first. It holds the complete state, the architecture, the API, the protocol and the next steps. Then review `README.md` and `docs/PROTOCOL.md`.

## Summary

- Local app: Python backend (`butler/`) + web UI (`web/`). The package keeps the name `butler/` for historical compatibility.
- No Electron, no external dependencies; HID through `ctypes`.
- The keyboard is an Attack Shark X820 Ultra / AK820 Ultra (`VID 0x3151`; PIDs `0x5056` wired, `0x5002` older firmware, `0x5052`/`0x5006` 2.4G dongle; chip YC3123). It works **wired and through the 2.4G dongle**.
- The MVP already works and has been tested against hardware.
- **Dynamic effects:** `Screen color` and `Music flow` are animated by **Harmony itself**. `butler/capture.py` captures the screen (GDI) and the system audio (WASAPI loopback); `butler/dynamics.py` streams the frames the protocol uses: `0x0D` with 42 audio bands (0..6) at ~30 fps and `0x0E` with the mean RGB of a 16×9 screen downsample at ~12 fps. Over the 2.4G dongle each frame is preceded by a channel poke (`0xFE 0x16` for music, `0xFE 0x08` for screen); over the cable the reports go bare. The **Variant** buttons choose Upright, Separate or Intersect (Intersect by default). A restart adopts whatever sync effect the keyboard still has selected (first status read, even with `--no-browser`), so the effect does not need to be picked again. If a capture source cannot be opened the slot stays idle and the **Dynamic effects** row reports why.
- **Connection:** always **direct HID** (`ctypes` → `hid.dll`). The same code path serves the cable (`0x5056`/`0x5002`) and the 2.4G dongle (`0x5052`/`0x5006`); on the receiver Harmony sends the `0xFE 0x40` + `0xF7` handshake itself. `auto` rescans ~4 s before reporting "not found", `direct` fails fast. Selectable on Overview or `POST /api/connection`. There is no service in the path: `iot_manager` and `common_hid_rs` are not used anywhere.
- Applying lighting is automatic: picking an effect or moving a control writes to the keyboard; a notice appears only if it fails. Before writing configuration over HID, Harmony pauses the frame stream and resumes it afterwards.
- Brightness is limited to **0–4**; the firmware does not accept 5 (the official driver clamps it to 4 as well).
- The screen has a **playback mode** (`0x2F`): keep the page or rotate automatically every N seconds. Harmony pins the page after an upload so a GIF does not jump back to an earlier image on its own.
- The packaged version is in `dist\Harmony\Harmony.exe` (onedir, no console). Rebuild with `.\tools\build_exe.ps1`.

## Useful commands

```powershell
cd <repo-path>
python run.py --no-browser          # server in the foreground
python -m compileall -q butler run.py tools
node --check web\app.js
python -m unittest discover -s tests -v
.\tools\build_exe.ps1
Invoke-RestMethod http://127.0.0.1:8737/api/status
```

Current server: `http://127.0.0.1:8737/` (packaged version `dist\Harmony\Harmony.exe`). For development, close the exe and use `python run.py`. If it does not respond:

```powershell
$c = Get-NetTCPConnection -LocalPort 8737 -State Listen -ErrorAction SilentlyContinue
if ($c) { Stop-Process -Id $c.OwningProcess -Force }
Start-Process 'pythonw' -ArgumentList 'run.py' `
  -WorkingDirectory (Get-Location) -WindowStyle Hidden
```

A new instance **reclaims the port** instead of skipping to the next one: if `/api/ping` answers as Harmony, it asks it to close (`POST /api/shutdown`) and, if it does not yield, terminates it; if another program holds the port, it uses the next free port. The single-file build is made with `.\tools\build_exe.ps1 -OneFile`.

## Rules

- **Do not hand-edit** `web/layout_ak820.json`, `web/keycodes.json` or `data/*.json`; they are generated with `tools/`.
- **Ask before** factory reset, overwriting the screen, updating firmware, initializing git or installing global dependencies.
- Keep the **interface in English** and the palette of `web/style.css` (cream paper `#fefceb`, ink `#1d1d1b`, green `#44ca8b` for active states, yellow `#fbeb4e` for macros and highlights, orange `#fe5a2d` for hover and red `#e94325` only for errors and destructive actions), with `0px` corners, no gradients and the rolling text animation on hover. There is no i18n layer or theme picker.
- If you add an API route or a feature, update `README.md`, `HANDOFF.md` and `docs/PROTOCOL.md`.
- The official app may be open; recommend closing it before writing configuration. Harmony captures the screen and the audio itself for the dynamic effects and never needs the official driver or its services.

## Next priorities

1. Test macros (`0x0B`/`0x8B`), key remapping and backup/restore on hardware (cable only for the reads).
2. Validate the 60-frame GIF, the clock sync and the `0x2F` playback/pin buttons on hardware.
3. Music flow: watch for the default audio output changing while the effect runs (the loopback is opened once at start).
4. Partial screen updates and test patterns.
5. UX improvements and tests.
6. Sign `Harmony.exe` if it is distributed.

Done in the 2.4G round: `0xF6 0x0A` arm + `0xFC` fetch make reads work over the receiver; bulk reads (`0x8A`/`0x8B`/`0x8C`) are cable-only; the per-key colour map is one column ahead for the top row (`butler/server.py::_colour_slot`); the image upload is confirmed differently on each link — the receiver never hands over `A5 01`, it echoes our own header, so the header is sent once and the echo is accepted there (cable keeps the strict check).

Implementation details and protocol pitfalls are in `HANDOFF.md` and `docs/PROTOCOL.md`.
