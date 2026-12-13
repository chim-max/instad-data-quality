"use client";

import { useEffect, useMemo, useState } from "react";
import { Icon } from "@/components/icons";
import { Badge, SectionCard, Spinner, Tone, categoryLabel, selectClass } from "@/components/ui";
import {
  Anomaly,
  AnomalyStatus,
  DatasetRow,
  DuplicateRow,
  DuplicatesOut,
  createDecision,
  getDuplicates,
  getFirstRows,
  getRows,
  removeDuplicates,
  undoDecision,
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

/** Ordre de priorité quand une ligne porte plusieurs anomalies : l'attente l'emporte. */
const STATUS_PRIORITY: AnomalyStatus[] = ["pending", "ignored", "rejected", "approved"];

/** Couleurs par statut : en attente = rouge, approuvé = vert, rejeté = gris, ignoré = ambre. */
const STATUS_STYLE: Record<
  AnomalyStatus,
  { label: string; legend: string; tone: Tone; row: string; edge: string; cell: string; swatch: string }
> = {
  pending: {
    label: "En attente",
    legend: "En attente",
    tone: "error",
    row: "bg-[#FDECEC]",
    edge: "border-l-danger",
    cell: "bg-[#F6C6C6] font-semibold text-on-danger-container",
    swatch: "bg-danger",
  },
  approved: {
    label: "Approuvé",
    legend: "Approuvé (corrigé)",
    tone: "success",
    row: "bg-[#E8F6EC]",
    edge: "border-l-success",
    cell: "bg-[#BFE6CB] font-semibold text-on-success-container",
    swatch: "bg-success",
  },
  rejected: {
    label: "Faux positif",
    legend: "Rejeté (faux positif)",
    tone: "neutral",
    row: "bg-[#F1F3F6]",
    edge: "border-l-outline",
    cell: "bg-[#E1E5EB] font-semibold text-on-surface-variant",
    swatch: "bg-outline",
  },
  ignored: {
    label: "Ignoré",
    legend: "Ignoré",
    tone: "warning",
    row: "bg-[#FEF6E0]",
    edge: "border-l-warning",
    cell: "bg-[#FCE3A7] font-semibold text-on-warning-container",
    swatch: "bg-warning",
  },
};

const DECISION_LABEL = { approve: "validée", reject: "rejetée (faux positif)", ignore: "ignorée" } as const;

/** Petits boutons pour les actions en ligne du tableau. */
const SMALL_BTN =
  "inline-flex h-8 items-center justify-center gap-1 rounded-btn px-2.5 text-label-sm transition duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50";
const smallPrimary = `${SMALL_BTN} bg-primary text-on-primary hover:opacity-90`;
const smallDanger = `${SMALL_BTN} border border-danger/30 bg-danger-container text-on-danger-container hover:opacity-90`;
const smallSecondary = `${SMALL_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`;
/** Boutons sous le tableau (taille standard). */
const MEDIUM_BTN = SMALL_BTN.replace("h-8", "h-10").replace("px-2.5", "px-4").replace("text-label-sm", "text-label");
const mediumDanger = `${MEDIUM_BTN} border border-danger/30 bg-danger-container text-on-danger-container hover:opacity-90`;
const mediumSecondary = `${MEDIUM_BTN} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`;
const smallInput =
  "h-8 w-36 rounded-btn border border-outline-variant bg-surface-lowest px-2 text-body-sm text-on-surface placeholder:text-on-surface-variant focus:outline-none focus:ring-2 focus:ring-primary";

type Mark = {
  status: AnomalyStatus;
  duplicate: boolean;
  /** Statut le plus prioritaire par colonne concernée (cellule foncée). */
  cells: Map<string, AnomalyStatus>;
  explanations: string[];
  /** Anomalies dont c'est la ligne propre (row_index) : actions possibles sur cette ligne. */
  own: Anomaly[];
};

const statusOf = (a: Anomaly): AnomalyStatus => a.status ?? "pending";
const stronger = (a: AnomalyStatus, b: AnomalyStatus) =>
  STATUS_PRIORITY.indexOf(a) <= STATUS_PRIORITY.indexOf(b) ? a : b;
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

export function DatasetPreview({
  analysisId,
  columns,
  preview,
  anomalies,
  flashRow,
  dataVersion,
  onChanged,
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
}) {
  const [selected, setSelected] = useState("");
  const [onlyAffected, setOnlyAffected] = useState(false);
  const [firstRows, setFirstRows] = useState<DatasetRow[] | null>(null);
  const [fetched, setFetched] = useState<DatasetRow[] | null>(null);
  const [dups, setDups] = useState<DuplicatesOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  // Corrections en ligne
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [rejecting, setRejecting] = useState<number | null>(null);
  const [rejectText, setRejectText] = useState("");
  const [busy, setBusy] = useState<number | "dedupe" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const dupMode = selected === DUPLICATE;
  const highlightOn = selected !== "";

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

  // Options du menu : catégories présentes ayant au moins une ligne repérable, avec leur nombre.
  const options = useMemo(() => {
    const counts = new Map<string, number>();
    let total = 0;
    for (const a of anomalies) {
      if (rowsOf(a).length === 0) continue;
      counts.set(a.category, (counts.get(a.category) ?? 0) + 1);
      total += 1;
    }
    const list = [...counts.entries()]
      .map(([value, count]) => ({ value, label: `${categoryLabel(value)} (${count})` }))
      .sort((x, y) => x.label.localeCompare(y.label, "fr"));
    return { list, total };
  }, [anomalies]);

  // Carte « ligne → marquage », construite une seule fois par sélection / statuts.
  const marks = useMemo(() => {
    const map = new Map<number, Mark>();
    if (!selected) return map;
    for (const a of anomalies) {
      if (selected !== ALL && a.category !== selected) continue;
      const status = statusOf(a);
      for (const idx of rowsOf(a)) {
        let mark = map.get(idx);
        if (!mark) {
          mark = { status, duplicate: false, cells: new Map(), explanations: [], own: [] };
          map.set(idx, mark);
        }
        mark.status = stronger(mark.status, status);
        if (a.category === DUPLICATE) mark.duplicate = true;
        if (a.column_name) {
          const prev = mark.cells.get(a.column_name);
          mark.cells.set(a.column_name, prev ? stronger(prev, status) : status);
        }
        if (a.row_index === idx) mark.own.push(a);
        if (mark.explanations.length < 3 && !mark.explanations.includes(a.explanation)) {
          mark.explanations.push(a.explanation);
        }
      }
    }
    return map;
  }, [anomalies, selected]);

  const affected = useMemo(() => [...marks.keys()].sort((a, b) => a - b), [marks]);
  const affectedKey = affected.slice(0, MAX_ROWS).join(",");
  const visibleInPreview = useMemo(() => {
    const shown = new Set(baseRows.map((r) => r.row_index));
    return affected.filter((i) => shown.has(i)).length;
  }, [affected, baseRows]);
  const statusCounts = useMemo(() => {
    const counts: Record<AnomalyStatus, number> = { pending: 0, approved: 0, rejected: 0, ignored: 0 };
    for (const mark of marks.values()) counts[mark.status] += 1;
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

  function changeSelection(value: string) {
    setSelected(value);
    setRejecting(null);
    setNotice(null);
    setActionError(null);
  }

  /** Enregistre la même décision pour toutes les anomalies en attente de la ligne. */
  async function decide(idx: number, mark: Mark, decision: "approve" | "reject" | "ignore", justification?: string) {
    const targets = mark.own.filter((a) => statusOf(a) === "pending");
    if (targets.length === 0) return;
    setBusy(idx);
    setActionError(null);
    setNotice(null);
    try {
      for (const a of targets) {
        const value = a.column_name ? drafts[draftKey(idx, a.column_name)]?.trim() : undefined;
        await createDecision(analysisId, {
          anomaly_id: a.id,
          decision,
          comment: justification,
          corrected_value: decision === "approve" && value ? value : undefined,
          decided_by: "agent_humain",
          apply_to_column: false,
        });
      }
      setDrafts((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(next)) if (key.startsWith(`${idx}|`)) delete next[key];
        return next;
      });
      setRejecting(null);
      setRejectText("");
      setNotice(`Ligne ${idx + 1} : ${targets.length} anomalie(s) ${DECISION_LABEL[decision]}.`);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de la décision.");
    } finally {
      setBusy(null);
    }
  }

  async function undoRow(idx: number, mark: Mark) {
    const decided = mark.own.filter((a) => statusOf(a) !== "pending");
    if (decided.length === 0) return;
    setBusy(idx);
    setActionError(null);
    setNotice(null);
    try {
      for (const a of decided) await undoDecision(analysisId, a.id);
      setNotice(`Ligne ${idx + 1} : décision annulée, de nouveau en attente.`);
      await onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Échec de l’annulation.");
    } finally {
      setBusy(null);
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
      setBusy(null);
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
      setBusy(null);
    }
  }

  const totalDupRows = dups ? dups.total_to_remove + dups.total_groups : 0;
  const colCount = columns.length + (highlightOn ? 3 : 2);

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
            {options.total > 0 ? <option value={ALL}>Toutes les anomalies ({options.total})</option> : null}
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
                  Lignes concernées : <strong className="tabular-nums">{affected.length}</strong>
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
            {STATUS_PRIORITY.map((s) => (
              <li key={s} className="inline-flex items-center gap-2">
                <span className={`h-3 w-3 rounded-sm ${STATUS_STYLE[s].swatch}`} aria-hidden="true" />
                {STATUS_STYLE[s].legend}
                <span className="tabular-nums">({statusCounts[s]})</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {(onlyAffected && highlightOn) || (dupMode && (loading || totalDupRows > 0)) ? (
        <p className="flex items-center gap-2 text-body-sm tabular-nums text-on-surface-variant">
          {loading ? <Spinner /> : null}
          {loading
            ? "Chargement des lignes…"
            : dupMode
              ? totalDupRows > 0
                ? `Affichage de ${rows.length} ligne(s) sur ${totalDupRows}${
                    totalDupRows > rows.length ? ` (limité aux ${MAX_ROWS} premières)` : ""
                  }, groupe par groupe.`
                : ""
              : `Affichage de ${rows.length} ligne(s) sur ${affected.length}${
                  affected.length > MAX_ROWS ? ` (limité aux ${MAX_ROWS} premières)` : ""
                }.`}
        </p>
      ) : null}
      {fetchError ? <p className="text-body-sm text-danger">{fetchError}</p> : null}
      {notice ? (
        <p role="status" className="flex items-center gap-2 text-body-sm text-success">
          <Icon name="checkCircle" className="h-4 w-4" />
          {notice}
        </p>
      ) : null}
      {actionError ? (
        <p role="alert" className="text-body-sm text-danger">
          {actionError}
        </p>
      ) : null}

      <div className="max-h-[36rem] overflow-auto rounded-tile border border-outline-variant">
        <table className="w-full border-collapse text-left">
          <thead className="sticky top-0 z-10 border-b border-outline-variant bg-surface-low">
            <tr>
              <th scope="col" className="w-10 px-2 py-3">
                <span className="sr-only">Signalement</span>
              </th>
              <th scope="col" className="whitespace-nowrap px-3 py-3 text-label-sm uppercase text-on-surface-variant">
                N°
              </th>
              {highlightOn ? (
                <th scope="col" className="whitespace-nowrap px-3 py-3 text-label-sm uppercase text-on-surface-variant">
                  Statut
                </th>
              ) : null}
              {columns.map((col) => (
                <th key={col} scope="col" className="whitespace-nowrap px-4 py-3 text-label-sm uppercase text-on-surface-variant">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const { row_index: idx, values } = row;
              const dupRow = dupMode && "first_row" in row ? row : null;
              const found = highlightOn ? marks.get(idx) : undefined;
              // En mode doublons, toute ligne affichée fait partie d'un groupe.
              const mark: Mark | undefined =
                found ?? (dupRow ? { status: "pending", duplicate: true, cells: new Map(), explanations: [], own: [] } : undefined);
              const style = mark ? STATUS_STYLE[mark.status] : null;
              const flashing = flashRow === idx;

              const pendingOwn = mark ? mark.own.filter((a) => statusOf(a) === "pending") : [];
              const decidedOwn = mark ? mark.own.filter((a) => statusOf(a) !== "pending") : [];
              // Colonnes éditables : « missing » = la cellule vide devient un champ ; sinon valeur corrigée optionnelle.
              const editable = new Map<string, "missing" | "value">();
              if (!dupMode) {
                for (const a of pendingOwn) {
                  if (!a.column_name || !columns.includes(a.column_name)) continue;
                  if (a.category === "missing" || editable.get(a.column_name) !== "missing") {
                    editable.set(a.column_name, a.category === "missing" ? "missing" : "value");
                  }
                }
              }
              const missingEmpty = [...editable.entries()].some(
                ([col, kind]) => kind === "missing" && !(drafts[draftKey(idx, col)] ?? "").trim(),
              );
              const rowBusy = busy === idx;

              return (
                <tr
                  key={idx}
                  id={`dataset-row-${idx}`}
                  title={mark ? mark.explanations.map((t) => shortText(t)).join("\n") || undefined : undefined}
                  className={`border-t border-outline-variant align-top transition-colors duration-300 ${
                    style ? style.row : "hover:bg-surface-low"
                  } ${flashing ? "outline outline-2 outline-cta animate-pulse" : ""}`}
                >
                  <td className={`border-l-[3px] px-2 py-2.5 ${style ? style.edge : "border-l-transparent"}`}>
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
                          className={mark.status === "pending" ? "text-danger" : "text-on-surface-variant"}
                          role="img"
                          aria-label={`Anomalie — ${STATUS_STYLE[mark.status].label}`}
                        >
                          <Icon name="alert" className="h-4 w-4" />
                        </span>
                      )
                    ) : null}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-mono-sm tabular-nums text-on-surface-variant">
                    {idx + 1}
                  </td>
                  {highlightOn ? (
                    <td className="px-3 py-2">
                      {mark ? (
                        <div className="flex min-w-44 flex-col items-start gap-2">
                          <Badge tone={STATUS_STYLE[mark.status].tone}>{STATUS_STYLE[mark.status].label}</Badge>
                          {!dupMode && pendingOwn.length > 0 ? (
                            rejecting === idx ? (
                              <div className="flex flex-col gap-1.5">
                                <input
                                  autoFocus
                                  value={rejectText}
                                  onChange={(e) => setRejectText(e.target.value)}
                                  placeholder="Justification (obligatoire)"
                                  aria-label={`Justification du rejet, ligne ${idx + 1}`}
                                  className={smallInput}
                                />
                                <div className="flex gap-1.5">
                                  <button
                                    type="button"
                                    className={smallDanger}
                                    disabled={rowBusy || !rejectText.trim()}
                                    onClick={() => decide(idx, mark, "reject", rejectText.trim())}
                                  >
                                    Confirmer le rejet
                                  </button>
                                  <button type="button" className={smallSecondary} onClick={() => setRejecting(null)}>
                                    Annuler
                                  </button>
                                </div>
                              </div>
                            ) : (
                              <div className="flex flex-wrap gap-1.5">
                                <button
                                  type="button"
                                  className={smallPrimary}
                                  disabled={rowBusy || missingEmpty}
                                  title={missingEmpty ? "Saisissez d’abord la valeur manquante" : undefined}
                                  onClick={() => decide(idx, mark, "approve")}
                                >
                                  Valider
                                </button>
                                <button
                                  type="button"
                                  className={smallDanger}
                                  disabled={rowBusy}
                                  onClick={() => {
                                    setRejecting(idx);
                                    setRejectText("");
                                  }}
                                >
                                  Rejeter
                                </button>
                                <button
                                  type="button"
                                  className={smallSecondary}
                                  disabled={rowBusy}
                                  onClick={() => decide(idx, mark, "ignore")}
                                >
                                  Ignorer
                                </button>
                              </div>
                            )
                          ) : null}
                          {!dupMode && pendingOwn.length === 0 && decidedOwn.length > 0 ? (
                            <button
                              type="button"
                              className={smallSecondary}
                              disabled={rowBusy}
                              onClick={() => undoRow(idx, mark)}
                            >
                              <Icon name="rotateCcw" className="h-3.5 w-3.5" />
                              Annuler la décision
                            </button>
                          ) : null}
                          {rowBusy ? <Spinner /> : null}
                        </div>
                      ) : null}
                    </td>
                  ) : null}
                  {columns.map((col) => {
                    const value = values[col];
                    const cellStatus = mark?.cells.get(col);
                    const kind = editable.get(col);
                    const key = draftKey(idx, col);
                    return (
                      <td
                        key={col}
                        className={`whitespace-nowrap px-4 py-2.5 text-body-sm tabular-nums text-on-surface ${
                          cellStatus ? STATUS_STYLE[cellStatus].cell : ""
                        }`}
                      >
                        {kind === "missing" ? (
                          <input
                            value={drafts[key] ?? ""}
                            onChange={(e) => setDrafts((prev) => ({ ...prev, [key]: e.target.value }))}
                            placeholder="Valeur manquante"
                            aria-label={`Valeur manquante, ligne ${idx + 1}, colonne ${col}`}
                            className={smallInput}
                          />
                        ) : (
                          <>
                            {value == null ? (
                              <span className="font-mono text-mono-sm text-danger">manquant</span>
                            ) : (
                              String(value)
                            )}
                            {kind === "value" ? (
                              <input
                                value={drafts[key] ?? ""}
                                onChange={(e) => setDrafts((prev) => ({ ...prev, [key]: e.target.value }))}
                                placeholder="Valeur corrigée"
                                aria-label={`Valeur corrigée (optionnelle), ligne ${idx + 1}, colonne ${col}`}
                                className={`${smallInput} mt-1.5 block font-normal`}
                              />
                            ) : null}
                          </>
                        )}
                      </td>
                    );
                  })}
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
            disabled={dups.total_to_remove === 0 || busy === "dedupe"}
            onClick={dedupe}
          >
            <Icon name="copyMinus" className="h-4 w-4" />
            {dups.total_to_remove > 0 ? `Supprimer les doublons (${dups.total_to_remove})` : "Aucun doublon"}
          </button>
          {dups.can_undo ? (
            <button
              type="button"
              className={mediumSecondary}
              disabled={busy === "dedupe"}
              onClick={undoDedupe}
            >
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
        <a
          href={workingCopyDownloadUrl(analysisId)}
          className={`${mediumSecondary} shrink-0`}
        >
          <Icon name="fileDown" className="h-4 w-4" />
          Télécharger le fichier corrigé
        </a>
      </div>
    </SectionCard>
  );
}
