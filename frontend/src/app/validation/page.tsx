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
  ChangesSummary,
  analysisLabel,
  applyCorrections,
  createDecision,
  getAnomalies,
  getChanges,
  listAnalyses,
  undoDecision,
} from "@/lib/api";
import { explainAnomaly } from "@/lib/anomalyExplain";
import { JustificationDialog } from "@/components/JustificationDialog";
import { SuggestionBox } from "@/components/SuggestionBox";
import { suggestionOf } from "@/lib/suggestion";
import { correctedValueToSend } from "@/lib/decisionKinds";
import {
  STATUS_FILTERS,
  STATUS_LABEL,
  STATUS_TONE,
  StatusFilter,
  caseHasOpenError,
  decisionJustification,
  formatDecisionDate,
  isOpen,
  matchesStatusFilter,
  openCaseSiblings,
  statusGroupOf,
  statusOf,
} from "@/lib/caseStatus";
import { notifyDecisionsChanged, useDecisionsSync } from "@/lib/decisionSync";

const CATEGORY_OPTIONS = [
  { value: "", label: "Toutes catégories" },
  { value: "missing", label: "Valeurs manquantes" },
  { value: "duplicate", label: "Doublons" },
  { value: "duplicate_id", label: "Identifiants dupliqués" },
  { value: "invalid_domain", label: "Hors domaine (codes)" },
  { value: "incoherence", label: "Incohérence" },
  { value: "outlier_iqr", label: "Atypique IQR" },
  { value: "outlier_iforest", label: "Atypique Isolation Forest" },
  { value: "html_tags", label: "Balises HTML" },
  { value: "invalid_date", label: "Dates invalides" },
];

/** Cartes « colonne entière » d'abord, puis par colonne et par ligne. */
function sortAnomalies(list: Anomaly[]): Anomaly[] {
  return [...list].sort((left, right) => {
    const leftCol = left.row_index == null ? 0 : 1;
    const rightCol = right.row_index == null ? 0 : 1;
    if (leftCol !== rightCol) return leftCol - rightCol;
    const byColumn = (left.column_name ?? "").localeCompare(right.column_name ?? "");
    if (byColumn !== 0) return byColumn;
    return (left.row_index ?? 0) - (right.row_index ?? 0);
  });
}

function ValidationPageInner() {
  const searchParams = useSearchParams();
  const [analyses, setAnalyses] = useState<AnalysisSummary[]>([]);
  const [analysisId, setAnalysisId] = useState("");
  // Statuts, décisions et compteurs viennent du backend (source unique) : aucune décision
  // n'est interprétée ou gardée localement.
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [changes, setChanges] = useState<ChangesSummary | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [justification, setJustification] = useState("");
  const [correctedValue, setCorrectedValue] = useState("");
  const [applyToColumn, setApplyToColumn] = useState(true);
  const [selected, setSelected] = useState<string>("");
  const [rejectOpen, setRejectOpen] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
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

  /** Recharge statuts et compteurs depuis le backend (après décision, retour sur l'onglet…). */
  async function refresh(id = analysisId) {
    if (!id) return;
    const [list, summary] = await Promise.all([getAnomalies(id), getChanges(id).catch(() => null)]);
    setAnomalies(sortAnomalies(list));
    setChanges(summary);
  }

  useEffect(() => {
    if (!analysisId) return;
    Promise.all([getAnomalies(analysisId), getChanges(analysisId).catch(() => null)])
      .then(([list, summary]) => {
        setAnomalies(sortAnomalies(list));
        setChanges(summary);
        const fromUrl = searchParams.get("anomalyId");
        const target = fromUrl ? list.find((x) => x.id === fromUrl) : undefined;
        setSelected(target ? target.id : "");
        setJustification("");
        setCorrectedValue("");
        setMessage(null);
        // Anomalie ouverte depuis la page de résultats : on affiche le filtre de son statut.
        if (target) setStatusFilter(statusGroupOf(statusOf(target)) ?? "all");
      })
      .catch((err: Error) => setError(err.message));
  }, [analysisId, searchParams]);

  // Une décision prise sur la page de résultats (autre onglet) apparaît ici aussitôt.
  useDecisionsSync(analysisId, () => {
    refresh().catch(() => undefined);
  });

  const selectedAnalysis = useMemo(
    () => analyses.find((a) => a.id === analysisId) ?? null,
    [analyses, analysisId],
  );

  const filtered = useMemo(
    () =>
      anomalies.filter(
        (a) => matchesStatusFilter(statusOf(a), statusFilter) && (!categoryFilter || a.category === categoryFilter),
      ),
    [anomalies, statusFilter, categoryFilter],
  );

  const selectedAnomaly = useMemo(
    () => anomalies.find((a) => a.id === selected) ?? null,
    [anomalies, selected],
  );

  function selectAnomaly(id: string) {
    const next = selected === id ? "" : id;
    setSelected(next);
    setJustification("");
    setCorrectedValue("");
    setMessage(null);
    setError(null);
    setPanelError(null);
    const anomaly = anomalies.find((a) => a.id === next);
    // Par défaut : toute la colonne si carte « colonne entière » (même règle que la page de résultats).
    setApplyToColumn(
      Boolean(anomaly && (anomaly.row_index == null || (anomaly.column_name && anomaly.category === "missing"))),
    );
  }

  async function onDecide(decision: "approve" | "ignore" | "reject", rejectText?: string, alsoApply?: string[]) {
    if (!analysisId || !selectedAnomaly) {
      setError("Sélectionnez une anomalie.");
      return;
    }
    // Rejeter : justification obligatoire, saisie dans une fenêtre dédiée.
    if (decision === "reject" && rejectText === undefined) {
      setPanelError(null);
      setRejectOpen(true);
      return;
    }
    // Confirmer telle quelle une valeur qui viole une règle certaine : justification obligatoire.
    if (
      decision === "approve" &&
      !correctedValue.trim() &&
      !justification.trim() &&
      selectedAnomaly.row_index != null &&
      caseHasOpenError(selectedAnomaly)
    ) {
      setPanelError(
        "Justification obligatoire : cette cellule viole une règle certaine. Saisissez une valeur corrigée ou justifiez la valeur.",
      );
      return;
    }
    const comment = decision === "reject" ? rejectText : justification.trim();
    setError(null);
    setPanelError(null);
    setSaving(true);
    try {
      const result = await createDecision(analysisId, {
        anomaly_id: selectedAnomaly.id,
        decision,
        comment: comment || undefined,
        corrected_value:
          decision === "approve" && correctedValue.trim()
            ? correctedValueToSend(selectedAnomaly.category, correctedValue.trim())
            : undefined,
        decided_by: "agent_humain",
        apply_to_column: applyToColumn,
        also_apply: decision === "reject" ? alsoApply : undefined,
      });
      setRejectOpen(false);
      await refresh();
      notifyDecisionsChanged(analysisId);
      const extra =
        (result.cascaded_count ?? 0) > 0 ? ` (+ ${result.cascaded_count} anomalie(s) de la même colonne)` : "";
      const label = STATUS_LABEL[result.status ?? (decision === "reject" ? "rejected" : decision === "ignore" ? "ignored" : "approved")];
      setMessage(`Décision « ${label} » enregistrée${extra}. Elle apparaît aussi sur la page de résultats.`);
      setJustification("");
      setCorrectedValue("");
      setSelected("");
    } catch (err) {
      setPanelError(err instanceof Error ? err.message : "Échec de la décision.");
    } finally {
      setSaving(false);
    }
  }

  async function onUndo(anomaly: Anomaly) {
    if (!analysisId) return;
    setSaving(true);
    setError(null);
    try {
      await undoDecision(analysisId, anomaly.id);
      await refresh();
      notifyDecisionsChanged(analysisId);
      setMessage("Décision annulée : l’anomalie est de nouveau en attente (sur les deux pages).");
      setSelected("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de l’annulation.");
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
              {analysisLabel(a)} · score {a.quality_score ?? "—"} · {a.anomaly_count} anomalies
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
            <Link className={`${linkText} inline-flex items-center gap-1.5`} href={`/analyses/${analysisId}/comparaison`}>
              Voir la comparaison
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
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filtrer par statut">
          {STATUS_FILTERS.map((opt) => {
            // Compteurs par cas, calculés par le backend : identiques à ceux de la page de résultats.
            const count = changes ? (opt.value === "all" ? changes.cases.total : changes.cases[opt.value]) : null;
            const on = statusFilter === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => {
                  setStatusFilter(opt.value);
                  setSelected("");
                }}
                aria-pressed={on}
                className={`${chipBase} ${on ? (opt.value === "pending" ? "bg-cta text-on-cta" : "bg-primary text-on-primary") : chipOff}`}
              >
                {opt.label}
                {count != null ? <span className="tabular-nums">({count.toLocaleString("fr-FR")})</span> : null}
              </button>
            );
          })}
          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setSelected("");
            }}
            className={`${selectClass} sm:ml-auto`}
            aria-label="Filtrer par catégorie"
          >
            {CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
        <p className="text-body-sm text-on-surface-variant">
          Compteurs par cas (une cellule = un cas, même si plusieurs contrôles la signalent). Les décisions sont
          partagées avec la page de résultats.
        </p>

        <div className="flex max-h-[32rem] flex-col gap-3 overflow-y-auto pr-1">
          {filtered.map((a) => {
            const status = statusOf(a);
            const decided = !isOpen(status);
            const isOpenPanel = selected === a.id;
            const brief = explainAnomaly(a);
            const comment = decisionJustification(a.decision_comment);
            const needsJustification = a.row_index != null && !decided && caseHasOpenError(a);
            return (
              <div
                key={a.id}
                className={`rounded-tile border transition-colors ${
                  isOpenPanel ? "border-cta/50 bg-cta-soft" : "border-outline-variant bg-surface-lowest hover:bg-surface-low"
                }`}
              >
                <button
                  type="button"
                  onClick={() => selectAnomaly(a.id)}
                  aria-expanded={isOpenPanel}
                  className="flex w-full gap-3 px-4 py-3 text-left"
                >
                  <span className="mt-1 text-on-surface-variant">
                    <Icon name={isOpenPanel ? "chevronDown" : "chevronRight"} className="h-4 w-4" />
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col gap-1.5">
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge tone="info">{categoryLabel(a.category)}</Badge>
                      <SeverityBadge severity={a.severity} />
                      <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>
                      {a.row_index == null ? (
                        <Badge tone="warning">{a.column_name ? "colonne entière" : "fichier entier"}</Badge>
                      ) : (
                        <span className="font-mono text-mono-sm text-on-surface-variant">
                          {a.column_name ? `${a.column_name} · ` : ""}ligne {(a.row_index ?? 0) + 1}
                        </span>
                      )}
                    </span>
                    <span className="text-body text-on-surface">{a.explanation}</span>
                    {decided && a.decided_at ? (
                      <span className="text-body-sm text-on-surface-variant">
                        {STATUS_LABEL[status]} le {formatDecisionDate(a.decided_at)}
                        {a.decided_by ? ` par ${a.decided_by}` : ""}
                        {a.resolved_via ? ` · via ${a.resolved_via}` : ""}
                        {comment ? ` · ${comment.slice(0, 80)}${comment.length > 80 ? "…" : ""}` : ""}
                      </span>
                    ) : null}
                    {a.stale_decision ? (
                      <span className="text-body-sm italic text-on-warning-container">
                        La valeur a changé depuis la dernière décision : de nouveau à traiter.
                      </span>
                    ) : null}
                  </span>
                </button>

                {isOpenPanel ? (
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

                    {decided ? (
                      <>
                        <dl className="grid grid-cols-1 gap-3 rounded-tile border border-outline-variant bg-surface-lowest p-4 text-body sm:grid-cols-2">
                          <div>
                            <dt className="text-label-sm uppercase text-on-surface-variant">Statut</dt>
                            <dd className="text-on-surface">{STATUS_LABEL[status]}</dd>
                          </div>
                          <div>
                            <dt className="text-label-sm uppercase text-on-surface-variant">Date</dt>
                            <dd className="text-on-surface">{formatDecisionDate(a.decided_at) || "—"}</dd>
                          </div>
                          <div>
                            <dt className="text-label-sm uppercase text-on-surface-variant">Par</dt>
                            <dd className="text-on-surface">{a.decided_by ?? "—"}</dd>
                          </div>
                          {a.decided_value != null ? (
                            <div>
                              <dt className="text-label-sm uppercase text-on-surface-variant">
                                {status === "resolved_by_correction" ? "Valeur corrigée" : "Valeur au moment de la décision"}
                              </dt>
                              <dd className="text-on-surface">{a.decided_value}</dd>
                            </div>
                          ) : null}
                          {comment ? (
                            <div className="sm:col-span-2">
                              <dt className="text-label-sm uppercase text-on-surface-variant">Justification</dt>
                              <dd className="whitespace-pre-line text-on-surface">{comment}</dd>
                            </div>
                          ) : null}
                        </dl>
                        <div>
                          <button type="button" disabled={saving} onClick={() => onUndo(a)} className={btnSecondary}>
                            <Icon name="rotateCcw" className="h-4 w-4" />
                            Annuler la décision
                          </button>
                        </div>
                      </>
                    ) : (
                      <div className="flex flex-col gap-4">
                        {needsJustification ? (
                          <p
                            role="note"
                            className="rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container"
                          >
                            ⚠ Cette cellule viole une règle certaine : pour l’approuver sans la corriger, une
                            justification est obligatoire.
                          </p>
                        ) : null}
                        <div>
                          <label className={fieldLabel}>
                            {needsJustification
                              ? "Justification (obligatoire si vous confirmez la valeur sans la corriger)"
                              : "Commentaire (facultatif — repris si vous rejetez)"}
                          </label>
                          <textarea
                            value={justification}
                            onChange={(e) => {
                              setJustification(e.target.value);
                              if (panelError) setPanelError(null);
                            }}
                            rows={3}
                            aria-invalid={panelError ? true : undefined}
                            placeholder='Ex. : « GPS_LON et GPS_LAT ont été retirés lors de la soumission du protocole d’anonymisation, donc valider. »'
                            className={`${inputClass} ${panelError ? "border-danger ring-1 ring-danger" : ""}`}
                          />
                          {panelError ? (
                            <p role="alert" className="mt-1 text-body-sm text-danger">
                              {panelError}
                            </p>
                          ) : null}
                        </div>
                        {a.row_index == null && a.category === "html_tags" ? (
                          <p className="text-body-sm text-on-surface-variant">
                            <strong>Approuver</strong> retire les balises HTML de toutes les cellules de la colonne
                            {a.column_name ? ` « ${a.column_name} »` : ""} (copie de travail uniquement).
                          </p>
                        ) : null}
                        {suggestionOf(a) ? (
                          <div className="max-w-xl">
                            <SuggestionBox
                              suggestion={suggestionOf(a)!}
                              onUse={a.row_index != null ? (value) => setCorrectedValue(value) : undefined}
                            />
                          </div>
                        ) : null}
                        {(a.row_index == null && a.category === "html_tags") ||
                        (a.row_index == null && a.category !== "missing") ? null : (
                          <div className="max-w-xl">
                            <label className={fieldLabel}>Valeur corrigée (optionnel, si Approuver)</label>
                            <input
                              value={correctedValue}
                              onChange={(e) => setCorrectedValue(e.target.value)}
                              className={inputClass}
                              placeholder="ex. Djibouti"
                            />
                          </div>
                        )}
                        {a.row_index == null ? (
                          <label className="flex items-start gap-2 text-body text-on-surface">
                            <input
                              type="checkbox"
                              className="mt-1 accent-[#0b2e6b]"
                              checked={applyToColumn}
                              onChange={(e) => setApplyToColumn(e.target.checked)}
                            />
                            <span>
                              <strong>Corriger / valider toute la colonne</strong>{" "}
                              {a.column_name ? `« ${a.column_name} »` : ""} en une seule fois.
                            </span>
                          </label>
                        ) : null}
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
                          {saving ? <span className="self-center text-body-sm text-on-surface-variant">Enregistrement…</span> : null}
                        </div>
                      </div>
                    )}
                  </div>
                ) : null}
              </div>
            );
          })}
          {filtered.length === 0 ? (
            <p className="rounded-tile border border-dashed border-outline-variant px-4 py-8 text-center text-body text-on-surface-variant">
              Aucune anomalie pour ces filtres
              {statusFilter === "pending" ? " (tout est traité)." : "."}
            </p>
          ) : null}
        </div>
      </SectionCard>

      <SectionCard title="3. Générer la copie corrigée">
        <p className="text-body text-on-surface-variant">
          Applique les décisions sur une copie dans <code className="font-mono text-mono-sm">data/exports/</code>.
          L’original n’est jamais modifié.
        </p>
        <form onSubmit={onApply} className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-body-sm tabular-nums text-on-surface-variant">
            Cas traités :{" "}
            <strong className="text-on-surface">
              {changes ? `${changes.cases.treated.toLocaleString("fr-FR")} / ${changes.cases.total.toLocaleString("fr-FR")}` : "—"}
            </strong>
          </p>
          {changes && !changes.ready ? (
            <p className="text-body-sm text-on-surface-variant">
              Fichier corrigé disponible quand tout est traité —{" "}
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

      {rejectOpen && selectedAnomaly ? (
        <JustificationDialog
          mode="reject"
          title={`Rejeter l’anomalie — ${categoryLabel(selectedAnomaly.category)}${
            selectedAnomaly.row_index != null ? `, ligne ${selectedAnomaly.row_index + 1}` : ""
          }`}
          description="Rejeter signifie que ce n’est pas une erreur (faux positif). La justification est conservée dans le journal."
          initialText={justification}
          busy={saving}
          error={panelError}
          checklist={openCaseSiblings(selectedAnomaly).map((d) => ({
            id: d.anomaly_id,
            label: categoryLabel(d.category),
            checked: d.severity !== "error",
          }))}
          checklistTitle="Rejeter aussi les autres contrôles de cette cellule :"
          onCancel={() => {
            setRejectOpen(false);
            setPanelError(null);
          }}
          onConfirm={(text, checkedIds) => onDecide("reject", text, checkedIds)}
        />
      ) : null}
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
