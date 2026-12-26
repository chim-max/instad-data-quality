"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import { Badge, ErrorBlock, InfoBlock, btnPrimary, btnSecondary, cardClass, formatBytes } from "@/components/ui";
import {
  createAnalysisWithProgress,
  inspectFile,
  listRulesProfiles,
  type FileInspection,
  type RulesProfileOption,
  type SheetInspection,
} from "@/lib/api";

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

type Phase = "idle" | "inspect" | "upload" | "analyse" | "redirect";

/** Texte d'une cellule de l'aperçu brut. */
function cellText(value: string | number | boolean | null | undefined): string {
  return value == null ? "" : String(value);
}

/** Noms de colonnes d'une ligne de l'aperçu (cellules non vides). */
function headerNames(sheet: SheetInspection, row: number): string[] | null {
  const line = sheet.preview.find((r) => r.row === row);
  if (!line) return null;
  return line.cells.map(cellText).filter((v) => v.trim() !== "");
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
  // Profil de règles métier : « auto » = détecté d'après les colonnes du fichier.
  const [rulesProfile, setRulesProfile] = useState("auto");
  const [profiles, setProfiles] = useState<RulesProfileOption[]>([]);
  // Lecture du fichier (Excel ; CSV si demandé) : feuille et ligne d'en-tête confirmées avant l'analyse.
  const [checkCsvReading, setCheckCsvReading] = useState(false);
  const [inspection, setInspection] = useState<FileInspection | null>(null);
  const [sheetName, setSheetName] = useState<string | null>(null);
  const [headerInput, setHeaderInput] = useState("");

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
  }, []);

  useEffect(() => {
    listRulesProfiles()
      .then(setProfiles)
      .catch(() => setProfiles([])); // sans la liste, la détection automatique reste disponible
  }, []);

  const busy = phase !== "idle";
  const sheet: SheetInspection | null =
    inspection?.sheets.find((s) => s.name === sheetName) ?? inspection?.sheets[0] ?? null;
  const headerValue = Number(headerInput);
  const headerValid = Number.isInteger(headerValue) && headerValue >= 1;
  const headerChanged = sheet != null && headerValid && headerValue !== (sheet.header_row ?? 1);
  const chosenNames = sheet && headerValid ? headerNames(sheet, headerValue) : null;
  const headerEmpty = chosenNames != null && chosenNames.length === 0;

  function chooseSheet(name: string | null, from: FileInspection | null = inspection) {
    const next = from?.sheets.find((s) => s.name === name) ?? from?.sheets[0] ?? null;
    setSheetName(next?.name ?? null);
    setHeaderInput(String(next?.header_row ?? 1));
  }

  /** Dépôt d'un fichier : Excel (et CSV si demandé) → lecture à confirmer ; sinon analyse immédiate. */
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
    if (name.endsWith(".xlsx") || (name.endsWith(".csv") && checkCsvReading)) {
      setPhase("inspect");
      try {
        const result = await inspectFile(next);
        if (result.sheets.length === 0) throw new Error("Aucune feuille lisible dans ce fichier.");
        setInspection(result);
        chooseSheet(result.sheets.find((s) => s.recommended)?.name ?? result.sheets[0].name, result);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Lecture du fichier impossible.");
      } finally {
        setPhase("idle");
      }
      return;
    }
    await startAnalysis(next);
  }

  /** « Lancer l'analyse » après confirmation de la feuille et de la ligne d'en-tête. */
  async function confirmReading() {
    if (!file || !inspection || !sheet || !headerValid || headerEmpty) return;
    const isCsv = inspection.format === "csv";
    await startAnalysis(file, {
      sheetName: isCsv ? null : sheet.name,
      headerRow: isCsv ? (headerValue > 1 ? headerValue : null) : headerChanged ? headerValue : null,
    });
  }

  async function startAnalysis(next: File, reading?: { sheetName?: string | null; headerRow?: number | null }) {
    setError(null);
    setUploaded(0);
    setElapsed(0);
    setPhase("upload");
    const started = Date.now();
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    try {
      const result = await createAnalysisWithProgress(next, setUploaded, () => setPhase("analyse"), rulesProfile, reading);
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
      if (timer.current) clearInterval(timer.current);
    }
  }

  const step1: StepState = file && !inspection ? "done" : "current";
  const step2: StepState = phase === "upload" || phase === "analyse" ? "current" : phase === "redirect" ? "done" : "todo";
  const step3: StepState = phase === "redirect" ? "current" : "todo";
  const percent = Math.round(uploaded * 100);

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Déposez un fichier brut : l’analyse démarre automatiquement (doublons, valeurs manquantes, balises HTML, dates, cohérence, atypiques) puis vous arrivez sur les résultats. Tout se fait en local, sur une copie de travail."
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

        <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
          <label htmlFor="rules-profile" className="text-label text-on-surface">
            Profil de règles métier
          </label>
          <select
            id="rules-profile"
            value={rulesProfile}
            disabled={busy}
            onChange={(e) => setRulesProfile(e.target.value)}
            className="rounded-tile border border-outline-variant bg-surface px-3 py-2 text-body-sm text-on-surface"
          >
            <option value="auto">Automatique (d’après les colonnes du fichier)</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
            <option value="aucun">Aucun profil</option>
          </select>
          <span className="text-body-sm text-on-surface-variant">À choisir avant de déposer le fichier.</span>
        </div>
        <label className="flex items-center gap-2 text-body-sm text-on-surface">
          <input
            type="checkbox"
            className="accent-[#0b2e6b]"
            checked={checkCsvReading}
            disabled={busy}
            onChange={(e) => setCheckCsvReading(e.target.checked)}
          />
          CSV : vérifier la ligne d’en-tête avant l’analyse (par défaut : ligne 1). Les classeurs Excel sont
          toujours vérifiés.
        </label>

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
                Formats acceptés : CSV (.csv), Excel (.xlsx), SPSS (.sav) · Taille maximale : 50 Mo · L’analyse
                démarre dès le dépôt (Excel : après confirmation de la feuille et de la ligne d’en-tête).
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

        <InfoBlock>
          Le fichier original est conservé séparément et ne sera jamais modifié. La colonne identifiant
          (id, identifiant, id_menage…) est détectée automatiquement. Les fichiers SPSS gardent leur
          dictionnaire (libellés des variables et des codes). Un profil de règles métier (ex. journaux
          de sécurité) s’active automatiquement quand le fichier contient ses colonnes.
        </InfoBlock>
      </section>

      {phase === "inspect" ? (
        <section aria-live="polite" className={`${cardClass} text-body text-on-surface-variant`}>
          Lecture de la structure du fichier…
        </section>
      ) : null}

      {inspection && sheet && phase === "idle" ? (
        <section aria-labelledby="reading-title" className={`${cardClass} flex flex-col gap-4`}>
          <h2 id="reading-title" className="text-headline text-primary">
            Lecture du fichier
          </h2>
          {inspection.sheets.length > 1 ? (
            <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
              <label htmlFor="sheet-choice" className="text-label text-on-surface">
                Feuille à analyser
              </label>
              <select
                id="sheet-choice"
                value={sheet.name ?? ""}
                onChange={(e) => chooseSheet(e.target.value)}
                className="rounded-tile border border-outline-variant bg-surface px-3 py-2 text-body-sm text-on-surface"
              >
                {inspection.sheets.map((s) => (
                  <option key={s.name ?? ""} value={s.name ?? ""}>
                    {s.name} — {s.data_rows ?? 0} ligne(s) × {s.columns.length} colonne(s)
                    {s.recommended ? " (recommandée)" : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          <p role="status" className="rounded-tile border border-outline-variant bg-surface-low px-3 py-2 text-body text-on-surface">
            {!headerValid ? (
              "Saisissez un numéro de ligne (1 = première ligne)."
            ) : headerEmpty ? (
              <span className="text-danger">La ligne {headerValue} est vide : choisissez la ligne des noms de colonnes.</span>
            ) : (
              <>
                En-têtes {headerChanged || inspection.format === "csv" ? "choisis" : "détectés"} ligne{" "}
                <strong>{headerValue}</strong>
                {sheet.name ? <> (feuille « {sheet.name} »)</> : null}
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
              Ligne d’en-tête
            </label>
            <input
              id="header-row"
              type="number"
              min={1}
              step={1}
              value={headerInput}
              onChange={(e) => setHeaderInput(e.target.value)}
              aria-invalid={!headerValid || headerEmpty ? true : undefined}
              className="w-28 rounded-tile border border-outline-variant bg-surface px-3 py-2 text-body-sm text-on-surface"
            />
            <span className="text-body-sm text-on-surface-variant">
              Les lignes au-dessus (titres), les lignes vides, les lignes de formules sans données et la ligne TOTAL
              sont écartées. Le fichier original n’est pas modifié.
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
                          {cellText(cell)}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={!headerValid || headerEmpty}
              onClick={() => void confirmReading()}
            >
              Lancer l’analyse
            </button>
            <button
              type="button"
              className={btnSecondary}
              onClick={() => {
                setInspection(null);
                setFile(null);
              }}
            >
              Annuler
            </button>
          </div>
        </section>
      ) : null}

      {busy && phase !== "inspect" ? (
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
