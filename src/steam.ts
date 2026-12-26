// Decky's public API exposes neither launch options nor a plugin installer.
// Keep the two client integrations here and fail closed on unsupported builds.
export const launchOption = 'WINEDLLOVERRIDES="dxgi=n,b" %command%';

export type Game = { appid: string; name: string; install_dir: string; managed?: boolean;
  account?: string; shortcut?: string };

function accountId() {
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

export async function configureLaunch(appid: string, installing: boolean, desired = launchOption, game?: Game): Promise<string> {
  const shortcut = appid.startsWith("shortcut-");
  const id = Number(shortcut ? appid.split("-")[2] : appid);
  const key = `dnr.launch.${appid}`;
  const fallback = installing ? `Set Steam launch options manually: ${desired}` : "Check your Steam launch options.";
  try {
    // Never overwrite a wrapper's arguments or edit a different Steam account.
    if (shortcut && (!game?.shortcut || game.account !== accountId())) return fallback;
    const current = await readOptions(id, shortcut);
    if (installing) {
      if (current === desired) return "Steam launch options already set.";
      if (current !== "" && current !== localStorage.getItem(key)) return `Existing options kept. Merge manually: ${desired}`;
    } else if (!current || localStorage.getItem(key) !== current) {
      localStorage.removeItem(key);
      return "Steam launch options left unchanged.";
    }
    const next = installing ? desired : "";
    if (shortcut) SteamClient.Apps.SetShortcutLaunchOptions(id, next);
    else SteamClient.Apps.SetAppLaunchOptions(id, next);
    await readOptions(id, shortcut, next);
    if (installing) localStorage.setItem(key, next);
    else localStorage.removeItem(key);
    return installing ? "Steam launch options set." : "Steam launch options restored.";
  } catch {
    return fallback;
  }
}

export type Update = { version: string; artifact: string; hash: string };

export async function promptUpdate(update: Update) {
  if (!window.DeckyBackend?.call) throw new Error("Use Decky Settings → Install from URL on this Loader version.");
  // Same request and InstallType.UPDATE as Decky Loader frontend/src/plugin.ts.
  await window.DeckyBackend.call("utilities/install_plugin", update.artifact, "Decky Neural Rendering", update.version, update.hash, 2);
}
