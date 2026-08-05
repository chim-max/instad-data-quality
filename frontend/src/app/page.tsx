"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ScoreBadge, StatCard } from "@/components/ui";
import { AnalysisSummary, checkHealth, listAnalyses } from "@/lib/api";

export default function DashboardPage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [health, setHealth] = useState<string>("…");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listAnalyses(), checkHealth()])
      .then(([items, h]) => {
        setAnalyses(items);
        setHealth(`${h.app} v${h.version} — ${h.status}`);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  const avg =
    analyses.length > 0
      ? analyses.reduce((acc, a) => acc + (a.quality_score ?? 0), 0) / analyses.length
      : null;

  return (
    <AppShell
      title="Tableau de bord"
      subtitle="Vue d'ensemble des analyses de qualité — Phase 1 (manquants, doublons, score)."
    >
      {error ? (
        <div className="mb-4 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          Impossible de joindre l&apos;API ({error}). Démarrez le backend sur le port 8000.
        </div>
      ) : null}

      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Analyses" value={analyses.length} />
        <StatCard label="Score moyen" value={avg == null ? "—" : avg.toFixed(1)} />
        <StatCard
          label="Erreurs détectées"
          value={analyses.reduce((a, x) => a + x.error_count, 0)}
          hint="Anomalies de sévérité « erreur certaine »"
        />
        <StatCard label="API" value="Locale" hint={health} />
      </div>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-lg font-semibold text-[var(--instad-blue-dark)]">Dernières analyses</h3>
        <Link
          href="/nouvelle-analyse"
          className="rounded-md bg-[var(--instad-orange)] px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
        >
          Nouvelle analyse
        </Link>
      </div>

      <div className="overflow-x-auto rounded-lg border border-[var(--instad-border)] bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-[var(--instad-blue-soft)] text-[var(--instad-blue-dark)]">
            <tr>
              <th className="px-4 py-3">Fichier</th>
              <th className="px-4 py-3">Lignes</th>
              <th className="px-4 py-3">Score</th>
              <th className="px-4 py-3">Anomalies</th>
              <th className="px-4 py-3">Date</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {analyses.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-[var(--instad-muted)]">
                  Aucune analyse pour le moment. Importez un CSV ou Excel pour commencer.
                </td>
              </tr>
            ) : (
              analyses.map((item) => (
                <tr key={item.id} className="border-t border-[var(--instad-border)]">
                  <td className="px-4 py-3 font-medium">{item.original_filename}</td>
                  <td className="px-4 py-3">{item.row_count ?? "—"}</td>
                  <td className="px-4 py-3">
                    <ScoreBadge score={item.quality_score} />
                  </td>
                  <td className="px-4 py-3">
                    {item.anomaly_count}{" "}
                    <span className="text-xs text-[var(--instad-muted)]">
                      ({item.error_count} erreurs / {item.to_verify_count} à vérifier)
                    </span>
                  </td>
                  <td className="px-4 py-3 text-[var(--instad-muted)]">
                    {new Date(item.created_at).toLocaleString("fr-FR")}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      href={`/analyses/${item.id}`}
                      className="text-[var(--instad-blue)] underline-offset-2 hover:underline"
                    >
                      Ouvrir
                    </Link>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}
