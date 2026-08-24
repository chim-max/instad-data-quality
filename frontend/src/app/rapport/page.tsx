"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ErrorBlock, LoadingBlock, SectionCard } from "@/components/ui";
import { AnalysisSummary, listAnalyses, reportUrl } from "@/lib/api";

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
        <select
          value={analysisId}
          onChange={(e) => setAnalysisId(e.target.value)}
          className="mb-4 w-full max-w-xl rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
        >
          {analyses.map((a) => (
            <option key={a.id} value={a.id}>
              {a.original_filename} · {a.quality_score ?? "—"} / 100
            </option>
          ))}
        </select>
        {analysisId ? (
          <div className="flex flex-wrap gap-2">
            <a
              href={reportUrl(analysisId, "html")}
              target="_blank"
              rel="noreferrer"
              className="rounded-md bg-[var(--instad-blue)] px-4 py-2 text-sm font-semibold text-white"
            >
              Ouvrir rapport HTML
            </a>
            <a
              href={reportUrl(analysisId, "json")}
              className="rounded-md border border-[var(--instad-border)] bg-white px-4 py-2 text-sm text-[var(--instad-blue)]"
            >
              Télécharger JSON
            </a>
          </div>
        ) : (
          <p className="text-sm text-[var(--instad-muted)]">Aucune analyse disponible.</p>
        )}
      </SectionCard>
    </AppShell>
  );
}
