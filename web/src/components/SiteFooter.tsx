"use client";

import Link from "next/link";
import { Fragment } from "react";

import { Credit } from "@/components/Credit";
import { usePublic } from "@/components/PublicMode";
import { AUTHOR, CREDITS, GENERAL_INFORMATION, LINKEDIN_URL, REPO_URL } from "@/lib/credits";
import { WRAP } from "@/lib/gutter";
import { NAV_LINK } from "@/lib/styles";
import { useHowHref } from "@/lib/useHowHref";

export function SiteFooter() {
  const how = useHowHref();
  const isPublic = usePublic();
  return (
    <footer className="mt-chapter border-t border-hairline text-caption">
      <div className={`${WRAP} pt-roomy pb-xl`}>
        <div className="flex flex-wrap items-center justify-between gap-lg">
          <Link href="/" prefetch={false} className="flex min-h-touch items-center gap-base text-subtitle">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/icon.svg" alt="" width={22} height={22} />
            FairRent
          </Link>
          <nav aria-label="Footer" className="flex flex-wrap gap-x-lg">
            <a href={how} className={NAV_LINK}>
              Under the hood
            </a>
            <Link href="/about" prefetch={false} className={NAV_LINK}>
              About
            </Link>
            {isPublic && (
              <>
                <Link href="/privacy" prefetch={false} className={NAV_LINK}>
                  Privacy
                </Link>
                <Link href="/examples" prefetch={false} className={NAV_LINK}>
                  Recorded example
                </Link>
              </>
            )}
            <a href={REPO_URL} rel="noreferrer" className={NAV_LINK}>
              GitHub
            </a>
            <a href={LINKEDIN_URL} rel="noreferrer" className={NAV_LINK}>
              LinkedIn
            </a>
          </nav>
          <p className="text-ink-muted">
            © 2026 {AUTHOR} · {GENERAL_INFORMATION.replace(/\.$/, "")}
          </p>
        </div>
        <p className="mt-lg text-micro break-words text-ink-muted">
          {CREDITS.map((line, index) => (
            <Fragment key={line}>
              {index > 0 && " · "}
              <span>
                <Credit line={line} />
              </span>
            </Fragment>
          ))}
        </p>
      </div>
    </footer>
  );
}
