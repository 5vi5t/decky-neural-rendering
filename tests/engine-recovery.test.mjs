// Exercise the compiled QAM if the first engine start RPC never reaches the backend.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(new URL('../package.json', import.meta.url));
const React = require('react');
const { create } = require('react-test-renderer');
const { act } = React;

test('lost first installation request allows recovery without a reload', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let visible = true, attempts = 0, polls = 0, statusReads = 0, job = null;
  const rpc = {
    list_games: () => ({ games: [] }),
    start_engine: () => {
      attempts++;
      // First request lost; second one accepted but its reply lost.
      if (attempts === 2) job = { id: 'real', running: true, stage: 'Downloading', percent: 9 };
      return new Promise(() => {});
    },
    engine_job: () => {
      if (++polls <= 6) throw Error('offline');
      if (attempts === 3) return null;
      return job;
    },
    engine_status: () => {
      statusReads++;
      if (attempts === 3) job = { id: 'late', running: true, stage: 'Delayed job', percent: 5 };
      return { version: '0.9.1', home: '/', current: '', job, engines: [] };
    },
  };
  const api = { _version: 2, callable: (name) => async (...args) => rpc[name](...args),
    useQuickAccessVisible: () => visible, toaster: { toast() {} } };
  globalThis.window = { __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: { connect: () => api } };
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = require('react/jsx-runtime');
  globalThis.DFL = { Router: { RunningApps: [] }, staticClasses: {},
    PanelSection: 'section', PanelSectionRow: 'row', ButtonItem: 'button',
    TextField: 'input', SliderField: 'slider', ToggleField: 'toggle', DropdownItem: 'dropdown' };
  const plugin = (await import('../dist/index.js')).default();
  let tree;
  await act(async () => { tree = create(plugin.content); });
  const button = (text) => tree.root.findAllByType('button').find((n) => n.children.join('') === text)?.props;
  assert.equal(button('Install latest').disabled, false);
  await act(async () => { button('Install latest').onClick(); });
  await act(async () => t.mock.timers.tick(15005));
  assert.match(JSON.stringify(tree.toJSON()), /Result unknown/);
  await act(async () => { visible = false; tree.update(React.cloneElement(plugin.content)); });
  await act(async () => { visible = true; tree.update(React.cloneElement(plugin.content)); });
  const tick = () => act(async () => t.mock.timers.tick(601));
  for (let i = 0; i < 6; i++) await tick();
  assert.equal(button('Install latest').disabled, true, 'network failure cannot prove absence');
  for (let i = 0; i < 10; i++) await tick();
  const disabled = button('Install latest').disabled;
  const shownUnknown = /Result unknown/.test(JSON.stringify(tree.toJSON()));
  assert.equal(attempts, 1, 'no automatic retry');
  assert.ok(statusReads >= 2 && polls > 6);
  assert.equal(disabled, false);
  assert.equal(shownUnknown, false);
  assert.match(JSON.stringify(tree.toJSON()), /No installation job/);

  await act(async () => { button('Install latest').onClick(); });
  await act(async () => t.mock.timers.tick(15005));
  await tick();
  assert.match(JSON.stringify(tree.toJSON()), /Downloading/);
  assert.equal(button('Install latest').disabled, true);
  job = { id: 'real', running: false, message: 'Install failed: no space' };
  await tick();
  assert.match(JSON.stringify(tree.toJSON()), /no space/);
  assert.equal(button('Install latest').disabled, false);
  assert.equal(attempts, 2);

  // The job can also appear between the last empty poll and status confirmation.
  await act(async () => { button('Install latest').onClick(); });
  await act(async () => t.mock.timers.tick(15005));
  for (let i = 0; i < 5; i++) await tick();
  assert.match(JSON.stringify(tree.toJSON()), /Delayed job/);
  assert.equal(button('Install latest').disabled, true);
  assert.equal(attempts, 3);
  await act(async () => tree.unmount());
});
