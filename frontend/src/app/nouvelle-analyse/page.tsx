"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { ErrorBlock, SectionCard, StatCard } from "@/components/ui";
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
const ACTIONS: { action: PreprocessingAction; label: string; destructive?: boolean }[] = [
  { action: "size", label: "Afficher la taille" },
  { action: "duplicates", label: "Afficher les doublons" },
  { action: "remove_duplicates", label: "Supprimer les doublons", destructive: true },
  { action: "missing", label: "Afficher les valeurs manquantes" },
  { action: "remove_missing", label: "Supprimer les lignes incomplètes", destructive: true },
  { action: "clean_html", label: "Nettoyer les balises HTML", destructive: true },
  { action: "dates", label: "Détecter les dates aberrantes" },
  { action: "reset", label: "Réinitialiser" },
];

function isSpss(file: File) {
  return file.name.toLowerCase().endsWith(".sav");
}

function cellText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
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
  const [journal, setJournal] = useState<{ label: string; message: string }[]>([]);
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
      setJournal([{ label: "Chargement", message: step.message }]);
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
      setJournal((j) => [...j, { label, message: step.message }]);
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

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Importez un fichier, nettoyez-le si besoin, puis lancez l’analyse de qualité. Tout se fait en local, sur une copie de travail."
    >
      <div className="space-y-6">
        {/* 1. Dépôt du fichier */}
        <SectionCard title="1. Fichier">
          <div
            className={`rounded-lg border-2 border-dashed px-4 py-8 text-center transition ${
              dragOver
                ? "border-[var(--instad-orange)] bg-[var(--instad-orange-soft)]"
                : "border-[var(--instad-border)] bg-[var(--instad-blue-soft)]/40"
            }`}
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
            <p className="text-sm font-medium text-[var(--instad-blue-dark)]">
              Déposez un fichier ici, ou choisissez-le sur votre ordinateur
            </p>
            <p className="mt-2 text-xs text-[var(--instad-muted)]">
              Formats acceptés : <strong>.csv</strong>, <strong>.xlsx</strong>, <strong>.sav</strong> ·
              Taille maximale : <strong>20 Mo</strong>
            </p>
            <label className="mt-4 inline-flex cursor-pointer rounded-md bg-white px-4 py-2 text-sm font-semibold text-[var(--instad-blue)] shadow-sm ring-1 ring-[var(--instad-border)]">
              {file ? "Changer de fichier" : "Choisir un fichier"}
              <input
                type="file"
                accept=".csv,.xlsx,.sav,application/x-spss-sav"
                className="hidden"
                disabled={disabled}
                onChange={(e) => {
                  void acceptFile(e.target.files?.[0] ?? null);
                  e.target.value = ""; // permet de re-sélectionner le même fichier
                }}
              />
            </label>
            {file ? (
              <p className="mt-4 text-sm text-[var(--instad-slate)]">
                Fichier sélectionné : <strong>{file.name}</strong> ({(file.size / 1024).toFixed(1)} Ko)
              </p>
            ) : null}
          </div>

          <div className="mt-4 rounded-md border border-[var(--instad-blue-soft)] bg-[var(--instad-blue-soft)]/50 px-4 py-3 text-sm text-[var(--instad-blue-dark)]">
            Le fichier original est conservé séparément et ne sera jamais modifié.
          </div>

          {file && isSpss(file) ? (
            <div className="mt-4 rounded-md border border-[var(--instad-orange)] bg-[var(--instad-orange-soft)] px-4 py-3 text-sm text-[var(--instad-verify)]">
              Fichier SPSS : le prétraitement est ignoré afin de conserver le dictionnaire (libellés des
              variables et des codes). Vous pouvez lancer l’analyse directement.
            </div>
          ) : null}
        </SectionCard>

        {/* 2. Prétraitement (CSV / Excel uniquement) */}
        {sessionId && current ? (
          <SectionCard title="2. Prétraitement">
            <div className="grid gap-4 sm:grid-cols-3">
              <StatCard
                label="Avant (original)"
                value={initialSize ? `${initialSize.rows} × ${initialSize.columns}` : "—"}
                hint="lignes × colonnes"
              />
              <StatCard
                label="Après (copie de travail)"
                value={`${current.rows} × ${current.columns}`}
                hint="lignes × colonnes"
              />
              <StatCard
                label="Lignes retirées"
                value={initialSize ? initialSize.rows - current.rows : 0}
                hint={modified ? "Copie de travail modifiée" : "Aucune modification"}
              />
            </div>

            <div className="mt-5 flex flex-wrap gap-2">
              {ACTIONS.map(({ action, label, destructive }) => (
                <button
                  key={action}
                  type="button"
                  disabled={disabled}
                  onClick={() => void runStep(action, label, destructive)}
                  className={`rounded-md px-3 py-2 text-sm font-semibold shadow-sm ring-1 disabled:opacity-60 ${
                    destructive
                      ? "bg-[var(--instad-orange-soft)] text-[var(--instad-verify)] ring-[var(--instad-orange)]"
                      : action === "reset"
                        ? "bg-white text-[var(--instad-slate)] ring-[var(--instad-border)]"
                        : "bg-white text-[var(--instad-blue)] ring-[var(--instad-border)]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Résultat de la dernière étape */}
            <div className="mt-5">
              <p className="text-sm font-medium text-[var(--instad-blue-dark)]">{current.message}</p>
              {current.rows_before != null && current.rows_after != null ? (
                <p className="mt-1 text-xs text-[var(--instad-muted)]">
                  Avant : {current.rows_before} lignes · Après : {current.rows_after} lignes
                </p>
              ) : null}

              {previewRows.length > 0 ? (
                <div className="mt-3 max-h-96 overflow-auto rounded-md border border-[var(--instad-border)]">
                  <table className="min-w-full text-left text-xs">
                    <thead className="sticky top-0 bg-[var(--instad-blue-soft)] text-[var(--instad-blue-dark)]">
                      <tr>
                        {current.table_columns.map((col) => (
                          <th key={col} className="whitespace-nowrap px-3 py-2 font-semibold">
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {previewRows.map((row, i) => (
                        <tr key={i} className="border-t border-[var(--instad-border)]">
                          {current.table_columns.map((col) => (
                            <td key={col} className="whitespace-nowrap px-3 py-1.5 text-[var(--instad-slate)]">
                              {cellText(row[col])}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="mt-3 text-xs text-[var(--instad-muted)]">Aucune ligne à afficher.</p>
              )}
              {current.table.length > PREVIEW_ROWS ? (
                <p className="mt-1 text-xs text-[var(--instad-muted)]">
                  Aperçu limité aux {PREVIEW_ROWS} premières lignes.
                </p>
              ) : null}
            </div>

            {/* Journal des étapes */}
            <div className="mt-5">
              <h4 className="mb-2 text-sm font-semibold text-[var(--instad-blue-dark)]">Journal des étapes</h4>
              <ol className="space-y-1 text-xs text-[var(--instad-slate)]">
                {journal.map((entry, i) => (
                  <li key={i}>
                    <span className="font-semibold">
                      {i + 1}. {entry.label}
                    </span>{" "}
                    — {entry.message}
                  </li>
                ))}
              </ol>
            </div>
          </SectionCard>
        ) : null}

        {/* 3. Analyse */}
        {file && (sessionId || isSpss(file)) ? (
          <SectionCard title={sessionId ? "3. Analyse" : "2. Analyse"}>
            <div className="mb-4 max-w-md">
              <label className="mb-2 block text-sm font-medium text-[var(--instad-slate)]">
                Colonne identifiant (optionnel)
              </label>
              <input
                value={idColumn}
                onChange={(e) => setIdColumn(e.target.value)}
                className="w-full rounded-md border border-[var(--instad-border)] px-3 py-2 text-sm"
                placeholder="identifiant"
              />
              <p className="mt-1 text-xs text-[var(--instad-muted)]">
                Si cette colonne existe, les identifiants répétés seront également signalés.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {sessionId ? (
                <>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => void analyse(true)}
                    className="rounded-md bg-[var(--instad-blue)] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)] disabled:opacity-60"
                  >
                    Analyser les données nettoyées
                  </button>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => void analyse(false)}
                    className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-[var(--instad-blue)] shadow-sm ring-1 ring-[var(--instad-border)] disabled:opacity-60"
                  >
                    Analyser sans nettoyer
                  </button>
                  <a
                    href={cleanedDownloadUrl(sessionId)}
                    className="text-sm font-semibold text-[var(--instad-blue)] underline"
                  >
                    Télécharger le fichier nettoyé (CSV)
                  </a>
                </>
              ) : (
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => void analyse(false)}
                  className="rounded-md bg-[var(--instad-blue)] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)] disabled:opacity-60"
                >
                  Analyser le fichier
                </button>
              )}
            </div>
          </SectionCard>
        ) : null}

        {busy ? (
          <div className="rounded-md border border-[var(--instad-border)] bg-[var(--instad-blue-soft)]/40 px-4 py-3 text-sm text-[var(--instad-blue-dark)]">
            {busy}
          </div>
        ) : null}

        {error ? <ErrorBlock message={error} /> : null}
      </div>
    </AppShell>
  );
}
