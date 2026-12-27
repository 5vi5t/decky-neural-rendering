// Decky's public API exposes neither launch options nor a plugin installer.
// Keep the two client integrations here and fail closed on unsupported builds.
export const launchOption = 'WINEDLLOVERRIDES="dxgi=n,b" %command%';

export type Game = { appid: string; name: string; install_dir: string; managed?: boolean; outside?: boolean;
  account?: string; shortcut?: string };

export function accountId() {
  try {
    const id = window.App?.GetCurrentUser()?.strSteamID;
    if (id) return String(BigInt.asUintN(32, BigInt(id)));
  } catch { /* Older clients may not expose the current user. */ }
}

export function visibleGames(games: Game[]) {
  const account = accountId();
  return games.filter(game => {
    if (game.account) return !account || account === game.account;
    if (game.managed) return true; // Keep removal reachable.
    try {
      const type = window.appStore?.GetAppOverviewByAppID(Number(game.appid))?.app_type;
      // Steam EAppType: game, demo or beta. Unknown: rely on the ACF filter.
      return !type || !!(type & (1 | 8 | 65536));
    } catch { return true; }
  });
}

type RunningApp = { appid: string | number };
type Apps = { MainRunningApp?: RunningApp; RunningApps?: RunningApp[] };

// Steam may return signed 32-bit shortcut IDs. Match only visible library
// entries; a shortcut ID alone does not distinguish different accounts.
export function runningIds(router?: Apps) {
  const ids = new Set<number>();
  let main = 0;
  try { main = Number(router?.MainRunningApp?.appid) >>> 0; } catch { /* Older client */ }
  if (main) ids.add(main);
  try {
    for (const app of router?.RunningApps ?? []) ids.add(Number(app.appid) >>> 0);
  } catch { /* MainRunningApp may still work. */ }
  return {main, ids};
}

export function runningGame(games: Game[], router?: Apps) {
  const {main, ids} = runningIds(router);
  const id = (g: Game) => Number(g.appid.split("-").pop());
  const matches = games.filter(g => id(g) && ids.has(id(g)));
  const primary = matches.filter(g => id(g) === main);
  const choices = primary.length ? primary : matches;
  return choices.length === 1 ? choices[0].appid : "";
}

async function readOptions(id: number, shortcut: boolean, expected?: string) {
  let subscription: { unregister(): void } | undefined;
  let timer: ReturnType<typeof setTimeout>;
  try {
    return await new Promise<string>((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("Steam app details unavailable")), 3000);
      subscription = SteamClient.Apps.RegisterForAppDetails(id, details => {
        // Steam's shortcut properties use strLaunchOptions too; only the setter differs.
        // An empty string is authoritative, including when verifying removal.
        const value = details.strLaunchOptions ?? (shortcut ? details.strShortcutLaunchOptions : undefined);
        if (typeof value === "string" && (expected === undefined || value === expected)) resolve(value);
      });
    });
  } finally {
    clearTimeout(timer!);
    subscription?.unregister();
  }
}

async function writeOptions(id: number, shortcut: boolean, value: string) {
  if (shortcut) await SteamClient.Apps.SetShortcutLaunchOptions(id, value);
  else await SteamClient.Apps.SetAppLaunchOptions(id, value);
  await readOptions(id, shortcut, value);
}

export async function configureLaunch(appid: string, installing: boolean, desired = launchOption, game?: Game): Promise<string> {
  const shortcut = appid.startsWith("shortcut-");
  const id = Number(shortcut ? appid.split("-")[2] : appid);
  const key = `dnr.launch.${appid}`;
  const fallback = installing ? `Set Steam launch options manually: ${desired}` : "Check your Steam launch options.";
  try {
    // Never overwrite a wrapper's arguments or edit a different Steam account.
    if (shortcut && !game?.shortcut) return installing ? `Set wrapper options manually: ${desired.replace("%command%", "").trim()}` : fallback;
    if (shortcut && game?.account !== accountId()) return fallback;
    if (!ownsAccount(key)) return fallback;
    const current = await readOptions(id, shortcut);
    const owned = localStorage.getItem(key);
    let next = desired;
    if (installing) {
      if (current === desired) return "Steam launch options already set.";
      if (current !== "" && current !== owned) return `Existing options kept. Merge manually: ${desired}`;
    } else {
      const args = owned ? gameArgs(current, owned) : undefined;
      if (args === undefined) {
        localStorage.removeItem(key);
        return "Steam launch options left unchanged.";
      }
      // Keep Steam's placeholder when the user added arguments after it.
      next = args.trim() ? `%command%${args}` : "";
    }
    await writeOptions(id, shortcut, next);
    if (installing) remember(key, next);
    else localStorage.removeItem(key);
    return installing ? "Steam launch options set." : "Steam launch options restored.";
  } catch {
    return fallback;
  }
}

// Only recognize a complete leading command followed by plain game arguments.
// The OptiScaler command is also a suffix of the ReShade INT4 command!
function gameArgs(current: string, command: string) {
  if (!command.endsWith("%command%") || !current.startsWith(command)) return undefined;
  const args = current.slice(command.length);
  if (args && (!/^[ \t]/.test(args) || /[\r\n;&|<>`$]|%command%|VK_ADD_LAYER_PATH|VK_INSTANCE_LAYERS|VK_LAYER_DLSSNR/i.test(args))) return undefined;
  return args;
}

// A reconnection must not commit new files and only then discover that
// Steam rejected the new layer path. Verify first; undo on deployment failure.
export async function reconnect<T>(game: Game, previous: string, desired: string, deploy: () => Promise<T>) {
  const {appid} = game;
  const shortcut = appid.startsWith("shortcut-");
  const id = Number(appid.split("-").pop());
  const key = `dnr.launch.${appid}`;
  if (shortcut && !game.shortcut) {
    return {result: await deploy(), launch: `Set wrapper options manually: ${desired.replace("%command%", "").trim()}`};
  }
  if (shortcut && game.account !== accountId()) throw new Error("Check the active Steam account.");
  if (!ownsAccount(key)) throw new Error("Check the active Steam account.");
  const current = await readOptions(id, shortcut);
  if (current === desired) return {result: await deploy(), launch: "Steam launch options already set."};
  const owned = localStorage.getItem(key);
  let next = desired;
  if (current && current !== owned) {
    if (gameArgs(current, desired) !== undefined || (previous === desired && !current.includes("VK_LAYER_DLSSNR_int4"))) {
      return {result: await deploy(), launch: `Custom options kept. Check: ${desired}`};
    }
    const args = owned === previous ? gameArgs(current, previous) : undefined;
    if (args === undefined) {
      throw new Error(`Custom Steam options kept. Replace the old DNR launch prefix first, keeping game arguments: ${desired}`);
    }
    next += args;
  }
  try {
    await writeOptions(id, shortcut, next);
    // Never claim ownership of appended arguments: removal must leave them alone.
    remember(key, desired);
    return {result: await deploy(), launch: "Steam launch options updated."};
  } catch (error) {
    if (error instanceof Uncertain) throw error;
    try {
      const now = await readOptions(id, shortcut);
      if (now === next) await writeOptions(id, shortcut, current);
      else if (now !== current) throw new Error("Options changed externally");
      if (owned) localStorage.setItem(key, owned);
      else localStorage.removeItem(key);
    } catch {
      throw new Error(`${String(error)} Steam rollback not confirmed. Check launch options: ${current || "(empty)"}`);
    }
    throw error;
  }
}

export type Update = { version: string; artifact: string; hash: string };

export async function promptUpdate(update: Update) {
  if (!window.DeckyBackend?.call) throw new Error("Use Decky Settings → Install from URL on this Loader version.");
  // Same request and InstallType.UPDATE as Decky Loader frontend/src/plugin.ts.
  await window.DeckyBackend.call("utilities/install_plugin", update.artifact, "Decky Neural Rendering", update.version, update.hash, 2);
}

// A v0.8 ownership key can still remove its own exact prefix, never a look-alike.
function ownsAccount(key: string) {
  if (!localStorage.getItem(key)) return true;
  const bound = localStorage.getItem(key + ".account");
  return !bound || bound === accountId();
}
function remember(key: string, value: string) {
  const owner = accountId();
  if (owner) localStorage.setItem(key + ".account", owner);
  else localStorage.removeItem(key + ".account");
  localStorage.setItem(key, value);
}
export class Uncertain extends Error {}

export type SteamReceipt = { id: string; install: boolean; launch: string; message: string; account: string };
const receiptKey = () => `dnr.receipt.${accountId() || "unknown"}`;
export function lastSteam(): SteamReceipt | undefined {
  try { return JSON.parse(localStorage.getItem(receiptKey()) || "null") ?? undefined; } catch { return; }
}
export function recordSteam(id: string, install: boolean, launch: string, message: string) {
  const receipt = {id, install, launch, message, account: accountId() || ""};
  try { localStorage.setItem(receiptKey(), JSON.stringify(receipt)); } catch { /* session only */ }
  return receipt;
}
export async function retrySteam(receipt: SteamReceipt, game?: Game) {
  if (!receipt.account || receipt.account !== accountId() || (game && game.appid !== receipt.id))
    throw new Error("Check the active Steam account.");
  return configureLaunch(receipt.id, receipt.install, receipt.launch, game);
}
