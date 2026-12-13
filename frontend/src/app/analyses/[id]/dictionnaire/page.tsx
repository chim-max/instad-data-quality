"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import {
  ErrorBlock,
  InfoBlock,
  LoadingBlock,
  SectionCard,
  btnCta,
  btnPrimary,
  btnSecondary,
  linkText,
} from "@/components/ui";
import {
  SpssDictionary,
  dictionaryExportUrl,
  getDictionary,
} from "@/lib/api";

const TH = "whitespace-nowrap px-4 py-3 text-label-sm uppercase text-on-surface-variant";
const TD = "px-4 py-3 text-body-sm text-on-surface";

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
        <div>
          <Link href={`/analyses/${id}`} className={`${linkText} inline-flex items-center gap-1.5`}>
            <Icon name="arrowLeft" className="h-4 w-4" />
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

  const muted = <span className="text-on-surface-variant">—</span>;

  return (
    <AppShell
      title="Dictionnaire des variables"
      subtitle={`${dictionary.source_filename} · ${dictionary.row_count} lignes · ${dictionary.column_count} variables · moteur ${dictionary.engine}`}
      actions={
        <>
          <Link href={`/analyses/${id}`} className={btnSecondary}>
            <Icon name="arrowLeft" className="h-4 w-4" />
            Retour à l’analyse
          </Link>
          <a href={dictionaryExportUrl(id, "csv")} className={btnPrimary}>
            <Icon name="download" className="h-4 w-4" />
            Exporter CSV
          </a>
          <a href={dictionaryExportUrl(id, "xlsx")} className={btnCta}>
            <Icon name="fileSpreadsheet" className="h-4 w-4" />
            Exporter Excel
          </a>
        </>
      }
    >
      <InfoBlock>
        Export limité au dictionnaire (noms, libellés, types, codes, manquants définis). Les données
        individuelles ne sont pas exportées automatiquement.
      </InfoBlock>

      {dictionary.notes.length > 0 ? (
        <ul className="list-disc space-y-1 pl-5 text-body-sm text-on-surface-variant">
          {dictionary.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      <SectionCard title="Variables SPSS">
        <div className="overflow-x-auto rounded-tile border border-outline-variant">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-outline-variant bg-surface-low">
              <tr>
                <th scope="col" className={TH}>Variable</th>
                <th scope="col" className={TH}>Libellé</th>
                <th scope="col" className={TH}>Type</th>
                <th scope="col" className={TH}>Format</th>
                <th scope="col" className={TH}>Libellés de valeurs</th>
                <th scope="col" className={TH}>Manquants définis</th>
              </tr>
            </thead>
            <tbody>
              {dictionary.variables.map((variable) => (
                <tr key={variable.name} className="border-t border-outline-variant align-top hover:bg-surface-low">
                  <td className={`${TD} whitespace-nowrap font-mono text-mono-sm`}>{variable.name}</td>
                  <td className={TD}>{variable.label || muted}</td>
                  <td className={`${TD} whitespace-nowrap`}>{variable.type_label}</td>
                  <td className={`${TD} whitespace-nowrap`}>{variable.spss_format || muted}</td>
                  <td className={TD}>
                    {Object.keys(variable.value_labels).length === 0 ? (
                      muted
                    ) : (
                      <ul className="space-y-0.5">
                        {Object.entries(variable.value_labels).map(([code, label]) => (
                          <li key={`${variable.name}-${code}`}>
                            <code className="font-mono text-mono-sm text-primary">{code}</code> = {label}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className={TD}>
                    {variable.missing_values.length === 0 ? muted : variable.missing_values.join(", ")}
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
