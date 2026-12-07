"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ScoreChart } from "@/components/ScoreChart";
import {
  ErrorBlock,
  LoadingBlock,
  ScoreBar,
  SectionCard,
  SeverityBadge,
  categoryLabel,
  formatBytes,
} from "@/components/ui";
import {
  AnalysisDetail,
  Anomaly,
  Decision,
  checkIntegrity,
  createDecision,
  getAnalysis,
  getAnomalies,
  listDecisions,
} from "@/lib/api";
import { actionLabel, explainAnomaly } from "@/lib/anomalyExplain";

export default function AnalysisDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [integrityOk, setIntegrityOk] = useState<boolean | null>(null);
  const [copied, setCopied] = useState(false);
  const [category, setCategory] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [validateId, setValidateId] = useState<string | null>(null);
  const [justification, setJustification] = useState("");
  const [correctedValue, setCorrectedValue] = useState("");
  const [applyToColumn, setApplyToColumn] = useState(true);
  const [decisionMsg, setDecisionMsg] = useState<string | null>(null);
  const [savingDecision, setSavingDecision] = useState(false);

  useEffect(() => {
    if (!id) return;
    Promise.all([getAnalysis(id), checkIntegrity(id), listDecisions(id)])
      .then(([detail, integrity, d]) => {
        setAnalysis(detail);
        setAnomalies(detail.anomalies);
        setIntegrityOk(integrity.original_preserved);
        setDecisions(d);
      })
      .catch((err: Error) => setError(err.message));
  }, [id]);

  const decidedIds = useMemo(
    () => new Set(decisions.map((d) => d.anomaly_id).filter(Boolean) as string[]),
    [decisions],
  );

  function openValidate(anomalyId: string) {
    const anomaly = anomalies.find((a) => a.id === anomalyId);
    setValidateId((prev) => (prev === anomalyId ? null : anomalyId));
    setJustification("");
    setCorrectedValue("");
    setDecisionMsg(null);
    setError(null);
    setApplyToColumn(
      Boolean(
        anomaly &&
          anomaly.column_name &&
          (anomaly.row_index == null || anomaly.category === "missing"),
      ),
    );
  }

  async function submitDecision(decision: "approve" | "ignore" | "reject") {
    if (!id || !validateId) return;
    if (!justification.trim()) {
      setError(
        "Indiquez une justification (ex. : GPS retirés lors du protocole d’anonymisation).",
      );
      return;
    }
    setSavingDecision(true);
    setError(null);
    try {
      const result = await createDecision(id, {
        anomaly_id: validateId,
        decision,
        comment: justification.trim(),
        corrected_value: decision === "approve" ? correctedValue || undefined : undefined,
        decided_by: "agent_humain",
        apply_to_column: applyToColumn,
      });
      const d = await listDecisions(id);
      setDecisions(d);
      const extra =
        (result.cascaded_count ?? 0) > 0
          ? ` (+ ${result.cascaded_count} sur la même colonne)`
          : "";
      setDecisionMsg(`Décision enregistrée avec justification${extra}.`);
      setValidateId(null);
      setJustification("");
      setCorrectedValue("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de la décision.");
    } finally {
      setSavingDecision(false);
    }
  }

  useEffect(() => {
    if (!id || !category) return;
    getAnomalies(id, { category })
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
                  Phase 2 active : validité (si dictionnaire), cohérence, atypiques (IQR / Isolation
                  Forest). Les atypiques restent en « à vérifier ».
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
                    {analysis.score.weights.validity} (
                    {analysis.score.notes?.validity_status || "—"})
                  </li>
                  <li>
                    Cohérence : <strong>{analysis.score.coherence}</strong> /{" "}
                    {analysis.score.weights.coherence} (
                    {analysis.score.notes?.coherence_status || "—"})
                  </li>
                  <li>
                    Atypiques : <strong>{analysis.score.outliers}</strong> /{" "}
                    {analysis.score.weights.outliers} (
                    {analysis.score.notes?.outliers_status || "—"})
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
              <option value="incoherence">Incohérence</option>
              <option value="outlier_iqr">Atypique IQR</option>
              <option value="outlier_iforest">Atypique Isolation Forest</option>
            </select>
          }
        >
          {decisionMsg ? (
            <div className="mb-3 rounded-md border border-teal-200 bg-teal-50 px-3 py-2 text-sm text-teal-900">
              {decisionMsg}
            </div>
          ) : null}
          <div className="space-y-3">
            {anomalies.map((anomaly) => {
              const brief = explainAnomaly(anomaly);
              const alreadyDecided = decidedIds.has(anomaly.id);
              const panelOpen = validateId === anomaly.id;
              return (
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
                      {actionLabel(anomaly.proposed_action)}
                    </span>
                    {alreadyDecided ? (
                      <span className="rounded-md bg-teal-100 px-2 py-1 text-xs font-medium text-teal-800">
                        déjà validé
                      </span>
                    ) : null}
                    {anomaly.row_index == null && anomaly.column_name ? (
                      <span className="rounded-md bg-[var(--instad-orange-soft)] px-2 py-1 text-xs font-semibold text-[var(--instad-orange)]">
                        colonne entière
                      </span>
                    ) : null}
                  </div>
                  <p className="text-sm font-medium text-[var(--instad-slate)]">{anomaly.explanation}</p>
                  <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
                    <div className="rounded-md bg-white/80 px-3 py-2 ring-1 ring-[var(--instad-border)]">
                      <dt className="text-xs font-semibold uppercase tracking-wide text-[var(--instad-blue)]">
                        Pourquoi c’est un problème
                      </dt>
                      <dd className="mt-1 text-[var(--instad-slate)]">{brief.pourquoi}</dd>
                    </div>
                    <div className="rounded-md bg-white/80 px-3 py-2 ring-1 ring-[var(--instad-border)]">
                      <dt className="text-xs font-semibold uppercase tracking-wide text-[var(--instad-blue)]">
                        Comment c’est détecté
                      </dt>
                      <dd className="mt-1 text-[var(--instad-slate)]">{brief.methode}</dd>
                    </div>
                    <div className="rounded-md bg-white/80 px-3 py-2 ring-1 ring-[var(--instad-border)]">
                      <dt className="text-xs font-semibold uppercase tracking-wide text-[var(--instad-blue)]">
                        Impact pour la décision
                      </dt>
                      <dd className="mt-1 text-[var(--instad-slate)]">{brief.impact}</dd>
                    </div>
                    <div className="rounded-md bg-white/80 px-3 py-2 ring-1 ring-[var(--instad-border)]">
                      <dt className="text-xs font-semibold uppercase tracking-wide text-[var(--instad-orange)]">
                        Action recommandée
                      </dt>
                      <dd className="mt-1 text-[var(--instad-slate)]">{brief.action}</dd>
                    </div>
                  </dl>
                  <p className="mt-2 text-xs text-[var(--instad-muted)]">
                    {anomaly.column_name ? `Colonne : ${anomaly.column_name}` : "Emplacement : fichier entier"}
                    {anomaly.row_index != null ? ` · Ligne ${anomaly.row_index + 1}` : ""}
                    {anomaly.current_value != null && anomaly.current_value !== ""
                      ? ` · Valeur observée : ${anomaly.current_value}`
                      : ""}
                    {anomaly.method ? ` · Méthode : ${anomaly.method}` : ""}
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {!alreadyDecided ? (
                      <button
                        type="button"
                        onClick={() => openValidate(anomaly.id)}
                        className="rounded-md bg-[var(--instad-orange)] px-3 py-1.5 text-sm font-semibold text-white"
                      >
                        {panelOpen ? "Fermer" : "Valider"}
                      </button>
                    ) : null}
                    <Link
                      href={`/validation?analysisId=${id}&anomalyId=${anomaly.id}`}
                      className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-1.5 text-sm font-medium text-[var(--instad-blue)]"
                    >
                      Ouvrir dans Validation
                    </Link>
                  </div>
                  {panelOpen && !alreadyDecided ? (
                    <div className="mt-3 space-y-3 rounded-md bg-white p-3 ring-1 ring-[var(--instad-border)]">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-[var(--instad-muted)]">
                          Justification (obligatoire)
                        </label>
                        <textarea
                          value={justification}
                          onChange={(e) => setJustification(e.target.value)}
                          rows={3}
                          placeholder='Ex. : « GPS_LON et GPS_LAT ont été retirés lors de la soumission du protocole d’anonymisation, donc valider. »'
                          className="w-full rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs text-[var(--instad-muted)]">
                          Valeur corrigée (optionnel, si Approuver)
                        </label>
                        <input
                          value={correctedValue}
                          onChange={(e) => setCorrectedValue(e.target.value)}
                          className="w-full max-w-md rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                          placeholder="ex. Djibouti"
                        />
                      </div>
                      <label className="flex items-start gap-2 text-sm text-[var(--instad-slate)]">
                        <input
                          type="checkbox"
                          className="mt-1"
                          checked={applyToColumn}
                          onChange={(e) => setApplyToColumn(e.target.checked)}
                        />
                        <span>
                          <strong>Corriger / valider toute la colonne</strong>
                          {anomaly.column_name ? ` « ${anomaly.column_name} »` : ""} en une seule
                          fois (idéal si GPS ou autre variable manquante partout).
                        </span>
                      </label>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={savingDecision}
                          onClick={() => submitDecision("approve")}
                          className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
                        >
                          Approuver
                        </button>
                        <button
                          type="button"
                          disabled={savingDecision}
                          onClick={() => submitDecision("reject")}
                          className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 disabled:opacity-60"
                        >
                          Rejeter
                        </button>
                        <button
                          type="button"
                          disabled={savingDecision}
                          onClick={() => submitDecision("ignore")}
                          className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm disabled:opacity-60"
                        >
                          Ignorer
                        </button>
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })}
            {anomalies.length === 0 ? (
              <p className="text-sm text-[var(--instad-muted)]">Aucune anomalie pour ce filtre.</p>
            ) : null}
          </div>
        </SectionCard>

        {/* Phase 2 */}
        <SectionCard title="Contrôle intelligent — Phase 2">
          <p className="mb-3 text-sm text-[var(--instad-slate)]">
            Opérationnel : validité des codes, cohérence, IQR, Isolation Forest, validation humaine,
            copie corrigée, rapport HTML/JSON.
          </p>
          <div className="flex flex-wrap gap-2">
            <Link
              href="/validation"
              className="rounded-md bg-[var(--instad-orange)] px-3 py-2 text-sm font-semibold text-white"
            >
              Valider les corrections
            </Link>
            <Link
              href="/rapport"
              className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white"
            >
              Générer le rapport
            </Link>
          </div>
        </SectionCard>
      </div>
    </AppShell>
  );
}
