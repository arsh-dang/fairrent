// The one thing kept in the browser: the id of the run in hand, so a reload does not lose it
// (ADR-0019, Amendment 2). A random UUID, gone when the tab closes. Never any renter text.

const KEY = "fairrent.run";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const isRunId = (value: unknown): value is string =>
  typeof value === "string" && UUID.test(value);

const listeners = new Set<() => void>();
let memory: string | null = null; // stands in where storage is blocked or full

export function readRunId(): string | null {
  try {
    const stored = window.sessionStorage.getItem(KEY);
    return isRunId(stored) ? stored : memory;
  } catch {
    return memory;
  }
}

export function keepRunId(runId: string | null): void {
  memory = isRunId(runId) ? runId : null;
  try {
    if (memory === null) window.sessionStorage.removeItem(KEY);
    else window.sessionStorage.setItem(KEY, memory);
  } catch {
    // blocked storage: the id lives as long as the page does
  }
  listeners.forEach((listener) => listener());
}

export function watchRunId(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
