import { useSyncExternalStore } from "react";

// the two-column breakpoint in DESIGN.md (split)
const QUERY = "(min-width: 1024px)";

function watch(changed: () => void) {
  const list = window.matchMedia?.(QUERY);
  list?.addEventListener("change", changed);
  return () => list?.removeEventListener("change", changed);
}

/** True from two columns up: the decision panel's summary is drawn only there, never twice. */
export const useWide = () =>
  useSyncExternalStore(
    watch,
    () => Boolean(window.matchMedia?.(QUERY).matches),
    () => false,
  );
