"""One writer. Persist intent before the first rename; manifest is the commit point."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

try:
    import dnr_log
    from dnr_store import fsync_dir
except ModuleNotFoundError:
    from py_modules import dnr_log
    from py_modules.dnr_store import fsync_dir


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(path: Path):
    """TOCTOU-safe SHA-256 of a regular file (refuses symlinks and FIFOs)."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or path.resolve() != path:
        raise ValueError(f'Not a regular game path: {path}')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f'Not a regular game path: {path}') from exc
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError(f'Not a regular game path: {path}')
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def root_id(path: Path):
    if not path.is_dir() or path.resolve() != path:
        raise ValueError(f'Game folder unavailable: {path}. Check the drive.')
    return path.stat().st_ino


def check_root(record):
    folder = Path(record['directory'])
    inode = root_id(folder)
    if record.get('inode', inode) != inode:
        raise ValueError('Game folder replaced. Check the original drive before continuing.')
    return folder


def original(record, entry, game_path):
    rel = entry['path']
    meta = entry.get('original') or {}
    if record['format'] != 2 or meta.get('state') not in ('absent', 'saved'):
        raise ValueError(f'Unknown original: {rel}. Review legacy backups first.')
    if meta['state'] == 'absent':
        return None
    source = game_path(Path(record['backup']), rel)
    if (
        meta.get('path') != rel
        or not source.is_file()
        or source.stat().st_size != meta.get('size')
        or fingerprint(source) != meta.get('sha256')
    ):
        raise ValueError(f'Missing or damaged original: {source}. Restore a verified copy here and retry.')
    return source


def describe(source, rel):
    if source is None:
        return {'state': 'absent'}
    value = fingerprint(source)
    if not value:
        raise ValueError(f'Missing original: {source}')
    return dict(state='saved', path=rel, size=source.stat().st_size, sha256=value)


def legacy(record, game_path):
    if record['format'] == 2:
        return None
    states = {}
    for item in record['files']:
        rel = item['path']
        backup = game_path(Path(record['backup']), rel)
        states[rel] = describe(backup if backup.exists() else None, rel)
    return {'token': digest([record, states]), 'states': states}


def _store_read(store, appid):
    return store.read_manifest(appid) if hasattr(store, 'read_manifest') else store._read_manifest(appid)


def _store_save(store, manifest):
    return store.save_manifest(manifest) if hasattr(store, 'save_manifest') else store._save_manifest(manifest)


def _store_delete(store, appid):
    if hasattr(store, 'delete_manifest'):
        store.delete_manifest(appid)
    else:
        store._manifest_path(appid).unlink()


def _store_data(store) -> Path:
    return store.data_dir() if hasattr(store, 'data_dir') else store._data()


def recover(store, journal: Path):
    # Idempotent, including interruption during rollback or post-commit cleanup.
    data = json.loads(journal.read_text())
    current = _store_read(store, data['appid'])
    committed = not current if data['remove'] else current and current.get('transaction') == data['id']
    if not committed and digest(current) != data['before']:
        raise ValueError('Record changed during recovery. Keep the journal and backups.')
    for path, inode in data['roots'].items():
        if root_id(Path(path)) != inode:
            raise ValueError('Original drive unavailable during recovery')
    for row in reversed(data['files']):
        path, saved = Path(row['path']), Path(row['saved'])
        if path.resolve() != path or saved.resolve() != saved or saved.parent != path.parent:
            raise ValueError(f'Unsafe recovery path: {path}')
        if saved.exists():
            if fingerprint(saved) != row['old']:
                raise ValueError(f'Changed rollback file: {saved}')
            if committed:
                saved.unlink()
            elif fingerprint(path) == row['old']:
                saved.unlink()
            elif fingerprint(path) in (None, row['new']):
                saved.replace(path)
            else:
                raise ValueError(f'External changes during recovery: {path}')
        elif not committed:
            actual = fingerprint(path)
            if actual != row['old']:
                if row['old'] is None and actual == row['new']:
                    path.unlink()
                else:
                    raise ValueError(f'Cannot safely roll back: {path}')
    if not committed:
        for folder in data['created']:
            try:
                Path(folder).rmdir()
            except OSError:
                pass  # never delete non-empty directories
    journal.unlink()
    fsync_dir(journal.parent)
    return bool(committed)


def commit(store, appid, roots, plan, manifest, guard, copy, atomic, verify=lambda: None):
    """Plan rows: (destination, source or None, pre-image hash, post-image hash)
    or optional 5-tuple with verified_copy flag/size."""
    journal = _store_data(store) / 'transaction.json'
    if journal.exists():
        raise ValueError('Pending transaction. Recover files first.')
    token = uuid.uuid4().hex
    before = _store_read(store, appid)
    if manifest:
        manifest['transaction'] = token
    data: dict = dict(
        id=token,
        appid=appid,
        before=digest(before),
        remove=manifest is None,
        roots={str(p): root_id(p) for p in roots},
        files=[],
    )
    created = set()
    normalized_plan = []
    for item in plan:
        if len(item) == 5:
            path, source, old, new, stream_copy = item
        else:
            path, source, old, new = item
            stream_copy = None
        if path.resolve() != path or not any(root in path.parents for root in roots):
            raise ValueError(f'Unsafe path: {path}')
        for parent in path.parents:
            if parent.exists():
                if not parent.is_dir():
                    raise ValueError(f'Not a directory: {parent}')
                break
            created.add(parent)
        saved = path.with_name('.dnr-' + uuid.uuid4().hex)
        data['files'].append(dict(path=str(path), saved=str(saved), old=old, new=new))
        normalized_plan.append((path, source, old, new, stream_copy))
    data['created'] = sorted(map(str, created), key=len, reverse=True)
    guard()
    with atomic(journal) as temp:
        temp.write_text(json.dumps(data))
        with temp.open('rb') as stream:
            os.fsync(stream.fileno())
    fsync_dir(journal.parent)
    try:
        for row, (path, source, old, new, stream_copy) in zip(data['files'], normalized_plan):
            if path.resolve() != path or fingerprint(path) != old:
                raise ValueError(f'File changed during operation: {path}')
            if old:
                if source and path.suffix in ('.ini', '.profile'):
                    try:
                        os.link(path, row['saved'])  # no gap for the live INI reader
                    except OSError:
                        # Fallback for filesystems without hardlink support (exFAT, FAT32, some FUSE mounts).
                        copy(path, Path(row['saved']))
                else:
                    path.replace(row['saved'])
            if source:
                if stream_copy is not None:
                    stream_copy(source, path)
                else:
                    copy(source, path)
                    if fingerprint(path) != new:
                        raise ValueError(f'Copy verification failed: {path}')
        guard()
        verify()
        if manifest:
            _store_save(store, manifest)
        else:
            _store_delete(store, appid)
    except Exception as original_exc:
        try:
            recovered = recover(store, journal)
        except Exception as recovery_exc:
            dnr_log.error('Transaction recovery failed after %s: %s', original_exc, recovery_exc)
            raise ValueError(f'{original_exc} (recovery failed: {recovery_exc})') from original_exc
        if not recovered:
            raise
    else:
        recover(store, journal)
