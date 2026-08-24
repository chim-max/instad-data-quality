import Link from "next/link";

const links = [
  { href: "/", label: "Tableau de bord" },
  { href: "/nouvelle-analyse", label: "Nouvelle analyse" },
  { href: "/historique", label: "Historique" },
  { href: "/validation", label: "Validation" },
  { href: "/rapport", label: "Rapport" },
];

export function AppShell({
  children,
  title,
  subtitle,
}: {
  children: React.ReactNode;
  title: string;
  subtitle?: string;
}) {
  return (
    <div className="min-h-screen">
      <header className="border-b border-[var(--instad-border)] bg-[var(--instad-blue)] text-white">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-5 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <p className="text-xs uppercase tracking-[0.18em] text-white/70">INSTAD · République de Djibouti</p>
              <span className="rounded-md bg-[var(--instad-orange)] px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
                Prototype – Phase 2
              </span>
            </div>
            <h1 className="font-[family-name:var(--font-display)] text-2xl font-semibold leading-tight sm:text-3xl">
              INSTAD Data Quality AI
            </h1>
            <p className="mt-1 max-w-2xl text-sm text-white/85">
              Assistant intelligent d&apos;appurement et de contrôle de la qualité des données
            </p>
          </div>
          <nav className="flex flex-wrap gap-2" aria-label="Navigation principale">
            {links.map((link) => (
              <Link
                key={link.href}
                href={link.href}
                className="rounded-md bg-white/10 px-3 py-2 text-sm font-medium hover:bg-white/20"
              >
                {link.label}
              </Link>
            ))}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8">
        <div className="mb-6">
          <h2 className="font-[family-name:var(--font-display)] text-2xl text-[var(--instad-blue-dark)]">
            {title}
          </h2>
          {subtitle ? <p className="mt-1 text-[var(--instad-muted)]">{subtitle}</p> : null}
        </div>
        {children}
      </main>

      <footer className="border-t border-[var(--instad-border)] py-6 text-center text-xs text-[var(--instad-muted)]">
        Prototype local — Concours National de Prototypage IA · Volet 1, Défi 2 · Aucune donnée n’est
        envoyée hors de cet ordinateur · Les fichiers originaux ne sont jamais modifiés.
      </footer>
    </div>
  );
}
