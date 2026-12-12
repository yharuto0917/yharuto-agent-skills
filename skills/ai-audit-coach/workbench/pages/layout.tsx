/// <reference types="vite/client" />
import type { JSX, ReactNode } from "react";
import "./components/styles/tokens.css";
import "./components/styles/workbench.css";
import { WorkbenchShell } from "./_components/WorkbenchShell";

export default function RootLayout({
  children,
}: {
  readonly children: ReactNode;
}): JSX.Element {
  return <WorkbenchShell>{children}</WorkbenchShell>;
}
