"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ErrorBlock, LoadingBlock, ScoreBadge, StatCard } from "@/components/ui";
import { AnalysisSummary, listAnalyses } from "@/lib/api";

export default function DashboardPage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listAnalyses()
      .then(setAnalyses)
      .catch((err: Error) =>
        setError(
          `Impossible de joindre le service local. Vérifiez que le backend est démarré sur le port 8000. (${err.message})`,
        ),
      )
      .finally(() => setLoading(false));
  }, []);

  const totalRows = analyses.reduce((acc, a) => acc + (a.row_count ?? 0), 0);
  const totalAnomalies = analyses.reduce((acc, a) => acc + a.anomaly_count, 0);
  const avg =
    analyses.length > 0
      ? analyses.reduce((acc, a) => acc + (a.quality_score ?? 0), 0) / analyses.length
      : null;

  return (
    <AppShell
      title="Tableau de bord"
      subtitle="Vue d’ensemble des analyses locales — prototype Phase 1 (valeurs manquantes, doublons, score initial)."
    >
      {error ? <div className="mb-4"><ErrorBlock message={error} /></div> : null}
      {loading ? <LoadingBlock label="Chargement du tableau de bord…" /> : null}

      {!loading && !error ? (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Analyses enregistrées" value={analyses.length} />
            <StatCard label="Lignes analysées" value={totalRows.toLocaleString("fr-FR")} />
            <StatCard
              label="Anomalies détectées"
              value={totalAnomalies.toLocaleString("fr-FR")}
              hint="Manquants et doublons (Phase 1)"
            />
            <StatCard label="Score moyen" value={avg == null ? "—" : avg.toFixed(1)} hint="Sur 100" />
          </div>

          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-lg font-semibold text-[var(--instad-blue-dark)]">Analyses récentes</h3>
            <Link
              href="/nouvelle-analyse"
              className="rounded-md bg-[var(--instad-orange)] px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90"
            >
              Lancer une nouvelle analyse
            </Link>
          </div>

          {analyses.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[var(--instad-border)] bg-white px-6 py-12 text-center shadow-sm">
              <p className="text-lg font-medium text-[var(--instad-blue-dark)]">Aucune analyse pour le moment</p>
              <p className="mx-auto mt-2 max-w-md text-sm text-[var(--instad-muted)]">
                Importez un fichier CSV ou Excel synthétique pour lancer le contrôle de qualité. Le fichier
                original sera conservé séparément.
              </p>
              <Link
                href="/nouvelle-analyse"
                className="mt-5 inline-flex rounded-md bg-[var(--instad-blue)] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)]"
              >
                Lancer une nouvelle analyse
              </Link>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[var(--instad-border)] bg-white shadow-sm">
              <table className="min-w-full text-left text-sm">
                <thead className="bg-[var(--instad-blue-soft)] text-[var(--instad-blue-dark)]">
                  <tr>
                    <th className="px-4 py-3">Fichier</th>
                    <th className="px-4 py-3">Dimensions</th>
                    <th className="px-4 py-3">Score</th>
                    <th className="px-4 py-3">Anomalies</th>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody>
                  {analyses.slice(0, 8).map((item) => (
                    <tr key={item.id} className="border-t border-[var(--instad-border)]">
                      <td className="px-4 py-3 font-medium">{item.original_filename}</td>
                      <td className="px-4 py-3">
                        {item.row_count ?? "—"} × {item.column_count ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={item.quality_score} />
                      </td>
                      <td className="px-4 py-3">{item.anomaly_count}</td>
                      <td className="px-4 py-3 text-[var(--instad-muted)]">
                        {new Date(item.created_at).toLocaleString("fr-FR")}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Link
                          href={`/analyses/${item.id}`}
                          className="font-medium text-[var(--instad-blue)] underline-offset-2 hover:underline"
                        >
                          Ouvrir
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : null}
    </AppShell>
  );
}
