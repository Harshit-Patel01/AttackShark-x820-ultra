# Changelog

## 1.2.5 — 2026-12-27

### Fixed

- Corrected the first test build's unsupported side-strip sync options. The
  model-specific vendor layouts for IDs 3461 and 3922 support only Off, Always on,
  Breath, Neon, Wave and Snake. Generic mode IDs 20..22 are not capability evidence.
- Unsupported side-mode writes are rejected before HID/stream changes. Previously
  stored sync modes are clearly marked unsupported, not reported as working.
- Dynamic capture/adoption follows the main keys only; supported side changes keep
  the main stream running.
- Dynamic effects retry capture/device failures, recover after long scheduling
  gaps such as sleep, and follow default audio-output changes.
- Side-strip help now distinguishes its supported effects from main-key sync.
- A reconnect test now mocks device discovery, avoiding real HID enumeration.

### Added

- Receiver-reported keyboard battery percentage on Overview (2.4G only).
  Missing/invalid/zero readings are treated as unavailable; wired battery querying
  remains unknown.
- Side-strip model-capability research and packet-offset reference.
- Regression coverage for battery display, side-strip packets/routing and recovery.

### Validation status

- Packet/routing/recovery behavior is tested using mocked HID/capture.
- 154 Python tests pass with native HID access blocked; battery/side UI renderer
  tests, JavaScript syntax and Python compilation pass.
- The first `dist\Harmony\Harmony.exe` 1.2.5 test build failed the user's
  side-strip animation test over 2.4G. With user approval, the corrected app was
  rebuilt at the same path and verified offline. It is left stopped.
- Battery accuracy still needs user testing.
- Browser visual testing is pending; the paired browser was offline.
- Published with user approval; no claim of new side-strip sync support is made.

## 1.2.4 — Previous published baseline

- Lighting colour read-back and keeping the keyboard's colour across effect changes.
