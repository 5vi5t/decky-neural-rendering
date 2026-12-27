"""Safety expectations from the 0.8.2 audit, not snapshots of the bugs."""

import asyncio
import io
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

import test_plugin as fixtures
from test_runtime import ASI, RUN, OFF

main = fixtures.main
D = main.dnr


class PowerCut(BaseException):
    """Bypass ordinary exception handling to exercise fresh-loader recovery."""


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    plugin: main.Plugin
    game: Path
    ini: Path
    setUp = fixtures.PluginTests.setUp
    deploy = fixtures.PluginTests.deploy
    fake_archives = fixtures.PluginTests.fake_archives

    def snapshot(self):
        return {p.relative_to(self.game): p.read_bytes() for p in self.game.rglob('*') if p.is_file()}

    def connected(self):
        (self.game / 'dxgi.dll').write_bytes(b'original')
        self.deploy()
        return self.plugin._installed('42')

    async def test_missing_and_corrupt_backup_stop_before_mutation(self):
        old = self.connected()
        backup = Path(old['backup']) / 'dxgi.dll'
        self.assertEqual(old['format'], 2)
        before = self.snapshot()
        for content in (None, b'tampered'):
            if content:
                backup.write_bytes(content)
            else:
                backup.unlink()
            with self.assertRaisesRegex(ValueError, 'dxgi.dll'):
                await self.plugin.remove('42')
            with self.assertRaisesRegex(ValueError, 'dxgi.dll'):
                self.deploy(old=old)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.plugin._installed('42'), old)
        backup.write_bytes(b'original')
        await self.plugin.remove('42')
        self.assertEqual((self.game / 'dxgi.dll').read_bytes(), b'original')

    async def test_symlink_preflight_and_mid_remove_error(self):
        old = self.connected()
        victim = self.game / old['files'][-1]['path']
        content = victim.read_bytes()
        victim.unlink()
        victim.symlink_to(self.exe)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'regular game path'):
            await self.plugin.remove('42')
        self.assertEqual(self.snapshot(), before)
        victim.unlink()
        victim.write_bytes(content)
        before = self.snapshot()
        with patch.object(main, 'copy_to', side_effect=OSError('full')):
            with self.assertRaisesRegex(OSError, 'full'):
                await self.plugin.remove('42')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.plugin._installed('42'), old)

    async def test_restart_after_rename_after_replace_and_after_commit(self):
        old = self.connected()
        before = self.snapshot()
        for after in (False, True):
            copy = main.copy_to

            def crash(src, dst):
                if after:
                    copy(src, dst)
                raise PowerCut()

            with patch.object(main, 'copy_to', crash), self.assertRaises(PowerCut):
                self.plugin._remove_files(old)
            self.assertTrue((self.plugin._data() / 'transaction.json').exists())
            await main.Plugin()._main()
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.plugin._installed('42'), old)
        with patch.object(main.filesys, 'recover', side_effect=PowerCut), self.assertRaises(PowerCut):
            self.plugin._remove_files(old)
        await main.Plugin()._main()
        self.assertIsNone(self.plugin._read_manifest('42'))
        self.assertEqual(
            self.snapshot(), {Path('dxgi.dll'): b'original', Path(self.exe.name): self.exe.read_bytes()}
        )

    async def test_restart_profile_and_reconnect(self):
        record = self.connected()
        before = self.snapshot()
        for change in (lambda: self.plugin._save('42', {'Intensity': '.5'}), lambda: self.deploy(old=record)):
            with (
                patch.object(self.plugin, '_save_manifest', side_effect=PowerCut),
                self.assertRaises(PowerCut),
            ):
                change()
            await main.Plugin()._main()
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.plugin._installed('42'), record)
            self.assertFalse(self.plugin._profile_path('42').exists())

    async def test_legacy_requires_review_bound_to_actual_bytes(self):
        old = self.connected()
        old['format'] = 1
        for item in old['files']:
            del item['original']
        self.plugin._save_manifest(old)
        review = (await self.plugin.get_status('42'))['legacy']
        self.assertEqual(review['states']['dxgi.dll']['state'], 'saved')
        with self.assertRaisesRegex(ValueError, 'legacy'):
            await self.plugin.remove('42')
        backup = Path(old['backup']) / 'dxgi.dll'
        backup.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.plugin._accept_legacy('42', review['token'])
        backup.write_bytes(b'original')
        self.plugin._accept_legacy('42', review['token'])
        self.assertEqual((await self.plugin.remove('42'))['restored'], ['dxgi.dll'])

    async def migrate_v1(self, change_before_review=False):
        old = self.connected()
        old['format'] = 1
        del old['snapshot'], old['inode']
        for item in old['files']:
            del item['original']
        self.plugin._save_manifest(old)
        status = await self.plugin.get_status('42')
        if change_before_review:
            self.change_local_tone()
        receipt = await self.plugin.accept_legacy(
            '42', status['legacy']['token'], 'migration-verify', status['revision']
        )
        self.assertIn('result', receipt)
        self.assertEqual(self.plugin._installed('42')['format'], 2)

    def change_local_tone(self):
        before = self.ini.read_bytes()
        after = before.replace(b'NRLocalTone = 1', b'NRLocalTone = 0.4')
        self.assertNotEqual(before, after)
        self.ini.write_bytes(after)
        return after

    async def test_clean_legacy_ini_becomes_merge_baseline(self):
        await self.migrate_v1()
        edited = self.change_local_tone()
        status = await self.plugin.get_status('42')
        diff = {'RenoDX.NRLocalTone': ['1', '0.4']}
        self.assertEqual(status['external']['changes'], diff)
        receipt = await self.plugin.save_settings('42', {'Intensity': 0.75}, 'migration-edit', status['revision'])
        self.assertEqual(receipt['result']['external']['changes'], diff)
        self.assertEqual(self.ini.read_bytes(), edited.replace(b'NRIntensity = 1', b'NRIntensity = 0.75'))

    async def confirmed_without_snapshot(self):
        await self.migrate_v1()
        record = self.plugin._installed('42')
        self.assertTrue(record['legacyConfirmed'])
        del record['snapshot']  # 0.9.0 confirmed originals, not individual INI values.
        self.plugin._save_manifest(record)
        return record

    async def test_confirmed_090_backfilled_before_first_external_edit(self):
        old = await self.confirmed_without_snapshot()
        before = self.snapshot()
        await main.Plugin()._main()
        restored = self.plugin._installed('42')
        self.assertEqual(restored.pop('snapshot')['RenoDX.NRLocalTone'], '1')
        self.assertEqual(restored, old)
        self.assertEqual(self.snapshot(), before)
        edited = self.change_local_tone()
        plugin = main.Plugin()
        await plugin._main()
        status = await plugin.get_status('42')
        diff = {'RenoDX.NRLocalTone': ['1', '0.4']}
        self.assertEqual(status['external']['changes'], diff)
        receipt = await plugin.save_settings('42', {'Intensity': 0.75}, 'upgrade-edit', status['revision'])
        self.assertEqual(receipt['result']['external']['changes'], diff)
        self.assertEqual(self.ini.read_bytes(), edited.replace(b'NRIntensity = 1', b'NRIntensity = 0.75'))

    async def test_confirmed_090_already_edited_requires_review(self):
        old = await self.confirmed_without_snapshot()
        edited = self.change_local_tone()
        await self.plugin._main()
        status = await self.plugin.get_status('42')
        self.assertEqual(self.plugin._installed('42'), old)
        self.assertEqual(status['external']['changes']['RenoDX.NRLocalTone'], [None, '0.4'])
        with self.assertRaisesRegex(ValueError, 'External change'):
            await self.plugin.save_settings('42', {'Intensity': 0.75})
        self.assertEqual(self.ini.read_bytes(), edited)
        merged = self.plugin._save('42', {}, 'game', status['external']['hash'])
        self.assertIsNone(merged['external'])
        self.assertEqual(merged['settings']['LocalTone'], '0.4')

    async def test_confirmed_090_unavailable_drive_and_pending_recovery(self):
        old = await self.confirmed_without_snapshot()
        moved = self.game.rename(self.game.with_name('offline'))
        await self.plugin._main()
        self.assertFalse(self.game.exists())
        self.assertEqual(self.plugin._installed('42'), old)
        moved.rename(self.game)
        journal = self.plugin._data() / 'transaction.json'
        journal.write_text('incomplete')
        await self.plugin._main()
        self.assertTrue((await self.plugin.get_status('42'))['recovery'])
        self.assertEqual(self.plugin._installed('42'), old)
        journal.unlink()
        status = await self.plugin.get_status('42')
        self.assertEqual(status['revision'], self.plugin._revision('42'))
        self.assertIn('snapshot', self.plugin._installed('42'))
        with patch.object(self.plugin, '_save_manifest', side_effect=AssertionError('repeated migration')):
            await self.plugin._main()
            await self.plugin.get_status('42')

    async def test_legacy_backup_review_does_not_accept_changed_ini(self):
        await self.migrate_v1(change_before_review=True)
        before = self.ini.read_bytes()
        self.assertNotIn('snapshot', self.plugin._installed('42'))
        status = await self.plugin.get_status('42')
        self.assertEqual(status['external']['changes']['RenoDX.NRLocalTone'], [None, '0.4'])
        with self.assertRaisesRegex(ValueError, 'External change'):
            await self.plugin.save_settings('42', {'LocalTone': 0.7})
        self.assertEqual(self.ini.read_bytes(), before)

    async def test_three_way_merge_and_explicit_review(self):
        self.deploy()
        text = self.ini.read_text().replace('NRLocalTone = 1', 'NRLocalTone = 0.4 ; custom')
        text = (
            text.replace('[RenoDX]\nEnabled = 1', '[RenoDX]\nEnabled = 0') + '[Inspect]\nApplyModel = false\n'
        )
        self.ini.write_bytes(text.replace('\n', '\r\n').encode())
        before = self.ini.read_bytes()
        result = await self.plugin.save_settings('42', {'Intensity': 0.75})
        self.assertEqual(self.ini.read_bytes(), before.replace(b'NRIntensity = 1', b'NRIntensity = 0.75'))
        diff = result['external']
        self.assertEqual(diff['changes']['RenoDX.NRLocalTone'], ['1', '0.4'])
        self.assertNotIn('RenoDX.NRIntensity', diff['changes'])
        with self.assertRaisesRegex(ValueError, 'External change'):
            await self.plugin.save_settings('42', {'LocalTone': 0.7})
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.plugin._save('42', {}, 'game', 'bad')
        merged = self.plugin._save('42', {}, 'game', diff['hash'])
        self.assertIsNone(merged['external'])
        self.assertEqual(merged['settings']['LocalTone'], '0.4')
        self.ini.write_text(self.ini.read_text().replace('NRLocalTone = 0.4', 'NRLocalTone = 1'))
        self.plugin._save('42', {}, 'profile', main.sha256(self.ini))
        self.assertIn('NRLocalTone = 0.4', self.ini.read_text())
        self.deploy(old=self.plugin._installed('42'))

    async def test_disappearing_library_exe_and_drive(self):
        self.deploy()
        (self.game.parents[1] / 'appmanifest_42.acf').unlink()
        self.assertTrue(
            next(g for g in (await self.plugin.list_games())['games'] if g['appid'] == '42')['outside']
        )
        self.exe.unlink()
        self.assertTrue((await self.plugin.get_status('42'))['exeMissing'])
        self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'missing-exe')
        moved = self.game.rename(self.game.with_name('offline'))
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            await self.plugin.remove('42')
        self.assertFalse(self.game.exists())
        moved.rename(self.game)
        await self.plugin.remove('42')
        self.assertFalse(self.ini.exists())

    async def test_quality_per_model_and_old_resolution(self):
        self.deploy()
        await self.plugin.save_settings('42', {'Model': D.MODELS[3], 'ModelQuality': '1'})
        await self.plugin.save_settings('42', {'Model': D.MODELS[1], 'ModelQuality': '3'})
        for model, expected in [(D.MODELS[3], '1'), (D.MODELS[1], '3')]:
            result = await main.Plugin().save_settings('42', {'Model': model})
            self.assertEqual(result['settings']['ModelQuality'], expected)
        with self.assertRaisesRegex(ValueError, 'outside'):
            await self.plugin.save_settings('42', {'ResolutionScale': '.33'})
        self.plugin._profile_path('42').write_text('{"ResolutionScale":".33"}')
        self.assertEqual(self.plugin._profile('42')['ResolutionScale'], '0.35')

    def test_build_order_and_stale_negative(self):
        builds = ['0.1.2-alpha', '0.1.2-alpha-hotfix', '0.1.2-rc.2', '0.1.2-rc.10', '0.1.2']
        self.assertEqual(sorted(reversed(builds), key=D.version_key), builds)
        for data in [RUN, RUN.replace(b'running now', b'building')]:
            self.assertIsNone(main.dnr_runtime.evidence(ASI + data, 'OptiScaler', False)['active'])
        self.assertIs(main.dnr_runtime.evidence(ASI + RUN + OFF, 'OptiScaler', False)['active'], False)

    async def test_receipt_replay_revision_and_late_delivery_fence(self):
        self.deploy()
        p = self.plugin
        rev = (await p.get_status('42'))['revision']
        first = await p.save_settings('42', {'Intensity': '.6'}, 'operation1', rev)
        self.assertNotEqual(first['result']['revision'], rev)
        self.assertEqual(await main.Plugin().operation_status('operation1'), first)
        self.assertEqual(await p.save_settings('42', {'Intensity': '1'}, 'operation1', rev), first)
        self.assertIn('Revision changed', (await p.reset_profile('42', 'operation2', rev))['error'])
        self.assertIn('error', await p.operation_status('operation3', True))
        self.assertIn('error', await p.remove('42', 'operation3', first['result']['revision']))
        self.assertIn('NRIntensity = 0.6', self.ini.read_text())

    async def test_plan_changed_before_confirm_and_cache_verification(self):
        p = self.plugin
        _, fixed = self.fake_archives()
        await p.install_engine(fixed)
        proxy = self.game / 'dxgi.dll'
        proxy.write_bytes(b'one')
        args = ('42', str(self.exe), 'Auto')
        preview = await p.file_plan(*args, fixed)
        self.assertEqual(preview['conflicts'], {'dxgi.dll': main.sha256(proxy)})
        proxy.write_bytes(b'two')
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            await p.attach_game(*args, preview['token'], fixed)
        self.assertEqual(proxy.read_bytes(), b'two')
        self.assertEqual(await p.verify_cache(), fixed)
        file = p._data() / p._cache()['folder'] / 'x86_64-ReShade/dxgi.dll'
        file.write_bytes(b'x' * file.stat().st_size)
        with self.assertRaisesRegex(ValueError, 'Damaged file'):
            await p.verify_cache()

    async def test_engine_work_does_not_block_status(self):
        self.deploy()
        started, finish = threading.Event(), threading.Event()

        def install(*args):
            started.set()
            finish.wait(4)
            return {'message': 'done'}

        with patch.object(self.plugin, '_install_engine', install):
            await self.plugin.start_engine()
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            try:
                self.assertTrue((await asyncio.wait_for(self.plugin.get_status('42'), 1))['installed'])
                await asyncio.wait_for(self.plugin.save_settings('42', {'Intensity': 0.7}), 1)
            finally:
                finish.set()
                await self.plugin._engine_task

    def test_all_39_bindings(self):
        from configparser import ConfigParser

        TEMPLATE = fixtures.TEMPLATE
        self.assertEqual(len(D.DEFAULTS), 17)
        network = {
            'Model': 'Model',
            'StyleGrading': 'Style Grade',
            'AcceleratedGrading': 'Style Grade Acceleration',
            'History16': 'History Precision',
        }
        rename = {
            'LocalDetail': 'NRLocalStructure',
            'DetectSkin': 'NRAutoMask',
            'FixedNoisePattern': 'NRNoiseEveryFrame',
            'FrameBlending': 'NRPostHistory',
            'InputHistory': 'NRPreHistory',
            'NeuralUplift': 'NeuralUplift',
            'MatchLocalDetail': 'NRSkinIndependent',
            'SkinDetail': 'NRSkinStructure',
        }

        def parse(changes):
            c = ConfigParser()
            c.read_string(D.render(TEMPLATE, D.profile({}, changes), True))
            return c

        n = 0
        for k, field in D.SCHEMA.items():
            values = field.get('options', field.get('range', ('0', '1')))
            values = tuple(map(str, values))
            for value in values:
                changes = {k: value}
                if k == 'SkinDetail':
                    changes['MatchLocalDetail'] = '0'
                if k == 'ModelQuality':
                    changes['Model'] = D.MODELS[3]
                c = parse(changes)
                expected = value
                if k == 'ModelQuality':
                    assert c[D.MODELS[3]]['Layers'] == value and c[D.MODELS[1]]['Layers'] == (
                        '0' if value == '1' else value
                    )
                elif k in network:
                    if k == 'History16':
                        expected = '16' if value == '1' else '32'
                    assert c['Network'][network[k]] == expected
                else:
                    if k in ('MatchLocalDetail', 'FixedNoisePattern'):
                        expected = '1' if value == '0' else '0'
                    if k == 'MatchLocalDetail' and value == '1':
                        assert c['RenoDX']['NRSkinStructure'] == '-1'
                    assert c['RenoDX'][rename.get(k, 'NR' + k)] == expected
                n += 1

        self.assertEqual(n, 39)

    def test_catalog_compatibility_and_attestation(self):
        package = next(iter(self.plugin._catalog().values()))
        for fields in ({'schema': 99}, {'min_plugin': '99.0.0'}):
            with self.assertRaisesRegex(ValueError, 'Incompatible'):
                D.check_catalog(b'changed', {**package, **fields})
        with patch.object(D, 'https_open', return_value=io.BytesIO(b'[]')):
            with self.assertRaisesRegex(ValueError, 'Unverified'):
                D.check_catalog(b'changed', package)

    async def test_real_panel_contract_preview_commit_save_reset_and_remove(self):
        p = self.plugin
        _, fixed = self.fake_archives()
        await p.install_engine(fixed)
        args = ('42', str(self.exe), 'Auto')
        (self.game / 'dxgi.dll').write_bytes(b'original')
        preview = await p.file_plan(*args, fixed)
        status = await p.get_status('42')
        connected = await p.attach_game(
            *args, preview['token'], fixed, None, 'attach-001', status['revision']
        )
        self.assertEqual(connected['result']['launch'], preview['launch'])
        status = await p.get_status('42')
        saved = await p.save_settings('42', {'Intensity': '.9'}, 'change-001', status['revision'])
        reset = await p.reset_profile('42', 'reset-001', saved['result']['revision'])
        self.assertEqual(reset['result']['settings'], D.DEFAULTS)
        result = await p.remove('42', 'remove-001', reset['result']['revision'])
        self.assertEqual(result['result']['restored'], ['dxgi.dll'])
        self.assertEqual((self.game / 'dxgi.dll').read_bytes(), b'original')
        self.assertEqual(await main.Plugin().operation_status('remove-001'), result)
