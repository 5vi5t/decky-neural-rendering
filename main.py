"""Reversible, per-game neural rendering setup. Never load the model DLL as code."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
import os
import re
import shutil
import struct
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import decky
try:  # Loader adds py_modules to sys.path.
    import dnr
except ModuleNotFoundError:  # Source checkout.
    from py_modules import dnr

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


def latest_release(current: str) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            release = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {"message": "No stable GitHub release published yet."}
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
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not 0 < asset["size"] <= 128 * 1024**2:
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

    def _root(self) -> Path:
        return Path(decky.DECKY_PLUGIN_DIR).resolve()

    def _data(self) -> Path:
        root = Path(decky.DECKY_PLUGIN_RUNTIME_DIR).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _manifest_path(self, appid: str) -> Path:
        if not re.fullmatch(r"[0-9]+", appid):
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
        candidates = [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"]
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
            apps = root / "steamapps"
            if not apps.is_dir():
                continue
            for manifest in apps.glob("appmanifest_*.acf"):
                text = manifest.read_text(encoding="utf-8", errors="replace")
                appid = vdf_value(text, "appid")
                install_dir = vdf_value(text, "installdir")
                name = vdf_value(text, "name")
                game = (apps / "common" / install_dir).resolve()
                if appid.isascii() and appid.isdigit() and name and game.is_dir() and str(game).startswith(str((apps / "common").resolve()) + os.sep):
                    found[appid] = {"appid": appid, "name": name, "install_dir": str(game)}
        return sorted(found.values(), key=lambda game: game["name"].casefold())

    def _game(self, appid: str) -> dict[str, Any]:
        if not appid.isdigit():
            raise ValueError("invalid Steam app ID")
        for game in self._games():
            if game["appid"] == appid:
                return game
        raise ValueError("installed Steam game was not found")

    def _targets(self, game: dict[str, Any]) -> list[dict[str, str]]:
        root = Path(game["install_dir"]).resolve()
        result: list[dict[str, str]] = []
        hints = {"nvngx_dlss.dll", "libxess.dll", "libxess_dx11.dll", "ffx_fsr2_api_x64.dll",
                 "ffx_fsr3upscaler_x64.dll", "amd_fidelityfx_dx12.dll", "sl.dlss.dll"}
        hint = next((p.name for p in root.rglob("*.[dD][lL][lL]")
                     if p.name.lower() in hints and p.is_file() and not p.is_symlink()
                     and 'optiscaler' not in (part.lower() for part in p.parts)), '')
        ignored = ("crashreport", "easyanticheat", "eac_launcher", "uninstall", "setup", "launcher", "redist")
        for executable in root.rglob("*.[eE][xX][eE]"):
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

    async def check_update(self) -> dict[str, Any]:
        return await asyncio.to_thread(latest_release, self._version())

    def _prepare_update(self, version: str) -> dict[str, str]:
        # Decky uninstalls the previous plugin before checking the ZIP hash. Stage
        # and verify it first, then let Decky prompt, check it again and reload.
        info = latest_release(self._version())
        if not version or info.get("version") != version:
            raise ValueError("Release changed. Check for updates again.")
        destination = self._data() / "update.zip"
        with tempfile.TemporaryDirectory(dir=self._data()) as scratch:
            path = Path(scratch) / "update.zip"
            with urllib.request.urlopen(info["url"], timeout=60) as response:
                verified_copy(response, path, info["size"], info["hash"])
            verify_update(path, version)
            path.replace(destination)
        return {"artifact": "file://" + str(destination), "version": version, "hash": info["hash"]}

    async def prepare_update(self, version: str) -> dict[str, str]:
        async with self._lock:
            return await asyncio.to_thread(self._prepare_update, version)

    async def list_games(self) -> dict[str, Any]:
        return {"games": await asyncio.to_thread(self._games), "version": self._version(),
                "home": decky.DECKY_USER_HOME, "engines": list(self._catalog())}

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

    def _install(self, appid, exe, model_path, replace, download, request, version, old=None):
        self._report('Checking game and package', 1)
        if not old and self._read_manifest(appid):
            raise ValueError('This game is already managed')
        game, target = self._target(appid, exe)
        directory = Path(target['directory'])
        arch = target['architecture']
        mode = dnr.choose(request, arch, target['hint'])
        if old:
            if str(directory) != old['directory'] or arch != old['architecture']:
                raise ValueError('Game moved or changed architecture')
            update = dnr.newer(old['engine'])
            if update.get('version') != version or not version:
                raise ValueError('Engine changed. Check again.')
            package = update['package']
        else:
            package = self._catalog()[version]
            for record in (self._data() / 'installs').glob('*.json'):
                if json.loads(record.read_text())['directory'] == str(directory):
                    raise ValueError('This directory is managed for another game')
            if (directory / 'dlssnr-amd-install.txt').exists():
                raise ValueError('Remove the upstream installation first')
            if not replace and any((directory / f).exists() for f in ('dxgi.dll', INI)):
                raise ValueError('Existing files: enable backup and replace or move them first')
        info = dict(mode=mode, engine=version, layers=package['layers'],
                    launch=dnr.launch(directory, mode, package['layers']))
        with tempfile.TemporaryDirectory(dir=self._data()) as temp:
            work = Path(temp)
            root = dnr.fetch(work, version, package, arch, self._report)
            source = game_path(directory, 'dlssnr-amd') if old else stage_model(work, model_path, download, self._report)
            stage = dnr.prepare(work, root, package, arch, mode, source, self._report)
            if self._target(appid, exe)[1]['architecture'] != arch:
                raise ValueError('Game changed while preparing')
            return self._deploy(game, target, stage, info, replace, old, work)

    async def install(self, appid, exe, model_path, backup_replace, anti_cheat_acknowledged,
                      mode='Auto', download=False, version=dnr.QUALITY_ENGINE):
        if anti_cheat_acknowledged is not True:
            raise ValueError('Confirm this is an offline game with no anti-cheat')
        async with self._lock:
            return await asyncio.to_thread(self._install, appid, exe, model_path, backup_replace is True,
                                           download is True, mode, version)

    async def check_engine(self, appid):
        result = await asyncio.to_thread(dnr.newer, self._installed(appid)['engine'])
        return {'version': result.get('version'), 'message': result.get('message'),
                'layers': result.get('package', {}).get('layers')}

    async def update_engine(self, appid, version):
        async with self._lock:
            old = self._installed(appid)
            return await asyncio.to_thread(self._install, appid, old['exe'], '', False, False,
                                           old['mode'], version, old)
