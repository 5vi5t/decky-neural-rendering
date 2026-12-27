import { Fragment, type ReactNode } from "react";
import { ButtonItem, DropdownItem, PanelSectionRow as Row, SliderField, ToggleField } from "@decky/ui";
import schema from "../settings.json";

export type Settings = Record<string, string>;
export const ru = typeof navigator !== "undefined" && navigator.language?.startsWith("ru");
export const tr = (en: string, russian: string) => (ru ? russian : en);
export const space = (bytes?: number) => (bytes == null ? "—" : `${(bytes / 1024 ** 2).toFixed(0)} MiB`);
export const models = {
  CC_SMALL_FP8: "Small FP8",
  CC_SMALL_FP8_OPTIMIZED: "Small FP8 Optimized",
  CC_SILVER_AARDWOLD: "Silver Aardwold",
  CC_SILVER_AARDWOLD_OPTIMIZED: "Silver Aardwold Optimized",
};
export const stacked = { layout: "below", childrenContainerWidth: "max" } as const;
export function Note({ children }: { children: ReactNode }) {
  return (
    <Row>
      <div style={{ width: "100%", minWidth: 0, overflowWrap: "anywhere", fontSize: "14px", padding: "6px 0" }}>
        {children}
      </div>
    </Row>
  );
}

export function Action({ children, disabled, click }: { children: ReactNode; disabled?: boolean; click: () => void }) {
  return (
    <Row>
      <ButtonItem {...stacked} disabled={disabled} onClick={click}>
        {children}
      </ButtonItem>
    </Row>
  );
}

type Spec = {
  start: string;
  en: string;
  ru: string;
  range?: number[];
  options?: string[];
  when?: Record<string, string[]>;
};
const fields: Record<string, Spec> = schema;
export const initial: Settings = Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v.start]));
const options: Record<string, Settings> = {
  Model: models,
  Style: { 0: "Standard", 1: "Natural", 2: "Cinematic" },
  ModelQuality: { 0: "Quality", 1: "Balanced", 2: "Performance", 3: "Ultra Performance" },
};
const tips: Settings = {
  NeuralUplift: tr(
    "ON also enables Compare → Apply NR. A saved switch is not proof of rendering.",
    "ВКЛ также включает Compare → Apply NR. Запись не подтверждает обработку кадров.",
  ),
  ResolutionScale: tr("Network scale, not screen resolution.", "Масштаб нейросети, не экрана."),
  Style: tr(
    "Compare the same scene. Standard keeps hidden grading settings.",
    "Сравните в одной сцене. Standard сохраняет скрытые параметры коррекции.",
  ),
  LocalTone: tr("Compare shadows and highlights.", "Сравните тени и светлые участки."),
  LocalDetail: tr("Inspect thin lines and linked skin detail.", "Проверьте тонкие линии и связанную детализацию кожи."),
  DetectSkin: tr(
    "Faces · manual detail is remembered when linked.",
    "Лица · при связывании запоминается ручное значение.",
  ),
  FixedNoisePattern: tr(
    "Keep the noise pattern fixed between frames.",
    "Оставлять рисунок шума неизменным между кадрами.",
  ),
  InputHistory: tr(
    "Compare in motion. Motion vectors may be unavailable.",
    "Сравните в движении. Векторы движения могут отсутствовать.",
  ),
  History16: tr(
    "OFF = 32-bit. Changing precision may reset history.",
    "ВЫКЛ = 32 бита. Смена точности может сбросить историю.",
  ),
  FrameBlending: tr(
    "Check camera turns for ghosting. Not frame generation.",
    "Проверьте шлейфы при повороте камеры. Это не генерация кадров.",
  ),
};
export function Profile({
  settings,
  layers,
  quick,
  disabled,
  change,
  note,
  field,
}: {
  settings: Settings;
  layers: boolean;
  quick: boolean;
  disabled: boolean;
  change: (key: string, value: string) => void;
  note: string;
  field: string;
}) {
  const state: Settings = { ...initial, ...settings, layers: layers ? "1" : "0" };
  return (
    <>
      {Object.entries(fields).map(([key, spec]) => {
        if (quick !== ["NeuralUplift", "Intensity"].includes(key)) return null;
        if (!Object.entries(spec.when || {}).every(([k, allowed]) => allowed.includes(state[k]))) return null;
        const props = { ...stacked, disabled, label: ru ? spec.ru : spec.en };
        return (
          <Fragment key={key}>
            {tips[key] && <Note>{tips[key]}</Note>}
            <Row>
              {spec.range ? (
                <SliderField
                  {...props}
                  min={spec.range[0]}
                  max={spec.range[1]}
                  step={0.05}
                  showValue
                  editableValue
                  value={Number(state[key])}
                  onChange={(v) => change(key, String(v))}
                />
              ) : spec.options ? (
                <DropdownItem
                  {...props}
                  selectedOption={state[key]}
                  rgOptions={spec.options
                    .filter((v) => !(key === "ModelQuality" && state.Model.startsWith("CC_SMALL") && v === "1"))
                    .map((data) => ({ data, label: options[key][data] }))}
                  onChange={({ data }) => change(key, data)}
                />
              ) : (
                <ToggleField {...props} checked={state[key] === "1"} onChange={(on) => change(key, on ? "1" : "0")} />
              )}
            </Row>
            {key === field && note && <Note>{note}</Note>}
            {key === "Intensity" && Number(state[key]) === 0 && (
              <Note>
                {tr("Zero intensity. Raise to see the effect.", "При нулевой интенсивности эффект не виден.")}
              </Note>
            )}
            {key === "Intensity" && state[key] !== "1" && (
              <Action disabled={disabled} click={() => change(key, "1")}>
                {tr("Restore intensity · 1", "Вернуть интенсивность · 1")}
              </Action>
            )}
          </Fragment>
        );
      })}
    </>
  );
}
