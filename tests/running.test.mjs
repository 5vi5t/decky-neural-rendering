import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import * as jsx from 'react/jsx-runtime';
import { create } from 'react-test-renderer';
import { runningGame } from '../src/steam.ts';

const games = [{appid: '42', name: 'First'}, {appid: '43', name: 'Second'},
  {appid: 'shortcut-7-3300000000', name: 'Shortcut', account: '7'}];

test('Foreground app, unique fallback and ambiguous shortcut IDs', () => {
  const router = {RunningApps: [{appid: 42}, {appid: '43'}]};
  assert.equal(runningGame(games, router), '');
  router.MainRunningApp = {appid: '43'};
  assert.equal(runningGame(games, router), '43');
  const shortcut = {RunningApps: [{appid: 3300000000 | 0}], get MainRunningApp() { throw Error(); }};
  assert.equal(runningGame(games, shortcut), games[2].appid);
  assert.equal(runningGame([...games, {appid: 'shortcut-9-3300000000'}], shortcut), '');
  assert.equal(runningGame(games, {MainRunningApp: {appid: 999}}), '');
});

test('Built QAM: open, manual override, edits, OFF/ON, live feedback and persisted opt-out', async t => {
  t.mock.timers.enable({apis: ['setTimeout']});
  const saved = [], store = new Map();
  let visible = true, state = 'unconfirmed', value = '1';
  let sample = {game: true, host: true, initialized: true, active: true, model: 'CC_SILVER_AARDWOLD', reason: 'report'};
  let polls = 0;
  const router = {MainRunningApp: {appid: '42'}};
  const rpc = {
    list_games: () => ({games}),
    engine_status: () => ({engines: [], current: 'fixed'}),
    get_status: id => ({manifest: {mode: 'OptiScaler', engine: 'fixed', exe: id + '.exe'},
      settings: {Model: 'CC_SMALL_FP8', Style: '0', NeuralUplift: value, Intensity: saved.at(-1)?.[2] ?? '1'}}),
    save_settings: (id, settings) => {
      value = settings.NeuralUplift ?? value;
      saved.push([id, value, settings.Intensity ?? saved.at(-1)?.[2] ?? '1']);
      return {running:false,result:{settings: rpc.get_status(id).settings}};
    },
    live_status: () => saved.length ? {requested: value, state} : null,
    runtime_status: () => { polls++; return sample; },
  };
  const api = {_version: 2, callable: name => async (...args) => rpc[name](...args),
    useQuickAccessVisible: () => visible, toaster: {toast() {}}};
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {connect: () => api},
  };
  globalThis.localStorage = {getItem: k => store.get(k), setItem: (k,v) => store.set(k,v), removeItem:k=>store.delete(k)};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = jsx;
  globalThis.DFL = {Router: router, staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row',
    TextField: 'search', ButtonItem: 'button', SliderField: 'slider', ToggleField: 'toggle', DropdownItem: 'dropdown'};
  const plugin = (await import('../dist/index.js')).default();
  let tree;
  const mount = () => act(async () => { tree = create(plugin.content); });
  const show = flag => act(async () => { visible = flag; tree.update(React.cloneElement(plugin.content)); });
  const field = label => tree.root.findByProps({label}).props;
  const selected = () => field('Steam & non-Steam games').selectedOption;
  const change = (name, value) => act(async () => field(name).onChange(value));
  const auto = 'Auto-select running game', nr = 'Neural rendering';
  await mount();
  assert.equal(selected(), '42');
  const click = name=>act(async()=>tree.root.findAllByType('button').find(n=>n.children.join('')===name).props.onClick());
  await click('Diagnostics');
  await click('Connection & files');
  const panel = () => JSON.stringify(tree.toJSON());
  for (const text of ['Game running: Yes · EXE', 'OptiScaler loaded: Yes', 'DLSSNR-AMD initialized: Yes',
    'Neural Rendering active: Yes', 'Runtime model: Silver Aardwold']) assert.ok(panel().includes(text), text);
  sample = {game: true, reason: 'other-exe', other: 'Project/Binaries/Win64/Project-Win64-Shipping.exe'};
  await act(async () => t.mock.timers.tick(3100));
  assert.match(panel(), /Different EXE running: Project/);
  assert.match(panel(), /Neural Rendering active: Unknown/);
  assert.doesNotMatch(panel(), /Runtime model: Silver/);
  await show(false);
  const count = polls;
  await act(async () => t.mock.timers.tick(6000));
  assert.equal(polls, count);
  sample = {reason: 'no-exe'};
  await show(true);
  assert.match(panel(), /Game running: Yes · Steam/);
  assert.match(panel(), /OptiScaler loaded: Unknown/);
  await change('Steam & non-Steam games', {data: '43'});
  assert.equal(selected(), '43');
  await show(false); await show(true);
  assert.equal(selected(), '42');
  await change(nr, false);
  await change('Intensity', .55);
  assert.equal(field(nr).checked, false);
  assert.deepEqual(saved, [['42', '0', '1'], ['42', '0', '0.55']]);
  assert.match(JSON.stringify(tree.toJSON()), /Waiting for the engine/);
  await act(async () => t.mock.timers.tick(2500));
  assert.match(JSON.stringify(tree.toJSON()), /Switch not confirmed/);
  state = 'confirmed';
  await show(false); await show(true);
  assert.match(JSON.stringify(tree.toJSON()), /Engine confirmed NR OFF/);
  await change(nr, true);
  assert.deepEqual(saved[2], ['42', '1', '0.55']);
  assert.match(JSON.stringify(tree.toJSON()), /Engine confirmed NR ON/);
  await change(auto, false);
  await act(async () => tree.unmount());
  await mount();
  assert.equal(field(auto).checked, false);
  assert.equal(selected(), '');
  router.MainRunningApp.appid = '43';
  await change(auto, true);
  assert.equal(selected(), '43');
  await act(async () => tree.unmount());
});
