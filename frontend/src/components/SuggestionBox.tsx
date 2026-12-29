"use client";

import { useState } from "react";
import { btnSecondary } from "@/components/ui";
import type { Suggestion } from "@/lib/suggestion";

/**
 * « Suggestion à vérifier » : rien n'est appliqué tant que l'agent ne reprend pas la valeur et ne valide pas.
 * Formule ou ligne TOTAL : à recopier à la main dans Excel (bouton de copie, jamais reprise dans la copie corrigée).
 */
export function SuggestionBox({
  suggestion,
  onUse,
  compact = false,
}: {
  suggestion: Suggestion;
  onUse?: (value: string) => void;
  compact?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const canUse = suggestion.applicable && onUse;

  async function copy() {
    try {
      await navigator.clipboard.writeText(suggestion.value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  if (compact) {
    return canUse ? (
      <button
        type="button"
        onClick={() => onUse(suggestion.value)}
        title={`Suggestion à vérifier — ${suggestion.basis}`}
        className="max-w-56 truncate text-left text-label-sm font-normal text-primary underline underline-offset-2 hover:opacity-80"
      >
        Suggestion à vérifier : {suggestion.value}
      </button>
    ) : null;
  }

  return (
    <div className="flex flex-col gap-2 rounded-tile border border-primary/30 bg-primary-container/40 p-3">
      <p className="text-label-sm uppercase text-primary">Suggestion à vérifier</p>
      <p className="break-all font-mono text-body-sm text-on-surface">{suggestion.value}</p>
      {suggestion.basis ? <p className="text-body-sm text-on-surface-variant">{suggestion.basis}</p> : null}
      <div className="flex flex-wrap gap-2">
        {canUse ? (
          <button type="button" className={btnSecondary} onClick={() => onUse(suggestion.value)}>
            Reprendre cette valeur
          </button>
        ) : null}
        {!suggestion.applicable ? (
          <button type="button" className={btnSecondary} onClick={() => void copy()}>
            {copied ? "Copié" : "Copier pour Excel"}
          </button>
        ) : null}
      </div>
      <p className="text-label-sm text-on-surface-variant">
        {suggestion.applicable
          ? "Rien n’est appliqué tant que vous ne validez pas."
          : "À recopier à la main dans Excel : n’est pas reprise dans la copie corrigée."}
      </p>
    </div>
  );
}
