"""Read-only evidence for a connected game's current Proton process, plus process/GPU checks."""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import stat
import threading
import time
from typing import Any

# Linux /proc/<pid>/maps identifies files by device + inode even inside a Steam
# container or with a different drive letter. Never match just a DLL basename.
def identity(info):
    return (os.major(info.st_dev), os.minor(info.st_dev), info.st_ino)


def mapped(proc: Path, inodes_bytes: set[bytes] | set[int]):
    # Accept either pre-encoded bytes (fast path) or ints (backwards compatible).
    if inodes_bytes and isinstance(next(iter(inodes_bytes)), int):
        targets = {str(i).encode() for i in inodes_bytes}
    else:
        targets = inodes_bytes
    found = set()
    with (proc / 'maps').open('rb') as maps:
        for line in maps:
            if b'/' not in line:
                continue
            parts = line.split(None, 5)
            if len(parts) < 5 or parts[4] not in targets:
                continue
            major, minor = parts[3].split(b':')
            found.add((int(major, 16), int(minor, 16), int(parts[4])))
    return found


def start_ticks(proc: Path) -> int:
    # Field 22, after the parenthesized comm (which can itself contain ')').
    return int((proc / 'stat').read_bytes().rsplit(b') ', 1)[1].split()[19])


HELPER_EXE_WORDS = (
    'crash', 'crs-handler', 'crs-video', 'errorreporter',
    'launcher', 'setup', 'uninstall', 'prereq', 'anticheat',
    'cef', 'webhelper', 'overlay', 'worker', 'updater', 'helper', 'eos',
)


def unreal_targets(root: Path):
    # Only conventional UE paths immediately under the connected Steam game.
    # Do not recurse into a library, follow links or suggest helper/crash binaries.
    for pattern in ('Binaries/Win64/*.[eE][xX][eE]', '*/Binaries/Win64/*.[eE][xX][eE]'):
        for path in root.glob(pattern):
            lowered = path.name.lower()
            if any(word in lowered for word in HELPER_EXE_WORDS):
                continue
            try:
                if path.resolve() == path and path.is_file():
                    yield path
            except OSError:
                continue


def _inspect_proc(proc: Path, keys: dict, inodes_bytes: set[bytes], prefixes: tuple[bytes, ...], files: dict, uid: int):
    if proc.stat().st_uid != uid:
        return []
    # Proton normally sets comm to the first 15 bytes of the EXE.
    name = (proc / 'comm').read_bytes().rstrip(b'\n').lower()
    if not (name.startswith(prefixes) or name.endswith(b'.exe') or name.startswith(b'wine')):
        # Unreal and other engines can rename the main thread.
        image = (proc / 'exe').readlink().name.lower()
        if not (image.startswith('wine') or image.endswith('.exe')):
            return []
    ticks = start_ticks(proc)
    images = mapped(proc, inodes_bytes)
    matches = images.intersection(keys)
    if matches and start_ticks(proc) == ticks:
        started = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME) + ticks / os.sysconf('SC_CLK_TCK')
        loaded = {fname for fname, info in files.items() if identity(info) in images}
        return [(keys[key], started, loaded, proc.name) for key in matches]
    return []


def processes(targets, files, preferred_pid: str | None = None):
    keys = {identity(path.stat()): path for path in targets}
    inodes = {key[2] for key in keys} | {info.st_ino for info in files.values()}
    inodes_bytes = {str(ino).encode() for ino in inodes}
    prefixes = tuple(os.fsencode(path.name).lower()[:15] for path in targets)
    uid = os.getuid()
    seen: set[str] = set()

    if preferred_pid:
        proc = Path('/proc') / preferred_pid
        seen.add(preferred_pid)
        try:
            for item in _inspect_proc(proc, keys, inodes_bytes, prefixes, files, uid):
                yield item[:3]
        except (OSError, ValueError, IndexError):
            pass

    for proc in Path('/proc').glob('[0-9]*'):
        if proc.name in seen:
            continue
        try:
            for item in _inspect_proc(proc, keys, inodes_bytes, prefixes, files, uid):
                yield item[:3]
        except (OSError, ValueError, IndexError):
            continue  # Exited, or maps restricted. Steam may still see the app.


def _processes_with_pid(targets, files, preferred_pid: str | None = None):
    keys = {identity(path.stat()): path for path in targets}
    inodes = {key[2] for key in keys} | {info.st_ino for info in files.values()}
    inodes_bytes = {str(ino).encode() for ino in inodes}
    prefixes = tuple(os.fsencode(path.name).lower()[:15] for path in targets)
    uid = os.getuid()
    seen: set[str] = set()
    if preferred_pid:
        proc = Path('/proc') / preferred_pid
        seen.add(preferred_pid)
        try:
            for item in _inspect_proc(proc, keys, inodes_bytes, prefixes, files, uid):
                yield item
        except (OSError, ValueError, IndexError):
            pass
    for proc in Path('/proc').glob('[0-9]*'):
        if proc.name in seen:
            continue
        try:
            for item in _inspect_proc(proc, keys, inodes_bytes, prefixes, files, uid):
                yield item
        except (OSError, ValueError, IndexError):
            continue


def require_closed(appid: str, exe: str) -> None:
    """Refuse file mutations while the target game EXE or Steam app is running."""
    path = Path(exe)
    if path.is_file() and next(processes([path], {}), None):
        raise ValueError('Close the game, then try again.')
    steam_id_str = appid.split('-')[-1]
    steam_id = steam_id_str.encode()
    ids = {key + steam_id for key in (b'SteamAppId=', b'SteamGameId=')}
    if appid.startswith('shortcut-') and steam_id_str.isdigit():
        # Non-Steam shortcuts use 64-bit SteamGameId = (uint64(appid) << 32) | 0x02000000.
        game_id_64 = str((int(steam_id_str) << 32) | 0x02000000).encode()
        ids.add(b'SteamGameId=' + game_id_64)
    win_path = 'z:' + exe.replace('/', '\\')
    paths_lower = {os.fsencode(exe).lower(), os.fsencode(win_path).lower()}
    uid = os.getuid()
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if proc.stat().st_uid != uid:
                continue
            cmdline = (proc / 'cmdline').read_bytes()
            args_lower = {arg.lower() for arg in cmdline.split(b'\0') if arg}
            running = not paths_lower.isdisjoint(args_lower)
            if not running and steam_id != b'0':
                comm = (proc / 'comm').read_bytes().rstrip(b'\n').lower()
                # Wineserver helpers can briefly retain SteamAppId after the game exits.
                if comm != b'wineserver':
                    running = not ids.isdisjoint((proc / 'environ').read_bytes().split(b'\0'))
            if running:
                raise ValueError('Close the game, then try again.')
        except OSError:
            continue  # Exited or inaccessible process.


# Known AMD RDNA 4 (Navi 44 / Navi 48, Radeon RX 9000 series) PCI device IDs.
RDNA4_PCI_IDS = frozenset({
    '0x7550', '0x7551', '0x7552', '0x7553', '0x7590', '0x7591', '0x7592',
})


def detect_gpu() -> dict[str, Any]:
    """Best-effort Linux DRM PCI inspection to warn early on unsupported GPUs."""
    drm = Path('/sys/class/drm')
    if not drm.is_dir():
        return {'status': 'unknown'}
    vendors: list[tuple[str, str]] = []
    for card in sorted(drm.glob('card[0-9]*')):
        if '-' in card.name:
            continue
        device_dir = card / 'device'
        try:
            vendor = (device_dir / 'vendor').read_text().strip().lower()
            device = (device_dir / 'device').read_text().strip().lower()
            vendors.append((vendor, device))
        except OSError:
            continue
    if not vendors:
        return {'status': 'unknown'}
    if any(v == '0x1002' and d in RDNA4_PCI_IDS for v, d in vendors):
        return {'status': 'rdna4', 'devices': [f'{v}:{d}' for v, d in vendors]}
    if any(v == '0x1002' for v, _ in vendors):
        return {'status': 'amd-other', 'devices': [f'{v}:{d}' for v, d in vendors]}
    return {'status': 'non-amd', 'devices': [f'{v}:{d}' for v, d in vendors]}


@lru_cache(maxsize=8)
def digest(path, dev, ino, size, modified, changed):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb') as f:
        info = os.fstat(f.fileno())
        if stat.S_ISREG(info.st_mode) and info.st_size <= 128 * 1024**2 and (dev, ino) == (info.st_dev, info.st_ino):
            return hashlib.file_digest(f, 'sha256').hexdigest()
    return None


MODEL = r'(CC_(?:SMALL_FP8|SILVER_AARDWOLD)(?:_OPTIMIZED)?)'
SERVING = re.compile(MODEL + r' serving; ')
REQUEST = re.compile(r'network ' + MODEL + r' (?:at start |\((?:menu|hotkey|dlssnr-amd.ini)\))')
CACHE_HIT = re.compile(r'runtime cache hit: \d+x\d+, \d+ built, \d+ live features(?:, history started afresh)?')
WINDOW = re.compile(r'last \d+ s: (\d{1,20}) evaluations ran NR, \d+ passed the frame through \(([^)]*)\)')
FRAMES = re.compile(r'frames: (\d{1,20}) enhanced, (\d{1,20}) declined;')
SWITCH = re.compile(r'RenoDX-style option: NR (on|off) \(')
HEADER = re.compile(r'dlssnr-amd\.asi .+ loaded by |ReShade add-on loaded from ')
LIMIT = 1024 * 1024


def _header_matches(data: bytes, mode: str) -> bool:
    for raw in data.splitlines(keepends=True):
        if not raw.startswith(b'[nr] ') or not raw.endswith(b'\n'):
            continue
        line = raw[5:].rstrip(b'\r\n').decode('utf-8', 'replace')
        if HEADER.match(line):
            return line.startswith('ReShade') == (mode == 'ReShade')
    return False


def evidence(data, mode, fresh, previous_size=None, *, base_offset=0, initial_matching=False, truncated=False):
    """Interpret Linux nr_pe_session.cpp and nr_reshade_addon.cpp in file order.

    Reports have no timestamp. Trust only a recent final report or one seen
    arriving between two recent polls; an unrelated append is not a heartbeat.
    """
    initialized = active = model = None
    served = set()
    pending = None
    matching = initial_matching
    disabled = False
    last_frames = None
    report_end = 0
    offset = base_offset
    for raw in data.splitlines(keepends=True):
        offset += len(raw)
        if not raw.startswith(b'[nr] ') or not raw.endswith(b'\n'):
            continue
        line = raw[5:].rstrip(b'\r\n').decode('utf-8', 'replace')
        if HEADER.match(line):
            served.clear()
            pending = None
            disabled = False
            report_end = 0
            matching = line.startswith('ReShade') == (mode == 'ReShade')
            initialized = active = model = last_frames = None
            continue
        if not matching:
            continue
        if line.startswith(('session:', "the game's device is being destroyed; closing the session",
                            'Vulkan model: the game destroys', 'std::terminate:')):
            served.clear()
            pending = None
            initialized = active = False
            model = last_frames = None
        elif line.startswith('session root '):
            served.clear()
            pending = None
            initialized = active = model = last_frames = None
        elif match := SERVING.match(line):
            initialized, model = True, match[1]
            served.add(model)
            pending = None
        elif match := REQUEST.match(line):
            # The previous network can keep running while a switch is pending.
            pending = match[1]
            if model != pending:
                model = None
        elif CACHE_HIT.fullmatch(line):
            # Linux select_runtime only logs a hit for e.net == net_want.
            # In the managed single-layer setup, pair that confirmation with
            # the last switch and a named runtime from this session only.
            initialized = True
            if pending in served:
                model = pending
            pending = None
        elif line.startswith('network built at '):
            initialized = True
        elif match := SWITCH.match(line):
            disabled = match[1] == 'off'
            active = False if disabled else None
        elif match := WINDOW.match(line):
            running = match[2] == 'running now'
            if running or int(match[1]) > 0:
                initialized = True
            active = running and int(match[1]) > 0
            report_end = offset
        elif mode == 'ReShade' and (match := FRAMES.match(line)):
            # These counters are cumulative, unlike the 10-second window.
            enhanced, declined = int(match[1]), int(match[2])
            if enhanced:
                initialized = True
            if last_frames is not None and enhanced >= last_frames:
                active = enhanced > last_frames
            else:
                active = True if enhanced and not declined else False if not enhanced else None
            last_frames = enhanced
            report_end = offset
        elif line.startswith(('watchdog: no frame', 'D3D12 interop failed', 'MinHook could not start')) or 'NR does not run' in line:
            active = False
    if not matching:
        return {'reason': 'log-too-large' if truncated else 'no-log'}
    end_offset = base_offset + len(data)
    recent = fresh and (report_end == end_offset or (previous_size is not None and report_end > previous_size))
    reason = 'waiting'
    if disabled:
        active, reason = False, 'disabled'
    elif active is not None:
        if not recent:
            reason = 'stale-inactive' if not active else 'stale'
            active = None
        else:
            reason = 'report' if active else 'inactive'
    return dict(initialized=initialized, active=active, model=model, reason=reason,
                reportOffset=report_end, source='dlssnr-amd.log')


class _AppMonitorState:
    def __init__(self):
        self.samples: deque = deque(maxlen=12)
        self.last = None
        self.last_pid: str | None = None
        self.log_cache: tuple[tuple, bytes, int, bool, bool] | None = None


class Monitor:
    def __init__(self):
        self._lock = threading.Lock()
        self._states: dict[str, _AppMonitorState] = {}

    def _state_for(self, appid: str) -> _AppMonitorState:
        state = self._states.get(appid)
        if state is None:
            state = _AppMonitorState()
            self._states[appid] = state
        return state

    def inspect(self, record):
        appid = record.get('appid', '')
        root = Path(record['directory'])
        exe = Path(record['exe'])
        try:
            exe.stat()
        except FileNotFoundError:
            return {'reason': 'missing-exe' if root.is_dir() else 'missing-drive'}
        except OSError:
            return {'reason': 'access'}
        mode = record['mode']
        addon = ('OptiScaler/plugins/dlssnr-amd.asi' if mode == 'OptiScaler' else
                 'dlssnr_amd.addon' + ('32' if record['architecture'] == 'x86' else '64'))
        files = {}
        for name in ('dxgi.dll', addon):
            path = root / name
            try:
                info = path.lstat()
                if stat.S_ISREG(info.st_mode) and path.resolve() == path:
                    files[name] = info
            except OSError:
                continue
        alternatives = []
        if not appid.startswith('shortcut-'):
            alternatives = [
                p for p in sorted(unreal_targets(root), key=lambda p: ('-shipping.exe' not in p.name.lower(), str(p)))[:16]
                if p != exe
            ]
        with self._lock:
            preferred_pid = self._state_for(appid).last_pid
        try:
            matches = list(_processes_with_pid([exe, *alternatives], files, preferred_pid))
        except OSError:
            return {'reason': 'access'}
        # A UE bootstrapper can stay running while a child renders. Prefer the
        # child shipping process if the connected EXE did not load the proxy.
        primary = [m for m in matches if m[0] == exe]
        others = [m for m in matches if m[0] != exe]
        if others and not (len(primary) == 1 and 'dxgi.dll' in primary[0][2]):
            return {'game': True, 'reason': 'other-exe', 'other': str(others[0][0].relative_to(root))}
        hint = {'candidate': str(alternatives[0].relative_to(root))} if alternatives else {}
        if len(primary) > 1:
            # Crash reporters (e.g. PlayStation crs-handler.exe) can map the game EXE
            # read-only without loading the graphics proxy; disambiguate via dxgi.dll.
            with_host = [m for m in primary if 'dxgi.dll' in m[2]]
            if len(with_host) == 1:
                primary = with_host
        if len(primary) != 1:
            return {**hint, 'reason': 'ambiguous' if primary else 'no-exe'}
        _, started, loaded, pid = primary[0]
        result = {'game': True}
        expected = {item['path']: item['sha256'] for item in record['files']}
        for name in ('dxgi.dll', addon):
            if name not in loaded:
                if name == 'dxgi.dll':
                    result['host'] = False
                return {**result, **hint, 'reason': 'no-host' if name == 'dxgi.dll' else 'no-addon'}
            f = files[name]
            if not expected.get(name) or digest(root / name, f.st_dev, f.st_ino, f.st_size,
                                               f.st_mtime_ns, f.st_ctime_ns) != expected[name]:
                return {**result, 'reason': 'changed'}
            if name == 'dxgi.dll':
                result['host'] = True
        log_path = root / 'dlssnr-amd.log'
        try:
            with os.fdopen(os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as log:
                info = os.fstat(log.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mtime + 2.0 < started:
                    return {**result, 'reason': 'no-log'}
                file_sig = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, mode)
                with self._lock:
                    app_state = self._state_for(appid)
                    app_state.last_pid = pid
                    cached = app_state.log_cache
                if cached and cached[0] == file_sig:
                    _, data, base_offset, initial_matching, truncated = cached
                else:
                    truncated = info.st_size > LIMIT
                    initial_matching = False
                    if truncated:
                        head = log.read(8192)
                        initial_matching = _header_matches(head, mode)
                    base_offset = max(0, info.st_size - LIMIT)
                    log.seek(base_offset)
                    data = log.read(LIMIT)
                    with self._lock:
                        self._state_for(appid).log_cache = (file_sig, data, base_offset, initial_matching, truncated)
        except OSError:
            return {**result, 'reason': 'no-log'}
        now = time.time()
        key = (log_path, info.st_dev, info.st_ino, round(started))
        with self._lock:
            app_state = self._state_for(appid)
            samples = app_state.samples
            if samples and (samples[-1][0] != key or samples[-1][2] > info.st_size):
                samples.clear()
            while samples and now - samples[0][1] >= 25:
                samples.popleft()
            before = samples[0][2] if samples else None
            samples.append((key, now, info.st_size))
            state = evidence(
                data, mode, 0 <= now - info.st_mtime < 25, before,
                base_offset=base_offset, initial_matching=initial_matching, truncated=truncated,
            )
            end = state.pop('reportOffset', 0)
            report_id = (key, end)
            if end and end == info.st_size:
                app_state.last = (report_id, info.st_mtime)
            if end and app_state.last and app_state.last[0] == report_id:
                state['age'] = max(0, int(now - app_state.last[1]))
        return {**result, **state}
