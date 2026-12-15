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

/** Erreur de la valeur saisie pour une catégorie « valeur invalide » (null = valeur acceptée). */
export function correctedValueError(category: string, value: string): string | null {
  const text = value.trim();
  if (!text) return EMPTY_VALUE_MESSAGE;
  if (category === "invalid_date" && !isCalendarDate(text)) {
    return "Date invalide : saisissez une vraie date au format AAAA-MM-JJ (ex. 2025-03-14).";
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
