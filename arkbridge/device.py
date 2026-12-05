"""ADB transport using guest pixels; callers own observation freshness and lock scope."""
from __future__ import annotations

import hashlib
from contextlib import ExitStack
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time
import uuid
import zlib


def _png_dimensions(payload: bytes) -> tuple[int, int]:
    if not isinstance(payload, bytes) or not payload.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('ADB did not return a binary PNG screenshot')
    offset, dimensions, has_data = 8, None, False
    while offset + 12 <= len(payload):
        length = struct.unpack('>I', payload[offset:offset+4])[0]
        kind = payload[offset+4:offset+8]
        end = offset + 12 + length
        if end > len(payload):
            raise ValueError('Truncated PNG chunk')
        data = payload[offset+8:offset+8+length]
        crc = struct.unpack('>I', payload[end-4:end])[0]
        if zlib.crc32(kind+data) & 0xffffffff != crc:
            raise ValueError('PNG checksum mismatch')
        if dimensions is None:
            if kind != b'IHDR' or length != 13:
                raise ValueError('PNG IHDR missing')
            dimensions = struct.unpack('>II', data[:8])
            if not all(0 < value <= 32768 for value in dimensions):
                raise ValueError('Invalid PNG dimensions')
        if kind == b'IDAT':
            has_data = True
        if kind == b'IEND':
            if length != 0 or end != len(payload) or not has_data:
                raise ValueError('Invalid PNG end or missing image data')
            return dimensions
        offset = end
    raise ValueError('PNG IEND missing')


class Device:
    def __init__(self, adb_path: str, serial: str, output_dir: str | Path, timeout: float = 20):
        if not str(adb_path).strip() or not str(serial).strip():
            raise ValueError('ADB executable and explicit serial are required')
        if timeout <= 0:
            raise ValueError('Timeout must be positive')
        self.adb_path, self.serial = str(adb_path), str(serial)
        self.output_dir = Path(output_dir).resolve()
        self.timeout = timeout
        self.last_capture: dict | None = None
        # Optional provenance for captures (stage code, turn index, ...). Callers that
        # know where the game is should set this so every screenshot is self-describing;
        # without it downstream evaluation cannot tell which stage a frame belongs to.
        self.capture_context: dict = {}
        # Allow provenance to be supplied without threading it through every action:
        # the battle runner sets ARK_CAPTURE_STAGE / ARK_CAPTURE_TURN for the duration of
        # a stage. Explicit set_capture_context()/env values win over nothing else, so a
        # caller can still override per Device instance.
        env_context = {
            'stage': os.environ.get('ARK_CAPTURE_STAGE'),
            'turn': os.environ.get('ARK_CAPTURE_TURN'),
        }
        self.capture_context.update({
            key: value for key, value in env_context.items() if value not in (None, '')
        })

    def set_capture_context(self, **values) -> None:
        """Attach provenance to every later capture; empty values are dropped."""
        self.capture_context = {
            key: value for key, value in values.items() if value not in (None, '')
        }

    def _run(self, arguments: list[str]) -> bytes:
        return subprocess.run(
            [self.adb_path, '-s', self.serial, *arguments],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=self.timeout, shell=False,
        ).stdout

    def capture(self) -> dict:
        # Invalidate bounds before the external call: an interrupted capture must
        # never silently authorize input against older image dimensions.
        self.last_capture = None
        payload = self._run(['exec-out', 'screencap', '-p'])
        width, height = _png_dimensions(payload)
        identifier = 'obs_' + uuid.uuid4().hex
        self.output_dir.mkdir(parents=True, exist_ok=True)
        image_path = self.output_dir / (identifier + '.png')
        with image_path.open('xb') as handle:
            handle.write(payload)
        record = {
            'id': identifier, 'image': str(image_path), 'width': width, 'height': height,
            'captured_at': time.time(), 'sha256': hashlib.sha256(payload).hexdigest(),
            'coordinate_frame': 'android_guest_pixels',
        }
        if self.capture_context:
            record['context'] = dict(self.capture_context)
        self.last_capture = record
        return dict(record)

    def _point(self, x: int, y: int) -> None:
        if self.last_capture is None:
            raise ValueError('Capture required before input')
        if type(x) is not int or type(y) is not int:
            raise ValueError('Coordinates must be integer guest pixels')
        if not (0 <= x < self.last_capture['width'] and 0 <= y < self.last_capture['height']):
            raise ValueError('Coordinates outside captured guest image bounds')

    def tap(self, x: int, y: int, kind: str = 'tap') -> None:
        """Low-level primitive. Use only under the controller's policy and lock."""
        self._point(x, y)
        argv = {
            'tap': ['shell', 'input', 'tap', str(x), str(y)],
            # Some games ignore pointer events without a touchscreen source.
            'touchscreen': ['shell', 'input', 'touchscreen', 'tap', str(x), str(y)],
            # A near-zero 60 ms downward swipe is the classic fallback tap.
            'swipe': ['shell', 'input', 'swipe', str(x), str(y), str(x), str(y), '60'],
        }
        if kind not in argv:
            raise ValueError("tap kind must be one of 'tap', 'touchscreen', 'swipe'")
        self._run(argv[kind])

    def home(self) -> None:
        self._run(['shell', 'input', 'keyevent', '3'])

    def drag(self, from_x: int, from_y: int, to_x: int, to_y: int, duration_ms: int = 400,
             kind: str = 'touchscreen') -> None:
        """Low-level guest swipe, not a normalized or Windows-screen coordinate API."""
        self._point(from_x, from_y)
        self._point(to_x, to_y)
        if type(duration_ms) is not int or not 1 <= duration_ms <= 10000:
            raise ValueError('Drag duration must be 1..10000 milliseconds')
        source = {'tap': [], 'touchscreen': ['touchscreen']}[kind]
        if kind not in {'tap', 'touchscreen'}:
            raise ValueError("drag kind must be 'tap' or 'touchscreen'")
        argv = ['shell', 'input', *source, 'swipe', str(from_x), str(from_y),
                str(to_x), str(to_y), str(duration_ms)]
        self._run(argv)


class ControllerLock:
    """Exclusive local controller ownership. Stale files require operator recovery."""
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.token: str | None = None
        self._retained = False

    def __enter__(self):
        if self.token is not None:
            raise RuntimeError('ControllerLock is not reentrant')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump({'pid': os.getpid(), 'token': token, 'created_at': time.time()}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        self.token = token
        self._retained = False
        return self

    def retain(self) -> None:
        """Leave an acquired ownership record for explicit operator recovery."""
        if self.token is None:
            raise RuntimeError('Cannot retain an unacquired controller lock')
        self._retained = True

    def __exit__(self, exception_type, exception, traceback):
        token, self.token = self.token, None
        if token is None or self._retained:
            return False
        try:
            current = json.loads(self.path.read_text(encoding='utf-8'))
            if current.get('token') == token:
                self.path.unlink()
        except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
            pass
        return False


class ControllerLease:
    """Acquire a host-wide lock before the output-specific controller lock.

    Construction is side-effect free so a plan may display both lock paths.
    Crashed/stale locks are never automatically removed.
    """
    def __init__(self, output_dir: str | Path):
        self.host_lock_path = Path(tempfile.gettempdir()).resolve() / 'arknights-agent-bridge' / 'controller.lock'
        self.local_lock_path = Path(output_dir).resolve() / 'controller.lock'
        self._stack: ExitStack | None = None
        self._locks: list[ControllerLock] = []

    def __enter__(self):
        if self._stack is not None:
            raise RuntimeError('ControllerLease is not reentrant')
        stack = ExitStack()
        try:
            host_lock = stack.enter_context(ControllerLock(self.host_lock_path))
            local_lock = stack.enter_context(ControllerLock(self.local_lock_path))
        except BaseException:
            stack.close()
            raise
        self._stack = stack
        self._locks = [host_lock, local_lock]
        return self

    def retain(self) -> None:
        """Keep both lock files when an external controller may still be alive."""
        if self._stack is None:
            raise RuntimeError('Cannot retain an unacquired controller lease')
        for lock in self._locks:
            lock.retain()

    def __exit__(self, exception_type, exception, traceback):
        stack, self._stack = self._stack, None
        self._locks = []
        if stack is None:
            return False
        return stack.__exit__(exception_type, exception, traceback)
