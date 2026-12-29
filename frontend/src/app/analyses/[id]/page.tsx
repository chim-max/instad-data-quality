"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { DatasetPreview } from "@/components/DatasetPreview";
import { JustificationDialog } from "@/components/JustificationDialog";
import { SuggestionBox } from "@/components/SuggestionBox";
import { WorkbookOverview } from "@/components/WorkbookOverview";
import { Icon } from "@/components/icons";
import {
  Badge,
  DimensionBar,
  ErrorBlock,
  InfoBlock,
  LoadingBlock,
  ScoreGauge,
  SectionCard,
  SeverityBadge,
  btnCta,
  btnDanger,
  btnPrimary,
  btnSecondary,
  cardClass,
  categoryLabel,
  fieldLabel,
  formatBytes,
  inputClass,
  scoreTone,
  selectClass,
} from "@/components/ui";
import {
  AnalysisDetail,
  Anomaly,
  AnomalyStatus,
  ScoreBreakdown,
  analysisLabel,
  checkIntegrity,
  createDecision,
  getAnalysis,
  getAnomalies,
  getScore,
  ChangesSummary,
  getChanges,
  reportUrl,
  resetCorrections,
  workingCopyDownloadUrl,
  undoDecision,
  describeStructure,
} from "@/lib/api";
import {
  STATUS_FILTERS,
  STATUS_LABEL,
  STATUS_TONE,
  StatusFilter,
  StatusGroup,
  caseHasOpenError,
  isOpen,
  matchesStatusFilter,
  openCaseSiblings,
  statusGroupOf,
} from "@/lib/caseStatus";
import { isJudgmentCategory } from "@/lib/decisionKinds";
import { suggestionOf } from "@/lib/suggestion";
import { notifyDecisionsChanged, useDecisionsSync } from "@/lib/decisionSync";
import {
  actionLabel,
  explainAnomaly,
  isOutlierCategory,
  outlierContext,
  plainExplanation,
  technicalDetails,
} from "@/lib/anomalyExplain";

const SECTIONS = [
  { id: "section-a", letter: "A", label: "Identité du fichier" },
  { id: "section-b", letter: "B", label: "Intégrité" },
  { id: "section-c", letter: "C", label: "Score de qualité" },
  { id: "section-d", letter: "D", label: "Synthèse des contrôles" },
  { id: "section-e", letter: "E", label: "Aperçu du dataset" },
  { id: "section-f", letter: "F", label: "Anomalies" },
  { id: "section-g", letter: "G", label: "Modifications et export" },
];

type SeverityFilter = "all" | "error" | "to_verify";

const severityText = (s: string) => (s === "error" ? "erreur certaine" : "à vérifier");

function statusNote(status?: string): string | undefined {
  if (!status) return undefined;
  return status === "active" ? undefined : status;
}

/** Six dimensions de la qualité : ce que l’analyse a pu mesurer (notes « level_* » du score). */
const DIMENSIONS: { key: string; label: string }[] = [
  { key: "completeness", label: "Complétude" },
  { key: "uniqueness", label: "Unicité" },
  { key: "validity", label: "Validité" },
  { key: "coherence", label: "Cohérence" },
  { key: "plausibility", label: "Plausibilité" },
  { key: "timeliness", label: "Actualité" },
];

const LEVELS: Record<string, { text: string; tone: "success" | "warning" | "neutral" }> = {
  measured: { text: "Mesurée", tone: "success" },
  partial: { text: "En partie", tone: "warning" },
  not_measured: { text: "Non mesurée", tone: "neutral" },
};

function frenchDay(iso: string): string {
  const [y, m, d] = iso.split("-");
  return d && m && y ? `${d}/${m}/${y}` : iso;
}

function DimensionLevels({ notes }: { notes: Record<string, string> }) {
  if (!notes.level_completeness) return null; // analyse antérieure : pas de niveaux enregistrés
  return (
    <div className="flex flex-col gap-2 rounded-tile border border-outline-variant bg-surface-low p-4">
      <p className="text-label-sm uppercase text-on-surface-variant">Ce que l’analyse a pu mesurer</p>
      <ul className="flex flex-col gap-2">
        {DIMENSIONS.map(({ key, label }) => {
          const level = LEVELS[notes[`level_${key}`] ?? "not_measured"] ?? LEVELS.not_measured;
          const why =
            key === "timeliness" && notes.timeliness_latest
              ? `Date la plus récente du fichier : ${frenchDay(notes.timeliness_latest)}${
                  notes.timeliness_column ? ` (« ${notes.timeliness_column} »)` : ""
                } — indication seulement, sans points.`
              : notes[`level_${key}_why`];
          return (
            <li key={key} className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:gap-3">
              <span className="flex w-40 shrink-0 items-center gap-2">
                <span className="text-label text-on-surface">{label}</span>
                <Badge tone={level.tone}>{level.text}</Badge>
              </span>
              {why ? <span className="text-body-sm text-on-surface-variant">{why}</span> : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/**
 * Une instance par analyse : en passant d'un onglet de feuille à l'autre, aucun état (filtres,
 * panneaux, décisions en cours) d'une feuille ne passe dans une autre.
 */
export default function AnalysisDetailPage() {
  const params = useParams<{ id: string }>();
  return <AnalysisDetailView key={params.id} />;
}

function AnalysisDetailView() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [integrityOk, setIntegrityOk] = useState<boolean | null>(null);
  const [copied, setCopied] = useState(false);
  const [category, setCategory] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [validateId, setValidateId] = useState<string | null>(null);
  const [justification, setJustification] = useState("");
  const [correctedValue, setCorrectedValue] = useState("");
  const [applyToColumn, setApplyToColumn] = useState(true);
  // Retour toujours visible (bandeau fixe en bas d'écran) : la carte peut disparaître
  // de la liste une fois traitée.
  const [toast, setToast] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [savingDecision, setSavingDecision] = useState(false);
  /** Fenêtre « Rejeter » de la section F (justification obligatoire). */
  const [rejectOpen, setRejectOpen] = useState(false);
  /** Anomalies approuvées / rejetées masquées par défaut ; les ignorées restent visibles. */
  // Même filtre de statut que la page Validation ; par défaut : en attente / à traiter.
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  /** Incrémenté après chaque décision / correction : la section E relit les lignes corrigées. */
  const [dataVersion, setDataVersion] = useState(0);
  /** Score recalculé sur la copie de travail (après décisions / corrections). */
  const [currentScore, setCurrentScore] = useState<ScoreBreakdown | null>(null);

  // Affichage uniquement : filtres locaux, détails repliés, section active.
  const [severity, setSeverity] = useState<SeverityFilter>("all");
  const [search, setSearch] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [activeSection, setActiveSection] = useState(SECTIONS[0].id);

  // Mise en évidence dans l'aperçu : liste complète (non plafonnée) + ligne à faire clignoter.
  const [allAnomalies, setAllAnomalies] = useState<Anomaly[]>([]);
  const [flashRow, setFlashRow] = useState<number | null>(null);
  const [jumpNote, setJumpNote] = useState<string | null>(null);
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** « Résumé des modifications » (Avant → Après) ; rechargé après chaque décision. */
  const [changes, setChanges] = useState<ChangesSummary | null>(null);
  const [resetting, setResetting] = useState(false);

  // Incrémenté par « Réessayer » : relance tous les chargements de la page.
  const [loadKey, setLoadKey] = useState(0);

  useEffect(() => {
    if (!id) return;
    getAnomalies(id)
      .then((all) => {
        setAllAnomalies(all);
        // Liste F complète (catégories de jugement) : la liste du détail est plafonnée côté serveur.
        setAnomalies(capForList(all));
      })
      .catch(() => undefined);
    getScore(id)
      .then((s) => setCurrentScore(s.current))
      .catch(() => undefined);
    getChanges(id)
      .then(setChanges)
      .catch(() => undefined);
  }, [id, loadKey]);

  /**
   * Recharge statuts, cas et nouvelles détections (compteurs, badges, couleurs, liste F)
   * puis le score courant, après chaque décision.
   */
  async function refreshStatuses() {
    if (!id) return;
    // Tout est chargé en parallèle puis appliqué en une seule fois : un seul rendu de la page
    // (chaque rendu des cartes F coûte cher sur un gros fichier).
    const [all, filtered, score, summary] = await Promise.all([
      getAnomalies(id).catch(() => null),
      category ? getAnomalies(id, { category }).catch(() => null) : Promise.resolve(null),
      getScore(id).catch(() => null),
      getChanges(id).catch(() => null),
    ]);
    if (all) {
      setAllAnomalies(all);
      setAnomalies(filtered ?? capForList(all));
    }
    if (score) setCurrentScore(score.current);
    if (summary) setChanges(summary);
    setDataVersion((v) => v + 1);
  }

  /** Après une décision prise ici : rechargement puis avis à la page Validation (autre onglet). */
  async function refreshAndNotify() {
    await refreshStatuses();
    if (id) notifyDecisionsChanged(id);
  }

  // Une décision prise sur la page Validation (autre onglet) apparaît ici aussitôt.
  useDecisionsSync(id, () => {
    refreshStatuses().catch(() => undefined);
  });

  /** « Annuler toutes les corrections » : la copie de travail redevient le fichier importé. */
  async function resetAll() {
    if (!id) return;
    const ok = window.confirm(
      "Annuler toutes les corrections et décisions ?\n" +
        "La copie de travail redevient identique au fichier importé ; toutes les anomalies repassent « en attente ». " +
        "Le fichier original n’est pas modifié et le journal garde l’historique.",
    );
    if (!ok) return;
    setResetting(true);
    try {
      const result = await resetCorrections(id);
      await refreshAndNotify();
      showToast(result.message);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Échec de l’annulation.", "error");
    } finally {
      setResetting(false);
    }
  }

  useEffect(
    () => () => {
      if (flashTimer.current) clearTimeout(flashTimer.current);
      if (toastTimer.current) clearTimeout(toastTimer.current);
    },
    [],
  );

  function showToast(text: string, tone: "success" | "error" = "success") {
    setToast({ text, tone });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 5000);
  }

  /** Clic sur une carte de la section F : défile jusqu'à la ligne du tableau et la fait clignoter. */
  function jumpToRow(event: React.MouseEvent, anomaly: Anomaly) {
    const target = event.target as HTMLElement;
    if (target.closest("button, a, input, textarea, select, label, summary, details")) return;
    if (anomaly.row_index == null) return;
    const row = document.getElementById(`dataset-row-${anomaly.row_index}`);
    if (!row) {
      setJumpNote(
        `La ligne ${anomaly.row_index + 1} n’est pas affichée dans l’aperçu. Choisissez sa catégorie dans « Mettre en évidence » puis cochez « Afficher uniquement les lignes concernées ».`,
      );
      return;
    }
    setJumpNote(null);
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    setFlashRow(anomaly.row_index);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlashRow(null), 1800);
  }

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    function load(attempt: number) {
      Promise.all([getAnalysis(id), checkIntegrity(id)])
        .then(([detail, integrity]) => {
          if (cancelled) return;
          setError(null);
          setAnalysis(detail);
          // Ne remplace pas la liste complète si elle est déjà arrivée.
          setAnomalies((current) => (current.length > 0 ? current : capForList(detail.anomalies)));
          setIntegrityOk(integrity.original_preserved);
        })
        .catch((err: Error) => {
          if (cancelled) return;
          // Échec passager (service qui redémarre…) : deux nouvelles tentatives avant d'afficher l'erreur.
          if (attempt < 2) {
            setTimeout(() => load(attempt + 1), 1000 * (attempt + 1));
            return;
          }
          setError(err.message);
        });
    }
    load(0);
    return () => {
      cancelled = true;
    };
  }, [id, loadKey]);

  // Statut courant de chaque anomalie (liste complète rechargée après chaque décision).
  const statusById = useMemo(() => {
    const map = new Map<string, AnomalyStatus>();
    for (const a of analysis?.anomalies ?? []) map.set(a.id, a.status ?? "pending");
    for (const a of allAnomalies) map.set(a.id, a.status ?? "pending");
    return map;
  }, [analysis, allAnomalies]);
  const statusOf = (a: Anomaly): AnomalyStatus => statusById.get(a.id) ?? a.status ?? "pending";

  // Compteurs de la section D : cas en attente / traités, calculés par le backend (mêmes
  // chiffres que la page Validation) ; repli sur la liste tant que le résumé n'est pas chargé.
  const counters = useMemo(() => {
    // Cartes de synthèse : une information, pas un cas (mêmes règles que le serveur).
    const list = (allAnomalies.length > 0 ? allAnomalies : (analysis?.anomalies ?? [])).filter(
      (a) => !a.category.endsWith("_summary"),
    );
    const pending = list.filter((a) => isOpen(a.status ?? "pending"));
    const caseKey = (a: Anomaly) => a.case_id ?? `card:${a.id}`;
    const errors = list.filter((a) => a.severity === "error");
    return {
      pending: changes ? changes.cases.pending : pending.length,
      // Erreurs certaines comptées par cas (une cellule signalée deux fois = un cas).
      pendingErrors: new Set(pending.filter((a) => a.severity === "error").map(caseKey)).size,
      errorCases: new Set(errors.map(caseKey)).size,
      decided: changes ? changes.cases.treated : list.length - pending.length,
      total: changes ? changes.cases.total : list.length,
    };
  }, [allAnomalies, analysis, changes]);

  /**
   * Compteurs de la liste F (catégories de jugement), par cas comme côté serveur : un cas dont
   * une anomalie est encore ouverte reste « en attente ». Les cas décidés n'y sont plus comptés.
   */
  const listCounts = useMemo(() => {
    const order: StatusGroup[] = ["pending", "ignored", "rejected", "resolved"];
    const cases = new Map<string, Set<StatusGroup>>();
    for (const a of allAnomalies.length > 0 ? allAnomalies : (analysis?.anomalies ?? [])) {
      if (!isJudgmentCategory(a.category) || a.category.endsWith("_summary")) continue;
      const group = statusGroupOf(statusById.get(a.id) ?? a.status ?? "pending");
      if (!group) continue;
      const key = a.case_id ?? `card:${a.id}`;
      if (!cases.has(key)) cases.set(key, new Set());
      cases.get(key)?.add(group);
    }
    const counts: Record<StatusFilter, number> = { pending: 0, resolved: 0, rejected: 0, ignored: 0, all: cases.size };
    for (const groups of cases.values()) {
      const top = order.find((g) => groups.has(g));
      if (top) counts[top] += 1;
    }
    return counts;
  }, [allAnomalies, analysis, statusById]);

  /** « Décider dans la liste F » (section E) : filtre la liste sur la catégorie et y défile. */
  function openInList(cat: string) {
    setCategory(cat);
    setStatusFilter("pending");
    setSeverity("all");
    setSearch("");
    document.getElementById("section-f")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function openValidate(anomalyId: string) {
    const anomaly = anomalies.find((a) => a.id === anomalyId);
    setValidateId((prev) => (prev === anomalyId ? null : anomalyId));
    setJustification("");
    setCorrectedValue("");
    setPanelError(null);
    setApplyToColumn(
      Boolean(
        anomaly && (anomaly.row_index == null || (anomaly.column_name && anomaly.category === "missing")),
      ),
    );
  }

  async function submitDecision(decision: "approve" | "ignore" | "reject", rejectText?: string, alsoApply?: string[]) {
    if (!id || !validateId) return;
    const current = anomalies.find((a) => a.id === validateId);
    // Confirmer telle quelle une valeur qui viole une règle certaine : justification obligatoire.
    if (
      decision === "approve" &&
      !correctedValue.trim() &&
      !justification.trim() &&
      current?.row_index != null &&
      caseHasOpenError(current)
    ) {
      setPanelError("Justification obligatoire : cette cellule viole une règle certaine. Saisissez une valeur corrigée ou justifiez la valeur.");
      return;
    }
    // Rejeter = faux positif : justification obligatoire, saisie dans une fenêtre dédiée.
    if (decision === "reject" && rejectText === undefined) {
      setPanelError(null);
      setRejectOpen(true);
      return;
    }
    const anomalyId = validateId;
    const comment = decision === "reject" ? rejectText : justification.trim();
    setSavingDecision(true);
    setPanelError(null);
    try {
      const result = await createDecision(id, {
        anomaly_id: anomalyId,
        decision,
        comment: comment || undefined,
        corrected_value: decision === "approve" ? correctedValue || undefined : undefined,
        decided_by: "agent_humain",
        apply_to_column: applyToColumn,
        also_apply: decision === "reject" ? alsoApply : undefined,
      });
      setRejectOpen(false);
      await refreshAndNotify();
      const extra =
        (result.cascaded_count ?? 0) > 0
          ? ` (+ ${result.cascaded_count} sur la même colonne)`
          : "";
      const label =
        decision === "approve" && current?.row_index == null && current?.category === "html_tags"
          ? "Balises HTML retirées de la colonne"
          : decision === "approve"
          ? correctedValue.trim()
            ? "Corrigé"
            : "Valeur confirmée"
          : decision === "reject"
            ? "Rejeté"
            : "Ignoré";
      const target = decision === "reject" ? "Rejetés" : decision === "ignore" ? "Ignorés" : "Résolus";
      const hidden =
        statusFilter === "pending" ? ` Elle quitte la liste « En attente » (filtre « ${target} »).` : "";
      showToast(`Décision « ${label} » enregistrée${extra}.${hidden}`);
      setValidateId(null);
      setJustification("");
      setCorrectedValue("");
    } catch (err) {
      setPanelError(err instanceof Error ? err.message : "Échec de la décision.");
    } finally {
      setSavingDecision(false);
    }
  }

  async function cancelDecision(anomalyId: string) {
    if (!id) return;
    setSavingDecision(true);
    try {
      await undoDecision(id, anomalyId);
      await refreshAndNotify();
      showToast("Décision annulée : l’anomalie est de nouveau en attente.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Échec de l’annulation.", "error");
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

  // Mini-navigation : surligne la section visible.
  useEffect(() => {
    if (!analysis) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActiveSection(entry.target.id);
        }
      },
      { rootMargin: "-25% 0px -60% 0px" },
    );
    for (const s of SECTIONS) {
      const el = document.getElementById(s.id);
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, [analysis]);

  /** Liste complète si elle est chargée, sinon celle du détail. */
  const everyAnomaly = useMemo(
    () => (allAnomalies.length > 0 ? allAnomalies : (analysis?.anomalies ?? [])),
    [allAnomalies, analysis],
  );

  /**
   * Section D « Cellules manquantes ». Sans profil de règles : toutes les cellules vides du fichier.
   * Avec un profil : seulement celles que le contrôle signale (cartes « colonne entière ») ; les
   * vides légitimes du profil (ex. notes, resolved_time hors CLOSED) sont indiqués à part.
   */
  const missing = useMemo(() => {
    const byColumn = analysis?.profile?.missing_by_column ?? {};
    const all = Object.values(byColumn).reduce((a, b) => a + b, 0);
    const allColumns = Object.values(byColumn).filter((n) => n > 0).length;
    if (!analysis?.rules_profile) return { cells: all, columns: allColumns, legit: 0 };
    let cells = 0;
    let columns = 0;
    for (const a of everyAnomaly) {
      if (a.category !== "missing" || a.row_index != null || !a.column_name) continue;
      const n = Number((a.extra as Record<string, unknown> | undefined)?.null_count ?? 0);
      if (n > 0) {
        cells += n;
        columns += 1;
      }
    }
    return { cells, columns, legit: Math.max(0, all - cells) };
  }, [analysis, everyAnomaly]);

  /** Section D « Lignes en doublon » : doublons à supprimer (comme le bouton E) et lignes concernées. */
  const duplicates = useMemo(() => {
    const rows = analysis?.profile?.duplicate_row_count ?? 0;
    const card = everyAnomaly.find((a) => a.category === "duplicate" && a.row_index == null);
    const groups = Number((card?.extra as Record<string, unknown> | undefined)?.group_count ?? NaN);
    return { rows, extra: Number.isFinite(groups) ? Math.max(0, rows - groups) : null };
  }, [analysis, everyAnomaly]);

  /** Contexte des textes d'atypiques (carte « colonne » IQR, cellules hors domaine). */
  const outlierCtx = useMemo(() => outlierContext(everyAnomaly), [everyAnomaly]);

  // Filtre de statut commun avec la page Validation : En attente / Résolus / Rejetés / Ignorés / Tous.
  const visibleAnomalies = useMemo(() => {
    const term = search.trim().toLowerCase();
    return anomalies.filter((a) => {
      if (!isJudgmentCategory(a.category)) return false; // évidentes : décidées dans E
      if (!matchesStatusFilter(statusById.get(a.id) ?? a.status ?? "pending", statusFilter)) return false;
      if (severity !== "all" && a.severity !== severity) return false;
      if (!term) return true;
      const haystack = [
        a.explanation,
        isOutlierCategory(a.category) ? plainExplanation(a, outlierCtx) : "",
        a.column_name ?? "",
        a.method ?? "",
        a.row_index != null ? `ligne ${a.row_index + 1}` : "",
        categoryLabel(a.category),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(term);
    });
  }, [anomalies, severity, search, statusFilter, statusById, outlierCtx]);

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

  function toggleDetails(anomalyId: string) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(anomalyId)) next.delete(anomalyId);
      else next.add(anomalyId);
      return next;
    });
  }

  if (error && !analysis) {
    return (
      <AppShell title="Résultats de l’analyse">
        <ErrorBlock message={error} />
        <div>
          <button
            type="button"
            className={btnPrimary}
            onClick={() => {
              setError(null);
              setLoadKey((k) => k + 1);
            }}
          >
            Réessayer
          </button>
        </div>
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

  // Score courant (copie de travail après décisions) ; repli sur le score initial.
  const initialScore = analysis.score;
  const score = currentScore ?? initialScore;
  const scoreChanged = Boolean(currentScore && initialScore && currentScore.total !== initialScore.total);
  // Lecture du fichier douteuse (colonnes sans nom, en-tête incertain…) : pas de niveau de qualité.
  const structureDoubt = Boolean(analysis?.structure_check?.doubtful);
  const chipBase = "inline-flex h-9 items-center gap-1.5 rounded-full px-3.5 text-label-sm transition-colors";
  const chipOn = "bg-primary text-on-primary";
  const chipOff = "border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container";

  return (
    <AppShell
      title="Résultats de l’analyse"
      subtitle={`${analysisLabel(analysis)} · analyse du ${new Date(analysis.created_at).toLocaleString("fr-FR")}`}
      actions={
        <>
          <Link href={`/analyses/${analysis.id}/comparaison`} className={btnPrimary}>
            <Icon name="arrowLeftRight" />
            Voir la comparaison
          </Link>
          <Link href="/nouvelle-analyse" className={btnCta}>
            <Icon name="plus" />
            Nouvelle analyse
          </Link>
          {analysis.has_spss_dictionary ? (
            <Link href={`/analyses/${analysis.id}/dictionnaire`} className={btnPrimary}>
              <Icon name="book" />
              Dictionnaire des variables
            </Link>
          ) : null}
          <Link href="/historique" className={btnSecondary}>
            <Icon name="history" />
            Historique
          </Link>
        </>
      }
    >
      {/* Classeur multi-feuilles : vue d'ensemble et onglets ; les sections ci-dessous restent celles de la feuille. */}
      {analysis.workbook_id ? <WorkbookOverview workbookId={analysis.workbook_id} analysisId={analysis.id} /> : null}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        {/* Mini-navigation */}
        <aside className={`${cardClass} p-4 lg:sticky lg:top-24 lg:col-span-3`}>
          <p className="mb-2 px-3 text-label-sm uppercase text-on-surface-variant">Sections du rapport</p>
          <nav aria-label="Sections de l’analyse" className="flex flex-col gap-1">
            {SECTIONS.map((s) => {
              const active = activeSection === s.id;
              return (
                <a
                  key={s.id}
                  href={`#${s.id}`}
                  className={`flex items-center justify-between gap-2 rounded-btn px-3 py-2 text-label transition-colors ${
                    active ? "bg-primary-container text-primary" : "text-on-surface-variant hover:bg-surface-container"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <span className="tabular-nums">{s.letter}</span>
                    <span>{s.label}</span>
                  </span>
                  {s.id === "section-f" ? (
                    <span
                      className="rounded-full bg-danger-container px-2 py-0.5 text-label-sm tabular-nums text-on-danger-container"
                      title="Cas à juger en attente dans la liste F (atypiques, incohérences, règles métier, hors domaine…). Les doublons, valeurs manquantes, balises HTML et dates se traitent dans E."
                    >
                      {listCounts.pending.toLocaleString("fr-FR")} cas
                    </span>
                  ) : null}
                </a>
              );
            })}
          </nav>
          <div className="mt-4 flex flex-col gap-2 border-t border-outline-variant pt-4">
            <Link href="/validation" className={`${btnCta} w-full`}>
              Valider les corrections
            </Link>
            <Link href="/rapport" className={`${btnSecondary} w-full`}>
              Générer le rapport
            </Link>
          </div>
        </aside>

        <div className="flex flex-col gap-6 lg:col-span-9">
          {/* A. Identité */}
          <SectionCard id="section-a" title="A. Identité du fichier" action={<span className="text-body-sm text-on-surface-variant">Métadonnées extraites</span>}>
            <dl className="grid grid-cols-1 gap-6 sm:grid-cols-3">
              {[
                ["Nom", analysis.original_filename],
                ...(analysis.workbook_id && analysis.sheet_name ? [["Feuille", analysis.sheet_name]] : []),
                ["Type", fileType],
                ["Taille", formatBytes(analysis.file_size_bytes)],
                ["Date de l’analyse", new Date(analysis.created_at).toLocaleString("fr-FR")],
                ["Lignes", String(analysis.row_count)],
                ["Colonnes", String(analysis.column_count)],
                [
                  "Colonne identifiant",
                  analysis.id_column
                    ? `${analysis.id_column} (détectée ${
                        analysis.id_column_reason === "unicité"
                          ? "par unicité des valeurs"
                          : analysis.id_column_reason === "choisie"
                            ? "— choisie"
                            : "par son nom"
                      })`
                    : "Aucune détectée",
                ],
                [
                  // Lecture seule : le profil est détecté d'après les colonnes, sans choix à l'import.
                  "Profil appliqué",
                  analysis.rules_profile
                    ? `${analysis.rules_profile.label} (${analysis.rules_profile.matched_columns.length} colonne${
                        analysis.rules_profile.matched_columns.length > 1 ? "s" : ""
                      } reconnue${analysis.rules_profile.matched_columns.length > 1 ? "s" : ""}${
                        analysis.rules_profile.profile_columns ? ` sur ${analysis.rules_profile.profile_columns}` : ""
                      })`
                    : "Aucun profil reconnu : seuls les contrôles généraux ont été appliqués",
                ],
              ].map(([label, value]) => (
                <div key={label} className="flex flex-col gap-1">
                  <dt className="text-label-sm uppercase text-on-surface-variant">{label}</dt>
                  <dd className="break-words text-body font-medium tabular-nums text-on-surface">{value}</dd>
                </div>
              ))}
            </dl>
            {analysis.rules_profile &&
            (analysis.rules_profile.min_columns ?? 0) > 0 &&
            analysis.rules_profile.matched_columns.length < (analysis.rules_profile.min_columns ?? 0) ? (
              <div
                role="note"
                className="rounded-tile border border-warning/40 bg-warning-container px-4 py-3 text-body-sm text-on-warning-container"
              >
                <strong>Profil « {analysis.rules_profile.label} » peu adapté à cette feuille.</strong>{" "}
                {analysis.rules_profile.matched_columns.length === 0
                  ? "Profil choisi, mais aucune de ses colonnes n’est dans cette feuille : aucune règle appliquée."
                  : `Seulement ${analysis.rules_profile.matched_columns.length} de ses colonnes trouvée(s) sur ${
                      analysis.rules_profile.profile_columns
                    } (il en faut ${analysis.rules_profile.min_columns} pour une activation automatique) : ${
                      analysis.rules_profile.rules_applied
                    } règle(s) appliquée(s).`}
              </div>
            ) : null}
            {analysis.structure ? (
              <p className="text-body-sm text-on-surface-variant">
                <span className="text-label-sm uppercase">Lecture du fichier : </span>
                {describeStructure(analysis.structure)}. Le fichier original n’est pas modifié.
              </p>
            ) : null}
          </SectionCard>

          {/* B. Intégrité */}
          <SectionCard
            id="section-b"
            title="B. Intégrité du fichier original"
            action={
              integrityOk ? (
                <Badge tone="success" icon="shield">
                  Original protégé
                </Badge>
              ) : (
                <Badge tone="error" icon="alert">
                  Attention : original à vérifier
                </Badge>
              )
            }
          >
            <p className="text-body text-on-surface-variant">
              L’analyse utilise une copie de travail. Le fichier original n’est jamais modifié.
            </p>
            <div className="flex flex-col justify-between gap-4 rounded-tile border border-outline-variant bg-surface-low p-4 sm:flex-row sm:items-center">
              <div className="flex min-w-0 flex-col gap-1">
                <span className="text-label-sm uppercase text-on-surface-variant">Empreinte SHA-256</span>
                <code className="break-all font-mono text-mono-sm text-on-surface">{analysis.sha256}</code>
              </div>
              <button type="button" onClick={copySha} className={`${btnSecondary} shrink-0`}>
                <Icon name={copied ? "check" : "copy"} className="h-4 w-4 text-on-surface-variant" />
                {copied ? "Copié" : "Copier"}
              </button>
            </div>
          </SectionCard>

          {/* C. Score */}
          <SectionCard
            id="section-c"
            title={scoreChanged ? "C. Score de qualité (après décisions)" : "C. Score de qualité"}
            action={
              score ? (
                structureDoubt ? (
                  <Badge tone="warning" icon="alert">
                    Structure du fichier à vérifier
                  </Badge>
                ) : (
                  score.total >= 80 && score.notes?.verdict === "coherence_not_evaluated" ? (
                    <Badge tone="neutral" icon="alert">
                      Contrôles de cohérence non évalués
                    </Badge>
                  ) : (
                    <Badge tone={scoreTone(score.total)}>
                      {score.total >= 80 ? "Niveau satisfaisant" : score.total >= 60 ? "Niveau à surveiller" : "Niveau insuffisant"}
                    </Badge>
                  )
                )
              ) : null
            }
          >
            {score && structureDoubt ? (
              <div
                role="note"
                className="flex flex-col gap-2 rounded-tile border border-warning/40 bg-warning-container px-4 py-3 text-body-sm text-on-warning-container"
              >
                <p>
                  <strong>Structure du fichier à vérifier.</strong> Le score ci-dessous est calculé sur ce qui a été
                  lu, mais il ne dit rien de la qualité tant que la lecture du fichier n’est pas confirmée :
                </p>
                <ul className="list-disc pl-5">
                  {analysis.structure_check?.reasons.map((r) => <li key={r}>{r}</li>)}
                </ul>
                <p>
                  Relancez une <Link href="/nouvelle-analyse" className="underline">nouvelle analyse</Link> en
                  choisissant la feuille et la ligne d’en-tête.
                </p>
              </div>
            ) : null}
            {score ? (
              <>
                <div className="grid grid-cols-1 items-center gap-6 md:grid-cols-12">
                  <div className="flex flex-col items-center justify-center gap-2 md:col-span-5">
                    <ScoreGauge score={score.total} neutral={structureDoubt} />
                    {scoreChanged && initialScore ? (
                      <p className="text-body-sm tabular-nums text-on-surface-variant">
                        Score initial : {Math.round(initialScore.total * 10) / 10} / 100
                      </p>
                    ) : null}
                  </div>
                  <div className="flex flex-col gap-4 md:col-span-7">
                    <DimensionBar label="Complétude" value={score.completeness} max={score.weights.completeness} />
                    <DimensionBar
                      label="Unicité (sans doublons)"
                      value={score.uniqueness}
                      max={score.weights.uniqueness}
                      hint={score.notes?.uniqueness_detail}
                    />
                    <DimensionBar
                      label="Validité des formats"
                      value={score.validity}
                      max={score.weights.validity}
                      note={statusNote(score.notes?.validity_status)}
                    />
                    <DimensionBar
                      label="Cohérence"
                      value={score.coherence}
                      max={score.weights.coherence}
                      note={statusNote(score.notes?.coherence_status)}
                      hint={score.notes?.coherence_detail}
                    />
                    <DimensionBar
                      label="Plausibilité (valeurs atypiques)"
                      value={score.outliers}
                      max={score.weights.outliers}
                      note={statusNote(score.notes?.outliers_status)}
                      hint={score.notes?.outliers_detail}
                    />
                  </div>
                </div>
                {score.notes?.verdict === "coherence_not_evaluated" ? (
                  <InfoBlock>
                    Aucun contrôle de cohérence n’a pu tourner sur cette feuille : les 20 points de la Cohérence ne
                    disent rien de sa qualité.
                  </InfoBlock>
                ) : score.notes?.level_coherence === "partial" ? (
                  <InfoBlock>
                    Seuls les contrôles Excel (formules, totaux, ordre des dates) ont été appliqués ; aucune règle
                    métier.
                  </InfoBlock>
                ) : null}
                {score.notes?.profile_status ? <InfoBlock>{score.notes.profile_status}.</InfoBlock> : null}
                <DimensionLevels notes={score.notes ?? {}} />
                {analysis.structure?.uncached_formulas ? (
                  <div
                    role="note"
                    className="rounded-tile border border-warning/40 bg-warning-container px-4 py-3 text-body-sm text-on-warning-container"
                  >
                    <strong>
                      {analysis.structure.uncached_formulas.toLocaleString("fr-FR")} formule(s) sans résultat enregistré.
                    </strong>{" "}
                    Le fichier n’a pas été recalculé dans Excel avant l’enregistrement : ces cellules ne sont pas
                    comptées comme valeurs manquantes ni dans les atypiques.
                  </div>
                ) : null}
                {analysis.structure?.formula_audit_skipped ? (
                  <InfoBlock>Contrôle des formules : {analysis.structure.formula_audit_skipped}.</InfoBlock>
                ) : null}
                {score.notes?.coherence_detail ? (
                  <p className="text-body-sm text-on-surface-variant">Cohérence : {score.notes.coherence_detail}</p>
                ) : null}
                <InfoBlock>
                  Phase 2 active : validité (si dictionnaire), cohérence, plausibilité (valeurs atypiques IQR /
                  Isolation Forest). Les valeurs atypiques restent en « à vérifier ».
                </InfoBlock>
              </>
            ) : (
              <p className="text-body text-on-surface-variant">Score indisponible.</p>
            )}
          </SectionCard>

          {/* D. Résumé anomalies */}
          <SectionCard id="section-d" title="D. Synthèse des contrôles">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="flex items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
                <div>
                  <p className="text-body text-on-surface">Cellules manquantes</p>
                  <p className="text-body-sm text-on-surface-variant">
                    {missing.columns} colonne(s) concernée(s)
                    {missing.legit > 0 ? (
                      <span
                        className="tabular-nums"
                        title={`Cellules vides normales pour le profil « ${analysis.rules_profile?.label ?? ""} » (colonnes facultatives, ou requises seulement sous condition) : non signalées, non comptées dans la complétude.`}
                      >
                        {" "}
                        · + {missing.legit.toLocaleString("fr-FR")} vides légitimes (profil)
                      </span>
                    ) : null}
                  </p>
                </div>
                <span className={`text-label tabular-nums ${missing.cells > 0 ? "text-danger" : "text-success"}`}>
                  {missing.cells.toLocaleString("fr-FR")} cellule{missing.cells > 1 ? "s" : ""}
                </span>
              </div>
              <div className="flex items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
                <div>
                  <p className="text-body text-on-surface">Lignes en doublon</p>
                  <p
                    className="text-body-sm tabular-nums text-on-surface-variant"
                    title={score?.notes?.uniqueness_detail}
                  >
                    Taux de doublons :{" "}
                    {(score?.notes?.duplicate_rate ?? String(analysis.profile?.duplicate_row_pct ?? 0)).replace(".", ",")} %
                    du fichier
                    {score?.notes?.uniqueness_detail ? " (avec les lignes répétées des contrôles Excel)" : ""}
                  </p>
                </div>
                <span className={`text-label tabular-nums ${duplicates.rows > 0 ? "text-danger" : "text-success"}`}>
                  {duplicates.extra != null
                    ? `${duplicates.extra.toLocaleString("fr-FR")} doublon(s) (${duplicates.rows.toLocaleString("fr-FR")} lignes concernées)`
                    : `${duplicates.rows.toLocaleString("fr-FR")} ligne(s) concernée(s)`}
                </span>
              </div>
              <div className="flex items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
                <div>
                  <p className="text-body text-on-surface">Cas à traiter (toutes catégories, E et F)</p>
                  <p
                    className="text-body-sm tabular-nums text-on-surface-variant"
                    title="Un cas = une cellule détaillée, une ligne, ou une carte « colonne entière ». La liste F n’en montre que les cas à juger."
                  >
                    {counters.decided.toLocaleString("fr-FR")} cas traité(s) sur {counters.total.toLocaleString("fr-FR")}
                  </p>
                </div>
                <span className="text-label tabular-nums text-primary">
                  {counters.pending.toLocaleString("fr-FR")} cas en attente
                </span>
              </div>
              <div className="flex items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
                <div>
                  <p className="text-body text-on-surface">Erreurs certaines</p>
                  <p className="text-body-sm tabular-nums text-on-surface-variant">
                    sur {counters.errorCases.toLocaleString("fr-FR")} cas au total
                  </p>
                </div>
                <span className={`text-label tabular-nums ${counters.pendingErrors > 0 ? "text-danger" : "text-success"}`}>
                  {counters.pendingErrors.toLocaleString("fr-FR")} cas en attente
                </span>
              </div>
            </div>
          </SectionCard>

          {/* E. Aperçu (avec mise en évidence des anomalies) */}
          <DatasetPreview
            analysisId={analysis.id}
            columns={analysis.columns}
            preview={analysis.preview}
            anomalies={allAnomalies.length > 0 ? allAnomalies : analysis.anomalies}
            flashRow={flashRow}
            dataVersion={dataVersion}
            onChanged={refreshAndNotify}
            onOpenInList={openInList}
            remaining={changes ? changes.remaining_total : null}
            excelDates={analysis.source_format === "xlsx"}
          />

          {/* F. Liste anomalies */}
          <section id="section-f" className="flex scroll-mt-24 flex-col gap-6">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <div className="flex flex-col gap-1">
                <h2 className="text-headline text-primary">F. Liste des anomalies</h2>
                <p className="text-body tabular-nums text-on-surface-variant">
                  {visibleAnomalies.length.toLocaleString("fr-FR")} carte(s) affichée(s) ·{" "}
                  {listCounts.pending.toLocaleString("fr-FR")} cas à juger en attente
                </p>
                <p className="text-body-sm text-on-surface-variant">
                  Atypiques, incohérences et autres cas à juger. Doublons, valeurs manquantes, balises HTML et
                  dates invalides se traitent en masse dans l’aperçu E.
                </p>
              </div>
              <div className="w-full sm:w-64">
                <label htmlFor="category-filter" className="sr-only">
                  Filtrer par catégorie
                </label>
                <select
                  id="category-filter"
                  value={category}
                  onChange={(e) => {
                    setCategory(e.target.value);
                    // « Toutes catégories » : retour à la liste complète (plafonnée).
                    if (!e.target.value) setAnomalies(capForList(allAnomalies.length > 0 ? allAnomalies : analysis.anomalies));
                  }}
                  className={`${selectClass} w-full`}
                >
                  <option value="">Toutes catégories à juger</option>
                  <option value="outlier_iqr">Atypique IQR</option>
                  <option value="outlier_iforest">Atypique Isolation Forest</option>
                  <option value="incoherence">Incohérence</option>
                  <option value="duplicate_id">Identifiants dupliqués</option>
                  <option value="invalid_domain">Hors domaine (codes)</option>
                  <option value="rule_violation">Règles métier</option>
                  <option value="formula_mismatch">Formule différente</option>
                  <option value="formula_typed">Nombre saisi parmi des formules</option>
                  <option value="total_check">Ligne TOTAL</option>
                  <option value="summary_check">Récapitulatif</option>
                  <option value="excel_error">Erreur Excel</option>
                  <option value="type_mismatch">Texte à la place d’un nombre ou d’une date</option>
                  <option value="format_minority">Format différent</option>
                  <option value="sign_unexpected">Signe inattendu</option>
                  <option value="duplicate_value">Valeur en double</option>
                  <option value="row_repeated">Ligne répétée</option>
                  <option value="spelling_variant">Variante d’écriture</option>
                  <option value="date_order">Ordre des dates</option>
                  <option value="date_far">Date loin des autres</option>
                  <option value="conditional_empty">Vide conditionnel</option>
                  <option value="isolated_row">Ligne isolée</option>
                  <option value="amount_order">Ordre des montants</option>
                  <option value="impossible_date">Date impossible</option>
                </select>
              </div>
            </div>

            <div className="flex flex-col justify-between gap-4 md:flex-row md:items-center">
              <div className="relative max-w-md flex-1">
                <span className="pointer-events-none absolute left-3 top-2.5 text-on-surface-variant">
                  <Icon name="search" />
                </span>
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Rechercher une colonne, une ligne ou une méthode…"
                  aria-label="Rechercher une anomalie"
                  className={`${inputClass} h-10 pl-10`}
                />
              </div>
              <label className="flex items-center gap-2 text-body-sm text-on-surface">
                <span>Statut</span>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
                  className={selectClass}
                  aria-label="Filtrer par statut"
                >
                  {STATUS_FILTERS.map((opt) => {
                    // Compteurs par cas (même règle que la page Validation), limités aux cas à juger.
                    const count = listCounts[opt.value];
                    return (
                      <option key={opt.value} value={opt.value}>
                        {opt.label} ({count.toLocaleString("fr-FR")})
                      </option>
                    );
                  })}
                </select>
              </label>
              <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filtrer par sévérité">
                <button type="button" onClick={() => setSeverity("all")} className={`${chipBase} ${severity === "all" ? chipOn : chipOff}`}>
                  Toutes
                </button>
                <button type="button" onClick={() => setSeverity("error")} className={`${chipBase} ${severity === "error" ? chipOn : chipOff}`}>
                  <span className="h-2 w-2 rounded-full bg-danger" aria-hidden="true" />
                  Erreur certaine
                </button>
                <button
                  type="button"
                  onClick={() => setSeverity("to_verify")}
                  className={`${chipBase} ${severity === "to_verify" ? chipOn : chipOff}`}
                >
                  <span className="h-2 w-2 rounded-full bg-warning" aria-hidden="true" />
                  À vérifier
                </button>
              </div>
            </div>

            {jumpNote ? <InfoBlock>{jumpNote}</InfoBlock> : null}
            {error ? <ErrorBlock message={error} /> : null}

            <div className="flex flex-col gap-6">
              {visibleAnomalies.map((anomaly) => {
                const brief = explainAnomaly(anomaly);
                const status = statusOf(anomaly);
                const alreadyDecided = !isOpen(status);
                const others = [...(anomaly.case_detectors ?? []), ...(anomaly.row_detectors ?? [])];
                const needsJustification = anomaly.row_index != null && !alreadyDecided && caseHasOpenError(anomaly);
                const panelOpen = validateId === anomaly.id;
                const detailsOpen = !collapsed.has(anomaly.id);
                const excelRow = anomaly.extra?.excel_row;
                const excelCol = anomaly.extra?.excel_column;
                // Contrôles Excel : numérotation Excel uniquement (aussi hors du tableau E : ligne TOTAL).
                const excelPlace = typeof excelRow === "number";
                const meta = [
                  anomaly.column_name
                    ? `Colonne : ${anomaly.column_name}`
                    : excelPlace
                      ? "Emplacement : ligne entière"
                      : "Emplacement : fichier entier",
                  excelPlace
                    ? `Ligne Excel ${excelRow}${typeof excelCol === "string" ? `, colonne ${excelCol}` : ""}${anomaly.extra?.outside_table ? " (hors du tableau E)" : ""}`
                    : anomaly.row_index != null
                      ? `Ligne ${anomaly.row_index + 1}`
                      : null,
                  anomaly.current_value != null && anomaly.current_value !== ""
                    ? `Valeur observée : ${anomaly.current_value}`
                    : null,
                  anomaly.method && !excelPlace ? `Méthode : ${anomaly.method}` : null,
                ]
                  .filter(Boolean)
                  .join(" · ");
                return (
                  <article
                    key={anomaly.id}
                    onClick={(e) => jumpToRow(e, anomaly)}
                    title={
                      anomaly.row_index != null
                        ? excelPlace
                          ? `Cliquer pour voir la ligne Excel ${excelRow} dans l’aperçu`
                          : `Cliquer pour voir la ligne ${anomaly.row_index + 1} dans l’aperçu`
                        : undefined
                    }
                    className={`${cardClass} flex flex-col gap-4 ${anomaly.row_index != null ? "cursor-pointer hover:border-primary/40" : ""}`}
                  >
                    <header className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="info">{categoryLabel(anomaly.category)}</Badge>
                        <SeverityBadge severity={anomaly.severity} />
                        <Badge tone="neutral">{actionLabel(anomaly.proposed_action)}</Badge>
                        {status !== "pending" ? <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge> : null}
                        {anomaly.row_index == null && anomaly.column_name ? (
                          <Badge tone="warning">colonne entière</Badge>
                        ) : null}
                      </div>
                      <button
                        type="button"
                        aria-expanded={detailsOpen}
                        onClick={() => toggleDetails(anomaly.id)}
                        className="inline-flex items-center gap-1.5 text-label-sm text-on-surface-variant hover:text-primary"
                      >
                        {detailsOpen ? "Masquer les détails" : "Afficher les détails"}
                        <Icon name={detailsOpen ? "chevronUp" : "chevronDown"} className="h-4 w-4" />
                      </button>
                    </header>

                    <p className="text-body text-pretty text-on-surface">{plainExplanation(anomaly, outlierCtx)}</p>
                    {(() => {
                      const suggestion = suggestionOf(anomaly);
                      if (!suggestion) return null;
                      const pending = statusOf(anomaly) === "pending" || statusOf(anomaly) === "to_reevaluate";
                      return (
                        <SuggestionBox
                          suggestion={suggestion}
                          onUse={
                            anomaly.row_index != null && pending
                              ? (value) => {
                                  if (validateId !== anomaly.id) openValidate(anomaly.id);
                                  setCorrectedValue(value);
                                }
                              : undefined
                          }
                        />
                      );
                    })()}
                    {isOutlierCategory(anomaly.category) ? (
                      <details className="group rounded-tile border border-outline-variant bg-surface-low px-4 py-2 text-body-sm">
                        <summary className="cursor-pointer select-none text-label-sm text-on-surface-variant hover:text-primary">
                          Détails techniques
                        </summary>
                        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
                          {technicalDetails(anomaly).map(([label, value]) => (
                            <div key={label} className="contents">
                              <dt className="text-on-surface-variant">{label}</dt>
                              <dd className="break-words font-mono text-mono-sm text-on-surface">{value}</dd>
                            </div>
                          ))}
                        </dl>
                      </details>
                    ) : null}

                    {others.length > 0 || anomaly.resolved_via || anomaly.stale_decision ? (
                      <div className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface-variant">
                        {others.length > 0 ? (
                          <>
                            <span>Aussi signalé :</span>
                            {others.map((d) => (
                              <span
                                key={d.anomaly_id}
                                title={`${severityText(d.severity)} — ${STATUS_LABEL[d.status]}`}
                                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-label-sm ${
                                  isOpen(d.status)
                                    ? "border-outline-variant bg-surface-low text-on-surface"
                                    : "border-outline-variant/60 bg-surface-lowest text-on-surface-variant line-through"
                                }`}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${d.severity === "error" ? "bg-danger" : "bg-warning"}`}
                                  aria-hidden="true"
                                />
                                {categoryLabel(d.category)}
                              </span>
                            ))}
                          </>
                        ) : null}
                        {anomaly.resolved_via && !isOpen(status) ? (
                          <span className="italic">Résolu via : {anomaly.resolved_via}</span>
                        ) : null}
                        {anomaly.stale_decision ? (
                          <span className="italic text-on-warning-container">
                            La valeur a changé depuis la dernière décision : de nouveau à traiter.
                          </span>
                        ) : null}
                      </div>
                    ) : null}

                    {detailsOpen ? (
                      <dl className="grid grid-cols-1 gap-4 md:grid-cols-2">
                        {[
                          ["Pourquoi c’est un problème", brief.pourquoi],
                          ["Comment c’est détecté", brief.methode],
                          ["Impact pour la décision", brief.impact],
                        ].map(([label, text]) => (
                          <div key={label} className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
                            <dt className="text-label-sm uppercase text-primary">{label}</dt>
                            <dd className="text-body-sm text-on-surface-variant">{text}</dd>
                          </div>
                        ))}
                        <div className="flex flex-col gap-1 rounded-tile border border-cta/40 bg-cta-soft p-4">
                          <dt className="text-label-sm uppercase text-on-cta-soft">Action recommandée</dt>
                          <dd className="text-body-sm text-on-cta-soft">{brief.action}</dd>
                        </div>
                      </dl>
                    ) : null}

                    <footer className="flex flex-col justify-between gap-4 border-t border-outline-variant pt-3 sm:flex-row sm:items-center">
                      <span className="break-all font-mono text-mono-sm text-on-surface-variant">{meta}</span>
                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        {!alreadyDecided ? (
                          <button type="button" onClick={() => openValidate(anomaly.id)} className={btnPrimary}>
                            {panelOpen ? "Fermer" : "Valider"}
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={savingDecision}
                            onClick={() => cancelDecision(anomaly.id)}
                            className={btnSecondary}
                          >
                            <Icon name="rotateCcw" className="h-4 w-4" />
                            Annuler la décision
                          </button>
                        )}
                        <Link href={`/validation?analysisId=${id}&anomalyId=${anomaly.id}`} className={btnSecondary}>
                          Ouvrir dans Validation
                        </Link>
                      </div>
                    </footer>

                    {panelOpen && !alreadyDecided ? (
                      <div className="flex flex-col gap-4 rounded-tile border border-outline-variant bg-surface-low p-4">
                        {needsJustification ? (
                          <p role="note" className="flex items-start gap-2 rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container">
                            <span aria-hidden="true">⚠</span>
                            <span>
                              Attention : cette cellule viole une règle certaine. Pour l’approuver sans la corriger,
                              une justification est obligatoire.
                            </span>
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
                            aria-invalid={panelError ? true : undefined}
                            rows={3}
                            placeholder='Ex. : « GPS_LON et GPS_LAT ont été retirés lors de la soumission du protocole d’anonymisation, donc valider. »'
                            className={`${inputClass} ${panelError ? "border-danger ring-1 ring-danger" : ""}`}
                          />
                          {panelError ? (
                            <p role="alert" className="mt-1 text-body-sm text-danger">
                              {panelError}
                            </p>
                          ) : null}
                        </div>
                        {anomaly.row_index == null && anomaly.category === "html_tags" ? (
                          <InfoBlock>
                            <strong>Approuver</strong> retire les balises HTML de toutes les cellules de la colonne
                            {anomaly.column_name ? ` « ${anomaly.column_name} »` : ""} (copie de travail uniquement).
                          </InfoBlock>
                        ) : anomaly.row_index == null && anomaly.category !== "missing" ? null : (
                          <div className="max-w-md">
                            <label className={fieldLabel}>Valeur corrigée (optionnel, si Approuver)</label>
                            <input
                              value={correctedValue}
                              onChange={(e) => setCorrectedValue(e.target.value)}
                              className={inputClass}
                              placeholder="ex. Djibouti"
                            />
                          </div>
                        )}
                        <label className="flex items-start gap-2 text-body text-on-surface">
                          <input
                            type="checkbox"
                            className="mt-1 accent-[#0b2e6b]"
                            checked={applyToColumn}
                            onChange={(e) => setApplyToColumn(e.target.checked)}
                          />
                          <span>
                            {anomaly.column_name ? (
                              <>
                                <strong>Corriger / valider toute la colonne</strong> « {anomaly.column_name} » en une
                                seule fois (idéal si GPS ou autre variable manquante partout).
                              </>
                            ) : (
                              <>
                                <strong>Appliquer à toutes les lignes signalées</strong> par ce contrôle en une seule
                                fois.
                              </>
                            )}
                          </span>
                        </label>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={savingDecision}
                            onClick={() => submitDecision("approve")}
                            className={btnPrimary}
                          >
                            Approuver
                          </button>
                          <button
                            type="button"
                            disabled={savingDecision}
                            onClick={() => submitDecision("reject")}
                            className={btnDanger}
                          >
                            Rejeter
                          </button>
                          <button
                            type="button"
                            disabled={savingDecision}
                            onClick={() => submitDecision("ignore")}
                            className={btnSecondary}
                          >
                            Ignorer
                          </button>
                          {savingDecision ? <span className="self-center text-body-sm text-on-surface-variant">Enregistrement…</span> : null}
                        </div>
                      </div>
                    ) : null}
                  </article>
                );
              })}
              {visibleAnomalies.length === 0 ? (
                <div className={`${cardClass} text-center text-body text-on-surface-variant`}>
                  Aucune anomalie pour ce filtre.
                </div>
              ) : null}
            </div>
          </section>

          {/* G. Résumé des modifications et export */}
          <SectionCard
            id="section-g"
            title="G. Résumé des modifications et export"
            action={
              changes ? (
                changes.has_changes ? (
                  <Badge tone="cta">Copie de travail modifiée</Badge>
                ) : (
                  <Badge tone="neutral">Aucune modification</Badge>
                )
              ) : null
            }
          >
            {changes ? (
              <div className="flex flex-col gap-6">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
                    <span className="text-label-sm uppercase text-on-surface-variant">Lignes · Avant → Après</span>
                    <span className="text-title tabular-nums text-on-surface">
                      {changes.rows_before} → {changes.rows_after}
                    </span>
                    <span className="text-body-sm tabular-nums text-on-surface-variant">
                      {changes.rows_removed} ligne(s) supprimée(s)
                    </span>
                  </div>
                  <div className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
                    <span className="text-label-sm uppercase text-on-surface-variant">Cellules corrigées</span>
                    <span className="text-title tabular-nums text-on-surface">{changes.cells_corrected}</span>
                    <span className="text-body-sm text-on-surface-variant">
                      {Object.keys(changes.cells_by_column).length > 0
                        ? Object.entries(changes.cells_by_column)
                            .map(([col, n]) => `${col} : ${n}`)
                            .join(" · ")
                        : "Aucune cellule modifiée"}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
                    <span className="text-label-sm uppercase text-on-surface-variant">Score · Avant → Après</span>
                    <span className="text-title tabular-nums text-on-surface">
                      {initialScore ? Math.round(initialScore.total * 10) / 10 : "—"} →{" "}
                      {score ? Math.round(score.total * 10) / 10 : "—"}
                    </span>
                    <span className="text-body-sm tabular-nums text-on-surface-variant">
                      {changes.columns} colonne(s) · l’original reste intact (SHA-256)
                    </span>
                  </div>
                </div>

                {changes.by_category.length > 0 ? (
                  <div className="overflow-x-auto rounded-tile border border-outline-variant">
                    <table className="w-full border-collapse text-left">
                      <caption className="sr-only">Anomalies traitées par catégorie</caption>
                      <thead className="border-b border-outline-variant bg-surface-low">
                        <tr>
                          {["Catégorie", "Corrigées", "Lignes supprimées", "Confirmées", "Rejetées", "Ignorées", "Restantes"].map(
                            (h) => (
                              <th key={h} scope="col" className="whitespace-nowrap px-4 py-2.5 text-label-sm uppercase text-on-surface-variant">
                                {h}
                              </th>
                            ),
                          )}
                        </tr>
                      </thead>
                      <tbody>
                        {changes.by_category.map((c) => (
                          <tr key={c.category} className="border-t border-outline-variant">
                            <th scope="row" className="whitespace-nowrap px-4 py-2 text-body-sm font-medium text-on-surface">
                              {categoryLabel(c.category)}
                            </th>
                            {[c.corrected, c.rows_deleted, c.confirmed, c.rejected, c.ignored, c.open].map((n, i) => (
                              <td
                                key={i}
                                className={`px-4 py-2 text-body-sm tabular-nums ${
                                  i === 5 && n > 0 ? "font-semibold text-danger" : n > 0 ? "text-on-surface" : "text-on-surface-variant"
                                }`}
                              >
                                {n}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}

                {changes.ready ? (
                  <p role="status" className="flex items-center gap-2 rounded-tile border border-success/30 bg-success-container px-4 py-3 text-body-sm text-on-success-container">
                    <Icon name="checkCircle" className="h-4 w-4" />
                    Toutes les anomalies ont été traitées : le fichier corrigé est prêt.
                  </p>
                ) : null}

                <div className="flex flex-col gap-3 border-t border-outline-variant pt-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex flex-wrap items-center gap-2">
                    {changes.ready ? (
                      <a href={workingCopyDownloadUrl(id)} className={btnPrimary}>
                        <Icon name="fileDown" className="h-4 w-4" />
                        Télécharger le fichier corrigé
                      </a>
                    ) : null}
                    <a href={reportUrl(id, "html")} target="_blank" rel="noreferrer" className={btnSecondary}>
                      <Icon name="fileText" className="h-4 w-4" />
                      Rapport (HTML)
                    </a>
                    <a href={reportUrl(id, "json")} className={btnSecondary}>
                      <Icon name="download" className="h-4 w-4" />
                      Rapport (JSON)
                    </a>
                  </div>
                  <button
                    type="button"
                    className={btnDanger}
                    disabled={!changes.has_changes || resetting}
                    onClick={resetAll}
                  >
                    <Icon name="rotateCcw" className="h-4 w-4" />
                    {resetting ? "Annulation…" : "Annuler toutes les corrections"}
                  </button>
                </div>
              </div>
            ) : (
              <LoadingBlock label="Calcul du résumé des modifications…" />
            )}
          </SectionCard>

          {/* Étape suivante : Résultats → Comparaison → Validation */}
          <section className={`${cardClass} flex flex-col justify-between gap-4 sm:flex-row sm:items-center`}>
            <div className="flex flex-col gap-1">
              <p className="text-label text-on-surface">Étape suivante : comparaison avant / après</p>
              <p className="text-body-sm text-on-surface-variant">
                Score, anomalies par type et cellules modifiées depuis la première analyse ; téléchargements.
              </p>
            </div>
            <Link href={`/analyses/${analysis.id}/comparaison`} className={`${btnCta} shrink-0`}>
              Voir la comparaison
              <Icon name="arrowRight" className="h-4 w-4" />
            </Link>
          </section>
        </div>
      </div>

      {rejectOpen && validateId ? (
        <JustificationDialog
          mode="reject"
          title={`Rejeter l’anomalie — ${rejectTitle(anomalies.find((a) => a.id === validateId))}`}
          description="Rejeter signifie que ce n’est pas une erreur (faux positif). La justification est conservée dans le journal."
          initialText={justification}
          busy={savingDecision}
          error={panelError}
          onCancel={() => {
            setRejectOpen(false);
            setPanelError(null);
          }}
          checklist={openCaseSiblings(anomalies.find((a) => a.id === validateId) ?? ({} as Anomaly)).map((d) => ({
            id: d.anomaly_id,
            label: `${categoryLabel(d.category)} (${severityText(d.severity)})`,
            // Coché par défaut pour « à vérifier », décoché pour une erreur certaine.
            checked: d.severity !== "error",
          }))}
          checklistTitle="Cette cellule est aussi signalée par les détecteurs ci-dessous. Appliquer aussi à celles-ci ?"
          onConfirm={(text, ids) => submitDecision("reject", text, ids)}
        />
      ) : null}

      {toast ? (
        <div
          role={toast.tone === "error" ? "alert" : "status"}
          className={`fixed bottom-6 right-6 z-40 flex max-w-md items-start gap-2 rounded-tile border px-4 py-3 text-body-sm shadow-lg ${
            toast.tone === "error"
              ? "border-danger/30 bg-danger-container text-on-danger-container"
              : "border-success/30 bg-success-container text-on-success-container"
          }`}
        >
          <Icon name={toast.tone === "error" ? "alert" : "checkCircle"} className="mt-0.5 h-4 w-4" />
          <span>{toast.text}</span>
        </div>
      ) : null}
    </AppShell>
  );
}

/**
 * Même plafond que le serveur pour la liste F sans filtre : synthèses + 200 anomalies de ligne.
 * Au-delà, le rendu de centaines de cartes bloque la page plusieurs secondes (gros fichiers) ;
 * le menu « catégorie » donne accès à la liste complète d'une catégorie.
 * La liste F ne contient que les catégories de jugement (les évidentes se décident dans E).
 */
function capForList(list: Anomaly[]): Anomaly[] {
  const judged = list.filter((a) => isJudgmentCategory(a.category));
  const summaries = judged.filter((a) => a.row_index == null);
  const rows = judged.filter((a) => a.row_index != null);
  return rows.length > 200 ? [...summaries, ...rows.slice(0, 200)] : judged;
}

/** « ligne N · colonne = valeur » pour le titre de la fenêtre de rejet. */
function rejectTitle(anomaly?: Anomaly): string {
  if (!anomaly) return "";
  const parts: string[] = [];
  if (anomaly.row_index != null) parts.push(`ligne ${anomaly.row_index + 1}`);
  if (anomaly.column_name) {
    const value = anomaly.current_value == null || anomaly.current_value === "" ? "manquant" : anomaly.current_value;
    parts.push(anomaly.row_index != null ? `${anomaly.column_name} = ${value}` : `colonne ${anomaly.column_name}`);
  }
  return parts.join(" · ") || categoryLabel(anomaly.category);
}
