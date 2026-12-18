import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Concordance | Codebase Intelligence",
  description: "Ask questions about a source repository and check the exact code behind the answer.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
