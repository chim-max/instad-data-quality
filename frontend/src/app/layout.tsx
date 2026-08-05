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
    "Prototype local d'analyse de qualité des données pour l'INSTAD — Concours National de Prototypage IA de Djibouti.",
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
