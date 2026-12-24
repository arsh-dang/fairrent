"use client";

import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";

import { readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

/** The "Under the hood" section is on the landing page only; anywhere else the About page answers. */
export function useHowHref(): string {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  return usePathname() === "/" && runId === null ? "#how" : "/about#how";
}
