"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { createAnalysis } from "@/lib/api";

export default function NouvelleAnalysePage() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [idColumn, setIdColumn] = useState("identifiant");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("Sélectionnez un fichier CSV ou Excel (.xlsx).");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await createAnalysis(file, idColumn || "identifiant");
      router.push(`/analyses/${result.analysis.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de l'import");
      setLoading(false);
    }
  }

  return (
    <AppShell
      title="Nouvelle analyse"
      subtitle="Le fichier original est conservé intact (empreinte SHA-256). Seule une copie de travail est analysée."
    >
      <form
        onSubmit={onSubmit}
        className="max-w-xl space-y-5 rounded-lg border border-[var(--instad-border)] bg-white p-6 shadow-sm"
      >
        <div>
          <label className="mb-2 block text-sm font-medium text-[var(--instad-slate)]">
            Fichier CSV ou Excel
          </label>
          <input
            type="file"
            accept=".csv,.xlsx"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-[var(--instad-blue-soft)] file:px-3 file:py-2 file:text-[var(--instad-blue)]"
          />
          <p className="mt-2 text-xs text-[var(--instad-muted)]">
            Extensions autorisées : .csv, .xlsx · taille max. 20 Mo · aucune donnée n&apos;est envoyée
            hors de votre machine.
          </p>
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
        </div>

        {error ? (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
            {error}
          </div>
        ) : null}

        <button
          type="submit"
          disabled={loading}
          className="rounded-md bg-[var(--instad-blue)] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[var(--instad-blue-dark)] disabled:opacity-60"
        >
          {loading ? "Analyse en cours…" : "Importer et analyser"}
        </button>
      </form>
    </AppShell>
  );
}
