import { AskScreen } from "@/components/AskScreen";
import { SiteFooter } from "@/components/SiteFooter";

export default function Home() {
  return (
    <>
      <main className="px-md py-section md:px-xl lg:px-xxl">
        <AskScreen />
      </main>
      <SiteFooter />
    </>
  );
}
