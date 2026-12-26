"use client";

// « Comparaison avant / après » : étape entre les résultats et la validation.
// Tout vient du backend (GET /analyses/{id}/comparison) : AVANT = instantané de la première
// analyse, APRÈS = copie de travail corrigée + décisions en vigueur. Vue en direct.

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { FlowSteps } from "@/components/FlowSteps";
import { Icon } from "@/components/icons";
import {
  Badge,
  ErrorBlock,
  InfoBlock,
  LoadingBlock,
  SectionCard,
  SuccessBlock,
  btnCta,
  btnPrimary,
  btnSecondary,
  tableClass,
  tableWrap,
  tdClass,
  thClass,
  theadClass,
  trClass,
} from "@/components/ui";
import {
  Comparison,
  analysisLabel,
  comparisonReportUrl,
  correctedFileUrl,
  downloadFile,
  getComparison,
  originalDownloadUrl,
} from "@/lib/api";
import { useDecisionsSync } from "@/lib/decisionSync";
import { STATUS_LABEL, STATUS_TONE } from "@/lib/caseStatus";

const PAGE_SIZE = 20;

/** Sens d'amélioration : « up » = plus haut est mieux, « down » = plus bas est mieux. */
type Better = "up" | "down" | "none";

const fmt = (n: number | null | undefined, digits = 0) =>
  n == null ? "—" : n.toLocaleString("fr-FR", { maximumFractionDigits: digits, minimumFractionDigits: digits });

/** Différence avec flèche et couleur : vert = mieux, rouge = moins bien, gris = sans effet. */
function Delta({ before, after, better, digits = 0 }: { before: number | null; after: number | null; better: Better; digits?: number }) {
  if (before == null || after == null) return <span className="text-on-surface-variant">—</span>;
  const diff = Math.round((after - before) * 10 ** digits) / 10 ** digits;
  if (diff === 0) return <span className="tabular-nums text-on-surface-variant">= 0</span>;
  const improved = better === "none" ? null : better === "up" ? diff > 0 : diff < 0;
  const color = improved === null ? "text-on-surface-variant" : improved ? "text-success" : "text-danger";
  const arrow = diff > 0 ? "▲" : "▼";
  return (
    <span className={`inline-flex items-center gap-1 tabular-nums ${color}`}>
      <span aria-hidden="true">{arrow}</span>
      {diff > 0 ? "+" : "−"}
      {fmt(Math.abs(diff), digits)}
      <span className="sr-only">{improved === null ? "" : improved ? " (amélioration)" : " (dégradation)"}</span>
    </span>
  );
}

export default function ComparaisonPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [data, setData] = useState<Comparison | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  /** Pagination de la liste des cellules modifiées (section C). */
  const [cellsOffset, setCellsOffset] = useState(0);

  const load = useCallback(async () => {
    if (!id) return;
    try {
      setData(await getComparison(id, cellsOffset, PAGE_SIZE));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Comparaison indisponible.");
    }
  }, [id, cellsOffset]);

  useEffect(() => {
    load();
  }, [load]);

  // Vue en direct : une décision prise sur une autre page met la comparaison à jour.
  useDecisionsSync(id, () => {
    load();
  });

  async function download(kind: "original" | "corrected" | "report") {
    if (!id || !data) return;
    const stem = data.original_filename.replace(/\.[^.]+$/, "");
    const [url, fallback] =
      kind === "original"
        ? [originalDownloadUrl(id), data.original_filename]
        : kind === "corrected"
          ? [correctedFileUrl(id), `${stem}_corrige.csv`]
          : [comparisonReportUrl(id), `${stem}_comparaison.csv`];
    setBusy(kind);
    setNotice(null);
    setError(null);
    try {
      const name = await downloadFile(url, fallback);
      setNotice(`Téléchargement : ${name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Téléchargement impossible.");
    } finally {
      setBusy(null);
    }
  }

  async function copySha() {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.sha256);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Copie impossible : sélectionnez l’empreinte manuellement.");
    }
  }

  if (!data) {
    return (
      <AppShell title="Comparaison avant / après">
        {error ? <ErrorBlock message={error} /> : <LoadingBlock />}
      </AppShell>
    );
  }

  const { before, after } = data.summary;
  const hasCorrections = data.changes.cells_corrected > 0 || data.changes.rows_removed > 0;
  const maxType = Math.max(1, ...data.by_type.map((t) => Math.max(t.before, t.after)));
  const scoreRow = { label: "Score de qualité (/100)", b: before.score, a: after.score, better: "up" as Better, digits: 1 };
  const validityCells = data.validity_cells;
  const summaryRows: { label: string; b: number | null; a: number | null; better: Better; digits?: number }[] = [
    { label: "Lignes", b: before.rows, a: after.rows, better: "none" },
    { label: "Colonnes", b: before.columns, a: after.columns, better: "none" },
    { label: "Problèmes détectés", b: before.total, a: after.total, better: "down" },
    { label: "Erreurs certaines", b: before.errors, a: after.errors, better: "down" },
    { label: "À vérifier", b: before.to_verify, a: after.to_verify, better: "down" },
    { label: "Problèmes restants", b: before.remaining, a: after.remaining, better: "down" },
  ];

  return (
    <AppShell
      title="Comparaison avant / après"
      subtitle={`${analysisLabel(data)} — première analyse face à l’état actuel. L’original reste intact.`}
      actions={<FlowSteps analysisId={id} current="comparison" />}
    >
      {error ? <ErrorBlock message={error} /> : null}
      {notice ? <SuccessBlock message={notice} /> : null}

      {/* E. Vue en direct */}
      <InfoBlock tone={data.live ? "cta" : "primary"}>
        {data.live ? (
          <>
            <strong>Vue en direct.</strong> La comparaison se met à jour à chaque décision ; elle n’est pas
            définitive tant que tous les cas ne sont pas traités ({fmt(data.changes.cases.pending)} cas en attente).
          </>
        ) : (
          <>
            <strong>Tous les cas sont traités.</strong> Cette comparaison reflète l’état final de la copie de travail.
          </>
        )}
      </InfoBlock>

      {data.structure_check?.doubtful ? (
        <div
          role="note"
          className="flex flex-col gap-2 rounded-tile border border-warning/40 bg-warning-container px-4 py-3 text-body-sm text-on-warning-container"
        >
          <p>
            <strong>Structure du fichier à vérifier.</strong> Les scores avant / après sont calculés sur ce qui a été
            lu ; ils ne disent rien de la qualité tant que la lecture du fichier n’est pas confirmée.
          </p>
          <ul className="list-disc pl-5">
            {data.structure_check.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* A. Résumé */}
      <SectionCard
        id="section-a"
        title="A. Résumé"
        action={
          data.snapshot_approximate ? (
            <Badge tone="warning" icon="alert">
              « Avant » approximatif (analyse antérieure)
            </Badge>
          ) : (
            <Badge tone="neutral">Avant = première analyse</Badge>
          )
        }
      >
        <div className={tableWrap}>
          <table className={tableClass}>
            <thead className={theadClass}>
              <tr>
                <th className={thClass}>Indicateur</th>
                <th className={`${thClass} text-right`}>Avant</th>
                <th className={`${thClass} text-right`}>Après</th>
                <th className={`${thClass} text-right`}>Différence</th>
              </tr>
            </thead>
            <tbody>
              <tr className={trClass}>
                <td className={`${tdClass} font-semibold`}>{scoreRow.label}</td>
                <td className={`${tdClass} text-right tabular-nums`}>{fmt(scoreRow.b, scoreRow.digits)}</td>
                <td className={`${tdClass} text-right tabular-nums font-semibold`}>{fmt(scoreRow.a, scoreRow.digits)}</td>
                <td className={`${tdClass} text-right`}>
                  <Delta before={scoreRow.b} after={scoreRow.a} better={scoreRow.better} digits={scoreRow.digits} />
                </td>
              </tr>
              {/* Détail du score : contribution de chaque dimension (avant → après). */}
              {data.score_dimensions.map((d) => (
                <tr key={d.key} className={trClass}>
                  <td className={`${tdClass} pl-8 text-on-surface-variant`}>
                    {d.label}
                    {d.weight != null ? <span className="tabular-nums"> (/{fmt(d.weight)})</span> : null}
                    {d.key === "validity" && validityCells?.before && validityCells.after ? (
                      <span className="mt-0.5 block text-body-sm tabular-nums">
                        Cellules invalides : {fmt(validityCells.before.invalid)} → {fmt(validityCells.after.invalid)}
                        {" "}
                        sur {fmt(validityCells.after.checked)} contrôlée(s)
                      </span>
                    ) : null}
                  </td>
                  <td className={`${tdClass} text-right tabular-nums text-on-surface-variant`}>{fmt(d.before, 2)}</td>
                  <td className={`${tdClass} text-right tabular-nums`}>{fmt(d.after, 2)}</td>
                  <td className={`${tdClass} text-right`}>
                    <Delta before={d.before} after={d.after} better="up" digits={2} />
                  </td>
                </tr>
              ))}
              {summaryRows.map((r) => (
                <tr key={r.label} className={trClass}>
                  <td className={tdClass}>{r.label}</td>
                  <td className={`${tdClass} text-right tabular-nums`}>{fmt(r.b, r.digits)}</td>
                  <td className={`${tdClass} text-right tabular-nums font-semibold`}>{fmt(r.a, r.digits)}</td>
                  <td className={`${tdClass} text-right`}>
                    <Delta before={r.b} after={r.a} better={r.better} digits={r.digits} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-body-sm text-on-surface-variant">
          Score « Après » recalculé sur la copie de travail corrigée avec la même fonction que le premier score.{" "}
          {data.outlier_note}
        </p>
      </SectionCard>

      {/* B. Par type d'anomalie */}
      <SectionCard id="section-b" title="B. Par type d’anomalie">
        <div className={tableWrap}>
          <table className={tableClass}>
            <thead className={theadClass}>
              <tr>
                <th className={thClass}>Type</th>
                <th className={`${thClass} text-right`}>Avant</th>
                <th className={`${thClass} text-right`}>Après</th>
                <th className={`${thClass} text-right`}>Différence</th>
                <th className={`${thClass} w-1/3`}>Comparaison</th>
              </tr>
            </thead>
            <tbody>
              {data.by_type.map((t) => (
                <tr key={t.category} className={trClass}>
                  <td className={tdClass}>{t.label}</td>
                  <td className={`${tdClass} text-right tabular-nums`}>{fmt(t.before)}</td>
                  <td className={`${tdClass} text-right tabular-nums font-semibold`}>{fmt(t.after)}</td>
                  <td className={`${tdClass} text-right`}>
                    <Delta before={t.before} after={t.after} better="down" />
                  </td>
                  <td className={tdClass}>
                    <div className="flex flex-col gap-1" aria-hidden="true">
                      <div className="h-2 rounded-full bg-outline-variant" style={{ width: `${(t.before / maxType) * 100}%` }} />
                      <div className="h-2 rounded-full bg-primary" style={{ width: `${(t.after / maxType) * 100}%` }} />
                    </div>
                  </td>
                </tr>
              ))}
              {data.by_type.length === 0 ? (
                <tr className={trClass}>
                  <td className={tdClass} colSpan={5}>
                    Aucune anomalie détectée.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-body-sm text-on-surface-variant">
          <span className="inline-flex items-center gap-2">
            <span className="h-2 w-6 rounded-full bg-outline-variant" aria-hidden="true" /> Avant
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="h-2 w-6 rounded-full bg-primary" aria-hidden="true" /> Après
          </span>
          <span>« Après » = problèmes encore présents (corrigés, confirmés, rejetés et ignorés exclus).</span>
        </div>
      </SectionCard>

      {/* C. Ce qui a changé */}
      <SectionCard id="section-c" title="C. Ce qui a changé">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { label: "Résolus / corrigés", value: data.changes.cases.resolved, note: `${fmt(data.changes.cells_corrected)} valeur(s) modifiée(s)`, tone: "text-success" },
            { label: "Rejetés", value: data.changes.cases.rejected, note: "faux positifs justifiés", tone: "text-on-surface" },
            { label: "Ignorés", value: data.changes.cases.ignored, note: "aucune action", tone: "text-on-warning-container" },
            { label: "Doublons supprimés", value: data.changes.duplicates_removed, note: "lignes en trop", tone: "text-on-surface" },
            { label: "Lignes retirées", value: data.changes.rows_removed, note: `${fmt(after.rows)} ligne(s) restantes`, tone: "text-on-surface" },
            { label: "En attente", value: data.changes.cases.pending, note: "cas à traiter", tone: data.changes.cases.pending > 0 ? "text-danger" : "text-success" },
          ].map((tile) => (
            <div key={tile.label} className="flex flex-col gap-1 rounded-tile border border-outline-variant bg-surface-low p-4">
              <span className="text-label-sm uppercase text-on-surface-variant">{tile.label}</span>
              <span className={`text-headline tabular-nums ${tile.tone}`}>{fmt(tile.value)}</span>
              <span className="text-body-sm text-on-surface-variant">{tile.note}</span>
            </div>
          ))}
        </div>
        <p className="text-body-sm text-on-surface-variant">Compteurs par cas, identiques à ceux des pages Résultats et Validation.</p>

        <h3 className="text-label text-on-surface">Cellules modifiées ({fmt(data.changed_cells.total)})</h3>
        {data.changed_cells.total === 0 ? (
          <p className="rounded-tile border border-dashed border-outline-variant px-4 py-6 text-center text-body text-on-surface-variant">
            Aucune valeur modifiée pour l’instant.
          </p>
        ) : (
          <>
            <div className={tableWrap}>
              <table className={tableClass}>
                <thead className={theadClass}>
                  <tr>
                    <th className={thClass}>Ligne</th>
                    <th className={thClass}>Colonne</th>
                    <th className={thClass}>Ancienne valeur</th>
                    <th className={thClass}>Nouvelle valeur</th>
                    <th className={thClass}>Statut</th>
                    <th className={thClass}>Justification</th>
                  </tr>
                </thead>
                <tbody>
                  {data.changed_cells.items.map((cell) => (
                    <tr key={`${cell.row_index}:${cell.column}`} className={trClass}>
                      <td className={`${tdClass} tabular-nums`}>{cell.row_index + 1}</td>
                      <td className={`${tdClass} font-mono text-mono-sm`}>{cell.column}</td>
                      <td className={`${tdClass} text-on-surface-variant line-through`}>{cell.old_value ?? <em className="no-underline">(vide)</em>}</td>
                      <td className={`${tdClass} font-semibold`}>{cell.new_value ?? <em>(vide)</em>}</td>
                      <td className={tdClass}>
                        <Badge tone={STATUS_TONE[cell.status] ?? "success"}>{STATUS_LABEL[cell.status] ?? "Corrigé"}</Badge>
                      </td>
                      <td className={`${tdClass} max-w-xs text-on-surface-variant`}>{cell.justification || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 text-body-sm text-on-surface-variant">
              <span className="tabular-nums">
                {fmt(data.changed_cells.offset + 1)}–{fmt(data.changed_cells.offset + data.changed_cells.items.length)} sur{" "}
                {fmt(data.changed_cells.total)}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className={btnSecondary}
                  disabled={cellsOffset === 0}
                  onClick={() => setCellsOffset((o) => Math.max(0, o - PAGE_SIZE))}
                >
                  <Icon name="arrowLeft" className="h-4 w-4" />
                  Précédent
                </button>
                <button
                  type="button"
                  className={btnSecondary}
                  disabled={cellsOffset + PAGE_SIZE >= data.changed_cells.total}
                  onClick={() => setCellsOffset((o) => o + PAGE_SIZE)}
                >
                  Suivant
                  <Icon name="arrowRight" className="h-4 w-4" />
                </button>
              </div>
            </div>
          </>
        )}
      </SectionCard>

      {/* D. Téléchargements */}
      <SectionCard id="section-d" title="D. Téléchargements">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="flex flex-col gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
            <p className="text-label text-on-surface">Fichier corrigé</p>
            <p className="text-body-sm text-on-surface-variant">
              {!hasCorrections
                ? "Disponible dès qu’une correction ou une suppression de doublons a été faite."
                : after.remaining > 0
                  ? `Attention : ${fmt(after.remaining)} problème(s) restent à traiter dans ce fichier.`
                  : "Toutes les anomalies sont traitées."}
            </p>
            <button
              type="button"
              className={after.remaining > 0 ? btnSecondary : btnCta}
              disabled={!hasCorrections || busy !== null}
              title={!hasCorrections ? "Aucune donnée corrigée pour l’instant" : undefined}
              onClick={() => download("corrected")}
            >
              <Icon name="download" className="h-4 w-4" />
              {after.remaining > 0 && hasCorrections ? "Télécharger le fichier corrigé (incomplet)" : "Télécharger le fichier corrigé"}
            </button>
          </div>
          <div className="flex min-w-0 flex-col gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
            <p className="text-label text-on-surface">Fichier original</p>
            <p className="text-body-sm text-on-surface-variant">
              Octets identiques au fichier déposé ; empreinte revérifiée avant l’envoi.
            </p>
            <div className="flex min-w-0 items-start gap-2">
              <code className="min-w-0 flex-1 break-all font-mono text-mono-sm text-on-surface">{data.sha256}</code>
              <button type="button" onClick={copySha} className={`${btnSecondary} shrink-0`} aria-label="Copier l’empreinte SHA-256">
                <Icon name={copied ? "check" : "copy"} className="h-4 w-4" />
                {copied ? "Copié" : "Copier"}
              </button>
            </div>
            <button type="button" className={btnSecondary} disabled={busy !== null} onClick={() => download("original")}>
              <Icon name="shield" className="h-4 w-4" />
              Télécharger le fichier original
            </button>
          </div>
          <div className="flex flex-col gap-3 rounded-tile border border-outline-variant bg-surface-low p-4">
            <p className="text-label text-on-surface">Rapport de comparaison</p>
            <p className="text-body-sm text-on-surface-variant">
              CSV avec les sections A à C (résumé, par type, ce qui a changé et toutes les cellules modifiées).
            </p>
            <button type="button" className={btnPrimary} disabled={busy !== null} onClick={() => download("report")}>
              <Icon name="fileDown" className="h-4 w-4" />
              Télécharger le rapport de comparaison
            </button>
          </div>
        </div>
      </SectionCard>

      <div className="flex flex-wrap justify-end gap-3">
        <Link href={`/validation?analysisId=${id}`} className={btnCta}>
          Aller à la validation
          <Icon name="arrowRight" className="h-4 w-4" />
        </Link>
      </div>
    </AppShell>
  );
}
