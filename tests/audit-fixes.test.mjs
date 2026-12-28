import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import {
  launchOption,
  mergeCustomLaunch,
  recordSteam,
  retrySteam,
} from "../src/steam.ts";

const require = createRequire(new URL("../package.json", import.meta.url));
const React = require("react");
const { act } = React;
const { create } = require("react-test-renderer");

test("mergeCustomLaunch safely merges env vars before %command% and rejects unsafe strings", () => {
  assert.equal(
    mergeCustomLaunch("MANGOHUD=1 %command% -windowed", launchOption),
    'WINEDLLOVERRIDES="dxgi=n,b" MANGOHUD=1 %command% -windowed',
  );
  assert.equal(mergeCustomLaunch("MANGOHUD=1 %command% && echo hi", launchOption), null);
  assert.equal(mergeCustomLaunch(launchOption, launchOption), null);
  assert.equal(mergeCustomLaunch('WINEDLLOVERRIDES="d3d11=n" %command%', launchOption), null);
  assert.equal(mergeCustomLaunch("-windowed", launchOption), null);
});

test("BUG-11: retrySteam clears launch options for removed outside non-Steam shortcut", async () => {
  let options = launchOption;
  const writes = [];
  const store = new Map([
    ["dnr.launch.shortcut-7-3300000000", launchOption],
    ["dnr.launch.shortcut-7-3300000000.account", "7"],
  ]);
  globalThis.localStorage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
    removeItem: (k) => store.delete(k),
  };
  globalThis.window = { App: { GetCurrentUser: () => ({ strSteamID: "76561197960265735" }) } };
  globalThis.SteamClient = {
    Apps: {
      RegisterForAppDetails(id, cb) {
        assert.equal(id, 3300000000);
        cb({ strLaunchOptions: options });
        return { unregister() {} };
      },
      SetShortcutLaunchOptions(id, val) {
        writes.push([id, val]);
        options = val;
      },
    },
  };
  const receipt = recordSteam("shortcut-7-3300000000", false, "", "pending", true);
  // Outside game is already removed from games list, so `game` is undefined.
  const msg = await retrySteam(receipt, undefined);
  assert.match(msg, /restored/);
  assert.deepEqual(writes, [[3300000000, ""]]);
});

test("Full UI verification: Game running No, presets, Undo, SectionToggle, PanelSection nesting, conflicts, Steam merge, cancel, BUG-05 recovery", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const reactErrors = [];
  const origError = console.error;
  console.error = (...args) => {
    const msg = args.map(String).join(" ");
    if (!msg.includes("react-test-renderer is deprecated") && !msg.includes("ExperimentalWarning: Type Stripping")) {
      reactErrors.push(msg);
    }
  };
  t.after(() => {
    console.error = origError;
  });

  let settings = { Model: "CC_SMALL_FP8", Style: "0", NeuralUplift: "1", Intensity: "1" };
  let rev = 1;
  let cancelCalled = false;
  let failGetStatus = false;
  let saveTimeout = false;
  let external = undefined;
  let legacy = undefined;
  let job = null;
  let steamOpts = "MANGOHUD=1 %command% -dx12";
  const presetsStore = {};
  const rpc = {
    list_games: () => ({ games: [{ appid: "42", name: "ClosedGame", install_dir: "/g", managed: true }] }),
    engine_status: () => ({
      current: "0.1.2-alpha-hotfix",
      engines: ["0.1.2-alpha-hotfix"],
      version: "0.9.2",
      free: 2 * 1024 ** 3, // Low space (< 6 GiB) to test warning
      engineSizes: { "0.1.2-alpha-hotfix": 232_000_000 },
      modelSize: 185_000_000,
      gpu: { status: "amd-other", devices: ["0x1002:0x163f"] },
      job,
    }),
    get_status: () => {
      if (failGetStatus) throw new Error("manifest unreadable");
      return {
        revision: String(rev),
        manifest: {
          exe: "/g/game.exe",
          mode: "ReShade",
          request: "Auto",
          engine: "0.1.2-alpha-hotfix",
          layers: false,
          launch: launchOption,
          backup: "/data/backups/42/b1",
        },
        renodxDisabled: true,
        free: 50 * 1024 ** 3,
        scanMs: 4,
        external,
        legacy,
        settings: { ...settings },
        targets: [{ exe: "/g/game.exe", architecture: "x86_64", automatic: "ReShade", hint: "" }],
      };
    },
    file_plan: () => ({
      dataFree: 100 * 1024 ** 2,
      shared: false,
      token: "a".repeat(64),
      code: "conflict",
      conflicts: { "dxgi.dll": "1234567890abcdef".repeat(4) },
      size: 600 * 1024 ** 2,
      free: 200 * 1024 ** 2,
      backupSize: 10 * 1024 ** 2,
      launch: launchOption,
    }),
    runtime_status: () => ({ reason: "no-exe" }),
    live_status: () => null,
    get_presets: () => ({ ...presetsStore }),
    save_preset: (_id, slot, name, values) => {
      presetsStore[slot] = { name, values };
      return { ...presetsStore };
    },
    delete_preset: (_id, slot) => {
      delete presetsStore[slot];
      return { ...presetsStore };
    },
    save_settings: async (_id, patch) => {
      if (saveTimeout) return new Promise(() => {});
      settings = { ...settings, ...patch };
      rev++;
      return { running: false, result: { settings: { ...settings }, revision: String(rev) } };
    },
    operation_status: () => ({ running: false, result: { settings: { ...settings }, revision: String(rev) } }),
    start_engine: () => (job = { id: "job-cancel", running: true, stage: "Downloading", percent: 15 }),
    engine_job: () => job,
    cancel_engine: () => {
      cancelCalled = true;
      job = { id: "job-cancel", running: false, message: "Installation cancelled." };
      return { cancelling: true };
    },
    get_steam_launch: () => null,
    set_steam_launch: () => true,
  };
  const api = {
    _version: 2,
    callable:
      (name) =>
      async (...args) =>
        rpc[name](...args),
    useQuickAccessVisible: () => true,
    toaster: { toast() {} },
  };
  const store = new Map();
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: { connect: () => api },
  };
  globalThis.SteamClient = {
    Apps: {
      RegisterForAppDetails(_id, cb) {
        cb({ strLaunchOptions: steamOpts });
        return { unregister() {} };
      },
      SetAppLaunchOptions(_id, val) {
        steamOpts = val;
      },
    },
  };
  globalThis.localStorage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
    removeItem: (k) => store.delete(k),
  };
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
  const json = () => JSON.stringify(tree.toJSON());
  const field = (label) => tree.root.findByProps({ label }).props;
  const buttonNode = (text) => tree.root.findAllByType("button").find((n) => n.children.join("") === text);
  const click = (text) =>
    act(async () => {
      const btn = buttonNode(text);
      assert.ok(btn && !btn.props.disabled, `Button not clickable: ${text}`);
      btn.props.onClick();
    });
  const verifyLayoutInvariants = () => {
    // Every button/control must live inside a PanelSection (no orphan PanelSectionRow).
    const topNodes = Array.isArray(tree.toJSON()) ? tree.toJSON() : [tree.toJSON()];
    for (const node of topNodes.filter(Boolean)) {
      assert.equal(node.type, "section", `Top-level node must be PanelSection, got ${node.type}`);
    }
    // Every div must have overflowWrap: "anywhere" for narrow QAM panels.
    for (const div of tree.root.findAllByType("div")) {
      assert.equal(div.props.style?.overflowWrap, "anywhere");
    }
    // Every interactive control uses stacked vertical layout.
    for (const ctrl of tree.root.findAll((n) => ["button", "toggle", "slider", "dropdown"].includes(n.type))) {
      assert.equal(ctrl.props.layout, "below");
      assert.equal(ctrl.props.childrenContainerWidth, "max");
    }
  };

  await act(async () => field("Steam & non-Steam games").onChange({ data: "42" }));
  verifyLayoutInvariants();

  // BUG-08: Game running shows No (not Unknown).
  assert.match(json(), /Game running: No/);
  // BUG-14: RenoDX.Enabled = 0 warning shown.
  assert.match(json(), /RenoDX\.Enabled is 0/);
  // GPU warning shown on Game section.
  assert.match(json(), /Detected GPU may not be supported/);
  // SectionToggle shows collapsed state via description without breaking button label.
  assert.match(buttonNode("Profile & comparison").props.description, /Collapsed/);

  // Open Profile & comparison, verify description switches to Expanded, test one-click preset & Undo.
  await click("Profile & comparison");
  assert.match(buttonNode("Profile & comparison").props.description, /Expanded/);
  verifyLayoutInvariants();
  await click("Save to A · —");
  assert.ok(presetsStore.A && presetsStore.A.name.includes("Small FP8"));
  await act(async () => field("Intensity").onChange(0.5));
  await click(`Apply A · ${presetsStore.A.name}`);
  assert.equal(field("Intensity").value, 1);
  assert.match(json(), /Undo style \/ reset/);
  await click("Undo style / reset");
  assert.equal(field("Intensity").value, 0.5);
  await click("Delete A");
  assert.equal(presetsStore.A, undefined);

  // Open Connection & files: verify Steam custom merge preview + GiB formatting + short/full hash toggle.
  await click("Connection & files");
  assert.match(json(), /50\.0 GiB/);
  await click("Preview custom Steam merge");
  assert.match(json(), /WINEDLLOVERRIDES=\\"dxgi=n,b\\" MANGOHUD=1 %command% -dx12/);
  await click("Apply merged Steam options");
  assert.equal(steamOpts, 'WINEDLLOVERRIDES="dxgi=n,b" MANGOHUD=1 %command% -dx12');
  verifyLayoutInvariants();

  // External INI hash shortening & expansion toggle.
  external = { hash: "deadbeef12345678".repeat(4), changes: { "RenoDX.NRLocalTone": ["1", "0.4"] } };
  await act(async () => field("Steam & non-Steam games").onChange({ data: "42" }));
  assert.match(json(), /deadbeef12…345678/);
  await click("Show full SHA-256");
  assert.match(json(), new RegExp("deadbeef12345678".repeat(4)));
  external = undefined;
  await act(async () => field("Steam & non-Steam games").onChange({ data: "42" }));

  // Maintenance panel: low space warning, real engine size, start & cancel engine job.
  await click("Maintenance");
  assert.match(json(), /2\.0 GiB/);
  assert.match(json(), /Low free space/);
  assert.match(json(), /~232 MB/);
  await click("Advanced · choose version");
  await click("Install latest");
  assert.ok(buttonNode("Cancel installation"));
  await click("Cancel installation");
  assert.equal(cancelCalled, true);
  await act(async () => t.mock.timers.tick(650));
  assert.match(json(), /Installation cancelled/);
  verifyLayoutInvariants();

  // BUG-05: Even if getStatus fails all retries after a save timeout, mutate() terminates and unblocks UI.
  saveTimeout = true;
  failGetStatus = true;
  await act(async () => {
    field("Intensity").onChange(0.8);
  });
  await act(async () => t.mock.timers.tick(15005));
  for (let i = 0; i < 10; i++) {
    await act(async () => t.mock.timers.tick(2000));
  }
  assert.equal(field("Intensity").disabled, false);

  await act(async () => tree.unmount());
  assert.deepEqual(reactErrors, [], `Unexpected React errors: ${reactErrors.join("\n")}`);
});

test("Russian locale (ru-RU) UI verification: labels, statuses, localized backend messages and layout", async (t) => {
  const prevNav = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", { value: { language: "ru-RU" }, configurable: true });
  t.after(() => {
    if (prevNav) Object.defineProperty(globalThis, "navigator", prevNav);
  });
  const reactErrors = [];
  const origError = console.error;
  console.error = (...args) => {
    const msg = args.map(String).join(" ");
    if (!msg.includes("react-test-renderer is deprecated") && !msg.includes("ExperimentalWarning: Type Stripping")) {
      reactErrors.push(msg);
    }
  };
  t.after(() => {
    console.error = origError;
  });

  const rpc = {
    list_games: () => ({ games: [{ appid: "42", name: "Игра", install_dir: "/g", managed: true }] }),
    engine_status: () => ({
      current: "0.1.2-alpha-hotfix",
      engines: ["0.1.2-alpha-hotfix"],
      version: "0.9.2",
      free: 12 * 1024 ** 3,
      engineSizes: { "0.1.2-alpha-hotfix": 232_000_000 },
      gpu: { status: "rdna4" },
    }),
    get_status: () => ({
      revision: "1",
      manifest: {
        exe: "/g/game.exe",
        mode: "OptiScaler",
        request: "Auto",
        engine: "0.1.2-alpha-hotfix",
        layers: false,
        launch: launchOption,
      },
      settings: { Model: "CC_SMALL_FP8", Style: "0", NeuralUplift: "1", Intensity: "1" },
      targets: [{ exe: "/g/game.exe", architecture: "x86_64", automatic: "OptiScaler", hint: "nvngx_dlss.dll" }],
    }),
    runtime_status: () => ({ reason: "no-exe" }),
    live_status: () => null,
    get_presets: () => ({}),
    get_steam_launch: () => null,
    set_steam_launch: () => true,
  };
  const api = {
    _version: 2,
    callable:
      (name) =>
      async (...args) =>
        rpc[name](...args),
    useQuickAccessVisible: () => true,
    toaster: { toast() {} },
  };
  globalThis.window = {
    __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: { connect: () => api },
  };
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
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
  const plugin = (await import("../dist/index.js?locale=ru")).default();
  let tree;
  await act(async () => {
    tree = create(plugin.content);
  });
  const json = () => JSON.stringify(tree.toJSON());
  const field = (label) => tree.root.findByProps({ label }).props;
  const click = (text) =>
    act(async () => {
      const btn = tree.root.findAllByType("button").find((n) => n.children.join("") === text);
      assert.ok(btn && !btn.props.disabled, `RU button missing: ${text}`);
      btn.props.onClick();
    });

  await act(async () => field("Игры Steam и сторонние").onChange({ data: "42" }));
  assert.match(json(), /Игра запущена: Нет/);
  assert.match(json(), /Нейрорендеринг/);
  assert.match(json(), /Интенсивность/);
  await click("Профиль и сравнение");
  assert.match(json(), /Профиль игры/);
  assert.match(json(), /Сохранить в A/);
  await click("Подключение и файлы");
  assert.match(json(), /Подключение/);
  assert.match(json(), /Предпросмотр слияния с опциями Steam/);
  await click("Обслуживание");
  assert.match(json(), /Обновление плагина/);
  for (const div of tree.root.findAllByType("div")) {
    assert.equal(div.props.style?.overflowWrap, "anywhere");
  }
  await act(async () => tree.unmount());
  assert.deepEqual(reactErrors, [], `Unexpected RU React errors: ${reactErrors.join("\n")}`);
});
