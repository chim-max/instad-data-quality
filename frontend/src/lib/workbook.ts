import type { WorkbookSheet } from "@/lib/api";

/** Feuilles analysées (avec une page de résultats). */
export function analysedSheets(sheets: WorkbookSheet[]): WorkbookSheet[] {
  return sheets.filter((s) => s.status === "analysée" && s.analysis_id);
}

/**
 * Feuille à ouvrir après l'analyse d'un classeur : celle qui a le plus de cas à traiter
 * (une feuille de synthèse sans cas ne doit pas cacher les autres). À égalité, la première ;
 * sans comptage des cas (suivi léger), la première feuille analysée.
 */
export function sheetToOpen(sheets: WorkbookSheet[]): WorkbookSheet | undefined {
  const done = analysedSheets(sheets);
  let best = done[0];
  for (const s of done) {
    if ((s.pending_cases ?? 0) > (best.pending_cases ?? 0)) best = s;
  }
  return best;
}
