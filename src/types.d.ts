declare const SteamClient: {
  Apps: {
    RegisterForAppDetails(appid: number, callback: (details: {strLaunchOptions?: string}) => void): { unregister(): void };
    SetAppLaunchOptions(appid: number, options: string): void;
  };
};

interface Window {
  DeckyBackend?: { call(route: string, ...args: unknown[]): Promise<unknown> };
}
