"use client";

import Link from "next/link";
import { FormEvent, Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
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
  Decision,
  applyCorrections,
  createDecision,
  getAnomalies,
  listAnalyses,
  listDecisions,
} from "@/lib/api";
import { explainAnomaly } from "@/lib/anomalyExplain";

type StatusFilter = "pending" | "decided";

const CATEGORY_OPTIONS = [
  { value: "", label: "Toutes catégories" },
  { value: "missing", label: "Valeurs manquantes" },
  { value: "duplicate", label: "Doublons" },
  { value: "duplicate_id", label: "Identifiants dupliqués" },
  { value: "invalid_domain", label: "Hors domaine (codes)" },
  { value: "incoherence", label: "Incohérence" },
  { value: "outlier_iqr", label: "Atypique IQR" },
  { value: "outlier_iforest", label: "Atypique Isolation Forest" },
];

function decisionLabel(d: string): string {
  if (d === "approve") return "Approuvé";
  if (d === "ignore") return "Ignoré";
  if (d === "reject") return "Rejeté";
  return d;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString("fr-FR", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return iso;
  }
}

/** Affiche le commentaire humain sans la ligne technique corrected_value=… */
function humanComment(comment?: string | null): string {
  if (!comment) return "";
  return comment
    .split("\n")
    .filter((line) => !line.startsWith("corrected_value="))
    .join("\n")
    .trim();
}

function correctedFromComment(comment?: string | null): string | null {
  if (!comment) return null;
  for (const line of comment.split("\n")) {
    if (line.startsWith("corrected_value=")) return line.split("=", 1)[1] ?? null;
  }
  return null;
}

function ValidationPageInner() {
  const searchParams = useSearchParams();
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [analysisId, setAnalysisId] = useState("");
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [justification, setJustification] = useState("");
  const [correctedValue, setCorrectedValue] = useState("");
  const [applyToColumn, setApplyToColumn] = useState(true);
  const [selected, setSelected] = useState<string>("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    listAnalyses()
      .then((rows) => {
        setAnalyses(rows);
        const fromUrl = searchParams.get("analysisId");
        if (fromUrl && rows.some((r) => r.id === fromUrl)) {
          setAnalysisId(fromUrl);
        } else if (rows[0]) {
          setAnalysisId(rows[0].id);
        }
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, [searchParams]);

  useEffect(() => {
    if (!analysisId) return;
    Promise.all([getAnomalies(analysisId), listDecisions(analysisId)])
      .then(([a, d]) => {
        setAnomalies(
          a
            .filter((x) => x.column_name)
            .sort((left, right) => {
              // Résumés colonne (sans ligne) d'abord — correction en une fois
              const leftCol = left.row_index == null ? 0 : 1;
              const rightCol = right.row_index == null ? 0 : 1;
              if (leftCol !== rightCol) return leftCol - rightCol;
              return (left.column_name ?? "").localeCompare(right.column_name ?? "");
            }),
        );
        setDecisions(d);
        const fromUrl = searchParams.get("anomalyId");
        setSelected(fromUrl && a.some((x) => x.id === fromUrl) ? fromUrl : "");
        setJustification("");
        setCorrectedValue("");
        setMessage(null);
        if (fromUrl && d.some((x) => x.anomaly_id === fromUrl)) {
          setStatusFilter("decided");
        } else if (fromUrl) {
          setStatusFilter("pending");
        }
      })
      .catch((err: Error) => setError(err.message));
  }, [analysisId, searchParams]);

  const selectedAnalysis = useMemo(
    () => analyses.find((a) => a.id === analysisId) ?? null,
    [analyses, analysisId],
  );

  const decisionByAnomaly = useMemo(() => {
    const map = new Map<string, Decision>();
    for (const d of decisions) {
      if (!d.anomaly_id) continue;
      map.set(d.anomaly_id, d);
    }
    return map;
  }, [decisions]);

  const filtered = useMemo(() => {
    return anomalies.filter((a) => {
      const decided = decisionByAnomaly.has(a.id);
      if (statusFilter === "pending" && decided) return false;
      if (statusFilter === "decided" && !decided) return false;
      if (categoryFilter && a.category !== categoryFilter) return false;
      return true;
    });
  }, [anomalies, decisionByAnomaly, statusFilter, categoryFilter]);

  const pendingCount = useMemo(
    () => anomalies.filter((a) => !decisionByAnomaly.has(a.id)).length,
    [anomalies, decisionByAnomaly],
  );
  const decidedCount = useMemo(
    () => anomalies.filter((a) => decisionByAnomaly.has(a.id)).length,
    [anomalies, decisionByAnomaly],
  );

  const selectedAnomaly = useMemo(
    () => anomalies.find((a) => a.id === selected) ?? null,
    [anomalies, selected],
  );
  const selectedDecision = selected ? decisionByAnomaly.get(selected) : undefined;

  function selectAnomaly(id: string) {
    const next = selected === id ? "" : id;
    setSelected(next);
    setJustification("");
    setCorrectedValue("");
    setMessage(null);
    setError(null);
    const anomaly = anomalies.find((a) => a.id === next);
    // Par défaut : toute la colonne si résumé colonne, ou manquant sur une colonne
    setApplyToColumn(
      Boolean(
        anomaly &&
          anomaly.column_name &&
          (anomaly.row_index == null || anomaly.category === "missing"),
      ),
    );
  }

  async function onDecide(decision: "approve" | "ignore" | "reject") {
    if (!analysisId || !selected) {
      setError("Sélectionnez une anomalie.");
      return;
    }
    if (!justification.trim()) {
      setError(
        "Indiquez une justification (ex. : GPS_LON / GPS_LAT retirés lors du protocole d’anonymisation).",
      );
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const result = await createDecision(analysisId, {
        anomaly_id: selected,
        decision,
        comment: justification.trim(),
        corrected_value: decision === "approve" ? correctedValue || undefined : undefined,
        decided_by: "agent_humain",
        apply_to_column: applyToColumn,
      });
      const d = await listDecisions(analysisId);
      setDecisions(d);
      const extra =
        (result.cascaded_count ?? 0) > 0
          ? ` (+ ${result.cascaded_count} anomalie(s) de la même colonne)`
          : "";
      setMessage(
        `Décision « ${decisionLabel(decision)} » enregistrée avec justification${extra}.`,
      );
      setJustification("");
      setCorrectedValue("");
      setSelected("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de la décision.");
    } finally {
      setSaving(false);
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
        {selectedAnalysis ? (
          <p className="mt-3 break-all font-mono text-xs text-[var(--instad-muted)]">
            Empreinte SHA-256 (fichier original) : {selectedAnalysis.sha256}
          </p>
        ) : null}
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
        <SectionCard title="2. Anomalies à traiter">
          <div className="mb-4 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                setStatusFilter("pending");
                setSelected("");
              }}
              className={`rounded-md px-3 py-2 text-sm font-semibold ${
                statusFilter === "pending"
                  ? "bg-[var(--instad-orange)] text-white"
                  : "border border-[var(--instad-border)] bg-white text-[var(--instad-slate)]"
              }`}
            >
              Pas encore validé ({pendingCount})
            </button>
            <button
              type="button"
              onClick={() => {
                setStatusFilter("decided");
                setSelected("");
              }}
              className={`rounded-md px-3 py-2 text-sm font-semibold ${
                statusFilter === "decided"
                  ? "bg-[var(--instad-blue)] text-white"
                  : "border border-[var(--instad-border)] bg-white text-[var(--instad-slate)]"
              }`}
            >
              Déjà validé ({decidedCount})
            </button>
            <select
              value={categoryFilter}
              onChange={(e) => {
                setCategoryFilter(e.target.value);
                setSelected("");
              }}
              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm"
            >
              {CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value || "all"} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="max-h-[28rem] space-y-2 overflow-y-auto">
            {filtered.map((a) => {
              const decision = decisionByAnomaly.get(a.id);
              const isOpen = selected === a.id;
              const brief = explainAnomaly(a);
              return (
                <div
                  key={a.id}
                  className={`rounded-md border ${
                    isOpen
                      ? "border-[var(--instad-orange)] bg-[var(--instad-orange-soft)]"
                      : "border-[var(--instad-border)] bg-white"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => selectAnomaly(a.id)}
                    className="flex w-full gap-3 px-3 py-2 text-left text-sm"
                  >
                    <span className="mt-0.5 text-[var(--instad-muted)]">{isOpen ? "▾" : "▸"}</span>
                    <span className="min-w-0 flex-1">
                      <span className="mr-2 inline-flex flex-wrap gap-2">
                        <span className="font-semibold text-[var(--instad-blue)]">
                          {categoryLabel(a.category)}
                        </span>
                        <SeverityBadge severity={a.severity} />
                        {decision ? (
                          <span className="rounded bg-teal-100 px-1.5 py-0.5 text-xs font-medium text-teal-800">
                            {decisionLabel(decision.decision)}
                          </span>
                        ) : (
                          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-xs font-medium text-amber-800">
                            à décider
                          </span>
                        )}
                        {a.row_index == null ? (
                          <span className="rounded bg-[var(--instad-blue-soft)] px-1.5 py-0.5 text-xs font-semibold text-[var(--instad-blue)]">
                            colonne entière
                          </span>
                        ) : (
                          <span className="text-xs text-[var(--instad-muted)]">
                            ligne {(a.row_index ?? 0) + 1}
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block text-[var(--instad-slate)]">{a.explanation}</span>
                      {decision ? (
                        <span className="mt-1 block text-xs text-[var(--instad-muted)]">
                          Validé le {formatDate(decision.created_at)}
                          {humanComment(decision.comment)
                            ? ` · ${humanComment(decision.comment).slice(0, 80)}${
                                humanComment(decision.comment).length > 80 ? "…" : ""
                              }`
                            : ""}
                        </span>
                      ) : null}
                    </span>
                  </button>

                  {isOpen ? (
                    <div className="border-t border-[var(--instad-border)] px-3 py-3">
                      <p className="text-xs text-[var(--instad-muted)]">
                        <strong className="text-[var(--instad-blue)]">Pourquoi :</strong> {brief.pourquoi}
                      </p>
                      <p className="mt-1 text-xs text-[var(--instad-muted)]">
                        <strong className="text-[var(--instad-orange)]">Action :</strong> {brief.action}
                      </p>

                      {statusFilter === "decided" && decision ? (
                        <div className="mt-3 space-y-2 rounded-md bg-white/90 p-3 text-sm ring-1 ring-[var(--instad-border)]">
                          <p>
                            <span className="font-semibold text-[var(--instad-blue)]">Décision :</span>{" "}
                            {decisionLabel(decision.decision)}
                          </p>
                          <p>
                            <span className="font-semibold text-[var(--instad-blue)]">Date :</span>{" "}
                            {formatDate(decision.created_at)}
                          </p>
                          <p>
                            <span className="font-semibold text-[var(--instad-blue)]">Par :</span>{" "}
                            {decision.decided_by}
                          </p>
                          <p className="break-all font-mono text-xs">
                            <span className="font-sans font-semibold text-[var(--instad-blue)]">
                              Empreinte SHA-256 (original) :
                            </span>{" "}
                            {selectedAnalysis?.sha256 ?? "—"}
                          </p>
                          {humanComment(decision.comment) ? (
                            <p>
                              <span className="font-semibold text-[var(--instad-blue)]">
                                Justification :
                              </span>{" "}
                              {humanComment(decision.comment)}
                            </p>
                          ) : null}
                          {correctedFromComment(decision.comment) ? (
                            <p>
                              <span className="font-semibold text-[var(--instad-blue)]">
                                Valeur corrigée :
                              </span>{" "}
                              {correctedFromComment(decision.comment)}
                            </p>
                          ) : null}
                        </div>
                      ) : null}

                      {statusFilter === "pending" && !decision ? (
                        <div className="mt-3 space-y-3">
                          <div>
                            <label className="mb-1 block text-xs font-medium text-[var(--instad-muted)]">
                              Justification de la validation (obligatoire)
                            </label>
                            <textarea
                              value={justification}
                              onChange={(e) => setJustification(e.target.value)}
                              rows={3}
                              placeholder='Ex. : « GPS_LON et GPS_LAT ont été retirés lors de la soumission du protocole d’anonymisation, donc valider / ignorer. »'
                              className="w-full rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-xs text-[var(--instad-muted)]">
                              Valeur corrigée (optionnel, si Approuver — appliquée à toutes les
                              cellules manquantes de la colonne si coché ci-dessous)
                            </label>
                            <input
                              value={correctedValue}
                              onChange={(e) => setCorrectedValue(e.target.value)}
                              className="w-full max-w-md rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                              placeholder="ex. Djibouti — ou laisser vide puis Ignorer (GPS anonymisé)"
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
                              <strong>Corriger / valider toute la colonne</strong>{" "}
                              {selectedAnomaly?.column_name
                                ? `« ${selectedAnomaly.column_name} »`
                                : ""}{" "}
                              en une seule fois (ex. GPS_LAT / GPS_LON manquants partout après
                              anonymisation).
                            </span>
                          </label>
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => onDecide("approve")}
                              className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
                            >
                              Approuver
                            </button>
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => onDecide("reject")}
                              className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 disabled:opacity-60"
                            >
                              Rejeter
                            </button>
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => onDecide("ignore")}
                              className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm disabled:opacity-60"
                            >
                              Ignorer
                            </button>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              );
            })}
            {filtered.length === 0 ? (
              <p className="text-sm text-[var(--instad-muted)]">
                Aucune anomalie pour ces filtres
                {statusFilter === "pending" ? " (tout est déjà validé)." : "."}
              </p>
            ) : null}
          </div>

          {selectedAnomaly && statusFilter === "pending" && !selectedDecision ? (
            <p className="mt-3 text-xs text-[var(--instad-muted)]">
              Anomalie sélectionnée : {selectedAnomaly.column_name} · ligne{" "}
              {(selectedAnomaly.row_index ?? 0) + 1}
            </p>
          ) : null}
        </SectionCard>
      </div>

      <div className="mt-5">
        <SectionCard title="3. Générer la copie corrigée">
          <p className="mb-3 text-sm text-[var(--instad-slate)]">
            Applique uniquement les décisions <strong>Approuver</strong> sur une copie dans{" "}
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

export default function ValidationPage() {
  return (
    <Suspense
      fallback={
        <AppShell title="Validation des corrections">
          <LoadingBlock />
        </AppShell>
      }
    >
      <ValidationPageInner />
    </Suspense>
  );
}
