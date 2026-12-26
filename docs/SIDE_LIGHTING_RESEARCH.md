# Side-strip dynamic lighting research

Research date: 2026-12-27. **Corrected after the user's failed hardware test.**

## Current conclusion

The first 1.2.5 test build did **not** make the side strip animate. Its generic
driver mode table was mistakenly treated as a supported-feature list.

With explicit permission for read-only checks, the running app reported:

- Harmony 1.2.5, receiver PID `5052`, keyboard **device ID 3922**, USB version 264.
- Main raw: `87 15 03 04 00 ff 44 00 00` (Screen color).
- Side raw: `88 15 02 04 00 d6 d4 8f 00` (stored mode 21).
- Main screen stream healthy at 12 fps after the read; the user reported the
  side strip stuck at its previous colour.

Mode 21 being readable does **not** demonstrate side rendering support.
No settings, images or firmware were written during these checks; Harmony was
not stopped or restarted.

## Model-specific online evidence

The live v4 driver, unlike the generic base-class table, explicitly lists
per-model lighting capabilities:

- Page: <https://qmk.top/v4/>
- Bundle: <https://qmk.top/v4/js/index.2c52dd80.js>
- SHA-256: `0c3f4ccd2e4c5ddf190c6264900b20250b8458d3af3339610dc63fef9d0e1f2e`.
- Catalogue: <https://qmk.top/v4/supported-devices.json>.
- Static inspection only; downloaded code was not executed.

In the UTF-8-decoded bundle:

| Device | Model class | Main layout | Side layout | Character offset |
| --- | --- | --- | --- | --- |
| 3461 | `yc3123_sg_sg9045_b_3m_1k_rgb_kb` | `b` | `Y` | 1,041,038 |
| **3922 (user's keyboard)** | `ry6602_sg_sg9045_c_3m_1k_rgb_kb` | `Qi` | `ei` | 1,111,538 |

Side layout `Y` is defined around character 652,930 and `ei` around 653,238.
**Both contain only Wave, Snake, Off, Always on, Breath and Neon.**
Main layout `Qi` (around 635,209) includes Music flow and Screen color.
This is why tracing only an inherited generic protocol table was insufficient.
There is no evidence here of a missing LED-position offset that enables strip sync.

## Corrective implementation

- Expose/write only supported side IDs **0..5**.
- Reject side Music/Screen requests before HID, capture or cached-state changes.
- Decode previously stored 20/21/22 as unsupported diagnostic values
  (`sideLight.supported=false`), not selectable effects.
- Show unsupported stored values explicitly in the UI; do not silently replace
  them or automatically write a restoration setting.
- Only the main-key selection starts/adopts dynamic capture. An unsupported
  stored side mode must not override main Screen color or keep startup polling.
- Changing a supported side effect preserves any main-key stream.
- Retain normal side brightness, colour and non-inverted speed behavior.

Choose a supported Side mode manually to restore the strip. With user approval,
the first test build was stopped through `/api/shutdown` and the corrected 1.2.5
rebuilt at `dist\Harmony\Harmony.exe`. Its embedded version, supported-mode table,
rejection guard and bundled UI were verified offline. It is left stopped.
No lighting settings were changed. The user subsequently authorized committing,
pushing and publishing the corrected build; the failed sync hypothesis is not
being released as a supported feature.
Corrective-source checks: all 154 Python tests pass with native HID access blocked,
both JavaScript renderer suites pass, and syntax/compilation/diff checks pass.
This validates rejection/display behavior, not side-strip dynamic rendering.

## Can software-driven sync be added later?

Possibly, but no safe volatile side-stream command has been verified. Repeatedly
sending `0x08` configuration packets at animation rate might write persistent
settings, and is **not** an acceptable unverified workaround. Native sync should
not be advertised without model/firmware-specific evidence and a real hardware
test. Future work would need a known RAM-only path or a vendor trace that actually
animates the strip—not a random mode scan or firmware change.

<details>
<summary>Earlier hypothesis and failed test-build history — superseded, not usage instructions</summary>

The following records the initial inference. Its side-sync support claims and
hardware checklist are **not current recommendations**.

## Findings

Harmony already had the shared audio/screen stream and a side-strip Music flow
choice. The side mode table incorrectly assumed consecutive IDs and sent **6**
for Music flow. It also omitted Screen color. The vendor's actual table is sparse:

| Firmware ID | Hex | Mode |
| --- | --- | --- |
| 0–5 | 00–05 | Off, Always on, Breath, Neon, Wave, Snake |
| 20 | 14 | Music 3 (legacy; hidden in Harmony's UI) |
| 21 | 15 | Screen color |
| 22 | 16 | Music flow |

The correction is at the **mode byte**, not a per-LED position offset. The existing
top-row per-key colour-map offset is unrelated to the side strip.

## Primary online source

- Entry page: <https://qmk.top/>
- Bundle linked by that page: <https://qmk.top/js/index.BF4OrFlC.js>
- Downloaded size: 11,081,402 bytes.
- SHA-256: `2c0e3aa32a28e61d4481c38a65a2d5edba28b1cafd767d1d0ce18b120f4af13b`.
- Downloaded for read-only static inspection; vendor JavaScript was **not executed**
  or added to this repository.
- Temporary research copy:
  `C:\Users\Harsh\AppData\Local\Temp\opencode\qmk-index-BF4OrFlC.js`.

The installed official driver was not found at the documented local path. General
web search was unavailable and the product page returned HTTP 429. The successfully
retrieved driver bundle is more useful protocol evidence than marketing descriptions;
no unsupported forum claims are used here.

### Trace to this model

The export `Yc3123_sg_sg9045_b_3m_1k_rgb_kb` resolves to class `sq0`.
Its inheritance chain in this bundle is:

`sq0 → G0 → H → My → ae → A$ → Ry`.

`A$` defines `SIDE_LIGUT_LIST`, `getSideLightSetting` and `setSideLightSetting`.
The intervening classes do not override that table or setter. This links the
mapping to the same model class already documented in `PROTOCOL.md`, rather than
assuming that another keyboard's protocol works here.

Useful **zero-based character offsets in UTF-8-decoded text** (not HID offsets,
and not stable across new bundle builds):

| Symbol | Character offset |
| --- | --- |
| Shared source resolver `Vg` (music before screen) | around 1,009,200 |
| `A$` class | 1,026,420 |
| `SIDE_LIGUT_LIST` | 1,028,291 |
| `setSideLightSetting` | 1,029,080 |
| `ae` class | 1,033,582 |
| `My` class | 1,067,987 |
| `H` class expression | 1,075,860 |
| `G0` class | 3,562,432 |
| `sq0` target class | 6,622,811 |
| Named target export | around 6,626,274 |

Search the symbol names as well as the offsets. Static inheritance supports the
intended protocol, but cannot prove that every firmware revision implements it.

## Packet layout and offsets

Offsets below are zero-based **payload offsets after removing HID report ID 0**.
Add one for the corresponding byte in the complete 65-byte Windows report.

| Payload byte | Side-setting meaning |
| --- | --- |
| 0 | `0x08` write / `0x88` read |
| 1 | Sparse firmware mode ID |
| 2 | Speed 0–4, **not** `4 - speed` |
| 3 | Brightness 0–4 |
| 4 | High nibble = variant; low nibble = flags |
| 5, 6, 7 | R, G, B |
| 8 | Bit8 checksum: `255 - (sum(payload[0:8]) & 255)` |

Music flags: `(variant << 4) | (0 if dazzle else 4)`.
Screen color flags: **0**, regardless of supplied variant or dazzle.
Neon keeps flag **8**.

Examples, omitting padding and checksum:

```text
08 16 02 04 24 RR GG BB   Music flow, speed 2, brightness 4, Intersect, no dazzle
08 15 02 04 00 RR GG BB   Screen color (RGB comes from subsequent stream frames)
```

No separate strip-address field was found in these commands. The current
implementation selects the side sync slot, then uses the existing frame stream:

- Audio: `0x0D`, 42 levels; receiver channel poke `0xFE 0x16`.
- Screen: `0x0E`, one RGB triple; receiver channel poke `0xFE 0x08`.
- The channel poke `0x16` and mode ID `0x16` happen to match; they are different
  fields in different reports and must not be conflated.
- Cable reports need no receiver channel poke.

No per-frame `0x08` configuration writes, new undocumented mode guesses, or firmware
changes are needed. The interpretation that the selected strip mode consumes the
same frames remains to be confirmed on hardware.

## Shared-source behavior

The vendor's `Vg(main, side)` resolver chooses music if **either** zone has a music
mode, otherwise screen if either has Screen color. Harmony has one worker and now
uses the same priority for both setters and startup adoption.

Consequences:

- Side-only sync should work with static main lighting, without changing the keys.
- Selecting the same sync source on both zones uses one capture stream.
- Music on one zone plus screen on the other does **not** create two independent
  sources. Music wins; the screen-colour zone may stay on a frozen/idle frame.
- Changing one zone to static must not stop the other zone's sync.
- Matching sources use the main zone's speed for host smoothing; side-only music
  uses the side zone's speed. This deterministic speed policy is Harmony's own.
- Harmony must remain running. These effects use local screen/WASAPI capture and
  direct HID; internet was used only for research.

## Tests and hardware checklist

Automated tests cover sparse IDs, unchanged static IDs, music/screen flags, Bit8
checksum, non-inverted side speed, malformed replies, actual API metadata, side-only
stream startup, source priority, preserving the other zone and restart adoption.
The JavaScript test exercises the real preview/note renderer using a fake DOM.
Existing tests cover streamed packet layouts and cable/dongle channel pokes.

Run:

```powershell
python -m unittest discover -s tests -v
node tests/test_side_lighting_ui.js
node tests/test_battery_ui.js
node --check web/app.js
python -m compileall -q butler run.py tools
```

**Not yet confirmed:** actual side-strip animation, brightness/variant behavior,
mode persistence, and cable versus receiver behavior on the user's firmware.
Visual browser testing was unavailable because the paired browser was offline.
No physical keyboard test commands were sent during this work.
All 154 Python tests passed with native HID access blocked, along with both
JavaScript renderer suites, syntax checks and compilation. At the user's request,
the old app was shut down and `dist\Harmony\Harmony.exe` rebuilt as **1.2.5**.
The new app was not launched; embedded code/UI were verified offline.

User validation (close the official driver first):

1. Note the current main/side settings so you can restore them afterward.
2. On USB, keep main lighting static. Select Side mode → Music flow, brightness
   above zero. Play your own audio and confirm the strip responds; pause it and
   check that the bars decay. Confirm main lighting was not changed.
3. Select Side mode → Screen color. Compare full-screen red, green and blue
   images to the strip colour; this can also reveal an RGB-order issue.
4. Select matching Music flow, then matching Screen color on both zones.
5. Set one zone static and verify the other keeps streaming.
6. Check the documented music-priority behavior for mixed sources.
7. Quit/reopen Harmony and confirm saved side-only sync is adopted.
8. Repeat the core checks over the 2.4G receiver.
9. Restore the original lighting settings. Do not reset, flash firmware or upload
   a keyboard-screen image for this test.

Only mark the feature hardware-verified after these observations. Do not commit
until the user explicitly approves.

</details>
