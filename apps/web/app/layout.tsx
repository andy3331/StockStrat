import "./globals.css";
import { ReactNode } from "react";

import { NotificationCenter } from "@/components/notification-center";
import { SidebarNav } from "@/components/sidebar-nav";

export const metadata = {
  title: "StockStrat",
  description: "Signal research and ranking platform for active traders",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
      </head>
      <body>
        <div className="flex min-h-screen bg-ink">
          <NotificationCenter />

          <aside className="hidden w-[220px] shrink-0 flex-col border-r border-line bg-ink-light lg:flex">
            <div className="flex h-12 items-center gap-2.5 border-b border-line px-4">
              <div className="flex h-6 w-6 items-center justify-center rounded-md bg-accent/15">
                <svg viewBox="0 0 24 24" className="h-4 w-4 text-accent" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
                  <polyline points="16 7 22 7 22 13" />
                </svg>
              </div>
              <span className="text-sm font-semibold text-white">StockStrat</span>
            </div>

            <SidebarNav />

            <div className="border-t border-line px-3 py-3">
              <div className="rounded-card bg-surface px-3 py-2.5">
                <p className="text-2xs font-medium text-warning">Research only</p>
                <p className="mt-1 text-2xs leading-relaxed text-muted">
                  Signals reflect rules plus calibration. Not financial advice.
                </p>
              </div>
            </div>
          </aside>

          <div className="min-w-0 flex-1">
            <header className="flex h-11 items-center justify-between border-b border-line bg-ink-light px-4 lg:hidden">
              <div className="flex items-center gap-2">
                <div className="flex h-5 w-5 items-center justify-center rounded bg-accent/15">
                  <svg viewBox="0 0 24 24" className="h-3 w-3 text-accent" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
                    <polyline points="16 7 22 7 22 13" />
                  </svg>
                </div>
                <span className="text-sm font-semibold text-white">StockStrat</span>
              </div>
              <span className="rounded-pill bg-warning/10 px-2 py-0.5 text-2xs font-medium text-warning">research</span>
            </header>

            <main className="p-3 sm:p-4 lg:p-5">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
