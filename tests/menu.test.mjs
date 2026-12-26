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

test('QAM: choose a non-Steam EXE, install the selected version, switch back and edit a profile', async () => {
  const actions = [];
  const game = {appid: shortcut, account: '7', name: 'Third party', shortcut: ''};
  const target = {exe, architecture: 'x86_64', automatic: 'ReShade', hint: ''};
  let manifest;
  const rpc = {
    list_games: () => ({games: [{appid:'12', name:'SDK'}, {appid:'13', name:'Game', install_dir:'/games/Very long title'}, game],
      engines: [fixed, quality], home: '/home', version: '0.4.0'}),
    get_status: id => ({settings: {Model: 'CC_SMALL_FP8_OPTIMIZED', Style: '0'}, manifest,
      targets: id === shortcut ? [] : [target]}),
    pick_exe: (...args) => { actions.push(args); return {settings: {}, targets: [target]}; },
    install: (...args) => {
      actions.push(args);
      manifest = {engine: args[7] === 'latest' ? fixed : args[7], mode: 'ReShade', layers: false};
      return {message: 'Installed', launch: 'options'};
    },
    check_update: () => ({version: '0.4.1'}),
    check_engine: () => ({version: fixed, layers: false}),
    update_engine: (...args) => {
      actions.push(args);
      manifest = {...manifest, engine: args[1], layers: args[1] === quality};
      return {message: 'Switched', launch: 'options'};
    },
  };
  const api = {_version: 2, callable: name => async (...args) => rpc[name](...args),
    openFilePicker: async () => ({realpath: exe}), toaster: {toast() {}}};
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {connect: () => api},
    appStore: {GetAppOverviewByAppID: id => ({app_type: id === 12 ? 4 : 1})},
  };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = jsx;
  globalThis.DFL = {staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row',
    ...Object.fromEntries(controls.map(c => [c,c]))};
  const plugin = (await import('../dist/index.js')).default();
  let tree;
  await act(async () => { tree = create(plugin.content); });
  const field = label => tree.root.findByProps({label}).props;
  const button = text => tree.root.findAllByType('ButtonItem').find(n => n.children.join('') === text)?.props;
  const change = (label, data) => act(async () => field(label).onChange({data}));
  const ack = () => act(async () => field('Game closed, offline, no anti-cheat').onChange(true));
  const vertical = () => {
    for (const n of tree.root.findAll(n => controls.includes(n.type))) {
      assert.equal(n.props.layout, 'below');
      assert.equal(n.props.childrenContainerWidth, 'max');
    }
    for (const n of tree.root.findAllByType('div')) assert.equal(n.props.style.overflowWrap, 'anywhere');
  };
  vertical();
  const games = 'Steam & non-Steam games';
  assert.deepEqual(field(games).rgOptions.map(o => o.label), ['Game', 'Non-Steam · Third party']);
  await change(games, shortcut);
  assert.equal(button('Install latest'), undefined);
  await act(async () => button('Choose game EXE').onClick());
  assert.deepEqual(actions, [[shortcut, exe]]);
  assert.equal(button('Install latest').disabled, true);
  const advanced = () => act(async () => button('Advanced · choose version').onClick());
  await advanced();
  assert.equal(field('DLSSNR-AMD version').selectedOption, 'latest');
  await ack();
  await change('DLSSNR-AMD version', quality);
  assert.equal(button(`Install ${quality}`).disabled, true);
  await act(async () => button('Use automatic version').onClick());
  await ack();
  assert.equal(button('Install latest').disabled, false);
  await act(async () => button('Install latest').onClick());
  assert.deepEqual(actions[1], [shortcut, exe, '', false, true, 'Auto', true, 'latest']);
  await advanced();
  assert.equal(field('DLSSNR-AMD version').selectedOption, fixed);
  await change('DLSSNR-AMD version', quality);
  assert.equal(button(`Switch to ${quality}`).disabled, true);
  await ack();
  await act(async () => button(`Switch to ${quality}`).onClick());
  assert.deepEqual(actions[2], [shortcut, quality]);
  assert.equal(field('Model Quality').rgOptions.length, 3);
  vertical();
  await act(async () => button('Check for engine updates').onClick());
  assert.equal(actions.length, 3);
  assert.equal(button(`Update to ${fixed}`).disabled, true);
  await ack();
  await act(async () => button(`Update to ${fixed}`).onClick());
  assert.deepEqual(actions[3], [shortcut, fixed]);
  await advanced();
  await act(async () => field('Intensity').onChange(.75));
  assert.equal(field(games).disabled, true);
  assert.equal(field('DLSSNR-AMD version').disabled, true);
  assert.equal(button('Check GitHub for updates').disabled, false);
  await act(async () => button('Check GitHub for updates').onClick());
  assert.equal(button('Update plugin · 0.4.1').disabled, true);
  await act(async () => button('Discard edits').onClick());
  assert.equal(button('Update plugin · 0.4.1').disabled, false);
  await act(async () => tree.unmount());
});
