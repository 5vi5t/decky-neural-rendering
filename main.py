"""Reversible, per-game neural rendering setup. Never load the model DLL as code."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import Any
import uuid

import decky
try:  # Loader adds py_modules to sys.path.
    import dnr
    import dnr_deploy
    import dnr_engine
    import dnr_files as filesys
    import dnr_library
    import dnr_log
    import dnr_runtime
    import dnr_store
    import dnr_updater
except ModuleNotFoundError:  # Source checkout.
    from py_modules import (
        dnr,
        dnr_deploy,
        dnr_engine,
        dnr_files as filesys,
        dnr_library,
        dnr_log,
        dnr_runtime,
        dnr_store,
        dnr_updater,
    )

# Backwards-compatible module exports used by tests and scripts.
INI = dnr.INI
sha256 = dnr.sha256
verified_copy = dnr.verified_copy
REPOSITORY = dnr_updater.REPOSITORY
MODEL_NAME = dnr_engine.MODEL_NAME
MANIFEST_VERSION = dnr_store.MANIFEST_VERSION
MODEL_URL = dnr_engine.MODEL_URL
ZIP_HASH = dnr_engine.ZIP_HASH
DLL_HASH = dnr_engine.DLL_HASH
DLL_SIZE = dnr_engine.DLL_SIZE
ZIP_SIZE = dnr_engine.ZIP_SIZE
ROUTES = dnr_engine.ROUTES

unescape_vdf = dnr_library.unescape_vdf
vdf_value = dnr_library.vdf_value
pe_architecture = dnr_library.pe_architecture
stage_model = dnr_engine.stage_model
atomic_file = dnr_store.atomic_file
game_path = dnr_store.game_path
copy_to = dnr_store.copy_to
release_metadata = dnr_updater.release_metadata
latest_release = dnr_updater.latest_release
verify_update = dnr_updater.verify_update
require_closed = dnr_runtime.require_closed
log_position = dnr_deploy.log_position
switch_event = dnr_deploy.switch_event


class Plugin:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._engine_lock = asyncio.Lock()
        self._generation_lock = asyncio.Lock()
        self._store = dnr_store.ManifestStore(lambda: decky.DECKY_PLUGIN_RUNTIME_DIR)
        self._tasks: dict[str, asyncio.Task] = {}
        self._index = None
        self._scans: dict[str, list[dict[str, str]]] = {}
        self._progress: dict[str, Any] = {}
        self._engine_progress: dict[str, Any] = {}
        self._engine_task: asyncio.Task | None = None
        self._engine_job: dict[str, Any] | None = None
        self._engine_cancel: threading.Event | None = None
        self._picked: dict[str, str] = {}
        self._switches: dict[str, tuple] = {}
        self._monitor = dnr_runtime.Monitor()

    def _root(self) -> Path:
        return Path(decky.DECKY_PLUGIN_DIR).resolve()

    def _data(self) -> Path:
        return self._store.data_dir()

    def _manifest_path(self, appid: str) -> Path:
        return self._store.manifest_path(appid)

    def _read_manifest(self, appid: str) -> dict[str, Any] | None:
        return self._store.read_manifest(appid)

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        self._store.save_manifest(manifest)

    def _steam_roots(self) -> list[Path]:
        return dnr_library.steam_roots(decky.DECKY_USER_HOME)

    def _games(self) -> list[dict[str, Any]]:
        return dnr_library.scan_games(decky.DECKY_USER_HOME, lambda appid: self._manifest_path(appid).exists())

    def _game(self, appid: str, *, use_cache: bool = False) -> dict[str, Any]:
        if use_cache and self._index and time.monotonic() - self._index[0] <= 20:
            for game in self._index[1]:
                if game['appid'] == appid:
                    return game
        for game in self._games():
            if game['appid'] == appid:
                return game
        raise ValueError('Game not found. Refresh the library.')

    def _targets(self, game: dict[str, Any]) -> list[dict[str, str]]:
        record = self._read_manifest(game['appid']) if 'shortcut' in game else None
        return dnr_library.scan_targets(
            game,
            decky.DECKY_USER_HOME,
            self._picked.get(game['appid']),
            record['exe'] if record else None,
        )

    def _target(self, appid: str, exe: str, *, use_cache: bool = False) -> tuple[dict[str, Any], dict[str, str]]:
        game = self._game(appid, use_cache=use_cache)
        target = next((item for item in self._targets(game) if item['exe'] == exe), None)
        if not target:
            raise ValueError('select an executable reported by this plugin')
        return game, target

    def _remove_files(self, manifest: dict[str, Any]) -> dict[str, Any]:
        return dnr_deploy.remove_game_files(
            self, manifest, copy_fn=copy_to, atomic_fn=atomic_file, require_closed_fn=require_closed,
        )

    def _recover(self):
        journal = self._data() / 'transaction.json'
        if journal.exists():
            return filesys.recover(self, journal)

    async def recover_files(self):
        return await self._with_manifest_lock(self._recover)

    def _accept_legacy(self, appid: str, token: str):
        record = self._installed(appid)
        folder = filesys.check_root(record)
        review = filesys.legacy(record, game_path)
        if not review or token != review['token']:
            raise ValueError('Backups changed. Review them again.')
        for item in record['files']:
            item['original'] = review['states'][item['path']]
        record.update(format=MANIFEST_VERSION, inode=filesys.root_id(folder), legacyConfirmed=True)
        self._capture_verified_ini(record)
        self._save_manifest(record)
        return {'message': 'Backup choices saved.'}

    def _capture_verified_ini(self, record: dict[str, Any]) -> None:
        dnr_deploy.capture_verified_ini(record)

    def _backfill_snapshot(self, record: dict[str, Any] | None) -> None:
        # 0.9.0 wrote confirmed v2 records without the merge baseline. Never
        # change a journal's pre-image or replace an existing partial merge.
        if (record and record['format'] == MANIFEST_VERSION and record.get('legacyConfirmed')
                and 'snapshot' not in record and not (self._data() / 'transaction.json').exists()):
            self._capture_verified_ini(record)
            if 'snapshot' in record:
                self._save_manifest(record)

    def _backfill_installs(self) -> None:
        for appid, record in self._store.iter_manifests():
            try:
                self._backfill_snapshot(record)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                dnr_log.warning('Deferred snapshot backfill for %s: %s', appid, exc)
                continue

    def _version(self) -> str:
        return json.loads((self._root() / 'package.json').read_text(encoding='utf-8'))['version']

    async def _with_manifest_lock(self, action, *args, **kwargs):
        # Do not release the writer lock while a cancelled caller's thread
        # can still be completing an atomic manifest update.
        async def run():
            async with self._lock:
                return await asyncio.to_thread(action, *args, **kwargs)

        return await asyncio.shield(run())

    def _startup_cleanup(self) -> None:
        self._engine_job = dnr_engine.read_saved_job(self._data())
        self._store.prune_receipts()
        self._store.cleanup_orphaned_temps()
        self._prune()
        (self._data() / 'update.zip').unlink(missing_ok=True)
        for path in self._data().glob('update-*.zip'):
            if re.fullmatch(r'update-[0-9a-f]{64}\.zip', path.name):
                path.unlink(missing_ok=True)

    async def _main(self) -> None:
        try:
            await self.recover_files()
            await self._with_manifest_lock(self._backfill_installs)
        except (ValueError, OSError) as exc:
            dnr_log.warning('Startup recovery/backfill deferred: %s', exc)
        await asyncio.to_thread(self._startup_cleanup)

    async def check_update(self) -> dict[str, Any]:
        return await asyncio.to_thread(latest_release, self._version())

    def _prepare_update(self, version: str) -> dict[str, str]:
        return dnr_updater.prepare_update(self._data(), self._version(), version)

    async def prepare_update(self, version: str) -> dict[str, str]:
        async with self._lock:
            return await asyncio.to_thread(self._prepare_update, version)

    def _library(self, refresh: bool = False) -> dict[str, Any]:
        start = time.monotonic()
        if refresh or not self._index or start - self._index[0] > 20:
            self._index = (start, self._games())
            self._scans.clear()
        games = {g['appid']: dict(g, managed=False) for g in self._index[1]}
        for appid, record in self._store.iter_manifests():
            if appid not in games:
                entry = dict(appid=appid, name=record.get('name', appid),
                             install_dir=record.get('directory', ''), outside=True)
                if appid.startswith('shortcut-'):
                    entry['account'] = appid.split('-')[1]
                    if record.get('exe'):
                        entry['shortcut'] = record['exe']
                games[appid] = entry
            games[appid]['managed'] = True
        return {'games': list(games.values()), 'scanMs': round((time.monotonic() - start) * 1000)}

    async def list_games(self, refresh: bool = True) -> dict[str, Any]:
        return await asyncio.to_thread(self._library, refresh)

    def _display_targets(self, appid: str):
        game = next((g for g in self._library()['games'] if g['appid'] == appid), None)
        if not game:
            game = next((g for g in self._library(True)['games'] if g['appid'] == appid), None)
        if not game or game.get('outside'):
            return []
        if appid not in self._scans:
            self._scans[appid] = self._targets(game)
        return [t for t in self._scans[appid] if Path(t['exe']).is_file()]

    async def pick_exe(self, appid: str, path: str):
        async with self._lock:
            game = await asyncio.to_thread(self._game, appid)
            if 'shortcut' not in game:
                raise ValueError('Choose a non-Steam shortcut')
            previous = self._picked.get(appid)
            self._picked[appid] = path
            self._scans.pop(appid, None)
            try:
                status = await asyncio.to_thread(self._status, appid)
                if not any(t['exe'] == path for t in status['targets']):
                    raise ValueError('Select the actual Windows game EXE in a writable game folder')
                return status
            except Exception:
                self._scans.pop(appid, None)
                if previous is None:
                    self._picked.pop(appid, None)
                else:
                    self._picked[appid] = previous
                raise

    async def remove(self, appid: str, operation: str = '', revision: str = '') -> dict[str, Any]:
        return await self._write(appid, operation, revision, lambda: self._remove_files(self._installed(appid)))

    def _receipt(self, operation: str) -> Path:
        return self._store.receipt_path(operation)

    def _read_or_fence_receipt(self, operation: str, fence: bool):
        path = self._receipt(operation)
        if not path.exists():
            if not fence:
                return None
            with atomic_file(path) as temp:
                temp.write_text(json.dumps(dict(running=False, error='Request not received. Review and retry.')))
        value = json.loads(path.read_text(encoding='utf-8'))
        if value.get('running'):
            return {'running': False, 'interrupted': True, 'message': 'Interrupted. Review files and Steam options.'}
        return value

    async def operation_status(self, operation: str, fence: bool = False):
        # Validate operation ID up-front.
        self._receipt(operation)
        if operation in self._tasks:
            return {'running': True}
        return await asyncio.to_thread(self._read_or_fence_receipt, operation, fence)

    def _init_receipt(self, operation: str, appid: str):
        path = self._receipt(operation)
        if path.exists():
            return path, False
        with atomic_file(path) as temp:
            temp.write_text(json.dumps(dict(running=True, appid=appid)), encoding='utf-8')
        return path, True

    def _finish_receipt(self, path: Path, receipt: dict[str, Any]) -> None:
        with atomic_file(path) as temp:
            temp.write_text(json.dumps(receipt), encoding='utf-8')
        self._store.prune_receipts()

    async def _write(self, appid: str, operation: str, revision: str, action, generation: bool = False):
        async def execute():
            async with self._lock:
                if (self._data() / 'transaction.json').exists():
                    raise ValueError('Pending transaction. Recover files first.')
                if revision and revision != await asyncio.to_thread(self._revision, appid):
                    raise ValueError('Revision changed. Refresh game and review before retrying.')
                try:
                    if generation:
                        async with self._generation_lock:
                            return await asyncio.to_thread(action)
                    return await asyncio.to_thread(action)
                finally:
                    if generation:
                        self._scans.pop(appid, None)

        async def record(path: Path):
            try:
                try:
                    result = await execute()
                    receipt = dict(running=False, result=result)
                except Exception as exc:
                    dnr_log.warning('Operation %s for %s failed: %s', operation, appid, exc)
                    receipt = dict(running=False, error=dnr.error_text(exc),
                                   interrupted=(self._data() / 'transaction.json').exists())
                await asyncio.to_thread(self._finish_receipt, path, receipt)
                return receipt
            finally:
                self._tasks.pop(operation, None)

        if not operation:
            return await asyncio.shield(execute())
        self._receipt(operation)
        if operation not in self._tasks:
            path, created = await asyncio.to_thread(self._init_receipt, operation, appid)
            if not created:
                return await self.operation_status(operation)
            self._tasks[operation] = asyncio.create_task(record(path))
        return await asyncio.shield(self._tasks[operation])

    async def accept_legacy(self, appid: str, token: str, operation: str, revision: str):
        return await self._write(appid, operation, revision, lambda: self._accept_legacy(appid, token))

    def _revision(self, appid: str) -> str:
        record = self._read_manifest(appid)
        return filesys.digest([record, filesys.fingerprint(self._profile_path(appid))])

    def _report(self, stage: str, percent: int) -> None:
        self._progress = {'stage': stage, 'percent': min(100, max(0, percent))}

    def _report_engine(self, stage: str, percent: int) -> None:
        clamped = min(100, max(0, percent))
        self._engine_progress = {'stage': stage, 'percent': clamped}
        # Keep self._progress in sync for legacy progress() callers (e.g. live.py).
        self._progress = {'stage': stage, 'percent': clamped}

    async def progress(self):
        return self._progress

    def _catalog(self) -> dict[str, Any]:
        return json.loads((self._root() / 'engines.json').read_text(encoding='utf-8'))

    def _profile_path(self, appid: str) -> Path:
        return self._store.profile_path(appid)

    def _profile_data(self, appid: str):
        path = self._profile_path(appid)
        saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        qualities = saved.pop('_quality', {})
        # Older profiles allowed .33; migrate to the first selectable step.
        if .33 <= float(saved.get('ResolutionScale', 1)) < .35:
            saved['ResolutionScale'] = '0.35'
        return dnr.profile({}, saved), qualities

    def _profile(self, appid: str):
        return self._profile_data(appid)[0]

    def _installed(self, appid: str) -> dict[str, Any]:
        current = self._read_manifest(appid)
        if not current:
            raise ValueError('Connect this game first')
        return current

    def _differences(self, record: dict[str, Any], text: str):
        return dnr_deploy.differences(record, text)

    def _status(self, appid: str, *, backfill: bool = False) -> dict[str, Any]:
        return dnr_deploy.game_status(self, appid, backfill=backfill)

    async def get_status(self, appid: str):
        # Retry if the game drive was unavailable at startup.
        return await self._with_manifest_lock(self._status, appid, backfill=True)

    async def runtime_status(self, appid: str):
        # Do not queue polls behind a lengthy network install. Manifest
        # replacement is atomic and this check is read-only.
        record = await asyncio.to_thread(self._installed, appid)
        return await asyncio.to_thread(self._monitor.inspect, record)

    async def live_status(self, appid: str):
        async with self._lock:
            last = self._switches.get(appid)
            if not last or time.monotonic() - last[0] > 120:
                return None
            _, folder, position, requested, changed = last
            state = await asyncio.to_thread(switch_event, folder, position, requested) if changed else 'unchanged'
            return {'requested': requested, 'state': state}

    def _save(self, appid: str, changes, decision: str = '', reviewed: str = ''):
        return dnr_deploy.save_profile_changes(
            self, appid, changes, decision, reviewed, copy_fn=copy_to, atomic_fn=atomic_file,
        )

    async def save_settings(self, appid: str, settings: dict[str, Any], operation: str = '', revision: str = ''):
        if not settings:
            raise ValueError('No settings')
        return await self._write(appid, operation, revision, lambda: self._save(appid, settings))

    async def resolve_ini(self, appid: str, decision: str, reviewed: str, operation: str, revision: str):
        return await self._write(appid, operation, revision, lambda: self._save(appid, {}, decision, reviewed))

    async def reset_profile(self, appid: str, operation: str = '', revision: str = ''):
        return await self._write(appid, operation, revision, lambda: self._save(appid, None))

    def _deploy(self, game, target, stage, info, replace, old, work, *, stream_meta=None):
        return dnr_deploy.deploy_game(
            self, game, target, stage, info, replace, old, work,
            copy_fn=copy_to, atomic_fn=atomic_file, require_closed_fn=require_closed,
            report_fn=self._report, stream_meta=stream_meta,
        )

    def _latest(self):
        catalog = self._catalog()
        bundled = max(catalog, key=dnr.version_key)
        warning = ''
        try:
            remote = dnr.newer(bundled)
            if remote.get('version'):
                return remote['version'], remote['package'], warning
        except OSError as exc:
            dnr_log.warning('Online engine catalog check failed: %s', exc)
            warning = f'Online check failed: {dnr.error_text(exc)}. Using the bundled catalog.'
        return bundled, catalog[bundled], warning

    def _cache(self):
        return dnr_engine.read_cache(self._data())

    def _engine_status(self) -> dict[str, Any]:
        cache = self._cache()
        catalog = self._catalog()
        return {
            'current': cache['version'] if cache else '',
            'version': self._version(),
            'home': decky.DECKY_USER_HOME,
            'free': shutil.disk_usage(self._data()).free,
            'recovery': (self._data() / 'transaction.json').exists(),
            'engines': sorted(catalog, key=dnr.version_key, reverse=True),
            'engineSizes': dnr_engine.catalog_sizes(catalog),
            'modelSize': ZIP_SIZE,
            'gpu': dnr_runtime.detect_gpu(),
        }

    async def engine_status(self):
        status = await asyncio.to_thread(self._engine_status)
        status['job'] = await self.engine_job()
        return status

    async def check_engine(self):
        version, _, warning = await asyncio.to_thread(self._latest)
        current = (await self.engine_status())['current']
        if current and dnr.version_key(version) <= dnr.version_key(current):
            return {'message': warning or f'Up to date ({current}).'}
        return {'version': version, 'message': f'{warning} DLSSNR-AMD {version} available.'.strip()}

    def _build_cache(self, work, destination, version, package, model_path, source):
        return dnr_engine.build_cache(
            self._data(), work, destination, version, package, model_path, source,
            self._report_engine, stage_model, atomic_file, self._engine_cancel,
        )

    def _install_engine(self, version, model_path, expected):
        self._report_engine('Checking DLSSNR-AMD', 1)
        old = self._cache()
        warning = ''
        if version == 'latest':
            self._report_engine('Checking GitHub engine catalog', 1)
            version, package, warning = self._latest()
            if expected and expected != version:
                raise ValueError('Engine changed. Check again.')
            if old and dnr.version_key(old['version']) > dnr.version_key(version):
                return {'current': old['version'], 'message': warning or 'Newer engine already installed.'}
        else:
            package = self._catalog().get(version)
            if not package:
                raise ValueError('Choose a listed DLSSNR-AMD version')
        data = self._data()
        if old:
            previous = data / old['folder']
            if old['version'] == version and all(
                sha256(previous / route / name) == entry['sha256']
                for route, files in old['routes'].items() for name, entry in files.items()
            ):
                self._report_engine('Complete', 100)
                return {'current': version, 'message': warning or 'Already installed.'}
        source = dnr_engine.find_reusable_models(data, old, model_path)
        with tempfile.TemporaryDirectory(dir=data) as tmp:
            work = Path(tmp)
            ready = work / 'ready'
            ready.mkdir()
            cache = self._build_cache(work, ready, version, package, model_path, source)
            cache['folder'] = 'engine-' + uuid.uuid4().hex
            dest = ready.rename(data / cache['folder'])
            try:
                with atomic_file(data / 'engine.json') as index:
                    index.write_text(json.dumps(cache), encoding='utf-8')
            except Exception:
                shutil.rmtree(dest, ignore_errors=True)
                raise
        self._report_engine('Complete', 100)
        return {'current': version, 'message': warning or 'Engine and models ready.'}

    async def install_engine(self, version: str = 'latest', model_path: str = '', expected: str = ''):
        async with self._engine_lock:
            result = await asyncio.to_thread(self._install_engine, version, model_path, expected)
            async with self._generation_lock:
                await asyncio.to_thread(self._prune)
            return result

    def _prune(self) -> None:
        dnr_engine.prune_caches(self._data())

    async def verify_cache(self):
        async with self._generation_lock:
            return await asyncio.to_thread(self._verify_cache)

    def _verify_cache(self):
        return dnr_engine.verify_cache(self._data())

    async def start_engine(self, version: str = 'latest', model_path: str = '', expected: str = ''):
        if self._engine_task is None or self._engine_task.done():
            job = {'running': True, 'id': dnr_engine.create_engine_job_id()}
            await asyncio.to_thread(dnr_engine.write_saved_job, self._data(), job, atomic_file)
            self._engine_cancel = threading.Event()
            self._report_engine('Preparing DLSSNR-AMD', 0)
            self._engine_job = job
            self._engine_task = asyncio.create_task(self._run_engine(version, model_path, expected))
        return await self.engine_job()

    async def cancel_engine(self):
        if self._engine_task and not self._engine_task.done() and self._engine_cancel:
            self._engine_cancel.set()
            return {'cancelling': True}
        return {'cancelling': False}

    async def _run_engine(self, version: str, model_path: str, expected: str):
        try:
            result = await self.install_engine(version, model_path, expected)
            self._engine_job = {**(self._engine_job or {}), 'running': False, **result}
        except dnr.CancelledError as exc:
            self._engine_job = {**(self._engine_job or {}), 'running': False, 'message': str(exc)}
        except Exception as exc:
            stage = self._engine_progress.get('stage') or 'Preparation'
            dnr_log.error('Engine installation failed at %s: %s', stage, exc)
            self._engine_job = {
                **(self._engine_job or {}),
                'running': False,
                'message': f'Install failed · {stage}: {dnr.error_text(exc)}',
            }
        finally:
            self._engine_cancel = None
        await asyncio.to_thread(dnr_engine.write_saved_job, self._data(), self._engine_job, atomic_file)

    async def engine_job(self):
        if self._engine_job and self._engine_job.get('running'):
            return {**self._engine_job, **self._engine_progress}
        return self._engine_job

    def _launch_for(self, appid: str, exe: str, request: str, version: str):
        old = self._installed(appid)
        _, target = self._target(appid, exe, use_cache=True)
        require_closed(appid, old['exe'])
        require_closed(appid, exe)
        cache = self._cache()
        if not cache or version != cache['version']:
            raise ValueError('Install the engine or refresh the menu first.')
        mode = dnr.choose(request, target['architecture'], target['hint'])
        return dnr.launch(Path(target['directory']), mode, cache['layers'])

    async def launch_for(self, appid: str, exe: str, mode: str, version: str):
        async with self._lock:
            return await asyncio.to_thread(self._launch_for, appid, exe, mode, version)

    def _attach(self, appid: str, exe: str, request: str, replace, version: str, expected=None):
        self._report('Checking game', 1)
        old = self._read_manifest(appid)
        game, target = self._target(appid, exe, use_cache=True)
        directory = Path(target['directory'])
        arch = target['architecture']
        mode = dnr.choose(request, arch, target['hint'])
        require_closed(appid, exe)
        if expected is not None and not old:
            raise ValueError('Connection changed. Refresh the menu first.')
        if old:
            require_closed(appid, old['exe'])
        if not old or str(directory) != old['directory']:
            for other_id, rec in self._store.iter_manifests():
                if other_id != appid and rec.get('directory') == str(directory):
                    raise ValueError('This directory is managed for another game')
            if (directory / 'dlssnr-amd-install.txt').exists():
                raise ValueError('Remove the upstream installation first')
            if not replace and any((directory / f).exists() for f in ('dxgi.dll', INI)):
                raise ValueError('Existing files: enable backup and replace or move them first')
        cache = self._cache()
        if not cache or version != cache['version']:
            raise ValueError('Install the engine or refresh the menu first.')
        info = dict(
            mode=mode,
            request=request,
            engine=version,
            layers=cache['layers'],
            launch=dnr.launch(directory, mode, cache['layers']),
        )
        if expected is not None and expected != info['launch']:
            raise ValueError('Launch options changed. Refresh and retry.')
        route = f'{arch}-{mode}'
        template = self._data() / cache['folder'] / route
        files = cache['routes'][route]
        if replace == 'preview':
            return self._deploy(game, target, template, info, replace, old, files)
        with tempfile.TemporaryDirectory(dir=self._data()) as temp:
            work = Path(temp)
            if copy_to is dnr_store.copy_to:
                # Single-pass streaming deploy directly from verified cache templates.
                self._report('Verifying local files', 35)
                for rel, entry in files.items():
                    src = game_path(template, rel)
                    if not src.is_file() or src.stat().st_size != entry['size']:
                        raise ValueError('Unexpected size: incomplete or incompatible file')
                if self._target(appid, exe, use_cache=True)[1] != target:
                    raise ValueError('Game changed while preparing')
                return self._deploy(game, target, template, info, replace, old, work, stream_meta=files)
            # Fallback staging path (used when copy_to is monkeypatched in tests).
            stage = work / 'stage'
            for i, (rel, entry) in enumerate(files.items()):
                self._report('Verifying local files', 5 + int(75 * i / len(files)))
                src = game_path(template, rel)
                dst = game_path(stage, rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with src.open('rb') as stream:
                    verified_copy(stream, dst, entry['size'], entry['sha256'])
                shutil.copymode(src, dst)
            if self._target(appid, exe, use_cache=True)[1] != target:
                raise ValueError('Game changed while preparing')
            return self._deploy(game, target, stage, info, replace, old, work)

    async def file_plan(self, appid: str, exe: str, mode: str, version: str):
        async with self._lock, self._generation_lock:
            return await asyncio.to_thread(self._attach, appid, exe, mode, 'preview', version)

    async def attach_game(
        self,
        appid: str,
        exe: str = '',
        mode: str = 'Auto',
        backup_replace: Any = False,
        version: str = '',
        expected=None,
        operation: str = '',
        revision: str = '',
    ):
        # Support structured DTO dict as first argument while keeping full positional compatibility.
        if isinstance(appid, dict):
            payload = appid
            appid = payload['appid']
            exe = payload['exe']
            mode = payload['mode']
            backup_replace = payload.get('planToken', payload.get('backupReplace', False))
            version = payload['version']
            expected = payload.get('expectedLaunch')
            operation = payload.get('operation', '')
            revision = payload.get('revision', '')
        if operation and not re.fullmatch('[a-f0-9]{64}', str(backup_replace)):
            raise ValueError('Review the file plan first.')
        return await self._write(
            appid, operation, revision,
            lambda: self._attach(appid, exe, mode, backup_replace, version, expected), True,
        )

    # Server-side persistence for A/B presets and owned Steam launch options.
    async def get_presets(self, appid: str):
        return await asyncio.to_thread(self._store.read_presets, appid)

    async def save_preset(self, appid: str, slot: str, name: str, values: dict[str, str]):
        async with self._lock:
            return await asyncio.to_thread(self._store.save_preset, appid, slot, name, values)

    async def delete_preset(self, appid: str, slot: str):
        async with self._lock:
            return await asyncio.to_thread(self._store.delete_preset, appid, slot)

    async def get_steam_launch(self, appid: str):
        return await asyncio.to_thread(self._store.get_steam_launch, appid)

    async def set_steam_launch(self, appid: str, account: str, value: str | None = None):
        async with self._lock:
            await asyncio.to_thread(self._store.set_steam_launch, appid, account, value)
            return True
