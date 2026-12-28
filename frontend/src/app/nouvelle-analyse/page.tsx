"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import { Badge, ErrorBlock, InfoBlock, btnPrimary, btnSecondary, cardClass, formatBytes } from "@/components/ui";
import {
  createAnalysisWithProgress,
  createWorkbookWithProgress,
  getWorkbook,
  inspectFile,
  retryWorkbookSheet,
  type FileInspection,
  type SheetInspection,
  type Workbook,
} from "@/lib/api";
import { formatExcelDate } from "@/lib/format";
import { sheetToOpen } from "@/lib/workbook";

// Profil de règles métier : toujours détecté d'après les colonnes (paramètre serveur « auto »).
const RULES_PROFILE = "auto";

// Même limite que le serveur (MAX_UPLOAD_MB, 50 Mo par défaut) : refus immédiat côté navigateur.
const MAX_BYTES = 50 * 1024 * 1024;

/** Contrôles exécutés par l'analyse automatique (affichés pendant le calcul). */
const CHECKS = [
  "Empreinte SHA-256 et copie de travail (l’original n’est jamais modifié)",
  "Colonne identifiant détectée automatiquement",
  "Doublons et valeurs manquantes",
  "Balises HTML dans les textes",
  "Dates invalides ou aberrantes",
  "Cohérence, domaines SPSS et valeurs atypiques",
];

type Phase = "idle" | "inspect" | "upload" | "analyse" | "workbook" | "redirect";

// Même plafond que le serveur (MAX_SHEETS) pour un classeur analysé feuille par feuille.
const MAX_SHEETS = 20;
const FINISHED = new Set(["analysée", "non analysée", "échec"]);

/** Texte d'une cellule de l'aperçu brut ; Excel : dates ISO affichées jj/mm/aaaa (heure si non nulle). */
function cellText(value: string | number | boolean | null | undefined, excelDates = false): string {
  if (value == null) return "";
  return excelDates ? formatExcelDate(String(value)) : String(value);
}

/** Noms de colonnes d'une ligne de l'aperçu (cellules non vides). */
function headerNames(sheet: SheetInspection, row: number): string[] | null {
  const line = sheet.preview.find((r) => r.row === row);
  if (!line) return null;
  return line.cells.map((v) => cellText(v)).filter((v) => v.trim() !== "");
}

/** Clé d'une feuille dans les états (CSV : pas de nom). */
function keyOf(sheet: SheetInspection): string {
  return sheet.name ?? "";
}

/** Ligne d'en-tête saisie pour une feuille, comparée à celle détectée. */
function readingOf(sheet: SheetInspection, input: string | undefined) {
  const value = Number(input ?? String(sheet.header_row ?? 1));
  const valid = Number.isInteger(value) && value >= 1;
  const changed = valid && value !== (sheet.header_row ?? 1);
  const names = valid ? headerNames(sheet, value) : null;
  return { value, valid, changed, names, empty: names != null && names.length === 0 };
}

/** Lecture douteuse signalée par le serveur (même contrôle que la section C) ; champ absent = pas de doute. */
function isDoubtful(sheet: SheetInspection): boolean {
  return sheet.structure_check?.doubtful === true;
}

type StepState = "done" | "current" | "todo";

function StepItem({ n, label, state }: { n: number; label: string; state: StepState }) {
  const box =
    state === "current" ? "bg-primary-container border border-primary/20" : state === "done" ? "bg-surface-low" : "";
  const dot =
    state === "done"
      ? "bg-success text-white"
      : state === "current"
        ? "bg-primary text-on-primary"
        : "bg-surface-container text-on-surface-variant";
  const caption = state === "done" ? "text-success" : state === "current" ? "text-primary" : "text-on-surface-variant";
  return (
    <li aria-current={state === "current" ? "step" : undefined} className={`flex items-center gap-3 rounded-tile p-2 ${box}`}>
      <span className={`inline-flex h-8 w-8 items-center justify-center rounded-full text-label-sm tabular-nums ${dot}`}>
        {state === "done" ? <Icon name="check" className="h-4 w-4" /> : n}
      </span>
      <div className="flex flex-col">
        <span className={`text-label-sm uppercase ${caption}`}>
          Étape {n}
          {state === "current" ? " · En cours" : ""}
        </span>
        <span className={`text-label ${state === "todo" ? "text-on-surface-variant" : state === "current" ? "text-primary" : "text-on-surface"}`}>
          {label}
        </span>
      </div>
    </li>
  );
}

export default function NouvelleAnalysePage() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [uploaded, setUploaded] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  // Lecture du fichier (Excel ; CSV si demandé) : feuille et ligne d'en-tête confirmées avant l'analyse.
  // CSV déposé : en attente le temps de choisir s'il faut vérifier sa ligne d'en-tête.
  const [pendingCsv, setPendingCsv] = useState<File | null>(null);
  const [checkCsvReading, setCheckCsvReading] = useState(false);
  const [inspection, setInspection] = useState<FileInspection | null>(null);
  // Feuille affichée dans l'aperçu ; feuilles cochées et ligne d'en-tête saisie, par feuille.
  const [sheetName, setSheetName] = useState<string | null>(null);
  const [headers, setHeaders] = useState<Record<string, string>>({});
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  // Classeur en cours d'analyse (une analyse par feuille, en tâche de fond).
  const [workbook, setWorkbook] = useState<Workbook | null>(null);
  const [selectedNames, setSelectedNames] = useState<string[]>([]);
  const [retrying, setRetrying] = useState<number | null>(null);
  // Classeur : vue d'une ligne par défaut ; liste complète et aperçu sur demande.
  const [customize, setCustomize] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const poll = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollFailures = useRef(0);

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
    if (poll.current) clearTimeout(poll.current);
  }, []);

  const busy = phase !== "idle";
  const sheet: SheetInspection | null =
    inspection?.sheets.find((s) => s.name === sheetName) ?? inspection?.sheets[0] ?? null;
  const headerInput = sheet ? (headers[keyOf(sheet)] ?? String(sheet.header_row ?? 1)) : "";
  const {
    value: headerValue,
    valid: headerValid,
    changed: headerChanged,
    names: chosenNames,
    empty: headerEmpty,
  } = sheet ? readingOf(sheet, headerInput) : { value: 0, valid: false, changed: false, names: null, empty: false };
  const sheetAnalysable = sheet?.analysable !== false;

  // Classeur à plusieurs feuilles : liste à cocher (une analyse par feuille cochée).
  const multi = inspection != null && inspection.format !== "csv" && inspection.sheets.length > 1;
  const selected: SheetInspection[] = !inspection
    ? []
    : multi
      ? inspection.sheets.filter((s) => s.analysable !== false && checked[keyOf(s)])
      : sheet
        ? [sheet]
        : [];
  const invalidSelected = selected.filter((s) => {
    const r = readingOf(s, headers[keyOf(s)]);
    return !r.valid || r.empty;
  });
  const tooMany = selected.length > MAX_SHEETS;
  // Feuilles à signaler dans la vue d'une ligne : non analysables ou lecture douteuse.
  const toCheck = multi ? inspection.sheets.filter((s) => s.analysable === false || isDoubtful(s)) : [];
  const showDetails = !multi || customize || previewOpen;
  const canLaunch = selected.length > 0 && invalidSelected.length === 0 && !tooMany && (multi || sheetAnalysable);

  function chooseSheet(name: string | null, from: FileInspection | null = inspection) {
    const next = from?.sheets.find((s) => s.name === name) ?? from?.sheets[0] ?? null;
    setSheetName(next?.name ?? null);
  }

  function cancelReading() {
    setInspection(null);
    setFile(null);
    setCustomize(false);
    setPreviewOpen(false);
  }

  function setHeaderInput(value: string) {
    if (!sheet) return;
    setHeaders((prev) => ({ ...prev, [keyOf(sheet)]: value }));
  }

  /** Dépôt d'un fichier : Excel → lecture à confirmer ; CSV → choix de vérifier l'en-tête ; SPSS → analyse. */
  async function acceptFile(next: File | null) {
    if (!next || busy) return;
    const name = next.name.toLowerCase();
    if (!name.endsWith(".csv") && !name.endsWith(".xlsx") && !name.endsWith(".sav")) {
      setError("Formats acceptés uniquement : CSV (.csv), Excel (.xlsx) ou SPSS (.sav).");
      return;
    }
    if (next.size > MAX_BYTES) {
      setError("Le fichier dépasse la taille maximale autorisée (50 Mo).");
      return;
    }
    setError(null);
    setFile(next);
    setInspection(null);
    setPendingCsv(null);
    if (name.endsWith(".csv")) {
      setCheckCsvReading(false);
      setPendingCsv(next);
      return;
    }
    if (name.endsWith(".xlsx")) {
      await inspectReading(next);
      return;
    }
    await startAnalysis(next);
  }

  /** CSV en attente : lecture à confirmer si la case est cochée, sinon analyse avec la ligne 1 pour en-tête. */
  async function launchCsv() {
    const next = pendingCsv;
    if (!next || busy) return;
    setPendingCsv(null);
    if (checkCsvReading) await inspectReading(next);
    else await startAnalysis(next);
  }

  /** Lecture de la structure (feuilles, ligne d'en-tête) avant l'analyse. */
  async function inspectReading(next: File) {
    setPhase("inspect");
    try {
      const result = await inspectFile(next);
      if (result.sheets.length === 0) throw new Error("Aucune feuille lisible dans ce fichier.");
      setInspection(result);
      setHeaders({});
      setCustomize(false);
      setPreviewOpen(false);
      // Toutes les feuilles analysables sont cochées ; les feuilles vides ou sans tableau ne le sont pas.
      setChecked(Object.fromEntries(result.sheets.map((s) => [keyOf(s), s.analysable !== false])));
      chooseSheet(result.sheets.find((s) => s.recommended)?.name ?? result.sheets[0].name, result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lecture du fichier impossible.");
    } finally {
      setPhase("idle");
    }
  }

  /**
   * « Lancer l'analyse » après confirmation de la lecture. Une seule feuille : analyse habituelle ;
   * plusieurs feuilles cochées : un classeur, une analyse par feuille.
   */
  async function confirmReading() {
    if (!file || !inspection || !canLaunch) return;
    const isCsv = inspection.format === "csv";
    if (selected.length === 1) {
      const only = selected[0];
      const r = readingOf(only, headers[keyOf(only)]);
      await startAnalysis(file, {
        sheetName: isCsv ? null : only.name,
        headerRow: isCsv ? (r.value > 1 ? r.value : null) : r.changed ? r.value : null,
      });
      return;
    }
    await startWorkbook(
      file,
      selected.map((s) => {
        const r = readingOf(s, headers[keyOf(s)]);
        return { name: s.name ?? "", headerRow: r.changed ? r.value : null };
      }),
    );
  }

  function startTimer() {
    setElapsed(0);
    const started = Date.now();
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
  }

  function stopTimer() {
    if (timer.current) clearInterval(timer.current);
  }

  /** Classeur : envoi, puis suivi feuille par feuille jusqu'à la fin. */
  async function startWorkbook(next: File, sheets: { name: string; headerRow: number | null }[]) {
    setError(null);
    setUploaded(0);
    setWorkbook(null);
    setSelectedNames(sheets.map((s) => s.name));
    setPhase("upload");
    startTimer();
    try {
      const created = await createWorkbookWithProgress(next, sheets, setUploaded, () => setPhase("analyse"), RULES_PROFILE);
      setPhase("workbook");
      pollFailures.current = 0;
      void follow(created.workbook_id, sheets.map((s) => s.name));
    } catch (err) {
      stopTimer();
      setError(err instanceof Error ? err.message : "L’envoi du classeur a échoué.");
      setPhase("idle");
    }
  }

  /** Relit l'avancement toutes les secondes ; à la fin, ouvre la première feuille analysée. */
  async function follow(id: string, names: string[]) {
    try {
      const wb = await getWorkbook(id, true);
      pollFailures.current = 0;
      setWorkbook(wb);
      const mine = wb.sheets.filter((s) => names.includes(s.name));
      const finished = wb.status === "terminé" && mine.every((s) => FINISHED.has(s.status));
      if (!finished) {
        poll.current = setTimeout(() => void follow(id, names), 1000);
        return;
      }
      stopTimer();
      // Vue complète (avec les cas à traiter) pour ouvrir la feuille qui a le plus de cas.
      let sheets = mine;
      try {
        const full = await getWorkbook(id);
        setWorkbook(full);
        sheets = full.sheets.filter((s) => names.includes(s.name));
      } catch {
        /* à défaut : la première feuille analysée */
      }
      const first = sheetToOpen(sheets);
      if (!first) {
        setError(
          `Aucune feuille n’a pu être analysée : ${mine.map((s) => `« ${s.name} » (${s.reason ?? s.status})`).join(", ")}.`,
        );
        if (!mine.some((s) => s.status === "échec")) setPhase("idle");
        return;
      }
      // Une feuille en échec : on reste ici pour pouvoir la relancer.
      if (mine.some((s) => s.status === "échec")) return;
      setPhase("redirect");
      router.push(`/analyses/${first.analysis_id}`);
    } catch (err) {
      pollFailures.current += 1;
      if (pollFailures.current >= 5) {
        stopTimer();
        setError(err instanceof Error ? err.message : "Suivi de l’analyse impossible.");
        return;
      }
      poll.current = setTimeout(() => void follow(id, names), 2000);
    }
  }

  async function retrySheet(index: number) {
    if (!workbook) return;
    setRetrying(index);
    setError(null);
    try {
      setWorkbook(await retryWorkbookSheet(workbook.id, index));
      startTimer();
      void follow(workbook.id, selectedNames);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Relance impossible.");
    } finally {
      setRetrying(null);
    }
  }

  async function startAnalysis(next: File, reading?: { sheetName?: string | null; headerRow?: number | null }) {
    setError(null);
    setUploaded(0);
    setPhase("upload");
    startTimer();
    try {
      const result = await createAnalysisWithProgress(next, setUploaded, () => setPhase("analyse"), RULES_PROFILE, reading);
      setPhase("redirect");
      // Fichier SPSS : on montre d'abord le dictionnaire conservé (libellés, codes).
      router.push(
        result.analysis.has_spss_dictionary
          ? `/analyses/${result.analysis.id}/dictionnaire`
          : `/analyses/${result.analysis.id}`,
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "L’analyse a échoué. Vérifiez le fichier et que le service local est démarré.",
      );
      setPhase("idle");
    } finally {
      stopTimer();
    }
  }

  const step1: StepState = file && !inspection ? "done" : "current";
  const step2: StepState =
    phase === "upload" || phase === "analyse" || phase === "workbook" ? "current" : phase === "redirect" ? "done" : "todo";
  // Suivi du classeur : feuilles cochées, dans l'ordre du fichier.
  const wbSheets = workbook ? workbook.sheets.filter((s) => selectedNames.includes(s.name)) : [];
  const wbDone = wbSheets.filter((s) => FINISHED.has(s.status)).length;
  const wbRunning = wbSheets.find((s) => s.status === "en cours");
  const wbRunningIndex = wbRunning ? wbSheets.indexOf(wbRunning) + 1 : null;
  const wbFinished = workbook?.status === "terminé" && wbSheets.length > 0 && wbDone === wbSheets.length;
  const wbFirst = sheetToOpen(wbSheets);
  const step3: StepState = phase === "redirect" ? "current" : "todo";
  const percent = Math.round(uploaded * 100);

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Déposez un fichier : l’analyse démarre automatiquement, en local, sur une copie de travail."
    >
      <nav aria-label="Étapes de l’analyse" className={`${cardClass} p-4`}>
        <ol className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StepItem n={1} label="Importer" state={step1} />
          <StepItem n={2} label="Analyser automatiquement" state={step2} />
          <StepItem n={3} label="Résultats" state={step3} />
        </ol>
      </nav>

      <section aria-labelledby="import-title" className={`${cardClass} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="import-title" className="text-headline text-primary">
            Importer un fichier
          </h2>
          {file ? (
            <Badge tone={error ? "error" : "success"} icon="fileCheck">
              {file.name} ({formatBytes(file.size)})
            </Badge>
          ) : null}
        </div>


        {/* Pendant l'envoi et l'analyse, pas de second dépôt possible : zone masquée. */}
        {busy && phase !== "inspect" ? null : (
        <label
          className={`flex flex-col items-center justify-between gap-4 rounded-card border-2 border-dashed p-6 transition-colors duration-150 sm:flex-row ${
            dragOver ? "border-cta bg-cta-soft" : "border-outline-variant bg-surface-low hover:border-primary"
          } ${busy ? "cursor-not-allowed opacity-70" : "cursor-pointer"}`}
          onDragOver={(e) => {
            e.preventDefault();
            if (!busy) setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            void acceptFile(e.dataTransfer.files?.[0] ?? null);
          }}
        >
          <div className="flex items-center gap-4 text-center sm:text-left">
            <span className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-primary-container text-primary">
              <Icon name="uploadCloud" className="h-6 w-6" />
            </span>
            <div className="flex flex-col gap-0.5">
              <span className="text-title text-on-surface">Glissez-déposez votre fichier ici ou parcourez</span>
              <span className="text-body-sm text-on-surface-variant">
                CSV, Excel (.xlsx) ou SPSS (.sav) · 50 Mo maximum.
              </span>
            </div>
          </div>
          <span className={`${btnSecondary} shrink-0`}>{file && !busy ? "Analyser un autre fichier" : "Choisir un fichier"}</span>
          <input
            type="file"
            accept=".csv,.xlsx,.sav,application/x-spss-sav"
            className="sr-only"
            disabled={busy}
            onChange={(e) => {
              void acceptFile(e.target.files?.[0] ?? null);
              e.target.value = ""; // permet de re-sélectionner le même fichier
            }}
          />
        </label>
        )}

        {pendingCsv && !busy ? (
          <div className="flex flex-col gap-3 rounded-tile border border-outline-variant bg-surface px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <label className="flex items-center gap-2 text-body-sm text-on-surface">
              <input
                type="checkbox"
                className="accent-[#0b2e6b]"
                checked={checkCsvReading}
                onChange={(e) => setCheckCsvReading(e.target.checked)}
              />
              CSV : vérifier la ligne d’en-tête avant l’analyse (sinon ligne 1).
            </label>
            <button type="button" className={`${btnPrimary} shrink-0`} onClick={() => void launchCsv()}>
              {checkCsvReading ? "Vérifier la lecture" : "Lancer l’analyse"}
            </button>
          </div>
        ) : null}

        <InfoBlock>
          L’original n’est jamais modifié. Colonne identifiant et profil de règles sont détectés
          automatiquement ; les fichiers SPSS gardent leur dictionnaire.
        </InfoBlock>
      </section>

      {phase === "inspect" ? (
        <section aria-live="polite" className={`${cardClass} text-body text-on-surface-variant`}>
          Lecture de la structure du fichier…
        </section>
      ) : null}

      {inspection && sheet && phase === "idle" ? (
        <section aria-labelledby="reading-title" className={`${cardClass} flex flex-col gap-4`}>
          <div className="flex flex-col gap-1">
            <h2 id="reading-title" className="text-headline text-primary">
              Étape 1 : lecture du fichier
            </h2>
            <p className="text-body-sm text-on-surface-variant">Lecture terminée. Aucune analyse n’a encore été faite.</p>
          </div>
          {multi ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p role="status" className="text-body text-on-surface">
                  <strong>{inspection.sheets.length} feuilles détectées</strong>
                  {selected.length === inspection.sheets.length
                    ? ", toutes seront analysées."
                    : `, ${selected.length} ${selected.length > 1 ? "seront analysées" : "sera analysée"}.`}
                </p>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={btnPrimary} disabled={!canLaunch} onClick={() => void confirmReading()}>
                    Lancer l’analyse
                  </button>
                  <button
                    type="button"
                    className={btnSecondary}
                    aria-expanded={customize}
                    onClick={() => setCustomize((v) => !v)}
                  >
                    {customize ? "Masquer le détail" : "Personnaliser"}
                  </button>
                  <button type="button" className={btnSecondary} onClick={cancelReading}>
                    Annuler
                  </button>
                </div>
              </div>
              {tooMany ? (
                <p className="text-body-sm text-danger">{MAX_SHEETS} feuilles au maximum par classeur : décochez-en.</p>
              ) : selected.length === 0 ? (
                <p className="text-body-sm text-danger">Cochez au moins une feuille.</p>
              ) : invalidSelected.length > 0 ? (
                <p className="text-body-sm text-danger">
                  Ligne d’en-tête à corriger : {invalidSelected.map((s) => s.name).join(", ")}.
                </p>
              ) : null}

              {!customize && toCheck.length > 0 ? (
                <div className="flex flex-col gap-2 rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container">
                  <p className="font-medium">
                    {toCheck.length} feuille{toCheck.length > 1 ? "s" : ""} à vérifier :{" "}
                    {toCheck.map((s) => s.name).join(", ")}
                  </p>
                  <ul className="flex flex-col gap-1">
                    {toCheck.map((s) => {
                      const k = keyOf(s);
                      const ok = s.analysable !== false;
                      return (
                        <li key={k} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                          {ok ? (
                            <label className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                className="accent-[#0b2e6b]"
                                checked={Boolean(checked[k])}
                                onChange={(e) => setChecked((prev) => ({ ...prev, [k]: e.target.checked }))}
                              />
                              <span className="font-medium">{s.name}</span>
                            </label>
                          ) : (
                            <span className="font-medium">{s.name}</span>
                          )}
                          <span>
                            {ok
                              ? `${s.structure_check?.reasons[0] ?? "structure à vérifier"} ${checked[k] ? "Sera analysée." : "Ne sera pas analysée."}`
                              : `Non analysée : ${s.reason ?? "aucun tableau détecté"}.`}
                          </span>
                          {ok ? (
                            <button
                              type="button"
                              className="text-primary underline underline-offset-2"
                              onClick={() => {
                                chooseSheet(s.name);
                                setPreviewOpen(true);
                              }}
                            >
                              Vérifier l’en-tête
                            </button>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : null}

              {customize ? (
                <ul aria-label="Feuilles à analyser" className="flex flex-col divide-y divide-outline-variant rounded-tile border border-outline-variant">
                  {inspection.sheets.map((s) => {
                    const k = keyOf(s);
                    const ok = s.analysable !== false;
                    const doubtful = ok && isDoubtful(s);
                    const focused = keyOf(sheet) === k;
                    const r = readingOf(s, headers[k]);
                    return (
                      <li key={k} className={`flex items-center gap-3 px-3 py-1.5 text-body-sm ${focused ? "bg-primary-container" : ""}`}>
                        <label className={`flex min-w-0 flex-1 items-center gap-2 ${ok ? "text-on-surface" : "text-on-surface-variant"}`}>
                          <input
                            type="checkbox"
                            className="accent-[#0b2e6b]"
                            checked={ok && Boolean(checked[k])}
                            disabled={!ok}
                            onChange={(e) => setChecked((prev) => ({ ...prev, [k]: e.target.checked }))}
                          />
                          <Icon
                            name={!ok ? "x" : doubtful ? "alert" : "checkCircle"}
                            className={`h-4 w-4 shrink-0 ${!ok ? "text-on-surface-variant" : doubtful ? "text-warning" : "text-success"}`}
                          />
                          <span className="sr-only">{!ok ? "non analysable" : doubtful ? "à vérifier" : "lecture correcte"}</span>
                          <span className="truncate font-medium">{s.name}</span>
                          <span className="shrink-0 tabular-nums text-on-surface-variant">
                            {ok ? `${s.data_rows ?? 0} ligne(s)` : s.reason ?? "aucun tableau"}
                            {ok && r.changed ? ` · en-têtes ligne ${r.value}` : ""}
                            {s.recommended && selected.length <= 1 ? " · recommandée" : ""}
                          </span>
                        </label>
                        {ok ? (
                          <button
                            type="button"
                            className="shrink-0 text-primary underline underline-offset-2 disabled:no-underline disabled:opacity-60"
                            disabled={focused}
                            aria-pressed={focused}
                            onClick={() => chooseSheet(s.name)}
                          >
                            {focused ? "Aperçu affiché" : "Aperçu"}
                          </button>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              ) : null}
            </>
          ) : null}

          {showDetails ? (
          <>
          {multi ? (
            <h3 className="text-title text-on-surface">Feuille « {sheet.name} »</h3>
          ) : null}
          {multi && isDoubtful(sheet) ? (
            <ul role="note" className="list-inside list-disc rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container">
              {(sheet.structure_check?.reasons ?? []).map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          ) : null}
          {!sheetAnalysable ? (
            <p role="note" className="rounded-tile border border-outline-variant bg-surface-low px-3 py-2 text-body-sm text-on-surface-variant">
              Feuille « {sheet.name} » non analysée : {sheet.reason ?? "aucun tableau détecté"}.
            </p>
          ) : null}

          <p role="status" className="rounded-tile border border-outline-variant bg-surface-low px-3 py-2 text-body text-on-surface">
            {!headerValid ? (
              "Saisissez un numéro de ligne (1 = première ligne)."
            ) : headerEmpty ? (
              <span className="text-danger">La ligne {headerValue} est vide : choisissez la ligne des noms de colonnes.</span>
            ) : (
              <>
                En-têtes{" "}
                {headerChanged || inspection.format === "csv" ? "choisis" : "détectés"} ligne{" "}
                <strong>{headerValue}</strong>
                {sheet.name && !multi ? <> (feuille « {sheet.name} »)</> : null}
                {chosenNames
                  ? ` : ${chosenNames.slice(0, 6).join(", ")}${chosenNames.length > 6 ? ", …" : ""}`
                  : " (hors de l’aperçu ci-dessous)"}
                {!headerChanged && sheet.data_rows != null
                  ? ` — ${sheet.data_rows} ligne(s) de données.`
                  : " — le nombre de lignes sera calculé à l’analyse."}
              </>
            )}
          </p>
          {!headerChanged && sheet.header_confidence === "faible" && inspection.format !== "csv" ? (
            <p role="note" className="rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container">
              ⚠ Ligne d’en-tête incertaine : vérifiez l’aperçu et corrigez le numéro si besoin.
            </p>
          ) : null}

          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
            <label htmlFor="header-row" className="text-label text-on-surface">
              Ligne d’en-tête{multi ? ` (feuille « ${sheet.name} »)` : ""}
            </label>
            <input
              id="header-row"
              type="number"
              min={1}
              step={1}
              value={headerInput}
              disabled={!sheetAnalysable}
              onChange={(e) => setHeaderInput(e.target.value)}
              aria-invalid={!headerValid || headerEmpty ? true : undefined}
              className="w-28 rounded-tile border border-outline-variant bg-surface px-3 py-2 text-body-sm text-on-surface"
            />
            <span className="text-body-sm text-on-surface-variant">
              Titres, lignes vides, lignes de formules sans données et ligne TOTAL sont écartés.
            </span>
          </div>

          <div className="max-h-80 overflow-auto rounded-tile border border-outline-variant">
            <table className="w-full border-collapse text-left text-body-sm">
              <caption className="sr-only">Aperçu des premières lignes du fichier</caption>
              <tbody>
                {sheet.preview.map((line) => {
                  const isHeader = headerValid && line.row === headerValue;
                  const above = headerValid && line.row < headerValue;
                  return (
                    <tr
                      key={line.row}
                      className={`border-t border-outline-variant ${
                        isHeader ? "bg-cta-soft font-medium text-on-cta-soft" : above ? "text-on-surface-variant opacity-60" : ""
                      }`}
                    >
                      <th scope="row" className="whitespace-nowrap px-2 py-1 font-mono text-mono-sm tabular-nums text-on-surface-variant">
                        {line.row}
                        {isHeader ? " · en-têtes" : ""}
                      </th>
                      {line.cells.map((cell, i) => (
                        <td key={i} className="max-w-48 truncate whitespace-nowrap px-2 py-1">
                          {cellText(cell, inspection.format !== "csv")}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          </>
          ) : null}

          {multi ? null : (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={!canLaunch}
              onClick={() => void confirmReading()}
            >
              Lancer l’analyse
            </button>
            <button type="button" className={btnSecondary} onClick={cancelReading}>
              Annuler
            </button>
          </div>
          )}
        </section>
      ) : null}

      {phase === "workbook" || (phase === "redirect" && workbook) ? (
        <section aria-labelledby="wb-progress-title" aria-live="polite" className={`${cardClass} flex flex-col gap-4`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="wb-progress-title" className="text-headline text-primary">
              {phase === "redirect"
                ? "Analyse terminée — ouverture des résultats…"
                : wbFinished
                  ? "Analyse du classeur terminée"
                  : wbRunning && wbRunningIndex
                    ? `Feuille ${wbRunningIndex}/${wbSheets.length} : ${wbRunning.name}…`
                    : "Analyse du classeur en attente…"}
            </h2>
            <span className="text-body-sm tabular-nums text-on-surface-variant">{elapsed} s</span>
          </div>
          <div
            role="progressbar"
            aria-label="Progression du classeur"
            aria-valuemin={0}
            aria-valuemax={selectedNames.length}
            aria-valuenow={wbDone}
            aria-valuetext={`${wbDone} feuille(s) sur ${selectedNames.length}`}
            className="h-2.5 w-full overflow-hidden rounded-full bg-surface-container"
          >
            <div
              className={`h-full rounded-full transition-[width] duration-300 ${wbFinished ? "bg-success" : "bg-cta"}`}
              style={{ width: `${Math.max(Math.round((wbDone / Math.max(selectedNames.length, 1)) * 100), 3)}%` }}
            />
          </div>
          <ul className="flex flex-col gap-1">
            {wbSheets.map((s) => (
              <li key={s.index} className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface">
                <Icon
                  name={s.status === "analysée" ? "checkCircle" : "listChecks"}
                  className={`h-4 w-4 shrink-0 ${
                    s.status === "analysée" ? "text-success" : s.status === "échec" ? "text-danger" : "text-on-surface-variant"
                  }`}
                />
                <span className="font-medium">{s.name}</span>
                <span className={s.status === "échec" ? "text-danger" : "text-on-surface-variant"}>
                  — {s.status}
                  {s.reason && s.status !== "analysée" ? ` : ${s.reason}` : ""}
                </span>
                {s.status === "échec" ? (
                  <button
                    type="button"
                    className={btnSecondary}
                    disabled={retrying != null}
                    onClick={() => void retrySheet(s.index)}
                  >
                    {retrying === s.index ? "Relance…" : "Relancer la feuille"}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
          {wbFinished && phase === "workbook" && wbFirst ? (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={btnPrimary}
                onClick={() => {
                  setPhase("redirect");
                  router.push(`/analyses/${wbFirst.analysis_id}`);
                }}
              >
                Ouvrir les résultats
              </button>
            </div>
          ) : null}
          {wbFinished && phase === "workbook" && !wbFirst ? (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={btnSecondary}
                onClick={() => {
                  setPhase("idle");
                  setWorkbook(null);
                }}
              >
                Revenir à la lecture du fichier
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      {busy && phase !== "inspect" && phase !== "workbook" && !(phase === "redirect" && workbook) ? (
        <section aria-labelledby="progress-title" aria-live="polite" className={`${cardClass} flex flex-col gap-4`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="progress-title" className="text-headline text-primary">
              {phase === "upload"
                ? "Envoi du fichier…"
                : phase === "analyse"
                  ? "Analyse en cours…"
                  : "Analyse terminée — ouverture des résultats…"}
            </h2>
            <span className="text-body-sm tabular-nums text-on-surface-variant">{elapsed} s</span>
          </div>
          <div
            role="progressbar"
            aria-label="Progression de l’analyse"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={phase === "upload" ? percent : undefined}
            aria-valuetext={phase === "upload" ? `Envoi ${percent} %` : phase === "analyse" ? "Analyse en cours" : "Terminé"}
            className="h-2.5 w-full overflow-hidden rounded-full bg-surface-container"
          >
            <div
              className={`h-full rounded-full transition-[width] duration-300 ${
                phase === "analyse" ? "animate-pulse bg-cta" : phase === "redirect" ? "bg-success" : "bg-primary"
              }`}
              style={{ width: phase === "upload" ? `${Math.max(percent, 3)}%` : "100%" }}
            />
          </div>
          <p className="text-body-sm tabular-nums text-on-surface-variant">
            {phase === "upload"
              ? `Envoi : ${percent} %`
              : phase === "analyse"
                ? "Le serveur calcule le profil, le score et détecte les anomalies (quelques secondes pour 100 000 lignes)."
                : "Redirection vers la page de résultats."}
          </p>
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {CHECKS.map((label) => (
              <li key={label} className="flex items-start gap-2 text-body-sm text-on-surface">
                <Icon
                  name={phase === "redirect" ? "checkCircle" : "listChecks"}
                  className={`mt-0.5 h-4 w-4 shrink-0 ${phase === "redirect" ? "text-success" : "text-on-surface-variant"}`}
                />
                {label}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {error ? <ErrorBlock message={error} /> : null}
    </AppShell>
  );
}
