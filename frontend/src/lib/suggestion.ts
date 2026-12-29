import type { Anomaly } from "@/lib/api";

/** « Suggestion à vérifier » d'une carte : une seule réponse, certaine, pour la même cellule (jamais appliquée seule). */
export interface Suggestion {
  value: string;
  basis: string;
  confidence: "certaine";
  /** Faux : formule ou ligne TOTAL, à recopier à la main dans Excel (pas reprise dans la copie corrigée). */
  applicable: boolean;
  kind: string;
}

/** Suggestion de la carte ; ancienne analyse : seul le texte sans balises HTML est repris (toujours certain). */
export function suggestionOf(a: Pick<Anomaly, "category" | "extra">): Suggestion | null {
  const raw = a.extra?.suggestion as Partial<Suggestion> | undefined;
  if (raw && typeof raw.value === "string" && raw.value.trim() && raw.confidence === "certaine") {
    return {
      value: raw.value,
      basis: typeof raw.basis === "string" ? raw.basis : "",
      confidence: "certaine",
      applicable: raw.applicable !== false,
      kind: typeof raw.kind === "string" ? raw.kind : "",
    };
  }
  const legacy = a.extra?.suggested;
  if (a.category === "html_tags" && typeof legacy === "string" && legacy.trim()) {
    return { value: legacy, basis: "texte sans les balises HTML", confidence: "certaine", applicable: true, kind: "texte_nettoye" };
  }
  return null;
}
