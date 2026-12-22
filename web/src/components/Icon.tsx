/** A line icon from one path, in the text's colour. */
export function Icon({ d, size = 22 }: { d: string; size?: number }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width={size} height={size}>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export const ICON_TILE =
  "flex size-touch shrink-0 items-center justify-center rounded-card bg-hero-tint text-primary-active";
