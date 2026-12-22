"use client";

import Link from "next/link";

import { Credit } from "@/components/Credit";
import { AUTHOR, COVERED, CREDITS, GENERAL_INFORMATION, LINKEDIN_URL, REPO_URL } from "@/lib/credits";
import { GUTTER } from "@/lib/gutter";
import { NAV_LINK } from "@/lib/styles";
import { useHowHref } from "@/lib/useHowHref";

export function SiteFooter() {
  const how = useHowHref();
  return (
    <footer className={`text-caption text-ink-muted ${GUTTER}`}>
      <div className="mx-auto max-w-stage border-t border-hairline py-md">
        <div className="flex flex-col gap-base lg:flex-row lg:items-center lg:gap-md">
          <p className="lg:flex-1">
            <span className="text-title text-ink">FairRent</span> <span className="ml-xxs">Covers {COVERED}.</span>
          </p>
          <nav aria-label="Footer" className="flex flex-wrap gap-x-md">
            <a href={how} className={NAV_LINK}>
              How it works
            </a>
            <Link href="/about" prefetch={false} className={NAV_LINK}>
              About
            </Link>
            <a href={REPO_URL} rel="noreferrer" className={NAV_LINK}>
              GitHub
            </a>
            <a href={LINKEDIN_URL} rel="noreferrer" className={NAV_LINK}>
              LinkedIn
            </a>
          </nav>
          <p className="lg:flex-1 lg:text-right">
            © 2026 {AUTHOR} · {GENERAL_INFORMATION.replace(/\.$/, "")}
          </p>
        </div>
        <p className="mt-base break-words">
          {CREDITS.map((line) => (
            <span key={line} className="mr-base">
              <Credit line={line} />
            </span>
          ))}
        </p>
      </div>
    </footer>
  );
}
