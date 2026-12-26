import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow as Row, SliderField, ToggleField, staticClasses } from "@decky/ui";
import { callable, definePlugin, FileSelectionType, openFilePicker, toaster } from "@decky/api";
import { useEffect, useState } from "react";
import { FaWandMagicSparkles } from "react-icons/fa6";
import { configureLaunch, promptUpdate, type Update } from "./steam";

const title = "Decky Neural Rendering";
const qualityEngine = "0.1.1-alpha-hotfix";
const models = {
  CC_SMALL_FP8: "Small FP8", CC_SMALL_FP8_OPTIMIZED: "Small FP8 Optimized",
  CC_SILVER_AARDWOLD: "Silver Aardwold", CC_SILVER_AARDWOLD_OPTIMIZED: "Silver Aardwold Optimized"
};
type Settings = Record<string, string>;
type Target = { exe: string; architecture: string; automatic: string; hint: string };
type Game = { appid: string; name: string; install_dir: string };
type Library = { games: Game[]; home: string; version: string; engines: string[] };
type Status = { targets?: Target[]; settings: Settings; missing?: number;
  manifest?: { mode: string; architecture: string; engine: string; layers: boolean; launch: string } };
type Release = { message?: string; version?: string; layers?: boolean; url?: string };
type Installed = { message: string; launch: string };
const listGames = callable<[], Library>("list_games");
const install = callable<[string, string, string, boolean, boolean, string, boolean, string], Installed>("install");
const remove = callable<[string], { message: string; preserved: string[] }>("remove");
const getStatus = callable<[string], Status>("get_status");
const saveSettings = callable<[string, Settings], { settings: Settings }>("save_settings");
const resetProfile = callable<[string], { settings: Settings }>("reset_profile");
const checkUpdate = callable<[], Release>("check_update");
const prepareUpdate = callable<[string], Update>("prepare_update");
const checkEngine = callable<[string], Release>("check_engine");
const updateEngine = callable<[string, string], Installed>("update_engine");
const progress = callable<[], { stage?: string; percent: number }>("progress");

function Content() {
  const [library, setLibrary] = useState<Library>({ games: [], home: "", version: "", engines: [] });
  const [appid, setAppid] = useState("");
  const [exe, setExe] = useState("");
  const [mode, setMode] = useState("Auto");
  const [engine, setEngine] = useState(qualityEngine);
  const [local, setLocal] = useState("");
  const [replace, setReplace] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [status, setStatus] = useState<Status>();
  const [settings, setSettings] = useState<Settings>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [release, setRelease] = useState<Release>({});
  const [upgrade, setUpgrade] = useState<Release>({});
  const game = library.games.find(g => g.appid === appid);
  const targets = status?.targets ?? [];
  const target = targets.find(t => t.exe === exe);
  const installed = status?.manifest;
  const dirty = Object.keys(settings).some(k => settings[k] !== status?.settings[k]);
  const blocked = !!busy || dirty;
  const selected = mode === "Auto" ? target?.automatic : mode;
  const canInstall = !busy && target && confirmed && !(selected === "OptiScaler" && target.architecture === "x86");

  function notify(text: string) {
    setMessage(text);
    toaster.toast({ title, body: text });
  }
  async function run(label: string, action: () => Promise<void>, track = false) {
    if (busy) return;
    setBusy(label);
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const info = await progress();
        if (active && info.stage) setBusy(`${info.percent}% · ${info.stage}`);
      } catch { /* Older Loader: keep the current activity label. */ }
      if (active) timer = setTimeout(poll, 600);
    };
    if (track) timer = setTimeout(poll, 350);
    try { await action(); } catch (e) { notify(e instanceof Error ? e.message : String(e)); }
    finally { active = false; clearTimeout(timer!); setBusy(""); }
  }
  async function select(id: string) {
    setAppid(id); setStatus(undefined); setExe(""); setConfirmed(false); setReplace(false);
    setMode("Auto"); setUpgrade({}); setSettings({}); setLocal("");
    if (!id) return;
    const next = await getStatus(id);
    setStatus(next); setSettings(next.settings); setExe(next.targets?.[0]?.exe ?? "");
  }
  async function refresh() {
    const result = await listGames();
    setLibrary(result);
    setMessage(result.games.length ? "" : "No installed Steam games found.");
    await select(result.games.some(g => g.appid === appid) ? appid : result.games[0]?.appid ?? "");
  }
  useEffect(() => { void run("Reading Steam library…", refresh); }, []);
  async function finish(result: Installed) {
    const launch = await configureLaunch(appid, true, result.launch);
    notify(`${result.message} ${launch}`);
    await select(appid);
  }
  async function apply(download: boolean) {
    await finish(await install(appid, exe, download ? "" : local, replace, confirmed, mode, download, engine));
  }
  async function uninstall() {
    const result = await remove(appid);
    const kept = result.preserved.length ? ` Kept ${result.preserved.length} edited file(s).` : "";
    notify(`${result.message}${kept} ${await configureLaunch(appid, false)}`);
    await select(appid);
  }
  async function save(reset: boolean) {
    const result = reset ? await resetProfile(appid) : await saveSettings(appid, settings);
    setStatus(current => current && { ...current, settings: result.settings });
    setSettings(result.settings); notify(reset ? "Game profile reset." : "Profile applied to dlssnr-amd.ini.");
  }
  const change = (key: string, value: string) => setSettings(old => {
    const next = { ...old, [key]: value };
    if (installed?.layers && next.Model === "CC_SMALL_FP8_OPTIMIZED" && next.ModelQuality === "1") next.ModelQuality = "0";
    return next;
  });
  const slider = (key: string, label: string, max = 2, min = 0) =>
    <Row><SliderField label={label} disabled={!!busy} value={Number(settings[key])} min={min} max={max} step={0.05}
      showValue editableValue onChange={value => change(key, String(value))} /></Row>;
  const toggle = (key: string, label: string) => <Row><ToggleField label={label} disabled={!!busy}
    checked={settings[key] === "1"} onChange={on => change(key, on ? "1" : "0")} /></Row>;
  const choice = (key: string, label: string, options: Settings) =>
    <Row><DropdownItem label={label} disabled={!!busy} rgOptions={Object.entries(options).map(([data, label]) => ({label, data}))}
      selectedOption={settings[key]} onChange={({data}) => change(key, data)} /></Row>;
  const saveButton = <Row><ButtonItem disabled={!!busy} onClick={() => void run("Applying profile…", () => save(false))}>Save & apply</ButtonItem></Row>;
  return <>
    <PanelSection title="Neural rendering">
      {(busy || message) && <Row><Field>{busy || message}</Field></Row>}
      {dirty && <Row><Field>Unsaved changes · apply or discard before switching games.</Field></Row>}
      {!!library.games.length && <Row><DropdownItem label="Installed Steam game" disabled={blocked}
        rgOptions={library.games.map(g => ({ label: g.name, data: g.appid }))} selectedOption={appid}
        onChange={({data}) => void run("Scanning game…", async () => { setMessage(""); await select(data); })} /></Row>}
      <Row><ButtonItem disabled={blocked} onClick={() => void run("Refreshing…", refresh)}>Refresh library</ButtonItem></Row>
    </PanelSection>
    {game && status && !installed && <PanelSection title="Setup · Proton">
      <Row><Field>RDNA 4 (RX 9000) only. Not the Steam Deck iGPU. Offline games only: anti-cheat can ban you.</Field></Row>
      {!targets.length ? <Row><Field>No compatible Windows executable.</Field></Row> : <>
        <Row><DropdownItem label="Game executable" disabled={!!busy} selectedOption={exe}
          rgOptions={targets.map(t => ({ label: `${t.exe.slice(game.install_dir.length + 1)} · ${t.architecture}`, data: t.exe }))}
          onChange={({data}) => { setExe(data); setConfirmed(false); setReplace(false); }} /></Row>
        <Row><DropdownItem label="Mode" disabled={!!busy} selectedOption={mode}
          rgOptions={["Auto", "OptiScaler", "ReShade"].map(data => ({ label: data, data }))}
          onChange={({data}) => { setMode(data); setConfirmed(false); }} /></Row>
        <Row><Field>{mode === "Auto" && `Auto → ${selected} · ${target?.hint || "no upscaler found"}. `}
          {selected === "OptiScaler" ? "Requires x64. Turn on DLSS, FSR or XeSS in game." : "DXGI · DirectX 10–12. Motion estimated by VORT."}</Field></Row>
        <Row><DropdownItem label="DLSSNR-AMD" disabled={!!busy} selectedOption={engine}
          rgOptions={library.engines.map(data => ({label: data, data}))} onChange={({data}) => setEngine(data)} /></Row>
        <Row><Field>{engine === qualityEngine ? "Adjustable Model Quality · INT4" : "Newer fixed-quality Optimized models"}. Allow 4 GB free. Downloads engine from GitLab and model 310.9.16 from RankFTW, or choose your own model.</Field></Row>
        <Row><ToggleField label="Back up & replace conflicts" disabled={!!busy} checked={replace} onChange={setReplace} /></Row>
        <Row><ToggleField label="Game closed, offline, no anti-cheat" disabled={!!busy} checked={confirmed} onChange={setConfirmed} /></Row>
        <Row><ButtonItem disabled={!canInstall} description={busy || "Only if entitled to use the model. Extraction may take several minutes."}
          onClick={() => void run("Downloading…", () => apply(true), true)}>Download and install</ButtonItem></Row>
        <Row><ButtonItem disabled={!!busy} description={local || "310.9.16 · DLL or ZIP"} onClick={() => void run("Choosing file…", async () => {
          const file = await openFilePicker(FileSelectionType.FILE, library.home, true, true, undefined, ["dll", "zip"]);
          setLocal(file.realpath || file.path);
        })}>Choose local file</ButtonItem></Row>
        {local && <Row><ButtonItem disabled={!canInstall} onClick={() => void run("Preparing…", () => apply(false), true)}>Install local model</ButtonItem></Row>}
      </>}
    </PanelSection>}
    {installed && <>
      <PanelSection title={`${installed.mode} · ${installed.engine}`}>
        {!!status?.missing && <Row><Field>Missing files: {status.missing}. Remove and reinstall.</Field></Row>}
        <Row><Field>{installed.mode === "OptiScaler" ? "Enable an in-game upscaler. End: NR Control." : "Home: ReShade Add-ons."} Save to apply live. Network switches can take longer. History needs motion vectors.</Field></Row>
        {toggle("NeuralUplift", "Neural rendering")}
        {choice("Model", "Model", models)}
        {installed.layers && settings.Model.endsWith("_OPTIMIZED") ? choice("ModelQuality", "Model Quality",
          settings.Model.startsWith("CC_SMALL") ? {0:"Quality", 2:"Performance", 3:"Ultra Performance"} :
          {0:"Quality", 1:"Balanced", 2:"Performance", 3:"Ultra Performance"}) :
          <Row><Field>{installed.layers ? "Choose Optimized to adjust Model Quality." : "Model Quality is fixed by this engine."}</Field></Row>}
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
        {saveButton}
        {dirty && <Row><ButtonItem disabled={!!busy} onClick={() => setSettings(status!.settings)}>Discard edits</ButtonItem></Row>}
        <Row><ButtonItem disabled={!!busy} description="Replace this game's profile with defaults." onClick={() => void run("Resetting…", () => save(true))}>Reset profile</ButtonItem></Row>
      </PanelSection>
      <PanelSection title="Engine · this game">
        <Row><ButtonItem disabled={blocked} onClick={() => void run("Checking engine…", async () => {
          setUpgrade({}); const result = await checkEngine(appid); setUpgrade(result); notify(result.message ?? `DLSSNR-AMD ${result.version} available.`);
        })}>Check engine update</ButtonItem></Row>
        {upgrade.version && <Row><ButtonItem disabled={blocked} description={busy || `Close game first. Keeps profile. ${!upgrade.layers ? "Fixed model quality replaces adjustable levels." : ""}`}
          onClick={() => void run("Updating engine…", async () => finish(await updateEngine(appid, upgrade.version!)), true)}>Update engine · {upgrade.version}</ButtonItem></Row>}
        <Row><ButtonItem disabled={blocked} onClick={() => void run("Checking launch options…", async () => notify(await configureLaunch(appid, true, installed.launch)))}>Configure Steam launch</ButtonItem></Row>
        <Row><ButtonItem disabled={blocked} description="Close game first. Restore originals, keep profile." onClick={() => void run("Restoring…", uninstall)}>Remove from this game</ButtonItem></Row>
      </PanelSection>
    </>}
    <PanelSection title={`Plugin updates · ${library.version}`}>
      <Row><ButtonItem disabled={blocked} onClick={() => void run("Checking GitHub…", async () => {
        setRelease({}); const result = await checkUpdate(); setRelease(result); notify(result.message ?? `Version ${result.version} available.`);
      })}>Check GitHub for updates</ButtonItem></Row>
      {release.version && <Row><ButtonItem disabled={blocked} description={window.DeckyBackend?.call ? "Decky will ask for confirmation." : release.url}
        onClick={() => void run("Verifying plugin…", async () => { await promptUpdate(await prepareUpdate(release.version!)); setMessage("Confirm the update in Decky."); })}>Update plugin · {release.version}</ButtonItem></Row>}
    </PanelSection>
  </>;
}

export default definePlugin(() => ({ name: title, titleView: <div className={staticClasses.Title}>{title}</div>, content: <Content />, icon: <FaWandMagicSparkles /> }));
