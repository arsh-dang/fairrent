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
    <footer className={`bg-surface-soft py-xl text-caption text-ink-muted ${GUTTER}`}>
      <div className="mx-auto grid max-w-stage gap-lg md:grid-cols-4">
        <div>
          <p className="text-title text-ink">FairRent</p>
          <p className="mt-xxs">Covers {COVERED}.</p>
        </div>
        <nav aria-label="Footer">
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
        <div className="md:col-span-2">
          {CREDITS.map((line) => (
            <p key={line} className="mt-xxs break-words">
              <Credit line={line} />
            </p>
          ))}
        </div>
      </div>
      <p className="mx-auto mt-lg max-w-stage border-t border-hairline pt-md">
        © 2026 {AUTHOR} · {GENERAL_INFORMATION.replace(/\.$/, "")}
      </p>
    </footer>
  );
}
