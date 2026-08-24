"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ScoreChart } from "@/components/ScoreChart";
import {
  ErrorBlock,
  LoadingBlock,
  Phase2Badge,
  ScoreBar,
  SectionCard,
  SeverityBadge,
  categoryLabel,
  formatBytes,
} from "@/components/ui";
import {
  AnalysisDetail,
  Anomaly,
  checkIntegrity,
  getAnalysis,
  getAnomalies,
} from "@/lib/api";

export default function AnalysisDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [integrityOk, setIntegrityOk] = useState<boolean | null>(null);
  const [copied, setCopied] = useState(false);
  const [category, setCategory] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    Promise.all([getAnalysis(id), checkIntegrity(id)])
      .then(([detail, integrity]) => {
        setAnalysis(detail);
        setAnomalies(detail.anomalies);
        setIntegrityOk(integrity.original_preserved);
      })
      .catch((err: Error) => setError(err.message));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    getAnomalies(id, { category: category || undefined })
      .then(setAnomalies)
      .catch(() => undefined);
  }, [id, category]);

  const missingCells = useMemo(() => {
    if (!analysis?.profile) return 0;
    return Object.values(analysis.profile.missing_by_column).reduce((a, b) => a + b, 0);
  }, [analysis]);

  const missingColumns = useMemo(() => {
    if (!analysis?.profile) return 0;
    return Object.values(analysis.profile.missing_by_column).filter((n) => n > 0).length;
  }, [analysis]);

  const fileType = analysis
    ? analysis.source_format === "sav" || analysis.original_filename.toLowerCase().endsWith(".sav")
      ? "SPSS (.sav)"
      : analysis.original_filename.toLowerCase().endsWith(".xlsx")
        ? "Excel (.xlsx)"
        : "CSV (.csv)"
    : "";

  async function copySha() {
    if (!analysis) return;
    try {
      await navigator.clipboard.writeText(analysis.sha256);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  if (error) {
    return (
      <AppShell title="Résultats de l’analyse">
        <ErrorBlock message={error} />
      </AppShell>
    );
  }

  if (!analysis) {
    return (
      <AppShell title="Résultats de l’analyse">
        <LoadingBlock label="Chargement des résultats…" />
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Résultats de l’analyse"
      subtitle={`${analysis.original_filename} · analyse du ${new Date(analysis.created_at).toLocaleString("fr-FR")}`}
    >
      <div className="mb-4 flex flex-wrap gap-2">
        <Link
          href="/nouvelle-analyse"
          className="rounded-md bg-[var(--instad-orange)] px-3 py-2 text-sm font-semibold text-white"
        >
          Nouvelle analyse
        </Link>
        {analysis.has_spss_dictionary ? (
          <Link
            href={`/analyses/${analysis.id}/dictionnaire`}
            className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white"
          >
            Dictionnaire des variables
          </Link>
        ) : null}
        <Link
          href="/historique"
          className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm text-[var(--instad-blue)]"
        >
          Historique
        </Link>
      </div>

      <div className="space-y-5">
        {/* A. Identité */}
        <SectionCard title="A. Identité du fichier">
          <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <dt className="text-[var(--instad-muted)]">Nom</dt>
              <dd className="font-medium text-[var(--instad-slate)]">{analysis.original_filename}</dd>
            </div>
            <div>
              <dt className="text-[var(--instad-muted)]">Type</dt>
              <dd className="font-medium text-[var(--instad-slate)]">{fileType}</dd>
            </div>
            <div>
              <dt className="text-[var(--instad-muted)]">Taille</dt>
              <dd className="font-medium text-[var(--instad-slate)]">
                {formatBytes(analysis.file_size_bytes)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--instad-muted)]">Date de l’analyse</dt>
              <dd className="font-medium text-[var(--instad-slate)]">
                {new Date(analysis.created_at).toLocaleString("fr-FR")}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--instad-muted)]">Lignes</dt>
              <dd className="font-medium text-[var(--instad-slate)]">{analysis.row_count}</dd>
            </div>
            <div>
              <dt className="text-[var(--instad-muted)]">Colonnes</dt>
              <dd className="font-medium text-[var(--instad-slate)]">{analysis.column_count}</dd>
            </div>
          </dl>
        </SectionCard>

        {/* B. Intégrité */}
        <SectionCard title="B. Intégrité du fichier original">
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`rounded-md px-3 py-1.5 text-sm font-semibold ${
                integrityOk
                  ? "bg-teal-50 text-teal-800"
                  : "bg-red-50 text-red-800"
              }`}
            >
              {integrityOk ? "Original protégé" : "Attention : original à vérifier"}
            </span>
            <p className="text-sm text-[var(--instad-muted)]">
              L’analyse utilise une copie de travail. Le fichier original n’est jamais modifié.
            </p>
          </div>
          <div className="mt-4 rounded-md bg-[var(--instad-blue-soft)]/50 p-3">
            <p className="text-xs uppercase tracking-wide text-[var(--instad-muted)]">
              Empreinte SHA-256
            </p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <code className="break-all text-xs text-[var(--instad-slate)] sm:text-sm">
                {analysis.sha256}
              </code>
              <button
                type="button"
                onClick={copySha}
                className="rounded-md bg-white px-2.5 py-1 text-xs font-semibold text-[var(--instad-blue)] ring-1 ring-[var(--instad-border)]"
              >
                {copied ? "Copié" : "Copier"}
              </button>
            </div>
          </div>
        </SectionCard>

        {/* C. Score */}
        <SectionCard title="C. Score initial de qualité">
          {analysis.score ? (
            <div className="grid gap-6 lg:grid-cols-2">
              <div>
                <ScoreBar score={analysis.score.total} />
                <p className="mt-4 rounded-md border border-[var(--instad-border)] bg-[var(--instad-blue-soft)]/40 px-3 py-3 text-sm text-[var(--instad-slate)]">
                  {analysis.score.notes?.validity_status === "active"
                    ? "Score actif : complétude, unicité et validité des codes SPSS. Cohérence et atypiques restent en Phase 2."
                    : "Score actif : complétude et unicité. La validité s’active automatiquement quand un dictionnaire SPSS codé est présent."}
                </p>
                <ul className="mt-3 space-y-1 text-sm text-[var(--instad-slate)]">
                  <li>
                    Complétude : <strong>{analysis.score.completeness}</strong> /{" "}
                    {analysis.score.weights.completeness}
                  </li>
                  <li>
                    Unicité : <strong>{analysis.score.uniqueness}</strong> /{" "}
                    {analysis.score.weights.uniqueness}
                  </li>
                  <li>
                    Validité : <strong>{analysis.score.validity}</strong> /{" "}
                    {analysis.score.weights.validity}
                    {analysis.score.notes?.validity_status === "active" ? " (active)" : " (réservée)"}
                  </li>
                  <li className="text-[var(--instad-muted)]">
                    Cohérence, atypiques : réservés (Phase 2)
                  </li>
                </ul>
              </div>
              <div>
                <ScoreChart score={analysis.score} />
              </div>
            </div>
          ) : (
            <p className="text-sm text-[var(--instad-muted)]">Score indisponible.</p>
          )}
        </SectionCard>

        {/* D. Résumé anomalies */}
        <SectionCard title="D. Résumé des anomalies">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md bg-[var(--instad-blue-soft)]/50 p-3">
              <p className="text-xs text-[var(--instad-muted)]">Cellules manquantes</p>
              <p className="text-2xl font-semibold text-[var(--instad-blue)]">{missingCells}</p>
              <p className="text-xs text-[var(--instad-muted)]">{missingColumns} colonne(s) concernée(s)</p>
            </div>
            <div className="rounded-md bg-[var(--instad-blue-soft)]/50 p-3">
              <p className="text-xs text-[var(--instad-muted)]">Lignes en doublon</p>
              <p className="text-2xl font-semibold text-[var(--instad-blue)]">
                {analysis.profile?.duplicate_row_count ?? 0}
              </p>
              <p className="text-xs text-[var(--instad-muted)]">
                {analysis.profile?.duplicate_row_pct ?? 0} % du fichier
              </p>
            </div>
            <div className="rounded-md bg-[var(--instad-blue-soft)]/50 p-3">
              <p className="text-xs text-[var(--instad-muted)]">Anomalies listées</p>
              <p className="text-2xl font-semibold text-[var(--instad-blue)]">{analysis.anomaly_count}</p>
            </div>
            <div className="rounded-md bg-[var(--instad-blue-soft)]/50 p-3">
              <p className="text-xs text-[var(--instad-muted)]">Erreurs certaines</p>
              <p className="text-2xl font-semibold text-[var(--instad-blue)]">{analysis.error_count}</p>
            </div>
          </div>
        </SectionCard>

        {/* E. Aperçu */}
        <SectionCard title="E. Aperçu du dataset">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-[var(--instad-blue-soft)]">
                <tr>
                  {analysis.columns.map((col) => (
                    <th key={col} className="whitespace-nowrap px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">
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
                          <span className="rounded bg-red-50 px-1.5 py-0.5 text-xs font-medium italic text-red-700">
                            manquant
                          </span>
                        ) : (
                          String(row[col])
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-[var(--instad-muted)]">
            Aperçu des premières lignes de la copie de travail uniquement.
          </p>
        </SectionCard>

        {/* F. Liste anomalies */}
        <SectionCard
          title="F. Liste des anomalies"
          action={
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm"
            >
              <option value="">Toutes catégories</option>
              <option value="missing">Valeurs manquantes</option>
              <option value="duplicate">Doublons</option>
              <option value="duplicate_id">Identifiants dupliqués</option>
              <option value="invalid_domain">Hors domaine (codes)</option>
              <option value="validity_summary">Synthèse validité</option>
            </select>
          }
        >
          <div className="space-y-3">
            {anomalies.map((anomaly) => (
              <div
                key={anomaly.id}
                className="rounded-lg border border-[var(--instad-border)] bg-[var(--instad-blue-soft)]/20 p-4"
              >
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className="rounded-md bg-[var(--instad-blue-soft)] px-2 py-1 text-xs font-semibold text-[var(--instad-blue)]">
                    {categoryLabel(anomaly.category)}
                  </span>
                  <SeverityBadge severity={anomaly.severity} />
                  <span className="rounded-md bg-white px-2 py-1 text-xs font-medium text-[var(--instad-muted)] ring-1 ring-[var(--instad-border)]">
                    Détectée automatiquement
                  </span>
                </div>
                <p className="text-sm text-[var(--instad-slate)]">{anomaly.explanation}</p>
                <p className="mt-2 text-xs text-[var(--instad-muted)]">
                  {anomaly.column_name ? `Colonne : ${anomaly.column_name}` : "Emplacement : fichier entier"}
                  {anomaly.row_index != null ? ` · Ligne ${anomaly.row_index + 1}` : ""}
                </p>
              </div>
            ))}
            {anomalies.length === 0 ? (
              <p className="text-sm text-[var(--instad-muted)]">Aucune anomalie pour ce filtre.</p>
            ) : null}
          </div>
        </SectionCard>

        {/* Phase 2 */}
        <SectionCard
          title="Prochaine étape : contrôle intelligent"
          action={<Phase2Badge />}
        >
          <p className="mb-3 text-sm text-[var(--instad-slate)]">
            Déjà amorcé : <strong>validité des codes SPSS</strong>. Encore{" "}
            <strong>non opérationnel</strong> :
          </p>
          <ul className="grid gap-2 text-sm text-[var(--instad-slate)] sm:grid-cols-2">
            <li className="rounded-md border border-dashed border-[var(--instad-border)] px-3 py-2">
              Règles d’incohérence entre colonnes
            </li>
            <li className="rounded-md border border-dashed border-[var(--instad-border)] px-3 py-2">
              Valeurs atypiques avec IQR
            </li>
            <li className="rounded-md border border-dashed border-[var(--instad-border)] px-3 py-2">
              Détection multivariée avec Isolation Forest
            </li>
            <li className="rounded-md border border-dashed border-[var(--instad-border)] px-3 py-2">
              Validation humaine des corrections
            </li>
            <li className="rounded-md border border-dashed border-[var(--instad-border)] px-3 py-2">
              Copie corrigée et rapport final
            </li>
          </ul>
        </SectionCard>
      </div>
    </AppShell>
  );
}
