import test from 'node:test';
import assert from 'node:assert/strict';
import { Uncertain, lastSteam, recordSteam, retrySteam, reconnect, configureLaunch, launchOption, promptUpdate, visibleGames } from '../src/steam.ts';

function client(value) {
  const storage = new Map();
  const writes = [];
  globalThis.localStorage = {
    getItem: key => storage.get(key), setItem: (key, v) => storage.set(key, v), removeItem: key => storage.delete(key),
  };
  globalThis.SteamClient = { Apps: {
    RegisterForAppDetails(id, callback) {
      assert.equal(id, 42);
      callback({ strLaunchOptions: value });
      return { unregister() {} };
    },
    SetAppLaunchOptions(id, next) { writes.push([id, next]); value = next; },
  }};
  return writes;
}

test('configure empty options, undo only our own unchanged setting', async () => {
  const writes = client('');
  await configureLaunch('42', true);
  await configureLaunch('42', false);
  assert.deepEqual(writes, [[42, launchOption], [42, '']]);
});

test('never replace custom or pre-existing options', async () => {
  for (const existing of ['mangohud %command%', launchOption]) {
    const writes = client(existing);
    await configureLaunch('42', true);
    await configureLaunch('42', false);
    assert.deepEqual(writes, []);
  }
  const writes = client('');
  await configureLaunch('42', true);
  SteamClient.Apps.SetAppLaunchOptions(42, 'custom');
  await configureLaunch('42', false);
  assert.deepEqual(writes, [[42, launchOption], [42, 'custom']]);
});

test('Steam API unavailable: show exact override instead of claiming success', async () => {
  delete globalThis.SteamClient;
  assert.ok((await configureLaunch('42', true)).includes(launchOption));
});

test('ask Decky for UPDATE confirmation, never auto-confirm', async () => {
  const calls = [];
  globalThis.window = { DeckyBackend: { call: async (...args) => calls.push(args) } };
  const update = {artifact: 'file:///data/update.zip', hash: 'a'.repeat(64), version: '1.2.3'};
  await promptUpdate(update);
  assert.deepEqual(calls, [['utilities/install_plugin', update.artifact, 'Decky Neural Rendering', '1.2.3', update.hash, 2]]);
  delete window.DeckyBackend;
  await assert.rejects(promptUpdate(update), /Install from URL/);
});
test('INT4 launch path follows an engine update and clean uninstall', async () => {
  const writes = client('');
  const layer = `VK_ADD_LAYER_PATH='/game files/int4' VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4 ${launchOption}`;
  await configureLaunch('42', true, layer);
  await configureLaunch('42', true, launchOption);
  await configureLaunch('42', false);
  assert.deepEqual(writes, [[42, layer], [42, launchOption], [42, '']]);
});

test('Steam metadata excludes tools, keeps games/demos and scopes shortcuts to the current account', () => {
  const types = [1, 2, 4, 8, 32, 128, 8192, 65536, 0];
  globalThis.window = {App: {GetCurrentUser: () => ({strSteamID: '76561197960265735'})},
    appStore: {GetAppOverviewByAppID: id => ({app_type: types[id]})}};
  const games = types.map((_, i) => ({appid: String(i)}));
  games.push({account: '7', appid: 'shortcut-7-3000000000'}, {account: '8', appid: 'shortcut-8-3000000000'});
  assert.deepEqual(visibleGames(games).map(g => g.appid), ['0', '3', '7', '8', 'shortcut-7-3000000000']);
  delete window.appStore;
  assert.equal(visibleGames(games).length, games.length - 1);
});

const shortcutId = 'shortcut-7-3300000000';
const direct = {appid: shortcutId, account: '7', shortcut: '/games/Game.exe'};

function shortcutClient(options = '') {
  const writes = client('');
  const reads = [];
  globalThis.window = {App: {GetCurrentUser: () => ({strSteamID: '76561197960265735'})}};
  globalThis.SteamClient.Apps = {
    RegisterForAppDetails(id, callback) {
      reads.push([id, options]);
      // Steam's shortcut properties screen reads the same field as regular games.
      callback({unAppID: id, strLaunchOptions: options});
      return {unregister() {}};
    },
    SetShortcutLaunchOptions(id, value) { writes.push([id, value]); options = value; },
  };
  return {writes, reads, edit(value) { options = value; }};
}

test('direct shortcut: verify strLaunchOptions after install, engine switch and removal', async () => {
  const {writes, reads} = shortcutClient();
  const layer = `VK_ADD_LAYER_PATH='/games/int4' VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4 ${launchOption}`;
  assert.equal(await configureLaunch(shortcutId, true, launchOption, direct), 'Steam launch options set.');
  assert.equal(await configureLaunch(shortcutId, true, layer, direct), 'Steam launch options set.');
  assert.equal(await configureLaunch(shortcutId, false, undefined, direct), 'Steam launch options restored.');
  assert.deepEqual(writes, [[3300000000, launchOption], [3300000000, layer], [3300000000, '']]);
  assert.deepEqual(reads, ['', launchOption, launchOption, layer, layer, ''].map(value => [3300000000, value]));
});

test('shortcut: leave pre-existing options and subsequent user edits intact', async () => {
  const {writes, edit} = shortcutClient('--existing-argument');
  assert.match(await configureLaunch(shortcutId, true, launchOption, direct), /Existing options kept/);
  edit(launchOption);
  assert.match(await configureLaunch(shortcutId, true, launchOption, direct), /already set/);
  assert.match(await configureLaunch(shortcutId, false, undefined, direct), /left unchanged/);
  assert.deepEqual(writes, []);
  edit('');
  await configureLaunch(shortcutId, true, launchOption, direct);
  edit(`${launchOption} -fullscreen`);
  assert.match(await configureLaunch(shortcutId, true, launchOption, direct), /Existing options kept/);
  assert.match(await configureLaunch(shortcutId, false, undefined, direct), /restored/);
  assert.deepEqual(writes, [[3300000000, launchOption], [3300000000, '%command% -fullscreen']]);
});

test('shortcut: prefer Steam’s current field, only fall back when it is missing', async () => {
  const {writes} = shortcutClient();
  const details = {strLaunchOptions: '--user', strShortcutLaunchOptions: ''};
  SteamClient.Apps.RegisterForAppDetails = (_, callback) => {
    callback(details);
    return {unregister() {}};
  };
  assert.match(await configureLaunch(shortcutId, true, launchOption, direct), /Existing options kept/);
  details.strShortcutLaunchOptions = '--user';
  delete details.strLaunchOptions;
  assert.match(await configureLaunch(shortcutId, true, launchOption, direct), /Existing options kept/);
  assert.deepEqual(writes, []);
});

test('never access launch options for wrappers or another account', async () => {
  const {writes, reads} = shortcutClient();
  for (const game of [{...direct, shortcut: ''}, {...direct, appid: 'shortcut-8-3300000000', account: '8'}]) {
    assert.match(await configureLaunch(game.appid, true, launchOption, game), /manually/);
    await configureLaunch(game.appid, false, undefined, game);
  }
  assert.deepEqual(reads, []);
  assert.deepEqual(writes, []);
});

test('reconnect verifies Steam before deploying, rolls back a failed move and retains ownership', async () => {
  const game = {appid:'42'};
  const writes = client('');
  await configureLaunch('42', true);
  const next = `VK_ADD_LAYER_PATH='/game/Win64/int4' ${launchOption}`;
  await assert.rejects(reconnect(game, launchOption, next, async () => {
    assert.equal(writes.at(-1)[1], next);
    throw Error('disk full');
  }), /disk full/);
  assert.deepEqual(writes, [[42, launchOption], [42, next], [42, launchOption]]);
  const result = await reconnect(game, launchOption, next, async () => 'moved');
  assert.equal(result.result, 'moved');
  await configureLaunch('42', false);
  assert.deepEqual(writes.slice(-2), [[42, next], [42, '']]);
});

const int4 = `VK_ADD_LAYER_PATH='/game files/dlssnr-amd/int4/layer' VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4 ${launchOption}`;

test('reconnect migrates only the owned Steam line, retaining game arguments even on rollback', async () => {
  const game = {appid:'42'};
  const args = ' -windowed  -name "two words"';
  const writes = client(int4 + args);
  localStorage.setItem('dnr.launch.42', int4);
  await assert.rejects(reconnect(game, int4, launchOption, async () => {
    assert.deepEqual(writes, [[42, launchOption + args]]);
    throw Error('disk full');
  }), /disk full/);
  assert.deepEqual(writes.at(-1), [42, int4 + args]);
  assert.equal(localStorage.getItem('dnr.launch.42'), int4);
  await reconnect(game, int4, launchOption, async () => 'ok');
  assert.deepEqual(writes.at(-1), [42, launchOption + args]);
  assert.equal(localStorage.getItem('dnr.launch.42'), launchOption);
  await reconnect(game, launchOption, int4, async () => 'ok');
  assert.deepEqual(writes.at(-1), [42, int4 + args]);
  assert.match(await configureLaunch('42', false), /restored/);
  assert.deepEqual(writes.at(-1), [42, '%command%' + args]);
  assert.equal(localStorage.getItem('dnr.launch.42'), undefined);
});

test('disconnect leaves unowned, wrapped and ambiguous Steam commands untouched', async () => {
  for (const [current, owned] of [[`${int4} -windowed`, null], [`${int4} -windowed`, launchOption],
    [`env ${int4} -windowed`, int4], [`${int4}extra`, int4], [`${int4} && echo done`, int4],
    [`${launchOption} %command%`, launchOption], [`${int4} | tee log`, int4]]) {
    const writes = client(current);
    if (owned) localStorage.setItem('dnr.launch.42', owned);
    assert.match(await configureLaunch('42', false), /left unchanged/);
    assert.deepEqual(writes, []);
  }
});

test('disconnect does not report success or release ownership when Steam rejects the edit', async () => {
  client(`${int4} -windowed`);
  localStorage.setItem('dnr.launch.42', int4);
  SteamClient.Apps.SetAppLaunchOptions = async () => { throw Error('rejected'); };
  assert.match(await configureLaunch('42', false), /Check your Steam launch options/);
  assert.equal(localStorage.getItem('dnr.launch.42'), int4);
});

test('reconnect blocks ambiguous or unowned layer commands until manually merged', async () => {
  let deployments = 0;
  const deploy = async () => ++deployments;
  for (const [current, owned] of [[`${int4} -windowed`, null], [`env ${int4} -windowed`, int4],
    [`${int4} && ${launchOption}`, int4], [`${int4}extra`, int4], [`${launchOption} ${int4}`, int4]]) {
    const writes = client(current);
    if (owned) localStorage.setItem('dnr.launch.42', owned);
    await assert.rejects(reconnect({appid:'42'}, int4, launchOption, deploy), /Custom Steam/);
    assert.deepEqual(writes, []);
  }
  assert.equal(deployments, 0);
  const {writes} = shortcutClient(`${launchOption} -windowed`);
  await reconnect(direct, int4, launchOption, deploy);
  assert.equal(deployments, 1);
  assert.deepEqual(writes, []);
});

test('reconnect does not commit after Steam failure, change custom options or touch wrapper arguments', async () => {
  let deployed = 0;
  const deploy = async () => ++deployed;
  const writes = client('custom');
  await assert.rejects(reconnect({appid:'42'}, 'old', launchOption, deploy), /Custom Steam/);
  assert.deepEqual(writes, []);
  const {writes: changes} = shortcutClient();
  const setter = SteamClient.Apps.SetShortcutLaunchOptions;
  SteamClient.Apps.SetShortcutLaunchOptions = (id, value) => {
    setter(id, value);
    if (value) throw Error('Steam rejected');
  };
  await assert.rejects(reconnect(direct, 'old', launchOption, deploy), /Steam rejected/);
  assert.deepEqual(changes, [[3300000000, launchOption], [3300000000, '']]);
  assert.equal(deployed, 0);
  assert.match((await reconnect({...direct, shortcut:''}, 'old', launchOption, deploy)).launch, /manually/);
  assert.equal(deployed, 1);
  assert.equal(changes.length, 2);
});
test('Steam receipts stay on the original account and uncertain commits do not roll back Steam', async () => {
  const writes = client('');
  globalThis.window = {App: {GetCurrentUser: () => ({strSteamID: '76561197960265735'})}};
  await assert.rejects(reconnect({appid:'42'}, 'old', launchOption, async () => {
    throw new Uncertain('checking');
  }), /checking/);
  assert.deepEqual(writes, [[42, launchOption]]);
  const receipt = recordSteam('42', false, '', 'pending');
  assert.deepEqual(lastSteam(), receipt);
  window.App.GetCurrentUser = () => ({strSteamID:'76561197960265736'});
  assert.equal(lastSteam(), undefined);
  await assert.rejects(retrySteam(receipt), /account/);
  assert.deepEqual(writes, [[42, launchOption]]);
  window.App.GetCurrentUser = () => ({strSteamID:'76561197960265735'});
  assert.match(await retrySteam(receipt), /restored/);
  assert.deepEqual(writes, [[42, launchOption], [42, '']]);
});
