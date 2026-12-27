"""One writer. Persist intent before the first rename; manifest is the commit point."""

import hashlib
import json
import os
import stat
import uuid
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or path.resolve() != path:
        raise ValueError(f'Not a regular game path: {path}')
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def root_id(path):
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


def recover(plugin, journal):
    # Idempotent, including interruption during rollback or post-commit cleanup.
    data = json.loads(journal.read_text())
    current = plugin._read_manifest(data['appid'])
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
    return bool(committed)


def commit(plugin, appid, roots, plan, manifest, guard, copy, atomic, verify=lambda: None):
    """Plan rows: destination, source or None, pre-image hash, post-image hash."""
    journal = plugin._data() / 'transaction.json'
    if journal.exists():
        raise ValueError('Pending transaction. Recover files first.')
    token = uuid.uuid4().hex
    before = plugin._read_manifest(appid)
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
    for path, source, old, new in plan:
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
    data['created'] = sorted(map(str, created), key=len, reverse=True)
    guard()
    with atomic(journal) as temp:
        temp.write_text(json.dumps(data))
        with temp.open('rb') as stream:
            os.fsync(stream.fileno())
    try:
        for row, (path, source, old, new) in zip(data['files'], plan):
            if path.resolve() != path or fingerprint(path) != old:
                raise ValueError(f'File changed during operation: {path}')
            if old:
                if source and path.suffix in ('.ini', '.profile'):
                    os.link(path, row['saved'])  # no gap for the live INI reader
                else:
                    path.replace(row['saved'])
            if source:
                copy(source, path)
                if fingerprint(path) != new:
                    raise ValueError(f'Copy verification failed: {path}')
        guard()
        verify()
        if manifest:
            plugin._save_manifest(manifest)
        else:
            plugin._manifest_path(appid).unlink()
    except Exception:
        if not recover(plugin, journal):
            raise
    else:
        recover(plugin, journal)
