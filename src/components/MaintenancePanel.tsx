import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow as Row } from "@decky/ui";
import { FileSelectionType, openFilePicker } from "@decky/api";
import { tr } from "../i18n";
import { Action, Note, space, stacked } from "../ui";
import type { Engine, Job, Release } from "../rpc";

const MIN_ENGINE_BYTES = 6 * 1024 ** 3;

function formatEngineSize(engine: string, sizes?: Record<string, number>): string {
  if (engine !== "latest" && sizes?.[engine]) {
    return `~${Math.round(sizes[engine] / 1000 ** 2)} MB`;
  }
  if (engine === "latest") {
    const first = sizes && Object.values(sizes)[0];
    return first ? `~${Math.round(first / 1000 ** 2)} MB` : tr("size varies", "размер зависит от версии");
  }
  return engine.startsWith("0.1.1") ? "~382 MB" : "~232 MB";
}

export function MaintenancePanel({
  runtime,
  engine,
  advanced,
  local,
  versions,
  job,
  busy,
  blocked,
  checking,
  engineMessage,
  upgrade,
  release,
  updateMessage,
  onInstallGlobal,
  onCancelEngine,
  onVerifyCache,
  onFindEngine,
  onChangeDraft,
  onRunGlobal,
  onCheckPlugin,
  onUpdatePlugin,
}: {
  runtime: Engine;
  engine: string;
  advanced: boolean;
  local: string;
  versions: string[];
  job?: Job & { emptyPolls?: number };
  busy: boolean;
  blocked: boolean;
  checking: boolean;
  engineMessage: string;
  upgrade: Release;
  release: Release;
  updateMessage: string;
  onInstallGlobal: (expected?: string) => void;
  onCancelEngine: () => void;
  onVerifyCache: () => void;
  onFindEngine: () => void;
  onChangeDraft: (changes: { advanced?: boolean; engine?: string; local?: string }) => void;
  onRunGlobal: (label: string, action: () => Promise<void>) => void;
  onCheckPlugin: () => void;
  onUpdatePlugin: () => void;
}) {
  const lowSpace = runtime.free != null && runtime.free < MIN_ENGINE_BYTES;
  const unsupportedGpu = runtime.gpu && (runtime.gpu.status === "amd-other" || runtime.gpu.status === "non-amd");
  const modelSizeMb = runtime.modelSize ? `~${Math.round(runtime.modelSize / 1000 ** 2)} MB` : "~185 MB";

  const installButton = (
    <Action disabled={busy} click={() => onInstallGlobal()}>
      {engine === "latest" ? tr("Install latest", "Установить последнюю") : `${tr("Install", "Установить")} ${engine}`}
    </Action>
  );

  return (
    <>
      <PanelSection title="DLSSNR-AMD">
        <Note tone={unsupportedGpu ? "warn" : "default"}>
          <strong>AMD RDNA 4 only (Radeon RX 9000)</strong>
          <br />
          Steam Machine (RDNA 3) and Steam Deck (RDNA 2) are not supported.
          {unsupportedGpu && (
            <>
              <br />
              {tr(
                "Detected GPU does not match known RDNA 4 PCI IDs.",
                "Обнаруженный GPU не совпадает с известными PCI ID RDNA 4.",
              )}
            </>
          )}
        </Note>
        <Note>
          {tr(
            "Engine ≠ plugin ≠ game copy. Startup checks sizes only. Allow 6 GB working space. Install only if entitled.",
            "Движок ≠ плагин ≠ копия игры. При старте проверяется размер. Требуется 6 ГБ. Устанавливайте только при наличии прав.",
          )}
        </Note>
        <Note tone={lowSpace ? "warn" : "default"}>
          Decky: {space(runtime.free)} · GitLab x64 + x86 · {formatEngineSize(engine, runtime.engineSizes)} +{" "}
          {local || `RankFTW · 310.9.16 · ${modelSizeMb}`}
          {lowSpace && (
            <>
              <br />
              {tr("Low free space: at least 6 GiB recommended.", "Мало свободного места: рекомендуется минимум 6 GiB.")}
            </>
          )}
        </Note>
        {runtime.current && (
          <Action disabled={busy} click={onVerifyCache}>
            {tr("Verify all cache files", "Проверить все файлы кеша")}
          </Action>
        )}
        {runtime.current && <Note tone="ok">{`${runtime.current} · models installed`}</Note>}
        {!advanced && engineMessage && <Note>{engineMessage}</Note>}
        {job?.running && job.id !== "pending" && (
          <Action click={onCancelEngine}>{tr("Cancel installation", "Отменить установку")}</Action>
        )}
        {!runtime.current && !advanced && installButton}
        <Row>
          <ButtonItem {...stacked} disabled={busy} onClick={onFindEngine}>
            {tr("Check for engine updates", "Проверить обновления движка")}
          </ButtonItem>
        </Row>
        {runtime.current && upgrade.version && (
          <Row>
            <ButtonItem {...stacked} disabled={busy} onClick={() => onInstallGlobal(upgrade.version)}>
              {tr("Update engine ·", "Обновить движок ·")} {upgrade.version}
            </ButtonItem>
          </Row>
        )}
        <Row>
          <ButtonItem {...stacked} disabled={busy} onClick={() => onChangeDraft({ advanced: !advanced })}>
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
                onChange={({ data }) => onChangeDraft({ advanced: true, engine: data })}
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
                  onRunGlobal("Choosing model…", async () => {
                    if (local) onChangeDraft({ local: "" });
                    else {
                      const file = await openFilePicker(
                        FileSelectionType.FILE,
                        runtime.home,
                        true,
                        true,
                        undefined,
                        ["dll", "zip"],
                      );
                      onChangeDraft({ advanced: true, local: file.realpath || file.path });
                    }
                  })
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
          <ButtonItem {...stacked} disabled={checking || busy} onClick={onCheckPlugin}>
            {tr("Check GitHub for updates", "Проверить обновления на GitHub")}
          </ButtonItem>
        </Row>
        {release.version && (
          <Row>
            <ButtonItem
              {...stacked}
              disabled={blocked}
              label={tr("Confirm in Decky", "Подтвердите в Decky")}
              onClick={onUpdatePlugin}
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
  );
}
