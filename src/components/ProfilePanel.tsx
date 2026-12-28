import { Fragment } from "react";
import { PanelSection, PanelSectionRow as Row, TextField } from "@decky/ui";
import { tr } from "../i18n";
import { initial, models, Profile, type Settings } from "../profile";
import { Action, Note } from "../ui";
import type { Game } from "../steam";
import type { PresetsMap, Status } from "../rpc";

function summarizePreset(values: Settings): string {
  const model = models[values.Model as keyof typeof models] || values.Model || "—";
  const intensity = values.Intensity ?? "1";
  return `${model} · ${intensity}`;
}

export function ProfilePanel({
  game,
  installed,
  status,
  settings,
  blocked,
  profileProps,
  undo,
  presets,
  presetName,
  confirmation,
  onPresetNameChange,
  onSavePreset,
  onApplyPreset,
  onDeletePreset,
  onUndo,
  onConfirm,
  onReset,
}: {
  game?: Game;
  installed: NonNullable<Status["manifest"]>;
  status?: Status;
  settings: Settings;
  blocked: boolean;
  profileProps: {
    settings: Settings;
    layers: boolean;
    disabled: boolean;
    change: (key: string, value: string) => void;
    note: string;
    field: string;
  };
  undo?: Settings;
  presets: PresetsMap;
  presetName: string;
  confirmation: string;
  onPresetNameChange: (value: string) => void;
  onSavePreset: (slot: "A" | "B", name: string) => void;
  onApplyPreset: (values: Settings) => void;
  onDeletePreset: (slot: "A" | "B") => void;
  onUndo: (values: Settings) => void;
  onConfirm: (value: string) => void;
  onReset: () => void;
}) {
  const autoName = (slot: "A" | "B") => {
    const trimmed = presetName.trim();
    if (trimmed) return trimmed;
    return `${slot} · ${summarizePreset(settings)}`.slice(0, 40);
  };

  return (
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
        <Action disabled={blocked || !!status?.external} click={() => onUndo(undo)}>
          {tr("Undo style / reset", "Отменить смену стиля / сброс")}
        </Action>
      )}
      <Note>
        {tr(
          "Save up to two named A/B snapshots for this game (blank name uses current model & intensity).",
          "Сохраните до двух вариантов A/B для этой игры (пустое имя подставит модель и интенсивность).",
        )}
      </Note>
      <Row>
        <TextField
          label={tr("Snapshot name", "Название варианта")}
          value={presetName}
          onChange={(e) => onPresetNameChange(e.currentTarget.value.slice(0, 40))}
        />
      </Row>
      {(["A", "B"] as const).map((slot) => (
        <Fragment key={slot}>
          <Action
            disabled={blocked || !!status?.external}
            description={presets[slot] ? summarizePreset(presets[slot].values) : undefined}
            click={() => onSavePreset(slot, autoName(slot))}
          >
            {`${tr("Save to", "Сохранить в")} ${slot} · ${presets[slot]?.name ?? "—"}`}
          </Action>
          {presets[slot] && (
            <>
              <Action
                disabled={blocked || !!status?.external}
                description={summarizePreset(presets[slot].values)}
                click={() => onApplyPreset(presets[slot].values)}
              >
                {`${tr("Apply", "Применить")} ${slot} · ${presets[slot].name}`}
              </Action>
              <Action disabled={blocked} click={() => onDeletePreset(slot)}>
                {`${tr("Delete", "Удалить")} ${slot}`}
              </Action>
            </>
          )}
        </Fragment>
      ))}
      <Action disabled={blocked || !!status?.external} click={() => onConfirm("reset")}>
        {tr("Reset profile", "Сбросить профиль")}
      </Action>
      {confirmation === "reset" && (
        <>
          <Note tone="warn">
            {game?.name} · {tr("Reset turns NR ON", "Сброс включит NR")}:{" "}
            {Object.entries(initial)
              .map(([k, v]) => `${k}=${v}`)
              .join(", ")}
          </Note>
          <Action disabled={blocked} click={onReset}>
            {tr("Confirm reset", "Подтвердить сброс")}
          </Action>
          <Action click={() => onConfirm("")}>{tr("Cancel", "Отмена")}</Action>
        </>
      )}
    </PanelSection>
  );
}
