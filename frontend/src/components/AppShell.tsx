"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Icon } from "@/components/icons";

const links = [
  { href: "/", label: "Tableau de bord" },
  { href: "/nouvelle-analyse", label: "Nouvelle analyse" },
  { href: "/historique", label: "Historique" },
  { href: "/validation", label: "Validation" },
  { href: "/rapport", label: "Rapport" },
];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  // Les pages de résultats d'une analyse sont rattachées à l'historique.
  if (href === "/historique" && pathname.startsWith("/analyses")) return true;
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({
  children,
  title,
  subtitle,
  actions,
}: {
  children: React.ReactNode;
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}) {
  const pathname = usePathname() ?? "/";
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-outline-variant bg-surface-lowest">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Link
              href="/"
              className="flex items-center gap-2.5 rounded-btn focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <span className="inline-flex h-9 w-9 items-center justify-center rounded-tile bg-primary text-on-primary">
                <Icon name="shield" />
              </span>
              <span className="text-title leading-tight text-primary">Nadiif Data Trust</span>
            </Link>
            <span className="hidden items-center rounded-full border border-outline-variant bg-surface-container px-2.5 py-0.5 text-label-sm text-on-surface-variant sm:inline-flex">
              Prototype
            </span>
          </div>

          <nav aria-label="Navigation principale" className="hidden items-center gap-1 md:flex lg:gap-2">
            {links.map((link) => {
              const active = isActive(pathname, link.href);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  className={`inline-flex h-16 items-center border-b-2 px-3 text-label transition-colors duration-150 ${
                    active
                      ? "border-primary text-primary"
                      : "border-transparent text-on-surface-variant hover:text-on-surface"
                  }`}
                >
                  {link.label}
                </Link>
              );
            })}
          </nav>

          <button
            type="button"
            aria-label={menuOpen ? "Fermer le menu" : "Ouvrir le menu"}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
            className="inline-flex h-10 w-10 items-center justify-center rounded-btn border border-outline-variant bg-surface-lowest text-on-surface-variant md:hidden"
          >
            <Icon name={menuOpen ? "x" : "menu"} />
          </button>
        </div>

        {menuOpen ? (
          <nav
            aria-label="Navigation mobile"
            className="flex flex-col gap-1 border-t border-outline-variant bg-surface-lowest px-4 py-3 md:hidden"
          >
            {links.map((link) => {
              const active = isActive(pathname, link.href);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  onClick={() => setMenuOpen(false)}
                  className={`rounded-btn px-3 py-2 text-label ${
                    active ? "bg-primary-container text-primary" : "text-on-surface-variant"
                  }`}
                >
                  {link.label}
                </Link>
              );
            })}
          </nav>
        ) : null}
      </header>

      <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="text-display-sm text-primary md:text-display">{title}</h1>
            {subtitle ? <p className="text-body text-pretty text-on-surface-variant">{subtitle}</p> : null}
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
        {children}
      </main>

      <footer className="border-t border-outline-variant bg-surface-lowest py-6 text-center text-body-sm text-on-surface-variant">
        <p className="mx-auto max-w-4xl px-4">
          Prototype local — Concours National de Prototypage IA · Volet 1, Défi 2 · Aucune donnée n’est
          envoyée hors de cet ordinateur · Les fichiers originaux ne sont jamais modifiés.
        </p>
      </footer>
    </div>
  );
}
