"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import {
  ErrorBlock,
  LoadingBlock,
  SectionCard,
  btnPrimary,
  btnSecondary,
  fieldLabel,
  selectClass,
} from "@/components/ui";
import { AnalysisSummary, analysisLabel, listAnalyses, reportUrl } from "@/lib/api";

export default function RapportPage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [analysisId, setAnalysisId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    listAnalyses()
      .then((rows) => {
        setAnalyses(rows);
        if (rows[0]) setAnalysisId(rows[0].id);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <AppShell title="Rapport final">
        <LoadingBlock />
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Rapport final"
      subtitle="Synthèse score / anomalies / décisions — sans microdonnées. Imprimable en PDF depuis le navigateur."
    >
      {error ? <ErrorBlock message={error} /> : null}
      <SectionCard title="Générer un rapport">
        <div className="max-w-xl">
          <label htmlFor="report-analysis" className={fieldLabel}>
            Analyse
          </label>
          <select
            id="report-analysis"
            value={analysisId}
            onChange={(e) => setAnalysisId(e.target.value)}
            className={`${selectClass} w-full`}
          >
            {analyses.map((a) => (
              <option key={a.id} value={a.id}>
                {analysisLabel(a)} · {a.quality_score ?? "—"} / 100
              </option>
            ))}
          </select>
        </div>
        {analysisId ? (
          <div className="flex flex-wrap gap-2 border-t border-outline-variant pt-4">
            <a href={reportUrl(analysisId, "html")} target="_blank" rel="noreferrer" className={btnPrimary}>
              <Icon name="fileText" className="h-4 w-4" />
              Ouvrir rapport HTML
            </a>
            <a href={reportUrl(analysisId, "json")} className={btnSecondary}>
              <Icon name="download" className="h-4 w-4 text-on-surface-variant" />
              Télécharger JSON
            </a>
          </div>
        ) : (
          <p className="text-body text-on-surface-variant">Aucune analyse disponible.</p>
        )}
      </SectionCard>
    </AppShell>
  );
}
