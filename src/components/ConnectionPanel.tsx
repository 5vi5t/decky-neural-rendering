import { useState, type ReactNode } from "react";
import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow as Row } from "@decky/ui";
import { tr } from "../i18n";
import { Action, Note, shortHash, space, stacked } from "../ui";
import { applyMergedLaunch, mergeCustomLaunch, readCurrentLaunch, type Game, type SteamReceipt } from "../steam";
import type { Engine, Plan, Status, Target } from "../rpc";

export function ConnectionPanel({
  appid,
  game,
  status,
  runtime,
  targets,
  target,
  exe,
  mode,
  selected,
  incompatible,
  installed,
  changed,
  showConnect,
  canAttach,
  blocked,
  running,
  plan,
  confirmation,
  receipt,
  library,
  onChooseExe,
  onSelectExe,
  onSelectMode,
  onApply,
  onCancelPlan,
  onAcceptLegacy,
  onConfigureSteam,
  onConfirm,
  onUninstall,
  onRetrySteam,
  onNotify,
  onRunGame,
}: {
  appid: string;
  game?: Game;
  status?: Status;
  runtime: Engine;
  targets: Target[];
  target?: Target;
  exe: string;
  mode: string;
  selected?: string;
  incompatible: boolean;
  installed?: Status["manifest"];
  changed: boolean;
  showConnect: boolean;
  canAttach: boolean;
  blocked: boolean;
  running: boolean;
  plan?: Plan;
  confirmation: string;
  receipt?: SteamReceipt;
  library: ReactNode;
  onChooseExe: () => void;
  onSelectExe: (exe: string) => void;
  onSelectMode: (mode: string) => void;
  onApply: () => void;
  onCancelPlan: () => void;
  onAcceptLegacy: () => void;
  onConfigureSteam: () => void;
  onConfirm: (value: string) => void;
  onUninstall: () => void;
  onRetrySteam: () => void;
  onNotify: (text: string) => void;
  onRunGame: (label: string, action: () => Promise<void>) => void;
}) {
  const [fullHashes, setFullHashes] = useState(false);
  const [mergePreview, setMergePreview] = useState<{ current: string; merged: string } | null>(null);

  const planLowGameSpace = plan && plan.free < plan.size;
  const planNeededDecky = plan ? plan.size + plan.backupSize + (plan.shared ? plan.size : 0) : 0;
  const planLowDeckySpace = plan && plan.dataFree < planNeededDecky;

  const connect = (
    <>
      <Note tone="warn">
        {tr(
          "Offline only. Never use with anti-cheat. Back up saves first.",
          "Только офлайн, без античита. Сначала скопируйте сохранения.",
        )}
      </Note>
      {plan && (
        <Note tone={planLowGameSpace || planLowDeckySpace || plan.code === "conflict" ? "warn" : "default"}>
          {tr("Game copy / free", "Копия игры / свободно")}: {space(plan.size)} / {space(plan.free)} ·{" "}
          {tr("Backup / free", "Копии / свободно")}: {space(plan.backupSize)} / {space(plan.dataFree)}
          <br />
          {tr("Staging + copies needed", "Для подготовки и копий нужно")}: Decky {space(planNeededDecky)} ·{" "}
          {plan.shared ? tr("shared volume", "общий том") : `Game ${space(plan.size)}`}
          {(planLowGameSpace || planLowDeckySpace) && (
            <>
              <br />
              <strong>{tr("Insufficient free disk space.", "Недостаточно свободного места на диске.")}</strong>
            </>
          )}
          <br />
          {plan.launch}
          {plan.code === "conflict" && (
            <>
              <br />
              {tr("Back up and replace:", "Создать копию и заменить:")}
              {Object.entries(plan.conflicts).map(([name, hash]) => (
                <div key={name} style={{ overflowWrap: "anywhere" }}>
                  {name} · {shortHash(hash, fullHashes)}
                </div>
              ))}
            </>
          )}
        </Note>
      )}
      {plan?.code === "conflict" && (
        <Action click={() => setFullHashes((v) => !v)}>
          {fullHashes ? tr("Hide full SHA-256", "Скрыть полные SHA-256") : tr("Show full SHA-256", "Показать полные SHA-256")}
        </Action>
      )}
      {running ? (
        <Note tone="warn">{tr("Close the game, then try again.", "Закройте игру и повторите.")}</Note>
      ) : (
        <Action disabled={!canAttach} click={onApply}>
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
        <Action disabled={blocked} click={onCancelPlan}>
          {tr("Cancel", "Отмена")}
        </Action>
      )}
    </>
  );

  return (
    <PanelSection title={tr("Connection", "Подключение")}>
      {installed && library}
      {game && status && (
        <>
          {game.account && !game.outside && (
            <Row>
              <ButtonItem {...stacked} disabled={blocked} onClick={onChooseExe}>
                {tr("Choose game EXE", "Выбрать EXE игры")}
              </ButtonItem>
            </Row>
          )}
          {targets.length > 0 ? (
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
                onChange={({ data }) => onSelectExe(data)}
              />
            </Row>
          ) : (
            <Note tone="warn">
              {tr("No compatible Windows executable found.", "Не найден совместимый Windows EXE.")}
            </Note>
          )}
          {targets.length > 0 && !target && (
            <Note tone="warn">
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
                  onChange={({ data }) => onSelectMode(data)}
                />
              </Row>
              {mode === "Auto" && <Note>Auto → {selected}</Note>}
              {incompatible && (
                <Note tone="warn">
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
            <Note tone="warn">
              {tr("Apply changes to repair missing files:", "Для восстановления примените изменения. Отсутствует файлов:")}{" "}
              {status.missing}
            </Note>
          )}
          {!!status?.missingFiles?.length && <Note tone="warn">{status.missingFiles.join(", ")}</Note>}
          <Note>
            {tr("Free in game folder", "Свободно в папке игры")}: {space(status?.free)} · {status?.scanMs} ms
          </Note>
          {status?.legacy && (
            <>
              <Note tone="warn">
                {tr(
                  "Legacy connection: original history unknown. Check each backup yourself. — means you confirm there was no original. Cancel by leaving this section.",
                  "Старое подключение: история неизвестна. Проверьте копии самостоятельно. Прочерк означает, что вы подтверждаете отсутствие оригинала. Для отмены закройте раздел.",
                )}{" "}
                {installed.backup}
                {Object.entries(status.legacy.states).map(([name, value]) => (
                  <div style={{ overflowWrap: "anywhere" }} key={name}>
                    {name}: {value.sha256 ? shortHash(value.sha256, fullHashes) : "—"}
                  </div>
                ))}
              </Note>
              <Action click={() => setFullHashes((v) => !v)}>
                {fullHashes
                  ? tr("Hide full SHA-256", "Скрыть полные SHA-256")
                  : tr("Show full SHA-256", "Показать полные SHA-256")}
              </Action>
              <Action disabled={blocked} click={onAcceptLegacy}>
                {tr("I verified these originals and absences", "Подтверждаю оригиналы и их отсутствие")}
              </Action>
            </>
          )}
          <Action disabled={blocked || running} click={onConfigureSteam}>
            {tr("Configure Steam launch", "Настроить запуск Steam")}
          </Action>
          <Action
            disabled={blocked || running}
            click={() =>
              onRunGame("Steam…", async () => {
                const current = await readCurrentLaunch(appid, game);
                if (!current) {
                  onNotify(
                    tr(
                      "No custom Steam options to merge. Use Configure Steam launch.",
                      "Нет пользовательских параметров для слияния. Используйте «Настроить запуск Steam».",
                    ),
                  );
                  return;
                }
                const merged = mergeCustomLaunch(current, installed.launch);
                if (!merged) {
                  onNotify(
                    tr(
                      "Cannot auto-merge these Steam options safely. Edit Properties manually.",
                      "Безопасное автослияние невозможно. Отредактируйте параметры в свойствах игры вручную.",
                    ),
                  );
                  return;
                }
                setMergePreview({ current, merged });
              })
            }
          >
            {tr("Preview custom Steam merge", "Предпросмотр слияния с опциями Steam")}
          </Action>
          {mergePreview && (
            <>
              <Note tone="warn">
                {tr("Current:", "Сейчас:")} {mergePreview.current}
                <br />
                {tr("Merged:", "Станет:")} {mergePreview.merged}
              </Note>
              <Action
                disabled={blocked || running}
                click={() =>
                  onRunGame("Steam…", async () => {
                    const msg = await applyMergedLaunch(appid, mergePreview.merged, game);
                    setMergePreview(null);
                    onNotify(msg);
                  })
                }
              >
                {tr("Apply merged Steam options", "Применить объединённые параметры")}
              </Action>
              <Action click={() => setMergePreview(null)}>{tr("Cancel", "Отмена")}</Action>
            </>
          )}
          <Action disabled={blocked || running || !!status?.legacy} click={() => onConfirm("remove")}>
            {tr("Remove from this game", "Отключить игру")}
          </Action>
          {confirmation === "remove" && (
            <>
              <Note tone="warn">
                {game?.name} · {installed.exe} ·{" "}
                {tr("Restore originals? Profile kept.", "Восстановить оригиналы? Профиль сохранится.")}
              </Note>
              <Action disabled={blocked} click={onUninstall}>
                {tr("Confirm removal", "Подтвердить отключение")}
              </Action>
              <Action click={() => onConfirm("")}>{tr("Cancel", "Отмена")}</Action>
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
            <Action disabled={blocked || running} click={onRetrySteam}>
              {tr("Retry Steam only", "Повторить только Steam")}
            </Action>
          )}
        </>
      )}
    </PanelSection>
  );
}
