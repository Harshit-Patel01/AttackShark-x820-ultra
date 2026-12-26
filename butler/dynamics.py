"""Local driver for the dynamic light effects (Screen color / Music flow).

Harmony captures the screen or the system audio itself, encodes the frames
exactly as documented in ``docs/PROTOCOL.md`` §4.13 and streams them straight
to the keyboard over HID. Nothing else is involved: there is no service between
Harmony and the device.

* **Music flow** — WASAPI loopback of the default output, 42 bands quantised to
  0..6, written with ``0x0D`` about 30 times a second.
* **Screen color** — the mean RGB of a 16x9 downsample, written with ``0x0E``
  about 12 times a second.

When a capture source cannot be opened :class:`EffectsEngine` raises
:class:`EffectsUnavailable` and the slot stays idle (dim white or static bars).
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .capture import AudioLoopback, Spectrum, screen_rgb
from .core import (DONGLE_CHANNEL_MUSIC, DONGLE_CHANNEL_SCREEN, MUSIC_BANDS, MUSIC_LEVEL_MAX,
                   encode_music_flow, encode_screen_color, Keyboard)

MUSIC_FPS = 30.0
SCREEN_FPS = 12.0
THUMB_COLS = 16
THUMB_ROWS = 9
ANALYSIS_RATE = 12000            # the spectrum is computed on a decimated signal
RESUME_GAP_SECONDS = 5.0         # a long scheduling gap invalidates capture/HID
RETRY_SECONDS = 1.0
MAX_RETRY_SECONDS = 15.0


def _decimate(samples: list[float], factor: int) -> list[float]:
    """Box-filter downmix by ``factor`` (cheap anti-alias for the FFT)."""
    if factor <= 1:
        return samples
    out = []
    for i in range(0, len(samples), factor):
        group = samples[i:i + factor]
        out.append(sum(group) / len(group))
    return out


# Music flow response shaping. The levels are smoothed so a single FFT frame
# cannot slam a bar from 0 to 6 and back: fast attack, adjustable release, which
# is what the light's **Speed** control maps to.
RESPONSE_ATTACK = 0.8
RESPONSE_RELEASE = (0.06, 0.12, 0.20, 0.30, 0.42)   # light speed 0..4


def _smooth(previous: list[float], targets: list[int],
            attack: float, release: float) -> list[float]:
    """One smoothing step per band: rise quickly, fall at ``release``."""
    out = []
    for prev, target in zip(previous, targets):
        k = attack if target > prev else release
        out.append(prev + (target - prev) * k)
    return out


class EffectsUnavailable(RuntimeError):
    """The native effect could not start (capture source unavailable)."""


# ------------------------------------------------------------------- workers
class _Worker:
    """Base worker: owns a capture source and writes frames until stopped."""

    channel = 0

    def __init__(self, engine: "EffectsEngine", keyboard: Keyboard):
        self.engine = engine
        self.keyboard = keyboard
        self.interval = 1.0 / 30.0
        self.frames = 0

    def open(self) -> None:
        """Prepare the capture source. Must raise CaptureError on failure."""

    def close(self) -> None:
        """Release the capture source."""

    def build(self) -> bytes:
        """Return the 64-byte payload for the next frame."""
        raise NotImplementedError

    def run(self, stop: threading.Event) -> None:
        next_at = time.monotonic()
        last_tick = next_at
        capture_ready = True
        reconnect = False
        retry = RETRY_SECONDS
        while not stop.is_set():
            now = time.monotonic()
            if now - last_tick > RESUME_GAP_SECONDS:
                # Windows can leave both WASAPI and the receiver handle stale
                # after sleep, even when subsequent HID writes appear to work.
                capture_ready = False
                reconnect = True
            last_tick = now
            if self.engine.suspended:
                stop.wait(self.interval)
                next_at = time.monotonic()
                continue
            try:
                if reconnect:
                    fresh = self.engine.rebind()
                    if stop.is_set():
                        return
                    if fresh is None:
                        raise OSError("Waiting for the keyboard to reconnect")
                    self.keyboard = fresh
                    reconnect = False
                if not capture_ready:
                    self.close()
                    self.open()
                    capture_ready = True
                payload = self.build()
            except Exception as exc:  # noqa: BLE001 - capture/device may return
                if stop.is_set():
                    return
                capture_ready = False
                self.engine.fail(str(exc))
                stop.wait(retry)
                # Backoff and a slow reconnect are not a PC resume.
                last_tick = next_at = time.monotonic()
                retry = min(MAX_RETRY_SECONDS, retry * 2)
                continue
            if stop.is_set():
                return
            if self.engine.suspended:
                continue
            try:
                self.keyboard.send_effect_frame(payload, self.channel)
            except Exception as exc:  # noqa: BLE001 - USB may enumerate later
                if stop.is_set():
                    return
                reconnect = True
                self.engine.fail(str(exc))
                stop.wait(retry)
                last_tick = next_at = time.monotonic()
                retry = min(MAX_RETRY_SECONDS, retry * 2)
                continue
            self.frames += 1
            if not stop.is_set():
                self.engine.recovered()
            retry = RETRY_SECONDS
            next_at += self.interval
            delay = next_at - time.monotonic()
            if delay > 0:
                stop.wait(delay)
            else:
                next_at = time.monotonic()


class MusicWorker(_Worker):
    """42 audio bands from a WASAPI loopback capture."""

    channel = DONGLE_CHANNEL_MUSIC

    def __init__(self, engine: "EffectsEngine", keyboard: Keyboard):
        super().__init__(engine, keyboard)
        self.interval = 1.0 / MUSIC_FPS
        self.capture: AudioLoopback | None = None
        self.spectrum: Spectrum | None = None
        self.window: list[float] = []
        self.factor = 1
        self.levels = [0] * MUSIC_BANDS
        self.smoothed = [0.0] * MUSIC_BANDS

    def open(self) -> None:
        self.capture = AudioLoopback()
        self.capture.start()
        self.factor = max(1, int(round(self.capture.rate / float(ANALYSIS_RATE))))
        rate = max(4000, self.capture.rate // self.factor)
        self.spectrum = Spectrum(bands=MUSIC_BANDS, rate=rate)
        self.window = [0.0] * (self.spectrum.size * self.factor)
        self.levels = [0] * MUSIC_BANDS
        self.smoothed = [0.0] * MUSIC_BANDS

    def close(self) -> None:
        if self.capture is not None:
            self.capture.stop()
            self.capture = None

    def build(self) -> bytes:
        assert self.capture is not None and self.spectrum is not None
        samples = self.capture.read()
        # WASAPI legitimately supplies no packets while the output is idle.
        # Do not analyse the last non-silent window forever in that case.
        self.window.extend(samples or [0.0] * max(1, int(self.capture.rate * self.interval)))
        limit = self.spectrum.size * self.factor
        if len(self.window) > limit:
            del self.window[:len(self.window) - limit]
        raw = self.spectrum.levels(_decimate(self.window, self.factor),
                                   gain=self.engine.level)
        attack, release = self.engine.response
        self.smoothed = _smooth(self.smoothed, raw, attack, release)
        self.levels = [max(0, min(MUSIC_LEVEL_MAX, int(round(v))))
                       for v in self.smoothed]
        return encode_music_flow(self.levels, dongle=self.keyboard.dongle)


class ScreenWorker(_Worker):
    """Mean RGB of a 16x9 downsample of one display."""

    channel = DONGLE_CHANNEL_SCREEN

    def __init__(self, engine: "EffectsEngine", keyboard: Keyboard, screen: int = 0):
        super().__init__(engine, keyboard)
        self.interval = 1.0 / SCREEN_FPS
        self.screen = screen
        self.rgb = (0, 0, 0)

    def build(self) -> bytes:
        self.rgb = screen_rgb(THUMB_COLS, THUMB_ROWS, self.screen)
        return encode_screen_color(self.rgb, dongle=self.keyboard.dongle)


# -------------------------------------------------------------------- engine
class EffectsEngine:
    """One dynamic effect at a time, streamed straight to the keyboard."""

    def __init__(self, get_keyboard: Callable[[], Keyboard | None],
                 screen: int = 0, enabled: bool = True,
                 reconnect: Callable[[], Keyboard | None] | None = None):
        self._get_keyboard = get_keyboard
        self._reconnect = reconnect
        self.screen = screen
        self.speed = 2
        self.level = 1.0
        self.enabled = enabled
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker: _Worker | None = None
        self._mode: str | None = None
        self._suspended = False
        self._error: str | None = None
        self._recovering = False

    # -------------------------------------------------------------- accessors
    @property
    def active(self) -> str | None:
        return self._mode

    @property
    def suspended(self) -> bool:
        return self._suspended

    @property
    def frames(self) -> int:
        worker = self._worker
        return worker.frames if worker else 0

    @property
    def response(self) -> tuple[float, float]:
        """Attack and release coefficients for the current light speed."""
        speed = max(0, min(4, int(self.speed)))
        return RESPONSE_ATTACK, RESPONSE_RELEASE[speed]

    def set_speed(self, speed: int) -> None:
        """Map the effect's Speed control (0..4) onto the music response."""
        self.speed = max(0, min(4, int(speed)))

    def set_level(self, level: float) -> None:
        """Music sensitivity: 1.0 is the calibrated default (0.25 .. 2.0)."""
        self.level = max(0.25, min(2.0, float(level)))

    def status(self) -> dict[str, Any]:
        worker = self._worker
        payload: dict[str, Any] = {
            "enabled": self.enabled,
            "available": self.enabled,
            "mode": self._mode,
            "suspended": self._suspended,
            "recovering": self._recovering,
            "frames": worker.frames if worker else 0,
            "speed": self.speed,
            "level": round(self.level, 2),
            "fps": (round(1.0 / worker.interval, 1)
                    if worker and self._mode and not self._suspended
                    and not self._recovering else 0.0),
        }
        if isinstance(worker, MusicWorker):
            payload["bands"] = list(worker.levels)
            capture = worker.capture
            payload["sampleRate"] = capture.rate if capture else None
        elif isinstance(worker, ScreenWorker):
            payload["rgb"] = list(worker.rgb)
        if self._error:
            payload["error"] = self._error
        return payload

    # ------------------------------------------------------------- lifecycle
    def start(self, mode: str, info: Any = None) -> dict[str, Any]:  # noqa: ARG002
        """Attach ``mode`` (``"music"`` or ``"screen"``) and start streaming."""
        if mode not in ("music", "screen"):
            raise EffectsUnavailable(f"Unknown dynamic mode {mode!r}")
        if not self.enabled:
            raise EffectsUnavailable("The native effect engine is disabled")
        with self._lock:
            if self._mode == mode and self._thread is not None and self._thread.is_alive():
                self._suspended = False
                self._mode = mode
                return self.status()
            keyboard = self._get_keyboard()
            if keyboard is None:
                raise EffectsUnavailable("No keyboard handle is open")
            self._teardown()
            worker = (MusicWorker(self, keyboard) if mode == "music"
                      else ScreenWorker(self, keyboard, self.screen))
            try:
                worker.open()
            except Exception as exc:  # noqa: BLE001 - also clean up native errors
                try:
                    worker.close()
                except Exception:  # noqa: BLE001
                    pass
                self.fail(str(exc))
                raise EffectsUnavailable(str(exc)) from exc
            self._worker = worker
            self._mode = mode
            self._suspended = False
            self._error = None
            self._recovering = False
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(worker, self._stop),
                name=f"harmony-{mode}", daemon=True)
            self._thread.start()
            return self.status()

    def suspend(self) -> dict[str, Any]:
        """Keep the capture alive but stop writing frames (config writes)."""
        with self._lock:
            if self._mode:
                self._suspended = True
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._teardown()
            return self.status()

    # ---------------------------------------------------------------- internals
    def rebind(self) -> Keyboard | None:
        """Return the current keyboard handle after a replug (or ``None``).

        :class:`butler.server.DeviceManager` reopens the device and the next
        frame is rebuilt using that handle's transport (cable or receiver).
        """
        # Never hold the engine lock while entering DeviceManager: the HTTP
        # path takes its device lock first and then calls suspend/start.
        if self._reconnect is not None:
            try:
                return self._reconnect()
            except Exception:  # noqa: BLE001 - absent device
                return None
        return self._get_keyboard()

    def fail(self, message: str) -> None:
        """Report a transient failure without forgetting the selected stream.

        Avoid the lifecycle lock here: stop/start may be holding it while
        joining that worker. Initial capture failures use the same state.
        """
        self._error = message
        self._recovering = True

    def recovered(self) -> None:
        """A frame was written successfully after a retry."""
        self._error = None
        self._recovering = False

    def _teardown(self) -> None:
        stop = self._stop
        stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        # The worker owns cleanup in _run, including when a native operation
        # outlives the join timeout. Never close its source from under it.
        self._worker = None
        self._thread = None
        self._mode = None
        self._suspended = False
        self._recovering = False
        self._error = None

    def _run(self, worker: _Worker, stop: threading.Event) -> None:
        try:
            worker.run(stop)
        except Exception as exc:  # noqa: BLE001
            if not stop.is_set() and self._worker is worker:
                self.fail(str(exc))
        finally:
            try:
                worker.close()
            except Exception:  # noqa: BLE001
                pass
            if self._worker is worker:
                self._mode = None
