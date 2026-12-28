import { callable } from "@decky/api";
import type { Game, Update } from "./steam";
import type { Settings } from "./profile";

export type Target = { label?: string; exe: string; architecture: string; automatic: string; hint: string };
export type Job =
  | { id: string; running: true; stage: string; percent: number }
  | { id: string; running: false; current?: string; message: string };
export type GpuInfo = { status: "rdna4" | "amd-other" | "non-amd" | "unknown"; devices?: string[] };
export type Engine = {
  free?: number;
  recovery?: boolean;
  job?: Job | null;
  current: string;
  home: string;
  version: string;
  engines: string[];
  engineSizes?: Record<string, number>;
  modelSize?: number;
  gpu?: GpuInfo;
};
export type Plan = {
  dataFree: number;
  shared: boolean;
  token: string;
  code: string;
  conflicts: Settings;
  size: number;
  free: number;
  backupSize: number;
  launch: string;
};
export type Status = {
  writable?: boolean;
  bypass?: boolean;
  renodxDisabled?: boolean;
  revision: string;
  free?: number;
  issue?: string;
  exeMissing?: boolean;
  recovery?: boolean;
  scanMs?: number;
  legacy?: { token: string; states: Record<string, { state: string; sha256?: string }> };
  missingFiles?: string[];
  external?: { hash: string; changes: Record<string, [string | null, string | null]> };
  targets?: Target[];
  settings: Settings;
  missing?: number;
  manifest?: {
    backup?: string;
    request?: string;
    exe: string;
    mode: string;
    architecture: string;
    engine: string;
    layers: boolean;
    launch: string;
  };
};
export type Release = { message?: string; version?: string; url?: string };
export type Installed = { message: string; launch: string };
export type PresetsMap = Record<string, { name: string; values: Settings }>;
export type SteamLaunchRecord = { value: string; account: string } | null;

export const listGames = callable<[boolean?], { games: Game[]; scanMs?: number }>("list_games");
export const engineStatus = callable<[], Engine>("engine_status");
export const startEngine = callable<[string, string, string], Job>("start_engine");
export const cancelEngine = callable<[], { cancelling: boolean }>("cancel_engine");
export const engineJob = callable<[], Job | null>("engine_job");
export type Saved = Pick<Status, "settings" | "external" | "revision">;
export type Removed = { message: string; removed: string[]; restored: string[]; preserved: string[]; backup: string };
export type Receipt<T> = { running: boolean; interrupted?: boolean; error?: string; result?: T };
export const filePlan = callable<[string, string, string, string], Plan>("file_plan");
export const verifyCache = callable<[], string>("verify_cache");
export const recoverFiles = callable<[], boolean>("recover_files");
export const operationStatus = callable<[string, boolean], Receipt<unknown> | null>("operation_status");
export const attachGame = callable<
  [string, string, string, string, string, string | null, string, string],
  Receipt<Installed>
>("attach_game");
export const remove = callable<[string, string, string], Receipt<Removed>>("remove");
export const resolveIni = callable<[string, string, string, string, string], Receipt<Saved>>("resolve_ini");
export const acceptLegacy = callable<[string, string, string, string], Receipt<unknown>>("accept_legacy");
export const pickExe = callable<[string, string], Status>("pick_exe");
export const getStatus = callable<[string], Status>("get_status");
export type Live = { requested: string; state: "confirmed" | "override" | "no-log" | "unconfirmed" | "unchanged" };
export const liveStatus = callable<[string], Live | null>("live_status");
export const saveSettings = callable<[string, Settings, string, string], Receipt<Saved>>("save_settings");
export const resetProfile = callable<[string, string, string], Receipt<Saved>>("reset_profile");
export const checkUpdate = callable<[], Release>("check_update");
export const prepareUpdate = callable<[string], Update>("prepare_update");
export const checkEngine = callable<[], Release>("check_engine");
export const progress = callable<[], { stage?: string; percent: number }>("progress");
export const getPresets = callable<[string], PresetsMap>("get_presets");
export const savePreset = callable<[string, string, string, Settings], PresetsMap>("save_preset");
export const deletePreset = callable<[string, string], PresetsMap>("delete_preset");
export const getSteamLaunch = callable<[string], SteamLaunchRecord>("get_steam_launch");
export const setSteamLaunch = callable<[string, string, string | null], boolean>("set_steam_launch");

// Decky's RPC can remain pending across disconnects. Time out each step
// separately so a late download cannot open an unexpected install prompt.
export async function within<T>(request: Promise<T>, seconds: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("Timed out. Check your connection and retry.")), seconds * 1000);
  });
  try {
    return await Promise.race([request, deadline]);
  } finally {
    clearTimeout(timer!);
  }
}
