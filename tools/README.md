# Development tools

These scripts are not needed to use Harmony. They are used to regenerate the data the app uses from the installed official driver.

- `extract_vendor_data.js` — reads the unpacked renderer of the official driver and extracts:
  - `data/keymap.json` (driver keycode table).
  - `data/layout.json` (geometry of the `Common80_SG9045` layout).
  - `data/default_matrix.json` (default matrix of the X820 Ultra model).
- `build_layout.py` — combines the previous data with the keycode table and generates `web/layout_ak820.json`.
- `build_keycodes.py` — generates `web/keycodes.json` with the grouped remap targets.
- `probe_hid.py` — enumerates the HID *collections* and shows VID/PID, usage page, report sizes.
- `hidctl.py` — mini low-level client to read commands from the keyboard (useful for debugging).
- `make_icon.ps1` — regenerates `web/logo.png` and `web/logo.ico` from `logo.png`.

## Regenerate

```powershell
node tools/extract_vendor_data.js
python tools/build_layout.py
python tools/build_keycodes.py
```

The Node script assumes the official driver is at:

```
C:\Users\<user>\AppData\Local\Programs\Attack Shark Driver v4\resources\app\dist\js
```

If your installation is at another path, change `root` at the top of `extract_vendor_data.js`.

## Build the .exe

`build_exe.ps1` creates a local `.venv-build` virtual environment, installs PyInstaller there (not globally) and produces the executable in `dist\Harmony\`:

```powershell
.\tools\build_exe.ps1
```

The build is **onedir** and without a console. It includes `web/` and `data/`, uses `web/logo.ico` and resolves paths with `sys._MEIPASS` when running packaged. Do not move only `Harmony.exe`: the `_internal` folder must stay next to it. **Do not use `build\Harmony\Harmony.exe`**: it is an intermediate stub and fails with “Failed to load Python DLL”; the script deletes it when finished. The correct executable is `dist\Harmony\Harmony.exe`. Close Harmony before rebuilding. The script creates `.venv-build` and installs PyInstaller from `requirements-dev.txt`; it was tested with Python 3.15.

## Quick probe

```powershell
python tools/probe_hid.py
python tools/hidctl.py
```

`hidctl.py` requires the keyboard connected over USB and the same vendor *collection* (`usage_page=0xFFFF`, `usage=2`).
