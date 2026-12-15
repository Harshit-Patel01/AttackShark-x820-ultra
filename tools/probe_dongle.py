"""Read-only diagnostics for the 2.4G dongle transport.

Harmony talks to the receiver's vendor collection (``MI_02``, usage page
``0xFFFF``) and wraps every keyboard report in a handshake: ``0xFE 0x40`` readies
the channel, ``0xF7`` reports readiness and ``0xFC`` fetches a queued reply. Reads
over the receiver only work while the frame stream is stopped and only when the
reply is handed back directly; see the notes in this file.

This script ONLY reads state. It must never send ``0xA5``: the start header looks
harmless because it carries no pixels, but the keyboard acts on it immediately and
**clears the screen**, so there is no way to probe the image handshake without
destroying what is on the display. Any such test has to be a real upload that the
user has agreed to.

Usage:
    python tools/probe_dongle.py
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from butler import core  # noqa: E402
from butler.core import DONGLE_CHANNEL_MUSIC, DONGLE_PIDS, Keyboard  # noqa: E402
from butler.hidwin import enumerate_hid  # noqa: E402


def hexs(data: bytes, n: int = 16) -> str:
    return " ".join(f"{b:02X}" for b in data[:n]) + (" …" if len(data) > n else "")


def find_dongle():
    """Return the receiver's vendor lighting collection, preferring MI_02."""
    candidates = [d for d in enumerate_hid()
                  if d.pid in DONGLE_PIDS and d.usage_page == 0xFFFF and d.usage == 2]
    for d in candidates:
        if "&MI_02" in d.path.upper():
            return d
    return candidates[0] if candidates else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()

    info = find_dongle()
    if info is None:
        print("No 2.4G receiver found (PIDs " +
              ", ".join(f"0x{p:04X}" for p in sorted(DONGLE_PIDS)) +
              "). Plug the dongle in, press a key to wake it and retry.")
        return 1

    print(f"receiver      : {info.product!r}  pid=0x{info.pid:04X}")
    print(f"path          : {info.path}\n")

    kb = Keyboard(info=info)
    print(f"dongle flag   : {kb.dongle}   _dongle_on={kb._dongle_on}\n")

    # --- 1. the raw handshake, step by step -------------------------------
    print("1. raw handshake")
    kb._raw_send((core.DONGLE_CMD_POKE, core.DONGLE_POKE_ARG))   # 0xFE 0x40
    time.sleep(0.05)
    for i in range(3):
        kb._raw_send((core.DONGLE_CMD_STATUS,))                  # 0xF7
        time.sleep(0.01)
        frame = kb._raw_read()
        print(f"   0xF7 #{i + 1} -> {hexs(frame)}"
              f"   canRead={frame[0] if frame else '-'}"
              f" canSend={frame[5] if len(frame) > 5 else '-'}")
    kb._raw_send(core.DONGLE_CMD_ARM)                            # 0xF6 0x0A
    time.sleep(0.03)
    for i in range(3):
        kb._raw_send((core.DONGLE_CMD_STATUS,))
        time.sleep(0.01)
        frame = kb._raw_read()
        print(f"   armed 0xF7 #{i + 1} -> {hexs(frame)}"
              f"   canRead={frame[0] if frame else '-'}"
              f" canSend={frame[5] if len(frame) > 5 else '-'}")

    # --- 2. the probe the library caches ----------------------------------
    print("\n2. Keyboard._dongle_probe()")
    kb._raw_send((core.DONGLE_CMD_POKE, core.DONGLE_POKE_ARG))
    probe = kb._dongle_probe()
    print(f"   -> {probe}   (_dongle_on={kb._dongle_on})")
    if not probe:
        print("   !! the probe failed: every read then falls back to the plain")
        print("      feature read, which can only return the receiver's status")
        print("      frame — 0xA5 01 and 0x87 replies can never be seen.")

    # --- 3. normal reads through the library ------------------------------
    print("\n3. reads through the library (these need the 0xFC fetch)")
    for name, fn in (("identity 0x8F", lambda: kb.cmd([0x8F], expect=0x8F, retries=0)),
                     ("lighting 0x87", kb.get_light),
                     ("side light 0x88", kb.get_side_light),
                     ("profile 0x84", lambda: kb.cmd([0x84], expect=0x84, retries=0))):
        try:
            result = fn()
            if isinstance(result, dict):
                print(f"   {name:16} -> {result.get('mode')} (parsed)")
            else:
                print(f"   {name:16} -> {hexs(result)}")
        except Exception as exc:  # noqa: BLE001
            print(f"   {name:16} -> FAILED: {exc}")

    # --- 4. the image handshake is deliberately NOT probed ----------------
    # `0xA5` is acted on by the keyboard the moment it arrives: it clears the
    # screen and waits for pixels. Sending it "just to see the reply" wipes the
    # display, so this tool never does it. The evidence we gathered while the
    # stream was stopped (2026-12-15): the receiver reports canRead=1 once and
    # `0xFC` hands back an echo of our own header (`A5 00 01 00 00 80 00 D9`)
    # instead of the keyboard's `A5 01`, which is why `_screen_start` can never
    # confirm an upload over 2.4G.
    print("\n4. image handshake (0xA5) not probed: it clears the screen by design.")

    kb.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
