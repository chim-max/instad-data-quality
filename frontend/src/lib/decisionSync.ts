// Synchronisation des décisions entre la page de résultats et la page Validation.
// Les décisions vivent uniquement dans le backend : après chaque décision, la page qui l'a
// prise prévient les autres onglets ouverts (BroadcastChannel) ; chaque page recharge aussi
// ses données quand elle redevient visible. Aucun statut n'est gardé en local.

import { useEffect, useRef } from "react";

const CHANNEL = "data-trust-decisions";

/** À appeler après une décision, une annulation ou une remise à zéro. */
export function notifyDecisionsChanged(analysisId: string): void {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage({ analysisId });
  channel.close();
}

/** Recharge (`refresh`) quand une autre page change les décisions ou que l'onglet redevient visible. */
export function useDecisionsSync(analysisId: string | null | undefined, refresh: () => void): void {
  const refreshRef = useRef(refresh);
  useEffect(() => {
    refreshRef.current = refresh;
  });

  useEffect(() => {
    if (!analysisId) return;
    const onVisible = () => {
      if (document.visibilityState === "visible") refreshRef.current();
    };
    document.addEventListener("visibilitychange", onVisible);
    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(CHANNEL);
      channel.onmessage = (event: MessageEvent<{ analysisId?: string }>) => {
        if (event.data?.analysisId === analysisId) refreshRef.current();
      };
    }
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      channel?.close();
    };
  }, [analysisId]);
}
