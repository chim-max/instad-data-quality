"""« Suggestion à vérifier » d'une carte : une seule réponse, certaine, pour la même cellule.

Rangée dans `extra["suggestion"]` :
- value : texte à mettre dans la cellule (ou formule à recopier dans Excel) ;
- basis : sur quoi repose la suggestion, en clair ;
- confidence : toujours « certaine » (une réponse moins sûre ne donne aucune suggestion) ;
- applicable : vrai si la valeur peut être reprise dans la copie corrigée ; faux pour une formule ou la ligne
  TOTAL (hors du tableau), à recopier à la main dans Excel ;
- kind : forme_majoritaire, valeur_calculee, formule_attendue, plage_total, somme_lignes, texte_nettoye,
  lecture_date, nombre_texte.

Rien n'est appliqué ici : l'agent humain reprend la valeur (ou non) et valide.
"""

from __future__ import annotations

from typing import Any

CONFIDENCE = "certaine"
KINDS = {"forme_majoritaire", "valeur_calculee", "formule_attendue", "plage_total", "somme_lignes",
         "texte_nettoye", "lecture_date", "nombre_texte"}


def make_suggestion(value: Any, basis: str, kind: str, applicable: bool = True) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"type de suggestion inconnu : {kind}")
    text = str(value).strip()
    if not text:
        raise ValueError("suggestion vide")
    return {"value": text, "basis": basis, "confidence": CONFIDENCE, "applicable": bool(applicable), "kind": kind}
