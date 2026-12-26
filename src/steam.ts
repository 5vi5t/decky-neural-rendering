// Decky's public API exposes neither launch options nor a plugin installer.
// Keep the two client integrations here and fail closed on unsupported builds.
export const launchOption = 'WINEDLLOVERRIDES="dxgi=n,b" %command%';

async function readOptions(id: number, expected?: string) {
  let subscription: { unregister(): void } | undefined;
  let timer: ReturnType<typeof setTimeout>;
  try {
    return await new Promise<string>((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("Steam app details unavailable")), 3000);
      subscription = SteamClient.Apps.RegisterForAppDetails(id, ({ strLaunchOptions: value }) => {
        if (typeof value === "string" && (expected === undefined || value === expected)) resolve(value);
      });
    });
  } finally {
    clearTimeout(timer!);
    subscription?.unregister();
  }
}

export async function configureLaunch(appid: string, installing: boolean, desired = launchOption): Promise<string> {
  const id = Number(appid);
  const key = `dnr.launch.${appid}`;
  const fallback = installing ? `Set Steam launch options manually: ${desired}` : "Check your Steam launch options.";
  try {
    const current = await readOptions(id);
    if (installing) {
      if (current === desired) return "Steam launch options already set.";
      if (current !== "" && current !== localStorage.getItem(key)) return `Existing options kept. Merge manually: ${desired}`;
    } else if (!current || localStorage.getItem(key) !== current) {
      localStorage.removeItem(key);
      return "Steam launch options left unchanged.";
    }
    const next = installing ? desired : "";
    SteamClient.Apps.SetAppLaunchOptions(id, next);
    await readOptions(id, next);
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
