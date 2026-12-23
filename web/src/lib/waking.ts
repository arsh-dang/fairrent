// A stopped machine takes a while to answer (SPEC AC-136). Public mode only: say so, and ask again.

export const RETRY_MS = 2000;
export const SLOW_MS = 3000;
export const GIVE_UP_MS = 60_000;

export const WAKING = "Waking up the demo. The first check after a quiet spell takes a few seconds.";

/** The words for a public visitor when waking did not help. */
export const unreachable = (code: string, message: string) =>
  code === "API_DOWN" ? "The service can't be reached. Try again in a minute." : message;

/** One try, ended (as "down") when the minute is up, so a request that hangs is given up too. */
async function within<T>(
  ms: number,
  ask: (signal: AbortSignal) => Promise<T>,
  signal?: AbortSignal,
): Promise<T> {
  const controller = new AbortController();
  const end = () => controller.abort();
  const timer = setTimeout(end, ms);
  signal?.addEventListener("abort", end);
  try {
    return await ask(controller.signal);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", end);
  }
}

const pause = (signal?: AbortSignal) =>
  new Promise<void>((done) => {
    const finish = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", finish);
      done();
    };
    const timer = setTimeout(finish, RETRY_MS);
    signal?.addEventListener("abort", finish);
  });

/** Asks until the answer is not "down", for up to a minute. `ask` must be safe to repeat. */
export async function whileWaking<T>(
  ask: (signal: AbortSignal) => Promise<T>,
  isDown: (answer: T) => boolean,
  onWaking: (waking: boolean) => void,
  signal?: AbortSignal,
): Promise<T> {
  const until = Date.now() + GIVE_UP_MS;
  const slow = setTimeout(() => onWaking(true), SLOW_MS);
  try {
    for (;;) {
      const answer = await within(Math.max(until - Date.now(), 0), ask, signal);
      if (!isDown(answer) || signal?.aborted || Date.now() >= until) return answer;
      onWaking(true);
      await pause(signal);
      if (signal?.aborted) return answer;
    }
  } finally {
    clearTimeout(slow);
    onWaking(false);
  }
}
