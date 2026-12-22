"use client";

export default function Failed({ reset }: { reset: () => void }) {
  return (
    <main className="mx-auto w-full max-w-report flex-1 px-md py-section md:px-xl lg:px-xxl">
      <h1 className="text-display">Something went wrong</h1>
      <p className="mt-md text-ink-muted">This page could not be shown.</p>
      <button type="button" onClick={reset} className="mt-md min-h-touch text-label text-primary-active underline">
        Try again
      </button>
    </main>
  );
}
