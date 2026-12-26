"""Dynamic effect tests (Screen color / Music flow).

The two sync slots are written straight to the keyboard as 64-byte feature
reports (``0x0D`` for the 42 audio bands, ``0x0E`` for the screen colour). The
expected layouts in these tests are byte-for-byte captures of the official
driver's stack, so they pin the protocol down without needing hardware.
"""
import math
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from butler import core
from butler.core import (CMD_MUSIC_FLOW, CMD_SCREEN_COLOR, DONGLE_CHANNEL_MUSIC,
                         DONGLE_CHANNEL_SCREEN, MUSIC_BANDS, Keyboard,
                         encode_music_flow, encode_screen_color)
from butler.dynamics import (EffectsEngine, EffectsUnavailable, MusicWorker,
                             ScreenWorker, _decimate)
from butler.hidwin import HidDeviceInfo

# --- captured frames (wire bytes, report ID first) ---------------------------
# Music flow over the cable, t=0.010 s: checksum F2 at index 8, one level per
# byte from index 9 (42 of them).
WIRE_MUSIC_CABLE = bytes.fromhex(
    "00 0d 00 00 00 00 00 00 f2 01 06 06 06 06 06 06 06 06 06 06 03 01 02 03 05 "
    "06 06 06 06 04 04 01 01 00 00 01 02 03 02 02 00 00 00 00 00 00 00 00 00 03 "
    "05 00 00 00 00 00 00 00 00 00 00 00 00 00 00".replace(" ", ""))
# Music flow behind the 2.4G dongle, t=200.018 s: 21 packed bytes from index 2.
WIRE_MUSIC_DONGLE = bytes.fromhex(
    "00 0d 43 65 66 66 46 55 43 66 56 55 45 11 33 32 12 13 01 00 00 20 65 00 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00".replace(" ", ""))
# Screen color behind the dongle, t=290.775 s.
WIRE_SCREEN = bytes.fromhex(
    "00 0e 95 1c 20 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00".replace(" ", ""))


def _levels_from_cable(wire: bytes) -> list[int]:
    return list(wire[9:9 + MUSIC_BANDS])


def _levels_from_dongle(wire: bytes) -> list[int]:
    out: list[int] = []
    for byte in wire[2:2 + MUSIC_BANDS // 2]:
        out += [byte >> 4, byte & 0x0F]
    return out


def _info(pid):
    return HidDeviceInfo(path=r"\\?\HID#VID_3151&PID_5052&MI_02#7&1&0&0000#"
                              r"{4d1e55b2-f16f-11cf-88cb-001111000030}",
                         vid=0x3151, pid=pid, version=0x0100, product="X820 Ultra",
                         manufacturer="Attack Shark", usage=2, usage_page=0xFFFF,
                         input_len=0, output_len=0, feature_len=65)


class FakeDevice:
    """Records every feature report; answers 0xF7 with a ready status."""

    READY = bytes([1, 0, 0, 0, 0, 1]) + bytes(58)

    def __init__(self):
        self.sent: list[bytes] = []
        self._last = b""

    def set_feature(self, data, length=65):
        self._last = bytes(data)[:1]
        self.sent.append(bytes(data))

    def get_feature(self, length=65):
        return self.READY if self._last[:1] == bytes([core.DONGLE_CMD_STATUS]) else bytes(64)

    def close(self):
        pass


def _keyboard(pid, dev):
    kb = Keyboard.__new__(Keyboard)
    kb.info = _info(pid)
    kb.dev = dev
    kb.lock = threading.RLock()
    kb._last_io = 0.0
    kb.dongle = pid in core.DONGLE_PIDS
    kb._dongle_on = None
    return kb


class MusicFlowEncodingTests(unittest.TestCase):
    def test_cable_layout_round_trips_a_captured_frame(self):
        levels = _levels_from_cable(WIRE_MUSIC_CABLE)
        self.assertEqual(len(levels), MUSIC_BANDS)
        payload = encode_music_flow(levels, dongle=False)
        self.assertEqual(len(payload), 64)
        self.assertEqual(bytes([0x00]) + payload, WIRE_MUSIC_CABLE)

    def test_dongle_layout_round_trips_a_captured_frame(self):
        levels = _levels_from_dongle(WIRE_MUSIC_DONGLE)
        self.assertEqual(len(levels), MUSIC_BANDS)
        payload = encode_music_flow(levels, dongle=True)
        self.assertEqual(len(payload), 64)
        self.assertEqual(bytes([0x00]) + payload, WIRE_MUSIC_DONGLE)

    def test_levels_are_clamped_and_padded(self):
        payload = encode_music_flow([9, -3] + [2] * 10, dongle=True)
        self.assertEqual(payload[0], CMD_MUSIC_FLOW)
        self.assertEqual(payload[1] >> 4, 6)          # 9 clamps to 6
        self.assertEqual(payload[1] & 0x0F, 0)        # -3 clamps to 0
        self.assertEqual(payload[6] >> 4, 2)
        self.assertEqual(payload[7], 0)               # padded
        self.assertEqual(len(payload), 64)

    def test_cable_checksum_is_the_complement_of_the_command(self):
        payload = encode_music_flow([1] * MUSIC_BANDS, dongle=False)
        self.assertEqual(payload[7], 255 - CMD_MUSIC_FLOW)

    def test_silence_is_a_zero_level_frame(self):
        payload = encode_music_flow([0] * MUSIC_BANDS, dongle=True)
        self.assertEqual(bytes([CMD_MUSIC_FLOW]) + bytes(63), payload)


class ScreenColorEncodingTests(unittest.TestCase):
    def test_dongle_layout_matches_the_capture(self):
        payload = encode_screen_color((0x95, 0x1C, 0x20), dongle=True)
        self.assertEqual(bytes([0x00]) + payload, WIRE_SCREEN)
        self.assertEqual(payload[0], CMD_SCREEN_COLOR)

    def test_both_transports_use_the_captured_raw_layout(self):
        # 0x0E was only ever captured raw (00 0E R G B); the cable variant with
        # a checksum at byte 7 was an inference and flickered on hardware.
        for dongle in (True, False):
            payload = encode_screen_color((0xFF, 0x00, 0x7F), dongle=dongle)
            self.assertEqual(len(payload), 64)
            self.assertEqual(payload[0], CMD_SCREEN_COLOR)
            self.assertEqual(payload[1:4], bytes([0xFF, 0x00, 0x7F]))
            self.assertEqual(payload[4:], bytes(60))

    def test_values_are_clamped(self):
        payload = encode_screen_color((-5, 300, 12), dongle=True)
        self.assertEqual(payload[1:4], bytes([0, 255, 12]))


class EffectTransportTests(unittest.TestCase):
    def test_cable_writes_the_frame_without_a_poke(self):
        dev = FakeDevice()
        kb = _keyboard(0x5056, dev)
        kb.send_effect_frame(encode_music_flow([0] * MUSIC_BANDS), DONGLE_CHANNEL_MUSIC)
        self.assertEqual(len(dev.sent), 1)
        self.assertEqual(dev.sent[0][0], CMD_MUSIC_FLOW)

    def test_dongle_pokes_the_effect_channel_first(self):
        dev = FakeDevice()
        kb = _keyboard(0x5052, dev)
        kb._dongle_on = True                      # probe already done
        kb.send_effect_frame(encode_screen_color((1, 2, 3), dongle=True),
                             DONGLE_CHANNEL_SCREEN)
        self.assertEqual(len(dev.sent), 2)
        self.assertEqual(dev.sent[0][:2], bytes([core.DONGLE_CMD_POKE, DONGLE_CHANNEL_SCREEN]))
        self.assertEqual(dev.sent[1][0], CMD_SCREEN_COLOR)

    def test_dongle_probe_runs_before_the_first_effect_frame(self):
        dev = FakeDevice()
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            kb.send_effect_frame(encode_music_flow([0] * MUSIC_BANDS),
                                 DONGLE_CHANNEL_MUSIC)
        self.assertTrue(kb._dongle_on)
        # probe poke + status poll(s), then the effect poke and the frame.
        self.assertEqual(dev.sent[0][:2], bytes([core.DONGLE_CMD_POKE, core.DONGLE_POKE_ARG]))
        self.assertEqual(dev.sent[-2][:2], bytes([core.DONGLE_CMD_POKE, DONGLE_CHANNEL_MUSIC]))
        self.assertEqual(dev.sent[-1][0], CMD_MUSIC_FLOW)

    def test_each_effect_uses_its_own_channel(self):
        self.assertNotEqual(DONGLE_CHANNEL_MUSIC, DONGLE_CHANNEL_SCREEN)
        self.assertEqual(DONGLE_CHANNEL_MUSIC, 0x16)
        self.assertEqual(DONGLE_CHANNEL_SCREEN, 0x08)


class FakeKeyboard:
    """Minimal stand-in for Keyboard: records frames and can raise."""

    def __init__(self, dongle=False, error=None, gate=None):
        self.dongle = dongle
        self.error = error
        self.frames: list[tuple[bytes, int]] = []
        self.gate = gate or threading.Event()

    def send_effect_frame(self, payload, channel):
        if self.error is not None:
            raise self.error
        self.frames.append((bytes(payload), channel))
        if len(self.frames) >= 2:
            self.gate.set()


class FakeLoopback:
    """Feeds a 440 Hz tone so the music worker has something to analyse."""

    def __init__(self, *_args, **_kwargs):
        self.rate = 48000
        self.channels = 2
        self._n = 0
        self.stopped = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def read(self):
        out = []
        for _ in range(1600):
            out.append(0.4 * math.sin(2 * math.pi * 440 * self._n / self.rate))
            self._n += 1
        return out


class EffectsEngineTests(unittest.TestCase):
    def _engine(self, keyboard, **kwargs):
        return EffectsEngine(lambda: keyboard, **kwargs)

    def test_screen_effect_streams_0x0e_frames(self):
        kb = FakeKeyboard(dongle=True)
        engine = self._engine(kb)
        with patch("butler.dynamics.screen_rgb", return_value=(9, 8, 7)):
            engine.start("screen")
            self.assertTrue(kb.gate.wait(2.0), "no frames were written")
            state = engine.status()
            engine.stop()
        self.assertEqual(state["mode"], "screen")
        self.assertEqual(state["rgb"], [9, 8, 7])
        self.assertGreaterEqual(len(kb.frames), 2)
        for payload, channel in kb.frames:
            self.assertEqual(len(payload), 64)
            self.assertEqual(payload[0], CMD_SCREEN_COLOR)
            self.assertEqual(payload[1:4], bytes([9, 8, 7]))
            self.assertEqual(channel, DONGLE_CHANNEL_SCREEN)
        self.assertIsNone(engine.active)

    def test_music_effect_streams_0x0d_frames_with_two_levels_per_byte(self):
        kb = FakeKeyboard(dongle=True)
        engine = self._engine(kb)
        with patch("butler.dynamics.AudioLoopback", FakeLoopback):
            engine.start("music")
            self.assertTrue(kb.gate.wait(3.0), "no frames were written")
            state = engine.status()
            engine.stop()
        self.assertEqual(state["mode"], "music")
        self.assertEqual(len(state["bands"]), MUSIC_BANDS)
        self.assertTrue(all(0 <= band <= 6 for band in state["bands"]))
        self.assertGreater(max(state["bands"]), 0, "the 440 Hz tone lit no band")
        for payload, channel in kb.frames:
            self.assertEqual(payload[0], CMD_MUSIC_FLOW)
            self.assertEqual(channel, DONGLE_CHANNEL_MUSIC)

    def test_cable_effect_does_not_poke(self):
        kb = FakeKeyboard(dongle=False)
        engine = self._engine(kb)
        with patch("butler.dynamics.screen_rgb", return_value=(1, 1, 1)):
            engine.start("screen")
            self.assertTrue(kb.gate.wait(2.0))
            engine.stop()
        self.assertTrue(all(channel == DONGLE_CHANNEL_SCREEN for _, channel in kb.frames))

    def test_suspend_stops_writing_but_keeps_the_effect(self):
        kb = FakeKeyboard()
        engine = self._engine(kb)
        with patch("butler.dynamics.screen_rgb", return_value=(1, 2, 3)):
            engine.start("screen")
            self.assertTrue(kb.gate.wait(2.0))
            engine.suspend()
            time.sleep(0.1)
            frozen = len(kb.frames)
            time.sleep(0.25)
            self.assertEqual(len(kb.frames), frozen)
            self.assertEqual(engine.active, "screen")
            engine.start("screen")            # resume
            self.assertFalse(engine.suspended)
            engine.stop()

    def test_start_without_a_keyboard_raises(self):
        engine = EffectsEngine(lambda: None)
        with self.assertRaises(EffectsUnavailable):
            engine.start("screen")

    def test_disabled_engine_raises(self):
        engine = self._engine(FakeKeyboard(), enabled=False)
        with self.assertRaises(EffectsUnavailable):
            engine.start("music")

    def test_unknown_mode_raises(self):
        engine = self._engine(FakeKeyboard())
        with self.assertRaises(EffectsUnavailable):
            engine.start("rainbow")

    def test_capture_failure_surfaces_as_unavailable(self):
        class Broken(FakeLoopback):
            def start(self):
                from butler.capture import CaptureError
                raise CaptureError("no audio device")

        engine = self._engine(FakeKeyboard())
        with patch("butler.dynamics.AudioLoopback", Broken):
            with self.assertRaises(EffectsUnavailable):
                engine.start("music")
        self.assertIsNone(engine.active)

    def test_hid_error_keeps_the_stream_selected_for_recovery(self):
        kb = FakeKeyboard(error=OSError("device gone"))
        engine = self._engine(kb)
        with patch("butler.dynamics.screen_rgb", return_value=(0, 0, 0)):
            engine.start("screen")
            deadline = time.time() + 2.0
            while engine.status().get("error") is None and time.time() < deadline:
                time.sleep(0.05)
            state = engine.status()
            engine.stop()
        self.assertIn("device gone", state.get("error", ""))
        self.assertEqual(state["mode"], "screen")
        self.assertTrue(state["recovering"])
        self.assertEqual(state["fps"], 0.0)


class ScreenMeanTests(unittest.TestCase):
    """The 0x0E colour must be RGB, not the DIB's native BGRA."""

    def test_bgra_buffer_is_read_as_rgb(self):
        from butler.capture import _mean_rgb
        red = bytes([0, 0, 255, 0]) * 4          # BGRA of pure red
        self.assertEqual(_mean_rgb(red, 4), (255, 0, 0))
        blue = bytes([255, 0, 0, 0]) * 4         # BGRA of pure blue
        self.assertEqual(_mean_rgb(blue, 4), (0, 0, 255))

    def test_mean_is_the_floor_of_the_average(self):
        from butler.capture import _mean_rgb
        pixels = bytes([10, 20, 30, 0, 12, 22, 32, 0])
        self.assertEqual(_mean_rgb(pixels, 2), (31, 21, 11))

    def test_empty_buffer_raises(self):
        from butler.capture import CaptureError, _mean_rgb
        with self.assertRaises(CaptureError):
            _mean_rgb(b"", 0)


class FakeDongleDevice:
    """Dongle that queues one keyboard report, the way the receiver does.

    ``0xF7`` answers the status frame (canRead = 1, canSend = 1) and ``0xFC``
    returns the queued report; anything else returns an empty frame.
    """

    READY = bytes([1, 0, 0, 0, 0, 1]) + bytes(58)

    def __init__(self, reply: bytes):
        self.reply = bytes(reply)
        self.sent: list[bytes] = []
        self._last = -1

    def set_feature(self, data, length=65):
        raw = bytes(data)
        self._last = raw[0]
        self.sent.append(raw)

    def get_feature(self, length=65):
        if self._last == core.DONGLE_CMD_STATUS:
            return self.READY
        if self._last == core.DONGLE_CMD_FETCH:
            return self.reply
        return bytes(64)

    def close(self):
        pass


class DongleReadTests(unittest.TestCase):
    """Reads over the receiver: poll 0xF7, fetch the reply with 0xFC."""

    def test_read_fetches_the_queued_report(self):
        reply = bytes([0x84, 0, 0, 0, 0, 0, 0, 0x7B]) + bytes(56)
        dev = FakeDongleDevice(reply)
        kb = _keyboard(0x5052, dev)
        kb._dongle_on = True
        self.assertEqual(kb.get_profile(), 0)
        cmds = [frame[0] for frame in dev.sent]
        self.assertIn(core.DONGLE_CMD_FETCH, cmds)
        self.assertLess(cmds.index(0x84), cmds.index(core.DONGLE_CMD_FETCH))

    def test_probe_arms_the_queue_with_f6_0a(self):
        dev = FakeDongleDevice(bytes(64))
        kb = _keyboard(0x5052, dev)
        self.assertTrue(kb._dongle_probe())
        self.assertTrue(any(frame[:2] == bytes(core.DONGLE_CMD_ARM) for frame in dev.sent))


class MusicResponseTests(unittest.TestCase):
    """The music stream must not slam between full and empty every frame."""

    def test_attack_is_faster_than_release(self):
        from butler.dynamics import RESPONSE_ATTACK, RESPONSE_RELEASE, _smooth
        up = _smooth([0.0], [6], RESPONSE_ATTACK, RESPONSE_RELEASE[2])[0]
        down = _smooth([6.0], [0], RESPONSE_ATTACK, RESPONSE_RELEASE[2])[0]
        self.assertGreater(up, 6.0 - down)      # rises more than it falls

    def test_release_follows_the_light_speed(self):
        from butler.dynamics import RESPONSE_RELEASE
        engine = EffectsEngine(lambda: None)
        engine.set_speed(0)
        slow = engine.response[1]
        engine.set_speed(4)
        fast = engine.response[1]
        self.assertLess(slow, fast)
        self.assertEqual(slow, RESPONSE_RELEASE[0])
        self.assertEqual(fast, RESPONSE_RELEASE[-1])

    def test_speed_is_clamped(self):
        engine = EffectsEngine(lambda: None)
        engine.set_speed(99)
        self.assertEqual(engine.speed, 4)
        engine.set_speed(-3)
        self.assertEqual(engine.speed, 0)


class CallPausesStreamTests(unittest.TestCase):
    """Every HID exchange pauses the frame stream, reads included."""

    def _manager(self):
        from butler.server import DeviceManager
        manager = DeviceManager()
        manager.kb = object()
        manager._connect = lambda: manager.kb
        return manager

    class FakeEffects:
        def __init__(self):
            self.active = "music"
            self.suspended = False
            self.events = []

        def suspend(self):
            self.suspended = True
            self.events.append("suspend")

        def start(self, mode, info=None):
            self.suspended = False
            self.events.append(f"start:{mode}")

    def test_a_read_pauses_and_resumes_the_stream(self):
        from butler import server
        effects = self.FakeEffects()
        manager = self._manager()
        with patch.object(server, "EFFECTS", effects), \
                patch.object(server.time, "sleep", lambda *_: None):
            self.assertEqual(manager.call(lambda kb: "value"), "value")
        self.assertEqual(effects.events, ["suspend", "start:music"])

    def test_an_already_paused_stream_is_left_alone(self):
        from butler import server
        effects = self.FakeEffects()
        effects.suspended = True
        manager = self._manager()
        with patch.object(server, "EFFECTS", effects), \
                patch.object(server.time, "sleep", lambda *_: None):
            manager.call(lambda kb: None)
        self.assertEqual(effects.events, [])


class DonglePayloadGuardTests(unittest.TestCase):
    """Bulk reads must not be mistaken for the receiver's status frame."""

    def test_status_frame_is_rejected_with_a_cable_hint(self):
        from butler.core import HidError
        kb = _keyboard(0x5052, FakeDevice())
        status = bytes([0x00, 0x5C, 0, 0, 1, 1, 1, 0, 0, 1]) + bytes(54)
        with self.assertRaises(HidError) as ctx:
            kb._require_payload(status, "colour map")
        self.assertIn("USB cable", str(ctx.exception))

    def test_real_payload_passes_through(self):
        kb = _keyboard(0x5052, FakeDevice())
        data = bytes([0x8C, 1, 2, 3]) + bytes(60)
        self.assertEqual(kb._require_payload(data, "colour map"), data)

    def test_cable_never_rejects(self):
        kb = _keyboard(0x5056, FakeDevice())
        data = bytes([0x00, 0x5C, 0, 0, 1, 1, 1, 0]) + bytes(56)
        self.assertEqual(kb._require_payload(data, "colour map"), data)


class ColourSlotMappingTests(unittest.TestCase):
    """The firmware colour map is one column ahead for the top row."""

    def test_top_row_slots_move_one_column(self):
        from butler.server import _colour_slot
        self.assertEqual(_colour_slot(6), 12)     # F1
        self.assertEqual(_colour_slot(18), 24)    # F3
        self.assertEqual(_colour_slot(78), 84)    # Delete

    def test_esc_and_the_rest_stay_put(self):
        from butler.server import _colour_slot
        for index in (0, 1, 7, 8, 9, 13, 19, 79, 80, 91):
            self.assertEqual(_colour_slot(index), index)

    def test_translation_round_trips_every_layout_slot(self):
        from butler.server import LAYOUT, _colour_slot, _colour_map
        client = (bytes(range(256)) * 2)[:384]
        written = _colour_map(client, False)
        readback = _colour_map(written, True)
        for key in LAYOUT.get("keys", []):
            index = key.get("index")
            if not isinstance(index, int):
                continue
            self.assertEqual(readback[index * 3:index * 3 + 3],
                             client[index * 3:index * 3 + 3],
                             f"slot {index}")
        self.assertEqual(written[_colour_slot(18) * 3:_colour_slot(18) * 3 + 3],
                         client[18 * 3:18 * 3 + 3])


class MusicLevelTests(unittest.TestCase):
    """The Music level control scales how hard the bands push."""

    def test_level_is_clamped(self):
        engine = EffectsEngine(lambda: None)
        engine.set_level(99)
        self.assertEqual(engine.level, 2.0)
        engine.set_level(0)
        self.assertEqual(engine.level, 0.25)

    def test_level_scales_the_bands(self):
        from butler.capture import Spectrum
        tone = [0.2 * math.sin(2 * math.pi * 440 * i / 8000) for i in range(256)]
        quiet = Spectrum(bands=8, size=256, rate=8000).levels(tone, gain=1.0)
        loud = Spectrum(bands=8, size=256, rate=8000).levels(tone, gain=2.0)
        self.assertGreaterEqual(sum(loud), sum(quiet))
        self.assertTrue(all(0 <= v <= 6 for v in loud))


class SpectrumTests(unittest.TestCase):
    def test_decimate_averages_groups(self):
        self.assertEqual(_decimate([1.0, 3.0, 5.0, 7.0, 9.0], 2), [2.0, 6.0, 9.0])
        self.assertEqual(_decimate([1.0, 2.0], 1), [1.0, 2.0])

    def test_band_ranges_are_ordered_and_inside_the_spectrum(self):
        worker = MusicWorker.__new__(MusicWorker)
        from butler.capture import Spectrum
        spec = Spectrum(bands=MUSIC_BANDS, rate=12000)
        half = spec.size // 2
        previous = 0
        for low, high, _weight in spec._ranges:
            self.assertGreaterEqual(low, previous - 1)
            self.assertLess(low, high)
            self.assertLessEqual(high, half)
            previous = low
        self.assertEqual(len(spec._ranges), MUSIC_BANDS)
        del worker

    def test_a_tone_lights_the_matching_band_range(self):
        from butler.capture import Spectrum
        spec = Spectrum(bands=MUSIC_BANDS, rate=12000)
        size, factor = spec.size, 4

        def tone(freq):
            raw = [0.5 * math.sin(2 * math.pi * freq * i / 48000)
                   for i in range(size * factor)]
            return _decimate(raw, factor)

        def settled(freq):
            spec.peak = 1e-4
            for _ in range(60):
                levels = spec.levels(tone(freq))
            return levels

        for freq, expected in ((60, range(0, 12)), (440, range(17, 25)),
                               (2000, range(30, 36)), (8000, range(36, 42))):
            levels = settled(freq)
            lit = [i for i, value in enumerate(levels) if value >= 3]
            self.assertTrue(lit, f"{freq} Hz lit nothing")
            self.assertTrue(all(i in expected for i in lit),
                            f"{freq} Hz lit {lit}, expected {list(expected)}")

    def test_silence_stays_dark(self):
        from butler.capture import Spectrum
        spec = Spectrum(bands=MUSIC_BANDS, rate=12000)
        self.assertEqual(spec.levels([0.0] * spec.size), [0] * MUSIC_BANDS)

    def test_levels_are_always_in_range(self):
        from butler.capture import Spectrum
        spec = Spectrum(bands=MUSIC_BANDS, rate=12000)
        for amplitude in (0.0, 1e-6, 0.5, 40.0):
            levels = spec.levels([amplitude] * spec.size)
            self.assertEqual(len(levels), MUSIC_BANDS)
            self.assertTrue(all(0 <= value <= 6 for value in levels))


class EffectHintTests(unittest.TestCase):
    """The ``/api/effects`` payload and the stream it reports."""

    def test_idle_engine_reports_no_mode(self):
        from butler.server import EFFECTS, _dynamic_hint
        EFFECTS.stop()
        hint = _dynamic_hint()
        self.assertTrue(hint["enabled"])
        self.assertIsNone(hint["mode"])
        self.assertIsNone(hint["active"])

    def test_running_engine_is_reported_as_active(self):
        from butler.server import _dynamic_hint
        kb = FakeKeyboard()
        engine = EffectsEngine(lambda: kb)
        with patch("butler.dynamics.screen_rgb", return_value=(4, 5, 6)):
            engine.start("screen")
            self.assertTrue(kb.gate.wait(2.0))
            try:
                with patch("butler.server.EFFECTS", engine):
                    hint = _dynamic_hint()
                self.assertEqual(hint["mode"], "screen")
                self.assertEqual(hint["active"], "screen")
                self.assertFalse(hint["suspended"])
                self.assertEqual(hint["rgb"], [4, 5, 6])
            finally:
                engine.stop()


class EffectRebindTests(unittest.TestCase):
    """A replugged keyboard must not kill the stream."""

    def test_stream_continues_on_a_reopened_handle(self):
        from butler.core import HidError
        stale = FakeKeyboard(error=HidError("HidD_SetFeature failed (error 6)"))
        fresh = FakeKeyboard()
        engine = EffectsEngine(lambda: stale, reconnect=lambda: fresh)
        with patch("butler.dynamics.screen_rgb", return_value=(1, 2, 3)):
            engine.start("screen")
            self.assertTrue(fresh.gate.wait(3.0))
            self.assertEqual(engine.active, "screen")
            self.assertGreaterEqual(len(fresh.frames), 2)
        engine.stop()

    def test_stream_waits_when_the_device_stays_gone(self):
        from butler.core import HidError
        kb = FakeKeyboard(error=HidError("HidD_SetFeature failed (error 6)"))
        engine = EffectsEngine(lambda: kb, reconnect=lambda: kb)
        with patch("butler.dynamics.screen_rgb", return_value=(1, 2, 3)):
            engine.start("screen")
            try:
                deadline = time.monotonic() + 3.0
                while not engine.status().get("recovering") and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(engine.active, "screen")
                self.assertTrue(engine.status()["recovering"])
                self.assertIn("error 6", engine.status().get("error", ""))
            finally:
                engine.stop()


class DynamicLightContextTests(unittest.TestCase):
    """Writing configuration pauses the stream; a sync slot resumes it."""

    def _running_engine(self, mode="screen", rgb=(1, 2, 3)):
        kb = FakeKeyboard()
        engine = EffectsEngine(lambda: kb)
        patcher = patch("butler.dynamics.screen_rgb", return_value=rgb)
        patcher.start()
        self.addCleanup(patcher.stop)
        engine.start(mode)
        self.assertTrue(kb.gate.wait(2.0))
        self.addCleanup(engine.stop)
        return engine

    def test_write_pauses_and_resumes_a_sync_effect(self):
        from butler.server import dynamic_light
        engine = self._running_engine()
        with patch("butler.server.EFFECTS", engine):
            with dynamic_light("screen"):
                self.assertTrue(engine.suspended)
            deadline = time.monotonic() + 2.0
            while engine.suspended and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(engine.suspended)
            self.assertEqual(engine.active, "screen")

    def test_picking_a_static_effect_stops_the_stream(self):
        from butler.server import dynamic_light
        engine = self._running_engine()
        with patch("butler.server.EFFECTS", engine):
            with dynamic_light():
                pass
        self.assertIsNone(engine.active)


class AutoResumeTests(unittest.TestCase):
    """A restart must bring the frame stream back without a click."""

    def setUp(self):
        from butler import server
        server._adopt_retry_at.clear()
        self.addCleanup(server._adopt_retry_at.clear)

    def _engine(self, started, active=None, exc=None):
        class FakeEngine:
            def __init__(self):
                self.active = active
                self.speed = 2

            def set_speed(self, speed):
                self.speed = speed

            def start(self, mode, info=None):
                if exc is not None:
                    raise exc
                started.append((mode, self.speed))
                self.active = mode

        return FakeEngine()

    def test_music_flow_is_resumed_from_the_keyboard_state(self):
        from butler import server
        started = []
        with patch.object(server, "EFFECTS", self._engine(started)), \
                patch.object(server, "DEV", SimpleNamespace(kb=None, lock=threading.Lock())):
            mode = server._adopt_dynamic_effect({
                "connected": True,
                "light": {"mode": "LightMusicFollow2", "speed": 3},
            })
        self.assertEqual(mode, "music")
        self.assertEqual(started, [("music", 3)])

    def test_screen_color_on_the_side_light_is_resumed(self):
        from butler import server
        started = []
        with patch.object(server, "EFFECTS", self._engine(started)), \
                patch.object(server, "DEV", SimpleNamespace(kb=None, lock=threading.Lock())):
            mode = server._adopt_dynamic_effect({
                "connected": True,
                "light": {"mode": "LightAlwaysOn", "speed": 1},
                "sideLight": {"mode": "LightScreenColor", "speed": 4},
            })
        self.assertEqual(mode, "screen")
        self.assertEqual(started, [("screen", 4)])

    def test_a_static_effect_is_left_alone(self):
        from butler import server
        started = []
        with patch.object(server, "EFFECTS", self._engine(started)), \
                patch.object(server, "DEV", SimpleNamespace(kb=None, lock=threading.Lock())):
            mode = server._adopt_dynamic_effect({
                "connected": True,
                "light": {"mode": "LightRipple", "speed": 2},
                "sideLight": {"mode": "LightSnake", "speed": 2},
            })
        self.assertIsNone(mode)
        self.assertEqual(started, [])

    def test_a_running_stream_is_not_restarted(self):
        from butler import server
        started = []
        with patch.object(server, "EFFECTS", self._engine(started, active="music")), \
                patch.object(server, "DEV", SimpleNamespace(kb=None, lock=threading.Lock())):
            mode = server._adopt_dynamic_effect({
                "connected": True,
                "light": {"mode": "LightMusicFollow2", "speed": 2},
            })
        self.assertIsNone(mode)
        self.assertEqual(started, [])

    def test_a_disconnected_keyboard_is_ignored(self):
        from butler import server
        started = []
        with patch.object(server, "EFFECTS", self._engine(started)):
            self.assertIsNone(server._adopt_dynamic_effect(
                {"connected": False, "error": "not found"}))
        self.assertEqual(started, [])

    def test_a_capture_failure_is_not_retried_immediately(self):
        from butler import server
        started = []
        engine = self._engine(started, exc=EffectsUnavailable("no audio device"))
        with patch.object(server, "EFFECTS", engine), \
                patch.object(server, "DEV", SimpleNamespace(kb=None, lock=threading.Lock())):
            status = {"connected": True,
                      "light": {"mode": "LightMusicFollow2", "speed": 2}}
            self.assertIsNone(server._adopt_dynamic_effect(status))
            self.assertIsNone(server._adopt_dynamic_effect(status))
        self.assertEqual(started, [])

    def test_warm_up_survives_a_missing_keyboard(self):
        from butler import server
        with patch.object(server, "DEV") as manager:
            manager.status.side_effect = RuntimeError("no keyboard")
            self.assertIsNone(server._warm_up())
        manager.status.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
