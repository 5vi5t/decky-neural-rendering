import type { CSSProperties, ReactNode } from "react";
import { ButtonItem, PanelSectionRow as Row } from "@decky/ui";
import { tr } from "./i18n";

export const stacked = { layout: "below", childrenContainerWidth: "max" } as const;

export function space(bytes?: number): string {
  if (bytes == null) return "—";
  const gib = 1024 ** 3;
  if (bytes >= gib) return `${(bytes / gib).toFixed(1)} GiB`;
  return `${(bytes / 1024 ** 2).toFixed(0)} MiB`;
}

export function shortHash(hash: string, full: boolean): string {
  if (full || hash.length <= 18) return hash;
  return `${hash.slice(0, 10)}…${hash.slice(-6)}`;
}

export type Tone = "default" | "ok" | "warn" | "error";

const toneStyles: Record<Tone, CSSProperties> = {
  default: {},
  ok: { borderLeft: "3px solid #5ba32b", paddingLeft: "8px" },
  warn: { borderLeft: "3px solid #d9a01b", paddingLeft: "8px" },
  error: { borderLeft: "3px solid #c94a4a", paddingLeft: "8px" },
};

export function Note({ children, tone = "default" }: { children: ReactNode; tone?: Tone }) {
  return (
    <Row>
      <div
        style={{
          width: "100%",
          minWidth: 0,
          overflowWrap: "anywhere",
          fontSize: "14px",
          padding: "6px 0",
          ...toneStyles[tone],
        }}
      >
        {children}
      </div>
    </Row>
  );
}

export function Action({
  children,
  disabled,
  description,
  click,
}: {
  children: ReactNode;
  disabled?: boolean;
  description?: ReactNode;
  click: () => void;
}) {
  return (
    <Row>
      <ButtonItem {...stacked} disabled={disabled} description={description} onClick={click}>
        {children}
      </ButtonItem>
    </Row>
  );
}

export function SectionToggle({
  open,
  children,
  disabled,
  click,
}: {
  open: boolean;
  children: ReactNode;
  disabled?: boolean;
  click: () => void;
}) {
  return (
    <Action
      disabled={disabled}
      description={open ? tr("▾ Expanded", "▾ Открыто") : tr("▸ Collapsed", "▸ Свёрнуто")}
      click={click}
    >
      {children}
    </Action>
  );
}
