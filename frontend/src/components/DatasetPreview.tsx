"use client";

import { useEffect, useMemo, useState } from "react";
import { Icon } from "@/components/icons";
import { SectionCard, Spinner, categoryLabel, selectClass } from "@/components/ui";
import { Anomaly, DatasetRow, getRows } from "@/lib/api";

/** Valeur spéciale du menu : toutes les catégories. */
const ALL = "__all__";
/** Nombre maximal de lignes affichées dans le tableau (performance). */
const MAX_ROWS = 200;

type Mark = {
  severity: "error" | "to_verify";
  duplicate: boolean;
  columns: Set<string>;
  explanations: string[];
};

/** Indices de lignes visés par une anomalie (groupe complet pour un doublon). */
function rowsOf(anomaly: Anomaly): number[] {
  const group = anomaly.extra?.group_indices;
  if (anomaly.category === "duplicate" && Array.isArray(group)) {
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
}: {
  analysisId: string;
  columns: string[];
  preview: Record<string, unknown>[];
  /** Liste complète des anomalies de l'analyse (non plafonnée). */
  anomalies: Anomaly[];
  /** Ligne à faire clignoter (clic sur une carte de la section F). */
  flashRow: number | null;
}) {
  const [selected, setSelected] = useState("");
  const [onlyAffected, setOnlyAffected] = useState(false);
  const [fetched, setFetched] = useState<DatasetRow[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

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

  // Carte « ligne → marquage », construite une seule fois par sélection.
  const marks = useMemo(() => {
    const map = new Map<number, Mark>();
    if (!selected) return map;
    for (const a of anomalies) {
      if (selected !== ALL && a.category !== selected) continue;
      for (const idx of rowsOf(a)) {
        let mark = map.get(idx);
        if (!mark) {
          mark = { severity: a.severity, duplicate: false, columns: new Set(), explanations: [] };
          map.set(idx, mark);
        }
        if (a.severity === "error") mark.severity = "error";
        if (a.category === "duplicate") mark.duplicate = true;
        if (a.column_name) mark.columns.add(a.column_name);
        if (mark.explanations.length < 3 && !mark.explanations.includes(a.explanation)) {
          mark.explanations.push(a.explanation);
        }
      }
    }
    return map;
  }, [anomalies, selected]);

  const affected = useMemo(() => [...marks.keys()].sort((a, b) => a - b), [marks]);
  const affectedKey = affected.slice(0, MAX_ROWS).join(",");
  const visibleInPreview = useMemo(
    () => affected.filter((i) => i < preview.length).length,
    [affected, preview.length],
  );

  // « Uniquement les lignes concernées » : on demande au backend les lignes hors aperçu.
  useEffect(() => {
    if (!onlyAffected || !affectedKey) {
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
  }, [analysisId, onlyAffected, affectedKey]);

  const rows: DatasetRow[] = useMemo(() => {
    if (onlyAffected && selected) return fetched ?? [];
    return preview.slice(0, MAX_ROWS).map((values, i) => ({ row_index: i, values }));
  }, [onlyAffected, selected, fetched, preview]);

  const highlightOn = selected !== "";
  const isAll = selected === ALL;

  return (
    <SectionCard
      id="section-e"
      title="E. Aperçu du dataset"
      action={
        <label className="flex items-center gap-2 text-label text-on-surface">
          <span>Mettre en évidence :</span>
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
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
        <div className="flex flex-col justify-between gap-3 rounded-tile border border-outline-variant bg-surface-low px-4 py-3 sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-body-sm text-on-surface">
            <span className="inline-flex items-center gap-2">
              <span className="h-3 w-3 rounded-sm bg-danger" aria-hidden="true" />
              Lignes concernées : <strong className="tabular-nums">{affected.length}</strong>
            </span>
            {isAll ? (
              <span className="inline-flex items-center gap-2">
                <span className="h-3 w-3 rounded-sm bg-warning" aria-hidden="true" />À vérifier (ambre) · Erreur
                certaine (rouge)
              </span>
            ) : null}
            {!onlyAffected ? (
              <span className="text-on-surface-variant tabular-nums">
                dont {visibleInPreview} dans l’aperçu ({preview.length} premières lignes)
              </span>
            ) : null}
          </div>
          <label className="flex items-center gap-2 text-body-sm text-on-surface">
            <input
              type="checkbox"
              className="accent-[#0b2e6b]"
              checked={onlyAffected}
              onChange={(e) => setOnlyAffected(e.target.checked)}
            />
            Afficher uniquement les lignes concernées
          </label>
        </div>
      ) : null}

      {onlyAffected && highlightOn ? (
        <p className="flex items-center gap-2 text-body-sm tabular-nums text-on-surface-variant">
          {loading ? <Spinner /> : null}
          {loading
            ? "Chargement des lignes concernées…"
            : `Affichage de ${rows.length} ligne(s) sur ${affected.length}${
                affected.length > MAX_ROWS ? ` (limité aux ${MAX_ROWS} premières)` : ""
              }.`}
        </p>
      ) : null}
      {fetchError ? <p className="text-body-sm text-danger">{fetchError}</p> : null}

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
              {columns.map((col) => (
                <th key={col} scope="col" className="whitespace-nowrap px-4 py-3 text-label-sm uppercase text-on-surface-variant">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ row_index: idx, values }) => {
              const mark = highlightOn ? marks.get(idx) : undefined;
              const amber = mark && isAll && mark.severity === "to_verify";
              const rowBg = mark ? (amber ? "bg-[#FEF6E0]" : "bg-[#FDECEC]") : "hover:bg-surface-low";
              const edge = mark ? (amber ? "border-l-[3px] border-l-warning" : "border-l-[3px] border-l-danger") : "border-l-[3px] border-l-transparent";
              const strongCell = amber ? "bg-[#FCE3A7] font-semibold" : "bg-[#F6C6C6] font-semibold text-on-danger-container";
              const flashing = flashRow === idx;
              return (
                <tr
                  key={idx}
                  id={`dataset-row-${idx}`}
                  title={mark ? mark.explanations.map((t) => shortText(t)).join("\n") : undefined}
                  className={`border-t border-outline-variant transition-colors duration-300 ${rowBg} ${
                    flashing ? "outline outline-2 outline-cta animate-pulse" : ""
                  }`}
                >
                  <td className={`px-2 py-2.5 ${edge}`}>
                    {mark ? (
                      mark.duplicate ? (
                        <span className="inline-flex rounded-full bg-danger-container px-1.5 py-0.5 text-label-sm text-on-danger-container">
                          Doublon
                        </span>
                      ) : (
                        <span
                          className={amber ? "text-warning" : "text-danger"}
                          role="img"
                          aria-label={amber ? "À vérifier" : "Erreur certaine"}
                        >
                          <Icon name="alert" className="h-4 w-4" />
                        </span>
                      )
                    ) : null}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-mono-sm tabular-nums text-on-surface-variant">
                    {idx + 1}
                  </td>
                  {columns.map((col) => {
                    const value = values[col];
                    const strong = mark && mark.columns.has(col);
                    return (
                      <td
                        key={col}
                        className={`whitespace-nowrap px-4 py-2.5 text-body-sm tabular-nums text-on-surface ${strong ? strongCell : ""}`}
                      >
                        {value == null ? (
                          <span className="font-mono text-mono-sm text-danger">manquant</span>
                        ) : (
                          String(value)
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
            {rows.length === 0 && !loading ? (
              <tr>
                <td colSpan={columns.length + 2} className="px-4 py-6 text-center text-body-sm text-on-surface-variant">
                  Aucune ligne à afficher.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <p className="text-body-sm text-on-surface-variant">
        {onlyAffected && highlightOn
          ? "Lignes lues dans la copie de travail (lecture seule) — l’original n’est jamais modifié."
          : "Aperçu des premières lignes de la copie de travail uniquement. Survolez une ligne en évidence pour voir l’anomalie."}
      </p>
    </SectionCard>
  );
}
