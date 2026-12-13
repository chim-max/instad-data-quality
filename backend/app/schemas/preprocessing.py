"""Schémas Pydantic du prétraitement (réponses destinées au frontend)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StepResult(BaseModel):
    """Résultat d'une étape de prétraitement."""

    session_id: str = Field(description="Identifiant de la session de prétraitement")
    filename: str = Field(description="Nom du fichier d'origine")
    step: str = Field(description="Étape exécutée (size, duplicates, remove_duplicates, ...)")
    message: str = Field(description="Message lisible pour l'agent")
    rows: int = Field(description="Nombre de lignes actuel")
    columns: int = Field(description="Nombre de colonnes actuel")
    rows_before: int | None = Field(default=None, description="Lignes avant l'étape (étapes de suppression)")
    rows_after: int | None = Field(default=None, description="Lignes après l'étape (étapes de suppression)")
    table_columns: list[str] = Field(default_factory=list, description="Colonnes du tableau renvoyé")
    table: list[dict[str, Any]] = Field(default_factory=list, description="Lignes à afficher (aperçu limité)")
