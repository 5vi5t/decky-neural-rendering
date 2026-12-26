"""Read Steam library metadata only. Never run or parse shortcut command lines."""
from __future__ import annotations

from pathlib import Path
import re
import struct

# Fallback when Steam's appStore has not loaded. Match runtime families, not
# substrings of game titles (e.g. Proton Pulse or Half-Life: Alyx).
TOOL = re.compile(
    r'^(?:(?:legacy[ _-]*)?steam[ _-]*(?:linux[ _-]*runtime|runtime|works[ _-]*common[ _-]*redist\w*|vr|link)'
    r'|(?:ge[- ]?)?proton(?:[ _-]*(?:\d|experimental|hotfix|next|easyanticheat|battleye|ge\b)|$)'
    r'|steam[ _-]*linux[ _-]*runtime\w*|steamworks[ _-]*sdk|steam[ _-]*controller[ _-]*configs'
    r'|steam[ _-]*redistributables|soldier[ _-]*runtime|source sdk|steamworks shared)', re.I)
TOOL_IDS = {'228980', '250820', '1070560', '1391110', '1493710', '1628350', '1826330', '1887720'}


def is_tool(appid, name, directory):
    return appid in TOOL_IDS or any(TOOL.match(s.strip()) for s in (name, directory))


def read_shortcuts(file: Path):
    """Binary KeyValues: objects, NUL-terminated UTF-8 strings and uint32s."""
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

    def obj(depth):
        nonlocal pos
        if depth > 8:
            raise ValueError('Invalid shortcut nesting')
        fields = {}
        while pos < len(data):
            tag = data[pos]
            pos += 1
            if tag == 8:
                return fields
            key = string().casefold()
            if tag == 0:
                fields[key] = obj(depth + 1)
            elif tag == 1:
                fields[key] = string()
            elif tag == 2 and pos + 4 <= len(data):
                fields[key] = struct.unpack_from('<I', data, pos)[0]
                pos += 4
            else:
                raise ValueError('Unknown or truncated shortcut field')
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
        except (ValueError, OSError):
            # A different account or a partial Steam write must not hide games.
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            appid, name, exe = (item.get(k) for k in ('appid', 'appname', 'exe'))
            if not (isinstance(appid, int) and appid and isinstance(name, str) and name.strip()
                    and isinstance(exe, str) and exe.strip()):
                continue
            path = Path(exe.strip().strip('"'))
            if path.parts[:1] == ('~',):
                path = home.joinpath(*path.parts[1:])
            # A relative path is meaningful only with an absolute StartDir.
            start = item.get('startdir')
            if not path.is_absolute() and isinstance(start, str):
                path = Path(start.strip().strip('"')) / path
            direct = path.is_absolute() and path.suffix.casefold() == '.exe'
            yield {'appid': f'shortcut-{account}-{appid}', 'name': name.strip(),
                   'install_dir': str(path.parent) if direct else '',
                   'shortcut': str(path) if direct else '', 'account': account}
