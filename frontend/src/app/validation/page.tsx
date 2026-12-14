"use client";

import Link from "next/link";
import { FormEvent, Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import {
  Badge,
  ErrorBlock,
  LoadingBlock,
  SectionCard,
  SeverityBadge,
  SuccessBlock,
  btnCta,
  btnDanger,
  btnPrimary,
  btnSecondary,
  categoryLabel,
  fieldLabel,
  inputClass,
  linkText,
  selectClass,
} from "@/components/ui";
import {
  AnalysisSummary,
  Anomaly,
  Decision,
  ChangesSummary,
  applyCorrections,
  createDecision,
  getAnomalies,
  getChanges,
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
  /** Problèmes restants : l'export corrigé n'est proposé que lorsqu'il n'en reste aucun. */
  const [changes, setChanges] = useState<ChangesSummary | null>(null);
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
    getChanges(analysisId)
      .then(setChanges)
      .catch(() => setChanges(null));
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
      if (!d.anomaly_id || d.active === false) continue; // décision annulée : ignorée
      // La dernière décision l'emporte ; « pending » = décision annulée → de nouveau à traiter.
      if (d.decision === "pending") map.delete(d.anomaly_id);
      else map.set(d.anomaly_id, d);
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
      getChanges(analysisId)
        .then(setChanges)
        .catch(() => undefined);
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

  const chipBase = "inline-flex h-9 items-center gap-1.5 rounded-full px-3.5 text-label-sm transition-colors";
  const chipOff = "border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container";

  return (
    <AppShell
      title="Validation des corrections"
      subtitle="Décisions humaines uniquement — aucune correction automatique. L’original reste intact."
    >
      {error ? <ErrorBlock message={error} /> : null}
      {message ? <SuccessBlock message={message} /> : null}

      <SectionCard title="1. Choisir une analyse">
        <select
          value={analysisId}
          onChange={(e) => setAnalysisId(e.target.value)}
          className={`${selectClass} w-full max-w-xl`}
        >
          {analyses.map((a) => (
            <option key={a.id} value={a.id}>
              {a.original_filename} · score {a.quality_score ?? "—"} · {a.anomaly_count} anomalies
            </option>
          ))}
        </select>
        {selectedAnalysis ? (
          <div className="flex min-w-0 flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
            <span className="text-label-sm uppercase text-on-surface-variant">
              Empreinte SHA-256 (fichier original)
            </span>
            <code className="break-all font-mono text-mono-sm text-on-surface">{selectedAnalysis.sha256}</code>
          </div>
        ) : null}
        {analysisId ? (
          <div className="flex flex-wrap gap-4">
            <Link className={`${linkText} inline-flex items-center gap-1.5`} href={`/analyses/${analysisId}`}>
              Voir les résultats
              <Icon name="arrowRight" className="h-4 w-4" />
            </Link>
            <Link className={`${linkText} inline-flex items-center gap-1.5`} href="/rapport">
              Rapport
              <Icon name="arrowRight" className="h-4 w-4" />
            </Link>
          </div>
        ) : null}
      </SectionCard>

      <SectionCard title="2. Anomalies à traiter">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setStatusFilter("pending");
              setSelected("");
            }}
            className={`${chipBase} ${statusFilter === "pending" ? "bg-cta text-on-cta" : chipOff}`}
          >
            Pas encore validé ({pendingCount})
          </button>
          <button
            type="button"
            onClick={() => {
              setStatusFilter("decided");
              setSelected("");
            }}
            className={`${chipBase} ${statusFilter === "decided" ? "bg-primary text-on-primary" : chipOff}`}
          >
            Déjà validé ({decidedCount})
          </button>
          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setSelected("");
            }}
            className={`${selectClass} sm:ml-auto`}
          >
            {CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex max-h-[32rem] flex-col gap-3 overflow-y-auto pr-1">
          {filtered.map((a) => {
            const decision = decisionByAnomaly.get(a.id);
            const isOpen = selected === a.id;
            const brief = explainAnomaly(a);
            return (
              <div
                key={a.id}
                className={`rounded-tile border transition-colors ${
                  isOpen ? "border-cta/50 bg-cta-soft" : "border-outline-variant bg-surface-lowest hover:bg-surface-low"
                }`}
              >
                <button
                  type="button"
                  onClick={() => selectAnomaly(a.id)}
                  aria-expanded={isOpen}
                  className="flex w-full gap-3 px-4 py-3 text-left"
                >
                  <span className="mt-1 text-on-surface-variant">
                    <Icon name={isOpen ? "chevronDown" : "chevronRight"} className="h-4 w-4" />
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col gap-1.5">
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge tone="info">{categoryLabel(a.category)}</Badge>
                      <SeverityBadge severity={a.severity} />
                      {decision ? (
                        <Badge tone="success">{decisionLabel(decision.decision)}</Badge>
                      ) : (
                        <Badge tone="neutral">à décider</Badge>
                      )}
                      {a.row_index == null ? (
                        <Badge tone="warning">colonne entière</Badge>
                      ) : (
                        <span className="font-mono text-mono-sm text-on-surface-variant">
                          ligne {(a.row_index ?? 0) + 1}
                        </span>
                      )}
                    </span>
                    <span className="text-body text-on-surface">{a.explanation}</span>
                    {decision ? (
                      <span className="text-body-sm text-on-surface-variant">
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
                  <div className="flex flex-col gap-4 border-t border-outline-variant px-4 py-4">
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-lowest p-3">
                        <span className="text-label-sm uppercase text-primary">Pourquoi c’est un problème</span>
                        <span className="text-body-sm text-on-surface-variant">{brief.pourquoi}</span>
                      </div>
                      <div className="flex flex-col gap-1 rounded-tile border border-cta/40 bg-surface-lowest p-3">
                        <span className="text-label-sm uppercase text-on-cta-soft">Action recommandée</span>
                        <span className="text-body-sm text-on-surface-variant">{brief.action}</span>
                      </div>
                    </div>

                    {statusFilter === "decided" && decision ? (
                      <dl className="grid grid-cols-1 gap-3 rounded-tile border border-outline-variant bg-surface-lowest p-4 text-body sm:grid-cols-2">
                        <div>
                          <dt className="text-label-sm uppercase text-on-surface-variant">Décision</dt>
                          <dd className="text-on-surface">{decisionLabel(decision.decision)}</dd>
                        </div>
                        <div>
                          <dt className="text-label-sm uppercase text-on-surface-variant">Date</dt>
                          <dd className="text-on-surface">{formatDate(decision.created_at)}</dd>
                        </div>
                        <div>
                          <dt className="text-label-sm uppercase text-on-surface-variant">Par</dt>
                          <dd className="text-on-surface">{decision.decided_by}</dd>
                        </div>
                        {correctedFromComment(decision.comment) ? (
                          <div>
                            <dt className="text-label-sm uppercase text-on-surface-variant">Valeur corrigée</dt>
                            <dd className="text-on-surface">{correctedFromComment(decision.comment)}</dd>
                          </div>
                        ) : null}
                        {humanComment(decision.comment) ? (
                          <div className="sm:col-span-2">
                            <dt className="text-label-sm uppercase text-on-surface-variant">Justification</dt>
                            <dd className="text-on-surface">{humanComment(decision.comment)}</dd>
                          </div>
                        ) : null}
                        <div className="sm:col-span-2">
                          <dt className="text-label-sm uppercase text-on-surface-variant">
                            Empreinte SHA-256 (original)
                          </dt>
                          <dd className="break-all font-mono text-mono-sm text-on-surface">
                            {selectedAnalysis?.sha256 ?? "—"}
                          </dd>
                        </div>
                      </dl>
                    ) : null}

                    {statusFilter === "pending" && !decision ? (
                      <div className="flex flex-col gap-4">
                        <div>
                          <label className={fieldLabel}>Justification de la validation (obligatoire)</label>
                          <textarea
                            value={justification}
                            onChange={(e) => setJustification(e.target.value)}
                            rows={3}
                            placeholder='Ex. : « GPS_LON et GPS_LAT ont été retirés lors de la soumission du protocole d’anonymisation, donc valider / ignorer. »'
                            className={inputClass}
                          />
                        </div>
                        <div className="max-w-xl">
                          <label className={fieldLabel}>Valeur corrigée (optionnel, si Approuver)</label>
                          <input
                            value={correctedValue}
                            onChange={(e) => setCorrectedValue(e.target.value)}
                            className={inputClass}
                            placeholder="ex. Djibouti — ou laisser vide puis Ignorer (GPS anonymisé)"
                          />
                          <p className="mt-1 text-body-sm text-on-surface-variant">
                            Appliquée à toutes les cellules manquantes de la colonne si l’option ci-dessous est
                            cochée.
                          </p>
                        </div>
                        <label className="flex items-start gap-2 text-body text-on-surface">
                          <input
                            type="checkbox"
                            className="mt-1 accent-[#0b2e6b]"
                            checked={applyToColumn}
                            onChange={(e) => setApplyToColumn(e.target.checked)}
                          />
                          <span>
                            <strong>Corriger / valider toute la colonne</strong>{" "}
                            {selectedAnomaly?.column_name ? `« ${selectedAnomaly.column_name} »` : ""} en une
                            seule fois (ex. GPS_LAT / GPS_LON manquants partout après anonymisation).
                          </span>
                        </label>
                        <div className="flex flex-wrap gap-2">
                          <button type="button" disabled={saving} onClick={() => onDecide("approve")} className={btnPrimary}>
                            Approuver
                          </button>
                          <button type="button" disabled={saving} onClick={() => onDecide("reject")} className={btnDanger}>
                            Rejeter
                          </button>
                          <button type="button" disabled={saving} onClick={() => onDecide("ignore")} className={btnSecondary}>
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
            <p className="rounded-tile border border-dashed border-outline-variant px-4 py-8 text-center text-body text-on-surface-variant">
              Aucune anomalie pour ces filtres
              {statusFilter === "pending" ? " (tout est déjà validé)." : "."}
            </p>
          ) : null}
        </div>

        {selectedAnomaly && statusFilter === "pending" && !selectedDecision ? (
          <p className="text-body-sm text-on-surface-variant">
            Anomalie sélectionnée : {selectedAnomaly.column_name} · ligne {(selectedAnomaly.row_index ?? 0) + 1}
          </p>
        ) : null}
      </SectionCard>

      <SectionCard title="3. Générer la copie corrigée">
        <p className="text-body text-on-surface-variant">
          Applique uniquement les décisions <strong className="text-on-surface">Approuver</strong> sur une copie
          dans <code className="font-mono text-mono-sm">data/exports/</code>. L’original n’est jamais modifié.
        </p>
        <form onSubmit={onApply} className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-body-sm tabular-nums text-on-surface-variant">
            Décisions enregistrées : <strong className="text-on-surface">{decisions.length}</strong>
          </p>
          {changes && !changes.ready ? (
            <p className="text-body-sm text-on-surface-variant">
              Export disponible quand toutes les anomalies sont traitées —{" "}
              <strong className="tabular-nums text-on-surface">{changes.remaining_total.toLocaleString("fr-FR")}</strong>{" "}
              problème(s) restant(s).
            </p>
          ) : null}
          <button type="submit" className={btnCta} disabled={!changes?.ready}>
            <Icon name="download" className="h-4 w-4" />
            Appliquer les approvals → export
          </button>
        </form>
      </SectionCard>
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
