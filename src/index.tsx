import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow as Row, SliderField, ToggleField, staticClasses } from "@decky/ui";
import { callable, definePlugin, FileSelectionType, openFilePicker, toaster } from "@decky/api";
import { useEffect, useState, type ReactNode } from "react";
import { FaWandMagicSparkles } from "react-icons/fa6";
import { configureLaunch, promptUpdate, visibleGames, type Game, type Update } from "./steam";

const title = "Decky Neural Rendering";
const qualityEngine = "0.1.1-alpha-hotfix";
const models = {
  CC_SMALL_FP8: "Small FP8", CC_SMALL_FP8_OPTIMIZED: "Small FP8 Optimized",
  CC_SILVER_AARDWOLD: "Silver Aardwold", CC_SILVER_AARDWOLD_OPTIMIZED: "Silver Aardwold Optimized"
};
type Settings = Record<string, string>;
type Target = { exe: string; architecture: string; automatic: string; hint: string };
type Library = { games: Game[]; home: string; version: string; engines: string[] };
type Status = { targets?: Target[]; settings: Settings; missing?: number;
  manifest?: { mode: string; architecture: string; engine: string; layers: boolean; launch: string } };
type Release = { message?: string; version?: string; layers?: boolean; url?: string };
type Installed = { message: string; launch: string };
const listGames = callable<[], Library>("list_games");
const install = callable<[string, string, string, boolean, boolean, string, boolean, string], Installed>("install");
const remove = callable<[string], { message: string; preserved: string[] }>("remove");
const pickExe = callable<[string, string], Status>("pick_exe");
const getStatus = callable<[string], Status>("get_status");
const saveSettings = callable<[string, Settings], { settings: Settings }>("save_settings");
const resetProfile = callable<[string], { settings: Settings }>("reset_profile");
const checkUpdate = callable<[], Release>("check_update");
const prepareUpdate = callable<[string], Update>("prepare_update");
const checkEngine = callable<[string], Release>("check_engine");
const updateEngine = callable<[string, string], Installed>("update_engine");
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

function Content() {
  const [library, setLibrary] = useState<Library>({ games: [], home: "", version: "", engines: [] });
  const [appid, setAppid] = useState("");
  const [exe, setExe] = useState("");
  const [mode, setMode] = useState("Auto");
  const [engine, setEngine] = useState("latest");
  const [advanced, setAdvanced] = useState(false);
  const [local, setLocal] = useState("");
  const [replace, setReplace] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [status, setStatus] = useState<Status>();
  const [settings, setSettings] = useState<Settings>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [release, setRelease] = useState<Release>({});
  const [checking, setChecking] = useState(false);
  const [updateMessage, setUpdateMessage] = useState("");
  const [upgrade, setUpgrade] = useState<Release>({});
  const game = library.games.find(g => g.appid === appid);
  const targets = status?.targets ?? [];
  const target = targets.find(t => t.exe === exe);
  const installed = status?.manifest;
  const dirty = Object.keys(settings).some(k => settings[k] !== status?.settings[k]);
  const blocked = !!busy || dirty;
  const selected = mode === "Auto" ? target?.automatic : mode;
  const versions = Array.from(new Set([...library.engines, installed?.engine, upgrade.version].filter((v): v is string => !!v)));
  const switching = installed && engine !== installed.engine;
  const incompatible = selected === "OptiScaler" && target?.architecture === "x86";
  const canInstall = !blocked && confirmed && (engine === "latest" || versions.includes(engine)) && (installed ? switching : target && !incompatible);

  function notify(text: string) {
    setMessage(text);
    toaster.toast({ title, body: text });
  }
  async function run(label: string, action: () => Promise<void>, track = false) {
    if (busy) return;
    setBusy(label); setMessage("");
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
    setBusy("Verifying plugin…");
    setUpdateMessage("Downloading and verifying plugin…");
    try {
      const update = await within(prepareUpdate(release.version), 100);
      setUpdateMessage("Requesting Decky confirmation…");
      await within(promptUpdate(update), 15);
      setUpdateMessage("Confirm the update in Decky. If cancelled, select Update plugin again.");
    } catch (e) {
      setUpdateMessage(`Update failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally { setBusy(""); }
  }
  async function select(id: string) {
    setAppid(id); setStatus(undefined); setExe(""); setConfirmed(false); setReplace(false);
    setMode("Auto"); setAdvanced(false); setUpgrade({}); setSettings({}); setLocal("");
    if (!id) return;
    const next = await getStatus(id);
    setStatus(next); setSettings(next.settings); setExe(next.targets?.[0]?.exe ?? "");
    setEngine(next.manifest?.engine ?? "latest");
  }
  async function refresh() {
    const result = await listGames();
    result.games = visibleGames(result.games);
    setLibrary(result);
    setMessage(result.games.length ? "" : "No games found. Install a game or add a non-Steam game to Steam, then refresh.");
    await select(result.games.some(g => g.appid === appid) ? appid : result.games[0]?.appid ?? "");
  }
  useEffect(() => { void run("Reading Steam library…", refresh); }, []);
  async function finish(result: Installed) {
    const launch = await configureLaunch(appid, true, result.launch, game);
    notify(`${result.message} ${launch}`);
    await select(appid);
  }
  async function apply() {
    if (!canInstall) return;
    await finish(installed ? await updateEngine(appid, engine)
      : await install(appid, exe, local, replace, confirmed, mode, !local, engine));
  }
  async function chooseExe() {
    const file = await openFilePicker(FileSelectionType.FILE, game?.install_dir || library.home, true, true, undefined, ["exe"]);
    const next = await pickExe(appid, file.realpath || file.path);
    setStatus(next); setSettings(next.settings); setExe(next.targets?.[0]?.exe ?? "");
    setMessage(""); setConfirmed(false); setReplace(false);
  }
  async function uninstall() {
    const result = await remove(appid);
    const kept = result.preserved.length ? ` Kept ${result.preserved.length} edited file(s).` : "";
    notify(`${result.message}${kept} ${await configureLaunch(appid, false, undefined, game)}`);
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
    <Row><SliderField {...stacked} label={label} disabled={!!busy} value={Number(settings[key])} min={min} max={max} step={0.05}
      showValue editableValue onChange={value => change(key, String(value))} /></Row>;
  const toggle = (key: string, label: string) => <Row><ToggleField {...stacked} label={label} disabled={!!busy}
    checked={settings[key] === "1"} onChange={on => change(key, on ? "1" : "0")} /></Row>;
  const choice = (key: string, label: string, options: Settings) =>
    <Row><DropdownItem {...stacked} label={label} disabled={!!busy} rgOptions={Object.entries(options).map(([data, label]) => ({label, data}))}
      selectedOption={settings[key]} onChange={({data}) => change(key, data)} /></Row>;
  const saveButton = <Row><ButtonItem {...stacked} disabled={!!busy} onClick={() => void run("Applying profile…", () => save(false))}>Save & apply</ButtonItem></Row>;
  const actionLabel = installed ? (engine === upgrade.version ? "Update to" : "Switch to") : "Install";
  const versionPicker = <>
    <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => {
      setAdvanced(!advanced); setConfirmed(false);
      if (advanced) {
        setEngine(upgrade.version ?? installed?.engine ?? "latest");
        setLocal(""); setReplace(false);
      }
    }}>{advanced ? "Use automatic version" : "Advanced · choose version"}</ButtonItem></Row>
    {advanced && <Row><DropdownItem {...stacked} label="DLSSNR-AMD version" disabled={blocked} selectedOption={engine}
      rgOptions={[...(!installed ? [{label: "Latest tested", data: "latest"}] : []),
        ...versions.map(data => ({ label: data, data }))]}
      onChange={({data}) => { setEngine(data); setConfirmed(false); }} /></Row>}
    {engine === "latest" ? <Note>Checks for the latest tested version. Bundled: {library.engines[0]}.</Note>
      : (advanced || switching) && <Note>{engine === qualityEngine || (upgrade.version === engine && upgrade.layers)
        ? "Adjustable quality · Optimized models with INT4." : "Fixed quality · Optimized models without adjustable levels."}</Note>}
  </>;
  const installAction = <>
    <Row><ToggleField {...stacked} label="Game closed, offline, no anti-cheat" disabled={blocked} checked={confirmed} onChange={setConfirmed} /></Row>
    {incompatible ? <Note>OptiScaler needs x64. Choose Auto or ReShade.</Note>
      : !confirmed && <Note>Confirm the safety switch above to enable installation.</Note>}
    {(busy || message) && <Note>{busy || message}</Note>}
    <Row><ButtonItem {...stacked} disabled={!canInstall} onClick={() => void run("Preparing DLSSNR-AMD…", apply, true)}>
      {engine === "latest" ? "Install latest" : `${actionLabel} ${engine}`}
    </ButtonItem></Row>
  </>;
  return <>
    <PanelSection title="1 · Game">
      {(busy || message) && <Note>{busy || message}</Note>}
      {dirty && <Note>Unsaved changes · apply or discard before switching games.</Note>}
      {!!library.games.length && <Row><DropdownItem {...stacked} label="Steam & non-Steam games" disabled={blocked}
        rgOptions={library.games.map(g => ({ label: g.account ? `Non-Steam · ${g.name}` : g.name, data: g.appid }))} selectedOption={appid}
        onChange={({data}) => void run("Scanning game…", async () => { setMessage(""); await select(data); })} /></Row>}
      <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Refreshing…", refresh)}>Refresh library</ButtonItem></Row>
    </PanelSection>
    {game && status && !installed && <>
      <PanelSection title="2 · Windows game · Proton">
        {game.account ? <>
          <Note>{target ? target.exe : "Choose the game's Windows EXE, not its launcher. For wrappers, set launch variables in the launcher."}</Note>
          <Row><ButtonItem {...stacked} disabled={!!busy} onClick={() => void run("Choosing EXE…", chooseExe)}>Choose game EXE</ButtonItem></Row>
        </> : !targets.length ? <Note>No compatible Windows executable found.</Note> :
          <Row><DropdownItem {...stacked} label="Game executable" disabled={!!busy} selectedOption={exe}
            rgOptions={targets.map(t => ({ label: `${t.exe.slice(game.install_dir.length + 1)} · ${t.architecture}`, data: t.exe }))}
            onChange={({data}) => { setExe(data); setConfirmed(false); setReplace(false); }} /></Row>}
        {target && <>
          <Row><DropdownItem {...stacked} label="Mode" disabled={!!busy} selectedOption={mode}
            rgOptions={["Auto", "OptiScaler", "ReShade"].map(data => ({ label: data, data }))}
            onChange={({data}) => { setMode(data); setConfirmed(false); }} /></Row>
          <Note>{mode === "Auto" && `Auto → ${selected} · ${target.hint || "no upscaler found"}. `}
            {selected === "OptiScaler" ? "Requires x64. Turn on DLSS, FSR or XeSS in game." : "DXGI · DirectX 10–12. Motion estimated by VORT."}</Note>
        </>}
      </PanelSection>
      {target && <PanelSection title="3 · Install DLSSNR-AMD">
        <Note>Install once per game. Each EXE needs a loader beside it and its own launch options.</Note>
        {versionPicker}
        <Note>RDNA 4 (RX 9000) only, not the Steam Deck iGPU. Never use online: anti-cheat can ban you.</Note>
        <Note>Allow 4 GB free. Downloads the engine from GitLab. Model 310.9.16: {local || "download from RankFTW"}. Only install if entitled. Extraction can take minutes.</Note>
        {advanced && <>
          <Row><ButtonItem {...stacked} disabled={!!busy} onClick={() => void run("Choosing model…", async () => {
            if (local) setLocal("");
            else {
              const file = await openFilePicker(FileSelectionType.FILE, library.home, true, true, undefined, ["dll", "zip"]);
              setLocal(file.realpath || file.path);
            }
            setConfirmed(false);
          })}>{local ? "Use model download" : "Use local DLL or ZIP"}</ButtonItem></Row>
          <Row><ToggleField {...stacked} label="Back up & replace conflicts" disabled={!!busy} checked={replace} onChange={setReplace} /></Row>
        </>}
        {installAction}
      </PanelSection>}
    </>}
    {installed && <>
      <PanelSection title="DLSSNR-AMD · installed">
        <Note>{installed.mode} · {installed.engine}</Note>
        {!!status?.missing && <Note>Missing files: {status.missing}. Remove and reinstall.</Note>}
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Checking engine…", async () => {
          const result = await checkEngine(appid); setUpgrade(result);
          setEngine(result.version ?? installed.engine); setConfirmed(false); setAdvanced(false);
          notify(result.message ?? `DLSSNR-AMD ${result.version} available.`);
        })}>Check for engine updates</ButtonItem></Row>
        {!switching && upgrade.message && <Note>{upgrade.message}</Note>}
        {switching && <Note>{engine} · reuses models and keeps this game's profile and backups.</Note>}
        {versionPicker}
        {switching && installAction}
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Checking launch options…", async () => notify(await configureLaunch(appid, true, installed.launch, game)))}>Configure Steam launch</ButtonItem></Row>
        <Note>Close the game before removal. Originals are restored; your profile is kept.</Note>
        <Row><ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Restoring…", uninstall)}>Remove from this game</ButtonItem></Row>
      </PanelSection>
      <PanelSection title="Game profile">
        <Note>{installed.mode === "OptiScaler" ? "Enable an in-game upscaler. End: NR Control." : "Home: ReShade Add-ons."} Save to apply live. Network switches can take longer. History needs motion vectors.</Note>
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
        {saveButton}
        {dirty && <Row><ButtonItem {...stacked} disabled={!!busy} onClick={() => setSettings(status!.settings)}>Discard edits</ButtonItem></Row>}
        <Row><ButtonItem {...stacked} disabled={!!busy} onClick={() => void run("Resetting…", () => save(true))}>Reset profile</ButtonItem></Row>
      </PanelSection>
    </>}
    <PanelSection title={`Plugin updates · ${library.version}`}>
      <Note>{updateMessage || busy || "Check for a newer plugin version. Game files stay unchanged."}</Note>
      {dirty && <Note>Save or discard profile edits before installing an update.</Note>}
      <Row><ButtonItem {...stacked} disabled={checking || !!busy} onClick={checkPlugin}>Check GitHub for updates</ButtonItem></Row>
      {release.version && <Row><ButtonItem {...stacked} disabled={blocked} label="Confirm in Decky"
        onClick={updatePlugin}>Update plugin · {release.version}</ButtonItem></Row>}
    </PanelSection>
  </>;
}

export default definePlugin(() => ({ name: title, titleView: <div className={staticClasses.Title}>{title}</div>, content: <Content />, icon: <FaWandMagicSparkles /> }));
