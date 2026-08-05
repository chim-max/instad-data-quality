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
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-xs uppercase tracking-[0.2em] text-white/70">INSTAD · Djibouti</p>
            <h1 className="font-[family-name:var(--font-display)] text-2xl font-semibold sm:text-3xl">
              Data Quality AI
            </h1>
            <p className="mt-1 max-w-xl text-sm text-white/80">
              Aide à la gouvernance des données publiques — prototype local, sans envoi cloud.
            </p>
          </div>
          <nav className="flex flex-wrap gap-2">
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
        Concours National de Prototypage IA — Volet 1, Défi 2 · Les fichiers originaux ne sont jamais
        écrasés.
      </footer>
    </div>
  );
}
