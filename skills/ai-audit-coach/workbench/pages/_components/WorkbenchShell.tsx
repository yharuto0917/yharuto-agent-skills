import { Link, useRouter } from "@void/react";
import { useState, type JSX, type ReactNode } from "react";
import { BundleImportDrawer } from "./BundleImportDrawer";
import { IconBrandMark, IconUpload } from "./Icons";

export interface WorkbenchShellProps {
  readonly children: ReactNode;
}

export function WorkbenchShell({ children }: WorkbenchShellProps): JSX.Element {
  const router = useRouter();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const handleImported = (sessionId: string): void => {
    setDrawerOpen(false);
    void router.visit(`/?session=${encodeURIComponent(sessionId)}`);
  };

  return (
    <div className="wb-shell">
      <header className="wb-topbar">
        <div className="wb-topbar-inner">
          <div className="wb-topbar-left">
            <Link href="/" className="wb-brand">
              <IconBrandMark />
              <span>AI Audit Workbench</span>
            </Link>

            <nav className="wb-nav" aria-label="メインナビゲーション">
              <Link href="/" className="wb-nav-link">
                学習ワークベンチ
              </Link>
              <Link href="/atlas" className="wb-nav-link">
                アンチパターン図鑑 (20)
              </Link>
              <Link href="/mastery" className="wb-nav-link">
                習熟度・ルール還元
              </Link>
            </nav>
          </div>

          <div className="wb-topbar-actions">
            <button
              type="button"
              className="wb-btn wb-btn-primary wb-btn-sm"
              onClick={() => setDrawerOpen(true)}
            >
              <IconUpload />
              <span>JSON バンドル取込</span>
            </button>
          </div>
        </div>
      </header>

      <main className="wb-main">{children}</main>

      <BundleImportDrawer
        isOpen={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        onImported={handleImported}
      />
    </div>
  );
}
