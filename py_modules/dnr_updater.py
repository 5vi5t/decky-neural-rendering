"""Plugin release check, archive verification and safe staging for Decky Loader updates."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
from typing import Any
import urllib.error
import zipfile

try:
    import dnr
    import dnr_log
except ModuleNotFoundError:
    from py_modules import dnr, dnr_log

REPOSITORY = dnr.REPO


def release_metadata() -> dict[str, Any]:
    try:
        with dnr.https_open(f'https://api.github.com/repos/{REPOSITORY}/releases/latest', 12) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 429) and error.code < 500:
            raise
        error.close()
    except OSError as exc:
        dnr_log.warning('GitHub API release check failed (%s); falling back to update.json', exc)
    # Shared IPs can exhaust the anonymous API quota. Use the same stable
    # release's packaged metadata via github.com, never an unverified ZIP.
    with dnr.https_open(f'https://github.com/{REPOSITORY}/releases/latest/download/update.json', 12) as response:
        return json.load(response)


def latest_release(current: str) -> dict[str, Any]:
    try:
        release = release_metadata()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            error.close()
            return {'message': 'No stable release metadata found. Retry later or check GitHub Releases.'}
        raise
    tag = release['tag_name']
    if release['draft'] or release['prerelease'] or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
        raise ValueError('Not a stable plugin release')
    version = tag[1:]
    if dnr.version_key(version) <= dnr.version_key(current):
        return {'message': f'Up to date ({current}).'}
    filename = f'decky-neural-rendering-{tag}.zip'
    for asset in release['assets']:
        if asset['name'] != filename:
            continue
        digest = asset.get('digest') or ''
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or (
                type(asset.get('size')) is not int or not 0 < asset['size'] <= 128 * 1024**2):
            raise ValueError('Invalid release size or missing GitHub SHA-256')
        return {
            'version': version,
            'hash': digest[7:],
            'size': asset['size'],
            'url': f'https://github.com/{REPOSITORY}/releases/download/{tag}/{filename}',
        }
    raise ValueError('Release does not contain a Decky ZIP')


def verify_update(path: Path, version: str) -> None:
    """Validate only the external Decky plugin contract so internal refactors never break updates."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        prefix = 'decky-neural-rendering/'
        if len(set(names)) != len(names) or any(
            not n.startswith(prefix) or '..' in Path(n).parts or '\\' in n for n in names
        ):
            raise ValueError('Unexpected plugin ZIP layout')
        required = (prefix + 'plugin.json', prefix + 'package.json', prefix + 'main.py', prefix + 'dist/index.js')
        if any(item not in names for item in required):
            raise ValueError('Incomplete or mismatched plugin update')
        if (json.loads(archive.read(prefix + 'plugin.json'))['name'] != 'Decky Neural Rendering'
                or json.loads(archive.read(prefix + 'package.json'))['version'] != version
                or archive.testzip() is not None):
            raise ValueError('Incomplete or mismatched plugin update')


def prepare_update(data_dir: Path, current_version: str, target_version: str) -> dict[str, str]:
    # Decky uninstalls the previous plugin before checking the ZIP hash. Stage
    # and verify it first, then let Decky prompt, check it again and reload.
    info = latest_release(current_version)
    if not target_version or info.get('version') != target_version:
        raise ValueError('Release changed. Check for updates again.')
    # A retry must not replace the bytes of a different pending prompt.
    destination = data_dir / f"update-{info['hash']}.zip"
    with tempfile.TemporaryDirectory(dir=data_dir) as scratch:
        path = Path(scratch) / 'update.zip'
        with dnr.https_open(info['url'], 60) as response:
            dnr.verified_copy(response, path, info['size'], info['hash'])
        verify_update(path, target_version)
        path.replace(destination)
    return {'artifact': 'file://' + str(destination), 'version': target_version, 'hash': info['hash']}
