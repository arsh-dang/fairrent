"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";

import { REPO_URL } from "@/lib/credits";
import { GUTTER } from "@/lib/gutter";
import { readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;
const LINK = "flex min-h-touch items-center text-label text-primary-active underline";

export function SiteHeader() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  // the section is on the landing page only; anywhere else the About page answers
  const landing = usePathname() === "/" && runId === null;
  return (
    <header className={`flex flex-wrap items-center justify-between gap-x-md border-b border-hairline py-xxs ${GUTTER}`}>
      <Link href="/" className="flex min-h-touch items-center gap-base text-title">
        {/* a plain img: the framework's image component writes a style attribute the policy blocks */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" width={32} height={32} />
        FairRent
      </Link>
      <nav aria-label="Site" className="flex items-center gap-md">
        <a href={landing ? "#how" : "/about#how"} className={LINK}>
          How it works
        </a>
        <Link href="/about" className={LINK}>
          About
        </Link>
        <a href={REPO_URL} rel="noreferrer" className={LINK}>
          GitHub
        </a>
      </nav>
    </header>
  );
}
