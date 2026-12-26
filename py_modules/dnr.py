"""DLSSNR-AMD Linux package adapter. Never run the installer in a game tree."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import ssl
import subprocess
import urllib.error
from http.client import HTTPException
import tarfile
import urllib.request

PROJECT = 'https://gitlab.com/api/v4/projects/88319462/packages/generic/dlssnr-amd'
CATALOG = 'https://raw.githubusercontent.com/5vi5t/decky-neural-rendering/main/engines.json'
CATALOG_API = 'https://api.github.com/repos/5vi5t/decky-neural-rendering/contents/engines.json?ref=main'
QUALITY_ENGINE = '0.1.1-alpha-hotfix'
INI = 'dlssnr-amd.ini'
SMALL, SILVER = 'CC_SMALL_FP8', 'CC_SILVER_AARDWOLD'
MODELS = (SMALL, SMALL + '_OPTIMIZED', SILVER, SILVER + '_OPTIMIZED')
BASE = {SMALL: '7e966e2639dbec6596aa0bac3b8761137d2c40ca8cb4aca30df7ca10043c6e33',
        SILVER: '2b41c888cf4155b8958c665ba64018ab0bd25c85fc71a2b6db86d0d04d1f7fbd'}
DEFAULTS = dict(Model=SMALL, ModelQuality='0', Style='0', Intensity='1', LocalTone='1',
                LocalDetail='1', DetectSkin='1', MatchLocalDetail='1', SkinDetail='1',
                FixedNoisePattern='0', InputHistory='1', History16='1', FrameBlending='1',
                StyleGrading='1', AcceleratedGrading='1', NeuralUplift='1', ResolutionScale='1')
RANGES = dict(Intensity=(0, 2), LocalTone=(0, 2), LocalDetail=(0, 2), SkinDetail=(0, 1),
              FrameBlending=(0, 1), ResolutionScale=(.33, 1))
ENUMS = dict(Model=MODELS, ModelQuality=('0', '1', '2', '3'), Style=('0', '1', '2'))


def profile(saved, changes):
    if not isinstance(changes, dict) or set(changes) - DEFAULTS.keys():
        raise ValueError('Unknown profile setting')
    result = DEFAULTS | saved
    for k, v in changes.items():
        val = str(v)
        if k in RANGES:
            low, high = RANGES[k]
            if not low <= float(val) <= high:
                raise ValueError(f'{k} is outside {low}–{high}')
            val = format(float(val), '.5f').rstrip('0').rstrip('.')
        elif val not in ENUMS.get(k, ('0', '1')):
            raise ValueError(f'Unsupported {k}')
        result[k] = val
    if result['Model'] == MODELS[1] and result['ModelQuality'] == '1':
        result['ModelQuality'] = '0'  # Small does not have a Balanced network.
    return result


def neural_switch(text):
    # Read the installed file, not Decky's profile: NR Control can edit it.
    section = ''
    for line in text.splitlines():
        line = line.partition(';')[0].partition('#')[0].strip().casefold()
        if line.startswith('['):
            section = line[1:].partition(']')[0].strip()
        key, sep, value = line.partition('=')
        if section == 'renodx' and sep and key.strip() == 'neuraluplift':
            if value.strip() in ('0', 'false', 'off', 'no'):
                return '0'
            if value.strip() in ('1', 'true', 'on', 'yes'):
                return '1'
    return None


def render(text, p, layers):
    # Both routes use the upstream single RenoDX layer. Never change [DlssNr]
    # or global Enabled keys by accident. Skin linked = -1 as in PengVIn.
    linked = p['MatchLocalDetail'] == '1'
    fields = {
        'Network': {'Model': p['Model'], 'History Precision': '16' if p['History16'] == '1' else '32',
                    'Style Grade': p['StyleGrading'], 'Style Grade Acceleration': p['AcceleratedGrading']},
        'RenoDX': {'Enabled': '1', 'NeuralUplift': p['NeuralUplift'], 'NRStyle': p['Style'],
                   'NRIntensity': p['Intensity'], 'NRLocalTone': p['LocalTone'],
                   'NRLocalStructure': p['LocalDetail'], 'NRAutoMask': p['DetectSkin'],
                   'NRSkinIndependent': '0' if linked else '1',
                   'NRSkinStructure': '-1' if linked else p['SkinDetail'],
                   'NRNoiseEveryFrame': '0' if p['FixedNoisePattern'] == '1' else '1',
                   'NRPreHistory': p['InputHistory'], 'NRPostHistory': p['FrameBlending'],
                   'NRResolutionScale': p['ResolutionScale']}}
    if layers:
        fields[MODELS[1]] = {'Layers': '0' if p['ModelQuality'] == '1' else p['ModelQuality']}
        fields[MODELS[3]] = {'Layers': p['ModelQuality']}
    pending = {(s.casefold(), k.casefold()): (k, v) for s in fields for k, v in fields[s].items()}
    lines = text.splitlines(keepends=True)
    section = ''
    seen = set()
    for i, line in enumerate(lines):
        if line.strip().startswith('['):
            section = line.strip().strip('[]').casefold()
            if re.fullmatch('layer[0-9]+', section):
                raise ValueError('Multi-layer INI: switch back to one standard layer first')
        key, sep, _ = line.partition('=')
        pair = section, key.strip().casefold()
        # Compare → Apply NR can discard the result even with NeuralUplift on.
        # Older templates have no [Inspect]; keep their layout unchanged.
        if sep and pair == ('inspect', 'applymodel') and p['NeuralUplift'] == '1':
            lines[i] = 'ApplyModel = true\n'
        if sep and pair in pending:
            if pair in seen:
                raise ValueError(f'Duplicate key: {key}')
            seen.add(pair)
            name, value = pending[pair]
            lines[i] = f'{name} = {value}\n'
    if seen != pending.keys():
        raise ValueError(f'Incomplete NR configuration: {sorted(pending.keys() - seen)[0]}')
    return ''.join(lines)


def version_key(version):
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?', version):
        raise ValueError('Invalid engine version')
    return tuple(map(int, version.split('-')[0].split('.')))


def https_open(url: str, timeout: int, *, accept="*/*"):
    # Loader bundles certifi; embedded Python may not see SteamOS's CA paths.
    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        pass  # Standalone Python uses the OS trust store.
    else:
        context.load_verify_locations(cafile=certifi.where())
    request = urllib.request.Request(url, headers={"User-Agent": "Decky-Neural-Rendering", "Accept": accept})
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


def latest_entry(url):
    with https_open(url, 10, accept='application/vnd.github.raw+json') as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Oversized catalog')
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
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verified_copy(stream, destination, size, expected, report=None):
    digest = hashlib.sha256()
    with destination.open('xb') as output:
        remaining = size
        while remaining:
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


def unpack(archive, dest):
    dest.mkdir()
    total = 0
    with tarfile.open(archive, 'r:gz') as package:
        for i, entry in enumerate(package):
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


def fetch(work, version, package, architecture, report):
    version_key(version)
    arch = 'i686' if architecture == 'x86' else 'x86_64'
    meta = package_meta(package, arch)
    url = f'{PROJECT}/{version}/DLSSNR-AMD-Vulkan-Linux-{version}-{arch}.tar.gz'
    archive = work / 'engine.tar.gz'
    report(f'Connecting to GitLab · {version}', 1)
    with https_open(url, 90) as response:
        verified_copy(response, archive, meta['size'], meta['sha256'],
                      lambda rate: report('Downloading DLSSNR-AMD from GitLab', 2 + int(29 * rate)))
    report('Unpacking verified engine', 32)
    root = work / 'engine'
    unpack(archive, root)
    archive.unlink()
    return root


def run(root, work, *args):
    process = subprocess.run(['bash', *map(str, args)], cwd=root, stdin=subprocess.DEVNULL,
                             env={'PATH': '/usr/bin:/bin', 'TMPDIR': str(work), 'LC_ALL': 'C',
                                  'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'},
                             capture_output=True, timeout=1200)
    if process.returncode:
        why = (process.stderr or process.stdout).decode(errors='replace')[-480:]
        raise ValueError('DLSSNR-AMD installer failed: ' + why)


def prepare(work, root, package, arch, mode, source, report):
    data = root / 'dlssnr-amd'
    if source.is_dir():
        report('Reusing verified 310.9.16 models', 52)
        for name in BASE:
            shutil.copyfile(source / (name + '.bin'), data / (name + '.bin'))
    else:
        report('Extracting Small & Silver locally · allow several minutes', 52)
        run(root, work, 'model-tools/extract_model.sh', source, data)
    for name, digest in BASE.items():
        if sha256(data / (name + '.bin')) != digest:
            raise ValueError(f'{name} failed verification')
    stage = work / 'stage'
    stage.mkdir()
    route = 'optiscaler' if mode == 'OptiScaler' else 'reshade-feeder'
    extra = ['--optiscaler-dll', 'dxgi.dll'] if mode == 'OptiScaler' and package['proxy_option'] else []
    report(f'Building optimized networks & staging {mode}', 67)
    run(root, work, 'install.sh', stage, route, '--renodx', '--no-lumenite', '--model', SMALL, *extra)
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
