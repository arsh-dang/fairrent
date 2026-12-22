// Next's own 404 page uses inline styles, which the security policy blocks.
export default function NotFound() {
  return (
    <main className="mx-auto w-full max-w-report flex-1 px-md py-section md:px-xl lg:px-xxl">
      <h1 className="text-display">Page not found</h1>
      <p className="mt-md text-ink-muted">There is nothing at this address.</p>
    </main>
  );
}
