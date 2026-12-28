"""DLSSNR-AMD Linux package adapter. Never run the installer in a game tree."""
from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import tarfile
import threading
import urllib.error
import urllib.request

try:
    import dnr_log
except ModuleNotFoundError:
    from py_modules import dnr_log

PROJECT = 'https://gitlab.com/api/v4/projects/88319462/packages/generic/dlssnr-amd'
REPO = '5vi5t/decky-neural-rendering'
CATALOG = f'https://raw.githubusercontent.com/{REPO}/main/engines.json'
CATALOG_API = f'https://api.github.com/repos/{REPO}/contents/engines.json?ref=main'
QUALITY_ENGINE = '0.1.1-alpha-hotfix'
INI = 'dlssnr-amd.ini'
SMALL, SILVER = 'CC_SMALL_FP8', 'CC_SILVER_AARDWOLD'
MODELS = (SMALL, SMALL + '_OPTIMIZED', SILVER, SILVER + '_OPTIMIZED')
BASE = {SMALL: '7e966e2639dbec6596aa0bac3b8761137d2c40ca8cb4aca30df7ca10043c6e33',
        SILVER: '2b41c888cf4155b8958c665ba64018ab0bd25c85fc71a2b6db86d0d04d1f7fbd'}
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / 'settings.json').read_text(encoding='utf-8'))
DEFAULTS = {k: v['start'] for k, v in SCHEMA.items()}
RANGES = {k: v['range'] for k, v in SCHEMA.items() if 'range' in v}
ENUMS = {k: v['options'] for k, v in SCHEMA.items() if 'options' in v}
EXCLUDED_QUALITY = SCHEMA.get('ModelQuality', {}).get('exclude_by_model', {MODELS[1]: ['1']})


class CancelledError(ValueError):
    """Raised when a user cancels an active download or build job."""


_THREAD_STATE = threading.local()


def set_cancel_event(event: threading.Event | None) -> None:
    _THREAD_STATE.cancel = event


def current_cancel_event(explicit: threading.Event | None = None) -> threading.Event | None:
    return explicit if explicit is not None else getattr(_THREAD_STATE, 'cancel', None)


def decode_ini(raw: bytes) -> str:
    """Decode INI bytes safely, tolerating non-UTF-8 comments while keeping UTF-8 strict when valid."""
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        dnr_log.warning('Non-UTF-8 bytes detected in %s; decoding with replacement', INI)
        return raw.decode('utf-8', errors='replace')


def _strip_bom(text: str) -> tuple[str, str]:
    return ('\ufeff', text[1:]) if text.startswith('\ufeff') else ('', text)


def _iter_ini_entries(text: str):
    """Unified INI line parser shared by parse() and neural_switch()."""
    _, body = _strip_bom(text)
    section = ''
    for i, line in enumerate(body.splitlines(keepends=True)):
        raw = re.split('[;#]', line, maxsplit=1)[0].strip()
        if raw.startswith('['):
            if ']' in raw:
                section = raw[1:].partition(']')[0].strip().casefold()
            else:
                section = raw.strip('[]').strip().casefold()
            yield i, line, section, None, None
            continue
        key, sep, value = raw.partition('=')
        if sep:
            yield i, line, section, key.strip().casefold(), value.strip()
        else:
            yield i, line, section, None, None


def _is_quality_excluded(model: str, quality: str) -> bool:
    return quality in EXCLUDED_QUALITY.get(model, ())


def profile(saved, changes):
    if not isinstance(changes, dict) or set(changes) - DEFAULTS.keys():
        raise ValueError('Unknown profile setting')
    result = DEFAULTS | saved
    for k, v in changes.items():
        val = str(v)
        if k in RANGES:
            low, high = RANGES[k]
            num = float(val)
            if not low <= num <= high:
                raise ValueError(f'{k} is outside {low}–{high}')
            if num == 0:
                num = 0.0  # Normalize -0.0 to 0.
            val = format(num, '.5f').rstrip('0').rstrip('.')
        elif val not in ENUMS.get(k, ('0', '1')):
            raise ValueError(f'Unsupported {k}')
        result[k] = val
    if _is_quality_excluded(result['Model'], result['ModelQuality']):
        result['ModelQuality'] = '0'  # Small does not have a Balanced network.
    return result


def neural_switch(text):
    # Read the installed file, not Decky's profile: NR Control can edit it.
    found = None
    for _, _, section, key, value in _iter_ini_entries(text):
        if section == 'renodx' and key == 'neuraluplift' and value is not None:
            lowered = value.casefold()
            if lowered in ('0', 'false', 'off', 'no'):
                found = '0'
            elif lowered in ('1', 'true', 'on', 'yes'):
                found = '1'
            else:
                found = None
    return found


def bindings(p, layers, qualities=None):
    fields = {'RenoDX.Enabled': ('NeuralUplift', '1')}
    for name, spec in SCHEMA.items():
        value = p[name]
        key = spec['key']
        if name == 'ModelQuality':
            if layers:
                for model in MODELS[1::2]:
                    quality = (qualities or {}).get(model, value)
                    fields[model + '.Layers'] = (name, '0' if _is_quality_excluded(model, quality) else quality)
            continue
        if spec.get('inverse'):
            value = '0' if value == '1' else '1'
        elif name == 'History16':
            value = '16' if value == '1' else '32'
        elif name == 'SkinDetail' and p['MatchLocalDetail'] == '1':
            value = '-1'
        fields[key if '.' in key else 'RenoDX.' + key] = (name, value)
    return fields


def parse(text, layers):
    names = {k.casefold(): k for k in (*bindings(DEFAULTS, layers), 'Inspect.ApplyModel')}
    values, positions = {}, {}
    for i, _, section, key, value in _iter_ini_entries(text):
        if key is None:
            if re.fullmatch('layer[0-9]+', section):
                raise ValueError('Multi-layer INI: switch back to one standard layer first')
            continue
        name = names.get(section + '.' + key)
        if name:
            if name in values:
                raise ValueError(f'Duplicate key: {name}')
            values[name], positions[name] = value, i
    missing = bindings(DEFAULTS, layers).keys() - values.keys()
    if missing:
        raise ValueError(f'Incomplete NR configuration: {sorted(missing)[0]}')
    return values, positions


def read_settings(values, previous, layers):
    changes, qualities = {}, {}
    for key, (name, _) in bindings(previous, layers).items():
        if key == 'RenoDX.Enabled':
            continue
        value = values[key]
        if name == 'ModelQuality':
            if value not in ENUMS[name] or _is_quality_excluded(key.split('.')[0], value):
                raise ValueError('Invalid Layers in game INI')
            qualities[key.split('.')[0]] = value
            continue
        if name == 'History16':
            value = {'16': '1', '32': '0'}.get(value, 'invalid')
        if name == 'SkinDetail' and value == '-1':
            continue  # linked; retain the last independent value
        if name not in RANGES and name not in ENUMS:
            value = {'true': '1', 'on': '1', 'yes': '1', 'false': '0', 'off': '0', 'no': '0'}.get(value.lower(), value)
            if SCHEMA[name].get('inverse') and value in ('0', '1'):
                value = '0' if value == '1' else '1'
        changes[name] = value
    if changes['Model'] in qualities:
        changes['ModelQuality'] = qualities[changes['Model']]
    return profile(previous, changes), qualities


def render(text, p, layers, keys=None, qualities=None, conflicts=()):
    bom, body = _strip_bom(text)
    values, positions = parse(text, layers)
    lines = body.splitlines(keepends=True)
    selected = set(DEFAULTS if keys is None else keys)
    if 'MatchLocalDetail' in selected:
        selected.add('SkinDetail')
    fields = bindings(p, layers, qualities)
    if p['NeuralUplift'] == '1' and 'Inspect.ApplyModel' in values:
        fields['Inspect.ApplyModel'] = ('NeuralUplift', 'true')
    for key, (name, value) in fields.items():
        if name not in selected:
            continue
        if keys is not None:
            if name == 'ModelQuality' and not key.startswith(p['Model'] + '.'):
                continue
            if key == 'RenoDX.Enabled' and p[name] != '1':
                continue
            if key in conflicts and key != 'Inspect.ApplyModel' and values[key] != value:
                raise ValueError(f'External change: {key}. Review INI differences first.')
        i = positions[key]
        # Strip only horizontal whitespace so empty values (e.g. "Key = \n") preserve line endings.
        suffix = lines[i].partition('=')[2].lstrip(' \t')[len(values[key]):]
        lines[i] = f"{key.split('.')[-1]} = {value}{suffix}"
    return bom + ''.join(lines)


def version_key(version):
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?', version):
        raise ValueError('Invalid engine version')
    number, _, suffix = version.partition('-')
    parts = tuple((0, int(x)) if x.isdigit() else (1, x) for x in re.findall('[a-z]+|[0-9]+', suffix))
    return tuple(map(int, number.split('.'))), not suffix, parts


def https_open(url: str, timeout: int, *, accept='*/*'):
    # Loader bundles certifi; embedded Python may not see SteamOS's CA paths.
    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        pass  # Standalone Python uses the OS trust store.
    else:
        context.load_verify_locations(cafile=certifi.where())
    request = urllib.request.Request(url, headers={'User-Agent': 'Decky-Neural-Rendering', 'Accept': accept})
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def error_text(error):
    if isinstance(error, urllib.error.HTTPError):
        error.close()
        return f'HTTP {error.code}: {error.reason}'
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    if isinstance(error, ssl.SSLCertVerificationError):
        detail = getattr(error, 'verify_message', None) or str(error)
        return f'TLS certificate error: {detail}. Check the system clock and network.'
    return str(error).strip()[:500] or type(error).__name__


def _signed_catalog_commit():
    url = f'https://api.github.com/repos/{REPO}/commits?sha=main&path=engines.json&per_page=1'
    with https_open(url, 10, accept='application/vnd.github+json') as response:
        payload = response.read(131073)
    if len(payload) > 131072:
        raise ValueError('Oversized catalog attestation')
    try:
        item = json.loads(payload)[0]
        signature = item['commit']['verification']
        if (item['author']['login'] == '5vi5t' and item['committer']['login'] in ('5vi5t', 'web-flow')
                and signature['verified'] is True and signature['reason'] == 'valid'
                and signature['signature'] and isinstance(signature['payload'], str)):
            sha = item.get('sha', '')
            lines = signature['payload'].splitlines()
            return sha if re.fullmatch('[a-f0-9]{40}', str(sha)) else '', lines
    except (TypeError, KeyError, IndexError, AttributeError, ValueError):
        pass
    return '', []


def check_catalog(raw, package):
    root = Path(__file__).resolve().parents[1]
    plugin = json.loads((root / 'package.json').read_text())['version']
    minimum = package.get('min_plugin')
    if (package.get('schema') != 1 or not isinstance(minimum, str)
            or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', minimum)
            or version_key(minimum) > version_key(plugin)):
        raise ValueError('Incompatible catalog. Update the plugin first.')
    if raw == (root / 'engines.json').read_bytes():
        return  # bundled bytes already authenticated with the plugin
    # GitHub verifies the signing key. Require the maintainer's signed commit
    # to bind the exact raw bytes, not just a branch or mutable download URL.
    _, lines = _signed_catalog_commit()
    trailer = 'DNR-Catalog-SHA256: ' + hashlib.sha256(raw).hexdigest()
    if trailer in lines:
        return
    raise ValueError('Unverified catalog signature or digest. Using bundled versions only.')


def _validate_catalog_bytes(raw: bytes):
    items = json.loads(raw)
    if not isinstance(items, dict) or not items:
        raise ValueError('Invalid catalog')
    version = max(items, key=version_key)
    package = items[version]
    if not isinstance(package, dict) or not all(isinstance(package.get(k), bool) for k in ('layers', 'proxy_option')):
        raise ValueError('Invalid engine options')
    for arch in ('x86_64', 'i686'):
        package_meta(package, arch)
    return version, package


def latest_entry(url):
    with https_open(url, 10, accept='application/vnd.github.raw+json') as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Oversized catalog')
    version, package = _validate_catalog_bytes(raw)
    try:
        check_catalog(raw, package)
        return version, package
    except ValueError as exc:
        # Handle CDN cache lag on raw.githubusercontent.com by fetching the exact signed commit SHA.
        if 'Unverified catalog' not in str(exc):
            raise
        sha, lines = _signed_catalog_commit()
        if not sha:
            raise
        pinned_url = f'https://raw.githubusercontent.com/{REPO}/{sha}/engines.json'
        with https_open(pinned_url, 10, accept='application/vnd.github.raw+json') as response:
            pinned_raw = response.read(65537)
        if len(pinned_raw) > 65536:
            raise ValueError('Oversized catalog')
        if ('DNR-Catalog-SHA256: ' + hashlib.sha256(pinned_raw).hexdigest()) not in lines:
            raise
        pinned_version, pinned_package = _validate_catalog_bytes(pinned_raw)
        root = Path(__file__).resolve().parents[1]
        plugin = json.loads((root / 'package.json').read_text())['version']
        minimum = pinned_package.get('min_plugin')
        if (pinned_package.get('schema') != 1 or not isinstance(minimum, str)
                or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', minimum)
                or version_key(minimum) > version_key(plugin)):
            raise ValueError('Incompatible catalog. Update the plugin first.')
        return pinned_version, pinned_package


def newer(current):
    # Some networks block raw.githubusercontent.com but allow the contents API.
    errors = []
    for url in (CATALOG, CATALOG_API):
        try:
            version, package = latest_entry(url)
            if version_key(version) <= version_key(current):
                return {'message': f'No newer tested engine than {current}.'}
            return {'version': version, 'package': package}
        except (OSError, ValueError, HTTPException) as exc:
            errors.append(error_text(exc))
    raise OSError('; '.join(dict.fromkeys(errors)))


def choose(request, arch, hint):
    if request not in ('Auto', 'OptiScaler', 'ReShade'):
        raise ValueError('Unknown installation mode')
    if request == 'OptiScaler' and arch != 'x86_64':
        raise ValueError('OptiScaler needs a 64-bit executable')
    if request == 'Auto':
        return 'OptiScaler' if arch == 'x86_64' and hint else 'ReShade'
    return request


def launch(directory, mode, layers):
    base = 'WINEDLLOVERRIDES="dxgi=n,b" %command%'
    if mode != 'ReShade' or not layers:
        return base
    path = str(directory / 'dlssnr-amd/int4/layer')
    if any(c in path for c in ':\r\n%'):
        raise ValueError('Move the game to a library without colon, newline or percent for INT4')
    # Steam launch options are shell input, not a string array.
    quoted = "'" + path.replace("'", "'\\''") + "'"
    return f'VK_ADD_LAYER_PATH={quoted} VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4 {base}'


def sha256(path):
    digest = hashlib.sha256()
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f'Not a regular file: {path}')
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verified_copy(stream, destination, size, expected, report=None, cancel: threading.Event | None = None):
    cancel_ev = current_cancel_event(cancel)
    digest = hashlib.sha256()
    with destination.open('xb') as output:
        remaining = size
        while remaining:
            if cancel_ev and cancel_ev.is_set():
                raise CancelledError('Installation cancelled.')
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                break
            output.write(block)
            digest.update(block)
            remaining -= len(block)
            if report:
                report(1 - remaining / size)
        if remaining or stream.read(1):
            raise ValueError('Unexpected size: incomplete or incompatible file')
    if digest.hexdigest() != expected:
        raise ValueError('SHA-256 mismatch: damaged or incompatible file')


def unpack(archive, dest, cancel: threading.Event | None = None):
    cancel_ev = current_cancel_event(cancel)
    dest.mkdir()
    total = 0
    with tarfile.open(archive, 'r:gz') as package:
        for i, entry in enumerate(package):
            if cancel_ev and cancel_ev.is_set():
                raise CancelledError('Installation cancelled.')
            path = dest / entry.name
            if path == dest and entry.isdir():
                continue
            total += entry.size
            if (i > 12000 or total > 1024**3 or entry.size < 0 or '..' in path.parts
                    or dest not in path.parents or path.resolve() != path or '\\' in entry.name):
                raise ValueError('Unsafe engine path or oversized package')
            if entry.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif entry.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = package.extractfile(entry)
                if stream is None:
                    raise ValueError('Unreadable file')
                with stream, path.open('xb') as output:
                    shutil.copyfileobj(stream, output)
                path.chmod(0o700 if entry.mode & 0o111 else 0o600)
            else:
                raise ValueError('Non-regular engine member')


def package_meta(package, arch):
    meta = package.get(arch)
    if (not isinstance(meta, dict) or type(meta.get('size')) is not int or not 0 < meta['size'] <= 512 * 1024**2
            or not isinstance(meta.get('sha256'), str) or not re.fullmatch('[a-f0-9]{64}', meta['sha256'])):
        raise ValueError('Bad engine catalog entry')
    return meta


def fetch(work, version, package, architecture, report, cancel: threading.Event | None = None):
    version_key(version)
    arch = 'i686' if architecture == 'x86' else 'x86_64'
    meta = package_meta(package, arch)
    url = f'{PROJECT}/{version}/DLSSNR-AMD-Vulkan-Linux-{version}-{arch}.tar.gz'
    archive = work / 'engine.tar.gz'
    report(f'Connecting to GitLab · {version}', 1)
    with https_open(url, 90) as response:
        verified_copy(response, archive, meta['size'], meta['sha256'],
                      lambda rate: report('Downloading DLSSNR-AMD from GitLab', 2 + int(29 * rate)),
                      cancel=cancel)
    report('Unpacking verified engine', 32)
    root = work / 'engine'
    unpack(archive, root, cancel=cancel)
    archive.unlink()
    return root


def run(root, work, *args, cancel: threading.Event | None = None):
    cancel_ev = current_cancel_event(cancel)
    if cancel_ev and cancel_ev.is_set():
        raise CancelledError('Installation cancelled.')
    process = subprocess.Popen(['bash', *map(str, args)], cwd=root, stdin=subprocess.DEVNULL,
                               env={'PATH': '/usr/bin:/bin', 'TMPDIR': str(work), 'LC_ALL': 'C',
                                    'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'},
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = 1200.0
    elapsed = 0.0
    try:
        while True:
            if cancel_ev and cancel_ev.is_set():
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise CancelledError('Installation cancelled.')
            try:
                stdout, stderr = process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                elapsed += 0.5
                if elapsed >= deadline:
                    process.kill()
                    process.wait()
                    raise ValueError('DLSSNR-AMD installer timed out')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    if process.returncode:
        why = (stderr or stdout).decode(errors='replace')[-480:]
        raise ValueError('DLSSNR-AMD installer failed: ' + why)


def prepare(work, root, package, arch, mode, source, report, cancel: threading.Event | None = None):
    data = root / 'dlssnr-amd'
    if source.is_dir():
        report('Reusing verified 310.9.16 models', 52)
        for name in BASE:
            shutil.copyfile(source / (name + '.bin'), data / (name + '.bin'))
    else:
        report('Extracting Small & Silver locally · allow several minutes', 52)
        run(root, work, 'model-tools/extract_model.sh', source, data, cancel=cancel)
    for name, digest in BASE.items():
        if sha256(data / (name + '.bin')) != digest:
            raise ValueError(f'{name} failed verification')
    stage = work / 'stage'
    stage.mkdir()
    route = 'optiscaler' if mode == 'OptiScaler' else 'reshade-feeder'
    extra = ['--optiscaler-dll', 'dxgi.dll'] if mode == 'OptiScaler' and package['proxy_option'] else []
    report(f'Building optimized networks & staging {mode}', 67)
    run(root, work, 'install.sh', stage, route, '--renodx', '--no-lumenite', '--model', SMALL, *extra, cancel=cancel)
    # This file describes the disposable tree, not the managed game.
    (stage / 'dlssnr-amd-install.txt').unlink()
    report('Checking networks & host', 80)
    required = ['dxgi.dll', INI, 'dlssnr-amd/dlssnr-amd.default.ini']
    if mode == 'OptiScaler':
        required += ['OptiScaler.ini', 'OptiScaler/plugins/dlssnr-amd.asi']
    else:
        required += ['dlssnr_amd.addon' + ('32' if arch == 'x86' else '64'), 'ReShade.ini']
        if package['layers']:
            required += ['dlssnr-amd/int4/layer/VkLayer_dlssnr_int4.json']
    for name in required:
        if not (stage / name).is_file():
            raise ValueError('Missing runtime file: ' + name)
    checks = dict(BASE)
    for name in (MODELS[1], MODELS[3]):
        checks[name] = (root / name / (name + '.bin.sha256')).read_text().split()[0]
    if package['layers']:
        for name in (MODELS[1] + '_INT4', MODELS[1] + '_INT4_SINK', MODELS[3] + '_INT4'):
            checks[name] = (root / 'int4' / (name + '.bin.sha256')).read_text().split()[0]
    for name, expected in checks.items():
        if sha256(stage / 'dlssnr-amd' / (name + '.bin')) != expected:
            raise ValueError('Invalid weights for ' + name)
    return stage
