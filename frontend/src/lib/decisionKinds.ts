// Où se décide chaque type de problème.
// - Évidents : décidés en masse dans le tableau E (Supprimer / Confirmer / Ignorer, sans justification).
// - De jugement : décidés un par un dans la liste F (Rejeter exige une justification).
// Les décisions restent stockées une seule fois par cas côté serveur : E, F et Validation les lisent.

/** Catégories évidentes : action groupée dans E. */
export const OBVIOUS_CATEGORIES: ReadonlySet<string> = new Set(["duplicate", "missing", "html_tags", "invalid_date"]);

/** Cartes de synthèse des contrôles de format (Balises HTML, dates) : rattachées à E, pas à F. */
const OBVIOUS_SUMMARIES: ReadonlySet<string> = new Set(["format_summary"]);

export const isObviousCategory = (category: string): boolean => OBVIOUS_CATEGORIES.has(category);

/**
 * Catégories « valeur invalide » : la cellule se corrige en saisissant une valeur dans le
 * tableau E (ou en la vidant). Jamais confirmées telles quelles depuis E.
 */
export const VALUE_CATEGORIES: ReadonlySet<string> = new Set(["invalid_date", "html_tags"]);

/** Message affiché quand ✓ est cliqué sans valeur saisie. */
export const EMPTY_VALUE_MESSAGE = "Saisissez une valeur ou choisissez « Mettre à vide ».";

/** Vraie date du calendrier au format AAAA-MM-JJ (ex. 2025-02-30 refusée). */
export function isCalendarDate(text: string): boolean {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!m) return false;
  const [year, month, day] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
}

/**
 * Date saisie à la main, ramenée au format AAAA-MM-JJ ; null si ce n'est pas une vraie date.
 * Acceptés : AAAA-MM-JJ, AAAA/MM/JJ, AAAA.MM.JJ, et JJ/MM/AAAA, JJ-MM-AAAA, JJ.MM.AAAA (jour d'abord).
 */
export function toIsoDate(value: string): string | null {
  const text = value.trim();
  let m = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(text);
  let parts: [string, string, string] | null = m ? [m[1], m[2], m[3]] : null;
  if (!parts) {
    m = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(text);
    parts = m ? [m[3], m[2], m[1]] : null;
  }
  if (!parts) return null;
  const iso = `${parts[0]}-${parts[1].padStart(2, "0")}-${parts[2].padStart(2, "0")}`;
  return isCalendarDate(iso) ? iso : null;
}

/** Valeur envoyée au serveur : une date corrigée part toujours au format AAAA-MM-JJ. */
export function correctedValueToSend(category: string, value: string): string {
  if (category !== "invalid_date") return value;
  return toIsoDate(value) ?? value;
}

/** Erreur de la valeur saisie pour une catégorie « valeur invalide » (null = valeur acceptée). */
export function correctedValueError(category: string, value: string): string | null {
  const text = value.trim();
  if (!text) return EMPTY_VALUE_MESSAGE;
  if (category === "invalid_date" && !toIsoDate(text)) {
    return "Date invalide : saisissez une vraie date, par ex. 2025-03-14, 2025/03/14 ou 14/03/2025.";
  }
  if (category === "html_tags" && /<[^>]*>/.test(text)) {
    return "La valeur contient encore des balises HTML.";
  }
  return null;
}

/**
 * Catégories affichées dans la liste F : tout ce qui n'est pas évident
 * (atypiques IQR / Isolation Forest, incohérences et autres contrôles qui demandent un jugement).
 */
export const isJudgmentCategory = (category: string): boolean =>
  !OBVIOUS_CATEGORIES.has(category) && !OBVIOUS_SUMMARIES.has(category);
