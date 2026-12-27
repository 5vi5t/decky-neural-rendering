"""Read-only evidence for a connected game's current Proton process, not its profile."""
from collections import deque
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import stat
import time


# Linux /proc/<pid>/maps identifies files by device + inode even inside a Steam
# container or with a different drive letter. Never match just a DLL basename.
def identity(info):
    return (os.major(info.st_dev), os.minor(info.st_dev), info.st_ino)


def mapped(proc, files):
    found = set()
    with (proc / 'maps').open('rb') as maps:
        for line in maps:
            if b'/' not in line:
                continue
            _, _, _, dev, inode, _ = line.split(None, 5)
            if int(inode) in files:
                major, minor = dev.split(b':')
                found.add((int(major, 16), int(minor, 16), int(inode)))
    return found


def start_ticks(proc):
    # Field 22, after the parenthesized comm (which can itself contain ')').
    return int((proc / 'stat').read_bytes().rsplit(b') ', 1)[1].split()[19])


def unreal_targets(root):
    # Only conventional UE paths immediately under the connected Steam game.
    # Do not recurse into a library, follow links or suggest CrashReportClient.
    for pattern in ('Binaries/Win64/*.[eE][xX][eE]', '*/Binaries/Win64/*.[eE][xX][eE]'):
        for path in root.glob(pattern):
            if any(word in path.name.lower() for word in ('crash', 'launcher', 'setup', 'uninstall', 'prereq', 'anticheat')):
                continue
            try:
                if path.resolve() == path and path.is_file():
                    yield path
            except OSError:
                continue


def processes(targets, files):
    keys = {identity(path.stat()): path for path in targets}
    inodes = {key[2] for key in keys} | {info.st_ino for info in files.values()}
    prefixes = tuple(os.fsencode(path.name).lower()[:15] for path in targets)
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            # Proton normally sets comm to the first 15 bytes of the EXE.
            name = (proc / 'comm').read_bytes().rstrip(b'\n').lower()
            if not (name.startswith(prefixes) or name.endswith(b'.exe') or name.startswith(b'wine')):
                # Unreal and other engines can rename the main thread.
                image = (proc / 'exe').readlink().name.lower()
                if not (image.startswith('wine') or image.endswith('.exe')):
                    continue
            ticks = start_ticks(proc)
            images = mapped(proc, inodes)
            matches = images.intersection(keys)
            if matches and start_ticks(proc) == ticks:
                started = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME) + ticks / os.sysconf('SC_CLK_TCK')
                for key in matches:
                    yield keys[key], started, {name for name, info in files.items() if identity(info) in images}
        except (OSError, ValueError, IndexError):
            continue  # Exited, or maps restricted. Steam may still see the app.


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


def evidence(data, mode, fresh, previous_size=None):
    """Interpret Linux nr_pe_session.cpp and nr_reshade_addon.cpp in file order.

    Reports have no timestamp. Trust only a recent final report or one seen
    arriving between two recent polls; an unrelated append is not a heartbeat.
    """
    initialized = active = model = None
    served = set()
    pending = None
    matching = disabled = False
    last_frames = None
    report_end = 0
    offset = 0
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
        return {'reason': 'no-log'}
    recent = fresh and (report_end == len(data) or previous_size is not None and report_end > previous_size)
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


class Monitor:
    def __init__(self):
        self.samples = deque(maxlen=12)
        self.last = None

    def inspect(self, record):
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
        if not record.get('appid', '').startswith('shortcut-'):
            alternatives = sorted(unreal_targets(root), key=lambda p: ('-shipping.exe' not in p.name.lower(), str(p)))[:16]
        try:
            matches = list(processes([exe, *alternatives], files))
        except OSError:
            return {'reason': 'access'}
        # A UE bootstrapper can stay running while a child renders. Never
        # transfer the parent's DLLs or log evidence to that other process.
        for path, _, _ in matches:
            if path != exe:
                return {'game': True, 'reason': 'other-exe', 'other': str(path.relative_to(root))}
        hint = {'candidate': str(alternatives[0].relative_to(root))} if alternatives else {}
        if len(matches) != 1:
            return {**hint, 'reason': 'ambiguous' if matches else 'no-exe'}
        _, started, loaded = matches[0]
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
        path = root / 'dlssnr-amd.log'
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as log:
                info = os.fstat(log.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mtime < started:
                    return {**result, 'reason': 'no-log'}
                # Normal logs are small. Fail closed if session boundaries
                # are missing, e.g. a very large trace or a truncated write.
                log.seek(max(0, info.st_size - LIMIT))
                data = log.read(LIMIT)
        except OSError:
            return {**result, 'reason': 'no-log'}
        now = time.time()
        key = (path, info.st_dev, info.st_ino, round(started))
        # Remember the oldest recent boundary, not just the previous poll:
        # unrelated lines after a heartbeat shouldn't make it flicker.
        samples = self.samples
        if samples and (samples[-1][0] != key or samples[-1][2] > len(data)):
            samples.clear()
        while samples and now - samples[0][1] >= 25:
            samples.popleft()
        before = samples[0][2] if samples else None
        samples.append((key, now, len(data)))
        state = evidence(data, mode, 0 <= now - info.st_mtime < 25, before)
        end = state.pop('reportOffset', 0)
        # The log has no timestamps. Only a final report has a usable mtime.
        identity = key, info.st_size - len(data) + end
        if end and end == len(data):
            self.last = identity, info.st_mtime
        if end and self.last and self.last[0] == identity:
            state['age'] = max(0, int(now - self.last[1]))
        return {**result, **state}
