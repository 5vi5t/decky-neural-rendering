"""Optional real Wine test: see README. No model or game downloads."""
import asyncio
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import ModuleType
import unittest

sys.modules.setdefault('decky', ModuleType('decky'))
import main


@unittest.skipUnless(os.getenv('NR_TOGGLE_EXE'), 'requires Wine + upstream switch probe')
class ToggleTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_frame_switch(self):
        for mode, template in [('OptiScaler', 'optiscaler-renodx'), ('ReShade', 'addon')]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                # Wineserver helpers can retain SteamAppId after the probe exits.
                appid = '42001' if mode == 'OptiScaler' else '42002'
                root = Path(tmp).resolve()
                main.decky.DECKY_PLUGIN_RUNTIME_DIR = str(root / 'data')
                plugin = main.Plugin()
                stage = root / 'stage'
                (stage / 'dlssnr-amd').mkdir(parents=True)
                original = Path(os.environ['NR_TEMPLATES']) / f'dlssnr-amd-{template}.ini'
                shutil.copyfile(original, stage / main.INI)
                exe = root / 'toggle.exe'
                shutil.copyfile(os.environ['NR_TOGGLE_EXE'], exe)
                target = dict(directory=str(root), exe=str(exe), architecture='x86_64')
                info = dict(engine='0.1.2-alpha-hotfix', mode=mode, layers=False, launch='dxgi')
                plugin._deploy(dict(appid=appid, name='Probe'), target, stage, info, False, None, root)
                log = root / 'dlssnr-amd.log'
                log.touch()  # normally opened on engine startup
                proc = await asyncio.create_subprocess_exec('wine64', str(exe), mode, cwd=root,
                    env={**os.environ, 'SteamAppId': appid}, stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE)
                try:
                    async def frame():
                        return (await asyncio.wait_for(proc.stdout.readline(), 30)).strip().decode()
                    self.assertEqual(await frame(), 'ON')
                    # Compare can independently suppress the model's output.
                    ini = root / main.INI
                    ini.write_text(ini.read_text().replace('ApplyModel = true', 'ApplyModel = false'))
                    for value, expected in [('0', 'OFF'), ('1', 'ON')]:
                        await plugin.save_settings(appid, {'NeuralUplift': value})
                        self.assertEqual((await plugin.live_status(appid))['state'], 'unconfirmed')
                        proc.stdin.write(b'\n')
                        await proc.stdin.drain()
                        self.assertEqual(await frame(), expected)
                        self.assertEqual(await plugin.live_status(appid), {'state': 'confirmed', 'requested': value})
                    self.assertEqual(await asyncio.wait_for(proc.wait(), 20), 0)
                    print(mode, log.read_text().strip())
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
