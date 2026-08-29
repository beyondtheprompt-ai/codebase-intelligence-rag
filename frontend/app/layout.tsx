import type { Metadata } from "next";
import { IBM_Plex_Mono, Martian_Mono, Source_Serif_4 } from "next/font/google";

import "./globals.css";

// Three faces, three jobs (see the pinned identity):
// display/labels, answer prose, and everything that is code or data.
const martianMono = Martian_Mono({
  subsets: ["latin"],
  weight: ["700", "800"],
  variable: "--font-martian-mono",
});

const sourceSerif = Source_Serif_4({
  subsets: ["latin"],
  weight: ["400", "600"],
  style: ["normal", "italic"],
  variable: "--font-source-serif",
});

const plexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-plex-mono",
});

export const metadata: Metadata = {
  title: "Concordance — Codebase Intelligence",
  description:
    "Ask questions about a source repository and get evidence-backed answers with exact file and line citations.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${martianMono.variable} ${sourceSerif.variable} ${plexMono.variable}`}
    >
      <body className="min-h-screen bg-porcelain text-graphite antialiased">{children}</body>
    </html>
  );
}
