"""Recovery tests: fake time, capture sources and keyboards; no hardware I/O."""
import ctypes
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from butler import capture, dynamics, server
from butler.capture import AudioLoopback, CaptureError
from butler.dynamics import EffectsEngine, MusicWorker, ScreenWorker


class ClockStop:
    """Deterministic Event/clock with a finite iteration budget."""

    def __init__(self, limit=40, on_wait=None):
        self.now = 0.0
        self.waits = []
        self.stopped = False
        self.limit = limit
        self.on_wait = on_wait

    def set(self):
        self.stopped = True

    def is_set(self):
        return self.stopped

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds
        if self.on_wait:
            self.on_wait(self)
        if len(self.waits) >= self.limit:
            self.set()
        return self.stopped


def fake_engine(**kwargs):
    return SimpleNamespace(
        suspended=False, level=1.0, response=(0.8, 0.2),
        fail=Mock(), recovered=Mock(), rebind=Mock(**kwargs))


def fake_keyboard():
    return Mock(dongle=False)


class WorkerRecoveryTests(unittest.TestCase):
    def drive(self, worker, stop):
        with patch.object(dynamics.time, "monotonic", side_effect=lambda: stop.now):
            worker.run(stop)

    def test_screen_capture_failure_retries_and_clears_the_error(self):
        stop = ClockStop()
        keyboard = fake_keyboard()
        stop.on_wait = lambda event: event.set() if keyboard.send_effect_frame.called else None
        engine = fake_engine()
        worker = ScreenWorker(engine, keyboard)
        with patch.object(dynamics, "screen_rgb", side_effect=[
                CaptureError("desktop unavailable"), (1, 2, 3)]):
            self.drive(worker, stop)
        self.assertEqual(worker.frames, 1)
        engine.fail.assert_called_once_with("desktop unavailable")
        engine.recovered.assert_called_once_with()
        self.assertEqual(stop.waits[0], 1.0)
        keyboard.set_light.assert_not_called()

    def test_hid_recovers_after_more_than_five_failed_reconnects(self):
        stop = ClockStop()
        stale, fresh = fake_keyboard(), fake_keyboard()
        stale.send_effect_frame.side_effect = OSError("device gone")
        fresh.send_effect_frame.side_effect = lambda *_: stop.set()
        engine = fake_engine(side_effect=[None] * 6 + [fresh])
        worker = ScreenWorker(engine, stale)
        with patch.object(dynamics, "screen_rgb", return_value=(4, 5, 6)):
            self.drive(worker, stop)
        self.assertIs(worker.keyboard, fresh)
        self.assertEqual(worker.frames, 1)
        self.assertEqual(engine.rebind.call_count, 7)
        self.assertEqual(stop.waits[:7], [1, 2, 4, 8, 15, 15, 15])
        fresh.set_light.assert_not_called()

    def test_resume_reopens_capture_and_hid_even_without_a_write_error(self):
        stop = ClockStop()
        stale, fresh = fake_keyboard(), fake_keyboard()

        def sleep_pc(event):
            if len(event.waits) == 1:
                event.now += 120.0

        stop.on_wait = sleep_pc
        fresh.send_effect_frame.side_effect = lambda *_: stop.set()
        engine = fake_engine(return_value=fresh)
        worker = ScreenWorker(engine, stale)
        with patch.object(worker, "open") as opened, \
                patch.object(worker, "close") as closed, \
                patch.object(dynamics, "screen_rgb", return_value=(4, 5, 6)):
            self.drive(worker, stop)
        self.assertEqual(stale.send_effect_frame.call_count, 1)
        self.assertEqual(fresh.send_effect_frame.call_count, 1)
        opened.assert_called_once_with()
        closed.assert_called_once_with()
        engine.rebind.assert_called_once_with()

    def test_stop_during_reconnect_never_sends_on_the_new_handle(self):
        stop = ClockStop()
        stale, fresh = fake_keyboard(), fake_keyboard()
        stale.send_effect_frame.side_effect = OSError("device gone")

        def reconnect():
            stop.set()
            return fresh

        worker = ScreenWorker(fake_engine(side_effect=reconnect), stale)
        with patch.object(dynamics, "screen_rgb", return_value=(1, 2, 3)):
            self.drive(worker, stop)
        fresh.send_effect_frame.assert_not_called()

    def test_suspended_worker_neither_reconnects_nor_writes(self):
        stop = ClockStop(limit=2)
        keyboard, engine = fake_keyboard(), fake_engine()
        engine.suspended = True
        worker = ScreenWorker(engine, keyboard)
        self.drive(worker, stop)
        engine.rebind.assert_not_called()
        keyboard.send_effect_frame.assert_not_called()

    def test_music_runtime_failure_reopens_loopback(self):
        stop = ClockStop()
        keyboard, engine = fake_keyboard(), fake_engine()
        keyboard.send_effect_frame.side_effect = lambda *_: stop.set()
        dead, fresh = Mock(rate=48000), Mock(rate=48000)
        dead.read.side_effect = CaptureError("audio endpoint invalidated")
        fresh.read.return_value = [0.0] * 1600
        worker = MusicWorker(engine, keyboard)
        with patch.object(dynamics, "AudioLoopback", side_effect=[dead, fresh]):
            worker.open()
            self.drive(worker, stop)
            worker.close()
        dead.stop.assert_called_once_with()
        fresh.start.assert_called_once_with()
        fresh.stop.assert_called_once_with()
        self.assertEqual(worker.frames, 1)

    def test_music_silence_replaces_the_previous_fft_window(self):
        worker = MusicWorker(fake_engine(), fake_keyboard())
        worker.capture = Mock(rate=48000)
        worker.capture.read.return_value = []
        worker.spectrum = Mock(size=512)
        worker.spectrum.levels.return_value = [0] * 42
        worker.factor = 4
        worker.window = [0.5] * 2048
        worker.build()
        worker.build()
        self.assertEqual(worker.window, [0.0] * 2048)

    def test_stop_cleans_up_on_the_worker_thread(self):
        engine = EffectsEngine(lambda: None)
        worker = Mock()
        engine._worker = worker
        engine._run(worker, threading.Event())
        worker.close.assert_called_once_with()

    def test_live_engine_recovers_after_capture_failure_without_a_status_read(self):
        keyboard = fake_keyboard()
        gate = threading.Event()
        engine = EffectsEngine(lambda: keyboard)
        recovered = engine.recovered

        def mark_recovered():
            recovered()
            gate.set()

        engine.recovered = mark_recovered
        source = Mock()

        def capture_rgb(*_args):
            if source.call_count == 1:
                raise CaptureError("desktop locked")
            return (10, 20, 30)

        source.side_effect = capture_rgb
        with patch.object(dynamics, "RETRY_SECONDS", 0.01), \
                patch.object(dynamics, "screen_rgb", source):
            try:
                engine.start("screen")
                self.assertTrue(gate.wait(2.0), "capture was not retried")
                self.assertEqual(engine.active, "screen")
                self.assertFalse(engine.status()["recovering"])
                self.assertNotIn("error", engine.status())
            finally:
                engine.stop()

    def test_capture_start_failure_is_reported_for_supervisor_retry(self):
        engine = EffectsEngine(lambda: fake_keyboard())
        with patch.object(dynamics, "AudioLoopback") as loopback:
            loopback.return_value.start.side_effect = CaptureError("audio not ready")
            with self.assertRaises(dynamics.EffectsUnavailable):
                engine.start("music")
            loopback.return_value.stop.assert_called_once_with()
        self.assertTrue(engine.status()["recovering"])
        self.assertEqual(engine.status()["error"], "audio not ready")
        engine.stop()
        self.assertFalse(engine.status()["recovering"])

    def test_rebind_callback_does_not_hold_the_engine_lock(self):
        engine = EffectsEngine(lambda: None)
        acquired = []

        def reconnect():
            def other_thread():
                with engine._lock:
                    acquired.append(True)
            thread = threading.Thread(target=other_thread)
            thread.start()
            thread.join(timeout=1)
            self.assertFalse(thread.is_alive(), "lock inversion during reconnect")
            return None

        engine._reconnect = reconnect
        self.assertIsNone(engine.rebind())
        self.assertEqual(acquired, [True])

    def test_manager_reconnect_does_not_wait_for_an_http_device_lock(self):
        manager = server.DeviceManager()
        manager._connect = Mock()
        # Use a lock owned by another execution context, not the RLock owner.
        manager.lock = threading.Lock()
        with manager.lock:
            self.assertIsNone(manager.reconnect())
        manager._connect.assert_not_called()

    def test_light_change_keeps_adoption_locked_and_releases_on_error(self):
        lock = threading.Lock()
        manager = SimpleNamespace(lock=lock)
        effects = Mock(active=None)
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects):
            with self.assertRaisesRegex(ValueError, "write failed"):
                with server.dynamic_light():
                    self.assertFalse(lock.acquire(blocking=False))
                    raise ValueError("write failed")
        self.assertTrue(lock.acquire(blocking=False))
        lock.release()


class AudioRecoveryTests(unittest.TestCase):
    def test_capture_errors_reach_the_music_worker(self):
        audio = AudioLoopback()
        audio.error = "device invalidated"
        with self.assertRaisesRegex(CaptureError, "device invalidated"):
            audio.read()

    def test_a_dead_capture_thread_is_not_silence(self):
        audio = AudioLoopback()
        audio._thread = Mock()
        audio._thread.is_alive.return_value = False
        with self.assertRaisesRegex(CaptureError, "stopped"):
            audio.read()

    def test_endpoint_changes_raise_and_release_the_temporary_device(self):
        audio = AudioLoopback()
        audio._endpoint_id = "speakers"
        device = Mock()
        with patch.object(audio, "_default_device", return_value=device), \
                patch.object(audio, "_device_id", return_value="headphones"):
            with self.assertRaisesRegex(CaptureError, "output changed"):
                audio._check_endpoint()
        device.release.assert_called_once_with()

    def test_same_endpoint_is_left_running(self):
        audio = AudioLoopback()
        audio._endpoint_id = "speakers"
        device = Mock()
        with patch.object(audio, "_default_device", return_value=device), \
                patch.object(audio, "_device_id", return_value="speakers"):
            audio._check_endpoint()
        device.release.assert_called_once_with()

    def test_device_id_memory_is_freed(self):
        text = ctypes.create_unicode_buffer("speakers")
        device = Mock()

        def get_id(_device, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(text)
            return 0

        device._proto.return_value = get_id
        with patch.object(capture.ole32, "CoTaskMemFree") as free:
            self.assertEqual(AudioLoopback._device_id(device), "speakers")
        self.assertEqual(free.call_args.args[0].value, ctypes.addressof(text))

    def test_packet_api_failure_is_not_ignored(self):
        audio = AudioLoopback()
        audio._capture = Mock()
        failure = ctypes.c_long(0x88890004).value
        audio._capture._proto.side_effect = lambda index, *_: Mock(
            return_value=failure if index == 5 else 0)
        with self.assertRaisesRegex(CaptureError, "88890004"):
            audio._loop()

    def test_get_buffer_failure_is_not_ignored(self):
        audio = AudioLoopback()
        audio._capture = Mock()

        def get_packet(_capture, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_uint))[0] = 1
            return 0

        release = Mock()
        audio._capture._proto.side_effect = lambda index, *_: {
            5: get_packet, 3: Mock(return_value=ctypes.c_long(0x88890004).value),
            4: release}[index]
        with self.assertRaisesRegex(CaptureError, "Audio buffer unavailable"):
            audio._loop()
        release.assert_not_called()

    def test_empty_buffer_success_status_is_not_released(self):
        audio = AudioLoopback()
        audio._capture = Mock()
        audio._stop = ClockStop(limit=1)

        def get_packet(_capture, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_uint))[0] = 1
            return 0

        release = Mock()
        audio._capture._proto.side_effect = lambda index, *_: {
            5: get_packet, 3: Mock(return_value=1), 4: release}[index]
        audio._loop()
        release.assert_not_called()

    def test_endpoint_is_checked_even_when_no_audio_packets_arrive(self):
        stop = ClockStop()
        audio = AudioLoopback()
        audio._stop = stop
        audio._capture = Mock()
        audio._capture._proto.return_value = Mock(return_value=0)
        with patch.object(capture.time, "monotonic", side_effect=lambda: stop.now), \
                patch.object(capture, "ENDPOINT_CHECK_SECONDS", 0.01), \
                patch.object(audio, "_check_endpoint",
                             side_effect=CaptureError("output changed")) as check:
            with self.assertRaisesRegex(CaptureError, "output changed"):
                audio._loop()
        check.assert_called_once_with()


class BackgroundRecoveryTests(unittest.TestCase):
    def test_startup_retries_until_keyboard_and_capture_are_ready(self):
        stop = ClockStop(limit=10)
        effects = SimpleNamespace(enabled=True, active=None,
                                  status=lambda: {"recovering": False})
        manager = SimpleNamespace(lock=threading.RLock(), status=Mock())

        def read():
            if manager.status.call_count == 1:
                return {"connected": False}
            if manager.status.call_count == 2:
                raise RuntimeError("audio not ready yet")
            effects.active = "music"
            return {"connected": True, "light": {"mode": "LightMusicFollow2"}}

        manager.status.side_effect = read
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects):
            server._recover_effects(stop)
        self.assertEqual(manager.status.call_count, 3)
        self.assertEqual(effects.active, "music")

    def test_static_selection_stops_startup_polling(self):
        stop = ClockStop(limit=5)
        effects = Mock(enabled=True, active=None)
        effects.status.return_value = {"recovering": False}
        manager = SimpleNamespace(lock=threading.RLock(), status=Mock(return_value={
            "connected": True, "light": {"mode": "LightWave"},
            "sideLight": {"mode": "LightOff"}}))
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects):
            server._recover_effects(stop)
        self.assertEqual(manager.status.call_count, 1)
        effects.stop.assert_called_once_with()

    def test_healthy_background_stream_needs_no_hid_status_polling(self):
        stop = ClockStop(limit=5)
        manager = Mock(lock=threading.RLock())
        effects = Mock(enabled=True, active="screen")
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects):
            server._recover_effects(stop)
        manager.status.assert_not_called()

    def test_switching_to_static_after_a_healthy_stream_cancels_polling(self):
        effects = Mock(enabled=True, active="screen")
        effects.status.return_value = {"recovering": False}
        stop = ClockStop(limit=5, on_wait=lambda _: setattr(effects, "active", None))
        manager = Mock(lock=threading.RLock())
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects):
            server._recover_effects(stop)
        manager.status.assert_not_called()

    def test_initial_capture_failure_is_retried_without_a_browser(self):
        stop = ClockStop(limit=10)
        effects = Mock(enabled=True, active=None)
        effects.status.return_value = {"recovering": True}
        manager = SimpleNamespace(lock=threading.RLock(), kb=None, status=Mock())
        attempted = []

        def start(mode, info=None):
            attempted.append(mode)
            if len(attempted) == 1:
                raise dynamics.EffectsUnavailable("no audio output yet")
            effects.active = mode

        effects.start.side_effect = start
        manager.status.side_effect = lambda: self.adopt_music()
        with patch.object(server, "DEV", manager), \
                patch.object(server, "EFFECTS", effects), \
                patch.object(server.time, "monotonic", side_effect=lambda: stop.now), \
                patch.object(server, "_adopt_retry_at", {}):
            server._recover_effects(stop)
        self.assertEqual(attempted, ["music", "music"])
        self.assertEqual(effects.active, "music")

    @staticmethod
    def adopt_music():
        status = {"connected": True, "light": {"mode": "LightMusicFollow2", "speed": 3},
                  "sideLight": {"mode": "LightOff"}}
        server._adopt_dynamic_effect(status)
        return status


if __name__ == "__main__":
    unittest.main()
