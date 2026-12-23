import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";

import { PublicMode } from "@/components/PublicMode";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";

import { publicMode } from "@/lib/guard";

import "./globals.css";

// served from this app: the build needs no network and the browser calls no font service
const inter = localFont({
  src: "./fonts/inter-latin-wght-normal.woff2",
  variable: "--font-inter",
  weight: "100 900",
  display: "swap",
});

export const metadata: Metadata = {
  title: "FairRent",
  description: "Is this rent fair?",
};

// each response carries its own script nonce, so no page is built ahead of time
export const dynamic = "force-dynamic";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-AU" className={inter.variable}>
      {/* at least the window's height, so the footer is never partway up */}
      <body className="flex min-h-svh flex-col">
        <PublicMode value={publicMode()}>
          <SiteHeader />
          {children}
          <SiteFooter />
        </PublicMode>
      </body>
    </html>
  );
}
