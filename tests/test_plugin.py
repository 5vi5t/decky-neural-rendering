from email.message import Message
import asyncio
import hashlib
import os
import ssl
import subprocess
import io
import json
from pathlib import Path
import sys
import tempfile
import urllib.error
from types import ModuleType, SimpleNamespace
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
            await self.plugin.attach_game('42', str(self.exe), 'Auto', False, '0.1.2')
        with self.assertRaises(ValueError):
            await self.plugin.attach_game('42', '/unlisted.exe', 'Auto', False, '0.1.2')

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
            await self.plugin.attach_game(direct, str(self.exe), 'Auto', False, '0.1.2')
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

    def fake_archives(self):
        # Only replace the large archive downloads / upstream scripts. Build
        # real cache trees, checksum them and exercise the full RPC and copies.
        def stage(work, root, package, arch, mode, source, report):
            result = work / 'stage'
            data = result / 'dlssnr-amd'
            data.mkdir(parents=True)
            for k in main.dnr.BASE:
                (data / (k + '.bin')).write_bytes(k.encode())
            (result / 'dxgi.dll').write_text(arch + mode + package['x86_64']['sha256'])
            (result / main.INI).write_text(TEMPLATE)
            (result / (mode + '.ini')).write_text(mode)
            return result
        base = {k: hashlib.sha256(k.encode()).hexdigest() for k in main.dnr.BASE}
        self.enterContext(patch.object(main.dnr, 'BASE', base))
        self.fetch = self.enterContext(patch.object(main.dnr, 'fetch'))
        self.model = self.enterContext(patch.object(main, 'stage_model'))
        self.prepare = self.enterContext(patch.object(main.dnr, 'prepare', side_effect=stage))
        self.remote = self.enterContext(patch.object(main.dnr, 'newer', return_value={}))
        return self.plugin._catalog()

    def unreal_game(self):
        folder = self.game / 'Project/Binaries/Win64'
        folder.mkdir(parents=True)
        shipping = folder / 'Project-Win64-Shipping.EXE'
        for path in (shipping, folder / 'CrashReportClient.exe', self.game / 'Launcher.exe',
                     self.game / 'A-Shipping.exe'):
            path.write_bytes(self.exe.read_bytes())
        return shipping

    async def test_direct_unreal_shipping_shortcut_is_not_a_launcher(self):
        shipping = self.unreal_game()
        self.shortcuts(7, (3300000000, 'Project', str(shipping)))
        targets = (await self.plugin.get_status('shortcut-7-3300000000'))['targets']
        self.assertEqual([(t['exe'], t.get('label')) for t in targets], [(str(shipping), 'Recommended')])

    async def test_recommendations_and_managed_shortcut_picker(self):
        shipping = self.unreal_game()
        targets = (await self.plugin.get_status('42'))['targets']
        self.assertEqual(targets[0]['exe'], str(shipping))
        self.assertEqual(targets[0]['label'], 'Recommended')
        self.assertEqual({Path(t['exe']).name for t in targets[1:] if t['label'] == 'Launcher'},
                         {'Game.EXE', 'Launcher.exe', 'A-Shipping.exe'})
        self.assertNotIn('CrashReportClient', str(targets))
        sid = 'shortcut-7-3300000000'
        self.shortcuts(7, (3300000000, 'Game', self.exe.name))
        self.assertEqual((await self.plugin.get_status(sid))['targets'][0]['exe'], str(shipping))
        _, fixed = self.fake_archives()
        await self.plugin.install_engine(fixed)
        await self.plugin.attach_game(sid, str(self.exe), 'Auto', False, fixed)
        self.assertEqual((await main.Plugin().get_status(sid))['manifest']['exe'], str(self.exe))
        with self.assertRaises(ValueError):
            await self.plugin.pick_exe(sid, str(self.game / 'missing.exe'))
        other = str(self.second / 'Second.exe')
        await self.plugin.pick_exe(sid, other)
        await self.plugin.attach_game(sid, other, 'Auto', False, fixed)
        self.assertEqual(main.Plugin()._installed(sid)['exe'], other)
        self.assertFalse(self.ini.exists())

    async def test_reconnect_offline_move_switch_and_undo(self):
        shipping = self.unreal_game()
        quality, _ = self.fake_archives()
        p = self.plugin
        await p.install_engine(quality)
        old, new = self.game / 'dxgi.dll', shipping.parent / 'dxgi.dll'
        old.write_bytes(b'old original')
        new.write_bytes(b'new original')
        with patch.object(main.dnr, 'https_open', side_effect=AssertionError('network')):
            await p.attach_game('42', str(self.exe), 'ReShade', True, quality)
            await p.save_settings('42', {'Intensity': '.65', 'NeuralUplift': '0', 'Style': '2'})
            before = p._installed('42')
            launch = await p.launch_for('42', str(shipping), 'ReShade', quality)
            self.assertNotEqual(before['launch'], launch)
            self.assertIn(str(shipping.parent), launch)
            def snapshot():
                return {f: f.read_bytes() for f in self.game.rglob('*') if f.is_file()}
            previous = snapshot()
            args = ('42', str(shipping), 'ReShade', True, quality, launch)
            with self.assertRaisesRegex(ValueError, 'backup and replace'):
                await p.attach_game(*args[:3], False, quality)
            with self.assertRaisesRegex(ValueError, 'Launch options changed'):
                await p.attach_game(*args[:-1], before['launch'])
            with patch.object(p, '_save_manifest', side_effect=OSError('full')):
                with self.assertRaisesRegex(OSError, 'full'):
                    await p.attach_game(*args)
            self.assertEqual(snapshot(), previous)
            self.assertEqual(p._installed('42'), before)
            real = main.copy_to
            def fail(src, dest):
                if dest == new:
                    raise OSError('copy failure')
                real(src, dest)
            with patch.object(main, 'copy_to', side_effect=fail):
                with self.assertRaisesRegex(OSError, 'copy failure'):
                    await p.attach_game(*args)
            self.assertEqual(snapshot(), previous)
            await p.attach_game(*args)
            self.assertEqual(old.read_bytes(), b'old original')
            self.assertFalse(self.ini.exists())
            self.assertEqual(p._installed('42')['launch'], launch)
            await p.attach_game('42', str(shipping), 'OptiScaler', False, quality)
            self.assertNotIn('VK_ADD_LAYER_PATH', p._installed('42')['launch'])
            self.assertFalse((shipping.parent / 'ReShade.ini').exists())
            self.assertTrue((shipping.parent / 'OptiScaler.ini').is_file())
            await p.attach_game('42', str(shipping), 'Auto', False, quality)
            self.assertEqual(p._installed('42')['request'], 'Auto')
            self.assertEqual(p._installed('42')['mode'], 'ReShade')
            self.assertFalse((shipping.parent / 'OptiScaler.ini').exists())
            ini = (shipping.parent / main.INI).read_text()
            for setting in ('NRIntensity = 0.65', 'NeuralUplift = 0', 'NRStyle = 2'):
                self.assertIn(setting, ini)
            await p.remove('42')
            self.assertEqual(new.read_bytes(), b'new original')
            self.model.assert_called_once()
            self.assertEqual(self.fetch.call_count, 2)

    async def test_global_once_restart_and_offline_two_games(self):
        catalog = self.fake_archives()
        _, fixed = catalog
        with patch.object(self.plugin, '_games', side_effect=AssertionError('library access')):
            self.assertFalse((await self.plugin.engine_status())['current'])
            self.assertEqual((await self.plugin.check_engine())['version'], fixed)
            self.fetch.assert_not_called()
            await asyncio.gather(self.plugin.install_engine(), self.plugin.install_engine())
            self.assertIn('Up to date', (await self.plugin.check_engine())['message'])
        self.assertEqual([c.args[3] for c in self.fetch.call_args_list], ['x86_64', 'x86'])
        self.model.assert_called_once()
        self.assertEqual(self.prepare.call_count, 3)
        self.assertFalse(self.ini.exists())
        p = main.Plugin()
        self.assertEqual((await p.engine_status())['current'], fixed)
        (self.game / 'nvngx_dlss.dll').touch()
        self.remote.reset_mock()
        with patch('urllib.request.urlopen', side_effect=AssertionError('must be offline')):
            await p.attach_game('42', str(self.exe), 'Auto', False, fixed)
            await p.save_settings('42', {'Intensity': '.5'})
            await p.attach_game('43', str(self.second / 'Second.exe'), 'Auto', False, fixed)
        self.remote.assert_not_called()
        self.assertEqual(self.prepare.call_count, 3)
        self.assertEqual(self.fetch.call_count, 2)
        self.assertTrue((self.game / 'dxgi.dll').read_text().startswith('x86_64OptiScaler'))
        self.assertTrue((self.second / 'dxgi.dll').read_text().startswith('x86ReShade'))
        self.assertIn('NRIntensity = 1', (self.second / main.INI).read_text())
        await p.remove('42')
        self.assertEqual((await p.engine_status())['current'], fixed)

    async def test_shortcut_install_selected_version_and_switch_both_ways(self):
        self.shortcuts(7, (3300000000, 'Игра', str(self.exe)))
        appid = 'shortcut-7-3300000000'
        catalog = self.fake_archives()
        quality, fixed = catalog
        proxy = self.game / 'dxgi.dll'
        proxy.write_bytes(b'original')
        with self.assertRaises(ValueError):
            await self.plugin.install_engine('unlisted')
        self.fetch.assert_not_called()
        for version in (fixed, quality, fixed):
            before = proxy.read_bytes()
            await self.plugin.install_engine(version)
            self.assertEqual(proxy.read_bytes(), before)
            await self.plugin.attach_game(appid, str(self.exe), 'ReShade', True, version)
            self.assertEqual(self.fetch.call_args.args[1:3], (version, catalog[version]))
            self.assertTrue(proxy.read_text().endswith(catalog[version]['x86_64']['sha256']))
            self.assertEqual(self.plugin._installed(appid)['layers'], catalog[version]['layers'])
            if before == b'original':
                await self.plugin.save_settings(appid, {'Intensity': '.65'})
            self.assertIn('NRIntensity = 0.65', self.ini.read_text())
        self.remote.assert_not_called()
        self.model.assert_called_once()
        await self.plugin.remove(appid)
        self.assertEqual(proxy.read_bytes(), b'original')

    async def test_default_latest_and_update_check(self):
        catalog = self.fake_archives()
        quality, fixed = catalog
        self.assertEqual((await self.plugin.engine_status())['engines'][0], fixed)
        remote = {'version': '0.1.3', 'package': catalog[fixed]}
        await self.plugin.install_engine(quality)
        self.remote.side_effect = [{}, remote, OSError('offline'), {}, remote, OSError('offline')]
        self.assertEqual((await self.plugin.check_engine())['version'], fixed)
        self.assertEqual((await self.plugin.check_engine())['version'], '0.1.3')
        self.assertIn('failed', (await self.plugin.check_engine())['message'])
        self.assertEqual((await self.plugin.engine_status())['current'], quality)
        with self.assertRaisesRegex(ValueError, 'changed'):
            await self.plugin.install_engine(expected='0.1.3')
        await self.plugin.install_engine(expected='0.1.3')
        self.assertEqual(self.fetch.call_args.args[1:3], ('0.1.3', catalog[fixed]))
        self.assertEqual((await self.plugin.install_engine())['current'], '0.1.3')
        self.assertFalse(self.ini.exists())

    async def test_failed_upgrade_corruption_and_repair(self):
        quality, fixed = self.fake_archives()
        await self.plugin.install_engine(quality)
        with patch.object(main.dnr, 'prepare', side_effect=OSError('full')):
            with self.assertRaisesRegex(OSError, 'full'):
                await self.plugin.install_engine(fixed)
        self.assertEqual((await self.plugin.engine_status())['current'], quality)
        cache = self.plugin._data() / self.plugin._cache()['folder']
        dll = cache / 'x86_64-ReShade/dxgi.dll'
        dll.write_bytes(b'x' * dll.stat().st_size)
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            await self.plugin.attach_game('42', str(self.exe), 'ReShade', False, quality)
        self.assertFalse(self.ini.exists())
        await self.plugin.install_engine(quality)
        self.assertFalse(cache.exists())
        await self.plugin.attach_game('42', str(self.exe), 'ReShade', False, quality)
        self.assertTrue(self.ini.is_file())

    async def test_game_starts_during_staging(self):
        _, fixed = self.fake_archives()
        await self.plugin.install_engine()
        with patch.object(main, 'require_closed', side_effect=[None, ValueError('Close the game')]) as guard:
            with self.assertRaisesRegex(ValueError, 'Close the game'):
                await self.plugin.attach_game('42', str(self.exe), 'Auto', False, fixed)
        self.assertEqual(guard.call_count, 2)
        self.assertFalse((self.game / 'dxgi.dll').exists())
        self.assertIsNone(self.plugin._read_manifest('42'))

    async def test_catalog_fallback_and_atomic_activation(self):
        quality, fixed = self.fake_archives()
        self.remote.side_effect = OSError('offline')
        result = await self.plugin.install_engine()
        self.assertIn('bundled catalog', result['message'])
        self.assertEqual(result['current'], fixed)
        data = self.plugin._data()
        original = (data / 'engine.json').read_bytes()
        with patch.object(main, 'atomic_file', side_effect=OSError('full')):
            with self.assertRaisesRegex(OSError, 'full'):
                await self.plugin.install_engine(quality)
        self.assertEqual(original, (data / 'engine.json').read_bytes())
        self.assertEqual(len(list(data.glob('engine-*'))), 1)
        await main.Plugin().attach_game('42', str(self.exe), 'Auto', False, fixed)
        self.assertEqual(self.plugin._installed('42')['engine'], fixed)

    @unittest.skipUnless(sys.platform == 'linux', 'Proton uses Linux procfs')
    async def test_running_game_must_close_first(self):
        _, fixed = self.fake_archives()
        await self.plugin.install_engine()
        with subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE,
                              env={**os.environ, 'SteamAppId': '42'}) as child:
            try:
                with self.assertRaisesRegex(ValueError, 'Close the game'):
                    await self.plugin.attach_game('42', str(self.exe), 'Auto', False, fixed)
                self.assertFalse(self.ini.exists())
                self.assertIsNone(self.plugin._read_manifest('42'))
            finally:
                child.communicate(b'\n', timeout=10)
        await self.plugin.attach_game('42', str(self.exe), 'Auto', False, fixed)
        self.assertTrue(self.ini.exists())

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

    async def test_running_switch_ack_and_external_ini(self):
        self.deploy()
        self.deploy('43')
        log = self.game / 'dlssnr-amd.log'
        event = '[nr] RenoDX-style option: NR off ([RenoDX] NeuralUplift)\r\n'
        log.write_text(event)
        self.ini.write_text(self.ini.read_text() + '[Inspect]\nApplyModel = false\n')
        await self.plugin.save_settings('42', {'NeuralUplift': '0'})
        self.assertIn('[RenoDX]\nEnabled = 1\nNeuralUplift = 0', self.ini.read_text())
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'unconfirmed')
        self.assertIsNone(await self.plugin.live_status('43'))
        await self.plugin.save_settings('42', {'Intensity': '.8'})
        with log.open('a') as f:
            f.write(event)
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'confirmed')
        with log.open('a') as f:
            f.write('[nr] RenoDX-style option: NR on (NRToggleKey)\n')
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'override')
        await self.plugin.save_settings('42', {'NeuralUplift': '1'})
        self.assertIn('[Inspect]\nApplyModel = true', self.ini.read_text())
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'unconfirmed')
        log.unlink()
        log.symlink_to(self.ini)
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'no-log')
        self.ini.write_text(self.ini.read_text().replace('NeuralUplift = 1', 'NeuralUplift = off ; external'))
        self.assertEqual((await self.plugin.get_status('42'))['settings']['NeuralUplift'], '0')
        await self.plugin.save_settings('42', {'Intensity': 1.1})
        self.assertIn('NeuralUplift = off ; external', self.ini.read_text())
        self.assertEqual((await self.plugin.live_status('42'))['state'], 'unchanged')
        self.assertIn('NeuralUplift = 1', (self.second / main.INI).read_text())

    async def test_equal_filetime_and_readback_failure(self):
        self.deploy()
        original_write = Path.write_text
        stamp = self.ini.stat().st_mtime_ns
        def coarse_write(path, *args, **kwargs):
            count = original_write(path, *args, **kwargs)
            if path.parent == self.game:
                os.utime(path, ns=(stamp, stamp))
            return count
        with patch.object(Path, 'write_text', coarse_write):
            await self.plugin.save_settings('42', {'NeuralUplift': '0'})
        self.assertNotEqual(self.ini.stat().st_mtime_ns // 100, stamp // 100)
        before = self.ini.read_bytes()
        with patch.object(main.dnr, 'neural_switch', side_effect=['0', '0']):
            with self.assertRaisesRegex(ValueError, 'readback'):
                await self.plugin.save_settings('42', {'NeuralUplift': '1'})
        self.assertEqual(self.ini.read_bytes(), before)
        self.assertEqual(self.plugin._profile('42')['NeuralUplift'], '0')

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

    async def test_engine_https_and_recovery(self):
        # Even when embedded Python has no CA paths, both hosts must use
        # Loader's CA file and verify the peer, including fallback requests.
        certifi = SimpleNamespace(where=lambda: '/loader/cacert.pem')
        loaded, urls = [], []
        fixed = '0.1.2-alpha-hotfix'
        def fetch(request, timeout, context):
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertEqual(loaded[-1], (context, certifi.where()))
            self.assertTrue(request.get_header('User-agent'))
            urls.append(request.full_url)
            if request.full_url == main.dnr.CATALOG:
                raise OSError('raw unavailable')
            if request.full_url == main.dnr.CATALOG_API:
                self.assertEqual(request.get_header('Accept'), 'application/vnd.github.raw+json')
                return io.BytesIO((ROOT / 'engines.json').read_bytes())
            raise urllib.error.URLError(ssl.SSLCertVerificationError('test issuer'))
        def context():
            return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        def load(ctx, cafile):
            loaded.append((ctx, cafile))
        with (patch.dict(sys.modules, certifi=certifi), patch('ssl.create_default_context', context),
              patch.object(ssl.SSLContext, 'load_verify_locations', load),
              patch('urllib.request.urlopen', side_effect=fetch)):
            result = await self.plugin.check_engine()
            self.assertEqual(result['version'], fixed)
            self.assertNotIn('failed', result['message'])
            self.assertEqual(urls, [main.dnr.CATALOG, main.dnr.CATALOG_API])
            for version in ('latest', fixed):
                urls.clear()
                first = await self.plugin.start_engine(version)
                self.assertTrue(first['running'])
                self.assertEqual(await self.plugin.start_engine(version), first)
                assert self.plugin._engine_task is not None
                await asyncio.wait_for(self.plugin._engine_task, 5)
                failure = await self.plugin.engine_job()
                self.assertFalse(failure['running'])
                self.assertEqual(first['id'], failure['id'])
                self.assertRegex(failure['message'], 'Install failed.*GitLab.*TLS.*test issuer')
                self.assertEqual((await self.plugin.engine_status())['job'], failure)
                self.assertEqual(len(urls), 3 if version == 'latest' else 1)
                self.assertTrue(urls[-1].startswith(main.dnr.PROJECT + '/' + fixed + '/'))
        self.fake_archives()
        retry = await self.plugin.start_engine(fixed)
        self.assertNotEqual(retry['id'], failure['id'])
        assert self.plugin._engine_task is not None
        await asyncio.wait_for(self.plugin._engine_task, 5)
        status = await self.plugin.engine_status()
        self.assertFalse(status['job']['running'])
        self.assertEqual(status['job']['current'], fixed)
        self.assertEqual(status['current'], fixed)

    async def test_invalid_remote_catalog_cannot_replace_bundled(self):
        responses = [io.BytesIO(b'{"9.9.9": {}}'), io.BytesIO(b'<html>')]
        with patch('urllib.request.urlopen', side_effect=responses):
            result = await self.plugin.check_engine()
        self.assertIn('Invalid engine options', result['message'])
        self.assertIn('bundled catalog', result['message'])
        self.assertEqual(result['version'], '0.1.2-alpha-hotfix')

    def _ensure_zip(self):
        if ZIP.is_file() and ZIP.with_name('update.json').is_file():
            return ZIP, ZIP.with_name('update.json')
        # Allow standalone unittest execution without a prior `pnpm package` run.
        tmp = Path(tempfile.mkdtemp(dir=self.home))
        artifact = tmp / ZIP.name
        with zipfile.ZipFile(artifact, 'w') as archive:
            archive.writestr('decky-neural-rendering/plugin.json', (ROOT / 'plugin.json').read_bytes())
            archive.writestr('decky-neural-rendering/package.json', (ROOT / 'package.json').read_bytes())
            archive.writestr('decky-neural-rendering/main.py', (ROOT / 'main.py').read_bytes())
            archive.writestr('decky-neural-rendering/dist/index.js', b'export default function(){};')
        meta = tmp / 'update.json'
        meta.write_text(json.dumps({
            'tag_name': f'v{VERSION}', 'draft': False, 'prerelease': False,
            'assets': [{'name': artifact.name, 'size': artifact.stat().st_size,
                        'digest': 'sha256:' + main.sha256(artifact)}],
        }))
        return artifact, meta

    @unittest.skipUnless(ZIP.is_file(), 'requires packaged release ZIP (run pnpm build && pnpm package)')
    def test_release(self):
        main.verify_update(ZIP, VERSION)
        with zipfile.ZipFile(ZIP) as archive:
            self.assertFalse(any(name.endswith(('.dll', '.bin', '.asi')) for name in archive.namelist()))
            for path in ('dist/index.js', 'engines.json', 'main.py', 'py_modules/dnr.py', 'py_modules/dnr_library.py', 'py_modules/dnr_runtime.py', 'LICENSE'):
                self.assertEqual(archive.read('decky-neural-rendering/' + path), (ROOT / path).read_bytes())
            self.assertIn(b'bit-bot-bit', archive.read('decky-neural-rendering/LICENSE'))
            for name in ('plugin.json', 'package.json', 'README.md', 'dist/index.js'):
                content = archive.read('decky-neural-rendering/' + name)
                for text in (b'AMD RDNA 4 only (Radeon RX 9000)', b'Steam Machine (RDNA 3)', b'Steam Deck (RDNA 2)'):
                    self.assertIn(text, content, name)

    async def test_update_without_api_quota(self):
        artifact, meta_path = self._ensure_zip()
        metadata = meta_path.read_bytes()
        urls = []
        def limited(request, timeout, context):
            url = request.full_url
            urls.append(url)
            if url == f'https://api.github.com/repos/{main.REPOSITORY}/releases/latest':
                raise urllib.error.HTTPError(url, 403, 'rate limit', Message(), None)
            if url == f'https://github.com/{main.REPOSITORY}/releases/latest/download/update.json':
                return io.BytesIO(metadata)
            self.assertEqual(url, f'https://github.com/{main.REPOSITORY}/releases/download/v{VERSION}/{artifact.name}')
            return artifact.open('rb')
        with patch('urllib.request.urlopen', side_effect=limited), patch.object(self.plugin, '_version', return_value='0.3.0'):
            self.assertEqual((await self.plugin.check_update())['version'], VERSION)
            self.assertEqual(len(urls), 2)
            update = await self.plugin.prepare_update(VERSION)
            self.assertEqual(Path(update['artifact'][7:]).read_bytes(), artifact.read_bytes())
            self.assertEqual(update['hash'], main.sha256(artifact))
            self.assertNotIn('version', main.latest_release(VERSION))
            # Refuse bad fallback metadata before downloading anything.
            release = json.loads(metadata)
            release['assets'][0]['digest'] = ''
            metadata = json.dumps(release).encode()
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                await self.plugin.check_update()

    async def test_update_staging_and_downgrade_guard(self):
        artifact, _ = self._ensure_zip()
        digest = main.sha256(artifact)
        release = {'tag_name': f'v{VERSION}', 'draft': False, 'prerelease': False, 'assets': [
            {'name': artifact.name, 'digest': f'sha256:{digest}', 'size': artifact.stat().st_size}]}
        def fetch(request, timeout, context):
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            url = request.full_url
            if url == f'https://api.github.com/repos/{main.REPOSITORY}/releases/latest':
                return io.BytesIO(json.dumps(release).encode())
            self.assertEqual(url, f'https://github.com/{main.REPOSITORY}/releases/download/v{VERSION}/{artifact.name}')
            return artifact.open('rb')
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
