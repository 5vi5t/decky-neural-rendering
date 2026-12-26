// Exercise the built sidebar, including the actual Decky API adapter. No toasts
// or game list are required for checking and installing a plugin update.
import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import * as jsx from 'react/jsx-runtime';
import { create } from 'react-test-renderer';

test('Plugin updates: inline progress, results, errors and Decky confirmation', async t => {
  const calls = [];
  const update = {version: '0.4.0', hash: 'a'.repeat(64), artifact: 'file:///data/update.zip'};
  const rpc = {
    list_games: () => ({games: []}),
    engine_status: () => ({current: '', engines: [], version: '0.3.0'}),
    prepare_update: version => { calls.push(['prepare', version]); return update; },
  };
  const api = {_version: 2, callable: name => async (...args) => rpc[name](...args)};
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {connect: () => api},
    DeckyBackend: {call: async (...args) => calls.push(args)},
  };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = jsx;
  globalThis.DFL = {staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row', ToggleField: 'ToggleField', ButtonItem: 'button'};
  const plugin = (await import('../dist/index.js')).default();
  let tree;
  await act(async () => { tree = create(plugin.content); });
  const section = () => tree.root.findByProps({title: 'Plugin updates · 0.3.0'});
  const button = text => section().findAllByType('button').find(n => n.children.join('') === text)?.props;
  const result = () => section().findAllByType('div').map(n => n.children.join('')).join(' ');
  const click = text => act(async () => {
    const item = button(text);
    assert.ok(item && !item.disabled, text);
    item.onClick();
  });
  const check = 'Check GitHub for updates', install = 'Update plugin · 0.4.0';
  let finish;
  rpc.check_update = () => new Promise(resolve => { finish = resolve; });
  await click(check);
  assert.match(result(), /Checking GitHub/);
  assert.equal(button(check).disabled, true);
  assert.equal(button(install), undefined);
  await act(async () => finish({version: '0.4.0'}));
  assert.match(result(), /0\.4\.0 available/);
  assert.deepEqual(calls, []);
  await click(install);
  assert.deepEqual(calls, [['prepare', '0.4.0'],
    ['utilities/install_plugin', update.artifact, 'Decky Neural Rendering', '0.4.0', update.hash, 2]]);
  assert.match(result(), /Confirm.*Decky/);
  // Cancel in Decky and retry, including a failed preparation and a lost RPC.
  rpc.prepare_update = () => { throw new Error('SHA-256 mismatch'); };
  await click(install);
  assert.match(result(), /SHA-256 mismatch/);
  assert.equal(calls.length, 2);
  rpc.check_update = () => { throw new Error('GitHub offline'); };
  await click(check);
  assert.match(result(), /GitHub offline/);
  assert.equal(button(install), undefined);
  rpc.check_update = () => ({message: 'Up to date (0.3.0).'});
  await click(check);
  assert.match(result(), /Up to date/);
  assert.equal(button(install), undefined);
  t.mock.timers.enable({apis: ['setTimeout']});
  rpc.check_update = () => new Promise(resolve => { finish = resolve; });
  await click(check);
  await act(async () => t.mock.timers.tick(36000));
  assert.match(result(), /Timed out/);
  assert.equal(button(check).disabled, false);
  await act(async () => finish({version: '0.4.0'}));
  assert.equal(button(install), undefined);
  await act(async () => tree.unmount());
});
