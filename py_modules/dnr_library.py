"""Read Steam library metadata only. Never run or parse shortcut command lines."""
from __future__ import annotations

import os
from pathlib import Path
import re
import struct
from typing import Any

try:
    import dnr
    import dnr_log
    import dnr_runtime
except ModuleNotFoundError:
    from py_modules import dnr, dnr_log, dnr_runtime

# Fallback when Steam's appStore has not loaded. Match runtime families, not
# substrings of game titles (e.g. Proton Pulse or Half-Life: Alyx).
TOOL = re.compile(
    r'^(?:(?:legacy[ _-]*)?steam[ _-]*(?:linux[ _-]*runtime|runtime|works[ _-]*common[ _-]*redist\w*|vr|link)'
    r'|(?:ge[- ]?)?proton(?:[ _-]*(?:\d|experimental|hotfix|next|easyanticheat|battleye|ge\b)|$)'
    r'|steam[ _-]*linux[ _-]*runtime\w*|steamworks[ _-]*sdk|steam[ _-]*controller[ _-]*configs'
    r'|steam[ _-]*redistributables|soldier[ _-]*runtime|source sdk|steamworks shared)', re.I)
TOOL_IDS = {'228980', '250820', '1070560', '1391110', '1493710', '1628350', '1826330', '1887720'}

UPSCALER_HINTS = {
    'nvngx_dlss.dll', 'libxess.dll', 'libxess_dx11.dll', 'ffx_fsr2_api_x64.dll',
    'ffx_fsr3upscaler_x64.dll', 'amd_fidelityfx_dx12.dll', 'sl.dlss.dll',
}
IGNORED_EXE_TOKENS = (
    'crashreport', 'crashpad', 'crs-handler', 'crs-video', 'errorreporter',
    'easyanticheat', 'eac_launcher', 'uninstall', 'setup', 'redist', 'prereq',
)
SKIP_WALK_DIRS = frozenset({'.git', '__pycache__', 'shadercache', 'paks'})


def is_tool(appid, name, directory):
    return appid in TOOL_IDS or any(TOOL.match(s.strip()) for s in (name, directory))


def unescape_vdf(value: str) -> str:
    return re.sub(r'\\(["\\])', r'\1', value)


def vdf_value(text: str, key: str) -> str:
    match = re.search(rf'"{re.escape(key)}"\s+"((?:\\.|[^"\\])*)"', text, re.I)
    return unescape_vdf(match.group(1)) if match else ''


def pe_architecture(path: Path) -> str | None:
    try:
        with path.open('rb') as source:
            if source.read(2) != b'MZ':
                return None
            source.seek(0x3C)
            offset = struct.unpack('<I', source.read(4))[0]
            source.seek(offset)
            if source.read(4) != b'PE\0\0':
                return None
            machine = struct.unpack('<H', source.read(2))[0]
    except (OSError, struct.error):
        return None
    return {0x14C: 'x86', 0x8664: 'x86_64'}.get(machine)


def _extract_quoted_path(raw: str) -> str:
    text = raw.strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 1:
            return text[1:end]
    return text.strip('"')


def _expand_home(raw: str, home: Path) -> Path:
    path = Path(raw)
    if path.parts[:1] == ('~',):
        return home.joinpath(*path.parts[1:])
    return path


def read_shortcuts(file: Path):
    """Binary KeyValues: objects, UTF-8/UTF-16 strings, int/uint/float/ptr/color/uint64."""
    with file.open('rb') as stream:
        data = stream.read(16 * 1024**2 + 1)
    if len(data) > 16 * 1024**2:
        raise ValueError('Oversized shortcuts.vdf')
    pos = 0

    def string():
        nonlocal pos
        end = data.index(b'\0', pos)
        value = data[pos:end].decode('utf-8', errors='replace')
        pos = end + 1
        return value

    def wstring():
        nonlocal pos
        start = pos
        while pos + 2 <= len(data):
            if data[pos:pos + 2] == b'\0\0':
                value = data[start:pos].decode('utf-16-le', errors='replace')
                pos += 2
                return value
            pos += 2
        raise ValueError('Unterminated UTF-16 shortcut string')

    def obj(depth):
        nonlocal pos
        if depth > 8:
            raise ValueError('Invalid shortcut nesting')
        fields = {}
        while pos < len(data):
            tag = data[pos]
            pos += 1
            if tag in (8, 11):  # End of table / alternate end marker.
                return fields
            key = string().casefold()
            if tag == 0:
                fields[key] = obj(depth + 1)
            elif tag == 1:
                fields[key] = string()
            elif tag in (2, 5, 6) and pos + 4 <= len(data):  # uint32 / ptr / color
                fields[key] = struct.unpack_from('<I', data, pos)[0]
                pos += 4
            elif tag == 3 and pos + 4 <= len(data):  # float32
                fields[key] = struct.unpack_from('<f', data, pos)[0]
                pos += 4
            elif tag == 4:  # UTF-16 string
                fields[key] = wstring()
            elif tag == 7 and pos + 8 <= len(data):  # uint64
                fields[key] = struct.unpack_from('<Q', data, pos)[0]
                pos += 8
            elif tag == 10 and pos + 8 <= len(data):  # int64
                fields[key] = struct.unpack_from('<q', data, pos)[0]
                pos += 8
            else:
                raise ValueError(f'Unknown or truncated shortcut field (tag {tag})')
        raise ValueError('Unterminated shortcuts object')

    records = obj(0).get('shortcuts')
    if not isinstance(records, dict):
        raise ValueError('Missing shortcuts object')
    return records.values()


def shortcut_games(root: Path, home: Path):
    for file in (root / 'userdata').glob('*/config/shortcuts.vdf'):
        account = file.parents[1].name
        if not re.fullmatch('[0-9]+', account) or not file.is_file():
            continue
        try:
            entries = read_shortcuts(file)
        except (ValueError, OSError) as exc:
            # A different account or a partial Steam write must not hide games.
            dnr_log.warning('Failed to read %s: %s', file, exc)
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            appid, name, exe = (item.get(k) for k in ('appid', 'appname', 'exe'))
            if not (isinstance(appid, int) and appid and isinstance(name, str) and name.strip()
                    and isinstance(exe, str) and exe.strip()):
                continue
            path = _expand_home(_extract_quoted_path(exe), home)
            # A relative path is meaningful only with an absolute StartDir.
            start = item.get('startdir')
            if not path.is_absolute() and isinstance(start, str) and start.strip():
                start_path = _expand_home(_extract_quoted_path(start), home)
                if start_path.is_absolute():
                    path = start_path / path
            direct = path.is_absolute() and path.suffix.casefold() == '.exe'
            yield {'appid': f'shortcut-{account}-{appid}', 'name': name.strip(),
                   'install_dir': str(path.parent) if direct else '',
                   'shortcut': str(path) if direct else '', 'account': account}


def steam_roots(user_home: str | Path) -> list[Path]:
    home = Path(user_home).expanduser()
    candidates = [
        home / '.local/share/Steam',
        home / '.steam/steam',
        home / '.steam/root',
        home / '.var/app/com.valvesoftware.Steam/.local/share/Steam',
    ]
    roots: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_dir() and resolved not in roots:
            roots.append(resolved)
    for root in list(roots):
        file = root / 'steamapps/libraryfolders.vdf'
        if not file.is_file():
            continue
        try:
            content = file.read_text(encoding='utf-8', errors='replace')
        except OSError as exc:
            dnr_log.warning('Failed reading %s: %s', file, exc)
            continue
        for line in content.splitlines():
            stripped = line.lstrip()
            if stripped.startswith('//'):
                continue
            for encoded in re.findall(r'"path"\s+"((?:\\.|[^"\\])*)"', stripped):
                path = Path(unescape_vdf(encoded)).expanduser().resolve()
                if path.is_dir() and path not in roots:
                    roots.append(path)
    return roots


def scan_games(user_home: str | Path, is_managed_fn) -> list[dict[str, Any]]:
    home = Path(user_home)
    found: dict[str, dict[str, Any]] = {}
    for root in steam_roots(home):
        for shortcut in shortcut_games(root, home):
            found.setdefault(shortcut['appid'], shortcut)
        apps = root / 'steamapps'
        if not apps.is_dir():
            continue
        common_resolved = (apps / 'common').resolve()
        for manifest in apps.glob('appmanifest_*.acf'):
            try:
                text = manifest.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            appid = vdf_value(text, 'appid')
            install_dir = vdf_value(text, 'installdir')
            name = vdf_value(text, 'name')
            if not re.fullmatch('[0-9]+', appid) or not name:
                continue
            if is_tool(appid, name, install_dir) and not is_managed_fn(appid):
                continue
            game = (apps / 'common' / install_dir).resolve()
            if game.is_dir() and common_resolved in game.parents:
                found[appid] = {'appid': appid, 'name': name, 'install_dir': str(game)}
    return sorted(found.values(), key=lambda game: game['name'].casefold())


def _single_pass_walk(root: Path) -> tuple[list[Path], str]:
    """Scan a Steam game directory in one os.walk pass for both EXEs and upscaler hints."""
    executables: list[Path] = []
    hint = ''
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        # Skip huge asset/cache subtrees and symlinks.
        dirnames[:] = [
            d for d in dirnames
            if d.casefold() not in SKIP_WALK_DIRS and not (current / d).is_symlink()
        ]
        in_optiscaler = 'optiscaler' in (part.casefold() for part in current.parts)
        for name in filenames:
            lowered = name.casefold()
            if lowered.endswith('.exe'):
                executables.append(current / name)
            elif not hint and not in_optiscaler and lowered in UPSCALER_HINTS:
                candidate = current / name
                if candidate.is_file() and not candidate.is_symlink():
                    hint = str(candidate)
    return executables, hint


def scan_targets(
    game: dict[str, Any],
    user_home: str | Path,
    picked_exe: str | None,
    recorded_exe: str | None,
) -> list[dict[str, str]]:
    direct = 'shortcut' in game
    home = Path(user_home)
    if direct:
        # Explicit paths only for wrappers. For a direct shortcut, also
        # check conventional Unreal siblings, never walk a shared parent.
        paths = [picked_exe, recorded_exe, game['shortcut']]
        candidates = [Path(p) for p in paths if p and Path(p).is_absolute()]
        root = Path(game['install_dir']).resolve() if game['shortcut'] else None
        if root and root.is_dir() and root != home.resolve() and root.stat().st_uid == home.stat().st_uid:
            candidates.extend(
                p for p in dnr_runtime.unreal_targets(root)
                if p.name.lower().endswith('-win64-shipping.exe')
            )
        candidates = list(dict.fromkeys(candidates))
        hint = ''
    else:
        root = Path(game['install_dir']).resolve()
        candidates, hint = _single_pass_walk(root)

    def hint_in_dir(directory: Path) -> str:
        try:
            for entry in directory.iterdir():
                if entry.name.casefold() in UPSCALER_HINTS and entry.is_file() and not entry.is_symlink():
                    return str(entry)
        except OSError:
            pass
        return ''

    result: list[dict[str, str]] = []
    home_uid = home.stat().st_uid if direct and home.exists() else None
    for executable in candidates:
        lowered = executable.name.casefold()
        if (not lowered.endswith('.exe') or any(token in lowered for token in IGNORED_EXE_TOKENS)
                or executable.is_symlink() or not executable.is_file()):
            continue
        architecture = pe_architecture(executable)
        if not architecture:
            continue
        executable = executable.resolve()
        directory = executable.parent
        local_hint = hint
        if direct:
            if home_uid is not None and directory.stat().st_uid != home_uid:
                continue
            if not os.access(directory, os.W_OK):
                continue
            local_hint = hint_in_dir(directory)
        elif root != directory and root not in directory.parents:
            continue
        result.append({
            'exe': str(executable),
            'directory': str(directory),
            'architecture': architecture,
            'hint': local_hint,
            'automatic': dnr.choose('Auto', architecture, local_hint),
        })

    def unreal(path: Path) -> bool:
        return (path.parent.as_posix().casefold().endswith('/binaries/win64')
                and path.name.casefold().endswith('-shipping.exe'))

    has_unreal = any(unreal(Path(item['exe'])) for item in result)
    norm = lambda s: re.sub(r'[^a-z0-9]+', '', s.casefold())
    raw_names = [game['name'], root.name if root else '']
    names = {s.casefold() for s in raw_names if s}
    norm_names = {norm(s) for s in raw_names if norm(s)}
    large_threshold = 5 * 1024 * 1024

    def rank(item: dict[str, str]):
        path = Path(item['exe'])
        name = path.name.casefold()
        rel_parts = (
            tuple(p.casefold() for p in path.relative_to(root).parts[:-1])
            if root and root in path.parents else ()
        )
        is_unreal = unreal(path)
        launcher = not is_unreal and ('launcher' in name or (has_unreal and path.parent == root))
        if launcher:
            item['label'] = 'Launcher'
        helper = (
            any(token in name for token in ('helper', 'crash', 'unins0', 'updater', 'benchmark', 'installer', '7za', '7z.exe'))
            or any(any(token in part for token in ('crash', 'redist', 'support', 'installer')) for part in rel_parts)
        )
        shipping = 0 if name.endswith('-win64-shipping.exe') else 1
        stem_cf = path.stem.casefold()
        stem_norm = norm(path.stem)
        exact_name = stem_cf in names or (bool(stem_norm) and stem_norm in norm_names)
        partial_name = (
            not exact_name and len(stem_norm) >= 5
            and any(stem_norm in candidate for candidate in norm_names)
        )
        try:
            is_large = path.stat().st_size >= large_threshold
        except OSError:
            is_large = False
        return (
            shipping if is_unreal else 2,
            launcher,
            helper,
            not name.endswith('-shipping.exe'),
            0 if exact_name else (1 if partial_name else 2),
            not is_large,
            path.parent != root,
            item['architecture'] != 'x86_64',
            str(path).casefold(),
            str(path),
        )

    result.sort(key=rank)
    if result and 'label' not in result[0]:
        result[0]['label'] = 'Recommended'
    return result
