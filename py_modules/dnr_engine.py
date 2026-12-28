"""Global DLSSNR-AMD engine catalog, cache builder, persistent base models and job tracking."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any
import uuid
import zipfile

try:
    import dnr
    import dnr_log
    from dnr_store import game_path
except ModuleNotFoundError:
    from py_modules import dnr, dnr_log
    from py_modules.dnr_store import game_path

MODEL_NAME = 'nvngx_dlssnr.dll'
MODEL_URL = ('https://github.com/RankFTW/rhi-repo/releases/download/'
             'dlssnr-310.9.16-nvidia/nvngx_dlssnr_310.9.16-nvidia.zip')
ZIP_HASH = '5277355f0578d36f2a25413d8c7ff4c6f9966cea5bad714305f23b20173e09f6'
DLL_HASH = '2bc19bc09a7b89dd44f73e2ac0108fcc586e2154bdd0830f242f4f040e28789f'
DLL_SIZE = 266424944
ZIP_SIZE = 184678049
ROUTES = (('x86_64', 'ReShade'), ('x86_64', 'OptiScaler'), ('x86', 'ReShade'))


def stage_model(work: Path, supplied: str, download: bool, report, cancel: threading.Event | None = None) -> Path:
    dll = work / MODEL_NAME
    if download:
        source = work / 'model.zip'
        report('Connecting to GitHub for model 310.9.16', 33)
        with dnr.https_open(MODEL_URL, 60) as response:
            dnr.verified_copy(response, source, ZIP_SIZE, ZIP_HASH,
                              lambda f: report('Downloading model 310.9.16', 34 + int(f * 15)),
                              cancel=cancel)
    else:
        source = Path(supplied).expanduser()
        if not source.is_file():
            raise ValueError('Choose a local 310.9.16 DLL or ZIP')
        if source.name.casefold() == MODEL_NAME:
            with source.open('rb') as stream:
                dnr.verified_copy(stream, dll, DLL_SIZE, DLL_HASH, cancel=cancel)
            return dll
        if source.suffix.casefold() != '.zip':
            raise ValueError('Choose nvngx_dlssnr.dll or a ZIP containing it')
    with zipfile.ZipFile(source) as archive:
        matches = [item for item in archive.infolist()
                   if Path(item.filename).name.casefold() == MODEL_NAME and not item.is_dir()]
        if len(matches) != 1:
            raise ValueError('The ZIP must contain exactly one nvngx_dlssnr.dll')
        with archive.open(matches[0]) as stream:
            dnr.verified_copy(stream, dll, DLL_SIZE, DLL_HASH, cancel=cancel)
    return dll


def catalog_sizes(catalog: dict[str, Any]) -> dict[str, int]:
    """Return total download bytes (x86_64 + i686) per engine version from engines.json."""
    sizes: dict[str, int] = {}
    for version, entry in catalog.items():
        if isinstance(entry, dict):
            total = 0
            for arch in ('x86_64', 'i686'):
                meta = entry.get(arch)
                if isinstance(meta, dict) and isinstance(meta.get('size'), int):
                    total += meta['size']
            if total > 0:
                sizes[version] = total
    return sizes


def read_cache(data: Path) -> dict[str, Any] | None:
    index = data / 'engine.json'
    if not index.exists():
        return None
    try:
        cache = json.loads(index.read_text())
        dnr.version_key(cache['version'])
        if not re.fullmatch('engine-[0-9a-f]{32}', cache['folder']):
            return None
        root = game_path(data, cache['folder'])
        for arch, mode in ROUTES:
            route = f'{arch}-{mode}'
            files = cache['routes'][route]
            if dnr.INI not in files or 'dxgi.dll' not in files:
                return None
            for name, entry in files.items():
                path = game_path(root / route, name)
                if not path.is_file() or path.stat().st_size != entry['size']:
                    return None
        return cache
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None  # Incomplete cache: offer Install latest to repair.


def verify_cache(data: Path) -> str:
    cache = read_cache(data)
    if not cache:
        raise ValueError('Missing or incomplete cache. Reinstall engine.')
    for route, entries in cache['routes'].items():
        for name, entry in entries.items():
            if dnr.sha256(data / cache['folder'] / route / name) != entry['sha256']:
                raise ValueError(f'Damaged file: {route}/{name}. Reinstall engine.')
    return cache['version']


def prune_caches(data: Path) -> None:
    cache = read_cache(data)
    if cache:
        for folder in data.glob('engine-*'):
            if (re.fullmatch('engine-[0-9a-f]{32}', folder.name) and not folder.is_symlink()
                    and folder.name != cache['folder'] and folder.is_dir()):
                shutil.rmtree(folder, ignore_errors=True)


def _verified_base_models(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    try:
        return all(
            (folder / (k + '.bin')).is_file() and dnr.sha256(folder / (k + '.bin')) == v
            for k, v in dnr.BASE.items()
        )
    except (OSError, ValueError):
        return False


def _persist_base_models(data: Path, source_dir: Path, atomic_fn) -> None:
    """Persist verified base models so a retry after failure skips re-downloading 185 MB."""
    models_dir = data / 'models'
    try:
        models_dir.mkdir(parents=True, exist_ok=True)
        for name, expected in dnr.BASE.items():
            src = source_dir / (name + '.bin')
            dst = models_dir / (name + '.bin')
            if dst.is_file() and dnr.sha256(dst) == expected:
                continue
            if src.is_file() and dnr.sha256(src) == expected:
                with atomic_fn(dst) as temp:
                    shutil.copyfile(src, temp)
    except OSError as exc:
        dnr_log.warning('Could not persist verified base models cache: %s', exc)


def build_cache(
    data: Path,
    work: Path,
    destination: Path,
    version: str,
    package: dict[str, Any],
    model_path: str,
    source: Path | None,
    report_fn,
    stage_model_fn,
    atomic_fn,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    routes, weights, roots = {}, {}, {}
    dnr.set_cancel_event(cancel)
    try:
        for i, (arch, mode) in enumerate(ROUTES):
            if cancel and cancel.is_set():
                raise dnr.CancelledError('Installation cancelled.')
            route = f'{arch}-{mode}'

            def report(stage: str, percent: int, idx: int = i, architecture: str = arch):
                clamped = min(100, max(0, 2 + idx * 32 + int(percent * .38)))
                report_fn(f'{stage} · {architecture}', clamped)

            if arch not in roots:
                folder = work / arch
                folder.mkdir()
                roots[arch] = dnr.fetch(folder, version, package, arch, report)
            if source is None:
                source = stage_model_fn(work, model_path, not model_path, report)
            stage = dnr.prepare(work, roots[arch], package, arch, mode, source, report)
            # Catch incompatible upstream templates before activating this build.
            dnr.render(dnr.decode_ini((stage / dnr.INI).read_bytes()), dnr.DEFAULTS, package['layers'])
            template = stage.rename(destination / route)
            if i == 0:
                source = template / 'dlssnr-amd'
                _persist_base_models(data, source, atomic_fn)
            files = routes[route] = {}
            for path in template.rglob('*'):
                if path.is_symlink():
                    raise ValueError('Unexpected link in runtime')
                if not path.is_file():
                    continue
                digest = dnr.sha256(path)
                files[str(path.relative_to(template))] = {'sha256': digest, 'size': path.stat().st_size}
                # Only immutable cache templates share weights. Games get copies.
                if path.suffix == '.bin' and digest in weights:
                    path.unlink()
                    path.hardlink_to(weights[digest])
                elif path.suffix == '.bin':
                    weights[digest] = path
    finally:
        dnr.set_cancel_event(None)
    return {'version': version, 'layers': package['layers'], 'routes': routes}


def find_reusable_models(data: Path, old_cache: dict[str, Any] | None, model_path: str) -> Path | None:
    if model_path:
        return None
    if old_cache:
        models = data / old_cache['folder'] / 'x86_64-ReShade/dlssnr-amd'
        if _verified_base_models(models):
            return models
    persistent = data / 'models'
    if _verified_base_models(persistent):
        return persistent
    return None


def read_saved_job(data: Path) -> dict[str, Any] | None:
    last = data / 'engine-job.json'
    if not last.is_file():
        return None
    try:
        job = json.loads(last.read_text(encoding='utf-8'))
        if not isinstance(job, dict) or not job.get('id'):
            raise ValueError('Malformed engine-job.json')
    except (OSError, ValueError) as exc:
        dnr_log.warning('Corrupt engine-job.json (%s); resetting job state', exc)
        try:
            last.replace(data / 'engine-job.json.corrupt')
        except OSError:
            last.unlink(missing_ok=True)
        return {'id': 'recovered', 'running': False,
                'message': 'Interrupted. Verify local cache and retry installation.'}
    if job.get('running'):
        job.update(running=False, message='Interrupted. Verify local cache and retry installation.')
    return job


def write_saved_job(data: Path, job: dict[str, Any], atomic_fn) -> None:
    try:
        with atomic_fn(data / 'engine-job.json') as temp:
            temp.write_text(json.dumps(job), encoding='utf-8')
    except OSError as exc:
        dnr_log.error('Failed writing engine-job.json: %s', exc)


def create_engine_job_id() -> str:
    return uuid.uuid4().hex
