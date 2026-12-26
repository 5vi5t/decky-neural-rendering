import { Router, ButtonItem, DropdownItem, PanelSection, PanelSectionRow as Row, SliderField, ToggleField, staticClasses } from "@decky/ui";
import { callable, definePlugin, FileSelectionType, openFilePicker, toaster, useQuickAccessVisible } from "@decky/api";
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { FaWandMagicSparkles } from "react-icons/fa6";
import { reconnect, configureLaunch, promptUpdate, runningGame, runningIds, visibleGames, type Game, type Update } from "./steam";

const title = "Decky Neural Rendering";
const models = {
  CC_SMALL_FP8: "Small FP8", CC_SMALL_FP8_OPTIMIZED: "Small FP8 Optimized",
  CC_SILVER_AARDWOLD: "Silver Aardwold", CC_SILVER_AARDWOLD_OPTIMIZED: "Silver Aardwold Optimized"
};
type Settings = Record<string, string>;
type Target = { label?: string; exe: string; architecture: string; automatic: string; hint: string };
type Job = { id: string; running: true; stage: string; percent: number }
  | { id: string; running: false; current?: string; message: string };
type Engine = { job?: Job | null; current: string; home: string; version: string; engines: string[] };
type Status = { targets?: Target[]; settings: Settings; missing?: number;
  manifest?: { request?: string; exe: string; mode: string; architecture: string; engine: string; layers: boolean; launch: string } };
type Release = { message?: string; version?: string; layers?: boolean; url?: string };
type Installed = { message: string; launch: string };
const listGames = callable<[], {games: Game[]}>("list_games");
const engineStatus = callable<[], Engine>("engine_status");
const startEngine = callable<[string, string, string], Job>("start_engine");
const engineJob = callable<[], Job | null>("engine_job");
const launchFor = callable<[string, string, string, string], string>("launch_for");
const attachGame = callable<[string, string, string, boolean, string, string?], Installed>("attach_game");
const remove = callable<[string], { message: string; preserved: string[] }>("remove");
const pickExe = callable<[string, string], Status>("pick_exe");
const getStatus = callable<[string], Status>("get_status");
type Live = { requested: string; state: "confirmed" | "override" | "no-log" | "unconfirmed" | "unchanged" };
const liveStatus = callable<[string], Live | null>("live_status");
const saveSettings = callable<[string, Settings], { settings: Settings }>("save_settings");
const resetProfile = callable<[string], { settings: Settings }>("reset_profile");
const checkUpdate = callable<[], Release>("check_update");
const prepareUpdate = callable<[string], Update>("prepare_update");
const checkEngine = callable<[], Release>("check_engine");
const progress = callable<[], { stage?: string; percent: number }>("progress");

// Decky defaults to an inline item with a minimum-width control. Keep help
// outside Field's child column, including very long paths and launch options.
const stacked = { layout: "below", childrenContainerWidth: "max" } as const;
function Note({ children }: { children: ReactNode }) {
  return <Row><div style={{ width: "100%", minWidth: 0, overflowWrap: "anywhere", fontSize: "14px", padding: "6px 0" }}>
    {children}
  </div></Row>;
}

// Decky's RPC can remain pending across disconnects. Time out each step
// separately so a late download cannot open an unexpected install prompt.
async function within<T>(request: Promise<T>, seconds: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("Timed out. Check your connection and retry.")), seconds * 1000);
  });
  try { return await Promise.race([request, deadline]); }
  finally { clearTimeout(timer!); }
}

// Steam can close the QAM before delivering a dropdown/picker callback.
// Keep the draft in this plugin session, not in the disappearing component.
const defaults = { advanced: false, engine: "latest", local: "" };
let draft = { ...defaults, versions: [] as string[], completed: "" };
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
function changeDraft(changes: Partial<typeof draft>) {
  draft = { ...draft, ...changes };
  listeners.forEach(listener => listener());
}
function reason(e: unknown) {
  return (e instanceof Error ? e.message || e.name : typeof e === "string" ? e : "").trim() || "No response from Decky.";
}

const autoKey = "dnr.autoSelect";
function autoDefault() {
  try { return localStorage.getItem(autoKey) !== "0"; } catch { return true; }
}
const useVisible = useQuickAccessVisible ?? (() => true);

type Sample = {
  game?: boolean; host?: boolean; initialized?: boolean | null; active?: boolean | null;
  model?: keyof typeof models | null; reason: string; other?: string; candidate?: string;
};
const inspectGame = callable<[string], Sample>("runtime_status");
const explanations: Record<string, string> = {
  "no-exe": "Steam sees the app, not necessarily this EXE. Check Binaries/Win64/…-Shipping.exe or process permissions.",
  ambiguous: "Multiple copies of the game. Keep one open to check its session.",
  "no-host": "Local dxgi.dll not seen. Check the EXE and Proton options below, then restart.",
  "no-addon": "Proxy loaded; NR plug-in not seen yet. Enter gameplay and check the host menu.",
  changed: "Loaded file differs from the installed copy. Check for another mod.",
  "no-log": "No matching session in dlssnr-amd.log. Check logging and resume play.",
  waiting: "Waiting for a runtime report. Resume gameplay for 15 seconds, then reopen.",
  inactive: "Last report: off or bypassed. Check the in-game feed and NR switch.",
  report: "Recent engine report, not a check of the final image.",
  error: "Runtime check unavailable. Retrying…"
};

function Session({ appid, installed }: { appid: string; installed?: Status["manifest"] }) {
  const [sample, setSample] = useState<Sample>();
  const [steam, setSteam] = useState<boolean>();
  useEffect(() => {
    let closed = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      let result: Sample | undefined;
      try { if (installed) result = await within(inspectGame(appid), 5); }
      catch { result = { reason: "error" }; }
      if (closed) return;
      const id = Number(appid.split("-").pop());
      const running = runningIds(Router).ids.has(id);
      let known = false;
      try { known = Array.isArray(Router?.RunningApps); } catch { /* Older Steam */ }
      setSteam(running || known ? running : undefined);
      setSample(result);
      timer = setTimeout(poll, 3000);
    }
    void poll();
    return () => { closed = true; clearTimeout(timer); };
  }, [appid, installed]);
  const stopped = steam === false && !sample?.game && sample?.reason === "no-exe";
  const state = (value?: boolean | null) => value ? "Yes" : value === false || stopped ? "No" : "Unknown";
  const game = sample?.game ? "Yes · EXE" : steam ? "Yes · Steam" : state(steam);
  return <Note>
    <strong>{`Game running: ${game}`}</strong>
    {installed && <>
      <br />{`${installed.mode} loaded: ${state(sample?.host)}`}
      <br />{`DLSSNR-AMD initialized: ${state(sample?.initialized)}`}
      <br /><strong>{`Neural Rendering active: ${state(sample?.active)}`}</strong>
      <br />{`Runtime model: ${sample?.model ? models[sample.model] : stopped ? "—" : "Unknown"}`}
      <br /><small>{sample?.other ? `Different EXE running: ${sample.other}. The connected EXE may be a launcher. Close the game, select that Game executable below and press Apply changes.` :
        stopped ? "Start the game to check this installation." : !sample ? "Checking session…" :
        sample.reason === "no-exe" && !steam ? "Game EXE not detected." : explanations[sample.reason]}</small>
      {sample?.candidate && <><br /><small>{`Also on disk (not confirmed running): ${sample.candidate}`}</small></>}
    </>}
  </Note>;
}

function Content() {
  const visible = useVisible();
  const [auto, setAuto] = useState(autoDefault);
  const opened = useRef(false);
  const [live, setLive] = useState("");
  const [runtime, setRuntime] = useState<Engine>({current: "", home: "", version: "", engines: []});
  const [games, setGames] = useState<Game[]>([]);
  const [libraryNote, setLibraryNote] = useState("Reading Steam library…");
  const [engineNote, setEngineNote] = useState("");
  const [globalAction, setGlobalAction] = useState(true);
  const [appid, setAppid] = useState("");
  const [exe, setExe] = useState("");
  const [mode, setMode] = useState("Auto");
  const { engine, advanced, local, versions } = useSyncExternalStore(subscribe, () => draft);
  const [job, setJob] = useState<Job>();
  const [replace, setReplace] = useState(false);
  const [status, setStatus] = useState<Status>();
  const [settings, setSettings] = useState<Settings>({});
  const [saving, setSaving] = useState(false);
  const [profileNote, setProfileNote] = useState("");
  const writes = useRef({ active: false, pending: {} as Settings });
  const [message, setMessage] = useState("");
  // Start disabled: taking focus and then disabling on mount drops it when a popup closes.
  const [activity, setActivity] = useState("Checking local files…");
  const [updating, setUpdating] = useState(false);
  const busy = !!(job?.running || activity || updating);
  const [release, setRelease] = useState<Release>({});
  const [checking, setChecking] = useState(false);
  const [updateMessage, setUpdateMessage] = useState("");
  const [upgrade, setUpgrade] = useState<Release>({});
  const game = games.find(g => g.appid === appid);
  const targets = status?.targets ?? [];
  const target = targets.find(t => t.exe === exe);
  const installed = status?.manifest;
  const blocked = busy || saving;
  const selected = mode === "Auto" ? target?.automatic : mode;
  const incompatible = selected === "OptiScaler" && target?.architecture === "x86";
  const changed = installed && (installed.exe !== exe || (installed.request ?? installed.mode) !== mode ||
    selected !== installed.mode || !!status?.missing);
  const showConnect = !!runtime.current && !!target && (!installed || changed || installed.engine !== runtime.current);
  const canAttach = showConnect && !blocked && !incompatible;

  function notify(text: string) {
    setMessage(text);
    toaster.toast({ title, body: text });
  }
  async function run(label: string, action: () => Promise<void>, track = false, global = false) {
    if (busy) return;
    setActivity(label); setGlobalAction(global);
    if (global) setEngineNote(""); else setMessage("");
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const info = await progress();
        if (active && info.stage) setActivity(`${info.percent}% · ${info.stage}`);
      } catch { /* Older Loader: keep the current activity label. */ }
      if (active) timer = setTimeout(poll, 600);
    };
    if (track) timer = setTimeout(poll, 350);
    try { await action(); } catch (e) {
      const error = `${label} ${reason(e)}`;
      if (global) setEngineNote(error); else notify(error);
    }
    finally { active = false; clearTimeout(timer!); setActivity(""); }
  }
  async function checkPlugin() {
    if (checking || busy) return;
    setChecking(true);
    setRelease({});
    setUpdateMessage("Checking GitHub…");
    try {
      const result = await within(checkUpdate(), 35);
      if (!result.version && !result.message) throw new Error("Empty release information.");
      setRelease(result);
      setUpdateMessage(result.version ? `Version ${result.version} available. Select Update plugin below.` : result.message!);
    } catch (e) {
      setUpdateMessage(`GitHub check failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally { setChecking(false); }
  }
  async function updatePlugin() {
    if (blocked || checking || !release.version) return;
    setUpdating(true);
    setUpdateMessage("Downloading and verifying plugin…");
    try {
      const update = await within(prepareUpdate(release.version), 100);
      setUpdateMessage("Requesting Decky confirmation…");
      await within(promptUpdate(update), 15);
      setUpdateMessage("Confirm the update in Decky. If cancelled, select Update plugin again.");
    } catch (e) {
      setUpdateMessage(`Update failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally { setUpdating(false); }
  }
  async function select(id: string) {
    setAppid(id); setStatus(undefined); setExe(""); setReplace(false);
    setMode("Auto"); setSettings({}); setProfileNote("");
    if (!id) return;
    const next = await within(getStatus(id), 30);
    const current = next.manifest;
    setStatus(next); setSettings(next.settings);
    setMode(current?.request ?? current?.mode ?? "Auto");
    setExe(current?.exe ?? next.targets?.find(t => t.label === "Recommended")?.exe ?? next.targets?.[0]?.exe ?? "");
  }
  async function refresh() {
    setLibraryNote("Reading Steam library…");
    try {
      const result = visibleGames((await within(listGames(), 30)).games);
      setGames(result);
      setLibraryNote(result.length ? "" : "No games found.");
      opened.current = false;
      if (appid && (!auto || !runningGame(result, Router))) {
        await select(result.some(g => g.appid === appid) ? appid : "");
      }
    } catch (e) { setLibraryNote(`Library unavailable: ${String(e)}`); }
  }
  function receive(next: Job | null) {
    if (!next?.id) throw new Error("Installation status unavailable. Reopen the plugin.");
    if (next.running) { setJob(next); return; }
    setJob(undefined);
    if (next.current && draft.completed !== next.id) {
      changeDraft({ ...defaults, completed: next.id });
      setRuntime(old => ({ ...old, current: next.current! }));
      setUpgrade({});
    }
    setEngineNote(next.message || "Installation ended without a result. Check local files.");
  }
  useEffect(() => {
    void refresh(); // Library errors and slow Steam scans must not gate the engine.
    let mounted = true;
    async function readLocal() {
      try {
        const status = await within(engineStatus(), 15);
        if (!mounted) return;
        setRuntime(status);
        changeDraft({ versions: status.engines });
        if (status.job) receive(status.job);
      } catch (e) {
        if (mounted) setEngineNote(`Local check failed: ${reason(e)}`);
      } finally {
        if (mounted) setActivity("");
      }
    }
    void readLocal();
    return () => { mounted = false; };
  }, []);
  useEffect(() => {
    if (!job?.running) return;
    let mounted = true;
    const timer = setTimeout(async () => {
      try {
        const next = await within(engineJob(), 15);
        if (mounted) receive(next);
      } catch (e) {
        if (mounted) {
          setJob(undefined);
          setEngineNote(`Status lost: ${reason(e)} Installation may still be running. Reopen the plugin.`);
        }
      }
    }, 600);
    return () => { mounted = false; clearTimeout(timer); };
  }, [job]);
  function installGlobal(expected = "") {
    void run("Preparing DLSSNR-AMD…", async () => {
      receive(await within(startEngine(expected ? "latest" : engine, local, expected), 15));
    }, false, true);
  }
  async function findEngine() {
    setUpgrade({});
    const next = await within(checkEngine(), 35);
    setUpgrade(next); setEngineNote(next.message || "Engine check returned no result.");
  }
  // alwaysRender keeps Content mounted when the QAM closes. Resolve once per
  // opening, not on every render: do not interrupt a save or a pending reconnection.
  useEffect(() => {
    if (!visible || !auto) { opened.current = false; return; }
    if (opened.current || !games.length || busy) return;
    opened.current = true;
    if (saving || changed) return;
    const id = runningGame(games, Router);
    if (id) void run("Reading running game…", () => select(id));
  }, [visible, auto, games, busy, saving, changed]);

  function running() {
    return runningIds(Router).ids.has(Number(appid.split("-").pop()));
  }
  // Giving focus back to the game can be necessary for it to present a
  // frame. Check again on reopen, even if the save outlived this component.
  useEffect(() => {
    setLive("");
    if (!visible || !installed || !running()) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const check = async (retry: boolean) => {
      try {
        const result = await within(liveStatus(appid), 5);
        if (cancelled || !result || result.requested !== status?.settings.NeuralUplift) return;
        const value = result.requested === "1" ? "ON" : "OFF";
        if (retry && (result.state === "unconfirmed" || result.state === "no-log")) {
          setLive(`Saved NR ${value}. Waiting for the engine…`);
          timer = setTimeout(() => void check(false), 2300);
          return;
        }
        const notes = {
          confirmed: `Engine confirmed NR ${value} switch. This does not verify image output.`,
          override: "In-game override detected. Check NR Control or F6, then switch again.",
          unchanged: `INI already ${value}. No switch expected. F6 can override this for the session.`,
          "no-log": "No engine log. Check game EXE and Steam launch options, then restart the game.",
          unconfirmed: "Switch not confirmed. Resume gameplay for a few seconds, then reopen. Check the game EXE and launch options."
        };
        setLive(notes[result.state]);
      } catch { if (!cancelled) setLive("Cannot check the engine log."); }
    };
    void check(true);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [visible, appid, status]);
  async function apply() {
    if (!canAttach) return;
    if (running()) return notify("Close the game, then try again.");
    if (installed && game) {
      const desired = await launchFor(appid, exe, mode, runtime.current);
      if (running()) return notify("Close the game, then try again.");
      const { result, launch } = await reconnect(game, installed.launch, desired, async () => {
        if (running()) throw new Error("Close the game, then try again.");
        return attachGame(appid, exe, mode, replace, runtime.current, desired);
      });
      notify(`${result.message} ${launch}`);
    } else {
      const result = await attachGame(appid, exe, mode, replace, runtime.current);
      notify(`${result.message} ${await configureLaunch(appid, true, result.launch, game)}`);
    }
    await select(appid);
  }
  async function chooseExe() {
    const file = await openFilePicker(FileSelectionType.FILE, game?.install_dir || runtime.home, true, true, undefined, ["exe"]);
    const next = await pickExe(appid, file.realpath || file.path);
    setStatus(next); setSettings(next.settings); setExe(file.realpath || file.path);
    setMessage(""); setReplace(false);
  }
  async function uninstall() {
    if (running()) return notify("Close the game, then try again.");
    const result = await remove(appid);
    const kept = result.preserved.length ? ` Kept ${result.preserved.length} edited file(s).` : "";
    notify(`${result.message}${kept} ${await configureLaunch(appid, false, undefined, game)}`);
    await select(appid);
  }
  async function reset() {
    const result = await resetProfile(appid);
    setStatus(current => current && { ...current, settings: result.settings });
    setSettings(result.settings); setProfileNote("Profile reset.");
  }
  // Start immediately. While Decky is writing, merge slider bursts into the
  // next patch. Never send an old snapshot of the in-game NR switch.
  async function change(key: string, value: string) {
    const queue = writes.current;
    queue.pending[key] = value;
    setSettings(old => {
      const next = { ...old, [key]: value };
      if (next.Model === "CC_SMALL_FP8_OPTIMIZED" && next.ModelQuality === "1") next.ModelQuality = "0";
      return next;
    });
    if (queue.active) return;
    queue.active = true;
    setSaving(true); setProfileNote("");
    let confirmed = status!.settings;
    try {
      while (Object.keys(queue.pending).length) {
        const patch = queue.pending;
        queue.pending = {};
        confirmed = (await within(saveSettings(appid, patch), 15)).settings;
      }
      setProfileNote(running() ? "Saved. Resume gameplay for the engine to reload." : "Saved. Applies at launch.");
    } catch (e) {
      queue.pending = {};
      const error = `Save failed: ${reason(e)} Check the profile before continuing.`;
      setProfileNote(error); notify(error);
    } finally {
      queue.active = false;
      setSettings(confirmed);
      setStatus(current => current && { ...current, settings: confirmed });
      setSaving(false);
    }
  }
  const slider = (key: string, label: string, max = 2, min = 0) =>
    <Row><SliderField {...stacked} label={label} disabled={busy} value={Number(settings[key])} min={min} max={max} step={0.05}
      showValue editableValue onChange={value => change(key, String(value))} /></Row>;
  const toggle = (key: string, label: string) => <Row><ToggleField {...stacked} label={label} disabled={busy}
    checked={settings[key] === "1"} onChange={on => change(key, on ? "1" : "0")} /></Row>;
  const choice = (key: string, label: string, options: Settings) =>
    <Row><DropdownItem {...stacked} label={label} disabled={busy} rgOptions={Object.entries(options).map(([data, label]) => ({label, data}))}
      selectedOption={settings[key]} onChange={({data}) => change(key, data)} /></Row>;
  const gameMessage = (!globalAction && activity) || message;
  const engineMessage = job?.running ? `${job.percent}% · ${job.stage}` : (globalAction && activity) || engineNote;
  const installButton = <Row><ButtonItem {...stacked} disabled={busy}
    onClick={() => installGlobal()}>{engine === "latest" ? "Install latest" : `Install ${engine}`}</ButtonItem></Row>;
  const connect = <>
    <Note>Offline only. Never use with anti-cheat.</Note>
    {gameMessage && <Note>{gameMessage}</Note>}
    <Row><ButtonItem {...stacked} disabled={!canAttach} onClick={() => void run("Connecting…", apply, true)}>
      {changed ? "Apply changes" : installed ? `Apply ${runtime.current} to game` : "Connect to game"}
    </ButtonItem></Row>
  </>;
  return <>
    <PanelSection title="DLSSNR-AMD">
      <Note><strong>AMD RDNA 4 only (Radeon RX 9000)</strong><br />Steam Machine (RDNA 3) and Steam Deck (RDNA 2) are not supported.</Note>
      {runtime.current && <Note>{`${runtime.current} · models installed`}</Note>}
      {!advanced && engineMessage && <Note>{engineMessage}</Note>}
      {!runtime.current && !advanced && installButton}
      <Row><ButtonItem {...stacked} disabled={busy} onClick={() => void run("Checking engine…", findEngine, false, true)}>
        Check for engine updates
      </ButtonItem></Row>
      {runtime.current && upgrade.version && <Row><ButtonItem {...stacked} disabled={busy}
        onClick={() => installGlobal(upgrade.version)}>Update engine · {upgrade.version}</ButtonItem></Row>}
      <Row><ButtonItem {...stacked} disabled={busy} onClick={() => {
        changeDraft({ ...defaults, advanced: !advanced });
      }}>{advanced ? "Hide advanced" : "Advanced · choose version"}</ButtonItem></Row>
      {advanced && <>
        <Row><DropdownItem {...stacked} label="DLSSNR-AMD version" disabled={busy} selectedOption={engine}
          rgOptions={[{label: "Latest tested", data: "latest"}, ...versions.map(data => ({label: data, data}))]}
          onChange={({data}) => changeDraft({ advanced: true, engine: data })} /></Row>
        {engineMessage && <Note>{engineMessage}</Note>}
        {installButton}
        {local && <Note>{local}</Note>}
        <Row><ButtonItem {...stacked} disabled={busy} onClick={() => void run("Choosing model…", async () => {
          if (local) changeDraft({ local: "" });
          else {
            const file = await openFilePicker(FileSelectionType.FILE, runtime.home, true, true, undefined, ["dll", "zip"]);
            changeDraft({ advanced: true, local: file.realpath || file.path });
          }
        }, false, true)}>{local ? "Use model download" : "Use local DLL or ZIP"}</ButtonItem></Row>
      </>}
    </PanelSection>
    <PanelSection title="Game">
      <Row><ToggleField {...stacked} label="Auto-select running game" disabled={blocked} checked={auto}
        onChange={on => {
          setAuto(on);
          try { localStorage.setItem(autoKey, on ? "1" : "0"); }
          catch { notify("Auto-select changed for this session only."); }
        }} /></Row>
      {libraryNote && <Note>{libraryNote}</Note>}
      {!!games.length && <Row><DropdownItem {...stacked} label="Steam & non-Steam games" disabled={blocked}
        rgOptions={[{label: "Choose game", data: ""}, ...games.map(g => ({ label: g.account ? `Non-Steam · ${g.name}` : g.name, data: g.appid }))]}
        selectedOption={appid} onChange={({data}) => void run("Scanning game…", () => select(data))} /></Row>}
      <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Refreshing…", refresh)}>Refresh library</ButtonItem></Row>
      {visible && game && status && <Session key={`${appid}:${installed?.exe}:${installed?.mode}:${installed?.engine}`} appid={appid} installed={installed} />}
      {game && status && <>
        {game.account && <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Choosing EXE…", chooseExe)}>Choose game EXE</ButtonItem></Row>}
        {!!targets.length ? <Row><DropdownItem {...stacked} label="Game executable" disabled={blocked} selectedOption={exe}
          rgOptions={targets.map(t => {
            const path = game.install_dir && t.exe.startsWith(game.install_dir + "/") ? t.exe.slice(game.install_dir.length + 1) : t.exe;
            return { label: `${t.label ? t.label + " · " : ""}${path} · ${t.architecture}`, data: t.exe };
          })}
          onChange={({data}) => { setExe(data); setReplace(false); }} /></Row> :
          <Note>No compatible Windows executable found.</Note>}
        {targets.length > 0 && !target && <Note>Connected EXE missing. Select a replacement.</Note>}
        {target && <>
          <Note>{target.exe}</Note>
          <Row><DropdownItem {...stacked} label="Integration" disabled={blocked} selectedOption={mode}
            rgOptions={["Auto", "OptiScaler", "ReShade"].map(data => ({ label: data, data }))}
            onChange={({data}) => { setMode(data); setReplace(false); }} /></Row>
          {mode === "Auto" && <Note>Auto → {selected}</Note>}
          {incompatible && <Note>OptiScaler needs x64. Choose Auto or ReShade.</Note>}
          {showConnect && (advanced || replace || /backup and replace/i.test(message)) &&
            <Row><ToggleField {...stacked} label="Back up & replace conflicts" disabled={blocked} checked={replace} onChange={setReplace} /></Row>}
          {changed && <Note>Close the game to reconnect using local {runtime.current || "engine"} files. Your profile stays with this game.</Note>}
          {showConnect ? connect : !runtime.current && <Note>Install DLSSNR-AMD above first.</Note>}
        </>}
      </>}
      {installed && <>
        <Note>Connected: {installed.mode} · {installed.engine}</Note>
        {installed.exe !== exe && <Note>{installed.exe}</Note>}
        <Note>Expected Proton options: {installed.launch}<br />DXGI loads the host only. {installed.mode === "OptiScaler" ? "Enable DLSS, FSR or XeSS in-game." : "Use DirectX 10–12 and check Home → Add-ons."}</Note>
        {!!status?.missing && <Note>Missing files: {status.missing}. Apply changes to repair.</Note>}
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Checking launch options…", async () => notify(await configureLaunch(appid, true, installed.launch, game)))}>Configure Steam launch</ButtonItem></Row>
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Restoring…", uninstall)}>Remove from this game</ButtonItem></Row>
      </>}
      {!showConnect && gameMessage && <Note>{gameMessage}</Note>}
    </PanelSection>
    {installed && <>
      <PanelSection title="Game profile">
        <Note>{installed.mode === "OptiScaler" ? "Enable an in-game upscaler. End: NR Control." : "Home: ReShade Add-ons."} Changes save automatically. Resume gameplay for a few seconds. ON enables Compare → Apply NR.</Note>
        {toggle("NeuralUplift", "Neural rendering")}
        {choice("Model", "Model", models)}
        {installed.layers && settings.Model.endsWith("_OPTIMIZED") ? choice("ModelQuality", "Model Quality",
          settings.Model.startsWith("CC_SMALL") ? {0:"Quality", 2:"Performance", 3:"Ultra Performance"} :
          {0:"Quality", 1:"Balanced", 2:"Performance", 3:"Ultra Performance"}) :
          <Note>{installed.layers ? "Choose Optimized to adjust Model Quality." : "Model Quality is fixed by this engine."}</Note>}
        {slider("ResolutionScale", "Model resolution", 1, .35)}
        {choice("Style", "Style", {0:"Standard", 1:"Natural", 2:"Cinematic"})}
        {settings.Style !== "0" && toggle("StyleGrading", "Style grading")}
        {settings.Style !== "0" && settings.StyleGrading === "1" && toggle("AcceleratedGrading", "Accelerated grading")}
        {slider("Intensity", "Intensity")}{slider("LocalTone", "Local Tone")}{slider("LocalDetail", "Local Detail")}
        {toggle("DetectSkin", "Detect Skin")}
        {settings.DetectSkin === "1" && toggle("MatchLocalDetail", "Match Local Detail")}
        {settings.DetectSkin === "1" && settings.MatchLocalDetail === "0" && slider("SkinDetail", "Skin Detail", 1)}
        {toggle("FixedNoisePattern", "Fixed Noise Pattern")}{toggle("InputHistory", "Input History")}
        {toggle("History16", "16-bit History")}{slider("FrameBlending", "Frame Blending", 1)}
        {saving ? <Note>Saving…</Note> : profileNote && <Note>{profileNote}</Note>}
        {!saving && live && <Note>{live}</Note>}
        {settings.NeuralUplift === "1" && Number(settings.Intensity) === 0 && <Note>Intensity is zero. Raise it to see the effect.</Note>}
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Resetting…", reset)}>Reset profile</ButtonItem></Row>
      </PanelSection>
    </>}
    <PanelSection title={`Plugin updates · ${runtime.version}`}>
      <Note>{updateMessage || "Check for a newer plugin version. Game files stay unchanged."}</Note>
      <Row><ButtonItem {...stacked} disabled={checking || busy} onClick={checkPlugin}>Check GitHub for updates</ButtonItem></Row>
      {release.version && <Row><ButtonItem {...stacked} disabled={blocked} label="Confirm in Decky"
        onClick={updatePlugin}>Update plugin · {release.version}</ButtonItem></Row>}
    </PanelSection>
  </>;
}

export default definePlugin(() => ({ name: title, alwaysRender: true, titleView: <div className={staticClasses.Title}>{title}</div>, content: <Content />, icon: <FaWandMagicSparkles /> }));
