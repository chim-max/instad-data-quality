"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ErrorBlock, LoadingBlock, SectionCard } from "@/components/ui";
import {
  SpssDictionary,
  dictionaryExportUrl,
  getDictionary,
} from "@/lib/api";

export default function DictionnairePage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [dictionary, setDictionary] = useState<SpssDictionary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    getDictionary(id)
      .then(setDictionary)
      .catch((err: Error) => setError(err.message));
  }, [id]);

  if (error) {
    return (
      <AppShell title="Dictionnaire des variables">
        <ErrorBlock message={error} />
        <div className="mt-4">
          <Link href={`/analyses/${id}`} className="text-sm font-semibold text-[var(--instad-blue)]">
            Retour à l’analyse
          </Link>
        </div>
      </AppShell>
    );
  }

  if (!dictionary) {
    return (
      <AppShell title="Dictionnaire des variables">
        <LoadingBlock label="Chargement du dictionnaire SPSS…" />
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Dictionnaire des variables"
      subtitle={`${dictionary.source_filename} · ${dictionary.row_count} lignes · ${dictionary.column_count} variables · moteur ${dictionary.engine}`}
    >
      <div className="mb-4 flex flex-wrap gap-2">
        <Link
          href={`/analyses/${id}`}
          className="rounded-md border border-[var(--instad-border)] bg-white px-3 py-2 text-sm text-[var(--instad-blue)]"
        >
          Retour à l’analyse
        </Link>
        <a
          href={dictionaryExportUrl(id, "csv")}
          className="rounded-md bg-[var(--instad-blue)] px-3 py-2 text-sm font-semibold text-white"
        >
          Exporter CSV
        </a>
        <a
          href={dictionaryExportUrl(id, "xlsx")}
          className="rounded-md bg-[var(--instad-orange)] px-3 py-2 text-sm font-semibold text-white"
        >
          Exporter Excel
        </a>
      </div>

      <div className="mb-5 rounded-md border border-[var(--instad-blue-soft)] bg-[var(--instad-blue-soft)]/50 px-4 py-3 text-sm text-[var(--instad-blue-dark)]">
        Export limité au dictionnaire (noms, libellés, types, codes, manquants définis). Les données
        individuelles ne sont pas exportées automatiquement.
      </div>

      {dictionary.notes.length > 0 ? (
        <ul className="mb-5 list-disc space-y-1 pl-5 text-sm text-[var(--instad-muted)]">
          {dictionary.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      <SectionCard title="Variables SPSS">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-[var(--instad-blue-soft)]">
              <tr>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">Variable</th>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">Libellé</th>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">Type</th>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">Format</th>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">
                  Libellés de valeurs
                </th>
                <th className="px-3 py-2 font-semibold text-[var(--instad-blue-dark)]">
                  Manquants définis
                </th>
              </tr>
            </thead>
            <tbody>
              {dictionary.variables.map((variable) => (
                <tr key={variable.name} className="border-t border-[var(--instad-border)] align-top">
                  <td className="whitespace-nowrap px-3 py-2 font-medium text-[var(--instad-slate)]">
                    {variable.name}
                  </td>
                  <td className="px-3 py-2 text-[var(--instad-slate)]">
                    {variable.label || <span className="text-[var(--instad-muted)]">—</span>}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">{variable.type_label}</td>
                  <td className="whitespace-nowrap px-3 py-2">
                    {variable.spss_format || <span className="text-[var(--instad-muted)]">—</span>}
                  </td>
                  <td className="px-3 py-2">
                    {Object.keys(variable.value_labels).length === 0 ? (
                      <span className="text-[var(--instad-muted)]">—</span>
                    ) : (
                      <ul className="space-y-0.5">
                        {Object.entries(variable.value_labels).map(([code, label]) => (
                          <li key={`${variable.name}-${code}`}>
                            <code className="text-xs">{code}</code> = {label}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {variable.missing_values.length === 0 ? (
                      <span className="text-[var(--instad-muted)]">—</span>
                    ) : (
                      variable.missing_values.join(", ")
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SectionCard>
    </AppShell>
  );
}
