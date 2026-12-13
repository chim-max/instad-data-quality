"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import {
  ErrorBlock,
  LoadingBlock,
  ScoreBadge,
  btnCta,
  btnPrimary,
  cardClass,
  formatBytes,
} from "@/components/ui";
import { AnalysisSummary, listAnalyses } from "@/lib/api";

function fileIcon(name: string) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".sav")) return "database" as const;
  if (lower.endsWith(".xlsx")) return "fileSpreadsheet" as const;
  return "fileText" as const;
}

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
      actions={
        <Link href="/nouvelle-analyse" className={btnCta}>
          <Icon name="plus" />
          Nouvelle analyse
        </Link>
      }
    >
      {error ? <ErrorBlock message={error} /> : null}
      {loading ? <LoadingBlock label="Chargement de l’historique…" /> : null}

      {!loading && analyses.length === 0 && !error ? (
        <div className={`${cardClass} flex flex-col items-center gap-4 p-8 text-center`}>
          <span className="inline-flex h-16 w-16 items-center justify-center rounded-full bg-primary-container text-primary">
            <Icon name="history" className="h-8 w-8" />
          </span>
          <h2 className="text-headline text-on-surface">Aucune analyse enregistrée</h2>
          <Link href="/nouvelle-analyse" className={btnCta}>
            <Icon name="upload" />
            Lancer une nouvelle analyse
          </Link>
        </div>
      ) : null}

      <div className="flex flex-col gap-4">
        {analyses.map((item) => (
          <article key={item.id} className={`${cardClass} flex flex-col gap-4`}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex min-w-0 items-center gap-3">
                <span className="inline-flex h-10 w-10 items-center justify-center rounded-tile bg-primary-container text-primary">
                  <Icon name={fileIcon(item.original_filename)} />
                </span>
                <div className="min-w-0">
                  <p className="truncate text-title text-on-surface">{item.original_filename}</p>
                  <p className="text-body-sm tabular-nums text-on-surface-variant">
                    {new Date(item.created_at).toLocaleString("fr-FR")} · {formatBytes(item.file_size_bytes)}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <ScoreBadge score={item.quality_score} />
                <Link href={`/analyses/${item.id}`} className={btnPrimary}>
                  Rouvrir l’analyse
                  <Icon name="arrowRight" className="h-4 w-4" />
                </Link>
              </div>
            </div>
            <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {[
                ["Dimensions", `${item.row_count ?? "—"} × ${item.column_count ?? "—"}`, "text-primary"],
                ["Anomalies", String(item.anomaly_count), "text-primary"],
                ["Erreurs certaines", String(item.error_count), item.error_count > 0 ? "text-danger" : "text-success"],
              ].map(([label, value, color]) => (
                <div
                  key={label}
                  className="flex items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low px-4 py-3"
                >
                  <dt className="text-label-sm uppercase text-on-surface-variant">{label}</dt>
                  <dd className={`text-title tabular-nums ${color}`}>{value}</dd>
                </div>
              ))}
            </dl>
          </article>
        ))}
      </div>
    </AppShell>
  );
}
