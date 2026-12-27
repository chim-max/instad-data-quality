"""Pydantic schemas for API I/O."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


AnomalyStatus = Literal[
    "pending",
    "to_reevaluate",
    "ignored",
    "rejected",
    "approved",
    "resolved_by_correction",
    "value_confirmed",
    "resolved_row_deleted",
    "obsolete",
]


class CaseDetector(BaseModel):
    """Autre détecteur signalant la même cellule (ou la même ligne)."""

    anomaly_id: str
    category: str
    severity: str
    status: str


class AnomalyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    analysis_id: str
    category: str
    severity: Literal["error", "to_verify"]
    column_name: str | None = None
    row_index: int | None = None
    current_value: str | None = None
    explanation: str
    proposed_action: Literal["correct", "ignore", "verify"] = "verify"
    method: str | None = None
    extra: dict[str, Any] | None = None
    # Statut de validation humaine (dernière décision active, non obsolète)
    status: AnomalyStatus = "pending"
    # Cas = cellule « ligne:colonne » (« ligne:* » pour une anomalie de ligne)
    case_id: str | None = None
    # Autres détecteurs sur la même cellule (ou, pour une anomalie de ligne, sur la ligne)
    case_detectors: list[CaseDetector] = Field(default_factory=list)
    # Anomalies de ligne (Isolation Forest, doublon) liées à toutes les cellules de la ligne
    row_detectors: list[CaseDetector] = Field(default_factory=list)
    # Catégorie via laquelle le cas a été décidé, si différente (« Résolu via : Incohérence »)
    resolved_via: str | None = None
    # Une décision existait mais la valeur de la cellule a changé depuis : de nouveau à traiter
    stale_decision: bool = False
    # Décision en vigueur (absente si en attente) : date, auteur, justification et valeur
    # de la cellule au moment de la décision.
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_comment: str | None = None
    decided_value: str | None = None


class ScoreBreakdown(BaseModel):
    completeness: float
    uniqueness: float
    validity: float
    coherence: float
    outliers: float
    total: float
    weights: dict[str, float]
    notes: dict[str, str]
    # Cellules contrôlées / invalides de la dimension « validité » (absent des anciens scores).
    validity_cells: dict[str, int] | None = None


class ColumnProfile(BaseModel):
    name: str
    dtype: str
    non_null: int
    null_count: int
    null_pct: float
    unique_count: int
    sample_values: list[str] = Field(default_factory=list)


class DatasetProfile(BaseModel):
    row_count: int
    column_count: int
    memory_bytes_approx: int
    duplicate_row_count: int
    duplicate_row_pct: float
    columns: list[ColumnProfile]
    missing_by_column: dict[str, int]


class AnalysisSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    sha256: str
    file_size_bytes: int
    status: str
    row_count: int | None = None
    column_count: int | None = None
    quality_score: float | None = None
    created_at: datetime
    anomaly_count: int = 0
    error_count: int = 0
    to_verify_count: int = 0
    # Colonne identifiant détectée automatiquement (None = aucune) et méthode : « nom » / « unicité ».
    id_column: str | None = None
    id_column_reason: str | None = None
    # Feuille d'un classeur multi-feuilles (None pour un fichier simple).
    workbook_id: str | None = None
    sheet_index: int | None = None
    sheet_name: str | None = None


class SpssVariable(BaseModel):
    name: str
    label: str | None = None
    type_label: str
    spss_format: str | None = None
    value_labels: dict[str, str] = Field(default_factory=dict)
    missing_values: list[str] = Field(default_factory=list)


class SpssDictionary(BaseModel):
    source_filename: str
    row_count: int
    column_count: int
    variables: list[SpssVariable] = Field(default_factory=list)
    engine: str = "pyreadstat"
    notes: list[str] = Field(default_factory=list)


class RulesProfileInfo(BaseModel):
    """Profil de règles métier appliqué à une analyse (ex. « Cybersécurité »)."""

    id: str
    label: str
    mode: Literal["auto", "choisi"] = "auto"
    matched_columns: list[str] = Field(default_factory=list)
    # Colonnes de détection du profil, et minimum pour une activation automatique.
    profile_columns: int = 0
    min_columns: int = 0
    rules_applied: int = 0
    rules_broken: int = 0


class SheetSummary(BaseModel):
    name: str
    data_rows: int = 0
    columns: int = 0


class FileStructure(BaseModel):
    """Comment le fichier a été lu : feuille, ligne d'en-tête, lignes écartées."""

    format: str
    sheet_name: str | None = None
    # « unique » (une seule feuille), « auto » (feuille recommandée), « choisie » (par l'utilisateur)
    sheet_mode: str | None = None
    sheets: list[SheetSummary] = Field(default_factory=list)
    header_row: int = 1  # numéro de ligne dans le fichier (1 = première)
    header_mode: str = "défaut"  # « défaut », « détectée », « choisie »
    header_confidence: str = "haute"  # « haute » / « faible »
    title_rows: int = 0
    blank_rows: int = 0
    formula_rows: int = 0
    total_rows: int = 0
    dropped_columns: int = 0
    unnamed_columns: list[str] = Field(default_factory=list)
    rewritten: bool = False
    # Excel : formules sans résultat enregistré (fichier jamais recalculé), non comptées comme manquantes.
    uncached_formulas: int = 0
    # Excel : raison pour laquelle le contrôle des formules n'a pas été fait (feuille trop grande).
    formula_audit_skipped: str | None = None


class StructureCheck(BaseModel):
    """« Structure du fichier à vérifier » : aucun niveau de qualité n'est annoncé dans ce cas."""

    doubtful: bool = False
    reasons: list[str] = Field(default_factory=list)


class RawPreviewRow(BaseModel):
    row: int
    cells: list[Any] = Field(default_factory=list)


class SheetInspection(BaseModel):
    name: str | None = None
    header_row: int | None = None
    header_confidence: str = "haute"
    columns: list[str] = Field(default_factory=list)
    data_rows: int | None = None
    recommended: bool = False
    # Classeur : la feuille contient-elle un tableau ? Sinon, raison (« feuille vide »…).
    analysable: bool = True
    reason: str | None = None
    # Contrôle « Structure du fichier à vérifier » de la feuille (absent = pas de doute signalé).
    structure_check: StructureCheck | None = None
    preview: list[RawPreviewRow] = Field(default_factory=list)


class FileInspection(BaseModel):
    """Lecture seule avant l'analyse (rien n'est enregistré)."""

    format: str
    sheets: list[SheetInspection] = Field(default_factory=list)


class WorkbookSheetOut(BaseModel):
    index: int
    name: str
    # « en attente », « en cours », « analysée », « non analysée », « échec »
    status: str
    reason: str | None = None
    header_row: int | None = None
    analysis_id: str | None = None
    rows: int | None = None
    columns: int | None = None
    score: float | None = None
    pending_cases: int | None = None


class WorkbookOut(BaseModel):
    """Vue d'ensemble d'un classeur : une ligne par feuille (jamais de cellules additionnées)."""

    id: str
    original_filename: str
    sha256: str
    file_size_bytes: int
    created_at: datetime
    status: str
    original_preserved: bool
    sheets: list[WorkbookSheetOut] = Field(default_factory=list)
    done: int = 0
    total: int = 0
    total_rows: int = 0
    total_pending_cases: int = 0
    lowest_score: float | None = None
    lowest_score_sheet: str | None = None


class WorkbookCreated(BaseModel):
    workbook_id: str
    sheets: list[WorkbookSheetOut] = Field(default_factory=list)


class RulesProfileOption(BaseModel):
    """Profil proposé à l'import."""

    id: str
    label: str
    description: str = ""
    activation_columns: list[str] = Field(default_factory=list)
    min_columns: int = 1


class AnalysisDetail(AnalysisSummary):
    score: ScoreBreakdown | None = None
    profile: DatasetProfile | None = None
    preview: list[dict[str, Any]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    anomalies: list[AnomalyOut] = Field(default_factory=list)
    has_spss_dictionary: bool = False
    dictionary: SpssDictionary | None = None
    source_format: str | None = None
    # Profil de règles métier appliqué (None = aucun, comportement habituel).
    rules_profile: RulesProfileInfo | None = None
    # Lecture du fichier (feuille, en-tête) ; None pour les analyses antérieures et les .sav.
    structure: FileStructure | None = None
    structure_check: StructureCheck = Field(default_factory=StructureCheck)


class DatasetRow(BaseModel):
    row_index: int
    values: dict[str, Any] = Field(default_factory=dict)


class DatasetRowsOut(BaseModel):
    """Lignes précises de la copie de travail (lecture seule), pour la mise en évidence."""

    total_rows: int
    requested: int
    returned: int
    limit: int
    columns: list[str] = Field(default_factory=list)
    rows: list[DatasetRow] = Field(default_factory=list)
    # Lignes retirées de la copie de travail (doublons supprimés) — jamais renvoyées
    deleted_rows: int = 0


class DuplicateRow(DatasetRow):
    first_row: int  # première occurrence du groupe (0-based) : ligne à conserver
    is_first: bool


class DuplicatesOut(BaseModel):
    """Groupes de doublons encore présents dans la copie de travail (affichage plafonné)."""

    total_groups: int
    total_to_remove: int
    returned: int
    limit: int
    columns: list[str] = Field(default_factory=list)
    rows: list[DuplicateRow] = Field(default_factory=list)
    can_undo: bool = False


class CorrectionOut(BaseModel):
    """Entrée du journal des corrections de la copie de travail."""

    model_config = ConfigDict(from_attributes=True)

    seq: int
    anomaly_id: str | None = None
    kind: str
    row_index: int | None = None
    column_name: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    decision: str | None = None
    justification: str | None = None
    active: bool
    created_at: datetime
    case_id: str | None = None
    action_id: str | None = None
    # Journal d'audit : détecteurs fermés, nouvelles détections, réévaluations
    detectors_closed: list[str] = Field(default_factory=list)
    new_detections: list[str] = Field(default_factory=list)


class ScoreOut(BaseModel):
    """Score initial (à l'import) et score actuel (copie de travail + décisions)."""

    initial: ScoreBreakdown | None = None
    current: ScoreBreakdown | None = None


class AnalysisCreateResponse(BaseModel):
    analysis: AnalysisDetail
    message: str = "Analyse créée. Le fichier original a été conservé sans modification."


class DecisionCreate(BaseModel):
    anomaly_id: str
    decision: Literal["approve", "ignore", "reject"]
    comment: str | None = None
    corrected_value: str | None = None
    decided_by: str = "agent_humain"
    # Si True, même décision pour toutes les anomalies de ligne de la même colonne + catégorie.
    apply_to_column: bool = False
    # Rejeter : autres anomalies de la même cellule auxquelles appliquer aussi le rejet.
    # None = règle par défaut (les « à vérifier » oui, les erreurs certaines non).
    also_apply: list[str] | None = None
    # « Mettre à vide » : Valider en vidant la cellule (cellule d'une ligne uniquement).
    clear_value: bool = False


class DecisionBatch(BaseModel):
    """Décisions groupées (actions sur plusieurs lignes du tableau), 500 au plus."""

    decisions: list[DecisionCreate] = Field(min_length=1, max_length=500)


class DecisionBatchUndo(BaseModel):
    """Annulation d'un lot de décisions : les `action_ids` renvoyés par /decisions/batch."""

    action_ids: list[str] = Field(min_length=1, max_length=5000)


class DecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    analysis_id: str
    anomaly_id: str | None = None
    decision: str
    comment: str | None = None
    decided_by: str
    created_at: datetime
    cascaded_count: int = 0
    status: str | None = None
    case_id: str | None = None
    action_id: str | None = None
    via_category: str | None = None
    active: bool = True


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
