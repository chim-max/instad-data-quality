"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import { Badge, ErrorBlock, InfoBlock, btnSecondary, cardClass, formatBytes } from "@/components/ui";
import { createAnalysisWithProgress, listRulesProfiles, type RulesProfileOption } from "@/lib/api";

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

type Phase = "idle" | "upload" | "analyse" | "redirect";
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

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
  }, []);

  useEffect(() => {
    listRulesProfiles()
      .then(setProfiles)
      .catch(() => setProfiles([])); // sans la liste, la détection automatique reste disponible
  }, []);

  const busy = phase !== "idle";

  /** Dépôt d'un fichier : l'analyse démarre immédiatement, puis redirection vers les résultats. */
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
    setUploaded(0);
    setElapsed(0);
    setPhase("upload");
    const started = Date.now();
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    try {
      const result = await createAnalysisWithProgress(next, setUploaded, () => setPhase("analyse"), rulesProfile);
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

  const step1: StepState = file ? "done" : "current";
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
                démarre dès le dépôt.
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

      {busy ? (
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
