// Statuts des anomalies avec décisions par « cas » (une cellule = un cas, plusieurs détecteurs).
// Partagé par la section E (tableau) et la section F (liste) : une seule source de vérité.

import type { Tone } from "@/components/ui";
import type { Anomaly, AnomalyStatus, CaseDetector } from "@/lib/api";

/** Encore à traiter. */
const OPEN: ReadonlySet<AnomalyStatus> = new Set<AnomalyStatus>(["pending", "to_reevaluate"]);
/** Traitées (masquées par défaut dans la liste). « ignored » n'en fait pas partie : reste visible. */
const RESOLVED: ReadonlySet<AnomalyStatus> = new Set<AnomalyStatus>([
  "approved",
  "rejected",
  "resolved_by_correction",
  "value_confirmed",
  "resolved_row_deleted",
]);

export const statusOf = (a: { status?: AnomalyStatus }): AnomalyStatus => a.status ?? "pending";
export const isOpen = (s: AnomalyStatus) => OPEN.has(s);
export const isResolved = (s: AnomalyStatus) => RESOLVED.has(s);

export const STATUS_LABEL: Record<AnomalyStatus, string> = {
  pending: "En attente",
  to_reevaluate: "À réévaluer",
  ignored: "Ignoré",
  rejected: "Rejeté (faux positif)",
  approved: "Approuvé",
  resolved_by_correction: "Corrigé",
  value_confirmed: "Valeur confirmée",
  resolved_row_deleted: "Ligne supprimée",
  obsolete: "Obsolète",
};

export const STATUS_TONE: Record<AnomalyStatus, Tone> = {
  pending: "error",
  to_reevaluate: "cta",
  ignored: "warning",
  rejected: "neutral",
  approved: "success",
  resolved_by_correction: "success",
  value_confirmed: "success",
  resolved_row_deleted: "neutral",
  obsolete: "neutral",
};

/** Autres détecteurs du cas encore à décider (ouverts ou ignorés). */
export function openCaseSiblings(a: Anomaly): CaseDetector[] {
  return (a.case_detectors ?? []).filter((d) => isOpen(d.status) || d.status === "ignored");
}

/** Le cas contient-il une erreur certaine encore ouverte (confirmer exige alors une justification) ? */
export function caseHasOpenError(a: Anomaly): boolean {
  if (a.severity === "error" && (isOpen(statusOf(a)) || statusOf(a) === "ignored")) return true;
  return openCaseSiblings(a).some((d) => d.severity === "error");
}

/** Groupe d'affichage d'une ligne du tableau, du plus strict au moins strict. */
export type RowGroup = "error" | "verify" | "ignored" | "resolved" | "false_positive";
export const ROW_GROUP_ORDER: RowGroup[] = ["error", "verify", "ignored", "resolved", "false_positive"];

export function rowGroupOf(a: Anomaly): RowGroup {
  const s = statusOf(a);
  if (isOpen(s)) return a.severity === "error" ? "error" : "verify";
  if (s === "ignored") return "ignored";
  if (s === "rejected") return "false_positive";
  return "resolved";
}

/**
 * Filtre de statut commun à la page de résultats (section F) et à la page Validation.
 * Valider → Résolu, Rejeter → Rejeté, Ignorer → Ignoré : les trois quittent « En attente ».
 */
export type StatusGroup = "pending" | "resolved" | "rejected" | "ignored";
export type StatusFilter = StatusGroup | "all";

export const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: "pending", label: "En attente / à traiter" },
  { value: "resolved", label: "Résolus" },
  { value: "rejected", label: "Rejetés" },
  { value: "ignored", label: "Ignorés" },
  { value: "all", label: "Tous" },
];

export function statusGroupOf(s: AnomalyStatus): StatusGroup | null {
  if (isOpen(s)) return "pending";
  if (s === "ignored") return "ignored";
  if (s === "rejected") return "rejected";
  if (isResolved(s)) return "resolved";
  return null; // obsolète
}

export function matchesStatusFilter(s: AnomalyStatus, filter: StatusFilter): boolean {
  const group = statusGroupOf(s);
  return group !== null && (filter === "all" || group === filter);
}

/** Date d'une décision, au format français. */
export function formatDecisionDate(iso?: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
  } catch {
    return iso;
  }
}

/** Justification saisie, sans la ligne technique « corrected_value=… ». */
export function decisionJustification(comment?: string | null): string {
  if (!comment) return "";
  return comment
    .split("\n")
    .filter((line) => !line.startsWith("corrected_value="))
    .join("\n")
    .trim();
}
