"""Regression tests for all audit findings (BUG-01..BUG-17) and Phase 1–4 improvements."""
from __future__ import annotations

import asyncio
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import test_plugin as fixtures
from test_runtime import ASI, RUN, SERVING

main = fixtures.main
D = main.dnr


class AuditFixesTests(unittest.IsolatedAsyncioTestCase):
    plugin: main.Plugin
    home: Path
    game: Path
    ini: Path
    exe: Path
    setUp = fixtures.PluginTests.setUp
    deploy = fixtures.PluginTests.deploy
    fake_archives = fixtures.PluginTests.fake_archives

    def test_bug01_empty_ini_value_bom_and_negative_zero(self):
        # Empty INI value must keep its newline instead of gluing adjacent lines.
        empty_ini = fixtures.TEMPLATE.replace('NRIntensity = 1', 'NRIntensity = ')
        rendered = D.render(empty_ini, D.DEFAULTS, False, keys={'Intensity'})
        self.assertIn('NRIntensity = 1\nNRLocalTone = 1\n', rendered)
        # UTF-8 BOM must not break the first [Network] section.
        bom_ini = '\ufeff' + fixtures.TEMPLATE
        values, _ = D.parse(bom_ini, True)
        self.assertEqual(values['Network.Model'], 'CC_SMALL_FP8')
        updated = D.render(bom_ini, D.profile({}, {'Intensity': '0.5'}), True, keys={'Intensity'})
        self.assertTrue(updated.startswith('\ufeff[Network]'))
        self.assertIn('NRIntensity = 0.5\n', updated)
        # -0.0 must normalize to '0', never '-0'.
        self.assertEqual(D.profile({}, {'Intensity': '-0.0'})['Intensity'], '0')

    async def test_bug01_invalid_neural_uplift_reports_clear_error(self):
        self.deploy()
        self.ini.write_text(self.ini.read_text().replace('NeuralUplift = 1', 'NeuralUplift = maybe'))
        with self.assertRaisesRegex(ValueError, 'Invalid NeuralUplift'):
            await self.plugin.save_settings('42', {'Intensity': '0.5'})

    async def test_bug02_os_link_fallback_for_exfat(self):
        self.deploy()
        with patch('os.link', side_effect=OSError(errno.EPERM, 'hardlinks not supported')):
            result = await self.plugin.save_settings('42', {'Intensity': '0.75'})
        self.assertEqual(result['settings']['Intensity'], '0.75')
        self.assertIn('NRIntensity = 0.75', self.ini.read_text())

    def test_bug03_verify_update_allows_internal_module_refactor(self):
        tmp = Path(tempfile.mkdtemp(dir=self.home))
        artifact = tmp / 'future.zip'
        with zipfile.ZipFile(artifact, 'w') as zf:
            zf.writestr('decky-neural-rendering/plugin.json', json.dumps({'name': 'Decky Neural Rendering'}))
            zf.writestr('decky-neural-rendering/package.json', json.dumps({'version': '2.0.0'}))
            zf.writestr('decky-neural-rendering/main.py', '# refactored')
            zf.writestr('decky-neural-rendering/dist/index.js', '// bundle')
            zf.writestr('decky-neural-rendering/py_modules/new_pkg/core.py', '# new structure')
        main.verify_update(artifact, '2.0.0')

    async def test_bug04_corrupt_json_does_not_break_startup_library_or_attach(self):
        data = self.plugin._data()
        (data / 'engine-job.json').write_text('{corrupt')
        installs = data / 'installs'
        installs.mkdir(parents=True, exist_ok=True)
        (installs / '99999.json').write_text('{broken json')
        (installs / 'random.json').write_text('[]')
        await self.plugin._main()
        self.assertFalse(self.plugin._engine_job['running'])
        games = (await self.plugin.list_games())['games']
        self.assertIn('42', {g['appid'] for g in games})
        _, fixed = self.fake_archives()
        await self.plugin.install_engine(fixed)
        await self.plugin.attach_game('42', str(self.exe), 'Auto', False, fixed)
        self.assertTrue(self.plugin._read_manifest('42') is not None)

    async def test_bug06_preserve_edited_reshade_original_across_mode_switch(self):
        _, fixed = self.fake_archives()
        await self.plugin.install_engine(fixed)
        orig_reshade = self.game / 'ReShade.ini'
        orig_reshade.write_text('original game reshade')
        await self.plugin.attach_game('42', str(self.exe), 'ReShade', True, fixed)
        orig_reshade.write_text('user tweaked reshade')
        await self.plugin.attach_game('42', str(self.exe), 'OptiScaler', True, fixed)
        manifest = self.plugin._installed('42')
        self.assertEqual(manifest['mode'], 'OptiScaler')
        preserved = manifest.get('preserved_originals', [])
        self.assertEqual(len(preserved), 1)
        self.assertEqual(preserved[0]['path'], 'ReShade.ini')
        backup_copy = Path(manifest['backup']) / 'ReShade.ini'
        self.assertEqual(backup_copy.read_text(), 'original game reshade')

    async def test_bug07_isolated_engine_progress_and_cancel(self):
        started = threading.Event()

        def slow_fetch(work, version, package, arch, report):
            started.set()
            cancel = D.current_cancel_event()
            for _ in range(100):
                if cancel and cancel.is_set():
                    raise D.CancelledError('Installation cancelled.')
                threading.Event().wait(0.02)
            raise AssertionError('Expected cancellation')

        self.fake_archives()
        with patch.object(D, 'fetch', side_effect=slow_fetch):
            job = await self.plugin.start_engine('0.1.2-alpha-hotfix')
            self.assertTrue(job['running'])
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            self.plugin._report('Game op', 42)
            self.assertEqual((await self.plugin.engine_job())['stage'], 'Checking DLSSNR-AMD')
            res = await self.plugin.cancel_engine()
            self.assertTrue(res['cancelling'])
            assert self.plugin._engine_task is not None
            await asyncio.wait_for(self.plugin._engine_task, 5)
            final_job = await self.plugin.engine_job()
            self.assertFalse(final_job['running'])
            self.assertIn('cancelled', final_job['message'].lower())

    def test_bug09_large_log_offsets_and_helper_filter(self):
        # Log larger than 1 MiB with header at file start and report at tail.
        base = 2 * 1024 * 1024
        tail = SERVING + RUN
        state = main.dnr_runtime.evidence(
            tail, 'OptiScaler', True, previous_size=base + len(SERVING),
            base_offset=base, initial_matching=True, truncated=True,
        )
        self.assertTrue(state['active'])
        self.assertEqual(state['model'], 'CC_SMALL_FP8_OPTIMIZED')
        # Truncated without matching header reports distinct log-too-large reason.
        miss = main.dnr_runtime.evidence(
            RUN, 'OptiScaler', True, base_offset=base, initial_matching=False, truncated=True,
        )
        self.assertEqual(miss['reason'], 'log-too-large')
        # Helper executables in Binaries/Win64 must be excluded.
        win64 = self.game / 'Project/Binaries/Win64'
        win64.mkdir(parents=True)
        for name in ('UnrealCEFSubProcess.exe', 'EpicWebHelper.exe', 'Game-Win64-Shipping.exe'):
            (win64 / name).write_bytes(self.exe.read_bytes())
        found = [p.name for p in main.dnr_runtime.unreal_targets(self.game)]
        self.assertEqual(found, ['Game-Win64-Shipping.exe'])

    def test_bug10_shortcuts_binary_keyvalues_extended_tags(self):
        file = self.home / '.steam/steam/userdata/7/config/shortcuts.vdf'
        file.parent.mkdir(parents=True, exist_ok=True)
        data = bytearray(b'\x00shortcuts\x00\x000\x00')
        data += b'\x02appid\x00' + (3300000005).to_bytes(4, 'little')
        data += b'\x01AppName\x00Custom\x00'
        data += b'\x01exe\x00"Game.EXE" -dx12\x00'
        data += b'\x01StartDir\x00"~/' + str(self.game.relative_to(self.home)).encode() + b'"\x00'
        # Extended tags: float(3), ptr(5), color(6), uint64(7), int64(10)
        data += b'\x03score\x00' + struct.pack('<f', 1.5)
        data += b'\x05ptr\x00' + struct.pack('<I', 123)
        data += b'\x06color\x00' + struct.pack('<I', 0xFFFFFFFF)
        data += b'\x07lastplay\x00' + struct.pack('<Q', 1700000000)
        data += b'\x0adelta\x00' + struct.pack('<q', -42)
        data += b'\x08\x08\x08'
        file.write_bytes(data)
        games = list(main.dnr_library.shortcut_games(self.home / '.steam/steam', self.home))
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]['name'], 'Custom')
        self.assertEqual(games[0]['shortcut'], str(self.exe))

    async def test_bug14_renodx_disabled_reported_in_status(self):
        self.deploy()
        self.ini.write_text(self.ini.read_text().replace('[RenoDX]\nEnabled = 1', '[RenoDX]\nEnabled = 0'))
        status = await self.plugin.get_status('42')
        self.assertTrue(status['renodxDisabled'])

    def test_bug15_prerelease_version_comparison(self):
        release = {
            'tag_name': 'v0.9.3', 'draft': False, 'prerelease': False,
            'assets': [{'name': 'decky-neural-rendering-v0.9.3.zip', 'size': 1024, 'digest': 'sha256:' + 'a' * 64}],
        }
        with patch.object(main.dnr_updater, 'release_metadata', return_value=release):
            info = main.latest_release('0.9.3-beta.1')
            self.assertEqual(info['version'], '0.9.3')
            up_to_date = main.latest_release('0.9.3')
            self.assertIn('Up to date', up_to_date['message'])

    async def test_bug16_receipts_pruned_and_orphaned_temps_and_old_backups_cleaned(self):
        data = self.plugin._data()
        receipts = data / 'receipts'
        receipts.mkdir(parents=True, exist_ok=True)
        for i in range(130):
            f = receipts / f'op-{i:08d}'
            f.write_text('{}')
            os.utime(f, (1000 + i, 1000 + i))
        orphan_tmp = data / 'tmp_orphaned_crash'
        orphan_tmp.mkdir()
        (orphan_tmp / 'huge.bin').write_bytes(b'x' * 16)
        await self.plugin._main()
        self.assertLessEqual(len(list(receipts.glob('*'))), main.dnr_store.MAX_RECEIPTS)
        self.assertFalse(orphan_tmp.exists())
        # Re-deploy cleans up obsolete backup directory.
        _, fixed = self.fake_archives()
        await self.plugin.install_engine(fixed)
        await self.plugin.attach_game('42', str(self.exe), 'ReShade', False, fixed)
        first_backup = Path(self.plugin._installed('42')['backup'])
        self.assertTrue(first_backup.is_dir())
        await self.plugin.attach_game('42', str(self.exe), 'OptiScaler', False, fixed)
        second_backup = Path(self.plugin._installed('42')['backup'])
        self.assertNotEqual(first_backup, second_backup)
        self.assertFalse(first_backup.exists())

    async def test_phase3_4_dto_attach_persistent_models_presets_and_steam_launch(self):
        _, fixed = self.fake_archives()
        await self.plugin.install_engine(fixed)
        # Base models persisted in data/models for future offline/retry reuse.
        for name in D.BASE:
            self.assertTrue((self.plugin._data() / 'models' / (name + '.bin')).is_file())
        # Engine status exposes catalog sizes and GPU probe.
        es = await self.plugin.engine_status()
        self.assertIn(fixed, es['engineSizes'])
        self.assertIn('status', es['gpu'])
        # Attach via DTO dict.
        preview = await self.plugin.file_plan('42', str(self.exe), 'Auto', fixed)
        status = await self.plugin.get_status('42')
        rec = await self.plugin.attach_game({
            'appid': '42', 'exe': str(self.exe), 'mode': 'Auto',
            'planToken': preview['token'], 'version': fixed,
            'operation': 'dto-attach-01', 'revision': status['revision'],
        })
        self.assertIn('result', rec)
        # Server-side presets CRUD.
        saved = await self.plugin.save_preset('42', 'A', 'Balanced', {'Intensity': '0.8'})
        self.assertEqual(saved['A']['name'], 'Balanced')
        self.assertEqual((await self.plugin.get_presets('42'))['A']['values']['Intensity'], '0.8')
        after_del = await self.plugin.delete_preset('42', 'A')
        self.assertNotIn('A', after_del)
        # Server-side owned Steam launch persistence.
        await self.plugin.set_steam_launch('42', '7', 'WINEDLLOVERRIDES="dxgi=n,b" %command%')
        self.assertEqual((await self.plugin.get_steam_launch('42'))['account'], '7')
        await self.plugin.set_steam_launch('42', '7', None)
        self.assertIsNone(await self.plugin.get_steam_launch('42'))

    def test_aaa_target_ranking_ignores_crash_reporters_and_small_stubs(self):
        """Real-world regression: Cyberpunk (CrashReporter/7za), Spider-Man (crs-handler), RDR2 (PlayRDR2)."""
        from py_modules import dnr_library
        pe64 = bytearray(128)
        pe64[:2] = b'MZ'
        pe64[60] = 80
        pe64[80:86] = b'PE\0\0' + (0x8664).to_bytes(2, 'little')
        # Case 1: Cyberpunk 2077 with CrashReporter/7za.exe and REDEngineErrorReporter.exe
        cp = self.home / 'Cyberpunk 2077'
        (cp / 'bin/x64/CrashReporter').mkdir(parents=True)
        (cp / 'bin/x64/CrashReporter/7za.exe').write_bytes(pe64)
        (cp / 'bin/x64/REDEngineErrorReporter.exe').write_bytes(pe64)
        (cp / 'bin/x64/Cyberpunk2077.exe').write_bytes(pe64)
        (cp / 'REDprelauncher.exe').write_bytes(pe64)
        cp_targets = dnr_library.scan_targets({'appid': '1091500', 'name': 'Cyberpunk 2077', 'install_dir': str(cp)}, self.home, None, None)
        self.assertEqual(Path(cp_targets[0]['exe']).name, 'Cyberpunk2077.exe')
        self.assertEqual(cp_targets[0].get('label'), 'Recommended')
        # Case 2: Spider-Man Remastered with PlayStation crs-handler.exe
        sm = self.home / "Marvel's Spider-Man Remastered"
        sm.mkdir()
        (sm / 'crs-handler.exe').write_bytes(pe64)
        (sm / 'crs-video.exe').write_bytes(pe64)
        (sm / 'Spider-Man.exe').write_bytes(pe64)
        sm_targets = dnr_library.scan_targets({'appid': '1817070', 'name': "Marvel's Spider-Man Remastered", 'install_dir': str(sm)}, self.home, None, None)
        self.assertEqual(Path(sm_targets[0]['exe']).name, 'Spider-Man.exe')
        self.assertEqual(sm_targets[0].get('label'), 'Recommended')

    def test_runtime_disambiguates_crash_reporter_mapping_game_exe(self):
        """Real-world regression: crs-handler.exe mapping Spider-Man.exe without dxgi.dll must not return ambiguous."""
        from py_modules import dnr_runtime
        dxgi = self.game / 'dxgi.dll'
        addon = self.game / 'OptiScaler/plugins/dlssnr-amd.asi'
        addon.parent.mkdir(parents=True, exist_ok=True)
        dxgi.write_bytes(b'proxy')
        addon.write_bytes(b'asi')
        log = self.game / 'dlssnr-amd.log'
        log.write_text(
            '[nr] dlssnr-amd.asi 0.1.2-alpha-hotfix loaded by S:\\Game\\dxgi.dll\n'
            '[nr] CC_SILVER_AARDWOLD serving; 1 runtimes, 0 parked\n'
            '[nr] last 10 s: 120 evaluations ran NR, 0 passed the frame through (running now)\n'
        )
        record = {
            'appid': '1817070',
            'exe': str(self.exe),
            'directory': str(self.game),
            'mode': 'OptiScaler',
            'architecture': 'x86_64',
            'files': [
                {'path': 'dxgi.dll', 'sha256': D.sha256(dxgi)},
                {'path': 'OptiScaler/plugins/dlssnr-amd.asi', 'sha256': D.sha256(addon)},
            ],
        }
        now = __import__('time').time()
        fake_matches = [
            (self.exe.resolve(), now - 30, {'dxgi.dll', 'OptiScaler/plugins/dlssnr-amd.asi'}, '1001'),
            (self.exe.resolve(), now - 29, set(), '1002'),  # crs-handler.exe mapping game binary only
        ]
        mon = dnr_runtime.Monitor()
        with patch.object(dnr_runtime, '_processes_with_pid', return_value=iter(fake_matches)):
            res = mon.inspect(record)
        self.assertTrue(res.get('active'))
        self.assertEqual(res.get('model'), 'CC_SILVER_AARDWOLD')
