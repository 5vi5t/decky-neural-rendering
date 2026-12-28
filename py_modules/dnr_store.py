"""Durable file storage, atomic writes with fsync, manifests, receipts, presets and launch state."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
from typing import Any, Iterator

try:
    import dnr_log
except ModuleNotFoundError:
    from py_modules import dnr_log

MANIFEST_VERSION = 2
MAX_RECEIPTS = 100
RECEIPT_TTL_SECONDS = 7 * 86400
APPID_RE = re.compile(r'(?:shortcut-[0-9]+-)?[0-9]+')
OPERATION_RE = re.compile(r'[a-zA-Z0-9-]{8,80}')


def fsync_dir(directory: Path) -> None:
    """Best-effort fsync of a directory so atomic renames survive power cuts."""
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0)
    try:
        fd = os.open(directory, flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


@contextmanager
def atomic_file(path: Path, *, sync: bool = True) -> Iterator[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        yield temp
        if sync and temp.exists():
            try:
                with temp.open('rb') as stream:
                    os.fsync(stream.fileno())
            except OSError:
                pass
        temp.replace(path)
        if sync:
            fsync_dir(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def game_path(directory: Path, relative: str) -> Path:
    path = directory / relative
    if directory not in path.parents or '..' in path.parts or path.resolve() != path:
        raise ValueError(f'Not a regular game path: {relative}')
    return path


def copy_to(source: Path, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_file(path) as temp:
        shutil.copy2(source, temp)


def verified_copy_to(source: Path, path: Path, expected_size: int | None, expected_sha256: str) -> None:
    """Single-pass streaming copy from source to path with size + SHA-256 verification."""
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    digest = hashlib.sha256()
    copied = 0
    with atomic_file(path) as temp:
        with os.fdopen(os.open(source, flags), 'rb') as src, temp.open('wb') as dst:
            info = os.fstat(src.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f'Not a regular file: {source}')
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
                digest.update(chunk)
                copied += len(chunk)
        if expected_size is not None and copied != expected_size:
            raise ValueError('Unexpected size: incomplete or incompatible file')
        if digest.hexdigest() != expected_sha256:
            raise ValueError('SHA-256 mismatch: damaged or incompatible file')
        try:
            shutil.copymode(source, temp)
        except OSError:
            pass


class ManifestStore:
    """Encapsulates Decky runtime directory persistence (manifests, profiles, receipts, presets)."""

    def __init__(self, data_dir_fn):
        self._data_dir_fn = data_dir_fn

    def data_dir(self) -> Path:
        root = Path(self._data_dir_fn()).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def manifest_path(self, appid: str) -> Path:
        if not APPID_RE.fullmatch(appid):
            raise ValueError('invalid Steam app ID')
        path = self.data_dir() / 'installs' / f'{appid}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def profile_path(self, appid: str) -> Path:
        return self.manifest_path(appid).with_suffix('.profile')

    def read_manifest(self, appid: str) -> dict[str, Any] | None:
        path = self.manifest_path(appid)
        if not path.exists() and not path.is_symlink():
            return None
        if path.is_symlink() or not path.is_file():
            raise ValueError('Unsafe install record')
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('format') not in (1, MANIFEST_VERSION) or value.get('appid') != appid:
            raise ValueError('Invalid install record; refusing to overwrite it')
        return value

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        with atomic_file(self.manifest_path(manifest['appid'])) as temp:
            temp.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')

    def delete_manifest(self, appid: str) -> None:
        self.manifest_path(appid).unlink()

    def iter_manifests(self) -> Iterator[tuple[str, dict[str, Any]]]:
        installs = self.data_dir() / 'installs'
        if not installs.is_dir():
            return
        for path in installs.glob('*.json'):
            appid = path.stem
            if not APPID_RE.fullmatch(appid):
                dnr_log.warning('Skipping non-appid manifest file: %s', path.name)
                continue
            try:
                record = self.read_manifest(appid)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                dnr_log.warning('Skipping corrupt manifest %s: %s', path.name, exc)
                continue
            if record is not None:
                yield appid, record

    def receipt_path(self, operation: str) -> Path:
        if not OPERATION_RE.fullmatch(operation):
            raise ValueError('Invalid operation ID')
        root = self.data_dir() / 'receipts'
        root.mkdir(exist_ok=True)
        return root / operation

    def prune_receipts(self, *, keep: int = MAX_RECEIPTS, ttl: int = RECEIPT_TTL_SECONDS) -> None:
        root = self.data_dir() / 'receipts'
        if not root.is_dir():
            return
        cutoff = time.time() - ttl
        entries: list[tuple[float, Path]] = []
        for item in root.glob('*'):
            if not item.is_file():
                continue
            try:
                mtime = item.stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff:
                item.unlink(missing_ok=True)
            else:
                entries.append((mtime, item))
        if len(entries) > keep:
            entries.sort(key=lambda pair: pair[0], reverse=True)
            for _, item in entries[keep:]:
                item.unlink(missing_ok=True)

    def cleanup_orphaned_temps(self) -> None:
        """Remove stale tmp* scratch dirs left behind by crashes when no transaction is active."""
        data = self.data_dir()
        if (data / 'transaction.json').exists():
            return
        for item in data.glob('tmp*'):
            if item.is_symlink():
                continue
            try:
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                elif item.is_file():
                    item.unlink(missing_ok=True)
            except OSError as exc:
                dnr_log.warning('Could not remove stale scratch %s: %s', item.name, exc)

    def _presets_path(self, appid: str) -> Path:
        if not APPID_RE.fullmatch(appid):
            raise ValueError('invalid Steam app ID')
        root = self.data_dir() / 'presets'
        root.mkdir(parents=True, exist_ok=True)
        return root / f'{appid}.json'

    def read_presets(self, appid: str) -> dict[str, dict[str, Any]]:
        path = self._presets_path(appid)
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as exc:
            dnr_log.warning('Corrupt presets for %s: %s', appid, exc)
            return {}

    def save_preset(self, appid: str, slot: str, name: str, values: dict[str, str]) -> dict[str, dict[str, Any]]:
        if slot not in ('A', 'B'):
            raise ValueError('Invalid preset slot')
        clean_name = str(name).strip()[:40]
        if not clean_name:
            raise ValueError('Preset name required')
        if not isinstance(values, dict):
            raise ValueError('Invalid preset values')
        current = self.read_presets(appid)
        current[slot] = {'name': clean_name, 'values': {str(k): str(v) for k, v in values.items()}}
        with atomic_file(self._presets_path(appid)) as temp:
            temp.write_text(json.dumps(current, indent=2) + '\n', encoding='utf-8')
        return current

    def delete_preset(self, appid: str, slot: str) -> dict[str, dict[str, Any]]:
        if slot not in ('A', 'B'):
            raise ValueError('Invalid preset slot')
        current = self.read_presets(appid)
        current.pop(slot, None)
        with atomic_file(self._presets_path(appid)) as temp:
            temp.write_text(json.dumps(current, indent=2) + '\n', encoding='utf-8')
        return current

    def _launch_store_path(self) -> Path:
        return self.data_dir() / 'steam-launch.json'

    def _read_launch_store(self) -> dict[str, Any]:
        path = self._launch_store_path()
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as exc:
            dnr_log.warning('Corrupt steam-launch.json: %s', exc)
            return {}

    def get_steam_launch(self, appid: str) -> dict[str, str] | None:
        if not APPID_RE.fullmatch(appid):
            raise ValueError('invalid Steam app ID')
        entry = self._read_launch_store().get(appid)
        return entry if isinstance(entry, dict) else None

    def set_steam_launch(self, appid: str, account: str, value: str | None) -> None:
        if not APPID_RE.fullmatch(appid):
            raise ValueError('invalid Steam app ID')
        store = self._read_launch_store()
        if value is None:
            store.pop(appid, None)
        else:
            store[appid] = {'value': str(value), 'account': str(account or '')}
        with atomic_file(self._launch_store_path()) as temp:
            temp.write_text(json.dumps(store, indent=2) + '\n', encoding='utf-8')
