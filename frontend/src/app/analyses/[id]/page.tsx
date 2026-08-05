"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ScoreChart } from "@/components/ScoreChart";
import { ScoreBadge, SeverityBadge, StatCard } from "@/components/ui";
import { AnalysisDetail, Anomaly, getAnalysis, getAnomalies } from "@/lib/api";

type Tab = "apercu" | "score" | "anomalies";

export default function AnalysisDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [tab, setTab] = useState<Tab>("score");
  const [category, setCategory] = useState("");
  const [severity, setSeverity] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    getAnalysis(id)
      .then((detail) => {
        setAnalysis(detail);
        setAnomalies(detail.anomalies);
      })
      .catch((err: Error) => setError(err.message));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    getAnomalies(id, {
      category: category || undefined,
      severity: severity || undefined,
    })
      .then(setAnomalies)
      .catch(() => undefined);
  }, [id, category, severity]);

  const summaryAnomalies = useMemo(
    () => anomalies.filter((a) => a.row_index == null || a.extra?.null_count != null || a.extra?.duplicate_row_count != null),
    [anomalies],
  );

  if (error) {
    return (
      <AppShell title="Analyse">
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>
      </AppShell>
    );
  }

  if (!analysis) {
    return (
      <AppShell title="Analyse">
        <p className="text-[var(--instad-muted)]">Chargement…</p>
      </AppShell>
    );
  }

  return (
    <AppShell
      title={analysis.original_filename}
      subtitle={`Analyse ${analysis.id.slice(0, 8)}… · SHA-256 ${analysis.sha256.slice(0, 12)}… · original préservé`}
    >
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Score qualité" value={`${analysis.quality_score?.toFixed(1) ?? "—"} / 100`} />
        <StatCard label="Lignes × colonnes" value={`${analysis.row_count} × ${analysis.column_count}`} />
        <StatCard label="Anomalies" value={analysis.anomaly_count} />
        <StatCard
          label="Répartition"
          value={`${analysis.error_count} / ${analysis.to_verify_count}`}
          hint="Erreurs certaines / À vérifier"
        />
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        {(
          [
            ["score", "Résultats & score"],
            ["apercu", "Aperçu du fichier"],
            ["anomalies", "Liste des anomalies"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-md px-3 py-2 text-sm font-medium ${
              tab === key
                ? "bg-[var(--instad-blue)] text-white"
                : "bg-white text-[var(--instad-blue)] border border-[var(--instad-border)]"
            }`}
          >
            {label}
          </button>
        ))}
        <Link
          href="/historique"
          className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm text-[var(--instad-muted)]"
        >
          Retour historique
        </Link>
      </div>

      {tab === "score" && analysis.score ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-lg border border-[var(--instad-border)] bg-white p-5 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="font-semibold text-[var(--instad-blue-dark)]">Détail du score</h3>
              <ScoreBadge score={analysis.score.total} />
            </div>
            <ScoreChart score={analysis.score} />
            <ul className="mt-4 space-y-2 text-sm text-[var(--instad-slate)]">
              {Object.entries(analysis.score.notes).map(([key, note]) => (
                <li key={key}>
                  <span className="font-medium text-[var(--instad-blue)]">{key}</span> — {note}
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-lg border border-[var(--instad-border)] bg-white p-5 shadow-sm">
            <h3 className="mb-3 font-semibold text-[var(--instad-blue-dark)]">Profil général</h3>
            {analysis.profile ? (
              <div className="space-y-3 text-sm">
                <p>
                  Doublons exacts :{" "}
                  <strong>
                    {analysis.profile.duplicate_row_count} ({analysis.profile.duplicate_row_pct} %)
                  </strong>
                </p>
                <div className="overflow-x-auto">
                  <table className="min-w-full text-left">
                    <thead className="bg-[var(--instad-blue-soft)]">
                      <tr>
                        <th className="px-3 py-2">Colonne</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2">Manquants</th>
                        <th className="px-3 py-2">Uniques</th>
                      </tr>
                    </thead>
                    <tbody>
                      {analysis.profile.columns.map((col) => (
                        <tr key={col.name} className="border-t border-[var(--instad-border)]">
                          <td className="px-3 py-2 font-medium">{col.name}</td>
                          <td className="px-3 py-2">{col.dtype}</td>
                          <td className="px-3 py-2">
                            {col.null_count} ({col.null_pct} %)
                          </td>
                          <td className="px-3 py-2">{col.unique_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : (
              <p className="text-[var(--instad-muted)]">Profil indisponible.</p>
            )}
          </div>
        </div>
      ) : null}

      {tab === "apercu" ? (
        <div className="overflow-x-auto rounded-lg border border-[var(--instad-border)] bg-white shadow-sm">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-[var(--instad-blue-soft)]">
              <tr>
                {analysis.columns.map((col) => (
                  <th key={col} className="whitespace-nowrap px-3 py-2">
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {analysis.preview.map((row, idx) => (
                <tr key={idx} className="border-t border-[var(--instad-border)]">
                  {analysis.columns.map((col) => (
                    <td key={col} className="whitespace-nowrap px-3 py-2">
                      {row[col] == null ? (
                        <span className="italic text-red-600">manquant</span>
                      ) : (
                        String(row[col])
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-[var(--instad-border)] px-3 py-2 text-xs text-[var(--instad-muted)]">
            Aperçu limité aux premières lignes (copie de travail — l&apos;original n&apos;est pas modifié).
          </p>
        </div>
      ) : null}

      {tab === "anomalies" ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm"
            >
              <option value="">Toutes catégories</option>
              <option value="missing">Valeurs manquantes</option>
              <option value="duplicate">Doublons</option>
              <option value="duplicate_id">Identifiants dupliqués</option>
            </select>
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm"
            >
              <option value="">Toutes sévérités</option>
              <option value="error">Erreur certaine</option>
              <option value="to_verify">À vérifier</option>
            </select>
            <p className="self-center text-xs text-[var(--instad-muted)]">
              Synthèses affichées en priorité : {summaryAnomalies.length} / {anomalies.length}
            </p>
          </div>

          <div className="space-y-3">
            {anomalies.map((anomaly) => (
              <div
                key={anomaly.id}
                className="rounded-lg border border-[var(--instad-border)] bg-white p-4 shadow-sm"
              >
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={anomaly.severity} />
                  <span className="rounded-md bg-[var(--instad-blue-soft)] px-2 py-1 text-xs font-medium text-[var(--instad-blue)]">
                    {anomaly.category}
                  </span>
                  {anomaly.column_name ? (
                    <span className="text-xs text-[var(--instad-muted)]">Colonne : {anomaly.column_name}</span>
                  ) : null}
                  {anomaly.row_index != null ? (
                    <span className="text-xs text-[var(--instad-muted)]">
                      Ligne : {anomaly.row_index + 1}
                    </span>
                  ) : null}
                </div>
                <p className="text-sm text-[var(--instad-slate)]">{anomaly.explanation}</p>
                <p className="mt-2 text-xs text-[var(--instad-muted)]">
                  Action proposée : <strong>{anomaly.proposed_action}</strong>
                  {anomaly.method ? ` · méthode ${anomaly.method}` : ""} · validation humaine requise
                  (Phase 2)
                </p>
              </div>
            ))}
            {anomalies.length === 0 ? (
              <p className="text-[var(--instad-muted)]">Aucune anomalie pour ces filtres.</p>
            ) : null}
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
