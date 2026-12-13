"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { Icon, IconName } from "@/components/icons";
import {
  Badge,
  ErrorBlock,
  InfoBlock,
  Spinner,
  btnCta,
  btnSecondary,
  cardClass,
  fieldLabel,
  formatBytes,
  inputClass,
  linkText,
} from "@/components/ui";
import {
  cleanedDownloadUrl,
  createAnalysis,
  fetchCleanedFile,
  PreprocessingAction,
  PreprocessingStep,
  runPreprocessingStep,
  startPreprocessing,
} from "@/lib/api";

const MAX_BYTES = 20 * 1024 * 1024;
const PREVIEW_ROWS = 50;

// Boutons de prétraitement, dans l'ordre demandé par le mentor.
// `destructive` : l'étape modifie la copie de travail (jamais l'original).
const ACTIONS: {
  action: PreprocessingAction;
  label: string;
  icon: IconName;
  destructive?: boolean;
}[] = [
  { action: "size", label: "Afficher la taille", icon: "hardDrive" },
  { action: "duplicates", label: "Afficher les doublons", icon: "eye" },
  { action: "remove_duplicates", label: "Supprimer les doublons", icon: "copyMinus", destructive: true },
  { action: "missing", label: "Afficher les valeurs manquantes", icon: "eye" },
  { action: "remove_missing", label: "Supprimer les lignes incomplètes", icon: "eraser", destructive: true },
  { action: "clean_html", label: "Nettoyer les balises HTML", icon: "code", destructive: true },
  { action: "dates", label: "Détecter les dates aberrantes", icon: "calendarX" },
  { action: "reset", label: "Réinitialiser", icon: "rotateCcw" },
];

function isSpss(file: File) {
  return file.name.toLowerCase().endsWith(".sav");
}

function cellText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function nowTime(): string {
  return new Date().toLocaleTimeString("fr-FR");
}

type StepState = "done" | "current" | "todo";

function StepItem({ n, label, state }: { n: number; label: string; state: StepState }) {
  const box =
    state === "current"
      ? "bg-primary-container border border-primary/20"
      : state === "done"
        ? "bg-surface-low"
        : "";
  const dot =
    state === "done"
      ? "bg-success text-white"
      : state === "current"
        ? "bg-primary text-on-primary"
        : "bg-surface-container text-on-surface-variant";
  const caption =
    state === "done" ? "text-success" : state === "current" ? "text-primary" : "text-on-surface-variant";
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
  const [idColumn, setIdColumn] = useState("identifiant");
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // État du prétraitement
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [initialSize, setInitialSize] = useState<{ rows: number; columns: number } | null>(null);
  const [current, setCurrent] = useState<PreprocessingStep | null>(null);
  const [journal, setJournal] = useState<{ label: string; message: string; time: string }[]>([]);
  const [modified, setModified] = useState(false);

  // `busy` contient le libellé de l'opération en cours (null = rien en cours)
  const [busy, setBusy] = useState<string | null>(null);

  function resetAll() {
    setFile(null);
    setSessionId(null);
    setInitialSize(null);
    setCurrent(null);
    setJournal([]);
    setModified(false);
    setError(null);
  }

  async function acceptFile(next: File | null) {
    if (!next) return;
    const name = next.name.toLowerCase();
    if (!name.endsWith(".csv") && !name.endsWith(".xlsx") && !name.endsWith(".sav")) {
      setError("Formats acceptés uniquement : CSV (.csv), Excel (.xlsx) ou SPSS (.sav).");
      return;
    }
    if (next.size > MAX_BYTES) {
      setError("Le fichier dépasse la taille maximale autorisée (20 Mo).");
      return;
    }
    resetAll();
    setFile(next);

    // Les fichiers SPSS sautent le prétraitement pour conserver le dictionnaire (libellés, codes).
    if (isSpss(next)) return;

    setBusy("Chargement du fichier…");
    try {
      const step = await startPreprocessing(next);
      setSessionId(step.session_id);
      setInitialSize({ rows: step.rows, columns: step.columns });
      setCurrent(step);
      setJournal([{ label: "Fichier importé", message: step.message, time: nowTime() }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Le chargement du fichier a échoué.");
    } finally {
      setBusy(null);
    }
  }

  async function runStep(action: PreprocessingAction, label: string, destructive?: boolean) {
    if (!sessionId) return;
    setBusy(`${label}…`);
    setError(null);
    try {
      const step = await runPreprocessingStep(sessionId, action);
      setCurrent(step);
      setJournal((j) => [...j, { label, message: step.message, time: nowTime() }]);
      if (action === "reset") setModified(false);
      else if (destructive) setModified(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "L’étape a échoué.");
    } finally {
      setBusy(null);
    }
  }

  async function analyse(useCleaned: boolean) {
    if (!file) return;
    setBusy("Analyse en cours… conservation de l’original, profilage et détection des anomalies.");
    setError(null);
    try {
      const toSend = useCleaned && sessionId ? await fetchCleanedFile(sessionId, file.name) : file;
      const result = await createAnalysis(toSend, idColumn || "identifiant");
      router.push(
        result.analysis.has_spss_dictionary
          ? `/analyses/${result.analysis.id}/dictionnaire`
          : `/analyses/${result.analysis.id}`,
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "L’analyse a échoué. Vérifiez le fichier et que le service local est démarré.",
      );
      setBusy(null);
    }
  }

  const disabled = busy !== null;
  const previewRows = current?.table.slice(0, PREVIEW_ROWS) ?? [];
  const readyToAnalyse = Boolean(file && (sessionId || isSpss(file)));
  const removedRows = initialSize && current ? initialSize.rows - current.rows : 0;

  // Étapes affichées dans le stepper
  const step1: StepState = file ? "done" : "current";
  const step2: StepState = !file ? "todo" : sessionId ? "current" : isSpss(file) ? "done" : "todo";
  const step3: StepState = file && isSpss(file) ? "current" : "todo";

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Importez un fichier brut, appliquez les opérations de nettoyage puis lancez le calcul du score de qualité. Tout se fait en local, sur une copie de travail."
    >
      {/* Stepper */}
      <nav aria-label="Étapes de l’analyse" className={`${cardClass} p-4`}>
        <ol className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StepItem n={1} label="Importer" state={step1} />
          <StepItem n={2} label="Nettoyer" state={step2} />
          <StepItem n={3} label="Analyser" state={step3} />
        </ol>
      </nav>

      {/* 1. Dépôt du fichier */}
      <section aria-labelledby="step1-title" className={`${cardClass} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="step1-title" className="text-headline text-primary">
            1. Importer un fichier
          </h2>
          {file ? (
            <Badge tone="success" icon="fileCheck">
              {file.name} chargé ({formatBytes(file.size)})
            </Badge>
          ) : null}
        </div>

        <label
          className={`flex cursor-pointer flex-col items-center justify-between gap-4 rounded-card border-2 border-dashed p-6 transition-colors duration-150 sm:flex-row ${
            dragOver
              ? "border-cta bg-cta-soft"
              : "border-outline-variant bg-surface-low hover:border-primary"
          } ${disabled ? "cursor-not-allowed opacity-70" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            if (!disabled) void acceptFile(e.dataTransfer.files?.[0] ?? null);
          }}
        >
          <div className="flex items-center gap-4 text-center sm:text-left">
            <span className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-primary-container text-primary">
              <Icon name="uploadCloud" className="h-6 w-6" />
            </span>
            <div className="flex flex-col gap-0.5">
              <span className="text-title text-on-surface">Glissez-déposez votre fichier ici ou parcourez</span>
              <span className="text-body-sm text-on-surface-variant">
                Formats acceptés : CSV (.csv), Excel (.xlsx), SPSS (.sav) · Taille maximale : 20 Mo
              </span>
            </div>
          </div>
          <span className={`${btnSecondary} shrink-0`}>{file ? "Remplacer le fichier" : "Choisir un fichier"}</span>
          <input
            type="file"
            accept=".csv,.xlsx,.sav,application/x-spss-sav"
            className="sr-only"
            disabled={disabled}
            onChange={(e) => {
              void acceptFile(e.target.files?.[0] ?? null);
              e.target.value = ""; // permet de re-sélectionner le même fichier
            }}
          />
        </label>

        <InfoBlock>Le fichier original est conservé séparément et ne sera jamais modifié.</InfoBlock>

        {file && isSpss(file) ? (
          <InfoBlock tone="cta">
            Fichier SPSS : le prétraitement est ignoré afin de conserver le dictionnaire (libellés des
            variables et des codes). Vous pouvez lancer l’analyse directement.
          </InfoBlock>
        ) : null}
      </section>

      {/* 2. Prétraitement (CSV / Excel uniquement) */}
      {sessionId && current ? (
        <section aria-labelledby="step2-title" className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
          <div className={`${cardClass} flex flex-col gap-4 lg:col-span-8`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="step2-title" className="text-headline text-primary">
                2. Nettoyer les données
              </h2>
              <span className="inline-flex items-center gap-2 rounded-full bg-primary-container px-3 py-1.5 text-label-sm tabular-nums text-primary">
                <Icon name="arrowLeftRight" className="h-4 w-4" />
                Avant : {initialSize ? `${initialSize.rows} × ${initialSize.columns}` : "—"} → Après :{" "}
                {current.rows} × {current.columns}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface-variant">
              <span className="tabular-nums">
                Lignes retirées : <strong className="text-on-surface">{removedRows}</strong>
              </span>
              <span aria-hidden="true">·</span>
              {modified ? (
                <Badge tone="cta">Copie de travail modifiée</Badge>
              ) : (
                <Badge tone="neutral">Aucune modification</Badge>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {ACTIONS.map(({ action, label, icon, destructive }) => (
                <button
                  key={action}
                  type="button"
                  disabled={disabled}
                  onClick={() => void runStep(action, label, destructive)}
                  className={`inline-flex h-10 items-center gap-2 rounded-btn border px-3.5 text-label transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-60 ${
                    destructive
                      ? "border-cta/40 bg-cta-soft text-on-cta-soft hover:bg-cta/15"
                      : action === "reset"
                        ? "border-outline-variant bg-surface-lowest text-danger hover:bg-danger-container/40"
                        : "border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container"
                  }`}
                >
                  <Icon
                    name={icon}
                    className={`h-4 w-4 ${destructive || action === "reset" ? "" : "text-on-surface-variant"}`}
                  />
                  {label}
                </button>
              ))}
            </div>

            {/* Résultat de la dernière étape */}
            <div className="flex flex-col gap-1">
              <p className="text-body font-medium text-on-surface">{current.message}</p>
              {current.rows_before != null && current.rows_after != null ? (
                <p className="text-body-sm tabular-nums text-on-surface-variant">
                  Avant : {current.rows_before} lignes · Après : {current.rows_after} lignes
                </p>
              ) : null}
            </div>

            {previewRows.length > 0 ? (
              <div className="max-h-96 overflow-auto rounded-tile border border-outline-variant">
                <table className="w-full border-collapse text-left">
                  <thead className="sticky top-0 border-b border-outline-variant bg-surface-low">
                    <tr>
                      {current.table_columns.map((col) => (
                        <th key={col} scope="col" className="whitespace-nowrap px-4 py-3 text-label-sm uppercase text-on-surface-variant">
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {previewRows.map((row, i) => (
                      <tr key={i} className="border-t border-outline-variant hover:bg-surface-low">
                        {current.table_columns.map((col) => {
                          const text = cellText(row[col]);
                          return (
                            <td key={col} className="whitespace-nowrap px-4 py-2.5 text-body-sm tabular-nums text-on-surface">
                              {text === "" ? (
                                <span className="font-mono text-mono-sm text-danger">NULL</span>
                              ) : (
                                text
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-body-sm text-on-surface-variant">Aucune ligne à afficher.</p>
            )}
            {current.table.length > PREVIEW_ROWS ? (
              <p className="text-body-sm text-on-surface-variant">
                Aperçu limité aux {PREVIEW_ROWS} premières lignes.
              </p>
            ) : null}
          </div>

          {/* Journal des étapes */}
          <aside aria-labelledby="log-title" className={`${cardClass} flex flex-col gap-4 lg:col-span-4`}>
            <h3 id="log-title" className="text-title text-primary">
              Journal des opérations
            </h3>
            <ol className="flex flex-col gap-4 border-l-2 border-outline-variant pl-4">
              {journal.map((entry, i) => (
                <li key={i} className="flex flex-col gap-0.5">
                  <span className="text-label-sm tabular-nums text-on-surface-variant">
                    {i + 1}. {entry.time}
                  </span>
                  <span className="text-body font-medium text-on-surface">{entry.label}</span>
                  <span className="text-body-sm text-on-surface-variant">{entry.message}</span>
                </li>
              ))}
            </ol>
          </aside>
        </section>
      ) : null}

      {/* 3. Analyse */}
      {readyToAnalyse ? (
        <section aria-labelledby="step3-title" className={`${cardClass} flex flex-col gap-4`}>
          <div className="flex flex-col gap-1">
            <h2 id="step3-title" className="text-headline text-primary">
              {sessionId ? "3. Lancer l’analyse" : "2. Lancer l’analyse"}
            </h2>
            <p className="text-body text-on-surface-variant">
              {sessionId
                ? "Le fichier nettoyé est prêt pour le calcul du score qualité et la détection d’anomalies."
                : "Le fichier est prêt pour le calcul du score qualité et la détection d’anomalies."}
            </p>
          </div>

          <div className="max-w-md">
            <label htmlFor="id-column" className={fieldLabel}>
              Colonne identifiant (optionnel)
            </label>
            <input
              id="id-column"
              value={idColumn}
              onChange={(e) => setIdColumn(e.target.value)}
              className={inputClass}
              placeholder="identifiant"
            />
            <p className="mt-1 text-body-sm text-on-surface-variant">
              Si cette colonne existe, les identifiants répétés seront également signalés.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4 border-t border-outline-variant pt-4">
            {sessionId ? (
              <>
                <a href={cleanedDownloadUrl(sessionId)} className={`${linkText} inline-flex items-center gap-1.5`}>
                  <Icon name="download" className="h-4 w-4" />
                  Télécharger le fichier nettoyé (CSV)
                </a>
                <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => void analyse(false)}
                    className={btnSecondary}
                  >
                    Analyser sans nettoyer
                  </button>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => void analyse(true)}
                    className={btnCta}
                  >
                    <Icon name="play" className="h-4 w-4" />
                    Analyser les données nettoyées
                  </button>
                </div>
              </>
            ) : (
              <button type="button" disabled={disabled} onClick={() => void analyse(false)} className={btnCta}>
                <Icon name="play" className="h-4 w-4" />
                Analyser le fichier
              </button>
            )}
          </div>
        </section>
      ) : null}

      {busy ? (
        <div
          role="status"
          className="flex items-center gap-3 rounded-tile border border-primary/15 bg-primary-container px-4 py-3 text-body text-primary"
        >
          <Spinner />
          {busy}
        </div>
      ) : null}

      {error ? <ErrorBlock message={error} /> : null}
    </AppShell>
  );
}
