import Link from "next/link";
import { Icon } from "@/components/icons";

/** Parcours d'une analyse : Résultats → Comparaison → Validation (étape courante en évidence). */
export function FlowSteps({ analysisId, current }: { analysisId: string; current: "results" | "comparison" | "validation" }) {
  const steps = [
    { key: "results", label: "Résultats", href: `/analyses/${analysisId}` },
    { key: "comparison", label: "Comparaison", href: `/analyses/${analysisId}/comparaison` },
    { key: "validation", label: "Validation", href: `/validation?analysisId=${analysisId}` },
  ] as const;
  return (
    <nav aria-label="Étapes de l’analyse" className="flex flex-wrap items-center gap-2 text-label-sm">
      {steps.map((step, i) => (
        <span key={step.key} className="inline-flex items-center gap-2">
          {i > 0 ? <Icon name="chevronRight" className="h-4 w-4 text-on-surface-variant" /> : null}
          {step.key === current ? (
            <span aria-current="step" className="rounded-full bg-primary px-3 py-1 text-on-primary">
              {i + 1}. {step.label}
            </span>
          ) : (
            <Link href={step.href} className="rounded-full border border-outline-variant bg-surface-lowest px-3 py-1 text-on-surface hover:bg-surface-container">
              {i + 1}. {step.label}
            </Link>
          )}
        </span>
      ))}
    </nav>
  );
}
