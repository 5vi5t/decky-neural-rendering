import {
  Router,
  DropdownItem,
  PanelSection,
  PanelSectionRow as Row,
  TextField,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { definePlugin, FileSelectionType, openFilePicker, toaster, useQuickAccessVisible } from "@decky/api";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { FaWandMagicSparkles } from "react-icons/fa6";
import {
  accountId,
  bindLaunchStorage,
  configureLaunch,
  lastSteam,
  promptUpdate,
  reconnect,
  recordSteam,
  retrySteam,
  runningGame,
  runningIds,
  visibleGames,
  type Game,
} from "./steam";
import { isQualityExcluded, Profile, initial, type Settings } from "./profile";
import { localizeText, tr } from "./i18n";
import { Action, Note, SectionToggle, shortHash, stacked } from "./ui";
import {
  acceptLegacy,
  attachGame,
  cancelEngine,
  checkEngine,
  checkUpdate,
  deletePreset,
  engineJob,
  engineStatus,
  filePlan,
  getPresets,
  getStatus,
  getSteamLaunch,
  listGames,
  liveStatus,
  operationStatus,
  pickExe,
  prepareUpdate,
  progress,
  recoverFiles,
  remove,
  resetProfile,
  resolveIni,
  savePreset,
  saveSettings,
  setSteamLaunch,
  startEngine,
  verifyCache,
  within,
  type Engine,
  type Job,
  type Plan,
  type PresetsMap,
  type Release,
  type Status,
} from "./rpc";
import { Session, explanations } from "./session";
import { useRunningApps } from "./hooks/useRunningApps";
import {
  isInFlight,
  pending,
  rememberPending,
  unknownText,
  useOperation,
  wait,
} from "./hooks/useOperation";
import { MaintenancePanel } from "./components/MaintenancePanel";
import { ProfilePanel } from "./components/ProfilePanel";
import { ConnectionPanel } from "./components/ConnectionPanel";

const title = "Decky Neural Rendering";

// Steam can close the QAM before delivering a dropdown/picker callback.
// Keep the draft in this plugin session, not in the disappearing component.
const defaults = { advanced: false, engine: "latest", local: "" };
let draft = { ...defaults, versions: [] as string[], completed: "" };
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
function changeDraft(changes: Partial<typeof draft>) {
  draft = { ...draft, ...changes };
  listeners.forEach((listener) => listener());
}
function reason(e: unknown) {
  const raw =
    (e instanceof Error ? e.message || e.name : typeof e === "string" ? e : "").trim() || "No response from Decky.";
  return localizeText(raw);
}

const autoKey = "dnr.autoSelect";
function autoDefault() {
  try {
    return localStorage.getItem(autoKey) !== "0";
  } catch {
    return true;
  }
}
const useVisible = useQuickAccessVisible ?? (() => true);

function readLocalPresets(id: string): PresetsMap {
  try {
    return JSON.parse(localStorage.getItem(`dnr.presets.${id}`) || "{}");
  } catch {
    return {};
  }
}

function Content() {
  const visible = useVisible();
  const [auto, setAuto] = useState(autoDefault);
  const opened = useRef(false);
  const [live, setLive] = useState("");
  const [runtime, setRuntime] = useState<Engine>({ current: "", home: "", version: "", engines: [] });
  const [games, setGames] = useState<Game[]>([]);
  const [libraryNote, setLibraryNote] = useState(tr("Reading Steam library…", "Сканирование библиотеки Steam…"));
  const [engineNote, setEngineNote] = useState("");
  const [globalAction, setGlobalAction] = useState(true);
  const [appid, setAppid] = useState("");
  const [exe, setExe] = useState("");
  const [mode, setMode] = useState("Auto");
  const { engine, advanced, local, versions } = useSyncExternalStore(subscribe, () => draft);
  const [job, setJob] = useState<Job & { emptyPolls?: number }>();
  const [plan, setPlan] = useState<Plan>();
  const [details, setDetails] = useState(false);
  const [profile, setProfile] = useState(false);
  const [files, setFiles] = useState(false);
  const [service, setService] = useState(false);
  const [fullIniHash, setFullIniHash] = useState(false);
  const [search, setSearch] = useState("");
  const [confirmation, confirm] = useState("");
  const [receipt, setReceipt] = useState(lastSteam);
  const [uncertain, setUncertain] = useState(!!pending());
  const [resuming] = useState(pending);
  const active = useRunningApps(visible, !!appid);
  const [field, setField] = useState("");
  const [undo, setUndo] = useState<Settings>();
  const [presets, setPresets] = useState<PresetsMap>({});
  const [presetName, setPresetName] = useState("");
  const [recent, setRecent] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem("dnr.recent") || "[]");
    } catch {
      return [];
    }
  });
  const selection = useRef(0);
  const revision = useRef("");
  const statusRef = useRef<Status | undefined>(undefined);
  const [status, setStatus] = useState<Status>();
  statusRef.current = status;
  const [settings, setSettings] = useState<Settings>({});
  const [saving, setSaving] = useState(false);
  const [profileNote, setProfileNote] = useState("");
  const writes = useRef({ active: false, pending: {} as Settings });
  const [message, setMessage] = useState("");
  // Start disabled: taking focus and then disabling on mount drops it when a popup closes.
  const [activity, setActivity] = useState("Checking local files…");
  const [updating, setUpdating] = useState(false);
  const busy = !!(job?.running || activity || updating || uncertain || runtime.recovery);
  const [release, setRelease] = useState<Release>({});
  const [checking, setChecking] = useState(false);
  const [updateMessage, setUpdateMessage] = useState("");
  const [upgrade, setUpgrade] = useState<Release>({});

  // Bind persistent server-side Steam launch storage (falls back seamlessly to localStorage).
  useEffect(() => {
    bindLaunchStorage({
      get: (id) => within(getSteamLaunch(id), 5),
      set: (id, acc, val) => within(setSteamLaunch(id, acc, val), 5),
    });
    return () => bindLaunchStorage(undefined);
  }, []);

  const game = games.find((g) => g.appid === appid);
  const targets = status?.targets ?? [];
  const target = targets.find((t) => t.exe === exe);
  const installed = status?.manifest;
  const blocked = busy || saving;
  const selected = mode === "Auto" ? target?.automatic : mode;
  const incompatible = selected === "OptiScaler" && target?.architecture === "x86";
  const changed = !!(
    installed &&
    (installed.exe !== exe ||
      (installed.request ?? installed.mode) !== mode ||
      selected !== installed.mode ||
      !!status?.missing)
  );
  const showConnect = !!runtime.current && !!target && (!installed || changed || installed.engine !== runtime.current);
  const canAttach = showConnect && !blocked && !incompatible && !status?.legacy && !status?.issue;

  const onStatusRefreshed = useCallback((current: Status) => {
    setStatus(current);
    setSettings(current.settings);
  }, []);

  const onRecoveryDetected = useCallback((nextEngine: Engine) => {
    setRuntime((prev) => ({ ...prev, ...nextEngine, recovery: true }));
  }, []);

  const { mutate } = useOperation({
    appid,
    revisionRef: revision,
    setUncertain,
    onStatusRefreshed,
    onRecoveryDetected,
  });

  function notify(text: string) {
    const localized = localizeText(text);
    setMessage(localized);
    toaster.toast({ title, body: localized });
  }

  async function run(label: string, action: () => Promise<void>, track = false, global = false) {
    if (busy) return;
    const focused = typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null);
    setActivity(label);
    setGlobalAction(global);
    if (global) setEngineNote("");
    else setMessage("");
    let activePoll = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const info = await progress();
        if (activePoll && info.stage) setActivity(`${info.percent}% · ${info.stage}`);
      } catch {
        /* Older Loader: keep the current activity label. */
      }
      if (activePoll) timer = setTimeout(poll, 600);
    };
    if (track) timer = setTimeout(poll, 350);
    try {
      await action();
    } catch (e) {
      const error = `${label} ${reason(e)}`;
      if (global) setEngineNote(error);
      else notify(error);
    } finally {
      activePoll = false;
      clearTimeout(timer!);
      setActivity("");
      if (focused && typeof requestAnimationFrame !== "undefined") {
        requestAnimationFrame(() => {
          if (focused.isConnected && document.activeElement === document.body) focused.focus({ preventScroll: true });
        });
      }
    }
  }

  async function checkPlugin() {
    if (checking || busy) return;
    setChecking(true);
    setRelease({});
    setUpdateMessage(tr("Checking GitHub…", "Проверка GitHub…"));
    try {
      const result = await within(checkUpdate(), 35);
      if (!result.version && !result.message) throw new Error("Empty release information.");
      setRelease(result);
      setUpdateMessage(
        result.version ? `Version ${result.version} available. Select Update plugin below.` : result.message!,
      );
    } catch (e) {
      setUpdateMessage(`GitHub check failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setChecking(false);
    }
  }

  async function updatePlugin() {
    if (blocked || checking || !release.version) return;
    setUpdating(true);
    setUpdateMessage(tr("Downloading and verifying plugin…", "Загрузка и проверка плагина…"));
    try {
      const update = await within(prepareUpdate(release.version), 100);
      setUpdateMessage(tr("Requesting Decky confirmation…", "Запрос подтверждения в Decky…"));
      await within(promptUpdate(update), 15);
      setUpdateMessage(
        tr(
          "Confirm the update in Decky. If cancelled, select Update plugin again.",
          "Подтвердите обновление в Decky. После отмены можно повторить.",
        ),
      );
    } catch (e) {
      setUpdateMessage(`Update failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setUpdating(false);
    }
  }

  async function select(id: string) {
    const token = ++selection.current;
    confirm("");
    setUndo(undefined);
    setField("");
    setPresetName("");
    const localPresets = id ? readLocalPresets(id) : {};
    setPresets(localPresets);
    setAppid(id);
    setStatus(undefined);
    setExe("");
    setPlan(undefined);
    setMode("Auto");
    setSettings({});
    setProfileNote("");
    if (!id) return;
    const next = await within(getStatus(id), 30);
    if (token !== selection.current) return;
    revision.current = next.revision;
    const history = [id, ...recent.filter((item) => item !== id)].slice(0, 8);
    setRecent(history);
    try {
      localStorage.setItem("dnr.recent", JSON.stringify(history));
    } catch {
      /* session only */
    }
    const current = next.manifest;
    setStatus(next);
    setSettings(next.settings);
    setMode(current?.request ?? current?.mode ?? "Auto");
    setExe(current?.exe ?? next.targets?.find((t) => t.label === "Recommended")?.exe ?? next.targets?.[0]?.exe ?? "");
    // Hydrate server-side presets (merging any legacy localStorage presets).
    void within(getPresets(id), 5)
      .then((serverPresets) => {
        if (token !== selection.current || !serverPresets || typeof serverPresets !== "object") return;
        const merged: PresetsMap = { ...localPresets, ...serverPresets };
        setPresets(merged);
      })
      .catch(() => {
        /* localStorage fallback already loaded */
      });
  }

  async function refresh() {
    setLibraryNote(tr("Reading Steam library…", "Сканирование библиотеки Steam…"));
    try {
      const result = visibleGames((await within(listGames(), 30)).games);
      setGames(result);
      setLibraryNote(result.length ? "" : tr("No games found.", "Игры не найдены."));
      opened.current = false;
      if (appid && (!auto || !runningGame(result, Router))) {
        await select(result.some((g) => g.appid === appid) ? appid : "");
      }
    } catch (e) {
      setLibraryNote(`Library unavailable: ${String(e)}`);
    }
  }

  function receive(next: Job | null) {
    if (!next?.id) throw new Error(tr("Installation status unavailable. Retrying…", "Статус недоступен. Повторяем…"));
    if (next.running) {
      setJob({ ...next });
      return;
    }
    setJob(undefined);
    if (next.current && draft.completed !== next.id) {
      setPlan(undefined);
      changeDraft({ ...defaults, completed: next.id });
      setRuntime((old) => ({ ...old, current: next.current! }));
      setUpgrade({});
    }
    setEngineNote(localizeText(next.message) || "Installation ended without a result. Check local files.");
  }

  useEffect(() => {
    void refresh(); // Library errors and slow Steam scans must not gate the engine.
    let mounted = true;
    async function readLocal() {
      try {
        const localStatus = await within(engineStatus(), 15);
        if (!mounted) return;
        setRuntime(localStatus);
        changeDraft({ versions: localStatus.engines });
        if (localStatus.job) receive(localStatus.job);
      } catch (e) {
        if (mounted) setEngineNote(`Local check failed: ${reason(e)}`);
      } finally {
        if (mounted) setActivity("");
      }
    }
    void readLocal();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!job?.running || !visible) return;
    let mounted = true;
    const timer = setTimeout(async () => {
      try {
        const next = await within(engineJob(), 15);
        if (mounted) {
          const missingStart = job.id === "pending" && next === null;
          // Allow a delayed start to arrive (5 polls × 600 ms), then confirm
          // absence via the full status. Never replay a mutating RPC here.
          const emptyPolls = (job.emptyPolls ?? 0) + 1;
          if (missingStart && emptyPolls < 5) {
            setJob({ ...job, emptyPolls });
          } else if (missingStart || (job.id !== "pending" && next && next.id !== job.id)) {
            const latest = await within(engineStatus(), 15);
            if (!mounted) return;
            setRuntime(latest);
            if (missingStart && latest.job === null) {
              setJob(undefined);
              setEngineNote(
                tr("No installation job found. You can retry.", "Задание установки не найдено. Можно повторить."),
              );
            } else receive(latest.job ?? null);
          } else receive(next);
        }
      } catch (e) {
        if (mounted) {
          setJob({ ...job, emptyPolls: 0, stage: `${unknownText} ${reason(e)}` });
          setEngineNote(unknownText);
        }
      }
    }, 600);
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [job, visible]);

  const mountedOnce = useRef(false);
  useEffect(() => {
    if (!visible) return;
    let closed = false;
    const item = pending();
    if (item && item.id === resuming?.id) {
      setUncertain(true);
      void (async () => {
        let attempts = 0;
        while (!closed && attempts < 120) {
          attempts++;
          try {
            if (isInFlight()) {
              await wait(800);
              continue;
            }
            const rec = await within(operationStatus(item.id, true), 5);
            if (rec && !rec.running) {
              await select(item.appid).catch(() => {});
              if (closed) return;
              rememberPending();
              setUncertain(false);
              notify(
                rec.error ||
                  tr(
                    "Check files and Steam options after interruption.",
                    "Проверьте файлы и параметры Steam после прерывания.",
                  ),
              );
              return;
            }
          } catch {
            /* retry on next poll */
          }
          await wait(1500);
        }
        if (!closed) {
          rememberPending();
          setUncertain(false);
        }
      })();
    }
    if (mountedOnce.current) {
      const token = selection.current;
      const expectedRev = revision.current;
      void within(engineStatus(), 15)
        .then((value) => {
          if (closed) return;
          setRuntime(value);
          if (value.job) receive(value.job);
        })
        .catch(() => setEngineNote(unknownText));
      if (appid && !writes.current.active && !item && !activity) {
        void within(getStatus(appid), 15)
          .then((next) => {
            if (
              closed ||
              token !== selection.current ||
              writes.current.active ||
              pending() ||
              revision.current !== expectedRev
            ) {
              return;
            }
            const revChanged = next.revision !== revision.current;
            revision.current = next.revision;
            setStatus(next);
            setSettings(next.settings);
            if (revChanged) {
              setPlan(undefined);
              const current = next.manifest;
              if (current) {
                setMode(current.request ?? current.mode ?? "Auto");
                setExe(current.exe);
              }
            }
          })
          .catch((e) => notify(reason(e)));
      }
    }
    mountedOnce.current = true;
    return () => {
      closed = true;
    };
  }, [visible]);

  function installGlobal(expected = "") {
    void run(
      "Preparing DLSSNR-AMD…",
      async () => {
        try {
          receive(await within(startEngine(expected ? "latest" : engine, local, expected), 15));
        } catch (error) {
          if (!reason(error).startsWith("Timed out") && !reason(error).startsWith("Время ожидания")) throw error;
          setJob({ id: "pending", running: true, stage: unknownText, percent: 0 });
        }
      },
      false,
      true,
    );
  }

  async function findEngine() {
    setUpgrade({});
    const next = await within(checkEngine(), 35);
    setUpgrade(next);
    setEngineNote(next.message || "Engine check returned no result.");
  }

  // alwaysRender keeps Content mounted when the QAM closes. Resolve once per
  // opening, not on every render: do not interrupt a save or a pending reconnection.
  useEffect(() => {
    if (!visible || !auto) {
      opened.current = false;
      return;
    }
    if (opened.current || !games.length || busy) return;
    opened.current = true;
    if (saving || changed || pending()) return;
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
          setLive(tr(`Saved NR ${value}. Waiting for the engine…`, `Сохранено NR ${value}. Ждём движок…`));
          timer = setTimeout(() => void check(false), 2300);
          return;
        }
        const notes = {
          confirmed: tr(
            `Engine confirmed NR ${value} switch. This does not verify image output.`,
            `Движок подтвердил NR ${value}. Это не проверка изображения.`,
          ),
          override: tr(
            "In-game override detected. Check NR Control or F6, then switch again.",
            "Состояние изменено в игре. Проверьте NR Control или F6 и переключите ещё раз.",
          ),
          unchanged: tr(
            `INI already ${value}. No switch expected. F6 can override this for the session.`,
            `В INI уже ${value}. Изменения не ожидается. F6 меняет состояние в сессии.`,
          ),
          "no-log": tr(
            "No engine log. Check game EXE and Steam launch options, then restart the game.",
            "Нет журнала движка. Проверьте EXE и параметры Steam и перезапустите игру.",
          ),
          unconfirmed: tr(
            "Switch not confirmed. Resume gameplay for a few seconds, then reopen. Check the game EXE and launch options.",
            "Переключение не подтверждено. Вернитесь в игру на несколько секунд и откройте панель снова. Проверьте EXE и параметры запуска.",
          ),
        };
        setLive(notes[result.state]);
      } catch {
        if (!cancelled) setLive(tr("Cannot check the engine log.", "Не удалось проверить журнал движка."));
      }
    };
    void check(true);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [visible, appid, status]);

  function steamResult(install: boolean, launch: string, text: string) {
    setReceipt(recordSteam(appid, install, launch, text, !!(game?.account && game.shortcut)));
  }

  async function apply() {
    if (!canAttach) return;
    if (running()) return notify(tr("Close the game, then try again.", "Закройте игру и повторите."));
    const preview = plan ?? (await within(filePlan(appid, exe, mode, runtime.current), 120));
    if (!plan) {
      setPlan(preview);
      return;
    }
    if (running()) return notify(tr("Close the game, then try again.", "Закройте игру и повторите."));
    setPlan(undefined);
    const deploy = () =>
      mutate(
        (id, rev) =>
          attachGame(appid, exe, mode, preview.token, runtime.current, installed ? preview.launch : null, id, rev),
        120,
      );
    if (installed && game) {
      const { result, launch } = await reconnect(game, installed.launch, preview.launch, async () => {
        if (running()) throw new Error(tr("Close the game, then try again.", "Закройте игру и повторите."));
        return deploy();
      });
      steamResult(true, result.launch, launch);
      notify(`${result.message} Steam: ${localizeText(launch)}`);
    } else {
      const result = await deploy();
      steamResult(true, result.launch, unknownText);
      const launch = await configureLaunch(appid, true, result.launch, game);
      steamResult(true, result.launch, launch);
      notify(`${result.message} Steam: ${localizeText(launch)}`);
    }
    setGames((old) => old.map((g) => (g.appid === appid ? { ...g, managed: true } : g)));
    await select(appid);
  }

  async function chooseExe() {
    const file = await openFilePicker(
      FileSelectionType.FILE,
      game?.install_dir || runtime.home,
      true,
      true,
      undefined,
      ["exe"],
    );
    const next = await within(pickExe(appid, file.realpath || file.path), 30);
    revision.current = next.revision;
    setStatus(next);
    setSettings(next.settings);
    setExe(file.realpath || file.path);
    setMessage("");
    setPlan(undefined);
  }

  async function uninstall() {
    if (running()) return notify(tr("Close the game, then try again.", "Закройте игру и повторите."));
    confirm("");
    const result = await mutate((id, rev) => remove(appid, id, rev), 120);
    steamResult(false, "", unknownText);
    const launch = await configureLaunch(appid, false, undefined, game);
    steamResult(false, "", launch);
    notify(
      `${tr("Files removed", "Файлы удалены")}: ${result.removed.join(", ") || "—"}. ${tr("Originals restored", "Оригиналы возвращены")}: ${result.restored.join(", ") || "—"}. ${tr("Kept", "Сохранено")}: ${result.preserved.join(", ") || "—"}. ${result.backup}. Steam: ${localizeText(launch)}`,
    );
    setGames((old) =>
      old.filter((g) => g.appid !== appid || !g.outside).map((g) => (g.appid === appid ? { ...g, managed: false } : g)),
    );
    await select(game?.outside ? "" : appid);
  }

  async function reset() {
    confirm("");
    if (statusRef.current) setUndo(statusRef.current.settings);
    const result = await mutate((id, rev) => resetProfile(appid, id, rev));
    revision.current = result.revision;
    setStatus((current) => current && { ...current, ...result });
    setSettings(result.settings);
    setProfileNote(tr("Profile reset.", "Профиль сброшен."));
  }

  // Start immediately. While Decky is writing, merge slider bursts into the
  // next patch. Never send an old snapshot of the in-game NR switch.
  async function change(key: string, value: string) {
    const currentStatus = statusRef.current;
    if (uncertain || !currentStatus) return;
    const queue = writes.current;
    setField(key);
    if (key === "Style" && !queue.active) setUndo(currentStatus.settings);
    queue.pending[key] = value;
    setSettings((old) => {
      const next = { ...old, [key]: value };
      if (isQualityExcluded(next.Model, next.ModelQuality)) next.ModelQuality = "0";
      return next;
    });
    if (queue.active) return;
    queue.active = true;
    setSaving(true);
    setProfileNote("");
    let confirmed = currentStatus.settings;
    try {
      while (Object.keys(queue.pending).length) {
        const patch = queue.pending;
        queue.pending = {};
        const result = await mutate((id, rev) => saveSettings(appid, patch, id, rev));
        revision.current = result.revision;
        confirmed = result.settings;
        setStatus(
          (current) =>
            current && { ...current, ...result, bypass: patch.NeuralUplift === "1" ? false : current.bypass },
        );
      }
      setProfileNote(
        running()
          ? tr("Saved. Resume gameplay for the engine to reload.", "Сохранено. Вернитесь в игру для применения.")
          : tr("Saved. Applies at launch.", "Сохранено. Применится при запуске."),
      );
    } catch (e) {
      queue.pending = {};
      try {
        const next = await within(getStatus(appid), 15);
        confirmed = next.settings;
        revision.current = next.revision;
        setStatus(next);
      } catch {
        confirmed = statusRef.current?.settings ?? confirmed;
      }
      const error = `Save failed: ${reason(e)} Check the profile before continuing.`;
      setProfileNote(error);
      notify(error);
    } finally {
      queue.active = false;
      setSettings(confirmed);
      setStatus((current) => current && { ...current, settings: confirmed });
      setSaving(false);
    }
  }

  async function recall(values: Settings, saveUndo = false) {
    if (uncertain) return;
    const prevSettings = statusRef.current?.settings ?? settings;
    const patch = Object.fromEntries(
      Object.entries(values).filter(
        ([k, v]) => k in initial && v !== settings[k] && (k !== "ModelQuality" || installed?.layers),
      ),
    );
    if (!Object.keys(patch).length) return;
    if (saveUndo) setUndo(prevSettings);
    const result = await mutate((id, rev) => saveSettings(appid, patch, id, rev));
    revision.current = result.revision;
    setStatus((current) => current && { ...current, ...result });
    setSettings(result.settings);
  }

  function handleSavePreset(slot: "A" | "B", name: string) {
    const next = { ...presets, [slot]: { name, values: settings } };
    setPresets(next);
    setPresetName("");
    try {
      localStorage.setItem(`dnr.presets.${appid}`, JSON.stringify(next));
    } catch {
      /* backend persistence below */
    }
    void within(savePreset(appid, slot, name, settings), 10)
      .then((saved) => setPresets(saved))
      .catch(() => {
        /* localStorage already updated */
      });
  }

  function handleDeletePreset(slot: "A" | "B") {
    const next = { ...presets };
    delete next[slot];
    setPresets(next);
    try {
      localStorage.setItem(`dnr.presets.${appid}`, JSON.stringify(next));
    } catch {
      /* ignore */
    }
    void within(deletePreset(appid, slot), 10)
      .then((updated) => setPresets(updated))
      .catch(() => {
        /* localStorage already updated */
      });
  }

  const gameMessage = (!globalAction && activity) || message;
  const engineMessage = job?.running ? `${job.percent}% · ${job.stage}` : (globalAction && activity) || engineNote;
  const maintenance = service || !runtime.current || !games.length;
  const profileProps = {
    settings,
    layers: !!installed?.layers,
    disabled: busy || !!status?.issue || !!status?.missingFiles?.includes("dlssnr-amd.ini"),
    change,
    note: saving ? tr("Saving…", "Сохранение…") : profileNote,
    field,
  };

  const recentRank = useMemo(() => new Map(recent.map((id, index) => [id, index])), [recent]);
  const currentAccount = accountId();
  const choices = useMemo(() => {
    const query = search.toLowerCase();
    const rankOf = (g: Game) =>
      active.has(Number(g.appid.split("-").pop()))
        ? -2
        : g.managed
          ? -1
          : (recentRank.get(g.appid) ?? 99);
    return games
      .filter((g) => g.appid === appid || g.name.toLowerCase().includes(query))
      .sort((a, b) => rankOf(a) - rankOf(b));
  }, [games, appid, search, active, recentRank]);

  const selectGame = (
    <>
      {!!games.length && (
        <Row>
          <DropdownItem
            {...stacked}
            label={tr("Steam & non-Steam games", "Игры Steam и сторонние")}
            disabled={blocked}
            rgOptions={[
              { label: tr("Choose game", "Выбрать игру"), data: "" },
              ...choices.map((g) => {
                const isRunning = active.has(Number(g.appid.split("-").pop()));
                const prefix = g.outside
                  ? tr("Outside library · ", "Вне библиотеки · ")
                  : isRunning
                    ? "▶ "
                    : g.managed
                      ? "✓ "
                      : "";
                const displayName = g.account
                  ? currentAccount && currentAccount === g.account
                    ? `Non-Steam · ${g.name}`
                    : `Non-Steam · ${g.name} · ${g.account} · ${g.shortcut || g.install_dir || g.appid}`
                  : g.name;
                return { data: g.appid, label: prefix + displayName };
              }),
            ]}
            selectedOption={appid}
            onChange={({ data }) => void run("Scanning game…", () => select(data))}
          />
        </Row>
      )}
      {libraryNote && <Note>{libraryNote}</Note>}
      {game && !running() && !!active.size && (
        <Note tone="warn">{tr("Editing a different game than the one running.", "Вы редактируете не запущенную игру.")}</Note>
      )}
      {game?.outside && (
        <Note tone="warn">
          {tr(
            "Outside Steam library. Check the drive, then refresh.",
            "Нет в библиотеке Steam. Проверьте диск и обновите список.",
          )}
        </Note>
      )}
    </>
  );

  const library = (
    <>
      <Row>
        <ToggleField
          {...stacked}
          label={tr("Auto-select running game", "Автовыбор запущенной игры")}
          disabled={blocked}
          checked={auto}
          onChange={(on) => {
            setAuto(on);
            try {
              localStorage.setItem(autoKey, on ? "1" : "0");
            } catch {
              notify("Session only.");
            }
          }}
        />
      </Row>
      {games.length > 1 && (
        <Row>
          <TextField
            label={tr("Search games", "Поиск игр")}
            value={search}
            onChange={(e) => setSearch(e.currentTarget.value)}
          />
        </Row>
      )}
      <Action disabled={blocked} click={() => void run("Refreshing…", refresh)}>
        {tr("Refresh library", "Обновить библиотеку")}
      </Action>
    </>
  );

  const recovery = runtime.recovery || status?.recovery;
  const unsupportedGpu = runtime.gpu && (runtime.gpu.status === "amd-other" || runtime.gpu.status === "non-amd");
  const tools = maintenance ? (
    <MaintenancePanel
      runtime={runtime}
      engine={engine}
      advanced={advanced}
      local={local}
      versions={versions}
      job={job}
      busy={busy}
      blocked={blocked}
      checking={checking}
      engineMessage={engineMessage}
      upgrade={upgrade}
      release={release}
      updateMessage={updateMessage}
      onInstallGlobal={installGlobal}
      onCancelEngine={() => {
        void within(cancelEngine(), 10).catch(() => {});
      }}
      onVerifyCache={() =>
        void run(
          "SHA-256…",
          async () => setEngineNote(`SHA-256 OK · ${await within(verifyCache(), 120)}`),
          false,
          true,
        )
      }
      onFindEngine={() => void run("Checking engine…", findEngine, false, true)}
      onChangeDraft={changeDraft}
      onRunGlobal={(label, action) => void run(label, action, false, true)}
      onCheckPlugin={checkPlugin}
      onUpdatePlugin={updatePlugin}
    />
  ) : null;

  return (
    <>
      {!runtime.current && tools}
      <PanelSection title={tr("Game", "Игра")}>
        {unsupportedGpu && !maintenance && (
          <Note tone="warn">
            {tr(
              "AMD RDNA 4 (RX 9000) required. Detected GPU may not be supported.",
              "Требуется AMD RDNA 4 (RX 9000). Обнаруженный GPU может не поддерживаться.",
            )}
          </Note>
        )}
        {selectGame}
        {uncertain && <Note tone="warn">{unknownText}</Note>}
        {recovery && (
          <Action
            disabled={!!activity || uncertain}
            click={() =>
              void run("Recovering…", async () => {
                await within(recoverFiles(), 30);
                setRuntime(await within(engineStatus(), 15));
                await select(appid);
              })
            }
          >
            {tr("Retry interrupted file recovery", "Повторить восстановление файлов")}
          </Action>
        )}
        {gameMessage && <Note>{gameMessage}</Note>}
        {installed && (
          <Note>
            {installed.exe} · {installed.mode} · {installed.engine}
          </Note>
        )}
        {status?.writable === false && (
          <Note tone="error">{tr("Game folder is read-only.", "Папка игры недоступна для записи.")}</Note>
        )}
        {status?.bypass && (
          <Note tone="warn">{tr("Compare → Apply NR is off in the game INI.", "В INI отключён Compare → Apply NR.")}</Note>
        )}
        {status?.renodxDisabled && (
          <Note tone="warn">
            {tr(
              "RenoDX.Enabled is 0 in the game INI. Toggle Neural rendering ON to re-enable it.",
              "В INI отключён RenoDX.Enabled = 0. Включите тумблер «Нейрорендеринг», чтобы активировать.",
            )}
          </Note>
        )}
        {status?.issue && <Note tone="error">{status.issue}</Note>}
        {status?.exeMissing && <Note tone="warn">{explanations["missing-exe"]}</Note>}
        {visible && game && status && (
          <Session key={appid} appid={appid} installed={installed} details={details} requested={settings.Model} />
        )}
        {installed && (
          <>
            <Profile {...profileProps} quick />
            {!saving && live && <Note>{live}</Note>}
            <SectionToggle open={details} click={() => setDetails(!details)}>
              {tr("Diagnostics", "Диагностика")}
            </SectionToggle>
            <SectionToggle
              open={profile}
              click={() => {
                setProfile(!profile);
                confirm("");
              }}
            >
              {tr("Profile & comparison", "Профиль и сравнение")}
            </SectionToggle>
            <SectionToggle
              open={files}
              click={() => {
                setFiles(!files);
                confirm("");
              }}
            >
              {tr("Connection & files", "Подключение и файлы")}
            </SectionToggle>
          </>
        )}
        {status?.external && (
          <>
            <Note tone="warn">
              {tr(
                "External INI edits · last agreed → game. Accepting also approves the file hash for replacement on update or removal. Back up custom edits.",
                "Внешние изменения INI · было → в игре. Выбор разрешает замену файла при обновлении или удалении. Сохраните свою копию.",
              )}
              {Object.entries(status.external.changes).map(([name, [a, b]]) => (
                <div key={name} style={{ overflowWrap: "anywhere" }}>
                  {name}: {a ?? "—"} → {b ?? "—"}
                </div>
              ))}
              {shortHash(status.external.hash, fullIniHash)}
            </Note>
            <Action click={() => setFullIniHash((v) => !v)}>
              {fullIniHash
                ? tr("Hide full SHA-256", "Скрыть полный SHA-256")
                : tr("Show full SHA-256", "Показать полный SHA-256")}
            </Action>
            {(["game", "profile"] as const).map((key) => (
              <Action
                key={key}
                disabled={blocked}
                click={() =>
                  void run("INI…", async () => {
                    await mutate((id, rev) => resolveIni(appid, key, status.external!.hash, id, rev));
                    await select(appid);
                  })
                }
              >
                {key === "game" ? tr("Use game INI", "Взять из игры") : tr("Apply saved profile", "Применить профиль")}
              </Action>
            ))}
          </>
        )}
        {!installed && library}
      </PanelSection>
      {installed && profile && (
        <ProfilePanel
          game={game}
          installed={installed}
          status={status}
          settings={settings}
          blocked={blocked}
          profileProps={profileProps}
          undo={undo}
          presets={presets}
          presetName={presetName}
          confirmation={confirmation}
          onPresetNameChange={setPresetName}
          onSavePreset={handleSavePreset}
          onApplyPreset={(values) => void run("Profile…", () => recall(values, true))}
          onDeletePreset={handleDeletePreset}
          onUndo={(values) => void run("Undo…", () => recall(values, false))}
          onConfirm={confirm}
          onReset={() => void run("Resetting…", reset)}
        />
      )}
      {(!installed || files) && (
        <ConnectionPanel
          appid={appid}
          game={game}
          status={status}
          runtime={runtime}
          targets={targets}
          target={target}
          exe={exe}
          mode={mode}
          selected={selected}
          incompatible={incompatible}
          installed={installed}
          changed={changed}
          showConnect={showConnect}
          canAttach={canAttach}
          blocked={blocked}
          running={running()}
          plan={plan}
          confirmation={confirmation}
          receipt={receipt}
          library={library}
          onChooseExe={() => void run("Choosing EXE…", chooseExe)}
          onSelectExe={(nextExe) => {
            setExe(nextExe);
            setPlan(undefined);
          }}
          onSelectMode={(nextMode) => {
            setMode(nextMode);
            setPlan(undefined);
          }}
          onApply={() => void run("Connecting…", apply, true)}
          onCancelPlan={() => setPlan(undefined)}
          onAcceptLegacy={() =>
            void run("Backups…", async () => {
              if (!status?.legacy) return;
              await mutate((id, rev) => acceptLegacy(appid, status.legacy!.token, id, rev));
              await select(appid);
            })
          }
          onConfigureSteam={() =>
            void run("Steam…", async () => {
              if (!installed) return;
              const text = await configureLaunch(appid, true, installed.launch, game);
              steamResult(true, installed.launch, text);
              notify(text);
            })
          }
          onConfirm={confirm}
          onUninstall={() => void run("Restoring…", uninstall)}
          onRetrySteam={() =>
            void run("Steam…", async () => {
              if (!receipt) return;
              const targetGame = games.find((g) => g.appid === receipt.id);
              const current = await within(getStatus(receipt.id), 15);
              if (
                !!current.manifest !== receipt.install ||
                (receipt.install && current.manifest?.launch !== receipt.launch)
              ) {
                throw Error("Connection changed");
              }
              const text = await retrySteam(receipt, targetGame);
              setReceipt(recordSteam(receipt.id, receipt.install, receipt.launch, text, receipt.directShortcut));
              notify(text);
            })
          }
          onNotify={notify}
          onRunGame={(label, action) => void run(label, action)}
        />
      )}
      {!!runtime.current && (
        <PanelSection title={`DLSSNR-AMD · ${runtime.current}`}>
          {!maintenance && engineMessage && <Note>{engineMessage}</Note>}
          <SectionToggle open={service} click={() => setService(!service)}>
            {tr("Maintenance", "Обслуживание")}
          </SectionToggle>
        </PanelSection>
      )}
      {runtime.current && tools}
    </>
  );
}

export default definePlugin(() => ({
  name: title,
  alwaysRender: true,
  titleView: <div className={staticClasses.Title}>{title}</div>,
  content: <Content />,
  icon: <FaWandMagicSparkles />,
}));
