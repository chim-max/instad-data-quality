export function ScoreBadge({ score }: { score?: number | null }) {
  if (score == null) return <span className="text-[var(--instad-muted)]">—</span>;
  const color =
    score >= 80 ? "bg-teal-50 text-teal-800" : score >= 60 ? "bg-amber-50 text-amber-800" : "bg-red-50 text-red-800";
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
