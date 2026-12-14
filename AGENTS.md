# AGENTS.md — Harmony (Attack Shark X820 Ultra)

Read **`HANDOFF.md`** first. It holds the complete state, the architecture, the API, the protocol and the next steps. Then review `README.md` and `docs/PROTOCOL.md`.

## Summary

- Local app: Python backend (`butler/`) + web UI (`web/`). The package keeps the name `butler/` for historical compatibility.
- No Electron, no external dependencies; HID through `ctypes`.
- The keyboard is an Attack Shark X820 Ultra / AK820 Ultra (`VID 0x3151`; PIDs `0x5056` wired, `0x5002` older firmware, `0x5052`/`0x5006` 2.4G dongle; chip YC3123). It works **wired and through the 2.4G dongle**.
- The MVP already works and has been tested against hardware.
- **Dynamic effects:** `Screen color` and `Music flow` are fed by the local `iot_manager` service of the official driver (`butler/iot_manager.py`, gRPC-Web on `127.0.0.1:6015`, `Origin: https://qmk.top`). On picking one, Harmony writes the effect over HID and starts the feature in `iot_manager`; any other effect stops it. `Music flow` reacts to the PC audio and the **Variant** buttons choose Upright, Separate or Intersect (Intersect by default). Harmony **does not capture screen or audio**.
- **`iot_manager` services (autonomous):** Harmony starts by itself the *worker* each effect needs with the official `ControlService` RPC (`RHYTHM` :3839, `SCREEN_CAPTURE` :3840, `SYSTEM_INFO` :3850, `KEYBOARD_MONITOR` :3834, `COMMON_HID` :3838) and, if needed, `iot_manager_rs.exe` itself from `C:\Program Files\iot_manager`. The watcher checks it every few seconds while the effect is active. There is no need to open qmk.top or the official app. Diagnostics: `GET /api/iot` or `status.iotManager.services`; the startup console lists any missing *workers*.
- Applying lighting is automatic: picking an effect or moving a control writes to the keyboard; a notice appears only if it fails. Before writing configuration over HID, Harmony pauses the `iot_manager` stream and resumes it afterwards.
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
- The official app may be open; recommend closing it before writing configuration. Harmony uses the official driver's `iot_manager` only for the dynamic effects; without it the rest of the app works the same.

## Next priorities

1. Validate the `iot_manager` bridge on hardware (`Screen color` and `Music flow`) over cable and over the 2.4G dongle.
2. Test macros (`0x0B`/`0x8B`) and keymap restoration on hardware.
3. Validate the 60-frame GIF and the `0x2F` playback mode on hardware.
4. Partial screen updates and test patterns.
5. UX improvements and tests.
6. Sign `Harmony.exe` if it is distributed.

Implementation details and protocol pitfalls are in `HANDOFF.md` and `docs/PROTOCOL.md`.
