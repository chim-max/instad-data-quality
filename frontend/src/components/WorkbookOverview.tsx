"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, ScoreBadge, btnPrimary, btnSecondary, cardClass, tdClass, thClass, type Tone } from "@/components/ui";
import { getWorkbook, retryWorkbookSheet, type Workbook, type WorkbookSheet } from "@/lib/api";
import { analysedSheets } from "@/lib/workbook";

const STATUS_TONE: Record<string, Tone> = {
  analysée: "success",
  "en cours": "info",
  "en attente": "neutral",
  "non analysée": "neutral",
  échec: "error",
};

/** Signature des statuts : la vue complète n'est rechargée que lorsqu'une feuille change d'état. */
function signature(wb: Workbook): string {
  return `${wb.status}|${wb.sheets.map((s) => `${s.index}:${s.status}`).join(",")}`;
}

function fmt(n: number | null | undefined): string {
  return n == null ? "—" : n.toLocaleString("fr-FR");
}

/**
 * Vue d'ensemble d'un classeur (une ligne par feuille) et onglets entre les feuilles analysées.
 * Chaque feuille garde ses propres sections A à G : rien n'est additionné entre feuilles
 * hormis le nombre de lignes et de cas à traiter ; aucun score n'est moyenné.
 */
export function WorkbookOverview({ workbookId, analysisId }: { workbookId: string; analysisId: string }) {
  const router = useRouter();
  const [workbook, setWorkbook] = useState<Workbook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState<number | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastSig = useRef("");

  const refresh = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    try {
      const full = await getWorkbook(workbookId);
      lastSig.current = signature(full);
      setWorkbook(full);
      setError(null);
      if (full.status !== "terminé") timer.current = setTimeout(() => void follow(), 2000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Vue d’ensemble du classeur indisponible.");
    }
    // Suivi léger pendant l'analyse ; vue complète (scores, cas, intégrité) à chaque changement d'état.
    async function follow() {
      try {
        const light = await getWorkbook(workbookId, true);
        if (signature(light) !== lastSig.current) {
          await refresh();
          return;
        }
      } catch {
        /* nouvel essai au prochain passage */
      }
      timer.current = setTimeout(() => void follow(), 2000);
    }
  }, [workbookId]);

  useEffect(() => {
    void refresh();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [refresh]);

  async function retry(sheet: WorkbookSheet) {
    setRetrying(sheet.index);
    try {
      await retryWorkbookSheet(workbookId, sheet.index);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Relance impossible.");
    } finally {
      setRetrying(null);
    }
  }

  if (!workbook) {
    return error ? <p className="text-body-sm text-on-surface-variant">{error}</p> : null;
  }

  const analysed = analysedSheets(workbook.sheets);
  const running = workbook.status !== "terminé";
  const currentSheet = analysed.find((s) => s.analysis_id === analysisId);
  // Autres feuilles qui ont des cas, du plus grand nombre au plus petit.
  const withCases = analysed
    .filter((s) => s.analysis_id !== analysisId && (s.pending_cases ?? 0) > 0)
    .sort((a, b) => (b.pending_cases ?? 0) - (a.pending_cases ?? 0));
  const currentEmpty = !running && currentSheet != null && currentSheet.pending_cases === 0;

  return (
    <section aria-labelledby="workbook-title" className={`${cardClass} flex flex-col gap-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="workbook-title" className="text-headline text-primary">
          Vue d’ensemble du classeur
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {running ? (
            <Badge tone="info">
              Analyse en cours : {workbook.done}/{workbook.total} feuille(s) terminée(s)
            </Badge>
          ) : null}
          {/* Contrôle SHA-256 réellement exécuté par le serveur pour ce classeur (une fois pour toutes les feuilles). */}
          {workbook.original_preserved ? (
            <Badge tone="success" icon="shield">
              Original vérifié (SHA-256 identique)
            </Badge>
          ) : (
            <Badge tone="error" icon="alert">
              Original modifié ou introuvable
            </Badge>
          )}
        </div>
      </div>
      <p className="text-body-sm text-on-surface-variant">
        {workbook.original_filename} — chaque feuille est analysée séparément, avec son propre score et ses propres
        sections. Cliquez sur une feuille pour l’ouvrir.
      </p>

      {!running && withCases.length > 0 ? (
        <div
          role={currentEmpty ? "alert" : undefined}
          className={`flex flex-col gap-3 rounded-tile border p-4 ${
            currentEmpty ? "border-danger bg-danger-container text-on-danger-container" : "border-outline-variant bg-surface-low"
          }`}
        >
          <p className="text-body font-medium">
            {currentEmpty
              ? `La feuille « ${currentSheet?.name} » n’a aucun cas à traiter. Les anomalies détectées sont dans ${
                  withCases.length > 1 ? "les feuilles suivantes" : "la feuille suivante"
                } :`
              : `Autres feuilles de ce classeur avec des cas à traiter :`}
          </p>
          <div className="flex flex-wrap gap-2">
            {withCases.map((s) => (
              <Link key={s.index} href={`/analyses/${s.analysis_id}`} className={currentEmpty ? btnPrimary : btnSecondary}>
                {s.name} — {fmt(s.pending_cases)} cas →
              </Link>
            ))}
          </div>
        </div>
      ) : null}

      <div className="overflow-x-auto rounded-tile border border-outline-variant">
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">Feuilles du classeur {workbook.original_filename}</caption>
          <thead className="bg-surface-low">
            <tr>
              <th scope="col" className={thClass}>Feuille</th>
              <th scope="col" className={thClass}>Statut</th>
              <th scope="col" className={`${thClass} text-right`}>Lignes</th>
              <th scope="col" className={`${thClass} text-right`}>Cas à traiter</th>
              <th scope="col" className={thClass}>Score</th>
            </tr>
          </thead>
          <tbody>
            {workbook.sheets.map((s) => {
              const done = s.status === "analysée" && s.analysis_id;
              const current = s.analysis_id === analysisId;
              return (
                <tr
                  key={s.index}
                  aria-current={current ? "page" : undefined}
                  onClick={done && !current ? () => router.push(`/analyses/${s.analysis_id}`) : undefined}
                  className={`border-t border-outline-variant ${current ? "bg-primary-container" : ""} ${
                    done && !current ? "cursor-pointer hover:bg-surface-low" : ""
                  } ${s.status === "non analysée" ? "text-on-surface-variant opacity-70" : ""}`}
                >
                  <td className={`${tdClass} font-medium`}>
                    {done && !current ? (
                      <Link href={`/analyses/${s.analysis_id}`} className="text-primary underline underline-offset-2">
                        {s.name}
                      </Link>
                    ) : (
                      s.name
                    )}
                  </td>
                  <td className={tdClass}>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={STATUS_TONE[s.status] ?? "neutral"}>{s.status}</Badge>
                      {s.reason && !done ? (
                        <span className={s.status === "échec" ? "text-danger" : "text-on-surface-variant"}>{s.reason}</span>
                      ) : null}
                      {s.status === "échec" ? (
                        <button
                          type="button"
                          className={btnSecondary}
                          disabled={retrying != null}
                          onClick={(e) => {
                            e.stopPropagation();
                            void retry(s);
                          }}
                        >
                          {retrying === s.index ? "Relance…" : "Relancer"}
                        </button>
                      ) : null}
                    </div>
                  </td>
                  {/* Pas de chiffres ni de score tant que la feuille n'est pas analysée. */}
                  <td className={`${tdClass} text-right tabular-nums`}>{done ? fmt(s.rows) : "—"}</td>
                    <td
                    className={`${tdClass} text-right tabular-nums ${done && (s.pending_cases ?? 0) > 0 ? "font-semibold text-danger" : ""}`}
                  >
                    {done ? fmt(s.pending_cases) : "—"}
                  </td>
                  <td className={tdClass}>{done ? <ScoreBadge score={s.score} /> : "—"}</td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-outline-variant bg-surface-low font-medium">
              <th scope="row" className={`${tdClass} text-left`}>
                Total ({analysed.length} feuille{analysed.length > 1 ? "s" : ""} analysée{analysed.length > 1 ? "s" : ""})
              </th>
              <td className={tdClass} />
              <td className={`${tdClass} text-right tabular-nums`}>{fmt(workbook.total_rows)}</td>
              <td className={`${tdClass} text-right tabular-nums`}>{fmt(workbook.total_pending_cases)}</td>
              {/* Aucun score moyenné entre feuilles : seul le plus bas est rappelé. */}
              <td className={tdClass}>
                —
                {workbook.lowest_score != null && workbook.lowest_score_sheet ? (
                  <span className="ml-2 font-normal text-on-surface-variant">
                    score le plus bas : {workbook.lowest_score.toLocaleString("fr-FR")} ({workbook.lowest_score_sheet})
                  </span>
                ) : null}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {error ? <p className="text-body-sm text-danger">{error}</p> : null}

      {analysed.length > 1 ? (
        <nav aria-label="Feuilles analysées" className="flex flex-wrap gap-1 border-b border-outline-variant">
          {analysed.map((s) => {
            const current = s.analysis_id === analysisId;
            return (
              <Link
                key={s.index}
                href={`/analyses/${s.analysis_id}`}
                aria-current={current ? "page" : undefined}
                className={`-mb-px rounded-t-tile border px-4 py-2 text-label transition-colors ${
                  current
                    ? "border-outline-variant border-b-surface-lowest bg-surface-lowest text-primary"
                    : "border-transparent text-on-surface-variant hover:bg-surface-container"
                }`}
              >
                {s.name}
                {s.pending_cases != null ? (
                  <span
                    className={`ml-2 rounded-full px-2 py-0.5 text-label-sm tabular-nums ${
                      s.pending_cases > 0 ? "bg-danger-container text-on-danger-container" : "bg-surface-container"
                    }`}
                  >
                    {fmt(s.pending_cases)} cas
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>
      ) : null}
    </section>
  );
}
