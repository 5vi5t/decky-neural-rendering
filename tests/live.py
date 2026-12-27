"""Opt-in, large network smoke with real archives. No real Steam library touched."""
import asyncio
import os
from pathlib import Path
from unittest.mock import patch
import shutil
import subprocess
import sys
import tempfile
import types
import zipfile

ROOT = Path(__file__).resolve().parents[1]


async def reader(plugin, game, exe, layers):
    p = subprocess.Popen(['wine64', exe, 'dlssnr-amd.ini'], cwd=game,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout is not None
        initial = [p.stdout.readline().strip() for _ in range(2)]
        print('Before:', initial)
        assert initial[0] and initial[0] == initial[1]
        changes = dict(Model='CC_SILVER_AARDWOLD_OPTIMIZED', Style=2, Intensity=.6, LocalTone=.45,
                       LocalDetail=.75, DetectSkin=1, MatchLocalDetail=0, SkinDetail=.25,
                       FixedNoisePattern=1, InputHistory=0, History16=0, FrameBlending=.4)
        if layers:
            changes['ModelQuality'] = 2
        await plugin.save_settings('42', changes)
        output, _ = p.communicate('\n', timeout=20)
        after = output.strip().splitlines()
        print('After:', after)
        assert p.returncode == 0 and len(after) == 2 and after[0] == after[1]
        assert after[0].endswith(' 0 2 0.60 0.45 0.75 1 1 0.25 0 0 0.40') and initial[0] != after[0]
        if layers:
            assert after[0].split()[1:3] == [initial[0].split()[1], '2']
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


async def test(home):
    root = ROOT
    if os.getenv('PLUGIN_ZIP'):
        with zipfile.ZipFile(os.environ['PLUGIN_ZIP']) as z:
            z.extractall(home / 'plugins')
        root = home / 'plugins/decky-neural-rendering'
    sys.path[:0] = [str(root), str(root / 'py_modules')]
    decky = sys.modules['decky'] = types.ModuleType('decky')
    vars(decky).update(DECKY_USER_HOME=str(home), DECKY_PLUGIN_DIR=str(root),
                       DECKY_PLUGIN_RUNTIME_DIR=str(home / 'data'))
    import main
    p = main.Plugin()
    await p._main()
    mode = sys.argv[2]
    assert not (await p.list_games())['games']
    start = main.dnr.QUALITY_ENGINE if os.getenv('TEST_UPDATE') else 'latest'
    check = await p.check_engine()
    print(check, flush=True)
    assert 'failed' not in check['message'] and check['version']
    info = await p.start_engine(os.getenv('TEST_VERSION', start))
    stages = set()
    while info['running']:
        if info and info['stage'] not in stages:
            print(info, flush=True)
            stages.add(info['stage'])
        await asyncio.sleep(.2)
        info = await p.engine_job()
    print(info, flush=True)
    assert info.get('current') == (os.getenv('TEST_VERSION') or (check['version'] if start == 'latest' else start))
    assert (await p.engine_status())['job'] == info
    assert any(s.startswith('Downloading model 310.9.16') for s in stages) and (await p.progress())['percent'] == 100
    version = (await p.engine_status())['current']
    assert version and not (await p.list_games())['games']
    steam = home / '.local/share/Steam/steamapps'
    game = steam / 'common/Game with spaces'
    game.mkdir(parents=True)
    (steam / 'appmanifest_42.acf').write_text('"appid" "42" "name" "Example" "installdir" "Game with spaces"')
    exe = game / 'Test.exe'
    shutil.copyfile(sys.argv[1], exe)
    if mode == 'OptiScaler':
        (game / 'nvngx_dlss.dll').touch()
    (game / 'dxgi.dll').write_bytes(b'original')
    status = await p.get_status('42')
    assert status['targets'][0]['automatic'] == mode
    p = main.Plugin()
    with patch('urllib.request.urlopen', side_effect=AssertionError('Network during attachment')):
        print(await p.attach_game('42', str(exe), 'Auto', True, version))
    record = p._installed('42')
    assert record['mode'] == mode and record['engine'] == version
    assert all(main.sha256(game / f['path']) == f['sha256'] for f in record['files'])
    print('Checked', len(record['files']), 'files')
    if os.getenv('READER_1'):
        await reader(p, game, os.environ['READER_1'], record['layers'])
    else:
        await p.save_settings('42', {'Model': main.dnr.MODELS[3], 'Intensity': '.6'})
    before = (await p.get_status('42'))['settings']
    if os.getenv('TEST_UPDATE'):
        # Saving a profile updates the managed INI hash in the game record.
        record = p._installed('42')
        update = await p.check_engine()
        print(update)
        with patch.object(main, 'stage_model', side_effect=AssertionError('Model downloaded twice')):
            print(await p.install_engine(expected=update['version']))
        assert p._installed('42') == record
        with patch('urllib.request.urlopen', side_effect=AssertionError('Network during attachment')):
            result = await p.attach_game('42', str(exe), mode, False, update['version'])
        print(result)
        assert result['launch'] == main.dnr.launch(game, mode, False)
        after = await p.get_status('42')
        assert after['settings'] == before and not after['manifest']['layers'] and not after['missing']
        assert not list((game / 'dlssnr-amd').glob('*_INT4.bin'))
        assert 'NRIntensity = 0.6' in (game / main.INI).read_text()
        assert all(main.sha256(game / f['path']) == f['sha256'] for f in p._installed('42')['files'])
        if os.getenv('READER_2'):
            await p.reset_profile('42')
            await reader(p, game, os.environ['READER_2'], False)
    await p.reset_profile('42')
    assert (await p.get_status('42'))['settings'] == main.dnr.DEFAULTS
    external = 'OptiScaler.ini' if mode == 'OptiScaler' else 'ReShade.ini'
    (game / external).write_text('keep')
    removed = await p.remove('42')
    assert removed['preserved'] == [external] and removed['restored'] == ['dxgi.dll']
    assert (game / 'dxgi.dll').read_bytes() == b'original' and (game / external).read_text() == 'keep'
    print(mode, 'restored original; preserved', external, 'removed', len(removed['removed']))


with tempfile.TemporaryDirectory() as home:
    asyncio.run(test(Path(home).resolve()))
