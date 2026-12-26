"""Optional installed-emulator frame readers for the portable package."""
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET

_recent_failures = {}
_preferred_readers = {}


def resolve_mumu_instance_index(root: Path, port: int) -> int | None:
    """Resolve a MuMu 12 VM index via .nemu port-forwarding XML, then port formula."""
    matches: set[int] = set()
    vms_dir = Path(root) / 'vms'
    if vms_dir.is_dir():
        for config in vms_dir.glob('MuMuPlayer-12.0-*/*.nemu'):
            inst = re.fullmatch(r'MuMuPlayer-12\.0-(\d+)', config.parent.name)
            if not inst or config.stem != config.parent.name:
                continue
            try:
                for node in ET.parse(config).getroot().iter():
                    if (node.tag.rsplit('}', 1)[-1] == 'Forwarding'
                            and node.get('hostip') in (None, '', '127.0.0.1', '0.0.0.0')
                            and node.get('proto') == '1'
                            and node.get('guestport') == '5555'
                            and node.get('hostport') == str(port)):
                        matches.add(int(inst[1]))
            except (OSError, ET.ParseError):
                continue
    if len(matches) == 1:
        return next(iter(matches))
    if len(matches) > 1:
        return None
    fixed = {5555: 0, 16384: 0, 5557: 1, 16416: 1, 16448: 2}.get(port)
    if fixed is not None:
        return fixed
    if port >= 16384 and (port - 16384) % 32 == 0:
        return (port - 16384) // 32
    if 5555 <= port <= 5755 and (port - 5555) % 2 == 0:
        return (port - 5555) // 2
    return None


def reset_capture_probe(adb_path, port):
    """An explicit connection check may retry an unavailable SDK immediately."""
    target = (str(Path(adb_path).resolve()), port)
    for key in list(_recent_failures):
        if key[:2] == target:
            _recent_failures.pop(key, None)


def _valid_native_shape(shape, screen_size) -> bool:
    if not isinstance(shape, tuple) or len(shape) != 3 or shape[2] != 3:
        return False
    h, w = int(shape[0]), int(shape[1])
    if not isinstance(screen_size, (tuple, list)) or len(screen_size) != 2:
        return h > 0 and w > 0
    min_s = min(int(screen_size[0]), int(screen_size[1]))
    max_s = max(int(screen_size[0]), int(screen_size[1]))
    if min_s <= 0 or max_s <= 0 or min(w, h) < min_s or max(w, h) < max_s:
        return False
    return min(abs(w * max_s - h * min_s), abs(h * max_s - w * min_s)) <= max_s


class PortableNativeCapture:
    def __init__(self, adb_path, port, screen_size, *, preference='auto', dimension_provider=None):
        from core.ldplayer_capture import LDPlayerCapture
        from core.nemu_ipc_capture import NemuIpcCapture
        self.backend = 'adb-png'
        self.failures = []
        self.active = None
        self.dimensions = {}
        self._next = 0
        self.candidates = []
        self._cooldown = False
        self._screen_size = tuple(screen_size) if isinstance(screen_size, (tuple, list)) else (720, 1280)
        adb = Path(adb_path).resolve()
        self._key = (str(adb), port, preference)
        previous = _recent_failures.get(self._key)
        if previous is not None and time.monotonic() - previous[0] < 30:
            self.failures = ['native_probe_cooldown'] + list(previous[1])
            self.dimensions.update(previous[2])
            self._cooldown = True
            return
        if preference in {'auto', 'ldplayer'} and (adb.parent / 'ldconsole.exe').is_file():
            # Share the same observed dimensions across the two documented
            # PIDs; a failed SDK must not repeat expensive display queries.
            observed = []
            def dimensions():
                if not observed:
                    from core.ldplayer_capture import discover_display_dimensions
                    try:
                        observed.append(dimension_provider() if dimension_provider is not None else
                                        discover_display_dimensions(adb, port))
                    except (OSError, RuntimeError, ValueError) as exc:
                        observed.append(exc)
                if isinstance(observed[0], Exception):
                    raise observed[0]
                return observed[0]
            # Both PID fields belong to the same explicitly selected list2
            # instance. SDK sample and current Maa versions use different ones.
            for pid_kind in ('player', 'vbox'):
                self.candidates.append((f'ldplayer-opengl:{pid_kind}',
                    lambda kind=pid_kind: LDPlayerCapture(adb, port, screen_size, pid_kind=kind,
                                                         dimension_provider=dimensions)))
        if preference in {'auto', 'mumu'}:
            for root in list(adb.parents)[:5]:
                sdk = root / 'nx_device/12.0/shell/sdk/external_renderer_ipc.dll'
                if sdk.is_file():
                    index = resolve_mumu_instance_index(root, port)
                    if index is not None:
                        self.candidates.append(('mumu-ipc', lambda home=root, number=index: NemuIpcCapture(home, number)))
                    break
        preferred = _preferred_readers.get(self._key)
        self.candidates.sort(key=lambda row: row[0] != preferred)
        if not self.candidates:
            self.failures.append('installed_emulator_sdk_not_found_for_selected_adb_and_port')

    @property
    def available(self):
        return self.active is not None

    def read_image(self):
        import numpy as np
        if self._cooldown:
            return None
        while self.active is not None or self._next < len(self.candidates):
            name = self.backend
            try:
                if self.active is None:
                    name, factory = self.candidates[self._next]
                    self._next += 1
                    self.active = factory()
                    self.active.start()
                image = self.active.read_image()
                dims = getattr(self.active, 'dimensions', None)
                if isinstance(dims, dict):
                    self.dimensions.update(dims)
                if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
                        or image.ndim != 3 or image.shape[2] != 3 or not image.size
                        or not _valid_native_shape(image.shape, self._screen_size)):
                    raise RuntimeError('native_frame_invalid')
                self.backend = name
                _preferred_readers[self._key] = name
                _recent_failures.pop(self._key, None)
                return image
            except Exception as exc:
                dims = getattr(self.active, 'dimensions', None)
                if isinstance(dims, dict):
                    self.dimensions.update(dims)
                self.failures.append(f'{name}:{type(exc).__name__}:{exc}')
                self.close()
        _recent_failures[self._key] = (time.monotonic(), list(self.failures), dict(self.dimensions))
        return None

    def close(self):
        active, self.active = self.active, None
        self.backend = 'adb-png'
        if active is not None:
            try:
                active.close()
            except Exception:
                pass

    def diagnostics(self):
        return {'backend': self.backend, 'native_available': self.available,
                'fallback_reasons': list(self.failures), 'dimensions': dict(self.dimensions)}
