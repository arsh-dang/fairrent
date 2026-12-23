"use client";

import Link from "next/link";

import { usePublic } from "@/components/PublicMode";
import { PROSE_LINK } from "@/lib/styles";

export function DemoNote() {
  const isPublic = usePublic();
  return (
    <p role="note" className="text-caption text-ink-muted">
      Demo. Don&apos;t enter personal details.
      {isPublic && (
        <>
          {" "}
          <Link href="/privacy" prefetch={false} className={PROSE_LINK}>
            What is kept
          </Link>
        </>
      )}
    </p>
  );
}
