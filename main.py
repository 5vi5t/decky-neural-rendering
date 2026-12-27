"""Reversible, per-game neural rendering setup. Never load the model DLL as code."""
from __future__ import annotations

import asyncio
import hashlib
from contextlib import contextmanager
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import time
import urllib.error
import uuid
import zipfile
from pathlib import Path
from typing import Any

import decky
try:  # Loader adds py_modules to sys.path.
    import dnr, dnr_library, dnr_runtime, dnr_files as filesys
except ModuleNotFoundError:  # Source checkout.
    from py_modules import dnr, dnr_library, dnr_runtime, dnr_files as filesys

INI, sha256, verified_copy = dnr.INI, dnr.sha256, dnr.verified_copy

REPOSITORY = "5vi5t/decky-neural-rendering"
MODEL_NAME = "nvngx_dlssnr.dll"
MANIFEST_VERSION = 2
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
        report('Connecting to GitHub for model 310.9.16', 33)
        with dnr.https_open(MODEL_URL, 60) as response:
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


def release_metadata() -> dict[str, Any]:
    try:
        with dnr.https_open(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", 12) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 429) and error.code < 500:
            raise
        error.close()
    except OSError:
        pass
    # Shared IPs can exhaust the anonymous API quota. Use the same stable
    # release's packaged metadata via github.com, never an unverified ZIP.
    with dnr.https_open(f"https://github.com/{REPOSITORY}/releases/latest/download/update.json", 12) as response:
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
                or prefix + "py_modules/dnr_runtime.py" not in names
                or prefix + "settings.json" not in names or prefix + "py_modules/dnr_files.py" not in names
                or prefix + "dist/index.js" not in names or prefix + "main.py" not in names
                or archive.testzip() is not None):
            raise ValueError("Incomplete or mismatched plugin update")


def copy_to(source, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_file(path) as temp:
        shutil.copy2(source, temp)



ROUTES = (('x86_64', 'ReShade'), ('x86_64', 'OptiScaler'), ('x86', 'ReShade'))


def require_closed(appid, exe):
    # Steam's RunningApps is checked in the UI. Also catch Proton starting
    # during staging and direct launches with the full executable path.
    path = Path(exe)
    if path.is_file() and next(dnr_runtime.processes([path], {}), None):
        raise ValueError('Close the game, then try again.')
    steam_id = appid.split('-')[-1].encode()
    ids = {key + steam_id for key in (b'SteamAppId=', b'SteamGameId=')}
    paths = {os.fsencode(exe), os.fsencode('Z:' + exe.replace('/', chr(92)))}
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            running = not paths.isdisjoint((proc / 'cmdline').read_bytes().split(b'\0'))
            if not running and steam_id != b'0':
                running = not ids.isdisjoint((proc / 'environ').read_bytes().split(b'\0'))
            if running:
                raise ValueError('Close the game, then try again.')
        except OSError:
            continue  # Exited or inaccessible process.


def log_position(folder):
    try:
        info = (folder / 'dlssnr-amd.log').lstat()
        if stat.S_ISREG(info.st_mode):
            return info.st_dev, info.st_ino, info.st_size
    except OSError:
        pass
    return None


def switch_event(folder, position, requested):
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
    events = re.findall(rb'^\[nr\] RenoDX-style option: NR (on|off) \(([^\r\n]*)\)\r?\n', data, re.M)
    if not events:
        return 'unconfirmed'
    state, source = events[-1]
    if source != b'[RenoDX] NeuralUplift' or (state == b'on') != (requested == '1'):
        return 'override'
    return 'confirmed'


class Plugin:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._engine_lock = asyncio.Lock()
        self._generation_lock = asyncio.Lock()
        self._tasks = {}
        self._index = None
        self._scans = {}
        self._progress = {}
        self._engine_task = None
        self._engine_job = None
        self._picked = {}
        self._switches = {}
        self._monitor = dnr_runtime.Monitor()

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
        if not path.exists() and not path.is_symlink():
            return None
        if path.is_symlink() or not path.is_file():
            raise ValueError('Unsafe install record')
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("format") not in (1, MANIFEST_VERSION) or value.get("appid") != appid:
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
            # Explicit paths only for wrappers. For a direct shortcut, also
            # check conventional Unreal siblings, never rglob a shared parent.
            record = self._read_manifest(game['appid'])
            paths = [self._picked.get(game['appid']), record['exe'] if record else None, game['shortcut']]
            candidates = [Path(p) for p in paths if p and Path(p).is_absolute()]
            root = Path(game['install_dir']).resolve() if game['shortcut'] else None
            home = Path(decky.DECKY_USER_HOME)
            if root and root.is_dir() and root != home.resolve() and root.stat().st_uid == home.stat().st_uid:
                candidates.extend(p for p in dnr_runtime.unreal_targets(root)
                                  if p.name.lower().endswith('-win64-shipping.exe'))
            candidates = list(dict.fromkeys(candidates))
        else:
            root = Path(game['install_dir']).resolve()
            candidates = root.rglob('*.[eE][xX][eE]')
        result: list[dict[str, str]] = []
        hints = {"nvngx_dlss.dll", "libxess.dll", "libxess_dx11.dll", "ffx_fsr2_api_x64.dll",
                 "ffx_fsr3upscaler_x64.dll", "amd_fidelityfx_dx12.dll", "sl.dlss.dll"}

        def hint_in(dlls):
            return next((str(p) for p in dlls
                         if p.name.lower() in hints and p.is_file() and not p.is_symlink()
                         and 'optiscaler' not in (part.lower() for part in p.parts)), '')

        hint = '' if direct or root is None else hint_in(root.rglob('*.[dD][lL][lL]'))
        ignored = ('crashreport', 'easyanticheat', 'eac_launcher', 'uninstall', 'setup', 'redist', 'prereq')
        for executable in candidates:
            lowered = executable.name.casefold()
            if (not lowered.endswith('.exe') or any(token in lowered for token in ignored)
                    or executable.is_symlink() or not executable.is_file()):
                continue
            architecture = pe_architecture(executable)
            if not architecture:
                continue
            executable = executable.resolve()
            directory = executable.parent
            if direct:
                if directory.stat().st_uid != home.stat().st_uid or not os.access(directory, os.W_OK):
                    continue
                hint = hint_in(directory.glob('*.[dD][lL][lL]'))
            elif root != directory and root not in directory.parents:
                continue
            result.append({'exe': str(executable), 'directory': str(directory), 'architecture': architecture,
                           'hint': hint, 'automatic': dnr.choose('Auto', architecture, hint)})

        def unreal(path):
            return (path.parent.as_posix().casefold().endswith('/binaries/win64')
                    and path.name.casefold().endswith('-shipping.exe'))

        has_unreal = any(unreal(Path(item['exe'])) for item in result)
        names = {game['name'].casefold(), root.name.casefold() if root else ''}

        def rank(item):
            path = Path(item['exe'])
            name = path.name.casefold()
            # A direct non-Steam shortcut uses the EXE's parent as its root,
            # which may itself be Binaries/Win64 rather than the launcher folder.
            is_unreal = unreal(path)
            launcher = not is_unreal and ('launcher' in name or (has_unreal and path.parent == root))
            if launcher:
                item['label'] = 'Launcher'
            helper = any(token in name for token in ('helper', 'crash', 'unins0', 'updater', 'benchmark'))
            shipping = 0 if name.endswith('-win64-shipping.exe') else 1
            return (shipping if is_unreal else 2,
                    launcher, helper, not name.endswith('-shipping.exe'), path.stem.casefold() not in names,
                    path.parent != root, item['architecture'] != 'x86_64', str(path).casefold(), str(path))

        result.sort(key=rank)
        if result and 'label' not in result[0]:
            result[0]['label'] = 'Recommended'
        return result

    def _target(self, appid: str, exe: str) -> tuple[dict[str, Any], dict[str, str]]:
        game = self._game(appid)
        target = next((item for item in self._targets(game) if item["exe"] == exe), None)
        if not target:
            raise ValueError("select an executable reported by this plugin")
        return game, target

    def _remove_files(self, manifest: dict[str, Any]) -> dict[str, Any]:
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
        filesys.commit(self, appid, [directory], plan, None,
                       lambda: require_closed(appid, manifest['exe']), copy_to, atomic_file)
        self._switches.pop(appid, None)
        return {'message': 'Removed managed files.', 'removed': removed, 'preserved': preserved,
                'restored': restored, 'backup': manifest['backup']}

    def _recover(self):
        journal = self._data() / 'transaction.json'
        if journal.exists():
            return filesys.recover(self, journal)

    async def recover_files(self):
        return await self._with_manifest_lock(self._recover)

    def _accept_legacy(self, appid, token):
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

    def _capture_verified_ini(self, record):
        # Backup approval never approves external settings. Parse the exact
        # bytes we verified, not a second read or a rendering of the profile.
        ini = game_path(filesys.check_root(record), INI)
        entry = next((item for item in record['files'] if item['path'] == INI), None)
        if entry and ini.is_file():
            raw = ini.read_bytes()
            if hashlib.sha256(raw).hexdigest() == entry['sha256']:
                record['snapshot'] = dnr.parse(raw.decode('utf-8'), record['layers'])[0]

    def _backfill_snapshot(self, record):
        # 0.9.0 wrote confirmed v2 records without the merge baseline. Never
        # change a journal's pre-image or replace an existing partial merge.
        if (record and record['format'] == MANIFEST_VERSION and record.get('legacyConfirmed')
                and 'snapshot' not in record and not (self._data() / 'transaction.json').exists()):
            self._capture_verified_ini(record)
            if 'snapshot' in record:
                self._save_manifest(record)

    def _backfill_installs(self):
        for path in (self._data() / 'installs').glob('*.json'):
            try:
                self._backfill_snapshot(self._read_manifest(path.stem))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                # One unavailable drive or malformed record must not stop startup.
                # Opening that game retries the check and surfaces any issue.
                continue

    def _version(self) -> str:
        return json.loads((self._root() / "package.json").read_text(encoding="utf-8"))["version"]

    async def _with_manifest_lock(self, action, *args, **kwargs):
        # Do not release the writer lock while a cancelled caller's thread
        # can still be completing an atomic manifest update.
        async def run():
            async with self._lock:
                return await asyncio.to_thread(action, *args, **kwargs)

        return await asyncio.shield(run())

    async def _main(self) -> None:
        try:
            await self.recover_files()
            await self._with_manifest_lock(self._backfill_installs)
        except (ValueError, OSError):
            pass  # Keep the journal and block further writes until manual retry.
        last = self._data() / 'engine-job.json'
        if last.is_file():
            self._engine_job = json.loads(last.read_text())
            if self._engine_job['running']:
                self._engine_job.update(running=False, message='Interrupted. Verify local cache and retry installation.')
        # Bound receipt storage, retaining recent results across loader restarts.
        for item in (self._data() / 'receipts').glob('*'):
            if item.is_file() and item.stat().st_mtime < time.time() - 30 * 86400:
                item.unlink(missing_ok=True)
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
            with dnr.https_open(info["url"], 60) as response:
                verified_copy(response, path, info["size"], info["hash"])
            verify_update(path, version)
            path.replace(destination)
        return {"artifact": "file://" + str(destination), "version": version, "hash": info["hash"]}

    async def prepare_update(self, version: str) -> dict[str, str]:
        async with self._lock:
            return await asyncio.to_thread(self._prepare_update, version)

    def _library(self, refresh=False):
        start = time.monotonic()
        if refresh or not self._index or start - self._index[0] > 20:
            self._index = (start, self._games())
            self._scans.clear()
        games = {g['appid']: dict(g, managed=False) for g in self._index[1]}
        for path in (self._data() / 'installs').glob('*.json'):
            appid = path.stem
            if appid not in games:
                record = self._installed(appid)
                games[appid] = dict(appid=appid, name=record['name'], install_dir=record['directory'], outside=True)
                if appid.startswith('shortcut-'):
                    games[appid]['account'] = appid.split('-')[1]
            games[appid]['managed'] = True
        return {'games': list(games.values()), 'scanMs': round((time.monotonic() - start) * 1000)}

    async def list_games(self, refresh=True) -> dict[str, Any]:
        return await asyncio.to_thread(self._library, refresh)

    def _display_targets(self, appid):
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
            # Only the explicit picker may extend the target allowlist. _attach
            # still re-checks the exact file, path and PE architecture twice.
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

    async def remove(self, appid: str, operation='', revision='') -> dict[str, Any]:
        return await self._write(appid, operation, revision, lambda: self._remove_files(self._installed(appid)))

    def _receipt(self, operation):
        if not re.fullmatch('[a-zA-Z0-9-]{8,80}', operation):
            raise ValueError('Invalid operation ID')
        root = self._data() / 'receipts'
        root.mkdir(exist_ok=True)
        return root / operation

    async def operation_status(self, operation, fence=False):
        path = self._receipt(operation)
        if operation in self._tasks:
            return {'running': True}
        if not path.exists():
            if not fence:
                return None
            # A late RPC with this ID must never run after the UI reconciles.
            with atomic_file(path) as temp:
                temp.write_text(json.dumps(dict(running=False, error='Request not received. Review and retry.')))
        value = json.loads(path.read_text())
        if value.get('running'):
            return {'running': False, 'interrupted': True, 'message': 'Interrupted. Review files and Steam options.'}
        return value

    async def _write(self, appid, operation, revision, action, generation=False):
        # A disconnected RPC must not release the writer lock while its thread is alive.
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

        async def record():
            try:
                try:
                    result = await execute()
                    receipt = dict(running=False, result=result)
                except Exception as exc:
                    receipt = dict(running=False, error=dnr.error_text(exc),
                                   interrupted=(self._data() / 'transaction.json').exists())
                with atomic_file(path) as temp:
                    temp.write_text(json.dumps(receipt))
                return receipt
            finally:
                self._tasks.pop(operation, None)

        if not operation:
            return await asyncio.shield(execute())
        path = self._receipt(operation)
        if operation not in self._tasks:
            if path.exists():
                return await self.operation_status(operation)
            with atomic_file(path) as temp:
                temp.write_text(json.dumps(dict(running=True, appid=appid)))
            self._tasks[operation] = asyncio.create_task(record())
        return await asyncio.shield(self._tasks[operation])

    async def accept_legacy(self, appid, token, operation, revision):
        return await self._write(appid, operation, revision, lambda: self._accept_legacy(appid, token))

    def _revision(self, appid):
        record = self._read_manifest(appid)
        return filesys.digest([record, filesys.fingerprint(self._profile_path(appid))])

    def _report(self, stage, percent):
        self._progress = {"stage": stage, "percent": percent}

    async def progress(self):
        return self._progress

    def _catalog(self):
        return json.loads((self._root() / 'engines.json').read_text())

    def _profile_path(self, appid):
        return self._manifest_path(appid).with_suffix('.profile')

    def _profile_data(self, appid):
        path = self._profile_path(appid)
        saved = json.loads(path.read_text()) if path.exists() else {}
        qualities = saved.pop('_quality', {})
        # Older profiles allowed .33; migrate to the first selectable step.
        if .33 <= float(saved.get('ResolutionScale', 1)) < .35:
            saved['ResolutionScale'] = '0.35'
        return dnr.profile({}, saved), qualities

    def _profile(self, appid):
        return self._profile_data(appid)[0]

    def _installed(self, appid):
        current = self._read_manifest(appid)
        if not current:
            raise ValueError('Connect this game first')
        return current

    def _differences(self, record, text):
        entry = next(item for item in record['files'] if item['path'] == INI)
        values, _ = dnr.parse(text, record['layers'])
        actual = hashlib.sha256(text.encode()).hexdigest()
        if actual == entry['sha256']:
            return None
        baseline = record.get('snapshot', {})
        changes = {key: [baseline.get(key), values.get(key)] for key in sorted(values.keys() | baseline.keys())
                   if values.get(key) != baseline.get(key)}
        return {'hash': actual, 'changes': changes}

    def _status(self, appid, *, backfill=False):
        start = time.monotonic()
        record = self._read_manifest(appid)
        settings = self._profile(appid)
        result = dict(installed=bool(record), settings=settings, revision=self._revision(appid),
                      targets=self._display_targets(appid), recovery=(self._data() / 'transaction.json').exists())
        result['scanMs'] = round((time.monotonic() - start) * 1000)
        if not record:
            return result
        result['manifest'] = {k: v for k, v in record.items() if k not in ('files', 'snapshot')}
        try:
            if backfill and 'snapshot' not in record:
                self._backfill_snapshot(record)
                if 'snapshot' in record:
                    result['revision'] = self._revision(appid)
            folder = filesys.check_root(record)
            result['free'] = shutil.disk_usage(folder).free
            result['exeMissing'] = not Path(record['exe']).is_file() or Path(record['exe']).is_symlink()
            result['writable'] = os.access(folder, os.R_OK | os.W_OK | os.X_OK)
            result['missingFiles'] = [e['path'] for e in record['files'] if not game_path(folder, e['path']).is_file()]
            result['missing'] = len(result['missingFiles'])
            result['legacy'] = filesys.legacy(record, game_path)
            ini = game_path(folder, INI)
            if ini.is_file():
                text = ini.read_bytes().decode('utf-8')
                result['external'] = self._differences(record, text)
                result['bypass'] = dnr.parse(text, record['layers'])[0].get('Inspect.ApplyModel', 'true').lower() in ('0', 'false', 'off', 'no')
                switch = dnr.neural_switch(text)
                if switch is not None:
                    settings['NeuralUplift'] = switch
        except (OSError, ValueError) as exc:
            result['issue'] = str(exc)
        return result

    async def get_status(self, appid):
        # Retry if the game drive was unavailable at startup.
        return await self._with_manifest_lock(self._status, appid, backfill=True)

    async def runtime_status(self, appid):
        # Do not queue polls behind a lengthy network install. Manifest
        # replacement is atomic and this check is read-only.
        record = self._installed(appid)
        return await asyncio.to_thread(self._monitor.inspect, record)

    async def live_status(self, appid):
        async with self._lock:
            last = self._switches.get(appid)
            if not last or time.monotonic() - last[0] > 120:
                return None
            _, folder, position, requested, changed = last
            state = await asyncio.to_thread(switch_event, folder, position, requested) if changed else 'unchanged'
            return {'requested': requested, 'state': state}

    def _save(self, appid, changes, decision='', reviewed=''):
        record = self._installed(appid)
        folder = filesys.check_root(record)
        previous, qualities = self._profile_data(appid)
        layers = record['layers']
        ini = game_path(folder, INI)
        entry = next(item for item in record['files'] if item['path'] == INI)
        before = ini.read_bytes()
        text = before.decode('utf-8')
        old_stamp = ini.stat().st_mtime_ns
        prior = dnr.neural_switch(text)
        external = self._differences(record, text)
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
            if 'NeuralUplift' not in changes and prior is not None:
                settings['NeuralUplift'] = prior
            conflicts = external['changes'] if external else ()
            new = dnr.render(text, settings, layers, changes, qualities, conflicts)
        requested = settings['NeuralUplift']
        parsed = dnr.parse(new, layers)[0]
        if not external or decision:
            entry['sha256'] = hashlib.sha256(new.encode()).hexdigest()
            record['snapshot'] = parsed
        else:
            record['snapshot'] = {**baseline, **{k: v for k, v in parsed.items() if old_values.get(k) != v}}
        position = log_position(folder)
        path = self._profile_path(appid)
        with tempfile.TemporaryDirectory(dir=self._data()) as tmp:
            config, profile = Path(tmp) / 'config', Path(tmp) / 'profile'
            config.write_text(new, encoding='utf-8')
            stored = {**settings, '_quality': qualities}
            if external and not decision and changes and 'NeuralUplift' not in changes:
                stored['NeuralUplift'] = previous['NeuralUplift']
            profile.write_text(json.dumps(stored))
            if config.stat().st_mtime_ns // 100 == old_stamp // 100:
                os.utime(config, ns=(config.stat().st_atime_ns, old_stamp + 2_000_000_000))
            def verify():
                if dnr.neural_switch(ini.read_text(encoding='utf-8')) != requested:
                    raise ValueError('Neural rendering INI readback failed')
            plan = [(path, profile, filesys.fingerprint(path), sha256(profile))]
            if decision != 'game':
                plan.insert(0, (ini, config, hashlib.sha256(before).hexdigest(), sha256(config)))
            elif sha256(ini) != reviewed:
                raise ValueError('INI changed. Review again.')
            filesys.commit(self, appid, [folder, path.parent], plan, record, lambda: None,
                           copy_to, atomic_file, verify)
        last = self._switches.get(appid)
        if prior != requested or not last or last[3] != requested or not last[4]:
            self._switches[appid] = (time.monotonic(), ini.parent, position, requested, prior != requested)
        return {'settings': settings, 'revision': self._revision(appid), 'external': self._differences(record, new)}

    async def save_settings(self, appid, settings, operation='', revision=''):
        if not settings:
            raise ValueError('No settings')
        return await self._write(appid, operation, revision, lambda: self._save(appid, settings))

    async def resolve_ini(self, appid, decision, reviewed, operation, revision):
        return await self._write(appid, operation, revision, lambda: self._save(appid, {}, decision, reviewed))

    async def reset_profile(self, appid, operation='', revision=''):
        return await self._write(appid, operation, revision, lambda: self._save(appid, None))

    def _deploy(self, game, target, stage, info, replace, old, work):
        appid = game['appid']
        directory = Path(target['directory'])
        default_ini = 'dlssnr-amd/dlssnr-amd.default.ini'
        if replace == 'preview':
            # Read-only plan: don't stage a second copy of the networks before consent.
            assets = {rel: game_path(stage, rel) for rel in work}
            assets.setdefault(default_ini, assets[INI])
        else:
            settings, qualities = self._profile_data(appid)
            text = dnr.render((stage / INI).read_text(), settings, info['layers'], qualities=qualities)
            (stage / INI).write_text(text)
            (stage / default_ini).write_text(text)
            assets = {str(f.relative_to(stage)): f for f in stage.rglob('*') if f.is_file()}
        source = filesys.check_root(old) if old else directory
        prior = {game_path(source, e['path']): e for e in old['files']} if old else {}
        # Never replace the game's own Vulkan loader (matches upstream install.sh).
        loader = directory / 'vulkan-1.dll'
        if loader not in prior and loader.exists():
            assets.pop('vulkan-1.dll', None)
        incoming = {game_path(directory, rel): rel for rel in assets}
        self._report('Checking existing files', 83)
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
            return dict(shared=directory.stat().st_dev == self._data().stat().st_dev,
                        dataFree=shutil.disk_usage(self._data()).free, code='conflict' if conflicts else 'clear', token=key, conflicts=conflicts,
                        size=sum(p.stat().st_size for p in assets.values()), free=shutil.disk_usage(directory).free,
                        backupSize=sum(p.stat().st_size for p in originals.values() if p), launch=info['launch'])
        if isinstance(replace, str) and replace != key:
            raise ValueError('File plan changed. Review conflicts again.')
        if conflicts and not replace:
            raise ValueError('Existing files: enable backup and replace or move them first')
        parent = self._data() / 'backups' / appid
        parent.mkdir(parents=True, exist_ok=True)
        backup = Path(tempfile.mkdtemp(dir=parent))
        entries, plan = [], []
        manifest = {**info, 'format': MANIFEST_VERSION, 'appid': appid, 'name': game['name'],
                    **target, 'files': entries, 'backup': str(backup), 'inode': filesys.root_id(directory),
                    'snapshot': dnr.parse(text, info['layers'])[0]}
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
                        copy_to(original, backup / rel)
                        if filesys.describe(backup / rel, rel) != meta:
                            raise ValueError(f'Backup verification failed: {rel}')
                    new = entry['sha256'] if edited else sha256(assets[rel])
                    entries.append(dict(path=rel, sha256=new, original=meta))
                    if not edited:
                        plan.append((path, assets[rel], current, new))
                elif not edited:
                    plan.append((path, original, current, entry['original'].get('sha256')))

            def guard():
                if old:
                    require_closed(appid, old['exe'])
                if not old or old['exe'] != target['exe']:
                    require_closed(appid, target['exe'])

            filesys.commit(self, appid, {source, directory}, plan, manifest, guard, copy_to, atomic_file)
        except Exception:
            if not (self._data() / 'transaction.json').exists() and self._read_manifest(appid) == old:
                shutil.rmtree(backup, ignore_errors=True)
            raise
        self._switches.pop(appid, None)
        self._report('Complete', 100)
        return {'message': f"Connected · {info['mode']} · {info['engine']}.", 'launch': info['launch']}

    def _latest(self):
        catalog = self._catalog()
        bundled = max(catalog, key=dnr.version_key)
        warning = ''
        try:
            remote = dnr.newer(bundled)
            if remote.get('version'):
                return remote['version'], remote['package'], warning
        except OSError as exc:
            # GitHub can be unreachable while GitLab and local models work.
            warning = f'Online check failed: {dnr.error_text(exc)}. Using the bundled catalog.'
        return bundled, catalog[bundled], warning

    def _cache(self):
        index = self._data() / 'engine.json'
        if not index.exists():
            return None
        try:
            cache = json.loads(index.read_text())
            dnr.version_key(cache['version'])
            if not re.fullmatch('engine-[0-9a-f]{32}', cache['folder']):
                return None
            root = game_path(self._data(), cache['folder'])
            for arch, mode in ROUTES:
                route = f'{arch}-{mode}'
                files = cache['routes'][route]
                if INI not in files or 'dxgi.dll' not in files:
                    return None
                for name, entry in files.items():
                    path = game_path(root / route, name)
                    if not path.is_file() or path.stat().st_size != entry['size']:
                        return None
            return cache
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None  # Incomplete cache: offer Install latest to repair.

    def _engine_status(self):
        cache = self._cache()
        return {'current': cache['version'] if cache else '', 'version': self._version(),
                'home': decky.DECKY_USER_HOME, 'free': shutil.disk_usage(self._data()).free,
                'recovery': (self._data() / 'transaction.json').exists(),
                'engines': sorted(self._catalog(), key=dnr.version_key, reverse=True)}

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
        routes, weights, roots = {}, {}, {}
        for i, (arch, mode) in enumerate(ROUTES):
            route = f'{arch}-{mode}'
            def report(stage, percent):
                self._report(f'{stage} · {arch}', 2 + i * 32 + int(percent * .38))
            if arch not in roots:
                folder = work / arch
                folder.mkdir()
                roots[arch] = dnr.fetch(folder, version, package, arch, report)
            if source is None:
                source = stage_model(work, model_path, not model_path, report)
            stage = dnr.prepare(work, roots[arch], package, arch, mode, source, report)
            # Catch incompatible upstream templates before activating this build.
            dnr.render((stage / INI).read_text(), dnr.DEFAULTS, package['layers'])
            template = stage.rename(destination / route)
            if i == 0:
                source = template / 'dlssnr-amd'
            files = routes[route] = {}
            for path in template.rglob('*'):
                if path.is_symlink():
                    raise ValueError('Unexpected link in runtime')
                if not path.is_file():
                    continue
                digest = sha256(path)
                files[str(path.relative_to(template))] = {'sha256': digest, 'size': path.stat().st_size}
                # Only immutable cache templates share weights. Games get copies.
                if path.suffix == '.bin' and digest in weights:
                    path.unlink()
                    path.hardlink_to(weights[digest])
                elif path.suffix == '.bin':
                    weights[digest] = path
        return {'version': version, 'layers': package['layers'], 'routes': routes}

    def _install_engine(self, version, model_path, expected):
        self._report('Checking DLSSNR-AMD', 1)
        old = self._cache()
        warning = ''
        if version == 'latest':
            self._report('Checking GitHub engine catalog', 1)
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
        source = None
        if old:
            previous = data / old['folder']
            if old['version'] == version and all(
                sha256(previous / route / name) == entry['sha256']
                for route, files in old['routes'].items() for name, entry in files.items()
            ):
                self._report('Complete', 100)
                return {'current': version, 'message': warning or 'Already installed.'}
            models = previous / 'x86_64-ReShade/dlssnr-amd'
            if not model_path and all(sha256(models / (k + '.bin')) == v for k, v in dnr.BASE.items()):
                source = models
        with tempfile.TemporaryDirectory(dir=data) as tmp:
            work = Path(tmp)
            ready = work / 'ready'
            ready.mkdir()
            cache = self._build_cache(work, ready, version, package, model_path, source)
            cache['folder'] = 'engine-' + uuid.uuid4().hex
            dest = ready.rename(data / cache['folder'])
            try:
                with atomic_file(data / 'engine.json') as index:
                    index.write_text(json.dumps(cache))
            except Exception:
                shutil.rmtree(dest, ignore_errors=True)
                raise
        # Old generations stay pinned until all local copies have completed.
        self._report('Complete', 100)
        return {'current': version, 'message': warning or 'Engine and models ready.'}

    async def install_engine(self, version='latest', model_path='', expected=''):
        async with self._engine_lock:
            result = await asyncio.to_thread(self._install_engine, version, model_path, expected)
            async with self._generation_lock:
                await asyncio.to_thread(self._prune)
            return result

    def _prune(self):
        cache = self._cache()
        if cache:
            for folder in self._data().glob('engine-*'):
                if (re.fullmatch('engine-[0-9a-f]{32}', folder.name) and not folder.is_symlink()
                        and folder.name != cache['folder'] and folder.is_dir()):
                    shutil.rmtree(folder, ignore_errors=True)

    async def verify_cache(self):
        async with self._generation_lock:
            return await asyncio.to_thread(self._verify_cache)

    def _verify_cache(self):
        cache = self._cache()
        if not cache:
            raise ValueError('Missing or incomplete cache. Reinstall engine.')
        for route, entries in cache['routes'].items():
            for name, entry in entries.items():
                if sha256(self._data() / cache['folder'] / route / name) != entry['sha256']:
                    raise ValueError(f'Damaged file: {route}/{name}. Reinstall engine.')
        return cache['version']

    # A QAM panel can disappear while a download is running. Keep the task
    # and its last result in the plugin, independent of the requesting view.
    async def start_engine(self, version='latest', model_path='', expected=''):
        if self._engine_task is None or self._engine_task.done():
            self._report('Preparing DLSSNR-AMD', 0)
            self._engine_job = {'running': True, 'id': uuid.uuid4().hex}
            with atomic_file(self._data() / 'engine-job.json') as temp:
                temp.write_text(json.dumps(self._engine_job))
            self._engine_task = asyncio.create_task(self._run_engine(version, model_path, expected))
        return await self.engine_job()

    async def _run_engine(self, version, model_path, expected):
        try:
            result = await self.install_engine(version, model_path, expected)
            self._engine_job = {**self._engine_job, 'running': False, **result}
        except Exception as exc:
            stage = self._progress['stage']
            self._engine_job = {**self._engine_job, 'running': False, 'message': f'Install failed · {stage}: {dnr.error_text(exc)}'}

        with atomic_file(self._data() / 'engine-job.json') as temp:
            temp.write_text(json.dumps(self._engine_job))

    async def engine_job(self):
        if self._engine_job and self._engine_job['running']:
            return {**self._engine_job, **self._progress}
        return self._engine_job

    def _launch_for(self, appid, exe, request, version):
        old = self._installed(appid)
        _, target = self._target(appid, exe)
        require_closed(appid, old['exe'])
        require_closed(appid, exe)
        cache = self._cache()
        if not cache or version != cache['version']:
            raise ValueError('Install the engine or refresh the menu first.')
        mode = dnr.choose(request, target['architecture'], target['hint'])
        return dnr.launch(Path(target['directory']), mode, cache['layers'])

    async def launch_for(self, appid, exe, mode, version):
        async with self._lock:
            return await asyncio.to_thread(self._launch_for, appid, exe, mode, version)

    def _attach(self, appid, exe, request, replace, version, expected=None):
        self._report('Checking game', 1)
        old = self._read_manifest(appid)
        game, target = self._target(appid, exe)
        directory = Path(target['directory'])
        arch = target['architecture']
        mode = dnr.choose(request, arch, target['hint'])
        require_closed(appid, exe)
        if expected is not None and not old:
            raise ValueError('Connection changed. Refresh the menu first.')
        if old:
            require_closed(appid, old['exe'])
        if not old or str(directory) != old['directory']:
            for record in (self._data() / 'installs').glob('*.json'):
                if json.loads(record.read_text())['directory'] == str(directory):
                    raise ValueError('This directory is managed for another game')
            if (directory / 'dlssnr-amd-install.txt').exists():
                raise ValueError('Remove the upstream installation first')
            if not replace and any((directory / f).exists() for f in ('dxgi.dll', INI)):
                raise ValueError('Existing files: enable backup and replace or move them first')
        cache = self._cache()
        if not cache or version != cache['version']:
            raise ValueError('Install the engine or refresh the menu first.')
        info = dict(mode=mode, request=request, engine=version, layers=cache['layers'],
                    launch=dnr.launch(directory, mode, cache['layers']))
        if expected is not None and expected != info['launch']:
            raise ValueError('Launch options changed. Refresh and retry.')
        route = f'{arch}-{mode}'
        template = self._data() / cache['folder'] / route
        files = cache['routes'][route]
        if replace == 'preview':
            return self._deploy(game, target, template, info, replace, old, files)
        with tempfile.TemporaryDirectory(dir=self._data()) as temp:
            work = Path(temp)
            stage = work / 'stage'
            for i, (rel, entry) in enumerate(files.items()):
                self._report('Verifying local files', 5 + int(75 * i / len(files)))
                src = game_path(template, rel)
                dst = game_path(stage, rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with src.open('rb') as stream:
                    verified_copy(stream, dst, entry['size'], entry['sha256'])
                shutil.copymode(src, dst)
            if self._target(appid, exe)[1] != target:
                raise ValueError('Game changed while preparing')
            return self._deploy(game, target, stage, info, replace, old, work)

    async def file_plan(self, appid, exe, mode, version):
        async with self._lock, self._generation_lock:
            return await asyncio.to_thread(self._attach, appid, exe, mode, 'preview', version)

    async def attach_game(self, appid, exe, mode, backup_replace, version, expected=None, operation='', revision=''):
        if operation and not re.fullmatch('[a-f0-9]{64}', str(backup_replace)):
            raise ValueError('Review the file plan first.')
        return await self._write(appid, operation, revision,
                                 lambda: self._attach(appid, exe, mode, backup_replace, version, expected), True)
