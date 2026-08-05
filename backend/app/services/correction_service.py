"""Correction service — Phase 2 stub. Never auto-applies changes."""

from __future__ import annotations


class CorrectionService:
    """
    Corrections require explicit human validation.
    Phase 2 will generate a corrected copy under data/exports/ only after approval.
    """

    def apply_approved(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise NotImplementedError(
            "Les corrections automatiques ne sont pas disponibles en Phase 1. "
            "Aucune modification n'est appliquée sans validation humaine."
        )
