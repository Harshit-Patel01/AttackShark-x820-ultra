# UI review checklist

Saved while restyling. Run through this once the UI is open in a browser.

## Palette

| Token | Value | Used for |
| --- | --- | --- |
| `--paper` | `#fefceb` | Page and card background (cream) |
| `--ink` | `#1d1d1b` | Type, active nav, primary buttons, dark stages |
| `--green` | `#44ca8b` | Connected state, changed keys, primary hover |
| `--yellow` | `#fbeb4e` | Macro keys and their legend dot |
| `--orange` | `#fe5a2d` | Hover borders, focus rings, selection, selected keys |
| `--orange-ink` | `#cf3f12` | Hover type, darkened so small labels stay legible on cream |
| `--red` | `#e94325` | Error and danger borders, fills, destructive hover |
| `--red-ink` | `#c8321a` | Danger labels, darkened for small text |

Rules that still hold: `0px` corners, 1px hairlines, no gradients, no shadows other than the
solid offset block behind the hero keyboard.

## Motion

- Nav labels and the four quick-action titles roll letter by letter on hover
  (`data-roll` in `web/index.html`, `initTextRoll()` in `web/app.js`).
- Reduced motion disables every transition and animation.
- Arrow in quick actions shifts up-right; refresh icon rotates 90°.

## Visual checks

- [ ] Overview: hero dot grid is subtle at 10% ink; green offset block behind the keyboard.
- [ ] Overview: stat row, device status and quick actions are readable on cream.
- [ ] Lighting: two sub-tabs only (Keyboard effects, Color per key).
- [ ] Lighting: picking an effect applies it with no Apply button; a read-back flash tints the raw dump green.
- [ ] Lighting: Music flow defaults to Variant 2 = Intersect; the note names Upright / Separate / Intersect.
- [ ] Lighting: every effect has a preview (wave, ripple, rain, snake, cover, sine, kaleido, line, laser, circle, dazzle, meteor, press, music, screen, train, fireworks, picture, off).
- [ ] Lighting: the side strip preview is segmented and animates with the side mode.
- [ ] Lighting: brightness stops at 4 and the label reads `/ 4`.
- [ ] Lighting: Variant is a row of buttons (Wave → Right/Left/Down/Up; Music flow → Upright/Separate/Intersect).
- [ ] Lighting: the **Dynamic effects** card shows the `iot_manager` pill — `Not connected`, `Ready`, `Screen color live` or `Music flow live` — plus the error text when a start fails.
- [ ] Lighting: picking **Screen color** or **Music flow** starts the service automatically and picking any other effect stops it; there is no Start/Stop button.
- [ ] Window/tab icon is the Harmony H (favicon URLs carry `?v=3`); title reads `Harmony · X820 Ultra`.
- [ ] Screen: canvas placeholder grid is visible on the ink stage.
- [ ] Keys: default caps are dark on cream; changed = green, macro = yellow, selected = orange.
- [ ] Keys: the Fn row stays dimmer but still legible.
- [ ] Macros: selected slot is ink, hover is green tint; event list sits on `panel-3`.
- [ ] Settings: danger zone stays red; segmented controls invert on active.
- [ ] Dialogs and toasts: cream panels, green/red left border, backdrop dims the page.
- [ ] Hover: nav, quick actions, ghost/secondary/primary buttons all animate without layout shift.
- [ ] Narrow window (≤960px): nav bar scrolls horizontally, labels do not clip mid-roll.
- [ ] Offline: Keys page shows "Connect the keyboard to load the layout" instead of an empty card.

## Files touched in this pass

- `web/style.css` — palette, motion layer, preview families and segmented side strip.
- `web/index.html` — `data-roll` hooks, footer copy removed, Music and Water-drop views removed, auto-apply controls, brightness `/ 4`, option labels, Dynamic effects card, new title and versioned icons.
- `web/app.js` — `initTextRoll()`, auto-apply lighting, full preview mapping, option names, Music/ripple code removed, variant buttons and the `iot_manager` pill.
- `butler/server.py`, `butler/core.py` — music/ripple routes removed, brightness clamped to 4, Spanish messages translated, auto start/stop of `iot_manager` on the dynamic effects.
- `butler/iot_manager.py` — gRPC-Web bridge to the official driver's local service (session stream, device filter, `ControlFeature` / `ControlDeviceLight`).
- `AGENTS.md`, `README.md`, `HANDOFF.md`, `docs/PROTOCOL.md` — current behaviour and `iot_manager` notes.

## Known trade-offs

- `.brand-logo` no longer uses `grayscale(1)`; the mark shows its own warm red.
- Stage surfaces (keyboard, screen, per-key editor, side strip) stay ink-dark on purpose so the
  lighting previews look like photographs on paper rather than tinted UI chrome.
- The roll splits labels into per-character spans, so `aria-label` carries the readable name.
- Previews are opacity/filter animations only: they approximate direction and rhythm, not the
  exact firmware output.
- Screen color and Music flow previews glow on purpose, but the keyboard itself stays idle
  without the official `iot_manager` stream.
