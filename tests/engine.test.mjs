// Decky Loader's PluginView gates the content on visibility || alwaysRender.
// A native popup can outlive that content, including its onChange callback.
import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import * as jsx from 'react/jsx-runtime';
import { create } from 'react-test-renderer';

test('Engine: popup teardown, delayed selection, remount at 1%, failure and retry', async t => {
  const version = '0.1.2-alpha-hotfix';
  let job, current = '';
  const calls = [];
  const rpc = {
    list_games: () => ({games: []}),
    engine_status: () => ({current, engines: [version], job, version: '0.5.1'}),
    start_engine: (...args) => {
      calls.push(args);
      return job = {id: String(calls.length), running: true, stage: 'Checking GitHub', percent: 1};
    },
    engine_job: () => job,
  };
  const api = {_version: 2, callable: name => async (...args) => rpc[name](...args)};
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {connect: () => api},
  };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = jsx;
  globalThis.DFL = {staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row',
    ButtonItem: 'button', DropdownItem: 'dropdown'};
  const plugin = (await import('../dist/index.js')).default();
  t.mock.timers.enable({apis: ['setTimeout']});
  let tree;
  await act(async () => { tree = create(plugin.content); });
  const show = (visible, active = true) => act(async () => {
    tree.update(active && (visible || plugin.alwaysRender) ? plugin.content : null);
  });
  const close = async () => { await show(false, false); assert.equal(tree.toJSON(), null); };
  const dropdown = () => tree.root.findByType('dropdown').props;
  const button = name => tree.root.findAllByType('button').find(n => n.children.join('') === name)?.props;
  const note = () => tree.root.findByProps({title: 'DLSSNR-AMD'}).findAllByType('div').map(n => n.children.join('')).join(' ');
  const click = name => act(async () => {
    const item = button(name);
    assert.ok(item && !item.disabled, name);
    item.onClick();
  });
  const tick = () => act(async () => t.mock.timers.tick(650));
  const install = `Install ${version}`;
  await click('Advanced · choose version');
  const popup = dropdown();
  await show(false);
  assert.equal(dropdown().selectedOption, 'latest');
  await close();
  await act(async () => popup.onChange(popup.rgOptions.find(o => o.data === version)));
  await show(true);
  assert.equal(dropdown().selectedOption, version);
  assert.ok(button(install));
  assert.equal(button('Install latest'), undefined);
  await close();
  await show(true);
  assert.equal(dropdown().selectedOption, version);
  assert.deepEqual(calls, []);
  await click(install);
  assert.deepEqual(calls, [[version, '', '']]);
  assert.match(note(), /1%.*Checking/);
  await close();
  await show(true);
  assert.equal(button(install).disabled, true);
  assert.match(note(), /1%.*Checking/);
  job = {id: job.id, running: false, message: 'Install failed · GitLab: connection refused'};
  await tick();
  assert.match(note(), /Install failed.*connection refused/);
  await close();
  await show(true);
  assert.match(note(), /Install failed.*connection refused/);
  assert.equal(dropdown().selectedOption, version);
  await click(install);
  assert.equal(calls.length, 2);
  await close();
  current = version;
  job = {id: job.id, running: false, current, message: 'Engine and models ready.'};
  await show(true);
  assert.match(note(), /models installed.*models ready/);
  assert.equal(button(install), undefined);
  // Replaying the previous success must not erase a fresh draft.
  await click('Advanced · choose version');
  const next = dropdown();
  await close();
  await show(true);
  await act(async () => next.onChange(next.rgOptions[1]));
  await close();
  await show(true);
  assert.equal(dropdown().selectedOption, version);
  rpc.start_engine = () => { throw new Error(''); };
  await click(install);
  assert.match(note(), /Preparing.*Error/);
  assert.equal(button(install).disabled, false);
  await act(async () => tree.unmount());
});
