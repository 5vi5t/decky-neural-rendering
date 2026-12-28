import { useEffect, useState } from "react";
import { Router } from "@decky/ui";
import { callable } from "@decky/api";
import { runningIds } from "./steam";
import { models, Note, tr } from "./profile";
import { type Status, within } from "./rpc";
import type { Tone } from "./ui";

type Sample = {
  source?: string;
  age?: number;
  game?: boolean;
  host?: boolean;
  initialized?: boolean | null;
  active?: boolean | null;
  model?: keyof typeof models | null;
  reason: string;
  other?: string;
  candidate?: string;
};
const inspectGame = callable<[string], Sample>("runtime_status");
export const explanations: Record<string, string> = {
  "missing-exe": tr("Connected EXE missing. Select a replacement.", "EXE отсутствует. Выберите замену."),
  "missing-drive": tr("Check the game drive.", "Проверьте диск игры."),
  access: tr("Cannot inspect process or EXE.", "Нет доступа к процессу или EXE."),
  disabled: tr("Explicit OFF in this session.", "В этой сессии явно выключено."),
  stale: tr("Old active report. Resume play for 15 seconds.", "Старый отчёт. Вернитесь в игру на 15 секунд."),
  "stale-inactive": tr(
    "Last report inactive; current state unknown.",
    "Последний отчёт: неактивно; сейчас неизвестно.",
  ),
  "no-exe": tr(
    "Steam sees the app, not necessarily this EXE. Check Binaries/Win64/…-Shipping.exe or process permissions.",
    "Steam видит приложение, но не обязательно этот EXE. Проверьте Binaries/Win64/…-Shipping.exe и права доступа.",
  ),
  ambiguous: tr(
    "Multiple copies of the game. Keep one open to check its session.",
    "Несколько копий игры. Оставьте одну.",
  ),
  "no-host": tr(
    "Local dxgi.dll not seen. Check the EXE and Proton options below, then restart.",
    "Не видно локальной dxgi.dll. Проверьте EXE и параметры Proton, перезапустите игру.",
  ),
  "no-addon": tr(
    "Proxy loaded; NR plug-in not seen yet. Enter gameplay and check the host menu.",
    "Прокси загружен, плагин NR не виден. Начните игру и проверьте меню хоста.",
  ),
  changed: tr(
    "Loaded file differs from the installed copy. Check for another mod.",
    "Загружен другой файл. Проверьте моды.",
  ),
  "no-log": tr(
    "No matching session in dlssnr-amd.log. Check logging and resume play.",
    "Нет подходящей сессии в dlssnr-amd.log. Проверьте запись журнала и вернитесь в игру.",
  ),
  "log-too-large": tr(
    "dlssnr-amd.log exceeded 1 MiB and the session header fell outside the scan window. Restart the game to start a fresh log.",
    "Файл dlssnr-amd.log превысил 1 MiB, заголовок сессии вышел за окно чтения. Перезапустите игру для нового журнала.",
  ),
  waiting: tr(
    "Waiting for a runtime report. Resume gameplay for 15 seconds, then reopen.",
    "Вернитесь в игру на 15 секунд и откройте панель снова.",
  ),
  inactive: tr(
    "Last report: off or bypassed. Check the in-game feed and NR switch.",
    "Последний отчёт: обработка выключена или пропущена. Проверьте вход и переключатель NR.",
  ),
  report: tr("Recent engine report, not a check of the final image.", "Свежий отчёт движка, не проверка картинки."),
  error: tr("Runtime check unavailable. Retrying…", "Нет доступа к данным. Повторяем…"),
};

export function Session({
  appid,
  installed,
  details,
  requested,
}: {
  details: boolean;
  requested: string;
  appid: string;
  installed?: Status["manifest"];
}) {
  const [sample, setSample] = useState<Sample>();
  const [steam, setSteam] = useState<boolean>();
  useEffect(() => {
    let closed = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      let result: Sample | undefined;
      try {
        if (installed) result = await within(inspectGame(appid), 5);
      } catch {
        result = { reason: "error" };
      }
      if (closed) return;
      const id = Number(appid.split("-").pop());
      const running = runningIds(Router).ids.has(id);
      let known = false;
      try {
        known = Array.isArray(Router?.RunningApps);
      } catch {
        /* Older Steam */
      }
      setSteam(running || known ? running : undefined);
      setSample(result);
      timer = setTimeout(poll, 3000);
    }
    void poll();
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  }, [appid, installed]);
  const state = (value?: boolean | null) =>
    value ? tr("Yes", "Да") : value === false ? tr("No", "Нет") : tr("Unknown", "Нет данных");
  const game = sample?.game ? `${state(true)} · EXE` : steam ? `${state(true)} · Steam` : state(steam);
  const tone: Tone =
    sample?.active === true
      ? "ok"
      : sample?.other ||
          sample?.reason === "missing-exe" ||
          sample?.reason === "missing-drive" ||
          sample?.reason === "changed" ||
          sample?.reason === "log-too-large"
        ? "warn"
        : sample?.reason === "error"
          ? "error"
          : "default";
  return (
    <Note tone={tone}>
      <strong>{tr("Game running: ", "Игра запущена: ") + game}</strong>
      {installed && (
        <>
          <br />
          <strong>{tr("Neural Rendering active: ", "Обработка NR: ") + state(sample?.active)}</strong>
          <br />
          {tr("Requested: ", "Запрошено: ") + (models[requested as keyof typeof models] || "—")}
          <br />
          {tr("Runtime model: ", "Подтверждено: ") + (sample?.model ? models[sample.model] : state(null))}
          {sample?.source && (
            <>
              <br />
              {sample.source} · {sample.age == null ? tr("age unknown", "давность неизвестна") : `~${sample.age} s`}
            </>
          )}
          {details && (
            <>
              <br />
              {`${installed.mode} ${tr("loaded", "загружен")}: ${state(sample?.host)}`}
              <br />
              {`DLSSNR-AMD ${tr("initialized", "инициализирован")}: ${state(sample?.initialized)}`}
              <br />
              <small>
                {sample?.other
                  ? tr(
                      `Different EXE running: ${sample.other}. Close the game and select it under Connection.`,
                      `Запущен другой EXE: ${sample.other}. Закройте игру и смените файл.`,
                    )
                  : sample
                    ? explanations[sample.reason]
                    : tr("Checking session…", "Проверка сессии…")}
              </small>
              {sample?.candidate && (
                <>
                  <br />
                  <small>
                    {tr("Also on disk (not confirmed running): ", "На диске (запуск не подтверждён): ") +
                      sample.candidate}
                  </small>
                </>
              )}
              <br />
              {tr(
                "Map End (NR Control), Home (ReShade) or F6 via Steam Input.",
                "Назначьте End (NR Control), Home (ReShade) или F6 через Steam Input.",
              )}
            </>
          )}
        </>
      )}
    </Note>
  );
}
