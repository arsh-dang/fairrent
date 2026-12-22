import { Credit } from "@/components/Credit";
import { COVERED, CREDITS, GENERAL_INFORMATION } from "@/lib/credits";
import { GUTTER } from "@/lib/gutter";

export function SiteFooter() {
  return (
    <footer className={`bg-surface-soft py-xl text-caption text-ink-muted ${GUTTER}`}>
      <div className="mx-auto grid max-w-stage gap-lg md:grid-cols-2">
        <div>
          <p className="text-title text-ink">FairRent</p>
          <p className="mt-xxs">Covers {COVERED}.</p>
        </div>
        <div>
          {CREDITS.map((line) => (
            <p key={line} className="mt-xxs break-words">
              <Credit line={line} />
            </p>
          ))}
          <p className="mt-base">{GENERAL_INFORMATION}</p>
        </div>
      </div>
    </footer>
  );
}
