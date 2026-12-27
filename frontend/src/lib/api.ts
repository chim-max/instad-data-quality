export type Severity = "error" | "to_verify";
export type ProposedAction = "correct" | "ignore" | "verify";

export interface Anomaly {
  id: string;
  analysis_id: string;
  category: string;
  severity: Severity;
  column_name?: string | null;
  row_index?: number | null;
  current_value?: string | null;
  explanation: string;
  proposed_action: ProposedAction;
  method?: string | null;
  extra?: Record<string, unknown> | null;
  /** Statut de validation humaine (dernière décision active et non obsolète). */
  status?: AnomalyStatus;
  /** Cas = cellule « ligne:colonne » (« ligne:* » pour une anomalie de ligne). */
  case_id?: string | null;
  /** Autres détecteurs signalant la même cellule (ou la même ligne). */
  case_detectors?: CaseDetector[];
  /** Anomalies de ligne (Isolation Forest, doublon) liées à toutes les cellules de la ligne. */
  row_detectors?: CaseDetector[];
  /** « Résolu via : Incohérence » quand le cas a été décidé depuis une autre catégorie. */
  resolved_via?: string | null;
  /** Une décision existait mais la valeur a changé depuis : de nouveau à traiter. */
  stale_decision?: boolean;
  /** Décision en vigueur (absente si en attente), lue en base : identique sur toutes les pages. */
  decided_at?: string | null;
  decided_by?: string | null;
  decision_comment?: string | null;
  /** Valeur de la cellule au moment de la décision (valeur corrigée si Valider avec correction). */
  decided_value?: string | null;
}

export interface CaseDetector {
  anomaly_id: string;
  category: string;
  severity: Severity;
  status: AnomalyStatus;
}

export type AnomalyStatus =
  | "pending"
  | "to_reevaluate"
  | "ignored"
  | "rejected"
  | "approved"
  | "resolved_by_correction"
  | "value_confirmed"
  | "resolved_row_deleted"
  | "obsolete";

export interface ColumnProfile {
  name: string;
  dtype: string;
  non_null: number;
  null_count: number;
  null_pct: number;
  unique_count: number;
  sample_values: string[];
}

export interface DatasetProfile {
  row_count: number;
  column_count: number;
  memory_bytes_approx: number;
  duplicate_row_count: number;
  duplicate_row_pct: number;
  columns: ColumnProfile[];
  missing_by_column: Record<string, number>;
}

export interface ScoreBreakdown {
  completeness: number;
  uniqueness: number;
  validity: number;
  coherence: number;
  outliers: number;
  total: number;
  weights: Record<string, number>;
  notes: Record<string, string>;
}

export interface SpssVariable {
  name: string;
  label?: string | null;
  type_label: string;
  spss_format?: string | null;
  value_labels: Record<string, string>;
  missing_values: string[];
}

export interface SpssDictionary {
  source_filename: string;
  row_count: number;
  column_count: number;
  variables: SpssVariable[];
  engine: string;
  notes: string[];
}

export interface AnalysisSummary {
  id: string;
  original_filename: string;
  sha256: string;
  file_size_bytes: number;
  status: string;
  row_count?: number | null;
  column_count?: number | null;
  quality_score?: number | null;
  created_at: string;
  anomaly_count: number;
  error_count: number;
  to_verify_count: number;
  /** Colonne identifiant détectée automatiquement (null = aucune). */
  id_column?: string | null;
  /** « nom » (nom évocateur), « unicité » (valeurs 100 % uniques) ou « choisie ». */
  id_column_reason?: string | null;
  /** Classeur multi-feuilles : une analyse par feuille (null = fichier analysé seul). */
  workbook_id?: string | null;
  sheet_index?: number | null;
  sheet_name?: string | null;
}

/**
 * Libellé d'une analyse : « classeur — feuille » pour une feuille de classeur multi-feuilles,
 * sinon le nom du fichier seul (fichiers uniques, CSV, SAV : affichage inchangé).
 */
export function analysisLabel(a: {
  original_filename: string;
  workbook_id?: string | null;
  sheet_name?: string | null;
}): string {
  return a.workbook_id && a.sheet_name ? `${a.original_filename} — ${a.sheet_name}` : a.original_filename;
}

export interface RulesProfileInfo {
  id: string;
  label: string;
  /** « auto » : détecté d'après les colonnes ; « choisi » : sélectionné à l'import. */
  mode: "auto" | "choisi";
  matched_columns: string[];
  /** Colonnes de détection du profil, et minimum pour une activation automatique (0 : inconnu). */
  profile_columns?: number;
  min_columns?: number;
  rules_applied: number;
  rules_broken: number;
}

export interface RulesProfileOption {
  id: string;
  label: string;
  description: string;
  activation_columns: string[];
  min_columns: number;
}

/** Comment le fichier a été lu : feuille, ligne d'en-tête, lignes écartées. */
export interface FileStructure {
  format: string;
  sheet_name?: string | null;
  /** « unique », « auto » (feuille recommandée) ou « choisie ». */
  sheet_mode?: string | null;
  sheets: { name: string; data_rows: number; columns: number }[];
  /** Numéro de ligne dans le fichier (1 = première). */
  header_row: number;
  /** « défaut », « détectée » ou « choisie ». */
  header_mode: string;
  header_confidence: string;
  title_rows: number;
  blank_rows: number;
  formula_rows: number;
  total_rows: number;
  dropped_columns: number;
  unnamed_columns: string[];
  rewritten: boolean;
  /** Excel : formules sans résultat enregistré (non comptées comme valeurs manquantes). */
  uncached_formulas?: number;
  /** Excel : contrôle des formules non fait (feuille trop grande). */
  formula_audit_skipped?: string | null;
}

/** « Structure du fichier à vérifier » : aucun niveau de qualité n'est annoncé dans ce cas. */
export interface StructureCheck {
  doubtful: boolean;
  reasons: string[];
}

export interface SheetInspection {
  name: string | null;
  header_row: number | null;
  header_confidence: string;
  columns: string[];
  data_rows: number | null;
  recommended: boolean;
  /** Faux : feuille vide ou sans tableau (marquée « non analysée »). */
  analysable?: boolean;
  reason?: string | null;
  /** Même contrôle que la section C pour cette feuille ; absent = pas de doute signalé. */
  structure_check?: StructureCheck | null;
  preview: { row: number; cells: (string | number | boolean | null)[] }[];
}

/** « en attente », « en cours », « analysée », « non analysée », « échec ». */
export type WorkbookSheetStatus = "en attente" | "en cours" | "analysée" | "non analysée" | "échec";

export interface WorkbookSheet {
  index: number;
  name: string;
  status: WorkbookSheetStatus;
  reason?: string | null;
  header_row?: number | null;
  analysis_id?: string | null;
  rows?: number | null;
  columns?: number | null;
  score?: number | null;
  pending_cases?: number | null;
}

/** Vue d'ensemble d'un classeur : une ligne par feuille, jamais de cellules additionnées entre feuilles. */
export interface Workbook {
  id: string;
  original_filename: string;
  sha256: string;
  file_size_bytes: number;
  created_at: string;
  /** « en cours » ou « terminé ». */
  status: string;
  original_preserved: boolean;
  sheets: WorkbookSheet[];
  done: number;
  total: number;
  total_rows: number;
  total_pending_cases: number;
  lowest_score?: number | null;
  lowest_score_sheet?: string | null;
}

export interface WorkbookCreated {
  workbook_id: string;
  sheets: WorkbookSheet[];
}

export interface FileInspection {
  format: string;
  sheets: SheetInspection[];
}

export interface AnalysisDetail extends AnalysisSummary {
  score?: ScoreBreakdown | null;
  profile?: DatasetProfile | null;
  preview: Record<string, unknown>[];
  columns: string[];
  anomalies: Anomaly[];
  has_spss_dictionary?: boolean;
  dictionary?: SpssDictionary | null;
  source_format?: string | null;
  /** Profil de règles métier appliqué (ex. « Cybersécurité ») ; null = aucun. */
  rules_profile?: RulesProfileInfo | null;
  /** Lecture du fichier ; absent pour les analyses antérieures et les fichiers SPSS. */
  structure?: FileStructure | null;
  structure_check?: StructureCheck | null;
}

export interface AnalysisCreateResponse {
  analysis: AnalysisDetail;
  message: string;
}

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api/v1";

/**
 * Message lisible tiré du champ `detail` d'une erreur de l'API :
 * texte simple, objet `{ code, message }` (refus d'un fichier, limites…) ou liste de
 * validation FastAPI. Jamais de JSON brut affiché à l'utilisateur.
 */
export function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail === "object") {
    if (Array.isArray(detail)) {
      const first = detail[0] as { msg?: unknown } | undefined;
      if (first && typeof first.msg === "string") return first.msg;
    } else {
      const message = (detail as { message?: unknown }).message;
      if (typeof message === "string" && message) return message;
    }
  }
  return fallback;
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text();
    let detail: unknown = null;
    try {
      detail = (JSON.parse(text) as { detail?: unknown }).detail;
    } catch {
      /* réponse non JSON */
    }
    throw new Error(errorMessage(detail, `Erreur API (${res.status})`));
  }
  return res.json() as Promise<T>;
}

export async function listAnalyses(): Promise<AnalysisSummary[]> {
  const res = await fetch(`${API_URL}/analyses`, { cache: "no-store" });
  return handle(res);
}

/** Profils de règles métier proposés à l'import. */
export async function listRulesProfiles(): Promise<RulesProfileOption[]> {
  const res = await fetch(`${API_URL}/analyses/rules-profiles`, { cache: "no-store" });
  return handle(res);
}

export async function getAnalysis(id: string): Promise<AnalysisDetail> {
  const res = await fetch(`${API_URL}/analyses/${id}`, { cache: "no-store" });
  return handle(res);
}

export async function getDictionary(id: string): Promise<SpssDictionary> {
  const res = await fetch(`${API_URL}/analyses/${id}/dictionary`, { cache: "no-store" });
  return handle(res);
}

export function dictionaryExportUrl(id: string, format: "csv" | "xlsx" = "csv"): string {
  return `${API_URL}/analyses/${id}/dictionary/export?format=${format}`;
}

export async function getAnomalies(
  id: string,
  params?: { category?: string; severity?: string },
): Promise<Anomaly[]> {
  const query = new URLSearchParams();
  if (params?.category) query.set("category", params.category);
  if (params?.severity) query.set("severity", params.severity);
  const qs = query.toString();
  const res = await fetch(`${API_URL}/analyses/${id}/anomalies${qs ? `?${qs}` : ""}`, {
    cache: "no-store",
  });
  return handle(res);
}

export interface DatasetRow {
  row_index: number;
  values: Record<string, unknown>;
}

export interface DatasetRowsOut {
  total_rows: number;
  requested: number;
  returned: number;
  limit: number;
  columns: string[];
  rows: DatasetRow[];
  /** Lignes retirées de la copie de travail (doublons supprimés). */
  deleted_rows?: number;
}

/** Lignes précises de la copie de travail (lecture seule, 200 maximum). */
export async function getRows(id: string, indices: number[], limit = 200): Promise<DatasetRowsOut> {
  const query = new URLSearchParams({ indices: indices.join(","), limit: String(limit) });
  const res = await fetch(`${API_URL}/analyses/${id}/rows?${query.toString()}`, { cache: "no-store" });
  return handle(res);
}

/** N premières lignes de la copie de travail corrigée (aperçu à jour après corrections). */
export async function getFirstRows(id: string, first = 30): Promise<DatasetRowsOut> {
  const res = await fetch(`${API_URL}/analyses/${id}/rows?first=${first}`, { cache: "no-store" });
  return handle(res);
}

export interface DuplicateRow extends DatasetRow {
  /** Première occurrence du groupe (0-based) : la ligne à conserver. */
  first_row: number;
  is_first: boolean;
}

export interface DuplicatesOut {
  total_groups: number;
  total_to_remove: number;
  returned: number;
  limit: number;
  columns: string[];
  rows: DuplicateRow[];
  can_undo: boolean;
}

/** Groupes de doublons encore présents dans la copie de travail (200 lignes maximum). */
export async function getDuplicates(id: string): Promise<DuplicatesOut> {
  const res = await fetch(`${API_URL}/analyses/${id}/duplicates`, { cache: "no-store" });
  return handle(res);
}

/** Supprime les doublons de la copie de travail (1re occurrence conservée). */
export async function removeDuplicates(id: string): Promise<{ removed: number; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${id}/duplicates/remove`, { method: "POST" });
  return handle(res);
}

/** Annule la dernière suppression de doublons. */
export async function undoRemoveDuplicates(id: string): Promise<{ restored: number; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${id}/duplicates/undo`, { method: "POST" });
  return handle(res);
}

/** Export de la copie de travail avec toutes les corrections (l'original reste intact). */
export function workingCopyDownloadUrl(id: string): string {
  return `${API_URL}/analyses/${id}/working-copy/download`;
}

/** Sans `idColumn`, le serveur détecte la colonne identifiant automatiquement. */
export async function createAnalysis(file: File, idColumn?: string): Promise<AnalysisCreateResponse> {
  const form = new FormData();
  form.append("file", file);
  if (idColumn) form.append("id_column", idColumn);
  const res = await fetch(`${API_URL}/analyses`, {
    method: "POST",
    body: form,
  });
  return handle(res);
}

/**
 * Même appel que `createAnalysis`, avec la progression de l'envoi (0 → 1) pour la barre de
 * progression ; `onUploaded` est appelé quand le fichier est reçu et que l'analyse commence.
 */
export function createAnalysisWithProgress(
  file: File,
  onProgress: (fraction: number) => void,
  onUploaded: () => void,
  /** « auto » (défaut), « aucun » ou l'id d'un profil de règles. */
  rulesProfile?: string,
  /** Lecture choisie : feuille du classeur, ligne d'en-tête (1 = première). */
  reading?: { sheetName?: string | null; headerRow?: number | null },
): Promise<AnalysisCreateResponse> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file);
    if (rulesProfile) form.append("rules_profile", rulesProfile);
    if (reading?.sheetName) form.append("sheet_name", reading.sheetName);
    if (reading?.headerRow) form.append("header_row", String(reading.headerRow));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}/analyses`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.upload.onload = () => onUploaded();
    xhr.onerror = () =>
      reject(new Error("Le service d’analyse est injoignable. Vérifiez que le backend est démarré."));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        body = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && body) {
        resolve(body as AnalysisCreateResponse);
        return;
      }
      const detail = (body as { detail?: unknown } | null)?.detail;
      reject(new Error(errorMessage(detail, "L’analyse a échoué.")));
    };
    xhr.send(form);
  });
}

/**
 * Classeur multi-feuilles : envoi avec progression, puis analyse des feuilles en tâche de fond
 * (suivre avec `getWorkbook(id, true)`). `headerRow` absent = ligne détectée.
 */
export function createWorkbookWithProgress(
  file: File,
  sheets: { name: string; headerRow?: number | null }[],
  onProgress: (fraction: number) => void,
  onUploaded: () => void,
  rulesProfile?: string,
): Promise<WorkbookCreated> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file);
    form.append(
      "sheets",
      JSON.stringify(sheets.map((s) => (s.headerRow ? { name: s.name, header_row: s.headerRow } : { name: s.name }))),
    );
    if (rulesProfile) form.append("rules_profile", rulesProfile);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}/workbooks`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.upload.onload = () => onUploaded();
    xhr.onerror = () =>
      reject(new Error("Le service d’analyse est injoignable. Vérifiez que le backend est démarré."));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        body = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && body) {
        resolve(body as WorkbookCreated);
        return;
      }
      const detail = (body as { detail?: unknown } | null)?.detail;
      reject(new Error(errorMessage(detail, "L’envoi du classeur a échoué.")));
    };
    xhr.send(form);
  });
}

/** `light` : suivi de progression (sans recalcul des scores ni des cas à traiter). */
export async function getWorkbook(id: string, light = false): Promise<Workbook> {
  const res = await fetch(`${API_URL}/workbooks/${id}${light ? "?light=true" : ""}`, { cache: "no-store" });
  return handle<Workbook>(res);
}

/** Relance une feuille en échec. */
export async function retryWorkbookSheet(id: string, index: number): Promise<Workbook> {
  const res = await fetch(`${API_URL}/workbooks/${id}/sheets/${index}/retry`, { method: "POST" });
  return handle<Workbook>(res);
}

/** Lecture seule avant l'analyse : feuilles, ligne d'en-tête détectée, aperçu brut (rien n'est enregistré). */
export async function inspectFile(file: File): Promise<FileInspection> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_URL}/analyses/inspect`, { method: "POST", body: form });
  return handle<FileInspection>(res);
}

/** Phrase décrivant la lecture du fichier (section A, page d'import). */
export function describeStructure(s: FileStructure): string {
  const parts: string[] = [];
  if (s.sheet_name) {
    const how = s.sheet_mode === "choisie" ? "choisie" : s.sheet_mode === "auto" ? "recommandée" : "unique";
    parts.push(`feuille « ${s.sheet_name} » (${how}${s.sheets.length > 1 ? ` parmi ${s.sheets.length}` : ""})`);
  }
  const header = s.header_mode === "choisie" ? "choisie" : s.header_mode === "détectée" ? "détectée" : "par défaut";
  parts.push(`en-têtes ligne ${s.header_row} (${header})`);
  const skipped: string[] = [];
  if (s.title_rows) skipped.push(`${s.title_rows} ligne(s) de titre`);
  if (s.blank_rows) skipped.push(`${s.blank_rows} ligne(s) vide(s)`);
  if (s.formula_rows) skipped.push(`${s.formula_rows} ligne(s) de formules sans données`);
  if (s.total_rows) skipped.push(s.total_rows === 1 ? "la ligne TOTAL" : `la ligne TOTAL et ${s.total_rows - 1} ligne(s) suivante(s)`);
  if (s.dropped_columns) skipped.push(`${s.dropped_columns} colonne(s) vide(s)`);
  let text = parts.join(" · ");
  if (skipped.length) text += ` · écartés : ${skipped.join(", ")}`;
  return text;
}

/** « Résumé des modifications » : Avant → Après de la copie de travail. */
export interface CategoryChanges {
  category: string;
  label: string;
  corrected: number;
  rows_deleted: number;
  confirmed: number;
  rejected: number;
  ignored: number;
  open: number;
}

/** Problème encore présent dans la copie de travail (catégorie + colonne). */
export interface RemainingIssue {
  category: string;
  label: string;
  column: string | null;
  count: number;
  severity: Severity;
}

/** Compteurs par cas (cellule ou carte « colonne entière »), calculés par le backend. */
export interface CaseCounts {
  pending: number;
  resolved: number;
  rejected: number;
  ignored: number;
  treated: number;
  total: number;
}

export interface ChangesSummary {
  /** Cas en attente / résolus / rejetés / ignorés : mêmes compteurs sur les deux pages. */
  cases: CaseCounts;
  /** Vide = plus rien à traiter : le fichier corrigé peut être téléchargé. */
  remaining: RemainingIssue[];
  remaining_total: number;
  ready: boolean;
  rows_before: number;
  rows_after: number;
  rows_removed: number;
  columns: number;
  cells_corrected: number;
  cells_by_column: Record<string, number>;
  by_category: CategoryChanges[];
  has_changes: boolean;
}

export async function getChanges(id: string): Promise<ChangesSummary> {
  const res = await fetch(`${API_URL}/analyses/${id}/changes`, { cache: "no-store" });
  return handle(res);
}

/** « Annuler toutes les corrections » : la copie de travail redevient le fichier importé. */
export async function resetCorrections(id: string): Promise<{ decisions: number; corrections: number; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${id}/corrections/reset`, { method: "POST" });
  return handle(res);
}

export async function checkHealth(): Promise<{ status: string; app: string; version: string }> {
  const res = await fetch(`${API_URL}/health`, { cache: "no-store" });
  return handle(res);
}

export async function checkIntegrity(
  id: string,
): Promise<{ analysis_id: string; original_preserved: boolean; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${id}/integrity`, { cache: "no-store" });
  return handle(res);
}

export interface Decision {
  id: string;
  analysis_id: string;
  anomaly_id?: string | null;
  decision: string;
  comment?: string | null;
  decided_by: string;
  created_at: string;
  cascaded_count?: number;
  /** Statut appliqué (resolved_by_correction, value_confirmed, …). */
  status?: AnomalyStatus | null;
  case_id?: string | null;
  action_id?: string | null;
  /** Catégorie depuis laquelle le cas a été décidé (« Résolu via »). */
  via_category?: string | null;
  /** false = décision annulée (undo) : ignorée. */
  active?: boolean;
}

export async function listDecisions(id: string): Promise<Decision[]> {
  const res = await fetch(`${API_URL}/analyses/${id}/decisions`, { cache: "no-store" });
  return handle(res);
}

export async function createDecision(
  analysisId: string,
  body: {
    anomaly_id: string;
    decision: "approve" | "ignore" | "reject";
    comment?: string;
    corrected_value?: string;
    decided_by?: string;
    apply_to_column?: boolean;
    also_apply?: string[];
  },
): Promise<Decision> {
  const res = await fetch(`${API_URL}/analyses/${analysisId}/decisions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handle(res);
}

export interface DecisionInput {
  anomaly_id: string;
  decision: "approve" | "ignore" | "reject";
  comment?: string;
  corrected_value?: string;
  decided_by?: string;
  apply_to_column?: boolean;
  /** Rejeter : autres anomalies de la même cellule à rejeter aussi (cases cochées). */
  also_apply?: string[];
  /** « Mettre à vide » : Valider en vidant la cellule. */
  clear_value?: boolean;
}

/** Score initial (import) et score actuel (copie de travail corrigée + décisions). */
export async function getScore(id: string): Promise<{ initial: ScoreBreakdown | null; current: ScoreBreakdown | null }> {
  const res = await fetch(`${API_URL}/analyses/${id}/score`, { cache: "no-store" });
  return handle(res);
}

/** Plusieurs décisions en une seule transaction (tout ou rien). */
export async function createDecisions(
  analysisId: string,
  decisions: DecisionInput[],
): Promise<{ recorded: number; action_ids: string[]; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${analysisId}/decisions/batch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decisions }),
  });
  return handle(res);
}

/** « Annuler la décision » d'un lot entier (actions renvoyées par `createDecisions`). */
export async function undoDecisionBatch(
  analysisId: string,
  actionIds: string[],
): Promise<{ reopened: number; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${analysisId}/decisions/batch/undo`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action_ids: actionIds }),
  });
  return handle(res);
}

/** « Annuler la décision » : l'anomalie repasse en attente. */
export async function undoDecision(analysisId: string, anomalyId: string): Promise<{ status: string }> {
  const res = await fetch(`${API_URL}/analyses/${analysisId}/decisions/${anomalyId}`, { method: "DELETE" });
  return handle(res);
}

export async function applyCorrections(
  analysisId: string,
): Promise<{ analysis_id: string; export_path: string; filename: string; message: string }> {
  const res = await fetch(`${API_URL}/analyses/${analysisId}/corrections/apply`, {
    method: "POST",
  });
  return handle(res);
}

export function reportUrl(id: string, format: "html" | "json" = "html"): string {
  return `${API_URL}/analyses/${id}/report?format=${format}`;
}

export function correctedDownloadUrl(id: string): string {
  return `${API_URL}/analyses/${id}/corrections/download`;
}

// ---------------------------------------------------------------------------
// Prétraitement (étape avant l'analyse) — miroir du schéma backend `StepResult`
// ---------------------------------------------------------------------------

export interface PreprocessingStep {
  session_id: string;
  filename: string;
  step: string;
  message: string;
  rows: number;
  columns: number;
  rows_before?: number | null;
  rows_after?: number | null;
  table_columns: string[];
  table: Record<string, unknown>[];
}

export type PreprocessingAction =
  | "size"
  | "duplicates"
  | "remove_duplicates"
  | "missing"
  | "remove_missing"
  | "clean_html"
  | "dates"
  | "reset";

// Méthode HTTP et chemin de chaque action (relatifs à /preprocessing/{id})
const PREPROCESSING_ROUTES: Record<PreprocessingAction, { method: "GET" | "POST"; path: string }> = {
  size: { method: "GET", path: "size" },
  duplicates: { method: "GET", path: "duplicates" },
  remove_duplicates: { method: "POST", path: "duplicates/remove" },
  missing: { method: "GET", path: "missing" },
  remove_missing: { method: "POST", path: "missing/remove" },
  clean_html: { method: "POST", path: "html/clean" },
  dates: { method: "GET", path: "dates" },
  reset: { method: "POST", path: "reset" },
};

/** Téléverse le fichier et ouvre une session de prétraitement (l'original n'est jamais modifié). */
export async function startPreprocessing(file: File): Promise<PreprocessingStep> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_URL}/preprocessing`, { method: "POST", body: form });
  return handle(res);
}

/** Exécute une étape de prétraitement sur la session. */
export async function runPreprocessingStep(
  sessionId: string,
  action: PreprocessingAction,
): Promise<PreprocessingStep> {
  const route = PREPROCESSING_ROUTES[action];
  const res = await fetch(`${API_URL}/preprocessing/${sessionId}/${route.path}`, {
    method: route.method,
    cache: "no-store",
  });
  return handle(res);
}

/** URL de téléchargement du CSV nettoyé (BOM UTF-8 pour Excel). */
export function cleanedDownloadUrl(sessionId: string): string {
  return `${API_URL}/preprocessing/${sessionId}/cleaned?bom=true`;
}

/** Récupère le CSV nettoyé sous forme de `File`, prêt à être envoyé à `createAnalysis`. */
export async function fetchCleanedFile(sessionId: string, originalName: string): Promise<File> {
  const res = await fetch(`${API_URL}/preprocessing/${sessionId}/cleaned`, { cache: "no-store" });
  if (!res.ok) {
    let detail: unknown = null;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* réponse non JSON */
    }
    throw new Error(errorMessage(detail, "Impossible de récupérer le fichier nettoyé."));
  }
  const blob = await res.blob();
  const base = originalName.replace(/\.[^.]+$/, "");
  return new File([blob], `${base}_nettoye.csv`, { type: "text/csv" });
}

export { API_URL };

// ---------------------------------------------------------------------------
// Comparaison avant / après
// ---------------------------------------------------------------------------
export interface ComparisonSide {
  score: number | null;
  rows: number;
  columns: number;
  total: number;
  errors: number;
  to_verify: number;
  remaining: number;
}

export interface ChangedCell {
  row_index: number;
  column: string;
  old_value: string | null;
  new_value: string | null;
  status: AnomalyStatus;
  kind: string;
  justification: string | null;
  changed_at: string | null;
}

export interface Comparison {
  analysis_id: string;
  original_filename: string;
  /** Classeur multi-feuilles : null pour un fichier analysé seul. */
  workbook_id?: string | null;
  sheet_name?: string | null;
  structure_check?: StructureCheck | null;
  sha256: string;
  /** Instantané reconstruit pour une analyse ancienne : « Avant » approximatif. */
  snapshot_approximate: boolean;
  /** Vue en direct : des cas restent à traiter. */
  live: boolean;
  outlier_note: string;
  summary: { before: ComparisonSide; after: ComparisonSide };
  score_dimensions: {
    key: string;
    label: string;
    /** Points maximum de la dimension (ex. 20 pour la validité). */
    weight?: number | null;
    before: number | null;
    after: number | null;
  }[];
  /** Cellules contrôlées / invalides de la dimension validité (null : contrôle inactif). */
  validity_cells?: {
    before: { invalid: number; checked: number } | null;
    after: { invalid: number; checked: number } | null;
  };
  by_type: { category: string; label: string; before: number; after: number; difference: number }[];
  changes: { cases: CaseCounts; cells_corrected: number; rows_removed: number; duplicates_removed: number };
  changed_cells: { total: number; offset: number; limit: number; items: ChangedCell[] };
}

export async function getComparison(id: string, cellsOffset = 0, cellsLimit = 50): Promise<Comparison> {
  const res = await fetch(
    `${API_URL}/analyses/${id}/comparison?cells_offset=${cellsOffset}&cells_limit=${cellsLimit}`,
    { cache: "no-store" },
  );
  return handle(res);
}

export const originalDownloadUrl = (id: string) => `${API_URL}/analyses/${id}/original`;
export const correctedFileUrl = (id: string) => `${API_URL}/analyses/${id}/corrected`;
export const comparisonReportUrl = (id: string) => `${API_URL}/analyses/${id}/comparison/report`;

/**
 * Télécharge un fichier servi en pièce jointe. Passe par fetch pour afficher une erreur
 * lisible (ex. 409 : original altéré) au lieu d'ouvrir une page d'erreur JSON.
 */
export async function downloadFile(url: string, fallbackName: string): Promise<string> {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    let detail: unknown = null;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* réponse non JSON */
    }
    throw new Error(errorMessage(detail, `Téléchargement impossible (${res.status}).`));
  }
  const disposition = res.headers.get("content-disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1];
  const plain = /filename="([^"]+)"/i.exec(disposition)?.[1];
  const name = encoded ? decodeURIComponent(encoded) : (plain ?? fallbackName);
  const blobUrl = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
  return name;
}
