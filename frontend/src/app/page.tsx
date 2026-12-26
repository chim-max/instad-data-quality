"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import {
  ErrorBlock,
  LoadingBlock,
  ScoreBadge,
  StatCard,
  btnCta,
  cardClass,
  linkText,
  tableClass,
  tdClass,
  thClass,
  theadClass,
  trClass,
} from "@/components/ui";
import { AnalysisSummary, analysisLabel, listAnalyses } from "@/lib/api";

function fileIcon(name: string) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".sav")) return "database" as const;
  if (lower.endsWith(".xlsx")) return "fileSpreadsheet" as const;
  return "fileText" as const;
}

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
      subtitle="Assistant intelligent d’appurement et de contrôle de la qualité des données — vue d’ensemble des analyses locales."
    >
      {error ? <ErrorBlock message={error} /> : null}
      {loading ? <LoadingBlock label="Chargement du tableau de bord…" /> : null}

      {!loading && !error ? (
        <>
          <section aria-label="Indicateurs clés" className="grid grid-cols-1 items-stretch gap-6 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Analyses enregistrées" value={analyses.length} icon="fileSpreadsheet" />
            <StatCard label="Lignes analysées" value={totalRows.toLocaleString("fr-FR")} icon="rows" />
            <StatCard
              label="Anomalies détectées"
              value={totalAnomalies.toLocaleString("fr-FR")}
              hint="Manquants et doublons (Phase 1)"
              icon="alert"
              tone="warning"
            />
            <StatCard
              label="Score moyen"
              value={avg == null ? "—" : avg.toFixed(1)}
              hint="Sur 100"
              icon="shield"
              tone="success"
            />
          </section>

          <section aria-labelledby="recent-title" className="flex flex-col gap-4">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <h2 id="recent-title" className="text-headline text-primary">
                Analyses récentes
              </h2>
              <Link href="/nouvelle-analyse" className={`${btnCta} self-start sm:self-auto`}>
                <Icon name="plus" />
                Lancer une nouvelle analyse
              </Link>
            </div>

            {analyses.length === 0 ? (
              <div className={`${cardClass} flex flex-col items-center gap-4 p-8 text-center`}>
                <span className="inline-flex h-16 w-16 items-center justify-center rounded-full bg-primary-container text-primary">
                  <Icon name="fileSpreadsheet" className="h-8 w-8" />
                </span>
                <div className="flex max-w-md flex-col gap-1">
                  <h3 className="text-headline text-on-surface">Aucune analyse enregistrée</h3>
                  <p className="text-body text-pretty text-on-surface-variant">
                    Importez un fichier CSV, XLSX ou SAV pour obtenir un score de qualité et détecter
                    automatiquement les anomalies. Le fichier original sera conservé séparément.
                  </p>
                </div>
                <Link href="/nouvelle-analyse" className={btnCta}>
                  <Icon name="upload" />
                  Lancer une nouvelle analyse
                </Link>
              </div>
            ) : (
              <div className="overflow-x-auto rounded-card border border-outline-variant bg-surface-lowest shadow-sm">
                <table className={tableClass}>
                  <thead className={theadClass}>
                    <tr>
                      <th scope="col" className={`${thClass} px-6 py-3.5`}>Fichier</th>
                      <th scope="col" className={`${thClass} px-6 py-3.5`}>Dimensions</th>
                      <th scope="col" className={`${thClass} px-6 py-3.5`}>Score</th>
                      <th scope="col" className={`${thClass} px-6 py-3.5`}>Anomalies</th>
                      <th scope="col" className={`${thClass} px-6 py-3.5`}>Date</th>
                      <th scope="col" className={`${thClass} px-6 py-3.5 text-right`}>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analyses.slice(0, 8).map((item) => (
                      <tr key={item.id} className={trClass}>
                        <td className={`${tdClass} px-6 py-4`}>
                          <div className="flex items-center gap-2.5">
                            <span className="text-on-surface-variant">
                              <Icon name={fileIcon(item.original_filename)} />
                            </span>
                            <span className="text-body font-medium">{analysisLabel(item)}</span>
                          </div>
                        </td>
                        <td className={`${tdClass} px-6 py-4 text-body tabular-nums text-on-surface-variant`}>
                          {item.row_count ?? "—"} × {item.column_count ?? "—"}
                        </td>
                        <td className={`${tdClass} px-6 py-4`}>
                          <ScoreBadge score={item.quality_score} />
                        </td>
                        <td className={`${tdClass} px-6 py-4 text-body tabular-nums`}>{item.anomaly_count}</td>
                        <td className={`${tdClass} px-6 py-4 text-body tabular-nums text-on-surface-variant`}>
                          {new Date(item.created_at).toLocaleString("fr-FR")}
                        </td>
                        <td className={`${tdClass} px-6 py-4 text-right`}>
                          <Link href={`/analyses/${item.id}`} className={linkText}>
                            Ouvrir
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </AppShell>
  );
}
