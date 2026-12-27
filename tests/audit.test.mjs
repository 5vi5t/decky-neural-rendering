// Compiled plugin, local QAM test host (analogous to tests/running.test.mjs).
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(new URL("../package.json", import.meta.url));
const React = require("react"),
  { act } = React,
  { create } = require("react-test-renderer");
const schema = require("./settings.json");
const defaults = Object.fromEntries(Object.entries(schema).map(([k, s]) => [k, s.start]));
const models = schema.Model.options;
const expanded = { ...defaults, Model: models[3], Style: "2", MatchLocalDetail: "0" };
test("B: profile visibility, late save and install status loss", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let receipt,
    revision = 1,
    job,
    op,
    writes = 0;
  let visible = true,
    settings = { ...defaults },
    layers = false,
    late = false,
    resolve,
    checks = 0;
  const game = { appid: "42", name: "Test", install_dir: "/game" },
    target = { exe: "/game/test.exe", architecture: "x86_64", automatic: "ReShade", hint: "" };
  const rpc = {
    list_games: () => ({ games: [game] }),
    engine_status: () => ({ current: "fixed", engines: ["fixed"], version: "0.9.0", job }),
    get_status: () => ({
      revision: String(revision),
      manifest: { exe: target.exe, mode: "ReShade", request: "Auto", engine: "fixed", layers, launch: "options" },
      settings: { ...settings },
      targets: [target],
    }),
    runtime_status: () => ({ reason: "no-log" }),
    live_status: () => null,
    save_settings: async (id, patch, key, rev) => {
      writes++;
      op = key;
      assert.equal(id, "42");
      assert.equal(rev, String(revision));
      Object.assign(settings, patch);
      revision++;
      if (late) await new Promise((r) => (resolve = r));
      return { running: false, result: { settings: { ...settings }, revision: String(revision) } };
    },
    operation_status: (key) => {
      assert.equal(key, op);
      return receipt || { running: true };
    },
    start_engine: () => (job = { id: "J", running: true, stage: "start", percent: 1 }),
    engine_job: () => {
      checks++;
      if (checks === 1) throw Error("offline");
      return job;
    },
  };
  const api = {
    _version: 2,
    callable:
      (name) =>
      async (...args) =>
        rpc[name](...args),
    useQuickAccessVisible: () => visible,
    toaster: { toast() {} },
  };
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: { connect: () => api },
  };
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.SP_REACT = React;
  globalThis.SP_JSX = require("react/jsx-runtime");
  globalThis.DFL = {
    Router: { RunningApps: [] },
    staticClasses: {},
    PanelSection: "section",
    PanelSectionRow: "row",
    ButtonItem: "button",
    TextField: "input",
    SliderField: "slider",
    ToggleField: "toggle",
    DropdownItem: "dropdown",
  };
  const plugin = (await import("../dist/index.js")).default();
  let tree;
  await act(async () => {
    tree = create(plugin.content);
  });
  const field = (l) => tree.root.findByProps({ label: l }).props;
  const choose = () => act(async () => field("Steam & non-Steam games").onChange({ data: "42" }));
  const click = (text) =>
    act(async () => {
      const b = tree.root.findAllByType("button").find((n) => n.children.join("") === text);
      assert.ok(b && !b.props.disabled);
      b.props.onClick();
    });
  const show = (flag) =>
    act(async () => {
      visible = flag;
      tree.update(React.cloneElement(plugin.content));
    });
  const json = () => JSON.stringify(tree.toJSON());
  const info = () =>
    tree.root
      .findAll(
        (n) =>
          ["slider", "dropdown", "toggle"].includes(n.type) &&
          Object.values(schema).some((s) => s.en === n.props.label),
      )
      .map(({ type, props: p }) => ({
        type,
        label: p.label,
        min: p.min,
        max: p.max,
        step: p.step,
        options: p.rgOptions,
        value: p.value ?? p.checked ?? p.selectedOption,
      }));
  await choose();
  assert.deepEqual(
    info().map((o) => o.label),
    ["Neural rendering", "Intensity"],
  );
  assert.doesNotMatch(json(), /Remove from this game|Install latest|Reset profile/);
  await click("Profile & comparison");
  const basic = info();
  assert.equal(basic.length, 13);
  settings = { ...expanded };
  layers = true;
  await choose();
  const full = info();
  assert.equal(full.length, Object.keys(defaults).length);
  assert.equal(field("Model resolution").min, 0.35);
  assert.equal(field("Model Quality").rgOptions.length, 4);
  settings.Model = models[1];
  await choose();
  assert.equal(field("Model Quality").rgOptions.length, 3);
  layers = false;
  await choose();
  assert.ok(!info().some((n) => n.label === "Model Quality"));
  console.log("B1 default, expanded, fixed expanded:", basic.length, full.length, info().length);
  assert.deepEqual(
    full.map((o) => o.label).sort(),
    Object.values(schema)
      .map((s) => s.en)
      .sort(),
  );
  await click("Reset profile");
  assert.match(json(), /Reset turns NR ON/);
  await click("Cancel");
  await click("Connection & files");
  await click("Remove from this game");
  assert.match(json(), /Confirm removal/);
  await click("Cancel");
  await click("Connection & files");
  late = true;
  await act(async () => {
    field("Intensity").onChange(0.65);
  });
  await act(async () => t.mock.timers.tick(15001));
  assert.match(json(), /Result unknown/);
  assert.equal(field("Intensity").disabled, true);
  assert.equal(field("Intensity").value, 0.65);
  await show(false);
  await show(true);
  assert.equal(field("Intensity").disabled, true);
  receipt = { running: false, result: { settings: { ...settings }, revision: String(revision) } };
  await act(async () => t.mock.timers.tick(1300));
  assert.equal(field("Intensity").value, 0.65);
  assert.equal(field("Intensity").disabled, false);
  assert.equal(writes, 1);
  await act(async () => resolve());
  assert.equal(field("Intensity").value, 0.65);
  late = false;
  await act(async () => field("Intensity").onChange(0.9));
  assert.equal(writes, 2);
  await click("Maintenance");
  await click("Advanced · choose version");
  await click("Install latest");
  await act(async () => t.mock.timers.tick(601));
  assert.match(json(), /Result unknown/);
  assert.equal(field("Intensity").disabled, true);
  await show(false);
  await show(true);
  await act(async () => t.mock.timers.tick(601));
  assert.ok(checks >= 2);
  assert.equal(field("Intensity").disabled, true);
  job = { id: "J", running: false, current: "fixed", message: "Done" };
  await act(async () => t.mock.timers.tick(601));
  assert.equal(field("Intensity").disabled, false);
  await act(async () => tree.unmount());
});
