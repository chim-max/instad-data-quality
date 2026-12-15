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
 * Catégories affichées dans la liste F : tout ce qui n'est pas évident
 * (atypiques IQR / Isolation Forest, incohérences et autres contrôles qui demandent un jugement).
 */
export const isJudgmentCategory = (category: string): boolean =>
  !OBVIOUS_CATEGORIES.has(category) && !OBVIOUS_SUMMARIES.has(category);
