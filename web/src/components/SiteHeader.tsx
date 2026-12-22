import { REPO_URL } from "@/lib/credits";

export function SiteHeader() {
  return (
    <header className="flex items-center justify-between border-b border-hairline px-md py-xxs md:px-xl lg:px-xxl">
      <p className="flex items-center gap-base text-title">
        {/* a plain img: the framework's image component writes a style attribute the policy blocks */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" width={32} height={32} />
        FairRent
      </p>
      <a href={REPO_URL} rel="noreferrer" className="flex min-h-touch items-center text-label text-primary underline">
        GitHub
      </a>
    </header>
  );
}
