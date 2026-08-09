"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import {
  ErrorBlock,
  LoadingBlock,
  ScoreBadge,
  StatCard,
  formatBytes,
} from "@/components/ui";
import { AnalysisSummary, listAnalyses } from "@/lib/api";

export default function HistoriquePage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listAnalyses()
      .then(setAnalyses)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <AppShell
      title="Historique des analyses"
      subtitle="Chaque import est tracé localement : fichier, dimensions, score et anomalies."
    >
      {error ? <div className="mb-4"><ErrorBlock message={error} /></div> : null}
      {loading ? <LoadingBlock label="Chargement de l’historique…" /> : null}

      {!loading && analyses.length === 0 && !error ? (
        <div className="rounded-lg border border-dashed border-[var(--instad-border)] bg-white px-6 py-10 text-center">
          <p className="font-medium text-[var(--instad-blue-dark)]">Aucune analyse enregistrée</p>
          <Link
            href="/nouvelle-analyse"
            className="mt-4 inline-flex rounded-md bg-[var(--instad-orange)] px-4 py-2 text-sm font-semibold text-white"
          >
            Lancer une nouvelle analyse
          </Link>
        </div>
      ) : null}

      <div className="grid gap-3">
        {analyses.map((item) => (
          <div
            key={item.id}
            className="rounded-lg border border-[var(--instad-border)] bg-white p-4 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-semibold text-[var(--instad-blue-dark)]">{item.original_filename}</p>
                <p className="text-xs text-[var(--instad-muted)]">
                  {new Date(item.created_at).toLocaleString("fr-FR")} · {formatBytes(item.file_size_bytes)}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <ScoreBadge score={item.quality_score} />
                <Link
                  href={`/analyses/${item.id}`}
                  className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)]"
                >
                  Rouvrir l’analyse
                </Link>
              </div>
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              <StatCard
                label="Dimensions"
                value={`${item.row_count ?? "—"} × ${item.column_count ?? "—"}`}
              />
              <StatCard label="Anomalies" value={item.anomaly_count} />
              <StatCard label="Erreurs certaines" value={item.error_count} />
            </div>
          </div>
        ))}
      </div>
    </AppShell>
  );
}
