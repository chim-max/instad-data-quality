"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ScoreBadge, StatCard } from "@/components/ui";
import { AnalysisSummary, listAnalyses } from "@/lib/api";

export default function HistoriquePage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listAnalyses()
      .then(setAnalyses)
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <AppShell title="Historique des analyses" subtitle="Traçabilité des imports et scores de qualité.">
      {error ? (
        <div className="mb-4 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      ) : null}

      <div className="grid gap-3">
        {analyses.map((item) => (
          <Link
            key={item.id}
            href={`/analyses/${item.id}`}
            className="rounded-lg border border-[var(--instad-border)] bg-white p-4 shadow-sm transition hover:border-[var(--instad-blue)]"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-semibold text-[var(--instad-blue-dark)]">{item.original_filename}</p>
                <p className="text-xs text-[var(--instad-muted)]">
                  SHA-256 : {item.sha256.slice(0, 16)}… ·{" "}
                  {new Date(item.created_at).toLocaleString("fr-FR")}
                </p>
              </div>
              <ScoreBadge score={item.quality_score} />
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              <StatCard label="Lignes" value={item.row_count ?? "—"} />
              <StatCard label="Anomalies" value={item.anomaly_count} />
              <StatCard label="Erreurs" value={item.error_count} />
            </div>
          </Link>
        ))}
        {analyses.length === 0 && !error ? (
          <p className="text-[var(--instad-muted)]">Aucun historique pour le moment.</p>
        ) : null}
      </div>
    </AppShell>
  );
}
