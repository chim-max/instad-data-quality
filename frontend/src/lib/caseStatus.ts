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
