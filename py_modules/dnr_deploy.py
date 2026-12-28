"""Game deployment, profile persistence, 3-way INI merge, legacy migration and status."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time
from typing import Any

try:
    import dnr
    import dnr_files as filesys
    import dnr_log
    from dnr_store import copy_to as default_copy_to, game_path, verified_copy_to, MANIFEST_VERSION
except ModuleNotFoundError:
    from py_modules import dnr, dnr_files as filesys, dnr_log
    from py_modules.dnr_store import copy_to as default_copy_to, game_path, verified_copy_to, MANIFEST_VERSION

INI = dnr.INI


def log_position(folder: Path):
    try:
        info = (folder / 'dlssnr-amd.log').lstat()
        if stat.S_ISREG(info.st_mode):
            return info.st_dev, info.st_ino, info.st_size
    except OSError:
        pass
    return None


def switch_event(folder: Path, position, requested: str) -> str:
    # NrToggle::frame logs *transitions*, not initial state. Never treat a
    # previous launch, a hotkey override, or an INI write as an acknowledgement.
    if position is None:
        return 'no-log'
    try:
        path = game_path(folder, 'dlssnr-amd.log')
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as log:
            info = os.fstat(log.fileno())
            if (not stat.S_ISREG(info.st_mode) or position[:2] != (info.st_dev, info.st_ino)
                    or info.st_size < position[2]):
                return 'no-log'
            log.seek(max(position[2], info.st_size - 65536))
            data = log.read(65536)
    except (OSError, ValueError):
        return 'no-log'
    import re
    events = re.findall(rb'^\[nr\] RenoDX-style option: NR (on|off) \(([^\r\n]*)\)\r?\n', data, re.M)
    if not events:
        return 'unconfirmed'
    state, source = events[-1]
    if source != b'[RenoDX] NeuralUplift' or (state == b'on') != (requested == '1'):
        return 'override'
    return 'confirmed'


def differences(record: dict[str, Any], text: str, raw_bytes: bytes | None = None):
    entry = next(item for item in record['files'] if item['path'] == INI)
    values, _ = dnr.parse(text, record['layers'])
    actual = hashlib.sha256(raw_bytes if raw_bytes is not None else text.encode('utf-8')).hexdigest()
    if actual == entry['sha256']:
        return None
    baseline = record.get('snapshot', {})
    changes = {
        key: [baseline.get(key), values.get(key)]
        for key in sorted(values.keys() | baseline.keys())
        if values.get(key) != baseline.get(key)
    }
    return {'hash': actual, 'changes': changes}


def capture_verified_ini(record: dict[str, Any]) -> None:
    # Backup approval never approves external settings. Parse the exact
    # bytes we verified, not a second read or a rendering of the profile.
    ini = game_path(filesys.check_root(record), INI)
    entry = next((item for item in record['files'] if item['path'] == INI), None)
    if entry and ini.is_file():
        raw = ini.read_bytes()
        if hashlib.sha256(raw).hexdigest() == entry['sha256']:
            record['snapshot'] = dnr.parse(dnr.decode_ini(raw), record['layers'])[0]


def deploy_game(
    plugin,
    game: dict[str, Any],
    target: dict[str, str],
    stage: Path,
    info: dict[str, Any],
    replace,
    old: dict[str, Any] | None,
    work,
    *,
    copy_fn,
    atomic_fn,
    require_closed_fn,
    report_fn,
    stream_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    appid = game['appid']
    directory = Path(target['directory'])
    default_ini = 'dlssnr-amd/dlssnr-amd.default.ini'
    if replace == 'preview':
        # Read-only plan: don't stage a second copy of the networks before consent.
        assets = {rel: game_path(stage, rel) for rel in work}
        assets.setdefault(default_ini, assets[INI])
    elif stream_meta is not None:
        # Optimized direct-from-template deployment: only INI files are rendered in temp `work`.
        settings, qualities = plugin._profile_data(appid)
        ini_raw = (stage / INI).read_bytes()
        text = dnr.render(dnr.decode_ini(ini_raw), settings, info['layers'], qualities=qualities)
        rendered_ini = work / INI
        rendered_default = work / default_ini
        rendered_default.parent.mkdir(parents=True, exist_ok=True)
        rendered_ini.write_text(text, encoding='utf-8')
        rendered_default.write_text(text, encoding='utf-8')
        assets = {rel: game_path(stage, rel) for rel in stream_meta}
        assets[INI] = rendered_ini
        assets[default_ini] = rendered_default
    else:
        settings, qualities = plugin._profile_data(appid)
        text = dnr.render(dnr.decode_ini((stage / INI).read_bytes()), settings, info['layers'], qualities=qualities)
        (stage / INI).write_text(text, encoding='utf-8')
        (stage / default_ini).write_text(text, encoding='utf-8')
        assets = {str(f.relative_to(stage)): f for f in stage.rglob('*') if f.is_file()}

    source = filesys.check_root(old) if old else directory
    prior = {game_path(source, e['path']): e for e in old['files']} if old else {}
    # Never replace the game's own Vulkan loader (matches upstream install.sh).
    loader = directory / 'vulkan-1.dll'
    if loader not in prior and loader.exists():
        assets.pop('vulkan-1.dll', None)
    incoming = {game_path(directory, rel): rel for rel in assets}
    report_fn('Checking existing files', 83)
    existing, conflicts, originals = {}, {}, {}
    for path in sorted(prior.keys() | incoming.keys()):
        existing[path] = filesys.fingerprint(path)
        if path in prior:
            originals[path] = filesys.original(old, prior[path], game_path)
        elif existing[path]:
            conflicts[incoming[path]] = existing[path]
            originals[path] = path
    key = filesys.digest([appid, target, info, sorted(assets), conflicts, old])
    if replace == 'preview':
        return dict(
            shared=directory.stat().st_dev == plugin._data().stat().st_dev,
            dataFree=shutil.disk_usage(plugin._data()).free,
            code='conflict' if conflicts else 'clear',
            token=key,
            conflicts=conflicts,
            size=sum(p.stat().st_size for p in assets.values()),
            free=shutil.disk_usage(directory).free,
            backupSize=sum(p.stat().st_size for p in originals.values() if p),
            launch=info['launch'],
        )
    if isinstance(replace, str) and replace != key:
        raise ValueError('File plan changed. Review conflicts again.')
    if conflicts and not replace:
        raise ValueError('Existing files: enable backup and replace or move them first')
    parent = plugin._data() / 'backups' / appid
    parent.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(dir=parent))
    entries, plan = [], []
    preserved_originals: list[dict[str, Any]] = []
    # Preserve previously detached originals across repeated reconnects/mode switches.
    if old and isinstance(old.get('preserved_originals'), list):
        for prev in old['preserved_originals']:
            rel = prev.get('path')
            meta = prev.get('original') or {}
            if rel and meta.get('state') == 'saved':
                prev_src = game_path(Path(old['backup']), rel)
                if prev_src.is_file() and filesys.fingerprint(prev_src) == meta.get('sha256'):
                    copy_fn(prev_src, backup / rel)
                    preserved_originals.append(prev)
    manifest: dict[str, Any] = {
        **info,
        'format': MANIFEST_VERSION,
        'appid': appid,
        'name': game['name'],
        **target,
        'files': entries,
        'backup': str(backup),
        'inode': filesys.root_id(directory),
        'snapshot': dnr.parse(text, info['layers'])[0],
    }
    use_stream = stream_meta is not None and copy_fn is default_copy_to
    try:
        for path, current in existing.items():
            entry = prior.get(path)
            rel = incoming.get(path)
            original = originals.get(path)
            edited = entry and current and current != entry['sha256']
            if edited and entry['path'] not in ('ReShade.ini', 'ReShadePreset.ini', 'OptiScaler.ini'):
                raise ValueError(f"Externally edited {entry['path']}; review before updating")
            if rel:
                meta = entry['original'] if entry else filesys.describe(original, rel)
                if original:
                    if not entry and current != meta['sha256']:
                        raise ValueError(f'Original changed: {rel}')
                    copy_fn(original, backup / rel)
                    if filesys.describe(backup / rel, rel) != meta:
                        raise ValueError(f'Backup verification failed: {rel}')
                if edited:
                    new = entry['sha256']
                elif stream_meta and rel in stream_meta and rel not in (INI, default_ini):
                    new = stream_meta[rel]['sha256']
                else:
                    new = dnr.sha256(assets[rel])
                entries.append(dict(path=rel, sha256=new, original=meta))
                if not edited:
                    if use_stream and rel in stream_meta and rel not in (INI, default_ini):
                        expected_size = stream_meta[rel]['size']
                        expected_hash = new
                        plan.append((
                            path,
                            assets[rel],
                            current,
                            new,
                            lambda src, dst, sz=expected_size, h=expected_hash: verified_copy_to(src, dst, sz, h),
                        ))
                    else:
                        plan.append((path, assets[rel], current, new))
            elif not edited:
                plan.append((path, original, current, entry['original'].get('sha256')))
            elif original:
                # Preserve original backup for edited host INIs when switching modes (e.g. ReShade -> OptiScaler).
                old_rel = entry['path']
                copy_fn(original, backup / old_rel)
                preserved_originals.append({'path': old_rel, 'original': entry['original']})
        if preserved_originals:
            manifest['preserved_originals'] = preserved_originals

        def guard():
            if old:
                require_closed_fn(appid, old['exe'])
            if not old or old['exe'] != target['exe']:
                require_closed_fn(appid, target['exe'])

        filesys.commit(plugin, appid, {source, directory}, plan, manifest, guard, copy_fn, atomic_fn)
    except Exception:
        if not (plugin._data() / 'transaction.json').exists() and plugin._read_manifest(appid) == old:
            shutil.rmtree(backup, ignore_errors=True)
        raise
    # Safely clean up obsolete backup directory after successful commit.
    if old and old.get('backup') and old['backup'] != str(backup):
        old_backup = Path(old['backup'])
        try:
            if parent in old_backup.resolve().parents and old_backup.is_dir():
                shutil.rmtree(old_backup, ignore_errors=True)
        except OSError as exc:
            dnr_log.warning('Could not prune old backup %s: %s', old_backup, exc)
    plugin._switches.pop(appid, None)
    report_fn('Complete', 100)
    return {'message': f"Connected · {info['mode']} · {info['engine']}.", 'launch': info['launch']}


def remove_game_files(plugin, manifest: dict[str, Any], *, copy_fn, atomic_fn, require_closed_fn) -> dict[str, Any]:
    directory = filesys.check_root(manifest)
    appid = manifest['appid']
    removed, preserved, restored, plan = [], [], [], []
    for entry in manifest['files']:
        relative = entry['path']
        path = game_path(directory, relative)
        backup = filesys.original(manifest, entry, game_path)
        current = filesys.fingerprint(path)
        if current and current != entry['sha256']:
            preserved.append(relative)
            continue
        if current or backup:
            (restored if backup else removed).append(relative)
            plan.append((path, backup, current, entry['original'].get('sha256')))
    filesys.commit(plugin, appid, [directory], plan, None,
                   lambda: require_closed_fn(appid, manifest['exe']), copy_fn, atomic_fn)
    plugin._switches.pop(appid, None)
    return {'message': 'Removed managed files.', 'removed': removed, 'preserved': preserved,
            'restored': restored, 'backup': manifest['backup']}


def save_profile_changes(
    plugin,
    appid: str,
    changes,
    decision: str,
    reviewed: str,
    *,
    copy_fn,
    atomic_fn,
) -> dict[str, Any]:
    record = plugin._installed(appid)
    folder = filesys.check_root(record)
    previous, qualities = plugin._profile_data(appid)
    layers = record['layers']
    ini = game_path(folder, INI)
    entry = next(item for item in record['files'] if item['path'] == INI)
    before = ini.read_bytes()
    text = dnr.decode_ini(before)
    old_stamp = ini.stat().st_mtime_ns
    prior = dnr.neural_switch(text)
    external = differences(record, text, before)
    old_values = dnr.parse(text, layers)[0]
    baseline = record.get('snapshot', {} if external else old_values)
    if layers and not external:
        for network in dnr.MODELS[1::2]:
            qualities.setdefault(network, old_values[network + '.Layers'])
    if decision:
        if not external or reviewed != external['hash'] or decision not in ('game', 'profile'):
            raise ValueError('INI changed. Review the current differences first.')
        if decision == 'game':
            settings, imported = dnr.read_settings(old_values, previous, layers)
            qualities.update(imported)
            new = text
        else:
            settings = previous
            new = dnr.render(text, settings, layers, qualities=qualities)
    elif changes is None:
        if external:
            raise ValueError('Resolve external INI edits before resetting.')
        settings, qualities = dnr.DEFAULTS.copy(), {}
        new = dnr.render(text, settings, layers)
    else:
        settings = dnr.profile(previous, changes)
        if not layers and 'ModelQuality' in changes and settings['ModelQuality'] != previous['ModelQuality']:
            raise ValueError('This engine has fixed optimized networks')
        model = settings['Model']
        if layers and model in dnr.MODELS[1::2]:
            if 'Model' in changes and 'ModelQuality' not in changes:
                settings['ModelQuality'] = qualities.get(model, old_values[model + '.Layers'])
            if 'ModelQuality' in changes:
                qualities[model] = settings['ModelQuality']
        if 'NeuralUplift' not in changes:
            if prior is None:
                raise ValueError('Invalid NeuralUplift value in game INI. Review INI differences first.')
            settings['NeuralUplift'] = prior
        conflicts = external['changes'] if external else ()
        new = dnr.render(text, settings, layers, changes, qualities, conflicts)
    requested = settings['NeuralUplift']
    parsed = dnr.parse(new, layers)[0]
    if not external or decision:
        entry['sha256'] = hashlib.sha256(new.encode('utf-8')).hexdigest()
        record['snapshot'] = parsed
    else:
        record['snapshot'] = {**baseline, **{k: v for k, v in parsed.items() if old_values.get(k) != v}}
    position = log_position(folder)
    path = plugin._profile_path(appid)
    with tempfile.TemporaryDirectory(dir=plugin._data()) as tmp:
        config, profile = Path(tmp) / 'config', Path(tmp) / 'profile'
        config.write_text(new, encoding='utf-8')
        stored = {**settings, '_quality': qualities}
        if external and not decision and changes and 'NeuralUplift' not in changes:
            stored['NeuralUplift'] = previous['NeuralUplift']
        profile.write_text(json.dumps(stored), encoding='utf-8')
        if config.stat().st_mtime_ns // 100 == old_stamp // 100:
            os.utime(config, ns=(config.stat().st_atime_ns, old_stamp + 2_000_000_000))

        def verify():
            if dnr.neural_switch(dnr.decode_ini(ini.read_bytes())) != requested:
                raise ValueError('Neural rendering INI readback failed')

        plan = [(path, profile, filesys.fingerprint(path), dnr.sha256(profile))]
        if decision != 'game':
            plan.insert(0, (ini, config, hashlib.sha256(before).hexdigest(), dnr.sha256(config)))
        elif dnr.sha256(ini) != reviewed:
            raise ValueError('INI changed. Review again.')
        filesys.commit(plugin, appid, [folder, path.parent], plan, record, lambda: None,
                       copy_fn, atomic_fn, verify)
    last = plugin._switches.get(appid)
    if prior != requested or not last or last[3] != requested or not last[4]:
        plugin._switches[appid] = (time.monotonic(), ini.parent, position, requested, prior != requested)
    return {'settings': settings, 'revision': plugin._revision(appid), 'external': differences(record, new)}


def game_status(plugin, appid: str, *, backfill: bool = False) -> dict[str, Any]:
    start = time.monotonic()
    record = plugin._read_manifest(appid)
    settings = plugin._profile(appid)
    result: dict[str, Any] = dict(
        installed=bool(record),
        settings=settings,
        revision=plugin._revision(appid),
        targets=plugin._display_targets(appid),
        recovery=(plugin._data() / 'transaction.json').exists(),
    )
    result['scanMs'] = round((time.monotonic() - start) * 1000)
    if not record:
        return result
    result['manifest'] = {k: v for k, v in record.items() if k not in ('files', 'snapshot', 'preserved_originals')}
    try:
        if backfill and 'snapshot' not in record:
            plugin._backfill_snapshot(record)
            if 'snapshot' in record:
                result['revision'] = plugin._revision(appid)
        folder = filesys.check_root(record)
        result['free'] = shutil.disk_usage(folder).free
        result['exeMissing'] = not Path(record['exe']).is_file() or Path(record['exe']).is_symlink()
        result['writable'] = os.access(folder, os.R_OK | os.W_OK | os.X_OK)
        result['missingFiles'] = [e['path'] for e in record['files'] if not game_path(folder, e['path']).is_file()]
        result['missing'] = len(result['missingFiles'])
        result['legacy'] = filesys.legacy(record, game_path)
        ini = game_path(folder, INI)
        if ini.is_file():
            raw = ini.read_bytes()
            text = dnr.decode_ini(raw)
            parsed_values = dnr.parse(text, record['layers'])[0]
            result['external'] = differences(record, text, raw)
            result['bypass'] = parsed_values.get('Inspect.ApplyModel', 'true').lower() in ('0', 'false', 'off', 'no')
            result['renodxDisabled'] = parsed_values.get('RenoDX.Enabled', '1').lower() in ('0', 'false', 'off', 'no')
            switch = dnr.neural_switch(text)
            if switch is not None:
                settings['NeuralUplift'] = switch
    except (OSError, ValueError) as exc:
        result['issue'] = str(exc)
    return result
