"""Reversible, per-game neural rendering setup. Never load the model DLL as code."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
import os
import re
import shutil
import ssl
import struct
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import decky
try:  # Loader adds py_modules to sys.path.
    import dnr, dnr_library
except ModuleNotFoundError:  # Source checkout.
    from py_modules import dnr, dnr_library

INI, sha256, verified_copy = dnr.INI, dnr.sha256, dnr.verified_copy

REPOSITORY = "5vi5t/decky-neural-rendering"
MODEL_NAME = "nvngx_dlssnr.dll"
MANIFEST_VERSION = 1
MODEL_URL = ("https://github.com/RankFTW/rhi-repo/releases/download/"
             "dlssnr-310.9.16-nvidia/nvngx_dlssnr_310.9.16-nvidia.zip")
ZIP_HASH = "5277355f0578d36f2a25413d8c7ff4c6f9966cea5bad714305f23b20173e09f6"
DLL_HASH = "2bc19bc09a7b89dd44f73e2ac0108fcc586e2154bdd0830f242f4f040e28789f"
DLL_SIZE = 266424944
ZIP_SIZE = 184678049


def unescape_vdf(value: str) -> str:
    return re.sub(r'\\(["\\])', r'\1', value)


def vdf_value(text: str, key: str) -> str:
    match = re.search(rf'"{re.escape(key)}"\s+"((?:\\.|[^"\\])*)"', text)
    return unescape_vdf(match.group(1)) if match else ""


def pe_architecture(path: Path) -> str | None:
    try:
        with path.open("rb") as source:
            if source.read(2) != b"MZ":
                return None
            source.seek(0x3C)
            offset = struct.unpack("<I", source.read(4))[0]
            source.seek(offset)
            if source.read(4) != b"PE\0\0":
                return None
            machine = struct.unpack("<H", source.read(2))[0]
    except (OSError, struct.error):
        return None
    return {0x14C: "x86", 0x8664: "x86_64"}.get(machine)


def stage_model(work: Path, supplied: str, download: bool, report) -> Path:
    dll = work / MODEL_NAME
    if download:
        source = work / "model.zip"
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response:
            verified_copy(response, source, ZIP_SIZE, ZIP_HASH,
                          lambda f: report("Downloading model 310.9.16", 34 + int(f * 15)))
    else:
        source = Path(supplied).expanduser()
        if not source.is_file():
            raise ValueError("Choose a local 310.9.16 DLL or ZIP")
        if source.name.casefold() == MODEL_NAME:
            with source.open("rb") as stream:
                verified_copy(stream, dll, DLL_SIZE, DLL_HASH)
            return dll
        if source.suffix.casefold() != ".zip":
            raise ValueError("Choose nvngx_dlssnr.dll or a ZIP containing it")
    with zipfile.ZipFile(source) as archive:
        matches = [item for item in archive.infolist()
                   if Path(item.filename).name.casefold() == MODEL_NAME and not item.is_dir()]
        if len(matches) != 1:
            raise ValueError("The ZIP must contain exactly one nvngx_dlssnr.dll")
        with archive.open(matches[0]) as stream:
            verified_copy(stream, dll, DLL_SIZE, DLL_HASH)
    return dll


@contextmanager
def atomic_file(path: Path):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        yield temp
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def game_path(directory: Path, relative: str) -> Path:
    path = directory / relative
    if directory not in path.parents or ".." in path.parts or path.resolve() != path:
        raise ValueError(f"Not a regular game path: {relative}")
    return path


def github_open(url: str, timeout: int):
    # Loader bundles certifi; embedded Python may not see SteamOS's CA paths.
    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        pass  # Standalone Python uses the OS trust store.
    else:
        context.load_verify_locations(cafile=certifi.where())
    request = urllib.request.Request(url, headers={"User-Agent": "Decky-Neural-Rendering"})
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def release_metadata() -> dict[str, Any]:
    try:
        with github_open(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", 12) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 429) and error.code < 500:
            raise
        error.close()
    except OSError:
        pass
    # Shared IPs can exhaust the anonymous API quota. Use the same stable
    # release's packaged metadata via github.com, never an unverified ZIP.
    with github_open(f"https://github.com/{REPOSITORY}/releases/latest/download/update.json", 12) as response:
        return json.load(response)


def latest_release(current: str) -> dict[str, Any]:
    try:
        release = release_metadata()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            error.close()
            return {"message": "No stable release metadata found. Retry later or check GitHub Releases."}
        raise
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Not a stable plugin release")
    version = tag[1:]
    if tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
        return {"message": f"Up to date ({current})."}
    filename = f"decky-neural-rendering-{tag}.zip"
    for asset in release["assets"]:
        if asset["name"] != filename:
            continue
        digest = asset.get("digest") or ""
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or (
                type(asset.get("size")) is not int or not 0 < asset["size"] <= 128 * 1024**2):
            raise ValueError("Invalid release size or missing GitHub SHA-256")
        return {"version": version, "hash": digest[7:], "size": asset["size"],
                "url": f"https://github.com/{REPOSITORY}/releases/download/{tag}/{filename}"}
    raise ValueError("Release does not contain a Decky ZIP")


def verify_update(path: Path, version: str) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        prefix = "decky-neural-rendering/"
        if len(set(names)) != len(names) or any(
            not n.startswith(prefix) or ".." in Path(n).parts or "\\" in n for n in names
        ):
            raise ValueError("Unexpected plugin ZIP layout")
        if (json.loads(archive.read(prefix + "plugin.json"))["name"] != "Decky Neural Rendering"
                or json.loads(archive.read(prefix + "package.json"))["version"] != version
                or prefix + "py_modules/dnr.py" not in names or prefix + "engines.json" not in names
                or prefix + "py_modules/dnr_library.py" not in names
                or prefix + "dist/index.js" not in names or prefix + "main.py" not in names
                or archive.testzip() is not None):
            raise ValueError("Incomplete or mismatched plugin update")


def copy_to(source, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_file(path) as temp:
        shutil.copy2(source, temp)


def restore(saved, path):
    if saved.is_file():
        copy_to(saved, path)
    else:
        path.unlink(missing_ok=True)


class Plugin:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._progress = {}
        self._picked = {}

    def _root(self) -> Path:
        return Path(decky.DECKY_PLUGIN_DIR).resolve()

    def _data(self) -> Path:
        root = Path(decky.DECKY_PLUGIN_RUNTIME_DIR).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _manifest_path(self, appid: str) -> Path:
        if not re.fullmatch(r"(?:shortcut-[0-9]+-)?[0-9]+", appid):
            raise ValueError("invalid Steam app ID")
        path = self._data() / "installs" / f"{appid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _read_manifest(self, appid: str) -> dict[str, Any] | None:
        path = self._manifest_path(appid)
        if not path.is_file():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("format") != MANIFEST_VERSION or value.get("appid") != appid:
            raise ValueError("Invalid install record; refusing to overwrite it")
        return value

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        with atomic_file(self._manifest_path(manifest["appid"])) as temp:
            temp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    def _steam_roots(self) -> list[Path]:
        home = Path(decky.DECKY_USER_HOME).expanduser()
        candidates = [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root",
                      home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
        roots: list[Path] = []
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved.is_dir() and resolved not in roots:
                roots.append(resolved)
        for root in list(roots):
            file = root / "steamapps/libraryfolders.vdf"
            if not file.is_file():
                continue
            for encoded in re.findall(r'"path"\s+"((?:\\.|[^"\\])*)"', file.read_text(encoding="utf-8", errors="replace")):
                path = Path(unescape_vdf(encoded)).expanduser().resolve()
                if path.is_dir() and path not in roots:
                    roots.append(path)
        return roots

    def _games(self) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for root in self._steam_roots():
            for shortcut in dnr_library.shortcut_games(root, Path(decky.DECKY_USER_HOME)):
                found.setdefault(shortcut['appid'], shortcut)
            apps = root / "steamapps"
            if not apps.is_dir():
                continue
            for manifest in apps.glob("appmanifest_*.acf"):
                try:
                    text = manifest.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                appid = vdf_value(text, "appid")
                install_dir = vdf_value(text, "installdir")
                name = vdf_value(text, "name")
                if not re.fullmatch('[0-9]+', appid) or not name:
                    continue
                if dnr_library.is_tool(appid, name, install_dir) and not self._manifest_path(appid).exists():
                    continue
                game = (apps / 'common' / install_dir).resolve()
                if game.is_dir() and (apps / 'common').resolve() in game.parents:
                    found[appid] = {'appid': appid, 'name': name, 'install_dir': str(game)}
        return sorted(found.values(), key=lambda game: game["name"].casefold())

    def _game(self, appid: str) -> dict[str, Any]:
        for game in self._games():
            if game["appid"] == appid:
                return game
        raise ValueError("Game not found. Refresh the library.")

    def _targets(self, game: dict[str, Any]) -> list[dict[str, str]]:
        direct = 'shortcut' in game
        if direct:
            # Never recursively scan the parent of an arbitrary shortcut (e.g.
            # /usr/bin, a user's home, or a folder shared by several games).
            record = self._read_manifest(game['appid'])
            picked = self._picked.get(game['appid'])
            path = record['exe'] if record else picked or game['shortcut']
            if not path or not Path(path).is_absolute():
                return []
            exe = Path(path)
            if exe.is_symlink() or exe.suffix.casefold() != '.exe' or not exe.is_file():
                return []
            exe = exe.resolve()
            root = exe.parent
            if root.stat().st_uid != Path(decky.DECKY_USER_HOME).stat().st_uid or not os.access(root, os.W_OK):
                return []
            candidates = [exe]
        else:
            root = Path(game['install_dir']).resolve()
            candidates = root.rglob('*.[eE][xX][eE]')
        result: list[dict[str, str]] = []
        hints = {"nvngx_dlss.dll", "libxess.dll", "libxess_dx11.dll", "ffx_fsr2_api_x64.dll",
                 "ffx_fsr3upscaler_x64.dll", "amd_fidelityfx_dx12.dll", "sl.dlss.dll"}
        dlls = root.glob('*.[dD][lL][lL]') if direct else root.rglob('*.[dD][lL][lL]')
        hint = next((p.name for p in dlls
                     if p.name.lower() in hints and p.is_file() and not p.is_symlink()
                     and 'optiscaler' not in (part.lower() for part in p.parts)), '')
        ignored = ("crashreport", "easyanticheat", "eac_launcher", "uninstall", "setup", "launcher", "redist")
        for executable in candidates:
            if len(result) >= 80:
                break
            lowered = executable.name.casefold()
            if any(token in lowered for token in ignored) or executable.is_symlink() or not executable.is_file():
                continue
            architecture = pe_architecture(executable)
            if not architecture:
                continue
            directory = executable.parent.resolve()
            if root != directory and root not in directory.parents:
                continue
            result.append({"exe": str(executable), "directory": str(directory), "architecture": architecture,
                           "hint": hint, "automatic": dnr.choose("Auto", architecture, hint)})
        return sorted(result, key=lambda item: ("-shipping.exe" not in item["exe"].lower(), item["exe"].casefold()))

    def _target(self, appid: str, exe: str) -> tuple[dict[str, Any], dict[str, str]]:
        game = self._game(appid)
        target = next((item for item in self._targets(game) if item["exe"] == exe), None)
        if not target:
            raise ValueError("select an executable reported by this plugin")
        return game, target

    def _remove_files(self, manifest: dict[str, Any]) -> dict[str, Any]:
        directory = Path(manifest["directory"])
        backup = Path(manifest["backup"]) if manifest.get("backup") else None
        removed, preserved, restored = [], [], []
        for entry in reversed(manifest["files"]):
            relative = entry["path"]
            path = game_path(directory, relative)
            if path.exists() and (not path.is_file() or sha256(path) != entry["sha256"]):
                preserved.append(relative)
                continue
            if backup and (backup / relative).is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                with atomic_file(path) as temp:
                    shutil.copy2(backup / relative, temp)
                restored.append(relative)
            elif path.exists():
                path.unlink()
                removed.append(relative)
        return {"message": "Removed managed files.", "removed": removed, "preserved": preserved,
                "restored": restored}

    def _version(self) -> str:
        return json.loads((self._root() / "package.json").read_text(encoding="utf-8"))["version"]

    async def _main(self) -> None:
        (self._data() / "update.zip").unlink(missing_ok=True)
        for path in self._data().glob("update-*.zip"):
            if re.fullmatch(r"update-[0-9a-f]{64}\.zip", path.name):
                path.unlink(missing_ok=True)

    async def check_update(self) -> dict[str, Any]:
        return await asyncio.to_thread(latest_release, self._version())

    def _prepare_update(self, version: str) -> dict[str, str]:
        # Decky uninstalls the previous plugin before checking the ZIP hash. Stage
        # and verify it first, then let Decky prompt, check it again and reload.
        info = latest_release(self._version())
        if not version or info.get("version") != version:
            raise ValueError("Release changed. Check for updates again.")
        # A retry must not replace the bytes of a different pending prompt.
        destination = self._data() / f"update-{info['hash']}.zip"
        with tempfile.TemporaryDirectory(dir=self._data()) as scratch:
            path = Path(scratch) / "update.zip"
            with github_open(info["url"], 60) as response:
                verified_copy(response, path, info["size"], info["hash"])
            verify_update(path, version)
            path.replace(destination)
        return {"artifact": "file://" + str(destination), "version": version, "hash": info["hash"]}

    async def prepare_update(self, version: str) -> dict[str, str]:
        async with self._lock:
            return await asyncio.to_thread(self._prepare_update, version)

    async def list_games(self) -> dict[str, Any]:
        games = await asyncio.to_thread(self._games)
        managed = {p.stem for p in (self._data() / 'installs').glob('*.json')}
        for game in games:
            game['managed'] = game['appid'] in managed
        return {"games": games, "version": self._version(),
                "home": decky.DECKY_USER_HOME, "engines": sorted(self._catalog(), key=dnr.version_key, reverse=True)}

    async def pick_exe(self, appid: str, path: str):
        async with self._lock:
            game = await asyncio.to_thread(self._game, appid)
            if 'shortcut' not in game or self._read_manifest(appid):
                raise ValueError('Choose an unmanaged non-Steam shortcut')
            # Only the explicit picker may extend the target allowlist. _install
            # still re-checks the exact file, path and PE architecture twice.
            previous = self._picked.get(appid)
            self._picked[appid] = path
            try:
                status = await asyncio.to_thread(self._status, appid)
                if not status['targets']:
                    raise ValueError('Select the actual Windows game EXE in a writable game folder')
                return status
            except Exception:
                if previous is None:
                    self._picked.pop(appid, None)
                else:
                    self._picked[appid] = previous
                raise

    async def remove(self, appid: str) -> dict[str, Any]:
        async with self._lock:
            manifest = self._read_manifest(appid)
            if not manifest:
                raise ValueError("No managed installation exists for this game")
            result = await asyncio.to_thread(self._remove_files, manifest)
            self._manifest_path(appid).unlink()
            return result

    def _report(self, stage, percent):
        self._progress = {"stage": stage, "percent": percent}

    async def progress(self):
        return self._progress

    def _catalog(self):
        return json.loads((self._root() / 'engines.json').read_text())

    def _profile_path(self, appid):
        return self._manifest_path(appid).with_suffix('.profile')

    def _profile(self, appid):
        path = self._profile_path(appid)
        return dnr.profile({}, json.loads(path.read_text()) if path.exists() else {})

    def _installed(self, appid):
        current = self._read_manifest(appid)
        if not current:
            raise ValueError('Install the engine for this game first')
        return current

    def _status(self, appid):
        record = self._read_manifest(appid)
        settings = self._profile(appid)
        if not record:
            return {'installed': False, 'targets': self._targets(self._game(appid)), 'settings': settings}
        folder = Path(record['directory'])
        missing = [e['path'] for e in record['files'] if not game_path(folder, e['path']).is_file()]
        return {'installed': True, 'manifest': {k: v for k, v in record.items() if k != 'files'},
                'missing': len(missing), 'settings': settings}

    async def get_status(self, appid):
        async with self._lock:
            return await asyncio.to_thread(self._status, appid)

    def _save(self, appid, changes):
        record = self._installed(appid)
        previous = self._profile(appid)
        settings = dnr.profile(previous, changes) if changes is not None else dnr.DEFAULTS.copy()
        if not record['layers'] and changes and str(changes.get('ModelQuality', previous['ModelQuality'])) != previous['ModelQuality']:
            raise ValueError('This engine has fixed optimized networks')
        ini = game_path(Path(record['directory']), INI)
        entry = next(item for item in record['files'] if item['path'] == INI)
        managed = sha256(ini) == entry['sha256']
        before = ini.read_bytes()
        new = dnr.render(before.decode('utf-8'), settings, record['layers'])
        path = self._profile_path(appid)
        with atomic_file(ini) as temp:
            temp.write_text(new, encoding='utf-8')
        try:
            with atomic_file(path) as save:
                save.write_text(json.dumps(settings))
            if managed:
                entry['sha256'] = sha256(ini)
                self._save_manifest(record)
        except Exception:
            with atomic_file(ini) as temp:
                temp.write_bytes(before)
            with atomic_file(path) as temp:
                temp.write_text(json.dumps(previous))
            raise
        return {'settings': settings}

    async def save_settings(self, appid, settings):
        if not settings:
            raise ValueError('No settings')
        async with self._lock:
            return await asyncio.to_thread(self._save, appid, settings)

    async def reset_profile(self, appid):
        async with self._lock:
            return await asyncio.to_thread(self._save, appid, None)

    def _deploy(self, game, target, stage, info, replace, old, work):
        appid = game['appid']
        directory = Path(target['directory'])
        settings = self._profile(appid)
        text = dnr.render((stage / INI).read_text(), settings, info['layers'])
        (stage / INI).write_text(text)
        (stage / 'dlssnr-amd/dlssnr-amd.default.ini').write_text(text)
        assets = {str(f.relative_to(stage)): f for f in stage.rglob('*') if f.is_file()}
        prior = {item['path']: item['sha256'] for item in old['files']} if old else {}
        # Never replace the game's own Vulkan loader (matches upstream install.sh).
        if 'vulkan-1.dll' not in prior and (directory / 'vulkan-1.dll').exists():
            assets.pop('vulkan-1.dll', None)
        if old:
            backup = Path(old['backup'])
        else:
            parent = self._data() / 'backups' / appid
            parent.mkdir(parents=True, exist_ok=True)
            backup = Path(tempfile.mkdtemp(dir=parent))
        entries = []
        manifest = {**info, 'format': MANIFEST_VERSION, 'appid': appid, 'name': game['name'],
                    **target, 'files': entries, 'backup': str(backup)}
        # Stage a rollback copy, never replace original backups on an upgrade.
        self._report('Checking existing files', 83)
        paths = sorted(set(assets) | set(prior))
        rollback = work / 'rollback'
        changed = []
        kept = set()
        for rel in paths:
            path = game_path(directory, rel)
            if not path.exists():
                continue
            if not path.is_file():
                raise ValueError(f'Cannot replace {rel}')
            if rel in prior:
                if sha256(path) != prior[rel]:
                    if rel in ('ReShade.ini', 'ReShadePreset.ini', 'OptiScaler.ini') and rel in assets:
                        kept.add(rel)
                        entries.append({'path': rel, 'sha256': prior[rel]})
                        continue
                    raise ValueError(f'Externally edited {rel}; back it up and restore before updating')
            elif not replace or old:
                raise ValueError(f'{rel} already exists. Enable backup and replace or move it first.')
            copy_to(path, rollback / rel)
            if rel not in prior:
                copy_to(path, backup / rel)
        try:
            for i, rel in enumerate(paths):
                if rel in kept:
                    continue
                self._report('Installing ' + info['mode'], 86 + int(i * 13 / len(paths)))
                path = game_path(directory, rel)
                if rel in assets:
                    copy_to(assets[rel], path)
                    changed.append(rel)
                    entries.append({'path': rel, 'sha256': sha256(path)})
                else:
                    restore(backup / rel, path)
                    changed.append(rel)
            self._save_manifest(manifest)
        except Exception:
            for rel in reversed(changed):
                restore(rollback / rel, game_path(directory, rel))
            raise
        self._report('Complete', 100)
        return {'message': f"{info['mode']} · {info['engine']}. Restart the game.", 'launch': info['launch']}

    def _latest(self):
        catalog = self._catalog()
        bundled = max(catalog, key=dnr.version_key)
        warning = ''
        try:
            remote = dnr.newer(bundled)
            if remote.get('version'):
                return remote['version'], remote['package'], warning
        except OSError:
            # GitHub can be unreachable while GitLab and local models work.
            warning = 'Online check failed. Using the bundled catalog.'
        return bundled, catalog[bundled], warning

    def _install(self, appid, exe, model_path, replace, download, request, version, old=None):
        self._report('Checking game and package', 1)
        if not old and self._read_manifest(appid):
            raise ValueError('This game is already managed')
        game, target = self._target(appid, exe)
        directory = Path(target['directory'])
        arch = target['architecture']
        mode = dnr.choose(request, arch, target['hint'])
        warning = ''
        if old:
            if str(directory) != old['directory'] or arch != old['architecture']:
                raise ValueError('Game moved or changed architecture')
            if version == old['engine']:
                raise ValueError('This engine is already installed')
            package = self._catalog().get(version)
            if not package:
                update = dnr.newer(old['engine'])
                if update.get('version') != version or not version:
                    raise ValueError('Engine changed. Check again.')
                package = update['package']
        else:
            package = self._catalog().get(version)
            if not package and version != 'latest':
                raise ValueError('Choose a listed DLSSNR-AMD version')
            for record in (self._data() / 'installs').glob('*.json'):
                if json.loads(record.read_text())['directory'] == str(directory):
                    raise ValueError('This directory is managed for another game')
            if (directory / 'dlssnr-amd-install.txt').exists():
                raise ValueError('Remove the upstream installation first')
            if not replace and any((directory / f).exists() for f in ('dxgi.dll', INI)):
                raise ValueError('Existing files: enable backup and replace or move them first')
            if version == 'latest':
                self._report('Checking for the latest tested DLSSNR-AMD', 1)
                version, package, warning = self._latest()
        info = dict(mode=mode, engine=version, layers=package['layers'],
                    launch=dnr.launch(directory, mode, package['layers']))
        with tempfile.TemporaryDirectory(dir=self._data()) as temp:
            work = Path(temp)
            root = dnr.fetch(work, version, package, arch, self._report)
            source = game_path(directory, 'dlssnr-amd') if old else stage_model(work, model_path, download, self._report)
            stage = dnr.prepare(work, root, package, arch, mode, source, self._report)
            if self._target(appid, exe)[1]['architecture'] != arch:
                raise ValueError('Game changed while preparing')
            result = self._deploy(game, target, stage, info, replace, old, work)
            if warning:
                result['message'] += ' ' + warning
            return result

    async def install(self, appid, exe, model_path, backup_replace, anti_cheat_acknowledged,
                      mode='Auto', download=False, version='latest'):
        if anti_cheat_acknowledged is not True:
            raise ValueError('Confirm this is an offline game with no anti-cheat')
        async with self._lock:
            return await asyncio.to_thread(self._install, appid, exe, model_path, backup_replace is True,
                                           download is True, mode, version)

    async def check_engine(self, appid):
        current = self._installed(appid)['engine']
        version, package, warning = await asyncio.to_thread(self._latest)
        if dnr.version_key(version) <= dnr.version_key(current):
            return {'message': warning or f'No newer tested engine than {current}.'}
        return {'version': version, 'layers': package['layers'],
                'message': f'{warning} DLSSNR-AMD {version} available.'.strip()}

    async def update_engine(self, appid, version):
        async with self._lock:
            old = self._installed(appid)
            return await asyncio.to_thread(self._install, appid, old['exe'], '', False, False,
                                           old['mode'], version, old)
