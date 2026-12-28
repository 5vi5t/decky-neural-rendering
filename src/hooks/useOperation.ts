import { useCallback, useEffect, useRef } from "react";
import { engineStatus, getStatus, operationStatus, within, type Engine, type Receipt, type Status } from "../rpc";
import { tr } from "../i18n";
import { Uncertain } from "../steam";

export type PendingOp = { appid: string; id: string };

let inFlight: PendingOp | undefined;

export const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export const unknownText = tr("Result unknown. Reconciling…", "Результат неизвестен. Сверяем…");

export function isInFlight(): boolean {
  return !!inFlight;
}

export function rememberPending(value?: PendingOp) {
  inFlight = value;
  try {
    if (value) localStorage.setItem("dnr.pending", JSON.stringify(value));
    else localStorage.removeItem("dnr.pending");
  } catch {
    /* session only */
  }
}

export function pending(): PendingOp | undefined {
  try {
    return inFlight ?? (JSON.parse(localStorage.getItem("dnr.pending") || "null") as PendingOp | undefined);
  } catch {
    return inFlight;
  }
}

export function useOperation({
  appid,
  revisionRef,
  setUncertain,
  onStatusRefreshed,
  onRecoveryDetected,
}: {
  appid: string;
  revisionRef: { current: string };
  setUncertain: (flag: boolean) => void;
  onStatusRefreshed: (status: Status) => void;
  onRecoveryDetected: (engine: Engine) => void;
}) {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const mutate = useCallback(
    async <T,>(
      send: (id: string, rev: string) => Promise<Receipt<T>>,
      timeoutSeconds = 15,
    ): Promise<T> => {
      if (pending()) throw new Uncertain(unknownText);
      const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      rememberPending({ appid, id });
      let receipt: Receipt<T> | null = null;
      try {
        try {
          receipt = await within(send(id, revisionRef.current), timeoutSeconds);
        } catch {
          /* query by id below */
        }
        if (!receipt || receipt.running) {
          if (mounted.current) setUncertain(true);
          let attempts = 0;
          let nullPolls = 0;
          while ((!receipt || receipt.running) && mounted.current) {
            attempts++;
            // Avoid premature fencing on the first two probes after a local timeout.
            const shouldFence = nullPolls >= 2;
            try {
              receipt = (await within(operationStatus(id, shouldFence), 5)) as Receipt<T> | null;
              if (receipt === null) nullPolls++;
            } catch {
              /* never repeat the write */
            }
            if (!receipt || receipt.running) {
              if (attempts >= 120) {
                throw new Uncertain(
                  tr(
                    "Operation status timed out. Reopen the panel to reconcile.",
                    "Не удалось получить статус операции. Переоткройте панель для сверки.",
                  ),
                );
              }
              await wait(1200);
            }
          }
          if (!mounted.current) throw new Uncertain(unknownText);
          // Refresh authoritative revision before processing any queued patch (bounded retries).
          for (let i = 0; i < 5 && mounted.current; i++) {
            try {
              const current = await within(getStatus(appid), 15);
              if (!mounted.current) break;
              onStatusRefreshed(current);
              revisionRef.current = current.revision;
              break;
            } catch {
              if (i < 4) await wait(1500);
            }
          }
        }
        if (!receipt) throw new Uncertain(unknownText);
        if (receipt.interrupted) {
          const nextEngine = await engineStatus().catch(
            () => ({ current: "", home: "", version: "", engines: [], recovery: true }) as Engine,
          );
          if (mounted.current) onRecoveryDetected(nextEngine);
          throw new Uncertain(
            receipt.error || tr("Interrupted. Check files and Steam.", "Операция прервана. Проверьте файлы и Steam."),
          );
        }
        if (receipt.error) throw new Error(receipt.error);
        if (!receipt.result) throw new Uncertain(unknownText);
        return receipt.result;
      } finally {
        rememberPending();
        if (mounted.current) setUncertain(false);
      }
    },
    [appid, onRecoveryDetected, onStatusRefreshed, revisionRef, setUncertain],
  );

  return { mutate, mounted };
}
