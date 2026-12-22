"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";

import { REPO_URL } from "@/lib/credits";
import { GUTTER } from "@/lib/gutter";
import { GHOST, NAV_LINK } from "@/lib/styles";
import { readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

export function SiteHeader() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  // the section is on the landing page only; anywhere else the About page answers
  const landing = usePathname() === "/" && runId === null;
  return (
    <header className={`flex flex-wrap items-center justify-between gap-x-md border-b border-hairline py-xxs ${GUTTER}`}>
      {/* no prefetch: nothing is fetched until it is asked for */}
      <Link href="/" prefetch={false} className="flex min-h-touch items-center gap-base text-title">
        {/* a plain img: the framework's image component writes a style attribute the policy blocks */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" width={32} height={32} />
        FairRent
      </Link>
      <nav aria-label="Site" className="flex items-center gap-md">
        <a href={landing ? "#how" : "/about#how"} className={NAV_LINK}>
          How it works
        </a>
        <Link href="/about" prefetch={false} className={NAV_LINK}>
          About
        </Link>
        <a href={REPO_URL} rel="noreferrer" className={GHOST}>
          <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16">
            <path d="M6 4L2 8l4 4M10 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="2" />
          </svg>
          GitHub
        </a>
      </nav>
    </header>
  );
}
