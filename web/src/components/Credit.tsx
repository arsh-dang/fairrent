// A credit line as given, except that the licence address becomes the link on its name. The link
// is this file's constant: nothing from the data is ever an address.
const LICENCE = "https://creativecommons.org/licenses/by/4.0/";

export function Credit({ line }: { line: string }) {
  const [before, after] = line.split(`CC BY 4.0 (${LICENCE})`);
  if (after === undefined) return <>{line}</>;
  return (
    <>
      {before}
      <a href={LICENCE} rel="noreferrer" className="text-primary-active underline">
        CC BY 4.0
      </a>
      {after}
    </>
  );
}
