export function ScoreBadge({ score }: { score?: number | null }) {
  if (score == null) return <span className="text-[var(--instad-muted)]">—</span>;
  const color =
    score >= 80
      ? "bg-teal-50 text-teal-800"
      : score >= 60
        ? "bg-amber-50 text-amber-800"
        : "bg-red-50 text-red-800";
  return (
    <span className={`inline-flex items-center rounded-md px-2.5 py-1 text-sm font-semibold ${color}`}>
      {score.toFixed(1)} / 100
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: "error" | "to_verify" }) {
  if (severity === "error") {
    return (
      <span className="rounded-md bg-red-50 px-2 py-1 text-xs font-semibold text-[var(--instad-error)]">
        Erreur certaine
      </span>
    );
  }
  return (
    <span className="rounded-md bg-[var(--instad-orange-soft)] px-2 py-1 text-xs font-semibold text-[var(--instad-verify)]">
      À vérifier
    </span>
  );
}

export function Phase2Badge() {
  return (
    <span className="rounded-md border border-dashed border-[var(--instad-orange)] bg-[var(--instad-orange-soft)] px-2 py-1 text-xs font-semibold text-[var(--instad-verify)]">
      Prévu en Phase 2
    </span>
  );
}

export function StatCard({
  label,
  value,
  hint,
}: {
  label: string;
  value: string | number;
  hint?: string;
}) {
  return (
    <div className="rounded-lg border border-[var(--instad-border)] bg-white p-4 shadow-sm">
      <p className="text-xs uppercase tracking-wide text-[var(--instad-muted)]">{label}</p>
      <p className="mt-2 text-2xl font-semibold text-[var(--instad-blue)]">{value}</p>
      {hint ? <p className="mt-1 text-xs text-[var(--instad-muted)]">{hint}</p> : null}
    </div>
  );
}

export function SectionCard({
  title,
  children,
  action,
}: {
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-[var(--instad-border)] bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-lg font-semibold text-[var(--instad-blue-dark)]">{title}</h3>
        {action}
      </div>
      {children}
    </section>
  );
}

export function LoadingBlock({ label = "Chargement en cours…" }: { label?: string }) {
  return (
    <div className="rounded-lg border border-[var(--instad-border)] bg-white px-4 py-10 text-center shadow-sm">
      <div className="mx-auto mb-3 h-8 w-8 animate-spin rounded-full border-2 border-[var(--instad-blue-soft)] border-t-[var(--instad-blue)]" />
      <p className="text-sm text-[var(--instad-muted)]">{label}</p>
    </div>
  );
}

export function ErrorBlock({ message }: { message: string }) {
  return (
    <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      {message}
    </div>
  );
}

export function ScoreBar({ score }: { score: number }) {
  const width = Math.max(0, Math.min(100, score));
  const barColor = score >= 80 ? "#0f766e" : score >= 60 ? "#b45309" : "#b91c1c";
  return (
    <div>
      <div className="mb-2 flex items-end justify-between gap-3">
        <p className="text-4xl font-semibold text-[var(--instad-blue)]">{score.toFixed(1)}</p>
        <p className="pb-1 text-sm text-[var(--instad-muted)]">sur 100</p>
      </div>
      <div className="h-3 overflow-hidden rounded-full bg-[var(--instad-blue-soft)]">
        <div className="h-full rounded-full transition-all" style={{ width: `${width}%`, background: barColor }} />
      </div>
    </div>
  );
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} o`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Ko`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} Mo`;
}

export function categoryLabel(category: string): string {
  const map: Record<string, string> = {
    missing: "Valeurs manquantes",
    duplicate: "Doublons",
    duplicate_id: "Identifiants dupliqués",
    invalid_domain: "Hors domaine (codes)",
    validity_summary: "Synthèse validité",
    incoherence: "Incohérence",
    coherence_summary: "Synthèse cohérence",
    rules_summary: "Règles manuel INSTAD",
    outlier_iqr: "Atypique (IQR)",
    outlier_iforest: "Atypique (Isolation Forest)",
    outlier_summary: "Synthèse atypiques",
  };
  return map[category] ?? category;
}
