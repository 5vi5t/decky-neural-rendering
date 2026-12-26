// Exercise the actual Rollup output with React, replacing only the Decky host
// (Steam's native controls and RPC boundary are unavailable on CI).
import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import * as jsx from 'react/jsx-runtime';
import { create } from 'react-test-renderer';

const quality = '0.1.1-alpha-hotfix', fixed = '0.1.2-alpha-hotfix';
const shortcut = 'shortcut-7-3300000000';
const exe = '/games/Very long title/Binaries/Win64/Game-Shipping.exe';
const controls = ['ButtonItem', 'ToggleField', 'SliderField', 'DropdownItem'];

test('QAM: global install and update without games, then connect a shortcut and switch offline', async () => {
  const actions = [], messages = [], running = [];
  const game = {appid: shortcut, account: '7', name: 'Third party', shortcut: ''};
  const target = {exe, architecture: 'x86_64', automatic: 'ReShade', hint: ''};
  let manifest, current = '', library = [];
  const rpc = {
    list_games: () => ({games: library}),
    engine_status: () => ({current, engines: [fixed, quality], home: '/home', version: '0.5.0'}),
    get_status: id => ({settings: {Model: 'CC_SMALL_FP8_OPTIMIZED', Style: '0'}, manifest,
      targets: id === shortcut ? [] : [target]}),
    pick_exe: (...args) => { actions.push(args); return {settings: {}, targets: [target]}; },
    start_engine: (...args) => {
      actions.push(['install', ...args]);
      current = args[0] === 'latest' ? args[2] || fixed : args[0];
      return {id: String(actions.length), running: false, current, message: 'Ready'};
    },
    check_update: () => ({version: '0.5.1'}),
    check_engine: (...args) => {
      actions.push(['check', ...args]);
      return {version: '0.1.3', message: 'New engine available'};
    },
    attach_game: (...args) => {
      actions.push(['attach', ...args]);
      manifest = {exe, engine: current, mode: 'ReShade', layers: current === quality};
      return {message: 'Connected', launch: 'options'};
    },
  };
  const api = {_version: 2, callable: name => async (...args) => rpc[name](...args),
    openFilePicker: async () => ({realpath: exe}), toaster: {toast({body}) { messages.push(body); }}};
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {connect: () => api},
    appStore: {GetAppOverviewByAppID: id => ({app_type: id === 12 ? 4 : 1})},
  };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = jsx;
  globalThis.DFL = {Router: {RunningApps: running}, staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row',
    ...Object.fromEntries(controls.map(c => [c,c]))};
  const plugin = (await import('../dist/index.js')).default();
  let tree;
  await act(async () => { tree = create(plugin.content); });
  const field = label => tree.root.findByProps({label}).props;
  const button = text => tree.root.findAllByType('ButtonItem').find(n => n.children.join('') === text)?.props;
  const change = (label, data) => act(async () => field(label).onChange({data}));
  const click = text => act(async () => {
    const item = button(text);
    assert.ok(item && !item.disabled, text);
    item.onClick();
  });
  const vertical = () => {
    for (const n of tree.root.findAll(n => controls.includes(n.type))) {
      assert.equal(n.props.layout, 'below');
      assert.equal(n.props.childrenContainerWidth, 'max');
    }
    for (const n of tree.root.findAllByType('div')) assert.equal(n.props.style.overflowWrap, 'anywhere');
  };
  vertical();
  const games = 'Steam & non-Steam games';
  assert.equal(tree.root.findAllByType('ToggleField').length, 0);
  assert.equal(tree.root.findAllByType('DropdownItem').length, 0);
  rpc.list_games = () => { throw new Error('library unavailable'); };
  await click('Refresh library');
  assert.match(JSON.stringify(tree.toJSON()), /Library unavailable/);
  rpc.list_games = () => ({games: library});
  await click('Install latest');
  assert.deepEqual(actions, [['install', 'latest', '', '']]);
  assert.equal(button('Install latest'), undefined);
  await click('Check for engine updates');
  assert.deepEqual(actions[1], ['check']);
  await click('Update engine · 0.1.3');
  assert.deepEqual(actions[2], ['install', 'latest', '', '0.1.3']);
  library = [{appid:'12', name:'SDK'}, {appid:'13', name:'Game', install_dir:'/games/Very long title'}, game];
  await click('Refresh library');
  assert.deepEqual(field(games).rgOptions.map(o => o.label), ['Choose game', 'Game', 'Non-Steam · Third party']);
  assert.equal(field(games).selectedOption, '');
  await change(games, shortcut);
  assert.equal(button('Connect to game'), undefined);
  await click('Choose game EXE');
  assert.deepEqual(actions[3], [shortcut, exe]);
  assert.equal(tree.root.findAllByType('ToggleField').some(n => /anti-cheat/i.test(n.props.label)), false);
  assert.match(JSON.stringify(tree.toJSON()), /anti-cheat/);
  running.push({appid: 3300000000});
  await click('Connect to game');
  assert.match(messages.at(-1), /Close the game/);
  assert.equal(actions.length, 4);
  running.pop();
  await click('Connect to game');
  assert.deepEqual(actions[4], ['attach', shortcut, exe, 'Auto', false, '0.1.3']);
  await click('Advanced · choose version');
  assert.equal(field('DLSSNR-AMD version').selectedOption, 'latest');
  await change('DLSSNR-AMD version', quality);
  await click(`Install ${quality}`);
  assert.deepEqual(actions[5], ['install', quality, '', '']);
  assert.equal(manifest.engine, '0.1.3');
  await click(`Apply ${quality} to game`);
  assert.deepEqual(actions[6], ['attach', shortcut, exe, 'ReShade', false, quality]);
  assert.equal(field('Model Quality').rgOptions.length, 3);
  vertical();
  await act(async () => field('Intensity').onChange(.75));
  assert.equal(field(games).disabled, true);
  assert.equal(button('Check for engine updates').disabled, false);
  await click('Check GitHub for updates');
  assert.equal(button('Update plugin · 0.5.1').disabled, true);
  await click('Discard edits');
  assert.equal(button('Update plugin · 0.5.1').disabled, false);
  await act(async () => tree.unmount());
});
