"""Runtime signals from the Linux hotfix; no game, driver or model required."""
from contextlib import contextmanager
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
from types import ModuleType
import unittest

sys.modules.setdefault('decky', ModuleType('decky'))
import main
from py_modules.dnr_runtime import evidence

ASI = b'[nr] dlssnr-amd.asi 0.1.2-alpha-hotfix loaded by Z:\\Game\\dxgi.dll\r\n'
ADDON = b'[nr] ReShade add-on loaded from Z:\\Game\r\n'
SERVING = b"[nr] CC_SMALL_FP8_OPTIMIZED serving; 1 runtimes, 0 parked; this process's video memory 1400 MiB (budget 8000 MiB)\r\n"
RUN = b'[nr] last 10 s: 450 evaluations ran NR, 1 passed the frame through (running now)\r\n'
OFF = b'[nr] RenoDX-style option: NR off (NRToggleKey)\r\n'


class LogTests(unittest.TestCase):
    def test_events_are_not_equivalent(self):
        data = ASI + b'[nr] session root Z:\\Game\n[nr] network CC_SMALL_FP8 (caller)\n'
        self.assertIsNone(evidence(data, 'OptiScaler', True)['initialized'])
        data += SERVING
        state = evidence(data, 'OptiScaler', True)
        self.assertTrue(state['initialized'])
        self.assertIsNone(state['active'])
        self.assertEqual(state['model'], 'CC_SMALL_FP8_OPTIMIZED')
        data += RUN
        self.assertTrue(evidence(data, 'OptiScaler', True)['active'])
        self.assertIsNone(evidence(data, 'OptiScaler', False)['active'])
        self.assertIsNone(evidence(data + b'[nr] unrelated\n', 'OptiScaler', True)['active'])
        self.assertIs(evidence(data + OFF, 'OptiScaler', True)['active'], False)
        self.assertIsNone(evidence(data + OFF + b'[nr] RenoDX-style option: NR on (NRToggleKey)\n', 'OptiScaler', True)['active'])
        self.assertIsNone(evidence(data + b'[nr] network CC_SILVER_AARDWOLD (menu)\n', 'OptiScaler', True)['model'])
        self.assertFalse(evidence(data + RUN.replace(b'running now', b'building'), 'OptiScaler', True)['active'])
        self.assertIsNone(evidence(data + ASI, 'OptiScaler', True)['model'])
        self.assertEqual(evidence(data + ADDON, 'OptiScaler', True), {'reason': 'no-log'})
        self.assertFalse(evidence(data + b'[nr] session: 200 evaluations ran NR, 4 passed the frame through\n', 'OptiScaler', True)['initialized'])

    def test_resident_model_reselected_without_a_second_build(self):
        # Linux Session::Impl::select_runtime logs a hit, not another 'serving'.
        hit = b'[nr] runtime cache hit: 1280x720, 2 built, 1 live features'
        for mode, header in [('OptiScaler', ASI), ('ReShade', ADDON)]:
            for source in (b'menu', b'hotkey', b'dlssnr-amd.ini'):
                with self.subTest(mode=mode, source=source):
                    def state(data):
                        return evidence(header + data, mode, True)

                    a, b = b'CC_SMALL_FP8_OPTIMIZED', b'CC_SILVER_AARDWOLD'
                    first = SERVING + RUN
                    second = first + b'[nr] network ' + b + b' (menu)\n' + SERVING.replace(a, b) + RUN
                    self.assertEqual(state(first)['model'], a.decode())
                    self.assertEqual(state(second)['model'], b.decode())
                    pending = second + b'[nr] network ' + a + b' (' + source + b')\n'
                    self.assertIsNone(state(pending + RUN)['model'])  # old model can still run
                    self.assertIsNone(state(pending + hit + b'\n')['active'])
                    for suffix in (b'\n', b', history started afresh\r\n'):
                        restored = state(pending + hit + suffix + RUN * 4)
                        self.assertEqual(restored['model'], a.decode())
                        self.assertTrue(restored['active'])

    def test_cache_hit_needs_matching_session_evidence(self):
        hit = b'[nr] runtime cache hit: 1280x720, 2 built, 1 live features\n'
        request = b'[nr] network CC_SMALL_FP8_OPTIMIZED (menu)\n'
        other = b'[nr] network CC_SILVER_AARDWOLD (hotkey)\n'
        for prefix in (request, SERVING + other, SERVING + other + ASI + request,
                       SERVING + b'[nr] session root Z:\\Game\n' + request,
                       SERVING + other + request + b'[nr] session: 300 evaluations ran NR\n'):
            with self.subTest(prefix=prefix):
                self.assertIsNone(evidence(ASI + prefix + hit + RUN, 'OptiScaler', True)['model'])
        pending = ASI + SERVING + other + request
        self.assertIsNone(evidence(pending + b'[nr] runtime cache hit: 1280x720\n' + RUN, 'OptiScaler', True)['model'])

    def test_reshade_cumulative_not_lifetime_positive(self):
        def frames(ok, bad):
            return f'[nr] frames: {ok} enhanced, {bad} declined; 4.12 ms on the GPU (network 3.80, route 0.32)\r\n'.encode()
        first = ADDON + SERVING + frames(220, 20)
        self.assertIsNone(evidence(first, 'ReShade', True)['active'])
        self.assertIs(evidence(first + frames(220, 260), 'ReShade', True)['active'], False)
        self.assertTrue(evidence(first + frames(460, 20), 'ReShade', True)['active'])
        self.assertEqual(evidence(RUN, 'ReShade', True), {'reason': 'no-log'})

    def test_proton_commands(self):
        folder = Path("/Games/Alice's world")
        base = ['WINEDLLOVERRIDES=dxgi=n,b', '%command%']
        for mode in ('OptiScaler', 'ReShade'):
            self.assertEqual(shlex.split(main.dnr.launch(folder, mode, False)), base)
        self.assertEqual(shlex.split(main.dnr.launch(folder, 'ReShade', True)), [
            f'VK_ADD_LAYER_PATH={folder}/dlssnr-amd/int4/layer', 'VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4', *base])


@contextmanager
def running(exe, *modules):
    # Model Wine's comm and file-backed images using real Linux mappings.
    code = """
import ctypes, mmap, os, sys
name = os.fsencode(os.path.basename(sys.argv[1]))
assert ctypes.CDLL(None).prctl(15, name, 0, 0, 0) == 0
files = [open(n, 'rb') for n in sys.argv[1:]]
views = [mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) for f in files]
print('mapped', flush=True)
input()
"""
    with subprocess.Popen([sys.executable, '-c', code, exe, *modules], cwd=exe.parent,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        try:
            assert p.stdout and p.stdout.readline() == b'mapped\n'
            yield
        finally:
            p.terminate()


@unittest.skipUnless(sys.platform == 'linux', 'Proton uses Linux procfs')
class ProcessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        main.decky.DECKY_PLUGIN_RUNTIME_DIR = str(self.root / 'data')
        self.plugin = main.Plugin()
        self.exe = self.root / 'Game.exe'
        self.exe.write_bytes(b'Game')
        self.record: dict = dict(format=1, appid='42', mode='ReShade', architecture='x86_64',
                           exe=str(self.exe), directory=str(self.root), files=[])
        self.plugin._save_manifest(self.record)

    async def test_unreal_bootstrapper_and_child(self):
        child = self.root / 'Project/Binaries/Win64/Project-Win64-Shipping.exe'
        child.parent.mkdir(parents=True)
        self.assertEqual(await self.plugin.runtime_status('42'), {'reason': 'no-exe'})
        child.write_bytes(b'Other')
        relative = str(child.relative_to(self.root))
        self.assertEqual(await self.plugin.runtime_status('42'), {'reason': 'no-exe', 'candidate': relative})
        with running(self.exe):
            self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'no-host')
            with running(child):
                self.assertEqual(await self.plugin.runtime_status('42'),
                                 {'reason': 'other-exe', 'game': True, 'other': relative})
        self.assertNotIn('game', await self.plugin.runtime_status('42'))

    async def test_same_process_maps_hash_and_log_freshness(self):
        for name in ('dxgi.dll', 'dlssnr_amd.addon64'):
            f = self.root / name
            f.write_bytes(name.encode())
            self.record['files'].append(dict(path=name, sha256=main.sha256(f)))
        self.plugin._save_manifest(self.record)
        log = self.root / 'dlssnr-amd.log'
        log.write_bytes(ADDON + SERVING + RUN)
        past = time.time() - 60
        os.utime(log, (past, past))
        with running(self.exe, 'dxgi.dll', 'dlssnr_amd.addon64'):
            self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'no-log')
            log.write_bytes(ADDON + SERVING + RUN)
            state = await self.plugin.runtime_status('42')
            self.assertTrue(all(state[k] for k in ('game', 'host', 'initialized', 'active')))
            log.rename(self.root / 'prior')
            log.symlink_to(self.root / 'prior')
            self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'no-log')
            (self.root / 'dxgi.dll').write_bytes(b'other')
            self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'changed')
        self.assertEqual((await self.plugin.runtime_status('42'))['reason'], 'no-exe')
