"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { AppShell } from "@/components/AppShell";
import {
  ErrorBlock,
  LoadingBlock,
  SectionCard,
  SeverityBadge,
  categoryLabel,
} from "@/components/ui";
import {
  AnalysisSummary,
  Anomaly,
  applyCorrections,
  createDecision,
  getAnomalies,
  listAnalyses,
  listDecisions,
} from "@/lib/api";

export default function ValidationPage() {
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [analysisId, setAnalysisId] = useState("");
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [decisions, setDecisions] = useState<Awaited<ReturnType<typeof listDecisions>>>([]);
  const [correctedValue, setCorrectedValue] = useState("");
  const [selected, setSelected] = useState<string>("");
  const [message, setMessage] = useState<string | null>(null);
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

  useEffect(() => {
    if (!analysisId) return;
    Promise.all([getAnomalies(analysisId), listDecisions(analysisId)])
      .then(([a, d]) => {
        setAnomalies(a.filter((x) => x.row_index != null && x.column_name));
        setDecisions(d);
        setSelected("");
        setMessage(null);
      })
      .catch((err: Error) => setError(err.message));
  }, [analysisId]);

  const decidedIds = useMemo(() => new Set(decisions.map((d) => d.anomaly_id)), [decisions]);

  async function onDecide(decision: "approve" | "ignore" | "reject") {
    if (!analysisId || !selected) {
      setError("Sélectionnez une anomalie.");
      return;
    }
    setError(null);
    try {
      await createDecision(analysisId, {
        anomaly_id: selected,
        decision,
        corrected_value: decision === "approve" ? correctedValue || undefined : undefined,
        decided_by: "agent_humain",
      });
      const d = await listDecisions(analysisId);
      setDecisions(d);
      setMessage(`Décision « ${decision} » enregistrée.`);
      setCorrectedValue("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de la décision.");
    }
  }

  async function onApply(event: FormEvent) {
    event.preventDefault();
    if (!analysisId) return;
    setError(null);
    try {
      const result = await applyCorrections(analysisId);
      setMessage(`${result.message} Fichier : ${result.filename}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de l’export corrigé.");
    }
  }

  if (loading) {
    return (
      <AppShell title="Validation des corrections">
        <LoadingBlock />
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Validation des corrections"
      subtitle="Décisions humaines uniquement — aucune correction automatique. L’original reste intact."
    >
      {error ? <ErrorBlock message={error} /> : null}
      {message ? (
        <div className="mb-4 rounded-md border border-teal-200 bg-teal-50 px-4 py-3 text-sm text-teal-900">
          {message}
        </div>
      ) : null}

      <SectionCard title="1. Choisir une analyse">
        <select
          value={analysisId}
          onChange={(e) => setAnalysisId(e.target.value)}
          className="w-full max-w-xl rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
        >
          {analyses.map((a) => (
            <option key={a.id} value={a.id}>
              {a.original_filename} · score {a.quality_score ?? "—"} · {a.anomaly_count} anomalies
            </option>
          ))}
        </select>
        {analysisId ? (
          <p className="mt-2 text-sm">
            <Link className="font-semibold text-[var(--instad-blue)]" href={`/analyses/${analysisId}`}>
              Voir les résultats
            </Link>
            {" · "}
            <Link className="font-semibold text-[var(--instad-blue)]" href="/rapport">
              Rapport
            </Link>
          </p>
        ) : null}
      </SectionCard>

      <div className="mt-5">
        <SectionCard title="2. Anomalies actionnables (ligne + colonne)">
          <div className="max-h-80 space-y-2 overflow-y-auto">
            {anomalies.map((a) => {
              const done = decidedIds.has(a.id);
              return (
                <label
                  key={a.id}
                  className={`flex cursor-pointer gap-3 rounded-md border px-3 py-2 text-sm ${
                    selected === a.id
                      ? "border-[var(--instad-orange)] bg-[var(--instad-orange-soft)]"
                      : "border-[var(--instad-border)] bg-white"
                  } ${done ? "opacity-60" : ""}`}
                >
                  <input
                    type="radio"
                    name="anomaly"
                    checked={selected === a.id}
                    onChange={() => setSelected(a.id)}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="mr-2 inline-flex gap-2">
                      <span className="font-semibold text-[var(--instad-blue)]">
                        {categoryLabel(a.category)}
                      </span>
                      <SeverityBadge severity={a.severity} />
                      {done ? <span className="text-xs text-teal-700">déjà décidée</span> : null}
                    </span>
                    <span className="mt-1 block text-[var(--instad-slate)]">{a.explanation}</span>
                  </span>
                </label>
              );
            })}
            {anomalies.length === 0 ? (
              <p className="text-sm text-[var(--instad-muted)]">
                Aucune anomalie ligne/colonne pour cette analyse.
              </p>
            ) : null}
          </div>

          <div className="mt-4 flex flex-wrap items-end gap-3">
            <div>
              <label className="mb-1 block text-xs text-[var(--instad-muted)]">
                Valeur corrigée (si approve)
              </label>
              <input
                value={correctedValue}
                onChange={(e) => setCorrectedValue(e.target.value)}
                className="rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                placeholder="ex. Djibouti"
              />
            </div>
            <button
              type="button"
              onClick={() => onDecide("approve")}
              className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white"
            >
              Approuver
            </button>
            <button
              type="button"
              onClick={() => onDecide("ignore")}
              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm"
            >
              Ignorer
            </button>
            <button
              type="button"
              onClick={() => onDecide("reject")}
              className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
            >
              Rejeter
            </button>
          </div>
        </SectionCard>
      </div>

      <div className="mt-5">
        <SectionCard title="3. Générer la copie corrigée">
          <p className="mb-3 text-sm text-[var(--instad-slate)]">
            Applique uniquement les décisions <strong>approve</strong> sur une copie dans{" "}
            <code>data/exports/</code>. L’original n’est jamais modifié.
          </p>
          <form onSubmit={onApply}>
            <button
              type="submit"
              className="rounded-md bg-[var(--instad-orange)] px-4 py-2 text-sm font-semibold text-white"
            >
              Appliquer les approvals → export
            </button>
          </form>
          <p className="mt-3 text-xs text-[var(--instad-muted)]">
            Décisions enregistrées : {decisions.length}
          </p>
        </SectionCard>
      </div>
    </AppShell>
  );
}
