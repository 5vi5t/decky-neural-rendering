import { useEffect, useState } from "react";
import { Router } from "@decky/ui";
import { runningIds } from "../steam";

function serializeIds(ids: Set<number>): string {
  if (!ids.size) return "";
  return [...ids].sort((a, b) => a - b).join(",");
}

/** Poll Steam Router.RunningApps only while visible and re-render only when IDs actually change. */
export function useRunningApps(visible: boolean, active: boolean): Set<number> {
  const [snapshot, setSnapshot] = useState<{ key: string; ids: Set<number> }>(() => {
    const { ids } = runningIds(Router);
    return { key: serializeIds(ids), ids };
  });

  useEffect(() => {
    if (!visible || !active) return;
    let closed = false;
    let timer: ReturnType<typeof setTimeout>;
    const check = () => {
      if (closed) return;
      const { ids } = runningIds(Router);
      const key = serializeIds(ids);
      setSnapshot((prev) => (prev.key === key ? prev : { key, ids }));
      timer = setTimeout(check, 3000);
    };
    timer = setTimeout(check, 3000);
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  }, [visible, active]);

  // Always read fresh on renders driven by other state changes (e.g. QAM reopen or button click).
  const live = runningIds(Router).ids;
  return serializeIds(live) === snapshot.key ? snapshot.ids : live;
}
