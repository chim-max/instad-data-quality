"use client";

import { useEffect, useMemo, useState } from "react";
import { Icon } from "@/components/icons";
import { SuggestionBox } from "@/components/SuggestionBox";
import { JustificationDialog } from "@/components/JustificationDialog";
import { Badge, SectionCard, Spinner, categoryLabel, selectClass } from "@/components/ui";
import { explainAnomaly, isOutlierCategory, outlierContext, plainExplanation } from "@/lib/anomalyExplain";
import {
  ROW_GROUP_ORDER,
  RowGroup,
  STATUS_LABEL,
  STATUS_TONE,
  caseHasOpenError,
  isOpen,
  openCaseSiblings,
  rowGroupOf,
  statusOf,
} from "@/lib/caseStatus";
import {
  EMPTY_VALUE_MESSAGE,
  VALUE_CATEGORIES,
  correctedValueError,
  correctedValueToSend,
  isObviousCategory,
} from "@/lib/decisionKinds";
import { formatExcelDate } from "@/lib/format";
import { suggestionOf, type Suggestion } from "@/lib/suggestion";
import {
  Anomaly,
  DatasetRow,
  DuplicateRow,
  DecisionInput,
  DuplicatesOut,
  createDecisions,
  getDuplicates,
  getFirstRows,
  getRows,
  removeDuplicates,
  undoDecision,
  undoDecisionBatch,
  undoRemoveDuplicates,
  workingCopyDownloadUrl,
} from "@/lib/api";

/** Valeur spéciale du menu : toutes les catégories. */
const ALL = "__all__";
const DUPLICATE = "duplicate";
/** Nombre maximal de lignes affichées dans le tableau (performance). */
const MAX_ROWS = 200;
/** Taille de l'aperçu (premières lignes de la copie de travail). */
const PREVIEW_ROWS = 30;

/** Couleurs par groupe de ligne (statut agrégé = le plus strict des anomalies de la ligne). */
const STATUS_STYLE: Record<
  RowGroup,
  { legend: string; row: string; edge: string; cell: string; swatch: string }
> = {
  error: {
    legend: "Erreur certaine en attente",
    row: "bg-[#FDECEC]",
    edge: "border-l-danger",
    cell: "bg-[#F6C6C6] font-semibold text-on-danger-container",
    swatch: "bg-danger",
  },
  verify: {
    legend: "À vérifier",
    row: "bg-[#FEF1EE]",
    edge: "border-l-[#E8846F]",
    cell: "bg-[#F9D6CC] font-semibold text-on-danger-container",
    swatch: "bg-[#E8846F]",
  },
  ignored: {
    legend: "Ignoré",
    row: "bg-[#FEF6E0]",
    edge: "border-l-warning",
    cell: "bg-[#FCE3A7] font-semibold text-on-warning-container",
    swatch: "bg-warning",
  },
  resolved: {
    legend: "Résolu (corrigé / confirmé / supprimé)",
    row: "bg-[#E8F6EC]",
    edge: "border-l-success",
    cell: "bg-[#BFE6CB] font-semibold text-on-success-container",
    swatch: "bg-success",
  },
  false_positive: {
    legend: "Rejeté (faux positif)",
    row: "bg-[#F1F3F6]",
    edge: "border-l-outline",
    cell: "bg-[#E1E5EB] font-semibold text-on-surface-variant",
    swatch: "bg-outline",
  },
};

/** Décisions possibles dans E (rejeter = jugement : se fait dans la liste F). */
type Decision = "approve" | "ignore";
const DECISION_LABEL: Record<Decision, string> = {
  approve: "validée(s)",
  ignore: "ignorée(s)",
};
/** Libellés des actions groupées (catégories évidentes, sans justification). */
const BULK_VERB: Record<Decision, string> = { approve: "Confirmer", ignore: "Ignorer" };
/** Taille maximale d'un envoi groupé côté serveur. */
const BATCH_SIZE = 500;

/** Dernière action groupée : annulable en entier. */
type LastBatch = { actionIds: string[]; label: string };

/** Fenêtre de justification ouverte (une ligne : valider une valeur corrigée ou confirmée). */
type DialogState = {
  mode: "validate" | "confirm";
  indices: number[];
  title: string;
  description?: string;
  warning?: string;
};

/** Nombre de cellules couvertes par une carte « colonne entière ». */
function cardCells(card: Anomaly): number {
  const extra = (card.extra ?? {}) as Record<string, unknown>;
  const n = Number(extra.null_count ?? extra.invalid_count ?? 0);
  return Number.isFinite(n) ? n : 0;
}

/** Boutons-icônes de la colonne « Actions » (32 px). */
const ICON_BTN =
  "inline-flex h-8 w-8 items-center justify-center rounded-btn transition duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50";

/** Petits boutons pour les actions en ligne du tableau. */
const SMALL_BTN =
  "inline-flex h-8 items-center justify-center gap-1 rounded-btn px-2.5 text-label-sm transition duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50";
const smallPrimary = `${SMALL_BTN} bg-primary text-on-primary hover:opacity-90`;
const smallSecondary = `${SMALL_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`;
/** Boutons sous le tableau (taille standard). */
const MEDIUM_BTN = SMALL_BTN.replace("h-8", "h-10").replace("px-2.5", "px-4").replace("text-label-sm", "text-label");
const mediumDanger = `${MEDIUM_BTN} border border-danger/30 bg-danger-container text-on-danger-container hover:opacity-90`;
const mediumSecondary = `${MEDIUM_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`;
const smallInput =
  "h-8 rounded-btn border border-outline-variant bg-surface-lowest px-2 text-body-sm text-on-surface placeholder:text-on-surface-variant focus:outline-none focus:ring-2 focus:ring-primary";

type Mark = {
  /** Groupe le plus strict des anomalies de la ligne (vue courante). */
  group: RowGroup;
  /** Anomalie représentative (la plus stricte) : libellé du badge, « Résolu via ». */
  rep: Anomaly | null;
  duplicate: boolean;
  /** Groupe le plus strict par colonne concernée (cellule foncée). */
  cells: Map<string, RowGroup>;
  explanations: string[];
  /** Anomalies dont c'est la ligne propre (row_index) : actions possibles sur cette ligne. */
  own: Anomaly[];
};

const rank = (g: RowGroup) => ROW_GROUP_ORDER.indexOf(g);
const stronger = (a: RowGroup, b: RowGroup) => (rank(a) <= rank(b) ? a : b);
/** Anomalies propres à la ligne encore ouvertes (en attente / à réévaluer). */
const pendingOf = (mark: Mark) => mark.own.filter((a) => isOpen(statusOf(a)));
/**
 * Une anomalie représentative par cas (cellule) : la décision s'applique au cas entier côté
 * serveur, inutile (et faux) d'envoyer deux décisions pour la même cellule. Erreur certaine d'abord.
 */
function caseReps(list: Anomaly[]): Anomaly[] {
  const byCase = new Map<string, Anomaly>();
  for (const a of list) {
    const key = a.case_id ?? a.id;
    const prev = byCase.get(key);
    if (!prev || (a.severity === "error" && prev.severity !== "error")) byCase.set(key, a);
  }
  return [...byCase.values()];
}
const draftKey = (row: number, col: string) => `${row}|${col}`;

/** Indices de lignes visés par une anomalie (groupe complet pour un doublon). */
function rowsOf(anomaly: Anomaly): number[] {
  const group = anomaly.extra?.group_indices;
  if (anomaly.category === DUPLICATE && Array.isArray(group)) {
    return group.filter((i): i is number => typeof i === "number");
  }
  return anomaly.row_index != null ? [anomaly.row_index] : [];
}

function shortText(text: string, max = 140): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

const fr = (n: number) => n.toLocaleString("fr-FR");
const plural = (n: number, one: string, many: string) => `${fr(n)} ${n > 1 ? many : one}`;

/**
 * Taille réelle d'une catégorie, avec son unité, pour le menu « Mettre en évidence ».
 * Les cas de cellule ne sont qu'un échantillon (8 par colonne au plus) : les cartes
 * « colonne entière » donnent le vrai total, comme « Tout sélectionner ».
 * - Doublons : doublons à supprimer (comme le bouton) et lignes concernées ;
 * - Isolation Forest : lignes ; autres catégories : cellules.
 */
function categorySize(category: string, items: Anomaly[]): { count: number; text: string } {
  const extraOf = (a: Anomaly) => (a.extra ?? {}) as Record<string, unknown>;
  const summary = items.find((a) => a.row_index == null);
  if (category === DUPLICATE) {
    const rows = Number(summary ? extraOf(summary).duplicate_row_count : NaN);
    const groups = Number(summary ? extraOf(summary).group_count : NaN);
    if (Number.isFinite(rows) && Number.isFinite(groups)) {
      return { count: rows - groups, text: `${plural(rows - groups, "doublon", "doublons")} · ${fr(rows)} lignes` };
    }
    const n = items.filter((a) => a.row_index != null).length;
    return { count: n, text: plural(n, "groupe", "groupes") };
  }
  if (category === "outlier_iforest") {
    const fromCard = Number(summary ? extraOf(summary).invalid_count : NaN);
    const n = Number.isFinite(fromCard) ? fromCard : new Set(items.map((a) => a.row_index).filter((i) => i != null)).size;
    return { count: n, text: plural(n, "ligne", "lignes") };
  }
  const cards = items.filter((a) => a.row_index == null && a.column_name);
  const covered = new Set(cards.map((a) => a.column_name as string));
  let n = cards.reduce((sum, card) => sum + cardCells(card), 0);
  n += caseReps(items.filter((a) => a.row_index != null && !covered.has(a.column_name ?? "*"))).length;
  return { count: n, text: plural(n, "cellule", "cellules") };
}

export function DatasetPreview({
  analysisId,
  columns,
  preview,
  anomalies,
  flashRow,
  dataVersion,
  onChanged,
  onOpenInList,
  remaining = null,
  excelDates = false,
}: {
  analysisId: string;
  columns: string[];
  preview: Record<string, unknown>[];
  /** Liste complète des anomalies de l'analyse (non plafonnée), avec leur statut. */
  anomalies: Anomaly[];
  /** Ligne à faire clignoter (clic sur une carte de la section F). */
  flashRow: number | null;
  /** Incrémenté par la page à chaque changement : relit les lignes corrigées. */
  dataVersion: number;
  /** À appeler après une décision ou une correction (recharge statuts et compteurs). */
  onChanged: () => Promise<void> | void;
  /** Catégorie de jugement : ouvre la liste F filtrée sur cette catégorie. */
  onOpenInList?: (category: string) => void;
  /**
   * Problèmes encore présents dans la copie de travail (null = pas encore connu).
   * Le fichier corrigé n'est proposé que lorsqu'il n'en reste plus aucun.
   */
  remaining?: number | null;
  /** Fichier Excel : vraies dates affichées jj/mm/aaaa (les champs de saisie gardent la valeur). */
  excelDates?: boolean;
}) {
  const [selected, setSelected] = useState("");
  const [onlyAffected, setOnlyAffected] = useState(false);
  const [firstRows, setFirstRows] = useState<DatasetRow[] | null>(null);
  const [fetched, setFetched] = useState<DatasetRow[] | null>(null);
  const [dups, setDups] = useState<DuplicatesOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  // Corrections en ligne et sélection multiple
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [busy, setBusy] = useState<boolean | "dedupe">(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  /** « Tout sélectionner » : toute la catégorie (cartes « colonne entière » comprises). */
  const [wholeCategory, setWholeCategory] = useState(false);
  const [lastBatch, setLastBatch] = useState<LastBatch | null>(null);
  /** Erreurs affichées sous les champs « Valeur corrigée » (clé : ligne|colonne). */
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const dupMode = selected === DUPLICATE;
  const highlightOn = selected !== "";
  // Évidente : action groupée ici. Jugement : décision dans la liste F. « Toutes » : lecture seule.
  const obviousMode = highlightOn && selected !== ALL && !dupMode && isObviousCategory(selected);
  const judgmentMode = highlightOn && selected !== ALL && !dupMode && !obviousMode;
  // Valeurs invalides (dates, balises HTML) : ✓ applique la valeur saisie, jamais la valeur telle quelle.
  const valueMode = obviousMode && VALUE_CATEGORIES.has(selected);

  // Aperçu à jour : premières lignes de la copie de travail corrigée.
  useEffect(() => {
    let cancelled = false;
    getFirstRows(analysisId, PREVIEW_ROWS)
      .then((res) => {
        if (!cancelled) setFirstRows(res.rows);
      })
      .catch(() => undefined); // repli : aperçu enregistré lors de l'analyse
    return () => {
      cancelled = true;
    };
  }, [analysisId, dataVersion]);

  const baseRows: DatasetRow[] = useMemo(
    () => firstRows ?? preview.slice(0, PREVIEW_ROWS).map((values, i) => ({ row_index: i, values })),
    [firstRows, preview],
  );

  // Options du menu : catégories présentes ayant au moins une ligne repérable, avec leur taille
  // réelle et son unité (cellules, lignes, doublons) : mêmes chiffres que « Tout sélectionner ».
  const options = useMemo(() => {
    const byCategory = new Map<string, Anomaly[]>();
    for (const a of anomalies) {
      if (!byCategory.has(a.category)) byCategory.set(a.category, []);
      byCategory.get(a.category)?.push(a);
    }
    const sizes = new Map<string, { count: number; text: string }>();
    for (const [category, items] of byCategory) {
      if (!items.some((a) => rowsOf(a).length > 0)) continue;
      sizes.set(category, categorySize(category, items));
    }
    const list = [...sizes.entries()]
      .map(([value, size]) => ({ value, label: `${categoryLabel(value)} (${size.text})` }))
      .sort((x, y) => x.label.localeCompare(y.label, "fr"));
    return { list, sizes, total: list.length };
  }, [anomalies]);

  /** Textes des atypiques en français courant (infobulles des lignes). */
  const outlierCtx = useMemo(() => outlierContext(anomalies), [anomalies]);

  // Carte « ligne → marquage », construite une seule fois par sélection / statuts.
  const marks = useMemo(() => {
    const map = new Map<number, Mark>();
    if (!selected) return map;
    for (const a of anomalies) {
      if (selected !== ALL && a.category !== selected) continue;
      const group = rowGroupOf(a);
      for (const idx of rowsOf(a)) {
        let mark = map.get(idx);
        if (!mark) {
          mark = { group, rep: a, duplicate: false, cells: new Map(), explanations: [], own: [] };
          map.set(idx, mark);
        }
        if (rank(group) < rank(mark.group)) {
          mark.group = group;
          mark.rep = a;
        }
        if (a.category === DUPLICATE) mark.duplicate = true;
        if (a.column_name) {
          const prev = mark.cells.get(a.column_name);
          mark.cells.set(a.column_name, prev ? stronger(prev, group) : group);
        }
        if (a.row_index === idx) mark.own.push(a);
        // Atypiques : texte court complet (jamais tronqué) ; autres : texte du détecteur abrégé.
        const text = isOutlierCategory(a.category) ? plainExplanation(a, outlierCtx) : shortText(a.explanation);
        if (mark.explanations.length < 3 && !mark.explanations.includes(text)) {
          mark.explanations.push(text);
        }
      }
    }
    return map;
  }, [anomalies, selected, outlierCtx]);

  const affected = useMemo(() => [...marks.keys()].sort((a, b) => a - b), [marks]);
  const affectedKey = affected.slice(0, MAX_ROWS).join(",");
  const visibleInPreview = useMemo(() => {
    const shown = new Set(baseRows.map((r) => r.row_index));
    return affected.filter((i) => shown.has(i)).length;
  }, [affected, baseRows]);
  const statusCounts = useMemo(() => {
    const counts: Record<RowGroup, number> = { error: 0, verify: 0, ignored: 0, resolved: 0, false_positive: 0 };
    for (const mark of marks.values()) counts[mark.group] += 1;
    return counts;
  }, [marks]);

  // « Uniquement les lignes concernées » : on demande au backend les lignes hors aperçu.
  useEffect(() => {
    if (!onlyAffected || !affectedKey || dupMode) {
      setFetched(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setFetchError(null);
    getRows(analysisId, affectedKey.split(",").map(Number), MAX_ROWS)
      .then((res) => {
        if (!cancelled) setFetched(res.rows);
      })
      .catch((err: Error) => {
        if (!cancelled) setFetchError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [analysisId, onlyAffected, affectedKey, dupMode, dataVersion]);

  // Mode « Doublons » : groupes encore présents dans la copie de travail, groupe par groupe.
  useEffect(() => {
    if (!dupMode) {
      setDups(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setFetchError(null);
    getDuplicates(analysisId)
      .then((res) => {
        if (!cancelled) setDups(res);
      })
      .catch((err: Error) => {
        if (!cancelled) setFetchError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [analysisId, dupMode, dataVersion]);

  const rows: (DatasetRow | DuplicateRow)[] = useMemo(() => {
    if (dupMode) return dups?.rows ?? [];
    if (onlyAffected && highlightOn) return fetched ?? [];
    return baseRows;
  }, [dupMode, dups, onlyAffected, highlightOn, fetched, baseRows]);

  // Lignes affichées sur lesquelles une action est possible (catégorie évidente, anomalie en attente).
  const actionable = useMemo(() => {
    const list: number[] = [];
    if (!obviousMode) return list;
    for (const row of rows) {
      const mark = marks.get(row.row_index);
      if (mark && pendingOf(mark).length > 0) list.push(row.row_index);
    }
    return list;
  }, [rows, marks, obviousMode]);
  // La sélection ne garde que les lignes encore affichées et en attente.
  const selection = useMemo(() => actionable.filter((i) => picked.has(i)), [actionable, picked]);

  /**
   * Toute la catégorie évidente sélectionnée : cartes « colonne entière » encore ouvertes et cas
   * de cellule ouverts. Les cartes couvrent toutes les cellules de la colonne (les cas de cellule
   * n'en listent qu'un échantillon) : sans elles, « tout ignorer » laisserait des problèmes ouverts.
   */
  const scope = useMemo(() => {
    if (!highlightOn || selected === ALL) return null;
    const items = anomalies.filter((a) => a.category === selected);
    const cards = items.filter((a) => a.row_index == null && a.column_name && isOpen(statusOf(a)));
    const cells = caseReps(items.filter((a) => a.row_index != null && isOpen(statusOf(a))));
    const perColumn = new Map<string, number>();
    for (const a of cells) perColumn.set(a.column_name ?? "*", (perColumn.get(a.column_name ?? "*") ?? 0) + 1);
    let total = 0;
    const covered = new Set<string>();
    for (const card of cards) {
      const col = card.column_name as string;
      total += Math.max(cardCells(card), perColumn.get(col) ?? 0);
      covered.add(col);
    }
    for (const [col, n] of perColumn) if (!covered.has(col)) total += n;
    // Exemple pour le panneau d'explication : la carte de synthèse de la catégorie si elle existe.
    const example = items.find((a) => a.row_index == null) ?? items[0] ?? null;
    return { cards, cells, total, example };
  }, [anomalies, highlightOn, selected]);
  const allPicked = obviousMode && wholeCategory && (scope?.total ?? 0) > 0;

  function changeSelection(value: string) {
    setSelected(value);
    setPicked(new Set());
    setWholeCategory(false);
    setNotice(null);
    setActionError(null);
  }

  function toggleAll() {
    if (allPicked) {
      setWholeCategory(false);
      setPicked(new Set());
    } else {
      setWholeCategory(true);
      setPicked(new Set(actionable));
    }
  }

  function togglePick(idx: number) {
    setWholeCategory(false); // choix ligne par ligne : on quitte « toute la catégorie »
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  }

  /** Colonnes de la ligne à corriger : valeur manquante (obligatoire) ou valeur corrigée (facultative). */
  function editableOf(mark: Mark): Map<string, "missing" | "value"> {
    const editable = new Map<string, "missing" | "value">();
    for (const a of pendingOf(mark)) {
      if (!a.column_name || !columns.includes(a.column_name)) continue;
      if (a.category === "missing" || editable.get(a.column_name) !== "missing") {
        editable.set(a.column_name, a.category === "missing" ? "missing" : "value");
      }
    }
    return editable;
  }
  /** « Suggestion à vérifier » de la cellule : jamais pré-remplie, reprise seulement par un clic de l'agent. */
  function cellSuggestion(idx: number, col: string): Suggestion | undefined {
    const mark = marks.get(idx);
    for (const a of mark ? pendingOf(mark) : []) {
      if (a.column_name !== col) continue;
      const hit = suggestionOf(a);
      if (hit?.applicable) return hit;
    }
    return undefined;
  }
  const takeSuggestion = (idx: number, col: string, value: string) =>
    setDrafts((prev) => ({ ...prev, [draftKey(idx, col)]: value }));
  const draftOf = (idx: number, col: string) => (drafts[draftKey(idx, col)] ?? "").trim();
  const missingEmpty = (idx: number, mark: Mark) =>
    [...editableOf(mark).entries()].some(([col, kind]) => kind === "missing" && !draftOf(idx, col));
  const hasDraft = (idx: number, mark: Mark) => [...editableOf(mark).keys()].some((col) => draftOf(idx, col) !== "");

  /**
   * Champs « Valeur corrigée » d'une ligne : vide, invalide ou valide.
   * Lit la valeur saisie dans le tableau (ou la suggestion pré-remplie) : c'est elle qui est appliquée.
   */
  function checkRow(idx: number): { state: "valid" | "empty" | "invalid"; errors: Record<string, string> } {
    const mark = marks.get(idx);
    const errors: Record<string, string> = {};
    let empty = false;
    let invalid = false;
    const fields = mark ? [...editableOf(mark).entries()].filter(([, kind]) => kind === "value") : [];
    for (const [col] of fields) {
      const value = draftOf(idx, col);
      const error = correctedValueError(selected, value);
      if (!error) continue;
      errors[draftKey(idx, col)] = error;
      if (value) invalid = true;
      else empty = true;
    }
    if (fields.length === 0) empty = true;
    return { state: invalid ? "invalid" : empty ? "empty" : "valid", errors };
  }

  /** Remplace les erreurs affichées des lignes données. */
  function setRowErrors(indices: number[], errors: Record<string, string>) {
    const rowsSet = new Set(indices);
    setFieldErrors((prev) => {
      const next: Record<string, string> = {};
      for (const [key, msg] of Object.entries(prev)) if (!rowsSet.has(Number(key.split("|")[0]))) next[key] = msg;
      return { ...next, ...errors };
    });
  }

  /** ✓ d'une ligne. Valeur invalide : applique directement la valeur saisie, sans fenêtre. */
  function applyRow(idx: number) {
    if (!valueMode) {
      validate([idx]);
      return;
    }
    const { state, errors } = checkRow(idx);
    setRowErrors([idx], errors);
    if (state !== "valid") return; // vide ou invalide : message sous le champ, rien n'est appliqué
    void submit([idx], "approve");
  }

  /** « Mettre à vide » : la cellule devient manquante (annulable depuis la ligne). */
  async function clearRow(idx: number) {
    const mark = marks.get(idx);
    if (!mark) return;
    const inputs: DecisionInput[] = caseReps(pendingOf(mark))
      .filter((a) => a.column_name)
      .map((a) => ({ anomaly_id: a.id, decision: "approve", clear_value: true, decided_by: "agent_humain" }));
    if (inputs.length === 0) return;
    setBusy(true);
    setActionError(null);
    setNotice(null);
    try {
      await createDecisions(analysisId, inputs);
      setLastBatch(null);
      setRowErrors([idx], {});
      setDrafts((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(next)) if (Number(key.split("|")[0]) === idx) delete next[key];
        return next;
      });
      setNotice(`Ligne ${idx + 1} : cellule vidée (elle compte désormais comme valeur manquante).`);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de la mise à vide.");
    } finally {
      setBusy(false);
    }
  }

  /**
   * Enregistre une décision pour chaque cas ouvert des lignes données (un seul appel, une décision
   * par cellule : le serveur l'applique aux autres détecteurs du cas selon les règles).
   */
  async function submit(indices: number[], decision: Decision, comment?: string): Promise<boolean> {
    const inputs: DecisionInput[] = [];
    let done = 0;
    let skipped = 0;
    for (const idx of indices) {
      const mark = marks.get(idx);
      if (!mark) continue;
      if (decision === "approve" && missingEmpty(idx, mark)) {
        skipped += 1; // une valeur manquante doit être saisie avant de valider
        continue;
      }
      for (const a of caseReps(pendingOf(mark))) {
        const value = a.column_name ? draftOf(idx, a.column_name) : "";
        inputs.push({
          anomaly_id: a.id,
          decision,
          comment: comment || undefined,
          corrected_value: decision === "approve" && value ? correctedValueToSend(a.category, value) : undefined,
          decided_by: "agent_humain",
          apply_to_column: false,
        });
      }
      done += 1;
    }
    setActionError(null);
    setNotice(null);
    if (inputs.length === 0) {
      setActionError("Saisissez la valeur manquante avant de valider.");
      return false;
    }
    setBusy(true);
    try {
      await createDecisions(analysisId, inputs);
      setLastBatch(null); // décision sur une ligne : annulable depuis la ligne elle-même
      const finished = new Set(indices);
      setDrafts((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(next)) if (finished.has(Number(key.split("|")[0]))) delete next[key];
        return next;
      });
      setPicked((prev) => new Set([...prev].filter((i) => !finished.has(i))));
      setRowErrors(indices, {});
      setNotice(
        `${done} ligne(s) ${DECISION_LABEL[decision]}` +
          (skipped ? ` · ${skipped} ligne(s) non validée(s) : valeur manquante à saisir.` : "."),
      );
      await onChanged();
      return true;
    } catch (err) {
      const message = err instanceof Error ? err.message : "Échec de la décision.";
      setActionError(message);
      setDialogError(message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  /** Titre « ligne N · colonne = valeur » de la fenêtre pour une ligne. */
  /** Valeur affichée d'une cellule (Excel : vraies dates en jj/mm/aaaa). */
  function shown(value: unknown): string {
    return excelDates ? formatExcelDate(String(value), true) : String(value);
  }

  function rowLabel(idx: number): string {
    const mark = marks.get(idx);
    const row = rows.find((r) => r.row_index === idx);
    const col = mark ? pendingOf(mark).find((a) => a.column_name)?.column_name : undefined;
    if (!col || !row) return `ligne ${idx + 1}`;
    const value = row.values[col];
    return `ligne ${idx + 1} · ${col} = ${value == null ? "manquant" : shown(value)}`;
  }

  /** Erreurs certaines encore ouvertes des cas d'une ligne (confirmer sans changement). */
  function openErrorsOf(idx: number): string[] {
    const mark = marks.get(idx);
    if (!mark) return [];
    const labels = new Set<string>();
    for (const rep of caseReps(pendingOf(mark))) {
      if (!caseHasOpenError(rep)) continue;
      if (rep.column_name && draftOf(idx, rep.column_name)) continue; // valeur modifiée : pas une confirmation
      if (rep.severity === "error") labels.add(categoryLabel(rep.category));
      for (const d of openCaseSiblings(rep)) if (d.severity === "error") labels.add(categoryLabel(d.category));
    }
    return [...labels];
  }

  /**
   * Action groupée sur une catégorie évidente (Confirmer / Ignorer), sans justification à saisir :
   * le journal reçoit une justification automatique « décision groupée ». Confirmation avec le
   * nombre de cellules avant l'envoi ; le lot entier reste annulable (« Annuler la décision »).
   */
  async function bulk(decision: Decision) {
    if (!scope) return;
    // Valeurs invalides : seules les lignes avec une valeur saisie valide sont corrigées
    // (le nettoyage HTML de toute la colonne reste une correction, traitée plus bas).
    if (decision === "approve" && valueMode && !(wholeCategory && selected === "html_tags")) {
      await applyTypedValues();
      return;
    }
    const label = categoryLabel(selected);
    const auto = `Décision groupée (aperçu E) : ${BULK_VERB[decision].toLowerCase()} — ${label}.`;
    const inputs: DecisionInput[] = [];
    const reps = wholeCategory
      ? scope.cells
      : caseReps(selection.flatMap((idx) => {
          const mark = marks.get(idx);
          return mark ? pendingOf(mark) : [];
        }));
    if (wholeCategory) {
      // Cartes d'abord : la décision couvre toute la colonne ; le serveur saute ensuite les cellules déjà décidées.
      for (const card of scope.cards) {
        inputs.push({ anomaly_id: card.id, decision, comment: auto, decided_by: "agent_humain", apply_to_column: true });
      }
    }
    for (const a of reps) {
      const value = decision === "approve" && a.row_index != null && a.column_name ? draftOf(a.row_index, a.column_name) : "";
      inputs.push({
        anomaly_id: a.id,
        decision,
        comment: auto,
        corrected_value: value ? correctedValueToSend(a.category, value) : undefined,
        decided_by: "agent_humain",
        apply_to_column: false,
      });
    }
    if (inputs.length === 0) return;
    const count = wholeCategory ? scope.total : reps.length;
    const effect =
      decision === "ignore"
        ? "Elles resteront signalées comme « Ignoré » et ne compteront plus comme en attente."
        : selected === "html_tags"
          ? "Les balises HTML seront retirées des cellules concernées dans la copie de travail."
          : "Les valeurs seront confirmées telles quelles (ou remplacées par la valeur saisie dans la cellule).";
    const ok = window.confirm(
      `${BULK_VERB[decision]} ${count.toLocaleString("fr-FR")} cellule(s) « ${label} » ?\n${effect}\n` +
        "Le fichier original n’est pas modifié. Vous pourrez annuler toute l’action.",
    );
    if (!ok) return;
    setBusy(true);
    setActionError(null);
    setNotice(null);
    try {
      const actionIds: string[] = [];
      for (let i = 0; i < inputs.length; i += BATCH_SIZE) {
        const res = await createDecisions(analysisId, inputs.slice(i, i + BATCH_SIZE));
        actionIds.push(...(res.action_ids ?? []));
      }
      const text = `${count.toLocaleString("fr-FR")} cellule(s) « ${label} » ${DECISION_LABEL[decision]}`;
      setLastBatch({ actionIds, label: text });
      setNotice(`${text}.`);
      setPicked(new Set());
      setWholeCategory(false);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de la décision groupée.");
    } finally {
      setBusy(false);
    }
  }

  /**
   * « Tout sélectionner » (ou sélection) + ✓ sur une catégorie « valeur invalide » : applique les
   * lignes dont la valeur saisie est valide ; les autres restent en attente, un seul message récapitule.
   */
  async function applyTypedValues() {
    if (!scope) return;
    const indices = wholeCategory
      ? [...new Set(scope.cells.map((a) => a.row_index).filter((i): i is number => i != null))]
      : selection;
    const valid: number[] = [];
    let empty = 0;
    let invalid = 0;
    const errors: Record<string, string> = {};
    for (const idx of indices) {
      const check = checkRow(idx);
      if (check.state === "valid") valid.push(idx);
      else if (check.state === "empty") empty += 1;
      else {
        invalid += 1;
        Object.assign(errors, check.errors); // seules les valeurs invalides sont signalées sous le champ
      }
    }
    setRowErrors(indices, errors);
    const rest = [
      empty ? `${empty} ligne(s) sans valeur restent en attente` : "",
      invalid ? `${invalid} ligne(s) avec une valeur invalide restent en attente (voir sous les champs)` : "",
    ]
      .filter(Boolean)
      .join(" · ");
    setNotice(null);
    if (valid.length === 0) {
      setActionError(`Aucune valeur valide saisie : ${rest || "rien à appliquer"}.`);
      return;
    }
    const inputs: DecisionInput[] = [];
    for (const idx of valid) {
      const mark = marks.get(idx);
      for (const a of caseReps(mark ? pendingOf(mark) : [])) {
        if (!a.column_name) continue;
        inputs.push({
          anomaly_id: a.id,
          decision: "approve",
          corrected_value: correctedValueToSend(a.category, draftOf(idx, a.column_name)),
          decided_by: "agent_humain",
        });
      }
    }
    setBusy(true);
    setActionError(null);
    try {
      const actionIds: string[] = [];
      for (let i = 0; i < inputs.length; i += BATCH_SIZE) {
        const res = await createDecisions(analysisId, inputs.slice(i, i + BATCH_SIZE));
        actionIds.push(...(res.action_ids ?? []));
      }
      const done = new Set(valid);
      setDrafts((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(next)) if (done.has(Number(key.split("|")[0]))) delete next[key];
        return next;
      });
      const text = `${valid.length} ligne(s) corrigée(s)`;
      setLastBatch({ actionIds, label: text });
      setNotice(rest ? `${text} · ${rest}.` : `${text}.`);
      setPicked((prev) => new Set([...prev].filter((i) => !done.has(i))));
      setWholeCategory(false);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de la correction groupée.");
    } finally {
      setBusy(false);
    }
  }

  /** Annule toute la dernière action groupée (une seule transaction côté serveur). */
  async function undoBatch() {
    if (!lastBatch) return;
    setBusy(true);
    setActionError(null);
    try {
      const res = await undoDecisionBatch(analysisId, lastBatch.actionIds);
      setNotice(res.message);
      setLastBatch(null);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de l’annulation.");
    } finally {
      setBusy(false);
    }
  }

  /**
   * Valider : valeur modifiée → commentaire facultatif ; valeur inchangée sur une cellule qui viole
   * une règle certaine → justification obligatoire avec avertissement ; sinon envoi direct.
   */
  function validate(indices: number[]) {
    setDialogError(null);
    const single = indices.length === 1;
    const errors = [...new Set(indices.flatMap((i) => openErrorsOf(i)))];
    if (errors.length > 0) {
      setDialog({
        mode: "confirm",
        indices,
        title: single ? `Confirmer la valeur — ${rowLabel(indices[0])}` : `Valider ${indices.length} lignes sélectionnées`,
        description: "Les détecteurs « à vérifier » du même cas seront fermés (valeur confirmée).",
        warning: `Attention : cette cellule viole une règle certaine (${errors.join(", ")}). Confirmer la valeur telle quelle doit être justifié.`,
      });
      return;
    }
    const changed = indices.some((idx) => {
      const mark = marks.get(idx);
      return mark ? hasDraft(idx, mark) : false;
    });
    if (!changed) {
      void submit(indices, "approve");
      return;
    }
    setDialog({
      mode: "validate",
      indices,
      title: single ? `Valider la correction — ${rowLabel(indices[0])}` : `Valider ${indices.length} lignes sélectionnées`,
      description:
        "La valeur saisie remplace la valeur actuelle dans la copie de travail (l’original n’est pas modifié). " +
        "Les autres détecteurs de la cellule sont fermés et la détection est relancée sur la nouvelle valeur.",
    });
  }

  async function confirmDialog(text: string) {
    if (!dialog) return;
    const ok = await submit(dialog.indices, "approve", text);
    if (ok) setDialog(null);
  }

  /** Annule la décision de chaque cas de la ligne (ses autres détecteurs sont rouverts aussi). */
  async function undoRow(idx: number, mark: Mark) {
    const decided = caseReps(mark.own.filter((a) => !isOpen(statusOf(a))));
    if (decided.length === 0) return;
    setBusy(true);
    setActionError(null);
    setNotice(null);
    try {
      let reopened = 0;
      let lastError: unknown = null;
      for (const a of decided) {
        try {
          await undoDecision(analysisId, a.id);
          reopened += 1;
        } catch (err) {
          // Déjà rouverte par l'annulation d'un autre cas de la même action : on continue.
          lastError = err;
        }
      }
      if (reopened === 0 && lastError) throw lastError;
      setNotice(`Ligne ${idx + 1} : décision annulée, de nouveau en attente.`);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de l’annulation.");
    } finally {
      setBusy(false);
    }
  }

  async function dedupe() {
    if (!dups || dups.total_to_remove === 0) return;
    const ok = window.confirm(
      `Supprimer ${dups.total_to_remove} ligne(s) en double de la copie de travail ?\n` +
        "La première occurrence de chaque groupe est conservée. Le fichier original n’est pas modifié.",
    );
    if (!ok) return;
    setBusy("dedupe");
    setActionError(null);
    try {
      const res = await removeDuplicates(analysisId);
      setNotice(res.message);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de la suppression.");
    } finally {
      setBusy(false);
    }
  }

  async function undoDedupe() {
    setBusy("dedupe");
    setActionError(null);
    try {
      const res = await undoRemoveDuplicates(analysisId);
      setNotice(res.message);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de l’annulation.");
    } finally {
      setBusy(false);
    }
  }

  const totalDupRows = dups ? dups.total_to_remove + dups.total_groups : 0;
  /** Taille réelle de la catégorie choisie (même chiffre que le menu). */
  const categoryTotal = highlightOn && selected !== ALL ? (options.sizes.get(selected) ?? null) : null;
  const withActions = obviousMode;
  const brief = (obviousMode || dupMode) && scope?.example ? explainAnomaly(scope.example) : null;
  const pendingRows = useMemo(
    () => [...marks.values()].filter((m) => pendingOf(m).length > 0).length,
    [marks],
  );
  const colCount = columns.length + (highlightOn ? 3 : 2) + (withActions ? 2 : 0);
  const busyAny = busy !== false;

  return (
    <SectionCard
      id="section-e"
      title="E. Aperçu du dataset"
      action={
        <label className="flex items-center gap-2 text-label text-on-surface">
          <span>Mettre en évidence :</span>
          <select
            value={selected}
            onChange={(e) => changeSelection(e.target.value)}
            className={`${selectClass} min-w-56`}
            aria-label="Mettre en évidence un type d’anomalie"
          >
            <option value="">Aucun</option>
            {options.list.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
            {options.total > 0 ? (
              <option value={ALL}>Toutes les anomalies ({plural(options.total, "type", "types")})</option>
            ) : null}
          </select>
        </label>
      }
    >
      {highlightOn ? (
        <div className="flex flex-col gap-3 rounded-tile border border-outline-variant bg-surface-low px-4 py-3">
          <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-body-sm text-on-surface">
              {dupMode ? (
                <span className="tabular-nums">
                  Groupes de doublons : <strong>{dups?.total_groups ?? "…"}</strong> · Lignes à supprimer :{" "}
                  <strong>{dups?.total_to_remove ?? "…"}</strong>
                </span>
              ) : (
                <span className="inline-flex items-center gap-2">
                  <span className="h-3 w-3 rounded-sm bg-danger" aria-hidden="true" />
                  Lignes affichables : <strong className="tabular-nums">{fr(affected.length)}</strong>
                  <span className="text-on-surface-variant">
                    · en attente : <strong className="tabular-nums text-on-surface">{fr(pendingRows)}</strong>
                  </span>
                  {categoryTotal != null && categoryTotal.count > affected.length ? (
                    <span
                      className="text-on-surface-variant"
                      title="Les lignes détaillées ne sont qu’un échantillon par colonne ; « Tout sélectionner » traite la catégorie entière."
                    >
                      · {categoryTotal.text} signalé(e)s au total
                    </span>
                  ) : null}
                </span>
              )}
              {!onlyAffected && !dupMode ? (
                <span className="text-on-surface-variant tabular-nums">
                  dont {visibleInPreview} dans l’aperçu ({baseRows.length} premières lignes)
                </span>
              ) : null}
            </div>
            {!dupMode ? (
              <label className="flex items-center gap-2 text-body-sm text-on-surface">
                <input
                  type="checkbox"
                  className="accent-[#0b2e6b]"
                  checked={onlyAffected}
                  onChange={(e) => setOnlyAffected(e.target.checked)}
                />
                Afficher uniquement les lignes concernées
              </label>
            ) : null}
          </div>
          {/* Légende des statuts */}
          <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-body-sm text-on-surface-variant" aria-label="Légende des statuts">
            {ROW_GROUP_ORDER.map((s) => (
              <li key={s} className="inline-flex items-center gap-2">
                <span className={`h-3 w-3 rounded-sm ${STATUS_STYLE[s].swatch}`} aria-hidden="true" />
                {STATUS_STYLE[s].legend}
                <span className="tabular-nums">({statusCounts[s]})</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Catégorie évidente : pourquoi / comment / impact / action (textes de la liste F). */}
      {brief ? (
        <dl className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4" aria-label={`Explication — ${categoryLabel(selected)}`}>
          {[
            ["Pourquoi c’est un problème", brief.pourquoi],
            ["Comment c’est détecté", brief.methode],
            ["Impact", brief.impact],
          ].map(([label, text]) => (
            <div key={label} className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-3">
              <dt className="text-label-sm uppercase text-primary">{label}</dt>
              <dd className="text-body-sm text-on-surface-variant">{text}</dd>
            </div>
          ))}
          <div className="flex flex-col gap-1 rounded-tile border border-cta/40 bg-cta-soft p-3">
            <dt className="text-label-sm uppercase text-on-cta-soft">Action recommandée</dt>
            <dd className="text-body-sm text-on-cta-soft">{brief.action}</dd>
          </div>
        </dl>
      ) : null}

      {/* Catégorie de jugement : pas d'action groupée ici, décision une par une dans F. */}
      {judgmentMode ? (
        <div className="flex flex-col justify-between gap-3 rounded-tile border border-outline-variant bg-surface-lowest px-4 py-3 sm:flex-row sm:items-center">
          <p className="flex items-start gap-2 text-body-sm text-on-surface">
            <Icon name="info" className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <span>
              « {categoryLabel(selected)} » demande un jugement au cas par cas : pas de rejet ni d’ignorance en masse.
              Décidez chaque cas dans la liste F (le rejet exige une justification).
            </span>
          </p>
          {onOpenInList ? (
            <button type="button" className={`${mediumSecondary} shrink-0`} onClick={() => onOpenInList(selected)}>
              Décider dans la liste F
              <Icon name="arrowRight" className="h-4 w-4" />
            </button>
          ) : null}
        </div>
      ) : null}
      {selected === ALL ? (
        <p className="flex items-center gap-2 text-body-sm text-on-surface-variant">
          <Icon name="info" className="h-4 w-4" />
          Choisissez un type de problème dans « Mettre en évidence » pour agir sur les lignes.
        </p>
      ) : null}

      {(onlyAffected && highlightOn) || (dupMode && (loading || totalDupRows > 0)) ? (
        <p className="flex items-center gap-2 text-body-sm tabular-nums text-on-surface-variant">
          {loading ? <Spinner /> : null}
          {loading
            ? "Chargement des lignes…"
            : dupMode
              ? `Affichage de ${rows.length} ligne(s) sur ${totalDupRows}${
                  totalDupRows > rows.length ? ` (limité aux ${MAX_ROWS} premières)` : ""
                }, groupe par groupe.`
              : `Affichage de ${rows.length} ligne(s) sur ${affected.length}${
                  affected.length > MAX_ROWS ? ` (limité aux ${MAX_ROWS} premières)` : ""
                }.`}
        </p>
      ) : null}
      {fetchError ? <p className="text-body-sm text-danger">{fetchError}</p> : null}

      {/* Barre d'actions groupées */}
      {withActions && (scope?.total ?? 0) > 0 ? (
        <div
          role="toolbar"
          aria-label="Actions groupées"
          className="flex min-h-12 flex-wrap items-center justify-between gap-3 rounded-tile border border-outline-variant bg-surface-lowest px-3 py-2"
        >
          <label className="flex items-center gap-2 text-body-sm text-on-surface">
            <input type="checkbox" className="h-4 w-4 accent-[#0b2e6b]" checked={allPicked} onChange={toggleAll} />
            Tout sélectionner — toute la catégorie (
            <span className="tabular-nums">{(scope?.total ?? 0).toLocaleString("fr-FR")}</span> cellule(s) en attente)
          </label>
          {allPicked || selection.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface">
              <strong className="tabular-nums">
                {allPicked
                  ? `${(scope?.total ?? 0).toLocaleString("fr-FR")} cellule(s) sélectionnée(s)`
                  : `${selection.length} ligne(s) sélectionnée(s)`}
              </strong>
              <span aria-hidden="true">—</span>
              <button type="button" className={smallPrimary} disabled={busyAny} onClick={() => void bulk("approve")}>
                <Icon name="check" className="h-4 w-4" />
                {valueMode ? "Appliquer les valeurs saisies" : "Confirmer"}
              </button>
              <button type="button" className={smallSecondary} disabled={busyAny} onClick={() => void bulk("ignore")}>
                <Icon name="skipForward" className="h-4 w-4" />
                Ignorer
              </button>
              {busy === true ? <Spinner /> : null}
            </div>
          ) : (
            <span className="text-body-sm text-on-surface-variant">
              Cochez des lignes, ou « Tout sélectionner », pour agir sans justification.
            </span>
          )}
        </div>
      ) : null}

      {notice ? (
        <div role="status" className="flex flex-wrap items-center gap-3 text-body-sm text-success">
          <span className="inline-flex items-center gap-2">
            <Icon name="checkCircle" className="h-4 w-4" />
            {notice}
          </span>
          {lastBatch ? (
            <button type="button" className={smallSecondary} disabled={busyAny} onClick={undoBatch}>
              <Icon name="rotateCcw" className="h-4 w-4" />
              Annuler la décision
            </button>
          ) : null}
        </div>
      ) : null}
      {actionError && !dialog ? (
        <p role="alert" className="text-body-sm text-danger">
          {actionError}
        </p>
      ) : null}

      <div className="max-h-[36rem] overflow-auto rounded-tile border border-outline-variant">
        <table className="w-full border-collapse text-left">
          <thead className="sticky top-0 z-20 border-b border-outline-variant bg-surface-low">
            <tr>
              {withActions ? (
                <th scope="col" className="w-9 px-2 py-2.5">
                  <span className="sr-only">Sélection</span>
                </th>
              ) : null}
              <th scope="col" className="w-10 px-2 py-2.5">
                <span className="sr-only">Signalement</span>
              </th>
              <th scope="col" className="whitespace-nowrap px-3 py-2.5 text-label-sm uppercase text-on-surface-variant">
                N°
              </th>
              {highlightOn ? (
                <th scope="col" className="whitespace-nowrap px-3 py-2.5 text-label-sm uppercase text-on-surface-variant">
                  Statut
                </th>
              ) : null}
              {columns.map((col) => (
                <th key={col} scope="col" className="whitespace-nowrap px-4 py-2.5 text-label-sm uppercase text-on-surface-variant">
                  {col}
                </th>
              ))}
              {withActions ? (
                <th
                  scope="col"
                  className="sticky right-0 whitespace-nowrap border-l border-outline-variant bg-surface-low px-3 py-2.5 text-label-sm uppercase text-on-surface-variant"
                >
                  Actions
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const { row_index: idx, values } = row;
              const dupRow = dupMode && "first_row" in row ? row : null;
              const found = highlightOn ? marks.get(idx) : undefined;
              // En mode doublons, toute ligne affichée fait partie d'un groupe.
              const mark: Mark | undefined =
                found ??
                (dupRow ? { group: "error", rep: null, duplicate: true, cells: new Map(), explanations: [], own: [] } : undefined);
              const style = mark ? STATUS_STYLE[mark.group] : null;
              const repStatus = mark?.rep ? statusOf(mark.rep) : "pending";
              const flashing = flashRow === idx;
              const canAct = withActions && mark ? pendingOf(mark).length > 0 : false;
              const canUndo = withActions && mark && !canAct ? mark.own.some((a) => !isOpen(statusOf(a))) : false;
              const editable = canAct && mark ? editableOf(mark) : null;
              const needsValue = canAct && mark ? missingEmpty(idx, mark) : false;
              // Fond opaque pour la colonne « Actions » collée à droite.
              const stickyBg = style ? style.row : "bg-surface-lowest";

              return (
                <tr
                  key={idx}
                  id={`dataset-row-${idx}`}
                  title={mark ? mark.explanations.join("\n") || undefined : undefined}
                  className={`border-t border-outline-variant transition-colors duration-300 ${
                    style ? style.row : "hover:bg-surface-low"
                  } ${flashing ? "outline outline-2 outline-cta animate-pulse" : ""}`}
                >
                  {withActions ? (
                    <td className="px-2 py-1.5">
                      {canAct ? (
                        <input
                          type="checkbox"
                          className="h-4 w-4 accent-[#0b2e6b]"
                          checked={picked.has(idx)}
                          onChange={() => togglePick(idx)}
                          aria-label={`Sélectionner la ligne ${idx + 1}`}
                        />
                      ) : null}
                    </td>
                  ) : null}
                  <td className={`border-l-[3px] px-2 py-1.5 ${style ? style.edge : "border-l-transparent"}`}>
                    {dupRow ? (
                      dupRow.is_first ? (
                        <span className="inline-flex whitespace-nowrap rounded-full bg-success-container px-1.5 py-0.5 text-label-sm text-on-success-container">
                          À conserver
                        </span>
                      ) : (
                        <span className="inline-flex whitespace-nowrap rounded-full bg-danger-container px-1.5 py-0.5 text-label-sm text-on-danger-container">
                          Doublon de la ligne {dupRow.first_row + 1}
                        </span>
                      )
                    ) : mark ? (
                      mark.duplicate ? (
                        <span className="inline-flex rounded-full bg-danger-container px-1.5 py-0.5 text-label-sm text-on-danger-container">
                          Doublon
                        </span>
                      ) : (
                        <span
                          className={isOpen(repStatus) ? "text-danger" : "text-on-surface-variant"}
                          role="img"
                          aria-label={`Anomalie — ${STATUS_LABEL[repStatus]}`}
                        >
                          <Icon name="alert" className="h-4 w-4" />
                        </span>
                      )
                    ) : null}
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5 font-mono text-mono-sm tabular-nums text-on-surface-variant">
                    {idx + 1}
                  </td>
                  {highlightOn ? (
                    <td className="whitespace-nowrap px-3 py-1.5">
                      {mark ? (
                        <span className="inline-flex flex-col items-start gap-0.5">
                          <Badge tone={STATUS_TONE[repStatus]}>{STATUS_LABEL[repStatus]}</Badge>
                          {mark.rep?.resolved_via && !isOpen(repStatus) ? (
                            <span className="text-label-sm text-on-surface-variant">
                              Résolu via : {mark.rep.resolved_via}
                            </span>
                          ) : null}
                        </span>
                      ) : null}
                    </td>
                  ) : null}
                  {columns.map((col) => {
                    const value = values[col];
                    const cellStatus = mark?.cells.get(col);
                    const kind = editable?.get(col);
                    const key = draftKey(idx, col);
                    return (
                      <td
                        key={col}
                        className={`whitespace-nowrap px-4 py-1.5 text-body-sm tabular-nums text-on-surface ${
                          cellStatus ? STATUS_STYLE[cellStatus].cell : ""
                        }`}
                      >
                        {kind === "missing" ? (
                          <span className="inline-flex flex-col gap-0.5">
                            <input
                              value={drafts[key] ?? ""}
                              onChange={(e) => setDrafts((prev) => ({ ...prev, [key]: e.target.value }))}
                              placeholder="Valeur manquante"
                              aria-label={`Valeur manquante, ligne ${idx + 1}, colonne ${col}`}
                              className={`${smallInput} w-32 font-normal`}
                            />
                            {cellSuggestion(idx, col) ? (
                              <SuggestionBox
                                compact
                                suggestion={cellSuggestion(idx, col)!}
                                onUse={(v) => takeSuggestion(idx, col, v)}
                              />
                            ) : null}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-2">
                            {value == null ? (
                              <span className="font-mono text-mono-sm text-danger">manquant</span>
                            ) : (
                              shown(value)
                            )}
                            {kind === "value" ? (
                              <span className="inline-flex flex-col gap-0.5">
                                <input
                                  value={drafts[key] ?? ""}
                                  onChange={(e) => {
                                    const text = e.target.value;
                                    setDrafts((prev) => ({ ...prev, [key]: text }));
                                    if (fieldErrors[key]) setRowErrors([idx], {});
                                  }}
                                  onKeyDown={(e) => {
                                    if (e.key === "Enter" && valueMode && canAct) applyRow(idx);
                                  }}
                                  placeholder={selected === "invalid_date" ? "ex. 2026-11-30 ou 30/11/2026" : "Valeur corrigée"}
                                  aria-label={`Valeur corrigée, ligne ${idx + 1}, colonne ${col}`}
                                  aria-invalid={fieldErrors[key] ? true : undefined}
                                  aria-describedby={fieldErrors[key] ? `err-${idx}-${col}` : undefined}
                                  className={`${smallInput} w-32 font-normal ${fieldErrors[key] ? "border-danger ring-1 ring-danger" : ""}`}
                                />
                                {cellSuggestion(idx, col) ? (
                                  <SuggestionBox
                                    compact
                                    suggestion={cellSuggestion(idx, col)!}
                                    onUse={(v) => {
                                      takeSuggestion(idx, col, v);
                                      if (fieldErrors[key]) setRowErrors([idx], {});
                                    }}
                                  />
                                ) : null}
                                {fieldErrors[key] ? (
                                  <span
                                    id={`err-${idx}-${col}`}
                                    role="alert"
                                    className="max-w-56 whitespace-normal text-label-sm font-normal text-danger"
                                  >
                                    {fieldErrors[key] === EMPTY_VALUE_MESSAGE ? (
                                      <>
                                        Saisissez une valeur ou choisissez{" "}
                                        <button
                                          type="button"
                                          className="font-semibold underline underline-offset-2 hover:text-primary"
                                          disabled={busyAny}
                                          onClick={() => void clearRow(idx)}
                                        >
                                          Mettre à vide
                                        </button>
                                        .
                                      </>
                                    ) : (
                                      fieldErrors[key]
                                    )}
                                  </span>
                                ) : null}
                              </span>
                            ) : null}
                          </span>
                        )}
                      </td>
                    );
                  })}
                  {withActions ? (
                    <td className={`sticky right-0 border-l border-outline-variant px-2 py-1.5 ${stickyBg}`}>
                      {canAct && mark ? (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            className={`${ICON_BTN} bg-primary text-on-primary hover:opacity-90`}
                            disabled={busyAny || needsValue}
                            title={
                              needsValue
                                ? "Saisissez d’abord la valeur manquante"
                                : valueMode
                                  ? `Appliquer la valeur saisie (ligne ${idx + 1})`
                                  : `Valider la ligne ${idx + 1}`
                            }
                            aria-label={valueMode ? `Appliquer la valeur saisie, ligne ${idx + 1}` : `Valider la ligne ${idx + 1}`}
                            onClick={() => applyRow(idx)}
                          >
                            <Icon name="check" className="h-4 w-4" />
                          </button>
                          {valueMode ? (
                            <button
                              type="button"
                              className={`${ICON_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`}
                              disabled={busyAny}
                              title={`Mettre à vide (ligne ${idx + 1}) : la cellule devient une valeur manquante`}
                              aria-label={`Mettre à vide, ligne ${idx + 1}`}
                              onClick={() => void clearRow(idx)}
                            >
                              <Icon name="eraser" className="h-4 w-4" />
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className={`${ICON_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`}
                            disabled={busyAny}
                            title={`Ignorer la ligne ${idx + 1}`}
                            aria-label={`Ignorer la ligne ${idx + 1}`}
                            onClick={() => void submit([idx], "ignore")}
                          >
                            <Icon name="skipForward" className="h-4 w-4" />
                          </button>
                        </div>
                      ) : canUndo && mark ? (
                        <button
                          type="button"
                          className={`${ICON_BTN} border border-outline-variant bg-surface-lowest text-on-surface-variant hover:bg-surface-container`}
                          disabled={busyAny}
                          title={`Annuler la décision (ligne ${idx + 1})`}
                          aria-label={`Annuler la décision, ligne ${idx + 1}`}
                          onClick={() => undoRow(idx, mark)}
                        >
                          <Icon name="rotateCcw" className="h-4 w-4" />
                        </button>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              );
            })}
            {rows.length === 0 && !loading ? (
              <tr>
                <td colSpan={colCount} className="px-4 py-6 text-center text-body-sm text-on-surface-variant">
                  {dupMode ? "Aucun doublon dans la copie de travail." : "Aucune ligne à afficher."}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {dupMode && dups ? (
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={mediumDanger}
            disabled={dups.total_to_remove === 0 || busyAny}
            onClick={dedupe}
          >
            <Icon name="copyMinus" className="h-4 w-4" />
            {dups.total_to_remove > 0 ? `Supprimer les doublons (${dups.total_to_remove})` : "Aucun doublon"}
          </button>
          {dups.can_undo ? (
            <button type="button" className={mediumSecondary} disabled={busyAny} onClick={undoDedupe}>
              <Icon name="rotateCcw" className="h-4 w-4" />
              Annuler la suppression
            </button>
          ) : null}
          {busy === "dedupe" ? <Spinner /> : null}
        </div>
      ) : null}

      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <p className="text-body-sm text-on-surface-variant">
          Lignes lues dans la copie de travail corrigée — l’original n’est jamais modifié (SHA-256).
          {highlightOn ? " Survolez une ligne en évidence pour voir l’anomalie." : ""}
        </p>
        {remaining === 0 ? (
          <a href={workingCopyDownloadUrl(analysisId)} className={`${mediumSecondary} shrink-0`}>
            <Icon name="fileDown" className="h-4 w-4" />
            Télécharger le fichier corrigé
          </a>
        ) : remaining != null ? (
          <a
            href="#section-g"
            className="inline-flex shrink-0 items-center gap-2 rounded-btn border border-outline-variant bg-surface-low px-3 py-2 text-body-sm text-on-surface-variant hover:text-primary"
          >
            <Icon name="info" className="h-4 w-4" />
            <span>
              Fichier corrigé disponible quand tout est traité —{" "}
              <strong className="tabular-nums text-on-surface">{remaining.toLocaleString("fr-FR")}</strong> problème(s)
              restant(s)
            </span>
          </a>
        ) : null}
      </div>

      {dialog ? (
        <JustificationDialog
          key={`${dialog.mode}-${dialog.indices.join(",")}`}
          mode={dialog.mode}
          title={dialog.title}
          description={dialog.description}
          warning={dialog.warning}
          busy={busy === true}
          error={dialogError}
          onCancel={() => {
            setDialog(null);
            setDialogError(null);
          }}
          onConfirm={confirmDialog}
        />
      ) : null}
    </SectionCard>
  );
}
