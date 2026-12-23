import { useEffect, useState } from "react";

import { getRun, type Problem, type Progress, type Run, watchSteps } from "@/lib/run";
import { unreachable, whileWaking } from "@/lib/waking";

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
export function useRun(runId: string, pollMs: number, isPublic = false) {
  const [waking, setWaking] = useState(false);
  const [run, setRun] = useState<Run | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void (async () => {
      while (!signal.aborted) {
        const ask = (one: AbortSignal) => getRun(runId, one, isPublic);
        const read = isPublic
          ? await whileWaking(
              ask,
              (answer) => "problem" in answer && answer.problem.code === "API_DOWN",
              (now) => !signal.aborted && setWaking(now),
              signal,
            )
          : await ask(signal);
        if (signal.aborted) return;
        if ("problem" in read) {
          const { code, message } = read.problem;
          return setProblem(isPublic ? { code, message: unreachable(code, message) } : read.problem);
        }
        setRun(read.run);
        // a stopped run has no progress: the next one must not start from this one's
        if (read.run.status !== "running") return setProgress(null);
        await watchSteps(runId, (event) => !signal.aborted && setProgress(event), signal);
        // the stream ended or never began: ask again, but not in a tight loop
        await pause(pollMs, signal);
      }
    })();
    return () => controller.abort();
  }, [runId, pollMs, attempt, isPublic]);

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
  return { run, progress, problem, retry, reload, waking };
}
