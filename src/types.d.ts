declare const SteamClient: {
  Apps: {
    RegisterForAppDetails(appid: number, callback: (details: {strLaunchOptions?: string; strShortcutLaunchOptions?: string}) => void): { unregister(): void };
    SetShortcutLaunchOptions(appid: number, options: string): void;
    SetAppLaunchOptions(appid: number, options: string): void;
  };
};

interface Window {
  App?: { GetCurrentUser(): { strSteamID?: string } };
  appStore?: { GetAppOverviewByAppID(appid: number): { app_type: number } | null };
  DeckyBackend?: { call(route: string, ...args: unknown[]): Promise<unknown> };
}
