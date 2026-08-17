"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { ErrorBlock } from "@/components/ui";
import { createAnalysis } from "@/lib/api";

export default function NouvelleAnalysePage() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [idColumn, setIdColumn] = useState("identifiant");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);

  function acceptFile(next: File | null) {
    if (!next) return;
    const name = next.name.toLowerCase();
    if (!name.endsWith(".csv") && !name.endsWith(".xlsx") && !name.endsWith(".sav")) {
      setError("Formats acceptés uniquement : CSV (.csv), Excel (.xlsx) ou SPSS (.sav).");
      setFile(null);
      return;
    }
    if (next.size > 20 * 1024 * 1024) {
      setError("Le fichier dépasse la taille maximale autorisée (20 Mo).");
      setFile(null);
      return;
    }
    setError(null);
    setFile(next);
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("Veuillez sélectionner un fichier CSV, Excel ou SPSS avant d’analyser.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await createAnalysis(file, idColumn || "identifiant");
      const next =
        result.analysis.has_spss_dictionary
          ? `/analyses/${result.analysis.id}/dictionnaire`
          : `/analyses/${result.analysis.id}`;
      router.push(next);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "L’analyse a échoué. Vérifiez le fichier et que le service local est démarré.",
      );
      setLoading(false);
    }
  }

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Importez un fichier de collecte. L’analyse s’effectue en local, sur une copie de travail."
    >
      <form
        onSubmit={onSubmit}
        className="max-w-2xl space-y-5 rounded-lg border border-[var(--instad-border)] bg-white p-6 shadow-sm"
      >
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
            acceptFile(e.dataTransfer.files?.[0] ?? null);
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
            Choisir un fichier
            <input
              type="file"
              accept=".csv,.xlsx,.sav,application/x-spss-sav"
              className="hidden"
              onChange={(e) => acceptFile(e.target.files?.[0] ?? null)}
            />
          </label>
          {file ? (
            <p className="mt-4 text-sm text-[var(--instad-slate)]">
              Fichier sélectionné : <strong>{file.name}</strong> ({(file.size / 1024).toFixed(1)} Ko)
            </p>
          ) : null}
        </div>

        <div className="rounded-md border border-[var(--instad-blue-soft)] bg-[var(--instad-blue-soft)]/50 px-4 py-3 text-sm text-[var(--instad-blue-dark)]">
          Le fichier original est conservé séparément et ne sera jamais modifié.
        </div>

        <div>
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

        {error ? <ErrorBlock message={error} /> : null}

        {loading ? (
          <div className="rounded-md border border-[var(--instad-border)] bg-[var(--instad-blue-soft)]/40 px-4 py-3 text-sm text-[var(--instad-blue-dark)]">
            Analyse en cours… conservation de l’original, création de la copie de travail, profilage et
            détection des anomalies.
          </div>
        ) : null}

        <button
          type="submit"
          disabled={loading}
          className="rounded-md bg-[var(--instad-blue)] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)] disabled:opacity-60"
        >
          {loading ? "Analyse en cours…" : "Analyser le fichier"}
        </button>
      </form>
    </AppShell>
  );
}
