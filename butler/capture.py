"""Native capture sources for the dynamic light effects (ctypes only).

Two things feed the sync slots decoded from the official driver
(see ``docs/PROTOCOL.md`` §4.13):

* **Screen color** — the mean RGB of a 16x9 downsample of the selected display.
  The official stack downsamples the screen to a 16x9 RGBA thumbnail and sends
  the plain integer mean of it as one RGB triple.
* **Music flow** — 42 audio bands quantised to 0..6. The official stack gets
  them from ``rhythm_service``, which analyses the default render endpoint; here
  the same bands are computed locally from a WASAPI loopback capture.

Everything degrades to ``CaptureError`` instead of crashing, so the caller can
report the reason instead of taking the server down.
"""
from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes

from .hidwin import GUID, ole32

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
ole32.CoInitializeEx.restype = ctypes.c_long
ole32.CoCreateInstance.restype = ctypes.c_long

SRCCOPY = 0x00CC0020
HALFTONE = 4
DIB_RGB_COLORS = 0
BI_RGB = 0

SM_CXSCREEN = 0
SM_CYSCREEN = 1

THUMB_COLS = 16                 # the geometry the official stack uses
THUMB_ROWS = 9


class CaptureError(RuntimeError):
    """Raised when a capture source cannot be set up on this machine."""


# --------------------------------------------------------------------- screen
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.SetProcessDPIAware.restype = wintypes.BOOL
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.StretchBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                            wintypes.UINT, ctypes.c_void_p,
                            ctypes.POINTER(BITMAPINFO), wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT),
    wintypes.LPARAM)
user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC, ctypes.POINTER(RECT), _MONITORENUMPROC, wintypes.LPARAM]


def list_monitors() -> list[tuple[int, int, int, int]]:
    """Return every monitor as ``(left, top, right, bottom)`` in desktop order."""
    rects: list[tuple[int, int, int, int]] = []

    def _callback(hmon, hdc, lprect, lparam):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            rects.append((r.left, r.top, r.right, r.bottom))
        else:
            r = lprect.contents
            rects.append((r.left, r.top, r.right, r.bottom))
        return True

    try:
        user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(_callback), 0)
    except Exception as exc:  # noqa: BLE001
        raise CaptureError(f"Could not enumerate the displays ({exc})") from exc
    if not rects:
        rects = [(0, 0, user32.GetSystemMetrics(SM_CXSCREEN),
                  user32.GetSystemMetrics(SM_CYSCREEN))]
    return rects


def _mean_rgb(pixels: bytes, count: int) -> tuple[int, int, int]:
    """Mean RGB of a BGRA buffer (the byte order GDI gives for a 32-bit DIB).

    ``GetDIBits`` with ``BI_RGB``/32 bpp stores the channels as B, G, R, unused,
    so the red channel is the *third* byte of every pixel. Reading them in order
    swapped red and blue on the keyboard.
    """
    if count <= 0:
        raise CaptureError("Empty capture")
    return (sum(pixels[2::4]) // count,
            sum(pixels[1::4]) // count,
            sum(pixels[0::4]) // count)


def screen_rgb(cols: int = THUMB_COLS, rows: int = THUMB_ROWS,
               monitor: int = 0) -> tuple[int, int, int]:
    """Mean RGB of a ``cols`` x ``rows`` downsample of one display.

    The downsample is done by GDI in ``HALFTONE`` mode (a box filter), so the
    mean of the 16x9 result is the screen's average colour — the same value the
    official stack writes with ``0x0E``.
    """
    rects = list_monitors()
    if not rects:
        raise CaptureError("No display available")
    index = max(0, min(len(rects) - 1, int(monitor)))
    left, top, right, bottom = rects[index]
    width, height = max(1, right - left), max(1, bottom - top)

    screen_dc = user32.GetDC(None)
    if not screen_dc:
        raise CaptureError("GetDC failed")
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bmp = gdi32.CreateCompatibleBitmap(screen_dc, cols, rows)
    old = None
    try:
        if not mem_dc or not bmp:
            raise CaptureError("Could not create the capture buffer")
        old = gdi32.SelectObject(mem_dc, bmp)
        gdi32.SetStretchBltMode(mem_dc, HALFTONE)
        if not gdi32.StretchBlt(mem_dc, 0, 0, cols, rows,
                                screen_dc, left, top, width, height, SRCCOPY):
            raise CaptureError("StretchBlt failed")
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = cols
        info.bmiHeader.biHeight = -rows              # top-down
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = BI_RGB
        buf = (ctypes.c_ubyte * (cols * rows * 4))()
        if not gdi32.GetDIBits(mem_dc, bmp, 0, rows, buf, ctypes.byref(info),
                               DIB_RGB_COLORS):
            raise CaptureError("GetDIBits failed")
        pixels = bytes(buf)
    finally:
        if old:
            gdi32.SelectObject(mem_dc, old)
        if bmp:
            gdi32.DeleteObject(bmp)
        if mem_dc:
            gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)

    count = cols * rows
    return _mean_rgb(pixels, count)


# ---------------------------------------------------------------------- audio
CLSCTX_ALL = 0x17
COINIT_MULTITHREADED = 0x00

CLSID_MMDEVICEENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMMDEVICEENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_IAUDIOCLIENT = "{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"
IID_IAUDIOCAPTURECLIENT = "{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"

E_RENDER, E_CONSOLE = 0, 0
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_IEEE_FLOAT = 3
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
ENDPOINT_CHECK_SECONDS = 2.0

# WAVEFORMATEX + the 22-byte extension tail of WAVEFORMATEXTENSIBLE.
class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD), ("extra", ctypes.c_ubyte * 22),
    ]


class _ComPtr:
    """Bare vtable access to a COM interface (no comtypes / pywin32)."""

    def __init__(self, ptr=None):
        self.ptr = ptr

    def _proto(self, index, restype, *argtypes):
        vtable = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])

    def release(self) -> None:
        if self.ptr:
            try:
                self._proto(2, ctypes.c_long)(self.ptr)
            except Exception:  # noqa: BLE001
                pass
            self.ptr = None


def _guid(text: str) -> GUID:
    g = GUID()
    if ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g)) != 0:
        raise CaptureError(f"Invalid GUID {text}")
    return g


class AudioLoopback:
    """WASAPI loopback capture of the default render endpoint, as mono floats.

    ``read()`` returns whatever arrived since the previous call; the samples are
    already downmixed to mono and converted to ``float`` in the -1..1 range.
    """

    def __init__(self, max_seconds: float = 2.0):
        self.rate = 48000
        self.channels = 2
        self.max_samples = int(max_seconds * 48000)
        self._buffer: list[float] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._client = _ComPtr()
        self._capture = _ComPtr()
        self._enum = _ComPtr()
        self._endpoint_id: str | None = None
        self._coinit = False
        self._com_ready = False
        self.error: str | None = None

    # -------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="harmony-audio",
                                        daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if self.error:
                raise CaptureError(self.error)
            if self._com_ready:
                return
            time.sleep(0.02)
        raise CaptureError("Audio capture did not start in time")

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    def read(self) -> list[float]:
        if self.error:
            raise CaptureError(self.error)
        if self._thread is not None and not self._thread.is_alive():
            raise CaptureError("Audio capture stopped")
        with self._lock:
            data = self._buffer
            self._buffer = []
        return data

    # ----------------------------------------------------------------- worker
    def _run(self) -> None:
        try:
            self._coinit = ole32.CoInitializeEx(None, COINIT_MULTITHREADED) in (0, 1)
            self._open()
            self._com_ready = True
            self._loop()
        except CaptureError as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = f"Audio capture failed: {exc}"
        finally:
            self._com_ready = False
            self._close()

    def _default_device(self) -> _ComPtr:
        device_ptr = ctypes.c_void_p()
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(render, console, &dev)
        hr = self._enum._proto(4, ctypes.c_long, ctypes.c_int, ctypes.c_int,
                               ctypes.POINTER(ctypes.c_void_p))(
            self._enum.ptr, E_RENDER, E_CONSOLE, ctypes.byref(device_ptr))
        if hr != 0 or not device_ptr.value:
            if device_ptr.value:
                _ComPtr(device_ptr.value).release()
            raise CaptureError(f"No default audio output (0x{hr & 0xFFFFFFFF:08X})")
        return _ComPtr(device_ptr.value)

    @staticmethod
    def _device_id(device: _ComPtr) -> str:
        text = ctypes.c_void_p()
        try:
            # IMMDevice::GetId allocates a string with CoTaskMemAlloc.
            hr = device._proto(5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                device.ptr, ctypes.byref(text))
            if hr != 0 or not text.value:
                raise CaptureError(f"Could not read the audio output ID (0x{hr & 0xFFFFFFFF:08X})")
            return ctypes.wstring_at(text.value)
        finally:
            if text.value:
                ole32.CoTaskMemFree(text)

    def _check_endpoint(self) -> None:
        device = self._default_device()
        try:
            if self._device_id(device) != self._endpoint_id:
                raise CaptureError("The default audio output changed; reopening capture")
        finally:
            device.release()

    def _open(self) -> None:
        enum_ptr = ctypes.c_void_p()
        client_ptr = ctypes.c_void_p()
        capture_ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(_guid(CLSID_MMDEVICEENUMERATOR)), None,
                                    CLSCTX_ALL, ctypes.byref(_guid(IID_IMMDEVICEENUMERATOR)),
                                    ctypes.byref(enum_ptr))
        if hr != 0 or not enum_ptr.value:
            raise CaptureError(f"Could not open the audio device enumerator (0x{hr & 0xFFFFFFFF:08X})")
        self._enum = _ComPtr(enum_ptr.value)
        device = _ComPtr()
        try:
            device = self._default_device()
            self._endpoint_id = self._device_id(device)
            # IMMDevice::Activate(IID_IAudioClient, CLSCTX_ALL, NULL, &client)
            hr = device._proto(3, ctypes.c_long, ctypes.POINTER(GUID), wintypes.DWORD,
                               ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
                device.ptr, ctypes.byref(_guid(IID_IAUDIOCLIENT)), CLSCTX_ALL, None,
                ctypes.byref(client_ptr))
            if hr != 0 or not client_ptr.value:
                raise CaptureError(f"Could not open the audio client (0x{hr & 0xFFFFFFFF:08X})")
            self._client = _ComPtr(client_ptr.value)

            fmt_ptr = ctypes.POINTER(WAVEFORMATEX)()
            # IAudioClient::GetMixFormat(&fmt)
            hr = self._client._proto(8, ctypes.c_long,
                                     ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)))(
                self._client.ptr, ctypes.byref(fmt_ptr))
            if hr != 0 or not fmt_ptr:
                raise CaptureError(f"Could not read the audio format (0x{hr & 0xFFFFFFFF:08X})")
            try:
                fmt = fmt_ptr.contents
                self.rate = int(fmt.nSamplesPerSec) or 48000
                self.channels = max(1, int(fmt.nChannels))
                self.max_samples = int(2.0 * self.rate)
                self._bits = int(fmt.wBitsPerSample)
                self._tag = int(fmt.wFormatTag)
                if self._tag == WAVE_FORMAT_EXTENSIBLE:
                    # First four bytes of the SubFormat GUID carry the real tag.
                    self._tag = int.from_bytes(bytes(fmt.extra[6:10]), "little")
                if self._bits not in (16, 32):
                    raise CaptureError(f"Unsupported audio format ({self._bits} bit)")

                # IAudioClient::Initialize uses two 64-bit REFERENCE_TIMEs.
                hr = self._client._proto(3, ctypes.c_long, ctypes.c_int, wintypes.DWORD,
                                         ctypes.c_longlong, ctypes.c_longlong,
                                         ctypes.POINTER(WAVEFORMATEX), ctypes.c_void_p)(
                    self._client.ptr, AUDCLNT_SHAREMODE_SHARED,
                    AUDCLNT_STREAMFLAGS_LOOPBACK, 2_000_000, 0, fmt_ptr, None)
                if hr != 0:
                    raise CaptureError("Could not start the loopback capture "
                                       f"(0x{hr & 0xFFFFFFFF:08X})")
            finally:
                ole32.CoTaskMemFree(ctypes.cast(fmt_ptr, ctypes.c_void_p))
            # IAudioClient::GetService(IID_IAudioCaptureClient, &capture)
            hr = self._client._proto(14, ctypes.c_long, ctypes.POINTER(GUID),
                                     ctypes.POINTER(ctypes.c_void_p))(
                self._client.ptr, ctypes.byref(_guid(IID_IAUDIOCAPTURECLIENT)),
                ctypes.byref(capture_ptr))
            if hr != 0 or not capture_ptr.value:
                raise CaptureError("Could not get the capture client "
                                   f"(0x{hr & 0xFFFFFFFF:08X})")
            self._capture = _ComPtr(capture_ptr.value)
            # IAudioClient::Start()
            start_hr = self._client._proto(10, ctypes.c_long)(self._client.ptr)
            if start_hr != 0:
                raise CaptureError(f"Could not start the audio stream (0x{start_hr & 0xFFFFFFFF:08X})")
        finally:
            device.release()

    def _loop(self) -> None:
        frames_ready = wintypes.UINT()
        get_packet = self._capture._proto(5, ctypes.c_long, ctypes.POINTER(wintypes.UINT))
        get_buffer = self._capture._proto(
            3, ctypes.c_long, ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong))
        release = self._capture._proto(4, ctypes.c_long, wintypes.UINT)
        next_endpoint_check = time.monotonic() + ENDPOINT_CHECK_SECONDS

        while not self._stop.is_set():
            if time.monotonic() >= next_endpoint_check:
                self._check_endpoint()
                next_endpoint_check = time.monotonic() + ENDPOINT_CHECK_SECONDS
            hr = get_packet(self._capture.ptr, ctypes.byref(frames_ready))
            if hr != 0:
                raise CaptureError(f"Audio device unavailable (0x{hr & 0xFFFFFFFF:08X})")
            if not frames_ready.value:
                self._stop.wait(0.005)
                continue
            data_ptr = ctypes.POINTER(ctypes.c_ubyte)()
            count = wintypes.UINT()
            flags = wintypes.DWORD()
            device_pos = ctypes.c_ulonglong()
            qpc = ctypes.c_ulonglong()
            hr = get_buffer(self._capture.ptr, ctypes.byref(data_ptr), ctypes.byref(count),
                            ctypes.byref(flags), ctypes.byref(device_pos),
                            ctypes.byref(qpc))
            if hr < 0:
                raise CaptureError(f"Audio buffer unavailable (0x{hr & 0xFFFFFFFF:08X})")
            if hr != 0:   # AUDCLNT_S_BUFFER_EMPTY: no buffer to release
                self._stop.wait(0.005)
                continue
            try:
                if flags.value & AUDCLNT_BUFFERFLAGS_SILENT:
                    chunk = [0.0] * count.value
                else:
                    chunk = self._to_mono(data_ptr, count.value)
                with self._lock:
                    self._buffer.extend(chunk)
                    excess = len(self._buffer) - self.max_samples
                    if excess > 0:
                        del self._buffer[:excess]
            finally:
                hr = release(self._capture.ptr, count.value)
                if hr != 0:
                    raise CaptureError(f"Audio buffer release failed (0x{hr & 0xFFFFFFFF:08X})")
            if self._stop.is_set():
                break

    def _to_mono(self, data_ptr, count: int) -> list[float]:
        """Downmix one capture packet to mono floats."""
        step = self.channels
        total = count * step
        if total <= 0:
            return []
        if self._bits == 32 and self._tag == WAVE_FORMAT_IEEE_FLOAT:
            values = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_float))
            scale = 1.0
        elif self._bits == 32:
            values = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_int32))
            scale = 1.0 / 2147483648.0
        else:
            values = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_int16))
            scale = 1.0 / 32768.0
        if step == 1:
            return [values[i] * scale for i in range(total)]
        inv = scale / step
        return [sum(values[i + c] for c in range(step)) * inv
                for i in range(0, total, step)]

    def _close(self) -> None:
        try:
            if self._client.ptr:
                self._client._proto(11, ctypes.c_long)(self._client.ptr)   # Stop
        except Exception:  # noqa: BLE001
            pass
        self._capture.release()
        self._client.release()
        self._enum.release()
        if self._coinit:
            ole32.CoUninitialize()
            self._coinit = False


# ------------------------------------------------------------------- spectrum
class Spectrum:
    """Turn a mono sample stream into ``bands`` levels on a 0..6 scale.

    The mapping mirrors what ``rhythm_service`` feeds the keyboard: a log-spaced
    filterbank over the audible range, normalised against a slowly decaying peak
    so quiet and loud passages both use the full 7-step scale.
    """

    def __init__(self, bands: int = 42, size: int = 512, rate: int = 12000,
                 low: float = 40.0, high: float = 16000.0, curve: float = 0.7,
                 decay: float = 0.985, attack: float = 0.5):
        self.bands = bands
        self.size = size
        self.rate = max(4000, int(rate))
        self.low = low
        self.high = min(high, self.rate / 2.0 - 100.0)
        self.curve = curve
        self.decay = decay
        self.attack = attack
        self.peak = 1e-4
        self._window = [0.5 - 0.5 * math.cos(2 * math.pi * i / (size - 1))
                        for i in range(size)]
        self._bit = size.bit_length() - 1
        # Twiddle factors per stage, precomputed: w^k for k in 0..half-1.
        self._tw: list[list[tuple[float, float]]] = []
        length = 2
        while length <= size:
            half = length >> 1
            angle = -2.0 * math.pi / length
            self._tw.append([(math.cos(angle * k), math.sin(angle * k))
                             for k in range(half)])
            length <<= 1
        self._ranges = self._band_ranges()

    def _band_ranges(self) -> list[tuple[int, int, float]]:
        """Bin ranges (inclusive start, exclusive end, weight) for each band."""
        nyquist = self.rate / 2.0
        edges = [self.low * (self.high / self.low) ** (i / self.bands)
                 for i in range(self.bands + 1)]
        ranges: list[tuple[int, int, float]] = []
        for i in range(self.bands):
            lo = int(edges[i] / nyquist * self.size / 2)
            hi = int(edges[i + 1] / nyquist * self.size / 2) + 1
            lo = max(1, min(self.size // 2 - 1, lo))
            hi = max(lo + 1, min(self.size // 2, hi))
            ranges.append((lo, hi, 1.0 / (hi - lo)))
        return ranges

    def _fft(self, samples: list[float]) -> list[complex]:
        """In-place iterative radix-2 FFT over a real, windowed input."""
        n = self.size
        bits = self._bit
        re = [0.0] * n
        im = [0.0] * n
        window = self._window
        for i in range(n):
            j = int(format(i, f"0{bits}b")[::-1], 2) if bits else i
            re[j] = samples[i] * window[i]

        for stage, tw in enumerate(self._tw):
            half = 1 << stage
            length = half << 1
            for start in range(0, n, length):
                for k in range(half):
                    wr, wi = tw[k]
                    i1 = start + k
                    i2 = i1 + half
                    ar = re[i1]
                    ai = im[i1]
                    br = re[i2]
                    bi = im[i2]
                    tr = br * wr - bi * wi
                    ti = br * wi + bi * wr
                    re[i1] = ar + tr
                    im[i1] = ai + ti
                    re[i2] = ar - tr
                    im[i2] = ai - ti
        return [complex(re[i], im[i]) for i in range(n)]

    def levels(self, samples: list[float], gain: float = 1.0) -> list[int]:
        """Quantise the newest ``size`` samples into ``bands`` levels 0..6.

        ``gain`` scales the normalised result, so the same music can drive the
        bars harder or softer without changing the auto-gain reference.
        """
        window = samples[-self.size:]
        if len(window) < self.size:
            window = [0.0] * (self.size - len(window)) + window
        spec = self._fft(window)
        half = self.size // 2
        power = [abs(spec[i]) ** 2 for i in range(half)]

        mags = []
        for lo, hi, weight in self._ranges:
            total = 0.0
            for i in range(lo, hi):
                total += power[i]
            mags.append(math.sqrt(total * weight))

        current = max(mags) if mags else 0.0
        if current > self.peak:
            # Ease the peak upwards: a single loud frame must not rescale every
            # band at once (that made the whole display collapse and recover).
            self.peak += (current - self.peak) * self.attack
        else:
            self.peak = max(current, self.peak * self.decay, 1e-6)
        levels = []
        gain = max(0.05, min(8.0, float(gain)))
        for value in mags:
            norm = min(1.0, (value / self.peak) ** self.curve * gain)
            levels.append(max(0, min(6, int(round(norm * 6)))))
        return levels
