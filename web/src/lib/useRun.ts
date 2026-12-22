import { useEffect, useState } from "react";

import { getRun, type Problem, type Progress, type Run, watchSteps } from "@/lib/run";

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    if (signal.aborted) return done();
    const finish = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      done();
    };
    const timer = setTimeout(finish, ms);
    signal.addEventListener("abort", finish);
  });

/** Follows a run until it stops running or cannot be read; stops when the caller goes away. */
export function useRun(runId: string, pollMs: number) {
  const [run, setRun] = useState<Run | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void (async () => {
      while (!signal.aborted) {
        const read = await getRun(runId, signal);
        if (signal.aborted) return;
        if ("problem" in read) return setProblem(read.problem);
        setRun(read.run);
        // a stopped run has no progress: the next one must not start from this one's
        if (read.run.status !== "running") return setProgress(null);
        await watchSteps(runId, (event) => !signal.aborted && setProgress(event), signal);
        // the stream ended or never began: ask again, but not in a tight loop
        await pause(pollMs, signal);
      }
    })();
    return () => controller.abort();
  }, [runId, pollMs, attempt]);

  const retry = () => {
    setProblem(null);
    setAttempt((count) => count + 1);
  };
  /** Read the run afresh, showing nothing of what was read before. */
  const reload = () => {
    setRun(null);
    setProgress(null);
    retry();
  };
  return { run, progress, problem, retry, reload };
}
