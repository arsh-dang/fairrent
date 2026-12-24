"use client";

import Link from "next/link";

import { REPO_URL } from "@/lib/credits";
import { WRAP } from "@/lib/gutter";
import { NAV_LINK } from "@/lib/styles";
import { useHowHref } from "@/lib/useHowHref";

export function SiteHeader() {
  const how = useHowHref();
  return (
    <header className="sticky top-[0px] z-10 border-b border-hairline bg-canvas/90 backdrop-blur-[12px]">
      <div className={`${WRAP} flex h-section items-center justify-between gap-md`}>
      {/* no prefetch: nothing is fetched until it is asked for */}
      <Link href="/" prefetch={false} className="flex min-h-touch items-center gap-base text-title">
        {/* a plain img: the framework's image component writes a style attribute the policy blocks */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" width={32} height={32} />
        FairRent
      </Link>
      <nav aria-label="Site" className="hidden items-center gap-snug md:flex">
        <a href={how} className={NAV_LINK}>
          Under the hood
        </a>
        <Link href="/about" prefetch={false} className={NAV_LINK}>
          About
        </Link>
        <a href={REPO_URL} rel="noreferrer" className="inline-flex min-h-touch items-center gap-base rounded-pill border border-hairline px-md text-label text-ink hover:bg-surface-soft">
          <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16">
            <path d="M6 4L2 8l4 4M10 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="2" />
          </svg>
          GitHub
        </a>
      </nav>
      </div>
    </header>
  );
}
