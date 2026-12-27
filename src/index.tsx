import {
  Router,
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow as Row,
  TextField,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { definePlugin, FileSelectionType, openFilePicker, toaster, useQuickAccessVisible } from "@decky/api";
import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { FaWandMagicSparkles } from "react-icons/fa6";
import { reconnect, configureLaunch, promptUpdate, runningGame, runningIds, visibleGames, type Game } from "./steam";
import { Profile, initial, space, stacked, Note, Action, tr, type Settings } from "./profile";
import { Uncertain, lastSteam, recordSteam, retrySteam } from "./steam";
import {
  Job,
  Engine,
  Plan,
  Status,
  Release,
  listGames,
  engineStatus,
  startEngine,
  engineJob,
  Receipt,
  filePlan,
  verifyCache,
  recoverFiles,
  operationStatus,
  attachGame,
  remove,
  resolveIni,
  acceptLegacy,
  pickExe,
  getStatus,
  liveStatus,
  saveSettings,
  resetProfile,
  checkUpdate,
  prepareUpdate,
  checkEngine,
  progress,
  within,
} from "./rpc";
import { Session, explanations } from "./session";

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
  return (
    (e instanceof Error ? e.message || e.name : typeof e === "string" ? e : "").trim() || "No response from Decky."
  );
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

// A reconnect may already have changed Steam. Wait for a definitive receipt
// before returning to reconnect(), which rolls back Steam on a known failure.
let inFlight: { appid: string; id: string } | undefined;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
function rememberPending(value?: typeof inFlight) {
  inFlight = value;
  try {
    if (value) localStorage.setItem("dnr.pending", JSON.stringify(value));
    else localStorage.removeItem("dnr.pending");
  } catch {
    /* session only */
  }
}
function pending() {
  try {
    return inFlight ?? (JSON.parse(localStorage.getItem("dnr.pending") || "null") as typeof inFlight);
  } catch {
    return inFlight;
  }
}
const unknown = tr("Result unknown. Reconciling…", "Результат неизвестен. Сверяем…");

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
  const [search, setSearch] = useState("");
  const [confirmation, confirm] = useState("");
  const [receipt, setReceipt] = useState(lastSteam);
  const [uncertain, setUncertain] = useState(!!pending());
  const [resuming] = useState(pending);
  const [, refreshRunning] = useState(0);
  useEffect(() => {
    if (!visible || !appid) return;
    const timer = setInterval(() => refreshRunning((n) => n + 1), 3000);
    return () => clearInterval(timer);
  }, [visible, appid]);
  const [field, setField] = useState("");
  const [undo, setUndo] = useState<Settings>();
  const [presets, setPresets] = useState<Record<string, { name: string; values: Settings }>>({});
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
  const [status, setStatus] = useState<Status>();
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
  const game = games.find((g) => g.appid === appid);
  const targets = status?.targets ?? [];
  const target = targets.find((t) => t.exe === exe);
  const installed = status?.manifest;
  const blocked = busy || saving;
  const selected = mode === "Auto" ? target?.automatic : mode;
  const incompatible = selected === "OptiScaler" && target?.architecture === "x86";
  const changed =
    installed &&
    (installed.exe !== exe ||
      (installed.request ?? installed.mode) !== mode ||
      selected !== installed.mode ||
      !!status?.missing);
  const showConnect = !!runtime.current && !!target && (!installed || changed || installed.engine !== runtime.current);
  const canAttach = showConnect && !blocked && !incompatible && !status?.legacy && !status?.issue;

  function notify(text: string) {
    setMessage(text);
    toaster.toast({ title, body: text });
  }
  async function run(label: string, action: () => Promise<void>, track = false, global = false) {
    if (busy) return;
    const focused = typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null);
    setActivity(label);
    setGlobalAction(global);
    if (global) setEngineNote("");
    else setMessage("");
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const info = await progress();
        if (active && info.stage) setActivity(`${info.percent}% · ${info.stage}`);
      } catch {
        /* Older Loader: keep the current activity label. */
      }
      if (active) timer = setTimeout(poll, 600);
    };
    if (track) timer = setTimeout(poll, 350);
    try {
      await action();
    } catch (e) {
      const error = `${label} ${reason(e)}`;
      if (global) setEngineNote(error);
      else notify(error);
    } finally {
      active = false;
      clearTimeout(timer!);
      setActivity("");
      if (focused && typeof requestAnimationFrame !== "undefined")
        requestAnimationFrame(() => {
          if (focused.isConnected && document.activeElement === document.body) focused.focus({ preventScroll: true });
        });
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
    try {
      setPresets(JSON.parse(localStorage.getItem(`dnr.presets.${id}`) || "{}"));
    } catch {
      setPresets({});
    }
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
          setJob({ ...job, emptyPolls: 0, stage: `${unknown} ${reason(e)}` });
          setEngineNote(unknown);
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
        while (!closed) {
          try {
            if (inFlight) {
              await wait(800);
              continue;
            }
            const receipt = await within(operationStatus(item.id, true), 5);
            if (receipt && !receipt.running) {
              await select(item.appid);
              if (closed) return;
              rememberPending();
              setUncertain(false);
              notify(
                receipt.error ||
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
      })();
    }
    if (mountedOnce.current) {
      const token = selection.current;
      void within(engineStatus(), 15)
        .then((value) => {
          if (closed) return;
          setRuntime(value);
          if (value.job) receive(value.job);
        })
        .catch(() => setEngineNote(unknown));
      if (appid && !writes.current.active && !item && !activity) {
        void within(getStatus(appid), 15)
          .then((next) => {
            if (
              closed ||
              token !== selection.current ||
              writes.current.active ||
              pending() ||
              revision.current !== status?.revision
            )
              return;
            revision.current = next.revision;
            setStatus(next);
            setSettings(next.settings);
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
          if (!reason(error).startsWith("Timed out")) throw error;
          setJob({ id: "pending", running: true, stage: unknown, percent: 0 });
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
  async function mutate<T>(send: (id: string, rev: string) => Promise<Receipt<T>>): Promise<T> {
    if (pending()) throw new Uncertain(unknown);
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    rememberPending({ appid, id });
    let receipt: Receipt<T> | null = null;
    try {
      try {
        receipt = await within(send(id, revision.current), 15);
      } catch {
        /* query by id below */
      }
      if (!receipt || receipt.running) {
        setUncertain(true);
        while (!receipt || receipt.running) {
          try {
            receipt = (await within(operationStatus(id, true), 5)) as Receipt<T> | null;
          } catch {
            /* never repeat the write */
          }
          if (!receipt || receipt.running) await wait(1200);
        }
        // Refresh authoritative revision before processing any queued patch.
        while (true) {
          try {
            const current = await within(getStatus(appid), 15);
            setStatus(current);
            setSettings(current.settings);
            revision.current = current.revision;
            break;
          } catch {
            await wait(1500);
          }
        }
      }
      if (receipt.interrupted) {
        setRuntime(await engineStatus().catch(() => ({ ...runtime, recovery: true })));
        throw new Uncertain(
          receipt.error || tr("Interrupted. Check files and Steam.", "Операция прервана. Проверьте файлы и Steam."),
        );
      }
      if (receipt.error) throw new Error(receipt.error);
      if (!receipt.result) throw new Uncertain(unknown);
      return receipt.result;
    } finally {
      rememberPending();
      setUncertain(false);
    }
  }
  function steamResult(install: boolean, launch: string, text: string) {
    setReceipt(recordSteam(appid, install, launch, text));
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
      mutate((id, rev) =>
        attachGame(appid, exe, mode, preview.token, runtime.current, installed ? preview.launch : null, id, rev),
      );
    if (installed && game) {
      const { result, launch } = await reconnect(game, installed.launch, preview.launch, async () => {
        if (running()) throw new Error(tr("Close the game, then try again.", "Закройте игру и повторите."));
        return deploy();
      });
      steamResult(true, result.launch, launch);
      notify(`${result.message} Steam: ${launch}`);
    } else {
      const result = await deploy();
      steamResult(true, result.launch, unknown);
      const launch = await configureLaunch(appid, true, result.launch, game);
      steamResult(true, result.launch, launch);
      notify(`${result.message} Steam: ${launch}`);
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
    const result = await mutate((id, rev) => remove(appid, id, rev));
    steamResult(false, "", unknown);
    const launch = await configureLaunch(appid, false, undefined, game);
    steamResult(false, "", launch);
    notify(
      `${tr("Files removed", "Файлы удалены")}: ${result.removed.join(", ") || "—"}. ${tr("Originals restored", "Оригиналы возвращены")}: ${result.restored.join(", ") || "—"}. ${tr("Kept", "Сохранено")}: ${result.preserved.join(", ") || "—"}. ${result.backup}. Steam: ${launch}`,
    );
    setGames((old) =>
      old.filter((g) => g.appid !== appid || !g.outside).map((g) => (g.appid === appid ? { ...g, managed: false } : g)),
    );
    await select(game?.outside ? "" : appid);
  }
  async function reset() {
    confirm("");
    setUndo(status!.settings);
    const result = await mutate((id, rev) => resetProfile(appid, id, rev));
    revision.current = result.revision;
    setStatus((current) => current && { ...current, ...result });
    setSettings(result.settings);
    setProfileNote(tr("Profile reset.", "Профиль сброшен."));
  }
  // Start immediately. While Decky is writing, merge slider bursts into the
  // next patch. Never send an old snapshot of the in-game NR switch.
  async function change(key: string, value: string) {
    if (uncertain) return;
    const queue = writes.current;
    setField(key);
    if (key === "Style" && !queue.active) setUndo(status!.settings);
    queue.pending[key] = value;
    setSettings((old) => {
      const next = { ...old, [key]: value };
      if (next.Model === "CC_SMALL_FP8_OPTIMIZED" && next.ModelQuality === "1") next.ModelQuality = "0";
      return next;
    });
    if (queue.active) return;
    queue.active = true;
    setSaving(true);
    setProfileNote("");
    let confirmed = status!.settings;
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
        /* keep last confirmed snapshot */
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
  async function recall(values: Settings) {
    const patch = Object.fromEntries(
      Object.entries(values).filter(
        ([k, v]) => k in initial && v !== settings[k] && (k !== "ModelQuality" || installed?.layers),
      ),
    );
    if (Object.keys(patch).length) await mutate((id, rev) => saveSettings(appid, patch, id, rev));
    await select(appid);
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
  const active = runningIds(Router).ids;
  const rank = (g: Game) =>
    active.has(Number(g.appid.split("-").pop()))
      ? -2
      : g.managed
        ? -1
        : recent.includes(g.appid)
          ? recent.indexOf(g.appid)
          : 99;
  const choices = games
    .filter((g) => g.appid === appid || g.name.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => rank(a) - rank(b));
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
              ...choices.map((g) => ({
                data: g.appid,
                label:
                  (g.outside
                    ? tr("Outside library · ", "Вне библиотеки · ")
                    : rank(g) === -2
                      ? "▶ "
                      : g.managed
                        ? "✓ "
                        : "") +
                  (g.account
                    ? `Non-Steam · ${g.name} · ${g.account} · ${g.shortcut || g.install_dir || g.appid}`
                    : g.name),
              })),
            ]}
            selectedOption={appid}
            onChange={({ data }) => void run("Scanning game…", () => select(data))}
          />
        </Row>
      )}
      {libraryNote && <Note>{libraryNote}</Note>}
      {game && !running() && !!active.size && (
        <Note>{tr("Editing a different game than the one running.", "Вы редактируете не запущенную игру.")}</Note>
      )}
      {game?.outside && (
        <Note>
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
  const installButton = (
    <Action disabled={busy} click={() => installGlobal()}>
      {engine === "latest" ? tr("Install latest", "Установить последнюю") : `${tr("Install", "Установить")} ${engine}`}
    </Action>
  );
  const connect = (
    <>
      <Note>
        {tr(
          "Offline only. Never use with anti-cheat. Back up saves first.",
          "Только офлайн, без античита. Сначала скопируйте сохранения.",
        )}
      </Note>
      {plan && (
        <Note>
          {tr("Game copy / free", "Копия игры / свободно")}: {space(plan.size)} / {space(plan.free)} ·{" "}
          {tr("Backup / free", "Копии / свободно")}: {space(plan.backupSize)} / {space(plan.dataFree)}
          <br />
          {tr("Staging + copies needed", "Для подготовки и копий нужно")}: Decky{" "}
          {space(plan.size + plan.backupSize + (plan.shared ? plan.size : 0))} ·{" "}
          {plan.shared ? tr("shared volume", "общий том") : `Game ${space(plan.size)}`}
          <br />
          {plan.launch}
          {plan.code === "conflict" && (
            <>
              <br />
              {tr("Back up and replace:", "Создать копию и заменить:")}
              {Object.entries(plan.conflicts).map(([name, hash]) => (
                <div key={name} style={{ overflowWrap: "anywhere" }}>
                  {name} · {hash}
                </div>
              ))}
            </>
          )}
        </Note>
      )}
      {running() ? (
        <Note>{tr("Close the game, then try again.", "Закройте игру и повторите.")}</Note>
      ) : (
        <Action disabled={!canAttach} click={() => void run("Connecting…", apply, true)}>
          {!plan
            ? tr("Review files", "Проверить файлы")
            : plan.code === "conflict"
              ? tr("Confirm backup and replace", "Подтвердить замену с копией")
              : changed
                ? tr("Apply changes", "Применить изменения")
                : installed
                  ? tr(`Apply ${runtime.current} to game`, `Применить ${runtime.current}`)
                  : tr("Connect to game", "Подключить игру")}
        </Action>
      )}
      {plan && (
        <Action disabled={blocked} click={() => setPlan(undefined)}>
          {tr("Cancel", "Отмена")}
        </Action>
      )}
    </>
  );
  const recovery = runtime.recovery || status?.recovery;
  const tools = (
    <>
      {maintenance && (
        <>
          <PanelSection title="DLSSNR-AMD">
            <Note>
              <strong>AMD RDNA 4 only (Radeon RX 9000)</strong>
              <br />
              Steam Machine (RDNA 3) and Steam Deck (RDNA 2) are not supported.
            </Note>
            <Note>
              {tr(
                "Engine ≠ plugin ≠ game copy. Startup checks sizes only. Allow 6 GB working space. Install only if entitled.",
                "Движок ≠ плагин ≠ копия игры. При старте проверяется размер. Требуется 6 ГБ. Устанавливайте только при наличии прав.",
              )}
            </Note>
            <Note>
              Decky: {space(runtime.free)} · GitLab x64 + x86 ·{" "}
              {engine.startsWith("0.1.1")
                ? "~382 MB"
                : engine === "latest"
                  ? tr("size varies", "размер зависит от версии")
                  : "~232 MB"}{" "}
              + {local || "RankFTW · 310.9.16 · ~185 MB"}
            </Note>
            {runtime.current && (
              <Action
                disabled={busy}
                click={() =>
                  void run(
                    "SHA-256…",
                    async () => setEngineNote(`SHA-256 OK · ${await within(verifyCache(), 120)}`),
                    false,
                    true,
                  )
                }
              >
                {tr("Verify all cache files", "Проверить все файлы кеша")}
              </Action>
            )}
            {runtime.current && <Note>{`${runtime.current} · models installed`}</Note>}
            {!advanced && engineMessage && <Note>{engineMessage}</Note>}
            {!runtime.current && !advanced && installButton}
            <Row>
              <ButtonItem
                {...stacked}
                disabled={busy}
                onClick={() => void run("Checking engine…", findEngine, false, true)}
              >
                {tr("Check for engine updates", "Проверить обновления движка")}
              </ButtonItem>
            </Row>
            {runtime.current && upgrade.version && (
              <Row>
                <ButtonItem {...stacked} disabled={busy} onClick={() => installGlobal(upgrade.version)}>
                  {tr("Update engine ·", "Обновить движок ·")} {upgrade.version}
                </ButtonItem>
              </Row>
            )}
            <Row>
              <ButtonItem
                {...stacked}
                disabled={busy}
                onClick={() => {
                  changeDraft({ advanced: !advanced });
                }}
              >
                {advanced
                  ? tr("Hide advanced", "Скрыть дополнительные настройки")
                  : tr("Advanced · choose version", "Дополнительно · выбор версии")}
              </ButtonItem>
            </Row>
            {advanced && (
              <>
                <Row>
                  <DropdownItem
                    {...stacked}
                    label={tr("DLSSNR-AMD version", "Версия DLSSNR-AMD")}
                    disabled={busy}
                    selectedOption={engine}
                    rgOptions={[
                      { label: tr("Latest tested", "Последняя проверенная"), data: "latest" },
                      ...versions.map((data) => ({ label: data, data })),
                    ]}
                    onChange={({ data }) => changeDraft({ advanced: true, engine: data })}
                  />
                </Row>
                {engineMessage && <Note>{engineMessage}</Note>}
                <Note>
                  {tr(
                    "Model source · hiding Advanced keeps your choices.",
                    "Источник модели · скрытие настроек сохраняет выбор.",
                  )}
                </Note>
                {installButton}
                {local && <Note>{local}</Note>}
                <Row>
                  <ButtonItem
                    {...stacked}
                    disabled={busy}
                    onClick={() =>
                      void run(
                        "Choosing model…",
                        async () => {
                          if (local) changeDraft({ local: "" });
                          else {
                            const file = await openFilePicker(
                              FileSelectionType.FILE,
                              runtime.home,
                              true,
                              true,
                              undefined,
                              ["dll", "zip"],
                            );
                            changeDraft({ advanced: true, local: file.realpath || file.path });
                          }
                        },
                        false,
                        true,
                      )
                    }
                  >
                    {local
                      ? tr("Use model download", "Использовать загрузку модели")
                      : tr("Use local DLL or ZIP", "Выбрать локальную DLL или ZIP")}
                  </ButtonItem>
                </Row>
              </>
            )}
          </PanelSection>
          <PanelSection title={`${tr("Plugin updates", "Обновление плагина")} · ${runtime.version}`}>
            <Note>
              {updateMessage ||
                tr(
                  "Check for a newer plugin version. Game files stay unchanged.",
                  "Проверьте версию плагина. Файлы игр не изменятся.",
                )}
            </Note>
            <Row>
              <ButtonItem {...stacked} disabled={checking || busy} onClick={checkPlugin}>
                {tr("Check GitHub for updates", "Проверить обновления на GitHub")}
              </ButtonItem>
            </Row>
            {release.version && (
              <Row>
                <ButtonItem
                  {...stacked}
                  disabled={blocked}
                  label={tr("Confirm in Decky", "Подтвердите в Decky")}
                  onClick={updatePlugin}
                >
                  {tr("Update plugin ·", "Обновить плагин ·")} {release.version}
                </ButtonItem>
              </Row>
            )}
            {release.version && (
              <Note>{`https://github.com/5vi5t/decky-neural-rendering/releases/tag/v${release.version}`}</Note>
            )}
          </PanelSection>
        </>
      )}
    </>
  );
  return (
    <>
      {!runtime.current && tools}
      <PanelSection title={tr("Game", "Игра")}>
        {selectGame}
        {uncertain && <Note>{unknown}</Note>}
        {recovery && (
          <Action
            click={() =>
              void recoverFiles()
                .then(async () => {
                  setRuntime(await engineStatus());
                  await select(appid);
                })
                .catch((e) => notify(reason(e)))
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
          <Note>{tr("Game folder is read-only.", "Папка игры недоступна для записи.")}</Note>
        )}
        {status?.bypass && (
          <Note>{tr("Compare → Apply NR is off in the game INI.", "В INI отключён Compare → Apply NR.")}</Note>
        )}
        {status?.issue && <Note>{status.issue}</Note>}
        {status?.exeMissing && <Note>{explanations["missing-exe"]}</Note>}
        {visible && game && status && (
          <Session key={appid} appid={appid} installed={installed} details={details} requested={settings.Model} />
        )}
        {installed && (
          <>
            <Profile {...profileProps} quick />
            {!saving && live && <Note>{live}</Note>}
            <Action click={() => setDetails(!details)}>{tr("Diagnostics", "Диагностика")}</Action>
            <Action
              click={() => {
                setProfile(!profile);
                confirm("");
              }}
            >
              {tr("Profile & comparison", "Профиль и сравнение")}
            </Action>
          </>
        )}
        {status?.external && (
          <>
            <Note>
              {tr(
                "External INI edits · last agreed → game. Accepting also approves the file hash for replacement on update or removal. Back up custom edits.",
                "Внешние изменения INI · было → в игре. Выбор разрешает замену файла при обновлении или удалении. Сохраните свою копию.",
              )}
              {Object.entries(status.external.changes).map(([name, [a, b]]) => (
                <div key={name} style={{ overflowWrap: "anywhere" }}>
                  {name}: {a ?? "—"} → {b ?? "—"}
                </div>
              ))}
              {status.external.hash}
            </Note>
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
        <PanelSection title={tr("Game profile", "Профиль игры")}>
          <Note>
            {tr(
              "Auto-save. Compare one scene OFF → ON → OFF. Use split view for images, full screen for timings.",
              "Автосохранение. Сравните одну сцену ВЫКЛ → ВКЛ → ВЫКЛ. Разделение экрана — для картинки, полный экран — для замера.",
            )}
          </Note>
          <Note>
            {installed.layers
              ? tr(
                  "Quality per Optimized model. Balanced: Silver only.",
                  "Качество для каждой Optimized. Balanced только для Silver.",
                )
              : tr("Model Quality is fixed by this engine.", "Качество зафиксировано движком.")}
          </Note>
          <Profile {...profileProps} quick={false} />
          {undo && (
            <Action disabled={blocked || !!status?.external} click={() => void run("Undo…", () => recall(undo))}>
              {tr("Undo style / reset", "Отменить смену стиля / сброс")}
            </Action>
          )}
          <Note>
            {tr(
              "After comparison, keep two local snapshots for this game.",
              "После сравнения можно сохранить два варианта для игры на этом устройстве.",
            )}
          </Note>
          <Row>
            <TextField
              label={tr("Snapshot name", "Название варианта")}
              value={presetName}
              onChange={(e) => setPresetName(e.currentTarget.value.slice(0, 40))}
            />
          </Row>
          {["A", "B"].map((slot) => (
            <Fragment key={slot}>
              <Action
                disabled={blocked || !!status?.external || !presetName.trim()}
                click={() => {
                  const next = { ...presets, [slot]: { name: presetName.trim(), values: settings } };
                  try {
                    localStorage.setItem(`dnr.presets.${appid}`, JSON.stringify(next));
                    setPresets(next);
                    setPresetName("");
                  } catch {
                    notify(tr("Storage unavailable.", "Нет доступа к хранилищу."));
                  }
                }}
              >{`${tr("Save to", "Сохранить в")} ${slot} · ${presets[slot]?.name ?? "—"}`}</Action>
              {presets[slot] && (
                <Action
                  disabled={blocked || !!status?.external}
                  click={() => void run("Profile…", () => recall(presets[slot].values))}
                >{`${tr("Apply", "Применить")} ${slot} · ${presets[slot].name}`}</Action>
              )}
            </Fragment>
          ))}
          <Action disabled={blocked || !!status?.external} click={() => confirm("reset")}>
            {tr("Reset profile", "Сбросить профиль")}
          </Action>
          {confirmation === "reset" && (
            <>
              <Note>
                {game?.name} · {tr("Reset turns NR ON", "Сброс включит NR")}:{" "}
                {Object.entries(initial)
                  .map(([k, v]) => `${k}=${v}`)
                  .join(", ")}
              </Note>
              <Action disabled={blocked} click={() => void run("Resetting…", reset)}>
                {tr("Confirm reset", "Подтвердить сброс")}
              </Action>
              <Action click={() => confirm("")}>{tr("Cancel", "Отмена")}</Action>
            </>
          )}
        </PanelSection>
      )}
      {installed && (
        <Action
          click={() => {
            setFiles(!files);
            confirm("");
          }}
        >
          {tr("Connection & files", "Подключение и файлы")}
        </Action>
      )}
      {(!installed || files) && (
        <PanelSection title={tr("Connection", "Подключение")}>
          {installed && library}
          {game && status && (
            <>
              {game.account && !game.outside && (
                <Row>
                  <ButtonItem {...stacked} disabled={blocked} onClick={() => void run("Choosing EXE…", chooseExe)}>
                    {tr("Choose game EXE", "Выбрать EXE игры")}
                  </ButtonItem>
                </Row>
              )}
              {!!targets.length ? (
                <Row>
                  <DropdownItem
                    {...stacked}
                    label={tr("Game executable", "Исполняемый файл игры")}
                    disabled={blocked}
                    selectedOption={exe}
                    rgOptions={targets.map((t) => {
                      const path =
                        game.install_dir && t.exe.startsWith(game.install_dir + "/")
                          ? t.exe.slice(game.install_dir.length + 1)
                          : t.exe;
                      return { label: `${t.label ? t.label + " · " : ""}${path} · ${t.architecture}`, data: t.exe };
                    })}
                    onChange={({ data }) => {
                      setExe(data);
                      setPlan(undefined);
                    }}
                  />
                </Row>
              ) : (
                <Note>{tr("No compatible Windows executable found.", "Не найден совместимый Windows EXE.")}</Note>
              )}
              {targets.length > 0 && !target && (
                <Note>
                  {tr("Connected EXE missing. Select a replacement.", "Подключённый EXE не найден. Выберите замену.")}
                </Note>
              )}
              {target && (
                <>
                  <Note>{target.exe}</Note>
                  <Row>
                    <DropdownItem
                      {...stacked}
                      label={tr("Integration", "Интеграция")}
                      disabled={blocked}
                      selectedOption={mode}
                      rgOptions={["Auto", "OptiScaler", "ReShade"].map((data) => ({ label: data, data }))}
                      onChange={({ data }) => {
                        setMode(data);
                        setPlan(undefined);
                      }}
                    />
                  </Row>
                  {mode === "Auto" && <Note>Auto → {selected}</Note>}
                  {incompatible && (
                    <Note>
                      {tr(
                        "OptiScaler needs x64. Choose Auto or ReShade.",
                        "OptiScaler требует x64. Выберите Auto или ReShade.",
                      )}
                    </Note>
                  )}
                  <Note>
                    {tr("Auto clue (not proof)", "Подсказка Auto (не гарантия)")}: {target.hint || "—"} ·{" "}
                    {game.account ? tr("EXE folder", "папка EXE") : tr("game tree", "папка игры и вложенные")}
                  </Note>
                  {installed && showConnect && (
                    <Note>
                      {installed.exe} · {installed.mode} · {installed.engine} → {exe} · {selected} · {runtime.current}.{" "}
                      {tr(
                        "Controls still edit the current connection.",
                        "Профиль пока относится к текущему подключению.",
                      )}
                    </Note>
                  )}
                  {changed && (
                    <Note>
                      {tr(
                        "Close the game to reconnect. Your profile stays with this game.",
                        "Закройте игру для переподключения. Профиль останется у игры.",
                      )}
                    </Note>
                  )}
                  {showConnect
                    ? connect
                    : !runtime.current && (
                        <Note>{tr("Install DLSSNR-AMD above first.", "Сначала установите DLSSNR-AMD.")}</Note>
                      )}
                </>
              )}
            </>
          )}
          {installed && (
            <>
              <Note>
                {tr("Connected:", "Подключено:")} {installed.mode} · {installed.engine}
              </Note>
              {installed.exe !== exe && <Note>{installed.exe}</Note>}
              <Note>
                {tr("Expected Proton options:", "Ожидаемые параметры Proton:")} {installed.launch}
                <br />
                {tr("DXGI loads the host only.", "DXGI загружает только хост.")}{" "}
                {installed.mode === "OptiScaler"
                  ? tr("Enable DLSS, FSR or XeSS in-game.", "Включите DLSS, FSR или XeSS в игре.")
                  : tr(
                      "Use DirectX 10–12 and check Home → Add-ons.",
                      "Используйте DirectX 10–12 и проверьте Home → Add-ons.",
                    )}
              </Note>
              {!!status?.missing && (
                <Note>
                  {tr(
                    "Apply changes to repair missing files:",
                    "Для восстановления примените изменения. Отсутствует файлов:",
                  )}{" "}
                  {status.missing}
                </Note>
              )}
              {!!status?.missingFiles?.length && <Note>{status.missingFiles.join(", ")}</Note>}
              <Note>
                {tr("Free in game folder", "Свободно в папке игры")}: {space(status.free)} · {status.scanMs} ms
              </Note>
              {status.legacy && (
                <>
                  <Note>
                    {tr(
                      "Legacy connection: original history unknown. Check each backup yourself. — means you confirm there was no original. Cancel by leaving this section.",
                      "Старое подключение: история неизвестна. Проверьте копии самостоятельно. Прочерк означает, что вы подтверждаете отсутствие оригинала. Для отмены закройте раздел.",
                    )}{" "}
                    {installed.backup}
                    {Object.entries(status.legacy.states).map(([name, value]) => (
                      <div style={{ overflowWrap: "anywhere" }} key={name}>
                        {name}: {value.sha256 || "—"}
                      </div>
                    ))}
                  </Note>
                  <Action
                    disabled={blocked}
                    click={() =>
                      void run("Backups…", async () => {
                        await mutate((id, rev) => acceptLegacy(appid, status.legacy!.token, id, rev));
                        await select(appid);
                      })
                    }
                  >
                    {tr("I verified these originals and absences", "Подтверждаю оригиналы и их отсутствие")}
                  </Action>
                </>
              )}
              <Action
                disabled={blocked || running()}
                click={() =>
                  void run("Steam…", async () => {
                    const text = await configureLaunch(appid, true, installed.launch, game);
                    steamResult(true, installed.launch, text);
                    notify(text);
                  })
                }
              >
                {tr("Configure Steam launch", "Настроить запуск Steam")}
              </Action>
              <Action disabled={blocked || running() || !!status.legacy} click={() => confirm("remove")}>
                {tr("Remove from this game", "Отключить игру")}
              </Action>
              {confirmation === "remove" && (
                <>
                  <Note>
                    {game?.name} · {installed.exe} ·{" "}
                    {tr("Restore originals? Profile kept.", "Восстановить оригиналы? Профиль сохранится.")}
                  </Note>
                  <Action disabled={blocked} click={() => void run("Restoring…", uninstall)}>
                    {tr("Confirm removal", "Подтвердить отключение")}
                  </Action>
                  <Action click={() => confirm("")}>{tr("Cancel", "Отмена")}</Action>
                </>
              )}
            </>
          )}
          {receipt && (!appid || receipt.id === appid) && (
            <>
              <Note>
                Steam · {receipt.id} · {receipt.message}
              </Note>
              {receipt.account && (
                <Action
                  disabled={blocked || running()}
                  click={() =>
                    void run("Steam…", async () => {
                      const targetGame = games.find((g) => g.appid === receipt.id);
                      const current = await getStatus(receipt.id);
                      if (
                        !!current.manifest !== receipt.install ||
                        (receipt.install && current.manifest?.launch !== receipt.launch)
                      )
                        throw Error("Connection changed");
                      const text = await retrySteam(receipt, targetGame);
                      setReceipt(recordSteam(receipt.id, receipt.install, receipt.launch, text));
                      notify(text);
                    })
                  }
                >
                  {tr("Retry Steam only", "Повторить только Steam")}
                </Action>
              )}
            </>
          )}
        </PanelSection>
      )}
      {!!runtime.current && (
        <PanelSection title={`DLSSNR-AMD · ${runtime.current}`}>
          {!maintenance && engineMessage && <Note>{engineMessage}</Note>}
          <Action click={() => setService(!service)}>{tr("Maintenance", "Обслуживание")}</Action>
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
