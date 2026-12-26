from email.message import Message
import io
import json
from pathlib import Path
import sys
import tempfile
import urllib.error
from types import ModuleType
import unittest
from unittest.mock import patch
import zipfile

sys.modules['decky'] = ModuleType('decky')
import main

ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / 'package.json').read_text())['version']
ZIP = ROOT / f'release/decky-neural-rendering-v{VERSION}.zip'


# Minimal single-layer fixture. tests/live.py exercises the actual engine template.
TEMPLATE = """[Network]
Model = CC_SMALL_FP8
History Precision = 16
Style Grade = 1
Style Grade Acceleration = 1
[CC_SMALL_FP8_OPTIMIZED]
Layers = 0
[CC_SILVER_AARDWOLD_OPTIMIZED]
Layers = 3
[RenoDX]
Enabled = 1
NeuralUplift = 1
NRStyle = 0
NRIntensity = 1
NRLocalTone = 1
NRLocalStructure = 1
NRAutoMask = 0
NRSkinIndependent = 1
NRSkinStructure = -1
NRNoiseEveryFrame = 1
NRPreHistory = 1
NRPostHistory = 1
NRResolutionScale = 1
[Log]
Enabled = 0
"""


class PluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        main.decky.DECKY_USER_HOME = str(self.home)
        main.decky.DECKY_PLUGIN_DIR = str(ROOT)
        main.decky.DECKY_PLUGIN_RUNTIME_DIR = str(self.home / 'data')
        steam = self.home / '.steam/steam/steamapps'
        steam.mkdir(parents=True)
        library = self.home / 'Игры'
        (steam / 'libraryfolders.vdf').write_text(f'"path" "{library}"')
        self.game = library / 'steamapps/common/Test'
        self.game.mkdir(parents=True)
        (library / 'steamapps/appmanifest_42.acf').write_text(
            '"appid" "42"\n"name" "Тест"\n"installdir" "Test"')
        self.plugin = main.Plugin()
        self.ini = self.game / main.INI
        self.exe = self.game / 'Game.EXE'
        self.second = self.game.parent / 'Second'
        self.second.mkdir()
        (library / 'steamapps/appmanifest_43.acf').write_text(
            '"appid" "43" "name" "Second" "installdir" "Second"')
        for path, machine in [(self.exe, 0x8664), (self.second / 'Second.exe', 0x14c)]:
            header = bytearray(128)
            header[:2] = b'MZ'
            header[60] = 80
            header[80:86] = b'PE\0\0' + machine.to_bytes(2, 'little')
            path.write_bytes(header)

    def deploy(self, appid='42', old=None):
        game = self.plugin._game(appid)
        target = self.plugin._targets(game)[0]
        work = Path(tempfile.mkdtemp(dir=self.home))
        stage = work / 'stage'
        (stage / 'dlssnr-amd').mkdir(parents=True)
        (stage / main.INI).write_text(TEMPLATE)
        (stage / 'dxgi.dll').write_bytes(b'engine 2' if old else b'engine 1')
        (stage / 'ReShade.ini').write_text('host')
        if not old:
            (stage / 'legacy').touch()
        info = dict(engine='0.1.2' if old else '0.1.1', layers=not old, mode='ReShade', launch='dxgi')
        return self.plugin._deploy(game, target, stage, info, True, old, work)

    async def test_auto_and_steam_scan(self):
        self.assertEqual({g['appid'] for g in (await self.plugin.list_games())['games']}, {'42', '43'})
        for app in ('42', '43'):
            game = self.plugin._game(app)
            self.assertEqual(self.plugin._targets(game)[0]['automatic'], 'ReShade')
            (Path(game['install_dir']) / 'NVNGX_DLSS.DLL').touch()
        self.assertEqual((await self.plugin.get_status('42'))['targets'][0]['automatic'], 'OptiScaler')
        self.assertEqual((await self.plugin.get_status('43'))['targets'][0]['automatic'], 'ReShade')
        with self.assertRaises(ValueError):
            main.dnr.choose('OptiScaler', 'x86', 'nvngx_dlss.dll')
        self.assertEqual(main.dnr.choose('ReShade', 'x86_64', 'libxess.dll'), 'ReShade')
        with self.assertRaises(ValueError):
            await self.plugin.install('42', str(self.exe), '', False, False)
        with self.assertRaises(ValueError):
            await self.plugin.install('42', '/unlisted.exe', '', False, True)

    def shortcuts(self, account, *entries):
        file = self.home / f'.steam/steam/userdata/{account}/config/shortcuts.vdf'
        file.parent.mkdir(parents=True, exist_ok=True)
        data = bytearray(b'\x00shortcuts\x00')
        for i, (appid, name, exe) in enumerate(entries):
            data += b'\x00' + str(i).encode() + b'\x00\x02appid\x00' + appid.to_bytes(4, 'little')
            for k, v in [('AppName', name), ('exe', f'"{exe}"'), ('StartDir', f'"{self.game}"')]:
                data += b'\x01' + k.encode() + b'\x00' + v.encode() + b'\x00'
            data += b'\x00tags\x00\x010\x00Action\x00\x08\x08'
        file.write_bytes(data + b'\x08\x08')
        return file

    async def test_shortcut_scoping_picker_and_corrupt_library(self):
        direct, wrapper = 'shortcut-7-3300000000', 'shortcut-7-3300000001'
        self.shortcuts(7, (3300000000, 'Игра', self.exe.name), (3300000001, 'Heroic', '/usr/bin/flatpak'))
        self.shortcuts(8, (3300000000, 'Another', str(self.exe)))
        self.shortcuts(9).write_bytes(b'\x00shortcuts\x00\x00broken')
        games = {g['appid']: g for g in (await self.plugin.list_games())['games']}
        self.assertEqual(set(games), {'42', '43', direct, wrapper, 'shortcut-8-3300000000'})
        self.assertEqual(games[direct]['name'], 'Игра')
        self.assertEqual(games[direct]['shortcut'], str(self.exe))
        other = self.game / 'Other.exe'
        other.write_bytes(self.exe.read_bytes())
        self.assertEqual([t['exe'] for t in (await self.plugin.get_status(direct))['targets']], [str(self.exe)])
        self.assertFalse((await self.plugin.get_status(wrapper))['targets'])
        with self.assertRaises(ValueError):
            self.plugin._target(direct, str(other))
        with self.assertRaises(ValueError):
            await self.plugin.pick_exe('42', str(other))
        self.assertEqual((await self.plugin.pick_exe(wrapper, str(other)))['targets'][0]['exe'], str(other))
        link = self.game / 'linked.exe'
        link.symlink_to(other)
        for bad in (link, self.home / 'Missing.exe', self.game, 'relative.exe'):
            with self.assertRaises(ValueError):
                await self.plugin.pick_exe(wrapper, str(bad))
        self.deploy(wrapper)
        self.assertEqual(main.Plugin()._target(wrapper, str(other))[1]['exe'], str(other))
        self.assertFalse((await self.plugin.get_status(direct))['installed'])
        with self.assertRaisesRegex(ValueError, 'managed for another game'):
            await self.plugin.install(direct, str(self.exe), '', False, True)
        await self.plugin.remove(wrapper)
        self.assertTrue(other.is_file())
        for bad in ('shortcut-7-../7', 'shortcut-7-42/3', '../42'):
            with self.assertRaises(ValueError):
                await self.plugin.get_status(bad)

    async def test_runtime_filter_does_not_hide_unrelated_games(self):
        apps = self.game.parents[1]
        for idx, name in enumerate(('Legacy Steam Runtime', 'Steam Linux Runtime 1.0 (scout)',
                'Steam Linux Runtime 3.0 (sniper)', 'Steamworks Common Redistributables',
                'Proton - Experimental', 'Proton 10.0', 'Proton Hotfix', 'Proton EasyAntiCheat Runtime',
                'Proton BattlEye Runtime', 'SteamVR', 'Proton Pulse', 'Experimental Racing'), 100):
            (apps / f'appmanifest_{idx}.acf').write_text(f'"appid" "{idx}" "name" "{name}" "installdir" "Test"')
        (apps / 'appmanifest_228980.acf').write_text('"appid" "228980" "name" "Localized" "installdir" "Test"')
        self.assertEqual({g['name'] for g in (await self.plugin.list_games())['games']},
                         {'Тест', 'Second', 'Proton Pulse', 'Experimental Racing'})

    async def test_shortcut_install_selected_version_and_switch_both_ways(self):
        self.shortcuts(7, (3300000000, 'Игра', str(self.exe)))
        appid = 'shortcut-7-3300000000'
        catalog = self.plugin._catalog()
        quality, fixed = catalog
        proxy = self.game / 'dxgi.dll'
        proxy.write_bytes(b'original')
        # Substitute only large downloads / upstream build. Exercise the RPC,
        # catalog routing, deployment, actual files and manifests on disk.
        def stage(work, root, package, arch, mode, source, report):
            result = work / 'stage'
            (result / 'dlssnr-amd').mkdir(parents=True)
            (result / 'dxgi.dll').write_text(package['x86_64']['sha256'])
            (result / main.INI).write_text(TEMPLATE)
            return result
        with patch.object(main.dnr, 'fetch') as fetch, patch.object(main, 'stage_model') as model, \
             patch.object(main.dnr, 'prepare', side_effect=stage), patch.object(main.dnr, 'newer') as remote:
            with self.assertRaises(ValueError):
                await self.plugin.install(appid, str(self.exe), '', True, True, 'Auto', True, 'unlisted')
            fetch.assert_not_called()
            await self.plugin.install(appid, str(self.exe), '', True, True, 'Auto', True, fixed)
            await self.plugin.save_settings(appid, {'Intensity': '.65'})
            for version in (fixed, quality, fixed):
                if version != self.plugin._installed(appid)['engine']:
                    await self.plugin.update_engine(appid, version)
                self.assertEqual(fetch.call_args.args[1:3], (version, catalog[version]))
                self.assertEqual(proxy.read_text(), catalog[version]['x86_64']['sha256'])
                self.assertEqual(self.plugin._installed(appid)['layers'], catalog[version]['layers'])
                self.assertIn('NRIntensity = 0.65', self.ini.read_text())
            remote.assert_not_called()
            model.assert_called_once()
        await self.plugin.remove(appid)
        self.assertEqual(proxy.read_bytes(), b'original')

    async def test_default_latest_and_update_check(self):
        catalog = self.plugin._catalog()
        quality, fixed = catalog
        self.assertEqual((await self.plugin.list_games())['engines'][0], fixed)
        remote = {'version': '0.1.3', 'package': catalog[fixed]}
        # Stop just before the network transfer; verify the exact package chosen.
        for response, expected in (({}, fixed), (OSError('offline'), fixed), (remote, '0.1.3')):
            with patch.object(main.dnr, 'newer', side_effect=[response]) as check, \
                 patch.object(main.dnr, 'fetch', side_effect=InterruptedError()) as fetch:
                with self.assertRaises(InterruptedError):
                    await self.plugin.install('42', str(self.exe), '', False, True, 'Auto', True)
                check.assert_called_once_with(fixed)
                self.assertEqual(fetch.call_args.args[1:3], (expected, catalog[fixed]))
                self.assertFalse(self.ini.exists())
        self.deploy()
        with patch.object(main.dnr, 'newer', side_effect=[{}, remote]):
            self.assertEqual((await self.plugin.check_engine('42'))['version'], fixed)
            self.assertEqual((await self.plugin.check_engine('42'))['version'], '0.1.3')
        self.assertEqual(self.plugin._installed('42')['engine'], '0.1.1')  # check alone never updates
        self.deploy(old=self.plugin._installed('42'))
        with patch.object(main.dnr, 'newer', side_effect=[{}, OSError('offline')]):
            self.assertIn('No newer', (await self.plugin.check_engine('42'))['message'])
            self.assertIn('failed', (await self.plugin.check_engine('42'))['message'])

    async def test_profiles_reset_reinstall(self):
        self.deploy()
        self.deploy('43')
        for model in main.dnr.MODELS:
            await self.plugin.save_settings('42', {'Model': model})
            self.assertIn('Model = ' + model + '\n', self.ini.read_text())
        changes = dict(ModelQuality=3, Style=2, Intensity=.5, LocalTone=.45, LocalDetail=1.2,
                       DetectSkin=1, MatchLocalDetail=0, SkinDetail=.4, FixedNoisePattern=1,
                       InputHistory=0, History16=0, FrameBlending=.7)
        values = (await self.plugin.save_settings('42', changes))['settings']
        await self.plugin.save_settings('43', {'Intensity': 1.5})
        text = self.ini.read_text()
        for item in ('Layers = 3', 'NRStyle = 2', 'NRIntensity = 0.5', 'NRLocalTone = 0.45',
                     'NRLocalStructure = 1.2', 'NRAutoMask = 1', 'NRSkinIndependent = 1',
                     'NRSkinStructure = 0.4', 'NRNoiseEveryFrame = 0', 'NRPreHistory = 0',
                     'History Precision = 32', 'NRPostHistory = 0.7', '[Log]\nEnabled = 0'):
            self.assertIn(item, text)
        await self.plugin.reset_profile('43')
        self.assertEqual((await main.Plugin().get_status('42'))['settings'], values)
        self.assertEqual((await self.plugin.get_status('43'))['settings'], main.dnr.DEFAULTS)
        await self.plugin.remove('42')
        self.deploy()
        self.assertEqual(self.ini.read_text(), text)
        await self.plugin.reset_profile('42')
        self.assertIn('NRSkinStructure = -1', self.ini.read_text())
        self.assertIn('History Precision = 16', self.ini.read_text())

    async def test_invalid_settings_preserve_bytes(self):
        self.deploy()
        before = self.ini.read_bytes()
        for bad in ({'Style': 3}, {'ModelQuality': 'NaN'}, {'Intensity': -1}, {'LocalTone': 'nan'},
                    {'FrameBlending': 2}, {'Model': 'other'}, {'foo': '1'}, {'SkinDetail': 1.2}):
            with self.assertRaises(ValueError):
                await self.plugin.save_settings('42', bad)
            self.assertEqual(self.ini.read_bytes(), before)
        with self.assertRaises(ValueError):
            main.dnr.render(TEMPLATE + '[Layer1]\n', main.dnr.DEFAULTS, True)

    async def test_upgrade_rollback_and_restore(self):
        proxy = self.game / 'dxgi.dll'
        proxy.write_bytes(b'original')
        self.deploy()
        await self.plugin.save_settings('42', {'Intensity': .8})
        (self.game / 'ReShade.ini').write_text('custom')
        old = self.plugin._installed('42')
        with patch.object(self.plugin, '_save_manifest', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                self.deploy(old=old)
        self.assertTrue((self.game / 'legacy').exists())
        self.assertEqual(proxy.read_bytes(), b'engine 1')
        self.assertEqual(self.plugin._installed('42'), old)
        self.deploy(old=old)
        self.assertFalse((self.game / 'legacy').exists())
        self.assertEqual(proxy.read_bytes(), b'engine 2')
        self.assertIn('NRIntensity = 0.8', self.ini.read_text())
        with self.assertRaises(ValueError):
            await self.plugin.save_settings('42', {'ModelQuality': 3})
        result = await self.plugin.remove('42')
        self.assertEqual(result['restored'], ['dxgi.dll'])
        self.assertEqual(result['preserved'], ['ReShade.ini'])
        self.assertEqual(proxy.read_bytes(), b'original')
        self.assertEqual((self.game / 'ReShade.ini').read_text(), 'custom')

    def test_bad_model_and_archive_paths(self):
        import tarfile
        bad = self.home / main.MODEL_NAME
        bad.write_bytes(b'invalid')
        with self.assertRaises(ValueError):
            main.stage_model(self.game, str(bad), False, None)
        (self.game / 'escape').symlink_to(self.home)
        with self.assertRaises(ValueError):
            main.game_path(self.game, 'escape/file')
        for i, member in enumerate(('../escape', '/absolute', 'link')):
            path = self.home / 'bad.tar.gz'
            with tarfile.open(path, 'w:gz') as archive:
                info = tarfile.TarInfo(member)
                if member == 'link':
                    info.type = tarfile.SYMTYPE
                    info.linkname = '..'
                archive.addfile(info)
            with self.assertRaises(ValueError):
                main.dnr.unpack(path, self.home / str(i))

    def test_release(self):
        main.verify_update(ZIP, VERSION)
        with zipfile.ZipFile(ZIP) as archive:
            self.assertFalse(any(name.endswith(('.dll', '.bin', '.asi')) for name in archive.namelist()))
            for path in ('dist/index.js', 'engines.json', 'main.py', 'py_modules/dnr.py', 'py_modules/dnr_library.py', 'LICENSE'):
                self.assertEqual(archive.read('decky-neural-rendering/' + path), (ROOT / path).read_bytes())
            self.assertIn(b'bit-bot-bit', archive.read('decky-neural-rendering/LICENSE'))

    async def test_update_without_api_quota(self):
        metadata = ZIP.with_name('update.json').read_bytes()
        urls = []
        def limited(request, timeout, context):
            url = request.full_url
            urls.append(url)
            if url == f'https://api.github.com/repos/{main.REPOSITORY}/releases/latest':
                raise urllib.error.HTTPError(url, 403, 'rate limit', Message(), None)
            if url == f'https://github.com/{main.REPOSITORY}/releases/latest/download/update.json':
                return io.BytesIO(metadata)
            self.assertEqual(url, f'https://github.com/{main.REPOSITORY}/releases/download/v{VERSION}/{ZIP.name}')
            return ZIP.open('rb')
        with patch('urllib.request.urlopen', side_effect=limited), patch.object(self.plugin, '_version', return_value='0.3.0'):
            self.assertEqual((await self.plugin.check_update())['version'], VERSION)
            self.assertEqual(len(urls), 2)
            update = await self.plugin.prepare_update(VERSION)
            self.assertEqual(Path(update['artifact'][7:]).read_bytes(), ZIP.read_bytes())
            self.assertEqual(update['hash'], main.sha256(ZIP))
            self.assertNotIn('version', main.latest_release(VERSION))
            # Refuse bad fallback metadata before downloading anything.
            release = json.loads(metadata)
            release['assets'][0]['digest'] = ''
            metadata = json.dumps(release).encode()
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                await self.plugin.check_update()

    async def test_update_staging_and_downgrade_guard(self):
        digest = main.sha256(ZIP)
        release = {'tag_name': f'v{VERSION}', 'draft': False, 'prerelease': False, 'assets': [
            {'name': ZIP.name, 'digest': f'sha256:{digest}', 'size': ZIP.stat().st_size}]}
        def fetch(request, timeout, context):
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, main.ssl.CERT_REQUIRED)
            url = request.full_url
            if url == f'https://api.github.com/repos/{main.REPOSITORY}/releases/latest':
                return io.BytesIO(json.dumps(release).encode())
            self.assertEqual(url, f'https://github.com/{main.REPOSITORY}/releases/download/v{VERSION}/{ZIP.name}')
            return ZIP.open('rb')
        with patch('urllib.request.urlopen', side_effect=fetch):
            self.assertNotIn('version', main.latest_release('99.0.0'))
            self.assertNotIn('version', await self.plugin.check_update())
            with patch.object(self.plugin, '_version', return_value='0.1.0'):
                self.assertEqual((await self.plugin.check_update())['version'], VERSION)
                with self.assertRaises(ValueError):
                    await self.plugin.prepare_update('9.9.9')
                update = await self.plugin.prepare_update(VERSION)
                staged = Path(update['artifact'].removeprefix('file://'))
                self.assertEqual(main.sha256(staged), digest)
                await self.plugin._main()
                self.assertFalse(staged.exists())
                release['assets'][0]['digest'] = 'sha256:' + '0' * 64
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    await self.plugin.prepare_update(VERSION)
                self.assertFalse(staged.exists())
