"use client";

import { useSyncExternalStore } from "react";

import { COVERED, CREDITS, GENERAL_INFORMATION, REPO_URL } from "@/lib/credits";
import { readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

/** The landing page's footer. A report carries its own credits, so a run has none of this. */
export function SiteFooter() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  if (runId !== null) return null;
  return (
    <footer className="px-md py-xl text-caption text-ink-muted md:px-xl lg:px-xxl">
      <div className="mx-auto max-w-search">
        <p className="text-label text-ink">Covers {COVERED}.</p>
        {CREDITS.map((line) => (
          <p key={line} className="mt-xxs break-words">
            {line}
          </p>
        ))}
        <p className="mt-base">{GENERAL_INFORMATION}</p>
        <a href={REPO_URL} rel="noreferrer" className="mt-base inline-flex min-h-touch items-center text-primary underline">
          GitHub
        </a>
      </div>
    </footer>
  );
}
