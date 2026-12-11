import type React from "react";

import GlobalHeader from "@/components/layout/GlobalHeader";
import MobileBottomNav from "@/components/layout/MobileBottomNav";
import Sidebar from "@/components/layout/Sidebar";
import { tr } from "@/lib/phrases";

import { ConnectionBanner } from "./ConnectionBanner";

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[120] focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-black focus:text-primary-foreground focus:shadow-lg"
      >
        {tr("Spring naar inhoud")}
      </a>
      <div className="spoor-app-shell flex h-[100dvh] min-w-0 overflow-hidden">
        <Sidebar />
        <div className="spoor-shell-body flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          <GlobalHeader />
          <ConnectionBanner />
          <main
            id="main-content"
            tabIndex={-1}
            className="spoor-main-content min-w-0 flex-1 overflow-x-hidden overflow-y-auto outline-none"
          >
            {children}
          </main>
        </div>
        <MobileBottomNav />
      </div>
    </>
  );
}
