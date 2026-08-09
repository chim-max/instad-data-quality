import type { Metadata } from "next";
import { Source_Sans_3, Source_Serif_4 } from "next/font/google";
import "./globals.css";

const sourceSans = Source_Sans_3({
  variable: "--font-source-sans",
  subsets: ["latin"],
});

const sourceSerif = Source_Serif_4({
  variable: "--font-source-serif",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "INSTAD Data Quality AI",
  description:
    "Assistant intelligent d'appurement et de contrôle de la qualité des données — Prototype Phase 1 (local).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="fr">
      <body className={`${sourceSans.variable} ${sourceSerif.variable} font-[family-name:var(--font-source-sans)] antialiased`}>
        {children}
      </body>
    </html>
  );
}
