// Decky Loader's PluginView gates the content on visibility || alwaysRender.
// A native popup can outlive that content, including its onChange callback.
import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import * as jsx from 'react/jsx-runtime';
import { create } from 'react-test-renderer';

test('QAM: engine recovery and separate plugin update status', async t => {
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
  const disabled = [];
  globalThis.DFL = {staticClasses: {}, PanelSection: 'section', PanelSectionRow: 'row', ToggleField: 'ToggleField',
    ButtonItem: 'button', DropdownItem: props => {
      disabled.push(props.disabled);
      return React.createElement('dropdown', props);
    }};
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
  const note = (title = 'DLSSNR-AMD') => tree.root.findByProps({title}).findAllByType('div').map(n => n.children.join('')).join(' ');
  const updates = () => note('Plugin updates · 0.5.1');
  const click = name => act(async () => {
    const item = button(name);
    assert.ok(item && !item.disabled, name);
    item.onClick();
  });
  const tick = () => act(async () => t.mock.timers.tick(650));
  const install = `Install ${version}`;

  await t.test('Engine progress and plugin check, download and errors stay in their own sections', async () => {
    // An engine job must not replace the plugin prompt, even after a remount.
    const prompt = updates();
    assert.match(prompt, /Check for a newer plugin/);
    await click('Install latest');
    assert.deepEqual(calls, [['latest', '', '']]);
    assert.equal(updates(), prompt);
    job = {...job, stage: 'Extracting Small & Silver locally', percent: 21};
    await tick();
    assert.match(note(), /21% · Extracting Small & Silver/);
    assert.equal(updates(), prompt);
    assert.doesNotMatch(note('Game'), /Extracting/);
    await close();
    await show(true);
    assert.match(note(), /21% · Extracting/);
    assert.equal(updates(), prompt);
    job = {id: job.id, running: false, message: 'Install failed · offline'};
    await tick();
    assert.match(note(), /Install failed · offline/);
    assert.equal(updates(), prompt);

    // Plugin activity must not overwrite the last engine result or game status.
    const engineResult = note(), gameResult = note('Game');
    const check = Promise.withResolvers();
    rpc.check_update = () => check.promise;
    await click('Check GitHub for updates');
    assert.match(updates(), /Checking GitHub/);
    await act(async () => check.reject(new Error('offline')));
    assert.match(updates(), /GitHub check failed: offline/);
    rpc.check_update = () => ({version: '0.5.2'});
    await click('Check GitHub for updates');
    assert.match(updates(), /Version 0.5.2 available/);
    const download = Promise.withResolvers();
    rpc.prepare_update = () => download.promise;
    await click('Update plugin · 0.5.2');
    assert.match(updates(), /Downloading and verifying plugin/);
    assert.equal(button('Install latest').disabled, true);
    assert.equal(note(), engineResult);
    assert.equal(note('Game'), gameResult);
    await act(async () => download.reject(new Error('interrupted')));
    assert.match(updates(), /Update failed: interrupted/);
    assert.equal(button('Install latest').disabled, false);
  });

  await close();
  job = undefined;
  calls.length = 0;
  await show(true);
  await t.test('Popup teardown, delayed selection, remount at 1%, failure and retry', async () => {
    await click('Advanced · choose version');
    const popup = dropdown();
    await show(false);
    assert.equal(dropdown().selectedOption, 'latest');
    await close();
    await act(async () => popup.onChange(popup.rgOptions.find(o => o.data === version)));
    disabled.length = 0;
    await show(true);
    // Disabling an already focused dropdown on mount drops keyboard focus.
    assert.equal(disabled[0], true);
    assert.equal(disabled.at(-1), false);
    assert.ok(!disabled.slice(disabled.indexOf(false)).includes(true));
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
  });

  await act(async () => tree.unmount());
});