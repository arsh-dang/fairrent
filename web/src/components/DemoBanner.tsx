export function DemoBanner() {
  return (
    <p
      role="note"
      className="flex items-center justify-center gap-base bg-ink px-md py-base text-caption text-on-ink"
    >
      <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" className="shrink-0">
        <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d="M8 7v4M8 4.5v1" fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      Demo: don&apos;t enter personal details. Requests go to a free-tier AI model.
    </p>
  );
}
